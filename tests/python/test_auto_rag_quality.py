"""Offline regressions for retrieval relevance, fusion ordering and citation support.

No real API is called: retrieval uses uploaded local fixtures with a controlled
embedding stand-in, and the text provider is a deterministic MockTransport.
"""
from __future__ import annotations

import json

from backend.xueya import auto_rag as A
from test_qa_auto_rag import tool_call_sse
from test_qa_refactor_acceptance import (
    ControlledEmbedding,
    _embedding_identity,
    install_vectors,
    local_host,
    sse_text,
)

STACK_SOURCE = {
    "id": "quality-stack",
    "title": "栈与队列知识库.md",
    "sectionPath": ["SQ02 栈：栈顶、栈底与后进先出"],
    "quote": (
        "栈（stack）是一种只允许在栈顶插入和删除元素的线性结构。"
        "栈遵循后进先出（LIFO）：最近一次尚未出栈的入栈元素最先离开。"
    ),
}
GRAPH_SOURCE = {
    "id": "quality-graph",
    "title": "graph(1).md",
    "sectionPath": ["有向图的强连通分量"],
    "quote": (
        "有向图的强连通分量 SCC 是最大互相可达顶点集合。缩点后必为 DAG。"
        "Kosaraju 先在原图按 DFS 完成次序记录，再按逆完成次序在反图搜索分量。"
    ),
}
ALGORITHM_SOURCE = {
    "id": "quality-algorithm",
    "title": "algorithm-design(1).md",
    "sectionPath": ["说明"],
    "quote": (
        "适用：数据结构课程学习、C++17 示例、RAG 问答。内容为独立编写的教学材料，"
        "仿照栈与队列知识库的组织风格，不是课程 PPT 或扫描教材的转录。"
    ),
}


def test_merge_keeps_strong_lexical_hit_when_vector_results_fill_limit():
    vector_results = [
        {"id": "v1", "quote": "vector one"},
        {"id": "v2", "quote": "vector two"},
        {"id": "v3", "quote": "vector three"},
        {"id": "v4", "quote": "vector four"},
    ]
    lexical_results = [{"id": "stack", "quote": "栈遵循后进先出"}]
    merged = A.merge_retrieved_sources(vector_results, lexical_results, limit=4)
    assert [row["id"] for row in merged][0] == "stack"
    assert len(merged) == 4 and len({row["id"] for row in merged}) == 4
    # Existing vector results are preserved after the promoted lexical hit.
    assert [row["id"] for row in merged[1:]] == ["v1", "v2", "v3"]

    # Empty/duplicate inputs still respect the max source limit.
    assert A.merge_retrieved_sources([], [], limit=4) == []
    deduped = A.merge_retrieved_sources(vector_results, vector_results, limit=2)
    assert [row["id"] for row in deduped] == ["v1", "v2"]


def test_support_filter_drops_unrelated_and_recompacts_but_keeps_code_spans():
    answer = (
        "栈遵循后进先出，只在栈顶插入和删除元素[1][2]。\n\n"
        "```text\n[1]\n```"
    )
    cleaned, kept = A.filter_unsupported_citations(answer, [GRAPH_SOURCE, STACK_SOURCE])
    # Graph is [1] in this active-source order and does not support the sentence;
    # stack is [2], survives and is compacted to [1].  The code span marker is
    # never interpreted or rewritten.
    assert kept == [2]
    assert cleaned == "栈遵循后进先出，只在栈顶插入和删除元素[1]。\n\n```text\n[1]\n```"
    assert "[2]" not in cleaned

    # A citation entirely inside a code span is never interpreted or rewritten.
    code_only = "示例：\n\n```text\n[2]\n```"
    cleaned, kept = A.filter_unsupported_citations(code_only, [GRAPH_SOURCE, STACK_SOURCE])
    assert cleaned == code_only and kept == []


def test_support_filter_does_not_treat_single_character_or_unrelated_overlap_as_support():
    graph = {
        "id": "graph-name-only",
        "title": "graph.md",
        "quote": "图算法章节列出栈与队列名称，但正文讲有向图强连通分量与缩点 DAG。",
    }
    # Only the single character 栈 overlaps with the graph fixture; that must not
    # count as support for a LIFO statement.
    cleaned, kept = A.filter_unsupported_citations(
        "栈遵循后进先出，最近入栈的元素最先进出[1]。", [graph])
    assert kept == []
    assert "[1]" not in cleaned

    queue = {
        "id": "queue",
        "title": "队列.md",
        "quote": "队列遵循先进先出。队尾入队，队首出队。",
    }
    stack = {
        "id": "stack",
        "title": "栈.md",
        "quote": "栈是只在栈顶插入和删除的线性表，遵循后进先出。",
    }
    # Queue claim against stack material: overlapping bigrams (遵循/进先/先出)
    # alone are not enough when the declared concept conflicts.
    cleaned, kept = A.filter_unsupported_citations(
        "队列遵循先进先出，队尾入队、队首出队[1]。", [stack])
    assert kept == [] and "[1]" not in cleaned
    # Correct source is retained.
    cleaned, kept = A.filter_unsupported_citations(
        "队列遵循先进先出，队尾入队、队首出队[1]。", [queue])
    assert kept == [1] and "[1]" in cleaned


