"""Nightly chat engine regressions: auto-RAG context work and honest web-search failures."""
from __future__ import annotations

import json

import pytest

from backend.xueya import agent as agent_module
from backend.xueya.agent import Agent
from backend.xueya.config import Config


QUEUE = {
    "id": "nightly-queue",
    "documentId": "nightly-queue-doc",
    "title": "队列",
    "location": "第 1 页",
    "quote": "队列遵循先进先出。队尾入队，队首出队。",
    "keywords": ["队列", "先进先出"],
}


def _seed(platform, source=QUEUE):
    platform.repo.put(platform.scope(), "source", source["id"], source, 0)
    return source


class _ReviewedRag:
    """Minimal rag stand-in: only reviewed() is needed by the auto-RAG ask path."""
    embedding = None

    def reviewed(self, document):
        return True


class _Model:
    supports_native_tools = True

    def __init__(self, *, qa_auto_rag=False, text="快速排序是一种分治排序算法。", error=None, chunks=None):
        self.config = Config(api_key="offline-only", model="fixture-model", qa_auto_rag=qa_auto_rag)
        self.text = text
        self.error = error
        self.chunks = list(chunks) if chunks is not None else None
        self.calls = []

    async def stream(self, messages, **options):
        self.calls.append((messages, options))
        if self.chunks is not None:
            for chunk in self.chunks:
                yield {"type": "content", "text": chunk, "model": "fixture-model"}
        else:
            yield {"type": "content", "text": self.text, "model": "fixture-model"}
        if self.error is not None:
            raise self.error


@pytest.mark.asyncio
async def test_auto_rag_ask_skips_question_attempt_and_context_load(platform, monkeypatch):
    _seed(platform)
    original_all = platform.repo.all
    queried = []

    def spy_all(scope, kind):
        queried.append(kind)
        return original_all(scope, kind)

    monkeypatch.setattr(platform.repo, "all", spy_all)
    original_context = agent_module.normalize_context
    context_calls = []

    def spy_context(*args, **kwargs):
        context_calls.append(args)
        return original_context(*args, **kwargs)

    monkeypatch.setattr(agent_module, "normalize_context", spy_context)
    model = _Model(qa_auto_rag=True)
    agent = Agent(model, platform)
    agent.rag = _ReviewedRag()
    # A single-document default scope still sets _calculationSources; the
    # minimal auto-RAG context must not break that lookup.
    events = [event async for event in agent.workflow({
        "question": "什么是快速排序？", "documentIds": [QUEUE["documentId"]],
    })]
    done = events[-1]
    assert done["answerStatus"] == "answered"
    assert done["engine"] == "general-chat"
    assert done["autoRag"]["route"] == "direct"
    assert "question" not in queried and "attempt" not in queried
    assert context_calls == []
    assert {"document", "source"} & set(queried)


@pytest.mark.asyncio
async def test_legacy_ask_still_loads_question_attempt_and_normalized_context(platform, monkeypatch):
    _seed(platform)
    original_all = platform.repo.all
    queried = []

    def spy_all(scope, kind):
        queried.append(kind)
        return original_all(scope, kind)

    monkeypatch.setattr(platform.repo, "all", spy_all)
    original_context = agent_module.normalize_context
    context_calls = []

    def spy_context(*args, **kwargs):
        context_calls.append(args)
        return original_context(*args, **kwargs)

    monkeypatch.setattr(agent_module, "normalize_context", spy_context)
    model = _Model(text="队列遵循先进先出[1]。")
    agent = Agent(model, platform)
    agent.rag = None
    events = [event async for event in agent.workflow({"question": "队列遵循什么原则？"})]
    done = events[-1]
    assert done["answerStatus"] == "answered"
    assert done["sources"] == [QUEUE["id"]]
    assert "question" in queried and "attempt" in queried
    assert len(context_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected_prompt", [
    ("summarize", "知识卡片"),
    ("quiz", "开放练习"),
])
async def test_web_search_stream_model_failure_is_reported_as_unavailable(monkeypatch, mode, expected_prompt):
    web = {
        "id": "web-nightly-1",
        "title": "受控网页",
        "url": "https://example.invalid/queue",
        "location": "https://example.invalid/queue",
        "quote": "网页摘要：队列是先进先出的数据结构。",
        "isWeb": True,
    }

    async def fake_search(query, limit=5, api_key=None):
        return {"sources": [dict(web)], "warnings": []}

    monkeypatch.setattr("backend.xueya.web_search.search_tavily", fake_search)
    model = _Model(chunks=[], error=RuntimeError("controlled upstream failure"))
    events = [event async for event in Agent(model).workflow({
        "question": "总结队列", "mode": mode, "webSearch": True,
    })]
    done = events[-1]
    assert done["type"] == "done"
    assert done["answerStatus"] == "unavailable"
    assert done["verification"] == "not-generated"
    assert done["reason"] == "AI_GENERATION_FAILED"
    assert done["engine"] == "general-chat-unavailable"
    assert done["sources"] == [] and done["sourceObjects"] == []
    assert "抱歉，回答生成服务暂时不可用" not in done["answer"]
    assert not [event for event in events if event["type"] == "content"]
    assert any(event["type"] == "workflow" and event["status"] == "degraded" for event in events)
    system_prompt = model.calls[0][0][0]["content"]
    assert expected_prompt in system_prompt


