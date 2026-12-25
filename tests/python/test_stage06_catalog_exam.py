"""Stage 06 · catalog standard exam: blueprint v2, timing, isolation and grading.

The synthetic pool mirrors the published-question gate (approved + original +
public_fixed) and the fixed blueprint v2 rubric points, so assembly, shortage
reporting, deadline settlement and scoring can be verified without any real API.
"""
import json
import threading
import types
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.xueya import catalog_exam
from backend.xueya.app import create_app
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.catalog_exam import CatalogExamService, ExamPoolShortage, load_blueprint
from backend.xueya.common import AppError, utc_now
from backend.xueya.config import Config
from backend.xueya.database import Database

SUBJECT_CODES = {'数据结构': 'ds', '计算机组成原理': 'co', '操作系统': 'os', '计算机网络': 'cn'}
SINGLE_COUNTS = {'数据结构': 11, '计算机组成原理': 11, '操作系统': 10, '计算机网络': 8}
SUBJECT_TOTALS = {'数据结构': 45, '计算机组成原理': 45, '操作系统': 35, '计算机网络': 25}
COMP_SLOTS = ((41, '数据结构', 13), (42, '数据结构', 10), (43, '计算机组成原理', 10),
              (44, '计算机组成原理', 13), (45, '操作系统', 8), (46, '操作系统', 7),
              (47, '计算机网络', 9))
SUBJECT_ORDER = ('数据结构', '计算机组成原理', '操作系统', '计算机网络')


def expected_layout():
    layout = []
    position = 1
    for subject in SUBJECT_ORDER:
        for _ in range(SINGLE_COUNTS[subject]):
            layout.append({'position': position, 'subject': subject, 'slotType': 'single',
                           'bodyType': 'single', 'points': 2})
            position += 1
    for slot_position, subject, points in COMP_SLOTS:
        layout.append({'position': slot_position, 'subject': subject, 'slotType': 'comprehensive',
                       'bodyType': 'short', 'points': points})
    return layout


def legacy_layout():
    """The retired 13/12/9/6 blueprint, kept only as a negative regression sample."""
    layout = []
    position = 1
    counts = {'数据结构': 13, '计算机组成原理': 12, '操作系统': 9, '计算机网络': 6}
    for subject in SUBJECT_ORDER:
        for _ in range(counts[subject]):
            layout.append({'position': position, 'subject': subject, 'type': 'single', 'points': 2})
            position += 1
    for index, subject in enumerate(('数据结构', '数据结构', '计算机组成原理', '计算机组成原理',
                                     '操作系统', '操作系统', '计算机网络')):
        layout.append({'position': 41 + index, 'subject': subject, 'type': 'comprehensive', 'points': 10})
    return layout


def split_points(points):
    half = points // 2
    return [half, points - half]


def add_single(repo, question_id, subject, *, answer=0, reviewed=True):
    value = {'id': question_id, 'type': 'single',
             'prompt': subject + ' 单选题 ' + question_id + '：以下叙述正确的是（ ）。',
             'options': ['A. 选项甲', 'B. 选项乙', 'C. 选项丙', 'D. 选项丁'],
             'answer': answer, 'explanation': '解析：' + question_id + ' 选项推导。',
             'subject': subject, 'topic': '测试考点', 'difficulty': '中等',
             'visibility': 'public_fixed', 'scene': 'exam408', 'sourceType': 'ai_original',
             'reviewStatus': 'approved' if reviewed else 'unreviewed',
             'licenseStatus': 'original' if reviewed else 'unknown'}
    repo.add_question(value)


def add_short(repo, question_id, subject, points, *, with_reference=True):
    first, second = split_points(points)
    parts = [
        {'id': 'p1', 'label': '小问一', 'points': first,
         'reference': ('参考解答一：' + question_id) if with_reference else ''},
        {'id': 'p2', 'label': '小问二', 'points': second,
         'reference': ('参考解答二：' + question_id) if with_reference else ''},
    ]
    repo.add_question({'id': question_id, 'type': 'short',
                       'prompt': subject + ' 综合题 ' + question_id + '：说明原理并计算（' + str(points) + ' 分）。',
                       'parts': parts, 'answer': '参考答案：' + question_id,
                       'explanation': '参考解析：' + question_id, 'subject': subject,
                       'topic': '测试考点', 'difficulty': '中等', 'visibility': 'public_fixed',
                       'scene': 'exam408', 'sourceType': 'ai_original',
                       'reviewStatus': 'approved', 'licenseStatus': 'original'})


def publish_all(repo):
    """Enable the R1 v2 audit gate and publish every seeded question version."""
    repo.set_audit_gate('qa-v2.0')
    for row in repo.db.all('SELECT question_id,version,content_hash FROM question_versions'):
        repo.publish_question(row['question_id'], row['version'], row['content_hash'],
                              'audit-test:' + row['question_id'])


def populate(repo, *, missing_slots=(), extra_singles=2, decoy_comps=True, publish=True):
    for subject in SUBJECT_ORDER:
        code = SUBJECT_CODES[subject]
        for index in range(SINGLE_COUNTS[subject] + extra_singles):
            add_single(repo, 'q-' + code + '-s%02d' % index, subject, answer=index % 4)
        for index in range(2):
            add_single(repo, 'q-' + code + '-unreviewed-%d' % index, subject, reviewed=False)
    for slot_index, (slot_position, subject, points) in enumerate(COMP_SLOTS):
        if slot_index in missing_slots:
            continue
        code = SUBJECT_CODES[subject]
        for index in range(2):
            add_short(repo, 'q-' + code + '-c%02d-%d' % (points, index), subject, points)
    if decoy_comps:
        for subject in SUBJECT_ORDER:
            add_short(repo, 'q-' + SUBJECT_CODES[subject] + '-c10-decoy', subject, 10)
    add_short(repo, 'q-ds-c13-noref', '数据结构', 13, with_reference=False)
    if publish:
        publish_all(repo)


def seed(tmp_path, **kwargs):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    populate(CatalogRepository(db).ensure_schema(), **kwargs)
    return db


@pytest.fixture
def db(tmp_path):
    database = seed(tmp_path)
    try:
        yield database
    finally:
        database.close()


@pytest.fixture
def service(db):
    return CatalogExamService(db)


def short_items(paper):
    return [item for item in paper['questions'] if item['body']['type'] in ('short', 'comprehensive')]


def rubric_map(db, paper_id):
    output = {}
    for row in db.all('SELECT question_id,rubric_json FROM paper_answers WHERE paper_id=?', (paper_id,)):
        output[row['question_id']] = json.loads(row['rubric_json']) if row['rubric_json'] else []
    return output


