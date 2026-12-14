"""The audit runner must treat parameterised program results as independent evidence."""
import scripts.audit_questions_v2 as runner


def make_question():
    return {
        'id': 'prog-verify-1', 'questionVersion': 1, 'type': 'short', 'scene': 'exam408',
        'subject': '操作系统', 'topic': '页面置换', 'points': 3,
        'prompt': '某系统页面大小为 4 KB，采用 FIFO 置换。请计算访问序列的缺页次数并说明最终驻留页。',
        'parts': [
            {'id': 'p1', 'label': '（1）缺页次数（2 分）', 'points': 2, 'reference': '缺页 3 次。'},
            {'id': 'p2', 'label': '（2）最终驻留页（1 分）', 'points': 1, 'reference': '最终驻留页为 1,2,3。'},
        ],
        'answer': '缺页 3 次，最终驻留页 1,2,3。',
        'explanation': '按 FIFO 逐次模拟访问序列，每次缺页时淘汰最早调入的页，可得缺页 3 次、最终驻留 1,2,3。',
        'verification': {'version': 1, 'checks': [
            {'part': 'p1', 'solver': 'fifo_page',
             'params': {'sequence': [1, 2, 3], 'frames': 3},
             'expect': {'misses': 3, 'finalState': [1, 2, 3]}},
        ]},
    }


def test_program_verified_question_uses_solver_and_skips_llm_solve(monkeypatch):
    calls = {'solve': 0, 'review': 0}

    def fake_solve(batch):
        calls['solve'] += len(batch)
        return {'answers': []}

    def fake_review(batch, solved):
        calls['review'] += len(batch)
        assert all(item.get('programVerified') is True for item in solved.values())
        return {'reviews': [{'id': q['id'], 'semantic': 'consistent', 'teaching': 'pass',
                             'finalAnswerMatches': True, 'issues': [], 'correctedAnswer': None}
                            for q in batch]}

    monkeypatch.setattr(runner, 'solve_batch', fake_solve)
    monkeypatch.setattr(runner, 'review_batch', fake_review)
    results = runner.process_batch([make_question()])
    assert len(results) == 1
    result = results[0]
    assert result['verdict'] == 'approved'
    assert calls == {'solve': 0, 'review': 1}
    assert result['independent']['status'] == 'ok'
    assert result['independent']['result']['programVerified'] is True
    assert result['deterministic']['status'] == 'pass'
    assert result['deterministic']['checks'][0]['computed']['misses'] == 3


def test_program_verification_mismatch_rejects_before_any_model_call():
    question = make_question()
    question['verification']['checks'][0]['expect']['misses'] = 99
    results = runner.process_batch([question])
    assert results[0]['verdict'] == 'rejected'
    assert results[0]['deterministic']['status'] == 'fail'
    assert 'deterministic' in ' '.join(results[0]['failureReasons'])