@pytest.mark.asyncio
async def test_web_search_stream_partial_model_error_is_marked_partial(monkeypatch):
    async def fake_search(query, limit=5, api_key=None):
        return {"sources": [], "warnings": []}

    monkeypatch.setattr("backend.xueya.web_search.search_tavily", fake_search)
    model = _Model(chunks=["部分回答"], error=RuntimeError("controlled upstream failure"))
    events = [event async for event in Agent(model).workflow({
        "question": "总结队列", "mode": "summarize", "webSearch": True,
    })]
    done = events[-1]
    assert done["answerStatus"] == "partial"
    assert done["verification"] == "partial-answer"
    assert done["reason"] == "AI_GENERATION_FAILED"
    assert done["answer"] == "部分回答"
    content = "".join(event["text"] for event in events if event["type"] == "content")
    assert json.loads(content) == {"answer": "部分回答", "sources": []}


@pytest.mark.asyncio
async def test_web_search_stream_attaches_only_referenced_web_sources(monkeypatch):
    web = {
        "id": "web-nightly-2",
        "title": "受控网页",
        "url": "https://example.invalid/queue2",
        "location": "https://example.invalid/queue2",
        "quote": "网页摘要：队列遵循先进先出。",
        "isWeb": True,
    }

    async def fake_search(query, limit=5, api_key=None):
        return {"sources": [dict(web)], "warnings": []}

    monkeypatch.setattr("backend.xueya.web_search.search_tavily", fake_search)
    uncited = _Model(text="队列是先进先出的数据结构。")
    events = [event async for event in Agent(uncited).workflow({
        "question": "总结队列", "mode": "summarize", "webSearch": True,
    })]
    done = events[-1]
    assert done["engine"] == "web-search-synthesized"
    assert done["sources"] == [] and done["sourceObjects"] == []
    content = "".join(event["text"] for event in events if event["type"] == "content")
    assert json.loads(content) == {"answer": "队列是先进先出的数据结构。", "sources": []}

    cited = _Model(text="队列遵循先进先出[1]。")
    events = [event async for event in Agent(cited).workflow({
        "question": "总结队列", "mode": "summarize", "webSearch": True,
    })]
    done = events[-1]
    assert done["sources"] == [web["id"]]
    assert [row["id"] for row in done["sourceObjects"]] == [web["id"]]


