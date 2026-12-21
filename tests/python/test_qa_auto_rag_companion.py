"""Companion (Xiaoya) and cancellation/streaming regressions for auto-RAG."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from backend.xueya import auto_rag as A
from backend.xueya.agent import Agent
from backend.xueya.config import Config
from backend.xueya.platform import Platform
from backend.xueya.provider import DeepSeekProvider
from test_qa_auto_rag import offline_rag, tool_call_sse
from test_qa_refactor_acceptance import (
    MODEL,
    QUEUE,
    local_host,
    markdown_answer,
    sse_text,
)


def companion_sse(h, payload):
    with h.client.stream("POST", "/api/learning/space/companion/stream", json=payload,
                         headers=h.headers()) as response:
        assert response.status_code == 200, response.text
        body = "".join(response.iter_text())
    assert "text/event-stream" in response.headers.get("content-type", "")
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def test_companion_auto_direct_sse_and_json_use_one_call_no_retrieval(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        return sse_text(chunks=["冒泡排序", "通过相邻元素交换排序。"])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        payload = {"question": "请用一句话解释冒泡排序", "courseId": "course-default"}
        events = companion_sse(h, payload)
        assert events[-1]["type"] == "done"
        reply = events[-1]["reply"]
        assert reply["status"] == "ok" and reply["route"] == "general"
        assert reply["engine"] == "general-chat"
        assert reply["sources"] == []
        assert "冒泡排序通过相邻元素交换排序。" in reply["answer"]
        assert reply["autoRag"]["route"] == "direct"
        assert len(requests) == 1 and rag_counter["search"] == 0
        assert requests[0]["tool_choice"] == "auto"

        requests.clear()
        json_response = h.client.post("/api/learning/space/companion/chat", json=payload, headers=h.headers())
        assert json_response.status_code == 200
        reply_json = json_response.json()["reply"]
        assert reply_json["engine"] == "general-chat"
        assert reply_json["sources"] == []
        assert len(requests) == 1 and rag_counter["search"] == 0


def test_companion_auto_tool_sse_and_json_pair_tool_result(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if any(message.get("role") == "tool" for message in payload["messages"]):
            assert payload["tool_choice"] == "none"
            tool = [m for m in payload["messages"] if m["role"] == "tool"][0]
            assert tool["tool_call_id"] == "call_comp"
            assert json.loads(tool["content"])["sources"][0]["source_id"] == QUEUE["id"]
            return sse_text("队列遵循先进先出[1]。")
        return tool_call_sse([{"id": "call_comp", "name": A.SEARCH_TOOL_NAME,
                               "arguments": json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False)}])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        rag_counter = offline_rag(h)
        payload = {"question": "按课程资料说明队列原则", "courseId": "course-default"}
        events = companion_sse(h, payload)
        reply = events[-1]["reply"]
        assert events[-1]["type"] == "done"
        assert reply["status"] == "ok" and reply["route"] == "general"
        assert reply["engine"] == "augmented-rag"
        assert reply["answer"] == "队列遵循先进先出[1]。"
        assert [source["id"] for source in reply["sources"]] == [QUEUE["id"]]
        assert reply["autoRag"]["route"] == "tool"
        assert len(requests) == 2 and rag_counter["search"] == 1

        requests.clear()
        rag_counter["search"] = 0
        json_response = h.client.post("/api/learning/space/companion/chat", json=payload, headers=h.headers())
        reply_json = json_response.json()["reply"]
        assert reply_json["engine"] == "augmented-rag"
        assert [source["id"] for source in reply_json["sources"]] == [QUEUE["id"]]
        assert len(requests) == 2 and rag_counter["search"] == 1


def test_companion_auto_mixed_stream_emits_reset_and_no_duplicate_answer(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_cm", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}],
                                 content_chunks=["草稿"])
        return sse_text("最终回答[1]。")

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        offline_rag(h)
        events = companion_sse(h, {"question": "按课程资料说明队列原则", "courseId": "course-default"})
        reset = [event for event in events
                 if event.get("type") == "workflow" and event.get("resetAnswer") is True]
        assert len(reset) == 1
        reply = events[-1]["reply"]
        assert reply["answer"] == "最终回答[1]。"
        assert "草稿" not in reply["answer"]
        assert [source["id"] for source in reply["sources"]] == [QUEUE["id"]]


def test_companion_auto_flag_off_keeps_legacy_general_call_without_tools(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        assert "tools" not in payload
        return sse_text("通用回答。")

    with local_host(tmp_path, handler) as h:
        events = companion_sse(h, {"question": "什么是快速排序？", "courseId": "course-default"})
        assert events[-1]["reply"]["engine"] == "general-chat"
        assert len(requests) == 1


@pytest.mark.asyncio
async def test_auto_direct_sse_streams_content_before_completion_without_retrieval(platform):
    started, release = asyncio.Event(), asyncio.Event()

    class Model:
        config = Config(api_key="offline-only", model=MODEL, qa_auto_rag=True)
        supports_native_tools = True

        def __init__(self):
            self.calls = []

        async def stream(self, messages, **options):
            self.calls.append(options)
            assert options.get("tool_choice") == "auto"
            yield {"type": "content", "text": "第一段", "model": MODEL}
            started.set()
            await release.wait()
            yield {"type": "content", "text": "第二段。", "model": MODEL}

    model = Model()
    agent = Agent(model, platform)
    from backend.xueya.rag_service import RagService
    agent.rag = RagService(platform)
    events = []

    async def consume():
        async for event in agent.workflow({"question": "什么是渐进式按需回答？"}):
            events.append(event)

    task = asyncio.create_task(consume())
    try:
        await asyncio.wait_for(started.wait(), 5)
        for _ in range(200):
            if any(event.get("type") == "content" for event in events):
                break
            await asyncio.sleep(0.01)
        assert any(event.get("type") == "content" for event in events)
        assert not any(event.get("type") == "done" for event in events)
        release.set()
        await asyncio.wait_for(task, 5)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    done = events[-1]
    assert done["answer"] == "第一段第二段。"
    assert done["sources"] == []
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_provider_stream_cancellation_releases_api_permit_and_closes_upstream(tmp_path):
    class BlockingStream(httpx.AsyncByteStream):
        def __init__(self):
            self.started = asyncio.Event()
            self.closed = False

        async def __aiter__(self):
            self.started.set()
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    stream = BlockingStream()
    platform = Platform(tmp_path / "cancel-data")
    try:
        provider = DeepSeekProvider(
            Config(api_key="offline-only", model=MODEL, api_slots=2),
            platform,
            transport=httpx.MockTransport(lambda request: httpx.Response(
                200, stream=stream, headers={"Content-Type": "text/event-stream"})),
        )
        events = []

        async def run():
            async for event in provider.stream(
                    [{"role": "user", "content": "hi"}], scope=platform.scope(),
                    tools=[A.SEARCH_TOOL], tool_choice="auto"):
                events.append(event)

        task = asyncio.create_task(run())
        await asyncio.wait_for(stream.started.wait(), 5)
        for _ in range(200):
            if events:
                break
            await asyncio.sleep(0.01)
        assert events and events[0]["text"] == "first"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        for _ in range(100):
            if platform.resources.stats()["active"]["api"] == 0:
                break
            await asyncio.sleep(0.01)
        assert platform.resources.stats()["active"]["api"] == 0
        assert stream.closed is True
    finally:
        await platform.close()


@pytest.mark.asyncio
async def test_auto_cancellation_mid_direct_stream_records_cancelled_run(platform):
    started, block = asyncio.Event(), asyncio.Event()

    class Model:
        config = Config(api_key="offline-only", model=MODEL, qa_auto_rag=True)
        supports_native_tools = True

        async def stream(self, messages, **options):
            yield {"type": "content", "text": "已收到但会被取消", "model": MODEL}
            started.set()
            await block.wait()
            yield {"type": "content", "text": "不会到达", "model": MODEL}

    platform.repo.put(platform.scope(), "source", QUEUE["id"], QUEUE, 0)
    agent = Agent(Model(), platform)
    from backend.xueya.rag_service import RagService
    agent.rag = RagService(platform)

    async def consume():
        async for _ in agent.workflow({"question": "什么是取消测试？"}):
            pass

    task = asyncio.create_task(consume())
    await asyncio.wait_for(started.wait(), 5)
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    runs = platform.repo.all(platform.scope(), "run")
    assert runs and runs[-1]["status"] == "cancelled"
    assert runs[-1]["failure"] == "STREAM_CANCELLED"
    assert (runs[-1].get("result") or {}).get("answer") is None


@pytest.mark.asyncio
async def test_auto_cancellation_mid_second_round_keeps_tool_run_cancelled(tmp_path):
    class Model:
        config = Config(api_key="offline-only", model=MODEL, qa_auto_rag=True)
        supports_native_tools = True

        def __init__(self):
            self.calls = 0

        async def stream(self, messages, **options):
            self.calls += 1
            if self.calls == 1:
                tool_call = {"id": "call_c", "type": "function",
                             "function": {"name": A.SEARCH_TOOL_NAME,
                                          "arguments": '{"query": "队列原则"}'}}
                yield {"type": "tool_calls", "toolCalls": [tool_call],
                       "finishReason": "tool_calls", "model": MODEL}
                return
            yield {"type": "content", "text": "第二段已开始", "model": MODEL}
            await asyncio.Event().wait()

    platform = Platform(tmp_path / "cancel-tool-data")
    try:
        scope = platform.scope()
        platform.repo.put(scope, "source", QUEUE["id"], QUEUE, 0)
        model = Model()
        agent = Agent(model, platform)
        from backend.xueya.rag_service import RagService
        rag = RagService(platform)
        rag.embedding = None
        agent.rag = rag
        events = []

        async def consume():
            async for event in agent.workflow({"question": "按资料说明队列原则"}):
                events.append(event)

        task = asyncio.create_task(consume())
        for _ in range(200):
            if any(event.get("type") == "content" for event in events):
                break
            await asyncio.sleep(0.01)
        assert any(event.get("type") == "content" for event in events)
        assert model.calls == 2
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        runs = platform.repo.all(scope, "run")
        assert runs and runs[-1]["status"] == "cancelled"
        assert runs[-1]["failure"] == "STREAM_CANCELLED"
        assert model.calls == 2, "cancellation must never start a third model request"
    finally:
        await platform.close()


def test_auto_second_round_reasoning_only_is_unavailable_empty(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_r", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": '{"query": "队列原则"}', "split_args": False}])
        raw = ('data: {"choices":[{"delta":{"reasoning_content":"只有思考没有正文"}}]}\n\n'
               'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
               'data: [DONE]\n\n')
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
