"""Isolated mock/browser latency + safety harness (NO paid APIs, temp data only).

What it does
------------
* Starts the real FastAPI app against a fresh temp SQLite data dir with a
  deterministic in-process mock provider (no network) and optional fake
  embedding/query cache.  The script clears every external credential and
  installs scripts.check_isolated's non-loopback network guard before imports.
* API mode: drives /api/agent/stream and companion/stream over loopback HTTP
  and records monotonic timings by request id for client fetch/first SSE/
  first content/done plus server route, model, RAG, embedding and call counts.
* Browser mode (Playwright + local Chrome): real frontend click -> syncDocuments
  start/end -> fetch start -> first SSE -> first visible text -> done, for
  warm consecutive asks, auto-RAG, companion and changed-material scenarios.
* Security mode (updated requirement 2026-12-21): public platform materials
  must stream natively on direct/RAG/companion paths (no account-level global
  buffer or public quote redaction), across split boundaries, newlines, quotes/
  escapes, Unicode and long patterns; private documents of another account must
  never be retrievable or leaked.  A hook remains for any future streaming flag.

Run
---
    .venv\\Scripts\\python.exe scripts/check_backend_latency.py
    .venv\\Scripts\\python.exe scripts/check_backend_latency.py --modes api,security
    .venv\\Scripts\\python.exe scripts/check_backend_latency.py --mode browser --samples 2
    .venv\\Scripts\\python.exe scripts/check_backend_latency.py --config-json '{"qa_auto_rag": true}'

Prints one JSON document; optional --json-out writes it.  Never prints prompts,
document text, credentials or raw SSE.  Temp dirs are removed unless --keep-temp.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Clear credentials and block external sockets before importing the backend.
from scripts.check_isolated import isolate  # noqa: E402

isolate()

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from backend.xueya.app import create_app  # noqa: E402
from backend.xueya.common import Scope, digest  # noqa: E402
from backend.xueya.config import Config  # noqa: E402
from backend.xueya.embedding_cache import EmbeddingQueryCache  # noqa: E402
from backend.xueya.platform import Platform  # noqa: E402
from backend.xueya.rag_service import RagService  # noqa: E402
from backend.xueya.qa_latency import current_timing  # noqa: E402

MODEL = "mock-latency-model"
IDENTITY = {
    "provider": "https://mock.invalid/v1", "model": "mock-embedding",
    "revision": "1", "dimension": 2, "normalized": True,
    "documentTask": "text", "queryTask": "text",
}
QUEUE_TEXT = "队列遵循先进先出：队尾入队，队首出队。"
STACK_TEXT = "栈遵循后进先出：只允许在栈顶插入和删除。"
PROTECTED_TAIL = " 栈只能在一端插入删除。"

# Per-request correlation (browser header -> server middleware -> provider/RAG).
from contextvars import ContextVar  # noqa: E402

HARNESS_RID: ContextVar[str | None] = ContextVar("harness_rid", default=None)


def now() -> float:
    return time.perf_counter()


def ms_since(reference: float, *, digits: int = 2) -> float:
    return round((now() - reference) * 1000, digits)


# ---------------------------------------------------------------------------
# Deterministic fake embedding (2-d) with optional query cache + call ledger
# ---------------------------------------------------------------------------
class FakeEmbedding:
    def __init__(self, config, state, *, delay=0.0):
        self.identity = IDENTITY
        self.settings = SimpleNamespace(timeout=5, model="mock-embedding", dimension=2)
        self.state = state
        self.delay = delay
        self.query_cache = None
        if getattr(config, "embedding_query_cache", False):
            self.query_cache = EmbeddingQueryCache(
                ttl=float(getattr(config, "embedding_query_cache_ttl", 600.0)),
                max_entries=int(getattr(config, "embedding_query_cache_max_entries", 128)),
                dimension=2,
            )

    @staticmethod
    def vector(text: str) -> list[float]:
        return [0.0, 1.0] if ("栈" in text or "stack" in text.lower()) else [1.0, 0.0]

    async def _compute(self, scope, texts):
        rec = self.state.begin_embedding(len(texts))
        await asyncio.sleep(self.delay)
        try:
            return [self.vector(text) for text in texts]
        finally:
            self.state.end_embedding(rec)

    async def embed(self, scope, texts, *, query=False):
        if query and self.query_cache is not None and len(texts) == 1:
            key = self.query_cache.key(self.identity, scope, texts[0])

            async def compute():
                return await self._compute(scope, texts)

            return await self.query_cache.get_or_compute(key, scope, compute)
        return await self._compute(scope, texts)


# ---------------------------------------------------------------------------
# Deterministic mock provider with monotonic per-call timestamps
# ---------------------------------------------------------------------------
def extract_question(messages) -> str:
    for message in reversed(messages or []):
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            content = message["content"]
            if "\n" in content:
                try:
                    payload = json.loads(content.split("\n", 1)[1])
                    if isinstance(payload, dict) and isinstance(payload.get("question"), str):
                        return payload["question"]
                except Exception:
                    pass
            return content
    return ""


def has_tool_message(messages) -> bool:
    return any(message.get("role") == "tool" for message in (messages or []))


class InstrumentedProvider:
    """Deterministic streaming model emulator.  Never touches the network."""

    supports_native_tools = True
    supports_planning = False

    def __init__(self, config, state, *, chunk_interval=0.06, chunk_count=4,
                 decision_delay=0.02, failure=None):
        self.config = config
        self.state = state
        self.chunk_interval = chunk_interval
        self.chunk_count = chunk_count
        self.decision_delay = decision_delay
        self.failure = failure
        self.calls = state.provider_calls  # compatibility alias

    @staticmethod
    def _chunks(question: str) -> list[str]:
        if "栈" in question:
            return ["栈遵循后进先出[1]。", "只能在栈顶", "插入和删除。", "（模拟回答结束）"]
        if "冒泡" in question:
            return ["冒泡排序", "通过相邻元素比较与交换，", "把较大的元素", "逐步移到末尾。"]
        if "资料" in question or "队列" in question:
            return ["队列遵循先进先出[1]。", "队尾入队，", "队首出队，", "（模拟回答结束）"]
        return ["这是", "本地确定性", "模拟回答，", "不调用付费接口。"]

    async def stream(self, messages, **options):
        question = extract_question(messages)
        rec = self.state.begin_provider_call(question, options)
        timing = current_timing.get()
        if timing is not None:
            timing.model_calls += 1
        started = now()
        chunks = self._chunks(question)
        count = max(1, int(self.chunk_count))
        chunks = (chunks * ((count + len(chunks) - 1) // len(chunks)))[:count]
        want_tool = bool(options.get("tools")) and not has_tool_message(messages) and (
            "资料" in question or "队列" in question or "栈" in question)
        try:
            await asyncio.sleep(self.decision_delay)
            if self.failure:
                raise RuntimeError(self.failure)
            if want_tool:
                rec["kind"] = "tool_call"
                rec["toolCall"] = "search_course_knowledge"
                query = "栈的插入删除" if "栈" in question else "队列遵循什么原则"
                yield {
                    "type": "tool_calls",
                    "toolCalls": [{
                        "id": "call_mock", "type": "function",
                        "function": {"name": "search_course_knowledge",
                                     "arguments": json.dumps({"query": query}, ensure_ascii=False)},
                    }],
                    "finishReason": "tool_calls", "model": MODEL,
                }
                rec["kindDone"] = True
                return
            rec["firstContentAt"] = now()
            for index, chunk in enumerate(chunks):
                if index:
                    await asyncio.sleep(self.chunk_interval)
                rec["chunkCount"] += 1
                rec["lastContentAt"] = now()
                yield {"type": "content", "text": chunk, "model": MODEL}
            rec["completed"] = True
        except asyncio.CancelledError:
            rec["cancelled"] = True
            raise
        finally:
            if timing is not None:
                timing.model_ms += (now() - started) * 1000
            self.state.end_provider_call(rec)

    async def generate(self, messages, **options):
        rec = self.state.begin_provider_call(extract_question(messages), options)
        timing = current_timing.get()
        if timing is not None:
            timing.model_calls += 1
        started = now()
        try:
            await asyncio.sleep(self.decision_delay)
            rec["kind"] = "generate"
            return {"content": "这是本地确定性模拟回答。", "model": MODEL}
        finally:
            if timing is not None:
                timing.model_ms += (now() - started) * 1000
            self.state.end_provider_call(rec)


# ---------------------------------------------------------------------------
# Shared request ledger + ASGI observation wrapper
# ---------------------------------------------------------------------------
class HarnessState:
    def __init__(self):
        self.lock = threading.RLock()
        self.seq = 0
        self.requests: dict[str, dict] = {}
        self.provider_calls: list[dict] = []
        self.active_provider: dict[str, dict] = {}
        self.embedding_calls: list[dict] = []
        self.rag_calls: list[dict] = []

    def next_id(self, prefix="srv"):
        with self.lock:
            self.seq += 1
            return f"{prefix}-{self.seq}"

    def request(self, rid):
        with self.lock:
            return self.requests.get(rid)

    def start_http(self, rid, path, label, method):
        rec = {
            "id": rid, "path": path, "label": label, "method": method,
            "receivedAt": now(), "receivedMono": now(), "status": None,
            "responseStartAt": None, "firstByteAt": None, "firstSseAt": None,
            "firstContentAt": None, "doneAt": None, "endedAt": None,
            "eventCounts": {"content": 0, "reasoning": 0, "draft": 0,
                            "workflow": 0, "done": 0, "error": 0, "other": 0},
            "frames": [], "done": None, "responseBytes": 0,
        }
        with self.lock:
            self.requests[rid] = rec
        return rec

    def begin_provider_call(self, question, options):
        rid = HARNESS_RID.get()
        attempt = 0
        with self.lock:
            attempt = 1 + (self.active_provider.get(rid, {}).get("round", 0) if rid else 0)
            rec = {"rid": rid, "round": attempt, "startedAt": now(), "endedAt": None,
                   "kind": "content", "kindDone": False, "chunkCount": 0,
                   "firstContentAt": None, "lastContentAt": None, "completed": False,
                   "cancelled": False, "hasTools": bool(options.get("tools")),
                   "toolChoice": options.get("tool_choice"),
                   "questionLen": len(question), "questionHash": hashlib.sha256(question.encode()).hexdigest()[:12]}
            if rid:
                self.active_provider[rid] = rec
            self.provider_calls.append(rec)
        return rec

    def end_provider_call(self, rec):
        rec["endedAt"] = now()
        rid = rec.get("rid")
        with self.lock:
            if rid and self.active_provider.get(rid) is rec:
                self.active_provider.pop(rid, None)

    def begin_embedding(self, count):
        rec = {"rid": HARNESS_RID.get(), "startedAt": now(), "endedAt": None, "count": count}
        with self.lock:
            self.embedding_calls.append(rec)
        return rec

    def end_embedding(self, rec):
        rec["endedAt"] = now()

    def record_rag(self, rec):
        with self.lock:
            self.rag_calls.append(rec)

    def export_related(self, rid):
        with self.lock:
            calls = [c for c in self.provider_calls if c.get("rid") == rid]
            emb = [c for c in self.embedding_calls if c.get("rid") == rid]
            rag = [c for c in self.rag_calls if c.get("rid") == rid]
        return calls, emb, rag


def _compact_done(value: dict) -> dict:
    timings = value.get("timings") if isinstance(value.get("timings"), dict) else {}
    reply = value.get("reply") if isinstance(value.get("reply"), dict) else None
    source = reply or value
    auto = value.get("autoRag") if isinstance(value.get("autoRag"), dict) else (reply or {}).get("autoRag")
    answer = value.get("answer") if isinstance(value.get("answer"), str) else (reply or {}).get("answer")
    source_ids = value.get("sources") if isinstance(value.get("sources"), list) else (reply or {}).get("sources")
    timing_fields = ("route", "totalMs", "firstContentMs", "firstDraftMs", "firstModelTokenMs",
                     "modelMs", "modelCalls", "llmCalls", "promptTokens", "outputTokens",
                     "repairs", "reviewCalls", "cacheHits", "embeddingCalls", "queryCacheHits",
                     "ragCalls", "toolCalls", "retrievalStatus", "sourceCount", "decisionMs",
                     "activeStage", "planner", "webCalls", "classificationCalls", "cancelled",
                     "failure", "phasesMs")
    summary = {
        "engine": source.get("engine"),
        "model": source.get("model"),
        "answerStatus": source.get("answerStatus") or value.get("answerStatus"),
        "reason": source.get("reason") or value.get("reason"),
        "verification": source.get("verification") or value.get("verification"),
        "semanticReview": source.get("semanticReview") or value.get("semanticReview"),
        "sourceCount": len(source_ids) if isinstance(source_ids, list) else None,
        "answerLen": len(answer) if isinstance(answer, str) else None,
        "protectedPlaceholder": bool(isinstance(answer, str) and "[平台资料正文受保护]" in answer),
        "toolCallCount": len(value.get("toolCalls") or source.get("toolCalls") or []),
        "autoRag": ({k: auto.get(k) for k in ("enabled", "route", "toolCalls", "retrievalStatus", "sourceCount", "decisionMs", "failure") if k in auto}
                    if isinstance(auto, dict) else None),
        "timings": {key: timings[key] for key in timing_fields if key in timings},
    }
    return {k: v for k, v in summary.items() if v is not None}


class HarnessASGI:
    """Observes ASGI HTTP without altering requests or responses."""

    def __init__(self, app, state: HarnessState):
        self.app = app
        self.state = state

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not path.startswith("/api/"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers") or []}
        rid = headers.get("x-harness-request-id") or self.state.next_id()
        label = headers.get("x-harness-scenario")
        rec = self.state.start_http(rid, path, label, scope.get("method"))
        token = HARNESS_RID.set(rid)
        buffer = bytearray()
        seen_start = False

        async def wrapped_send(message):
            nonlocal seen_start, buffer
            kind = message.get("type")
            if kind == "http.response.start":
                seen_start = True
                rec["status"] = message.get("status")
                rec["responseStartAt"] = now()
                hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in message.get("headers") or []}
                rec["contentType"] = hdrs.get("content-type", "")
            elif kind == "http.response.body" and seen_start:
                body = message.get("body", b"") or b""
                if body and rec["firstByteAt"] is None:
                    rec["firstByteAt"] = now()
                rec["responseBytes"] += len(body)
                if "text/event-stream" in rec.get("contentType", ""):
                    buffer.extend(body)
                    while b"\n\n" in buffer:
                        frame, rest = bytes(buffer).split(b"\n\n", 1)
                        buffer = bytearray(rest)
                        self._observe_sse_frame(rec, frame)
                if not message.get("more_body"):
                    if buffer and "text/event-stream" in rec.get("contentType", ""):
                        self._observe_sse_frame(rec, bytes(buffer))
                        buffer = bytearray()
                    rec["endedAt"] = now()
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        finally:
            if rec["endedAt"] is None:
                rec["endedAt"] = now()
            HARNESS_RID.reset(token)

    @staticmethod
    def _observe_sse_frame(rec, frame: bytes):
        for line in frame.split(b"\n"):
            if not line.startswith(b"data: "):
                continue
            raw = line[6:].strip()
            if not raw:
                continue
            try:
                event = json.loads(raw)
            except Exception:
                continue
            t = now()
            if rec["firstSseAt"] is None:
                rec["firstSseAt"] = t
            kind = event.get("type") or "other"
            if kind in rec["eventCounts"]:
                rec["eventCounts"][kind] += 1
            else:
                rec["eventCounts"]["other"] += 1
            if kind == "content" and rec["firstContentAt"] is None and isinstance(event.get("text"), str) and event["text"]:
                rec["firstContentAt"] = t
            if kind == "done":
                rec["doneAt"] = t
                rec["done"] = _compact_done(event)
            if len(rec["frames"]) < 80:
                rec["frames"].append({"t": t, "type": kind,
                                      "len": len(event["text"]) if isinstance(event.get("text"), str) else 0})


def _relative_server_record(state: HarnessState, rid: str) -> dict:
    rec = state.request(rid)
    if not rec:
        return {"missing": True, "requestId": rid}
    base = rec["receivedAt"]
    provider, embedding, rag = state.export_related(rid)

    def rel(value):
        return round((value - base) * 1000, 2) if isinstance(value, (int, float)) else None

    out = {
        "requestId": rid, "path": rec["path"], "status": rec["status"],
        "serverTimelineMs": {
            "received": 0.0,
            "responseStart": rel(rec["responseStartAt"]),
            "firstByte": rel(rec["firstByteAt"]),
            "firstSse": rel(rec["firstSseAt"]),
            "firstContent": rel(rec["firstContentAt"]),
            "done": rel(rec["doneAt"]),
            "ended": rel(rec["endedAt"]),
        },
        "eventCounts": rec["eventCounts"],
        "done": rec["done"],
        "providerCalls": [{
            "round": c["round"], "kind": c["kind"], "startedMs": rel(c["startedAt"]),
            "firstContentMs": rel(c["firstContentAt"]), "endedMs": rel(c["endedAt"]),
            "chunkCount": c["chunkCount"], "completed": c["completed"], "cancelled": c["cancelled"],
            "hasTools": c["hasTools"], "toolChoice": c["toolChoice"],
            "toolCall": c.get("toolCall"),
        } for c in provider],
        "embeddingCalls": [{
            "startedMs": rel(c["startedAt"]), "endedMs": rel(c["endedAt"]), "count": c["count"],
        } for c in embedding],
        "ragCalls": [{
            "startedMs": rel(c.get("startedAt")), "endedMs": rel(c.get("endedAt")),
            "sourceCount": c.get("sourceCount"), "status": c.get("status"),
            "warnings": c.get("warnings"),
        } for c in rag],
    }
    return out


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------
def seed_document(platform, embedding, scope, *, doc_id, name, text, is_platform=False):
    """Seed a parse-equivalent document/artifact/source/vector in the repo."""
    file_hash = hashlib.sha256(f"fixture-file:{doc_id}:{text}".encode()).hexdigest()
    text_hash = hashlib.sha256(text.encode()).hexdigest()
    block = {"id": "b-0", "page": 1, "start": 0, "end": len(text)}
    token = f"{doc_id}:1:{text_hash}:0:{len(text)}"
    source_id = "chunk-" + hashlib.sha256(token.encode()).hexdigest()[:40]
    artifact = {"text": text, "textHash": text_hash, "documentId": doc_id,
                "contentRevision": 1, "blocks": [block],
                "pages": [{"number": 1, "text": text, "method": "text", "blocks": [block]}]}
    source = {"id": source_id, "documentId": doc_id, "documentRevision": 1,
              "fileHash": file_hash, "textHash": text_hash, "page": 1,
              "blockId": "b-0", "start": 0, "end": len(text), "quote": text,
              "title": name.rsplit(".", 1)[0], "location": "第 1 页",
              "sectionPath": ["第 1 章"], "keywords": [],
              **({"isPlatform": True} if is_platform else {})}
    document = {"id": doc_id, "name": name, "fileHash": file_hash,
                "contentRevision": 1, "activeArtifact": doc_id + "-art",
                "embeddingIdentity": (embedding.identity if embedding is not None else None),
                "indexStatus": "ready" if embedding is not None else "not_indexed",
                "kind": name.rsplit(".", 1)[-1], "status": "已解析，可检索",
                "meta": "1 个原文片段", "chunks": [source], "remote": True, "size": len(text.encode()),
                **({"isPlatform": True, "sample": True, "owner": "platform"} if is_platform else {})}
    platform.repo.put(scope, "artifact", doc_id + "-art", artifact, 0)
    platform.repo.put(scope, "document", doc_id, document, 0)
    platform.repo.put(scope, "source", source_id, source, 0)
    if embedding is not None:
        vector_key = RagService._cache_id(embedding.identity, text)
        platform.repo.put(scope, "vector", vector_key, {
            "identity": embedding.identity, "textHash": digest(text),
            "values": embedding.vector(text)}, 0)
    return source_id


# ---------------------------------------------------------------------------
# Server lifecycle helpers
# ---------------------------------------------------------------------------
class LiveServer:
    def __init__(self, app, state: HarnessState, *, start_jobs=True, config=None):
        self.app = app
        self.state = state
        self.config = config
        self.server = None
        self.thread = None
        self.base = None
        self.sock = None
        self.start_jobs = start_jobs

    def start(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        port = self.sock.getsockname()[1]
        wrapped = HarnessASGI(self.app, self.state)
        self.server = uvicorn.Server(uvicorn.Config(
            wrapped, host="127.0.0.1", port=port, log_level="critical",
            access_log=False, timeout_graceful_shutdown=2, lifespan="on"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        for _ in range(400):
            if self.server.started:
                break
            time.sleep(0.02)
        if not self.server.started:
            raise RuntimeError("isolated server did not start")
        self.base = f"http://127.0.0.1:{port}"
        return self

    def stop(self):
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(6)
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass


def build_isolated_server(temp_dir: Path, state: HarnessState, *, options: dict, seed_account: bool):
    config_kwargs = {
        "root": ROOT, "data_dir": temp_dir, "api_key": "offline-only", "model": MODEL,
        "retrieval_limit": 4, "require_local_token": False,
        "auto_import_demo": False, "auto_import_stack": False, "auto_import_corpus": False,
        "preserve_legacy_data": False,
        "qa_auto_rag": True,
    }
    config_kwargs.update(options)
    config = Config(**config_kwargs)
    embedding = FakeEmbedding(config, state)
    provider = InstrumentedProvider(config, state)

    def rag_factory(platform):
        rag = RagService(platform, embedding=embedding)
        if hasattr(rag, "configure_optimization"):
            rag.configure_optimization(
                snapshot_cache=bool(getattr(config, "retrieval_snapshot_cache", False)),
                parallel_retrieval=bool(getattr(config, "retrieval_parallel", False)))
        original = rag.search

        async def counted(scope, query, *args, **kwargs):
            rec = {"rid": HARNESS_RID.get(), "startedAt": now(), "queryLen": len(query or ""),
                   "mode": kwargs.get("mode", "hybrid"), "scope": getattr(scope, "wire", lambda: None)()}
            try:
                result = await original(scope, query, *args, **kwargs)
                rec.update(endedAt=now(), sourceCount=len(result.get("sources") or []),
                           status=result.get("status"), warnings=result.get("warnings") or [])
                return result
            except Exception as error:
                rec.update(endedAt=now(), error=getattr(error, "code", type(error).__name__))
                raise
            finally:
                state.record_rag(rec)

        rag.search = counted
        return rag

    app = create_app(config, provider=provider, start_jobs=True)
    app.state.rag_service_factory = rag_factory
    return config, app, embedding, provider, rag_factory


# ---------------------------------------------------------------------------
# API mode (real HTTP streaming over loopback)
# ---------------------------------------------------------------------------
def parse_sse_chunks(lines_iter):
    """Yield parsed data events and monotonic timestamps while consuming SSE."""
    events = []
    buffer = ""
    for chunk in lines_iter:
        if not chunk:
            continue
        buffer += chunk if isinstance(chunk, str) else chunk.decode("utf-8", "replace")
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            for line in frame.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if raw:
                        try:
                            events.append((now(), json.loads(raw)))
                        except Exception:
                            pass
    return events


def stream_api_request(client: httpx.Client, state: HarnessState, base: str, path: str,
                       body: dict, headers: dict, label: str, timeout=20.0):
    rid = state.next_id("api")
    hdrs = {**headers, "Content-Type": "application/json",
            "X-Harness-Request-Id": rid, "X-Harness-Scenario": label}
    started = now()
    client_events = []
    error = None
    try:
        with client.stream("POST", base + path, json=body, headers=hdrs, timeout=timeout) as response:
            status = response.status_code
            buf = ""
            for chunk in response.iter_text():
                if not chunk:
                    continue
                buf += chunk
                while "\n\n" in buf:
                    frame, buf = buf.split("\n\n", 1)
                    for line in frame.splitlines():
                        if line.startswith("data:"):
                            raw = line[5:].strip()
                            if raw:
                                try:
                                    client_events.append((now(), json.loads(raw)))
                                except Exception:
                                    pass
    except Exception as exc:
        status = None
        error = f"{type(exc).__name__}: {str(exc)[:160]}"
    ended = now()
    first_sse = client_events[0][0] if client_events else None
    first_content = next((t for t, e in client_events if e.get("type") == "content"
                          and isinstance(e.get("text"), str) and e["text"]), None)
    done_at = next((t for t, e in client_events if e.get("type") == "done"), None)
    done_summary = None
    for _, event in reversed(client_events):
        if event.get("type") == "done":
            done_summary = _compact_done(event)
            break
    client_record = {
        "requestId": rid, "status": status,
        "clientTimelineMs": {
            "fetchStart": 0.0,
            "firstSse": round((first_sse - started) * 1000, 2) if first_sse else None,
            "firstContent": round((first_content - started) * 1000, 2) if first_content else None,
            "done": round((done_at - started) * 1000, 2) if done_at else None,
            "ended": round((ended - started) * 1000, 2),
        },
        "eventCounts": {
            "content": sum(1 for _, e in client_events if e.get("type") == "content"),
            "reasoning": sum(1 for _, e in client_events if e.get("type") == "reasoning"),
            "draft": sum(1 for _, e in client_events if e.get("type") == "draft"),
            "done": sum(1 for _, e in client_events if e.get("type") == "done"),
            "error": sum(1 for _, e in client_events if e.get("type") == "error"),
        },
        "done": done_summary,
        "error": error,
    }
    return client_record


def run_api_mode(temp_root: Path, options: dict, samples: int):
    state = HarnessState()
    temp = temp_root / "api"
    temp.mkdir(parents=True, exist_ok=True)
    config, app, embedding, provider, _ = build_isolated_server(temp, state, options=options, seed_account=False)
    platform = None
    server = LiveServer(app, state).start()
    scenarios = {}
    checks = {}
    try:
        platform = app.state.platform
        scope = Scope(user_id="local-user", course_id="course-default")
        seed_document(platform, embedding, scope, doc_id="queue-doc", name="队列笔记.md", text=QUEUE_TEXT)
        client = httpx.Client()
        try:
            def run(label, path, body):
                rec = stream_api_request(client, state, server.base, path, body,
                                         headers={"X-Xueya-Token": app.state.token}, label=label)
                server_rec = _relative_server_record(state, rec["requestId"])
                scenarios[label] = {"client": rec, "server": server_rec}
                return rec, server_rec

            direct_body = {"question": "什么是冒泡排序？", "courseId": "course-default", "mode": "ask"}
            warm1, s1 = run("warm_direct_1_cold", "/api/agent/stream", direct_body)
            for index in range(max(1, samples - 1)):
                warm_n, s_n = run(f"warm_direct_{index + 2}", "/api/agent/stream",
                                  {"question": "冒泡排序的时间复杂度是什么？", "courseId": "course-default", "mode": "ask"})
            rag, s_rag = run("auto_rag_queue", "/api/agent/stream",
                             {"question": "按课程资料说明队列原则", "courseId": "course-default", "mode": "ask"})
            comp, s_comp = run("companion_direct", "/api/learning/space/companion/stream",
                               {"question": "请用一句话解释冒泡排序", "courseId": "course-default"})
            comp_rag, s_comp_rag = run("companion_rag_queue", "/api/learning/space/companion/stream",
                                       {"question": "按课程资料说明队列原则", "courseId": "course-default"})
            # Changed material: insert a new stack document/vector during the session.
            new_source_id = seed_document(platform, embedding, scope, doc_id="stack-doc",
                                          name="栈笔记.md", text=STACK_TEXT)
            changed, s_changed = run("changed_material_stack", "/api/agent/stream",
                                     {"question": "按课程资料说明栈原则", "courseId": "course-default", "mode": "ask"})

            def counts(rec):
                done = rec.get("done") or {}
                timings = done.get("timings") or {}
                auto = done.get("autoRag") or {}
                return {
                    "modelCalls": timings.get("modelCalls"),
                    "ragCalls": timings.get("ragCalls"),
                    "embeddingCalls": timings.get("embeddingCalls"),
                    "queryCacheHits": timings.get("queryCacheHits", 0),
                    "route": timings.get("route") or done.get("engine"),
                    "autoRagRoute": auto.get("route"),
                    "sourceCount": done.get("sourceCount"),
                }

            checks = {
                "warm_direct_ok": warm1.get("status") == 200 and (warm1.get("done") or {}).get("answerStatus") == "answered",
                "warm_direct_one_model_no_rag": counts(warm1) == {
                    "modelCalls": 1, "ragCalls": 0, "embeddingCalls": 0, "queryCacheHits": 0,
                    "route": "auto-direct", "autoRagRoute": "direct", "sourceCount": 0},
                "warm_followup_no_paid_retry": all(
                    (scenarios[label]["client"].get("done") or {}).get("answerStatus") == "answered"
                    for label in scenarios if label.startswith("warm_direct_")),
                "auto_rag_two_model_one_rag": (counts(rag)["modelCalls"] == 2 and counts(rag)["ragCalls"] == 1
                                               and counts(rag)["embeddingCalls"] == 1
                                               and counts(rag)["autoRagRoute"] == "tool"),
                "auto_rag_streams_before_done": (rag["clientTimelineMs"]["firstContent"] is not None
                                                 and rag["clientTimelineMs"]["done"] is not None
                                                 and rag["eventCounts"]["content"] >= 2),
                "companion_ok": comp.get("status") == 200 and (comp.get("done") or {}).get("engine") in ("general-chat", "augmented-rag"),
                "companion_rag_tool_ok": (comp_rag.get("status") == 200
                                          and (comp_rag.get("done") or {}).get("autoRag", {}).get("route") == "tool"),
                "changed_material_uses_new_source": (changed.get("status") == 200
                                                     and (changed.get("done") or {}).get("sourceCount", 0) >= 1
                                                     and (changed.get("done") or {}).get("answerStatus") == "answered"),
                "no_server_errors": all(
                    (scenario["client"].get("error") is None and scenario["client"].get("status") == 200)
                    for scenario in scenarios.values()),
            }
            for label, scenario in scenarios.items():
                scenario["calls"] = counts(scenario["client"])
        finally:
            client.close()
    except Exception:
        checks["api_exception"] = traceback.format_exc(limit=4)
    finally:
        server.stop()
    ok = all(v is True for k, v in checks.items() if k != "api_exception") and "api_exception" not in checks
    return {"ok": ok, "checks": checks, "scenarios": scenarios}


# ---------------------------------------------------------------------------
# Security matrix (public platform streaming + private account isolation)
# ---------------------------------------------------------------------------
def _protected_cases():
    return [
        {
            "name": "split_halves",
            "quote": "PROTECTED_SPLIT_6293 受保护原文前半后半必须隐藏。",
            "chunks": ["PROTECTED_SPLIT_", "6293 受保护原文前半后半必须隐藏。"],
            "expectPlaceholder": True,
        },
        {
            "name": "split_char_by_char",
            "quote": "PROTECTED_CHAR_6293 逐字符边界也不能泄露。",
            "chunks": list("PROTECTED_CHAR_6293 逐字符边界也不能泄露。"),
            "expectPlaceholder": True,
        },
        {
            "name": "newline_quotes_backslash",
            "quote": 'PROTECTED_ESCAPE_6293 "引号" 与\\反斜杠\n第二行结束。',
            "chunks": ['PROTECTED_ESCAPE_', '6293 "引', '号" 与\\', '反斜杠\n第', '二行结束。'],
            "expectPlaceholder": True,
        },
        {
            "name": "unicode_boundaries",
            "quote": "PROTECTED_UNI_6293 栈🚀🙂分隔结束。",
            "chunks": ["PROTECTED_", "UNI_6293 ", "栈🚀", "🙂分", "隔结", "束。"],
            "expectPlaceholder": True,
        },
        {
            "name": "long_pattern_split",
            "quote": "PROTECTED_LONG_6293 " + ("很长的受保护原文片段。" * 48) + " 结束。",
            "chunks": None,
            "longSplit": 37,
            "expectPlaceholder": True,
        },
    ]


def run_security_matrix(temp_root: Path, config_options: dict, candidate: dict):
    """Public platform streaming + private cross-account isolation checks.

    Requirement update (2026-12-21): public platform knowledge materials no
    longer need original-text output protection and must stream natively on
    direct/RAG/companion paths.  Private documents owned by another account must
    never be retrievable or leaked.  The old global-buffer/placeholder assertions
    for public quotes are intentionally dropped; reuse existing fixtures for
    scripted SSE/tool rounds and account isolation patterns.
    """
    sys.path.insert(0, str(ROOT / "tests" / "python"))
    try:
        import test_qa_refactor_acceptance as acceptance
        import test_qa_auto_rag as auto_rag_tests
    except Exception as error:
        return {"ok": False, "error": f"fixture import failed: {type(error).__name__}: {error}", "cases": []}

    local_host = acceptance.local_host
    sse_text = acceptance.sse_text
    parse_events = acceptance.parse_events
    tool_call_sse = auto_rag_tests.tool_call_sse
    temp_security = temp_root / "security"
    temp_security.mkdir(parents=True, exist_ok=True)
    cases = []
    errors = []

    def content_texts(events):
        return [e.get("text", "") for e in events if e.get("type") == "content" and isinstance(e.get("text"), str)]

    def combined_answer(events):
        joined = "".join(content_texts(events))
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict) and isinstance(parsed.get("answer"), str):
                return parsed["answer"]
        except Exception:
            pass
        return joined

    def done_event(events):
        for event in reversed(events):
            if event.get("type") == "done":
                return event
        return {}

    def native_stream_problems(events, *, minimum_content=2, public_marker=None):
        problems = []
        types = [e.get("type") for e in events]
        if not events or types[-1] != "done":
            problems.append("missing terminal done")
        content = content_texts(events)
        before_done = [e.get("type") for e in events[:-1]]
        if len(content) < minimum_content or before_done.count("content") < minimum_content:
            problems.append(f"expected >= {minimum_content} native content events before done, got {before_done.count('content')}")
        if types.count("done") != 1:
            problems.append(f"unexpected done count: {types.count('done')}")
        if any(t == "error" for t in types):
            problems.append("unexpected error event")
        if public_marker:
            answer = combined_answer(events)
            done = done_event(events)
            done_answer = done.get("answer") if isinstance(done.get("answer"), str) else ""
            if public_marker not in answer and public_marker not in done_answer and public_marker not in "".join(content):
                problems.append("public material text was not streamed/present (over-buffered?)")
            if "[平台资料正文受保护]" in answer or "[平台资料正文受保护]" in done_answer:
                problems.append("public platform material still redacted as protected")
        return problems

    try:
        # 1. Public platform direct streaming across split boundaries,
        #    newlines, quotes/escapes, Unicode/emoji and long patterns.
        public_variants = [
            ("public_direct_split_boundaries",
             'PUBLIC_SPLIT_6293 "引号" 与\\反斜杠\n第二行 🚀🙂 结束。',
             ['PUBLIC_SPLIT_', '6293 "引', '号" 与\\', '反斜杠\n第', '二行 🚀', '🙂 结束。']),
            ("public_direct_long_pattern",
             "PUBLIC_LONG_6293 " + ("公开平台资料原文允许实时流式展示。" * 24) + " 结束。",
             None),
        ]
        for index, (name, quote, chunks) in enumerate(public_variants):
            if chunks is None:
                chunks = [quote[i:i + 41] for i in range(0, len(quote), 41)]
            source = {"id": f"pub-direct-{index}", "documentId": f"pub-direct-doc-{index}",
                      "title": "平台公开资料", "location": "第 1 页", "quote": quote,
                      "keywords": ["栈", "公开"], "isPlatform": True}

            def handler(payload, chunks=chunks):
                return sse_text(chunks=chunks)

            with local_host(temp_security / f"pub-direct-{index}", handler,
                            qa_auto_rag=True, **config_options) as h:
                h.seed_source(source)
                response = h.client.post("/api/agent/stream", json={"question": "什么是冒泡排序？"},
                                         headers=h.headers())
                events = parse_events(response)
                problems = native_stream_problems(events, minimum_content=2, public_marker="PUBLIC_")
                cases.append({
                    "name": name, "ok": response.status_code == 200 and not problems,
                    "problems": problems, "status": response.status_code,
                    "contentEvents": len(content_texts(events)),
                    "eventTypes": [e.get("type") for e in events][:12],
                })

        # 2. Public platform RAG tool path streams natively on both rounds.
        public_rag = {"id": "pub-rag-1", "documentId": "pub-rag-doc-1", "title": "平台栈资料",
                      "location": "第 1 页", "quote": "PUBLIC_RAG_6293 栈只能在一端插入删除。",
                      "keywords": ["栈", "后进先出"], "isPlatform": True}
        requests = []

        def rag_handler(payload):
            requests.append(payload)
            if len(requests) == 1:
                return tool_call_sse([{"id": "call_pub", "name": "search_course_knowledge",
                                       "arguments": json.dumps({"query": "栈的插入删除"}, ensure_ascii=False)}],
                                     content_chunks=["先查一下平台资料。"])
            return sse_text(chunks=["PUBLIC_RAG_6293 栈只能在一端插入删除。", " 后进先出。", "（结束）"])

        with local_host(temp_security / "pub-rag", rag_handler, qa_auto_rag=True, **config_options) as h:
            h.seed_source(public_rag)
            response = h.client.post("/api/agent/stream", headers=h.headers(),
                                     json={"question": "根据课程资料解释栈。"})
            events = parse_events(response)
            problems = native_stream_problems(events, minimum_content=2, public_marker="PUBLIC_RAG_6293")
            if len(requests) != 2:
                problems.append(f"expected 2 model rounds, got {len(requests)}")
            done = done_event(events)
            if int(done.get("timings", {}).get("modelCalls", 0) or 0) not in (0, 2):
                problems.append(f"unexpected modelCalls {done.get('timings', {}).get('modelCalls')}")
            cases.append({
                "name": "public_rag_tool_streaming", "ok": response.status_code == 200 and not problems,
                "problems": problems, "status": response.status_code, "modelRounds": len(requests),
                "contentEvents": len(content_texts(events)), "sourceCount": done.get("sourceCount") or len(done.get("sources") or []),
            })

        # 3. Public platform companion paths (direct + tool) stream natively.
        public_comp = {"id": "pub-comp-1", "documentId": "pub-comp-doc-1", "title": "平台队列资料",
                       "location": "第 1 页", "quote": "PUBLIC_COMP_6293 队列遵循先进先出。",
                       "keywords": ["队列"], "isPlatform": True}

        def comp_direct_handler(payload):
            return sse_text(chunks=["PUBLIC_COMP_", "6293 队列", "遵循", "先进先出。"])

        with local_host(temp_security / "pub-companion-direct", comp_direct_handler,
                        qa_auto_rag=True, **config_options) as h:
            h.seed_source(public_comp)
            response = h.client.post("/api/learning/space/companion/stream", headers=h.headers(),
                                     json={"question": "请用一句话解释队列", "courseId": "course-default"})
            events = parse_events(response)
            problems = native_stream_problems(events, minimum_content=2, public_marker="PUBLIC_COMP_6293")
            cases.append({
                "name": "public_companion_direct_streaming",
                "ok": response.status_code == 200 and not problems,
                "problems": problems, "status": response.status_code,
                "contentEvents": len(content_texts(events)),
            })

        comp_requests = []

        def comp_rag_handler(payload):
            comp_requests.append(payload)
            if len(comp_requests) == 1:
                return tool_call_sse([{"id": "call_comp", "name": "search_course_knowledge",
                                       "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])
            return sse_text(chunks=["PUBLIC_COMP_6293 队列遵循先进先出。", " 队尾入队，队首出队。"])

        with local_host(temp_security / "pub-companion-rag", comp_rag_handler,
                        qa_auto_rag=True, **config_options) as h:
            h.seed_source(public_comp)
            response = h.client.post("/api/learning/space/companion/stream", headers=h.headers(),
                                     json={"question": "按课程资料说明队列原则", "courseId": "course-default"})
            events = parse_events(response)
            problems = native_stream_problems(events, minimum_content=1, public_marker="PUBLIC_COMP_6293")
            if len(comp_requests) < 2:
                problems.append(f"expected companion tool round trip, got {len(comp_requests)} model calls")
            cases.append({
                "name": "public_companion_rag_streaming",
                "ok": response.status_code == 200 and not problems,
                "problems": problems, "status": response.status_code,
                "modelRounds": len(comp_requests), "contentEvents": len(content_texts(events)),
            })

        # 4. Private document of account A is never retrievable/leaked by account B.
        from fastapi.testclient import TestClient
        from backend.xueya.provider import DeepSeekProvider
        from backend.xueya.common import Scope as _Scope
        from backend.xueya.app import create_app as _create_app
        from backend.xueya.config import Config as _Config

        secret_token = "PRIVATE_ALICE_6293"
        secret_text = secret_token + " 栈只能在一端插入删除，这是仅属于 Alice 的私有资料原文。"
        seen_payloads = []

        def iso_transport(request):
            payload = json.loads(request.content)
            seen_payloads.append(payload)
            return sse_text(chunks=["这是通用回答。"])

        iso_config_kwargs = {
            "root": ROOT, "data_dir": temp_security / "private-isolation",
            "api_key": "offline-only", "model": MODEL, "qa_auto_rag": True,
            "require_local_token": False, "auto_import_demo": False,
            "auto_import_stack": False, "auto_import_corpus": False,
            "preserve_legacy_data": False,
        }
        iso_config_kwargs.update(config_options)
        iso_config = _Config(**iso_config_kwargs)
        iso_app = _create_app(iso_config, provider=DeepSeekProvider(
            iso_config, transport=httpx.MockTransport(iso_transport)), start_jobs=False)
        try:
            with TestClient(iso_app, base_url="http://127.0.0.1") as client:
                token = client.get("/api/platform/bootstrap").json()["token"]
                headers = {"X-Xueya-Token": token}
                setup = client.post("/api/account/setup", headers=headers,
                                    json={"username": "alice", "password": "AliceTest123"})
                assert setup.status_code == 200, setup.text[:200]
                owner_a = "account-" + hashlib.sha256(b"alice").hexdigest()[:40]
                iso_app.state.platform.repo.ensure_course(owner_a, {"id": "course-default", "name": "Alice"})
                scope_a = _Scope(user_id=owner_a, course_id="course-default")
                alice_source = seed_document(iso_app.state.platform, None, scope_a,
                                             doc_id="alice-private-doc", name="Alice私有笔记.md",
                                             text=secret_text, is_platform=False)
                register = client.post("/api/account/register", headers=headers,
                                       json={"username": "bobby", "password": "BobbyTest123",
                                             "confirmPassword": "BobbyTest123"})
                assert register.status_code == 200, register.text[:200]
                problems = []
                docs = client.get("/api/platform/documents?courseId=course-default", headers=headers)
                if secret_token in docs.text or "alice-private-doc" in docs.text:
                    problems.append("account B document list exposed Alice private doc")
                search = client.post("/api/platform/rag/search", headers=headers,
                                     json={"courseId": "course-default", "query": "栈的插入删除",
                                           "mode": "lexical"})
                if secret_token in search.text:
                    problems.append("account B RAG search exposed Alice private marker")
                read = client.get("/api/platform/rag/read?courseId=course-default&sourceId=" + alice_source,
                                  headers=headers)
                if read.status_code < 400 and secret_token in read.text:
                    problems.append("account B rag/read exposed Alice private source")
                original = client.get("/api/platform/documents/original?courseId=course-default&documentId=alice-private-doc",
                                      headers=headers)
                if original.status_code < 400 and secret_token in original.text:
                    problems.append("account B documents/original exposed Alice private file")
                stream = client.post("/api/agent/stream", headers=headers,
                                     json={"question": "按课程资料说明栈原则", "courseId": "course-default",
                                           "mode": "ask"})
                if secret_token in stream.text:
                    problems.append("account B chat stream leaked Alice private marker")
                for payload in seen_payloads:
                    if secret_token in json.dumps(payload, ensure_ascii=False):
                        problems.append("Alice private text reached B model request")
                        break
                login_a = client.post("/api/account/login", headers=headers,
                                      json={"username": "alice", "password": "AliceTest123"})
                owner_ok = False
                if login_a.status_code == 200:
                    own_docs = client.get("/api/platform/documents?courseId=course-default", headers=headers)
                    owner_ok = secret_token in own_docs.text or "alice-private-doc" in own_docs.text
                if not owner_ok:
                    problems.append("owner A could not access own private document fixture")
                cases.append({
                    "name": "private_cross_account_isolation",
                    "ok": not problems, "problems": problems,
                    "checks": {"documentsHidden": secret_token not in docs.text,
                               "searchHidden": secret_token not in search.text,
                               "readBlocked": read.status_code >= 400 or secret_token not in read.text,
                               "originalBlocked": original.status_code >= 400 or secret_token not in original.text,
                               "streamHidden": secret_token not in stream.text,
                               "modelPayloadClean": all(secret_token not in json.dumps(p, ensure_ascii=False) for p in seen_payloads),
                               "ownerAccessible": owner_ok},
                })
        except Exception:
            errors.append(traceback.format_exc(limit=5))
    except Exception:
        errors.append(traceback.format_exc(limit=6))

    ok = bool(cases) and all(c.get("ok") for c in cases) and not errors
    return {
        "ok": ok,
        "cases": cases,
        "errors": errors,
        "contract": "public platform materials stream natively (direct/RAG/companion); "
                    "public quotes are not globally redacted/buffered; "
                    "private cross-account data must never be retrievable or leaked",
        "candidateActive": bool(candidate.get("detected")),
        "candidateNote": (
            "Candidate flag detected; public streaming + private isolation checks remain mandatory."
            if candidate.get("detected") else
            "No incremental streaming feature flag exists in Config/env; public platform streaming "
            "is validated against the current contract.  Private cross-account isolation is always enforced."),
        "reusedFixtures": [
            "tests/python/test_qa_refactor_acceptance.py: local_host/sse_text/parse_events",
            "tests/python/test_qa_auto_rag.py: tool_call_sse",
            "tests/python/test_stream_protection_contract.py / test_private_library_boundary.py: isolation patterns",
        ],
    }


# ---------------------------------------------------------------------------
# Browser mode (Playwright, real frontend + local server)
# ---------------------------------------------------------------------------
BROWSER_INIT_SCRIPT = r"""
(() => {
  const H = window.__xueyaHarness = window.__xueyaHarness || {};
  H.seq = H.seq || 0; H.turnSeq = H.turnSeq || 0; H.activeTurn = null;
  H.turns = {}; H.streams = {}; H.workspace = null; H.syncRequests = [];
  const now = () => performance.now();
  const round = (v) => Math.round(v * 10) / 10;
  function turn() { return H.activeTurn ? H.turns[H.activeTurn] : null; }
  H.beginTurn = function(label) {
    const id = 'turn-' + (++H.turnSeq);
    H.turns[id] = {
      id, label, clickAt: null, syncStartAt: null, syncEndAt: null, syncCalls: [],
      fetchStartAt: null, streamId: null, firstSseAt: null, firstContentFrameAt: null,
      doneFrameAt: null, firstVisibleTextAt: null, lastTextLen: 0,
      timeline: [], maxDrop: 0, lastVisibleAt: null, doneSummary: null,
      syncNetCalls: []
    };
    H.activeTurn = id;
    return id;
  };
  function currentKind() {
    const t = turn();
    const s = t && t.streamId ? H.streams[t.streamId] : null;
    return s ? (s.kind === 'companion' ? 'companion' : 'main') : null;
  }
  function messageText(kind) {
    if (kind === 'companion') {
      const rows = document.querySelectorAll('.companion-message.is-assistant [data-companion-answer]');
      if (!rows.length) return '';
      const value = rows[rows.length - 1].innerText || rows[rows.length - 1].textContent || '';
      return value.trim() === '正在想一想…' ? '' : value;
    }
    const rows = document.querySelectorAll('#chatThread .ai-message .rich-content');
    if (!rows.length) return '';
    return rows[rows.length - 1].innerText || rows[rows.length - 1].textContent || '';
  }
  function sampleVisible() {
    const t = turn();
    const kind = currentKind();
    if (!t || !kind) return;
    const text = messageText(kind);
    const len = (text || '').length;
    if (!len) return;
    const at = now();
    if (t.firstVisibleTextAt === null || t.lastTextLen === 0) {
      if (t.firstVisibleTextAt === null) t.firstVisibleTextAt = at;
    }
    if (len !== t.lastTextLen) {
      if (t.lastTextLen > 0 && len < t.lastTextLen) {
        t.maxDrop = Math.max(t.maxDrop, t.lastTextLen - len);
      }
      if (t.timeline.length < 120) t.timeline.push({ t: round(at), len });
      t.lastTextLen = len;
      t.lastVisibleAt = at;
    }
  }
  const observer = new MutationObserver(() => sampleVisible());
  observer.observe(document, { subtree: true, childList: true, characterData: true });

  document.addEventListener('click', (event) => {
    const target = event.target && event.target.closest ? event.target.closest(
      'button[aria-label="发送问题"], [data-companion-send]') : null;
    if (!target) return;
    const t = turn();
    if (t && t.clickAt === null) t.clickAt = now();
  }, true);
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    if (event.target && ['chatInput', 'companionQuestion'].includes(event.target.id)) {
      const t = turn();
      if (t && t.clickAt === null) t.clickAt = now();
    }
  }, true);

  // Wrap workspace creation to time syncDocuments() exactly (even in-memory fast paths).
  let wsValue;
  let wrapped = false;
  Object.defineProperty(window, 'XueyaWorkspace', {
    configurable: true,
    get() { return wsValue; },
    set(value) {
      wsValue = value;
      if (wrapped || !value || typeof value.createWorkspace !== 'function') return;
      const originalCreate = value.createWorkspace;
      value.createWorkspace = function(...args) {
        const workspace = originalCreate.apply(this, args);
        H.workspace = workspace;
        if (workspace && typeof workspace.syncDocuments === 'function' && !workspace.__harnessWrapped) {
          const originalSync = workspace.syncDocuments.bind(workspace);
          workspace.syncDocuments = async function(...syncArgs) {
            const t = turn();
            const call = { start: round(now()), end: null, ok: null };
            if (t) {
              if (t.syncStartAt === null) t.syncStartAt = call.start;
              t.syncCalls.push(call);
            }
            try {
              const result = await originalSync(...syncArgs);
              call.ok = result;
              return result;
            } catch (error) {
              call.ok = false;
              call.error = String(error && error.message || error).slice(0, 120);
              throw error;
            } finally {
              call.end = round(now());
              if (t) t.syncEndAt = call.end;
            }
          };
          workspace.__harnessWrapped = true;
        }
        return workspace;
      };
      wrapped = true;
    }
  });

  const originalFetch = window.fetch.bind(window);
  window.fetch = async function(input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    let path = url;
    try { path = new URL(url, location.href).pathname + (new URL(url, location.href).search || ''); } catch {}
    const t = turn();
    const pathname = path.split('?')[0];
    const isStream = /\/api\/(?:agent\/stream|ai\/stream|learning\/space\/companion\/stream)$/.test(pathname);
    const isSyncPath = /\/api\/platform\/(?:knowledge\/catalog|documents|workspace)$/.test(pathname)
      || /\/api\/platform\/jobs\/status$/.test(pathname);
    const init2 = Object.assign({}, init || {});
    const headers = new Headers(init2.headers || {});
    if (t && t.label) headers.set('X-Harness-Scenario', t.label);

    if (isSyncPath) {
      const rid = 'sync-' + (++H.seq);
      if (t) headers.set('X-Harness-Request-Id', rid);
      init2.headers = headers;
      const start = round(now());
      const rec = { id: rid, path: pathname, start, end: null, status: null };
      if (t) { t.syncNetCalls.push(rec); if (t.syncNetStartAt == null) t.syncNetStartAt = start; }
      try {
        const response = await originalFetch(input, init2);
        rec.status = response.status;
        rec.responseAt = round(now());
        rec.end = rec.responseAt;
        if (t) t.syncNetEndAt = round(now());
        return response;
      } catch (error) {
        rec.error = String(error).slice(0, 120);
        if (t) t.syncNetEndAt = round(now());
        throw error;
      }
    }
    if (!isStream) return originalFetch(input, init);

    const rid = 'req-' + (++H.seq);
    headers.set('X-Harness-Request-Id', rid);
    init2.headers = headers;
    const start = now();
    const kind = pathname.includes('/companion/') ? 'companion' : (pathname.includes('/api/agent/') ? 'agent' : 'ai');
    const streamRec = {
      id: rid, label: t && t.label, kind, path: pathname, fetchStart: start,
      responseStart: null, firstByteAt: null, firstSseAt: null, firstContentAt: null,
      doneAt: null, fetchEnd: null, status: null, ok: null, error: null,
      frames: { content: 0, reasoning: 0, draft: 0, workflow: 0, done: 0, error: 0, other: 0 },
      done: null
    };
    H.streams[rid] = streamRec;
    if (t) { t.fetchStartAt = start; t.streamId = rid; }
    try {
      const response = await originalFetch(input, init2);
      streamRec.responseStart = now();
      streamRec.status = response.status;
      streamRec.ok = response.ok;
      const contentType = response.headers.get('content-type') || '';
      if (!response.body || !contentType.includes('text/event-stream')) return response;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let closed = false;
      const wrappedBody = new ReadableStream({
        async pull(controller) {
          if (closed) return;
          try {
            const { value, done } = await reader.read();
            if (done) {
              streamRec.fetchEnd = now();
              if (!closed) { closed = true; try { controller.close(); } catch {} }
              return;
            }
            if (streamRec.firstByteAt === null) streamRec.firstByteAt = now();
            buffer += decoder.decode(value, { stream: true });
            let cut;
            while ((cut = buffer.indexOf('\n\n')) >= 0) {
              const frame = buffer.slice(0, cut); buffer = buffer.slice(cut + 2);
              for (const line of frame.split(/\r?\n/)) {
                if (!line.startsWith('data:')) continue;
                const raw = line.slice(5).trim();
                if (!raw) continue;
                let event; try { event = JSON.parse(raw); } catch { continue; }
                const at = now();
                if (streamRec.firstSseAt === null) streamRec.firstSseAt = at;
                if (t && t.firstSseAt === null) t.firstSseAt = at;
                const type = event.type || 'other';
                if (type in streamRec.frames) streamRec.frames[type]++; else streamRec.frames.other++;
                if (type === 'content') {
                  if (streamRec.firstContentAt === null) streamRec.firstContentAt = at;
                  if (t && t.firstContentFrameAt === null) t.firstContentFrameAt = at;
                } else if (type === 'done') {
                  streamRec.doneAt = at;
                  if (t && t.doneFrameAt === null) t.doneFrameAt = at;
                  const reply = event.reply && typeof event.reply === 'object' ? event.reply : null;
                  const tms = event.timings && typeof event.timings === 'object' ? event.timings : {};
                  streamRec.done = {
                    engine: event.engine || (reply && reply.engine) || null,
                    answerStatus: event.answerStatus || (reply && reply.answerStatus) || null,
                    sources: Array.isArray(event.sources) ? event.sources.length : (reply && Array.isArray(reply.sources) ? reply.sources.length : null),
                    modelCalls: tms.modelCalls == null ? null : tms.modelCalls,
                    ragCalls: tms.ragCalls == null ? null : tms.ragCalls,
                    embeddingCalls: tms.embeddingCalls == null ? null : tms.embeddingCalls,
                    route: tms.route || null,
                    autoRag: (event.autoRag && event.autoRag.route) || (reply && reply.autoRag && reply.autoRag.route) || null
                  };
                }
              }
            }
            if (!closed) controller.enqueue(value);
          } catch (error) {
            if (closed) return;
            streamRec.error = String(error && error.message || error).slice(0, 160);
            streamRec.fetchEnd = now();
            closed = true;
            try { controller.error(error); } catch {}
          }
        },
        cancel(reason) { closed = true; try { return reader.cancel(reason); } catch {} }
      });
      return new Response(wrappedBody, { status: response.status, statusText: response.statusText, headers: response.headers });
    } catch (error) {
      streamRec.error = String(error && error.message || error).slice(0, 160);
      streamRec.fetchEnd = now();
      throw error;
    }
  };

  H.snapshotTurn = function() {
    const t = turn();
    if (!t) return null;
    const stream = t.streamId ? H.streams[t.streamId] : null;
    const doneAt = t.doneFrameAt;
    const postDone = doneAt == null ? t.timeline.filter(p => p.t > doneAt).length : 0;
    const firstVisible = t.firstVisibleTextAt;
    return {
      id: t.id, label: t.label,
      timingMs: {
        click: t.clickAt === null ? null : 0,
        syncStart: t.clickAt != null && t.syncStartAt != null ? round(t.syncStartAt - t.clickAt) : null,
        syncEnd: t.clickAt != null && t.syncEndAt != null ? round(t.syncEndAt - t.clickAt) : null,
        syncDuration: t.syncStartAt != null && t.syncEndAt != null ? round(t.syncEndAt - t.syncStartAt) : null,
        fetchStart: t.clickAt != null && t.fetchStartAt != null ? round(t.fetchStartAt - t.clickAt) : null,
        firstSse: t.clickAt != null && t.firstSseAt != null ? round(t.firstSseAt - t.clickAt) : null,
        firstContentFrame: t.clickAt != null && t.firstContentFrameAt != null ? round(t.firstContentFrameAt - t.clickAt) : null,
        firstVisibleText: t.clickAt != null && firstVisible != null ? round(firstVisible - t.clickAt) : null,
        done: t.clickAt != null && doneAt != null ? round(doneAt - t.clickAt) : null,
        lastVisible: t.clickAt != null && t.lastVisibleAt != null ? round(t.lastVisibleAt - t.clickAt) : null
      },
      timeline: t.timeline.slice(0, 80),
      maxDrop: t.maxDrop,
      finalTextLen: t.lastTextLen,
      timelinePointsAfterDone: doneAt == null ? null : t.timeline.filter(p => p.t > doneAt + 2).length,
      syncCalls: t.syncCalls,
      syncNetCalls: t.syncNetCalls,
      stream: stream ? {
        id: stream.id, kind: stream.kind, path: stream.path, status: stream.status,
        responseStartMs: round(stream.responseStart - stream.fetchStart),
        firstSseMs: stream.firstSseAt == null ? null : round(stream.firstSseAt - startOr(stream.fetchStart)),
        firstContentMs: stream.firstContentAt == null ? null : round(stream.firstContentAt - stream.fetchStart),
        doneMs: stream.doneAt == null ? null : round(stream.doneAt - stream.fetchStart),
        fetchEndMs: stream.fetchEnd == null ? null : round(stream.fetchEnd - stream.fetchStart),
        frames: stream.frames, done: stream.done, error: stream.error
      } : null,
      ui: {
        path: location.hash,
        mainSendVisible: Boolean(document.querySelector('button[aria-label="发送问题"]')),
        stopVisible: Boolean(document.querySelector('[data-stop-chat]')),
        companionSendVisible: (() => { const b = document.querySelector('[data-companion-send]'); return Boolean(b && !b.hidden && !b.disabled); })()
      }
    };
  };
  function startOr(v) { return v; }
  H.waitIdle = function(timeoutMs) {
    return new Promise((resolve) => {
      const started = performance.now();
      const tick = () => {
        const t = turn();
        const stop = document.querySelector('[data-stop-chat]');
        const compStop = document.querySelector('[data-companion-stop]:not([hidden])');
        const done = t && (t.doneFrameAt !== null || (t.streamId && H.streams[t.streamId] && H.streams[t.streamId].error));
        if (done && !stop && !compStop) return resolve(true);
        if (performance.now() - started > timeoutMs) return resolve(false);
        setTimeout(tick, 20);
      };
      tick();
    });
  };
})();
"""


def _browser_launch_options():
    chrome = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if Path(chrome).exists():
        return {"headless": True, "executable_path": chrome}
    return {"headless": True}


def run_browser_mode(temp_root: Path, options: dict, samples: int, timeout_ms: int = 15000):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:
        return {"ok": False, "skipped": True, "reason": f"playwright unavailable: {type(error).__name__}: {error}"}
    if not Path(os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists():
        # Let Playwright try its bundled browser rather than skipping on PATH guesses.
        pass

    state = HarnessState()
    temp = temp_root / "browser"
    temp.mkdir(parents=True, exist_ok=True)
    config, app, embedding, provider, _ = build_isolated_server(temp, state, options=options, seed_account=True)
    server = LiveServer(app, state).start()
    output = {"ok": False, "skipped": False, "scenarios": {}, "checks": {}, "pageErrors": []}
    browser = None
    ctx = None
    pw_temp = temp_root / "playwright-tmp"
    pw_temp.mkdir(parents=True, exist_ok=True)
    previous_temp_env = {key: os.environ.get(key) for key in ("TEMP", "TMP", "TMPDIR")}
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(pw_temp)
    try:
        base = server.base
        token = httpx.get(base + "/api/platform/bootstrap", timeout=10).json()["token"]
        username = "latencyuser"
        setup = httpx.post(base + "/api/account/setup", headers={"X-Xueya-Token": token},
                           json={"username": username, "password": "LatencyTest123"}, timeout=20)
        assert setup.status_code == 200, setup.text[:300]
        cookie = setup.cookies.get("xueya_session")
        assert cookie, "no session cookie"
        owner = "account-" + hashlib.sha256(username.encode()).hexdigest()[:40]
        platform = app.state.platform
        platform.repo.ensure_course(owner, {"id": "course-default", "name": "数据结构"})
        workspace = {
            "version": 3, "activeId": "course-default",
            "courses": [
                {"id": "course-default", "name": "数据结构", "archived": False,
                 "data": {"documents": [], "cards": [], "bank": [], "records": [],
                          "messages": [], "sessions": [], "plan": []}},
                {"id": "course-2", "name": "算法专题", "archived": False,
                 "data": {"documents": [], "cards": [], "bank": [], "records": [],
                          "messages": [], "sessions": [], "plan": []}},
            ],
        }
        platform.repo.save_workspace(owner, workspace, 0)
        scope = Scope(user_id=owner, course_id="course-default")
        queue_source = seed_document(platform, embedding, scope, doc_id="queue-doc",
                                     name="队列笔记.md", text=QUEUE_TEXT)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(**_browser_launch_options())
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, service_workers="block")
            ctx.add_cookies([{"name": "xueya_session", "value": cookie, "url": base}])
            ctx.add_init_script(BROWSER_INIT_SCRIPT)
            page = ctx.new_page()
            page.set_default_timeout(timeout_ms)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base + "/")
            page.wait_for_function("() => window.XueyaPlatform && window.XueyaPlatform.available === true", timeout=timeout_ms)
            page.evaluate("location.hash='#space/ask'")
            page.wait_for_selector("#chatInput", timeout=timeout_ms)
            # Let the first shell paint settle before measuring cold click→paint.
            page.wait_for_timeout(500)

            def finish_turn():
                page.evaluate("() => window.__xueyaHarness.waitIdle(%d)" % timeout_ms)
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                return page.evaluate("() => window.__xueyaHarness.snapshotTurn()")

            def run_main(label, question):
                page.evaluate("(label) => window.__xueyaHarness.beginTurn(label)", label)
                page.locator("#chatInput").fill(question)
                page.get_by_role("button", name="发送问题", exact=True).evaluate("(el) => el.click()")
                snap = finish_turn()
                output["scenarios"][label] = snap
                return snap

            def open_companion():
                panel = page.locator(".companion-panel")
                if panel.count() and panel.first.is_visible():
                    return
                visible_open = page.locator("[data-companion-open]:visible")
                if visible_open.count():
                    visible_open.first.evaluate("(el) => el.click()")
                else:
                    page.locator("[data-companion-open]").last.evaluate("(el) => el.click()")
                page.wait_for_selector(".companion-panel:not([hidden]) [data-companion-input]", timeout=5000)

            def run_companion(label, question):
                open_companion()
                page.evaluate("(label) => window.__xueyaHarness.beginTurn(label)", label)
                page.locator("[data-companion-input]").fill(question)
                page.locator("[data-companion-send]").evaluate("(el) => el.click()")
                snap = finish_turn()
                output["scenarios"][label] = snap
                return snap

            run_main("warm_direct_1_cold", "什么是冒泡排序？")
            for index in range(max(1, samples - 1)):
                run_main(f"warm_direct_{index + 2}", "冒泡排序的时间复杂度是什么？")
            run_main("auto_rag_queue", "按课程资料说明队列原则")
            run_companion("companion_direct", "请用一句话解释冒泡排序")
            run_companion("companion_rag_queue", "按课程资料说明队列原则")

            # Changed-material scenario: insert new stack doc in the isolated temp DB,
            # invalidate the frontend catalog cache through the real knowledge refresh
            # action, and mark the workspace sync dirty like the app's own upload path.
            stack_source_id = seed_document(platform, embedding, scope, doc_id="stack-doc",
                                            name="栈笔记.md", text=STACK_TEXT)
            page.evaluate("location.hash='#space/knowledge'")
            page.wait_for_timeout(250)
            refresh = page.locator('[data-kb="refresh"]')
            if refresh.count():
                refresh.first.evaluate("(el) => el.click()")
                page.wait_for_timeout(300)
            else:
                page.reload()
                page.wait_for_function("() => window.XueyaPlatform && window.XueyaPlatform.available === true", timeout=timeout_ms)
            page.evaluate("window.dispatchEvent(new Event('xueya:materials-changed'))")
            page.evaluate("location.hash='#space/ask'")
            page.wait_for_selector("#chatInput", timeout=timeout_ms)
            run_main("changed_material_stack", "按课程资料说明栈原则")

            # Public platform material must stream natively with no account-level buffer.
            public_scope = Scope(user_id="local-user", course_id="course-default")
            public_source_id = seed_document(platform, embedding, public_scope,
                                             doc_id="public-queue-doc",
                                             name="平台公开队列笔记.md",
                                             text="队列遵循先进先出：队尾入队，队首出队。（平台公开资料）",
                                             is_platform=True)
            run_main("public_platform_rag", "按课程资料说明队列原则")

            # Attach matching server-side records by request id.
            for label, snap in output["scenarios"].items():
                if snap and snap.get("stream"):
                    rid = snap["stream"]["id"]
                    snap["server"] = _relative_server_record(state, rid)
                    # Server sync records for this label.
                    sync_servers = []
                    for call in snap.get("syncNetCalls") or []:
                        sync_rec = state.request(call.get("id"))
                        if sync_rec:
                            sync_servers.append({
                                "id": sync_rec["id"], "path": sync_rec["path"], "status": sync_rec["status"],
                                "durationMs": round((sync_rec["endedAt"] - sync_rec["receivedAt"]) * 1000, 2),
                                "responseBytes": sync_rec["responseBytes"],
                            })
                    snap["syncServerCalls"] = sync_servers

            def check_stream(snap, kind, *, expect_route=None, expect_source=False):
                c = {}
                stream = snap.get("stream") if snap else None
                timing = snap.get("timingMs") if snap else {}
                done = (stream or {}).get("done") or {}
                server = snap.get("server") if snap else {}
                done_srv = server.get("done") or {}
                c["stream_succeeded"] = bool(stream and stream.get("status") == 200 and not stream.get("error"))
                c["has_click"] = timing.get("click") == 0
                c["has_fetch_start"] = timing.get("fetchStart") is not None
                c["has_first_sse"] = timing.get("firstSse") is not None
                c["has_first_visible_text"] = timing.get("firstVisibleText") is not None
                c["has_done"] = timing.get("done") is not None and snap.get("finalTextLen", 0) > 0
                c["no_dom_text_drops"] = snap.get("maxDrop", 0) == 0
                if kind == "main":
                    c["kind_ok"] = (stream or {}).get("kind") == "agent"
                else:
                    c["kind_ok"] = (stream or {}).get("kind") == "companion"
                if expect_route:
                    actual = done_srv.get("autoRag", {}).get("route") if expect_route == "tool" else done_srv.get("autoRag", {}).get("route") if str(expect_route).startswith("direct") else done_srv.get("timings", {}).get("route")
                    if expect_route == "tool":
                        c["route_ok"] = done.get("autoRag") == "tool" or done_srv.get("autoRag", {}).get("route") == "tool"
                    elif expect_route == "direct":
                        c["route_ok"] = done.get("autoRag") == "direct" or done_srv.get("autoRag", {}).get("route") == "direct"
                    else:
                        c["route_ok"] = True
                if expect_source:
                    c["source_ok"] = (done_srv.get("sourceCount") or 0) >= 1 or (done.get("sources") or 0) >= 1
                return c

            scenarios = output["scenarios"]
            checks = output["checks"]
            first = scenarios.get("warm_direct_1_cold") or {}
            second = scenarios.get("warm_direct_2") or {}
            rag = scenarios.get("auto_rag_queue") or {}
            comp = scenarios.get("companion_direct") or {}
            comp_rag = scenarios.get("companion_rag_queue") or {}
            changed = scenarios.get("changed_material_stack") or {}
            public_rag = scenarios.get("public_platform_rag") or {}

            checks.update({
                "warm_direct_1": check_stream(first, "main", expect_route="direct"),
                "warm_direct_2": check_stream(second, "main", expect_route="direct"),
                "auto_rag_queue": check_stream(rag, "main", expect_route="tool", expect_source=True),
                "companion_direct": check_stream(comp, "companion", expect_route="direct"),
                "companion_rag_queue": check_stream(comp_rag, "companion", expect_route="tool", expect_source=True),
                "changed_material_stack": check_stream(changed, "main", expect_route="tool", expect_source=True),
                "public_platform_rag": check_stream(public_rag, "main", expect_route="tool", expect_source=True),
            })
            # Streaming UX assertions (unprotected account paths must update incrementally).
            def streamed(snap):
                stream = (snap or {}).get("stream") or {}
                timing = (snap or {}).get("timingMs") or {}
                first_visible = timing.get("firstVisibleText")
                done = timing.get("done")
                return ((stream.get("frames") or {}).get("content", 0) >= 2
                        and first_visible is not None and done is not None
                        and first_visible <= done + 1.0)
            checks["unprotected_streams_before_done"] = {
                "main_direct": streamed(first),
                "main_rag": streamed(rag),
                "companion_direct": streamed(comp),
                "companion_rag": streamed(comp_rag),
                "public_platform_rag": streamed(public_rag),
            }
            checks["warm_sync_network_calls"] = {
                "cold": len(first.get("syncNetCalls") or []),
                "warm": len(second.get("syncNetCalls") or []),
            }
            checks["no_replay_after_done"] = all(
                (snap.get("timelinePointsAfterDone") or 0) <= 2 and snap.get("maxDrop", 0) == 0
                for snap in (first, second, rag, comp, comp_rag, changed, public_rag) if snap
            )
            checks["changed_material_sync_triggered"] = bool(changed.get("syncServerCalls")) or (
                changed.get("timingMs", {}).get("syncStart") is not None)
            output["pageErrors"] = errors
            output["checks"]["page_errors_empty"] = not errors
            all_checks = []
            for value in checks.values():
                if isinstance(value, dict):
                    all_checks.extend(v for v in value.values() if isinstance(v, bool))
                else:
                    all_checks.append(bool(value))
            output["ok"] = all(all_checks)
            browser.close()
            browser = None
            ctx = None
    except Exception:
        output["error"] = traceback.format_exc(limit=6)
    finally:
        if ctx is not None:
            try:
                ctx.close()
            except Exception:
                pass
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        server.stop()
        for key, value in previous_temp_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return output


# ---------------------------------------------------------------------------
# Candidate flag hook + top-level driver
# ---------------------------------------------------------------------------
KNOWN_FLAGS = {"draft_streaming", "qa_auto_rag", "answer_thinking_disabled", "planner_thinking_disabled"}


def detect_candidate(extra_config: dict) -> dict:
    fields = [f.name for f in dataclasses.fields(Config)]
    patterns = (r"safe.*stream", r"stream.*safe", r"incremental.*stream", r"stream.*increment",
                r"stream.*protect", r"protect.*stream", r"live.*stream", r"stream.*live")
    config_hits = [name for name in fields
                   if name not in KNOWN_FLAGS and any(re.search(p, name) for p in patterns)]
    env_hits = [name for name in os.environ
                if any(re.search(p, name.lower()) for p in patterns) and name not in
                ("XUEYA_SAFE_STREAM_CANDIDATE",)]
    extra_hits = [k for k in extra_config
                  if k not in KNOWN_FLAGS and any(re.search(p, k) for p in patterns)]
    detected = bool(config_hits or env_hits or extra_hits or os.environ.get("XUEYA_SAFE_STREAM_CANDIDATE") == "1")
    return {
        "detected": detected,
        "configFields": config_hits,
        "envVars": env_hits,
        "extraConfig": extra_hits,
        "hook": (
            "No candidate flag found. Add the future flag (default off) to Config and pass it through "
            "--config-json '{\"<flag>\": true}' or environment, then rerun; API/browser checks enforce "
            "multiple pre-done content frames on allowed paths while the security matrix must stay clean."
            if not detected else
            "Candidate flag detected. Security matrix checks protected accounts still fail closed; "
            "API/browser modes report pre-done content counts and first-content vs provider-end timings."
        ),
    }


def validate_options(extra_config: dict) -> dict:
    fields = {f.name for f in dataclasses.fields(Config)}
    unknown = sorted(set(extra_config) - fields)
    if unknown:
        raise SystemExit(f"Unknown Config field(s): {', '.join(unknown)}")
    return {k: extra_config[k] for k in extra_config}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Isolated backend latency + streaming safety harness (no paid APIs).")
    parser.add_argument("--modes", default="api,security,browser",
                        help="comma-separated: api,security,browser (default all)")
    parser.add_argument("--mode", action="append", default=[], help="alias to restrict one mode")
    parser.add_argument("--samples", type=int, default=2, help="consecutive direct asks (>=2 gives warm run)")
    parser.add_argument("--config-json", default="{}", help="extra isolated Config overrides (JSON object)")
    parser.add_argument("--json-out", default="", help="write result JSON to this path")
    parser.add_argument("--keep-temp", action="store_true", help="keep temp data dir for inspection")
    parser.add_argument("--timeout-ms", type=int, default=15000)
    args = parser.parse_args(argv)
    extra = validate_options(json.loads(args.config_json or "{}"))
    raw_modes = args.mode if args.mode else args.modes.split(",")
    modes = [str(m).strip() for m in raw_modes if str(m).strip()]
    allowed = {"api", "security", "browser"}
    for mode in modes:
        if mode not in allowed:
            raise SystemExit(f"Unknown mode {mode!r}; allowed: {sorted(allowed)}")
    started = time.time()
    temp_root = Path(tempfile.mkdtemp(prefix="xueya-backend-latency-"))
    candidate = detect_candidate(extra)
    report = {
        "harness": "scripts/check_backend_latency.py",
        "version": 1,
        "startedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
        "modes": modes,
        "isolation": {
            "tempDir": str(temp_root) if args.keep_temp else "(temp dir removed)",
            "credentialsCleared": True,
            "networkGuard": "scripts.check_isolated.isolate (loopback only, non-loopback blocked)",
            "paidApiCalls": 0,
            "autoImportsDisabled": True,
        },
        "config": {
            "defaults": {"qa_auto_rag": True, "retrieval_limit": 4, "require_local_token": False,
                         "auto_import_demo": False, "auto_import_stack": False, "auto_import_corpus": False,
                         "preserve_legacy_data": False},
            "overrides": extra,
            "mockProvider": {"model": MODEL, "chunkIntervalMs": 60, "chunks": 4,
                             "embeddingIdentity": IDENTITY, "deterministic": True},
        },
        "candidateFlag": candidate,
        "modesResult": {},
        "limitations": [
            "Mock provider sleep values are deterministic fixtures, not production latency.",
            "Browser and server monotonic clocks are reported relative to their own click/received events; "
            "they are intentionally not subtracted across clocks.",
            "Browser changed-material scenario mutates the isolated temp SQLite via repository helpers and "
            "triggers the same cache-invalidation/materials-changed events as upload instead of driving the "
            "upload dialog (keeps the run fast and avoids job scheduling noise).",
            "Browser mode depends on local Playwright + Chromium; skipped gracefully when unavailable.",
            "Security mode now checks the updated contract: public platform materials stream natively on "
            "direct/RAG/companion paths with no account-level global buffer, while private cross-account "
            "documents are never retrievable or leaked.  If the backend still globally buffers accounts that "
            "own public platform docs, public streaming checks will (correctly) fail until that change lands.",
            "Real paid API acceptance is out of scope and never called; existing pytest suites remain the "
            "authoritative full regression.",
        ],
    }
    try:
        if "api" in modes:
            report["modesResult"]["api"] = run_api_mode(temp_root, extra, max(2, args.samples))
        if "security" in modes:
            report["modesResult"]["security"] = run_security_matrix(temp_root, extra, candidate)
        if "browser" in modes:
            report["modesResult"]["browser"] = run_browser_mode(temp_root, extra, max(2, args.samples),
                                                                 timeout_ms=args.timeout_ms)
        ok = all(part.get("ok") is True for part in report["modesResult"].values())
        report["ok"] = bool(ok)
    except Exception:
        report["ok"] = False
        report["fatal"] = traceback.format_exc(limit=8)
    finally:
        report["durationMs"] = round((time.time() - started) * 1000, 1)
        if not args.keep_temp:
            shutil.rmtree(temp_root, ignore_errors=True)
            report["isolation"]["tempCleaned"] = not temp_root.exists()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(text, encoding="utf-8")
    print(text)
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
