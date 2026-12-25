import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.config import Config
from backend.xueya.database import Database
from backend.xueya.repository import Repository

from test_knowledge_base import catalog, post, upload, wait
from test_material_learning import Model
from test_qa_auto_rag import tool_call_sse
from test_qa_refactor_acceptance import ControlledEmbedding, _embedding_identity, install_vectors, local_host, sse_text


def bases(client):
    return client.get('/api/platform/knowledge/bases', params={'independent': '1'},
                      headers=client.platform_headers).json()


def create_library(client, key='personal-notes', linked_course=None):
    result = post(client, 'create', {'independent': True, 'name': '个人笔记',
                                    'idempotencyKey': key, 'linkedCourseId': linked_course})
    assert result.status_code == 200, result.text
    return result.json()['base']


def personal_upload(client, library_id, key, name, text):
    return client.post('/api/platform/knowledge/upload',
                       params={'personal': '1', 'courseId': library_id, 'name': name},
                       headers={**client.platform_headers, 'Idempotency-Key': key},
                       content=text.encode())


def test_new_library_is_separate_from_course_and_legacy_metadata_can_change(client, workspace):
    repo = client.platform.repo
    owner = client.platform.user_id
    repo.save_workspace(owner, workspace)
    initial_courses = repo.courses(owner)
    initial_workspace = repo.get_workspace(owner)

    library = create_library(client)
    assert create_library(client) == library
    assert library['linkedCourseId'] is None and library['documentCount'] == 0
    assert repo.courses(owner) == initial_courses
    assert repo.get_workspace(owner) == initial_workspace
    assert post(client, 'create', {'independent': True, 'name': '不同',
                                   'idempotencyKey': 'personal-notes'}).status_code == 409
    assert client.post('/api/platform/courses', headers=client.platform_headers,
                       json={'id': library['id'], 'name': '不能纳入课程'}).status_code == 404
    update = {'libraryId': library['id'], 'version': library['version'],
              'name': '附加课程的笔记', 'linkedCourseId': 'course-default'}
    changed = post(client, 'update-base', update).json()['base']
    assert changed['linkedCourseName'] == initial_courses[0]['name']
    assert post(client, 'update-base', update).status_code == 409

    legacy = next(base for base in bases(client)['bases'] if base['id'] == 'course-default')
    renamed = post(client, 'update-base', {'libraryId': legacy['id'], 'version': legacy['version'],
                                            'name': '旧资料', 'linkedCourseId': None}).json()['base']
    assert renamed['name'] == '旧资料' and renamed['legacy']
    assert repo.courses(owner) == initial_courses
    assert repo.get_workspace(owner) == initial_workspace


