"""R6 gap fix · exam408 retry submits real attempts through the existing catalog path.

Gap (task-27): learning-loop/retry already returned public bodies for exam408 wrong
questions, but CatalogRepository.submit_attempt only accepted scene=course|algorithm,
so the R6 复练 submit button had to stay disabled for 408 questions.

This file asserts the minimal fix and that no protection was relaxed:

* exam408 questions accept real standalone attempts; the attempt keeps the question's
  own scene (exam408) and deterministic grading, so "latest attempt is authoritative"
  for the unified wrong book works exactly like course practice,
* visibility/publication gate, owner isolation, the running-paper answer boundary,
  the paper-attempt boundary, scene/version/answer-type validation and operationId
  idempotency are unchanged,
* end-to-end HTTP: a real paper submit produces a wrong exam408 attempt, retry returns
  a public body, POST /catalog/attempts writes the real exam408 attempt, and
  review/summary/weak-points refresh from server records,
* the built frontend sends the real question scene (exam408) instead of guessing
  course and no longer hard-disables the 复练 submit button.

No paid model call: only local SQLite + FastAPI TestClient.
"""
import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.catalog import ATTEMPT_SCENES, CatalogRepository, apply_schema
from backend.xueya.catalog_exam import CatalogExamService
from backend.xueya.common import AppError, Scope, dumps, utc_now
from backend.xueya.config import Config
from backend.xueya.database import Database
from backend.xueya.learning_loop import LearningLoopService
from backend.xueya.repository import Repository

OPTIONS = ['A. 选项甲', 'B. 选项乙', 'C. 选项丙', 'D. 选项丁']
API = '/api/learning/space/catalog/learning-loop'
ATTEMPTS = '/api/learning/space/catalog/attempts'


# --------------------------------------------------------------------- fixtures
def add_account(db, username):
    record = {'username': username, 'salt': '00' * 16, 'hash': 'test-only', 'iterations': 600000}
    db.execute('INSERT INTO meta(key,value) VALUES(?,?)',
               ('account-v2:' + hashlib.sha256(username.encode()).hexdigest(), dumps(record)))
    return account_owner(record)


def add_single(repo, question_id, node_id, *, scene='exam408', subject='操作系统', review='approved',
               visibility='public_fixed', owner=None, answer=0):
    repo.add_question({
        'id': question_id, 'type': 'single', 'prompt': '题目 ' + question_id + '：以下叙述正确的是（ ）。',
        'options': list(OPTIONS), 'answer': answer, 'explanation': '解析 ' + question_id + '：正确答案依据。',
        'subject': subject, 'topic': '测试考点', 'difficulty': '中等',
        'visibility': visibility, 'ownerId': owner, 'scene': scene, 'sourceType': 'ai_original',
        'reviewStatus': review, 'licenseStatus': 'original' if review == 'approved' else 'unknown',
        'knowledge': [{'nodeId': node_id, 'role': 'primary'}] if node_id else []})


def publish_all(repo):
    repo.set_audit_gate('qa-v2.0')
    for row in repo.db.all('SELECT question_id,version,content_hash FROM question_versions'):
        repo.publish_question(row['question_id'], row['version'], row['content_hash'],
                              'audit-test:' + row['question_id'])


def seed_catalog(db, alice, bob):
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    repo.add_course({'id': 'c1', 'name': '408 科目', 'visibility': 'public', 'status': 'published'})
    repo.add_node({'id': 'c1-n1', 'courseId': 'c1', 'title': '操作系统考点', 'level': 1,
                   'status': 'published', 'visibility': 'public'})
    add_single(repo, 'q-exam408', 'c1-n1')
    add_single(repo, 'q-exam408-wrong', 'c1-n1')
    add_single(repo, 'q-personal-bob', None, visibility='personal', owner=bob)
    add_single(repo, 'q-unpublished', 'c1-n1', review='unreviewed')
    add_single(repo, 'q-course', 'c1-n1', scene='course', subject='数据结构')
    publish_all(repo)
    return repo