def answer_map(db, paper_id):
    output = {}
    for row in db.all('SELECT pq.question_id,pq.body_snapshot,pa.answer_json FROM paper_questions pq '
                      'JOIN paper_answers pa ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                      'WHERE pq.paper_id=? ORDER BY pq.position', (paper_id,)):
        body = json.loads(row['body_snapshot'])
        answer = json.loads(row['answer_json'])
        if body['type'] == 'single':
            output[row['question_id']] = answer
        else:
            output[row['question_id']] = {part['id']: '学生作答 ' + part['id'] for part in body['parts']}
    return output


def is_correct(db, paper_id, question_id, answer):
    row = db.one('SELECT answer_json FROM paper_answers WHERE paper_id=? AND question_id=?', (paper_id, question_id))
    return json.loads(row['answer_json']) == answer


def full_self_scores(paper):
    return {item['questionId']: item['points'] for item in short_items(paper)}


# --------------------------------------------------------------------- blueprint
def test_blueprint_v2_layout_is_fixed():
    blueprint = load_blueprint()
    assert blueprint['version'] == 2
    assert blueprint['id'] == 'blueprint-408-standard-v2'
    assert blueprint['questionCount'] == 47
    assert blueprint['totalScore'] == 150
    assert blueprint['durationMinutes'] == 180
    assert blueprint['scores'] == SUBJECT_TOTALS
    assert [blueprint['subjects'][subject]['single'] for subject in SUBJECT_ORDER] == [11, 11, 10, 8]
    assert [blueprint['subjects'][subject]['comprehensive'] for subject in SUBJECT_ORDER] == [2, 2, 2, 1]
    singles = [slot for slot in blueprint['slots'] if slot['type'] == 'single']
    comps = [slot for slot in blueprint['slots'] if slot['type'] == 'comprehensive']
    assert len(singles) == 40 and [slot['points'] for slot in singles] == [2] * 40
    assert [slot['points'] for slot in comps] == [13, 10, 10, 13, 8, 7, 9]
    assert sum(slot['points'] for slot in singles) == 80
    assert sum(slot['points'] for slot in comps) == 70
    assert [slot['subject'] for slot in blueprint['slots'][:40]] == (
        ['数据结构'] * 11 + ['计算机组成原理'] * 11 + ['操作系统'] * 10 + ['计算机网络'] * 8)
    layout = expected_layout()
    assert [(slot['position'], slot['subject'], slot['type'], slot['points']) for slot in blueprint['slots']] == (
        [(slot['position'], slot['subject'], slot['slotType'], slot['points']) for slot in layout])
    raw = json.loads(catalog_exam.BLUEPRINT_FILE.read_text(encoding='utf-8'))
    assert raw == blueprint


def test_legacy_blueprint_is_rejected():
    raw = json.loads(catalog_exam.BLUEPRINT_FILE.read_text(encoding='utf-8'))
    legacy = {**raw, 'version': 2, 'slots': legacy_layout(),
              'subjects': {'数据结构': {'single': 13, 'comprehensive': 2, 'singleScore': 2,
                                      'comprehensiveScore': 20, 'score': 46},
                           '计算机组成原理': {'single': 12, 'comprehensive': 2, 'singleScore': 2,
                                          'comprehensiveScore': 20, 'score': 44},
                           '操作系统': {'single': 9, 'comprehensive': 2, 'singleScore': 2,
                                      'comprehensiveScore': 20, 'score': 38},
                           '计算机网络': {'single': 6, 'comprehensive': 1, 'singleScore': 2,
                                        'comprehensiveScore': 10, 'score': 22}},
              'scores': {'数据结构': 46, '计算机组成原理': 44, '操作系统': 38, '计算机网络': 22}}
    with pytest.raises(AppError) as info:
        catalog_exam.validate_blueprint(legacy)
    assert info.value.code == 'EXAM_BLUEPRINT_INVALID'


# --------------------------------------------------------------------- assembly
def test_standard_paper_records_slots_real_points_and_provenance(service, db):
    paper = service.create_standard('owner-a', seed='assembly-seed')
    assert paper['status'] == 'ready'
    assert paper['total_score'] == 150 and paper['duration_minutes'] == 180
    assert paper['blueprintId'] == 'blueprint-408-standard-v2'
    assert paper['blueprintVersion'] == 2
    assert paper['answers'] == {} and paper['result'] is None
    layout = expected_layout()
    questions = paper['questions']
    assert len(questions) == 47
    for item, wanted in zip(questions, layout):
        assert item['position'] == wanted['position']
        assert item['slot'] == wanted['position']
        assert item['points'] == wanted['points']
        assert item['body']['slot'] == wanted['position']
        assert item['body']['blueprintVersion'] == 2
        assert item['body']['points'] == wanted['points']
        assert item['body']['subject'] == wanted['subject']
        assert item['body']['type'] == wanted['bodyType']
        assert 'answer' not in item['body'] and 'explanation' not in item['body']
        if wanted['bodyType'] == 'short':
            assert all('reference' not in part for part in item['body']['parts'])
    question_ids = [item['questionId'] for item in questions]
    assert len(set(question_ids)) == 47
    subject_totals = {}
    for item in questions:
        subject = item['body']['subject']
        subject_totals[subject] = subject_totals.get(subject, 0) + item['points']
    assert subject_totals == SUBJECT_TOTALS
    assert sum(item['points'] for item in questions if item['body']['type'] == 'single') == 80
    assert sum(item['points'] for item in questions if item['body']['type'] == 'short') == 70
    # Real rubric points (not a mechanical 10-point rescale) must equal the paper points.
    for item in questions:
        if item['body']['type'] != 'short':
            continue
        assert sum(part['points'] for part in item['body']['parts']) == item['points']
        rubric = json.loads(db.one('SELECT rubric_json FROM paper_answers WHERE paper_id=? AND question_id=?',
                                   (paper['id'], item['questionId']))['rubric_json'])
        assert sum(part['points'] for part in rubric) == item['points']
    row = db.one('SELECT source_ref,snapshot_hash FROM papers WHERE id=?', (paper['id'],))
    source = json.loads(row['source_ref'])
    assert source['blueprintVersion'] == 2 and len(source['slots']) == 47
    assert source['blueprintHash']
    assert source['auditGateVersion'] == 'qa-v2.0' and paper['auditGateVersion'] == 'qa-v2.0'
    blueprint_row = db.one('SELECT version,definition_json FROM exam_blueprints WHERE id=?',
                           ('blueprint-408-standard-v2',))
    assert blueprint_row['version'] == 2
    assert json.loads(blueprint_row['definition_json']) == load_blueprint()
    # Publication gate: unapproved or reference-less questions are never selected.
    unreviewed = {item['id'] for item in db.all("SELECT id FROM questions WHERE id LIKE '%unreviewed%'")}
    assert unreviewed.isdisjoint(question_ids)
    assert 'q-ds-c13-noref' not in question_ids
    # Same seed and same pool give the same question set for a different owner.
    other = service.create_standard('owner-b', seed='assembly-seed')
    assert [item['questionId'] for item in other['questions']] == question_ids


def test_shortage_reports_explicit_blueprint_gaps(tmp_path):
    database = seed(tmp_path, missing_slots=(4,))
    try:
        service = CatalogExamService(database)
        with pytest.raises(ExamPoolShortage) as info:
            service.create_standard('owner-a', seed='gap-seed')
        assert info.value.code == 'EXAM_POOL_INSUFFICIENT'
        gaps = info.value.gaps
        assert any(gap['position'] == 45 and gap['subject'] == '操作系统' and gap['points'] == 8
                   and gap['eligible'] == 0 for gap in gaps)
        assert database.one('SELECT COUNT(*) n FROM papers')['n'] == 0
        assert database.one('SELECT COUNT(*) n FROM paper_questions')['n'] == 0
        assert database.one('SELECT COUNT(*) n FROM paper_answers')['n'] == 0
        # Single-question gaps are reported per fixed question number as well.
        database.execute("UPDATE questions SET status='retired' WHERE id LIKE 'q-cn-s%'")
        with pytest.raises(ExamPoolShortage) as info:
            service.create_standard('owner-a', seed='gap-seed-2')
        single_gaps = [gap for gap in info.value.gaps if gap['type'] == 'single']
        assert len(single_gaps) == 8
        assert {gap['position'] for gap in single_gaps} == set(range(33, 41))
        assert all(gap['subject'] == '计算机网络' and gap['eligible'] == 0 for gap in single_gaps)
    finally:
        database.close()


def test_publication_gate_filters_assembly_pool(tmp_path):
    database = seed(tmp_path, publish=False)
    try:
        repo = CatalogRepository(database).ensure_schema()
        repo.set_audit_gate('qa-v2.0')
        for row in database.all('SELECT question_id,version,content_hash FROM question_versions'):
            if row['question_id'].startswith('q-os-c08-'):
                continue  # left unpublished on purpose
            repo.publish_question(row['question_id'], row['version'], row['content_hash'],
                                  'audit-test:' + row['question_id'])
        service = CatalogExamService(database)
        pool_ids = {row['id'] for row in service._pool()}
        assert not any(question_id.startswith('q-os-c08-') for question_id in pool_ids)
        assert 'q-os-c07-0' in pool_ids and 'q-ds-c13-0' in pool_ids
        with pytest.raises(ExamPoolShortage) as info:
            service.create_standard('owner-a', seed='gate-seed')
        assert any(gap['position'] == 45 and gap['points'] == 8 for gap in info.value.gaps)
        # Quarantine removes an already published question immediately.
        content_hash = database.one("SELECT content_hash FROM question_versions WHERE question_id='q-ds-c13-0'")['content_hash']
        repo.quarantine_question('q-ds-c13-0', 1, content_hash, 'audit-quarantine')
        assert 'q-ds-c13-0' not in {row['id'] for row in service._pool()}
        # A publication bound to stale content never authorizes the new content.
        repo.publish_question('q-ds-s00', 1, 'stale-content-hash', 'audit-stale')
        assert 'q-ds-s00' not in {row['id'] for row in service._pool()}
        # Unpublished course-scene questions stay out of every assembly pool.
        repo.add_question({'id': 'q-course-unpublished', 'type': 'single', 'prompt': '课程未发布题',
                           'options': ['A. 甲', 'B. 乙', 'C. 丙', 'D. 丁'], 'answer': 0, 'explanation': '解析',
                           'subject': '数据结构', 'topic': '测试考点', 'difficulty': '中等',
                           'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'ai_original',
                           'reviewStatus': 'approved', 'licenseStatus': 'original'})
        assert 'q-course-unpublished' not in {row['id'] for row in service._pool()}
    finally:
        database.close()


def test_standard_paper_injects_missed_knowledge_as_fresh_questions(tmp_path):
    """The owner's recent wrong knowledge points return in new published questions."""
    database = seed(tmp_path)
    try:
        repo = CatalogRepository(database).ensure_schema()
        for node_id, title in (('node-ds', '线性表'), ('node-co', 'Cache 映射'),
                               ('node-os', '进程调度'), ('node-cn', 'TCP 拥塞控制')):
            repo.add_node({'id': node_id, 'courseId': 'ds', 'title': title})
        for question_id, node_id in (('q-ds-s00', 'node-ds'), ('q-ds-s01', 'node-ds'),
                                     ('q-co-s00', 'node-co'), ('q-co-s01', 'node-co'),
                                     ('q-os-s00', 'node-os'), ('q-os-s01', 'node-os'),
                                     ('q-cn-s00', 'node-cn'), ('q-cn-s01', 'node-cn')):
            database.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) '
                             'VALUES(?,?,?,?,?)', (question_id, 1, node_id, 'primary', ''))
        for index, (question_id, score, created_at) in enumerate((
                ('q-ds-s00', 0, '2026-12-20T10:01:00Z'),
                ('q-co-s00', 0, '2026-12-20T10:02:00Z'),
                ('q-os-s00', 0, '2026-12-20T10:03:00Z'),
                ('q-cn-s00', 0, '2026-12-20T10:04:00Z'),
                ('q-cn-s00', 2, '2026-12-20T10:08:00Z'))):
            database.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,'
                             'max_score,grading_method,grading_status,idempotency_key,created_at) '
                             'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             ('review-seed-%d' % index, 'owner-a', 'exam408', question_id, 1, None,
                              json.dumps(0), score, 2, 'deterministic-v1', 'graded',
                              'review-seed-op-%d' % index, created_at))
        service = CatalogExamService(database)
        paper = service.create_standard('owner-a', seed='review-insert-seed')
        assert [item['nodeId'] for item in paper['reviewInjections']] == ['node-ds', 'node-co', 'node-os']
        assert [item['nodeTitle'] for item in paper['reviewInjections']] == ['线性表', 'Cache 映射', '进程调度']
        source = json.loads(database.one('SELECT source_ref FROM papers WHERE id=?', (paper['id'],))['source_ref'])
        injections = source['reviewInjections']
        assert [(item['nodeId'], item['questionId'], item['sourceQuestionId']) for item in injections] == [
            ('node-ds', 'q-ds-s01', 'q-ds-s00'), ('node-co', 'q-co-s01', 'q-co-s00'),
            ('node-os', 'q-os-s01', 'q-os-s00')]
        assert all(item['questionId'] != item['sourceQuestionId'] for item in injections)
        question_ids = [item['questionId'] for item in paper['questions']]
        assert len(question_ids) == 47 and len(set(question_ids)) == 47
        for item in injections:
            assert item['questionId'] in question_ids
            assert source['slots'][item['position'] - 1]['questionId'] == item['questionId']
        # No cross-account leakage: another owner has no missed knowledge points.
        other = service.create_standard('owner-b', seed='review-insert-seed')
        assert other['reviewInjections'] == []
        # A question that is currently in a running paper cannot be injected again.
        service.start('owner-a', paper['id'])
        active_paper = service.create_standard('owner-a', seed='review-active-seed')
        assert active_paper['reviewInjections'] == []
    finally:
        database.close()


