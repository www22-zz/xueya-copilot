"""True incremental SSE event generator for the Xiaoya companion.

General chat forwards provider deltas immediately; system-guide answers remain
buffered until guide matching and citation cleaning are final.
"""
from __future__ import annotations

import asyncio
import httpx
from contextlib import aclosing

from .common import AppError, require


def unavailable_reply(code, notices):
    reason = code if code in ("AI_TIMEOUT", "API_BUSY", "AI_EMPTY", "AI_UNAVAILABLE",
                              "AI_CONNECTION_FAILED", "AI_GENERATION_FAILED",
                              "AI_OUTPUT_BUDGET_EXCEEDED", "AI_INVALID_RESPONSE") else "AI_UNAVAILABLE"
    return {
        "status": "unavailable", "route": "general", "engine": "general-unavailable",
        "answer": "通用问答服务暂时不可用。你也可以问我系统功能在哪里，例如「算法练习在哪里」，我会用系统使用指南给出入口和步骤。",
        "answerStatus": "unavailable", "reason": reason, "sources": [], "links": [],
        "confidence": None, "modelUsed": None, "warnings": ["GENERAL_CHAT_UNAVAILABLE"],
        "notices": notices, "deepThinkApplied": "disabled", "sourcePolicy": "augmented",
    }


async def companion_stream_events(app, question, history, course_id, *, page=None, deep_think=False):
    from . import companion_api as C
    Q = C.Q
    system_question = C.is_system_question(question, history=history, page=page)
    if system_question:
        yield {"type": "workflow", "stage": "guide", "status": "running", "label": "正在检索系统指南"}
        reply = await C._system_reply(app, question, history, course_id, page=page, deep_think=deep_think)
        yield {"type": "workflow", "stage": "guide", "status": "completed", "label": "系统指南检索完成"}
        if reply.get("answer"):
            yield {"type": "content", "text": reply["answer"]}
        yield {"type": "done", "ok": True, "reply": reply}
        return
    provider = C._provider(app)
    notices = []
    if provider is None:
        yield {"type": "done", "ok": True, "reply": unavailable_reply("AI_UNAVAILABLE", notices)}
        return
    config = getattr(provider, "config", None)
    if companion_auto_eligible(app, provider):
        async with aclosing(companion_auto_events(app, question, history, course_id,
                                                  page=page, deep_think=deep_think)) as events:
            async for event in events:
                yield event
        return
    answer = ""
    model_used = C._model_name(provider)
    try:
        options, applied, notice = Q.thinking_options({"deepThink": bool(deep_think), "mode": "ask"}, config)
        if notice:
            notices.append(notice)
        max_tokens = min(int(getattr(config, "max_output_tokens", 4096) or 4096), 4096)
        yield {"type": "workflow", "stage": "generate", "status": "running", "label": "正在生成回答"}
        async with aclosing(provider.stream(C._general_messages(question, history), scope=C._scope(app, course_id),
                                            timeout=45, max_output_tokens=max_tokens, **options)) as events:
            async for event in events:
                kind = event.get("type")
                if kind == "content" and isinstance(event.get("text"), str):
                    answer += event["text"]
                    if event.get("model"):
                        model_used = event["model"]
                    yield {"type": "content", "text": event["text"], "model": model_used}
                elif kind == "reasoning" and isinstance(event.get("text"), str):
                    yield {"type": "reasoning", "text": event["text"], "model": model_used}
                elif event.get("model"):
                    model_used = event["model"]
        cleaned, _cited = Q.sanitize_citations(answer.strip(), 0)
        require(0 < len(cleaned) <= C.MAX_ANSWER, "AI_EMPTY")
        reply = {
            "status": "ok", "route": "general", "engine": "general-chat",
            "answer": cleaned[:C.MAX_ANSWER], "answerStatus": "answered", "sources": [], "links": [],
            "confidence": None, "modelUsed": model_used, "warnings": [], "notices": notices,
            "deepThinkApplied": applied, "sourcePolicy": "augmented",
        }
        yield {"type": "done", "ok": True, "reply": reply}
    except asyncio.CancelledError:
        raise
    except Exception as error:
        code = getattr(error, "code", None)
        if answer:
            yield {"type": "error", "error": code or "AI_GENERATION_FAILED", "partial": True}
            return
        yield {"type": "done", "ok": True, "reply": unavailable_reply(code, notices)}


def companion_auto_eligible(app, provider) -> bool:
    config = getattr(provider, "config", None)
    return bool(
        provider is not None and config is not None
        and getattr(config, "qa_auto_rag", False)
        and getattr(provider, "supports_native_tools", False)
        and getattr(app.state, "platform", None) is not None
        and getattr(app.state, "rag", None) is not None
        and getattr(app.state, "agent", None) is not None
    )


