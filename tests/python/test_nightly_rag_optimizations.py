"""Nightly RAG lexical optimization: cached default terms equivalence and bounds."""
from __future__ import annotations

import re

from backend.xueya import auto_rag as A
from backend.xueya.rag_search import STOP, TERMS, lexical, terms


def _reference_terms(text, dictionary=None):
    """Pre-optimization implementation kept verbatim as the equivalence oracle."""
    text = str(text).casefold()
    output = re.findall(r"[a-z0-9_]+(?:[.+#-][a-z0-9_]+)*", text)
    for word in re.findall(r"[\u4e00-\u9fff]+", text):
        output.extend(word[i:i + 2] for i in range(len(word) - 1) if word[i:i + 2] not in STOP)
        if len(word) == 1 and word in ("栈", "树", "图"):
            output.append(word)
    for term, aliases in (TERMS if dictionary is None else dictionary).items():
        if term in text or any(
                re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", text)
                for alias in aliases):
            output.append("term:" + term)
    return output


FIXTURES = [
    "", "   ", "栈 树 图 二叉树 队列",
    "stack stackoverflow Stack STACK stack_ x-stack lifo lifo2 后进先出",
    "binary search tree bst 二叉查找树 二叉搜索树 binary_search",
    "pre-order preorder pre_order 先根遍历 post-order postorder 后根遍历",
    "c++ c++17 abc++ ++c a.b a.bc xa.b", "hash table hashtable hashmap 哈希表 散列表",
    "time complexity 时间复杂度 O(n^2)", "photosynthesis chloroplast 光合作用 叶绿体",
    "adjacency matrix minimum spanning tree mst mst2 最小生成树 最小支撑树",
    "quicksort quick sort quick-sort 快速排序 heapsort heap sort 堆排序",
    "bubble sort bubble-sort 冒泡排序 起泡排序", "huffman tree huffman 哈夫曼树 霍夫曼树",
    "BFS bfs2 宽度优先 广度优先 DFS dfs2 深度优先",
    "中序遍历 inorder in-order 层序遍历 level order level-order",
    "请问这是什么？\n解释一下 LIFO 与 FIFO。",
    "STACK STACK_ STACK- STACK. STACK+ STACK#",
    None, 12345, "自定义 dictionary",
]

CUSTOM = {
    "c++": ("c++",), "a.b": ("a.b", "A.B"), "栈": ("stack", "后进先出"),
    "空": ("",), "树": ("tree",),
}


def test_default_terms_match_reference_and_aliases():
    terms.cache_clear()
    for text in FIXTURES:
        assert terms(text) == _reference_terms(text), repr(text)
    for term, aliases in TERMS.items():
        assert "term:" + term in terms(term)
        for alias in aliases:
            assert "term:" + term in terms(alias), (term, alias)
    for text in ("c++ c++17 abc++", "a.b xa.b A.B", "stack stackoverflow 后进先出",
                 "anything", "栈", "tree", ""):
        assert terms(text, CUSTOM) == _reference_terms(text, CUSTOM), text


def test_terms_returns_fresh_list_and_isolated_from_cache():
    terms.cache_clear()
    first = terms("栈 树 图 二叉搜索树 stack")
    second = terms("栈 树 图 二叉搜索树 stack")
    assert first == second
    assert first is not second
    first.append("mutated")
    first[0] = "changed"
    assert terms("栈 树 图 二叉搜索树 stack") == second
    # Custom dictionary must bypass the default cache entirely.
    terms.cache_clear()
    assert terms("stack", CUSTOM) == _reference_terms("stack", CUSTOM)
    assert terms.cache_info().currsize == 0
    assert terms.cache_info().hits == 0


def test_bounded_cache_hits_and_maxsize():
    terms.cache_clear()
    text = "二叉搜索树 binary search tree 栈 stack 时间复杂度"
    baseline = _reference_terms(text)
    assert terms(text) == baseline
    info = terms.cache_info()
    assert info.misses == 1 and info.hits == 0
    for _ in range(10):
        assert terms(text) == baseline
    info = terms.cache_info()
    assert info.hits == 10
    assert info.maxsize is not None and 0 < info.maxsize <= 4096
    assert info.currsize <= info.maxsize


def test_lexical_and_candidates_parity_across_repeated_calls():
    sources = [
        {"id": "s1", "title": "二叉搜索树", "quote": "二叉搜索树 binary search tree 的查找时间复杂度是 O(log n)。",
         "sectionPath": ["C1", "二叉搜索树"]},
        {"id": "s2", "title": "栈与队列", "quote": "栈是后进先出 LIFO 的结构，队列是先进先出 FIFO。",
         "sectionPath": ["C2"]},
        {"id": "s3", "title": "树", "quote": "树由结点和边组成，二叉树每个结点最多有两个孩子。",
         "sectionPath": ["C3"]},
        {"id": "s4", "title": "快速排序", "quote": "quicksort 平均时间复杂度 O(n log n)。",
         "sectionPath": ["C4"]},
        {"id": "s5", "title": "无关内容", "quote": "本章介绍课程安排与考试形式。",
         "sectionPath": ["C5"]},
    ]
    query = "二叉搜索树的时间复杂度是什么？"
    terms.cache_clear()
    cold_lexical = lexical(query, sources, limit=24)
    cold_candidates = A.lexical_candidates(query, sources, limit=24)
    for _ in range(5):
        for source in sources:
            terms(source["title"] + " " + source["quote"] + " " + " ".join(source["sectionPath"]))
        assert lexical(query, sources, limit=24) == cold_lexical
        assert A.lexical_candidates(query, sources, limit=24) == cold_candidates
    assert [s["id"] for _, s in cold_lexical] == [s["id"] for _, s in cold_lexical]
    assert cold_lexical
    # Warm and cold cache must produce identical ordering and coverage.
    warm_lexical = lexical(query, sources, limit=24)
    warm_candidates = A.lexical_candidates(query, sources, limit=24)
    assert [(round(s, 9), src["id"]) for s, src in warm_lexical] == \
        [(round(s, 9), src["id"]) for s, src in cold_lexical]
    assert [(round(s, 9), round(c, 9), src["id"]) for s, c, src in warm_candidates] == \
        [(round(s, 9), round(c, 9), src["id"]) for s, c, src in cold_candidates]
    assert terms.cache_info().hits > 0


def test_compress_skips_hidden_kb_meta_and_keeps_real_definition():
    from backend.xueya.rag_search import compress
    meta = {"id": "meta", "documentId": "d", "start": 0, "end": 40,
            "quote": '<!-- kb-meta: {"aliases":["MST"]} -->', "title": "图"}
    title = {"id": "title", "documentId": "d", "start": 41, "end": 60,
             "quote": "## GR12 最小生成树", "title": "图", "blockType": "heading"}
    definition = {"id": "def", "documentId": "d", "start": 61, "end": 130,
                  "quote": "连通带权无向图的生成树包含所有顶点且无环；最小生成树MST使总边权最小。",
                  "title": "图"}
    evidence, used = compress("最小生成树定义", [(10, meta), (9, title), (8, definition)], budget=9000, limit=2)
    ids = [row["id"] for row in evidence]
    assert "meta" not in ids and "def" in ids
    assert used <= 9000