def test_review_injection_advances_parent_only_when_answer_correct(tmp_path):
    database = seed(tmp_path)
    try:
        repo = CatalogRepository(database).ensure_schema()
        for node_id, title in (('node-ds', '线性表'), ('node-co', 'Cache 映射'),
                               ('node-os', '进程调度'), ('node-cn', 'TCP 拥塞控制')):
            repo.add_node({'id': node_id, 'courseId': 'ds', 'title': title})
        for question_id, node_id in (('q-ds-s00', 'node-ds'), ('q-ds-s01', 'node-ds'),
                                     ('q-co-s00', 'node-co'), ('q-co-s01', 'node-co'),
                                     ('q-os-s00', 'node-os'), ('q-os-s01', 'node-os'),
                                     ('q-cn-s00', 'node-cn'), ('q-cn-s01', 'node-cn')):
            database.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) '
                             'VALUES(?,?,?,?,?)', (question_id, 1, node_id, 'primary', ''))
        for index, question_id in enumerate(('q-ds-s00', 'q-co-s00', 'q-os-s00', 'q-cn-s00')):
            database.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,'
                             'max_score,grading_method,grading_status,idempotency_key,created_at) '
                             'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             ('promote-seed-%d' % index, 'owner-a', 'exam408', question_id, 1, None,
                              json.dumps(0), 0, 2, 'deterministic-v1', 'graded',
                              'promote-seed-op-%d' % index, '2026-12-20T10:0%d:00Z' % index))
        service = CatalogExamService(database)
        paper = service.create_standard('owner-a', seed='review-promotion-seed')
        source_ref = json.loads(database.one('SELECT source_ref FROM papers WHERE id=?', (paper['id'],))['source_ref'])
        by_source = {item['sourceQuestionId']: item['questionId'] for item in source_ref['reviewInjections']}
        assert set(by_source) == {'q-ds-s00', 'q-co-s00', 'q-os-s00', 'q-cn-s00'}
        service.start('owner-a', paper['id'])
        answers = {}
        for source_id, question_id in by_source.items():
            row = database.one('SELECT answer_json FROM paper_answers WHERE paper_id=? AND question_id=?',
                               (paper['id'], question_id))
            right = json.loads(row['answer_json'])
            answers[question_id] = right if source_id != 'q-cn-s00' else (right + 1) % 4
        service.save_answers('owner-a', paper['id'], answers)
        service.submit('owner-a', paper['id'])
        plan = service.repo.review_plan('owner-a')
        stages = {item['questionId']: item for item in plan['questions']}
        for source_id in ('q-ds-s00', 'q-co-s00', 'q-os-s00'):
            assert stages[source_id]['stage'] == 1 and stages[source_id]['dueDays'] == 3
        assert stages['q-cn-s00']['stage'] == 0 and stages['q-cn-s00']['dueDays'] == 2
        wrong_attempt = database.one('SELECT evidence_json FROM attempts WHERE owner_id=? AND paper_id=? AND question_id=?',
                                     ('owner-a', paper['id'], by_source['q-cn-s00']))
        wrong_evidence = json.loads(wrong_attempt['evidence_json'])
        assert wrong_evidence['reviewParentQuestionId'] == 'q-cn-s00' and wrong_evidence['reviewStage'] == 0
    finally:
        database.close()


