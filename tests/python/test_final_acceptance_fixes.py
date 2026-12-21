"""Final acceptance regressions: citation numbering, source scope, strict priority, stale retraction."""
from __future__ import annotations
import json
import re
import pytest
from backend.xueya.agent import Agent
from backend.xueya.config import Config


def _source(sid, quote, keywords):
    return {"id": sid, "documentId": "doc-" + sid, "title": "验收资料-" + sid,
            "location": "第1页", "quote": quote, "keywords": keywords}


def _prompt_payload(messages):
    last = messages[-1]["content"]
    return json.loads(last.split("\n", 1)[1])


class CaptureModel:
    agent_planning_enabled = False
    def __init__(self):
        self.config = Config(api_key="fixture-only", agent_planning_enabled=False, answer_cache_ttl=0)
        self.messages = None
    async def stream(self, messages, **kwargs):
        self.messages = messages
        for part in ["根据资料[1]，栈后进先出；", "循环队列队满条件 [3]。\n\n", "\u0060\u0060\u0060text\n[3]\n\u0060\u0060\u0060", "\n伪造[99]。"]:
            yield {"type": "content", "text": part, "model": "fixture"}
    async def generate(self, messages, **kwargs):
        raise AssertionError("no reviewer/generate call expected for augmented")


@pytest.mark.asyncio
async def test_nonconsecutive_citations_are_compacted_and_map_to_cited_sources(platform):
    sources = [
        _source("c-a", "栈是后进先出的线性结构，只在栈顶操作。", ["栈", "后进先出"]),
        _source("c-b", "队列是先进先出的线性结构，队尾入队队首出队。", ["队列", "先进先出"]),
        _source("c-c", "循环队列牺牲一个空位，队满条件为取模相等。", ["循环队列", "取模"]),
    ]
    scope = platform.scope()
    for source in sources:
        platform.repo.put(scope, "source", source["id"], source, 0)
    model = CaptureModel()
    events = [event async for event in Agent(model, platform).workflow({
        "question": "请比较栈、队列和循环队列的规则。"})]
    done = events[-1]
    prompt = _prompt_payload(model.messages)
    title_to_id = {row["title"]: row["id"] for row in sources}
    offered = [title_to_id[row["title"]] for row in prompt["sources"]]
    assert len(offered) == 3
    # Original [1] and [3] are compacted to [1] and [2]; code fences stay untouched.
    prose = done["answer"].split("\u0060\u0060\u0060", 1)[0]
    assert "[1]" in prose and "[2]" in prose and "[3]" not in prose and "[99]" not in done["answer"]
    assert "\u0060\u0060\u0060text\n[3]\n\u0060\u0060\u0060" in done["answer"], "code span citation text must not be rewritten"
    assert done["citedSources"] == [1, 2]
    assert done["sources"] == [offered[0], offered[2]]
    assert [row["id"] for row in done["sourceObjects"]] == done["sources"]
    assert set(done["sources"]) == {"c-a", "c-c"}


@pytest.mark.asyncio
async def test_preview_sources_do_not_hide_default_authorized_course_material(platform):
    real = _source("c-real", "专有验收事实：循环队列用取模复用数组空间。", ["循环队列", "取模"])
    scope = platform.scope()
    platform.repo.put(scope, "source", real["id"], real, 0)
    demo = {"id": "source-1", "documentId": "doc-1", "title": "演示资料",
            "location": "演示页", "quote": "演示样例的二叉树内容。", "keywords": ["演示"], "sample": True}
    model = CaptureModel()
    events = [event async for event in Agent(model, platform).workflow({
        "question": "循环队列如何复用数组空间？",
        "sources": [demo],
    })]
    done = events[-1]
    prompt = _prompt_payload(model.messages)
    offered_titles = [row["title"] for row in prompt["sources"]]
    assert "验收资料-c-real" in offered_titles, "default full authorized scope must not be filtered by browser preview sources"
    assert "演示资料" not in offered_titles
    offered = ["c-real" if title == "验收资料-c-real" else title for title in offered_titles]
    assert real["id"] in offered, "default full authorized scope must not be filtered by browser preview sources"
    assert done["sources"] == [real["id"]]
    assert "循环队列" in done["answer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    {"question": "只按课本回答：栈的结构是什么？", "sourcePolicy": "augmented", "webSearch": True},
    {"question": "栈的结构是什么？", "sourcePolicy": "strict", "webSearch": True},
])
async def test_strict_priority_over_explicit_augmented_and_web(platform, monkeypatch, body):
    calls = []
    async def forbidden_search(*args, **kwargs):
        calls.append(args)
        return {"sources": [], "warnings": []}
    monkeypatch.setattr("backend.xueya.web_search.search_tavily", forbidden_search)
    class NoGen:
        config = Config(api_key="fixture-only", agent_planning_enabled=False, answer_cache_ttl=0)
        async def stream(self, *a, **k):
            raise AssertionError("strict without evidence must not generate")
            yield {}
        async def generate(self, *a, **k):
            raise AssertionError("strict without evidence must not call a model")
    events = [event async for event in Agent(NoGen(), platform).workflow(body)]
    done = events[-1]
    assert done["sourcePolicy"] == "strict"
    assert done["answerStatus"] == "unavailable" and done["reason"] == "INSUFFICIENT_EVIDENCE"
    assert done["webStatus"]["status"] == "skipped" and done["webStatus"]["reason"] == "STRICT_SOURCE_POLICY"
    assert "WEB_SEARCH_SKIPPED" in [item["code"] for item in done.get("notices", [])]
    assert calls == []


