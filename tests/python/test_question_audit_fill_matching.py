"""Fill-in questions: independent solver answers may live in parts.*.answer."""
from backend.xueya.question_audit import independent_answer_matches


def fill_question():
    return {'type': 'fill', 'answer': '进程控制块(PCB)'}


def test_fill_matches_final_answer_string():
    independent = {'finalAnswer': '进程控制块(PCB)', 'parts': {}, 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(fill_question(), independent) is True


def test_fill_matches_answer_inside_parts():
    independent = {'derivation': '...', 'finalAnswer': 0,
                   'parts': {'p1': {'answer': '进程控制块(PCB)', 'steps': '...'}},
                   'unique': True, 'ambiguities': []}
    assert independent_answer_matches(fill_question(), independent) is True


def test_fill_rejects_wrong_or_missing_evidence():
    wrong = {'finalAnswer': '页表', 'parts': {'p1': {'answer': '页表'}}, 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(fill_question(), wrong) is False
    assert independent_answer_matches(fill_question(), {'finalAnswer': None, 'parts': {}}) is False


def test_single_ballot_not_affected_by_parts_fallback():
    question = {'type': 'single', 'answer': 2}
    assert independent_answer_matches(question, {'finalAnswer': 2}) is True
    assert independent_answer_matches(question, {'finalAnswer': 1, 'parts': {'p1': {'answer': 2}}}) is False
