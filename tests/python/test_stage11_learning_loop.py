"""Stage 11 · R6 learning loop: real attempts -> unified review -> weak points -> retry -> links.

No paid model call is made. Every wrong/mastered number asserted here comes from a
real attempt row written by the genuine code paths:

* course attempts go through CatalogRepository.submit_attempt (deterministic grading),
* exam408 attempts go through a running paper + CatalogExamService.save_answers/submit,
* questions are published through the R1 v2 publication gate, then one is quarantined,
* the legacy wrong book is written through the real PracticeState event store and is
  merged by questionId,
* personal links and retry queues go through LearningLoopService idempotent writes.

The HTTP test calls install_learning_loop(app) manually, mirroring the single line the
lead will add to create_app (app.py itself is never modified by this task).
"""
import hashlib
import json
import time
import types
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.xueya.account_scope import account_owner
from backend.xueya.app import create_app
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.catalog_exam import CatalogExamService
from backend.xueya.common import AppError, Scope, dumps, utc_now
from backend.xueya.config import Config
from backend.xueya.database import Database
from backend.xueya.learning_loop import CORRECTION_NOTE, LearningLoopService, install_learning_loop
from backend.xueya.practice_state import PracticeState
from backend.xueya.repository import Repository

OPTIONS = ['A. 选项甲', 'B. 选项乙', 'C. 选项丙', 'D. 选项丁']
API = '/api/learning/space/catalog/learning-loop'


# --------------------------------------------------------------------- fixtures
def add_account(db, username):
    record = {'username': username, 'salt': '00' * 16, 'hash': 'test-only', 'iterations': 600000}
    db.execute('INSERT INTO meta(key,value) VALUES(?,?)',
               ('account-v2:' + hashlib.sha256(username.encode()).hexdigest(), dumps(record)))
    return account_owner(record)


def add_single(repo, question_id, node_id, *, scene='course', subject='数据结构', review='approved',
               visibility='public_fixed', owner=None, answer=0):
    repo.add_question({
        'id': question_id, 'type': 'single', 'prompt': '题目 ' + question_id + '：以下叙述正确的是（ ）。',
        'options': list(OPTIONS), 'answer': answer, 'explanation': '解析 ' + question_id + '：正确答案依据。',
        'subject': subject, 'topic': '测试考点', 'difficulty': '中等',
        'visibility': visibility, 'ownerId': owner, 'scene': scene, 'sourceType': 'ai_original',
        'reviewStatus': review, 'licenseStatus': 'original' if review == 'approved' else 'unknown',
        'knowledge': [{'nodeId': node_id, 'role': 'primary'}] if node_id else []})


