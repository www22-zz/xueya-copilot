"""Isolated verification for the four opt-in RAG retrieval optimizations.

Default mode is fully offline: temporary SQLite Platform, a controlled embedding
provider over httpx.MockTransport, deterministic synthetic corpus, no network and
no paid API calls.  It compares flags off vs on and records JSON evidence.

Usage:
    .venv\\Scripts\\python.exe scripts/verify_rag_optimizations.py
    .venv\\Scripts\\python.exe scripts/verify_rag_optimizations.py --out path.json

Optional real mode (never run automatically; requires explicit confirmation and
an explicit HTTP request budget, read-only use of the configured embedding
provider in a temp Platform):
    .venv\\Scripts\\python.exe scripts/verify_rag_optimizations.py --real --confirm-real --max-requests 2
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import math
import shutil
import statistics
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"
OFFLINE_EVIDENCE = EVIDENCE / "perf-optimization-verification.json"
REAL_EVIDENCE = EVIDENCE / "perf-optimization-verification-real.json"

DIMENSION = 16
BASE_URL = "https://api.example.test/v1"
MODEL = "controlled-embedding"
REVISION = "1"
IDENTITY = {
    "provider": BASE_URL,
    "model": MODEL,
    "revision": REVISION,
    "dimension": DIMENSION,
    "normalized": True,
    "documentTask": "retrieval.passage",
    "queryTask": "retrieval.query",
}
KEYWORDS = (("最小生成树", 0), ("冒泡排序", 1), ("队列", 2), ("光合作用", 3), ("量子纠缠", 4))
OFF_FLAGS = {
    "retrieval_snapshot_cache": False,
    "retrieval_parallel": False,
    "embedding_query_cache": False,
    "embedding_connection_reuse": False,
}
ON_FLAGS = {
    "retrieval_snapshot_cache": True,
    "retrieval_parallel": True,
    "embedding_query_cache": True,
    "embedding_connection_reuse": True,
    "embedding_query_cache_ttl": 600.0,
    "embedding_query_cache_max_entries": 128,
}


def utc_now():
    from backend.xueya.common import utc_now as _utc_now
    return _utc_now()


def controlled_vector(text: str, dimension: int = DIMENSION) -> list[float]:
    """Deterministic normalized test vector: keyword basis or an unrelated dense vector."""
    for keyword, index in KEYWORDS:
        if keyword in text:
            vector = [0.0] * dimension
            vector[index % dimension] = 1.0
            return vector
    # A negative dense vector stays well below the exact() 0.25 threshold for
    # every keyword basis vector, so an unrelated question cannot fake a match.
    value = -1.0 / math.sqrt(dimension)
    return [value] * dimension


def percentile(values, ratio):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * ratio))], 2)


def timing_summary(rows):
    values = [row["elapsedMs"] for row in rows]
    return {
        "samples": len(values),
        "minMs": round(min(values), 2) if values else None,
        "medianMs": round(statistics.median(values), 2) if values else None,
        "p95Ms": percentile(values, 0.95),
        "maxMs": round(max(values), 2) if values else None,
    }


def numeric_summary(rows, key):
    values = [row[key] for row in rows]
    return {
        "median": round(statistics.median(values), 2) if values else None,
        "max": max(values) if values else None,
        "total": sum(values),
    }


def snapshot_delta(before, after):
    # Disabled services return {"enabled": False}; enabled CorpusSnapshotCache
    # stats() has counters but no "enabled" key.
    if "hits" not in after:
        return {"enabled": False}
    keys = ("hits", "misses", "rebuilds", "evictions")
    if "hits" not in before:
        result = {"enabled": True, **{key: after.get(key) for key in keys}}
        result["entries"] = after.get("entries")
        return result
    result = {"enabled": True}
    for key in keys:
        result[key] = after.get(key, 0) - before.get(key, 0)
    result["entries"] = after.get("entries")
    return result


def merge_snapshot_deltas(rows):
    if not rows:
        return {}
    first = rows[0]["snapshotDelta"]
    if not first.get("enabled"):
        return first
    keys = ("hits", "misses", "rebuilds", "evictions")
    merged = {"enabled": True, "entries": rows[-1]["snapshotEntries"]}
    for key in keys:
        merged[key] = sum(row["snapshotDelta"].get(key, 0) for row in rows)
    return merged


def _make_controlled_embedding_class():
    from backend.xueya.rag_api import ApiSettings, EmbeddingProvider

    class _ControlledEmbedding(EmbeddingProvider):
        def __init__(self, platform, *, model=MODEL, revision=REVISION, dimension=DIMENSION,
                     delay_ms=0.0, base_url=BASE_URL, name="controlled-embedding"):
            self.delay_ms = float(delay_ms)
            self.http_requests = []
            self.connection_creations = 0
            self.fail_next = False
            settings = ApiSettings(key="controlled-offline-only", model=model, revision=revision,
                                   base_url=base_url, dimension=int(dimension), timeout=10)
            super().__init__(platform, settings, transport=httpx.MockTransport(self._handle), name=name)

        def _new_http_client(self):
            self.connection_creations += 1
            return super()._new_http_client()

        async def _handle(self, request):
            payload = json.loads(request.content.decode("utf-8"))
            raw = payload.get("input")
            if isinstance(raw, list):
                texts = [item.get("text") if isinstance(item, dict) else str(item) for item in raw]
            else:
                texts = []
            self.http_requests.append({
                "task": payload.get("task"),
                "count": len(texts),
                "preview": [text[:60] for text in texts],
                "startedAtMs": round(time.perf_counter() * 1000, 2),
            })
            if self.fail_next:
                self.fail_next = False
                raise httpx.ReadError("controlled embedding failure")
            if self.delay_ms:
                await asyncio.sleep(self.delay_ms / 1000.0)
            rows = [{"index": index, "embedding": controlled_vector(text, self.settings.dimension)}
                    for index, text in enumerate(texts)]
            return httpx.Response(200, json={
                "model": self.settings.model,
                "data": rows,
                "usage": {"total_tokens": sum(len(text) for text in texts)},
            })

    return _ControlledEmbedding


ControlledEmbedding = _make_controlled_embedding_class()


def build_service(platform, embedding, flags):
    from backend.xueya.embedding_cache import EmbeddingQueryCache
    from backend.xueya.rag_service import RagService

    embedding.reuse_http = bool(flags.get("embedding_connection_reuse", False))
    if flags.get("embedding_query_cache"):
        embedding.query_cache = EmbeddingQueryCache(
            ttl=float(flags.get("embedding_query_cache_ttl", 600.0)),
            max_entries=int(flags.get("embedding_query_cache_max_entries", 128)),
            dimension=embedding.settings.dimension)
    else:
        embedding.query_cache = None
    rag = RagService(platform, embedding=embedding)
    rag.configure_optimization(
        snapshot_cache=bool(flags.get("retrieval_snapshot_cache", False)),
        parallel_retrieval=bool(flags.get("retrieval_parallel", False)))
    return rag


def entity_row(scope, kind, entity_id, value, at):
    from backend.xueya.common import dumps
    return (scope.user_id, scope.course_id, kind, entity_id, 1, dumps(value), at, at, 0)


def document_rows(scope, document_id, name, texts, *, identity=IDENTITY, dimension=DIMENSION,
                  with_vectors=True, at=None):
    from backend.xueya.rag_parse import assemble, structured_chunks
    from backend.xueya.common import digest

    at = at or utc_now()
    file_hash = hashlib.sha256(f"{scope.user_id}:{scope.course_id}:{document_id}:file".encode()).hexdigest()
    raw = "\n\n".join(texts)
    parsed = assemble([{"number": 1, "method": "text", "needsOcr": False, "text": raw}], "md", file_hash)
    base_document = {"id": document_id, "name": name, "kind": "md", "contentRevision": 1}
    chunks = structured_chunks(parsed, base_document)
    artifact_id = f"art-{document_id}"
    artifact = {**parsed, "documentId": document_id, "contentRevision": 1, "createdAt": at}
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
    rows = [entity_row(scope, "artifact", artifact_id, artifact, at),
            entity_row(scope, "document", document_id, document, at)]
    for source in chunks:
        rows.append(entity_row(scope, "source", source["id"], source, at))
        if with_vectors and identity:
            vector_id = "vec-" + digest({"identity": identity, "text": source["quote"]})[:56]
            vector_value = {
                "identity": identity,
                "textHash": digest(source["quote"]),
                "values": controlled_vector(source["quote"], dimension),
            }
            rows.append(entity_row(scope, "vector", vector_id, vector_value, at))
    return rows


def seed_platform(base_dir, documents, *, identity=IDENTITY, dimension=DIMENSION, with_vectors=True):
    from backend.xueya.platform import Platform

    platform = Platform(base_dir, api_slots=4, recover=False)
    rows, ensured, at = [], set(), utc_now()
    for spec in documents:
        scope = spec["scope"]
        key = (scope.user_id, scope.course_id)
        if key not in ensured:
            platform.repo.ensure_course(scope.user_id, {
                "id": scope.course_id,
                "name": spec.get("courseName") or scope.course_id,
            })
            ensured.add(key)
        rows.extend(document_rows(
            scope, spec["docId"], spec["name"], spec["texts"],
            identity=identity, dimension=dimension,
            with_vectors=spec.get("with_vectors", with_vectors), at=at))
    with platform.db.transaction():
        for row in rows:
            platform.db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?,?,?)", row)
    return platform


def instrument_db(platform):
    counter = {"calls": 0}
    for name in ("one", "all", "execute"):
        original = getattr(platform.db, name)

        def wrapped(*args, _original=original, **kwargs):
            counter["calls"] += 1
            return _original(*args, **kwargs)

        setattr(platform.db, name, wrapped)
    return counter


async def measure_search(rag, embedding, scope, query, counter, *, budget=9000, limit=4):
    before = rag.snapshot_stats()
    http_before = len(embedding.http_requests)
    counter["calls"] = 0
    started = time.perf_counter()
    result = await rag.search(scope, query, budget=budget, limit=limit)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    after = rag.snapshot_stats()
    return {
        "elapsedMs": elapsed_ms,
        "dbCalls": counter["calls"],
        "httpRequests": len(embedding.http_requests) - http_before,
        "snapshotDelta": snapshot_delta(before, after),
        "snapshotEntries": after.get("entries"),
        "sourceCount": len(result.get("sources") or []),
        "sourceIds": [source["id"] for source in result.get("sources") or []],
        "warnings": result.get("warnings") or [],
        "status": result.get("status"),
    }


def summarize_search_rows(rows, *, keep_ids=False):
    summary = {
        "samples": len(rows),
        "timing": timing_summary(rows),
        "httpRequests": numeric_summary(rows, "httpRequests"),
        "dbCalls": numeric_summary(rows, "dbCalls"),
        "snapshotDeltaTotal": merge_snapshot_deltas(rows),
        "sourceCount": rows[-1]["sourceCount"] if rows else None,
        "status": rows[-1]["status"] if rows else None,
        "warnings": rows[-1]["warnings"] if rows else [],
    }
    if keep_ids:
        summary["sourceIds"] = rows[-1]["sourceIds"] if rows else []
    return summary


def base_corpus(scope):
    """Moderate synthetic corpus: enough lexical work for overlap measurements."""
    imports = ["最小生成树 是 图 的 概念，", "冒泡排序 相邻 交换，", "队列 先进先出，"]
    words = "数据结构算法课程复习要点复杂度分析示例说明图树队列排序查找"
    documents = []
    for document_index in range(4):
        texts = []
        for chunk_index in range(40):
            lead = imports[(document_index + chunk_index) % 3]
            body = "".join(words[(document_index * 17 + chunk_index * 31 + offset) % len(words)]
                           for offset in range(180))
            texts.append(lead + body + f" 片段{document_index}-{chunk_index}")
        documents.append({
            "scope": scope,
            "docId": f"perf-doc-{document_index}",
            "name": f"perf-{document_index}.md",
            "texts": texts,
        })
    return documents


async def combined_benchmark(base_dir, scope):
    result = {}
    equivalence = {}
    for label, flags in (("off", OFF_FLAGS), ("on", ON_FLAGS)):
        platform = seed_platform(base_dir / f"combined-{label}", base_corpus(scope))
        embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=150.0)
        try:
            rag = build_service(platform, embedding, flags)
            counter = instrument_db(platform)
            cold = await measure_search(rag, embedding, scope, "最小生成树", counter)
            warm_same = [await measure_search(rag, embedding, scope, "最小生成树", counter)
                         for _ in range(5)]
            warm_distinct = [await measure_search(
                rag, embedding, scope, f"最小生成树 说明 {index}", counter) for index in range(5)]
            query_requests = [request for request in embedding.http_requests
                              if request["task"] == "retrieval.query"]
            result[label] = {
                "flags": dict(flags),
                "cold": summarize_search_rows([cold], keep_ids=True),
                "warmSameQuery": summarize_search_rows(warm_same, keep_ids=True),
                "warmDistinctQuery": summarize_search_rows(warm_distinct),
                "totals": {
                    "httpRequests": len(embedding.http_requests),
                    "queryHttpRequests": len(query_requests),
                    "connectionCreations": embedding.connection_creations,
                    "invocations": platform.db.one("SELECT COUNT(*) n FROM invocations")["n"],
                    "snapshot": rag.snapshot_stats(),
                    "queryCache": embedding.query_cache.stats() if embedding.query_cache else None,
                    "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
                },
            }
            equivalence[label] = {
                "coldSourceIds": cold["sourceIds"],
                "warmSameSourceIds": warm_same[-1]["sourceIds"],
                "coldStatus": cold["status"],
                "warmSameStatus": warm_same[-1]["status"],
            }
        finally:
            await embedding.aclose()
            await platform.close()
    result["equivalence"] = {
        "offEqualsOnCold": equivalence["off"]["coldSourceIds"] == equivalence["on"]["coldSourceIds"],
        "offEqualsOnWarm": equivalence["off"]["warmSameSourceIds"] == equivalence["on"]["warmSameSourceIds"],
        "coldStatus": equivalence["on"]["coldStatus"],
    }
    result["observed"] = {
        "warmSameQueryMedianReductionMs": round(
            result["off"]["warmSameQuery"]["timing"]["medianMs"] -
            result["on"]["warmSameQuery"]["timing"]["medianMs"], 2),
        "warmDistinctQueryMedianReductionMs": round(
            result["off"]["warmDistinctQuery"]["timing"]["medianMs"] -
            result["on"]["warmDistinctQuery"]["timing"]["medianMs"], 2),
        "httpRequestsSaved": result["off"]["totals"]["httpRequests"] - result["on"]["totals"]["httpRequests"],
        "connectionCreationsSaved": result["off"]["totals"]["connectionCreations"] -
        result["on"]["totals"]["connectionCreations"],
        "snapshotHitsOn": result["on"]["totals"]["snapshot"].get("hits"),
        "snapshotMissesOn": result["on"]["totals"]["snapshot"].get("misses"),
        "queryCacheHitsOn": (result["on"]["totals"]["queryCache"] or {}).get("hits"),
    }
    return result


async def snapshot_probe(base_dir, scope):
    result = {}
    for label, flags in (
        ("off", {**OFF_FLAGS}),
        ("on", {"retrieval_snapshot_cache": True, "retrieval_parallel": False,
                "embedding_query_cache": False, "embedding_connection_reuse": False}),
    ):
        platform = seed_platform(base_dir / f"snapshot-{label}", base_corpus(scope))
        embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0)
        try:
            rag = build_service(platform, embedding, flags)
            counter = instrument_db(platform)
            cold = await measure_search(rag, embedding, scope, "最小生成树", counter)
            warm = [await measure_search(rag, embedding, scope, "最小生成树", counter)
                    for _ in range(3)]
            result[label] = {
                "cold": summarize_search_rows([cold], keep_ids=True),
                "warm": summarize_search_rows(warm, keep_ids=True),
                "snapshot": rag.snapshot_stats(),
                "httpRequests": len(embedding.http_requests),
            }
        finally:
            await embedding.aclose()
            await platform.close()
    result["observed"] = {
        "warmMedianReductionMs": round(
            result["off"]["warm"]["timing"]["medianMs"] - result["on"]["warm"]["timing"]["medianMs"], 2),
        "warmDbCallsReduction": result["off"]["warm"]["dbCalls"]["median"] -
        result["on"]["warm"]["dbCalls"]["median"],
        "sourceIdsEquivalent": result["off"]["cold"]["sourceIds"] == result["on"]["cold"]["sourceIds"],
        "snapshotHits": result["on"]["snapshot"].get("hits"),
        "snapshotMisses": result["on"]["snapshot"].get("misses"),
    }
    return result


async def query_cache_probe(base_dir, scope):
    from backend.xueya.common import Scope
    from backend.xueya.embedding_cache import EmbeddingQueryCache

    platform = seed_platform(base_dir / "query-cache", [])
    query = "队列遵循什么原则"
    result = {}
    try:
        async def run(group, cache_enabled):
            embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=80.0)
            if cache_enabled:
                embedding.query_cache = EmbeddingQueryCache(ttl=600.0, max_entries=32, dimension=DIMENSION)
            try:
                cold_start = time.perf_counter()
                await embedding.embed(scope, [query], query=True)
                cold_ms = round((time.perf_counter() - cold_start) * 1000, 2)
                warm_times = []
                for _ in range(4):
                    started = time.perf_counter()
                    await embedding.embed(scope, [query], query=True)
                    warm_times.append(round((time.perf_counter() - started) * 1000, 2))
                stats_after_same = {
                    "httpRequests": len(embedding.http_requests),
                    "queryCache": embedding.query_cache.stats() if embedding.query_cache else None,
                }
                # Document embeddings (query=False) and batches bypass query cache.
                await embedding.embed(scope, ["队列文档片段一"], query=False)
                await embedding.embed(scope, ["队列文档片段一"], query=False)
                await embedding.embed(scope, ["队列一", "队列二"], query=True)
                # Same text in another course, another user and with another identity
                # must not hit the first entry.
                other_course = Scope(user_id="local-user", course_id="course-other")
                platform.repo.ensure_course(other_course.user_id, {"id": other_course.course_id, "name": "其他课程"})
                other_user = Scope(user_id="other-user", course_id="course-default")
                platform.repo.ensure_course(other_user.user_id, {"id": other_user.course_id, "name": "其他用户"})
                await embedding.embed(other_course, [query], query=True)
                await embedding.embed(other_user, [query], query=True)
                embedding.settings = replace(embedding.settings, model="controlled-embedding-v2")
                await embedding.embed(scope, [query], query=True)
                result[group] = {
                    "coldMs": cold_ms,
                    "warmTimesMs": warm_times,
                    "warmMedianMs": round(statistics.median(warm_times), 2),
                    "warmMedianReductionMs": round(cold_ms - statistics.median(warm_times), 2),
                    "afterSameQuery": stats_after_same,
                    "totals": {
                        "httpRequests": len(embedding.http_requests),
                        "connectionCreations": embedding.connection_creations,
                        "queryCache": embedding.query_cache.stats() if embedding.query_cache else None,
                        "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
                    },
                    "isolationRequests": {
                        "afterDocumentAndBatch": 2 + 1 + 0,  # two document calls + one batch query call
                        "otherCourse": 1,
                        "otherUser": 1,
                        "otherIdentity": 1,
                    },
                }
            finally:
                await embedding.aclose()

        await run("off", False)
        await run("on", True)
        result["observed"] = {
            "httpRequestsSavedForSameQuery": (
                result["off"]["totals"]["httpRequests"] - result["on"]["totals"]["httpRequests"]),
            "warmMedianReductionMs": round(
                result["off"]["warmMedianMs"] - result["on"]["warmMedianMs"], 2),
            "queryCacheHits": (result["on"]["totals"]["queryCache"] or {}).get("hits"),
            "queryCacheMisses": (result["on"]["totals"]["queryCache"] or {}).get("misses"),
        }
    finally:
        await platform.close()
    return result


async def connection_reuse_probe(base_dir, scope):
    platform = seed_platform(base_dir / "connection-reuse", [])
    result = {}
    try:
        async def run(group, reuse):
            embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0)
            embedding.reuse_http = reuse
            embedding.query_cache = None
            try:
                for index in range(5):
                    await embedding.embed(scope, [f"连接复用探针 {index}"], query=True)
                before_close = {
                    "httpRequests": len(embedding.http_requests),
                    "connectionCreations": embedding.connection_creations,
                }
                await embedding.aclose()
                await embedding.embed(scope, ["连接复用探针 关闭后"], query=True)
                result[group] = {
                    "reuseHttp": reuse,
                    "beforeClose": before_close,
                    "afterClose": {
                        "httpRequests": len(embedding.http_requests),
                        "connectionCreations": embedding.connection_creations,
                    },
                    "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
                }
            finally:
                await embedding.aclose()

        await run("off", False)
        await run("on", True)
        result["observed"] = {
            "clientCreationsSaved": (
                result["off"]["beforeClose"]["connectionCreations"] -
                result["on"]["beforeClose"]["connectionCreations"]),
            "httpRequestsUnchanged": (
                result["off"]["beforeClose"]["httpRequests"] ==
                result["on"]["beforeClose"]["httpRequests"]),
            "reuseAfterCloseCreatesNewClient": (
                result["on"]["afterClose"]["connectionCreations"] ==
                result["on"]["beforeClose"]["connectionCreations"] + 1),
        }
    finally:
        await platform.close()
    return result


async def parallel_probe(base_dir, scope):
    platform = seed_platform(base_dir / "parallel", base_corpus(scope))
    flags = {"retrieval_snapshot_cache": True, "retrieval_parallel": False,
             "embedding_query_cache": False, "embedding_connection_reuse": False}
    embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=150.0)
    result = {}
    try:
        rag = build_service(platform, embedding, flags)
        counter = instrument_db(platform)
        # Warm-up snapshot only; no query embedding is requested for lexical mode.
        warmup = await measure_search(rag, embedding, scope, "最小生成树", counter)
        lexical_rows = []
        for _ in range(3):
            before_http = len(embedding.http_requests)
            started = time.perf_counter()
            evidence = await rag.search(scope, "最小生成树", mode="lexical", budget=9000, limit=4)
            lexical_rows.append({
                "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                "sourceIds": [source["id"] for source in evidence.get("sources") or []],
                "httpRequests": len(embedding.http_requests) - before_http,
            })
        lexical_ms = round(statistics.median(item["elapsedMs"] for item in lexical_rows), 2)

        async def timed_full(runs=3):
            rows = []
            for _ in range(runs):
                before_http = len(embedding.http_requests)
                started = time.perf_counter()
                evidence = await rag.search(scope, "最小生成树", budget=9000, limit=4)
                rows.append({
                    "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                    "sourceIds": [source["id"] for source in evidence.get("sources") or []],
                    "httpRequests": len(embedding.http_requests) - before_http,
                    "warnings": evidence.get("warnings") or [],
                })
            return rows

        rag.configure_optimization(snapshot_cache=True, parallel_retrieval=False)
        serial_rows = await timed_full()
        rag.configure_optimization(snapshot_cache=True, parallel_retrieval=True)
        parallel_rows = await timed_full()
        serial_ms = round(statistics.median(item["elapsedMs"] for item in serial_rows), 2)
        parallel_ms = round(statistics.median(item["elapsedMs"] for item in parallel_rows), 2)
        result = {
            "simulatedEmbeddingDelayMs": embedding.delay_ms,
            "warmupLexicalMs": warmup["elapsedMs"],
            "lexicalOnlyMedianMs": lexical_ms,
            "serialMedianMs": serial_ms,
            "parallelMedianMs": parallel_ms,
            "overlapGainMs": round(serial_ms - parallel_ms, 2),
            "expectedSerialMs": round(lexical_ms + embedding.delay_ms, 2),
            "expectedParallelMs": round(max(lexical_ms, embedding.delay_ms), 2),
            "serialRows": serial_rows,
            "parallelRows": parallel_rows,
            "embeddingRequestsPerQuery": [row["httpRequests"] for row in parallel_rows],
            "resultsEquivalent": (
                serial_rows and parallel_rows and
                all(row["sourceIds"] == parallel_rows[0]["sourceIds"] for row in serial_rows) and
                all(row["sourceIds"] == parallel_rows[0]["sourceIds"] for row in parallel_rows)),
            "warningsEquivalent": (
                [row["warnings"] for row in serial_rows] ==
                [row["warnings"] for row in parallel_rows]),
            "snapshot": rag.snapshot_stats(),
        }
    finally:
        await embedding.aclose()
        await platform.close()
    return result


async def check_isolation_and_course_switch(base_dir):
    from backend.xueya.common import Scope

    spec = [
        {"scope": Scope(user_id="local-user", course_id="course-default"),
         "docId": "iso-a-default", "name": "a-default.md",
         "texts": ["队列遵循先进先出原则，这是默认课程资料。"]},
        {"scope": Scope(user_id="local-user", course_id="course-other"),
         "docId": "iso-a-other", "name": "a-other.md",
         "texts": ["队列在另一门课程中有不同资料。"]},
        {"scope": Scope(user_id="other-user", course_id="course-default"),
         "docId": "iso-b-default", "name": "b-default.md",
         "texts": ["队列是其他用户私有的资料。"]},
    ]
    platform = seed_platform(base_dir / "isolation", spec)
    embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0)
    flags = {"retrieval_snapshot_cache": True, "retrieval_parallel": False,
             "embedding_query_cache": True, "embedding_connection_reuse": True}
    scope_a = Scope(user_id="local-user", course_id="course-default")
    scope_other_course = Scope(user_id="local-user", course_id="course-other")
    scope_b = Scope(user_id="other-user", course_id="course-default")
    try:
        rag = build_service(platform, embedding, flags)
        counter = instrument_db(platform)
        sequence = [
            ("a_default_first", scope_a, "iso-a-default"),
            ("a_default_warm", scope_a, "iso-a-default"),
            ("a_other_course", scope_other_course, "iso-a-other"),
            ("b_default_user", scope_b, "iso-b-default"),
            ("a_default_after_switch", scope_a, "iso-a-default"),
        ]
        steps = []
        for name, scope, expected_doc in sequence:
            result = await rag.search(scope, "队列", budget=9000, limit=4)
            documents = [source.get("documentId") for source in result.get("sources") or []]
            steps.append({
                "name": name,
                "expectedDocument": expected_doc,
                "documents": documents,
                "ok": documents == [expected_doc],
                "elapsedMs": result.get("elapsedMs"),
            })
        qa = platform.db.one("SELECT COUNT(*) n FROM invocations WHERE status='succeeded'")["n"]
        query_requests = [request for request in embedding.http_requests
                          if request["task"] == "retrieval.query"]
        # Same query in three isolated scopes: each scope must miss once and can
        # then hit its own cache entry; no cross-user/cross-course key collision.
        snapshot = rag.snapshot_stats()
        return {
            "steps": steps,
            "allScopedResultsCorrect": all(step["ok"] for step in steps),
            "httpQueryRequests": len(query_requests),
            "expectedHttpQueryRequests": 3,
            "invocationsSucceeded": qa,
            "connectionCreations": embedding.connection_creations,
            "queryCache": embedding.query_cache.stats() if embedding.query_cache else None,
            "snapshot": snapshot,
            "courseSwitchEvictedOrRebuilt": snapshot.get("misses", 0) + snapshot.get("rebuilds", 0) >= 4,
        }
    finally:
        await embedding.aclose()
        await platform.close()


async def check_invalidation(base_dir):
    from backend.xueya.common import Scope, AppError

    scope = Scope(user_id="local-user", course_id="course-default")
    platform = seed_platform(base_dir / "invalidation", [{
        "scope": scope,
        "docId": "invalidate-doc",
        "name": "invalidate.md",
        "texts": ["队列遵循先进先出原则。", "队列是线性表，允许在表尾插入。"],
    }])
    embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0)
    flags = {"retrieval_snapshot_cache": True, "retrieval_parallel": False,
             "embedding_query_cache": True, "embedding_connection_reuse": True}
    try:
        rag = build_service(platform, embedding, flags)
        counter = instrument_db(platform)
        initial = await measure_search(rag, embedding, scope, "队列", counter)
        warm = await measure_search(rag, embedding, scope, "队列", counter)
        initial_sources = initial["sourceIds"]
        stats_before_update = rag.snapshot_stats()
        doc = rag.document(scope, "invalidate-doc")
        block = rag.export(scope, "invalidate-doc")["artifact"]["blocks"][0]
        corrected = rag.correct(scope, "invalidate-doc", doc["version"], block["id"],
                                "队列遵循先进先出原则（修订版）。", "隔离验证：资料更新")
        after_update = await measure_search(rag, embedding, scope, "队列", counter)
        stats_after_update = rag.snapshot_stats()
        quotes = [rag.read(scope, source_id).get("quote", "")
                  for source_id in after_update["sourceIds"]]
        doc_updated = rag.document(scope, "invalidate-doc")
        stored_updated = {key: value for key, value in doc_updated.items() if key != "version"}
        platform.repo.put(scope, "document", "invalidate-doc",
                          {**stored_updated, "status": stored_updated["status"]}, doc_updated["version"])
        stats_after_version_bump = rag.snapshot_stats()
        after_version = await measure_search(rag, embedding, scope, "队列", counter)
        stats_after_version = rag.snapshot_stats()
        doc_versioned = rag.document(scope, "invalidate-doc")
        rag.remove(scope, "invalidate-doc", doc_versioned["version"])
        after_delete = await measure_search(rag, embedding, scope, "队列", counter)
        stats_after_delete = rag.snapshot_stats()
        old_source_removed = True
        deleted_ids = []
        for source_id in initial_sources:
            try:
                rag.read(scope, source_id)
                old_source_removed = False
            except AppError:
                deleted_ids.append(source_id)
        return {
            "initialSourceIds": initial_sources,
            "initialSnapshot": stats_before_update,
            "warmSnapshotHit": warm["snapshotDelta"].get("hits"),
            "correctedRevision": corrected.get("contentRevision"),
            "updateSourceIds": after_update["sourceIds"],
            "oldSourceIdsRemoved": not set(initial_sources) & set(after_update["sourceIds"]),
            "revision2SourcesReturned": len(after_update["sourceIds"]) > 0,
            "updatedQuoteContainsRevisionMarker": any("修订版" in quote for quote in quotes),
            "oldSourcesUnreadableAfterUpdate": old_source_removed and len(deleted_ids) == len(initial_sources),
            "snapshotRebuiltOnUpdate": (
                stats_after_update.get("rebuilds", 0) + stats_after_update.get("misses", 0) >
                stats_before_update.get("rebuilds", 0) + stats_before_update.get("misses", 0)),
            "versionBumpSnapshotDelta": {
                "rebuilds": stats_after_version.get("rebuilds", 0) - stats_after_version_bump.get("rebuilds", 0),
                "misses": stats_after_version.get("misses", 0) - stats_after_version_bump.get("misses", 0),
            },
            "versionBumpRebuilt": (stats_after_version.get("rebuilds", 0) +
                                   stats_after_version.get("misses", 0)) >
                                  (stats_after_update.get("rebuilds", 0) +
                                   stats_after_update.get("misses", 0)),
            "afterVersionSourceCount": after_version["sourceCount"],
            "afterDeleteSourceCount": after_delete["sourceCount"],
            "deletedDocumentSourcesEmpty": after_delete["sourceCount"] == 0,
            "deleteSnapshotRebuilt": (stats_after_delete.get("rebuilds", 0) +
                                      stats_after_delete.get("misses", 0)) >
                                     (stats_after_version.get("rebuilds", 0) +
                                      stats_after_version.get("misses", 0)),
            "httpQueryRequests": len([r for r in embedding.http_requests
                                      if r["task"] == "retrieval.query"]),
            "finalSnapshot": stats_after_delete,
            "queryCache": embedding.query_cache.stats() if embedding.query_cache else None,
            "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
        }
    finally:
        await embedding.aclose()
        await platform.close()


async def check_identity_mismatch(base_dir):
    from backend.xueya.common import Scope

    scope = Scope(user_id="local-user", course_id="course-default")
    platform = seed_platform(base_dir / "identity", [{
        "scope": scope,
        "docId": "identity-doc",
        "name": "identity.md",
        "texts": ["最小生成树是图的概念，用于连接所有顶点。"],
    }], identity=IDENTITY, dimension=DIMENSION)
    mismatch_identity_model = "controlled-embedding-v2"
    mismatch_embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0,
                                             model=mismatch_identity_model)
    matching_embedding = ControlledEmbedding(platform, dimension=DIMENSION, delay_ms=0.0)
    flags = {"retrieval_snapshot_cache": True, "retrieval_parallel": False,
             "embedding_query_cache": True, "embedding_connection_reuse": True}
    try:
        rag = build_service(platform, mismatch_embedding, flags)
        counter = instrument_db(platform)
        mismatch = await measure_search(rag, mismatch_embedding, scope, "最小生成树", counter)
        mismatch_snapshot = rag.snapshot_stats()
        # Swap in a provider with the matching identity on the same snapshot cache.
        rag.embedding = matching_embedding
        matching = await measure_search(rag, matching_embedding, scope, "最小生成树", counter)
        matching_snapshot = rag.snapshot_stats()
        return {
            "mismatchIdentityModel": mismatch_identity_model,
            "mismatch": {
                "sourceCount": mismatch["sourceCount"],
                "warnings": mismatch["warnings"],
                "httpRequests": mismatch["httpRequests"],
                "vectorUnavailableWarning": "VECTOR_INDEX_UNAVAILABLE" in mismatch["warnings"],
                "sourcesStillAvailableLexically": mismatch["sourceCount"] > 0,
                "snapshot": mismatch_snapshot,
            },
            "matching": {
                "sourceCount": matching["sourceCount"],
                "warnings": matching["warnings"],
                "httpRequests": matching["httpRequests"],
                "vectorWarningAbsent": "VECTOR_INDEX_UNAVAILABLE" not in matching["warnings"],
                "snapshot": matching_snapshot,
            },
            "separateIdentityCacheKeys": (
                mismatch_snapshot.get("misses", 0) + mismatch_snapshot.get("rebuilds", 0) >= 1
                and matching_snapshot.get("misses", 0) + matching_snapshot.get("rebuilds", 0) >
                mismatch_snapshot.get("misses", 0) + mismatch_snapshot.get("rebuilds", 0)),
            "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
        }
    finally:
        await mismatch_embedding.aclose()
        await matching_embedding.aclose()
        await platform.close()


async def run_offline(out_path: Path):
    # Defense-in-depth: clear credentials and block all non-loopback sockets/HTTP.
    from scripts.check_isolated import isolate
    isolate()
    logging.getLogger("uvicorn.error").setLevel(logging.CRITICAL)
    from backend.xueya.common import Scope

    temp_root = Path(tempfile.mkdtemp(prefix="xueya-rag-opt-"))
    started = time.perf_counter()
    try:
        scope = Scope(user_id="local-user", course_id="course-default")
        combined = await combined_benchmark(temp_root, scope)
        snapshot = await snapshot_probe(temp_root, scope)
        query_cache = await query_cache_probe(temp_root, scope)
        connection_reuse = await connection_reuse_probe(temp_root, scope)
        parallel = await parallel_probe(temp_root, scope)
        isolation = await check_isolation_and_course_switch(temp_root)
        invalidation = await check_invalidation(temp_root)
        identity = await check_identity_mismatch(temp_root)

        checks = {
            "combined_off_flags_disabled": {
                "ok": combined["off"]["flags"] == OFF_FLAGS and
                      combined["off"]["totals"]["snapshot"].get("enabled") is False and
                      combined["off"]["totals"]["queryCache"] is None,
            },
            "combined_on_flags_active": {
                "ok": combined["on"]["totals"]["snapshot"].get("hits", 0) >= 10 and
                      combined["on"]["totals"]["snapshot"].get("misses", 0) == 1 and
                      (combined["on"]["totals"]["queryCache"] or {}).get("hits", 0) == 5 and
                      combined["on"]["totals"]["httpRequests"] == 6 and
                      combined["on"]["totals"]["connectionCreations"] == 1,
            },
            "combined_results_equivalent": {
                "ok": combined["equivalence"]["offEqualsOnCold"] and
                      combined["equivalence"]["offEqualsOnWarm"],
            },
            "combined_counts_saved": {
                "ok": combined["off"]["totals"]["httpRequests"] == 11 and
                      combined["on"]["totals"]["httpRequests"] == 6 and
                      combined["off"]["totals"]["connectionCreations"] == 11 and
                      combined["on"]["totals"]["connectionCreations"] == 1,
            },
            "snapshot_cache_effective": {
                "ok": snapshot["on"]["snapshot"].get("hits", 0) >= 3 and
                      snapshot["on"]["snapshot"].get("misses", 0) == 1 and
                      snapshot["off"]["snapshot"].get("enabled") is False and
                      snapshot["observed"]["warmDbCallsReduction"] > 0 and
                      snapshot["observed"]["sourceIdsEquivalent"],
            },
            "query_cache_effective_and_isolated": {
                "ok": query_cache["off"]["afterSameQuery"]["httpRequests"] == 5 and
                      query_cache["on"]["afterSameQuery"]["httpRequests"] == 1 and
                      (query_cache["on"]["afterSameQuery"]["queryCache"] or {}).get("hits") == 4 and
                      (query_cache["on"]["totals"]["queryCache"] or {}).get("misses") == 4 and
                      query_cache["on"]["totals"]["httpRequests"] == 1 + 2 + 1 + 1 + 1 + 1,
            },
            "connection_reuse_effective": {
                "ok": connection_reuse["off"]["beforeClose"]["connectionCreations"] == 5 and
                      connection_reuse["on"]["beforeClose"]["connectionCreations"] == 1 and
                      connection_reuse["observed"]["reuseAfterCloseCreatesNewClient"] and
                      connection_reuse["on"]["apiSlotsActiveAfter"] == 0,
            },
            "parallel_overlaps_lexical_and_embedding": {
                "ok": parallel["resultsEquivalent"] and parallel["warningsEquivalent"] and
                      parallel["parallelMedianMs"] < parallel["serialMedianMs"] and
                      all(value == 1 for value in parallel["embeddingRequestsPerQuery"]),
            },
            "permission_course_isolation": {
                "ok": isolation["allScopedResultsCorrect"] and
                      isolation["httpQueryRequests"] == isolation["expectedHttpQueryRequests"] and
                      isolation["courseSwitchEvictedOrRebuilt"],
            },
            "cache_invalidation_update_version_delete": {
                "ok": invalidation["warmSnapshotHit"] == 1 and
                      invalidation["correctedRevision"] == 2 and
                      invalidation["oldSourceIdsRemoved"] and
                      invalidation["updatedQuoteContainsRevisionMarker"] and
                      invalidation["oldSourcesUnreadableAfterUpdate"] and
                      invalidation["snapshotRebuiltOnUpdate"] and
                      invalidation["versionBumpRebuilt"] and
                      invalidation["deletedDocumentSourcesEmpty"] and
                      invalidation["deleteSnapshotRebuilt"] and
                      invalidation["apiSlotsActiveAfter"] == 0,
            },
            "index_identity_mismatch": {
                "ok": identity["mismatch"]["vectorUnavailableWarning"] and
                      identity["mismatch"]["sourcesStillAvailableLexically"] and
                      identity["mismatch"]["httpRequests"] == 0 and
                      identity["matching"]["vectorWarningAbsent"] and
                      identity["matching"]["httpRequests"] == 1 and
                      identity["separateIdentityCacheKeys"] and
                      identity["apiSlotsActiveAfter"] == 0,
            },
        }
        report = {
            "generatedAt": utc_now(),
            "mode": "offline-isolated",
            "note": ("Offline verification only: temp SQLite Platform, httpx.MockTransport "
                     "controlled embedding, synthetic corpus, deterministic fake vectors. "
                     "Simulated embedding delays and synthetic lexical timings are NOT "
                     "production latency. No real API was called."),
            "corpus": {
                "documents": 4,
                "chunksPerDocument": 40,
                "sources": 160,
                "dimension": DIMENSION,
                "keywords": [keyword for keyword, _ in KEYWORDS],
            },
            "flags": {"off": OFF_FLAGS, "on": ON_FLAGS},
            "checks": checks,
            "allChecksPassed": all(item["ok"] for item in checks.values()),
            "benchmarks": {
                "combinedOffVsOn": combined,
                "snapshotCache": snapshot,
                "embeddingQueryCache": query_cache,
                "embeddingConnectionReuse": connection_reuse,
                "parallelRetrieval": parallel,
            },
            "isolation": isolation,
            "invalidation": invalidation,
            "identityMismatch": identity,
            "notes": [
                "retrieval_parallel is only honored by the cached search path; with snapshot cache disabled the original serial uncached path is used.",
                "CorpusSnapshotCache defaults to max_entries=1 and max_snapshot_bytes=128MiB (intentional memory bound); alternating courses will evict and rebuild snapshots.",
                "MockTransport connection creation counts httpx.AsyncClient constructions, not real TCP/TLS handshakes.",
                "Query-cache hits avoid the embedding HTTP request and API permit; query vectors depend only on sent text, identity and scope, so document invalidation does not require clearing query cache.",
            ],
            "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\nRAG optimization verification (offline isolated)")
        print(f"evidence: {out_path}")
        print(f"allChecksPassed: {report['allChecksPassed']}")
        for name, item in checks.items():
            print(f"  [{'PASS' if item['ok'] else 'FAIL'}] {name}")
        print("\nObserved benefits (mock/controlled only; NOT production latency):")
        print(f"  combined warm same-query reduction: {combined['observed']['warmSameQueryMedianReductionMs']} ms")
        print(f"  combined warm distinct-query reduction: {combined['observed']['warmDistinctQueryMedianReductionMs']} ms")
        print(f"  combined HTTP embedding requests: off={combined['off']['totals']['httpRequests']} "
              f"on={combined['on']['totals']['httpRequests']} "
              f"(saved {combined['observed']['httpRequestsSaved']})")
        print(f"  snapshot hits/misses (on): {combined['observed']['snapshotHitsOn']}/"
              f"{combined['observed']['snapshotMissesOn']}; warm DB calls off="
              f"{snapshot['off']['warm']['dbCalls']['median']} on={snapshot['on']['warm']['dbCalls']['median']}")
        print(f"  query cache hits/misses (on): {query_cache['observed']['queryCacheHits']}/"
              f"{query_cache['observed']['queryCacheMisses']}; same-query HTTP saved="
              f"{query_cache['observed']['httpRequestsSavedForSameQuery']}")
        print(f"  connection client creations: off={connection_reuse['off']['beforeClose']['connectionCreations']} "
              f"on={connection_reuse['on']['beforeClose']['connectionCreations']}")
        print(f"  parallel lexical={parallel['lexicalOnlyMedianMs']} ms "
              f"serial={parallel['serialMedianMs']} ms parallel={parallel['parallelMedianMs']} ms "
              f"gain={parallel['overlapGainMs']} ms (simulated embedding delay "
              f"{parallel['simulatedEmbeddingDelayMs']} ms)")
        print("\nJSON evidence written.")
        return 0 if report["allChecksPassed"] else 1
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


async def run_real(out_path: Path, max_requests: int, query_text: str):
    """Explicit, guarded real embedding-provider probe. Never automatic."""
    from backend.xueya.common import Scope
    from backend.xueya.platform import Platform
    from backend.xueya.rag_http import configured_service

    if not (1 <= max_requests <= 5):
        raise SystemExit("--max-requests must be between 1 and 5")
    temp_root = Path(tempfile.mkdtemp(prefix="xueya-rag-real-"))
    platform = Platform(temp_root / "data", api_slots=2, recover=False)
    rag = None
    try:
        rag = configured_service(platform, ROOT, connection_reuse=True, query_cache=True,
                                 query_cache_ttl=600.0, query_cache_max_entries=128)
        embedding = getattr(rag, "embedding", None)
        if embedding is None or not getattr(getattr(embedding, "settings", None), "key", "") \
                or not getattr(getattr(embedding, "settings", None), "model", ""):
            print("Real mode aborted: no embedding provider is configured in .env; 0 requests sent.")
            return 2
        counter = {"sent": 0}
        creations = {"count": 0}
        original_embed_uncached = embedding._embed_uncached
        original_new_client = embedding._new_http_client

        async def limited_embed(scope, texts, *, query=False):
            if counter["sent"] >= max_requests:
                raise RuntimeError("REAL_REQUEST_BUDGET_EXHAUSTED")
            counter["sent"] += 1
            return await original_embed_uncached(scope, texts, query=query)

        def counted_new_client():
            creations["count"] += 1
            return original_new_client()

        embedding._embed_uncached = limited_embed
        embedding._new_http_client = counted_new_client
        scope = Scope(user_id="local-user", course_id="course-default")
        calls = []
        queries = [query_text] + [f"{query_text}（补充 {index}）" for index in range(1, max_requests)]
        for index, text in enumerate(queries):
            started = time.perf_counter()
            try:
                vector = await embedding.embed(scope, [text], query=True)
                calls.append({
                    "kind": "cold" if index == 0 else "distinct",
                    "ok": True,
                    "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                    "dimension": len(vector[0]),
                })
            except Exception as error:
                calls.append({
                    "kind": "cold" if index == 0 else "distinct",
                    "ok": False,
                    "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                    "errorType": type(error).__name__,
                    "error": str(error)[:160],
                })
                break  # Never auto-retry on real provider failure.
            if index == 0:
                started = time.perf_counter()
                try:
                    await embedding.embed(scope, [text], query=True)
                    calls.append({
                        "kind": "warmSameQuery",
                        "ok": True,
                        "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                    })
                except Exception as error:
                    calls.append({
                        "kind": "warmSameQuery",
                        "ok": False,
                        "elapsedMs": round((time.perf_counter() - started) * 1000, 2),
                        "errorType": type(error).__name__,
                        "error": str(error)[:160],
                    })
                    break
        identity = embedding.identity
        report = {
            "generatedAt": utc_now(),
            "mode": "real-embeddings-only",
            "note": ("Explicit --real mode; uses configured embedding provider only, "
                     "no text model, no indexing, no retry; actual HTTP requests are "
                     "hard-capped by --max-requests."),
            "maxRequests": max_requests,
            "actualHttpRequests": counter["sent"],
            "provider": {key: identity.get(key) for key in
                         ("provider", "model", "revision", "dimension", "adapter") if key in identity},
            "queryCache": embedding.query_cache.stats() if getattr(embedding, "query_cache", None) else None,
            "connectionCreations": creations["count"],
            "calls": calls,
            "apiSlotsActiveAfter": platform.resources.stats()["active"]["api"],
            "invocations": platform.db.one("SELECT COUNT(*) n FROM invocations")["n"],
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if all(call["ok"] for call in calls) else 1
    finally:
        for provider in (getattr(rag, "embedding", None), getattr(rag, "rerank", None),
                         getattr(rag, "ocr", None)):
            closer = getattr(provider, "aclose", None)
            if callable(closer):
                try:
                    await closer()
                except Exception:
                    pass
        await platform.close()
        shutil.rmtree(temp_root, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Isolated verification for RAG optimizations")
    parser.add_argument("--out", type=Path, default=None, help="JSON evidence output path")
    parser.add_argument("--real", action="store_true", help="Use configured real embedding provider (guarded)")
    parser.add_argument("--confirm-real", action="store_true", help="Explicit confirmation for --real")
    parser.add_argument("--max-requests", type=int, default=None,
                        help="Hard HTTP request cap for --real (required, 1..5)")
    parser.add_argument("--query", default="什么是快速排序？", help="Synthetic non-sensitive query for --real")
    args = parser.parse_args()
    if args.real:
        if not args.confirm_real or args.max_requests is None:
            parser.error("--real requires --confirm-real and --max-requests N (1..5)")
        if not (1 <= args.max_requests <= 5):
            parser.error("--max-requests must be between 1 and 5")
        out = args.out or REAL_EVIDENCE
        raise SystemExit(asyncio.run(run_real(out, args.max_requests, args.query)))
    out = args.out or OFFLINE_EVIDENCE
    raise SystemExit(asyncio.run(run_offline(out)))


if __name__ == "__main__":
    main()
