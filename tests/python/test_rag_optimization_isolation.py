"""Isolated regression tests for the four opt-in RAG optimizations.

Uses temporary SQLite Platforms, ControlledEmbedding over httpx.MockTransport,
and deterministic synthetic documents. No external network or paid API calls.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import time

import httpx
import pytest

from backend.xueya import rag_service as rag_service_module
from backend.xueya.common import AppError, Scope, digest
from backend.xueya.config import Config
from backend.xueya.embedding_cache import EmbeddingQueryCache
from backend.xueya.platform import Platform
from backend.xueya.rag_api import ApiSettings, EmbeddingProvider
from backend.xueya.rag_parse import assemble, structured_chunks
from backend.xueya.rag_service import RagService


DIMENSION = 8
BASE_URL = "https://api.example.test/v1"
MODEL = "controlled-embedding"
KEYWORDS = (("最小生成树", 0), ("冒泡排序", 1), ("队列", 2), ("光合作用", 3), ("量子纠缠", 4))


def identity_for(model=MODEL, revision="1", dimension=DIMENSION, base_url=BASE_URL):
    return {
        "provider": base_url,
        "model": model,
        "revision": revision,
        "dimension": dimension,
        "normalized": True,
        "documentTask": "retrieval.passage",
        "queryTask": "retrieval.query",
    }


def controlled_vector(text, dimension=DIMENSION):
    for keyword, index in KEYWORDS:
        if keyword in text:
            vector = [0.0] * dimension
            vector[index % dimension] = 1.0
            return vector
    # Negative dense vector: below exact() threshold against all keyword bases.
    value = -1.0 / math.sqrt(dimension)
    return [value] * dimension


class ControlledEmbedding(EmbeddingProvider):
    def __init__(self, platform, *, model=MODEL, revision="1", dimension=DIMENSION,
                 delay=0.0, fail=False, base_url=BASE_URL, name="controlled-embedding"):
        self.request_log = []
        self.connection_creations = 0
        self.delay = float(delay)
        self.fail_remaining = 1 if fail else 0
        self.entered = None
        self.release = None
        settings = ApiSettings(key="controlled-test-only", model=model, revision=revision,
                               base_url=base_url, dimension=int(dimension), timeout=5)
        super().__init__(platform, settings, transport=httpx.MockTransport(self._handle), name=name)

    def _new_http_client(self):
        self.connection_creations += 1
        return super()._new_http_client()

    async def _handle(self, request):
        payload = json.loads(request.content.decode("utf-8"))
        raw = payload.get("input")
        texts = [item.get("text") if isinstance(item, dict) else str(item) for item in raw] if isinstance(raw, list) else []
        self.request_log.append({"task": payload.get("task"), "texts": list(texts)})
        if self.entered is not None:
            self.entered.set()
        if self.release is not None:
            await self.release.wait()
        if self.fail_remaining:
            self.fail_remaining -= 1
            raise httpx.ReadError("controlled embedding failure")
        if self.delay:
            await asyncio.sleep(self.delay)
        rows = [{"index": index, "embedding": controlled_vector(text, self.settings.dimension)}
                for index, text in enumerate(texts)]
        return httpx.Response(200, json={
            "model": self.settings.model,
            "data": rows,
            "usage": {"total_tokens": sum(len(text) for text in texts)},
        })


@asynccontextmanager
async def managed_platform(path, **kwargs):
    platform = Platform(path, api_slots=kwargs.pop("api_slots", 4), recover=False, **kwargs)
    try:
        yield platform
    finally:
        await platform.close()


@asynccontextmanager
async def controlled_provider(platform, **kwargs):
    provider = ControlledEmbedding(platform, **kwargs)
    try:
        yield provider
    finally:
        await provider.aclose()


def ensure_course(platform, scope):
    if not any(course["id"] == scope.course_id for course in platform.repo.courses(scope.user_id)):
        platform.repo.ensure_course(scope.user_id, {"id": scope.course_id, "name": scope.course_id})


def seed_document(platform, scope, document_id, texts, *, identity=None, dimension=DIMENSION,
                  with_vectors=True, name=None):
    ensure_course(platform, scope)
    identity = identity or identity_for(dimension=dimension)
    name = name or f"{document_id}.md"
    raw = "\n\n".join(texts)
    file_hash = hashlib.sha256(f"{scope.user_id}:{scope.course_id}:{document_id}:file".encode()).hexdigest()
    parsed = assemble([{"number": 1, "method": "text", "needsOcr": False, "text": raw}], "md", file_hash)
    base_document = {"id": document_id, "name": name, "kind": "md", "contentRevision": 1}
    chunks = structured_chunks(parsed, base_document)
    artifact_id = f"art-{document_id}"
    platform.repo.put(scope, "artifact", artifact_id, {
        **parsed, "documentId": document_id, "contentRevision": 1})
    document = {
        **base_document,
        "fileHash": file_hash,
        "size": len(raw.encode()),
        "activeArtifact": artifact_id,
        "embeddingIdentity": identity if with_vectors else None,
        "indexStatus": "ready" if with_vectors else "not_indexed",
        "status": "已解析，可检索",
        "meta": f"{len(chunks)}个原文片段",
        "chunks": chunks,
        "originalAvailable": True,
    }
    platform.repo.put(scope, "document", document_id, document)
    for source in chunks:
        platform.repo.put(scope, "source", source["id"], source)
        if with_vectors:
            vector_id = "vec-" + digest({"identity": identity, "text": source["quote"]})[:56]
            platform.repo.put(scope, "vector", vector_id, {
                "identity": identity,
                "textHash": digest(source["quote"]),
                "values": controlled_vector(source["quote"], dimension),
            })
    return document


def make_rag(platform, embedding, *, snapshot=False, parallel=False, query_cache=False,
             reuse_http=False, ttl=600.0, max_entries=128):
    embedding.reuse_http = reuse_http
    if query_cache:
        embedding.query_cache = EmbeddingQueryCache(
            ttl=ttl, max_entries=max_entries, dimension=embedding.settings.dimension)
    else:
        embedding.query_cache = None
    rag = RagService(platform, embedding=embedding)
    rag.configure_optimization(snapshot_cache=snapshot, parallel_retrieval=parallel)
    return rag


def test_default_optimization_flags_are_off():
    config = Config()
    assert config.retrieval_snapshot_cache is False
    assert config.retrieval_parallel is False
    assert config.embedding_query_cache is False
    assert config.embedding_query_cache_ttl == 600.0
    assert config.embedding_query_cache_max_entries == 128
    assert config.embedding_connection_reuse is False
    enabled = Config(retrieval_snapshot_cache=True, retrieval_parallel=True,
                     embedding_query_cache=True, embedding_connection_reuse=True)
    assert enabled.retrieval_snapshot_cache and enabled.retrieval_parallel
    assert enabled.embedding_query_cache and enabled.embedding_connection_reuse


async def test_snapshot_cache_equivalent_hits_and_filters(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope, "doc-a", [
            "最小生成树是图的概念，用于连接所有顶点。",
            "冒泡排序通过相邻交换完成排序。",
            "队列遵循先进先出原则。",
        ])
        async with controlled_provider(platform) as embedding:
            rag = RagService(platform, embedding=embedding)
            baseline = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert baseline["sources"]
            assert rag.snapshot_stats() == {"enabled": False}
            assert len(embedding.request_log) == 1

            rag.configure_optimization(snapshot_cache=True)
            first = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert [(source["id"], round(source["score"], 6)) for source in first["sources"]] == \
                   [(source["id"], round(source["score"], 6)) for source in baseline["sources"]]
            assert first["status"] == baseline["status"] and first["warnings"] == baseline["warnings"]
            stats = rag.snapshot_stats()
            assert stats["misses"] == 1 and stats["hits"] == 0 and stats["entries"] == 1
            assert stats["cached_bytes"] > 0 and stats["cached_vector_bytes"] > 0

            second = await rag.search(scope, "冒泡排序", budget=9000, limit=4)
            assert second["sources"] and second["sources"][0]["quote"].startswith("冒泡排序")
            stats = rag.snapshot_stats()
            assert stats["hits"] == 1 and stats["misses"] == 1

            third = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert [source["id"] for source in third["sources"]] == \
                   [source["id"] for source in first["sources"]]
            assert rag.snapshot_stats()["hits"] == 2

            filtered = await rag.search(scope, "最小生成树", document_ids=[], budget=9000, limit=4)
            assert filtered["sources"] == []
            allowed = await rag.search(scope, "最小生成树", document_ids=["doc-a"], budget=9000, limit=4)
            assert allowed["sources"]
            # Each search still needed one query embedding call (query cache is off).
            assert len(embedding.request_log) == 5
            assert platform.resources.stats()["active"]["api"] == 0


async def test_snapshot_invalidation_on_update_version_bump_and_delete(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope, "doc-inv", [
            "队列遵循先进先出原则。",
            "队列是线性表，允许在表尾插入。",
        ])
        async with controlled_provider(platform) as embedding:
            rag = make_rag(platform, embedding, snapshot=True, query_cache=True)
            initial = await rag.search(scope, "队列", budget=9000, limit=4)
            initial_ids = [source["id"] for source in initial["sources"]]
            assert initial_ids
            warm = await rag.search(scope, "队列", budget=9000, limit=4)
            assert [source["id"] for source in warm["sources"]] == initial_ids
            stats = rag.snapshot_stats()
            assert stats["misses"] == 1 and stats["hits"] == 1
            assert len(embedding.request_log) == 1
            assert embedding.query_cache.stats()["hits"] == 1

            # Version bump without content change: snapshot token must invalidate,
            # while the query cache may still serve the unchanged query vector.
            document = rag.document(scope, "doc-inv")
            stored = {key: value for key, value in document.items() if key != "version"}
            platform.repo.put(scope, "document", "doc-inv",
                              {**stored, "status": stored["status"]}, document["version"])
            after_bump = await rag.search(scope, "队列", budget=9000, limit=4)
            assert [source["id"] for source in after_bump["sources"]] == initial_ids
            bump_stats = rag.snapshot_stats()
            assert bump_stats["rebuilds"] >= 1
            assert len(embedding.request_log) == 1  # query cache hit, no HTTP
            assert embedding.query_cache.stats()["hits"] == 2

            # Content update through the real revision/correction path.
            document = rag.document(scope, "doc-inv")
            block = rag.export(scope, "doc-inv")["artifact"]["blocks"][0]
            corrected = rag.correct(scope, "doc-inv", document["version"], block["id"],
                                    "队列遵循先进先出原则（修订版）。", "测试资料更新")
            assert corrected["contentRevision"] == 2
            after_update = await rag.search(scope, "队列", budget=9000, limit=4)
            updated_ids = [source["id"] for source in after_update["sources"]]
            assert updated_ids and not set(updated_ids) & set(initial_ids)
            assert all(source["documentRevision"] == 2 for source in after_update["sources"])
            assert any("修订版" in source["quote"] for source in after_update["sources"])
            assert rag.snapshot_stats()["rebuilds"] >= 2
            for old_id in initial_ids:
                with pytest.raises(AppError):
                    rag.read(scope, old_id)
            # After correction embeddingIdentity becomes None, so no query embedding
            # is sent and no stale source is returned.
            assert len(embedding.request_log) == 1

            # Delete: retire sources/doc/artifact and rebuild an empty snapshot.
            document = rag.document(scope, "doc-inv")
            rag.remove(scope, "doc-inv", document["version"])
            after_delete = await rag.search(scope, "队列", budget=9000, limit=4)
            assert after_delete["sources"] == []
            assert platform.repo.all(scope, "source") == []
            assert platform.repo.all(scope, "artifact") == []
            assert rag.snapshot_stats()["rebuilds"] >= 3
            assert platform.resources.stats()["active"]["api"] == 0


async def test_snapshot_invalidation_during_inflight_embedding(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope, "doc-race", ["队列遵循先进先出原则。"])
        async with controlled_provider(platform) as embedding:
            rag = make_rag(platform, embedding, snapshot=True)
            warm = await rag.search(scope, "队列", budget=9000, limit=4)
            source_id = warm["sources"][0]["id"]
            assert rag.snapshot_stats()["hits"] == 0 and rag.snapshot_stats()["misses"] == 1

            embedding.entered = asyncio.Event()
            embedding.release = asyncio.Event()
            task = asyncio.create_task(rag.search(scope, "队列", budget=9000, limit=4))
            try:
                await asyncio.wait_for(embedding.entered.wait(), 2)
                document = rag.document(scope, "doc-race")
                rag.remove(scope, "doc-race", document["version"])
                embedding.release.set()
                result = await asyncio.wait_for(task, 5)
            finally:
                if not task.done():
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
            assert result["sources"] == []
            assert source_id not in [source["id"] for source in result["sources"]]
            stats = rag.snapshot_stats()
            assert stats["misses"] + stats["rebuilds"] >= 2
            with pytest.raises(AppError):
                rag.read(scope, source_id)
            assert platform.resources.stats()["active"]["api"] == 0


async def test_index_identity_mismatch_falls_back_and_separates_snapshots(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope, "doc-id", ["最小生成树是图的概念。"],
                      identity=identity_for(model=MODEL), dimension=DIMENSION)
        async with controlled_provider(platform, model="controlled-embedding-v2") as mismatch, \
                controlled_provider(platform, model=MODEL) as matching:
            rag = make_rag(platform, mismatch, snapshot=True, query_cache=True, reuse_http=True)
            result = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert result["sources"] and result["sources"][0]["documentId"] == "doc-id"
            assert "VECTOR_INDEX_UNAVAILABLE" in result["warnings"]
            assert mismatch.request_log == []  # no query embedding for mismatched index
            assert rag.snapshot_stats()["misses"] == 1

            # A matching identity gets its own snapshot entry and vector path.
            rag.embedding = matching
            matched = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert matched["sources"] and matched["sources"][0]["documentId"] == "doc-id"
            assert "VECTOR_INDEX_UNAVAILABLE" not in matched["warnings"]
            assert len(matching.request_log) == 1
            stats = rag.snapshot_stats()
            assert stats["misses"] == 2 and stats["evictions"] >= 1
            assert platform.resources.stats()["active"]["api"] == 0


async def test_snapshot_isolation_across_users_courses_and_switch(tmp_path):
    scope_a = Scope(user_id="local-user", course_id="course-default")
    scope_other_course = Scope(user_id="local-user", course_id="course-other")
    scope_b = Scope(user_id="other-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope_a, "iso-a-default", ["队列遵循先进先出原则。"])
        seed_document(platform, scope_other_course, "iso-a-other", ["队列在另一门课程中的说明。"])
        seed_document(platform, scope_b, "iso-b-default", ["队列是其他用户私有资料。"])
        async with controlled_provider(platform) as embedding:
            rag = make_rag(platform, embedding, snapshot=True)

            first = await rag.search(scope_a, "队列", budget=9000, limit=4)
            assert [source["documentId"] for source in first["sources"]] == ["iso-a-default"]
            warm = await rag.search(scope_a, "队列", budget=9000, limit=4)
            assert [source["documentId"] for source in warm["sources"]] == ["iso-a-default"]
            assert rag.snapshot_stats()["hits"] == 1
            assert rag.snapshot_stats()["misses"] == 1

            other_course = await rag.search(scope_other_course, "队列", budget=9000, limit=4)
            assert [source["documentId"] for source in other_course["sources"]] == ["iso-a-other"]
            other_user = await rag.search(scope_b, "队列", budget=9000, limit=4)
            assert [source["documentId"] for source in other_user["sources"]] == ["iso-b-default"]
            assert "iso-a-default" not in [s["documentId"] for s in other_course["sources"] + other_user["sources"]]

            # Switching back after eviction (default max_entries=1) rebuilds safely.
            back = await rag.search(scope_a, "队列", budget=9000, limit=4)
            assert [source["documentId"] for source in back["sources"]] == ["iso-a-default"]
            assert "iso-a-other" not in [s["documentId"] for s in back["sources"]]
            stats = rag.snapshot_stats()
            assert stats["entries"] == 1
            assert stats["evictions"] >= 2
            assert stats["misses"] + stats["rebuilds"] >= 4
            # Unrelated question must not retrieve cross-scope documents.
            for scope in (scope_a, scope_other_course, scope_b):
                empty = await rag.search(scope, "量子纠缠", budget=9000, limit=4)
                assert empty["sources"] == []
            assert platform.resources.stats()["active"]["api"] == 0


async def test_query_cache_hits_isolation_clear_ttl_and_errors(tmp_path):
    scope_a = Scope(user_id="local-user", course_id="course-default")
    scope_other_course = Scope(user_id="local-user", course_id="course-other")
    scope_b = Scope(user_id="other-user", course_id="course-default")
    query = "队列遵循什么原则"
    async with managed_platform(tmp_path / "data") as platform:
        ensure_course(platform, scope_other_course)
        ensure_course(platform, scope_b)
        async with controlled_provider(platform) as embedding:
            cache = EmbeddingQueryCache(ttl=60.0, max_entries=8, dimension=DIMENSION)
            embedding.query_cache = cache
            cold = await embedding.embed(scope_a, [query], query=True)
            cold[0][0] = 99.0  # mutating returned list must not mutate cache
            warm = await embedding.embed(scope_a, [query], query=True)
            assert len(embedding.request_log) == 1
            assert warm == [controlled_vector(query, DIMENSION)]
            stats = cache.stats()
            assert stats["hits"] == 1 and stats["misses"] == 1 and stats["entries"] == 1

            # Document embeddings (query=False) and batches bypass the query cache.
            await embedding.embed(scope_a, ["队列文档片段"], query=False)
            await embedding.embed(scope_a, ["队列文档片段"], query=False)
            await embedding.embed(scope_a, ["队列一", "队列二"], query=True)
            assert len(embedding.request_log) == 4
            assert cache.stats()["hits"] == 1

            # Same text in another course/user must not hit the first key.
            await embedding.embed(scope_other_course, [query], query=True)
            await embedding.embed(scope_b, [query], query=True)
            assert len(embedding.request_log) == 6
            assert cache.stats()["misses"] == 3 and cache.stats()["hits"] == 1

            # Identity (model) is part of the key; changing settings must miss.
            embedding.settings = replace(embedding.settings, model="controlled-embedding-v2")
            await embedding.embed(scope_a, [query], query=True)
            assert len(embedding.request_log) == 7
            assert cache.stats()["misses"] == 4 and cache.stats()["entries"] == 4

            # Selective scope clear removes only that scope's entries.
            cache.clear(scope_a)
            assert cache.stats()["entries"] == 2
            cache.clear()
            assert cache.stats()["entries"] == 0

        # Error results are never cached; a later call can succeed (no auto retry
        # inside one invocation).
        async with controlled_provider(platform, fail=True) as failing:
            failing.query_cache = EmbeddingQueryCache(ttl=60.0, max_entries=4, dimension=DIMENSION)
            with pytest.raises(httpx.HTTPError):
                await failing.embed(scope_a, ["队列错误"], query=True)
            assert failing.query_cache.stats()["errors"] == 1
            assert failing.query_cache.stats()["entries"] == 0
            assert platform.resources.stats()["active"]["api"] == 0
            await failing.embed(scope_a, ["队列错误"], query=True)
            assert len(failing.request_log) == 2
            assert failing.query_cache.stats()["entries"] == 1
            assert failing.query_cache.stats()["misses"] == 2
            assert failing.query_cache.stats()["hits"] == 0

        # TTL expiry recomputes the query vector.
        async with controlled_provider(platform) as ttl_provider:
            ttl_provider.query_cache = EmbeddingQueryCache(ttl=0.03, max_entries=4, dimension=DIMENSION)
            await ttl_provider.embed(scope_a, ["队列 TTL"], query=True)
            await ttl_provider.embed(scope_a, ["队列 TTL"], query=True)
            assert len(ttl_provider.request_log) == 1
            await asyncio.sleep(0.08)
            await ttl_provider.embed(scope_a, ["队列 TTL"], query=True)
            assert len(ttl_provider.request_log) == 2
            assert ttl_provider.query_cache.stats()["misses"] == 2
            assert ttl_provider.query_cache.stats()["hits"] == 1
            assert platform.resources.stats()["active"]["api"] == 0


async def test_query_cache_singleflight_and_api_permit_bypass(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        async with controlled_provider(platform, delay=0.05) as embedding:
            cache = EmbeddingQueryCache(ttl=60.0, max_entries=4, dimension=DIMENSION)
            embedding.query_cache = cache
            results = await asyncio.gather(*[
                embedding.embed(scope, ["队列并发查询"], query=True) for _ in range(5)
            ])
            assert len(embedding.request_log) == 1
            assert all(result == results[0] for result in results)
            stats = cache.stats()
            assert stats["misses"] == 1 and stats["entries"] == 1 and stats["flights"] == 0
            assert platform.resources.stats()["active"]["api"] == 0

        async with controlled_provider(platform) as embedding:
            embedding.query_cache = EmbeddingQueryCache(ttl=60.0, max_entries=4, dimension=DIMENSION)
            await embedding.embed(scope, ["队列配额"], query=True)
            requests_before = len(embedding.request_log)
            releases = []
            try:
                for _ in range(platform.resources.limits["api"]):
                    release = platform.resources.acquire("api")
                    assert release is not None
                    releases.append(release)
                # Cache hit must not require an API permit.
                hit = await embedding.embed(scope, ["队列配额"], query=True)
                assert hit == [controlled_vector("队列配额", DIMENSION)]
                assert len(embedding.request_log) == requests_before
                with pytest.raises(AppError) as error:
                    await embedding.embed(scope, ["队列新问题"], query=True)
                assert error.value.code == "NOT_SENT"
                assert len(embedding.request_log) == requests_before
            finally:
                for release in releases:
                    release()
            assert platform.resources.stats()["active"]["api"] == 0


async def test_connection_reuse_lifecycle_failure_and_close(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    async with managed_platform(tmp_path / "data") as platform:
        async with controlled_provider(platform) as no_reuse:
            no_reuse.reuse_http = False
            no_reuse.query_cache = None
            for index in range(3):
                await no_reuse.embed(scope, [f"连接关闭态 {index}"], query=True)
            assert len(no_reuse.request_log) == 3
            assert no_reuse.connection_creations == 3
            assert platform.resources.stats()["active"]["api"] == 0

        async with controlled_provider(platform) as reuse:
            reuse.reuse_http = True
            reuse.query_cache = None
            for index in range(3):
                await reuse.embed(scope, [f"连接复用态 {index}"], query=True)
            assert len(reuse.request_log) == 3
            assert reuse.connection_creations == 1
            assert reuse._http_client is not None and not reuse._http_client.is_closed

            reuse.fail_remaining = 1
            with pytest.raises(httpx.HTTPError):
                await reuse.embed(scope, ["连接复用失败"], query=True)
            assert platform.resources.stats()["active"]["api"] == 0
            await reuse.embed(scope, ["连接复用恢复"], query=True)
            assert len(reuse.request_log) == 5
            assert reuse.connection_creations == 1  # same client reused after error
            assert platform.resources.stats()["active"]["api"] == 0

            await reuse.aclose()
            assert reuse._http_client is None
            await reuse.embed(scope, ["连接关闭后重建"], query=True)
            assert reuse.connection_creations == 2
            assert len(reuse.request_log) == 6
            assert platform.resources.stats()["active"]["api"] == 0


async def test_parallel_retrieval_overlaps_and_degrades_cleanly(tmp_path, monkeypatch):
    scope = Scope(user_id="local-user", course_id="course-default")
    original_lexical = rag_service_module.lexical
    lexical_calls = {"count": 0}

    def slow_lexical(query, sources, **kwargs):
        lexical_calls["count"] += 1
        time.sleep(0.12)
        return original_lexical(query, sources, **kwargs)

    monkeypatch.setattr(rag_service_module, "lexical", slow_lexical)

    async with managed_platform(tmp_path / "data") as platform:
        seed_document(platform, scope, "doc-par", [
            "最小生成树是图的概念。",
            "冒泡排序通过相邻交换排序。",
        ])
        async with controlled_provider(platform, delay=0.12) as embedding:
            rag = make_rag(platform, embedding, snapshot=True, parallel=False)
            await rag.search(scope, "最小生成树", mode="lexical", budget=9000, limit=4)
            assert rag.snapshot_stats()["misses"] == 1
            assert len(embedding.request_log) == 0

            async def timed_search():
                before_requests = len(embedding.request_log)
                before_lexical = lexical_calls["count"]
                started = time.perf_counter()
                result = await rag.search(scope, "最小生成树", budget=9000, limit=4)
                elapsed = time.perf_counter() - started
                assert len(embedding.request_log) - before_requests == 1
                assert lexical_calls["count"] - before_lexical == 1
                return elapsed, [source["id"] for source in result["sources"]], result["warnings"]

            serial_times, serial_ids = [], None
            for _ in range(2):
                elapsed, ids, warnings = await timed_search()
                serial_times.append(elapsed)
                serial_ids = ids if serial_ids is None else serial_ids
                assert ids == serial_ids
            rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
            parallel_times, parallel_ids = [], None
            for _ in range(2):
                elapsed, ids, warnings = await timed_search()
                parallel_times.append(elapsed)
                parallel_ids = ids if parallel_ids is None else parallel_ids
                assert ids == parallel_ids
            serial = sum(serial_times) / len(serial_times)
            parallel = sum(parallel_times) / len(parallel_times)
            assert serial_ids == parallel_ids and serial_ids
            # Serial costs lexical (0.12s) + embedding (0.12s); parallel overlaps
            # them and should be clearly faster than the serial sum.
            assert parallel < serial - 0.05, (serial, parallel)

            # Embedding failure still waits for lexical and degrades with warning.
            embedding.fail_remaining = 1
            result = await rag.search(scope, "最小生成树", budget=9000, limit=4)
            assert "VECTOR_API_UNAVAILABLE" in result["warnings"]
            assert result["sources"]
            assert platform.resources.stats()["active"]["api"] == 0


@pytest.mark.parametrize("enabled", [False, True])
def test_install_rag_lifespan_wires_optimization_flags(tmp_path, monkeypatch, enabled):
    from fastapi.testclient import TestClient
    from backend.xueya.app import create_app
    from backend.xueya.rag_http import install_rag

    root = tmp_path / "root"
    root.mkdir()
    (root / ".env").write_text(
        "RAG_EMBEDDING_API_KEY=controlled-test-only\n"
        "RAG_EMBEDDING_PROVIDER=jina\n"
        "RAG_EMBEDDING_MODEL=controlled-embedding\n"
        "RAG_EMBEDDING_BASE_URL=https://api.example.test/v1\n"
        "RAG_EMBEDDING_DIMENSION=8\n", encoding="utf-8")
    for key in list(os.environ):
        if key.startswith(("RAG_", "XUEYA_SHARED_EMBEDDING")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XUEYA_SHARED_EMBEDDING", "0")
    config = Config(root=root, data_dir=tmp_path / "data", api_slots=2)
    if enabled:
        config = replace(config, retrieval_snapshot_cache=True, retrieval_parallel=True,
                         embedding_query_cache=True, embedding_query_cache_ttl=12.0,
                         embedding_query_cache_max_entries=7, embedding_connection_reuse=True)
    app = install_rag(create_app(config, start_jobs=False))
    with TestClient(app, base_url="http://127.0.0.1"):
        rag = app.state.rag
        assert rag.embedding is not None
        assert rag.embedding.reuse_http is enabled
        assert rag._parallel_retrieval is enabled
        assert (rag._snapshot_cache is not None) is enabled
        assert (rag.embedding.query_cache is not None) is enabled
        if enabled:
            assert rag.embedding.query_cache.ttl == 12.0
            assert rag.embedding.query_cache.max_entries == 7
            assert rag.embedding.query_cache.dimension == 8
            assert rag.snapshot_stats()["max_entries"] == 1
            assert rag.snapshot_stats()["max_snapshot_bytes"] == 128 * 1024 * 1024
        else:
            assert rag.snapshot_stats() == {"enabled": False}
        assert app.state.platform.db.one("SELECT COUNT(*) n FROM invocations")["n"] == 0