def _insert_paper(db, owner, paper_id, items, *, running=True):
    """items: list of (questionId, body, answerJson, rubricJson, points)."""
    stamp, now = utc_now(), int(time.time())
    db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
               'snapshot_hash,source_ref,created_at,updated_at,started_at,deadline,revision) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (paper_id, None, 'legacy_program', None, owner, 'running' if running else 'ready',
                float(sum(item[4] for item in items)), 30, 'hash', '{}', stamp, stamp,
                now if running else None, now + 3600 if running else None, 1))
    for position, (question_id, body, answer, rubric, points) in enumerate(items, 1):
        db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
                   'VALUES(?,?,?,?,?,?)', (paper_id, position, question_id, 1, float(points), dumps(body)))
        db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                   (paper_id, question_id, dumps(answer), dumps(rubric) if rubric is not None else None))


def _single_body(question_id):
    return {'id': question_id, 'type': 'single', 'prompt': '题 ' + question_id, 'options': list(OPTIONS)}


def write_wrong_exam_attempt(db, owner, *, paper_id='paper-exam-e2e', question_id='q-exam408'):
    """Real exam path: running paper -> save wrong answer -> submit -> attempt scene=exam408."""
    _insert_paper(db, owner, paper_id, [(question_id, _single_body(question_id), 0, None, 2.0)])
    service = CatalogExamService(db)
    service.save_answers(owner, paper_id, {question_id: 1})
    service.submit(owner, paper_id)
    return service


@pytest.fixture
def world(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    alice, bob = add_account(db, 'alice'), add_account(db, 'bob')
    repo = seed_catalog(db, alice, bob)
    try:
        yield {'db': db, 'repo': repo, 'alice': alice, 'bob': bob, 'service': LearningLoopService(db)}
    finally:
        db.close()


# --------------------------------------------------------------- scene allowlist
def test_exam408_attempt_is_a_real_exam408_attempt(world):
    db, repo, alice, service = world['db'], world['repo'], world['alice'], world['service']
    assert 'exam408' in ATTEMPT_SCENES
    created = repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 1,
                                          'operationId': 'op-exam-wrong'})
    # The attempt is stored with the question's own scene: never smuggled in as course.
    assert created['scene'] == 'exam408'
    assert created['owner_id'] == alice
    assert created['question_id'] == 'q-exam408'
    assert created['paper_id'] is None
    assert created['grading_status'] == 'graded'
    assert created['score'] == 0 and created['max_score'] == 1
    row = db.one('SELECT owner_id,scene,paper_id,question_version,grading_status FROM attempts WHERE id=?',
                 (created['id'],))
    assert dict(row) == {'owner_id': alice, 'scene': 'exam408', 'paper_id': None,
                         'question_version': 1, 'grading_status': 'graded'}

    # The unified wrong book and retry queue see the real exam408 attempt.
    entry = next(item for item in service.review(alice)['questions'] if item['questionId'] == 'q-exam408')
    assert entry['scenes'] == ['exam408']
    assert entry['sceneStats']['exam408']['wrong'] is True
    assert entry['retryable'] is True
    retry = service.retry(alice, {'questionIds': ['q-exam408'], 'operationId': 'op-retry-exam408'})
    assert retry['count'] == 1
    assert retry['questions'][0]['scene'] == 'exam408'
    assert retry['questions'][0]['answerIncluded'] is False
    assert 'answer' not in retry['questions'][0]

    # A correct exam408 retry is authoritative: the wrong question really leaves the book.
    fixed = repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 0,
                                        'operationId': 'op-exam-fixed'})
    assert fixed['grading_status'] == 'graded' and fixed['score'] == 1 and fixed['max_score'] == 1
    assert service.review(alice)['count'] == 0
    summary = service.summary(alice)['summary']
    assert summary['attempts']['total'] == 2
    assert summary['wrongQuestions'] == 0
    assert summary['attempts']['byScene']['exam408'] == {'attempts': 2, 'questions': 1}


