from pathlib import Path

import pytest

from backend.xueya.graph_node_details import attach_details
from backend.xueya.markdown_outline import markdown_outline
from backend.xueya.rag import extract_chunks


@pytest.mark.parametrize(('label', 'stars'), [
    ('基本概念', 1), ('循环队列的统一约定与公式', 2),
    ('算法、输入契约与正确性证明', 3), ('动态规划与背包', 4),
    ('树形动态规划', 5), ('AC自动机', 5), ('递推式、主定理与伪多项式', 4),
])
def test_topic_difficulty_has_five_levels_and_prioritizes_advanced_topics(label, stars):
    node = {'label': label, 'descriptions': ['资料中的概念说明。']}
    attach_details({'node': node})
    assert node['difficulty']['stars'] == stars
    assert node['difficulty']['maxStars'] == 5
    assert node['difficulty']['basis'] == 'topic-rule'
    assert node['difficulty']['reason']


def test_introduction_keeps_source_content_and_fixed_practice_has_real_guide():
    nodes = {
        'source': {'label': '某知识点', 'descriptions': [
            '定义与前提。\n\n```cpp\nint main() {}\n```\n\n理解[边界](https://example.invalid)与**反例**。']},
        'fixed': {'label': '两栈实现队列', 'sourceType': 'fixed-practice',
                  'descriptions': ['课程固定练习知识点：两栈实现队列']},
        'empty': {'label': '新专题', 'descriptions': ['本节点来自资料中的章节标题。']},
        'formula': {'label': '运算', 'descriptions': ['乘法 a*b 与变量 n_k 不应丢失符号。']},
    }
    attach_details(nodes)
    assert nodes['source']['introduction'] == '定义与前提。 理解边界与反例。'
    assert '输出栈为空' in nodes['fixed']['introduction']
    assert '均摊' in nodes['fixed']['introduction']
    assert nodes['fixed']['introductionSource'] == '知识点导读'
    assert '尚未提供' in nodes['empty']['introduction']
    assert nodes['empty']['introductionSource'] == '学习导读'
    assert 'a*b' in nodes['formula']['introduction']
    assert 'n_k' in nodes['formula']['introduction']


def test_every_local_library_section_has_source_introduction_and_rating():
    root = Path(__file__).resolve().parents[2]
    paths = list((root / '资料库').glob('*.md'))
    assert len(paths) >= 7
    all_nodes = []
    for path in paths:
        chunks = extract_chunks(path.read_text(encoding='utf-8'),
                                {'id': path.stem, 'name': path.name, 'kind': 'md'})
        nodes = markdown_outline(path.stem, chunks)
        assert nodes, path.name
        attach_details({n['id']: n for n in nodes})
        for node in nodes:
            assert 1 <= node['difficulty']['stars'] <= 5
            assert 40 <= len(node['introduction']) <= 601, (path.name, node)
            assert node['introductionSource'] == '资料简介', (path.name, node)
            assert 'kb-meta' not in node['introduction']
        all_nodes.extend(nodes)
    assert {node['difficulty']['stars'] for node in all_nodes} == {1, 2, 3, 4, 5}
