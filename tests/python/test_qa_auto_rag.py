"""Offline mock regressions for the opt-in model-decided on-demand RAG tool path.

No real paid API is called: the text provider is DeepSeekProvider over
httpx.MockTransport and the RAG service uses seeded local sources with
embedding disabled unless a test installs a controlled embedder.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from backend.xueya import auto_rag as A
from backend.xueya.agent import Agent
from backend.xueya.common import AppError, Scope
from backend.xueya.config import Config
from backend.xueya.platform import Platform
from backend.xueya.provider import DeepSeekProvider
from test_qa_refactor_acceptance import (
    MODEL,
    QUEUE,
    STACK,
    ControlledEmbedding,
    _embedding_identity,
    _frame,
    content_events,
    install_vectors,
    json_reply,
    local_host,
    markdown_answer,
    notice_codes,
    parse_events,
    sse_text,
)


def tool_call_sse(calls, *, content_chunks=(), reasoning=None, finish="tool_calls",
                  done=True, usage=True, repeated_identity=True, split_args=True, raw_frames=None):
    """Build an OpenAI-compatible SSE body containing fragmented tool_calls."""
    frames = []

    def add(delta=None, *, finish_reason=None, choices=None, usage_value=None):
        payload = {}
        if choices is not None:
            payload["choices"] = choices
        elif finish_reason is not None:
            payload["choices"] = [{"delta": delta or {}, "finish_reason": finish_reason}]
        else:
            payload["choices"] = [{"delta": delta or {}}]
        if usage_value is not None:
            payload["usage"] = usage_value
        frames.append(_frame(payload))

    if reasoning:
        add({"reasoning_content": reasoning})
    for chunk in content_chunks:
        add({"content": chunk})
    for index, call in enumerate(calls):
        arguments = call.get("arguments", "")
        parts = call.get("parts")
        if parts is None:
            if split_args and len(arguments) > 2:
                cut = max(1, len(arguments) // 2)
                parts = [arguments[:cut], arguments[cut:]]
            else:
                parts = [arguments]
        first = {
            "index": index,
            "function": {"name": call["name"], "arguments": parts[0] if parts else ""},
        }
        if call.get("id") is not None:
            first["id"] = call["id"]
            first["type"] = call.get("type", "function")
        add({"tool_calls": [first]})
        for part in parts[1:]:
            fragment = {"index": index, "function": {"arguments": part}}
            if repeated_identity:
                if call.get("id") is not None:
                    fragment["id"] = call["id"]
                    fragment["type"] = call.get("type", "function")
                fragment["function"]["name"] = call["name"]
            add({"tool_calls": [fragment]})
    if raw_frames is not None:
        for row in raw_frames:
            frames.append(_frame(row))
    if finish is not None:
        add({}, finish_reason=finish)
    if usage:
        add(choices=[], usage_value={"prompt_tokens": 13, "completion_tokens": 5})
    if done:
        frames.append("data: [DONE]\n\n")
    return httpx.Response(200, text="".join(frames), headers={"Content-Type": "text/event-stream"})


def offline_rag(h):
    """Disable external embedding and count actual RagService.search invocations."""
    rag = h.app.state.rag
    rag.embedding = None
    counter = {"search": 0}
    original = rag.search

    async def counted(*args, **kwargs):
        counter["search"] += 1
        return await original(*args, **kwargs)

    rag.search = counted
    return counter


def response_events(response):
    return parse_events(response)


# ---------------------------------------------------------------------------
# Feature flag off: existing retrieve-then-answer path is unchanged.
# ---------------------------------------------------------------------------
def test_auto_flag_off_keeps_legacy_retrieval_and_never_sends_tools(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        assert "tools" not in payload and "tool_choice" not in payload
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("队列遵循什么原则？")
        assert len(requests) == 1
        assert done["sources"] == [QUEUE["id"]]
        assert done["engine"] == "augmented-rag"
        assert done["timings"]["modelCalls"] == 1


# ---------------------------------------------------------------------------
# Direct SSE / JSON: one text call, zero RAG, zero embedding, no course sources.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('body', [None, {"courseId": "course-default", "scopeKind": "default"}])
def test_auto_direct_sse_is_one_text_call_without_retrieval(tmp_path, monkeypatch, body):
    requests = []

    def handler(payload):
        requests.append(payload)
        return sse_text(chunks=["快速排序", "是一种分治排序算法。"])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        def forbidden(*args, **kwargs):
            raise AssertionError('unfiltered course context may be loaded only after a tool call')

        if body:
            monkeypatch.setattr(h.app.state.agent, '_private_scope_rows', forbidden)
        done, events = h.ask("什么是快速排序？", body=body)

        assert len(requests) == 1
        payload = requests[0]
        assert payload["stream"] is True
        assert payload["tool_choice"] == "auto"
        assert [tool["function"]["name"] for tool in payload["tools"]] == [A.SEARCH_TOOL_NAME]
        assert "search_course_knowledge" in payload["messages"][0]["content"]
        serialized = json.dumps(payload, ensure_ascii=False)
        assert QUEUE["quote"] not in serialized, "decision request must not preload course source text"

        stages = [event.get("stage") for event in events if event.get("type") == "workflow"]
        assert "retrieve" not in stages
        assert markdown_answer(events) == done["answer"] == "快速排序是一种分治排序算法。"
        done_index = next(i for i, event in enumerate(events) if event.get("type") == "done")
        assert any(event.get("type") == "content" for event in events[:done_index])
        assert done["sources"] == [] and done["sourceObjects"] == [] and done["sourceDetails"] == []
        assert done["engine"] == "general-chat"
        assert done["verification"] == "general-knowledge"
        assert done["answerStatus"] == "answered"
        assert done["autoRag"]["route"] == "direct"
        assert done["skipSuggestions"] is True
        assert done["timings"]["modelCalls"] == 1
        assert done["timings"]["llmCalls"] == 1
        assert done["timings"]["ragCalls"] == 0
        assert done["timings"]["embeddingCalls"] == 0
        assert done["timings"]["toolCalls"] == 0
        assert done["timings"]["route"] == "auto-direct"
        assert done["timings"]["sourceCount"] == 0
        assert done["timings"]["decisionMs"] is not None
        assert rag_counter["search"] == 0


def test_auto_direct_json_contract_keeps_one_call_zero_retrieval(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        return sse_text("快速排序是分治算法。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        response = h.client.post("/api/agent", json={"question": "什么是快速排序？"},
                                 headers=h.headers())
        assert response.status_code == 200, response.text[:500]
        payload = response.json()
        assert payload["ok"] is True
        assert payload["answer"] == "快速排序是分治算法。"
        assert payload["sources"] == []
        assert payload["engine"] == "general-chat"
        assert payload["timings"]["modelCalls"] == 1
        assert payload["timings"]["ragCalls"] == 0
        assert len(requests) == 1
        assert requests[0]["tool_choice"] == "auto"
        assert rag_counter["search"] == 0


# ---------------------------------------------------------------------------
# Tool-call SSE: fragmented arguments, tool result pairing, second call closes tools.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('body', [None, {"courseId": "course-default", "scopeKind": "default"}])
def test_auto_tool_sse_reuses_rag_once_and_closes_tools(tmp_path, body):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([
                {"id": "call_abc", "name": A.SEARCH_TOOL_NAME,
                 "arguments": json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False)},
            ], reasoning="先查课程资料")
        assert payload["tool_choice"] == "none"
        assert [tool["function"]["name"] for tool in payload["tools"]] == [A.SEARCH_TOOL_NAME]
        messages = payload["messages"]
        assistant = [message for message in messages if message.get("role") == "assistant"][-1]
        assert assistant["tool_calls"][0]["id"] == "call_abc"
        assert assistant["tool_calls"][0]["function"]["name"] == A.SEARCH_TOOL_NAME
        assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"query": "队列遵循什么原则"}
        assert assistant["reasoning_content"] == "先查课程资料"
        tools = [message for message in messages if message.get("role") == "tool"]
        assert len(tools) == 1 and tools[0]["tool_call_id"] == "call_abc"
        result = json.loads(tools[0]["content"])
        assert result["status"] == "ok"
        assert result["sources"][0]["source_id"] == QUEUE["id"]
        assert result["sources"][0]["title"] == QUEUE["title"]
        assert "quote" not in result["sources"][0]
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, events = h.ask("按当前课程资料说明队列原则并引用来源", body=body)

        assert len(requests) == 2
        assert requests[0]["tool_choice"] == "auto"
        assert requests[1]["tool_choice"] == "none"
        assert rag_counter["search"] == 1
        assert done["answer"] == "队列遵循先进先出[1]。"
        assert done["sources"] == [QUEUE["id"]]
        assert done["engine"] == "augmented-rag"
        assert done["verification"] == "sources-validated"
        assert done["timings"]["modelCalls"] == 2
        assert done["timings"]["llmCalls"] == 2
        assert done["timings"]["ragCalls"] == 1
        assert done["timings"]["toolCalls"] == 1
        assert done["timings"]["route"] == "auto-tool"
        assert done["timings"]["retrievalStatus"] == "ok"
        assert done["timings"]["sourceCount"] == 1
        assert done["autoRag"]["route"] == "tool"
        assert done["skipSuggestions"] is True
        assert done["autoRag"]["toolCalls"] == 1
        assert done["toolCalls"][0]["tool"] == A.SEARCH_TOOL_NAME
        assert done["toolCalls"][0]["status"] == "completed"
        assert "先查课程资料" not in done["answer"]
        stages = [event.get("stage") for event in events if event.get("type") == "workflow"]
        assert "retrieve" in stages


def test_auto_tool_mixed_content_stream_emits_reset_before_final_answer(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([
                {"id": "call_mix", "name": A.SEARCH_TOOL_NAME,
                 "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)},
            ], content_chunks=["草稿答案", "不应保留"])
        return sse_text("最终答案[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, events = h.ask("请根据课程资料核对队列原则")
        assert len(requests) == 2
        reset_indexes = [i for i, event in enumerate(events)
                         if event.get("type") == "workflow" and event.get("resetAnswer") is True]
        assert len(reset_indexes) == 1
        first_content = next(i for i, event in enumerate(events) if event.get("type") == "content")
        assert first_content < reset_indexes[0]
        assert any(event.get("type") == "content" for event in events[reset_indexes[0] + 1:])
        assert done["answer"] == "最终答案[1]。"
        assert "草稿答案" not in done["answer"]
        assert done["sources"] == [QUEUE["id"]]


# ---------------------------------------------------------------------------
# Tool-call safety: multiple/duplicate/unknown/invalid/overlong calls.
# ---------------------------------------------------------------------------
def test_auto_duplicate_tool_calls_execute_at_most_one_search_and_reject_extra(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            call = {"id": "call_dup1", "name": A.SEARCH_TOOL_NAME,
                    "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}
            return tool_call_sse([call, {**call, "id": "call_dup2"}])
        tools = [message for message in payload["messages"] if message.get("role") == "tool"]
        assert [message["tool_call_id"] for message in tools] == ["call_dup1", "call_dup2"]
        assert json.loads(tools[0]["content"])["status"] == "ok"
        rejection = json.loads(tools[1]["content"])
        assert rejection == {"status": "error", "reason": "DUPLICATE_TOOL_CALL", "sources": []}
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按课程资料说明队列")
        assert len(requests) == 2 and rag_counter["search"] == 1
        assert done["sources"] == [QUEUE["id"]]
        assert done["timings"]["toolCalls"] == 2


def test_auto_multiple_valid_tool_calls_reject_over_budget_without_second_search(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([
                {"id": "call_a", "name": A.SEARCH_TOOL_NAME,
                 "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)},
                {"id": "call_b", "name": A.SEARCH_TOOL_NAME,
                 "arguments": json.dumps({"query": "栈后进先出"}, ensure_ascii=False)},
            ])
        tools = [message for message in payload["messages"] if message.get("role") == "tool"]
        assert json.loads(tools[0]["content"])["status"] == "ok"
        assert json.loads(tools[1]["content"]) == {
            "status": "error", "reason": "TOOL_BUDGET_EXCEEDED", "sources": []}
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        h.seed_source(STACK)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按课程资料回答问题")
        assert len(requests) == 2 and rag_counter["search"] == 1
        assert done["sources"] == [QUEUE["id"]]


@pytest.mark.parametrize("calls,expected_reason", [
    ([{"id": "call_x", "name": "delete_everything", "arguments": '{"query": "x"}'}], "TOOL_FORBIDDEN"),
    ([{"id": "call_x", "name": A.SEARCH_TOOL_NAME, "arguments": '{"query": ', "split_args": False}],
     "INVALID_TOOL_ARGUMENTS"),
    ([{"id": "call_x", "name": A.SEARCH_TOOL_NAME, "arguments": '{"query": "x", "userId": "other"}',
       "split_args": False}], "INVALID_TOOL_ARGUMENTS"),
    ([{"id": "call_x", "name": A.SEARCH_TOOL_NAME, "arguments": json.dumps({"query": "x" * 513})}],
     "INVALID_TOOL_ARGUMENTS"),
    ([{"id": "call_x", "name": A.SEARCH_TOOL_NAME, "arguments": '{"query": ""}', "split_args": False}],
     "INVALID_TOOL_ARGUMENTS"),
])
def test_auto_invalid_or_unknown_tool_never_executes_retrieval_or_second_call(tmp_path, calls, expected_reason):
    requests = []

    def handler(payload):
        requests.append(payload)
        return tool_call_sse(calls)

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, events = h.ask("按资料回答问题")
        assert len(requests) == 1, "invalid tool calls must not trigger a second model call"
        assert rag_counter["search"] == 0
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == expected_reason
        assert done["sources"] == []
        assert done["timings"]["modelCalls"] == 1
        assert done["timings"]["ragCalls"] == 0
        assert "TOOL_CALL_REJECTED" in notice_codes(done)


def test_auto_too_many_or_structurally_broken_tool_calls_are_fatal(tmp_path):
    calls = [{"id": f"call_{index}", "name": A.SEARCH_TOOL_NAME,
              "arguments": json.dumps({"query": "队列"})} for index in range(A.MAX_TOOL_CALLS + 1)]
    requests = []

    def handler(payload):
        requests.append(payload)
        return tool_call_sse(calls, split_args=False)

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按资料回答问题")
        assert len(requests) == 1
        assert rag_counter["search"] == 0
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "TOOL_BUDGET_EXCEEDED"
        assert done["timings"]["toolCalls"] == len(calls)


def test_auto_missing_tool_call_id_is_protocol_error_without_retrieval(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        return tool_call_sse([{"id": None, "name": A.SEARCH_TOOL_NAME,
                               "arguments": '{"query": "队列"}', "split_args": False}])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按资料回答问题")
        assert len(requests) == 1 and rag_counter["search"] == 0
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_INVALID_RESPONSE"


# ---------------------------------------------------------------------------
# Empty retrieval, weak lexical evidence, and permission isolation.
# ---------------------------------------------------------------------------
def test_auto_tool_empty_retrieval_answers_without_sources_or_fake_citations(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_empty", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "量子纠缠的定义"}, ensure_ascii=False)}])
        result = json.loads([m for m in payload["messages"] if m.get("role") == "tool"][0]["content"])
        assert result == {"status": "empty", "sources": []}
        return sse_text("课程资料中没有找到依据；按通用知识，队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("量子纠缠在课程资料里怎么讲？")
        assert len(requests) == 2 and rag_counter["search"] == 1
        assert done["sources"] == []
        assert "[1]" not in done["answer"]
        assert done["engine"] == "general-chat"
        assert done["verification"] == "general-knowledge"
        assert done["timings"]["retrievalStatus"] == "empty"


@pytest.mark.parametrize('body', [None, {"courseId": "course-default", "scopeKind": "default"}])
def test_auto_foreign_course_source_never_reaches_tool_result_or_answer(tmp_path, body):
    secret = "OTHERCOURSE-AUTORAG-SECRET-91"
    foreign = {"id": "foreign-auto", "documentId": "foreign-auto-doc", "title": "其他课程资料",
               "location": "另一门课", "quote": "广域共识协议 " + secret,
               "keywords": ["广域共识协议"]}
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_f", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "广域共识协议"}, ensure_ascii=False)}])
        assert secret not in json.dumps(payload, ensure_ascii=False)
        result = json.loads([m for m in payload["messages"] if m.get("role") == "tool"][0]["content"])
        assert result == {"status": "empty", "sources": []}
        return sse_text("当前课程资料中没有找到相关依据。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(foreign, course_id="other-course")
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("按当前课程资料说明广域共识协议", body=body)
        assert secret not in json.dumps(done, ensure_ascii=False)
        assert done["sources"] == []


# ---------------------------------------------------------------------------
# Routing/safety precedence with the flag enabled.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('body', [None, {"courseId": "course-default", "scopeKind": "default"}])
def test_auto_flag_on_keeps_strict_fail_closed_and_never_sends_tools(tmp_path, body):
    requests = []

    def handler(payload):
        requests.append(payload)
        raise AssertionError("no evidence in strict mode must not call the model")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, events = h.ask("只根据资料回答：量子纠缠的定义是什么？", body=body)
        assert requests == []
        assert done["sourcePolicy"] == "strict"
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "INSUFFICIENT_EVIDENCE"
        assert done["sources"] == []
        assert not any(event.get("type") == "content" for event in events)


def test_auto_flag_on_keeps_explicit_selection_on_legacy_path(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        assert "tools" not in payload
        data = json.loads(payload["messages"][-1]["content"].split("\n", 1)[1])
        assert [row["text"] for row in data["sources"]] == [QUEUE["quote"]]
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        h.seed_source(STACK)
        offline_rag(h)
        done, _ = h.ask("队列遵循什么原则？",
                        body={"documentIds": [QUEUE["documentId"]], "scopeKind": "explicit"})
        assert len(requests) == 1
        assert done["sources"] == [QUEUE["id"]]
        assert done["engine"] == "augmented-rag"


@pytest.mark.parametrize('body', [{"webSearch": True}, {"courseId": "course-default", "scopeKind": "default", "webSearch": True}])
def test_auto_flag_on_keeps_web_search_on_legacy_path(tmp_path, monkeypatch, body):
    requests = []

    async def fake_search(query, limit=5, api_key=None):
        return {"sources": [], "warnings": []}

    monkeypatch.setattr("backend.xueya.web_search.search_tavily", fake_search)

    def handler(payload):
        requests.append(payload)
        assert "tools" not in payload
        return sse_text("队列遵循先进先出[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("请联网核对队列原则", body=body)
        assert len(requests) == 1
        assert done["sources"] == [QUEUE["id"]]


def test_auto_flag_on_keeps_system_guide_and_personal_data_paths(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        raise AssertionError("guide should answer from the local guide index, not the text model")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        offline_rag(h)
        done, _ = h.ask("算法练习在哪里？")
        assert requests == []
        assert done["engine"] in ("system-guide", "guide-not-found", "local-guide")


# ---------------------------------------------------------------------------
# Failures, timeouts, truncation, budget and cancellation.
# ---------------------------------------------------------------------------
def test_auto_truncated_tool_call_stream_never_retrieves(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        return tool_call_sse([{"id": "call_t", "name": A.SEARCH_TOOL_NAME,
                               "arguments": '{"query": "队列"}'}],
                             finish=None, done=False, usage=False)

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按资料说明队列")
        assert len(requests) == 1 and rag_counter["search"] == 0
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_INCOMPLETE"
        assert done["timings"]["failure"] == "AI_INCOMPLETE"
        assert done["timings"]["activeStage"] in ("generate", None)


def test_auto_first_round_timeout_is_not_retried_and_no_retrieval(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        raise httpx.ReadTimeout("controlled timeout")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("什么是快速排序？")
        assert len(requests) == 1 and rag_counter["search"] == 0
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_TIMEOUT"
        assert done["sources"] == []


def test_auto_model_budget_is_shared_across_both_rounds(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_b", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        raise AssertionError("second model call must be denied by the shared run budget")

    with local_host(tmp_path, handler, qa_auto_rag=True, run_model_calls=1) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        done, _ = h.ask("按资料说明队列")
        assert len(requests) == 1
        assert rag_counter["search"] == 1
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_MODEL_BUDGET_EXCEEDED"
        assert done["timings"]["modelCalls"] == 1
        assert done["timings"]["ragCalls"] == 1


def test_auto_retrieval_exception_returns_structured_error_and_allows_one_answer(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_err", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        result = json.loads([m for m in payload["messages"] if m.get("role") == "tool"][0]["content"])
        assert result["status"] == "error" and result["sources"] == []
        assert result["reason"]
        return sse_text("检索暂时不可用，以下为通用知识回答。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag = h.app.state.rag
        rag.embedding = None

        async def broken(*args, **kwargs):
            raise httpx.ReadTimeout("controlled retrieval timeout")

        rag.search = broken
        done, _ = h.ask("按课程资料说明队列原则")
        assert len(requests) == 2
        assert done["engine"] == "general-chat"
        assert done["sources"] == []
        assert done["answerStatus"] == "answered"
        assert "AUTO_RAG_RETRIEVAL_ERROR" in notice_codes(done)
        assert done["timings"]["ragCalls"] == 1
        assert done["timings"]["retrievalStatus"] == "error"


def test_auto_second_round_unexpected_tool_call_is_terminal_without_third_request(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_s", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
        return tool_call_sse([{"id": "call_again", "name": A.SEARCH_TOOL_NAME,
                               "arguments": json.dumps({"query": "再查一次"}, ensure_ascii=False)}])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        done, _ = h.ask("按资料说明队列")
        assert len(requests) == 2, "tool_choice=none must never lead to a third model request"
        assert done["answerStatus"] == "unavailable"
        assert done["reason"] == "AI_UNEXPECTED_TOOL_CALL"
        assert done["sources"] == []


@pytest.mark.asyncio
async def test_auto_stale_evidence_during_second_stream_retracts_answer(platform):
    source = dict(QUEUE)
    scope = platform.scope()
    platform.repo.put(scope, "source", source["id"], source, 0)
    rag = __import__("backend.xueya.rag_service", fromlist=["RagService"]).RagService(platform)
    rag.embedding = None

    class Model:
        config = Config(api_key="offline-only", model=MODEL, qa_auto_rag=True)
        supports_native_tools = True

        def __init__(self):
            self.calls = []

        async def stream(self, messages, **options):
            self.calls.append((messages, options))
            if len(self.calls) == 1:
                tool_call = {"id": "call_stale", "type": "function",
                             "function": {"name": A.SEARCH_TOOL_NAME,
                                          "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}}
                yield {"type": "tool_calls", "toolCalls": [tool_call], "finishReason": "tool_calls", "model": MODEL}
                return
            yield {"type": "content", "text": "部分依据旧资料正文", "model": MODEL}
            platform.repo.put(scope, "source", source["id"], {**source, "quote": "已被修改的内容"}, 1)
            yield {"type": "content", "text": "之后的正文", "model": MODEL}

    model = Model()
    agent = Agent(model, platform)
    agent.rag = rag
    events = [event async for event in agent.workflow({"question": "按资料说明队列原则"})]
    done = events[-1]
    assert len(model.calls) == 2
    assert done["answerStatus"] == "stale"
    assert done["reason"] == "STALE_EVIDENCE"
    assert done["sources"] == []
    assert "STALE_EVIDENCE" in notice_codes(done)
    assert "旧资料正文" not in json.dumps(done.get("sourceObjects") or [], ensure_ascii=False)


# ---------------------------------------------------------------------------
# Provider wire protocol unit tests.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_provider_aggregates_tool_fragments_without_parsing_partial_json():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        frames = [
            {"choices": [{"delta": {"reasoning_content": "思考片段"}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1", "type": "function",
                 "function": {"name": "search_course_knowledge", "arguments": '{"query": "队'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1", "type": "function",
                 "function": {"name": "search_course_knowledge", "arguments": '列"}'}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 8}},
        ]
        raw = "".join(_frame(row) for row in frames) + "data: [DONE]\n\n"
        return httpx.Response(200, text=raw, headers={"Content-Type": "text/event-stream"})

    provider = DeepSeekProvider(
        Config(api_key="offline-only", model=MODEL),
        transport=httpx.MockTransport(handler),
    )
    events = [event async for event in provider.stream(
        [{"role": "user", "content": "test"}],
        tools=[A.SEARCH_TOOL], tool_choice="auto",
    )]
    assert [event["type"] for event in events] == ["reasoning", "tool_calls"]
    tool_event = events[-1]
    assert tool_event["finishReason"] == "tool_calls"
    calls = tool_event["toolCalls"]
    assert len(calls) == 1
    assert calls[0] == {
        "id": "call_1", "type": "function",
        "function": {"name": "search_course_knowledge", "arguments": '{"query": "队列"}'},
    }
    assert seen[0]["tools"] == [A.SEARCH_TOOL]
    assert seen[0]["tool_choice"] == "auto"
    assert seen[0]["stream"] is True


@pytest.mark.asyncio
async def test_provider_rejects_tool_calls_when_tools_not_allowed_or_disabled():
    raw = (
        _frame({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "search_course_knowledge", "arguments": '{"query": "队列"}'}}]}}]})
        + _frame({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]})
        + "data: [DONE]\n\n"
    )
    provider = DeepSeekProvider(
        Config(api_key="offline-only", model=MODEL),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=raw)),
    )
    with pytest.raises(AppError) as first:
        _ = [event async for event in provider.stream([{"role": "user", "content": "x"}])]
    assert first.value.code == "AI_UNEXPECTED_TOOL_CALL"
    with pytest.raises(AppError) as second:
        _ = [event async for event in provider.stream(
            [{"role": "user", "content": "x"}], tools=[A.SEARCH_TOOL], tool_choice="none")]
    assert second.value.code == "AI_UNEXPECTED_TOOL_CALL"


@pytest.mark.asyncio
async def test_provider_rejects_tool_fragments_without_terminal_finish_reason():
    raw = (
        _frame({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "search_course_knowledge", "arguments": '{"query": "队列"}'}}]}}]})
        + "data: [DONE]\n\n"
    )
    provider = DeepSeekProvider(
        Config(api_key="offline-only", model=MODEL),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=raw)),
    )
    with pytest.raises(AppError) as error:
        _ = [event async for event in provider.stream(
            [{"role": "user", "content": "x"}], tools=[A.SEARCH_TOOL], tool_choice="auto")]
    assert error.value.code == "AI_INVALID_RESPONSE"


@pytest.mark.asyncio
async def test_provider_error_then_ledger_not_successful_for_bad_finish_reason():
    raw = (
        _frame({"choices": [{"delta": {"content": "partial"}, "finish_reason": "length"}]})
        + "data: [DONE]\n\n"
    )
    provider = DeepSeekProvider(
        Config(api_key="offline-only", model=MODEL),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=raw)),
    )
    with pytest.raises(AppError) as error:
        _ = [event async for event in provider.stream([{"role": "user", "content": "x"}])]
    assert error.value.code == "AI_TRUNCATED"


# ---------------------------------------------------------------------------
# Tool helper validation.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("value,expected", [
    ('{"query": " Dijkstra "}', "Dijkstra"),
    ({"query": "冒泡排序"}, "冒泡排序"),
])
def test_validate_search_arguments_accepts_only_query(value, expected):
    assert A.validate_search_arguments(value) == expected


@pytest.mark.parametrize("value", [
    '{"query": "x", "courseId": "other"}',
    '{"query": 1}',
    '{"query": ""}',
    '{"query": "' + "x" * 513 + '"}',
    '[]',
    'not json',
    {"query": "x", "extra": True},
])
def test_validate_search_arguments_rejects_non_whitelisted_or_oversized(value):
    with pytest.raises(AppError) as error:
        A.validate_search_arguments(value)
    assert error.value.code == "INVALID_TOOL_ARGUMENTS"

