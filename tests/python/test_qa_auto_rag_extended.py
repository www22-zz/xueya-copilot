"""Additional mock regressions for the opt-in on-demand RAG tool path."""
from __future__ import annotations

import json

import httpx
import pytest

from backend.xueya import auto_rag as A
from test_qa_auto_rag import offline_rag, tool_call_sse
from test_qa_refactor_acceptance import (
    QUEUE,
    ControlledEmbedding,
    _embedding_identity,
    _frame,
    install_vectors,
    local_host,
    notice_codes,
    sse_text,
)


def test_auto_direct_path_never_embeds_but_tool_path_embeds_once(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if any(message.get("role") == "tool" for message in payload["messages"]):
            return sse_text("队列遵循先进先出[1]。")
        user_raw = payload["messages"][-1]["content"].split("\n", 1)[1]
        data = json.loads(user_raw)
        question = data.get("question", "")
        if "按资料" in question:
            return tool_call_sse([{"id": "call_vec", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False)}])
        return sse_text("哈希冲突是不同键映射到同一槽位。")

    with local_host(tmp_path, handler, qa_auto_rag=True, start_jobs=True) as h:
        _doc_id, rows = h.upload("队列遵循先进先出：队尾入队，队首出队。\n", "队列.md", key="auto-vec")
        identity = _embedding_identity()
        embed = ControlledEmbedding(identity, lambda text: [1.0, 0.0])
        install_vectors(h.app.state.rag, h.scope, rows, identity, lambda text: [1.0, 0.0])
        h.app.state.rag.embedding = embed

        direct, _ = h.ask("哈希冲突是什么？")
        assert direct["answerStatus"] == "answered"
        assert direct["sources"] == []
        assert embed.calls == [], "direct answer must not trigger query embedding"
        assert len(requests) == 1

        tool_done, _ = h.ask("按资料说明队列原则")
        assert len(requests) == 3, "one tool round-trip adds exactly one follow-up request"
        assert len(embed.calls) == 1, "query embedding happens only for the real tool retrieval"
        assert embed.calls[0]["query"] is True
        assert tool_done["sources"] == [rows[0]["id"]]
        assert tool_done["answer"] == "队列遵循先进先出[1]。"
        assert tool_done["timings"]["embeddingCalls"] == 1
        assert tool_done["timings"]["ragCalls"] == 1


def test_auto_weak_lexical_sources_are_filtered_before_tool_result(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_weak", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "什么是迪杰斯特拉算法"}, ensure_ascii=False)}])
        result = json.loads([m for m in payload["messages"] if m.get("role") == "tool"][0]["content"])
        assert result == {"status": "empty", "sources": []}
        return sse_text("课程资料没有迪杰斯特拉算法的相关依据。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source({"id": "weak-alg", "documentId": "weak-doc", "title": "算法设计基础",
                       "location": "第 1 页",
                       "quote": "算法是解决问题的有限步骤，算法设计分析时间复杂度与正确性。"})
        rag_counter = offline_rag(h)
        done, _ = h.ask("什么是迪杰斯特拉算法")
        assert len(requests) == 2 and rag_counter["search"] == 1
        assert done["sources"] == []
        assert done["answerStatus"] == "answered"
        assert done["timings"]["retrievalStatus"] == "empty"
        assert "weak-alg" not in json.dumps(done, ensure_ascii=False)


def test_auto_followup_uses_model_query_without_extra_rewrite_call(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            data = json.loads(payload["messages"][-1]["content"].split("\n", 1)[1])
            assert any("什么是队列" in str(item.get("content")) for item in data["history"])
            return tool_call_sse([{"id": "call_follow", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False)}])
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("上一段讲的队列原则是什么？",
                        body={"history": [{"role": "user", "content": "什么是队列"},
                                          {"role": "assistant", "content": "队列是一种线性表。"}]})
        assert len(requests) == 2, "no additional rewrite/classification model call"
        assert rag_counter["search"] == 1
        assert done["sources"] == [QUEUE["id"]]


def test_auto_mixed_content_with_invalid_tool_call_resets_draft_and_fails_closed(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        return tool_call_sse([{"id": "call_bad", "name": A.SEARCH_TOOL_NAME,
                               "arguments": '{"query": ', "split_args": False}],
                             content_chunks=["草稿内容"])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, events = h.ask("按资料说明队列")
        assert len(requests) == 1 and rag_counter["search"] == 0
        assert any(event.get("type") == "workflow" and event.get("resetAnswer") is True for event in events)
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "INVALID_TOOL_ARGUMENTS"
        assert done["sources"] == []
        assert "草稿内容" not in done["answer"]


def test_auto_second_round_truncation_returns_partial_without_retry(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_p", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        return sse_text("已生成半段[1]。", finish=None, usage=False, done=False)

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("按资料说明队列")
        assert len(requests) == 2
        assert done["answerStatus"] == "partial"
        assert done["reason"] == "AI_INCOMPLETE"
        assert done["sources"] == [QUEUE["id"]]
        assert "ANSWER_PARTIAL" in notice_codes(done)


def test_auto_tool_result_never_leaks_internal_metadata(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_meta", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        tool = [m for m in payload["messages"] if m.get("role") == "tool"][0]
        result = json.loads(tool["content"])
        row = result["sources"][0]
        assert set(row) == {"source_id", "title", "excerpt", "location"}
        for hidden in ("documentId", "fileHash", "textHash", "blockId", "start", "end", "quote",
                       "scopeOrigin", "isPlatform", "version"):
            assert hidden not in row
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("按资料说明队列")
        assert done["sources"] == [QUEUE["id"]]


def test_auto_second_round_reasoning_only_is_unavailable_empty(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_r", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        raw = (_frame({"choices": [{"delta": {"reasoning_content": "只有思考没有正文"}}]})
               + _frame({"choices": [{"delta": {}, "finish_reason": "stop"}]})
               + "data: [DONE]\n\n")
        return httpx.Response(200, text=raw, headers={"Content-Type": "text/event-stream"})

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, events = h.ask("按资料说明队列")
        assert len(requests) == 2
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_EMPTY"
        assert done["sources"] == []
        assert any(event.get("type") == "reasoning" for event in events)
        assert "只有思考" not in done["answer"]
