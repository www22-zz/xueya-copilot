"""Regression: default browser document selection excludes platform presets from narrowing."""
from __future__ import annotations

from backend.xueya.agent import _own_course_document_ids
from backend.xueya.common import Scope
from backend.xueya.rag_service import RagService
from test_rag_vector_consistency import CURRENT, doc_text, seed_document, temp_platform


async def test_own_course_document_ids_ignores_platform_public_documents(tmp_path):
    async with temp_platform(tmp_path) as platform:
        rag = RagService(platform)
        account_scope = Scope(user_id="account-a", course_id="course-default")
        platform.repo.ensure_course("account-a", {"id": "course-default", "name": "数据结构"})
        doc, _ = await seed_document(
            platform, rag, account_scope, "课程资料.md", doc_text(2),
            "account-source", identity=CURRENT)
        # A platform public preset under the platform owner must not be treated
        # as an implicit omission from the browser's own-course documentIds.
        platform_scope = Scope(user_id="local-user", course_id="course-default")
        await seed_document(
            platform, rag, platform_scope, "栈与队列知识库.md", doc_text(2),
            "platform-source", identity=CURRENT)
        assert _own_course_document_ids(platform, rag, account_scope) == {doc["id"]}