@pytest.mark.parametrize(('subject', 'topic', 'expected'), [
    ('数据结构', '散列表查找', 'ds-c07'),
    ('计算机组成原理', '五级流水线 CPU 性能', 'co-c05'),
    ('操作系统', '银行家算法与死锁', 'os-c05'),
    ('计算机网络', 'TCP 传输层可靠传输', 'cn-c08'),
    ('计算机网络', 'HTTP 应用层请求', 'cn-c09'),
    ('计算机网络', '没有关键词的主题', ''),
])
def test_standard_topic_chapter_fallback_mapping(subject, topic, expected):
    assert CatalogExamService._infer_knowledge_node(subject, topic) == expected


# --------------------------------------------------------------------- isolation
def test_answer_isolation_refresh_and_cross_account(service, db):
    paper = service.create_standard('owner-a', seed='isolation-seed')
    paper_id = paper['id']
    single_id = paper['questions'][0]['questionId']
    comp_id = short_items(paper)[0]['questionId']
    for call in (lambda: service.get('owner-b', paper_id),
                 lambda: service.start('owner-b', paper_id),
                 lambda: service.save_answers('owner-b', paper_id, {}),
                 lambda: service.submit('owner-b', paper_id),
                 lambda: service.report('owner-b', paper_id),
                 lambda: service.apply_ai_scores('owner-b', paper_id, [{'questionId': comp_id, 'parts': []}])):
        with pytest.raises(AppError) as info:
            call()
        assert info.value.code == 'PAPER_FORBIDDEN'
    assert service.list('owner-b') == []
    assert paper['answers'] == {}
    for item in paper['questions']:
        assert 'answer' not in item['body'] and 'explanation' not in item['body']
        assert all('reference' not in part for part in item['body'].get('parts') or [])
    with pytest.raises(AppError) as info:
        service.submit('owner-a', paper_id)
    assert info.value.code == 'EXAM_NOT_STARTED'
    started = service.start('owner-a', paper_id)
    assert started['status'] == 'running'
    assert started['answers'] == {} and started['result'] is None
    assert started['savedAnswers'] == {}
    assert 0 < started['remainingSeconds'] <= 180 * 60
    assert started['expired'] is False
    saved = service.save_answers('owner-a', paper_id, {single_id: 0,
                                                       comp_id: {'p1': '第一小问作答', 'p2': '第二小问作答'}})
    assert saved['status'] == 'running'
    assert saved['savedAnswers'][single_id] == 0
    refresh = service.get('owner-a', paper_id)
    assert refresh['savedAnswers'] == saved['savedAnswers']
    assert refresh['remainingSeconds'] <= started['remainingSeconds']
    # The paper keeps its own question/answer snapshot when the bank changes later.
    snapshot_hash = db.one('SELECT snapshot_hash FROM papers WHERE id=?', (paper_id,))['snapshot_hash']
    answers_before = db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=? ORDER BY question_id', (paper_id,))
    body_prompt = paper['questions'][0]['body']['prompt']
    db.execute('UPDATE question_versions SET answer_json=?,explanation=? WHERE question_id=? AND version=1',
               (json.dumps(3), '被改写的解析', single_id))
    after_edit = service.get('owner-a', paper_id)
    assert db.one('SELECT snapshot_hash FROM papers WHERE id=?', (paper_id,))['snapshot_hash'] == snapshot_hash
    assert db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=? ORDER BY question_id', (paper_id,)) == answers_before
    assert after_edit['questions'][0]['body']['prompt'] == body_prompt
    with pytest.raises(AppError) as info:
        service.get('owner-b', paper_id)
    assert info.value.code == 'PAPER_FORBIDDEN'
    submitted = service.submit('owner-a', paper_id, {})
    assert submitted['status'] == 'submitted'
    assert submitted['answers'] and all('answer' in value for value in submitted['answers'].values())
    assert submitted['answers'][comp_id]['rubric']
    with pytest.raises(AppError) as info:
        service.get('owner-b', paper_id)
    assert info.value.code == 'PAPER_FORBIDDEN'
    assert service.list('owner-b') == []


