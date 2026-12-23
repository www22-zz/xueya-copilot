"""408 review loop: diagnose, variants, plan and variant-driven mastery."""
import json

from fastapi.testclient import TestClient

from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.config import Config

BASE = '/api/learning/space/catalog'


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


def _seed(db, owner_bob):
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    common = {'type': 'single', 'prompt': '考点题', 'options': ['A', 'B', 'C', 'D'], 'explanation': '解析',
              'sourceType': 'authored', 'reviewStatus': 'approved', 'licenseStatus': 'original',
              'visibility': 'public_fixed', 'scene': 'exam408', 'topic': '数据结构', 'difficulty': '基础'}
    for qid, answer, node in [('rev-q1', 0, 'node-a'), ('rev-q2', 1, 'node-a'), ('rev-q3', 2, 'node-a'),
                              ('rev-q4', 0, 'node-b')]:
        repo.add_question({**common, 'id': qid, 'answer': answer, 'knowledge': [{'nodeId': node}]})
    repo.add_question({**common, 'id': 'rev-q5', 'answer': 0, 'reviewStatus': 'unreviewed',
                       'knowledge': [{'nodeId': 'node-a'}]})
    repo.add_question({**common, 'id': 'rev-q6', 'answer': 0, 'scene': 'course',
                       'knowledge': [{'nodeId': 'node-a'}]})
    repo.add_question({**common, 'id': 'rev-q7', 'answer': 0, 'visibility': 'personal', 'ownerId': owner_bob,
                       'knowledge': [{'nodeId': 'node-a'}]})



def test_review_diagnose_variants_plan_and_parent_stage(tmp_path):
    app = _setup_app(tmp_path)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        bootstrap = client.get('/api/platform/bootstrap').json()['token']
        assert client.post('/api/account/setup', json={'username': 'alice', 'password': 'Password123'},
                           headers={'X-Xueya-Token': bootstrap}).status_code == 200
        assert client.post('/api/account/register', json={'username': 'bob', 'password': 'Password123',
                                                          'confirmPassword': 'Password123'}).status_code == 200
        accounts = _accounts(app.state.platform.db)
        _seed(app.state.platform.db, accounts['bob'])
        alice = _login(client, 'alice', 'Password123')

        # A wrong answer opens a 2-day review stage.
        created = client.post(BASE + '/attempts', headers=alice,
                              json={'questionId': 'rev-q1', 'questionVersion': 1, 'scene': 'exam408',
                                    'answer': 1, 'operationId': 'rev-op-1'})
        assert created.status_code == 200
        attempt = created.json()['attempt']
        assert attempt['score'] == 0 and attempt['evidence']['reviewStage'] == 0

        # Variants stay within node + scene, hide unreviewed/private/other-node candidates.
        variants = client.get(BASE + '/review/variants', headers=alice, params={'questionId': 'rev-q1'}).json()
        assert [item['questionId'] for item in variants['variants']] == ['rev-q2', 'rev-q3']
        assert variants['nodeId'] == 'node-a'
        excluded = client.get(BASE + '/review/variants', headers=alice,
                              params={'questionId': 'rev-q1', 'exclude': 'rev-q2'}).json()
        assert [item['questionId'] for item in excluded['variants']] == ['rev-q3']
        assert client.get(BASE + '/review/variants', headers=alice,
                          params={'questionId': 'rev-q7'}).status_code == 403

        plan = client.get(BASE + '/review/plan', headers=alice).json()
        item = next(row for row in plan['questions'] if row['questionId'] == 'rev-q1')
        assert item['stage'] == 0 and item['dueDays'] == 2 and item['status'] == 'scheduled'
        assert item['diagnosed'] is False and item['dueAt']

        # Only the attempt owner can diagnose; invalid causes are rejected.
        _login(client, 'bob', 'Password123')
        assert client.post(BASE + '/review/diagnose', headers=alice,
                           json={'attemptId': attempt['id'], 'cause': 'concept'}).status_code == 403
        alice = _login(client, 'alice', 'Password123')
        bad = client.post(BASE + '/review/diagnose', headers=alice,
                          json={'attemptId': attempt['id'], 'cause': 'unknown'})
        assert bad.status_code == 400 and bad.json()['error'] == 'INVALID_REVIEW_CAUSE'
        diagnosed = client.post(BASE + '/review/diagnose', headers=alice,
                                json={'attemptId': attempt['id'], 'cause': 'concept', 'note': '概念混淆'})
        assert diagnosed.status_code == 200
        diagnosis = diagnosed.json()['attempt']['evidence']['diagnosis']
        assert diagnosis['cause'] == 'concept' and diagnosis['note'] == '概念混淆'

        plan = client.get(BASE + '/review/plan', headers=alice).json()
        item = next(row for row in plan['questions'] if row['questionId'] == 'rev-q1')
        assert item['diagnosed'] is True and item['cause'] == 'concept' and item['causeNote'] == '概念混淆'

        # A wrong variant must not advance the parent's review stage.
        wrong_variant = client.post(BASE + '/attempts', headers=alice,
                                    json={'questionId': 'rev-q3', 'questionVersion': 1, 'scene': 'exam408',
                                          'answer': 0, 'operationId': 'rev-var-wrong',
                                          'reviewParentQuestionId': 'rev-q1'})
        assert wrong_variant.status_code == 200
        assert wrong_variant.json()['attempt']['evidence']['reviewStage'] == 0
        plan = client.get(BASE + '/review/plan', headers=alice).json()
        item = next(row for row in plan['questions'] if row['questionId'] == 'rev-q1')
        assert item['stage'] == 0

        # A correct variant moves the parent to stage 1 (3-day interval).
        right_variant = client.post(BASE + '/attempts', headers=alice,
                                    json={'questionId': 'rev-q2', 'questionVersion': 1, 'scene': 'exam408',
                                          'answer': 1, 'operationId': 'rev-var-right',
                                          'reviewParentQuestionId': 'rev-q1'})
        assert right_variant.status_code == 200 and right_variant.json()['attempt']['score'] == 1
        plan = client.get(BASE + '/review/plan', headers=alice).json()
        item = next(row for row in plan['questions'] if row['questionId'] == 'rev-q1')
        assert item['stage'] == 1 and item['dueDays'] == 3 and item['status'] == 'scheduled'

        # Answering the parent correctly on its next review marks it mastered.
        mastered = client.post(BASE + '/attempts', headers=alice,
                               json={'questionId': 'rev-q1', 'questionVersion': 1, 'scene': 'exam408',
                                     'answer': 0, 'reviewStage': 2, 'operationId': 'rev-master'})
        assert mastered.status_code == 200 and mastered.json()['attempt']['score'] == 1
        plan = client.get(BASE + '/review/plan', headers=alice).json()
        assert mastered.json()['attempt']['evidence']['reviewStage'] == 2
        assert all(row['questionId'] != 'rev-q1' for row in plan['questions'])