def add_short(repo, question_id, node_id, *, points=10, subject='操作系统'):
    parts = [{'id': 'p1', 'label': '小问一', 'points': points // 2, 'reference': '参考解答一'},
             {'id': 'p2', 'label': '小问二', 'points': points - points // 2, 'reference': '参考解答二'}]
    repo.add_question({'id': question_id, 'type': 'short', 'prompt': '综合题 ' + question_id + '：说明原理并计算。',
                       'parts': parts, 'answer': '参考答案 ' + question_id, 'explanation': '参考解析 ' + question_id,
                       'subject': subject, 'topic': '测试考点', 'difficulty': '中等',
                       'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'ai_original',
                       'reviewStatus': 'approved', 'licenseStatus': 'original',
                       'knowledge': [{'nodeId': node_id, 'role': 'primary'}]})


def publish_all(repo):
    repo.set_audit_gate('qa-v2.0')
    for row in repo.db.all('SELECT question_id,version,content_hash FROM question_versions'):
        repo.publish_question(row['question_id'], row['version'], row['content_hash'], 'audit-test:' + row['question_id'])


def seed_catalog(db, alice, bob):
    """Public course/nodes/questions plus one personal node for each account."""
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    repo.add_course({'id': 'c1', 'name': '数据结构', 'visibility': 'public', 'status': 'published'})
    for node_id, title in (('c1-n1', '树与二叉树'), ('c1-n2', '排序与查找'), ('c1-n3', '未练节点')):
        repo.add_node({'id': node_id, 'courseId': 'c1', 'title': title, 'level': 1,
                       'status': 'published', 'visibility': 'public'})
    repo.add_node({'id': 'c1-p-alice', 'courseId': 'c1', 'ownerId': alice, 'title': 'Alice 私有扩展',
                   'level': 2, 'status': 'published', 'visibility': 'personal'})
    repo.add_node({'id': 'c1-p-bob', 'courseId': 'c1', 'ownerId': bob, 'title': 'Bob 私有扩展',
                   'level': 2, 'status': 'published', 'visibility': 'personal'})
    repo.add_course({'id': 'c-personal', 'ownerId': alice, 'kind': 'personal_material',
                     'name': 'Alice 私人课', 'visibility': 'personal', 'status': 'draft'})
    repo.add_node({'id': 'cp-n1', 'courseId': 'c-personal', 'ownerId': alice, 'title': '私人课节点',
                   'level': 1, 'status': 'draft', 'visibility': 'public'})
    add_single(repo, 'q-ok', 'c1-n1')
    add_single(repo, 'q-wrong', 'c1-n1', answer=0)
    add_single(repo, 'q-multi', 'c1-n1')
    add_single(repo, 'q-unlearned', 'c1-n3')
    add_single(repo, 'q-unpublished', 'c1-n1', review='unreviewed')
    add_single(repo, 'q-exam', 'c1-n2', scene='exam408', subject='操作系统')
    add_single(repo, 'q-quarantine', 'c1-n2', scene='exam408', subject='操作系统')
    add_single(repo, 'q-both', 'c1-n2')
    add_short(repo, 'q-short', 'c1-n2')
    add_single(repo, 'q-personal', None, visibility='personal', owner=alice)
    add_single(repo, 'q-personal-bob', None, visibility='personal', owner=bob)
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


def _single_body(question_id, prompt='题'):
    return {'id': question_id, 'type': 'single', 'prompt': prompt + ' ' + question_id, 'options': list(OPTIONS)}


def _short_body(question_id, points=10):
    return {'id': question_id, 'type': 'short', 'prompt': '综合题 ' + question_id,
            'parts': [{'id': 'p1', 'label': '小问一', 'points': points // 2},
                      {'id': 'p2', 'label': '小问二', 'points': points - points // 2}]}


def _short_rubric(points=10):
    return [{'id': 'p1', 'label': '小问一', 'points': points // 2, 'reference': '参考解答一'},
            {'id': 'p2', 'label': '小问二', 'points': points - points // 2, 'reference': '参考解答二'}]


def submit_course_attempts(repo, owner):
    """Real deterministic course attempts: correct, wrong, and a wrong->correct retry."""
    repo.submit_attempt(owner, {'questionId': 'q-ok', 'scene': 'course', 'answer': 0, 'operationId': 'op-ok'})
    repo.submit_attempt(owner, {'questionId': 'q-wrong', 'scene': 'course', 'answer': 1, 'operationId': 'op-wrong'})
    repo.submit_attempt(owner, {'questionId': 'q-multi', 'scene': 'course', 'answer': 1, 'operationId': 'op-multi-1'})
    repo.submit_attempt(owner, {'questionId': 'q-multi', 'scene': 'course', 'answer': 0, 'operationId': 'op-multi-2'})
    repo.submit_attempt(owner, {'questionId': 'q-both', 'scene': 'course', 'answer': 1, 'operationId': 'op-both-course'})


def submit_exam_attempts(db, owner):
    """Real exam408 attempts: three wrong singles plus one unanswered short -> pending."""
    _insert_paper(db, owner, 'paper-exam', [
        ('q-exam', _single_body('q-exam'), 0, None, 2.0),
        ('q-quarantine', _single_body('q-quarantine'), 0, None, 2.0),
        ('q-both', _single_body('q-both'), 0, None, 2.0),
        ('q-short', _short_body('q-short'), '参考答案', _short_rubric(), 10.0)])
    service = CatalogExamService(db)
    service.save_answers(owner, 'paper-exam', {'q-exam': 1, 'q-quarantine': 1, 'q-both': 1})
    service.submit(owner, 'paper-exam')
    return service


def quarantine_history(repo, db):
    """Mirror the R1 flow: a question is answered while published, then quarantined."""
    question = repo.question_row('q-quarantine')
    repo.quarantine_question('q-quarantine', question['version'], question['content_hash'], 'audit-r1:q-quarantine')
    db.execute('INSERT INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,'
               'qtype,verdict,failure_reasons_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               ('audit-r1:q-quarantine', 'q-quarantine', question['version'], question['content_hash'], 'qa-v2.0',
                'exam408', '操作系统', 'single', 'quarantined',
                dumps(['独立求解与标准答案不一致，已隔离']), utc_now()))


def write_legacy_practice_book(db, account_id='alice'):
    """Write the old wrong book through the real PracticeState event store."""
    host = types.SimpleNamespace(db=db, repo=Repository(db))
    state = PracticeState(host)
    state.accept(account_id, [
        {'opId': 'legacy-op-wrong', 'kind': 'answer', 'questionId': 'q-wrong',
         'payload': {'result': 'wrong', 'questionType': 'single'}},
        {'opId': 'legacy-op-h100', 'kind': 'mark-wrong', 'questionId': 'h100-01',
         'payload': {'questionType': 'code'}},
        {'opId': 'legacy-op-h101', 'kind': 'mark-wrong', 'questionId': 'h100-02',
         'payload': {'questionType': 'code'}},
        {'opId': 'legacy-op-conquer', 'kind': 'conquer', 'questionId': 'h100-02', 'payload': {}},
        # Offline concurrent op: PracticeState gives the concurrent choice a lawful
        # deterministic status first, so a wrong question can be mastered this way.
        {'opId': 'legacy-op-h103-wrong', 'kind': 'answer', 'questionId': 'h100-03',
         'payload': {'result': 'wrong', 'questionType': 'code'}},
        {'opId': 'legacy-op-h103-master', 'kind': 'master', 'questionId': 'h100-03', 'payload': {},
         'clientTs': (datetime.now(timezone.utc) + timedelta(seconds=20)).isoformat(
             timespec='milliseconds').replace('+00:00', 'Z')}])
    return state


def build_world(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    alice, bob = add_account(db, 'alice'), add_account(db, 'bob')
    repo = seed_catalog(db, alice, bob)
    submit_course_attempts(repo, alice)
    submit_exam_attempts(db, alice)
    quarantine_history(repo, db)
    write_legacy_practice_book(db)
    return {'db': db, 'repo': repo, 'alice': alice, 'bob': bob,
            'service': LearningLoopService(db)}


@pytest.fixture
def world(tmp_path):
    value = build_world(tmp_path)
    try:
        yield value
    finally:
        value['db'].close()


# ---------------------------------------------------------- authoritative review
def test_review_uses_latest_attempt_scene_dimension_and_dedupes(world):
    service, alice = world['service'], world['alice']
    review = service.review(alice)
    entries = {item['questionId']: item for item in review['questions']}

    # 3 catalog wrong questions in exam408, 2 in course (q-both in both) + 1 legacy-only old-book record.
    assert review['counts']['all'] == 5
    assert review['counts']['course'] == 2
    assert review['counts']['exam408'] == 3
    assert review['counts']['legacy'] == 1
    assert review['counts']['legacyMerged'] == 1
    assert review['counts']['quarantined'] == 1
    # Same question wrong in two scenes appears once in "all", once per scene.
    assert set(entries) == {'q-wrong', 'q-both', 'q-exam', 'q-quarantine', 'h100-01'}
    assert entries['q-both']['scenes'] == ['course', 'exam408']
    assert entries['q-both']['attemptCount'] == 2
    # Latest attempt is authoritative: q-multi was wrong then corrected -> not wrong.
    assert 'q-multi' not in entries
    assert 'q-ok' not in entries
    # Pending/unanswered exam question is not evidence of a wrong answer.
    assert 'q-short' not in entries
    assert review['attempts']['unresolvedLatest'] == 1
    assert review['attempts']['total'] == 9
    assert review['attempts']['byScene']['course'] == {'attempts': 5, 'questions': 4}
    assert review['attempts']['byScene']['exam408'] == {'attempts': 4, 'questions': 4}
    # Scene filter never double counts.
    assert {item['questionId'] for item in service.review(alice, scene='course')['questions']} == {'q-wrong', 'q-both'}
    assert {item['questionId'] for item in service.review(alice, scene='exam408')['questions']} == {
        'q-exam', 'q-quarantine', 'q-both'}
    with pytest.raises(AppError) as error:
        service.review(alice, scene='unknown')
    assert error.value.code == 'INVALID_SCENE'
    # Published wrong question shows the real answer/explanation; not active -> visible.
    assert entries['q-wrong']['answer'] == 0
    assert entries['q-wrong']['explanation']
    # Another owner sees nothing.
    assert world['service'].review(world['bob'])['counts']['all'] == 0


def test_revised_question_keeps_history_but_uses_current_published_version(world):
    db, repo, service, alice = world['db'], world['repo'], world['service'], world['alice']
    add_single(repo, 'q-revised', 'c1-n1')
    current = repo.question_row('q-revised')
    repo.publish_question('q-revised', current['version'], current['content_hash'], 'audit-revised-v1')
    repo.submit_attempt(alice, {'questionId': 'q-revised', 'scene': 'course', 'answer': 1,
                               'operationId': 'op-revised-v1'})
    revision = {'id': 'q-revised', 'version': 2, 'type': 'single',
                'prompt': '修订后的题目 q-revised：上一版答案与解析已纠正，请重新选择。',
                'options': list(OPTIONS), 'answer': 0, 'explanation': '修订解析：正确答案依据已纠正。',
                'subject': '数据结构', 'topic': '测试考点', 'difficulty': '中等',
                'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'ai_original',
                'reviewStatus': 'approved', 'licenseStatus': 'original',
                'knowledge': [{'nodeId': 'c1-n1', 'role': 'primary'}]}
    repo.replace_question_version(revision)
    published = repo.question_row('q-revised')
    repo.publish_question('q-revised', published['version'], published['content_hash'], 'audit-revised-v2')
    entry = next(item for item in service.review(alice)['questions'] if item['questionId'] == 'q-revised')
    assert entry['attemptedVersion'] == 1 and entry['currentVersion'] == 2
    assert entry['contentChanged'] is True
    assert entry['revisionNote']
    assert entry['retryable'] is True
    # The stale attempt is history; the current published version supplies the answer.
    assert entry['answer'] == 0 and entry['prompt'] == revision['prompt']
    retry = service.retry(alice, {'questionIds': ['q-revised'], 'operationId': 'op-retry-revised'})
    assert retry['count'] == 1 and retry['questions'][0]['version'] == 2


def test_quarantined_history_keeps_correction_marker_but_no_answer(world):
    service, alice = world['service'], world['alice']
    entry = next(item for item in service.review(alice)['questions'] if item['questionId'] == 'q-quarantine')
    assert entry['quarantined'] is True
    assert entry['retryable'] is False
    assert entry['questionAvailable'] is True
    assert entry['publicationStatus'] == 'quarantined'
    assert entry['correctionNote'] == CORRECTION_NOTE
    assert entry['quarantine']['verdict'] == 'quarantined'
    assert entry['quarantine']['failureReasons'] == ['独立求解与标准答案不一致，已隔离']
    # Historical attempt preserved.
    assert entry['lastAttempt']['score'] == 0 and entry['lastAttempt']['maxScore'] == 2
    assert entry['attemptCount'] == 1
    # Answer never reopened for a quarantined question.
    assert 'answer' not in entry and 'explanation' not in entry
    assert entry['prompt']
    # Retry skips it, never revives it.
    retry = service.retry(alice, {'questionIds': ['q-quarantine'], 'operationId': 'op-retry-quarantine'})
    assert retry['count'] == 0
    assert retry['skipped'] == [{'questionId': 'q-quarantine', 'reason': 'QUESTION_QUARANTINED'}]


def test_summary_numbers_come_from_real_attempts(world):
    summary = world['service'].summary(world['alice'])['summary']
    assert summary['attempts']['total'] == 9
    assert summary['latestAttempts'] == 7
    assert summary['wrongQuestions'] == 4
    assert summary['reviewPending'] == 3
    assert summary['masteredNodes'] == 0
    assert summary['learnedNodes'] == 2
    assert summary['unlearnedNodes'] == 1
    assert summary['quarantinedHistorical'] == 1
    assert summary['legacyMerged'] == 1
    assert summary['unresolvedAttempts'] == 1
    assert summary['coursesWithEvidence'] == 1
    assert summary['subjectsWithEvidence'] == 2
    assert summary['sceneCounts'] == {'all': 5, 'course': 2, 'exam408': 3, 'legacy': 1}
    # A fresh account has zero evidence, not invented progress.
    cold = world['service'].summary(world['bob'])['summary']
    assert cold['attempts']['total'] == 0
    assert cold['wrongQuestions'] == 0
    assert cold['masteredNodes'] == 0
    assert cold['learnedNodes'] == 0


def test_weak_points_only_aggregate_real_evidence(world):
    points = world['service'].weak_points(world['alice'])
    course = next(item for item in points['courses'] if item['courseId'] == 'c1')
    nodes = {node['nodeId']: node for node in course['nodes']}
    assert nodes['c1-n1']['wrongCount'] == 2
    assert nodes['c1-n1']['status'] == 'weak'
    assert nodes['c1-n1']['lastWrongAt']
    assert nodes['c1-n2']['wrongCount'] == 3
    assert nodes['c1-n2']['status'] == 'weak'
    # Never-practiced node is explicit and gives no percentage.
    assert nodes['c1-n3']['status'] == 'unlearned'
    assert nodes['c1-n3']['attempted'] == 0
    assert nodes['c1-n3']['accuracy'] is None
    # Nodes without any linked question are not shipped as fake progress.
    assert 'c1-p-alice' not in nodes
    assert points['totals']['unlearnedNodes'] == 1
    assert points['totals']['weakNodes'] == 2


def test_mastery_matches_repository_numbers_and_marks_unlearned(world):
    service, repo, alice = world['service'], world['repo'], world['alice']
    base = next(course for course in repo.mastery(alice)['courses'] if course['courseId'] == 'c1')
    payload = service.mastery(alice)
    course = next(item for item in payload['courses'] if item['courseId'] == 'c1')
    for key in ('questionCount', 'attempted', 'mastered', 'accuracy'):
        assert course[key] == base[key]
    nodes = {node['nodeId']: node for node in course['nodes']}
    assert nodes['c1-n3']['status'] == 'unlearned' and nodes['c1-n3']['accuracy'] is None
    # Quarantined question is not visible therefore cannot be counted as learned.
    subject = next(item for item in payload['subjects'] if item['subject'] == '操作系统')
    assert subject['questionCount'] == 2
    assert subject['attempted'] == 2
    assert subject['mastered'] == 0
    # Bob (other account) sees only unlearned public nodes, no borrowed evidence.
    bob_course = next(item for item in service.mastery(world['bob'])['courses'] if item['courseId'] == 'c1')
    assert bob_course['attempted'] == 0 and bob_course['mastered'] == 0
    assert all(node['status'] == 'unlearned' for node in bob_course['nodes'])


# ----------------------------------------------------------------- retry queue
def test_retry_is_idempotent_public_only_and_owner_scoped(world):
    service, alice, bob = world['service'], world['alice'], world['bob']
    result = service.retry(alice, {'questionIds': ['q-wrong', 'q-personal', 'q-unpublished', 'does-not-exist'],
                                   'operationId': 'op-retry-1'})
    assert result['count'] == 2
    assert {item['questionId'] for item in result['questions']} == {'q-wrong', 'q-personal'}
    assert result['skipped'] == [{'questionId': 'q-unpublished', 'reason': 'QUESTION_UNAVAILABLE'},
                                 {'questionId': 'does-not-exist', 'reason': 'QUESTION_NOT_FOUND'}]
    for item in result['questions']:
        assert item['answerIncluded'] is False
        assert item['prompt'] and 'answer' not in item and 'explanation' not in item
        assert all('reference' not in part for part in (item['parts'] or []))
    text = json.dumps(result['questions'], ensure_ascii=False)
    assert '"answer"' not in text and '"reference"' not in text and '正确答案依据' not in text
    # Same operation replays the recorded result.
    replay = service.retry(alice, {'questionIds': ['q-wrong', 'q-personal', 'q-unpublished', 'does-not-exist'],
                                   'operationId': 'op-retry-1'})
    assert replay['replayed'] is True and replay['count'] == 2
    record = service.retry_record(alice, 'op-retry-1')
    assert record['questionIds'] == ['q-wrong', 'q-personal', 'q-unpublished', 'does-not-exist']
    # Different payload under the same operation id is a conflict.
    with pytest.raises(AppError) as error:
        service.retry(alice, {'questionIds': ['q-ok'], 'operationId': 'op-retry-1'})
    assert error.value.code == 'IDEMPOTENCY_CONFLICT'
    # Bob cannot see Alice's personal question and cannot reuse her operation record.
    bob_result = service.retry(bob, {'questionIds': ['q-personal'], 'operationId': 'op-retry-bob'})
    assert bob_result['count'] == 0
    assert bob_result['skipped'] == [{'questionId': 'q-personal', 'reason': 'QUESTION_UNAVAILABLE'}]
    assert bob_result['questions'] == []
    with pytest.raises(AppError) as missing:
        service.retry_record(bob, 'op-retry-1')
    assert missing.value.code == 'RETRY_NOT_FOUND'
    # Audit evidence is stored and queryable.
    events = service.evidence(alice)['events']
    assert any(event['action'] == 'retry-prepared' for event in events)


def test_running_exam_hides_answers_and_skips_retry(world):
    db, service, alice = world['db'], world['service'], world['alice']
    # A running catalog paper containing q-wrong (answer must stay hidden).
    _insert_paper(db, alice, 'paper-running', [('q-wrong', _single_body('q-wrong'), 0, None, 2.0)])
    # A running legacy exam session containing q-exam (stage-01 boundary).
    repository = Repository(db)
    repository.ensure_course('space:alice', {'id': 'learning-space', 'name': 'AI学习空间'})
    repository.put(Scope(user_id='space:alice', course_id='learning-space'), 'artifact', 'legacy-running-exam',
                   {'id': 'legacy-running-exam', 'kind': 'exam-session', 'account': 'alice', 'status': 'running',
                    'deadline': 9999999999, 'minutes': 30, 'questions': [{'id': 'q-exam'}]})
    entries = {item['questionId']: item for item in service.review(alice)['questions']}
    assert entries['q-wrong']['answerHidden'] is True and 'answer' not in entries['q-wrong']
    assert entries['q-wrong']['retryable'] is False
    assert entries['q-exam']['answerHidden'] is True and 'answer' not in entries['q-exam']
    # A non-exam wrong question keeps its answer.
    assert 'answer' in entries['q-both']
    retry = service.retry(alice, {'questionIds': ['q-wrong', 'q-exam', 'q-both'], 'operationId': 'op-retry-active'})
    assert [item['questionId'] for item in retry['questions']] == ['q-both']
    assert {item['questionId']: item['reason'] for item in retry['skipped']} == {
        'q-wrong': 'ACTIVE_EXAM_QUESTION', 'q-exam': 'ACTIVE_EXAM_QUESTION'}
    assert service.summary(alice)['summary']['activeExamQuestions'] >= 2


def test_legacy_practice_book_merges_by_question_id(world):
    service, alice = world['service'], world['alice']
    review = service.review(alice)
    entries = {item['questionId']: item for item in review['questions']}
    # Aligned record: catalog attempt + old wrong-book entry on the same questionId.
    merged = entries['q-wrong']
    assert 'legacy-practice-book' in merged['sources']
    assert merged['sources'] == ['catalog-attempts', 'legacy-practice-book']
    assert merged['legacy']['legacyEventKey'] == 'practice:alice'
    assert merged['legacy']['wrongCount'] == 1
    # Old id without a catalog question is preserved, not silently deleted.
    legacy = entries['h100-01']
    assert legacy['legacyOnly'] is True
    assert legacy['questionAvailable'] is False
    assert legacy['retryable'] is False
    assert legacy['prompt']
    assert legacy['sources'] == ['legacy-practice-book']
    # A resolved old-book question (conquered) is not wrong any more.
    assert 'h100-02' not in entries
    # Offline concurrent choice parity with PracticeState.derive.
    snapshot = write_legacy_practice_book(world['db'])
    assert snapshot.derive('alice')['statuses']['h100-03']['status'] in ('pending', 'mastered')
    assert 'h100-03' not in entries
    assert review['legacy']['records'] == 2
    assert review['legacy']['accountId'] == 'alice'
    # The old book never inflates catalog mastery.
    course = next(item for item in service.mastery(alice)['courses'] if item['courseId'] == 'c1')
    assert course['questionCount'] == 7


# --------------------------------------------------------------- personal links
def test_personal_link_permissions_idempotency_and_audit(world):
    service, alice, bob, db = world['service'], world['alice'], world['bob'], world['db']
    linked = service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                          'operationId': 'op-link-1'})
    assert linked['created'] is True
    assert linked['link']['personalNodeId'] == 'c1-p-alice'
    assert linked['link']['publicNodeId'] == 'c1-n1'
    replay = service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                          'operationId': 'op-link-1'})
    assert replay['replayed'] is True
    # Same pair under another operation is idempotent, not a duplicate.
    again = service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                          'operationId': 'op-link-2'})
    assert again['created'] is False
    links = service.personal_links(alice)
    assert links['count'] == 1
    assert links['links'][0]['publicAvailable'] is True
    assert len(links['history']) == 2
    # Cross-account negatives.
    with pytest.raises(AppError) as forbidden:
        service.link_personal(bob, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                    'operationId': 'op-bob-steal'})
    assert forbidden.value.code == 'NODE_FORBIDDEN'
    with pytest.raises(AppError) as unlink_forbidden:
        service.unlink_personal(bob, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                      'operationId': 'op-bob-unlink'})
    assert unlink_forbidden.value.code == 'NODE_FORBIDDEN'
    with pytest.raises(AppError) as banned:
        service.link_personal(bob, {'personalNodeId': 'c1-p-bob', 'publicNodeId': 'c1-p-alice',
                                    'operationId': 'op-bob-target'})
    assert banned.value.code in ('NODE_FORBIDDEN', 'PUBLIC_NODE_REQUIRED')
    assert service.personal_links(bob)['count'] == 0
    # A public node of a personal course is not a public link target.
    with pytest.raises(AppError) as private_course:
        service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'cp-n1',
                                      'operationId': 'op-link-private-course'})
    assert private_course.value.code == 'PUBLIC_NODE_REQUIRED'
    # Missing public node is a 404-style code; linking a node to itself is rejected.
    with pytest.raises(AppError) as missing:
        service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'no-such-node',
                                      'operationId': 'op-link-missing'})
    assert missing.value.code == 'NODE_NOT_FOUND'
    with pytest.raises(AppError) as same:
        service.link_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-p-alice',
                                      'operationId': 'op-link-same'})
    assert same.value.code in ('NODE_FORBIDDEN', 'PUBLIC_NODE_REQUIRED', 'INVALID_LINK_TARGET')
    # Unlink keeps the personal node and records evidence; replay is idempotent.
    removed = service.unlink_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                             'operationId': 'op-unlink-1'})
    assert removed['unlinkedCount'] == 1
    assert service.personal_links(alice)['count'] == 0
    replay_unlink = service.unlink_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                                    'operationId': 'op-unlink-1'})
    assert replay_unlink['replayed'] is True
    again_unlink = service.unlink_personal(alice, {'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                                   'operationId': 'op-unlink-2'})
    assert again_unlink['unlinkedCount'] == 0
    assert db.one("SELECT COUNT(*) n FROM knowledge_nodes WHERE id='c1-p-alice'")['n'] == 1
    history = service.personal_links(alice)['history']
    assert {event['action'] for event in history} >= {'personal-link', 'personal-unlink'}


# ------------------------------------------------------------------------- HTTP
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


def test_http_install_auth_isolation_links_and_retry(tmp_path):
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
        # The lead will add one install line; the module must work with manual install.
        assert install_learning_loop(app) is app
        alice = _login(client, 'alice', 'Password123')
        # Real catalog attempt through the existing HTTP surface.
        created = client.post('/api/learning/space/catalog/attempts', headers=alice,
                              json={'questionId': 'q-wrong', 'scene': 'course', 'answer': 1,
                                    'operationId': 'http-op-wrong'})
        assert created.status_code == 200
        # Auth: missing token and missing session are both rejected.
        assert client.get(API + '/summary').status_code in (401, 403)
        client.cookies.clear()
        assert client.get(API + '/summary', headers=alice).status_code == 401
        # Owner scope: Alice sees her evidence, Bob sees his own zero state.
        alice = _login(client, 'alice', 'Password123')
        summary = client.get(API + '/summary', headers=alice).json()
        assert summary['ok'] is True
        assert summary['summary']['attempts']['total'] == 1
        assert summary['summary']['wrongQuestions'] == 1
        bob = _login(client, 'bob', 'Password123')
        bob_summary = client.get(API + '/summary', headers=bob).json()
        assert bob_summary['summary']['attempts']['total'] == 0
        assert bob_summary['summary']['masteredNodes'] == 0
        assert client.get(API + '/review', headers=bob).json()['count'] == 0
        bob_overview = client.get(API + '/review?overview=1', headers=bob).json()
        assert bob_overview['count'] == 0
        assert bob_overview['overview']['summary']['summary'] == bob_summary['summary']
        alice = _login(client, 'alice', 'Password123')
        review = client.get(API + '/review', headers=alice).json()
        assert review['count'] == 1 and review['questions'][0]['questionId'] == 'q-wrong'
        assert review['questions'][0]['answer'] == 0
        overview = client.get(API + '/review?overview=1', headers=alice).json()
        assert overview['questions'] == review['questions']
        assert overview['overview']['summary']['summary'] == summary['summary']
        for name, endpoint in [('weak', '/weak-points'), ('mastery', '/mastery')]:
            separate = client.get(API + endpoint, headers=alice).json()
            assert overview['overview'][name] == {key: value for key, value in separate.items() if key != 'ok'}
        # Retry: public body only, idempotent, never crosses owners.
        retry = client.post(API + '/retry', headers=alice,
                            json={'questionIds': ['q-wrong', 'q-personal'], 'operationId': 'http-retry-1',
                                  'ownerId': owners['bob']})
        assert retry.status_code == 200
        payload = retry.json()
        assert payload['count'] == 2
        for item in payload['questions']:
            assert 'answer' not in item and 'explanation' not in item
            assert all('reference' not in part for part in (item['parts'] or []))
        assert '"answer"' not in json.dumps(payload['questions'], ensure_ascii=False)
        replay = client.post(API + '/retry', headers=alice,
                             json={'questionIds': ['q-wrong', 'q-personal'], 'operationId': 'http-retry-1'})
        assert replay.json()['replayed'] is True
        conflict = client.post(API + '/retry', headers=alice,
                               json={'questionIds': ['q-ok'], 'operationId': 'http-retry-1'})
        assert conflict.status_code == 409 and conflict.json()['error'] == 'IDEMPOTENCY_CONFLICT'
        bob = _login(client, 'bob', 'Password123')
        assert client.get(API + '/retry/http-retry-1', headers=bob).status_code == 404
        bob_retry = client.post(API + '/retry', headers=bob,
                                json={'questionIds': ['q-personal'], 'operationId': 'bob-retry-1'}).json()
        assert bob_retry['count'] == 0 and bob_retry['questions'] == []
        # Personal link: owner-only, 403/404 negatives, evidence stored.
        alice = _login(client, 'alice', 'Password123')
        linked = client.post(API + '/personal/links', headers=alice,
                             json={'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                   'operationId': 'http-link-1'})
        assert linked.status_code == 200 and linked.json()['created'] is True
        bob = _login(client, 'bob', 'Password123')
        stolen = client.post(API + '/personal/links', headers=bob,
                             json={'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                   'operationId': 'http-bob-link'})
        assert stolen.status_code == 403
        assert client.post(API + '/personal/links/unlink', headers=bob,
                           json={'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                 'operationId': 'http-bob-unlink'}).status_code == 403
        assert client.get(API + '/personal/links', headers=bob).json()['count'] == 0
        alice = _login(client, 'alice', 'Password123')
        alice_links = client.get(API + '/personal/links', headers=alice).json()
        assert alice_links['count'] == 1
        assert alice_links['links'][0]['personalNodeId'] == 'c1-p-alice'
        evidence = client.get(API + '/evidence', headers=alice).json()
        actions = {event['action'] for event in evidence['events']}
        assert {'retry-prepared', 'personal-link'} <= actions
        removed = client.post(API + '/personal/links/unlink', headers=alice,
                              json={'personalNodeId': 'c1-p-alice', 'publicNodeId': 'c1-n1',
                                    'operationId': 'http-unlink-1'})
        assert removed.status_code == 200 and removed.json()['unlinkedCount'] == 1
        assert client.get(API + '/personal/links', headers=alice).json()['count'] == 0
        # Running exam boundary also applies to the new endpoints.
        _insert_paper(db, owners['alice'], 'paper-http-running',
                      [('q-wrong', _single_body('q-wrong'), 0, None, 2.0)])
        hidden = client.get(API + '/review', headers=alice).json()['questions'][0]
        assert hidden['answerHidden'] is True and 'answer' not in hidden
        skipped = client.post(API + '/retry', headers=alice,
                              json={'questionIds': ['q-wrong'], 'operationId': 'http-retry-active'}).json()
        assert skipped['count'] == 0
        assert skipped['skipped'] == [{'questionId': 'q-wrong', 'reason': 'ACTIVE_EXAM_QUESTION'}]
        # Catalog routes stay untouched (no accidental shadowing by the inserted routes).
        assert client.get('/api/learning/space/catalog/review', headers=alice).status_code == 200