def test_past_year_records_are_personal_and_separate_from_mock_papers(service, db):
    created = utc_now()
    db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
               'snapshot_hash,source_ref,created_at,updated_at,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
               ('past-test', 'blueprint-408-standard-v1', 'past_exam', '2014', 'past-exam-template', 'ready',
                2, 180, 'test-hash', json.dumps({'year': 2014}), created, created, 1))
    body = {'type': 'single', 'subject': '操作系统', 'options': ['A', 'B', 'C', 'D'], 'prompt': '题干'}
    db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
               'VALUES(?,?,?,?,?,?)', ('past-test', 33, 'past-2014-33', 1, 2, json.dumps(body)))
    db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json) VALUES(?,?,?)',
               ('past-test', 'past-2014-33', '0'))
    assert service.past_records('a', 2014) == {'records': [], 'practicedIds': []}
    paper = service.clone_past_paper('a', 2014)
    assert paper['questions'][0]['body']['subject'] == '计算机网络'
    assert paper['answers'] == {}
    row = service.past_records('a', 2014)['records'][0]
    assert row['status'] == 'running' and row['date'] and not row['expired'] and row['score'] is None
    assert service.past_records('b', 2014)['records'] == service.past_records('a', 2015)['records'] == []
    service.save_answers('a', paper['id'], {'past-2014-33': 0})
    assert service.get('a', paper['id'])['savedAnswers'] == {'past-2014-33': 0}
    result = service.submit('a', paper['id'])
    assert result['result']['subjectStats']['计算机网络']['score'] == 2
    history = service.past_records('a', 2014)
    assert history['practicedIds'] == []
    assert history['records'][0]['date'] == result['submitted_at']
    assert history['records'][0]['status'] == 'submitted' and history['records'][0]['score'] == 2
    second = service.clone_past_paper('a', 2014)
    db.execute('UPDATE papers SET exam_year=?, deadline=0 WHERE id=?', ('2015', second['id']))
    records = service.past_training_records('a')
    assert [str(row['year']) for row in records] == ['2015', '2014']
    assert records[0]['expired'] and records[0]['secondsUsed'] is None
    assert records[1]['secondsUsed'] == result['result']['secondsUsed']
    assert service.past_training_records('b') == []
    assert service.past_records('a', 2014) == history
    with pytest.raises(AppError, match='PAPER_FORBIDDEN'):
        service.remove_past_record('b', paper['id'])
    with pytest.raises(AppError, match='INVALID_EXAM_MODE'):
        service.remove_past_record('past-exam-template', 'past-test')
    ongoing = service.clone_past_paper('a', 2014)
    service.remove_past_record('a', paper['id'])
    service.remove_past_record('a', paper['id'])
    assert [item['id'] for item in service.past_records('a', 2014)['records']] == [ongoing['id']]
    service.remove_past_record('a', second['id'])
    service.remove_past_record('a', ongoing['id'])
    assert service.past_training_records('a') == service.list('a') == []
    with pytest.raises(AppError, match='EXAM_NOT_STARTED'):
        service.save_answers('a', ongoing['id'], {'past-2014-33': 0})
    assert service.past_paper_questions('a', 2014)['paper']['questionCount'] == 1
    assert service.mock_library('a')['mockPapers'] == []
    assert service._past_subject(2009, 11, '') == '计算机组成原理'
    assert service._past_subject(2014, 42, '') == service._past_subject(2016, 41, '') == '计算机网络'
    assert service._past_subject(2019, 43, '') == '操作系统'


def test_ai_template_clone_never_exposes_reference_answers(service, db):
    created = utc_now()
    db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
               'snapshot_hash,source_ref,created_at,updated_at,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
               ('ai-template-legacy', 'blueprint-408-standard-v1', 'ai_original', None, 'ai-template', 'ready',
                150, 180, 'legacy-hash', json.dumps({'title': '408 AI 原创模拟卷 · 综合冲刺'}), created, created, 1))
    body = {'id': 'ai:tpl:1', 'type': 'short', 'prompt': '综合题', 'subject': '数据结构', 'points': 10,
            'parts': [{'id': 'p1', 'label': '小问一', 'points': 10, 'reference': '不允许提前下发的参考答案'}],
            'answer': '不允许提前下发的答案', 'explanation': '解析'}
    db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
               'VALUES(?,?,?,?,?,?)',
               ('ai-template-legacy', 1, 'ai:tpl:1', 1, 10, json.dumps(body, ensure_ascii=False)))
    db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
               ('ai-template-legacy', 'ai:tpl:1', json.dumps('答案'), json.dumps(body['parts'], ensure_ascii=False)))
    cloned = service.clone_ai_template('owner-a', 'ai-template-legacy')
    assert cloned['status'] == 'ready' and cloned['answers'] == {}
    item = cloned['questions'][0]
    assert item['body']['parts'] == [{'id': 'p1', 'label': '小问一', 'points': 10}]
    assert '不允许提前下发' not in json.dumps(item['body'], ensure_ascii=False)
    assert 'answer' not in item['body'] and 'explanation' not in item['body']
    entry = service.mock_library('owner-a')['mockPapers'][0]
    assert entry['title'] == '408 AI 原创模拟卷 · 综合冲刺'
    assert entry['kind'] == 'featured'
    service.start('owner-a', cloned['id'])
    service.remove_mock_paper('owner-a', cloned['id'])
    assert service.get('owner-a', cloned['id'])['status'] == 'discarded'
    assert service.mock_library('owner-a')['mockPapers'] == []
    assert service.ai_templates()[0]['id'] == 'ai-template-legacy'


def test_three_focused_subjects_all_gain_a_question():
    focus = ['数据结构', '计算机组成原理', '操作系统']
    slots = catalog_exam.focused_slots(focus)
    for subject in focus:
        assert sum(slot['subject'] == subject for slot in slots[:40]) == SINGLE_COUNTS[subject] + 1
    assert sum(slot['subject'] == '计算机网络' for slot in slots[:40]) == SINGLE_COUNTS['计算机网络'] - 3


