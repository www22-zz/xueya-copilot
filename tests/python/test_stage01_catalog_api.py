"""Stage 01 · catalog HTTP permissions, attempt isolation and exam answer boundary."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.common import Scope, dumps, utc_now
from backend.xueya.config import Config
from backend.xueya.repository import Repository


def _setup_app(tmp_path):
    app = create_app(Config(data_dir=tmp_path / 'data', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False),
                     start_jobs=False)
    return app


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


def _seed(db, alice, bob):
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    repo.add_course({'id': 'pub-course', 'ownerId': None, 'kind': 'platform_course', 'name': '公开课',
                     'visibility': 'public', 'status': 'published'})
    repo.add_course({'id': 'alice-course', 'ownerId': alice, 'kind': 'personal_material', 'name': 'Alice 资料',
                     'visibility': 'personal', 'status': 'draft'})
    repo.add_course({'id': 'bob-course', 'ownerId': bob, 'kind': 'personal_material', 'name': 'Bob 资料',
                     'visibility': 'personal', 'status': 'draft'})
    repo.add_question({'id': 'pub-q', 'type': 'single', 'prompt': '公开题', 'options': ['A', 'B'], 'answer': 0,
                       'explanation': '解析', 'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'authored',
                       'reviewStatus': 'approved', 'licenseStatus': 'original'})
    repo.add_question({'id': 'unreviewed-q', 'type': 'single', 'prompt': '未审核公共题', 'options': ['A', 'B'], 'answer': 0,
                       'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'authored'})
    repo.add_question({'id': 'legacy-q', 'type': 'single', 'prompt': '遗留兼容题', 'options': ['A', 'B'], 'answer': 0,
                       'visibility': 'legacy_compat', 'scene': 'course', 'sourceType': 'legacy',
                       'reviewStatus': 'approved', 'licenseStatus': 'original'})
    repo.add_question({'id': 'alice-q', 'type': 'single', 'prompt': 'Alice 私人题', 'options': ['A', 'B'], 'answer': 1,
                       'visibility': 'personal', 'ownerId': alice, 'scene': 'course', 'sourceType': 'authored'})
    repo.add_question({'id': 'candidate-q', 'type': 'single', 'prompt': '候选题', 'options': ['A', 'B'], 'answer': 1,
                       'visibility': 'candidate', 'scene': 'course', 'sourceType': 'authored'})
    # Personal extension node under a public course: visible to its owner only.
    repo.add_node({'id': 'alice-personal-node', 'courseId': 'pub-course', 'ownerId': alice, 'title': 'Alice 私有扩展',
                   'visibility': 'personal', 'status': 'published'})
    repo.add_node({'id': 'public-node', 'courseId': 'pub-course', 'title': '公共节点',
                   'visibility': 'public', 'status': 'published'})
    db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
               ('alice-paper', None, 'legacy_program', None, alice, 'running', 2, 30, 'hash', '{}', utc_now(), utc_now()))
    db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
               ('alice-paper', 0, 'pub-q', 1, 1, dumps({'id': 'pub-q', 'prompt': '公开题', 'options': ['A', 'B']})))
    db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
               ('alice-paper', 'pub-q', dumps(0), None))
    # Legacy running exam artifact used by the current exam path and the AI boundary.
    repository = Repository(db)
    repository.ensure_course('space:alice', {'id': 'learning-space', 'name': 'AI学习空间'})
    space = Scope(user_id='space:alice', course_id='learning-space')
    repository.put(space, 'artifact', 'legacy-running-exam', {
        'id': 'legacy-running-exam', 'kind': 'exam-session', 'account': 'alice', 'status': 'running',
        'deadline': 9999999999, 'minutes': 30, 'questions': [{'id': 'h100-01', 'type': 'code', 'prompt': '两数之和'}]})


def test_catalog_two_account_permissions_attempts_and_exam_boundary(tmp_path):
    app = _setup_app(tmp_path)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        bootstrap = client.get('/api/platform/bootstrap').json()['token']
        setup = client.post('/api/account/setup', json={'username': 'alice', 'password': 'Password123'},
                            headers={'X-Xueya-Token': bootstrap})
        assert setup.status_code == 200
        register = client.post('/api/account/register', json={'username': 'bob', 'password': 'Password123',
                                                             'confirmPassword': 'Password123'})
        assert register.status_code == 200
        accounts = _accounts(app.state.platform.db)
        assert set(accounts) == {'alice', 'bob'}
        _seed(app.state.platform.db, accounts['alice'], accounts['bob'])
        alice = _login(client, 'alice', 'Password123')

        # Anonymous access is rejected when an account is configured.
        client.cookies.clear()
        assert client.get('/api/learning/space/catalog/courses').status_code == 401
        alice = _login(client, 'alice', 'Password123')

        courses = client.get('/api/learning/space/catalog/courses', headers=alice).json()['courses']
        ids = {row['id'] for row in courses}
        assert {'pub-course', 'alice-course'} <= ids and 'bob-course' not in ids
        assert next(row for row in courses if row['id'] == 'pub-course')['published'] is True
        assert client.get('/api/learning/space/catalog/courses/alice-course', headers=alice).status_code == 200

        # Candidate questions are invisible to everyone through the catalog API.
        assert client.get('/api/learning/space/catalog/questions/candidate-q', headers=alice).status_code == 403
        assert client.get('/api/learning/space/catalog/questions/unreviewed-q', headers=alice).status_code == 403
        assert client.get('/api/learning/space/catalog/questions/legacy-q', headers=alice).status_code == 403
        assert client.get('/api/learning/space/catalog/questions/alice-q', headers=alice).status_code == 200
        # Personal extension nodes are not exposed in a public course to other users.
        graph_a = client.get('/api/learning/space/catalog/courses/pub-course/graph', headers=alice).json()
        assert {n['id'] for n in graph_a['nodes']} == {'public-node', 'alice-personal-node'}
        shelf = client.get('/api/learning/space/catalog/courses?summary=1', headers=alice).json()['courses']
        book = next(row for row in shelf if row['id'] == 'pub-course')['shelfSummary']
        progress = client.get('/api/learning/space/catalog/courses/pub-course/progress', headers=alice).json()
        assert book == {'chapters': sum(n['level'] == 0 for n in graph_a['nodes']),
                        'nodes': sum(n['level'] > 0 for n in graph_a['nodes']),
                        'attempted': progress['attempted'], 'questions': progress['questionCount']}
        assert 'bob-course' not in {row['id'] for row in shelf}
        batch_a = client.get('/api/learning/space/catalog/nodes', headers=alice,
                             params=[('id', 'public-node'), ('id', 'alice-personal-node')]).json()['results']
        for node_id in batch_a:
            single = client.get('/api/learning/space/catalog/nodes/' + node_id, headers=alice).json()
            assert batch_a[node_id] == single

        # Attempt isolation and deterministic grading after submit (as Alice).
        created = client.post('/api/learning/space/catalog/attempts', headers=alice,
                              json={'questionId': 'pub-q', 'scene': 'course', 'answer': 0, 'operationId': 'op-a'})
        assert created.status_code == 200
        attempt = created.json()['attempt']
        assert attempt['grading_status'] == 'graded' and attempt['score'] == 1
        assert client.get('/api/learning/space/catalog/attempts/' + attempt['id'], headers=alice).status_code == 200
        # Idempotent replay returns the same attempt without a second row.
        replay = client.post('/api/learning/space/catalog/attempts', headers=alice,
                             json={'questionId': 'pub-q', 'scene': 'course', 'answer': 0, 'operationId': 'op-a'})
        assert replay.json()['attempt']['id'] == attempt['id']
        assert app.state.platform.db.one("SELECT COUNT(*) n FROM attempts WHERE owner_id=?", (accounts['alice'],))['n'] == 1

        # Bob cannot read Alice's course, question, attempt or paper.
        bob = _login(client, 'bob', 'Password123')
        assert client.get('/api/learning/space/catalog/courses/alice-course', headers=bob).status_code == 403
        assert client.get('/api/learning/space/catalog/questions/alice-q', headers=bob).status_code == 403
        assert client.get('/api/learning/space/catalog/papers/alice-paper', headers=bob).status_code == 403
        assert client.get('/api/learning/space/catalog/attempts/' + attempt['id'], headers=bob).status_code == 403
        graph_b = client.get('/api/learning/space/catalog/courses/pub-course/graph', headers=bob).json()
        assert {n['id'] for n in graph_b['nodes']} == {'public-node'}
        assert client.get('/api/learning/space/catalog/nodes/alice-personal-node', headers=bob).status_code == 403
        batch_b = client.get('/api/learning/space/catalog/nodes', headers=bob,
                             params=[('id', 'public-node'), ('id', 'alice-personal-node')]).json()['results']
        assert batch_b['public-node']['ok'] is True
        assert batch_b['alice-personal-node'] == {'ok': False, 'error': 'NODE_FORBIDDEN'}
        assert client.get('/api/learning/space/catalog/nodes', headers=bob,
                          params=[('id', 'public-node')] * 13).json()['error'] == 'INVALID_NODE_BATCH'

        # Attempt constraints: stale version, idempotency conflict and active-exam answers.
        alice = _login(client, 'alice', 'Password123')
        assert client.post('/api/learning/space/catalog/attempts', headers=alice,
                           json={'questionId': 'pub-q', 'questionVersion': 99, 'scene': 'course', 'answer': 0,
                                 'operationId': 'op-stale'}).status_code == 400
        conflict = client.post('/api/learning/space/catalog/attempts', headers=alice,
                               json={'questionId': 'pub-q', 'scene': 'course', 'answer': 1, 'operationId': 'op-a'})
        assert conflict.status_code == 409 and conflict.json()['error'] == 'IDEMPOTENCY_CONFLICT'
        # Make pub-q part of the active legacy exam; the catalog must refuse to reveal its answer.
        active = json.loads(app.state.platform.db.one("SELECT data FROM entities WHERE id='legacy-running-exam'")['data'])
        active['questions'].append({'id': 'pub-q', 'type': 'single', 'prompt': '公开题'})
        app.state.platform.db.execute("UPDATE entities SET data=? WHERE id='legacy-running-exam'", (dumps(active),))
        blocked_attempt = client.post('/api/learning/space/catalog/attempts', headers=alice,
                                      json={'questionId': 'pub-q', 'scene': 'course', 'answer': 0, 'operationId': 'op-exam'})
        assert blocked_attempt.status_code == 403 and blocked_attempt.json()['error'] == 'EXAM_ANSWER_FORBIDDEN'

        # Paper answers stay hidden while running, and appear only after submit.
        alice = _login(client, 'alice', 'Password123')
        running = client.get('/api/learning/space/catalog/papers/alice-paper', headers=alice).json()['paper']
        assert running['status'] == 'running' and running['answers'] == {}
        app.state.platform.db.execute("UPDATE papers SET status='submitted' WHERE id='alice-paper'")
        submitted = client.get('/api/learning/space/catalog/papers/alice-paper', headers=alice).json()['paper']
        assert submitted['answers']['pub-q']['answer'] == 0

        # Current-running-exam boundary: public bank answers are redacted and AI is blocked.
        bank = client.get('/api/practice/bank?source=workspace', headers=alice).json()
        by_id = {q['id']: q for q in bank['questions']}
        assert by_id['h100-01'].get('examAnswerRedacted') is True and 'explanation' not in by_id['h100-01']
        assert 'explanation' in by_id['h100-04'] and 'examAnswerRedacted' not in by_id['h100-04']
        blocked = client.post('/api/ai', json={'question': '帮我解题'}, headers=alice)
        assert blocked.status_code == 409 and blocked.json()['error'] == 'EXAM_AI_FORBIDDEN'
        # Expired/stale running records must not lock companion AI forever.
        row = app.state.platform.db.one("SELECT value FROM meta WHERE key='unused'")
        db = app.state.platform.db
        artifact = json.loads(db.one("SELECT data FROM entities WHERE id='legacy-running-exam'")['data'])
        artifact['deadline'] = 1
        db.execute("UPDATE entities SET data=? WHERE id='legacy-running-exam'", (dumps(artifact),))
        allowed = client.post('/api/ai', json={'question': '帮我解题'}, headers=alice)
        assert allowed.status_code != 409 and allowed.json().get('error') != 'EXAM_AI_FORBIDDEN'
