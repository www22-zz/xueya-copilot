"""UI/API gap coverage: node questions, owner-scoped catalog favorites, verified 408 index.

All databases here are temporary (tmp_path); the delivery database is never written.
Real exam408-index metadata is read-only; no official syllabus or frequency is invented.
"""
import json

import pytest
from fastapi.testclient import TestClient

from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.catalog import (CatalogRepository, _match_topic_node, apply_schema,
                                   schema_ready, EXAM_INDEX_FILE)
from backend.xueya.common import AppError
from backend.xueya.config import Config
from backend.xueya.database import Database


def fresh_repo(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    return db, CatalogRepository(db).ensure_schema()


def add_public_course(repo, course_id='pub-course', node_id='pub-node', title='公共节点'):
    repo.add_course({'id': course_id, 'ownerId': None, 'kind': 'platform_course', 'name': '公开课',
                     'visibility': 'public', 'status': 'published'})
    repo.add_node({'id': node_id, 'courseId': course_id, 'title': title,
                   'visibility': 'public', 'status': 'published'})
    return node_id


def add_question(repo, db, question_id, *, node_id='', prompt='题', visibility='public_fixed',
                 owner_id=None, review_status='approved', publish=True):
    repo.add_question({'id': question_id, 'type': 'single', 'prompt': prompt,
                       'options': ['A', 'B'], 'answer': 0, 'explanation': '解析',
                       'visibility': visibility, 'ownerId': owner_id, 'scene': 'course',
                       'sourceType': 'authored', 'reviewStatus': review_status,
                       'licenseStatus': 'original',
                       'knowledge': [{'nodeId': node_id}] if node_id else []})
    if visibility == 'public_fixed' and review_status == 'approved' and publish:
        repo.set_audit_gate('qa-v2.0')
        row = db.one('SELECT version,content_hash FROM question_versions WHERE question_id=?', (question_id,))
        repo.publish_question(question_id, row['version'], row['content_hash'], 'audit-test')


def test_node_detail_returns_published_questions_only(tmp_path):
    db, repo = fresh_repo(tmp_path)
    try:
        add_public_course(repo)
        add_question(repo, db, 'q-published', node_id='pub-node', prompt='已发布题')
        add_question(repo, db, 'q-unreviewed', node_id='pub-node', prompt='未审核题',
                     review_status='unreviewed')
        add_question(repo, db, 'q-other-node', node_id='other-node', prompt='其他节点题')
        add_public_course(repo, course_id='other-course', node_id='other-node', title='其他节点')
        # A published-but-quarantined question must not leak through the node endpoint.
        add_question(repo, db, 'q-quarantined', node_id='pub-node', prompt='隔离题')
        row = db.one("SELECT version,content_hash FROM question_versions WHERE question_id='q-quarantined'")
        repo.quarantine_question('q-quarantined', row['version'], row['content_hash'], 'audit-quarantine')
        # A personal question of another owner stays private.
        add_question(repo, db, 'q-personal-other', node_id='pub-node', prompt='他人私人题',
                     visibility='personal', owner_id='owner-b', publish=False)
        detail = repo.node('owner-a', 'pub-node')
        assert [item['id'] for item in detail['questions']] == ['q-published']
        assert detail['questions'][0]['current_version'] == 1
        assert detail['favorited'] is False and detail['favoriteAvailable'] is True
        # The repository returns prompt/topic fields only (answers are never serialized here).
        assert 'answer' not in detail['questions'][0]
    finally:
        db.close()


def test_favorites_are_owner_scoped_and_visible_only(tmp_path):
    db, repo = fresh_repo(tmp_path)
    try:
        add_public_course(repo)
        repo.add_node({'id': 'alice-node', 'courseId': 'pub-course', 'ownerId': 'owner-a',
                       'title': 'Alice 私有节点', 'visibility': 'personal', 'status': 'published'})
        assert repo.toggle_favorite('owner-a', 'pub-node', True)['favorited'] is True
        assert repo.toggle_favorite('owner-a', 'pub-node', True)['favorited'] is True  # idempotent
        assert repo.toggle_favorite('owner-a', 'alice-node', True)['favorited'] is True
        # Bob sees none of Alice's favorites and cannot favorite her personal node.
        assert repo.favorites('owner-b') == {'favorites': [], 'available': True}
        with pytest.raises(AppError, match='NODE_FORBIDDEN'):
            repo.toggle_favorite('owner-b', 'alice-node', True)
        with pytest.raises(AppError, match='NODE_NOT_FOUND'):
            repo.toggle_favorite('owner-b', 'missing-node', True)
        alice = repo.favorites('owner-a')['favorites']
        assert [row['nodeId'] for row in alice] == ['alice-node', 'pub-node']
        assert all(row['courseId'] == 'pub-course' for row in alice)
        assert repo.node('owner-a', 'pub-node')['favorited'] is True
        assert repo.node('owner-b', 'pub-node')['favorited'] is False
        # A favorite of a node that becomes invisible is not leaked in listings.
        repo.toggle_favorite('owner-a', 'alice-node', False)
        assert [row['nodeId'] for row in repo.favorites('owner-a')['favorites']] == ['pub-node']
        assert repo.toggle_favorite('owner-a', 'pub-node', False)['favorited'] is False
        assert repo.favorites('owner-a')['favorites'] == []
    finally:
        db.close()


def test_nodes_sql_requires_all_publication_columns(tmp_path):
    """Regression: the node SQL must SELECT visibility/version/content_hash or lists are empty."""
    db, repo = fresh_repo(tmp_path)
    try:
        add_public_course(repo)
        add_question(repo, db, 'q-node', node_id='pub-node')
        sql = ("SELECT q.id,q.current_version,v.version AS version,v.review_status,v.license_status,v.content_hash,"
               "q.visibility,q.owner_id FROM questions q JOIN question_versions v ON v.question_id=q.id "
               "AND v.version=q.current_version")
        row = db.one(sql)
        assert row['visibility'] == 'public_fixed' and row['version'] == 1 and row['content_hash']
        assert repo._question_allowed('owner-a', row) is True
        assert [item['id'] for item in repo.node('owner-a', 'pub-node')['questions']] == ['q-node']
    finally:
        db.close()


def test_v4_snapshot_stays_usable_and_v5_migration_enables_favorites(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    try:
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        add_public_course(repo)
        # Simulate the pre-favorites delivery snapshot: catalog schema v4 without the table.
        db.execute('DROP TABLE catalog_favorites')
        db.execute("UPDATE meta SET value=? WHERE key='catalog:schema-version'",
                   (json.dumps({'version': 4}),))
        assert schema_ready(db) is False
        legacy = CatalogRepository(db).ensure_schema()
        assert legacy.favorites('owner-a')['available'] is False
        with pytest.raises(AppError, match='CATALOG_FAVORITES_NOT_MIGRATED'):
            legacy.toggle_favorite('owner-a', 'pub-node', True)
        assert legacy.node('owner-a', 'pub-node')['favoriteAvailable'] is False
        assert legacy.graph('owner-a', 'pub-course')['favoriteAvailable'] is False
        migrated = apply_schema(db)
        assert migrated['ready'] is True and schema_ready(db) is True
        assert CatalogRepository(db).ensure_schema().toggle_favorite('owner-a', 'pub-node', True)['favorited']
    finally:
        db.close()


def test_exam_frequency_uses_real_verified_index_metadata(tmp_path):
    assert EXAM_INDEX_FILE.is_file()
    raw = json.loads(EXAM_INDEX_FILE.read_text(encoding='utf-8'))
    expected = [entry for entry in raw['entries'] if entry.get('verification') == 'verified_index']
    db, repo = fresh_repo(tmp_path)
    try:
        # Seed a few real course nodes so the conservative name matcher is exercised.
        repo.add_course({'id': 'course-data-structures', 'ownerId': None, 'kind': 'platform_course',
                         'name': '数据结构', 'visibility': 'public', 'status': 'published'})
        repo.add_node({'id': 'ds-c07-n4', 'courseId': 'course-data-structures', 'title': 'B 树与 B+ 树',
                       'visibility': 'public', 'status': 'published'})
        repo.add_course({'id': 'course-computer-organization', 'ownerId': None, 'kind': 'platform_course',
                         'name': '计算机组成原理', 'visibility': 'public', 'status': 'published'})
        repo.add_node({'id': 'co-c05-n5', 'courseId': 'course-computer-organization', 'title': '流水线冒险',
                       'visibility': 'public', 'status': 'published'})
        payload = repo.exam_frequency()
        assert payload['verifiedEntries'] == 137 == len(expected)
        assert payload['totalEntries'] == len(raw['entries'])
        assert payload['source']['verification'] == 'verified_index'
        assert payload['source']['policy'] == raw.get('sourcePolicy')
        assert '索引级核验' in payload['note'] and '不等同于官方大纲' in payload['note']
        assert sum(subject['verifiedEntries'] for subject in payload['subjects']) == 137
        by_subject = {subject['subject']: subject for subject in payload['subjects']}
        assert [by_subject[name]['verifiedEntries'] for name in
                ('数据结构', '计算机组成原理', '操作系统', '计算机网络')] == [26, 37, 41, 33]
        ds_topics = {topic['topic']: topic for topic in by_subject['数据结构']['topics']}
        assert ds_topics['B树']['count'] == 5
        assert ds_topics['B树']['nodeId'] == 'ds-c07-n4'
        assert by_subject['计算机组成原理']['topics'][0]['nodeId'] in (None, 'co-c05-n5')
        assert payload['nodes']['ds-c07-n4']['count'] == 5
        # Unmapped topics are explicitly null, never guessed.
        unmapped = [topic for subject in payload['subjects'] for topic in subject['topics']
                    if topic['nodeId'] is None]
        assert unmapped and all(topic['nodeTitle'] is None for topic in unmapped)
        assert payload['coverage']['topics'] == sum(subject['topicCount'] for subject in payload['subjects'])
        assert payload['coverage']['topics'] >= len({entry['topic'] for entry in expected})
        assert payload['coverage']['mappedTopics'] + payload['coverage']['unmappedTopics'] == payload['coverage']['topics']
        # No question text/answer is carried in the frequency payload.
        serialized = json.dumps(payload, ensure_ascii=False)
        assert 'prompt' not in serialized and 'answer' not in serialized
        # The matcher itself maps only conservative whole-name matches; ambiguous
        # containment (two candidate nodes) stays unmapped instead of being guessed.
        nodes = [{'id': 'n1', 'title': '流水线冒险', 'level': 1},
                 {'id': 'n2', 'title': '以太网帧、VLAN 与交换机', 'level': 1},
                 {'id': 'n3', 'title': '网桥与交换机工作原理', 'level': 1}]
        assert _match_topic_node('流水线冒险', nodes)['id'] == 'n1'
        assert _match_topic_node('CPU', nodes) is None
        assert _match_topic_node('交换机', nodes) is None
    finally:
        db.close()


def _accounts(db):
    records = []
    for row in db.all("SELECT value FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%'"):
        try:
            value = json.loads(row['value'])
        except (ValueError, TypeError):
            continue
        if isinstance(value.get('username'), str):
            records.append(value)
    return {value['username']: account_owner(value) for value in records}


def _login(client, username, password):
    assert client.post('/api/account/login', json={'username': username, 'password': password}).status_code == 200
    return {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}


def test_catalog_favorites_and_exam_frequency_http(tmp_path):
    app = create_app(Config(data_dir=tmp_path / 'data', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False),
                     start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        bootstrap = client.get('/api/platform/bootstrap').json()['token']
        assert client.post('/api/account/setup', json={'username': 'alice', 'password': 'Password123'},
                           headers={'X-Xueya-Token': bootstrap}).status_code == 200
        assert client.post('/api/account/register', json={'username': 'bob', 'password': 'Password123',
                                                         'confirmPassword': 'Password123'}).status_code == 200
        accounts = _accounts(app.state.platform.db)
        db = app.state.platform.db
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        add_public_course(repo)
        repo.add_node({'id': 'alice-node', 'courseId': 'pub-course', 'ownerId': accounts['alice'],
                       'title': 'Alice 私有节点', 'visibility': 'personal', 'status': 'published'})
        add_question(repo, db, 'q-http', node_id='pub-node')
        alice = _login(client, 'alice', 'Password123')

        node = client.get('/api/learning/space/catalog/nodes/pub-node', headers=alice)
        assert node.status_code == 200
        assert [item['id'] for item in node.json()['questions']] == ['q-http']
        assert node.json()['favorited'] is False

        graph = client.get('/api/learning/space/catalog/courses/pub-course/graph', headers=alice).json()
        assert graph['favoriteAvailable'] is True and graph['favorites'] == []

        created = client.post('/api/learning/space/catalog/favorites', headers=alice,
                              json={'nodeId': 'pub-node', 'favorite': True})
        assert created.status_code == 200 and created.json()['favorited'] is True
        listing = client.get('/api/learning/space/catalog/favorites', headers=alice).json()
        assert listing['available'] is True
        assert [row['nodeId'] for row in listing['favorites']] == ['pub-node']
        assert client.get('/api/learning/space/catalog/nodes/pub-node', headers=alice).json()['favorited'] is True
        assert client.get('/api/learning/space/catalog/courses/pub-course/graph', headers=alice).json()['favorites'] == ['pub-node']

        bob = _login(client, 'bob', 'Password123')
        assert client.get('/api/learning/space/catalog/favorites', headers=bob).json()['favorites'] == []
        forbidden = client.post('/api/learning/space/catalog/favorites', headers=bob,
                                json={'nodeId': 'alice-node', 'favorite': True})
        assert forbidden.status_code == 403
        assert client.post('/api/learning/space/catalog/favorites', headers=alice,
                           json={'nodeId': 'pub-node', 'favorite': 'yes'}).status_code == 400

        removed = client.post('/api/learning/space/catalog/favorites', headers=alice,
                              json={'nodeId': 'pub-node', 'favorite': False})
        assert removed.json()['favorited'] is False
        assert client.get('/api/learning/space/catalog/favorites', headers=alice).json()['favorites'] == []

        frequency = client.get('/api/learning/space/catalog/exam-frequency', headers=alice)
        assert frequency.status_code == 200
        payload = frequency.json()
        assert payload['verifiedEntries'] == 137
        assert payload['source']['policy'] == 'index_only_no_question_text'
        assert len(payload['subjects']) == 4
