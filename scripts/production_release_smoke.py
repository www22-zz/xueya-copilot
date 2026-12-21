"""Production post-release real-browser smoke test for Xueya.

This script is intentionally opt-in and points at an already-running production
site. It never starts an isolated server and never modifies production config,
database files, accounts or workspace data from the browser: Playwright route
guards block platform/learning writes and suggestions by default. Only the
normal Q&A endpoints are allowed to reach the production service, and those
Q&A calls may incur real paid model usage. There is no automatic retry.

Read-only probe (no AI questions, no paid model calls):
  .venv/Scripts/python.exe scripts/production_release_smoke.py --check-only

Full smoke (sends real questions; requires explicit --yes):
  .venv/Scripts/python.exe scripts/production_release_smoke.py --yes \\
      --base-url http://127.0.0.1:4173 \\
      --username xueya-team --password-file .tmp/production-password.txt

Notes:
- The production app requires loopback access for /api/platform/* and account
  endpoints (see backend/xueya/app.py and backend/xueya/account.py). The local
  app token is generated per process and normally obtained by the browser from
  GET /api/platform/bootstrap. --token/--token-file are optional direct-probe
  overrides; the token is never printed or written to evidence.
- If an account is configured, pass --username and --password-file (or
  XUEYA_SMOKE_PASSWORD / XUEYA_SMOKE_USERNAME). Passwords are never printed or
  written to evidence. If no account is configured, no login is needed.
- Windows TEMP/TMP/TMPDIR are pointed at workspace .tmp/real-temp.
- Default evidence: docs/qa-auto-rag/evidence/production-release-smoke.json
  (check-only: docs/qa-auto-rag/evidence/production-release-smoke-check.json).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
EVIDENCE = ROOT / "docs" / "qa-auto-rag" / "evidence"
LOCAL_TMP = ROOT / ".tmp" / "real-temp"
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import httpx  # noqa: E402 - after sys.path setup

DEFAULT_BASE_URL = "http://127.0.0.1:4173"
MAIN_DIRECT_QUESTION = "什么是快速排序？请用一句话回答。"
MAIN_MATERIAL_QUESTION = "当前课程资料里怎么讲哈希冲突"
MAIN_STACK_QUESTION = "引用原文说明栈的后进先出"
COMPANION_DIRECT_QUESTION = "用一句话解释为什么天空是蓝色的"
COMPANION_GUIDE_QUESTION = "算法练习在哪里"
CANCEL_QUESTION = "请写一篇关于坚持学习的短文，至少800字，直接输出正文。"

STREAM_PATHS = {
    "/api/agent/stream",
    "/api/ai/stream",
    "/api/learning/space/companion/stream",
    "/api/learning/space/companion/chat",
}
MAIN_STREAM_PATHS = {"/api/agent/stream", "/api/ai/stream"}
COMPANION_STREAM_PATHS = {"/api/learning/space/companion/stream", "/api/learning/space/companion/chat"}
READ_ONLY_CHAT_HOOKS = {"/api/learning/space/chat/plan", "/api/learning/space/chat/quiz"}

ESTIMATE_NOTE = (
    "Estimated paid usage with default guards: ~8 text calls (main direct 1, main "
    "material 2, stack/queue 2, companion direct 1, companion guide 1, cancel 1), "
    "~2 RAG searches and ~1-2 query embeddings; model-decided optional tool calls "
    "can add 1 text + 1 RAG + 1 embedding each. /api/agent/suggestions are blocked "
    "by default (allow with --allow-suggestions, up to +3 small calls). Cancelled "
    "generation may still be billed upstream. No automatic retries."
)


class SmokeError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code = str(code)
        self.detail = str(detail)


def configure_local_temp():
    LOCAL_TMP.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(LOCAL_TMP)
    tempfile.tempdir = str(LOCAL_TMP)
    return LOCAL_TMP


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat()


def compact(value, limit=300):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def error_info(error):
    if isinstance(error, SmokeError):
        return {"type": "SmokeError", "code": error.code, "detail": compact(error.detail, 300)}
    code = getattr(error, "code", None)
    info = {"type": type(error).__name__}
    if code:
        info["code"] = str(code)[:120]
    detail = compact(str(error), 300)
    if detail and detail != type(error).__name__:
        info["detail"] = detail
    return info


def normalize_base_url(value):
    raw = str(value or "").strip()
    if not raw:
        raise SmokeError("BASE_URL_REQUIRED")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise SmokeError("INVALID_BASE_URL")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise SmokeError("BASE_URL_MUST_BE_SITE_ROOT")
    base = f"{parts.scheme}://{parts.netloc}"
    host = (parts.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        # /api/platform/* and /api/account/* enforce loopback Host by design.
        raise SmokeError("NON_LOOPBACK_BASE_URL", "production platform/account endpoints only accept loopback hosts")
    return base, base


def add_check(checks, name, ok, detail=""):
    checks.append({"name": name, "ok": bool(ok), "detail": compact(detail, 300)})


def finalize_verdict(checks, warnings=None, notes=None, flags=None):
    warnings = list(warnings or [])
    flags = list(flags or [])
    failed = [item["name"] for item in checks if not item["ok"]]
    result = "fail" if failed else ("warn" if warnings or flags else "pass")
    return {"result": result, "checks": checks, "warnings": warnings, "flags": flags, "notes": list(notes or [])}


def read_token(args):
    if getattr(args, "token", None):
        return str(args.token).strip()
    if getattr(args, "token_file", None):
        path = Path(args.token_file).expanduser()
        if not path.is_file():
            raise SmokeError("TOKEN_FILE_NOT_FOUND")
        return path.read_text(encoding="utf-8-sig").strip()
    return ""


def read_password(args):
    if getattr(args, "password_file", None):
        path = Path(args.password_file).expanduser()
        if not path.is_file():
            raise SmokeError("PASSWORD_FILE_NOT_FOUND")
        value = path.read_text(encoding="utf-8-sig").rstrip("\r\n")
    else:
        value = os.environ.get("XUEYA_SMOKE_PASSWORD", "")
    if not value:
        raise SmokeError("PASSWORD_REQUIRED", "pass --password-file or set XUEYA_SMOKE_PASSWORD")
    return value


class ApiSession:
    def __init__(self, base, origin):
        self.base = base
        self.origin = origin
        self.client = httpx.Client(trust_env=False, timeout=15.0, follow_redirects=False)

    def close(self):
        try:
            self.client.close()
        except Exception:
            pass

    def _result(self, response):
        data = None
        try:
            data = response.json()
        except ValueError:
            data = None
        ok = bool(response.is_success and isinstance(data, dict) and data.get("ok") is True)
        return {"status": response.status_code, "ok": ok, "json": data, "response": response}

    def get(self, path, headers=None, timeout=15.0):
        response = self.client.get(self.base + path, headers=headers or {}, timeout=timeout)
        return self._result(response)

    def post_json(self, path, payload, headers=None, timeout=30.0):
        merged = {"Origin": self.origin}
        merged.update(headers or {})
        response = self.client.post(self.base + path, json=payload, headers=merged, timeout=timeout)
        return self._result(response)


def health_snapshot(client, base):
    try:
        response = client.get(base + "/api/health", timeout=5.0)
        data = response.json() if response.status_code == 200 else None
    except Exception as error:
        return {"status": None, "ok": False, "error": error_info(error), "activeApi": None}
    if not isinstance(data, dict):
        return {"status": response.status_code, "ok": False, "error": {"type": "InvalidHealthJSON"}, "activeApi": None}
    platform = data.get("platform") if isinstance(data.get("platform"), dict) else {}
    resources = platform.get("resources") if isinstance(platform.get("resources"), dict) else data.get("resources")
    resources = resources if isinstance(resources, dict) else {}
    active = resources.get("active") if isinstance(resources.get("active"), dict) else {}
    active_api = active.get("api")
    active_cpu = active.get("cpu")
    return {
        "status": response.status_code,
        "ok": data.get("ok") is True,
        "engine": data.get("engine"),
        "model": data.get("model"),
        "uiBuild": data.get("uiBuild"),
        "ragGeneralFallbackEnabled": data.get("ragGeneralFallbackEnabled"),
        "catalogEnabled": data.get("catalogEnabled"),
        "activeApi": active_api if type(active_api) is int else None,
        "activeCpu": active_cpu if type(active_cpu) is int else None,
        "limits": resources.get("limits") if isinstance(resources.get("limits"), dict) else None,
    }


def run_preflight(base, origin, args, out):
    session = ApiSession(base, origin)
    health_client = httpx.Client(trust_env=False, timeout=5.0)
    checks, warnings, notes = [], [], []
    summary = {
        "health": None,
        "account": None,
        "login": {"attempted": False},
        "bootstrap": None,
        "guide": None,
    }
    result = {
        "session": session,
        "healthClient": health_client,
        "checks": checks,
        "warnings": warnings,
        "notes": notes,
        "summary": summary,
        "cookie": None,
        "bootstrapToken": "",
        "fatal": None,
    }

    health = health_snapshot(health_client, base)
    summary["health"] = health
    out["healthStart"] = health
    add_check(checks, "health_ok", health.get("ok") is True,
              f"status={health.get('status')} engine={health.get('engine')} uiBuild={health.get('uiBuild')}")
    if health.get("ok") is not True:
        result["fatal"] = SmokeError("HEALTH_CHECK_FAILED", f"status={health.get('status')}")
        return result

    status_res = session.get("/api/account/status", timeout=10.0)
    status_json = status_res.get("json") if isinstance(status_res.get("json"), dict) else {}
    account = {
        "status": status_res.get("status"),
        "ok": status_res.get("ok"),
        "configured": bool(status_json.get("configured")),
        "authenticated": bool(status_json.get("authenticated")),
    }
    summary["account"] = account
    out["environment"]["accountConfigured"] = account["configured"]
    add_check(checks, "account_status_ok", status_res.get("status") == 200 and isinstance(status_json, dict),
              f"status={status_res.get('status')} configured={account['configured']} authenticated={account['authenticated']}")
    if status_res.get("status") != 200:
        result["fatal"] = SmokeError("ACCOUNT_STATUS_FAILED", f"status={status_res.get('status')}")
        return result

    cookie = None
    if account["configured"]:
        username = getattr(args, "username", None) or os.environ.get("XUEYA_SMOKE_USERNAME", "")
        if not username:
            result["fatal"] = SmokeError(
                "LOGIN_REQUIRED",
                "production account is configured; pass --username and --password-file (or XUEYA_SMOKE_USERNAME / XUEYA_SMOKE_PASSWORD)",
            )
            return result
        try:
            password = read_password(args)
        except SmokeError as error:
            result["fatal"] = error
            return result
        login_res = session.post_json("/api/account/login", {"username": username, "password": password}, timeout=30.0)
        login_json = login_res.get("json") if isinstance(login_res.get("json"), dict) else {}
        login_summary = {
            "attempted": True,
            "status": login_res.get("status"),
            "ok": login_res.get("ok"),
            "error": login_json.get("error") if isinstance(login_json.get("error"), str) else None,
        }
        summary["login"] = login_summary
        out["environment"]["loginAttempted"] = True
        add_check(checks, "account_login_ok", login_res.get("ok") is True and login_res.get("status") == 200,
                  f"status={login_res.get('status')} error={login_summary.get('error')}")
        if login_res.get("ok") is not True:
            result["fatal"] = SmokeError("LOGIN_FAILED", f"status={login_res.get('status')} error={login_summary.get('error')}")
            return result
        cookie = login_res["response"].cookies.get("xueya_session") or session.client.cookies.get("xueya_session")
        if not cookie:
            result["fatal"] = SmokeError("LOGIN_COOKIE_MISSING")
            return result
        status_after = session.get("/api/account/status", timeout=10.0)
        after_json = status_after.get("json") if isinstance(status_after.get("json"), dict) else {}
        account["authenticated"] = bool(after_json.get("authenticated"))
        out["environment"]["authenticated"] = account["authenticated"]
        add_check(checks, "account_authenticated", account["authenticated"] is True,
                  f"authenticated={account['authenticated']}")
        if not account["authenticated"]:
            result["fatal"] = SmokeError("ACCOUNT_NOT_AUTHENTICATED")
            return result
    else:
        out["environment"]["loginAttempted"] = False
        out["environment"]["authenticated"] = True
    result["cookie"] = cookie

    boot_res = session.get("/api/platform/bootstrap", timeout=120.0)
    boot_json = boot_res.get("json") if isinstance(boot_res.get("json"), dict) else {}
    token = boot_json.get("token") if isinstance(boot_json.get("token"), str) else ""
    workspace = boot_json.get("workspace") if isinstance(boot_json.get("workspace"), dict) else {}
    courses = boot_json.get("courses") if isinstance(boot_json.get("courses"), list) else []
    bootstrap = {
        "status": boot_res.get("status"),
        "ok": boot_res.get("ok"),
        "tokenPresent": bool(token),
        "courseCount": len(courses),
        "workspaceVersion": workspace.get("version") if isinstance(workspace.get("version"), int) else None,
    }
    for key in ("portableKnowledge", "portableCorpus"):
        item = boot_json.get(key)
        if isinstance(item, dict):
            bootstrap[key] = {k: item.get(k) for k in ("status", "error") if k in item}
    summary["bootstrap"] = bootstrap
    add_check(checks, "bootstrap_ok", boot_res.get("ok") is True and bool(token),
              f"status={boot_res.get('status')} tokenPresent={bool(token)} courses={len(courses)}")
    if boot_res.get("ok") is not True or not token:
        result["fatal"] = SmokeError("BOOTSTRAP_FAILED", f"status={boot_res.get('status')} tokenPresent={bool(token)}")
        return result
    result["bootstrapToken"] = token

    supplied = ""
    try:
        supplied = read_token(args)
    except SmokeError as error:
        warnings.append("supplied_token_file_unreadable")
        result["fatal"] = error
        return result
    if supplied:
        out["environment"]["tokenSupplied"] = True
        out["environment"]["tokenMatchesBootstrap"] = bool(supplied == token)
        if supplied != token:
            warnings.append("supplied_token_mismatch_bootstrap_token_used")
    else:
        out["environment"]["tokenSupplied"] = False
        out["environment"]["tokenMatchesBootstrap"] = None

    guide_token = token or supplied
    guide_res = session.get("/api/learning/space/companion/guide",
                            headers={"X-Xueya-Token": guide_token}, timeout=15.0)
    guide_json = guide_res.get("json") if isinstance(guide_res.get("json"), dict) else {}
    guide_info = guide_json.get("guide") if isinstance(guide_json.get("guide"), dict) else {}
    guide = {
        "status": guide_res.get("status"),
        "ok": guide_res.get("ok"),
        "installed": guide_info.get("installed"),
        "loaded": guide_info.get("loaded"),
        "chunks": guide_info.get("chunks"),
        "documents": guide_info.get("documents"),
        "routes": guide_info.get("routes"),
        "adapter": guide_info.get("adapter"),
    }
    summary["guide"] = guide
    add_check(checks, "guide_endpoint_ok", guide_res.get("ok") is True and guide.get("loaded") is not False,
              f"status={guide_res.get('status')} loaded={guide.get('loaded')} chunks={guide.get('chunks')}")
    return result


class RouteGuard:
    """Block browser-side production data writes and paid suggestion calls."""

    def __init__(self, origin, allow_suggestions=False):
        self.origin = origin
        self.allow_suggestions = bool(allow_suggestions)
        self.blocked = {}
        self.blocked_list = []
        self.noop = {}
        self.noop_list = []
        self.blocked_suggestions = 0

    def _record(self, bucket, method, path, detail=None):
        key = f"{method} {path}"
        bucket[key] = bucket.get(key, 0) + 1
        if len(self.blocked_list) < 100:
            self.blocked_list.append({"method": method, "path": path, **({"detail": detail} if detail else {})})

    def _record_noop(self, method, path, detail):
        key = f"{method} {path}"
        self.noop[key] = self.noop.get(key, 0) + 1
        if len(self.noop_list) < 100:
            self.noop_list.append({"method": method, "path": path, "detail": detail})

    def handle(self, route, request=None):
        try:
            request = request or route.request
            parsed = urlsplit(request.url)
            origin = f"{parsed.scheme}://{parsed.netloc}"
            if origin != self.origin:
                route.continue_()
                return
            path = parsed.path
            method = request.method.upper()
            if method in ("GET", "HEAD", "OPTIONS"):
                route.continue_()
                return
            if method == "POST":
                if path == "/api/account/login":
                    route.continue_()
                    return
                if path in STREAM_PATHS:
                    route.continue_()
                    return
                if path in READ_ONLY_CHAT_HOOKS:
                    # These hooks return {"handled": false} for our fixed questions.
                    # Fulfilling them locally avoids any accidental planning/quiz write.
                    self._record_noop(method, path, "handled=false local no-op")
                    route.fulfill(status=200, content_type="application/json",
                                  body=json.dumps({"ok": True, "handled": False}))
                    return
                if path == "/api/platform/courses":
                    # ensureCourse() is called before read-only document listing; do not
                    # let it bump the production course version.
                    self._record_noop(method, path, "ok local no-op")
                    route.fulfill(status=200, content_type="application/json",
                                  body=json.dumps({"ok": True, "courses": []}))
                    return
                if path in ("/api/agent/suggestions", "/api/suggestions"):
                    if self.allow_suggestions:
                        route.continue_()
                        return
                    self.blocked_suggestions += 1
                    self._record(self.blocked, method, path, "paid suggestions blocked by default")
                    route.fulfill(status=200, content_type="application/json",
                                  body=json.dumps({"ok": False, "error": "SMOKE_SUGGESTIONS_BLOCKED"}))
                    return
            if path.startswith("/api/"):
                self._record(self.blocked, method, path, "read-only smoke guard")
                route.fulfill(status=403, content_type="application/json",
                              body=json.dumps({"ok": False, "error": "READ_ONLY_SMOKE_BLOCKED"}))
                return
            route.continue_()
        except Exception:
            try:
                self._record(self.blocked, getattr(request, "method", "?"), urlsplit(getattr(request, "url", "")).path, "guard-error")
            except Exception:
                pass
            try:
                route.abort()
            except Exception:
                pass

    def snapshot(self):
        return {
            "productionWritesBlocked": True,
            "suggestionsBlocked": not self.allow_suggestions,
            "blocked": dict(self.blocked),
            "blockedRequests": list(self.blocked_list),
            "noOp": dict(self.noop),
            "noOpRequests": list(self.noop_list),
            "blockedSuggestionCount": self.blocked_suggestions,
        }


@contextmanager
def open_browser(args, base, cookie, guard):
    configure_local_temp()
    from playwright.sync_api import sync_playwright  # noqa: PLC0415 - lazy import

    try:
        from browser_runtime import browser_path  # noqa: PLC0415
        executable = browser_path()
    except Exception:
        executable = os.environ.get("CHROME_PATH") or None
    with sync_playwright() as pw:
        launch_kwargs = {"headless": not bool(args.headful)}
        if executable:
            launch_kwargs["executable_path"] = executable
        browser = pw.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1280, "height": 900}, locale="zh-CN")
        if cookie:
            context.add_cookies([{"name": "xueya_session", "value": cookie, "url": base}])
        context.route("**/api/**", guard.handle)
        page = context.new_page()
        try:
            yield page, executable
        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass


def wait_for_page_ready(page, base):
    page.goto(base + "/", wait_until="domcontentloaded", timeout=120000)
    deadline = time.perf_counter() + 90.0
    state = {}
    while time.perf_counter() < deadline:
        state = page.evaluate(
            """() => ({
                available: !!(window.XueyaPlatform && window.XueyaPlatform.available),
                loginOpen: !!(document.querySelector('#accountLoginDialog') && document.querySelector('#accountLoginDialog').open),
                ready: document.readyState,
                hasToken: !!(window.XueyaPlatform && window.XueyaPlatform.token),
                account: window.XueyaAccountId || null
            })"""
        )
        if state.get("available"):
            break
        if state.get("loginOpen"):
            raise SmokeError("BROWSER_LOGIN_REQUIRED", "login dialog opened; production credentials/session not accepted")
        time.sleep(0.2)
    if not state.get("available"):
        raise SmokeError("BROWSER_PLATFORM_UNAVAILABLE")
    page.evaluate("location.hash='#space/ask'")
    page.wait_for_selector("#chatInput", timeout=30000)
    page.wait_for_selector(".study-companion", timeout=15000)
    return state


def ensure_main_ask(page):
    if page.locator("#chatInput").count() and page.locator("#chatInput").is_visible():
        return
    page.evaluate("location.hash='#space/ask'")
    page.wait_for_selector("#chatInput", timeout=30000)


def open_companion(page):
    restore = page.locator("[data-companion-restore]")
    if restore.count() and restore.first.is_visible():
        restore.first.evaluate("(el) => el.click()")
        time.sleep(0.2)
    panel = page.locator(".companion-panel")
    if panel.count() and panel.first.is_visible() and page.locator("[data-companion-input]").is_visible():
        return
    button = page.locator("[data-companion-open]:visible")
    if button.count() == 0:
        button = page.locator("[data-companion-open]")
    if button.count():
        button.last.evaluate("(el) => el.click()")
    else:
        robot = page.locator("[data-companion-robot]")
        if robot.count():
            robot.first.evaluate("(el) => el.click()")
    page.wait_for_selector(".companion-panel:not([hidden]) [data-companion-input]", timeout=8000)


def close_companion(page):
    close = page.locator("[data-companion-close]")
    if close.count() and close.first.is_visible():
        try:
            close.first.evaluate("(el) => el.click()")
            time.sleep(0.2)
        except Exception:
            pass


def find_main_send(page):
    send = page.locator('button[aria-label="发送问题"]')
    if send.count() == 0:
        send = page.get_by_role("button", name="发送问题", exact=True)
    return send


def read_main_message(page, index):
    empty = {
        "text": "", "textPreview": "", "textChars": 0, "citationCount": 0, "citationTitles": [],
        "answerStatus": "", "meta": "", "loading": False, "classes": "",
    }
    try:
        loc = page.locator(".ai-message").nth(index)
        if loc.count() == 0:
            return empty
        text = ""
        rich = loc.locator(".rich-content")
        if rich.count():
            text = rich.first.inner_text().strip()
        chips = loc.locator(".citation-chip")
        titles = []
        for i in range(chips.count()):
            try:
                titles.append(compact(chips.nth(i).inner_text(), 400))
            except Exception:
                pass
        meta = ""
        meta_loc = loc.locator(".message-meta")
        if meta_loc.count():
            meta = compact(meta_loc.first.inner_text(), 200)
        classes = loc.get_attribute("class") or ""
        return {
            "text": text,
            "textPreview": text[:600],
            "textChars": len(text),
            "citationCount": chips.count(),
            "citationTitles": titles,
            "answerStatus": loc.get_attribute("data-answer-status") or "",
            "meta": meta,
            "loading": "loading-message" in classes,
            "classes": classes,
        }
    except Exception:
        return empty


def read_companion_message(page, index):
    empty = {
        "text": "", "textPreview": "", "textChars": 0, "meta": "", "sourceCount": 0,
        "sourceTitles": [], "linkCount": 0, "linkTitles": [], "pending": False, "error": False,
        "classes": "",
    }
    try:
        loc = page.locator(".companion-message.is-assistant").nth(index)
        if loc.count() == 0:
            return empty
        text = ""
        rich = loc.locator(".companion-rich")
        if rich.count():
            text = rich.first.inner_text().strip()
        else:
            plain = loc.locator(".companion-plain")
            if plain.count():
                candidate = plain.first.inner_text().strip()
                if candidate and candidate != "正在想一想…":
                    text = candidate
        meta = ""
        small = loc.locator("small")
        if small.count():
            meta = compact(small.first.inner_text(), 200)
        source_buttons = loc.locator("[data-companion-source]")
        source_titles = []
        for i in range(source_buttons.count()):
            try:
                source_titles.append(compact(source_buttons.nth(i).text_content() or "", 400))
            except Exception:
                pass
        link_buttons = loc.locator("[data-companion-link]")
        link_titles = []
        for i in range(link_buttons.count()):
            try:
                link_titles.append(compact(link_buttons.nth(i).text_content() or "", 200))
            except Exception:
                pass
        classes = loc.get_attribute("class") or ""
        return {
            "text": text,
            "textPreview": text[:600],
            "textChars": len(text),
            "meta": meta,
            "sourceCount": source_buttons.count(),
            "sourceTitles": source_titles,
            "linkCount": link_buttons.count(),
            "linkTitles": link_titles,
            "pending": "is-pending" in classes,
            "error": "is-error" in classes,
            "classes": classes,
        }
    except Exception:
        return empty


def summarize_sources_from_items(items):
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = compact(item.get("title") or item.get("name") or "", 240)
        location = compact(item.get("location") or item.get("path") or item.get("route") or "", 300)
        if not title and not location:
            continue
        out.append({
            "title": title,
            "location": location,
            "isPlatform": bool(item.get("isPlatform")),
            "isGuide": bool(item.get("isGuide") or item.get("kind") == "guide" or item.get("route") == "system"),
        })
    return out[:12]


def parse_sse_summary(body):
    events = []
    for raw_line in (body or "").splitlines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        try:
            event = json.loads(payload)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    event_types = {}
    for event in events:
        kind = str(event.get("type") or "unknown")
        event_types[kind] = event_types.get(kind, 0) + 1
    done = next((event for event in reversed(events) if event.get("type") == "done"), None)
    if done is None:
        return {"parsed": False, "error": {"type": "NoDoneEvent"}, "eventTypes": event_types, "eventCount": len(events)}
    reply = done.get("reply") if isinstance(done.get("reply"), dict) else None
    source = reply if reply is not None else done
    answer = source.get("answer") if isinstance(source.get("answer"), str) else ""
    raw_sources = source.get("sourceDetails") if isinstance(source.get("sourceDetails"), list) else []
    if not raw_sources:
        raw_sources = source.get("sourceObjects") if isinstance(source.get("sourceObjects"), list) else []
    if not raw_sources:
        raw_sources = source.get("sources") if isinstance(source.get("sources"), list) else []
    sources = summarize_sources_from_items(raw_sources)
    if not sources and isinstance(source.get("sources"), list):
        # Main response may only expose IDs; count them for diagnostics.
        source_count = len(source.get("sources") or [])
    else:
        source_count = len(sources)
    links = []
    for item in source.get("links") or []:
        if isinstance(item, dict):
            links.append({"title": compact(item.get("title") or "", 120), "hash": compact(item.get("hash") or "", 120)})
    timings_raw = done.get("timings") if isinstance(done.get("timings"), dict) else source.get("timings")
    timings = {}
    if isinstance(timings_raw, dict):
        for key in ("route", "modelCalls", "llmCalls", "ragCalls", "embeddingCalls", "toolCalls",
                    "queryCacheHits", "cacheHits", "decisionMs", "firstContentMs", "totalMs",
                    "modelMs", "embeddingTotalMs", "ragSearchTotalMs", "retrievalStatus", "sourceCount"):
            if key in timings_raw:
                value = timings_raw.get(key)
                if isinstance(value, (int, float, str)) or value is None:
                    timings[key] = value
    auto_raw = done.get("autoRag") if isinstance(done.get("autoRag"), dict) else source.get("autoRag")
    auto_rag = None
    if isinstance(auto_raw, dict):
        auto_rag = {k: auto_raw.get(k) for k in (
            "enabled", "route", "toolCalls", "retrievalStatus", "sourceCount", "decisionMs", "failure"
        ) if k in auto_raw}
    notices = []
    for item in source.get("notices") or []:
        if isinstance(item, dict):
            notices.append(item.get("code") or item.get("message"))
        elif isinstance(item, str):
            notices.append(item)
    return {
        "parsed": True,
        "eventTypes": event_types,
        "eventCount": len(events),
        "engine": source.get("engine"),
        "route": timings.get("route") or source.get("route"),
        "status": source.get("status"),
        "answerStatus": source.get("answerStatus"),
        "reason": source.get("reason"),
        "verification": source.get("verification"),
        "sourcePolicy": source.get("sourcePolicy"),
        "sourceCount": source_count,
        "sources": sources,
        "links": links[:12],
        "autoRag": auto_rag,
        "timings": timings,
        "notices": notices[:12],
        "answerChars": len(answer),
        "answerPreview": answer[:400],
    }


def summarize_stream_response(entry):
    response = entry["response"]
    try:
        body = response.text()
    except Exception as error:
        return {"parsed": False, "error": error_info(error), "path": entry["path"], "status": entry["status"]}
    summary = parse_sse_summary(body)
    summary.update({"path": entry["path"], "status": entry["status"], "bodyChars": len(body)})
    return summary


def attach_page_events(page, requests_log, stream_responses, failed_requests, page_errors, started_at):
    def on_request(request):
        try:
            path = urlsplit(request.url).path
            if path not in STREAM_PATHS or request.method.upper() != "POST":
                return
            item = {"at": round(time.time() - started_at, 3), "path": path, "method": request.method}
            body = None
            if request.post_data:
                try:
                    body = json.loads(request.post_data)
                except ValueError:
                    body = None
            if isinstance(body, dict):
                item["question"] = compact(body.get("question") or "", 240)
                if path in COMPANION_STREAM_PATHS:
                    item["historyCount"] = len(body.get("history") or []) if isinstance(body.get("history"), list) else 0
                    item["courseId"] = compact(body.get("courseId") or "", 120)
                else:
                    item["mode"] = body.get("mode")
                    item["sourcePolicy"] = body.get("sourcePolicy")
                    item["scopeKind"] = body.get("scopeKind")
                    item["documentIds"] = len(body.get("documentIds") or []) if isinstance(body.get("documentIds"), list) else 0
                    item["sourcesCount"] = len(body.get("sources") or []) if isinstance(body.get("sources"), list) else 0
                    context = body.get("context") if isinstance(body.get("context"), dict) else {}
                    item["libraryCount"] = len(context.get("library") or []) if isinstance(context.get("library"), list) else 0
                    item["webSearch"] = body.get("webSearch")
                    item["page"] = body.get("page")
            requests_log.append(item)
        except Exception:
            pass

    def on_response(response):
        try:
            path = urlsplit(response.url).path
            if path not in STREAM_PATHS:
                return
            stream_responses.append({
                "at": round(time.time() - started_at, 3),
                "path": path,
                "status": response.status,
                "response": response,
            })
        except Exception:
            pass

    def on_requestfailed(request):
        try:
            path = urlsplit(request.url).path
            if path.startswith("/api/"):
                failure = None
                try:
                    failure = request.failure
                except Exception:
                    failure = None
                failed_requests.append({
                    "at": round(time.time() - started_at, 3),
                    "path": path,
                    "method": request.method,
                    "failure": compact(failure or "", 160),
                })
        except Exception:
            pass

    page.on("request", on_request)
    page.on("response", on_response)
    page.on("requestfailed", on_requestfailed)
    page.on("pageerror", lambda error: page_errors.append(compact(str(error), 500)))


def send_main_and_wait(page, question, args, expected_paths=None):
    expected_paths = expected_paths or MAIN_STREAM_PATHS
    ensure_main_ask(page)
    before_count = page.locator(".ai-message").count()
    send = find_main_send(page)
    deadline = time.perf_counter() + 15.0
    while time.perf_counter() < deadline:
        if send.count() and send.first.is_enabled():
            break
        time.sleep(0.05)
    page.locator("#chatInput").fill(question)
    clicked_at = time.perf_counter()
    send.first.evaluate("(el) => el.click()")

    first_ms = None
    first_text = ""
    first_while_pending = False
    saw_stop = False
    deadline = clicked_at + max(5.0, args.first_visible_timeout_ms / 1000.0)
    while time.perf_counter() < deadline:
        stop_count = page.locator("[data-stop-chat]").count()
        if stop_count:
            saw_stop = True
        if page.locator(".ai-message").count() > before_count:
            current = read_main_message(page, before_count)
            if current["text"]:
                first_ms = round((time.perf_counter() - clicked_at) * 1000.0, 1)
                first_text = current["text"][:160]
                first_while_pending = stop_count > 0
                break
        time.sleep(0.025)

    if first_ms is None:
        final = read_main_message(page, before_count) if page.locator(".ai-message").count() > before_count else read_main_message(page, 0)
        return {
            "question": question, "firstVisibleMs": None, "firstVisibleWhilePending": False,
            "firstVisibleText": "", "sawStopButton": saw_stop,
            "elapsedMs": round((time.perf_counter() - clicked_at) * 1000.0, 1),
            "assistantIndex": before_count, "final": final, "requests": [], "failedRequests": [],
            "sse": {"parsed": False, "error": {"type": "FirstVisibleTimeout"}},
            "warnings": ["first_visible_timeout"],
        }

    deadline = clicked_at + max(10.0, args.timeout_ms / 1000.0)
    while time.perf_counter() < deadline:
        stop_count = page.locator("[data-stop-chat]").count()
        if stop_count:
            saw_stop = True
        if page.locator(".ai-message").count() > before_count and stop_count == 0:
            current = read_main_message(page, before_count)
            if current["text"] and not current["loading"]:
                time.sleep(0.35)
                if page.locator("[data-stop-chat]").count() == 0:
                    break
        time.sleep(0.05)
    final = read_main_message(page, before_count)
    elapsed = round((time.perf_counter() - clicked_at) * 1000.0, 1)
    return {
        "question": question, "firstVisibleMs": first_ms,
        "firstVisibleWhilePending": first_while_pending, "firstVisibleText": first_text,
        "sawStopButton": saw_stop, "elapsedMs": elapsed, "assistantIndex": before_count,
        "final": final, "warnings": [],
    }


def send_companion_and_wait(page, question, args, expected_paths=None):
    expected_paths = expected_paths or COMPANION_STREAM_PATHS
    open_companion(page)
    before_count = page.locator(".companion-message.is-assistant").count()
    page.locator("[data-companion-input]").fill(question)
    try:
        page.wait_for_function(
            "() => { const b = document.querySelector('[data-companion-send]'); return b && !b.disabled; }",
            timeout=5000,
        )
    except Exception:
        page.locator("[data-companion-input]").evaluate(
            "(el) => el.dispatchEvent(new Event('input', {bubbles: true}))"
        )
    send = page.locator("[data-companion-send]")
    clicked_at = time.perf_counter()
    send.first.evaluate("(el) => el.click()")

    first_ms = None
    first_text = ""
    first_while_pending = False
    saw_stop = False
    deadline = clicked_at + max(5.0, args.first_visible_timeout_ms / 1000.0)
    while time.perf_counter() < deadline:
        stop_visible = page.locator("[data-companion-stop]").is_visible()
        if stop_visible:
            saw_stop = True
        if page.locator(".companion-message.is-assistant").count() > before_count:
            current = read_companion_message(page, before_count)
            if current["text"]:
                first_ms = round((time.perf_counter() - clicked_at) * 1000.0, 1)
                first_text = current["text"][:160]
                first_while_pending = stop_visible
                break
        time.sleep(0.025)

    if first_ms is None:
        final = read_companion_message(page, before_count) if page.locator(".companion-message.is-assistant").count() > before_count else read_companion_message(page, 0)
        return {
            "question": question, "firstVisibleMs": None, "firstVisibleWhilePending": False,
            "firstVisibleText": "", "sawStopButton": saw_stop,
            "elapsedMs": round((time.perf_counter() - clicked_at) * 1000.0, 1),
            "assistantIndex": before_count, "final": final, "requests": [], "failedRequests": [],
            "sse": {"parsed": False, "error": {"type": "FirstVisibleTimeout"}},
            "warnings": ["first_visible_timeout"],
        }

    deadline = clicked_at + max(10.0, args.timeout_ms / 1000.0)
    while time.perf_counter() < deadline:
        stop_visible = page.locator("[data-companion-stop]").is_visible()
        if stop_visible:
            saw_stop = True
        if page.locator(".companion-message.is-assistant").count() > before_count and not stop_visible:
            current = read_companion_message(page, before_count)
            if current["text"] and not current["pending"]:
                time.sleep(0.3)
                if not page.locator("[data-companion-stop]").is_visible():
                    break
        time.sleep(0.05)
    final = read_companion_message(page, before_count)
    elapsed = round((time.perf_counter() - clicked_at) * 1000.0, 1)
    return {
        "question": question, "firstVisibleMs": first_ms,
        "firstVisibleWhilePending": first_while_pending, "firstVisibleText": first_text,
        "sawStopButton": saw_stop, "elapsedMs": elapsed, "assistantIndex": before_count,
        "final": final, "warnings": [],
    }


def attach_new_request_evidence(result, requests_log, stream_responses, failed_requests, before_requests, before_responses, before_failed, expected_paths):
    result["requests"] = list(requests_log[before_requests:])
    result["failedRequests"] = list(failed_requests[before_failed:])
    new_responses = [entry for entry in stream_responses[before_responses:] if entry["path"] in expected_paths]
    result["sse"] = summarize_stream_response(new_responses[-1]) if new_responses else {
        "parsed": False, "error": {"type": "NoStreamResponse"},
    }
    return result


def source_blob(final, sse):
    parts = list(final.get("citationTitles") or [])
    parts.extend(final.get("sourceTitles") or [])
    for item in (sse or {}).get("sources") or []:
        parts.append(str(item.get("title") or ""))
        parts.append(str(item.get("location") or ""))
    for link in (sse or {}).get("links") or []:
        parts.append(str(link.get("title") or ""))
        parts.append(str(link.get("hash") or ""))
    return " ".join(parts).lower()


def scenario_main_direct(page, args, ctx):
    result = send_main_and_wait(page, MAIN_DIRECT_QUESTION, args)
    attach_new_request_evidence(result, ctx["requests"], ctx["streamResponses"], ctx["failedRequests"],
                                ctx["beforeRequests"], ctx["beforeResponses"], ctx["beforeFailed"], MAIN_STREAM_PATHS)
    final = result["final"]
    sse = result["sse"]
    checks, warnings, notes = [], list(result["warnings"]), []
    add_check(checks, "streaming_first_visible",
              result["firstVisibleMs"] is not None and result["firstVisibleWhilePending"],
              f"firstVisibleMs={result['firstVisibleMs']} whilePending={result['firstVisibleWhilePending']}")
    add_check(checks, "final_text_nonempty", final["textChars"] > 0, f"chars={final['textChars']}")
    add_check(checks, "answer_status_answered", final["answerStatus"] == "answered",
              f"status={final['answerStatus']} meta={final['meta']}")
    add_check(checks, "no_citations", final["citationCount"] == 0, f"citations={final['citationCount']}")
    if sse.get("parsed"):
        auto = sse.get("autoRag") or {}
        timings = sse.get("timings") or {}
        add_check(checks, "qa_auto_rag_direct",
                  auto.get("enabled") is True and auto.get("route") == "auto-direct",
                  f"autoRag={auto}")
        add_check(checks, "no_retrieval_calls",
                  (timings.get("ragCalls") or 0) == 0 and (timings.get("embeddingCalls") or 0) == 0,
                  f"ragCalls={timings.get('ragCalls')} embeddingCalls={timings.get('embeddingCalls')}")
        add_check(checks, "no_sources_in_response", (sse.get("sourceCount") or 0) == 0,
                  f"sourceCount={sse.get('sourceCount')}")
        add_check(checks, "response_answer_status", sse.get("answerStatus") == "answered",
                  f"status={sse.get('answerStatus')} engine={sse.get('engine')}")
    else:
        warnings.append("sse_summary_unavailable")
    notes.append(f"engine={final['meta']} elapsedMs={result['elapsedMs']}")
    verdict = finalize_verdict(checks, warnings, notes)
    return {**result, "verdict": verdict}


def scenario_main_material(page, args, ctx):
    result = send_main_and_wait(page, MAIN_MATERIAL_QUESTION, args)
    attach_new_request_evidence(result, ctx["requests"], ctx["streamResponses"], ctx["failedRequests"],
                                ctx["beforeRequests"], ctx["beforeResponses"], ctx["beforeFailed"], MAIN_STREAM_PATHS)
    final = result["final"]
    sse = result["sse"]
    checks, warnings, notes = [], list(result["warnings"]), []
    blob = source_blob(final, sse)
    add_check(checks, "streaming_first_visible",
              result["firstVisibleMs"] is not None and result["firstVisibleWhilePending"],
              f"firstVisibleMs={result['firstVisibleMs']} whilePending={result['firstVisibleWhilePending']}")
    add_check(checks, "final_text_nonempty", final["textChars"] > 0, f"chars={final['textChars']}")
    add_check(checks, "answer_status_answered", final["answerStatus"] == "answered",
              f"status={final['answerStatus']} meta={final['meta']}")
    add_check(checks, "citations_present", final["citationCount"] >= 1,
              f"citations={final['citationCount']}")
    add_check(checks, "source_title_matches_hash",
              any(keyword in blob for keyword in ("hash", "哈希")),
              f"titles={final['citationTitles'][:3]}")
    if sse.get("parsed"):
        sse_titles = [item["title"] for item in sse.get("sources") or [] if item.get("title")]
        chip_blob = " ".join(final.get("citationTitles") or [])
        if sse_titles:
            add_check(checks, "citation_matches_response_source",
                      any(title in chip_blob for title in sse_titles),
                      f"sseTitles={sse_titles[:4]}")
        auto = sse.get("autoRag") or {}
        timings = sse.get("timings") or {}
        add_check(checks, "qa_auto_rag_tool",
                  auto.get("enabled") is True and auto.get("route") == "auto-tool",
                  f"autoRag={auto}")
        add_check(checks, "rag_called", (timings.get("ragCalls") or 0) >= 1,
                  f"ragCalls={timings.get('ragCalls')}")
        add_check(checks, "embedding_or_query_cache",
                  (timings.get("embeddingCalls") or 0) >= 1 or (timings.get("queryCacheHits") or 0) >= 1,
                  f"embeddingCalls={timings.get('embeddingCalls')} queryCacheHits={timings.get('queryCacheHits')}")
    else:
        warnings.append("sse_summary_unavailable")
    notes.append(f"engine={final['meta']} elapsedMs={result['elapsedMs']}")
    return {**result, "verdict": finalize_verdict(checks, warnings, notes)}


def scenario_main_stack(page, args, ctx):
    result = send_main_and_wait(page, MAIN_STACK_QUESTION, args)
    attach_new_request_evidence(result, ctx["requests"], ctx["streamResponses"], ctx["failedRequests"],
                                ctx["beforeRequests"], ctx["beforeResponses"], ctx["beforeFailed"], MAIN_STREAM_PATHS)
    final = result["final"]
    sse = result["sse"]
    checks, warnings, notes = [], list(result["warnings"]), []
    blob = source_blob(final, sse)
    placeholder = "[平台资料正文受保护]" in final["text"]
    stack_relevant = (
        "栈与队列" in blob or "后进先出" in blob or "lifo" in blob
        or ("栈" in blob and "队列" in blob)
    )
    add_check(checks, "first_visible", result["firstVisibleMs"] is not None,
              f"firstVisibleMs={result['firstVisibleMs']} whilePending={result['firstVisibleWhilePending']}")
    add_check(checks, "final_text_nonempty", final["textChars"] > 0, f"chars={final['textChars']}")
    add_check(checks, "answer_status_answered", final["answerStatus"] == "answered",
              f"status={final['answerStatus']} meta={final['meta']}")
    add_check(checks, "citations_present", final["citationCount"] >= 1,
              f"citations={final['citationCount']}")
    add_check(checks, "stack_queue_source_relevant", stack_relevant,
              f"titles={final['citationTitles'][:4]}")
    if placeholder:
        notes.append("protected_placeholder_present_allowed")
    if sse.get("parsed"):
        sse_titles = [item["title"] for item in sse.get("sources") or [] if item.get("title")]
        chip_blob = " ".join(final.get("citationTitles") or [])
        if sse_titles:
            add_check(checks, "citation_matches_response_source",
                      any(title in chip_blob for title in sse_titles),
                      f"sseTitles={sse_titles[:4]}")
        auto = sse.get("autoRag") or {}
        timings = sse.get("timings") or {}
        add_check(checks, "qa_auto_rag_tool",
                  auto.get("enabled") is True and auto.get("route") == "auto-tool",
                  f"autoRag={auto}")
        add_check(checks, "rag_called", (timings.get("ragCalls") or 0) >= 1,
                  f"ragCalls={timings.get('ragCalls')}")
        add_check(checks, "embedding_or_query_cache",
                  (timings.get("embeddingCalls") or 0) >= 1 or (timings.get("queryCacheHits") or 0) >= 1,
                  f"embeddingCalls={timings.get('embeddingCalls')} queryCacheHits={timings.get('queryCacheHits')}")
    else:
        warnings.append("sse_summary_unavailable")
    notes.append(f"engine={final['meta']} elapsedMs={result['elapsedMs']} protectedPlaceholder={placeholder}")
    return {**result, "verdict": finalize_verdict(checks, warnings, notes)}


def scenario_companion_direct(page, args, ctx):
    open_companion(page)
    result = send_companion_and_wait(page, COMPANION_DIRECT_QUESTION, args)
    attach_new_request_evidence(result, ctx["requests"], ctx["streamResponses"], ctx["failedRequests"],
                                ctx["beforeRequests"], ctx["beforeResponses"], ctx["beforeFailed"], COMPANION_STREAM_PATHS)
    final = result["final"]
    sse = result["sse"]
    checks, warnings, notes = [], list(result["warnings"]), []
    add_check(checks, "first_visible", result["firstVisibleMs"] is not None,
              f"firstVisibleMs={result['firstVisibleMs']} whilePending={result['firstVisibleWhilePending']}")
    if result["firstVisibleMs"] is not None and not result["firstVisibleWhilePending"]:
        warnings.append("first_visible_after_pending")
    add_check(checks, "final_text_nonempty", final["textChars"] > 0, f"chars={final['textChars']}")
    add_check(checks, "not_error", not final["error"], f"classes={final['classes']}")
    add_check(checks, "meta_general_chat", "通用回答" in final["meta"], f"meta={final['meta']}")
    add_check(checks, "no_sources_or_links", final["sourceCount"] == 0 and final["linkCount"] == 0,
              f"sources={final['sourceCount']} links={final['linkCount']}")
    if sse.get("parsed"):
        add_check(checks, "response_route_general",
                  sse.get("route") == "general" and sse.get("engine") == "general-chat",
                  f"route={sse.get('route')} engine={sse.get('engine')}")
        add_check(checks, "response_answer_status", sse.get("answerStatus") == "answered",
                  f"status={sse.get('answerStatus')}")
        add_check(checks, "response_no_sources", (sse.get("sourceCount") or 0) == 0,
                  f"sourceCount={sse.get('sourceCount')}")
    else:
        warnings.append("sse_summary_unavailable")
    notes.append(f"meta={final['meta']} elapsedMs={result['elapsedMs']}")
    return {**result, "verdict": finalize_verdict(checks, warnings, notes)}


def scenario_companion_guide(page, args, ctx):
    open_companion(page)
    result = send_companion_and_wait(page, COMPANION_GUIDE_QUESTION, args)
    attach_new_request_evidence(result, ctx["requests"], ctx["streamResponses"], ctx["failedRequests"],
                                ctx["beforeRequests"], ctx["beforeResponses"], ctx["beforeFailed"], COMPANION_STREAM_PATHS)
    final = result["final"]
    sse = result["sse"]
    checks, warnings, notes = [], list(result["warnings"]), []
    blob = source_blob(final, sse)
    add_check(checks, "final_text_nonempty", final["textChars"] > 0, f"chars={final['textChars']}")
    add_check(checks, "not_error", not final["error"], f"classes={final['classes']}")
    add_check(checks, "meta_system_guide",
              "系统指南" in final["meta"] and "未收录" not in final["meta"],
              f"meta={final['meta']}")
    add_check(checks, "guide_sources_present", final["sourceCount"] >= 1 and bool(final["sourceTitles"]),
              f"sources={final['sourceCount']}")
    add_check(checks, "guide_source_relevant",
              any(keyword in blob for keyword in ("算法", "练习", "hot100", "功能", "指南", "位置")),
              f"titles={final['sourceTitles'][:4]}")
    add_check(checks, "guide_links_present", final["linkCount"] >= 1 and bool(final["linkTitles"]),
              f"links={final['linkCount']} titles={final['linkTitles'][:4]}")
    add_check(checks, "guide_fast", result["elapsedMs"] <= args.guide_max_ms,
              f"elapsedMs={result['elapsedMs']} budgetMs={args.guide_max_ms}")
    if sse.get("parsed"):
        add_check(checks, "response_route_system",
                  sse.get("route") == "system" and sse.get("engine") in ("guide-rag", "local-guide", "system-guide"),
                  f"route={sse.get('route')} engine={sse.get('engine')}")
        add_check(checks, "response_answer_status", sse.get("answerStatus") == "answered",
                  f"status={sse.get('answerStatus')}")
        add_check(checks, "response_guide_sources", (sse.get("sourceCount") or 0) >= 1,
                  f"sourceCount={sse.get('sourceCount')}")
        add_check(checks, "response_guide_links", len(sse.get("links") or []) >= 1,
                  f"links={len(sse.get('links') or [])}")
    else:
        warnings.append("sse_summary_unavailable")

    # Verify the guide link buttons are real clickable navigation controls.
    guide_nav = {"clicked": False, "linkTitle": "", "hashAfterClick": ""}
    try:
        loc = page.locator(".companion-message.is-assistant").nth(result["assistantIndex"])
        links = loc.locator("[data-companion-link]")
        if links.count():
            guide_nav["linkTitle"] = compact(links.first.text_content() or "", 120)
            links.first.evaluate("(el) => el.click()")
            guide_nav["clicked"] = True
            deadline = time.perf_counter() + 4.0
            while time.perf_counter() < deadline:
                guide_nav["hashAfterClick"] = page.evaluate("() => location.hash") or ""
                if guide_nav["hashAfterClick"].startswith("#space/"):
                    break
                time.sleep(0.05)
    except Exception as error:
        guide_nav["error"] = error_info(error)
    add_check(checks, "guide_link_navigates",
              bool(guide_nav.get("hashAfterClick", "").startswith("#space/")),
              f"clicked={guide_nav.get('clicked')} hash={guide_nav.get('hashAfterClick')}")

    # Verify a guide source button opens the existing source dialog (read-only).
    source_click = {"clicked": False, "dialogOpen": False, "dialogTitle": ""}
    try:
        ensure_main_ask(page)
        open_companion(page)
        loc = page.locator(".companion-message.is-assistant").nth(result["assistantIndex"])
        buttons = loc.locator("[data-companion-source]")
        if buttons.count():
            buttons.first.evaluate("(el) => el.click()")
            source_click["clicked"] = True
            deadline = time.perf_counter() + 3.0
            while time.perf_counter() < deadline:
                if page.locator("#sourceDialog[open]").count():
                    source_click["dialogOpen"] = True
                    title = page.locator("#sourceContent h2")
                    if title.count():
                        source_click["dialogTitle"] = compact(title.first.inner_text(), 160)
                    break
                time.sleep(0.05)
            if page.locator("#sourceDialog[open]").count():
                page.evaluate("document.querySelector('#sourceDialog').close()")
    except Exception as error:
        source_click["error"] = error_info(error)
    if not source_click.get("dialogOpen"):
        warnings.append("guide_source_dialog_not_observed")

    # Restore the main ask surface for the next scenario.
    try:
        page.evaluate("location.hash='#space/ask'")
        page.wait_for_selector("#chatInput", timeout=15000)
    except Exception:
        pass
    notes.append(f"meta={final['meta']} elapsedMs={result['elapsedMs']} guideLink={guide_nav} sourceClick={source_click}")
    return {**result, "guideNavigation": guide_nav, "sourceClick": source_click,
            "verdict": finalize_verdict(checks, warnings, notes)}


def scenario_cancel(page, args, ctx):
    ensure_main_ask(page)
    close_companion(page)
    deadline = time.perf_counter() + 15.0
    while time.perf_counter() < deadline and page.locator("[data-stop-chat]").count():
        time.sleep(0.05)
    health_before = health_snapshot(ctx["healthClient"], ctx["base"])
    api_before = health_before.get("activeApi")
    before_count = page.locator(".ai-message").count()
    before_requests = len(ctx["requests"])
    before_responses = len(ctx["streamResponses"])
    before_failed = len(ctx["failedRequests"])
    send = find_main_send(page)
    page.locator("#chatInput").fill(CANCEL_QUESTION)
    clicked_at = time.perf_counter()
    send.first.evaluate("(el) => el.click()")

    first_ms = None
    first_while_pending = False
    saw_stop = False
    # Protected-source streams buffer prose until verified completion; stop
    # promptly while the request is pending instead of waiting for text.
    deadline = clicked_at + min(15.0, max(5.0, args.first_visible_timeout_ms / 1000.0))
    while time.perf_counter() < deadline:
        stop_count = page.locator("[data-stop-chat]").count()
        if stop_count:
            saw_stop = True
        if page.locator(".ai-message").count() > before_count:
            current = read_main_message(page, before_count)
            if current["text"]:
                first_ms = round((time.perf_counter() - clicked_at) * 1000.0, 1)
                first_while_pending = stop_count > 0
                break
        time.sleep(0.025)

    health_during = health_snapshot(ctx["healthClient"], ctx["base"])
    stop = page.locator("[data-stop-chat]")
    stop_available = stop.count() > 0
    stop_clicked = False
    stop_clicked_at = None
    if stop_available:
        stop_clicked_at = time.perf_counter()
        try:
            stop.first.evaluate("(el) => el.click()")
            stop_clicked = True
        except Exception:
            stop_clicked = False

    cancelled = False
    cancel_observed_at = None
    deadline = time.perf_counter() + max(5.0, args.cancel_timeout_ms / 1000.0)
    if not stop_available:
        deadline = min(deadline, time.perf_counter() + 5.0)
    final = read_main_message(page, before_count)
    while time.perf_counter() < deadline:
        if page.locator(".ai-message").count() > before_count:
            final = read_main_message(page, before_count)
            stop_count = page.locator("[data-stop-chat]").count()
            if stop_count == 0 and (
                final["answerStatus"] == "cancelled" or "已停止" in final["text"]
            ):
                cancelled = True
                cancel_observed_at = time.perf_counter()
                break
            if stop_count == 0 and final["text"] and not final["loading"] and final["answerStatus"] not in ("", "cancelled"):
                # Generation finished before stop could be applied; no need to wait out timeout.
                break
        elif not stop_available and not page.locator("[data-stop-chat]").count():
            # No assistant message and no stop button; avoid waiting the full cancel timeout.
            if time.perf_counter() > clicked_at + 5.0:
                break
        time.sleep(0.05)
    time.sleep(0.35)
    final = read_main_message(page, before_count) if page.locator(".ai-message").count() > before_count else final
    time.sleep(1.2)
    final_later = read_main_message(page, before_count) if page.locator(".ai-message").count() > before_count else final
    text_stable = final["text"] == final_later["text"] and final["textChars"] == final_later["textChars"]
    cursor_count = 0
    try:
        if page.locator(".ai-message").count() > before_count:
            cursor_count = page.locator(".ai-message").nth(before_count).locator(".stream-cursor").count()
    except Exception:
        pass
    aria_busy = ""
    try:
        aria_busy = page.locator("#chatThread").get_attribute("aria-busy") or ""
    except Exception:
        pass
    stop_gone = page.locator("[data-stop-chat]").count() == 0
    send_restored = find_main_send(page).count() > 0

    released_observed = False
    health_after = health_snapshot(ctx["healthClient"], ctx["base"])
    deadline = time.perf_counter() + 10.0
    while time.perf_counter() < deadline:
        health_after = health_snapshot(ctx["healthClient"], ctx["base"])
        api_after = health_after.get("activeApi")
        if api_after is not None:
            if api_before in (None, 0):
                if api_after == 0:
                    released_observed = True
                    break
            elif api_after <= api_before:
                released_observed = True
                break
        time.sleep(0.15)
    api_after = health_after.get("activeApi")

    new_requests = list(ctx["requests"][before_requests:])
    new_failed = list(ctx["failedRequests"][before_failed:])
    stream_abort_observed = any(item.get("path") in MAIN_STREAM_PATHS for item in new_failed)

    checks, warnings, notes = [], [], []
    # Accounts holding protected platform sources intentionally buffer content
    # frames until verified completion; cancelling before done has no partial
    # text by design, while the stop button/cancel status/resource checks apply.
    buffered_before_visible = bool(first_ms is None and saw_stop and stop_available and stop_clicked)
    if buffered_before_visible:
        notes.append("protected_stream_buffered_before_visible")
    add_check(checks, "first_visible_or_buffered_cancel",
              (first_ms is not None and first_while_pending) or buffered_before_visible,
              f"firstVisibleMs={first_ms} whilePending={first_while_pending} bufferedCancel={buffered_before_visible}")
    add_check(checks, "stop_button_available", stop_available and stop_clicked,
              f"available={stop_available} clicked={stop_clicked}")
    add_check(checks, "ui_cancelled",
              cancelled and stop_gone and (final["answerStatus"] == "cancelled" or "已停止" in final["text"]),
              f"cancelled={cancelled} status={final['answerStatus']} stopGone={stop_gone}")
    add_check(checks, "stream_stopped_no_residual",
              text_stable and cursor_count == 0 and aria_busy == "false" and stop_gone and send_restored,
              f"stable={text_stable} cursor={cursor_count} ariaBusy={aria_busy} stopGone={stop_gone} sendRestored={send_restored}")
    if api_after is None:
        warnings.append("health_resources_unavailable")
    else:
        if api_before not in (None, 0):
            warnings.append(f"baseline_active_api_nonzero:{api_before}")
        add_check(checks, "active_api_released",
                  released_observed and (api_after == 0 if api_before in (None, 0) else api_after <= api_before),
                  f"before={api_before} during={health_during.get('activeApi')} after={api_after} releasedObserved={released_observed}")
    if not stream_abort_observed:
        warnings.append("stream_abort_requestfailed_not_observed")
    notes.append(f"elapsedMs={round((time.perf_counter() - clicked_at) * 1000.0, 1)} cancelled={cancelled} "
                 f"finalStatus={final['answerStatus']} textChars={final['textChars']} streamAbortObserved={stream_abort_observed}")
    verdict = finalize_verdict(checks, warnings, notes)
    return {
        "question": CANCEL_QUESTION,
        "firstVisibleMs": first_ms,
        "firstVisibleWhilePending": first_while_pending,
        "sawStopButton": saw_stop,
        "stopButtonAvailable": stop_available,
        "stopClicked": stop_clicked,
        "clickToCancelObservedMs": round((cancel_observed_at - stop_clicked_at) * 1000.0, 1) if cancel_observed_at and stop_clicked_at else None,
        "cancelled": cancelled,
        "final": final,
        "finalLater": final_later,
        "textStable": text_stable,
        "streamCursorCount": cursor_count,
        "ariaBusy": aria_busy,
        "stopGone": stop_gone,
        "sendRestored": send_restored,
        "streamAbortObserved": stream_abort_observed,
        "health": {"before": health_before, "during": health_during, "after": health_after},
        "requests": new_requests,
        "failedRequests": new_failed,
        "verdict": verdict,
    }


def run_check_only(args, base, preflight, guard, out):
    page_errors = []
    requests_log = []
    stream_responses = []
    failed_requests = []
    started_at = time.time()
    with open_browser(args, base, preflight["cookie"], guard) as (page, executable):
        out["environment"]["browserExecutable"] = executable
        attach_page_events(page, requests_log, stream_responses, failed_requests, page_errors, started_at)
        state = wait_for_page_ready(page, base)
        ensure_main_ask(page)
        open_companion(page)
        selectors = {
            "chatInput": page.locator("#chatInput").count() > 0 and page.locator("#chatInput").is_visible(),
            "sendButton": find_main_send(page).count() > 0,
            "companionRoot": page.locator(".study-companion").count() > 0,
            "companionOpenButton": page.locator("[data-companion-open]").count() > 0,
            "companionInput": page.locator("[data-companion-input]").count() > 0 and page.locator("[data-companion-input]").is_visible(),
            "companionSend": page.locator("[data-companion-send]").count() > 0,
            "companionStop": page.locator("[data-companion-stop]").count() > 0,
            "citationChipRule": "rendered only with answer sources (.ai-message .citation-chip)",
            "guideLinkRule": "rendered only with guide links ([data-companion-link])",
        }
        browser_check = {
            "state": state,
            "selectors": selectors,
            "aiQuestionsSent": 0,
            "streamRequests": list(requests_log),
            "pageErrors": list(page_errors),
        }
        checks = []
        add_check(checks, "platform_available", bool(state.get("available")), f"available={state.get('available')}")
        add_check(checks, "browser_local_token_present", bool(state.get("hasToken")), f"hasToken={state.get('hasToken')}")
        for name in ("chatInput", "sendButton", "companionRoot", "companionOpenButton", "companionInput", "companionSend", "companionStop"):
            add_check(checks, f"selector_{name}", bool(selectors.get(name)), f"{name}={selectors.get(name)}")
        add_check(checks, "no_ai_questions_sent", len(requests_log) == 0, f"streamRequests={len(requests_log)}")
        add_check(checks, "no_page_errors", not page_errors, f"count={len(page_errors)}")
        browser_check["verdict"] = finalize_verdict(checks, warnings=[], notes=[])
        out["checks"]["browser"] = browser_check
        out["verdicts"]["browser"] = browser_check["verdict"]
    out["requests"] = list(requests_log)
    out["failedRequests"] = list(failed_requests)
    out["pageErrors"] = list(page_errors)
    pre = out["verdicts"].get("preflight") or {}
    browser_ok = (out["verdicts"].get("browser") or {}).get("result") != "fail"
    return pre.get("result") != "fail" and browser_ok


def run_full(args, base, preflight, guard, out):
    page_errors = []
    requests_log = []
    stream_responses = []
    failed_requests = []
    started_at = time.time()
    ctx = {
        "base": base, "requests": requests_log, "streamResponses": stream_responses,
        "failedRequests": failed_requests, "healthClient": preflight["healthClient"],
    }
    scenarios = [
        ("main_direct", scenario_main_direct),
        ("main_material", scenario_main_material),
        ("main_stack_queue", scenario_main_stack),
        ("companion_direct", scenario_companion_direct),
        ("companion_guide", scenario_companion_guide),
        ("cancel", scenario_cancel),
    ]
    if args.only:
        requested = {item.strip() for item in args.only.split(",") if item.strip()}
        scenarios = [item for item in scenarios if item[0] in requested]
    with open_browser(args, base, preflight["cookie"], guard) as (page, executable):
        out["environment"]["browserExecutable"] = executable
        attach_page_events(page, requests_log, stream_responses, failed_requests, page_errors, started_at)
        wait_for_page_ready(page, base)
        ensure_main_ask(page)
        # Let initial catalog fetches and snapshot warmup settle before paid Q&A;
        # this avoids measuring local warmup CPU as model latency.
        page.wait_for_timeout(6000)
        for name, function in scenarios:
            ctx.update({
                "beforeRequests": len(requests_log),
                "beforeResponses": len(stream_responses),
                "beforeFailed": len(failed_requests),
            })
            try:
                item = function(page, args, ctx)
            except Exception as error:
                item = {"question": None, "error": error_info(error),
                        "verdict": finalize_verdict([{"name": "scenario_completed", "ok": False, "detail": type(error).__name__}])}
            out["checks"][name] = item
            out["verdicts"][name] = item.get("verdict") or {"result": "fail", "checks": [], "warnings": [], "flags": [], "notes": []}
            if args.screenshot_dir:
                maybe_screenshot(page, args, name)
        out["environment"]["browserState"] = {
            "accountId": page.evaluate("() => window.XueyaAccountId || null"),
            "platformAvailable": page.evaluate("() => !!(window.XueyaPlatform && window.XueyaPlatform.available)"),
        }
    out["requests"] = list(requests_log)
    out["failedRequests"] = list(failed_requests)
    out["pageErrors"] = list(page_errors)
    out["verdicts"]["no_page_errors"] = finalize_verdict([
        {"name": "no_page_errors", "ok": not page_errors, "detail": f"count={len(page_errors)}"}
    ])
    pre = out["verdicts"].get("preflight") or {}
    scenario_ok = all((out["verdicts"].get(name) or {}).get("result") != "fail" for name, _ in scenarios)
    return pre.get("result") != "fail" and scenario_ok and not page_errors


def maybe_screenshot(page, args, name):
    if not args.screenshot_dir:
        return None
    try:
        directory = Path(args.screenshot_dir).expanduser()
        if not directory.is_absolute():
            directory = ROOT / directory
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"production-release-smoke-{name}.png"
        page.screenshot(path=str(path), full_page=True)
        return str(path)
    except Exception:
        return None


def build_parser():
    parser = argparse.ArgumentParser(
        prog="production_release_smoke.py",
        description=(
            "Real-browser smoke test against the already-running production Xueya site. "
            "It never starts an isolated server, never modifies production config/DB from "
            "the browser, and never prints tokens/passwords. Full run makes paid model calls "
            "and requires --yes; --check-only/--dry-run only probes connectivity/selectors."
        ),
        epilog=ESTIMATE_NOTE,
    )
    parser.add_argument("--base-url", default=os.environ.get("XUEYA_SMOKE_BASE_URL") or os.environ.get("XUEYA_BASE_URL") or DEFAULT_BASE_URL,
                        help=f"Running production site origin (default env or {DEFAULT_BASE_URL}). Must be a loopback host.")
    parser.add_argument("--token", default=os.environ.get("XUEYA_LOCAL_TOKEN") or None,
                        help="Optional local app token for direct API probes; never printed. Prefer --token-file.")
    parser.add_argument("--token-file", default=os.environ.get("XUEYA_LOCAL_TOKEN_FILE") or None,
                        help="File containing the optional local app token; never printed.")
    parser.add_argument("--username", default=os.environ.get("XUEYA_SMOKE_USERNAME") or None,
                        help="Account username when production has a configured account (env XUEYA_SMOKE_USERNAME).")
    parser.add_argument("--password-file", default=os.environ.get("XUEYA_SMOKE_PASSWORD_FILE") or None,
                        help="File containing the account password (or set XUEYA_SMOKE_PASSWORD); never printed.")
    parser.add_argument("--output", default=None,
                        help="Evidence JSON path. Default: docs/qa-auto-rag/evidence/production-release-smoke.json "
                             "(check-only: production-release-smoke-check.json).")
    parser.add_argument("--headful", action="store_true", help="Show the Chrome window (default headless).")
    parser.add_argument("--check-only", "--dry-run", dest="check_only", action="store_true",
                        help="Read-only HTTP + browser selector probe; sends no AI questions and makes no paid model calls.")
    parser.add_argument("--yes", "--confirm", dest="confirmed", action="store_true",
                        help="Explicitly confirm real paid Q&A calls for the full smoke run.")
    parser.add_argument("--allow-suggestions", action="store_true",
                        help="Allow /api/agent/suggestions (extra paid calls). Blocked by default.")
    parser.add_argument("--guide-max-ms", type=int, default=15000,
                        help="Latency budget for the companion system-guide answer (default 15000 ms).")
    parser.add_argument("--timeout-ms", type=int, default=240000,
                        help="Per-question completion timeout (default 240000 ms).")
    parser.add_argument("--first-visible-timeout-ms", type=int, default=120000,
                        help="Per-question first-visible timeout (default 120000 ms).")
    parser.add_argument("--cancel-timeout-ms", type=int, default=30000,
                        help="Cancel-state timeout after clicking stop (default 30000 ms).")
    parser.add_argument("--screenshot-dir", default=None,
                        help="Optional directory for full-run screenshots (no screenshots by default).")
    parser.add_argument("--only", default="",
                        help="Optional comma-separated scenario subset (tests/diagnostics only).")
    return parser


def guard_message():
    return "\n".join([
        "REFUSED: full production smoke sends real Q&A to the running production service and may incur paid model calls.",
        ESTIMATE_NOTE,
        "Pass --yes (or --confirm) to run. Use --check-only/--dry-run for a read-only connectivity/selector probe.",
        "Example: .venv/Scripts/python.exe scripts/production_release_smoke.py --base-url http://127.0.0.1:4173 --username <name> --password-file <file> --yes",
    ])


def resolve_output(args):
    if args.output:
        path = Path(args.output).expanduser()
        return path if path.is_absolute() else ROOT / path
    name = "production-release-smoke-check.json" if args.check_only else "production-release-smoke.json"
    return EVIDENCE / name


def compute_summary(out):
    counts = {"pass": 0, "warn": 0, "fail": 0}
    for verdict in (out.get("verdicts") or {}).values():
        result = verdict.get("result") if isinstance(verdict, dict) else verdict
        if result in counts:
            counts[result] += 1
    observed = {"modelCalls": 0, "ragCalls": 0, "embeddingCalls": 0, "queryCacheHits": 0, "cacheHits": 0}
    for item in (out.get("checks") or {}).values():
        sse = item.get("sse") if isinstance(item, dict) else None
        timings = (sse or {}).get("timings") if isinstance(sse, dict) else None
        if isinstance(timings, dict):
            for key in ("modelCalls", "ragCalls", "embeddingCalls", "queryCacheHits", "cacheHits"):
                value = timings.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    observed[key] += value
    return {
        "verdicts": counts,
        "observedTimingsFromSse": observed,
        "note": ESTIMATE_NOTE + " SSE timings cover completed main answers; cancelled/companion calls may be unreported.",
    }


def finish(out, args, exit_code):
    out["generatedAt"] = utc_now_iso()
    out["summary"] = compute_summary(out)
    path = resolve_output(args)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as error:
        print(json.dumps({"ok": False, "fatalError": error_info(error), "evidenceWriteFailed": str(path)}, ensure_ascii=False), file=sys.stderr)
        return 2
    summary = {
        "ok": bool(out.get("ok")),
        "mode": out.get("mode"),
        "baseUrl": out.get("baseUrl"),
        "verdicts": {name: (verdict.get("result") if isinstance(verdict, dict) else verdict)
                     for name, verdict in (out.get("verdicts") or {}).items()},
        "summary": out.get("summary"),
        "fatalError": out.get("fatalError"),
        "evidence": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return exit_code


def new_evidence(args):
    mode = "check-only" if args.check_only else "production-browser-smoke"
    return {
        "generatedAt": utc_now_iso(),
        "mode": mode,
        "baseUrl": None,
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "headless": not bool(args.headful),
            "tempDir": str(LOCAL_TMP),
            "isolatedDataDir": False,
            "productionService": True,
            "productionDataWritesBlocked": True,
            "suggestionsBlocked": not bool(args.allow_suggestions),
            "tokenSupplied": False,
            "tokenMatchesBootstrap": None,
            "loginAttempted": False,
        },
        "preflight": None,
        "healthStart": None,
        "guards": None,
        "requests": [],
        "failedRequests": [],
        "pageErrors": [],
        "checks": {},
        "verdicts": {},
        "summary": None,
        "fatalError": None,
        "ok": False,
    }


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_local_temp()
    if not args.check_only and not args.confirmed:
        print(guard_message(), file=sys.stderr)
        return 2
    out = new_evidence(args)
    session = None
    health_client = None
    guard = None
    try:
        base, origin = normalize_base_url(args.base_url)
        out["baseUrl"] = base
        preflight = run_preflight(base, origin, args, out)
        session = preflight["session"]
        health_client = preflight["healthClient"]
        out["preflight"] = preflight["summary"]
        out["verdicts"]["preflight"] = finalize_verdict(preflight["checks"], preflight["warnings"], preflight["notes"])
        if preflight.get("fatal") is not None:
            out["fatalError"] = error_info(preflight["fatal"])
            return finish(out, args, 2)
        guard = RouteGuard(origin, allow_suggestions=args.allow_suggestions)
        if args.check_only:
            ok = run_check_only(args, base, preflight, guard, out)
        else:
            ok = run_full(args, base, preflight, guard, out)
        out["guards"] = guard.snapshot()
        out["ok"] = bool(ok)
        return finish(out, args, 0 if ok else 2)
    except Exception as error:
        out["fatalError"] = error_info(error)
        out["ok"] = False
        if guard is not None:
            out["guards"] = guard.snapshot()
        return finish(out, args, 2)
    finally:
        if session is not None:
            session.close()
        if health_client is not None:
            health_client.close()


if __name__ == "__main__":
    raise SystemExit(main())
