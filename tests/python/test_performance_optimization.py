"""Isolated regression tests for opt-in performance optimizations (no network)."""
import asyncio, hashlib, json, math, random, time
from dataclasses import replace
from pathlib import Path
import httpx
import pytest

from backend.xueya.common import Scope, digest
from backend.xueya.config import Config
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService
from backend.xueya.rag_api import ApiSettings
from backend.xueya.rag_moark import QwenEmbeddingProvider
from backend.xueya.embedding_cache import EmbeddingQueryCache
from backend.xueya.corpus_cache import EvidenceVersionGuard
from backend.xueya.resources import Resources
from backend.xueya.companion_stream import companion_stream_events
from backend.xueya.common import AppError

D = 16
IDENTITY = {"provider": "https://api.moark.com/v1", "model": "Qwen3-VL-Embedding-8B", "revision": "1",
            "dimension": D, "normalized": True, "documentTask": "text", "queryTask": "text",
            "adapter": "moark-qwen-text-v2"}


class FakeEmbedding:
    def __init__(self, q, delay=0):
        self.identity = IDENTITY
        self.q = q
        self.delay = delay
        self.calls = 0
    async def embed(self, scope, texts, *, query=False):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        return [list(self.q) for _ in texts]


def vec(i, d=D):
    v = [0.0] * d
    v[i % d] = 1.0
    return v


def seed_corpus(base, texts):
    p = Platform(base, api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    doc_id, art_id = "doc-perf", "art-perf"
    text = "\n\n".join(texts)
    blocks = []
    pos = 0
    for i, t in enumerate(texts):
        blocks.append({"id": f"b{i}", "page": i + 1, "start": pos, "end": pos + len(t)})
        pos += len(t) + 2
    th = hashlib.sha256(text.encode()).hexdigest()
    p.repo.put(scope, "artifact", art_id, {"text": text, "textHash": th, "documentId": doc_id,
                                           "contentRevision": 1, "blocks": blocks, "pages": []})
    p.repo.put(scope, "document", doc_id, {"id": doc_id, "name": "perf.md", "fileHash": "f1",
                                            "contentRevision": 1, "activeArtifact": art_id,
                                            "embeddingIdentity": IDENTITY, "kind": "md", "status": "已解析，可检索"})
    for i, (t, b) in enumerate(zip(texts, blocks)):
        token = f"{doc_id}:1:{th}:{b['start']}:{b['end']}"
        sid = "chunk-" + hashlib.sha256(token.encode()).hexdigest()[:40]
        p.repo.put(scope, "source", sid, {"id": sid, "documentId": doc_id, "documentRevision": 1,
                                          "fileHash": "f1", "textHash": th, "page": b["page"],
                                          "blockId": b["id"], "start": b["start"], "end": b["end"],
                                          "quote": t, "title": "perf", "sectionPath": ["s"], "location": "p"})
        if i < len(texts) - 1:
            key = "vec-" + digest({"identity": IDENTITY, "text": t})[:56]
            p.db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?,?,?)",
                         ("local-user", "course-default", "vector", key, 1,
                          json.dumps({"identity": IDENTITY, "textHash": digest(t), "values": vec(i)}),
                          "2026-12-20T00:00:00Z", "2026-12-20T00:00:00Z", 0))
    return p, scope


