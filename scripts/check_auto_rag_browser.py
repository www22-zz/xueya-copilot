"""Isolated Playwright acceptance for opt-in auto-RAG (mock model, temp DB).

No paid API is called: the provider is a deterministic local fake, the RAG
service has no embedding provider, and all storage is a temp directory.
Run: .venv\\Scripts\\python.exe scripts/check_auto_rag_browser.py
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for key in ("DEEPSEEK_API_KEY", "RAG_EMBEDDING_API_KEY", "RAG_RERANK_API_KEY",
            "RAG_OCR_API_KEY", "TAVILY_API_KEY"):
    os.environ[key] = ""
os.environ["XUEYA_SHARED_EMBEDDING"] = "0"
pw_tmp = ROOT / ".tmp" / "playwright-auto"
pw_tmp.mkdir(parents=True, exist_ok=True)
for key in ("TEMP", "TMP", "TMPDIR"):
    os.environ[key] = str(pw_tmp)
tempfile.tempdir = str(pw_tmp)
sys.path.insert(0, str(ROOT))

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

from backend.xueya.app import create_app
from backend.xueya.common import Scope
from backend.xueya.config import Config
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService

EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"
EVIDENCE.mkdir(parents=True, exist_ok=True)


def seed_platform(data_dir: Path):
    platform = Platform(data_dir, api_slots=2, recover=False)
    workspace = {
        "version": 3, "activeId": "course-default",
        "courses": [
            {"id": "course-default", "name": "数据结构", "archived": False,
             "data": {"documents": [], "cards": [], "bank": [], "records": [], "messages": [], "sessions": [], "plan": []}},
            {"id": "course-2", "name": "算法专题", "archived": False,
             "data": {"documents": [], "cards": [], "bank": [], "records": [], "messages": [], "sessions": [], "plan": []}},
        ],
    }
    platform.repo.save_workspace("local-user", workspace, 0)
    scope = Scope(user_id="local-user", course_id="course-default")
    text = "队列遵循先进先出：队尾入队，队首出队。"
    doc_id, art_id, rev = "auto-queue-doc", "auto-queue-art", 1
    file_hash = hashlib.sha256(b"auto-queue-file").hexdigest()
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
                "activeArtifact": art_id, "embeddingIdentity": None, "kind": "md",
                "status": "已解析，可检索", "meta": "1 个原文片段", "chunks": [source]}
    platform.repo.put(scope, "artifact", art_id, artifact, 0)
    platform.repo.put(scope, "document", doc_id, document, 0)
    platform.repo.put(scope, "source", source_id, source, 0)
    platform.db.close()
    return source


class FakeAuto:
    """Deterministic native-tool model emulator; never touches the network."""

    def __init__(self, config):
        self.config = config
        self.supports_native_tools = True
        self.calls = []
        self.first_at = None
        self.finished_at = None
        self.cancelled = 0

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

    @staticmethod
    def _tool_event(query="队列遵循什么原则", call_id="call_browser"):
        return {
            "type": "tool_calls",
            "toolCalls": [{
                "id": call_id, "type": "function",
                "function": {"name": "search_course_knowledge",
                             "arguments": json.dumps({"query": query}, ensure_ascii=False)},
            }],
            "finishReason": "tool_calls", "model": "mock-auto-model",
        }

    async def stream(self, messages, **options):
        question = self._question(messages)
        has_tool = self._has_tool(messages)
        self.calls.append({"question": question, "hasTool": has_tool,
                           "toolChoice": options.get("tool_choice"),
                           "toolsPresent": bool(options.get("tools"))})
        self.first_at = None
        self.finished_at = None
        if "慢一点" in question:
            yield {"type": "content", "text": "慢回答开始", "model": "mock-auto-model"}
            self.first_at = time.perf_counter()
            try:
                await asyncio.sleep(30)
            finally:
                self.cancelled += 1
                self.finished_at = time.perf_counter()
            return
        if "混合" in question:
            if not has_tool:
                yield {"type": "content", "text": "草稿答案", "model": "mock-auto-model"}
                self.first_at = time.perf_counter()
                await asyncio.sleep(0.05)
                yield self._tool_event("队列遵循什么原则", "call_mix")
                self.finished_at = time.perf_counter()
                return
            yield {"type": "content", "text": "最终回答[1]。", "model": "mock-auto-model"}
            self.first_at = time.perf_counter()
            await asyncio.sleep(0.8)
            self.finished_at = time.perf_counter()
            return
        if "按课程资料" in question or "按资料" in question:
            if not has_tool:
                await asyncio.sleep(0.05)
                yield self._tool_event()
                self.finished_at = time.perf_counter()
                return
            yield {"type": "content", "text": "队列遵循先进先出[1]，也有人说[9]。", "model": "mock-auto-model"}
            self.first_at = time.perf_counter()
            await asyncio.sleep(0.8)
            self.finished_at = time.perf_counter()
            return
        yield {"type": "content", "text": "根据课程资料，冒泡排序", "model": "mock-auto-model"}
        self.first_at = time.perf_counter()
        await asyncio.sleep(0.8)
        yield {"type": "content", "text": "通过相邻元素比较与交换完成排序。", "model": "mock-auto-model"}
        self.finished_at = time.perf_counter()

    async def generate(self, messages, **options):
        return {"content": "这是本地模拟回答。", "model": "mock-auto-model"}


def main():
    temp = tempfile.mkdtemp(prefix="xueya-auto-browser-")
    out = {"checks": {}, "network": [], "pageErrors": {}}
    server = None
    thread = None
    try:
        source = seed_platform(Path(temp))
        counts = {"ragSearch": 0}

        def rag_factory(platform):
            rag = RagService(platform)
            original = rag.search

            async def counted(*args, **kwargs):
                counts["ragSearch"] += 1
                return await original(*args, **kwargs)

            rag.search = counted
            return rag

        config = Config(root=ROOT, data_dir=Path(temp), api_key="mock", model="mock-auto-model",
                        qa_auto_rag=True, retrieval_limit=4, require_local_token=False,
                        auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                        preserve_legacy_data=False, evidence_version_fastpath=False)
        fake = FakeAuto(config)
        app = create_app(config, provider=fake, start_jobs=False)
        app.state.rag_service_factory = rag_factory
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical",
                                               access_log=False, timeout_graceful_shutdown=2))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(300):
            if server.started:
                break
            time.sleep(0.03)
        assert server.started
        base = f"http://127.0.0.1:{port}"
        token = httpx.get(base + "/api/platform/bootstrap").json()["token"]
        username = "autouser"
        setup = httpx.post(base + "/api/account/setup", headers={"X-Xueya-Token": token},
                           json={"username": username, "password": "AutoTest123"}, timeout=20)
        assert setup.status_code == 200, setup.text
        cookie = setup.cookies.get("xueya_session")
        owner = "account-" + hashlib.sha256(username.encode()).hexdigest()[:40]
        con = sqlite3.connect(str(Path(temp) / "workspace.sqlite"), timeout=5)
        con.execute("UPDATE entities SET user_id=? WHERE user_id=?", (owner, "local-user"))
        con.execute("UPDATE courses SET user_id=? WHERE user_id=?", (owner, "local-user"))
        con.execute("UPDATE workspaces SET user_id=? WHERE user_id=?", (owner, "local-user"))
        con.execute("INSERT OR REPLACE INTO courses(user_id,id,name,archived,version) VALUES(?,?,?,?,?)",
                    (owner, "course-2", "算法专题", 0, 1))
        con.commit()
        con.close()

        with sync_playwright() as pw:
            chrome = os.environ.get("CHROME_PATH")
            kwargs = {"headless": True}
            if chrome:
                kwargs["executable_path"] = chrome
            elif Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists():
                kwargs["executable_path"] = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            browser = pw.chromium.launch(**kwargs)

            def new_page(viewport):
                ctx = browser.new_context(viewport=viewport)
                ctx.add_cookies([{"name": "xueya_session", "value": cookie, "url": base}])
                page = ctx.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("response", lambda response: out["network"].append({
                    "url": response.url.replace(base, ""),
                    "status": response.status,
                }) if "/api/agent/stream" in response.url or "/companion/" in response.url else None)
                return ctx, page, errors

            def wait_visible(page, selector, text, counter_before, limit=160):
                started = time.perf_counter()
                for _ in range(limit):
                    locator = page.locator(selector).last
                    current = locator.inner_text() if page.locator(selector).count() else ""
                    if text in current and fake.finished_at is None:
                        return {"elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                                "text": current[:160]}
                    time.sleep(0.025)
                return None

            def wait_finished(limit=200):
                for _ in range(limit):
                    if fake.finished_at is not None:
                        return True
                    time.sleep(0.025)
                return False

            def open_companion(target):
                panel = target.locator(".companion-panel")
                if panel.count() and panel.first.is_visible():
                    return
                visible_open = target.locator("[data-companion-open]:visible")
                if visible_open.count():
                    visible_open.first.evaluate("(el)=>el.click()")
                else:
                    target.locator("[data-companion-open]").last.evaluate("(el)=>el.click()")
                target.wait_for_selector(".companion-panel:not([hidden]) [data-companion-input]", timeout=5000)

            ctx, page, errors = new_page({"width": 1280, "height": 900})
            page.goto(base + "/")
            page.wait_for_function("() => window.XueyaPlatform && window.XueyaPlatform.available === true", timeout=15000)
            page.evaluate("location.hash='#space/ask'")
            page.wait_for_selector("#chatInput", timeout=12000)
            out["checks"]["desktop_ready"] = page.evaluate(
                "() => ({account:window.XueyaAccountId, ready:document.readyState})")

            # 1. Main direct: one call, zero RAG, incremental first visible.
            calls_before = len(fake.calls)
            search_before = counts["ragSearch"]
            page.locator("#chatInput").fill("什么是快速排序？")
            page.get_by_role("button", name="发送问题", exact=True).evaluate("(el)=>el.click()")
            main_direct_visible = wait_visible(page, ".ai-message", "冒泡排序", calls_before)
            assert wait_finished()
            page.wait_for_timeout(1200)
            main_direct_text = page.locator(".ai-message").last.inner_text()
            out["checks"]["main_direct"] = {
                "first_visible": main_direct_visible,
                "text": main_direct_text[:260],
                "model_calls": len(fake.calls) - calls_before,
                "rag_search": counts["ragSearch"] - search_before,
                "tool_choice": fake.calls[-1]["toolChoice"],
                "tools_present": fake.calls[-1]["toolsPresent"],
                "citation_chips": page.locator(".ai-message").last.locator(".citation-chip").count(),
            }

            # 2. Main tool: exactly 2 model calls, 1 RAG search, source/citation stripped correctly.
            calls_before = len(fake.calls)
            search_before = counts["ragSearch"]
            page.locator("#chatInput").fill("按课程资料说明队列原则")
            page.get_by_role("button", name="发送问题", exact=True).evaluate("(el)=>el.click()")
            main_tool_visible = wait_visible(page, ".ai-message", "队列遵循先进先出", calls_before)
            assert wait_finished()
            page.wait_for_timeout(1200)
            main_tool_text = page.locator(".ai-message").last.inner_text()
            out["checks"]["main_tool"] = {
                "first_visible": main_tool_visible,
                "text": main_tool_text[:300],
                "invalid_9_leaked": "[9]" in main_tool_text,
                "citation_chips": page.locator(".ai-message").last.locator(".citation-chip").count(),
                "source_title_visible": "队列笔记" in main_tool_text,
                "model_calls": len(fake.calls) - calls_before,
                "rag_search": counts["ragSearch"] - search_before,
                "tool_choice_second": fake.calls[-1]["toolChoice"],
            }

            # 3. Main mixed content + tool call: reset clears draft, final answer not duplicated.
            calls_before = len(fake.calls)
            page.locator("#chatInput").fill("混合问题：按资料说明队列")
            page.get_by_role("button", name="发送问题", exact=True).evaluate("(el)=>el.click()")
            assert wait_finished()
            page.wait_for_timeout(1200)
            mixed_text = page.locator(".ai-message").last.inner_text()
            out["checks"]["main_mixed"] = {
                "text": mixed_text[:260],
                "draft_leaked": "草稿答案" in mixed_text,
                "final_count": mixed_text.count("最终回答"),
                "model_calls": len(fake.calls) - calls_before,
            }

            # 4. Cancellation: UI stops and the fake provider observes cancellation.
            fake.cancelled = 0
            page.locator("#chatInput").fill("慢一点说明队列")
            page.get_by_role("button", name="发送问题", exact=True).evaluate("(el)=>el.click()")
            page.wait_for_timeout(400)
            stop = page.get_by_role("button", name="停止生成", exact=True)
            out["checks"]["cancel"] = {"button_count": stop.count()}
            if stop.count():
                stop.first.evaluate("(el)=>el.click()")
                page.wait_for_timeout(1500)
                out["checks"]["cancel"].update({
                    "provider_cancelled": fake.cancelled,
                    "ui": page.locator(".ai-message").last.inner_text()[-120:],
                })

            # 6. Legacy JSON companion route with the flag on.
            legacy = page.evaluate("""async()=>{const t=window.XueyaPlatform.token;
                const r=await fetch('/api/learning/space/companion/chat',{method:'POST',
                  headers:{'Content-Type':'application/json','X-Xueya-Token':t},
                  body:JSON.stringify({question:'按课程资料说明队列原则',courseId:'course-default'})});
                return {status:r.status,body:await r.json()};}""")
            out["checks"]["legacy_json"] = {
                "status": legacy.get("status"), "ok": (legacy.get("body") or {}).get("ok"),
                "engine": ((legacy.get("body") or {}).get("reply") or {}).get("engine"),
                "sources": len(((legacy.get("body") or {}).get("reply") or {}).get("sources") or []),
            }

            # 7. Companion (Xiaoya) direct + tool + mixed reset.
            open_companion(page)
            calls_before = len(fake.calls)
            search_before = counts["ragSearch"]
            page.locator("[data-companion-input]").fill("请用一句话解释冒泡排序")
            page.locator("[data-companion-send]").evaluate("(el)=>el.click()")
            comp_direct_visible = wait_visible(page, ".companion-message.is-assistant", "冒泡排序", calls_before)
            assert wait_finished()
            page.wait_for_timeout(1000)
            comp_direct_text = page.locator(".companion-message.is-assistant").last.inner_text()
            out["checks"]["companion_direct"] = {
                "first_visible": comp_direct_visible, "text": comp_direct_text[:260],
                "model_calls": len(fake.calls) - calls_before,
                "rag_search": counts["ragSearch"] - search_before,
            }

            calls_before = len(fake.calls)
            search_before = counts["ragSearch"]
            page.locator("[data-companion-input]").fill("按课程资料说明队列原则")
            page.locator("[data-companion-send]").evaluate("(el)=>el.click()")
            comp_tool_visible = wait_visible(page, ".companion-message.is-assistant", "队列遵循先进先出", calls_before)
            assert wait_finished()
            page.wait_for_timeout(1000)
            comp_tool_text = page.locator(".companion-message.is-assistant").last.inner_text()
            source_buttons = page.locator(".companion-message.is-assistant").last.locator("[data-companion-source]")
            source_label = source_buttons.first.text_content() if source_buttons.count() else ""
            out["checks"]["companion_tool"] = {
                "first_visible": comp_tool_visible, "text": comp_tool_text[:300],
                "source_title_visible": "队列笔记" in (source_label or ""),
                "invalid_9_leaked": "[9]" in comp_tool_text,
                "source_rows": page.locator(".companion-message.is-assistant").last.locator("[data-companion-source]").count(),
                "model_calls": len(fake.calls) - calls_before,
                "rag_search": counts["ragSearch"] - search_before,
            }

            calls_before = len(fake.calls)
            page.locator("[data-companion-input]").fill("混合问题：按资料说明队列")
            page.locator("[data-companion-send]").evaluate("(el)=>el.click()")
            assert wait_finished()
            page.wait_for_timeout(1000)
            comp_mixed_text = page.locator(".companion-message.is-assistant").last.inner_text()
            out["checks"]["companion_mixed"] = {
                "text": comp_mixed_text[:260],
                "draft_leaked": "草稿答案" in comp_mixed_text,
                "final_count": comp_mixed_text.count("最终回答"),
                "model_calls": len(fake.calls) - calls_before,
            }

            # 5. Course switch through the existing manage-courses dialog.
            try:
                page.locator("[data-manage-courses]").evaluate("(el)=>el.click()")
                page.wait_for_selector("#workspaceDialog[open]", timeout=5000)
                page.locator('#workspaceDialog input[name="name"]').fill("算法专题浏览器")
                page.locator('#workspaceDialog button[type="submit"]').evaluate("(el)=>el.click()")
                page.wait_for_timeout(800)
                created = page.locator("#workspaceDialog[open]").count() == 0
                page.locator("[data-manage-courses]").evaluate("(el)=>el.click()")
                page.wait_for_selector("#workspaceDialog[open]", timeout=5000)
                dialog_text = page.locator("#workspaceDialog").inner_text()
                page.wait_for_selector('[data-select-course="course-default"]', timeout=5000)
                page.locator('[data-select-course="course-default"]').evaluate("(el)=>el.click()")
                page.wait_for_timeout(500)
                out["checks"]["course_switch"] = {
                    "created_and_switched": created and "算法专题浏览器" in dialog_text,
                    "switched_back": page.locator("#workspaceDialog").count() == 0 or page.locator("#workspaceDialog[open]").count() == 0,
                    "chat_visible": page.locator("#chatInput").is_visible(),
                }
            except Exception as error:
                dialog_text = page.locator("#workspaceDialog").inner_text()[:400] if page.locator("#workspaceDialog").count() else ""
                out["checks"]["course_switch"] = {
                    "error": str(error)[:240], "dialog_text": dialog_text,
                    "owner": page.evaluate("()=>({owner:window.XueyaDataOwner,account:window.XueyaAccountId})"),
                }
            page.screenshot(path=str(EVIDENCE / "browser-desktop.png"), full_page=True)
            out["pageErrors"]["desktop"] = errors
            ctx.close()

            # 8. Mobile: main + companion inputs visible and companion streams incrementally.
            mctx, mobile, merrors = new_page({"width": 390, "height": 844})
            mobile.goto(base + "/")
            mobile.wait_for_function("() => window.XueyaPlatform && window.XueyaPlatform.available === true", timeout=15000)
            mobile.evaluate("location.hash='#space/ask'")
            mobile.wait_for_selector("#chatInput", timeout=12000)
            open_companion(mobile)
            calls_before = len(fake.calls)
            mobile.locator("[data-companion-input]").fill("请用一句话解释冒泡排序")
            mobile.locator("[data-companion-send]").evaluate("(el)=>el.click()")
            mobile_visible = wait_visible(mobile, ".companion-message.is-assistant", "冒泡排序", calls_before)
            assert wait_finished()
            mobile.wait_for_timeout(800)
            out["checks"]["mobile"] = {
                "chat_input_visible": mobile.locator("#chatInput").is_visible(),
                "companion_input_visible": mobile.locator("[data-companion-input]").is_visible(),
                "companion_first_visible": mobile_visible,
                "companion_text": mobile.locator(".companion-message.is-assistant").last.inner_text()[:200],
                "errors": merrors,
            }
            mobile.screenshot(path=str(EVIDENCE / "browser-mobile.png"), full_page=True)
            out["pageErrors"]["mobile"] = merrors
            mctx.close()
            browser.close()

        ok = all([
            out["checks"]["main_direct"]["first_visible"] is not None,
            out["checks"]["main_direct"]["model_calls"] == 1,
            out["checks"]["main_direct"]["rag_search"] == 0,
            out["checks"]["main_direct"]["citation_chips"] == 0,
            out["checks"]["main_tool"]["first_visible"] is not None,
            out["checks"]["main_tool"]["model_calls"] == 2,
            out["checks"]["main_tool"]["rag_search"] == 1,
            not out["checks"]["main_tool"]["invalid_9_leaked"],
            out["checks"]["main_tool"]["citation_chips"] >= 1,
            out["checks"]["main_tool"]["source_title_visible"],
            not out["checks"]["main_mixed"]["draft_leaked"],
            out["checks"]["main_mixed"]["final_count"] == 1,
            out["checks"].get("cancel", {}).get("provider_cancelled", 0) >= 1,
            out["checks"].get("course_switch", {}).get("created_and_switched") is True,
            out["checks"].get("course_switch", {}).get("switched_back") is True,
            out["checks"]["legacy_json"]["ok"] is True and out["checks"]["legacy_json"]["sources"] >= 1,
            out["checks"]["companion_direct"]["first_visible"] is not None,
            out["checks"]["companion_direct"]["model_calls"] == 1,
            out["checks"]["companion_direct"]["rag_search"] == 0,
            out["checks"]["companion_tool"]["first_visible"] is not None,
            out["checks"]["companion_tool"]["model_calls"] == 2,
            out["checks"]["companion_tool"]["rag_search"] == 1,
            out["checks"]["companion_tool"]["source_title_visible"],
            not out["checks"]["companion_tool"]["invalid_9_leaked"],
            out["checks"]["companion_tool"]["source_rows"] >= 1,
            not out["checks"]["companion_mixed"]["draft_leaked"],
            out["checks"]["companion_mixed"]["final_count"] == 1,
            out["checks"]["mobile"]["chat_input_visible"],
            out["checks"]["mobile"]["companion_input_visible"],
            out["checks"]["mobile"]["companion_first_visible"] is not None,
            not out["pageErrors"]["desktop"] and not out["pageErrors"]["mobile"],
        ])
        out["ragSearchTotal"] = counts["ragSearch"]
        out["modelCalls"] = len(fake.calls)
        out["ok"] = bool(ok)
        (EVIDENCE / "browser-acceptance.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(out, ensure_ascii=False))
        server.should_exit = True
        thread.join(5)
        if not ok:
            raise SystemExit(2)
    finally:
        if server is not None and not server.should_exit:
            server.should_exit = True
        if thread is not None and thread.is_alive():
            thread.join(5)
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    main()
