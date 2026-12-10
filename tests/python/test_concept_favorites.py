import asyncio
from fastapi.testclient import TestClient
from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.common import Scope
from backend.xueya.config import Config


def drain(app):
    async def run():
        p = app.state.platform
        p.jobs.stopped = False
        for _ in range(500):
            await p.jobs.tick()
            if not p.db.one("SELECT id FROM jobs WHERE status IN ('queued','running')"):
                return
            await asyncio.sleep(.01)
        raise AssertionError('Parsing did not finish')
    asyncio.run(run())


def concept_nodes(client):
    graph = client.get('/api/learning/space/course-graph').json()
    return [n for n in graph['nodes'] if n['kind'] == 'concept'], graph


def test_favorite_toggle_listing_availability_and_isolation(tmp_path, http_root):
    app = create_app(Config(root=http_root, data_dir=tmp_path/'data', api_key='',
        preserve_legacy_data=True, auto_import_demo=False), start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        client.post('/api/account/register', json={'username': 'alice', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        client.headers['X-Xueya-Token'] = client.get('/api/platform/bootstrap').json()['token']
        imported = client.post('/api/platform/library/text', json={'courseId': 'course-default',
            'title': 'linear-list', 'chapter': '线性表', 'idempotencyKey': 'favorites-import',
            'text': '# 线性表\n\n## LL01 顺序表\n\n连续存储。\n\n## LL02 链表\n\n链式存储。\n\n## LL03 循环链表\n\n首尾相接。'})
        assert imported.status_code == 200, imported.text
        drain(app)
        favorites = '/api/learning/space/favorites'
        # 1. A fresh account has no favorites.
        assert client.get(favorites).json()['favorites'] == []
        nodes, graph = concept_nodes(client)
        assert [n['label'] for n in nodes] == ['顺序表', '链表', '循环链表']
        node = nodes[0]
        document_id = node['references'][0]['documentId']
        assert document_id in {d['id'] for d in graph['documents']}
        # 2. Favoriting records the server-side graph fields, not client input.
        on = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                   'nodeId': node['id'], 'favorite': True}).json()
        assert on['favorite'] and on['favorite']['label'] == node['label']
        assert on['favorite']['available'] is True
        assert on['favorite']['themePath'] == node.get('themePath', [])
        listed = client.get(favorites).json()['favorites']
        assert len(listed) == 1
        assert listed[0]['id'] == on['favorite']['id'] and listed[0]['available'] is True
        assert listed[0]['label'] == '顺序表' and listed[0]['materialTitle'] == '线性表'
        # themePath is a pass-through of whatever the current graph attaches
        # (absent until theme layers land, non-empty afterwards).
        assert listed[0]['themePath'] == node.get('themePath', []) and listed[0]['nodeId'] == node['id']
        # 3. Re-favoriting the same node keeps one record with the same id.
        again = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                       'nodeId': node['id']}).json()
        assert len(again['favorites']) == 1 and again['favorites'][0]['id'] == listed[0]['id']
        assert len(client.get(favorites).json()['favorites']) == 1
        # 4. Un-favoriting clears the record and stays idempotent.
        off = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                     'nodeId': node['id'], 'favorite': False}).json()
        assert off['favorite'] is None and off['favorites'] == []
        repeat = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                        'nodeId': node['id'], 'favorite': False})
        assert repeat.status_code == 200 and repeat.json()['favorites'] == []
        # 5. Unknown node or document targets are rejected without writing.
        for body in ({'courseId': 'course-default', 'documentId': document_id, 'nodeId': 'outline-missing'},
                     {'courseId': 'course-default', 'documentId': 'material-missing', 'nodeId': node['id']}):
            rejected = client.post(favorites+'/toggle', json=body)
            assert rejected.status_code != 200
            assert rejected.json()['error'] == 'FAVORITE_TARGET_NOT_ACCESSIBLE'
        assert client.get(favorites).json()['favorites'] == []
        # 6. Archiving the source document invalidates live availability.
        restored = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                           'nodeId': node['id'], 'favorite': True})
        assert restored.status_code == 200, restored.text
        p = app.state.platform
        owner = account_owner({'username': 'alice'})
        scope = Scope(user_id=owner, course_id='course-default')
        raw = next(d for d in p.repo.all(scope, 'document') if d['name'] == 'linear-list.md')
        p.repo.put(scope, 'document', raw['id'], {**raw, 'archived': True}, raw['version'])
        assert not concept_nodes(client)[0]
        stale = client.get(favorites).json()['favorites']
        assert len(stale) == 1 and stale[0]['available'] is False
        blocked = client.post(favorites+'/toggle', json={'courseId': 'course-default', 'documentId': document_id,
                                                         'nodeId': node['id'], 'favorite': True})
        assert blocked.status_code != 200
        assert blocked.json()['error'] == 'FAVORITE_TARGET_NOT_ACCESSIBLE'
        # No model was used anywhere in this flow.
        assert not p.db.one('SELECT id FROM invocations')
        # 7. Another account never sees alice's favorites.
        client.post('/api/account/register', json={'username': 'bob', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        assert client.get(favorites).json()['favorites'] == []


def test_favorite_rejects_invalid_identifiers_and_flag(tmp_path, http_root):
    app = create_app(Config(root=http_root, data_dir=tmp_path/'data', api_key='',
        preserve_legacy_data=True, auto_import_demo=False), start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        client.post('/api/account/register', json={'username': 'alice', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        client.headers['X-Xueya-Token'] = client.get('/api/platform/bootstrap').json()['token']
        toggle = '/api/learning/space/favorites/toggle'
        invalid_flag = client.post(toggle, json={'courseId': 'course-default', 'documentId': 'material-x',
                                                 'nodeId': 'outline-x', 'favorite': 'yes'})
        assert invalid_flag.status_code != 200
        assert invalid_flag.json()['error'] == 'INVALID_FAVORITE'
        for body in ({'courseId': '', 'documentId': 'material-x', 'nodeId': 'outline-x'},
                     {'documentId': 'material-x', 'nodeId': 'outline-x'},
                     {'courseId': 'course-default', 'documentId': 'material-x', 'nodeId': 7}):
            invalid_id = client.post(toggle, json=body)
            assert invalid_id.status_code != 200
            assert invalid_id.json()['error'] == 'INVALID_ID'
        assert client.get('/api/learning/space/favorites').json()['favorites'] == []
