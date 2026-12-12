"""Stage 01 · idempotent catalog import on a synthetic legacy data dir."""
import json

from backend.xueya.account_scope import account_owner
from backend.xueya.catalog import apply_schema
from backend.xueya.catalog_import import import_catalog
from backend.xueya.common import Scope, dumps, utc_now
from backend.xueya.database import Database
from backend.xueya.repository import Repository


def seed(tmp_path):
    data_dir = tmp_path / 'data'
    db = Database(data_dir / 'workspace.sqlite')
    apply_schema(db)
    db.execute("INSERT INTO meta(key,value) VALUES(?,?)",
               ('local-account-v1', dumps({'username': 'alice', 'salt': '00' * 16, 'hash': 'x', 'iterations': 1})))
    repo = Repository(db)
    owner = account_owner({'username': 'alice'})
    repo.ensure_course(owner, {'id': 'course-default', 'name': '数据结构'})
    for user, course in (('space:alice', 'learning-space'), ('practice:alice', 'practice-global'),
                         ('local-user', 'course-default')):
        repo.ensure_course(user, {'id': course, 'name': '课程'})
        scope = Scope(user_id=user, course_id=course)
        if user == 'space:alice':
            repo.put(scope, 'artifact', 'exam-legacy', {
                'id': 'exam-legacy', 'kind': 'exam-session', 'account': 'alice', 'label': '程序选编模拟卷',
                'status': 'submitted', 'minutes': 30, 'createdAt': '2026-11-01T00:00:00.000Z',
                'questions': [
                    {'id': 'e408-original-ds-basic-complexity-01', 'type': 'single', 'prompt': '题目一',
                     'options': ['A', 'B', 'C', 'D'], 'answer': 1, 'explanation': '解析一', 'subject': '数据结构', 'topic': '复杂度'},
                    {'id': 'e408-original-ds-basic-complexity-02', 'type': 'single', 'prompt': '题目二',
                     'options': ['A', 'B', 'C', 'D'], 'answer': 2, 'explanation': '解析二', 'subject': '数据结构', 'topic': '复杂度'}],
                'assembly': {'method': 'program-selection'}})
            repo.put(scope, 'artifact', 'material-legacy', {
                'kind': 'material-learning', 'materialId': 'material-legacy', 'createdAt': '2026-11-02T00:00:00.000Z',
                'concepts': [{'id': 'material-legacy-k0', 'label': '概念甲', 'description': '说明',
                              'sourceIds': ['chunk-1'], 'questionIds': ['material-legacy-k0-q0'],
                              'sourceDocumentId': None}], 'coverage': {'questions': 1}})
            repo.put(scope, 'question', 'material-legacy-k0-q0', {
                'id': 'material-legacy-k0-q0', 'type': 'single', 'prompt': 'AI题', 'options': ['A', 'B'],
                'answer': 1, 'explanation': '解析', 'conceptId': 'material-legacy-k0', 'sourceType': 'ai-material',
                'createdAt': '2026-11-02T00:00:00.000Z'})
            repo.put(scope, 'question', 'fixed-legacy', {
                'id': 'fixed-legacy', 'type': 'short', 'prompt': '固定题', 'subject': '数据结构',
                'answer': '参考', 'explanation': '解析', 'sourceType': 'fixed',
                'createdAt': '2026-11-03T00:00:00.000Z'})
            repo.put(scope, 'attempt', 'attempt-legacy', {
                'id': 'attempt-legacy', 'questionId': 'fixed-legacy', 'questionRevision': 1,
                'answer': '我的答案', 'createdAt': '2026-11-03T00:00:00.000Z',
                'effectiveEvaluation': {'status': 'graded', 'result': {'score': 1, 'maxScore': 1, 'feedback': '好'}}})
            repo.put(scope, 'plan', 'plan-legacy', {'id': 'plan-legacy', 'status': 'draft', 'accountId': 'alice'})
        if user == 'practice:alice':
            repo.put(scope, 'event', 'op-legacy', {'id': 'op-legacy', 'action': 'mark-wrong',
                                                  'questionId': 'lc-22', 'effectiveAt': '2026-10-01T00:00:00.000Z'})
        if user == 'local-user':
            repo.put(scope, 'document', 'legacy-document', {
                'id': 'legacy-document', 'name': '旧讲义.md', 'kind': 'md', 'fileHash': 'f' * 64,
                'contentRevision': 1, 'status': '已解析，可检索', 'chunks': []})
    return data_dir, db


def counts(db):
    return {name: db.one(f'SELECT COUNT(*) n FROM "{name}"')['n'] for name in (
        'course_catalog', 'knowledge_nodes', 'content_sources', 'questions', 'question_versions',
        'question_knowledge', 'papers', 'paper_questions', 'attempts')}


def test_import_is_transactional_idempotent_and_keeps_review_unapproved(tmp_path):
    data_dir, db = seed(tmp_path)
    try:
        entities_before = db.one("SELECT COUNT(*) n FROM entities")['n']
        revisions_before = db.one("SELECT COUNT(*) n FROM revisions")['n']
        dry = import_catalog(db, data_dir, dry_run=True)
        assert dry['dryRun'] is True
        assert counts(db)['questions'] == 0
        applied = import_catalog(db, data_dir, dry_run=False)
        assert applied['dryRun'] is False
        assert applied['imported']['bankQuestions'] == 750
        assert applied['imported']['legacyQuestions'] == 2
        assert applied['imported']['papers'] == 1
        assert applied['imported']['attempts'] == 1
        assert applied['imported']['questionKnowledgeLinks'] == 1
        assert applied['imported']['personalNodes'] == 1
        assert applied['reconcile']['bankQuestions'] == {'source': 750, 'importedOrPresent': 750}
        assert applied['skipped']['practiceEventsPendingClaim'] == 1
        pending = {item['legacyKey'] for item in applied['unresolved']}
        assert 'practice:alice' in pending and 'local-user' in pending
        first_counts = counts(db)
        assert first_counts['questions'] == 752
        assert first_counts['papers'] == 1 and first_counts['paper_questions'] == 2
        assert first_counts['attempts'] == 1
        # No imported content is marked reviewed/approved.
        assert db.one("SELECT COUNT(*) n FROM question_versions WHERE review_status!='unreviewed'")['n'] == 0
        assert db.one("SELECT COUNT(*) n FROM questions WHERE visibility='legacy_compat'")['n'] == 750
        assert db.one("SELECT COUNT(*) n FROM questions WHERE visibility='legacy_compat' AND owner_id IS NOT NULL")['n'] == 0
        # Local-user document is not claimed or copied into content_sources.
        assert db.one("SELECT id FROM content_sources WHERE id='legacy-doc-legacy-document'") is None
        # Old entities/revisions are read-only to the importer.
        assert db.one("SELECT COUNT(*) n FROM entities")['n'] == entities_before
        assert db.one("SELECT COUNT(*) n FROM revisions")['n'] == revisions_before
        # Paper answers are stored separately and paper body snapshots omit them.
        body = db.one("SELECT body_snapshot FROM paper_questions WHERE paper_id='exam-legacy' AND position=0")['body_snapshot']
        assert 'answer' not in json.loads(body) and 'explanation' not in json.loads(body)
        assert db.one("SELECT COUNT(*) n FROM paper_answers WHERE paper_id='exam-legacy'")['n'] == 2
        # Re-running does not grow any catalog table.
        again = import_catalog(db, data_dir, dry_run=False)
        assert counts(db) == first_counts
        assert again['unchanged']['bankQuestions'] == 750
        assert again['unchanged']['legacyQuestions'] == 2
    finally:
        db.close()