def test_named_mock_library_keeps_retry_history(db):
    repo = CatalogRepository(db).ensure_schema()
    for i in range(4):
        add_single(repo, 'q-ds-focus-%d' % i, '数据结构', answer=0)
    publish_all(repo)
    service = CatalogExamService(db)
    owner = 'owner-a'
    options = {'operationId': 'focus-1', 'name': '数据结构强化', 'focusSubjects': ['数据结构']}
    task = service.generate_named_standard(owner, options)
    assert task['status'] == 'succeeded'
    assert service.generate_named_standard(owner, options) == task
    paper = service.get(owner, task['paperId'])
    singles = paper['questions'][:40]
    assert sum(q['body']['subject'] == '数据结构' for q in singles) == 17
    assert len(paper['questions']) == 47 and paper['total_score'] == 150 and paper['duration_minutes'] == 180
    assert [(q['position'], q['body']['subject'], q['points']) for q in paper['questions'][40:]] == list(COMP_SLOTS)
    with pytest.raises(AppError):
        service.remove_mock_paper('owner-b', paper['id'])
    service.start(owner, paper['id'])
    service.save_answers(owner, paper['id'], {singles[0]['questionId']: 0})
    first = service.submit(owner, paper['id'])
    retry = service.retry_mock_paper(owner, paper['id'])
    assert retry['id'] != paper['id'] and retry['snapshotHash'] == paper['snapshotHash']
    assert not retry['savedAnswers'] and not retry['answers']
    assert service.retry_mock_paper(owner, paper['id'])['id'] == retry['id']
    service.start(owner, retry['id'])
    second = service.submit(owner, retry['id'])
    listing = service.mock_library(owner)
    entry, = listing['mockPapers']
    assert entry['title'] == '数据结构强化' and entry['current'] is None
    assert [attempt['id'] for attempt in entry['attempts']] == [first['id'], second['id']]
    assert listing['standardTasks'][0]['progress']['percent'] == 100
    service.remove_mock_paper(owner, entry['id'])
    assert not service.mock_library(owner)['mockPapers']
    assert service.report(owner, first['id'])['result'] == first['result']


# ----------------------------------------------------------------------- timing
def test_deadline_boundary_and_idempotent_settlement(monkeypatch, service, db):
    clock = {'now': 1000}
    monkeypatch.setattr(catalog_exam, 'server_now', lambda: clock['now'])
    paper = service.create_standard('owner-a', seed='deadline-seed')
    paper_id = paper['id']
    single_id = paper['questions'][0]['questionId']
    started = service.start('owner-a', paper_id)
    assert started['remainingSeconds'] == 180 * 60
    row = db.one('SELECT started_at,deadline FROM papers WHERE id=?', (paper_id,))
    assert row['started_at'] == 1000 and row['deadline'] == 1000 + 180 * 60
    clock['now'] = 1500
    again = service.start('owner-a', paper_id)
    assert again['remainingSeconds'] == 180 * 60 - 500
    assert db.one('SELECT deadline FROM papers WHERE id=?', (paper_id,))['deadline'] == 1000 + 180 * 60
    clock['now'] = row['deadline'] - 1
    saved = service.save_answers('owner-a', paper_id, {single_id: 0})
    assert saved['remainingSeconds'] == 1 and saved['savedAnswers'][single_id] == 0
    clock['now'] = row['deadline']
    with pytest.raises(AppError) as info:
        service.save_answers('owner-a', paper_id, {single_id: 1})
    assert info.value.code == 'EXAM_TIME_EXPIRED'
    assert service.get('owner-a', paper_id)['savedAnswers'][single_id] == 0
    clock['now'] = row['deadline'] + 120
    view = service.get('owner-a', paper_id)
    assert view['expired'] is True and view['remainingSeconds'] == 0
    self_scores = full_self_scores(paper)
    submitted = service.submit('owner-a', paper_id, self_scores)
    assert submitted['status'] == 'submitted'
    result = submitted['result']
    assert result['settledAfterDeadline'] is True
    assert result['scoringMode'] == 'timeout-settlement'
    assert result['pendingPoints'] == 70 and result['subjectiveScore'] == 0
    expected_objective = 2 if is_correct(db, paper_id, single_id, 0) else 0
    assert result['objectiveScore'] == expected_objective and result['score'] == expected_objective
    saved_rows = db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,))
    assert len(saved_rows) == 1 and json.loads(saved_rows[0]['answer_json']) == 0
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47
    clock['now'] = row['deadline'] + 5000
    repeated = service.submit('owner-a', paper_id, {item['questionId']: 999 for item in short_items(paper)})
    assert repeated['result']['submittedAt'] == result['submittedAt']
    assert repeated['result']['score'] == result['score']
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47
    with pytest.raises(AppError) as info:
        service.save_answers('owner-a', paper_id, {single_id: 2})
    assert info.value.code == 'EXAM_NOT_STARTED'
    assert db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,)) == saved_rows


def test_concurrent_submit_settles_once(service, db):
    paper = service.create_standard('owner-a', seed='concurrent-seed')
    paper_id = paper['id']
    service.start('owner-a', paper_id)
    service.save_answers('owner-a', paper_id, answer_map(db, paper_id))
    self_scores = full_self_scores(paper)
    barrier = threading.Barrier(2)

    def run():
        barrier.wait()
        return CatalogExamService(db).submit('owner-a', paper_id, self_scores)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run), pool.submit(run)]
        results = [future.result() for future in futures]
    assert all(item['status'] == 'submitted' for item in results)
    assert len({item['result']['submittedAt'] for item in results}) == 1
    assert all(item['result']['score'] == 150 for item in results)
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47