def test_clean_personal_upload_is_ready_and_heading_only_stays_pending(tmp_path, http_root):
    model = Model()
    app = create_app(Config(root=http_root, data_dir=tmp_path / 'data', api_key='controlled',
                            auto_import_demo=False), provider=model)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.post('/api/account/register', json={
            'username': 'library-owner', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        assert response.status_code == 200, response.text
        client.platform_headers = {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}
        p = app.state.platform
        owner = p.db.one("SELECT user_id FROM courses WHERE user_id!=?", (p.user_id,))['user_id']
        library_id = create_library(client)['id']
        clean = personal_upload(client, library_id, 'clean', '队列.md', '# 队列\n先进先出。').json()
        heading = personal_upload(client, library_id, 'heading', '只有标题.md', '# 占位标题').json()
        # Wait through status polling only. This never submits a review action.
        for upload_result in (clean, heading):
            import time
            for _ in range(300):
                job = p.jobs.get(upload_result['job']['id'], owner)
                if job['status'] in ('succeeded', 'failed'):
                    break
                time.sleep(.02)
            assert job['status'] == 'succeeded', job
        rows = {doc['id']: doc for doc in catalog(client, library_id)['documents']}
        assert rows[clean['documentId']]['canAsk']
        assert rows[clean['documentId']]['reviewReady']
        assert not rows[heading['documentId']]['canAsk']
        assert not rows[heading['documentId']]['reviewReady']
        assert not p.db.one("SELECT 1 FROM jobs WHERE type='material-learning'")
        assert model.calls == 0
        narrow = client.get('/api/platform/knowledge/tasks', headers=client.platform_headers,
                            params={'courseId': library_id, 'jobId': clean['job']['id']}).json()['tasks']
        assert len(narrow) == 1 and narrow[0]['documentId'] == clean['documentId']
        outside = client.get('/api/platform/knowledge/tasks', headers=client.platform_headers,
                             params={'courseId': 'course-default', 'jobId': clean['job']['id']}).json()['tasks']
        assert outside == []


def test_legacy_document_rename_preserves_citation_and_library_delete_preserves_storage(client):
    response = upload(client, 'course-default')
    assert response.status_code == 200, response.text
    assert wait(client, response.json()['job'])['status'] == 'succeeded'
    doc = catalog(client, 'course-default')['documents'][0]
    search = {'courseId': 'course-default', 'query': '先进先出'}
    source = post(client, 'search', search).json()['evidence']['sources'][0]
    renamed = post(client, 'rename-document', {'courseId': 'course-default', 'documentId': doc['id'],
                                               'name': '更新名', 'version': doc['version']})
    assert renamed.json()['document']['name'] == '更新名.md'
    assert client.post('/api/platform/rag/validate', json={**search, 'citation': source},
                       headers=client.platform_headers).json()['valid']
    legacy = next(item for item in bases(client)['bases'] if item['id'] == 'course-default')
    removed = post(client, 'delete-base', {'libraryId': legacy['id'], 'version': legacy['version'],
                                           'confirmed': True})
    assert removed.status_code == 200, removed.text
    assert 'course-default' not in {item['id'] for item in bases(client)['bases']}
    assert 'course-default' in {item['id'] for item in bases(client)['courses']}
    assert post(client, 'search', search).status_code == 404
    scope = client.platform.scope('course-default')
    assert client.platform.repo.read(scope, 'document', doc['id'])
    assert client.platform.repo.read(scope, 'source', source['id'])


def test_v3_migration_preserves_existing_source_rows(tmp_path):
    file = tmp_path / 'workspace.sqlite'
    sql = Path(__file__).resolve().parents[2] / 'backend' / 'xueya' / 'sql'
    conn = sqlite3.connect(file)
    try:
        for version in range(1, 4):
            conn.executescript((sql / f'{version:03d}.sql').read_text(encoding='utf-8'))
        conn.execute('PRAGMA user_version=3')
        conn.execute("INSERT INTO courses(user_id,id,name) VALUES('local-user','old','现有课程')")
        conn.execute("INSERT INTO entities VALUES('local-user','old','source','old-ref',1,'{}','a','b',0)")
        conn.commit()
    finally:
        conn.close()
    db = Database(file)
    try:
        assert db.one('PRAGMA user_version')['user_version'] == 3
        assert db.one("SELECT id,version FROM entities WHERE kind='source'") == {'id': 'old-ref', 'version': 1}
        assert Repository(db).courses('local-user')[0]['name'] == '现有课程'
        assert db.one('SELECT count(*) AS total FROM personal_libraries')['total'] == 0
    finally:
        db.close()


def test_personal_search_scopes_and_citations_use_owner_and_original_library(tmp_path):
    def upstream(payload):
        query = str(payload['messages'][-1].get('content', ''))
        if payload.get('tool_choice') == 'auto' and '自动查找' in query:
            return tool_call_sse([{'id': 'find-personal', 'name': 'search_course_knowledge',
                                   'arguments': '{"query":"队列 先进先出"}'}])
        return sse_text('队列按先进先出的顺序处理元素。[1]')

    with local_host(tmp_path, upstream, start_jobs=True, qa_auto_rag=True) as host:
        client = host.client
        client.platform_headers = host.headers()
        host.app.state.rag.embedding = None
        first = create_library(client, 'left')
        second = create_library(client, 'right', 'course-default')
        left = personal_upload(client, first['id'], 'left-file', '数据结构.md',
                               '# 队列\n队列遵循先进先出原则，先进入的元素从队头离开。').json()
        right = personal_upload(client, second['id'], 'right-file', '队列练习.md',
                                '# 队列\n队列的先进先出顺序也适用于任务调度。').json()
        for item in (left, right):
            assert host.wait_job(item['job']['id'])['status'] == 'succeeded'

        def search(selection, mode='lexical'):
            return client.post('/api/platform/rag/search', headers=host.headers(), json={
                'query': '队列的先进先出', 'mode': mode, 'libraryScope': selection})

        both = {'mode': 'libraries', 'libraryIds': [first['id'], second['id']]}
        files = {'mode': 'files', 'files': [{'libraryId': first['id'], 'documentId': left['documentId']},
                                           {'libraryId': second['id'], 'documentId': right['documentId']}]}
        for selection in (both, files):
            response = search(selection)
            assert response.status_code == 200, response.text
            sources = response.json()['evidence']['sources']
            assert {source['originLibraryId'] for source in sources} == {first['id'], second['id']}
            assert {source['documentId'] for source in sources} == {left['documentId'], right['documentId']}
        assert search({'mode': 'files', 'files': [
            {'libraryId': second['id'], 'documentId': left['documentId']}]}).status_code == 404

        explicit, _ = host.ask('队列的先进先出是什么？', body={'libraryScope': files, 'webSearch': True})
        assert explicit['sources'] and explicit['scopeKind'] == 'explicit'
        assert explicit['webStatus']['reason'] == 'EXPLICIT_LIBRARY_SCOPE'
        assert len(host.captured) == 1 and 'tool_choice' not in host.captured[-1]
        cited = explicit['sourceDetails'][0]
        read = client.get('/api/platform/rag/read', headers=host.headers(), params={'sourceId': cited['id']})
        assert read.status_code == 200 and read.json()['source']['documentId'] == cited['documentId']

        direct, _ = host.ask('解释归并排序', body={'libraryScope': {'mode': 'auto'}})
        assert direct['autoRag']['route'] == 'direct' and host.captured[-1]['tool_choice'] == 'auto'
        retrieved, _ = host.ask('自动查找队列的先进先出资料', body={'libraryScope': {'mode': 'auto'}})
        assert retrieved['autoRag']['route'] == 'tool' and retrieved['timings']['ragCalls'] == 1
        assert [request.get('tool_choice') for request in host.captured] == [None, 'auto', 'auto', 'none']

        rag = host.app.state.rag
        embedding = ControlledEmbedding(_embedding_identity(), lambda _: [1.0, 0.0])
        rag.embedding = embedding
        rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
        assert search(both, 'hybrid').status_code == 200 and not embedding.calls
        for library in (first, second):
            sid = host.platform.scope(library['id'])
            install_vectors(rag, sid, rag.sources(sid), embedding.identity, embedding.vector_for)
        assert search(both, 'hybrid').status_code == 200
        assert len(embedding.calls) == 1 and embedding.calls[0]['query']

        cited_base = first if cited['originLibraryId'] == first['id'] else second
        deleted = post(client, 'delete-base', {'libraryId': cited_base['id'], 'version': cited_base['version'],
                                               'confirmed': True})
        assert deleted.status_code == 200
        assert search(both).status_code == 404
        assert client.get('/api/platform/rag/read', headers=host.headers(),
                          params={'sourceId': cited['id']}).status_code == 404

        other = client.post('/api/account/register', json={'username': 'isolated-reader',
                            'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        assert other.status_code == 200
        surviving = second if cited_base is first else first
        assert search({'mode': 'libraries', 'libraryIds': [surviving['id']]}).status_code == 404
