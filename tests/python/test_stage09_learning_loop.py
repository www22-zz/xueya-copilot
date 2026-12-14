"""Stage 09 · catalog wrong-question review and mastery from real attempts."""
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.database import Database


def seed(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    repo.add_course({'id': 'c1', 'name': '测试课程', 'visibility': 'public', 'status': 'published'})
    repo.add_node({'id': 'c1-n1', 'courseId': 'c1', 'title': '节点', 'level': 1, 'status': 'published', 'visibility': 'public'})
    for index in range(2):
        repo.add_question({'id': 'q' + str(index), 'type': 'single', 'prompt': '测试题 ' + str(index) + '：选择正确答案。',
                           'options': ['A. 正确', 'B. 错误'], 'answer': 0, 'explanation': '正确答案是 A。',
                           'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'ai_original',
                           'reviewStatus': 'approved', 'licenseStatus': 'original',
                           'knowledge': [{'nodeId': 'c1-n1', 'role': 'primary'}]})
    return db, repo


def test_review_and_mastery_follow_latest_attempt(tmp_path):
    db, repo = seed(tmp_path)
    try:
        repo.submit_attempt('owner-a', {'questionId': 'q0', 'scene': 'course', 'answer': 0, 'operationId': 'op-correct'})
        repo.submit_attempt('owner-a', {'questionId': 'q1', 'scene': 'course', 'answer': 1, 'operationId': 'op-wrong'})
        review = repo.review_questions('owner-a')
        assert review['count'] == 1
        assert review['questions'][0]['questionId'] == 'q1'
        assert review['questions'][0]['answer'] == 0
        mastery = repo.mastery('owner-a')
        course = mastery['courses'][0]
        assert course['questionCount'] == 2 and course['attempted'] == 2 and course['mastered'] == 1
        # Retrying correctly moves the question out of the wrong list.
        repo.submit_attempt('owner-a', {'questionId': 'q1', 'scene': 'course', 'answer': 0, 'operationId': 'op-fixed'})
        assert repo.review_questions('owner-a')['count'] == 0
        assert repo.mastery('owner-a')['courses'][0]['mastered'] == 2
        # Another owner cannot see the attempts.
        assert repo.review_questions('owner-b')['count'] == 0
    finally:
        db.close()
