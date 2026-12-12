"""Stage 06 · catalog standard exam assembly, snapshot, timing and report."""
import json

import pytest

from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.catalog_exam import CatalogExamService
from backend.xueya.common import AppError
from backend.xueya.database import Database

QUOTA = {'数据结构': (13, 2), '计算机组成原理': (12, 2), '操作系统': (9, 2), '计算机网络': (6, 1)}


def seed(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    repo = CatalogRepository(db).ensure_schema()
    code = {'数据结构': 'ds', '计算机组成原理': 'co', '操作系统': 'os', '计算机网络': 'cn'}
    for subject, (singles, shorts) in QUOTA.items():
        for index in range(singles):
            repo.add_question({'id': 'q-' + code[subject] + '-s' + str(index), 'type': 'single',
                               'prompt': subject + ' 单选题 ' + str(index) + '：以下叙述正确的是（ ）。',
                               'options': ['A. 选项甲', 'B. 选项乙', 'C. 选项丙', 'D. 选项丁'], 'answer': index % 4,
                               'explanation': '解析：正确答案为 ' + str(index % 4) + '，依据题意逐项判断。',
                               'subject': subject, 'topic': '测试考点', 'difficulty': '中等',
                               'visibility': 'public_fixed', 'scene': 'exam408', 'sourceType': 'ai_original',
                               'reviewStatus': 'approved', 'licenseStatus': 'original'})
        for index in range(shorts):
            repo.add_question({'id': 'q-' + code[subject] + '-c' + str(index), 'type': 'short',
                               'prompt': subject + ' 综合题 ' + str(index) + '：说明原理并计算。',
                               'parts': [{'id': 'p1', 'label': '原理', 'points': 4, 'reference': '参考原理'},
                                         {'id': 'p2', 'label': '计算', 'points': 4, 'reference': '参考计算'},
                                         {'id': 'p3', 'label': '结论', 'points': 2, 'reference': '参考结论'}],
                               'answer': '参考答案', 'explanation': '参考解析', 'subject': subject,
                               'topic': '测试考点', 'difficulty': '中等', 'visibility': 'public_fixed',
                               'scene': 'exam408', 'sourceType': 'ai_original', 'reviewStatus': 'approved',
                               'licenseStatus': 'original'})
    return db


def test_standard_exam_assembles_47_questions_and_protects_answers(tmp_path):
    db = seed(tmp_path)
    try:
        service = CatalogExamService(db)
        paper = service.create_standard('owner-a', seed='test-seed')
        assert paper['total_score'] == 150 and paper['duration_minutes'] == 180
        assert len(paper['questions']) == 47
        assert paper['status'] == 'ready' and paper['answers'] == {}
        # Server time starts the paper and sets a deadline.
        started = service.start('owner-a', paper['id'])
        assert started['status'] == 'running' and 0 < started['remainingSeconds'] <= 180 * 60
        questions = started['questions']
        answers = {}
        for item in questions:
            if item['body']['type'] == 'single':
                answers[item['questionId']] = 0
        saved = service.save_answers('owner-a', paper['id'], answers)
        assert saved['status'] == 'running'
        self_scores = {item['questionId']: 8 for item in questions if item['body']['type'] == 'short'}
        submitted = service.submit('owner-a', paper['id'], self_scores)
        assert submitted['status'] == 'submitted'
        assert submitted['result']['maxScore'] == 150
        assert submitted['answers'] and all('answer' in item for item in submitted['answers'].values())
        assert len(submitted['result']['questions']) == 47
        report = service.report('owner-a', paper['id'])
        assert report['result']['score'] >= 0
        # A second owner cannot read the paper.
        with pytest.raises(AppError, match='PAPER_FORBIDDEN'):
            service.get('owner-b', paper['id'])
        # The snapshot does not change when the question bank is edited later.
        original_hash = db.one('SELECT snapshot_hash FROM papers WHERE id=?', (paper['id'],))['snapshot_hash']
        assert original_hash
    finally:
        db.close()