# ---------------------------------------------------------------------- grading
def test_self_assessment_conserved_and_no_double_counting(monkeypatch, service, db):
    monkeypatch.setattr(catalog_exam, 'server_now', lambda: 1000)
    paper = service.create_standard('owner-a', seed='grading-full')
    paper_id = paper['id']
    service.start('owner-a', paper_id)
    service.save_answers('owner-a', paper_id, answer_map(db, paper_id))
    submitted = service.submit('owner-a', paper_id, full_self_scores(paper))
    result = submitted['result']
    assert result['score'] == 150 and result['maxScore'] == 150
    assert result['objectiveScore'] == 80 and result['subjectiveScore'] == 70
    assert result['pendingPoints'] == 0
    assert sum(item['points'] for item in result['questions']) == 150
    assert sum(item['score'] for item in result['questions']) == result['score']
    for item in result['questions']:
        assert 0 <= item['score'] <= item['points']
        assert item['status'] in ('graded', 'self-assessed')
        assert item['subject'] in SUBJECT_TOTALS
    stats = result['subjectStats']
    assert {subject: stats[subject]['maxScore'] for subject in SUBJECT_ORDER} == SUBJECT_TOTALS
    assert {subject: stats[subject]['score'] for subject in SUBJECT_ORDER} == SUBJECT_TOTALS
    assert {subject: stats[subject]['questionCount'] for subject in SUBJECT_ORDER} == {
        '数据结构': 13, '计算机组成原理': 13, '操作系统': 12, '计算机网络': 9}
    attempts = db.all('SELECT question_id,score,max_score,grading_status FROM attempts WHERE paper_id=?', (paper_id,))
    assert len(attempts) == 47 and len({row['question_id'] for row in attempts}) == 47
    assert sum(row['score'] for row in attempts) == 150
    again = service.submit('owner-a', paper_id, {item['questionId']: 0 for item in short_items(paper)})
    assert again['result'] == result
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47

    # Partial: half of the singles correct and half of every rubric self-assessed.
    partial = service.create_standard('owner-a', seed='grading-partial')
    partial_id = partial['id']
    service.start('owner-a', partial_id)
    answers = {}
    expected_objective = 0
    for index, item in enumerate(partial['questions']):
        body = item['body']
        if body['type'] == 'single':
            correct = json.loads(db.one('SELECT answer_json FROM paper_answers WHERE paper_id=? AND question_id=?',
                                        (partial_id, item['questionId']))['answer_json'])
            if index % 2 == 0:
                answers[item['questionId']] = correct
                expected_objective += item['points']
            else:
                answers[item['questionId']] = (correct + 1) % len(body['options'])
        else:
            answers[item['questionId']] = {part['id']: '部分作答' for part in body['parts']}
    service.save_answers('owner-a', partial_id, answers)
    partial_scores = {item['questionId']: item['points'] // 2 for item in short_items(partial)}
    partial_result = service.submit('owner-a', partial_id, partial_scores)['result']
    expected_subjective = sum(partial_scores.values())
    assert partial_result['objectiveScore'] == expected_objective
    assert partial_result['subjectiveScore'] == expected_subjective
    assert partial_result['score'] == expected_objective + expected_subjective
    assert partial_result['pendingPoints'] == 0
    assert sum(item['score'] for item in partial_result['questions']) == partial_result['score']

    # An over-max self score is rejected instead of silently inflating the report.
    guarded = service.create_standard('owner-a', seed='grading-guarded')
    guarded_id = guarded['id']
    service.start('owner-a', guarded_id)
    target = short_items(guarded)[0]
    with pytest.raises(AppError) as info:
        service.submit('owner-a', guarded_id, {target['questionId']: target['points'] + 1})
    assert info.value.code == 'INVALID_SELF_SCORE'
    with pytest.raises(AppError) as info:
        service.submit('owner-a', guarded_id, {target['questionId']: -1})
    assert info.value.code == 'INVALID_SELF_SCORE'
    assert service.get('owner-a', guarded_id)['status'] == 'running'
    assert service.submit('owner-a', guarded_id, {target['questionId']: target['points']})['status'] == 'submitted'

    # Blank paper: objective zero, all 70 subjective points pending.
    blank = service.create_standard('owner-a', seed='grading-blank')
    blank_id = blank['id']
    service.start('owner-a', blank_id)
    blank_result = service.submit('owner-a', blank_id, {})['result']
    assert blank_result['score'] == 0 and blank_result['objectiveScore'] == 0
    assert blank_result['pendingPoints'] == 70
    assert blank_result['scoringMode'] == 'pending'
    assert {subject: blank_result['subjectStats'][subject]['pending'] for subject in SUBJECT_ORDER} == {
        '数据结构': 2, '计算机组成原理': 2, '操作系统': 2, '计算机网络': 1}
    assert all(item['status'] == 'pending' for item in blank_result['questions']
               if item['type'] == 'short')


def test_ai_reference_scoring_atomic_conserved_and_replayable(monkeypatch, service, db):
    monkeypatch.setattr(catalog_exam, 'server_now', lambda: 1000)
    paper = service.create_standard('owner-a', seed='ai-score-seed')
    paper_id = paper['id']
    service.start('owner-a', paper_id)
    service.save_answers('owner-a', paper_id, answer_map(db, paper_id))
    baseline = service.submit('owner-a', paper_id, {item['questionId']: item['points'] // 2
                                                    for item in short_items(paper)})['result']
    assert baseline['scoringMode'] == 'self-assessment' and baseline['pendingPoints'] == 0
    tables = rubric_map(db, paper_id)
    scores = []
    expected = {}
    for index, item in enumerate(short_items(paper)):
        rubric = tables[item['questionId']]
        parts = []
        for part_index, part in enumerate(rubric):
            cap = part['points']
            if index == 0:
                value = cap
            elif index == 1:
                value = cap // 2
            elif index == 2:
                value = cap + 5
            elif index == 3:
                value = cap
            elif index == 4:
                value = 0
            elif index == 5:
                value = cap
            else:
                value = cap // 2
            parts.append({'id': part['id'], 'score': value, 'feedback': '参考评分'})
        if index == 3:
            parts = parts[:-1]
        if index == 6:
            parts.append({'id': 'p-extra', 'score': 999, 'feedback': '多余小问'})
        scores.append({'questionId': item['questionId'], 'parts': parts, 'feedback': 'AI 参考评分'})
        expected_total = 0
        for part in rubric:
            provided = next((value for value in parts if value['id'] == part['id']), None)
            value = 0 if provided is None else min(part['points'], max(0, provided['score']))
            expected_total += value
        expected[item['questionId']] = expected_total
    after = service.apply_ai_scores('owner-a', paper_id, scores, model_calls=7)['result']
    assert after['scoringMode'] == 'ai-assisted-reference'
    assert after['aiScoringRuns'] == 1 and after['aiModelCalls'] == 7
    assert after['pendingPoints'] == 0
    by_id = {item['questionId']: item for item in after['questions']}
    for question_id, value in expected.items():
        assert by_id[question_id]['score'] == value
        assert by_id[question_id]['status'] == 'ai-assisted-reference'
        assert sum(part['score'] for part in by_id[question_id]['aiParts']) == value
        assert by_id[question_id]['selfAssessedScore'] == by_id[question_id]['points'] // 2
    assert after['objectiveScore'] == 80
    assert after['subjectiveScore'] == sum(expected.values())
    assert after['score'] == 80 + sum(expected.values()) <= 150
    assert sum(item['score'] for item in after['questions']) == after['score']
    stats = after['subjectStats']
    assert {subject: stats[subject]['maxScore'] for subject in SUBJECT_ORDER} == SUBJECT_TOTALS
    assert sum(stats[subject]['score'] for subject in SUBJECT_ORDER) == after['score']
    attempts = db.all('SELECT question_id,score,grading_status,grading_method FROM attempts WHERE paper_id=?', (paper_id,))
    assert len(attempts) == 47
    short_attempts = {row['question_id']: row for row in attempts if row['question_id'] in expected}
    for question_id, value in expected.items():
        assert short_attempts[question_id]['score'] == value
        assert short_attempts[question_id]['grading_status'] == 'ai-assisted-reference'
        assert short_attempts[question_id]['grading_method'] == 'ai-reference-v1'
    part_rows = db.all('SELECT part_id FROM attempt_responses WHERE attempt_id IN (SELECT id FROM attempts WHERE paper_id=?)',
                       (paper_id,))
    assert len(part_rows) == sum(len(tables[question_id]) for question_id in expected)

    zero_scores = [{'questionId': question_id,
                    'parts': [{'id': part['id'], 'score': 0, 'feedback': ''} for part in tables[question_id]]}
                   for question_id in expected]
    replayed = service.apply_ai_scores('owner-a', paper_id, zero_scores, model_calls=7)['result']
    assert replayed['score'] == 80
    assert replayed['aiScoringRuns'] == 2 and replayed['aiModelCalls'] == 14
    assert replayed['subjectiveScore'] == 0 and replayed['pendingPoints'] == 0
    assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47

    before = json.loads(db.one('SELECT result_json FROM papers WHERE id=?', (paper_id,))['result_json'])
    malformed = ([], [{'questionId': short_items(paper)[0]['questionId'], 'parts': 'bad'}],
                 [{'questionId': 'unknown-question', 'parts': []}],
                 [{'questionId': short_items(paper)[0]['questionId'], 'parts': []},
                  {'questionId': short_items(paper)[0]['questionId'], 'parts': []}])
    for value in malformed:
        with pytest.raises(AppError) as info:
            service.apply_ai_scores('owner-a', paper_id, value)
        assert info.value.code in ('AI_SCORE_INVALID', 'AI_SCORE_INCOMPLETE')
        assert json.loads(db.one('SELECT result_json FROM papers WHERE id=?', (paper_id,))['result_json']) == before
    with pytest.raises(AppError) as info:
        service.apply_ai_scores('owner-a', paper_id, scores[:1])
    assert info.value.code == 'AI_SCORE_INCOMPLETE'
    # A rubric whose point total does not match the paper row is refused atomically.
    position = next(item['position'] for item in paper['questions'] if item['body']['type'] == 'short')
    original_points = db.one('SELECT points FROM paper_questions WHERE paper_id=? AND position=?', (paper_id, position))['points']
    db.execute('UPDATE paper_questions SET points=? WHERE paper_id=? AND position=?', (original_points + 1, paper_id, position))
    try:
        with pytest.raises(AppError) as info:
            service.apply_ai_scores('owner-a', paper_id, scores, model_calls=7)
        assert info.value.code == 'RUBRIC_POINTS_MISMATCH'
        assert json.loads(db.one('SELECT result_json FROM papers WHERE id=?', (paper_id,))['result_json']) == before
    finally:
        db.execute('UPDATE paper_questions SET points=? WHERE paper_id=? AND position=?', (original_points, paper_id, position))
    with pytest.raises(AppError) as info:
        service.apply_ai_scores('owner-b', paper_id, scores)
    assert info.value.code == 'PAPER_FORBIDDEN'


# --------------------------------------------------------------------- HTTP API
class FakeModel:
    """Deterministic stand-in for the external grading model (no real API calls)."""

    supports_planning = True

    def __init__(self):
        self.config = types.SimpleNamespace(model='fake-408-grader', tool_timeout=5)
        self.responses = []
        self.calls = 0

    async def generate(self, messages, **kwargs):
        value = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return {'content': value, 'model': 'fake-408-grader'}


def test_ai_score_endpoint_is_atomic_and_guards_answer_leaks(tmp_path):
    model = FakeModel()
    app = create_app(Config(data_dir=tmp_path / 'api-data', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False),
                     provider=model, start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        db = app.state.platform.db
        apply_schema(db)
        populate(CatalogRepository(db).ensure_schema())
        service = CatalogExamService(db)
        paper = service.create_standard('local-user', seed='api-seed')
        paper_id = paper['id']
        service.start('local-user', paper_id)
        headers = {'X-Xueya-Token': app.state.token}
        question_id = paper['questions'][0]['questionId']
        # A running paper blocks every other answer path.
        blocked = client.post('/api/learning/space/catalog/attempts', headers=headers,
                              json={'questionId': question_id, 'scene': 'course', 'answer': 0,
                                    'operationId': 'op-active-exam'})
        assert blocked.status_code == 403 and blocked.json()['error'] == 'EXAM_ANSWER_FORBIDDEN'
        db.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,'
                   'max_score,grading_method,grading_status,idempotency_key,created_at) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('attempt-review-leak', 'local-user', 'course', question_id, 1, None,
                    json.dumps(0), 0, 2, 'deterministic-v1', 'graded', 'op-review-leak', utc_now()))
        review = client.get('/api/learning/space/catalog/review', headers=headers).json()
        hidden = [item for item in review['questions'] if item['questionId'] == question_id]
        assert hidden and hidden[0]['answerHidden'] is True
        assert 'answer' not in hidden[0] and 'explanation' not in hidden[0]
        assert review['catalogActiveQuestions'] >= 1
        answers = answer_map(db, paper_id)
        correct = json.loads(db.one('SELECT answer_json FROM paper_answers WHERE paper_id=? AND question_id=?',
                                    (paper_id, question_id))['answer_json'])
        answers[question_id] = (correct + 1) % 4  # keep this question wrong so review lists it
        service.save_answers('local-user', paper_id, answers)
        service.submit('local-user', paper_id, {})
        # After submission the review path may reveal the answer again.
        review = client.get('/api/learning/space/catalog/review', headers=headers).json()
        shown = [item for item in review['questions'] if item['questionId'] == question_id]
        assert shown and 'answer' in shown[0]
        short_list = [item['questionId'] for item in paper['questions'] if item['body']['type'] == 'short']
        tables = rubric_map(db, paper_id)
        model.responses = [json.dumps({'parts': [{'id': part['id'], 'score': part['points'],
                                                  'feedback': '完整'} for part in tables[question_id]],
                                       'feedback': '完整'}) for question_id in short_list]
        response = client.post('/api/learning/space/catalog/exams/' + paper_id + '/ai-score', headers=headers)
        assert response.status_code == 200
        payload = response.json()
        assert payload['calls'] == 7 and model.calls == 7
        result = payload['paper']['result']
        assert result['scoringMode'] == 'ai-assisted-reference'
        assert result['score'] == 148 and result['pendingPoints'] == 0
        assert sum(item['score'] for item in result['questions']) == 148
        model.responses = [json.dumps({'parts': [{'id': part['id'], 'score': 0, 'feedback': ''}
                                                 for part in tables[question_id]], 'feedback': ''})
                           for question_id in short_list]
        second = client.post('/api/learning/space/catalog/exams/' + paper_id + '/ai-score', headers=headers)
        assert second.status_code == 200
        replayed = second.json()['paper']['result']
        assert replayed['score'] == 78 and replayed['aiScoringRuns'] == 2
        assert db.one('SELECT COUNT(*) n FROM attempts WHERE paper_id=?', (paper_id,))['n'] == 47
        before = json.loads(db.one('SELECT result_json FROM papers WHERE id=?', (paper_id,))['result_json'])
        model.responses = ['not-json'] * 7
        bad = client.post('/api/learning/space/catalog/exams/' + paper_id + '/ai-score', headers=headers)
        assert bad.status_code == 400 and bad.json()['error'] == 'AI_INVALID_RESPONSE'
        assert json.loads(db.one('SELECT result_json FROM papers WHERE id=?', (paper_id,))['result_json']) == before
        # Exhausting the published pool returns an explicit gap instead of a partial paper.
        db.execute("UPDATE questions SET status='retired' WHERE id LIKE 'q-os-c08-%'")
        shortage = client.post('/api/learning/space/catalog/exams', headers=headers, json={'seed': 'api-gap'})
        assert shortage.status_code == 409
        body = shortage.json()
        assert body['error'] == 'EXAM_POOL_INSUFFICIENT'
        assert any(gap['position'] == 45 and gap['points'] == 8 for gap in body['gaps'])
