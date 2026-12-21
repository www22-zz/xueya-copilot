"""P1 latency optimizations: lexical term equivalence and evidence guard fast path."""
from __future__ import annotations

import asyncio
import json
import re

import httpx
import pytest

from backend.xueya import auto_rag as A
from backend.xueya.agent import Agent, _own_course_document_ids
from backend.xueya.common import AppError, Scope
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider
from backend.xueya.corpus_cache import EvidenceVersionGuard
from backend.xueya.platform import Platform
from backend.xueya.rag_search import TERMS, terms
from test_qa_auto_rag import tool_call_sse
from test_qa_refactor_acceptance import QUEUE, local_host, sse_text


def _reference_terms(text, dictionary=None):
    """Pre-optimization implementation kept verbatim as the equivalence oracle."""
    text = str(text).casefold()
    output = re.findall(r"[a-z0-9_]+(?:[.+#-][a-z0-9_]+)*", text)
    for word in re.findall(r"[\u4e00-\u9fff]+", text):
        output.extend(word[i:i+2] for i in range(len(word) - 1) if word[i:i+2] not in {
            "什么", "怎么", "如何", "为何", "为什么", "哪里", "哪些", "这个", "那个",
            "请问", "一下", "可以", "是否", "介绍", "解释"})
        if len(word) == 1 and word in ("栈", "树", "图"):
            output.append(word)
    for term, aliases in (TERMS if dictionary is None else dictionary).items():
        if term in text or any(
                re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", text)
                for alias in aliases):
            output.append("term:" + term)
    return output


def test_terms_alias_optimization_is_exactly_equivalent_on_fixtures():
    fixtures = [
        "", "   ", "栈 树 图 二叉树 队列",
        "stack stackoverflow Stack STACK stack_ x-stack lifo lifo2 后进先出",
        "binary search tree bst 二叉查找树 二叉搜索树 binary_search",
        "pre-order preorder pre_order 先根遍历 post-order postorder 后根遍历",
        "c++ c++17 abc++ ++c a.b a.bc xa.b", "hash table hashtable hashmap 哈希表 散列表",
        "time complexity 时间复杂度 O(n^2)", "photosynthesis chloroplast 光合作用 叶绿体",
        "adjacency matrix minimum spanning tree mst mst2 最小生成树 最小支撑树",
        "quicksort quick sort quick-sort 快速排序 heapsort heap sort 堆排序",
        "bubble sort bubble-sort 冒泡排序 起泡排序", "huffman tree huffman 哈夫曼树 霍夫曼树",
        "BFS bfs2 宽度优先 广度优先 DFS dfs2 深度优先",
        "中序遍历 inorder in-order 层序遍历 level order level-order",
        "请问这是什么？\n解释一下 LIFO 与 FIFO。",
        "STACK STACK_ STACK- STACK. STACK+ STACK#",
    ]
    for text in fixtures:
        assert terms(text) == _reference_terms(text), text
    for term, aliases in TERMS.items():
        assert "term:" + term in terms(term)
        for alias in aliases:
            assert "term:" + term in terms(alias), (term, alias)
    custom = {"c++": ("c++",), "a.b": ("a.b", "A.B"), "栈": ("stack", "后进先出"), "空": ("",)}
    custom_fixtures = ["c++ c++17 abc++", "a.b xa.b A.B", "stack stackoverflow 后进先出",
                       "anything", "栈"]
    for text in custom_fixtures:
        assert terms(text, custom) == _reference_terms(text, custom), text


async def test_evidence_guard_invalidates_repo_and_raw_mutations(tmp_path):
    p = Platform(tmp_path / "guard-audit", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    try:
        p.repo.put(scope, "document", "d1", {"name": "d", "contentRevision": 1,
                                             "activeArtifact": "a1", "status": "ok"})
        p.repo.put(scope, "artifact", "a1", {"text": "x", "blocks": []})
        p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "ok"})
        p.repo.put(scope, "vector", "v1", {"values": [1.0]})
        guard = EvidenceVersionGuard(p, scope, [{"id": "s1", "quote": "ok"}])
        assert guard.current() is True

        mutations = [
            lambda: p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "changed"}),
            lambda: p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "changed"}, deleted=True),
            lambda: p.repo.put(scope, "document", "d1", {"name": "d", "contentRevision": 1,
                                                         "activeArtifact": "a1", "status": "ok", "archived": True}),
            lambda: p.repo.put(scope, "document", "d1", {"name": "d", "contentRevision": 1,
                                                         "activeArtifact": "a1", "status": "ok", "deleted": True}),
            lambda: p.repo.put(scope, "document", "d1", {"name": "d", "contentRevision": 1,
                                                         "activeArtifact": "a1", "status": "ok", "superseded": True}),
            lambda: p.repo.put(scope, "artifact", "a1", {"text": "y", "blocks": []}),
            lambda: p.repo.put(scope, "vector", "v1", {"values": [0.0]}),
            lambda: p.repo.ensure_course("local-user", {"id": "course-default", "name": "renamed"}),
        ]
        for mutate in mutations:
            assert guard.current() is True
            mutate()
            assert guard.current() is False
            guard.refresh()
            assert guard.current() is True

        # Raw soft-delete bypassing repo.put (practice_cleanup style) must still
        # change the token via SUM(deleted), without relying on version bumps.
        p.db.execute("UPDATE entities SET deleted=0 WHERE user_id=? AND course_id=? AND kind='source' AND id='s1'",
                     (scope.user_id, scope.course_id))
        guard.refresh()
        assert guard.current() is True
        p.db.execute("UPDATE entities SET deleted=1 WHERE user_id=? AND course_id=? AND kind='source' AND id='s1'",
                     (scope.user_id, scope.course_id))
        assert guard.current() is False
        p.db.execute("UPDATE entities SET deleted=0 WHERE user_id=? AND course_id=? AND kind='source' AND id='s1'",
                     (scope.user_id, scope.course_id))
        guard.refresh()
        assert guard.current() is True

        # Raw hard delete changes the row count.
        p.db.execute("DELETE FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND id='v1'",
                     (scope.user_id, scope.course_id))
        assert guard.current() is False
    finally:
        await p.close()