def test_exam408_attempt_validation_is_unchanged(world):
    repo, alice = world['repo'], world['alice']
    # Scene must match the question row; a course scene cannot write exam408 history.
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'course', 'answer': 0,
                                    'operationId': 'op-bad-scene'})
    assert error.value.code == 'INVALID_ATTEMPT_SCENE'
    # Missing scene falls back to the row's real scene (same as before the change).
    created = repo.submit_attempt(alice, {'questionId': 'q-exam408', 'answer': 0,
                                          'operationId': 'op-default-scene'})
    assert created['scene'] == 'exam408'
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-course', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'op-course-scene'})
    assert error.value.code == 'INVALID_ATTEMPT_SCENE'
    # Stale version / paperId / answer type / operationId are still rejected.
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 0,
                                    'questionVersion': 99, 'operationId': 'op-stale'})
    assert error.value.code == 'STALE_QUESTION_VERSION'
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 0,
                                    'paperId': 'paper-x', 'operationId': 'op-paper'})
    assert error.value.code == 'PAPER_ATTEMPT_NOT_ENABLED'
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 'A',
                                    'operationId': 'op-bad-answer'})
    assert error.value.code == 'INVALID_ANSWER'
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 0,
                                    'operationId': ''})
    assert error.value.code == 'INVALID_OPERATION_ID'


def test_exam408_attempt_keeps_visibility_publication_and_owner_rules(world):
    repo, alice, bob = world['repo'], world['alice'], world['bob']
    # Unpublished (review gate not passed) exam408 question stays forbidden.
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-unpublished', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'op-unpublished'})
    assert error.value.code == 'QUESTION_FORBIDDEN'
    # Another owner's personal exam408 question is invisible / not submittable.
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-personal-bob', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'op-steal-personal'})
    assert error.value.code == 'QUESTION_FORBIDDEN'
    # The owner can submit their own personal question; the attempt is owner-scoped.
    own = repo.submit_attempt(bob, {'questionId': 'q-personal-bob', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'op-own-personal'})
    assert own['owner_id'] == bob
    with pytest.raises(AppError) as error:
        repo.get_attempt(alice, own['id'])
    assert error.value.code == 'ATTEMPT_FORBIDDEN'
    assert world['service'].review(alice)['count'] == 0
    assert world['service'].review(bob)['count'] == 0  # correct answer -> mastered, not wrong
    # Personal questions are not part of the public 408 pool for another owner at all.
    assert repo.question_row('q-personal-bob') is not None


def test_running_exam_boundaries_still_block_exam408_attempts(world):
    db, repo, alice = world['db'], world['repo'], world['alice']
    # A real wrong exam408 attempt exists before the exam starts.
    wrong = repo.submit_attempt(alice, {'questionId': 'q-exam408-wrong', 'scene': 'exam408', 'answer': 1,
                                        'operationId': 'op-before-legacy-exam'})
    assert wrong['grading_status'] == 'graded' and wrong['score'] == 0

    # Legacy exam-session running boundary: the repository-level gate is unchanged.
    repository = Repository(db)
    repository.ensure_course('space:alice', {'id': 'learning-space', 'name': 'AI学习空间'})
    repository.put(Scope(user_id='space:alice', course_id='learning-space'), 'artifact',
                   'legacy-running-exam',
                   {'id': 'legacy-running-exam', 'kind': 'exam-session', 'account': 'alice',
                    'status': 'running', 'deadline': 9999999999, 'minutes': 30,
                    'questions': [{'id': 'q-exam408-wrong'}]})
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {'questionId': 'q-exam408-wrong', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'op-during-legacy-exam'})
    assert error.value.code == 'EXAM_ANSWER_FORBIDDEN'
    # The unified review hides the answer while that question is in a running exam.
    entry = next(item for item in world['service'].review(alice)['questions']
                 if item['questionId'] == 'q-exam408-wrong')
    assert entry['answerHidden'] is True and 'answer' not in entry and 'explanation' not in entry

    # Catalog running-paper boundary is enforced at the HTTP boundary before the
    # repository write (same pre-existing layering as course attempts); the shared
    # helper used by that gate still reports the live question.
    from backend.xueya.exam_state import catalog_active_question_ids
    _insert_paper(db, alice, 'paper-running-catalog',
                  [('q-exam408', _single_body('q-exam408'), 0, None, 2.0)])
    assert 'q-exam408' in catalog_active_question_ids(db, alice)
    assert 'q-exam408-wrong' not in catalog_active_question_ids(db, alice)


