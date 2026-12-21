"""Provider transport error mapping, cancellation and ledger semantics.

No external network or paid API is used: every call goes through
httpx.MockTransport and a temporary Platform/SQLite database.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from backend.xueya.common import AppError
from backend.xueya.config import Config
from backend.xueya.platform import Platform
from backend.xueya.provider import DeepSeekProvider


SECRET = "private-upstream-detail-do-not-expose"


def sse_ok():
    return httpx.Response(
        200,
        text=(
            'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":2,"completion_tokens":1}}\n\n'
            'data: [DONE]\n\n'
        ),
        headers={"Content-Type": "text/event-stream"},
    )


def ledger_rows(platform):
    return platform.db.all("SELECT * FROM invocations ORDER BY rowid")


def ledger_context(platform, request_id):
    row = platform.db.one(
        "SELECT value FROM meta WHERE key=?",
        ("invocation-context:" + request_id,),
    )
    return json.loads(row["value"])


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout(SECRET),
        httpx.ConnectTimeout(SECRET),
        httpx.WriteTimeout(SECRET),
        httpx.PoolTimeout(SECRET),
        TimeoutError(SECRET),
    ],
)
async def test_stream_maps_timeouts_to_ai_timeout_without_leaking(platform, error):
    calls = []

    def upstream(request):
        calls.append(request)
        raise error

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    with pytest.raises(AppError) as caught:
        _ = [event async for event in provider.stream([], scope=platform.scope())]
    assert caught.value.code == "AI_TIMEOUT"
    assert SECRET not in str(caught.value)
    assert len(calls) == 1
    rows = ledger_rows(platform)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
    assert rows[0]["usage_json"] is None
    context = ledger_context(platform, rows[0]["id"])
    assert context["errorType"] == type(error).__name__
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError(SECRET),
        httpx.ReadError(SECRET),
        httpx.WriteError(SECRET),
        httpx.RemoteProtocolError(SECRET),
        httpx.ProxyError(SECRET),
    ],
)
async def test_stream_maps_transport_errors_to_ai_connection_failed(platform, error):
    calls = []

    def upstream(request):
        calls.append(request)
        raise error

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    with pytest.raises(AppError) as caught:
        _ = [event async for event in provider.stream([], scope=platform.scope())]
    assert caught.value.code == "AI_CONNECTION_FAILED"
    assert SECRET not in str(caught.value)
    assert len(calls) == 1
    rows = ledger_rows(platform)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
    assert rows[0]["usage_json"] is None
    context = ledger_context(platform, rows[0]["id"])
    assert context["errorType"] == type(error).__name__
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0


@pytest.mark.parametrize("error", [httpx.DecodingError(SECRET), httpx.StreamError(SECRET)])
async def test_stream_maps_other_httpx_errors_to_ai_unavailable(platform, error):
    calls = []

    def upstream(request):
        calls.append(request)
        raise error

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    with pytest.raises(AppError) as caught:
        _ = [event async for event in provider.stream([], scope=platform.scope())]
    assert caught.value.code == "AI_UNAVAILABLE"
    assert SECRET not in str(caught.value)
    assert len(calls) == 1
    rows = ledger_rows(platform)
    assert len(rows) == 1 and rows[0]["status"] == "unknown"
    context = ledger_context(platform, rows[0]["id"])
    assert context["errorType"] == type(error).__name__
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0


async def test_stream_mid_body_interruption_closes_upstream_and_keeps_unknown(platform):
    calls = []

    class Interrupted(httpx.AsyncByteStream):
        def __init__(self):
            self.closed = False

        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            raise httpx.ReadError(SECRET)

        async def aclose(self):
            self.closed = True

    stream = Interrupted()

    def upstream(request):
        calls.append(request)
        return httpx.Response(
            200,
            stream=stream,
            headers={"Content-Type": "text/event-stream"},
        )

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    events = []
    with pytest.raises(AppError) as caught:
        async for event in provider.stream([], scope=platform.scope()):
            events.append(event)
    assert caught.value.code == "AI_CONNECTION_FAILED"
    assert SECRET not in str(caught.value)
    assert [event["text"] for event in events] == ["partial"]
    assert stream.closed is True
    assert len(calls) == 1
    rows = ledger_rows(platform)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
    assert rows[0]["usage_json"] is None
    context = ledger_context(platform, rows[0]["id"])
    assert context["errorType"] == "ReadError"
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0


@pytest.mark.parametrize("status", [401, 429, 500, 503])
async def test_stream_http_error_status_is_ai_unavailable_without_body_leak(platform, status):
    calls = []

    def upstream(request):
        calls.append(request)
        return httpx.Response(status, text=SECRET)

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    with pytest.raises(AppError) as caught:
        _ = [event async for event in provider.stream([], scope=platform.scope())]
    assert caught.value.code == "AI_UNAVAILABLE"
    assert SECRET not in str(caught.value)
    assert len(calls) == 1, "no automatic retry"
    rows = ledger_rows(platform)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
    assert rows[0]["usage_json"] is None
    context = ledger_context(platform, rows[0]["id"])
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0


async def test_stream_deadline_timeout_maps_to_ai_timeout_and_closes_upstream(platform):
    class Blocked(httpx.AsyncByteStream):
        def __init__(self):
            self.closed = False

        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    stream = Blocked()
    calls = []

    def upstream(request):
        calls.append(request)
        return httpx.Response(
            200,
            stream=stream,
            headers={"Content-Type": "text/event-stream"},
        )

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )

    async def consume():
        events = []
        async for event in provider.stream([], scope=platform.scope(), timeout=0.05):
            events.append(event)
        return events

    with pytest.raises(AppError) as caught:
        await asyncio.wait_for(consume(), 2)
    assert caught.value.code == "AI_TIMEOUT"
    assert stream.closed is True
    assert len(calls) == 1
    rows = ledger_rows(platform)
    assert len(rows) == 1
    assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
    assert rows[0]["usage_json"] is None
    context = ledger_context(platform, rows[0]["id"])
    assert context["errorType"] in ("TimeoutError", "ReadTimeout")
    assert platform.resources.stats()["active"]["api"] == 0


async def test_stream_cancellation_releases_permit_closes_upstream_and_keeps_unknown(platform):
    class Blocked(httpx.AsyncByteStream):
        def __init__(self):
            self.closed = False

        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    streams = []
    calls = []

    def upstream(request):
        calls.append(request)
        if len(calls) == 1:
            stream = Blocked()
            streams.append(stream)
            return httpx.Response(
                200,
                stream=stream,
                headers={"Content-Type": "text/event-stream"},
            )
        return sse_ok()

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )

    events = []

    async def consume():
        async for event in provider.stream([], scope=platform.scope()):
            events.append(event)

    async with provider.connection_pool():
        shared = provider._shared_client
        task = asyncio.create_task(consume())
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
        assert streams[0].closed is True
        assert platform.resources.stats()["active"]["api"] == 0
        rows = ledger_rows(platform)
        assert len(rows) == 1
        assert rows[0]["status"] == "unknown" and rows[0]["billing_status"] == "unknown"
        assert rows[0]["usage_json"] is None
        context = ledger_context(platform, rows[0]["id"])
        assert SECRET not in json.dumps(context, ensure_ascii=False)
        assert provider._shared_client is shared and not shared.is_closed
        events.clear()
        await consume()
        assert events[0]["text"] == "ok"
    assert provider._shared_client is None
    assert len(calls) == 2
    rows = ledger_rows(platform)
    assert [row["status"] for row in rows] == ["unknown", "succeeded"]
    assert platform.resources.stats()["active"]["api"] == 0


async def test_stream_cancelled_permit_waiter_leaves_no_slot_or_ledger(tmp_path):
    platform = Platform(tmp_path / "wait", api_slots=1)
    calls = []

    def upstream(request):
        calls.append(request)
        return sse_ok()

    provider = DeepSeekProvider(
        Config(api_key="fixture-only", api_queue_timeout=5),
        platform,
        httpx.MockTransport(upstream),
    )
    held = platform.resources.acquire("api")
    try:
        async def consume():
            return [event async for event in provider.stream([], scope=platform.scope())]

        task = asyncio.create_task(consume())
        for _ in range(100):
            if platform.resources.waiting("api") == 1:
                break
            await asyncio.sleep(0.01)
        assert platform.resources.waiting("api") == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert platform.resources.waiting("api") == 0
        assert platform.resources.stats()["active"]["api"] == 1
        assert ledger_rows(platform) == [] and calls == []
        held()
        held = None
        assert platform.resources.stats()["active"]["api"] == 0
        events = await consume()
        assert events[0]["text"] == "ok"
        assert len(calls) == 1
        rows = ledger_rows(platform)
        assert len(rows) == 1 and rows[0]["status"] == "succeeded"
        assert platform.resources.stats()["active"]["api"] == 0
    finally:
        if held:
            held()
        await platform.close()


async def test_cancelled_stream_wakes_queued_stream_without_deadlock(tmp_path):
    platform = Platform(tmp_path / "queue", api_slots=1)
    started, closed = asyncio.Event(), asyncio.Event()
    calls = []

    class Blocked(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            started.set()
            await asyncio.Event().wait()

        async def aclose(self):
            closed.set()

    def upstream(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                200,
                stream=Blocked(),
                headers={"Content-Type": "text/event-stream"},
            )
        return sse_ok()

    provider = DeepSeekProvider(
        Config(api_key="fixture-only", api_queue_timeout=2),
        platform,
        httpx.MockTransport(upstream),
    )
    try:
        async def consume():
            return [event async for event in provider.stream([], scope=platform.scope())]

        first = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), 2)
        second = asyncio.create_task(consume())
        for _ in range(100):
            if platform.resources.waiting("api") == 1:
                break
            await asyncio.sleep(0.01)
        assert platform.resources.waiting("api") == 1
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        events = await asyncio.wait_for(second, 2)
        assert events[0]["text"] == "ok"
        assert closed.is_set()
        assert len(calls) == 2
        rows = ledger_rows(platform)
        assert [row["status"] for row in rows] == ["unknown", "succeeded"]
        assert platform.resources.stats()["active"]["api"] == 0
        assert platform.resources.waiting("api") == 0
    finally:
        await platform.close()


async def test_stream_shared_pool_survives_transport_error(platform):
    calls = []

    def upstream(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError(SECRET)
        return sse_ok()

    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(upstream),
    )
    async with provider.connection_pool():
        shared = provider._shared_client
        with pytest.raises(AppError) as caught:
            _ = [event async for event in provider.stream([], scope=platform.scope())]
        assert caught.value.code == "AI_CONNECTION_FAILED"
        assert SECRET not in str(caught.value)
        assert provider._shared_client is shared and not shared.is_closed
        events = [event async for event in provider.stream([], scope=platform.scope())]
        assert events[0]["text"] == "ok"
    assert provider._shared_client is None
    rows = ledger_rows(platform)
    assert [row["status"] for row in rows] == ["unknown", "succeeded"]
    assert rows[1]["billing_status"] == "not_reported"
    assert platform.resources.stats()["active"]["api"] == 0


async def test_generate_invalid_json_is_ai_invalid_response_but_transport_stays_raw(platform):
    provider = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(lambda request: httpx.Response(200, text=SECRET)),
    )
    with pytest.raises(AppError) as caught:
        await provider.generate([], scope=platform.scope())
    assert caught.value.code == "AI_INVALID_RESPONSE"
    assert SECRET not in str(caught.value)
    rows = ledger_rows(platform)
    assert len(rows) == 1 and rows[0]["status"] == "failed"

    def broken(request):
        raise httpx.ConnectError(SECRET, request=request)

    raw = DeepSeekProvider(
        Config(api_key="fixture-only"),
        platform,
        httpx.MockTransport(broken),
    )
    with pytest.raises(httpx.ConnectError) as raw_error:
        await raw.generate([], scope=platform.scope())
    assert SECRET in str(raw_error.value)
    rows = ledger_rows(platform)
    assert [row["status"] for row in rows] == ["failed", "unknown"]
    context = ledger_context(platform, rows[-1]["id"])
    assert context["errorType"] == "ConnectError"
    assert SECRET not in json.dumps(context, ensure_ascii=False)
    assert platform.resources.stats()["active"]["api"] == 0