async def test_evidence_guard_skips_scope_scan_until_db_changes(tmp_path, monkeypatch):
    import backend.xueya.corpus_cache as cache
    p = Platform(tmp_path / "guard-fast", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    try:
        p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "ok"})
        calls = []
        original = cache.evidence_scope_token
        def counted(platform, origin):
            calls.append((origin.user_id, origin.course_id))
            return original(platform, origin)
        monkeypatch.setattr(cache, "evidence_scope_token", counted)
        guard = cache.EvidenceVersionGuard(p, scope, [{"id": "s1", "quote": "ok"}])
        initial = len(calls)
        assert initial >= 1
        for _ in range(20):
            assert guard.current() is True
        assert len(calls) == initial
        p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "changed"})
        assert guard.current() is False
        assert len(calls) > initial
        guard.refresh()
        calls.clear()
        for _ in range(20):
            assert guard.current() is True
        assert calls == []
    finally:
        await p.close()


async def test_own_course_document_ids_accepts_preloaded_rows(tmp_path):
    p = Platform(tmp_path / "rows", api_slots=2, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    try:
        p.repo.put(scope, "document", "d1", {"name": "d1"})
        p.repo.put(scope, "source", "s1", {"documentId": "d1", "quote": "ok"})
        p.repo.put(scope, "document", "d2", {"name": "d2", "archived": True})
        p.repo.put(scope, "source", "s2", {"documentId": "d2", "quote": "old"})
        agent = Agent(None, p)
        documents, sources = agent._private_scope_rows(scope)
        assert _own_course_document_ids(p, None, scope) == {"d1"}
        assert _own_course_document_ids(p, None, scope, documents=documents, sources=sources) == {"d1"}
        assert [s["id"] for s in agent._library_from_rows(scope, documents, sources)] == ["s1"]
        assert [s["id"] for s in agent.current_library(scope)] == ["s1"]
    finally:
        await p.close()


def test_companion_auto_stale_evidence_retracts_without_opt_in_flag(tmp_path):
    holder = {}

    class MutatingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"\xe7\xac\xac\xe4\xb8\x80\xe6\xae\xb5"}}]}\n\n'
            h = holder["h"]
            source = QUEUE
            h.platform.repo.put(h.scope, "source", source["id"], {**source, "quote": "已被修改的内容"})
            yield b'data: {"choices":[{"delta":{"content":"\xe7\xac\xac\xe4\xba\x8c\xe6\xae\xb5"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            yield b"data: [DONE]\n\n"

    def handler(payload):
        if any(message.get("role") == "tool" for message in payload["messages"]):
            return httpx.Response(200, stream=MutatingStream(),
                                  headers={"Content-Type": "text/event-stream"})
        return tool_call_sse([{"id": "call_stale_comp", "name": A.SEARCH_TOOL_NAME,
                               "arguments": json.dumps({"query": "队列原则"}, ensure_ascii=False)}])

    with local_host(tmp_path, handler, qa_auto_rag=True) as h:
        h.seed_source(QUEUE)
        holder["h"] = h
        from test_qa_auto_rag import offline_rag
        offline_rag(h)
        with h.client.stream("POST", "/api/learning/space/companion/stream",
                             json={"question": "按课程资料说明队列原则", "courseId": "course-default"},
                             headers=h.headers()) as response:
            assert response.status_code == 200, response.text
            body = "".join(response.iter_text())
        events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        done = events[-1]
        assert done["type"] == "done"
        reply = done["reply"]
        assert "资料在生成过程中发生变化" in reply["answer"]
        assert reply["sources"] == []
        assert "队列遵循先进先出" not in reply["answer"]


async def test_provider_stream_timeout_is_reported_as_ai_timeout_without_cancelling_consumer():
    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for index in range(20):
                frame = json.dumps({"choices": [{"delta": {"content": f"x{index}"}}]})
                yield ("data: " + frame + "\n\n").encode()
                await asyncio.sleep(0.01)
            yield b"data: [DONE]\n\n"

        async def aclose(self):
            return None

    provider = DeepSeekProvider(
        Config(api_key="offline-only", base_url="https://mock.invalid/v1", model="mock"),
        transport=httpx.MockTransport(lambda request: httpx.Response(
            200, stream=SlowStream(), headers={"Content-Type": "text/event-stream"})),
    )
    seen = []
    with pytest.raises(AppError) as caught:
        async for event in provider.stream(
            [{"role": "user", "content": "hi"}], timeout=0.2,
        ):
            seen.append(event)
            await asyncio.sleep(0.05)
    assert caught.value.code == "AI_TIMEOUT"
    assert seen and len(seen) < 20


def test_stream_timeout_config_is_bounded():
    assert Config(stream_timeout_seconds=120).stream_timeout_seconds == 120
    with pytest.raises(Exception):
        Config(stream_timeout_seconds=1)
    with pytest.raises(Exception):
        Config(stream_timeout_seconds=601)
