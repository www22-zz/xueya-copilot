"""Latency regressions for system-guide retrieval (no network, no real API calls).

The system-guide path used to request a remote query embedding on every search,
including exact guide questions such as「算法练习在哪里」.  High-confidence
local lexical hits and impossible features (never covered by the guide) must
not pay that remote round trip; ambiguous questions still use the vector path.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.companion_knowledge import (  # noqa: E402
    GuideKnowledge,
    gate_query,
    guide_query,
)
from tests_python.test_companion_knowledge import (  # noqa: E402
    _fake_vector,
    build_fake_index,
)


def _manifest_identity() -> dict:
    manifest = json.loads((ROOT / "materials" / "system-guide" / "manifest.json").read_text(encoding="utf-8"))
    return manifest["identity"]


def _gated_documents() -> dict[str, str]:
    """Small guide with enough distinct docs that exact questions clear the local gate."""
    documents = {
        "算法学习与Hot100.md": (
            "---\ntitle: 算法学习与Hot100\nmodule: 算法学习\nroutes: [\"#space/practice/hot100\"]\n---\n\n"
            "# 算法学习与Hot100\n\n## 功能名与作用\n\n算法学习提供力扣 Hot100 题库与代码练习。\n\n"
            "## 操作步骤\n\n1. 打开侧栏算法学习。\n2. 选择题目开始练习。\n\n"
            "## 涉及路由\n\n- 页面 #space/practice/hot100 与 #space/algorithms。\n"
        ),
        "错题本.md": (
            "---\ntitle: 错题本\nmodule: 题库练习\nroutes: [\"#space/review\"]\n---\n\n"
            "# 错题本\n\n## 功能名与作用\n\n错题本按资料、算法、考研三类归集错题，支持重练。\n\n"
            "## 操作步骤\n\n1. 打开侧栏错题本。\n2. 选择分类重练错题。\n\n"
            "## 涉及路由\n\n- 页面 #space/review。\n"
        ),
    }
    for index in range(10):
        documents[f"其他功能{index}.md"] = (
            f"---\ntitle: 其他功能{index}\nmodule: 其他\nroutes: [\"#space/overview\"]\n---\n\n"
            f"# 其他功能{index}\n\n## 功能名与作用\n\n其他功能{index}用于展示其他设置、页面说明与帮助信息，"
            "与主要题库无关。\n\n## 操作步骤\n\n1. 打开侧栏其他功能。\n2. 查看其他页面说明。\n\n"
            "## 涉及路由\n\n- 页面 #space/overview。\n"
        )
    return documents


def test_real_guide_r31_and_followup_skip_remote_embedding():
    identity = _manifest_identity()
    dimension = int(identity["dimension"])
    calls: list[str] = []

    async def slow_embed(text: str) -> list[float]:
        calls.append(text)
        await asyncio.sleep(.25)
        return [0.0] * dimension

    knowledge = GuideKnowledge(ROOT, identity=identity, embed_query=slow_embed)

    async def run():
        direct = await knowledge.search("算法练习在哪里", limit=5, gate_text="算法练习在哪里")
        history = [{"role": "user", "content": "错题本在哪里"}]
        followup = await knowledge.search(
            guide_query("那在哪里打开", history, "#space/practice"), limit=5,
            gate_text=gate_query("那在哪里打开", history))
        return direct, followup

    direct, followup = asyncio.run(run())
    assert calls == [], "clear guide questions must not call remote query embedding"
    assert direct.status == "ok" and direct.mode == "lexical"
    assert direct.warnings == []
    top = direct.top()
    assert top is not None and top["route"] == "#space/practice/hot100"
    assert any("算法" in (match.get("title", "") + match.get("excerpt", "")) for match in direct.matches)
    assert followup.status == "ok" and followup.mode == "lexical"
    assert any(match["route"] == "#space/review" for match in followup.matches[:3])


def test_local_lexical_gate_mock_latency_vs_embedding_path(tmp_path):
    _, knowledge = build_fake_index(tmp_path, documents=_gated_documents())
    calls: list[str] = []

    async def slow_embed(text: str) -> list[float]:
        calls.append(text)
        await asyncio.sleep(.25)
        return _fake_vector(text)

    knowledge.embed_query = slow_embed

    async def run():
        assert await knowledge.ensure_loaded()
        started = time.perf_counter()
        fast = await knowledge.search("算法练习在哪里", limit=5, gate_text="算法练习在哪里")
        fast_elapsed = time.perf_counter() - started
        fast_calls = list(calls)
        # Force the legacy vector path on the same index to compare mocked latency.
        knowledge.lexical_gate = False
        started = time.perf_counter()
        slow = await knowledge.search("算法练习在哪里", limit=5, gate_text="算法练习在哪里")
        slow_elapsed = time.perf_counter() - started
        return fast, fast_elapsed, fast_calls, slow, slow_elapsed

    fast, fast_elapsed, fast_calls, slow, slow_elapsed = asyncio.run(run())
    assert fast.status == "ok" and fast.mode == "lexical"
    assert fast.top()["route"] == "#space/practice/hot100"
    assert fast_calls == [], "local gate must skip the embed_query callable"
    assert len(calls) == 1, "the comparison path must make exactly one mocked embedding call"
    assert fast_elapsed < .2
    assert slow_elapsed >= .2
    assert slow_elapsed > fast_elapsed + .15
    assert slow.status == "ok"


def test_low_confidence_and_unknown_guide_queries_keep_safe_fallback(tmp_path):
    _, knowledge = build_fake_index(tmp_path)
    calls: list[str] = []

    async def fake_embed(text: str) -> list[float]:
        calls.append(text)
        return _fake_vector(text)

    knowledge.embed_query = fake_embed
    # The tiny index has too little lexical evidence for the gate -> legacy vector path.
    result = asyncio.run(knowledge.search("算法练习在哪里", limit=5, gate_text="算法练习在哪里"))
    assert result.status == "ok" and result.mode == "hybrid"
    assert len(calls) == 1

    calls.clear()
    missing = asyncio.run(knowledge.search("系统里有没有直播课功能", limit=5, gate_text="系统里有没有直播课功能"))
    assert missing.status == "not_found" and missing.matches == []
    assert calls == [], "an uncovered feature must not spend a remote embedding call"
    assert any("SYSTEM_GUIDE_NO_SUBSTANTIVE_COVERAGE" in warning for warning in missing.warnings)

    # The gate can be disabled by callers/tests without changing the vector path.
    calls.clear()
    knowledge.lexical_gate = False
    forced = asyncio.run(knowledge.search("错题本在哪里", limit=5, gate_text="错题本在哪里"))
    assert forced.status == "ok" and len(calls) == 1
