"""Isolated mock benchmark: flag off (retrieve-first) vs flag on (on-demand tool).

No paid API: deterministic FakeModel, FakeEmbedding (optional query cache),
temp SQLite platform. Mock model sleep values are explicit and are NOT real
production latency. Run: .venv\\Scripts\\python.exe scripts/bench_qa_auto_rag.py
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"
EVIDENCE.mkdir(parents=True, exist_ok=True)

from backend.xueya.agent import Agent
from backend.xueya.common import Scope, digest
from backend.xueya.config import Config
from backend.xueya.embedding_cache import EmbeddingQueryCache
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService

IDENTITY = {"provider": "https://mock.invalid/v1", "model": "mock-embedding", "revision": "1",
            "dimension": 2, "normalized": True, "documentTask": "text", "queryTask": "text"}
MODEL = "mock-auto-model"


class FakeEmbedding:
    def __init__(self, config):
        self.identity = IDENTITY
        self.calls = []
        self.query_cache = None
        if getattr(config, "embedding_query_cache", False):
            self.query_cache = EmbeddingQueryCache(ttl=config.embedding_query_cache_ttl,
                                                   max_entries=config.embedding_query_cache_max_entries,
                                                   dimension=2)

    async def _compute(self, scope, texts):
        self.calls.append({"count": len(texts)})
        def vector(text):
            return [1.0, 0.0] if ("队列" in text or "原则" in text or "上一段" in text) else [0.0, 1.0]
        return [vector(text) for text in texts]

    async def embed(self, scope, texts, *, query=False):
        if query and self.query_cache is not None and len(texts) == 1:
            key = self.query_cache.key(self.identity, scope, texts[0])
            async def compute():
                return await self._compute(scope, texts)
            return await self.query_cache.get_or_compute(key, scope, compute)
        return await self._compute(scope, texts)


def seed_platform(data_dir: Path):
    platform = Platform(data_dir, api_slots=4, recover=False)
    scope = Scope(user_id="local-user", course_id="course-default")
    text = "队列遵循先进先出：队尾入队，队首出队。"
    doc_id, art_id, rev = "bench-auto-doc", "bench-auto-art", 1
    file_hash = hashlib.sha256(b"bench-auto-file").hexdigest()
    text_hash = hashlib.sha256(text.encode()).hexdigest()
    token = f"{doc_id}:{rev}:{text_hash}:0:{len(text)}"
    source_id = "chunk-" + hashlib.sha256(token.encode()).hexdigest()[:40]
    block = {"id": "b-0", "page": 1, "start": 0, "end": len(text)}
    artifact = {"text": text, "textHash": text_hash, "documentId": doc_id, "contentRevision": rev,
                "blocks": [block], "pages": [{"number": 1, "text": text, "method": "text", "blocks": [block]}]}
    source = {"id": source_id, "documentId": doc_id, "documentRevision": rev, "fileHash": file_hash,
              "textHash": text_hash, "page": 1, "blockId": "b-0", "start": 0, "end": len(text),
              "quote": text, "title": "队列笔记", "sectionPath": ["第 1 章"], "location": "第 1 页"}
    document = {"id": doc_id, "name": "队列笔记.md", "fileHash": file_hash, "contentRevision": rev,
                "activeArtifact": art_id, "embeddingIdentity": IDENTITY, "indexStatus": "ready",
                "kind": "md", "status": "已解析，可检索", "meta": "1 个原文片段", "chunks": [source]}
    platform.repo.put(scope, "artifact", art_id, artifact, 0)
    platform.repo.put(scope, "document", doc_id, document, 0)
    platform.repo.put(scope, "source", source_id, source, 0)
    rag = RagService(platform)
    key = rag._cache_id(IDENTITY, text)
    platform.repo.put(scope, "vector", key, {
        "identity": IDENTITY, "textHash": digest(text), "values": [1.0, 0.0]}, 0)
    return platform, rag, source


class FakeModel:
    supports_native_tools = True

    def __init__(self, config, *, direct_delay=0.03, tool_decide_delay=0.02,
                 tool_answer_delay=0.04, legacy_delay=0.035):
        self.config = config
        self.direct_delay = direct_delay
        self.tool_decide_delay = tool_decide_delay
        self.tool_answer_delay = tool_answer_delay
        self.legacy_delay = legacy_delay
        self.calls = []

    @staticmethod
    def _question(messages):
        for message in messages:
            if message.get("role") == "user" and isinstance(message.get("content"), str):
                content = message["content"]
                if "\n" in content:
                    try:
                        return str(json.loads(content.split("\n", 1)[1]).get("question", ""))
                    except Exception:
                        pass
                return content
        return ""

    @staticmethod
    def _has_tool(messages):
        return any(message.get("role") == "tool" for message in messages)

    async def stream(self, messages, **options):
        question = self._question(messages)
        has_tool = self._has_tool(messages)
        tools = options.get("tools")
        self.calls.append({"question": question, "tools": bool(tools),
                           "toolChoice": options.get("tool_choice"), "hasTool": has_tool})
        if tools is not None:
            if ("按资料" in question or "按课程资料" in question or "课程资料" in question or "上一段" in question):
                if not has_tool:
                    await asyncio.sleep(self.tool_decide_delay)
                    query = "量子纠缠的定义" if "量子纠缠" in question else "队列遵循什么原则"
                    yield {"type": "tool_calls", "toolCalls": [{
                        "id": "call_bench", "type": "function",
                        "function": {"name": "search_course_knowledge",
                                     "arguments": json.dumps({"query": query}, ensure_ascii=False)},
                    }], "finishReason": "tool_calls", "model": MODEL}
                    return
                tool_message = next(message for message in messages if message.get("role") == "tool")
                result = json.loads(tool_message["content"])
                await asyncio.sleep(self.tool_answer_delay)
                if result.get("status") == "ok":
                    yield {"type": "content", "text": "队列遵循先进先出[1]。", "model": MODEL}
                else:
                    yield {"type": "content", "text": "当前课程资料没有找到相关依据。", "model": MODEL}
                return
            await asyncio.sleep(self.direct_delay)
            yield {"type": "content", "text": "快速排序是一种分治排序算法。", "model": MODEL}
            return
        # Legacy augmented/strict build_messages prompt (no tools parameter).
        await asyncio.sleep(self.legacy_delay)
        if "只根据资料" in question:
            yield {"type": "content", "text": "当前所选资料不足以回答。", "model": MODEL}
            return
        if "量子纠缠" in question:
            yield {"type": "content", "text": "当前课程资料没有找到相关依据。", "model": MODEL}
            return
        if "按资料" in question or "按课程资料" in question or "课程资料" in question or "上一段" in question:
            yield {"type": "content", "text": "队列遵循先进先出[1]。", "model": MODEL}
            return
        yield {"type": "content", "text": "快速排序是一种分治排序算法。", "model": MODEL}

    async def generate(self, messages, **options):
        return {"content": "{}", "model": MODEL}


SCENARIOS = [
    {"name": "direct_general", "question": "什么是快速排序？", "body": {}, "expect": {
        "off": {"modelCalls": 1, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "general-chat"},
        "on": {"modelCalls": 1, "ragCalls": 0, "embeddingHttpCalls": 0, "engine": "general-chat"},
    }},
    {"name": "tool_course_material", "question": "按课程资料说明队列原则", "body": {}, "expect": {
        "off": {"modelCalls": 1, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "augmented-rag"},
        "on": {"modelCalls": 2, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "augmented-rag"},
    }},
    {"name": "followup", "question": "上一段讲的队列原则是什么？",
     "body": {"history": [{"role": "user", "content": "什么是队列"},
                          {"role": "assistant", "content": "队列是一种线性表。"}]}, "expect": {
        "off": {"modelCalls": 1, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "augmented-rag"},
        "on": {"modelCalls": 2, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "augmented-rag"},
    }},
    {"name": "empty_course_evidence", "question": "课程资料里量子纠缠怎么讲？", "body": {}, "expect": {
        "off": {"modelCalls": 1, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "general-chat"},
        "on": {"modelCalls": 2, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "general-chat"},
    }},
    {"name": "strict_no_evidence", "question": "只根据资料回答量子纠缠的定义", "body": {"sourcePolicy": "strict"},
     "expect": {
         "off": {"modelCalls": 0, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "local-workflow"},
         "on": {"modelCalls": 0, "ragCalls": 1, "embeddingHttpCalls": 1, "engine": "local-workflow"},
     }},
]


def p95(values):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * 0.95))] if values else None


async def run_once(agent, platform, model, rag, embed, scenario, body):
    model.calls.clear()
    embed.calls.clear()
    counter = {"search": 0}
    original = rag.search

    async def counted(*args, **kwargs):
        counter["search"] += 1
        return await original(*args, **kwargs)

    rag.search = counted
    payload = {"question": scenario["question"], "courseId": "course-default", **scenario["body"], **body}
    started = time.perf_counter()
    done = None
    async for event in agent.workflow(payload):
        if event.get("type") == "done":
            done = event
    elapsed = (time.perf_counter() - started) * 1000
    rag.search = original
    if scenario["name"] == "strict_no_evidence":
        assert done is not None and done.get("answerStatus") == "unavailable"
        assert done.get("reason") == "INSUFFICIENT_EVIDENCE"
    else:
        assert done is not None and done.get("answerStatus") == "answered", (scenario["name"], done)
    timings = done.get("timings") or {}
    return {
        "elapsedMs": round(elapsed, 2),
        "modelCalls": len(model.calls),
        "ragCalls": counter["search"],
        "embeddingHttpCalls": len(embed.calls),
        "timingEmbeddingCalls": timings.get("embeddingCalls"),
        "queryCacheHits": timings.get("queryCacheHits", 0),
        "engine": done.get("engine"),
        "route": timings.get("route"),
        "sourceCount": len(done.get("sources") or []),
        "answer": done.get("answer"),
    }


async def benchmark_sequential(flag_on, samples, data_dir):
    platform, rag, source = seed_platform(data_dir)
    config = Config(data_dir=data_dir, api_key="offline-only", model=MODEL,
                    qa_auto_rag=flag_on, retrieval_limit=4, answer_output_tokens=512,
                    embedding_query_cache=True, embedding_query_cache_ttl=600,
                    embedding_query_cache_max_entries=128)
    embed = FakeEmbedding(config)
    rag.embedding = embed
    model = FakeModel(config)
    agent = Agent(model, platform)
    agent.rag = rag
    output = {}
    try:
        for scenario in SCENARIOS:
            if embed.query_cache is not None:
                embed.query_cache.clear()
            cold = await run_once(agent, platform, model, rag, embed, scenario, {})
            warm_runs = [await run_once(agent, platform, model, rag, embed, scenario, {})
                         for _ in range(samples - 1)]
            label = "on" if flag_on else "off"
            expected = scenario["expect"][label]
            for key in ("modelCalls", "ragCalls", "embeddingHttpCalls", "engine"):
                assert cold[key] == expected[key], (scenario["name"], label, key, cold[key], expected[key])
            warm_http = [run["embeddingHttpCalls"] for run in warm_runs]
            warm_cache_hits = [run["queryCacheHits"] for run in warm_runs]
            warm_times = [run["elapsedMs"] for run in warm_runs]
            output[scenario["name"]] = {
                "cold": cold,
                "warm": {
                    "samples": len(warm_runs),
                    "medianMs": round(statistics.median(warm_times), 2) if warm_times else None,
                    "p95Ms": round(p95(warm_times), 2) if warm_times else None,
                    "embeddingHttpCallsMax": max(warm_http) if warm_http else 0,
                    "queryCacheHitsMedian": statistics.median(warm_cache_hits) if warm_cache_hits else 0,
                    "route": warm_runs[-1]["route"] if warm_runs else None,
                    "engine": warm_runs[-1]["engine"] if warm_runs else None,
                },
            }
    finally:
        await platform.close()
    return output


async def collect_done(agent, payload):
    done = None
    async for event in agent.workflow(payload):
        if event.get("type") == "done":
            done = event
    assert done is not None and done.get("answerStatus") == "answered", done
    return done


async def benchmark_concurrency(flag_on, data_dir):
    platform, rag, source = seed_platform(data_dir)
    config = Config(data_dir=data_dir, api_key="offline-only", model=MODEL,
                    qa_auto_rag=flag_on, retrieval_limit=4, answer_output_tokens=512,
                    embedding_query_cache=True)
    embed = FakeEmbedding(config)
    rag.embedding = embed
    model = FakeModel(config)
    agent = Agent(model, platform)
    agent.rag = rag
    results = {}
    original = rag.search
    rag_counter = {"search": 0}

    async def counted(*args, **kwargs):
        rag_counter["search"] += 1
        return await original(*args, **kwargs)

    rag.search = counted
    try:
        for concurrency in (1, 2, 4):
            model_before, embed_before = len(model.calls), len(embed.calls)
            rag_counter["search"] = 0
            tasks = []
            for index in range(concurrency):
                question = "按课程资料说明队列原则" if index % 2 == 0 else "什么是快速排序？"
                tasks.append(collect_done(agent, {"question": question, "courseId": "course-default"}))
            started = time.perf_counter()
            outcomes = await asyncio.gather(*tasks)
            wall = (time.perf_counter() - started) * 1000
            results[str(concurrency)] = {
                "wallMs": round(wall, 2),
                "tasks": len(outcomes),
                "succeeded": sum(1 for item in outcomes if item.get("answer")),
                "modelCallsTotal": len(model.calls) - model_before,
                "ragCallsTotal": rag_counter["search"],
                "embeddingHttpCallsTotal": len(embed.calls) - embed_before,
                "activeApiResourcesAfter": platform.resources.stats()["active"]["api"],
            }
    finally:
        rag.search = original
        await platform.close()
    return results


async def main():
    temp = Path(tempfile.mkdtemp(prefix="xueya-auto-bench-", dir=str(ROOT / ".tmp") if (ROOT / ".tmp").exists() else None))
    try:
        report = {
            "note": "Offline mock benchmark; FakeModel sleep values are simulated and NOT production latency. No paid API called.",
            "mockDelaysMs": {"direct": 30, "toolDecision": 20, "toolAnswer": 40, "legacyAnswer": 35},
            "embedding": "FakeEmbedding (2-d deterministic; query cache enabled for warm runs)",
            "samplesPerScenario": 6,
            "results": {},
            "concurrency": {},
        }
        for flag_on in (False, True):
            label = "on" if flag_on else "off"
            report["results"][label] = await benchmark_sequential(flag_on, 6, temp / f"seq-{label}")
        for flag_on in (False, True):
            label = "on" if flag_on else "off"
            report["concurrency"][label] = await benchmark_concurrency(flag_on, temp / f"conc-{label}")
        (EVIDENCE / "benchmark-auto-rag.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
