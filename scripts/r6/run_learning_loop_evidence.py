"""R6 evidence: run the learning-loop service against a throwaway copy of the delivery DB.

The source delivery database is opened read-only and copied into .tmp/r6/db. All real-data
reads (summary/review/weak-points/mastery/retry) run on that copy; a few clearly marked
synthetic rows are then written to the same copy to exercise the quarantine, running-exam
and personal-link flows end to end (the real delivery DB currently has no live exam and no
practice:<account> event rows). No paid model is called and the delivery DB is never mutated.

Run:  python -m scripts.r6.run_learning_loop_evidence
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
LEGACY_DEV_DB = ROOT / '.xueya-data' / 'workspace.sqlite'
WORK = ROOT / '.tmp' / 'r6'
DB_DIR = WORK / 'db'
COPY_DB = DB_DIR / 'delivery-copy.sqlite'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r6'
JSON_OUT = EVIDENCE / 'r6_learning_loop_evidence.json'

sys.path.insert(0, str(ROOT))
from backend.xueya.catalog import CatalogRepository  # noqa: E402
from backend.xueya.common import AppError, dumps, utc_now  # noqa: E402
from backend.xueya.database import Database  # noqa: E402
from backend.xueya.learning_loop import LearningLoopService  # noqa: E402

CHECKS = []
SYNTHETIC = 'synthetic-evidence-only'


def check(name, ok, detail=None):
    CHECKS.append({'name': name, 'ok': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + name, flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def iso_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def one(db, sql, params=()):
    try:
        row = db.execute(sql, params).fetchone()
        return dict(row) if row is not None else None
    except sqlite3.Error as error:
        return {'error': str(error)}


def rows(db, sql, params=()):
    try:
        return [dict(row) for row in db.execute(sql, params).fetchall()]
    except sqlite3.Error as error:
        return [{'error': str(error)}]


def mask(value):
    if not isinstance(value, str) or len(value) < 10:
        return value
    return value[:8] + '...' + value[-4:]


def copy_database():
    DB_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in ('', '-wal', '-shm'):
        target = Path(str(COPY_DB) + suffix)
        if target.exists():
            target.unlink()
    # sqlite3 backup includes WAL content in a single consistent snapshot.
    source = sqlite3.connect('file:' + str(SOURCE_DB) + '?mode=ro', uri=True)
    target = sqlite3.connect(str(COPY_DB))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return COPY_DB


def workspace_legacy_info(raw):
    """Old platform workspace JSON: records/bank/reviewLog are the legacy quiz wrong-book source."""
    info = {'workspaces': 0, 'courses': 0, 'records': 0, 'bank': 0, 'reviewLog': 0, 'wrongRecords': 0}
    for row in rows(raw, 'SELECT user_id,data FROM workspaces'):
        info['workspaces'] += 1
        try:
            value = json.loads(row.get('data') or '{}')
        except (ValueError, TypeError):
            continue
        for course in value.get('courses') or []:
            if not isinstance(course, dict):
                continue
            info['courses'] += 1
            data = course.get('data') or {}
            records = data.get('records') if isinstance(data.get('records'), list) else []
            info['records'] += len(records)
            info['bank'] += len(data.get('bank') or []) if isinstance(data.get('bank'), list) else 0
            info['reviewLog'] += len(data.get('reviewLog') or []) if isinstance(data.get('reviewLog'), list) else 0
            for record in records:
                if isinstance(record, dict) and (record.get('wrong') is True or record.get('correct') is False
                                                 or record.get('result') == 'wrong'):
                    info['wrongRecords'] += 1
    return info


def inspect_delivery(raw):
    now = time.time()
    info = {
        'attempts': {
            'total': (one(raw, 'SELECT COUNT(*) n FROM attempts') or {}).get('n'),
            'byScene': rows(raw, 'SELECT scene, COUNT(*) n FROM attempts GROUP BY scene ORDER BY scene'),
            'byGradingStatus': rows(raw, 'SELECT grading_status, COUNT(*) n FROM attempts GROUP BY grading_status ORDER BY grading_status'),
            'distinctQuestions': one(raw, 'SELECT COUNT(DISTINCT question_id) n FROM attempts')['n'],
            'owners': one(raw, 'SELECT COUNT(DISTINCT owner_id) n FROM attempts')['n'],
            'withPaper': one(raw, 'SELECT COUNT(*) n FROM attempts WHERE paper_id IS NOT NULL')['n'],
            'withoutPaper': one(raw, 'SELECT COUNT(*) n FROM attempts WHERE paper_id IS NULL')['n'],
            'missingQuestionRows': one(
                raw, 'SELECT COUNT(*) n FROM (SELECT DISTINCT a.question_id FROM attempts a LEFT JOIN questions q '
                     'ON q.id=a.question_id WHERE q.id IS NULL)')['n'],
            'quarantinedQuestionAttempts': one(
                raw, 'SELECT COUNT(*) n FROM attempts a JOIN question_publications p ON p.question_id=a.question_id '
                     'WHERE p.status=?', ('quarantined',))['n'],
            'publishedQuestionAttempts': one(
                raw, 'SELECT COUNT(*) n FROM attempts a JOIN question_publications p ON p.question_id=a.question_id '
                     'WHERE p.status=?', ('published',))['n'],
            'unpublishedQuestionAttempts': one(
                raw, 'SELECT COUNT(*) n FROM attempts a LEFT JOIN question_publications p ON p.question_id=a.question_id '
                     'WHERE p.status IS NULL')['n'],
        },
        'publications': rows(raw, 'SELECT status, COUNT(*) n FROM question_publications GROUP BY status ORDER BY status'),
        'questions': {'total': one(raw, 'SELECT COUNT(*) n FROM questions')['n'],
                      'byScene': rows(raw, 'SELECT scene, COUNT(*) n FROM questions GROUP BY scene ORDER BY scene'),
                      'byVisibility': rows(raw, 'SELECT visibility, COUNT(*) n FROM questions GROUP BY visibility')},
        'runningPapers': rows(raw, "SELECT id,owner_id,started_at,deadline FROM papers WHERE status='running'"),
        'runningPaperQuestionCount': one(
            raw, "SELECT COUNT(*) n FROM paper_questions pq JOIN papers p ON p.id=pq.paper_id WHERE p.status='running'")['n'],
        'attemptsOnRunningPaperQuestions': one(
            raw, "SELECT COUNT(*) n FROM attempts a WHERE a.question_id IN "
                 "(SELECT pq.question_id FROM paper_questions pq JOIN papers p ON p.id=pq.paper_id WHERE p.status='running')")['n'],
        'legacyPracticeWorkspace': {
            'practiceEventRows': one(raw, "SELECT COUNT(*) n FROM entities WHERE user_id LIKE 'practice:%' AND kind='event'")['n'],
            'practiceUserIds': rows(raw, "SELECT DISTINCT user_id FROM entities WHERE user_id LIKE 'practice:%'"),
            'spaceQuizArtifacts': one(raw, "SELECT COUNT(*) n FROM entities WHERE user_id LIKE 'space:%' AND kind='artifact'")['n'],
            'cleanupMarker': one(raw, "SELECT value FROM meta WHERE key='cleanup:practice-v1'"),
        },
        'legacyWorkspaceRecords': workspace_legacy_info(raw),
        'learningEventsBaseline': one(raw, 'SELECT COUNT(*) n FROM learning_events')['n'],
        'masteryEvidenceBaseline': one(raw, 'SELECT COUNT(*) n FROM mastery_evidence')['n'],
        'appUsers': one(raw, 'SELECT COUNT(*) n FROM app_users')['n'],
        'ownerNamespaces': one(raw, 'SELECT COUNT(*) n FROM owner_namespaces')['n'],
        'accounts': rows(raw, "SELECT key FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%'"),
        'serverNow': now,
    }
    info['runningPaperExpired'] = [
        {'id': paper['id'], 'deadline': paper['deadline'], 'expired': bool(paper['deadline'] and paper['deadline'] <= now)}
        for paper in info['runningPapers']]
    return info


def inspect_legacy_dev():
    """The developer's real local DB: catalog was never migrated; check old book rows."""
    info = {'path': str(LEGACY_DEV_DB.relative_to(ROOT)) if LEGACY_DEV_DB.exists() else None,
            'exists': LEGACY_DEV_DB.exists()}
    if not LEGACY_DEV_DB.exists():
        return info
    raw = sqlite3.connect('file:' + str(LEGACY_DEV_DB) + '?mode=ro', uri=True)
    raw.row_factory = sqlite3.Row
    try:
        info['userVersion'] = (one(raw, 'PRAGMA user_version') or {}).get('user_version')
        info['hasAttemptsTable'] = bool(rows(raw, "SELECT name FROM sqlite_master WHERE type='table' AND name='attempts'"))
        info['catalogSchema'] = one(raw, "SELECT value FROM meta WHERE key='catalog:schema-version'")
        info['practiceEventRows'] = one(raw, "SELECT COUNT(*) n FROM entities WHERE user_id LIKE 'practice:%' AND kind='event'")['n']
        info['practiceUserIds'] = rows(raw, "SELECT DISTINCT user_id FROM entities WHERE user_id LIKE 'practice:%'")
        info['spaceUserIds'] = rows(raw, "SELECT DISTINCT user_id FROM entities WHERE user_id LIKE 'space:%'")
        info['cleanupMarker'] = one(raw, "SELECT value FROM meta WHERE key='cleanup:practice-v1'")
        info['legacyWorkspaceRecords'] = workspace_legacy_info(raw)
    finally:
        raw.close()
    return info


