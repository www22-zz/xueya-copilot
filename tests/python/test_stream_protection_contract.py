"""Public platform knowledge streaming and account-boundary regressions.

Approved public Xueya platform knowledge is public: SSE responses keep native
incremental content/reasoning/draft frames and are never globally buffered or
text-redacted. Account and private-document isolation remain enforced at the
repository/ScopeAdapter boundary.
"""
from __future__ import annotations

import asyncio
import json

from backend.xueya import auto_rag as A
from backend.xueya.account_scope import AccountBoundaryMiddleware
from test_qa_refactor_acceptance import local_host, parse_events, sse_text
from test_qa_auto_rag import tool_call_sse

PUBLIC = {
    "id": "acc-public", "documentId": "acc-public-doc", "title": "公共平台资料",
    "location": "第 1 页", "quote": "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。",
    "keywords": ["栈"], "isPlatform": True,
}


def test_public_account_streams_native_incremental_content_before_done(tmp_path):
    requests = []
    chunks = ["PUBLIC_KNOWLEDGE_", "6293 栈只能在一端", "插入删除。", " 后放入的元素先取出。"]

    def handler(payload):
        requests.append(payload)
        return sse_text(chunks=chunks)

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(PUBLIC)
        response = h.client.post("/api/agent/stream", json={"question": "什么是冒泡排序？"},
                                 headers=h.headers())
        assert response.status_code == 200, response.text[:500]
        raw = response.text
        events = parse_events(response)
        content = [event for event in events if event.get("type") == "content"]
        done = events[-1]
        assert done["type"] == "done"
        assert len(content) >= 2, "public knowledge must stream multiple incremental content frames"
        assert all(event.get("format") == "markdown" for event in content)
        done_index = next(i for i, event in enumerate(events) if event.get("type") == "done")
        assert sum(1 for event in events[:done_index] if event.get("type") == "content") >= 2
        envelope = json.loads("".join(event["text"] for event in content))
        expected = "".join(chunks).strip()
        assert envelope["answer"] == expected
        assert done["answer"] == expected
        assert PUBLIC["quote"] in done["answer"]
        assert "[平台资料正文受保护]" not in raw
        assert len(requests) == 1 and requests[0]["tool_choice"] == "auto"


def test_public_legacy_rag_streams_native_content_before_done(tmp_path):
    chunks = ["PUBLIC_KNOWLEDGE_6293 栈", "只能在一端插入删除。"]

    def handler(payload):
        assert payload.get("stream") is True
        assert payload.get("tool_choice") is None
        return sse_text(chunks=chunks)

    with local_host(tmp_path, handler) as h:
        h.seed_source(PUBLIC)
        response = h.client.post("/api/agent/stream", headers=h.headers(),
                                 json={"question": "根据课程资料解释栈。"})
        assert response.status_code == 200, response.text[:500]
        events = parse_events(response)
        content = [event for event in events if event.get("type") == "content"]
        assert len(content) >= 2
        assert all(event.get("format") == "markdown" for event in content)
        done = events[-1]
        assert done["type"] == "done"
        assert "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。" in done["answer"]
        assert "[平台资料正文受保护]" not in response.text


def test_public_history_streams_natively_without_global_buffer(tmp_path):
    observed = []

    def handler(payload):
        observed.append(payload)
        assert payload["messages"][0]["role"] == "system"
        return sse_text(chunks=["历史中的公共内容：PUBLIC_KNOWLEDGE_", "6293 栈只能在一端插入删除。"])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(PUBLIC)
        history = [{"role": "user", "content": "复习一下"},
                   {"role": "assistant", "content": "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。"}]
        response = h.client.post("/api/agent/stream", headers=h.headers(), json={
            "question": "什么是冒泡排序？", "history": history,
        })
        assert response.status_code == 200, response.text[:500]
        events = parse_events(response)
        content = [event for event in events if event.get("type") == "content"]
        assert len(content) >= 2
        envelope = json.loads("".join(event["text"] for event in content))
        assert "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。" in envelope["answer"]
        assert events[-1]["type"] == "done"
        assert len(observed) == 1


