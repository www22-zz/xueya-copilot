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


def test_fill_matches_list_of_accepted_phrasings():
    question = {'type': 'fill', 'answer': ['信息泄漏', '数据泄漏']}
    independent = {'finalAnswer': ['数据泄漏', '数据泄露', '时间信息泄漏'], 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(question, independent) is True


def test_fill_matches_parenthetical_explanation():
    question = {'type': 'fill', 'answer': ['菱形', '正菱形']}
    independent = {'finalAnswer': '菱形（正方形旋转45°，顶点在坐标轴上）', 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(question, independent) is True


def test_fill_rejects_prefix_of_longer_word():
    question = {'type': 'fill', 'answer': '信息'}
    independent = {'finalAnswer': '信息系统', 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(question, independent) is False


def test_fill_rejects_wrong_or_missing_evidence():
    wrong = {'finalAnswer': ['页表', '页表项'], 'parts': {'p1': {'answer': '页表'}}, 'unique': True, 'ambiguities': []}
    assert independent_answer_matches(fill_question(), wrong) is False
    assert independent_answer_matches(fill_question(), {'finalAnswer': None, 'parts': {}}) is False


def test_single_ballot_not_affected_by_parts_fallback():
    question = {'type': 'single', 'answer': 2}
    assert independent_answer_matches(question, {'finalAnswer': 2}) is True
    assert independent_answer_matches(question, {'finalAnswer': 1, 'parts': {'p1': {'answer': 2}}}) is False