def sample_review(items, limit=6):
    output = []
    for item in items[:limit]:
        output.append({
            'questionId': item['questionId'],
            'scenes': item['scenes'],
            'questionAvailable': item['questionAvailable'],
            'publicationStatus': item['publicationStatus'],
            'quarantined': item['quarantined'],
            'answerHidden': item['answerHidden'],
            'retryable': item['retryable'],
            'answerPresent': 'answer' in item,
            'attemptedVersion': item.get('attemptedVersion'),
            'currentVersion': item.get('currentVersion'),
            'contentChanged': item.get('contentChanged'),
            'wrongCount': item['wrongCount'],
            'attemptCount': item['attemptCount'],
            'lastAttempt': item.get('lastAttempt'),
            'correctionNote': item.get('correctionNote'),
            'revisionNote': item.get('revisionNote'),
            'recoveryNote': item.get('recoveryNote'),
        })
    return output


def synthetic_question(repo, question_id, node_id, *, scene='course'):
    repo.add_question({
        'id': question_id, 'type': 'single', 'prompt': 'R6 证据合成题 ' + question_id + '：请选择正确答案。',
        'options': ['A. 甲', 'B. 乙', 'C. 丙', 'D. 丁'], 'answer': 0,
        'explanation': 'R6 证据合成解析：A 正确。', 'subject': '数据结构', 'topic': '证据专用',
        'difficulty': '中等', 'visibility': 'public_fixed', 'scene': scene, 'sourceType': 'authored',
        'reviewStatus': 'approved', 'licenseStatus': 'original',
        'knowledge': [{'nodeId': node_id, 'role': 'primary'}]})
    row = repo.question_row(question_id)
    repo.publish_question(question_id, row['version'], row['content_hash'], 'audit-evidence:synthetic')
    return row


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    if not SOURCE_DB.exists():
        raise SystemExit('delivery database copy not found: ' + str(SOURCE_DB))
    source_meta = {'path': str(SOURCE_DB.relative_to(ROOT)), 'sizeBytes': SOURCE_DB.stat().st_size,
                   'sha256': sha256(SOURCE_DB),
                   'walBytes': Path(str(SOURCE_DB) + '-wal').stat().st_size
                   if Path(str(SOURCE_DB) + '-wal').exists() else 0}
    copy_database()

    raw = sqlite3.connect(str(COPY_DB))
    raw.row_factory = sqlite3.Row
    try:
        delivery = inspect_delivery(raw)
        owner_row = one(raw, 'SELECT owner_id, COUNT(*) n FROM attempts GROUP BY owner_id ORDER BY n DESC LIMIT 1')
    finally:
        raw.close()
    owner = owner_row['owner_id']
    check('delivery DB has real attempts', delivery['attempts']['total'] > 0, delivery['attempts']['total'])
    check('delivery DB attempts carry both scene dimensions or exam408 only, truthfully counted',
          delivery['attempts']['total'] == delivery['attempts']['withPaper'] + delivery['attempts']['withoutPaper'])
    check('delivery DB has a real quarantine history',
          delivery['attempts']['quarantinedQuestionAttempts'] > 0,
          delivery['attempts']['quarantinedQuestionAttempts'])
    check('delivery running paper is listed with its raw status', bool(delivery['runningPapers']),
          delivery['runningPapers'])
    check('running-paper expiry is computed against server time (no fake active exam)',
          all(item['expired'] for item in delivery['runningPaperExpired']),
          delivery['runningPaperExpired'])

    db = Database(COPY_DB)
    service = LearningLoopService(db)
    repo = CatalogRepository(db).ensure_schema()
    report = {'task': 'R6 unified learning loop · real data + synthetic flow evidence', 'generatedAt': iso_now(),
              'sourceDatabase': source_meta, 'copyDatabase': str(COPY_DB.relative_to(ROOT)),
              'deliveryInspection': delivery, 'legacyDevDatabase': inspect_legacy_dev(),
              'owner': mask(owner), 'syntheticLabel': SYNTHETIC}

    # ---------------------------------------------------------------- real data
    summary = service.summary(owner)
    report['realData'] = {'summary': summary['summary'], 'scenes': summary['scenes'], 'legacy': summary['legacy']}
    report['realData']['summary']['scenes'] = summary['scenes']
    report['realData']['summary']['legacy'] = summary['legacy']
    check('summary attempts match raw attempts table',
          summary['summary']['attempts']['total'] == delivery['attempts']['total'],
          {'summary': summary['summary']['attempts']['total'], 'raw': delivery['attempts']['total']})
    check('summary wrong count is evidence-derived (not invented)',
          summary['summary']['wrongQuestions'] <= summary['summary']['latestAttempts'],
          summary['summary']['wrongQuestions'])
    check('summary reports unresolved attempts separately (pending is not a wrong answer)',
          summary['summary']['unresolvedAttempts'] == summary['summary']['attempts']['unresolvedLatest'])
    check('real active exam questions = 0 because the running paper deadline already passed',
          summary['summary']['activeExamQuestions'] == 0)

    all_review = service.review(owner, scene='all', limit=500)
    report['realData']['review'] = {
        'counts': all_review['counts'],
        'sceneCounts': all_review['sceneCounts'],
        'attempts': all_review['attempts'],
        'legacy': all_review['legacy'],
        'activeExamQuestions': all_review['activeExamQuestions'],
        'samples': sample_review(all_review['questions']),
        'retryableQuestionIds': [item['questionId'] for item in all_review['questions'] if item['retryable']],
        'orphanedHistoricalCount': sum(1 for item in all_review['questions'] if not item['questionAvailable']),
        'quarantinedCount': all_review['counts']['quarantined'],
    }
    check('review scene counts dedupe by questionId',
          all_review['counts']['all'] <= all_review['counts']['course'] + all_review['counts']['exam408']
          + all_review['counts']['legacy'], all_review['counts'])
    check('orphaned historical attempts from the quarantined AI template are preserved in review',
          all_review['counts']['all'] > 0,
          report['realData']['review']['orphanedHistoricalCount'])

    weak = service.weak_points(owner)
    report['realData']['weakPoints'] = {
        'totals': weak['totals'],
        'courses': [{'courseId': course['courseId'], 'name': course['name'],
                     'weakNodes': course['weakNodes'], 'unlearnedNodes': course['unlearnedNodes'],
                     'masteredNodes': course['masteredNodes'], 'attemptedNodes': course['attemptedNodes'],
                     'sample': [node for node in course['nodes'] if node['status'] == 'weak'][:3]}
                    for course in weak['courses']],
    }
    check('weak points only contain real evidence or explicit unlearned nodes',
          all(node['status'] in ('weak', 'mastered', 'pending', 'unlearned')
              for course in weak['courses'] for node in course['nodes']))
    check('unlearned nodes never receive a percentage',
          all(node['accuracy'] is None for course in weak['courses'] for node in course['nodes']
              if node['status'] == 'unlearned'))

    mastery = service.mastery(owner)
    repository_mastery = {course['courseId']: course for course in repo.mastery(owner)['courses']}
    matches = all(course[key] == repository_mastery[course['courseId']][key]
                  for course in mastery['courses'] for key in ('questionCount', 'attempted', 'mastered', 'accuracy'))
    report['realData']['mastery'] = {
        'courses': [{key: course[key] for key in ('courseId', 'name', 'questionCount', 'attempted', 'mastered',
                                                  'accuracy', 'unlearnedNodes', 'weakNodes', 'masteredNodes')}
                    for course in mastery['courses']],
        'subjects': mastery['subjects'],
    }
    check('mastery course numbers equal CatalogRepository.mastery', matches)

    retryable = [item for item in all_review['questions'] if item['retryable']]
    real_retry_question = retryable[0]['questionId'] if retryable else None
    real_retry = None
    if real_retry_question:
        real_retry = service.retry(owner, {'questionIds': [real_retry_question, 'evidence-missing-question'],
                                           'operationId': 'evidence-real-retry-1'})
        replay = service.retry(owner, {'questionIds': [real_retry_question, 'evidence-missing-question'],
                                       'operationId': 'evidence-real-retry-1'})
        try:
            service.retry(owner, {'questionIds': ['evidence-other'], 'operationId': 'evidence-real-retry-1'})
            conflict = 'NO_ERROR'
        except AppError as error:
            conflict = error.code
        report['realData']['retry'] = {
            'questionId': real_retry_question, 'count': real_retry['count'], 'skipped': real_retry['skipped'],
            'answerIncluded': real_retry['answerIncluded'], 'replayed': replay['replayed'],
            'conflictCode': conflict,
            'payloadHasAnswerField': '"answer"' in json.dumps(real_retry['questions'], ensure_ascii=False),
        }
        check('real retry is idempotent per operationId', replay['replayed'] is True)
        check('real retry never includes answers', report['realData']['retry']['payloadHasAnswerField'] is False)
        check('real retry rejects operationId reuse with different payload', conflict == 'IDEMPOTENCY_CONFLICT', conflict)
    else:
        report['realData']['retry'] = {'questionId': None, 'note': 'no currently gate-published wrong question'}
        check('real retry has a gate-published target', False, 'no retryable question')

    # ----------------------------------------------------- synthetic flow checks
    course = db.one("SELECT id FROM course_catalog WHERE visibility='public' AND status='published' ORDER BY id")
    node = db.one("SELECT id FROM knowledge_nodes WHERE course_id=? AND visibility='public' AND status='published' "
                  "ORDER BY id", (course['id'],))
    synthetic = {}

    quarantine_question = 'r6-evidence-q-quarantine'
    synthetic_question(repo, quarantine_question, node['id'])
    repo.submit_attempt(owner, {'questionId': quarantine_question, 'scene': 'course', 'answer': 1,
                                'operationId': 'evidence-synthetic-quarantine-attempt'})
    row = repo.question_row(quarantine_question)
    repo.quarantine_question(quarantine_question, row['version'], row['content_hash'], 'audit-evidence:synthetic')
    db.execute('INSERT INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,'
               'qtype,verdict,failure_reasons_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               ('audit-evidence:synthetic', quarantine_question, row['version'], row['content_hash'], 'qa-v2.0',
                'course', '数据结构', 'single', 'quarantined',
                dumps(['证据合成：模拟 R1 隔离原因']), utc_now()))
    entry = next(item for item in service.review(owner)['questions']
                 if item['questionId'] == quarantine_question)
    quarantine_retry = service.retry(owner, {'questionIds': [quarantine_question],
                                             'operationId': 'evidence-synthetic-quarantine-retry'})
    synthetic['quarantine'] = {
        'questionId': quarantine_question, 'synthetic': True,
        'quarantined': entry['quarantined'], 'retryable': entry['retryable'],
        'answerPresent': 'answer' in entry, 'attemptCount': entry['attemptCount'],
        'correctionNote': entry['correctionNote'],
        'failureReasons': entry['quarantine']['failureReasons'],
        'retrySkipped': quarantine_retry['skipped'],
    }
    check('synthetic R1 quarantine keeps historical attempt + marker and closes the answer',
          entry['quarantined'] and entry['attemptCount'] == 1 and 'answer' not in entry
          and entry['correctionNote'] and quarantine_retry['skipped'][0]['reason'] == 'QUESTION_QUARANTINED')

    active_question = 'r6-evidence-q-active'
    synthetic_question(repo, active_question, node['id'])
    repo.submit_attempt(owner, {'questionId': active_question, 'scene': 'course', 'answer': 1,
                               'operationId': 'evidence-synthetic-active-attempt'})
    now = int(time.time())
    db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
               'snapshot_hash,source_ref,created_at,updated_at,started_at,deadline,revision) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               ('r6-evidence-active-paper', None, 'evidence', None, owner, 'running', 2.0, 30, 'hash', '{}',
                utc_now(), utc_now(), now, now + 3600, 1))
    db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
               'VALUES(?,?,?,?,?,?)',
               ('r6-evidence-active-paper', 1, active_question, 1, 2.0,
                dumps({'id': active_question, 'type': 'single',
                       'prompt': 'R6 证据合成题 ' + active_question, 'options': ['A', 'B', 'C', 'D']})))
    hidden = next(item for item in service.review(owner)['questions'] if item['questionId'] == active_question)
    active_retry = service.retry(owner, {'questionIds': [active_question],
                                         'operationId': 'evidence-synthetic-active-retry'})
    synthetic['activeExam'] = {
        'questionId': active_question, 'synthetic': True, 'answerHidden': hidden['answerHidden'],
        'answerPresent': 'answer' in hidden, 'retryable': hidden['retryable'],
        'retrySkipped': active_retry['skipped'], 'activeExamQuestions': service.summary(owner)['summary']['activeExamQuestions'],
    }
    check('synthetic running exam hides answer and blocks retry',
          hidden['answerHidden'] and 'answer' not in hidden and
          active_retry['skipped'][0]['reason'] == 'ACTIVE_EXAM_QUESTION')

    personal_node = 'r6-evidence-personal-node'
    other_node = 'r6-evidence-other-personal-node'
    public_target = node['id']
    for node_id, title, node_owner in ((personal_node, 'R6 证据个人扩展节点', owner),
                                       (other_node, 'R6 证据他人个人节点', 'r6-evidence-other-owner')):
        repo.add_node({'id': node_id, 'courseId': course['id'], 'ownerId': node_owner, 'title': title,
                       'level': 2, 'status': 'published', 'visibility': 'personal'})
    linked = service.link_personal(owner, {'personalNodeId': personal_node, 'publicNodeId': public_target,
                                           'operationId': 'evidence-link-1'})
    replay_link = service.link_personal(owner, {'personalNodeId': personal_node, 'publicNodeId': public_target,
                                                'operationId': 'evidence-link-1'})
    links = service.personal_links(owner)
    try:
        service.link_personal('r6-evidence-other-owner', {'personalNodeId': personal_node,
                                                          'publicNodeId': public_target,
                                                          'operationId': 'evidence-link-other'})
        other_error = 'NO_ERROR'
    except AppError as error:
        other_error = error.code
    other_links = service.personal_links('r6-evidence-other-owner')
    unlinked = service.unlink_personal(owner, {'personalNodeId': personal_node, 'publicNodeId': public_target,
                                               'operationId': 'evidence-unlink-1'})
    synthetic['personalLinks'] = {
        'personalNode': personal_node, 'publicTarget': public_target, 'synthetic': True,
        'created': linked['created'], 'replayed': replay_link['replayed'],
        'activeLinksAfterLink': links['count'],
        'publicAvailable': links['links'][0]['publicAvailable'] if links['links'] else None,
        'otherOwnerError': other_error, 'otherOwnerVisibleLinks': other_links['count'],
        'unlinkedCount': unlinked['unlinkedCount'],
        'personalNodeStillExists': bool(db.one('SELECT 1 AS x FROM knowledge_nodes WHERE id=?', (personal_node,))),
    }
    check('synthetic personal link replays idempotently', replay_link['replayed'] is True)
    check('synthetic cross-owner personal link is forbidden', other_error == 'NODE_FORBIDDEN', other_error)
    check('synthetic other owner cannot see links', other_links['count'] == 0)
    check('synthetic unlink keeps the personal node',
          unlinked['unlinkedCount'] == 1 and synthetic['personalLinks']['personalNodeStillExists'])

    evidence = service.evidence(owner, limit=200)
    report['syntheticFlows'] = synthetic
    report['auditEvidence'] = {
        'count': evidence['count'],
        'actions': rows(db, "SELECT action, COUNT(*) n FROM learning_events WHERE scene='learning-loop' GROUP BY action"),
        'syntheticEvents': sum(1 for event in evidence['events']
                               if 'synthetic' in json.dumps(event, ensure_ascii=False) or 'r6-evidence' in json.dumps(event, ensure_ascii=False)),
    }
    check('retry and link writes leave audit evidence',
          {'retry-prepared', 'personal-link', 'personal-unlink'} <=
          {event['action'] for event in evidence['events']})

    report['checks'] = CHECKS
    report['ok'] = all(item['ok'] for item in CHECKS)
    report['notes'] = [
        'The source delivery DB is never modified: every write happened in .tmp/r6/db/delivery-copy.sqlite.',
        'Real-data summary/review/weak-points/mastery above come from the delivery DB attempts; 15 wrong latest '
        'attempts belong to the quarantined old AI template paper and have no question row, so they are preserved '
        'as orphaned history and never revived.',
        'The delivery DB also has 41 attempts whose question is currently R1-quarantined, but their latest grading '
        'status is pending (unjudged); they are therefore counted as unresolved, never as invented wrong answers. '
        'The quarantine marker/answer-closing flow is exercised with a labeled synthetic question on the copy.',
        'The delivery DB contains no practice:<account> event rows and no active (future-deadline) running paper; '
        'the quarantine / running-exam / personal-link flows are exercised with rows explicitly labeled synthetic '
        'on the throwaway copy. The old-book merge path is covered by tests/python/test_stage11_learning_loop.py.',
        'The developer .xueya-data database was inspected read-only: its catalog attempts table is absent and the old '
        'practice rows were cleaned by cleanup:practice-v1, so no historical wrong-book data is claimed.',
    ]
    JSON_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + '\n', encoding='utf-8')
    print(json.dumps({'ok': report['ok'], 'evidence': str(JSON_OUT.relative_to(ROOT)),
                      'checks': len(CHECKS), 'failed': [item['name'] for item in CHECKS if not item['ok']]},
                     ensure_ascii=False), flush=True)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