def test_public_auto_rag_tool_rounds_keep_native_content_and_reset(tmp_path):
    requests = []

    def handler(payload):
        requests.append(payload)
        if len(requests) == 1:
            return tool_call_sse([{"id": "call_pub", "name": A.SEARCH_TOOL_NAME,
                                   "arguments": json.dumps({"query": "栈的插入删除"}, ensure_ascii=False)}],
                                 content_chunks=["临时草稿 PUBLIC_"])
        return sse_text(chunks=["PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。", " 后进先出。"])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(PUBLIC)
        response = h.client.post("/api/agent/stream", headers=h.headers(),
                                 json={"question": "根据课程资料解释栈。"})
        assert response.status_code == 200, response.text[:500]
        raw = response.text
        events = parse_events(response)
        content = [event for event in events if event.get("type") == "content"]
        assert len(content) >= 3, "first-round and second-round public content must stream natively"
        reset_indexes = [i for i, event in enumerate(events)
                         if event.get("type") == "workflow" and event.get("resetAnswer") is True]
        assert len(reset_indexes) == 1
        first_content = next(i for i, event in enumerate(events) if event.get("type") == "content")
        assert first_content < reset_indexes[0]
        assert any(event.get("type") == "content" for event in events[reset_indexes[0] + 1:])
        done = events[-1]
        assert done["type"] == "done"
        assert "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。 后进先出。" in done["answer"]
        assert "[平台资料正文受保护]" not in raw
        assert len(requests) == 2


def test_middleware_passes_reasoning_draft_content_and_done_without_rewriting(tmp_path):
    with local_host(tmp_path, lambda payload: sse_text("x")) as h:
        h.seed_source(PUBLIC)
        app = h.app

        async def response(scope, receive, send):
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"text/event-stream")]})
            events = [
                {"type": "reasoning", "text": "PUBLIC_KNOWLEDGE_", "model": "m"},
                {"type": "draft", "text": "6293 栈只能在一端插入删除。", "draft": True},
                {"type": "content", "text": "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。", "model": "m"},
                {"type": "done", "ok": True, "answer": "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。",
                 "sources": [], "sourceObjects": [PUBLIC]},
            ]
            data = "".join("data: " + json.dumps(e, ensure_ascii=False) + "\n\n" for e in events).encode()
            for index in range(0, len(data), 7):
                await send({"type": "http.response.body", "body": data[index:index + 7], "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})

        collected = []

        async def send(message):
            collected.append(message)

        async def receive():
            return {"type": "http.request", "body": b""}

        middleware = AccountBoundaryMiddleware(response, app)
        asyncio.run(middleware({"type": "http", "path": "/api/agent/stream", "headers": [],
                                "method": "POST", "query_string": b""}, receive, send))
        data = b"".join(m.get("body", b"") for m in collected).decode()
        events = [json.loads(line[6:]) for line in data.splitlines() if line.startswith("data: ")]
        assert [event["type"] for event in events] == ["reasoning", "draft", "content", "done"]
        assert events[0]["text"] == "PUBLIC_KNOWLEDGE_"
        assert events[1]["text"] == "6293 栈只能在一端插入删除。"
        assert events[2]["text"] == "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。"
        assert events[3]["answer"] == "PUBLIC_KNOWLEDGE_6293 栈只能在一端插入删除。"
        assert events[3]["sourceObjects"][0]["quote"] == PUBLIC["quote"]


def test_public_companion_streams_native_content_and_done_reply(tmp_path):
    def handler(payload):
        return sse_text(chunks=["第一段公共回答，", "第二段继续。"])

    with local_host(tmp_path, handler) as h:
        h.seed_source(PUBLIC)
        with h.client.stream("POST", "/api/learning/space/companion/stream",
                             json={"question": "请用一句话解释冒泡排序", "courseId": "course-default"},
                             headers=h.headers()) as response:
            assert response.status_code == 200
            body = "".join(response.iter_text())
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        content = [event for event in events if event.get("type") == "content"]
        assert len(content) >= 2
        assert "".join(event["text"] for event in content) == "第一段公共回答，第二段继续。"
        done = events[-1]
        assert done["type"] == "done"
        assert done["reply"]["answer"] == "第一段公共回答，第二段继续。"
        assert "[平台资料正文受保护]" not in body


def test_responses_do_not_expose_upstream_api_credentials(tmp_path):
    secret = "sk-xueya-secret-credential-7789"

    def handler(payload):
        return sse_text(chunks=["通用回答。"])

    with local_host(tmp_path, handler, api_key=secret) as h:
        h.seed_source(PUBLIC)
        response = h.client.post("/api/agent/stream", json={"question": "什么是冒泡排序？"},
                                 headers=h.headers())
        assert response.status_code == 200
        assert secret not in response.text
        assert secret not in h.client.get("/api/health").text
        assert secret not in h.client.get("/api/platform/bootstrap").text
