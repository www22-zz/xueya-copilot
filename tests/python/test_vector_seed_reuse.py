"""Regression: migration reuses already-paid valid vectors for identical text."""
from __future__ import annotations

from backend.xueya.common import Scope
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService
from scripts import rebuild_rag_vectors as R
from test_rag_vector_consistency import CURRENT, LEGACY, ControlledEmbedding, doc_text, seed_document


async def test_seed_vectors_reused_without_embedding_calls(tmp_path):
    scope = Scope(user_id="local-user", course_id="course-default")
    seeded_text = doc_text(4, prefix="缓存片段")
    other_text = doc_text(3, prefix="新增片段")
    seed_platform = Platform(tmp_path / "seed", api_slots=2, recover=False)
    target_platform = Platform(tmp_path / "target", api_slots=2, recover=False)
    try:
        seed_rag = RagService(seed_platform)
        seed_doc, seed_sources = await seed_document(
            seed_platform, seed_rag, scope, "栈与队列知识库.md", seeded_text,
            "seed-source", identity=CURRENT)
        assert seed_doc["id"]
        seed_vectors = R._load_seed_vectors(tmp_path / "seed", CURRENT)
        assert len(seed_vectors) == len(seed_sources)

        target_rag = RagService(target_platform)
        await seed_document(
            target_platform, target_rag, scope, "栈与队列知识库.md", seeded_text,
            "target-legacy", identity=LEGACY)
        await seed_document(
            target_platform, target_rag, scope, "其他资料.md", other_text,
            "target-new", identity=LEGACY)
        embedding = ControlledEmbedding(CURRENT, lambda text: [0.0, 1.0, 0.0, 0.0])
        target_rag.embedding = embedding

        result = await R.rebuild(target_platform, target_rag, apply=True,
                                 seed_vectors=seed_vectors)
        assert result["ok"] is True and result["failures"] == []
        assert result["seedVectorsLoaded"] == len(seed_vectors)
        actions = {item["name"]: item for item in result["actions"]}
        seeded_action = actions["栈与队列知识库.md"]
        other_action = actions["其他资料.md"]
        assert seeded_action["computed"] == 0
        assert seeded_action["reusedFromSeed"] == len(seed_sources)
        assert seeded_action["batches"] == 0
        assert other_action["reusedFromSeed"] == 0
        assert other_action["computed"] > 0
        # Only the document not present in the seed may call the embedding API.
        assert len(embedding.calls) == 1
        assert all(not call["texts"] or "新增片段" in call["texts"][0] for call in embedding.calls)
        assert result["after"]["summary"]["documentsNeedingRebuild"] == 0
        assert result["after"]["summary"]["coverage"] == 1.0
    finally:
        await seed_platform.close()
        await target_platform.close()
