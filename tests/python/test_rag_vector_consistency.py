"""Isolated, no-network tests for RAG embedding identity/vector consistency.

Uses a temporary Platform and a deterministic local ControlledEmbedding.  No
external embedding API, DNS, socket or production data directory is touched.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from backend.xueya.common import AppError, Scope, digest
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService
from scripts import rebuild_rag_vectors as R

CURRENT = {
    "provider": "https://controlled.invalid/v1",
    "model": "Qwen3-VL-Embedding-8B",
    "revision": "1",
    "adapter": "moark-qwen-text-v2",
    "dimension": 4,
    "normalized": True,
    "documentTask": "text",
    "queryTask": "text",
}
LEGACY = {
    "provider": "https://controlled.invalid/v1",
    "model": "Qwen3-VL-Embedding-2B",
    "revision": "1",
    "adapter": "moark-qwen-text-v2",
    "dimension": 2,
    "normalized": True,
    "documentTask": "text",
    "queryTask": "text",
}


class ControlledEmbedding:
    def __init__(self, identity, vector_for=None, *, error=None):
        self.identity = identity
        self.vector_for = vector_for or (lambda text: [1.0] + [0.0] * (identity["dimension"] - 1))
        self.error = error
        self.calls = []

    async def embed(self, scope, texts, *, query=False):
        self.calls.append({"scope": (scope.user_id, scope.course_id), "texts": list(texts), "query": bool(query)})
        if self.error is not None:
            raise self.error
        return [self.vector_for(text) for text in texts]


@asynccontextmanager
async def temp_platform(tmp_path):
    platform = Platform(tmp_path / "data", api_slots=2, recover=False)
    try:
        yield platform
    finally:
        await platform.close()


async def drive_job(platform, job, owner):
    platform.jobs.stopped = False
    for _ in range(1000):
        await platform.jobs.tick()
        state = platform.jobs.get(job["id"], owner)
        if state["status"] in ("succeeded", "failed", "cancelled", "unknown"):
            task = platform.jobs.active.get(job["id"])
            if task:
                await task
            return state
        await asyncio.sleep(0.005)
    raise AssertionError("test job did not finish")


def doc_text(count=4, prefix="片段"):
    return "\n\n".join(
        f"{prefix}{index}：队列遵循先进先出，栈遵循后进先出，循环队列需要区分队空与队满。"
        for index in range(1, count + 1)) + "\n"


async def seed_document(platform, rag, scope, name, text, key, *, identity,
                        vector_for=None, skip_indices=(), set_ready=True):
    job = rag.upload(scope, text.encode("utf-8"), name, key)
    state = await drive_job(platform, job, scope.user_id)
    assert state["status"] == "succeeded", state
    doc = rag.document(scope, state["result"]["documentId"])
    sources = rag.sources(scope, document_ids=[doc["id"]])
    assert sources
    vector_for = vector_for or (lambda value: [1.0] + [0.0] * (identity["dimension"] - 1))
    for index, source in enumerate(sources):
        if index in skip_indices:
            continue
        vector_key = rag._cache_id(identity, source["quote"])
        old = platform.repo.read(scope, "vector", vector_key, include_deleted=True)
        platform.repo.put(scope, "vector", vector_key,
                          {"identity": identity, "textHash": digest(source["quote"]),
                           "values": vector_for(source["quote"])},
                          old["version"] if old else 0)
    platform.repo.put(scope, "document", doc["id"],
                      {**doc, "embeddingIdentity": identity,
                       "indexStatus": "ready" if set_ready else "not_indexed"},
                      doc["version"])
    return rag.document(scope, doc["id"]), rag.sources(scope, document_ids=[doc["id"]])


def only_doc(report, scope=None):
    scopes = report["scopes"]
    if scope is not None:
        scopes = [item for item in scopes if item["userId"] == scope.user_id and item["courseId"] == scope.course_id]
    assert len(scopes) == 1
    assert len(scopes[0]["documents"]) == 1
    return scopes[0]["documents"][0]


async def test_detects_legacy_identity_mismatch_and_reports_coverage(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "栈与队列知识库.md", doc_text(4),
                                           "legacy-detection", identity=LEGACY)
        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding

        report = R.analyze(platform, rag)
        assert report["currentIdentity"] == CURRENT
        item = only_doc(report, scope)
        assert item["documentId"] == doc["id"]
        assert item["declaredIdentity"] == LEGACY
        assert item["declaredModel"] == "Qwen3-VL-Embedding-2B"
        assert item["declaredDimension"] == 2
        assert item["identityCompatible"] is False
        assert item["identityChecks"] == {"provider": True, "model": False, "revision": True,
                                          "dimension": False, "adapter": True}
        assert item["requiredVectors"] == len(sources) > 1
        assert item["validVectors"] == 0
        assert item["missingVectors"] == len(sources)
        assert item["invalidVectors"] == 0
        assert item["coverage"] == 0.0
        assert item["action"] == "rebuild" and item["status"] == "needs_rebuild"
        assert "IDENTITY_MISMATCH" in item["reasons"] and "MISSING_VECTORS" in item["reasons"]
        assert report["summary"]["documentsNeedingRebuild"] == 1
        assert report["summary"]["staleVectorRows"] == len(sources)
        assert report["summary"]["coverage"] == 0.0
        assert report["mismatchedDocuments"][0]["documentId"] == doc["id"]
        assert embedding.calls == []

        dry = await R.rebuild(platform, rag, apply=False)
        assert dry["mode"] == "dry-run" and dry["applied"] is False
        assert dry["summary"]["documentsNeedingRebuild"] == 1
        assert embedding.calls == []
        assert rag.document(scope, doc["id"])["embeddingIdentity"] == LEGACY


async def test_rebuild_only_legacy_document_in_batches_and_reuses_valid_vectors(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        legacy_doc, legacy_sources = await seed_document(
            platform, rag, scope, "栈与队列知识库.md", doc_text(5), "legacy-only", identity=LEGACY)
        modern_doc, modern_sources = await seed_document(
            platform, rag, scope, "现代资料.md", doc_text(3, "现代"), "modern-only", identity=CURRENT)
        modern_before = rag.document(scope, modern_doc["id"])
        modern_rows = {source["id"]: platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"]))
                       for source in modern_sources}
        old_rows = {source["id"]: platform.repo.read(scope, "vector", rag._cache_id(LEGACY, source["quote"]))
                    for source in legacy_sources}

        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding
        result = await R.rebuild(platform, rag, apply=True, batch_size=2)
        assert result["ok"] is True and result["failures"] == []
        assert len(result["actions"]) == 1
        action = result["actions"][0]
        assert action["documentId"] == legacy_doc["id"]
        assert action["status"] == "rebuilt"
        assert action["computed"] == len(legacy_sources)
        assert action["reused"] == 0
        assert action["batches"] == (len(legacy_sources) + 1) // 2
        assert len(embedding.calls) == action["batches"]
        assert all(1 <= len(call["texts"]) <= 2 for call in embedding.calls)
        assert all(call["query"] is False for call in embedding.calls)

        # The compatible modern document and all its vector rows stay untouched.
        assert rag.document(scope, modern_doc["id"])["version"] == modern_before["version"]
        for source in modern_sources:
            row = platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"]))
            assert row["version"] == modern_rows[source["id"]]["version"]
            assert row["value"] == modern_rows[source["id"]]["value"]

        # The legacy document is promoted and every vector is valid for 8B identity.
        current = rag.document(scope, legacy_doc["id"])
        assert current["embeddingIdentity"] == CURRENT
        assert current["indexStatus"] == "ready"
        for source in legacy_sources:
            key = rag._cache_id(CURRENT, source["quote"])
            row = platform.repo.read(scope, "vector", key)
            assert row["value"]["identity"] == CURRENT
            assert row["value"]["textHash"] == digest(source["quote"])
            assert R._check_vector_value(row["value"], CURRENT, source["quote"]) == "valid"
            old_key = rag._cache_id(LEGACY, source["quote"])
            old_row = platform.repo.read(scope, "vector", old_key, include_deleted=True)
            assert old_row is None or old_row["deleted"] is True
            if old_row is not None:
                assert {k: old_row["value"][k] for k in ("identity", "textHash", "values")} == old_rows[source["id"]]["value"]
        after = result["after"]
        assert after["summary"]["documentsNeedingRebuild"] == 0
        assert after["summary"]["missingVectors"] == 0
        assert after["summary"]["invalidVectors"] == 0
        assert after["summary"]["coverage"] == 1.0
        assert after["summary"]["staleVectorRows"] == 0
        assert all(doc["action"] == "none" for scope_report in after["scopes"]
                   for doc in scope_report["documents"])


async def test_reuses_valid_current_vectors_and_fills_only_missing(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "现代资料.md", doc_text(4),
                                           "missing-one", identity=CURRENT, skip_indices={1})
        existing = {source["id"]: platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"]))
                    for index, source in enumerate(sources) if index != 1}
        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding

        report = R.analyze(platform, rag)
        item = only_doc(report, scope)
        assert item["identityCompatible"] is True and item["indexStatus"] == "ready"
        assert item["requiredVectors"] == len(sources)
        assert item["validVectors"] == len(sources) - 1
        assert item["missingVectors"] == 1 and item["invalidVectors"] == 0
        assert item["action"] == "rebuild" and item["estimatedEmbeddings"] == 1
        assert item["coverage"] == round((len(sources) - 1) / len(sources), 6)
        assert report["summary"]["staleVectorRows"] == 0

        result = await R.rebuild(platform, rag, apply=True)
        assert result["ok"] is True
        action = result["actions"][0]
        assert action["documentId"] == doc["id"]
        assert action["computed"] == 1 and action["reused"] == len(sources) - 1
        assert action["batches"] == 1
        assert len(embedding.calls) == 1
        assert embedding.calls[0]["texts"] == [sources[1]["quote"]]
        for source in sources:
            key = rag._cache_id(CURRENT, source["quote"])
            row = platform.repo.read(scope, "vector", key)
            assert R._check_vector_value(row["value"], CURRENT, source["quote"]) == "valid"
            if source["id"] in existing:
                assert row["version"] == existing[source["id"]]["version"]
                assert row["value"] == existing[source["id"]]["value"]
        after_item = only_doc(result["after"], scope)
        assert after_item["action"] == "none" and after_item["coverage"] == 1.0


async def test_promotes_document_with_existing_current_vectors_without_embedding(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "已算好新向量.md", doc_text(3),
                                           "already-current", identity=LEGACY)
        for source in sources:
            key = rag._cache_id(CURRENT, source["quote"])
            platform.repo.put(scope, "vector", key,
                              {"identity": CURRENT, "textHash": digest(source["quote"]),
                               "values": [1.0, 0.0, 0.0, 0.0]}, 0)
        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding
        report = R.analyze(platform, rag)
        item = only_doc(report, scope)
        assert item["identityCompatible"] is False
        assert item["validVectors"] == len(sources)
        assert item["missingVectors"] == 0 and item["invalidVectors"] == 0
        assert item["action"] == "promote"
        result = await R.rebuild(platform, rag, apply=True)
        assert result["ok"] is True
        action = result["actions"][0]
        assert action["status"] == "promoted"
        assert action["computed"] == 0 and action["reused"] == len(sources)
        assert embedding.calls == []
        current = rag.document(scope, doc["id"])
        assert current["embeddingIdentity"] == CURRENT and current["indexStatus"] == "ready"
        assert only_doc(result["after"], scope)["action"] == "none"


async def test_invalid_existing_vector_is_not_reused_and_is_rebuilt(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "损坏向量.md", doc_text(3),
                                           "invalid-existing", identity=CURRENT)
        broken = sources[0]
        broken_key = rag._cache_id(CURRENT, broken["quote"])
        old = platform.repo.read(scope, "vector", broken_key)
        platform.repo.put(scope, "vector", broken_key,
                          {"identity": CURRENT, "textHash": digest(broken["quote"]),
                           "values": [1.0, 0.0]},  # wrong dimension for CURRENT
                          old["version"])
        valid_key = rag._cache_id(CURRENT, sources[1]["quote"])
        valid_before = platform.repo.read(scope, "vector", valid_key)
        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding

        report = R.analyze(platform, rag)
        item = only_doc(report, scope)
        assert item["validVectors"] == len(sources) - 1
        assert item["invalidVectors"] == 1 and item["missingVectors"] == 0
        assert item["action"] == "rebuild" and "INVALID_VECTORS" in item["reasons"]
        assert report["summary"]["invalidValueRows"] == 1
        result = await R.rebuild(platform, rag, apply=True)
        assert result["ok"] is True
        action = result["actions"][0]
        assert action["computed"] == 1 and action["reused"] == len(sources) - 1
        assert embedding.calls[0]["texts"] == [broken["quote"]]
        assert platform.repo.read(scope, "vector", broken_key)["value"]["values"] == [1.0, 0.0, 0.0, 0.0]
        assert platform.repo.read(scope, "vector", valid_key)["version"] == valid_before["version"]
        assert platform.repo.read(scope, "vector", valid_key)["value"] == valid_before["value"]
        assert only_doc(result["after"], scope)["coverage"] == 1.0


@pytest.mark.parametrize("bad_vector", [
    [1.0, 0.0],
    [0.0, 0.0, 0.0, 0.0],
    [float("nan"), 1.0, 0.0, 0.0],
], ids=["wrong-dimension", "zero-norm", "nan"])
async def test_invalid_embedding_response_writes_nothing_and_keeps_legacy_document(tmp_path, bad_vector):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "栈与队列知识库.md", doc_text(3),
                                           "bad-response", identity=LEGACY)
        before = rag.document(scope, doc["id"])
        old_rows = {source["id"]: platform.repo.read(scope, "vector", rag._cache_id(LEGACY, source["quote"]))
                    for source in sources}
        embedding = ControlledEmbedding(CURRENT, lambda text: list(bad_vector))
        rag.embedding = embedding

        result = await R.rebuild(platform, rag, apply=True, batch_size=2)
        assert result["ok"] is False
        assert result["failures"][0]["error"] == "INVALID_EMBEDDING"
        assert result["actions"][0]["status"] == "failed"
        assert len(embedding.calls) == 1
        after = rag.document(scope, doc["id"])
        assert after["version"] == before["version"]
        assert after["embeddingIdentity"] == LEGACY
        assert after["indexStatus"] == "ready"
        for source in sources:
            assert platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"])) is None
            old = platform.repo.read(scope, "vector", rag._cache_id(LEGACY, source["quote"]))
            assert old["version"] == old_rows[source["id"]]["version"]
            assert old["value"] == old_rows[source["id"]]["value"]
        report = R.analyze(platform, rag)
        assert report["summary"]["staleVectorRows"] == len(sources)
        assert report["summary"]["documentsNeedingRebuild"] == 1


async def test_later_batch_validation_failure_does_not_commit_partial_vectors(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        doc, sources = await seed_document(platform, rag, scope, "多批资料.md", doc_text(3),
                                           "partial-batch", identity=LEGACY)
        before = rag.document(scope, doc["id"])
        calls = {"count": 0}

        def vector_for(text):
            calls["count"] += 1
            return [1.0, 0.0, 0.0, 0.0] if calls["count"] == 1 else [1.0, 0.0]

        embedding = ControlledEmbedding(CURRENT, vector_for)
        rag.embedding = embedding
        result = await R.rebuild(platform, rag, apply=True, batch_size=1)
        assert result["ok"] is False
        assert result["failures"][0]["error"] == "INVALID_EMBEDDING"
        assert len(embedding.calls) == 2
        assert rag.document(scope, doc["id"])["version"] == before["version"]
        assert rag.document(scope, doc["id"])["embeddingIdentity"] == LEGACY
        for source in sources:
            assert platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"])) is None
            assert platform.repo.read(scope, "vector", rag._cache_id(LEGACY, source["quote"])) is not None


async def test_scope_and_course_filters_isolate_rebuild(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        accounts = [
            ("alice", "course-default", "Alice默认"),
            ("alice", "course-other", "Alice其他"),
            ("bob", "course-default", "Bob默认"),
        ]
        for owner, course, name in accounts:
            platform.repo.ensure_course(owner, {"id": course, "name": name})
        text = doc_text(3)
        seeded = {}
        for owner, course, _ in accounts:
            scope = Scope(user_id=owner, course_id=course)
            doc, sources = await seed_document(platform, rag, scope, "栈与队列知识库.md", text,
                                               f"scope-{owner}-{course}", identity=LEGACY)
            seeded[(owner, course)] = (doc, sources)
        embedding = ControlledEmbedding(CURRENT)
        rag.embedding = embedding

        filtered = R.analyze(platform, rag, user_id="alice", course_id="course-other")
        assert [(scope["userId"], scope["courseId"]) for scope in filtered["scopes"]] == [("alice", "course-other")]
        assert filtered["summary"]["documentsNeedingRebuild"] == 1
        assert embedding.calls == []

        result = await R.rebuild(platform, rag, apply=True, user_id="alice", course_id="course-default")
        assert result["ok"] is True
        assert [(action["userId"], action["courseId"]) for action in result["actions"]] == [
            ("alice", "course-default")]
        assert len(embedding.calls) == 1
        assert all(call["scope"] == ("alice", "course-default") for call in embedding.calls)

        target_scope = Scope(user_id="alice", course_id="course-default")
        assert rag.document(target_scope, seeded[("alice", "course-default")][0]["id"])["embeddingIdentity"] == CURRENT
        for key in [("alice", "course-other"), ("bob", "course-default")]:
            scope = Scope(user_id=key[0], course_id=key[1])
            doc, sources = seeded[key]
            other = rag.document(scope, doc["id"])
            assert other["embeddingIdentity"] == LEGACY
            assert other["version"] == doc["version"]
            for source in sources:
                old = platform.repo.read(scope, "vector", rag._cache_id(LEGACY, source["quote"]))
                assert old["value"]["identity"] == LEGACY
                assert platform.repo.read(scope, "vector", rag._cache_id(CURRENT, source["quote"])) is None

        full = R.analyze(platform, rag)
        assert full["summary"]["documentsNeedingRebuild"] == 2
        assert full["summary"]["readyDocuments"] == 1
        assert full["summary"]["staleVectorRows"] == 2 * len(seeded[("bob", "course-default")][1])


async def test_rejects_batch_size_over_provider_limit(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        rag.embedding = ControlledEmbedding(CURRENT)
        with pytest.raises(AppError, match="INVALID_BATCH_SIZE"):
            R.validate_batch_size(33)
        with pytest.raises(AppError, match="INVALID_BATCH_SIZE"):
            await R.rebuild(platform, rag, apply=False, batch_size=0)
        with pytest.raises(AppError, match="INVALID_BATCH_SIZE"):
            await R.rebuild(platform, rag, apply=True, batch_size=33)


async def test_self_test_simulates_stack_queue_bundle_and_verifies_8b_coverage():
    result = await R.run_self_test()
    assert result["ok"] is True
    assert result["isolated"] is True and result["externalApiCalls"] == 0
    assert result["legacyModel"] == "Qwen3-VL-Embedding-2B"
    assert result["legacyDimension"] == 2048
    assert result["currentModel"] == "Qwen3-VL-Embedding-8B"
    assert result["currentDimension"] == 4096
    assert result["sources"] == 178
    assert result["coverageBefore"] == 0.0
    assert result["missingBefore"] == 178
    assert result["embeddingCallsBefore"] == 0
    assert result["computed"] == 178
    assert result["batches"] == 12
    assert result["batchSize"] == 16 and result["batchLimit"] == 32
    assert result["coverageAfter"] == 1.0
    assert result["staleVectorRowsAfter"] == 0
    assert result["activeVectorsAfter"] == 178
    assert result["vectorSearchSources"] > 0


def test_apply_safety_check_refuses_live_host_lock(tmp_path):
    import json
    import os
    platform = Platform(tmp_path / "safety", api_slots=2, recover=False)
    try:
        data_dir = platform.data_dir
        R._apply_safety_checks(data_dir)  # stopped, no active jobs/invocations
        (data_dir / "server.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        with pytest.raises(AppError, match="STOP_HOST_BEFORE_REBUILD"):
            R._apply_safety_checks(data_dir)
    finally:
        platform.db.close()