def test_resolve_tool_citations_aligns_model_first_mention_numbering():
    from backend.xueya import auto_rag as A
    sq07 = {
        "id": "sq07-example",
        "title": "栈与队列知识库.md",
        "location": "SQ07 队列：队头、队尾与先进先出 · 字符 7493–7567",
        "sectionPath": ["栈与队列知识库：从入门到进阶 > SQ07 队列：队头、队尾与先进先出"],
        "quote": "例如从空队列依次入队A、B、C，再连续出队，顺序为A、B、C。入队A、B，出队A，再入队C，此时从队头到队尾为B、C；已经出队的A不应继续计入队列。",
        "blockType": "paragraph",
    }
    sq19 = {
        "id": "sq19-two-stacks",
        "title": "栈与队列知识库.md",
        "location": "SQ19 进阶：用两个栈实现队列与均摊分析 · 字符 18937–19058",
        "sectionPath": ["栈与队列知识库：从入门到进阶 > SQ19 进阶：用两个栈实现队列与均摊分析"],
        "quote": "维护输入栈`in`和输出栈`out`。入队压入in；取队头或出队时，若out非空，直接使用其顶部；只有out为空时，才把in逐个弹出并压入out。两次逆序使最早入队的元素位于out顶部。out仍有元素时不能随意将in倒入，否则会破坏FIFO。",
        "blockType": "paragraph",
    }
    other = {"id": "other", "quote": "完全无关的排序内容。", "sectionPath": ["排序"], "blockType": "paragraph"}
    # Retrieval order is SQ19, SQ07, other; the model numbers by first mention in its answer.
    answer = (
        "用两个栈实现队列时，只有输出栈 `out` 为空才能把 `in` 倒入，否则会破坏 FIFO 规则[2]。\n\n"
        "例如从空队列依次入队 A、B、C，再连续出队，顺序为 A、B、C；已经出队的 A 不应计入队列[1]。\n\n"
        "**出处**：\n- [1] 《栈与队列知识库.md》→「SQ07 队列：队头、队尾与先进先出」\n"
        "- [2] 《栈与队列知识库.md》→「SQ19 进阶：用两个栈实现队列与均摊分析」"
    )
    cleaned, final = A.resolve_tool_citations(answer, [sq19, sq07, other])
    assert [item["id"] for item in final] == ["sq07-example", "sq19-two-stacks"]
    assert "[1]" in cleaned and "[2]" in cleaned
    assert cleaned.index("[2]") < cleaned.index("[1]")  # original mention order preserved


def test_resolve_tool_citations_recovers_gr08_mapping_and_drops_heading_noise():
    from backend.xueya import auto_rag as A
    stack_heading = {
        "id": "stack-heading",
        "quote": "### SQ01.9 时间复杂度、空间复杂度与均摊",
        "sectionPath": ["SQ01 线性表、抽象数据类型与存储结构 > SQ01.9 时间复杂度、空间复杂度与均摊"],
        "blockType": "heading",
    }
    gr08a = {
        "id": "gr08-a",
        "quote": "松弛u→v指若dist[u]+w<dist[v]则更新v距离与前驱，只能从已可达u发起。单源无权用BFS；0/1边权用双端队列0-1 BFS（0权入前、1权入后）可O(V+E)；非负权用Dijkstra；允许负边用Bellman-Ford；DAG可拓扑处理；全源小规模稠密图常用Floyd。",
        "sectionPath": ["GR08 最短路算法选择与松弛"],
        "blockType": "paragraph",
    }
    gr08b = {
        "id": "gr08-b",
        "quote": "Dijkstra每次确定最小未定距离依赖非负权。反例：S→A=2、S→B=5、B→A=-4，若先确定A就可能错。负边不等于负环；可达负环且能到达目标时，目标最短路没有有限下界。",
        "sectionPath": ["GR08 最短路算法选择与松弛"],
        "blockType": "paragraph",
    }
    answer = (
        "课程指出松弛只能从已可达 u 发起，0/1 边权用双端队列可 O(V+E)[1]。\n\n"
        "Dijkstra 每次确定最小未定距离依赖非负权，负边反例 S→A=2、S→B=5、B→A=-4 若先确定 A 就会错[2]。"
    )
    cleaned, final = A.resolve_tool_citations(answer, [stack_heading, gr08a, gr08b])
    assert [item["id"] for item in final] == ["gr08-a", "gr08-b"]
    assert "stack-heading" not in [item["id"] for item in final]
    assert "[1]" in cleaned and "[2]" in cleaned


def test_lexical_candidates_prioritize_substantive_paragraph_over_heading():
    from backend.xueya import auto_rag as A
    heading = {"id": "h", "quote": "## SQ07 队列：队头、队尾与先进先出",
               "sectionPath": ["SQ07 队列：队头、队尾与先进先出"], "blockType": "heading"}
    definition = {"id": "d", "quote": "队列是一种在队尾插入、在队头删除的线性结构，普通队列遵循先进先出FIFO。",
                  "sectionPath": ["SQ07 队列：队头、队尾与先进先出"], "blockType": "paragraph"}
    candidates = A.lexical_candidates("队列 先进先出 FIFO 定义", [heading, definition], limit=2)
    assert [source["id"] for _score, _cov, source in candidates][0] == "d"
