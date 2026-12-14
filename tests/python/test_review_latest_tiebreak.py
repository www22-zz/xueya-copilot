"""Latest-attempt review must be deterministic when two attempts share a timestamp."""
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.common import dumps
from backend.xueya.database import Database


def test_same_millisecond_attempts_use_later_rowid(tmp_path):
    db = Database(tmp_path / 'workspace.sqlite')
    try:
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        repo.add_course({'id': 'c1', 'name': '测试课程', 'visibility': 'public', 'status': 'published'})
        repo.add_node({'id': 'c1-n1', 'courseId': 'c1', 'title': '节点', 'level': 1,
                       'status': 'published', 'visibility': 'public'})
        repo.add_question({'id': 'q0', 'type': 'single', 'prompt': '测试题：选择正确答案。',
                           'options': ['A. 对', 'B. 错'], 'answer': 0, 'explanation': '正确答案是 A。',
                           'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'ai_original',
                           'reviewStatus': 'approved', 'licenseStatus': 'original',
                           'knowledge': [{'nodeId': 'c1-n1', 'role': 'primary'}]})
        repo.set_audit_gate('qa-v2.0')
        row = db.one('SELECT q.current_version,v.content_hash FROM questions q JOIN question_versions v '
                     'ON v.question_id=q.id AND v.version=q.current_version WHERE q.id=?', ('q0',))
        repo.publish_question('q0', row['current_version'], row['content_hash'], 'audit-test')

        same = '2026-12-13T00:00:00.000Z'
        for attempt_id, answer, score in (('a-wrong', 1, 0), ('a-correct', 0, 1)):
            db.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,answer_json,score,max_score,'
                       'grading_method,grading_status,evidence_json,idempotency_key,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (attempt_id, 'owner-a', 'course', 'q0', 1, dumps(answer), score, 1,
                        'deterministic-v1', 'graded', '{}', attempt_id, same))
        review = repo.review_questions('owner-a')
        assert review['count'] == 0, 'the later (correct) attempt must win the tie'
        assert review['questions'] == []
        assert repo.mastery('owner-a')['courses'][0]['mastered'] == 1
    finally:
        db.close()
