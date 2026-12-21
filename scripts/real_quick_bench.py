"""Small parallel real-API A/B/C benchmark (isolated temp DB; no paid retries)."""
from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"

from real_api_probe import raw_stream, settings
from real_app_eval import RealApp

QUESTIONS = [
    ("generic", "什么是快速排序？请用两句话回答。"),
    ("material", "请务必依据学涯当前课程资料回答：队列遵循什么原则？请引用原文。"),
]


def app_bench(mode):
    flag = mode == "on"
    out = {"mode": mode, "cases": []}
    with RealApp(auto_rag=flag, label="bench-" + mode) as h:
        out["bootstrapMs"] = h.bootstrap_ms
        out["corpus"] = h.corpus_summary()
        # Second app instances use the same default config; record it.
        out["embeddingQueryCache"] = bool(getattr(h.app.state.rag.embedding, "query_cache", None))
        for label, question in QUESTIONS:
            first = h.ask(question)
            row = {"label": label, "question": question, "cold": summarize(first)}
            if label == "material":
                warm = h.ask(question, history=[{"role": "user", "content": question}])
                row["warmRepeat"] = summarize(warm)
            out["cases"].append(row)
    path = EVIDENCE / f"real-bench-{mode}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False)[:2500])


def summarize(result):
    r = result["response"]
    t = r.get("timings") or {}
    return {
        "httpStatus": result["httpStatus"], "elapsedMs": result["elapsedMs"],
        "answerStatus": r.get("answerStatus"), "engine": r.get("engine"),
        "route": t.get("route"), "modelCalls": t.get("modelCalls"),
        "ragCalls": t.get("ragCalls"), "embeddingCalls": t.get("embeddingCalls"),
        "queryCacheHits": t.get("queryCacheHits"), "firstContentMs": t.get("firstContentMs"),
        "totalMs": t.get("totalMs"), "decisionMs": t.get("decisionMs"),
        "embeddingMs": result["embeddingMs"], "ragSearchMs": result["ragSearchMs"],
        "sources": len(r.get("sources") or []),
        "promptTokens": t.get("promptTokens"), "outputTokens": t.get("outputTokens"),
        "answer": (r.get("answer") or "")[:400],
    }


def baseline_c():
    out = {"mode": "c", "cases": []}
    config, _ = settings()
    for label, question in QUESTIONS:
        body = {
            "model": config.model,
            "messages": [
                {"role": "system", "content": "你是学涯 Copilot，直接、准确地回答学生问题。"},
                {"role": "user", "content": question},
            ],
            "stream": True, "stream_options": {"include_usage": True},
            "max_completion_tokens": 512, "thinking": {"type": "disabled"},
        }
        result = raw_stream(body, timeout=90)
        out["cases"].append({"label": label, "question": question, "result": result})
    path = EVIDENCE / "real-bench-c.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False)[:2500])


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "on"
    if mode in ("on", "off"):
        app_bench(mode)
    elif mode == "c":
        baseline_c()
    else:
        raise SystemExit("unknown mode")
