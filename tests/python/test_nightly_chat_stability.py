"""Nightly AI chat stability stress tests (mock provider only, offline).

Covers multi-user/same-user concurrency, cancellation/timeout cleanup,
transport/SSE failures, malformed model output, history/course/account
isolation and repeated resource release.  Every model call is served by a
deterministic ``httpx.MockTransport``; the HTTP layer is exercised through
``httpx.ASGITransport`` so no socket or external network is opened.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import shutil
import tempfile
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from backend.xueya import auto_rag as A
from backend.xueya.account_scope import account_owner, bind_owner
from backend.xueya.app import create_app
from backend.xueya.common import AppError
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider
from test_qa_auto_rag import tool_call_sse
from test_qa_refactor_acceptance import (
    MODEL,
    QUEUE,
    content_events,
    markdown_answer,
    notice_codes,
    parse_events,
    sse_text,
)

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Learning123"


# ---------------------------------------------------------------------------
# Shared mock/HTTP helpers
# ---------------------------------------------------------------------------
def frame(payload):
    return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8")


def content_frame(text):
    return frame({"choices": [{"delta": {"content": text}}]})


def json_data(payload):
    """Parse the untrusted JSON data block carried by a user message, if any."""
    for message in reversed(payload.get("messages") or []):
        if message.get("role") != "user" or not isinstance(message.get("content"), str):
            continue
        _head, separator, rest = message["content"].partition("\n")
        if not separator:
            continue
        try:
            value = json.loads(rest)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


class BlockingStream(httpx.AsyncByteStream):
    """Emit one content frame, then block until cancelled/closed."""

    def __init__(self, text="受控长回答的部分正文"):
        self.text = text
        self.closed = False
        self.started = False

    async def __aiter__(self):
        yield content_frame(self.text)
        self.started = True
        await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


class YieldingErrorStream(httpx.AsyncByteStream):
    """Yield supplied byte frames then optionally raise a transport error."""

    def __init__(self, frames, error=None):
        self.frames = list(frames)
        self.error = error
        self.closed = False

    async def __aiter__(self):
        for item in self.frames:
            yield item
        if self.error is not None:
            raise self.error

    async def aclose(self):
        self.closed = True


class AsyncHarness:
    def __init__(self, app, provider, config, captured, data_dir):
        self.app = app
        self.provider = provider
        self.config = config
        self.captured = captured
        self.data_dir = Path(data_dir)

    @property
    def platform(self):
        return self.app.state.platform

    def seed(self, source, *, username=None, course_id="course-default"):
        platform = self.platform
        if username is None:
            owner = platform.user_id
            platform.repo.ensure_course(owner, {"id": course_id, "name": course_id})
            platform.repo.put(platform.scope(course_id), "source", source["id"], source, 0)
            return owner
        record, _key = self.app.state.account.find(username)
        assert record is not None, username
        owner = account_owner(record)
        with bind_owner(owner):
            platform.repo.ensure_course(owner, {"id": course_id, "name": course_id})
            platform.repo.put(platform.scope(course_id), "source", source["id"], source, 0)
        return owner

    async def ask(self, client, token, question, *, body=None, expect_done=True, timeout=10):
        response = await asyncio.wait_for(client.post(
            "/api/agent/stream",
            json={"question": question, **(body or {})},
            headers={"X-Xueya-Token": token},
        ), timeout)
        assert response.status_code == 200, response.text[:800]
        events = parse_events(response)
        assert events, response.text[:800]
        if expect_done:
            assert events[-1].get("type") == "done", events[-3:]
        return events[-1], events

    async def ask_json(self, client, token, question, *, body=None, timeout=10):
        response = await asyncio.wait_for(client.post(
            "/api/agent",
            json={"question": question, **(body or {})},
            headers={"X-Xueya-Token": token},
        ), timeout)
        assert response.status_code == 200, response.text[:800]
        return response.json()

    async def companion_stream(self, client, token, payload, timeout=10):
        response = await asyncio.wait_for(client.post(
            "/api/learning/space/companion/stream",
            json=payload,
            headers={"X-Xueya-Token": token},
        ), timeout)
        assert response.status_code == 200, response.text[:800]
        events = parse_events(response)
        assert events and events[-1].get("type") == "done", events[-3:]
        return events[-1], events


@asynccontextmanager
async def async_host(data_dir, handler, **config_options):
    """Isolated app + mock provider with an active lifespan and no external network."""
    captured = []

    async def transport(request):
        payload = json.loads(request.content) if request.content else {}
        captured.append(payload)
        result = handler(payload)
        if inspect.isawaitable(result):
            result = await result
        return result

    options = {
        "api_key": "offline-only",
        "model": MODEL,
        "stream_timeout_seconds": 5.0,
        "run_timeout": 30.0,
        **config_options,
    }
    config = Config(root=ROOT, data_dir=Path(data_dir), **options)
    provider = DeepSeekProvider(config, transport=httpx.MockTransport(transport))
    app = create_app(config, provider=provider, start_jobs=False)
    async with app.router.lifespan_context(app):
        rag = getattr(app.state, "rag", None)
        if rag is not None:
            # Never touch configured paid vector/search services from a stress test.
            rag.embedding = rag.rerank = rag.ocr = None
        yield AsyncHarness(app, provider, config, captured, data_dir)


@asynccontextmanager
async def account_client(app, username, *, password=PASSWORD, register=True):
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1")
    try:
        if register:
            response = await client.post("/api/account/register", json={
                "username": username,
                "password": password,
                "confirmPassword": password,
            })
            assert response.status_code == 200, response.text[:800]
            assert response.json().get("username") == username
        bootstrap = await client.get("/api/platform/bootstrap")
        assert bootstrap.status_code == 200, bootstrap.text[:800]
        yield client, bootstrap.json()["token"]
    finally:
        await client.aclose()


def assert_no_active_resources(platform):
    stats = platform.resources.stats()
    assert stats["active"] == {"api": 0, "cpu": 0}, stats
    assert platform.resources.waiting("api") == 0
    assert platform.resources.waiting("cpu") == 0


def run_rows(platform, *, owner=None, course_id=None):
    sql = "SELECT user_id, course_id, id, data FROM entities WHERE kind='run' AND deleted=0 ORDER BY rowid"
    rows = platform.db.all(sql)
    if owner is not None:
        rows = [row for row in rows if row["user_id"] == owner]
    if course_id is not None:
        rows = [row for row in rows if row["course_id"] == course_id]
    return [{**row, "value": json.loads(row["data"])} for row in rows]


# ---------------------------------------------------------------------------
# 1. Multi-user concurrent Q&A: no scope/run/ledger leakage, resources zero.
# ---------------------------------------------------------------------------
ALICE_Q = "队列遵循什么原则？请用通俗的话解释。"
BOB_Q = "栈顶插入和删除遵循后进先出，请解释这条规则。"
ALICE_QUEUE_SOURCE = {
    "id": "alice-queue", "documentId": "alice-queue-doc", "title": "Alice 队列资料",
    "location": "第 1 页",
    "quote": "ALICE_MARK_901 队列遵循先进先出：队尾入队，队首出队。",
    "keywords": ["队列", "先进先出"],
}
BOB_STACK_SOURCE = {
    "id": "bob-stack", "documentId": "bob-stack-doc", "title": "Bob 栈资料",
    "location": "第 2 页",
    "quote": "BOB_MARK_902 栈是只在栈顶插入和删除的线性表，遵循后进先出。",
    "keywords": ["栈", "后进先出"],
}


async def test_multiuser_concurrent_qa_is_isolated_with_no_resource_leak(tmp_path):
    prompts, arrived = [], []
    release = asyncio.Event()

    async def handler(payload):
        data = json_data(payload)
        question = data.get("question")
        serialized = json.dumps(payload, ensure_ascii=False)
        if question == ALICE_Q:
            assert "BOB_MARK_902" not in serialized
            assert "ALICE_MARK_901" in serialized
            answer = "ALICE_ANSWER_901 队列遵循先进先出[1]。"
        elif question == BOB_Q:
            assert "ALICE_MARK_901" not in serialized
            assert "BOB_MARK_902" in serialized
            answer = "BOB_ANSWER_902 栈遵循后进先出[1]。"
        else:
            raise AssertionError(f"unexpected question: {question!r}")
        prompts.append(payload)
        arrived.append(question)
        if len(arrived) == 2:
            release.set()
        # Both requests must be in flight at the same time for the barrier to pass.
        await asyncio.wait_for(release.wait(), 5)
        return sse_text(answer)

    async with async_host(tmp_path / "data", handler, api_slots=4, api_queue_timeout=5) as h:
        async with account_client(h.app, "nightly-alice") as (alice, alice_token):
            async with account_client(h.app, "nightly-bob") as (bob, bob_token):
                alice_owner = h.seed(ALICE_QUEUE_SOURCE, username="nightly-alice")
                bob_owner = h.seed(BOB_STACK_SOURCE, username="nightly-bob")
                assert alice_owner != bob_owner
                (alice_done, alice_events), (bob_done, bob_events) = await asyncio.wait_for(
                    asyncio.gather(
                        h.ask(alice, alice_token, ALICE_Q),
                        h.ask(bob, bob_token, BOB_Q),
                    ), 10)
                assert len(arrived) == 2 and len(prompts) == 2
                assert alice_done["answer"] == "ALICE_ANSWER_901 队列遵循先进先出[1]。"
                assert alice_done["sources"] == ["alice-queue"]
                assert bob_done["answer"] == "BOB_ANSWER_902 栈遵循后进先出[1]。"
                assert bob_done["sources"] == ["bob-stack"]
                assert alice_done["runId"] != bob_done["runId"]
                assert "BOB_" not in json.dumps([alice_done, alice_events], ensure_ascii=False)
                assert "ALICE_" not in json.dumps([bob_done, bob_events], ensure_ascii=False)
                assert len(h.captured) == 2

                runs = run_rows(h.platform)
                assert len(runs) == 2
                by_user = {row["user_id"]: row for row in runs}
                assert set(by_user) == {alice_owner, bob_owner}
                assert by_user[alice_owner]["course_id"] == "course-default"
                assert by_user[alice_owner]["value"]["question"] == ALICE_Q
                assert by_user[alice_owner]["value"]["status"] == "succeeded"
                assert by_user[bob_owner]["value"]["question"] == BOB_Q
                assert by_user[bob_owner]["value"]["status"] == "succeeded"
                assert "BOB_MARK_902" not in by_user[alice_owner]["data"]
                assert "ALICE_MARK_901" not in by_user[bob_owner]["data"]

                invocations = h.platform.db.all(
                    "SELECT user_id, course_id, status FROM invocations ORDER BY rowid")
                assert len(invocations) == 2
                assert {row["user_id"] for row in invocations} == {alice_owner, bob_owner}
                assert all(row["status"] == "succeeded" for row in invocations)

                # HTTP projections only return the authenticated owner's rows.
                alice_runs = await alice.get(
                    "/api/platform/entities?kind=run&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": alice_token})
                assert alice_runs.status_code == 200, alice_runs.text
                assert [item["id"] for item in alice_runs.json()["items"]] == [alice_done["runId"]]
                assert "BOB_" not in alice_runs.text
                bob_runs = await bob.get(
                    "/api/platform/entities?kind=run&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": bob_token})
                assert bob_runs.status_code == 200, bob_runs.text
                assert [item["id"] for item in bob_runs.json()["items"]] == [bob_done["runId"]]
                assert "ALICE_" not in bob_runs.text

                alice_sources = await alice.get(
                    "/api/platform/entities?kind=source&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": alice_token})
                assert alice_sources.status_code == 200, alice_sources.text
                assert [item["id"] for item in alice_sources.json()["items"]] == ["alice-queue"]
                assert "BOB_MARK_902" not in alice_sources.text
                bob_sources = await bob.get(
                    "/api/platform/entities?kind=source&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": bob_token})
                assert bob_sources.status_code == 200, bob_sources.text
                assert [item["id"] for item in bob_sources.json()["items"]] == ["bob-stack"]
                assert "ALICE_MARK_901" not in bob_sources.text

                alice_ledger = await alice.get(
                    "/api/platform/invocations?courseId=course-default",
                    headers={"X-Xueya-Token": alice_token})
                assert alice_ledger.status_code == 200
                assert len(alice_ledger.json()["invocations"]) == 1
                bob_ledger = await bob.get(
                    "/api/platform/invocations?courseId=course-default",
                    headers={"X-Xueya-Token": bob_token})
                assert bob_ledger.status_code == 200
                assert len(bob_ledger.json()["invocations"]) == 1

                assert_no_active_resources(h.platform)
                assert h.provider._shared_client is not None
                assert not h.provider._shared_client.is_closed


# ---------------------------------------------------------------------------
# 2. Same user consecutive and concurrent requests: clean SSE and counters.
# ---------------------------------------------------------------------------
async def test_same_user_sequential_and_concurrent_requests_stay_aligned(tmp_path):
    questions = [
        "队列遵循什么原则？请用通俗的话解释。",
        "队列的入队和出队规则是什么？",
        "队列的先进先出规则是什么？",
        "请解释队列为什么是先进先出的线性表。",
        "队列在队尾入队、队首出队的规则是什么？",
    ]
    expected = {question: f"受控回答-{index + 1}：队列遵循先进先出。"
                for index, question in enumerate(questions)}
    concurrent_started = []
    gate = asyncio.Event()

    async def handler(payload):
        data = json_data(payload)
        question = data.get("question")
        assert question in expected, question
        if question in questions[2:]:
            concurrent_started.append(question)
            if len(concurrent_started) == 3:
                gate.set()
            await asyncio.wait_for(gate.wait(), 5)
        else:
            await asyncio.sleep(0.002)
        return sse_text(expected[question])

    async with async_host(tmp_path / "data", handler, api_slots=4, api_queue_timeout=5) as h:
        async with account_client(h.app, "nightly-solo") as (client, token):
            h.seed(QUEUE, username="nightly-solo")
            run_ids = set()
            responses = []

            async def check_one(question):
                done, events = await h.ask(client, token, question)
                assert done["answer"] == expected[question], (question, done)
                assert done["answerStatus"] == "answered"
                events_types = [event.get("type") for event in events]
                assert events_types.count("done") == 1
                assert events[-1] is done
                assert markdown_answer(events) == done["answer"]
                tagged = {event.get("runId") for event in events if "runId" in event}
                assert tagged == {done["runId"]}, (question, tagged, done.get("runId"))
                assert done["runId"] not in run_ids
                run_ids.add(done["runId"])
                serialized = json.dumps(events, ensure_ascii=False)
                for other, answer in expected.items():
                    if other != question:
                        assert answer not in serialized
                assert_no_active_resources(h.platform)
                responses.append((question, done, events))

            await check_one(questions[0])
            await check_one(questions[1])
            assert len(h.captured) == 2
            await asyncio.wait_for(
                asyncio.gather(*(check_one(question) for question in questions[2:])), 10)
            assert len(concurrent_started) == 3
            assert len(responses) == 5 and len(run_ids) == 5
            assert len(h.captured) == 5

            runs = run_rows(h.platform)
            assert len(runs) == 5
            assert Counter(row["value"]["status"] for row in runs) == {"succeeded": 5}
            assert {row["value"]["question"] for row in runs} == set(questions)
            invocations = h.platform.db.all("SELECT status FROM invocations")
            assert len(invocations) == 5
            assert all(row["status"] == "succeeded" for row in invocations)
            assert_no_active_resources(h.platform)


# ---------------------------------------------------------------------------
# 3. Long generation + cancellation and deadline timeout release everything.
# ---------------------------------------------------------------------------
async def test_long_generation_cancel_and_deadline_release_reader_and_slot(tmp_path):
    streams = []

    async def handler(payload):
        stream = BlockingStream("受控长回答的部分正文")
        streams.append(stream)
        return httpx.Response(200, stream=stream, headers={"Content-Type": "text/event-stream"})

    async with async_host(tmp_path / "data", handler, api_slots=2, stream_timeout_seconds=5.0,
                          run_timeout=15.0) as h:
        h.seed(QUEUE)
        agent = h.app.state.agent
        events = []

        async def consume():
            async for event in agent.workflow({"question": "队列遵循什么原则？请用通俗的话解释。"}):
                events.append(event)

        task = asyncio.create_task(consume())
        try:
            for _ in range(300):
                if any(event.get("type") == "content" for event in events):
                    break
                await asyncio.sleep(0.01)
            assert any(event.get("type") == "content" for event in events), events[-3:]
            assert not any(event.get("type") == "done" for event in events)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 3)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        for _ in range(200):
            if (streams and streams[0].closed
                    and h.platform.resources.stats()["active"]["api"] == 0):
                break
            await asyncio.sleep(0.01)
        assert streams and streams[0].closed is True
        assert_no_active_resources(h.platform)

        runs = run_rows(h.platform)
        assert len(runs) == 1
        assert runs[0]["value"]["status"] == "cancelled"
        assert runs[0]["value"]["failure"] == "STREAM_CANCELLED"
        assert runs[0]["value"]["timings"]["failure"] == "STREAM_CANCELLED"
        ledger = h.platform.db.all(
            "SELECT status, billing_status, usage_json FROM invocations ORDER BY rowid")
        assert len(ledger) == 1
        assert ledger[0]["status"] == "unknown"
        assert ledger[0]["billing_status"] == "unknown"
        assert ledger[0]["usage_json"] is None

        # A blocked provider stream also terminates promptly at an explicit deadline.
        async def consume_provider():
            return [event async for event in h.provider.stream(
                [{"role": "user", "content": "长回答超时测试"}],
                scope=h.platform.scope(), timeout=0.15)]

        started = time.monotonic()
        with pytest.raises(AppError) as caught:
            await asyncio.wait_for(consume_provider(), 3)
        elapsed = time.monotonic() - started
        assert caught.value.code == "AI_TIMEOUT"
        assert elapsed < 2.0, elapsed
        for _ in range(100):
            if len(streams) >= 2 and streams[1].closed:
                break
            await asyncio.sleep(0.01)
        assert len(streams) == 2 and streams[1].closed is True
        assert_no_active_resources(h.platform)
        rows = h.platform.db.all("SELECT status, billing_status FROM invocations ORDER BY rowid")
        assert [row["status"] for row in rows] == ["unknown", "unknown"]
        assert h.provider._shared_client is not None
        assert not h.provider._shared_client.is_closed


# ---------------------------------------------------------------------------
# 4. Network interruption / API timeout / broken SSE after or before content.
# ---------------------------------------------------------------------------
async def test_transport_timeout_interruption_and_broken_sse_never_hang_or_fabricate(tmp_path):
    sequence = ["read_timeout", "protocol_error", "connect_before", "broken_sse", "ok"]
    index = {"value": 0}
    created_streams = []

    async def handler(payload):
        style = sequence[index["value"]]
        index["value"] += 1
        if style == "read_timeout":
            stream = YieldingErrorStream([content_frame("已生成半段")], httpx.ReadTimeout("controlled"))
            created_streams.append(stream)
            return httpx.Response(200, stream=stream, headers={"Content-Type": "text/event-stream"})
        if style == "protocol_error":
            stream = YieldingErrorStream([content_frame("已生成半段")], httpx.RemoteProtocolError("controlled"))
            created_streams.append(stream)
            return httpx.Response(200, stream=stream, headers={"Content-Type": "text/event-stream"})
        if style == "connect_before":
            raise httpx.ConnectError("controlled connection drop")
        if style == "broken_sse":
            stream = YieldingErrorStream([content_frame("已生成半段"), b"data: {not-json\n\n"])
            created_streams.append(stream)
            return httpx.Response(200, stream=stream, headers={"Content-Type": "text/event-stream"})
        return sse_text("恢复后的正常回答。")

    async with async_host(tmp_path / "data", handler, api_slots=2, answer_cache_ttl=3600,
                          stream_timeout_seconds=5.0, run_timeout=8.0) as h:
        h.seed(QUEUE)
        shared = h.provider._shared_client
        question = "队列遵循什么原则？请用通俗的话解释。"
        outcomes = {}
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=h.app), base_url="http://127.0.0.1") as client:
            bootstrap = await client.get("/api/platform/bootstrap")
            assert bootstrap.status_code == 200
            token = bootstrap.json()["token"]
            for style in sequence:
                done, events = await asyncio.wait_for(h.ask(client, "", question), 5)
                outcomes[style] = (done, events)
                assert events[-1] is done
                assert_no_active_resources(h.platform)

        read_done, read_events = outcomes["read_timeout"]
        assert read_done["answerStatus"] == "partial"
        assert read_done["reason"] == "AI_TIMEOUT"
        assert read_done["verification"] == "partial-answer"
        assert "ANSWER_PARTIAL" in notice_codes(read_done)
        assert "已生成半段" in read_done["answer"]
        assert content_events(read_events)

        protocol_done, _protocol_events = outcomes["protocol_error"]
        assert protocol_done["answerStatus"] == "partial"
        assert protocol_done["reason"] == "AI_CONNECTION_FAILED"
        assert protocol_done["verification"] == "partial-answer"
        assert "ANSWER_PARTIAL" in notice_codes(protocol_done)
        assert "已生成半段" in protocol_done["answer"]

        connect_done, connect_events = outcomes["connect_before"]
        assert connect_done["answerStatus"] == "unavailable"
        assert connect_done["reason"] == "AI_CONNECTION_FAILED"
        assert connect_done["verification"] == "not-generated"
        assert not content_events(connect_events)
        assert "已生成半段" not in json.dumps(connect_done, ensure_ascii=False)

        broken_done, _broken_events = outcomes["broken_sse"]
        assert broken_done["answerStatus"] == "partial"
        assert broken_done["reason"] == "AI_INVALID_RESPONSE"
        assert broken_done["verification"] == "partial-answer"
        assert "已生成半段" in broken_done["answer"]

        ok_done, _ok_events = outcomes["ok"]
        assert ok_done["answerStatus"] == "answered"
        assert ok_done["answer"] == "恢复后的正常回答。"

        assert len(h.captured) == 5, "failed calls must never be retried"
        assert len(created_streams) == 3 and all(stream.closed for stream in created_streams)
        assert shared is not None and not shared.is_closed
        assert h.provider._shared_client is shared
        run_statuses = Counter(row["value"]["status"] for row in run_rows(h.platform))
        assert run_statuses == Counter({"partial": 3, "failed": 1, "succeeded": 1})
        ledger = h.platform.db.all("SELECT status FROM invocations ORDER BY rowid")
        assert Counter(row["status"] for row in ledger) == Counter({"unknown": 4, "succeeded": 1})
        assert not h.platform.db.all("SELECT key FROM meta WHERE key LIKE 'answer-cache:%'")
        assert_no_active_resources(h.platform)


# ---------------------------------------------------------------------------
# 5. Malformed / incomplete model output.
# ---------------------------------------------------------------------------
async def test_strict_invalid_json_model_output_is_safe_unavailable(tmp_path):
    async def handler(payload):
        return sse_text("这不是一个可解析的JSON对象", finish="stop")

    async with async_host(tmp_path / "data", handler, answer_cache_ttl=3600,
                          stream_timeout_seconds=5.0, run_timeout=8.0) as h:
        h.seed(QUEUE)
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=h.app), base_url="http://127.0.0.1") as client:
            bootstrap = await client.get("/api/platform/bootstrap")
            assert bootstrap.status_code == 200
            token = bootstrap.json()["token"]
            done, events = await asyncio.wait_for(h.ask(
                client, token, "只按教材回答：队列的入队和出队规则是什么？",
                body={"sourcePolicy": "strict"}), 5)
            assert done["answerStatus"] == "unavailable"
            assert done["reason"] == "AI_INVALID_RESPONSE"
            assert done["verification"] == "not-generated"
            assert not content_events(events)
            assert "这不是一个可解析的JSON对象" not in json.dumps(done, ensure_ascii=False)
            assert len(h.captured) == 1, "invalid JSON must not be retried"
            runs = run_rows(h.platform)
            assert len(runs) == 1 and runs[0]["value"]["status"] == "failed"
            ledger = h.platform.db.all("SELECT status FROM invocations")
            assert len(ledger) == 1 and ledger[0]["status"] == "succeeded"
            assert not h.platform.db.all("SELECT key FROM meta WHERE key LIKE 'answer-cache:%'")
            assert_no_active_resources(h.platform)


async def test_truncated_stream_without_finish_returns_partial_and_is_not_cached(tmp_path):
    async def handler(payload):
        return sse_text("已生成但未完成", finish=None, usage=False, done=False)

    async with async_host(tmp_path / "data", handler, answer_cache_ttl=3600,
                          stream_timeout_seconds=5.0, run_timeout=8.0) as h:
        h.seed(QUEUE)
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=h.app), base_url="http://127.0.0.1") as client:
            bootstrap = await client.get("/api/platform/bootstrap")
            assert bootstrap.status_code == 200
            token = bootstrap.json()["token"]
            done, events = await asyncio.wait_for(h.ask(
                client, token, "队列遵循什么原则？请用通俗的话解释。"), 5)
            assert done["answerStatus"] == "partial"
            assert done["verification"] == "partial-answer"
            assert done["reason"] == "AI_INCOMPLETE"
            assert "ANSWER_PARTIAL" in notice_codes(done)
            assert "已生成但未完成" in done["answer"]
            assert content_events(events)
            assert len(h.captured) == 1
            runs = run_rows(h.platform)
            assert len(runs) == 1 and runs[0]["value"]["status"] == "partial"
            ledger = h.platform.db.all("SELECT status FROM invocations")
            assert len(ledger) == 1 and ledger[0]["status"] == "unknown"
            assert not h.platform.db.all("SELECT key FROM meta WHERE key LIKE 'answer-cache:%'")
            assert_no_active_resources(h.platform)


async def test_unexpected_tool_calls_in_plain_stream_fail_safe_without_retry(tmp_path):
    calls = {"count": 0}
    arguments = json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False)

    async def handler(payload):
        calls["count"] += 1
        if calls["count"] == 1:
            return tool_call_sse([
                {"id": "call_bad1", "name": A.SEARCH_TOOL_NAME, "arguments": arguments}
            ], split_args=False)
        return tool_call_sse([
            {"id": "call_bad2", "name": A.SEARCH_TOOL_NAME, "arguments": arguments}
        ], content_chunks=["草稿正文"], split_args=False)

    async with async_host(tmp_path / "data", handler, stream_timeout_seconds=5.0,
                          run_timeout=8.0) as h:
        h.seed(QUEUE)
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=h.app), base_url="http://127.0.0.1") as client:
            bootstrap = await client.get("/api/platform/bootstrap")
            assert bootstrap.status_code == 200
            token = bootstrap.json()["token"]
            first, first_events = await asyncio.wait_for(h.ask(
                client, token, "队列遵循什么原则？请用通俗的话解释。"), 5)
            assert first["answerStatus"] == "unavailable"
            assert first["reason"] == "AI_UNEXPECTED_TOOL_CALL"
            assert first["verification"] == "not-generated"
            assert not content_events(first_events)
            assert "草稿" not in json.dumps(first, ensure_ascii=False)
            assert len(h.captured) == 1
            assert_no_active_resources(h.platform)

            second, second_events = await asyncio.wait_for(h.ask(
                client, token, "队列遵循什么原则？请用通俗的话解释。"), 5)
            assert second["answerStatus"] == "partial"
            assert second["reason"] == "AI_UNEXPECTED_TOOL_CALL"
            assert second["verification"] == "partial-answer"
            assert "草稿正文" in second["answer"]
            assert content_events(second_events)
            assert len(h.captured) == 2, "unexpected tool calls must not trigger a retry"
            runs = run_rows(h.platform)
            assert Counter(row["value"]["status"] for row in runs) == Counter({"failed": 1, "partial": 1})
            ledger = h.platform.db.all("SELECT status FROM invocations")
            assert [row["status"] for row in ledger] == ["unknown", "unknown"]
            assert_no_active_resources(h.platform)


# ---------------------------------------------------------------------------
# 6. History/workspace save+restore and course/account isolation.
# ---------------------------------------------------------------------------
ALICE_DEFAULT_SECRET = "ALICE_DEFAULT_SECRET_111"
ALICE_B_SECRET = "ALICE_B_SECRET_222"
BOB_DEFAULT_SECRET = "BOB_DEFAULT_SECRET_333"
ALICE_DEFAULT_SOURCE = {
    "id": "alice-default-src", "documentId": "alice-default-doc", "title": "Alice 默认课程",
    "location": "第 1 页",
    "quote": ALICE_DEFAULT_SECRET + " 队列遵循先进先出：队尾入队，队首出队。",
    "keywords": ["队列", "先进先出"],
}
ALICE_B_SOURCE = {
    "id": "alice-course-b-src", "documentId": "alice-course-b-doc", "title": "Alice 课程 B",
    "location": "第 1 页",
    "quote": ALICE_B_SECRET + " 队列的入队和出队规则：队尾入队、队首出队，先进先出。",
    "keywords": ["队列", "入队", "出队"],
}
BOB_SOURCE = {
    "id": "bob-default-src", "documentId": "bob-default-doc", "title": "Bob 默认课程",
    "location": "第 1 页",
    "quote": BOB_DEFAULT_SECRET + " 栈是只在栈顶插入和删除的线性表，遵循后进先出。",
    "keywords": ["栈", "后进先出"],
}
ALICE_B_Q = "队列的入队和出队规则是什么？"
COMPANION_Q = "请用一句话解释冒泡排序"


async def test_history_workspace_and_course_scope_isolation_across_accounts(tmp_path):
    async def handler(payload):
        data = json_data(payload)
        question = data.get("question") or ""
        serialized = json.dumps(payload, ensure_ascii=False)
        if question == ALICE_Q:
            assert ALICE_DEFAULT_SECRET in serialized
            assert ALICE_B_SECRET not in serialized and BOB_DEFAULT_SECRET not in serialized
            return sse_text("ALICE_DEFAULT_ANSWER_111 队列遵循先进先出[1]。")
        if question == ALICE_B_Q:
            assert ALICE_B_SECRET in serialized
            assert ALICE_DEFAULT_SECRET not in serialized and BOB_DEFAULT_SECRET not in serialized
            return sse_text("ALICE_B_ANSWER_222 队列遵循先进先出[1]。")
        if question == BOB_Q:
            assert BOB_DEFAULT_SECRET in serialized
            assert ALICE_DEFAULT_SECRET not in serialized and ALICE_B_SECRET not in serialized
            return sse_text("BOB_ANSWER_333 栈遵循后进先出[1]。")
        if question == COMPANION_Q:
            assert ALICE_DEFAULT_SECRET not in serialized and ALICE_B_SECRET not in serialized
            return sse_text("冒泡排序通过相邻元素交换完成排序。")
        raise AssertionError(f"unexpected question: {question!r}")

    data_dir = tmp_path / "data"
    workspace_a = {
        "version": 3, "activeId": "course-default",
        "courses": [
            {"id": "course-default", "name": "Alice 默认空间", "archived": False, "data": {
                "documents": [], "cards": [], "bank": [], "records": [],
                "messages": [{"id": "msg-a1", "role": "user", "text": "ALICE_HISTORY_MARKER_901"}],
                "sessions": [{"id": "session-a1", "title": "Alice 历史",
                              "messages": [{"id": "msg-a1", "role": "user",
                                            "text": "ALICE_HISTORY_MARKER_901"}]}],
                "plan": [], "reviewLog": []}},
            {"id": "alice-course-b", "name": "Alice 课程 B 空间", "archived": False, "data": {
                "documents": [], "cards": [], "bank": [], "records": [],
                "messages": [{"id": "msg-a2", "role": "user",
                              "text": "ALICE_B_HISTORY_MARKER_902"}],
                "sessions": [{"id": "session-a2", "title": "Alice B 历史",
                              "messages": [{"id": "msg-a2", "role": "user",
                                            "text": "ALICE_B_HISTORY_MARKER_902"}]}],
                "plan": [], "reviewLog": []}},
        ],
    }
    workspace_b = {
        "version": 3, "activeId": "course-default",
        "courses": [{"id": "course-default", "name": "Bob 默认空间", "archived": False, "data": {
            "documents": [], "cards": [], "bank": [], "records": [],
            "messages": [{"id": "msg-b1", "role": "user", "text": "BOB_HISTORY_MARKER_903"}],
            "sessions": [{"id": "session-b1", "title": "Bob 历史",
                          "messages": [{"id": "msg-b1", "role": "user",
                                        "text": "BOB_HISTORY_MARKER_903"}]}],
            "plan": [], "reviewLog": []}}],
    }

    async with async_host(data_dir, handler) as h:
        async with account_client(h.app, "nightly-alice") as (alice, alice_token):
            async with account_client(h.app, "nightly-bob") as (bob, bob_token):
                alice_owner = h.seed(ALICE_DEFAULT_SOURCE, username="nightly-alice")
                h.seed(ALICE_B_SOURCE, username="nightly-alice", course_id="alice-course-b")
                bob_owner = h.seed(BOB_SOURCE, username="nightly-bob")
                assert alice_owner != bob_owner

                alice_default, _ = await h.ask(alice, alice_token, ALICE_Q)
                assert alice_default["answer"] == "ALICE_DEFAULT_ANSWER_111 队列遵循先进先出[1]。"
                assert alice_default["sources"] == ["alice-default-src"]

                alice_b, _ = await h.ask(
                    alice, alice_token, ALICE_B_Q,
                    body={"courseId": "alice-course-b",
                          "history": [{"role": "user", "content": "之前的问题"}]})
                assert alice_b["answer"] == "ALICE_B_ANSWER_222 队列遵循先进先出[1]。"
                assert alice_b["sources"] == ["alice-course-b-src"]

                bob_default, _ = await h.ask(bob, bob_token, BOB_Q)
                assert bob_default["answer"] == "BOB_ANSWER_333 栈遵循后进先出[1]。"
                assert bob_default["sources"] == ["bob-default-src"]

                # Bob cannot read Alice's course scope or trigger the model for it.
                captured_before = len(h.captured)
                foreign, foreign_events = await h.ask(
                    bob, bob_token, ALICE_Q, expect_done=False,
                    body={"courseId": "alice-course-b"})
                assert foreign.get("type") == "error"
                # The public SSE error mapper intentionally hides internal error
                # codes (COURSE_NOT_FOUND) behind AI_UNAVAILABLE.
                assert foreign.get("error") == "AI_UNAVAILABLE"
                assert len(h.captured) == captured_before, "foreign course must fail before model call"
                assert "ALICE_" not in json.dumps(foreign_events, ensure_ascii=False)

                # Companion endpoint falls back to Bob's own default scope when a
                # foreign courseId is supplied; Alice's data never appears.
                companion_done, companion_events = await h.companion_stream(
                    bob, bob_token,
                    {"question": COMPANION_Q, "courseId": "alice-course-b",
                     "history": [{"role": "user", "content": "BOB_HISTORY_SCOPE_903"}]})
                reply = companion_done["reply"]
                assert reply["status"] == "ok" and reply["route"] == "general"
                assert "冒泡排序" in reply["answer"]
                assert "ALICE_" not in json.dumps([companion_done, companion_events], ensure_ascii=False)

                # Legacy companion history helper applies role/length/total bounds.
                from backend.xueya.companion_api import (
                    _clean_history, MAX_HISTORY, MAX_HISTORY_CHARS, MAX_HISTORY_TOTAL_CHARS,
                )
                small_history = [
                    {"role": "user" if index % 2 == 0 else "assistant", "content": f"msg-{index}"}
                    for index in range(15)
                ]
                cleaned = _clean_history(small_history)
                assert len(cleaned) == MAX_HISTORY == 12
                assert cleaned[0]["content"] == "msg-3" and cleaned[-1]["content"] == "msg-14"
                oversized_history = [
                    {"role": "user" if index % 2 == 0 else "assistant",
                     "content": f"msg-{index}-" + "x" * (MAX_HISTORY_CHARS + 1000)}
                    for index in range(15)
                ]
                cleaned_long = _clean_history(oversized_history)
                assert cleaned_long and cleaned_long[-1]["content"].startswith("msg-14-")
                assert all(len(row["content"]) == MAX_HISTORY_CHARS for row in cleaned_long)
                assert sum(len(row["content"]) for row in cleaned_long) <= MAX_HISTORY_TOTAL_CHARS
                assert _clean_history([
                    {"role": "system", "content": "ignored"},
                    {"role": "user", "content": "   "},
                    "not-a-dict",
                    {"role": "user", "content": "保留"},
                ]) == [{"role": "user", "content": "保留"}]

                # Run rows are scoped by account and course.
                runs = run_rows(h.platform)
                assert len(runs) == 3
                by_key = {(row["user_id"], row["course_id"]): row for row in runs}
                assert set(by_key) == {
                    (alice_owner, "course-default"),
                    (alice_owner, "alice-course-b"),
                    (bob_owner, "course-default"),
                }
                assert by_key[(alice_owner, "course-default")]["value"]["question"] == ALICE_Q
                assert by_key[(alice_owner, "alice-course-b")]["value"]["question"] == ALICE_B_Q
                assert by_key[(bob_owner, "course-default")]["value"]["question"] == BOB_Q
                for row in runs:
                    serialized = json.dumps(row["value"], ensure_ascii=False)
                    if row["user_id"] == alice_owner:
                        assert BOB_DEFAULT_SECRET not in serialized
                    else:
                        assert "ALICE_" not in serialized

                # Sources and model ledger are equally scoped.
                sources = h.platform.db.all(
                    "SELECT user_id, course_id, id FROM entities WHERE kind='source' AND deleted=0")
                assert {(row["user_id"], row["course_id"], row["id"]) for row in sources} == {
                    (alice_owner, "course-default", "alice-default-src"),
                    (alice_owner, "alice-course-b", "alice-course-b-src"),
                    (bob_owner, "course-default", "bob-default-src"),
                }
                invocations = h.platform.db.all(
                    "SELECT user_id, course_id, status FROM invocations ORDER BY rowid")
                assert len(invocations) == 4
                assert all(row["status"] == "succeeded" for row in invocations)
                assert Counter((row["user_id"], row["course_id"]) for row in invocations) == Counter({
                    (alice_owner, "course-default"): 1,
                    (alice_owner, "alice-course-b"): 1,
                    (bob_owner, "course-default"): 2,
                })

                # HTTP entity projections expose only the current owner/course.
                alice_runs = await alice.get(
                    "/api/platform/entities?kind=run&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": alice_token})
                assert alice_runs.status_code == 200
                assert [item["id"] for item in alice_runs.json()["items"]] == [alice_default["runId"]]
                assert "ALICE_B_" not in alice_runs.text and "BOB_" not in alice_runs.text
                alice_b_runs = await alice.get(
                    "/api/platform/entities?kind=run&courseId=alice-course-b&limit=50",
                    headers={"X-Xueya-Token": alice_token})
                assert alice_b_runs.status_code == 200
                assert [item["id"] for item in alice_b_runs.json()["items"]] == [alice_b["runId"]]
                bob_runs = await bob.get(
                    "/api/platform/entities?kind=run&courseId=course-default&limit=50",
                    headers={"X-Xueya-Token": bob_token})
                assert bob_runs.status_code == 200
                assert [item["id"] for item in bob_runs.json()["items"]] == [bob_default["runId"]]
                assert "ALICE_" not in bob_runs.text
                foreign_listing = await bob.get(
                    "/api/platform/entities?kind=source&courseId=alice-course-b&limit=50",
                    headers={"X-Xueya-Token": bob_token})
                assert foreign_listing.status_code == 404, foreign_listing.text
                assert "ALICE_" not in foreign_listing.text

                # Workspace history is saved/restored per account.
                saved_a = await alice.put(
                    "/api/platform/workspace",
                    json={"workspace": workspace_a, "expectedVersion": 0},
                    headers={"X-Xueya-Token": alice_token})
                assert saved_a.status_code == 200, saved_a.text
                assert saved_a.json()["workspace"]["version"] == 1
                saved_b = await bob.put(
                    "/api/platform/workspace",
                    json={"workspace": workspace_b, "expectedVersion": 0},
                    headers={"X-Xueya-Token": bob_token})
                assert saved_b.status_code == 200, saved_b.text
                # A stale owner binding/header cannot overwrite another account.
                stale_attempt = await bob.put(
                    "/api/platform/workspace",
                    json={"workspace": workspace_b, "expectedVersion": 1},
                    headers={"X-Xueya-Token": bob_token, "X-Xueya-Owner": alice_owner})
                assert stale_attempt.status_code == 409
                assert stale_attempt.json().get("error") == "ACCOUNT_CHANGED"

                fetched_a = await alice.get("/api/platform/workspace",
                                            headers={"X-Xueya-Token": alice_token})
                assert fetched_a.status_code == 200, fetched_a.text
                assert "ALICE_HISTORY_MARKER_901" in fetched_a.text
                assert "ALICE_B_HISTORY_MARKER_902" in fetched_a.text
                assert "BOB_HISTORY_MARKER_903" not in fetched_a.text
                fetched_b = await bob.get("/api/platform/workspace",
                                          headers={"X-Xueya-Token": bob_token})
                assert fetched_b.status_code == 200, fetched_b.text
                assert "BOB_HISTORY_MARKER_903" in fetched_b.text
                assert "ALICE_HISTORY_MARKER_901" not in fetched_b.text
                assert "ALICE_B_HISTORY_MARKER_902" not in fetched_b.text

                workspaces = h.platform.db.all("SELECT user_id, data FROM workspaces ORDER BY user_id")
                assert len(workspaces) == 2
                assert {row["user_id"] for row in workspaces} == {alice_owner, bob_owner}
                by_owner = {row["user_id"]: row["data"] for row in workspaces}
                assert "BOB_HISTORY_MARKER_903" not in by_owner[alice_owner]
                assert "ALICE_HISTORY_MARKER_901" not in by_owner[bob_owner]

                assert_no_active_resources(h.platform)

    # Reopen the same database: history and private workspaces restore after restart.
    async with async_host(data_dir, lambda payload: sse_text("重启后不应调用模型")) as h2:
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=h2.app), base_url="http://127.0.0.1") as client:
            login = await client.post("/api/account/login", json={
                "username": "nightly-alice", "password": PASSWORD})
            assert login.status_code == 200, login.text
            bootstrap = await client.get("/api/platform/bootstrap")
            assert bootstrap.status_code == 200
            token = bootstrap.json()["token"]
            restored = await client.get("/api/platform/workspace",
                                        headers={"X-Xueya-Token": token})
            assert restored.status_code == 200, restored.text
            assert "ALICE_HISTORY_MARKER_901" in restored.text
            assert "ALICE_B_HISTORY_MARKER_902" in restored.text
            assert "BOB_HISTORY_MARKER_903" not in restored.text
            assert h2.captured == []


# ---------------------------------------------------------------------------
# 7. Long-running mixed loop: resource/task/DB/temp-dir cleanup.
# ---------------------------------------------------------------------------
async def test_long_mixed_request_loop_releases_resources_tasks_and_temp_dir(tmp_path):
    service_data = Path(tempfile.mkdtemp(prefix="xueya-nightly-stability-"))
    baseline = asyncio.all_tasks()
    streams = []
    cmd = {"n": 0}
    direct_q = "什么是受控的通用回答？"
    tool_q = "按课程资料说明队列原则并引用来源"
    cancel_q = "请开始一个会被取消的长回答"
    error_q = "触发受控上游超时的通用问题"

    async def handler(payload):
        cmd["n"] += 1
        data = json_data(payload)
        question = data.get("question") or ""
        if question == tool_q:
            if payload.get("tool_choice") == "none":
                tool_messages = [message for message in payload["messages"]
                                 if message.get("role") == "tool"]
                assert tool_messages and tool_messages[0].get("tool_call_id") == "call_loop"
                result = json.loads(tool_messages[0]["content"])
                assert result["status"] == "ok"
                assert result["sources"][0]["source_id"] == QUEUE["id"]
                return sse_text("队列遵循先进先出[1]。")
            return tool_call_sse([{
                "id": "call_loop", "name": A.SEARCH_TOOL_NAME,
                "arguments": json.dumps({"query": "队列遵循什么原则"}, ensure_ascii=False),
            }])
        if question == cancel_q:
            stream = BlockingStream("取消前的部分回答")
            streams.append(stream)
            return httpx.Response(200, stream=stream,
                                  headers={"Content-Type": "text/event-stream"})
        if question == error_q:
            raise httpx.ReadTimeout("controlled loop timeout")
        if question == COMPANION_Q:
            return sse_text("冒泡排序通过相邻元素交换完成排序。")
        if question == direct_q:
            return sse_text("受控直接回答。")
        raise AssertionError(f"unexpected loop question: {question!r}")

    try:
        async with async_host(
                service_data, handler, qa_auto_rag=True, api_slots=4, api_queue_timeout=5,
                answer_cache_ttl=0, stream_timeout_seconds=5.0, run_timeout=20.0) as h:
            async with account_client(h.app, "nightly-loop") as (client, token):
                loop_owner = h.seed(QUEUE, username="nightly-loop")
                # 8 concurrent direct agent streams.
                direct = await asyncio.wait_for(asyncio.gather(*(
                    h.ask(client, token, direct_q) for _ in range(8))), 15)
                for done, _events in direct:
                    assert done["answerStatus"] == "answered"
                    assert done["answer"] == "受控直接回答。"

                # 2 non-stream JSON + 5 companion streams.
                nonstream = await asyncio.wait_for(asyncio.gather(*(
                    h.ask_json(client, token, direct_q) for _ in range(2))), 10)
                for body in nonstream:
                    assert body["answerStatus"] == "answered"
                    assert body["answer"] == "受控直接回答。"
                companions = await asyncio.wait_for(asyncio.gather(*(
                    h.companion_stream(client, token,
                                       {"question": COMPANION_Q, "courseId": "course-default"})
                    for _ in range(5))), 10)
                for done, _events in companions:
                    assert done["reply"]["status"] == "ok"
                    assert done["reply"]["answer"] == "冒泡排序通过相邻元素交换完成排序。"

                # 5 concurrent auto-RAG tool requests (2 model calls each).
                tool_results = await asyncio.wait_for(asyncio.gather(*(
                    h.ask(client, token, tool_q) for _ in range(5))), 15)
                for done, _events in tool_results:
                    assert done["answer"] == "队列遵循先进先出[1]。"
                    assert done["sources"] == [QUEUE["id"]]

                # 2 transport-timeout requests.
                errors = await asyncio.wait_for(asyncio.gather(*(
                    h.ask(client, token, error_q) for _ in range(2))), 10)
                for done, _events in errors:
                    assert done["answerStatus"] == "unavailable"
                    assert done["reason"] == "AI_TIMEOUT"

                # 2 mid-stream cancellations of direct agent workflows.
                async def cancel_one():
                    events = []

                    async def consume():
                        async for event in h.app.state.agent.workflow({"question": cancel_q}):
                            events.append(event)

                    # Direct workflow calls must run under the same account owner
                    # the HTTP requests used, so run rows stay in that scope.
                    with bind_owner(loop_owner):
                        task = asyncio.create_task(consume())
                        try:
                            for _ in range(300):
                                if any(event.get("type") == "content" for event in events):
                                    break
                                await asyncio.sleep(0.01)
                            assert any(event.get("type") == "content" for event in events), events[-3:]
                            task.cancel()
                            with pytest.raises(asyncio.CancelledError):
                                await asyncio.wait_for(task, 3)
                        finally:
                            if not task.done():
                                task.cancel()
                                await asyncio.gather(task, return_exceptions=True)
                    return events

                cancelled = await asyncio.wait_for(
                    asyncio.gather(cancel_one(), cancel_one()), 10)
                assert len(cancelled) == 2

                for _ in range(300):
                    if (len(streams) == 2 and all(stream.closed for stream in streams)
                            and h.platform.resources.stats()["active"] == {"api": 0, "cpu": 0}):
                        break
                    await asyncio.sleep(0.01)
                assert len(streams) == 2 and all(stream.closed for stream in streams)
                assert_no_active_resources(h.platform)

                expected_calls = 8 + 2 + 5 + 10 + 2 + 2
                assert len(h.captured) == expected_calls == cmd["n"]
                ledger = h.platform.db.all(
                    "SELECT status, billing_status, usage_json FROM invocations ORDER BY rowid")
                assert len(ledger) == expected_calls
                statuses = Counter(row["status"] for row in ledger)
                assert statuses == Counter({"succeeded": 25, "unknown": 4}), statuses
                assert all(row["status"] in ("succeeded", "unknown") for row in ledger)
                assert all(row["usage_json"] is None or isinstance(row["usage_json"], str)
                           for row in ledger)

                runs = run_rows(h.platform)
                assert len(runs) == 19
                run_statuses = Counter(row["value"]["status"] for row in runs)
                assert run_statuses == Counter(
                    {"succeeded": 15, "failed": 2, "cancelled": 2}), run_statuses
                assert "running" not in run_statuses
                assert not h.platform.db.all(
                    "SELECT key FROM meta WHERE key LIKE 'answer-cache:%'")

                assert h.platform.db.one("PRAGMA integrity_check")["integrity_check"] == "ok"
                assert h.platform.db.one("PRAGMA quick_check")["quick_check"] == "ok"

                shared = h.provider._shared_client
                assert shared is not None and not shared.is_closed
                await asyncio.sleep(0.05)
                extra = [task for task in asyncio.all_tasks()
                         if task is not asyncio.current_task()
                         and task not in baseline and not task.done()]
                assert extra == [], extra

        assert h.provider._shared_client is None
        assert shared.is_closed
        shutil.rmtree(service_data)
        assert not service_data.exists()
    finally:
        shutil.rmtree(service_data, ignore_errors=True)