async def companion_auto_events(app, question, history, course_id, *, page=None, deep_think=False):
    """Opt-in auto-RAG turn for Xiaoya general questions (plain text SSE contract)."""
    from . import companion_api as C
    from . import auto_rag as A
    from . import qa_policy as Q
    from .rag_scope_adapter import public_api_value

    provider = C._provider(app)
    agent = app.state.agent
    platform = app.state.platform
    config = provider.config
    scope = C._scope(app, course_id)
    model_used = C._model_name(provider)
    notices = []
    options, applied, notice = Q.thinking_options({"deepThink": bool(deep_think), "mode": "ask"}, config)
    if notice:
        notices.append(notice)
    max_tokens = min(int(getattr(config, "max_output_tokens", 4096) or 4096), 4096)
    messages = A.auto_rag_messages(question, history, page=page, companion=True, scope_kind="default")

    def make_reply(answer, sources, *, engine, answer_status="answered", reason=None,
                   auto_route="direct", tool_count=0, retrieval_status="not_requested",
                   source_count=0, failure=None):
        projected = []
        if sources:
            try:
                value = public_api_value(platform, list(sources), course_id, strict_sources=True)
                projected = value if isinstance(value, list) else []
            except Exception:
                projected = []
        reply = {
            "status": "ok" if answer_status == "answered" else "unavailable",
            "route": "general", "engine": engine, "answer": str(answer)[:C.MAX_ANSWER],
            "answerStatus": answer_status, "sources": projected, "links": [],
            "confidence": None, "modelUsed": model_used, "warnings": [],
            "notices": notices, "deepThinkApplied": applied, "sourcePolicy": "augmented",
            "autoRag": {"enabled": True, "route": auto_route, "toolCalls": tool_count,
                        "retrievalStatus": retrieval_status, "sourceCount": source_count,
                        **({"failure": failure} if failure else {})},
        }
        if reason:
            reply["reason"] = str(reason)[:80]
        return reply

    def failure_reply(code, *, auto_route="direct", tool_count=0, retrieval_status="not_requested"):
        reply = dict(unavailable_reply(code, notices))
        reply["autoRag"] = {"enabled": True, "route": auto_route, "toolCalls": tool_count,
                            "retrievalStatus": retrieval_status, "sourceCount": 0,
                            **({"failure": str(code)[:80]} if code else {})}
        return reply

    def code_of(error):
        return getattr(error, "code", None) or (
            "AI_TIMEOUT" if isinstance(error, (TimeoutError, httpx.TimeoutException))
            else "AI_CONNECTION_FAILED" if isinstance(error, httpx.TransportError)
            else "AI_GENERATION_FAILED")

    yield {"type": "workflow", "stage": "generate", "status": "running", "label": "正在理解问题并生成回答"}
    raw_first, reasoning, tool_payload = "", "", None
    try:
        async with aclosing(provider.stream(messages, scope=scope, timeout=45, max_output_tokens=max_tokens,
                                            tools=[A.SEARCH_TOOL], tool_choice="auto", **options)) as events:
            async for event in events:
                kind = event.get("type")
                if kind == "reasoning" and isinstance(event.get("text"), str):
                    reasoning += event["text"]
                    yield {"type": "reasoning", "text": event["text"], "model": model_used}
                elif kind == "content" and isinstance(event.get("text"), str):
                    if event.get("model"):
                        model_used = event["model"]
                    raw_first += event["text"]
                    if raw_first:
                        yield {"type": "content", "text": event["text"], "model": model_used}
                elif kind == "tool_calls":
                    tool_payload = event.get("toolCalls")
                elif event.get("model"):
                    model_used = event["model"]
    except asyncio.CancelledError:
        raise
    except Exception as error:
        code = code_of(error)
        if raw_first.strip():
            yield {"type": "error", "error": code, "partial": True}
            return
        yield {"type": "done", "ok": True, "reply": failure_reply(code)}
        return

    if tool_payload is None:
        cleaned, _cited = Q.sanitize_citations(raw_first.strip(), 0)
        if not cleaned:
            yield {"type": "done", "ok": True, "reply": failure_reply("AI_EMPTY")}
            return
        yield {"type": "done", "ok": True, "reply": make_reply(
            cleaned, [], engine="general-chat", auto_route="direct")}
        return

    if raw_first:
        yield {"type": "workflow", "stage": "route", "status": "running",
               "label": "正在查找课程资料", "resetAnswer": True}
    response_text = ""
    plan = A.plan_tool_calls(tool_payload)
    tool_count = len(plan.get("decisions") or [])
    if plan["fatal"]:
        reply = failure_reply(plan["fatal"], auto_route="tool", tool_count=tool_count,
                              retrieval_status="rejected")
        reply["answer"] = "模型返回了无法安全执行的工具调用，本轮未检索课程资料；没有自动重试。"
        yield {"type": "done", "ok": True, "reply": reply}
        return
    primary = next(decision for decision in plan["decisions"] if decision["query"] is not None)
    try:
        library = list(agent.current_library(scope))
    except Exception:
        library = []
    request = {
        "question": question, "history": history, "mode": "ask", "sourcePolicy": "augmented",
        "scopeKind": "default", "_scopeLibrary": library, "_scopeDocumentIds": None,
        "_allowedSourceIds": None, "_previousSourceIds": [],
    }
    yield {"type": "workflow", "stage": "retrieve", "status": "running", "label": "正在查找课程资料"}
    try:
        retrieval = await agent._retrieve_full(request, {"library": library}, scope,
                                               query=primary["query"], include_previous=False)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        retrieval = {"sources": [], "status": "error", "warnings": [], "conflicts": [],
                     "error": getattr(error, "code", None) or type(error).__name__}
    evidence = list(retrieval.get("sources") or [])[:A.MAX_TOOL_RESULT_SOURCES]
    if evidence and not agent.evidence_current(scope, evidence):
        reply = failure_reply("STALE_EVIDENCE", auto_route="tool", tool_count=tool_count,
                              retrieval_status="stale")
        reply["answer"] = "资料已更新或移除，请重新选择有效资料后再提问。"
        yield {"type": "done", "ok": True, "reply": reply}
        return
    if retrieval.get("error") and not evidence:
        tool_result = {"status": "error", "reason": str(retrieval["error"])[:80], "sources": []}
        notices.append({"code": "AUTO_RAG_RETRIEVAL_ERROR",
                        "message": "课程资料检索未成功，本轮未使用课程引用；回答仅依据通用知识或说明缺少依据。"})
        yield {"type": "workflow", "stage": "retrieve", "status": "degraded", "label": "课程资料检索未成功"}
    else:
        tool_result = A.format_tool_result(evidence)
        yield {"type": "workflow", "stage": "retrieve", "status": "completed",
               "label": ("找到 %d 个相关原文片段" % len(tool_result["sources"]))
               if tool_result["status"] == "ok" else "当前资料中没有找到足够依据"}
    retrieved_sources = evidence if tool_result["status"] == "ok" else []
    snapshot = agent.evidence_snapshot(scope, retrieved_sources) if retrieved_sources else None
    evidence_guard = None
    if retrieved_sources:
        try:
            from .corpus_cache import EvidenceVersionGuard
            evidence_guard = EvidenceVersionGuard(platform, scope, retrieved_sources)
        except Exception:
            evidence_guard = None
    second_messages = list(messages)
    second_messages.append(A.assistant_tool_message(raw_first, tool_payload, reasoning_content=reasoning))
    for decision in plan["decisions"]:
        content = tool_result if decision["query"] is not None else decision["rejection"]
        second_messages.append(A.tool_result_message(decision["call"]["id"], content))
    yield {"type": "workflow", "stage": "generate", "status": "running", "label": "正在结合资料组织回答"}
    try:
        async with aclosing(provider.stream(second_messages, scope=scope, timeout=45, max_output_tokens=max_tokens,
                                            tools=[A.SEARCH_TOOL], tool_choice="none", **options)) as events:
            async for event in events:
                kind = event.get("type")
                if kind == "tool_calls":
                    raise AppError("AI_UNEXPECTED_TOOL_CALL")
                if kind == "reasoning" and isinstance(event.get("text"), str):
                    yield {"type": "reasoning", "text": event["text"], "model": model_used}
                elif kind == "content" and isinstance(event.get("text"), str):
                    if event.get("model"):
                        model_used = event["model"]
                    response_text += event["text"]
                    if retrieved_sources:
                        if evidence_guard is not None and evidence_guard.current():
                            pass
                        elif not agent.evidence_current(scope, retrieved_sources, snapshot):
                            raise AppError("STALE_EVIDENCE")
                        elif evidence_guard is not None:
                            evidence_guard.refresh()
                    if response_text:
                        yield {"type": "content", "text": event["text"], "model": model_used}
                elif event.get("model"):
                    model_used = event["model"]
    except asyncio.CancelledError:
        raise
    except Exception as error:
        code = code_of(error)
        if retrieved_sources and (getattr(error, "code", None) == "STALE_EVIDENCE"
                                  or not agent.evidence_current(scope, retrieved_sources, snapshot)):
            reply = failure_reply("STALE_EVIDENCE", auto_route="tool", tool_count=tool_count,
                                  retrieval_status="stale")
            reply["answer"] = "资料在生成过程中发生变化，已停止生成并撤回本轮正文与引用。请重新选择或确认有效资料后再提问。"
            yield {"type": "done", "ok": True, "reply": reply}
            return
        if response_text.strip():
            yield {"type": "error", "error": code, "partial": True}
            return
        yield {"type": "done", "ok": True, "reply": failure_reply(
            code, auto_route="tool", tool_count=tool_count, retrieval_status=tool_result["status"])}
        return
    cleaned, cited = Q.sanitize_citations(response_text.strip(), len(retrieved_sources), compact=True)
    if not cleaned:
        yield {"type": "done", "ok": True, "reply": failure_reply(
            "AI_EMPTY", auto_route="tool", tool_count=tool_count, retrieval_status=tool_result["status"])}
        return
    cited_sources = [retrieved_sources[i - 1] for i in sorted(cited) if 1 <= i <= len(retrieved_sources)]
    if cited_sources:
        engine = "augmented-rag"
    else:
        engine = "augmented-rag" if retrieved_sources else "general-chat"
    yield {"type": "done", "ok": True, "reply": make_reply(
        cleaned, cited_sources, engine=engine, auto_route="tool", tool_count=tool_count,
        retrieval_status=tool_result["status"], source_count=len(cited_sources))}
