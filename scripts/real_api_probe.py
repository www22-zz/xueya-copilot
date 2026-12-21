"""Minimal real-endpoint probes for Xueya's configured text model (no secrets logged).

Usage: .venv\\Scripts\\python.exe scripts/real_api_probe.py <mode>
Modes are added incrementally by the real acceptance work; each invocation logs
request count, token usage and timing to docs/qa-auto-rag/evidence/.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
import time
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"

import httpx

from backend.xueya import auto_rag as A
from backend.xueya.common import AppError
from backend.xueya.config import load_config
from backend.xueya.platform import Platform
from backend.xueya.provider import DeepSeekProvider


def settings():
    config = load_config()
    provider = DeepSeekProvider(config)
    headers = {"Authorization": "Bearer " + config.api_key, "Content-Type": "application/json"}
    headers.update(provider.routing_headers())
    return config, headers


def raw_stream(body, *, timeout=60.0, keep_reasoning=False):
    config, headers = settings()
    started = time.perf_counter()
    first_delta = first_content = first_reasoning = first_tool_delta = None
    tool_delta_frames = 0
    tool_arg_fragments = []
    frames = []
    status = None
    error_body = ""
    content = ""
    reasoning = ""
    tool_calls = {}
    finish_reason = None
    usage = None
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        with client.stream("POST", config.base_url.rstrip("/") + "/chat/completions",
                           headers=headers, json=body, timeout=timeout) as response:
            status = response.status_code
            if response.status_code != 200:
                error_body = response.read().decode("utf-8", "replace")[:2000]
            else:
                data_lines = []

                def handle_frame(frame):
                    nonlocal first_delta, first_content, first_reasoning, first_tool_delta
                    nonlocal content, reasoning, finish_reason, usage
                    nonlocal tool_delta_frames
                    if frame == "[DONE]":
                        return
                    payload = json.loads(frame)
                    frames.append({"keys": list(payload.keys())})
                    if payload.get("usage"):
                        usage = payload["usage"]
                    choices = payload.get("choices") or []
                    if not choices:
                        return
                    choice = choices[0]
                    delta = choice.get("delta") or {}
                    now = time.perf_counter()
                    if delta and first_delta is None:
                        first_delta = (now - started) * 1000
                    if isinstance(delta.get("reasoning_content"), str) and delta["reasoning_content"]:
                        if first_reasoning is None:
                            first_reasoning = (now - started) * 1000
                        reasoning += delta["reasoning_content"]
                    if isinstance(delta.get("content"), str) and delta["content"]:
                        if first_content is None:
                            first_content = (now - started) * 1000
                        content += delta["content"]
                    if delta.get("tool_calls"):
                        tool_delta_frames += 1
                        if first_tool_delta is None:
                            first_tool_delta = (now - started) * 1000
                        for frag in delta["tool_calls"]:
                            tool_arg_fragments.append(len((frag.get("function") or {}).get("arguments") or ""))
                            idx = frag.get("index", 0)
                            row = tool_calls.setdefault(idx, {"id": "", "type": "", "name": "", "arguments": ""})
                            if frag.get("id") and not row["id"]:
                                row["id"] = frag["id"]
                            if frag.get("type") and not row["type"]:
                                row["type"] = frag["type"]
                            fn = frag.get("function") or {}
                            if isinstance(fn.get("name"), str) and fn["name"] and not row["name"]:
                                row["name"] = fn["name"]
                            if isinstance(fn.get("arguments"), str):
                                row["arguments"] += fn["arguments"]
                    if choice.get("finish_reason") is not None:
                        finish_reason = choice["finish_reason"]

                for line in response.iter_lines():
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                    elif not line and data_lines:
                        frame = "\n".join(data_lines)
                        data_lines.clear()
                        handle_frame(frame)
                if data_lines:
                    handle_frame("\n".join(data_lines))
    total = (time.perf_counter() - started) * 1000
    result = {
        "httpStatus": status,
        "errorBody": error_body,
        "elapsedMs": round(total, 2),
        "firstDeltaMs": round(first_delta, 2) if first_delta is not None else None,
        "firstContentMs": round(first_content, 2) if first_content is not None else None,
        "firstReasoningMs": round(first_reasoning, 2) if first_reasoning is not None else None,
        "firstToolDeltaMs": round(first_tool_delta, 2) if first_tool_delta is not None else None,
        "content": content,
        "reasoningChars": len(reasoning),
        "reasoningPreview": reasoning[:300],
        "finishReason": finish_reason,
        "usage": usage,
        "toolCalls": [tool_calls[i] for i in sorted(tool_calls)],
        "toolDeltaFrames": tool_delta_frames,
        "toolArgumentFragmentLengths": tool_arg_fragments,
        "frameCount": len(frames),
    }
    if keep_reasoning:
        result["_reasoningFull"] = reasoning
    return result


def probe_non_thinking_tools():
    config, _headers = settings()
    messages = A.auto_rag_messages("什么是快速排序？简单回答。")
    body = {
        "model": config.model,
        "messages": messages,
        "stream": True,
        "max_completion_tokens": 256,
        "stream_options": {"include_usage": True},
        "thinking": {"type": "disabled"},
        "tools": [A.SEARCH_TOOL],
        "tool_choice": "auto",
    }
    result = raw_stream(body)
    result.update({"probe": "non_thinking_tools_auto", "model": config.model,
                   "baseUrl": config.base_url})
    return result


def roundtrip(thinking, mode):
    config, _headers = settings()
    messages = A.auto_rag_messages(
        "请务必依据学涯当前课程资料回答：队列遵循什么原则？请先检索课程资料再回答，并引用来源。"
    )
    base = {
        "model": config.model,
        "stream": True,
        "stream_options": {"include_usage": True},
        "tools": [A.SEARCH_TOOL],
    }
    if thinking:
        base["thinking"] = {"type": "enabled"}
        base["max_completion_tokens"] = 1024
    else:
        base["thinking"] = {"type": "disabled"}
        base["max_completion_tokens"] = 400
    first_body = {**base, "messages": messages, "tool_choice": "auto"}
    first = raw_stream(first_body, timeout=90, keep_reasoning=thinking)
    reasoning = first.pop("_reasoningFull", "")
    result = {"probe": mode, "model": config.model, "baseUrl": config.base_url,
              "thinking": "enabled" if thinking else "disabled", "round1": first}
    calls = first.get("toolCalls") or []
    if first.get("httpStatus") != 200 or first.get("finishReason") != "tool_calls" or not calls:
        result["error"] = "round 1 did not produce a complete tool_calls terminal state"
        return result
    # Protocol history: assistant message with exact tool_calls (+ reasoning_content if emitted).
    wire_calls = [{"id": c["id"], "type": c.get("type") or "function",
                   "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
    assistant = {"role": "assistant", "content": first.get("content") or "", "tool_calls": wire_calls}
    if reasoning:
        assistant["reasoning_content"] = reasoning
    tool_result = {
        "status": "ok",
        "sources": [{
            "source_id": "chunk-real-synthetic-queue",
            "title": "合成课程资料：队列笔记",
            "excerpt": "队列遵循先进先出原则：队尾入队，队首出队；栈遵循后进先出原则。",
            "location": "第 1 页",
        }],
    }
    second_messages = list(messages) + [assistant] + [
        {"role": "tool", "tool_call_id": c["id"],
         "content": json.dumps(tool_result, ensure_ascii=False)} for c in calls
    ]
    second_body = {**base, "messages": second_messages, "tool_choice": "none"}
    second = raw_stream(second_body, timeout=90, keep_reasoning=thinking)
    second.pop("_reasoningFull", None)
    result["round2"] = second
    result["requestCount"] = 1 + sum(1 for k in ("round1", "round2") if k in result and result[k].get("httpStatus"))
    try:
        total_cost = 0.0
        for row in (first, second):
            usage = row.get("usage") or {}
            cost = ((usage.get("opencode") or {}).get("list_cost"))
            if isinstance(cost, (int, float)):
                total_cost += cost
        result["listCostUsdSum"] = round(total_cost, 8)
    except Exception:
        pass
    return result


def multi_turn():
    config, _headers = settings()
    base = {
        "model": config.model,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_completion_tokens": 256,
        "thinking": {"type": "disabled"},
        "tools": [A.SEARCH_TOOL],
        "tool_choice": "auto",
    }
    messages1 = A.auto_rag_messages("记住：我叫小明，正在准备数据结构考试。只回复“记住了”。")
    first = raw_stream({**base, "messages": messages1}, timeout=60)
    history = [
        {"role": "user", "content": "我叫小明，正在准备数据结构考试。"},
        {"role": "assistant", "content": "记住了。"},
        {"role": "user", "content": "我刚才说我在准备什么考试？请简短回答。"},
    ]
    messages2 = A.auto_rag_messages("我刚才说我在准备什么考试？请简短回答。", history=history[:-1])
    second = raw_stream({**base, "messages": messages2}, timeout=60)
    return {
        "probe": "multi_turn_context", "model": config.model, "baseUrl": config.base_url,
        "round1": first, "round2": second,
        "contextPreserved": "数据结构" in (second.get("content") or ""),
        "requestCount": 1 + (1 if second.get("httpStatus") else 0),
    }


def isolated_config(temp_dir):
    return replace(load_config(), data_dir=Path(temp_dir))


async def provider_tools():
    temp = tempfile.mkdtemp(prefix="xueya-real-provider-", dir=str(ROOT / ".tmp"))
    config = isolated_config(temp)
    platform = Platform(config.data_dir, config.api_slots, recover=False)
    result = {"probe": "provider_tools_roundtrip", "model": config.model,
              "baseUrl": config.base_url, "thinking": "disabled"}
    try:
        provider = DeepSeekProvider(config, platform)
        scope = platform.scope()
        messages = A.auto_rag_messages(
            "请务必依据学涯当前课程资料回答：队列遵循什么原则？请先检索课程资料再回答，并引用来源。"
        )
        started = time.perf_counter()
        events = []
        async with aclosing(provider.stream(
                messages, scope=scope, tools=[A.SEARCH_TOOL], tool_choice="auto",
                max_output_tokens=400, thinking={"type": "disabled"})) as stream:
            async for event in stream:
                events.append({"type": event.get("type"), "model": event.get("model"),
                               "textLen": len(event.get("text") or ""),
                               "toolCalls": event.get("toolCalls")})
        elapsed1 = (time.perf_counter() - started) * 1000
        tool_events = [event for event in events if event["type"] == "tool_calls"]
        result["round1"] = {
            "eventTypes": [event["type"] for event in events],
            "elapsedMs": round(elapsed1, 2),
            "toolCalls": tool_events[-1]["toolCalls"] if tool_events else None,
        }
        calls = tool_events[-1]["toolCalls"] if tool_events else []
        if not calls:
            result["error"] = "provider did not yield a tool_calls event"
            return result
        assistant = {
            "role": "assistant", "content": "", "tool_calls": [
                {"id": c["id"], "type": c["type"],
                 "function": {"name": c["function"]["name"], "arguments": c["function"]["arguments"]}}
                for c in calls
            ],
        }
        tool_result = {
            "status": "ok",
            "sources": [{
                "source_id": "chunk-real-synthetic-queue", "title": "合成课程资料：队列笔记",
                "excerpt": "队列遵循先进先出原则：队尾入队，队首出队；栈遵循后进先出原则。",
                "location": "第 1 页",
            }],
        }
        history = list(messages) + [assistant] + [
            {"role": "tool", "tool_call_id": c["id"], "content": json.dumps(tool_result, ensure_ascii=False)}
            for c in calls
        ]
        started = time.perf_counter()
        second_events = []
        async with aclosing(provider.stream(
                history, scope=scope, tools=[A.SEARCH_TOOL], tool_choice="none",
                max_output_tokens=400, thinking={"type": "disabled"})) as stream:
            async for event in stream:
                second_events.append(event)
        elapsed2 = (time.perf_counter() - started) * 1000
        content = "".join(event.get("text", "") for event in second_events if event.get("type") == "content")
        result["round2"] = {
            "eventTypes": [event.get("type") for event in second_events],
            "elapsedMs": round(elapsed2, 2),
            "content": content[:600],
            "unexpectedToolEvent": any(event.get("type") == "tool_calls" for event in second_events),
        }
        result["requestCount"] = 2
        result["ledger"] = platform.db.all(
            "SELECT status,usage_json,billing_status FROM invocations ORDER BY rowid")
        return result
    finally:
        await platform.close()
        shutil.rmtree(temp, ignore_errors=True)


async def provider_cancel():
    temp = tempfile.mkdtemp(prefix="xueya-real-cancel-", dir=str(ROOT / ".tmp"))
    config = isolated_config(temp)
    platform = Platform(config.data_dir, config.api_slots, recover=False)
    result = {"probe": "provider_real_cancellation", "model": config.model,
              "baseUrl": config.base_url}
    try:
        provider = DeepSeekProvider(config, platform)
        scope = platform.scope()
        messages = [{"role": "system", "content": "你是中文写作助手。直接输出正文。"},
                    {"role": "user", "content": "请写一段关于数据结构中队列的详细说明，至少500字。"}]
        got_content = asyncio.Event()
        seen = []
        started = time.perf_counter()

        async def consume():
            async with aclosing(provider.stream(
                    messages, scope=scope, max_output_tokens=600,
                    thinking={"type": "disabled"})) as stream:
                async for event in stream:
                    seen.append({"type": event.get("type"), "textLen": len(event.get("text") or "")})
                    if event.get("type") == "content":
                        got_content.set()
                        await asyncio.Event().wait()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(got_content.wait(), 60)
        first_content_ms = (time.perf_counter() - started) * 1000
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0.2)
        result.update({
            "firstContentMs": round(first_content_ms, 2),
            "events": seen,
            "cancelledLocally": task.cancelled(),
            "activeApiAfter": platform.resources.stats()["active"]["api"],
            "ledger": platform.db.all("SELECT status,usage_json,billing_status FROM invocations ORDER BY rowid"),
            "note": "Local cancellation releases client/provider resources; upstream stop is not observable from here and may still bill.",
        })
        return result
    finally:
        await platform.close()
        shutil.rmtree(temp, ignore_errors=True)


async def provider_length_error():
    temp = tempfile.mkdtemp(prefix="xueya-real-length-", dir=str(ROOT / ".tmp"))
    config = isolated_config(temp)
    platform = Platform(config.data_dir, config.api_slots, recover=False)
    result = {"probe": "provider_length_error", "model": config.model,
              "baseUrl": config.base_url}
    try:
        provider = DeepSeekProvider(config, platform)
        scope = platform.scope()
        messages = [{"role": "user", "content": "请详细解释快速排序的原理，至少300字。"}]
        code = None
        try:
            async with aclosing(provider.stream(
                    messages, scope=scope, max_output_tokens=16,
                    thinking={"type": "disabled"})) as stream:
                async for _event in stream:
                    pass
        except AppError as error:
            code = error.code
        result.update({
            "errorCode": code,
            "ledger": platform.db.all("SELECT status,usage_json,billing_status FROM invocations ORDER BY rowid"),
            "requestCount": 1,
        })
        return result
    finally:
        await platform.close()
        shutil.rmtree(temp, ignore_errors=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "non_thinking_tools"
    if mode == "non_thinking_tools":
        result = probe_non_thinking_tools()
    elif mode == "non_thinking_roundtrip":
        result = roundtrip(False, "non_thinking_roundtrip")
    elif mode == "thinking_direct":
        config, _headers = settings()
        messages = A.auto_rag_messages("什么是快速排序？简单回答。")
        result = raw_stream({
            "model": config.model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True}, "max_completion_tokens": 1024,
            "thinking": {"type": "enabled"}, "tools": [A.SEARCH_TOOL], "tool_choice": "auto",
        }, timeout=90)
        result.update({"probe": "thinking_direct", "model": config.model, "baseUrl": config.base_url})
    elif mode == "thinking_roundtrip":
        result = roundtrip(True, "thinking_roundtrip")
    elif mode == "multi_turn":
        result = multi_turn()
    elif mode == "tool_fragments":
        config, _headers = settings()
        messages = A.auto_rag_messages(
            "请务必依据学涯当前课程资料回答：队列遵循什么原则？请先检索课程资料再回答，并引用来源。"
        )
        result = raw_stream({
            "model": config.model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True}, "max_completion_tokens": 256,
            "thinking": {"type": "disabled"}, "tools": [A.SEARCH_TOOL], "tool_choice": "auto",
        }, timeout=90)
        result.update({"probe": "tool_fragments", "model": config.model, "baseUrl": config.base_url})
    elif mode == "provider_tools":
        result = asyncio.run(provider_tools())
    elif mode == "provider_cancel":
        result = asyncio.run(provider_cancel())
    elif mode == "provider_length":
        result = asyncio.run(provider_length_error())
    else:
        raise SystemExit("unknown mode: " + mode)
    out = EVIDENCE / f"real-{mode}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