@pytest.mark.asyncio
async def test_stale_generation_retracts_body_and_citations(platform):
    source = _source("c-stale", "栈是后进先出的线性结构，只在栈顶操作。", ["栈", "后进先出"])
    scope = platform.scope()
    platform.repo.put(scope, "source", source["id"], source, 0)
    class MutateThenAnswer:
        config = Config(api_key="fixture-only", agent_planning_enabled=False, answer_cache_ttl=0)
        async def stream(self, messages, **kwargs):
            # First content must actually be yielded (so the client has old body to retract).
            yield {"type": "content", "text": "根据资料，栈后进先出并只在栈顶操作[1]。", "model": "fixture"}
            row = platform.repo.read(scope, "source", source["id"])
            platform.repo.put(scope, "source", source["id"],
                              {**row["value"], "location": "第2版"}, row["version"])
            yield {"type": "content", "text": " 这段新流出的文字也必须撤回。", "model": "fixture"}
        async def generate(self, *a, **k):
            raise AssertionError("stale generation must not retry or general-fallback")
    events = [event async for event in Agent(MutateThenAnswer(), platform).workflow({
        "question": "栈的结构特征是什么？"})]
    assert any(event.get("type") == "content" for event in events), "old body must have streamed before evidence changed"
    done = events[-1]
    assert done["answerStatus"] == "stale" and done["reason"] == "STALE_EVIDENCE"
    assert done["sources"] == [] and done["sourceObjects"] == []
    assert "撤回本轮正文" in done["answer"] and "栈后进先出" not in done["answer"]
    assert "[1]" not in done["answer"]
    assert "STALE_EVIDENCE" in [item["code"] for item in done.get("notices", [])]

class StrictRemapModel:
    """Strict narrative model: Chinese-adjacent [1] must be remapped, not duplicated."""
    config = Config(api_key="fixture-only", early_review=False, prose_review=True,
                    answer_repair_enabled=False, answer_cache_ttl=0, answer_thinking_disabled=True)
    def __init__(self):
        self.reviews = 0
    async def stream(self, messages, **kwargs):
        data = json.loads(messages[-1]["content"])
        source = data["materials"][0]
        payload = {
            "answerable": True,
            "answer": "栈是后进先出结构[1]。",
            "sources": [source["id"]],
            "claims": [{"text": source["quote"], "kind": "excerpt",
                        "evidence": [{"sourceId": source["id"], "quoteId": "q0"}]}],
        }
        yield {"type": "content", "text": json.dumps(payload, ensure_ascii=False), "model": "fixture"}
    async def generate(self, messages, **kwargs):
        self.reviews += 1
        body = json.loads(messages[-1]["content"])
        verdicts = [{"index": i, "status": "supported"} for i in range(len(body.get("claims") or []))]
        return {"content": json.dumps({"verdicts": verdicts}, ensure_ascii=False), "model": "fixture"}


@pytest.mark.asyncio
async def test_strict_chinese_adjacent_citation_is_not_duplicated(platform):
    source = _source("c-strict-one", "栈是后进先出结构。", ["栈", "后进先出"])
    scope = platform.scope()
    platform.repo.put(scope, "source", source["id"], source, 0)
    model = StrictRemapModel()
    events = [event async for event in Agent(model, platform).workflow({
        "question": "只按教材回答：栈是什么结构？", "sourcePolicy": "strict"})]
    done = events[-1]
    assert model.reviews == 1
    assert done["sourcePolicy"] == "strict" and done["answerStatus"] == "answered"
    assert done["semanticReview"] == "claims-and-prose"
    assert done["sources"] == [source["id"]]
    assert done["answer"].count("[1]") == 1, done["answer"]
    assert "[1] [1]" not in done["answer"]
    assert done["answer"].startswith("栈是后进先出结构[1]")

def test_companion_independent_question_after_system_history_stays_general():
    from backend.xueya.companion_knowledge import is_system_question
    history = [{"role": "user", "content": "那学习计划在哪里设置？"},
               {"role": "assistant", "content": "学习计划在 #space/materials/plan 设置。"}]
    assert is_system_question("Java 怎么设置线程优先级？", history, "#space/review") is False
    assert is_system_question("OSI 七层模型是什么？", history, "#space/review") is False
    assert is_system_question("那在哪里打开", [{"role": "user", "content": "错题本在哪里"}], "#space/practice") is True
    assert is_system_question("学习计划在哪里设置？", history, "#space/review") is True

def test_nonconsecutive_sanitizer_removes_four_digit_out_of_range_marker():
    from backend.xueya.qa_policy import sanitize_citations
    cleaned, cited = sanitize_citations("伪[1000]。真[1]。", 1, compact=True)
    assert cleaned == "伪。真[1]。" and cited == {1}


def test_strict_answer_cache_version_invalidates_pre_fix_cached_duplicates():
    from backend.xueya.answer_cache import PROMPT_VERSION
    assert PROMPT_VERSION == "answer-cache-v3"