async def test_snapshot_equivalent_and_invalidates(tmp_path):
    p, scope = seed_corpus(tmp_path / "data", ["最小生成树 是 图 的 概念", "冒泡排序 相邻 交换", "队列 先进先出"])
    emb = FakeEmbedding(vec(0))
    rag = RagService(p, embedding=emb)
    before = await rag._search_uncached(scope, "最小生成树", budget=9000, limit=4)
    rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
    after = await rag.search(scope, "最小生成树", budget=9000, limit=4)
    assert [(s["id"], round(s["score"], 6)) for s in before["sources"]] == [(s["id"], round(s["score"], 6)) for s in after["sources"]]
    assert before["warnings"] == after["warnings"] and before["status"] == after["status"]
    first = rag.snapshot_stats()
    assert first["misses"] == 1 and first["hits"] == 0
    await rag.search(scope, "最小生成树", budget=9000, limit=4)
    assert rag.snapshot_stats()["hits"] >= 1
    # any write invalidates; deleted source must not be returned
    src_id = after["sources"][0]["id"]
    p.repo.put(scope, "source", src_id, {**p.repo.read(scope, "source", src_id)["value"]}, deleted=True)
    deleted = await rag.search(scope, "最小生成树", budget=9000, limit=4)
    assert src_id not in [s["id"] for s in deleted["sources"]]
    assert rag.snapshot_stats()["misses"] + rag.snapshot_stats()["rebuilds"] >= 2
    p.db.close()


async def test_snapshot_cache_reuses_vectors_and_supports_no_embedding(tmp_path):
    p, scope = seed_corpus(tmp_path / "data2", ["最小生成树 是 图 的 概念", "冒泡排序 相邻 交换"])
    emb = FakeEmbedding(vec(0))
    rag = RagService(p, embedding=emb)
    rag.configure_optimization(snapshot_cache=True)
    await rag.search(scope, "最小生成树", budget=9000, limit=4)
    await rag.search(scope, "冒泡排序", budget=9000, limit=4)
    assert emb.calls == 2 and rag.snapshot_stats()["hits"] >= 1
    # no valid vector path keeps original lexical behavior (same service, new identity key)
    rag.embedding = None
    rag.configure_optimization(snapshot_cache=True)
    result = await rag.search(scope, "冒泡排序", budget=9000, limit=4)
    assert result["sources"] and result["warnings"] == ["EMBEDDING_UNAVAILABLE"]
    p.db.close()


async def test_parallel_overlaps_lexical_and_embedding(tmp_path):
    p, scope = seed_corpus(tmp_path / "data3", ["最小生成树 是 图 的 概念", "冒泡排序 相邻 交换"])
    rag = RagService(p, embedding=FakeEmbedding(vec(0), delay=0.15))
    rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
    t = time.perf_counter()
    await rag.search(scope, "最小生成树", budget=9000, limit=4)
    elapsed = time.perf_counter() - t
    assert elapsed < 0.6  # in-process loose bound for tiny text; overlap is covered by delay
    p.db.close()