def test_prompt_requires_source_order_and_direct_support_only():
    rules = A.AUTO_RAG_RULES
    assert "sources 数组的顺序就是唯一编号顺序" in rules
    assert "只在直接支持该句具体事实的来源后标注编号" in rules
    assert "不相关的来源" in rules and "原文" in rules


def test_auto_tool_r20_fixture_keeps_stack_source_and_drops_irrelevant_citation(tmp_path):
    requests = []
    observed = {}

    stack_text = (
        "栈（stack）是一种只允许在栈顶插入和删除元素的线性结构。"
        "栈遵循后进先出（LIFO）：最近一次尚未出栈的入栈元素最先离开。\n"
    )
    vector_docs = [
        ("graph.md", "本说明介绍有向图的强连通分量：SCC 是最大互相可达顶点集合，缩点后必为 DAG。Kosaraju 与 Tarjan 用于求强连通分量。\n"),
        ("algorithm-design.md", "本说明适用：数据结构课程学习、C++17 示例、RAG 问答。内容为独立编写的教学材料，仿照栈与队列知识库的组织风格，不是课程 PPT 或扫描教材的转录。\n"),
        ("sorting.md", "本说明介绍冒泡排序：通过相邻元素比较与交换完成排序。快速排序使用分治与划分。\n"),
        ("hash.md", "本说明介绍链地址法：每桶维护链或动态集合，开放定址使用线性探测等探查序列。\n"),
    ]

    def handler(payload):
        requests.append(payload)
        if not any(message.get("role") == "tool" for message in payload["messages"]):
            return tool_call_sse([{
                "id": "call_quality", "name": A.SEARCH_TOOL_NAME,
                "arguments": json.dumps({"query": "引用原文说明栈的后进先出"}, ensure_ascii=False),
            }])
        tool = [message for message in payload["messages"] if message.get("role") == "tool"][0]
        result = json.loads(tool["content"])
        observed["tool_result"] = result
        # [1] is the relevant stack source; [2] is an unrelated vector hit.
        return sse_text(
            "栈遵循后进先出（LIFO），只在栈顶插入和删除元素[1][2]。"
        )

    with local_host(tmp_path, handler, qa_auto_rag=True, start_jobs=True, retrieval_limit=4) as h:
        _stack_doc, stack_rows = h.upload(stack_text, "栈与队列知识库.md", key="quality-stack")
        assert len(stack_rows) == 1
        stack_id = stack_rows[0]["id"]

        indexed_rows = []
        for index, (name, text) in enumerate(vector_docs):
            _doc_id, rows = h.upload(text, name, key=f"quality-vector-{index}")
            assert len(rows) == 1
            indexed_rows.extend(rows)
        identity = _embedding_identity()
        # Only the unrelated docs carry the current vector identity; the stack
        # material remains lexical-only (matching the legacy 2B vs current 8B case).
        install_vectors(h.app.state.rag, h.scope, indexed_rows, identity, lambda text: [1.0, 0.0])
        embed = ControlledEmbedding(identity, lambda text: [1.0, 0.0])
        h.app.state.rag.embedding = embed

        done, _ = h.ask("引用原文说明栈的后进先出")
        assert len(requests) == 2
        assert embed.calls and embed.calls[0]["query"] is True
        tool_result = observed["tool_result"]
        assert tool_result["status"] == "ok"
        titles = [row["title"] for row in tool_result["sources"]]
        assert len(titles) <= A.MAX_TOOL_RESULT_SOURCES
        assert "栈与队列知识库.md" in titles
        assert titles[0] == "栈与队列知识库.md"
        assert "后进先出" in tool_result["sources"][0]["excerpt"]
        # The second-round prompt asked for source-array order and direct support.
        assert "sources 数组的顺序就是唯一编号顺序" in requests[1]["messages"][0]["content"]

        # The model wrongly attached the unrelated vector source [2] to a stack
        # sentence; only the stack source survives and is compacted to [1].
        assert done["sources"] == [stack_id]
        assert "[1]" in done["answer"] and "[2]" not in done["answer"]
        assert done["engine"] == "augmented-rag"
        assert done["verification"] == "sources-validated"
        assert done["timings"]["retrievalStatus"] == "ok"
        assert len(done["sourceObjects"]) == 1
        assert done["sourceObjects"][0]["title"] == "栈与队列知识库.md"
