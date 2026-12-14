"""Incremental course importer keeps history and appends only new questions."""
import json

from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.database import Database

from scripts.import_course_incremental import import_incremental, leaf_published_coverage


def make_payload():
    questions = []
    for node_id in ('c1-n1', 'c1-n2'):
        for index in range(3):
            questions.append({
                'id': node_id + '-q' + str(index), 'type': 'single',
                'prompt': '关于知识点 %s 的说法，正确的是（ ）。' % node_id,
                'options': ['正确说法', '错误说法甲', '错误说法乙', '错误说法丙'],
                'answer': 0, 'explanation': '正确说法成立，其余选项与定义矛盾，故选 A。',
                'difficulty': '中等', 'nodeIds': [node_id],
                'review': {'status': 'approved_v2', 'method': 'qa-v2'}})
    return {'course': {'id': 'course-test', 'name': '测试课程', 'category': '测试',
                       'description': '增量导入测试课程', 'kind': 'platform_course'},
            'generatedBy': 'test', 'sources': [],
            'chapters': [{'id': 'c1', 'title': '第一章', 'summary': '摘要',
                          'nodes': [
                              {'id': 'c1-n1', 'title': '节点一', 'summary': '节点一', 'contentL1': 'L1 内容一',
                               'contentL2': 'L2 内容一', 'goals': ['目标一'], 'sourceRefs': []},
                              {'id': 'c1-n2', 'title': '节点二', 'summary': '节点二', 'contentL1': 'L1 内容二',
                               'contentL2': 'L2 内容二', 'goals': ['目标二'], 'sourceRefs': []}]}],
            'questions': questions}


def test_incremental_import_keeps_existing_and_appends(tmp_path):
    db = Database(tmp_path / 'workspace.sqlite')
    try:
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        dry = import_incremental(db, make_payload(), dry_run=True)
        assert dry['dryRun'] is True
        assert db.one('SELECT COUNT(*) n FROM knowledge_nodes')['n'] == 0
        assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 0

        first = import_incremental(db, make_payload(), dry_run=False)
        assert first['dryRun'] is False
        assert first['courseCreated'] is True
        assert first['nodesCreated'] == 3  # one chapter + two leaves
        assert first['questionsInserted'] == 6
        assert db.one("SELECT content_l1 FROM knowledge_nodes WHERE id='c1-n1'")['content_l1'] == 'L1 内容一'

        second = import_incremental(db, make_payload(), dry_run=False)
        assert second['questionsInserted'] == 0
        assert second['questionsSkippedExisting'] == 6
        assert second['nodesUpdated'] == 3
        assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 6

        repo.set_audit_gate('qa-v2.0')
        for row in db.all('SELECT q.id,q.current_version,v.content_hash FROM questions q JOIN question_versions v '
                          'ON v.question_id=q.id AND v.version=q.current_version'):
            repo.publish_question(row['id'], row['current_version'], row['content_hash'], 'audit-test')
        coverage = leaf_published_coverage(db, repo, 'course-test')
        assert coverage['c1-n1']['published'] == 3
        assert coverage['c1-n2']['published'] == 3
    finally:
        db.close()


def test_incremental_import_skips_unapproved_questions(tmp_path):
    payload = make_payload()
    payload['questions'][0]['review'] = {'status': 'candidate_v2'}
    db = Database(tmp_path / 'workspace.sqlite')
    try:
        apply_schema(db)
        result = import_incremental(db, payload, dry_run=False)
        assert result['questionsSkippedNotApproved'] == 1
        assert result['questionsInserted'] == 5
    finally:
        db.close()