def test_exam408_operation_id_idempotency_and_owner_scoping(world):
    db, repo, alice, bob = world['db'], world['repo'], world['alice'], world['bob']
    body = {'questionId': 'q-exam408', 'scene': 'exam408', 'answer': 0, 'operationId': 'op-idem'}
    first = repo.submit_attempt(alice, dict(body))
    replay = repo.submit_attempt(alice, dict(body))
    assert replay['id'] == first['id']
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE owner_id=?', (alice,))['n'] == 1
    with pytest.raises(AppError) as error:
        repo.submit_attempt(alice, {**body, 'answer': 1})
    assert error.value.code == 'IDEMPOTENCY_CONFLICT'
    # The same operationId belongs to its owner; another owner gets an independent row.
    bob_attempt = repo.submit_attempt(bob, dict(body))
    assert bob_attempt['id'] != first['id'] and bob_attempt['owner_id'] == bob
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE owner_id=?', (bob,))['n'] == 1
    # Bob cannot reuse Alice's attempt record.
    with pytest.raises(AppError) as error:
        repo.get_attempt(bob, first['id'])
    assert error.value.code == 'ATTEMPT_FORBIDDEN'


# ------------------------------------------------------------------------ HTTP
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


def test_http_exam408_retry_then_real_attempt_updates_loop(tmp_path):
    app = create_app(Config(data_dir=tmp_path / 'data', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False),
                     start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        bootstrap = client.get('/api/platform/bootstrap').json()['token']
        assert client.post('/api/account/setup', json={'username': 'alice', 'password': 'Password123'},
                           headers={'X-Xueya-Token': bootstrap}).status_code == 200
        assert client.post('/api/account/register', json={'username': 'bob', 'password': 'Password123',
                                                         'confirmPassword': 'Password123'}).status_code == 200
        db = app.state.platform.db
        owners = _accounts(db)
        repo = seed_catalog(db, owners['alice'], owners['bob'])
        # The app already installs learning-loop when catalog_enabled (app.py wiring).
        alice = _login(client, 'alice', 'Password123')
        before = client.get(API + '/summary', headers=alice).json()['summary']
        assert before['attempts']['total'] == 0 and before['wrongQuestions'] == 0

        # Real exam paper submit -> a graded-wrong exam408 attempt exists.
        write_wrong_exam_attempt(db, owners['alice'])
        review = client.get(API + '/review?scene=exam408', headers=alice).json()
        assert review['counts']['exam408'] == 1 and review['count'] == 1
        item = review['questions'][0]
        assert item['questionId'] == 'q-exam408' and item['retryable'] is True
        assert item['scenes'] == ['exam408']
        assert item['answer'] == 0  # published + not in a running exam: the R6 rule is unchanged
        summary = client.get(API + '/summary', headers=alice).json()['summary']
        assert summary['attempts']['total'] == 1 and summary['wrongQuestions'] == 1
        weak = client.get(API + '/weak-points', headers=alice).json()
        node = next(node for course in weak['courses'] for node in course['nodes']
                    if node['nodeId'] == 'c1-n1')
        assert node['status'] == 'weak' and node['wrongCount'] == 1

        # Retry returns the public body only.
        retry = client.post(API + '/retry', headers=alice,
                            json={'questionIds': ['q-exam408'], 'operationId': 'http-retry-exam408'})
        assert retry.status_code == 200
        retry_payload = retry.json()
        assert retry_payload['count'] == 1
        retry_question = retry_payload['questions'][0]
        assert retry_question['scene'] == 'exam408'
        assert retry_payload['answerIncluded'] is False
        assert 'answer' not in retry_question and 'explanation' not in retry_question

        # The fixed path: POST /catalog/attempts with the real exam408 scene.
        body = {'questionId': 'q-exam408', 'questionVersion': retry_question['version'],
                'scene': 'exam408', 'answer': 0, 'operationId': 'http-attempt-exam408'}
        created = client.post(ATTEMPTS, headers=alice, json=body)
        assert created.status_code == 200, created.text
        attempt = created.json()['attempt']
        assert attempt['scene'] == 'exam408'
        assert attempt['owner_id'] == owners['alice']
        assert attempt['paper_id'] is None
        assert attempt['grading_status'] == 'graded'
        assert attempt['score'] == 1 and attempt['max_score'] == 1
        # Operation idempotency is unchanged on the HTTP path.
        replay = client.post(ATTEMPTS, headers=alice, json=body)
        assert replay.status_code == 200 and replay.json()['attempt']['id'] == attempt['id']

        # Review / summary / weak points refresh from the real attempt.
        after_review = client.get(API + '/review?scene=exam408', headers=alice).json()
        assert after_review['count'] == 0
        after = client.get(API + '/summary', headers=alice).json()['summary']
        assert after['attempts']['total'] == 2
        assert after['attempts']['byScene']['exam408'] == {'attempts': 2, 'questions': 1}
        assert after['wrongQuestions'] == 0
        assert after['reviewPending'] == 0
        after_weak = client.get(API + '/weak-points', headers=alice).json()
        node = next(node for course in after_weak['courses'] for node in course['nodes']
                    if node['nodeId'] == 'c1-n1')
        assert node['status'] == 'learning' and node['mastered'] == 1
        # Server-persisted: a later read is identical (no client-side illusion).
        assert client.get(API + '/review?scene=exam408', headers=alice).json()['count'] == 0

        # Owner isolation on the HTTP path: Bob sees his own zero state.
        bob = _login(client, 'bob', 'Password123')
        assert client.get(API + '/review', headers=bob).json()['count'] == 0
        assert client.get(API + '/summary', headers=bob).json()['summary']['attempts']['total'] == 0
        assert client.get(ATTEMPTS + '/' + attempt['id'], headers=bob).status_code == 403

        # Running-paper boundary still applies to exam408 attempts over HTTP.
        _insert_paper(db, owners['alice'], 'paper-http-running',
                      [('q-exam408-wrong', _single_body('q-exam408-wrong'), 0, None, 2.0)])
        alice = _login(client, 'alice', 'Password123')  # Bob's session cookie must not leak here.
        blocked = client.post(ATTEMPTS, headers=alice,
                              json={'questionId': 'q-exam408-wrong', 'scene': 'exam408', 'answer': 0,
                                    'operationId': 'http-attempt-active-exam'})
        assert blocked.status_code == 403
        assert blocked.json()['error'] == 'EXAM_ANSWER_FORBIDDEN'
        # Publication gate on the HTTP path is unchanged too.
        add_single(repo, 'q-http-unpublished', 'c1-n1', review='unreviewed')
        forbidden = client.post(ATTEMPTS, headers=alice,
                                json={'questionId': 'q-http-unpublished', 'scene': 'exam408', 'answer': 0,
                                      'operationId': 'http-attempt-unpublished'})
        assert forbidden.status_code == 403
        assert forbidden.json()['error'] == 'QUESTION_FORBIDDEN'
        # Existing course attempts still work exactly as before.
        course = client.post(ATTEMPTS, headers=alice,
                             json={'questionId': 'q-course', 'scene': 'course', 'answer': 0,
                                   'operationId': 'http-course-attempt'})
        assert course.status_code == 200 and course.json()['attempt']['scene'] == 'course'


# -------------------------------------------------------------------- frontend
def test_frontend_exam408_retry_submits_real_scene_and_is_not_hard_disabled():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / 'frontend' / 'js' / 'practice-view.js').read_text(encoding='utf-8')
    # The client keeps a single explicit scene allowlist that mirrors the server.
    assert "const LL_ATTEMPT_SCENES=['course','algorithm','exam408'];" in source
    assert 'function llSceneSubmittable(scene)' in source
    assert 'function llAttemptScene(scene)' in source
    # The submit request sends the question's real scene, no more course/algorithm guess.
    assert 'scene:llAttemptScene(question.scene)' in source
    assert "scene:(question.scene==='algorithm'?'algorithm':'course')" not in source
    # exam408 is submittable; the old hard-disabled warning is gone.
    assert 'const canSubmitScene=llSceneSubmittable(question.scene);' in source
    assert '只接受 course/algorithm 场景的作答' not in source
    # Server-side error codes gained clear user-facing text; no invented success path.
    for code in ('EXAM_ANSWER_FORBIDDEN', 'QUESTION_FORBIDDEN', 'INVALID_ATTEMPT_SCENE'):
        assert code + ':' in source
    # The refresh after a successful submit still triggers review/summary/weak-points.
    assert 'll.loaded=false;' in source and 'await llLoad(true);' in source