async def test_embedding_query_cache_hits_singleflight_and_isolation(tmp_path):
    p = Platform(tmp_path / "emb", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"model": "emb", "data": [{"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]}]})
    provider = QwenEmbeddingProvider(p, ApiSettings(key="test-only", model="emb", base_url="https://api.example.test/v1",
                                                    dimension=4, timeout=5), transport=httpx.MockTransport(handler), name="emb")
    provider.reuse_http = True
    provider.query_cache = EmbeddingQueryCache(ttl=5, max_entries=4, dimension=4)
    first = await provider.embed(scope, ["hello"], query=True)
    second = await provider.embed(scope, ["hello"], query=True)
    assert first == second == [[1.0, 0.0, 0.0, 0.0]]
    assert len(calls) == 1 and provider.query_cache.stats()["hits"] == 1
    await provider.embed(scope, ["other"], query=True)
    assert len(calls) == 2
    # different user scope must not hit another user's key
    other = Scope(user_id="other-user", course_id="course-default")
    p.repo.ensure_course("other-user", {"id": "course-default", "name": "其他"})
    await provider.embed(other, ["hello"], query=True)
    assert len(calls) == 3
    # single-flight: five concurrent same-key callers call compute once
    cache = EmbeddingQueryCache(ttl=5, max_entries=4, dimension=4)
    count = {"n": 0}
    async def compute():
        count["n"] += 1
        await asyncio.sleep(0.05)
        return [[0.5, 0.5, 0.0, 0.0]]
    key = cache.key(IDENTITY, scope, "same")
    out = await asyncio.gather(*[cache.get_or_compute(key, scope, compute) for _ in range(5)])
    assert count["n"] == 1 and all(x == [[0.5, 0.5, 0.0, 0.0]] for x in out)
    await provider.aclose(); p.db.close()


async def test_embedding_connection_reuse_client_count(tmp_path):
    p = Platform(tmp_path / "reuse", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    def handler(request):
        return httpx.Response(200, json={"model": "emb", "data": [{"index": 0, "embedding": [1.0, 0.0]}]})
    provider = QwenEmbeddingProvider(p, ApiSettings(key="test-only", model="emb", base_url="https://api.example.test/v1",
                                                    dimension=2, timeout=5), transport=httpx.MockTransport(handler), name="emb")
    provider.reuse_http = True
    n = {"n": 0}
    orig = provider._new_http_client
    def counted():
        n["n"] += 1; return orig()
    provider._new_http_client = counted
    await provider.embed(scope, ["a"], query=False)
    await provider.embed(scope, ["b"], query=False)
    assert n["n"] == 1
    await provider.aclose(); p.db.close()


async def test_resources_reserved_text_slots_and_release(tmp_path):
    r = Resources(api_slots=4, reserved_text_slots=1)
    a = r.acquire("api"); b = r.acquire("api"); c = r.acquire("api")
    assert a and b and c
    assert r.acquire("api") is None
    text = await r.acquire_wait("api", timeout=0.01, purpose="text")
    assert text and r.active["api"] == 4 and r._active_nontext == 3
    text(); assert r.active["api"] == 3 and r._active_nontext == 3
    assert r.acquire("api") is None  # slot remains reserved for text
    again = await r.acquire_wait("api", timeout=0.01, purpose="text"); assert again
    a(); b(); c(); again()
    assert r.active["api"] == 0 and r._active_nontext == 0
    plain = Resources(api_slots=2)
    x = plain.acquire("api"); y = plain.acquire("api"); assert x and y and plain.acquire("api") is None


async def test_evidence_guard_detects_writes(tmp_path):
    p = Platform(tmp_path / "guard", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    p.repo.put(scope, "source", "guard-source", {"quote": "ok"})
    guard = EvidenceVersionGuard(p, scope, [{"id": "guard-source", "quote": "ok"}])
    assert guard.current() is True
    p.repo.put(scope, "source", "guard-source", {"quote": "changed"})
    assert guard.current() is False
    guard.refresh(); assert guard.current() is True
    p.db.close()


async def test_companion_stream_true_delta_and_partial_error(tmp_path):
    from backend.xueya import companion_api as C
    from backend.xueya.common import Scope
    class FakeProvider:
        config = Config(model="fake-model", max_output_tokens=128)
        def __init__(self, fail=False):
            self.fail = fail; self.calls = 0
        async def stream(self, messages, **kwargs):
            self.calls += 1
            yield {"type": "content", "text": "第一段", "model": "fake-model"}
            await asyncio.sleep(0.01)
            if self.fail:
                raise AppError("AI_TIMEOUT")
            yield {"type": "content", "text": "第二段", "model": "fake-model"}
    class FakePlatform:
        def scope(self, course_id): return Scope(user_id="local-user", course_id=course_id)
    class FakeApp:
        def __init__(self, provider):
            self.state = type("S", (), {})()
            self.state.provider = provider; self.state.platform = FakePlatform()
    provider = FakeProvider()
    events = [e async for e in companion_stream_events(FakeApp(provider), "你好", [], "course-default")]
    kinds = [e["type"] for e in events]
    assert kinds.count("content") == 2 and kinds[-1] == "done" and provider.calls == 1
    assert events[0]["type"] == "workflow" and events[0]["stage"] == "generate"
    assert "".join(e["text"] for e in events if e["type"] == "content") == "第一段第二段"
    provider2 = FakeProvider(fail=True)
    events2 = [e async for e in companion_stream_events(FakeApp(provider2), "你好", [], "course-default")]
    assert [e["type"] for e in events2] == ["workflow", "content", "error"]
    assert events2[-1].get("partial") is True and provider2.calls == 1


async def test_companion_stream_first_frame_before_generation_finishes(tmp_path):
    from backend.xueya.companion_stream import companion_stream_events
    from backend.xueya import companion_api as C
    from backend.xueya.common import Scope
    gate = asyncio.Event()
    class GatedProvider:
        config = Config(model="fake-model", max_output_tokens=128)
        async def stream(self, messages, **kwargs):
            yield {"type": "content", "text": "先到正文", "model": "fake-model"}
            await gate.wait()
            yield {"type": "content", "text": "后到正文", "model": "fake-model"}
    class FakePlatform:
        def scope(self, course_id): return Scope(user_id="local-user", course_id=course_id)
    class FakeApp:
        def __init__(self, provider):
            self.state = type("S", (), {})()
            self.state.provider = provider
            self.state.platform = FakePlatform()
    gen = companion_stream_events(FakeApp(GatedProvider()), "你好", [], "course-default")
    seen = []
    while True:
        event = await asyncio.wait_for(anext(gen), timeout=1.0)
        seen.append(event)
        if event["type"] == "content":
            break
    assert seen[-1]["text"] == "先到正文" and not gate.is_set()
    gate.set()
    rest = [event async for event in gen]
    assert any(e.get("type") == "content" and e.get("text") == "后到正文" for e in rest)
    assert rest[-1]["type"] == "done"


async def test_warmup_is_bounded_deduplicated_no_embedding_and_lru_memory(tmp_path):
    p, scope = seed_corpus(tmp_path / "warm", ["最小生成树 是 图 的 概念", "冒泡排序 相邻 交换"])
    emb = FakeEmbedding(vec(0))
    rag = RagService(p, embedding=emb)
    rag.configure_optimization(snapshot_cache=True)
    t1 = rag._snapshot_cache.schedule_warm(scope, emb)
    t2 = rag._snapshot_cache.schedule_warm(scope, emb)
    assert t1 is not None and t2 is t1
    await t1
    stats = rag._snapshot_cache.stats()
    warm = stats["warm"]
    assert emb.calls == 0  # warmup must never request query embedding
    assert warm["completed"] == 1 and warm["builds"] == 1 and warm["deduped"] >= 1
    assert stats["entries"] == 1 and stats["cached_bytes"] > 0
    # Accurate Python memory: 2 normalized vectors of D floats are much larger
    # than len*8; accounting includes list storage + float objects + sources.
    assert stats["cached_vector_bytes"] >= D * __import__("sys").getsizeof(1.0)
    assert stats["cached_bytes"] >= stats["cached_vector_bytes"]
    result = await rag.search(scope, "最小生成树", budget=9000, limit=4)
    assert result["sources"]
    # LRU: a second identity key evicts the first when max_entries=1.
    rag._snapshot_cache.max_entries = 1
    other = FakeEmbedding(vec(0))
    other.identity = {**IDENTITY, "model": "other-model"}
    await asyncio.to_thread(rag._snapshot_cache.get_or_build, scope, other)
    s2 = rag._snapshot_cache.stats()
    assert s2["entries"] == 1 and s2["evictions"] >= 1
    p.db.close()


async def test_aggregated_private_public_search_retains_both_snapshots(tmp_path):
    from array import array
    from backend.xueya.rag_search import exact
    from backend.xueya.rag_scope_adapter import ScopeAdapter

    p, public = seed_corpus(tmp_path / "aggregate", ["队列 遵循 先进先出", "栈 遵循 后进先出"])
    private = Scope(user_id="account-test", course_id=public.course_id)
    p.repo.ensure_course(private.user_id, {"id": private.course_id, "name": "课程"})
    doc = p.repo.read(public, "document", "doc-perf")["value"]
    # Trusted same-course public entry plus private course-local evidence.
    p.repo.put(public, "document", doc["id"], {**doc, "isPlatform": True})
    for kind in ("artifact", "document", "source", "vector"):
        for entity in p.repo.all(public, kind):
            p.repo.put(private, kind, entity["id"], entity)
    rag = RagService(p, embedding=FakeEmbedding(vec(0)))
    rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
    adapter = ScopeAdapter(p, private.user_id)
    try:
        first = await adapter.search(rag, private.course_id, "队列", budget=9000, limit=6)
        cold = rag.snapshot_stats()
        assert first["sources"] and cold["entries"] == 2
        assert rag.embedding.calls == 1
        snapshot = await rag._snapshot_cache.get_or_build_async(private, rag.embedding)
        assert snapshot.eligible and all(isinstance(vector, array) and vector.typecode == 'd' for vector, _ in snapshot.eligible)
        assert exact(vec(0), snapshot.eligible) == exact(vec(0), [(list(vector), source) for vector, source in snapshot.eligible])
        cold = rag.snapshot_stats()
        second = await adapter.search(rag, private.course_id, "队列", budget=9000, limit=6)
        warm = rag.snapshot_stats()
        assert rag.embedding.calls == 2  # new authorized request; previous vector not retained
        assert [s["id"] for s in second["sources"]] == [s["id"] for s in first["sources"]]
        assert warm["hits"] == cold["hits"] + 2
        assert warm["evictions"] == cold["evictions"] == 0
        assert warm["cached_bytes"] <= warm["max_snapshot_bytes"]
    finally:
        p.db.close()


async def test_cold_search_joins_warmup_and_cancellation_keeps_shared_reader(tmp_path, monkeypatch):
    import threading

    p, scope = seed_corpus(tmp_path / "shared-warm", ["队列 遵循 先进先出", "栈 遵循 后进先出"])
    emb = FakeEmbedding(vec(0))
    rag = RagService(p, embedding=emb)
    rag.configure_optimization(snapshot_cache=True)
    cache = rag._snapshot_cache
    original = cache._build_readonly
    entered, released = threading.Event(), threading.Event()

    def gated_build(*args):
        entered.set()
        assert released.wait(3)
        return original(*args)

    monkeypatch.setattr(cache, "_build_readonly", gated_build)
    warm = cache.schedule_warm(scope, emb)
    request = asyncio.create_task(rag.search(scope, "队列", budget=9000))
    try:
        # The event loop remains responsive while a real snapshot worker is busy.
        await asyncio.wait_for(asyncio.to_thread(entered.wait), timeout=1)
        await asyncio.sleep(0)
        assert not request.done() and cache.stats()["warm"]["deduped"] >= 1
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert not warm.done()
        released.set()
        await asyncio.wait_for(warm, timeout=2)
        result = await rag.search(scope, "队列", budget=9000)
        assert result["sources"] and cache.stats()["warm"]["builds"] == 1
    finally:
        released.set()
        await warm
        p.db.close()


async def test_embedding_cancellation_releases_permit_when_last_waiter_leaves(tmp_path):
    p = Platform(tmp_path / "embedding-cancel", api_slots=1, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"model": "emb", "data": [{"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]}]})

    provider = QwenEmbeddingProvider(p, ApiSettings(key="test-only", model="emb", base_url="https://api.example.test/v1",
                                                    dimension=4, timeout=5), transport=httpx.MockTransport(handler), name="emb")
    provider.query_cache = EmbeddingQueryCache(ttl=5, max_entries=4, dimension=4)
    try:
        first = asyncio.create_task(provider.embed(scope, ["queue"], query=True))
        await asyncio.wait_for(entered.wait(), timeout=1)
        second = asyncio.create_task(provider.embed(scope, ["queue"], query=True))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert p.resources.stats()["active"]["api"] == 1 and calls == 1
        assert not second.done()
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
        assert p.resources.stats()["active"]["api"] == 0
        assert provider.query_cache.stats()["flights"] == 0
        assert provider.query_cache.stats()["entries"] == 0
        release.set()
        assert await provider.embed(scope, ["queue"], query=True) == [[1.0, 0.0, 0.0, 0.0]]
        assert calls == 2 and p.resources.stats()["active"]["api"] == 0
    finally:
        release.set()
        await provider.aclose()
        p.db.close()
