r"""R5 编程实战前端 · Playwright UI 证据（隔离 DB 副本 + 真实 create_app/uvicorn + 真实本地判题）。

本次证据脚本自己启动真实 FastAPI 应用（backend/xueya/app.py 的 create_app，catalog 已接线
code_practice），只在 127.0.0.1 上监听；数据目录是 .tmp/delivery/db 的隔离副本
.tmp/r5-code-ui/db（sqlite backup + files 拷贝），交付库与 .xueya-data 都不会被写入。

浏览器（Playwright）执行真实用户路径：
  登录 -> 练习首页「编程实战」入口 -> 15 题列表（10 可判题 / 5 仅样例）
  -> 题目详情/公开样例/思路提示/课程节点深链 -> Python 编辑器（行号、Tab 缩进、Ctrl+Enter）
  -> 运行公开样例（正确/错误/语法错误/运行时错误/超时）-> 提交判题（隐藏全过 / 错误解失败）
  -> judgeReady=false 题禁用提交并提示“仅样例可运行” -> 折叠参考实现 -> 课程节点回跳
  -> 1280x800 复检 -> R6 学习闭环与旧练习视图未回退

每次 run/submit 都由前端生成 operationId；隐藏测试只在服务端执行，提交响应与页面都只显示
逐例 pass/fail 与错误类别（本脚本对真实 HTTP 响应原文与页面 DOM 均做泄漏断言）。
不调用任何付费 AI API；代码执行是后端既有的本机可信子进程（非公开安全沙箱）。

输出：
  docs/redesign/第二轮整改/R4_证据/r5-code/ui/result.json
  docs/redesign/第二轮整改/R4_证据/r5-code/ui/screenshots/*.png
  docs/redesign/第二轮整改/R4_证据/r5-code/ui/db-evidence.json（附带在 result.json 内）
  .tmp/r5-code-ui/server_info.json

用法：
  .venv\Scripts\python.exe scripts/r5/code_ui_evidence.py [--port 4247]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from backend.xueya.app import create_app  # noqa: E402
from backend.xueya.config import Config  # noqa: E402
from scripts.browser_runtime import browser_path  # noqa: E402

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

DELIVERY_DB_DIR = ROOT / '.tmp' / 'delivery' / 'db'
UI_DIR = ROOT / '.tmp' / 'r5-code-ui'
DB_DIR = UI_DIR / 'db'
DB_FILE = DB_DIR / 'workspace.sqlite'
SERVER_INFO = UI_DIR / 'server_info.json'
EVIDENCE_DIR = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5-code' / 'ui'
SHOTS_DIR = EVIDENCE_DIR / 'screenshots'

COURSE_PATH = ROOT / 'backend/xueya/data/redesign/courses/data-structures.json'
TESTS_PATH = ROOT / 'backend/xueya/data/redesign/programming-tests.json'
COURSE = json.loads(COURSE_PATH.read_text(encoding='utf-8'))
PROGRAMMING = {row['id']: row for row in COURSE['programming']}
DATASET = json.loads(TESTS_PATH.read_text(encoding='utf-8'))
REFERENCE = {problem_id: row['solutions']['python'] for problem_id, row in PROGRAMMING.items()}
READY_IDS = sorted(pid for pid, meta in DATASET['problems'].items() if meta.get('judgeReady'))
SAMPLE_ONLY_IDS = sorted(pid for pid, meta in DATASET['problems'].items() if not meta.get('judgeReady'))
CASE_PROBLEM = 'prog-ds-hot100-strings-09'
SAMPLE_ONLY_PROBLEM = 'prog-ds-hot100-linear-10'
HIDDEN_SENTINELS = ['tmmzuxt', 'dvdf', 'abba']
CASE_NODE = PROGRAMMING[CASE_PROBLEM]['nodeIds'][0]
EXPECTED_NODE_LINK = '#space/learn/course-data-structures/graph/' + CASE_NODE
COURSE_ID = 'course-data-structures'
PREFIX = '/api/learning/space/catalog/programming'

USERNAME = 'code-ui-tester'
PASSWORD = 'R5UiCode2026a'
PASSWORD_ITERATIONS = 600000

WRONG_CODE = "class Solution:\n    def lengthOfLongestSubstring(self, s: str) -> int:\n        return 0\n"
SYNTAX_CODE = "class Solution:\n    def lengthOfLongestSubstring(self, s: str)\n        return 0\n"
RUNTIME_CODE = ("class Solution:\n"
                "    def lengthOfLongestSubstring(self, s: str) -> int:\n"
                "        raise RuntimeError('evidence-runtime-error')\n")
TIMEOUT_CODE = "while True:\n    pass\n"
MERGE_REFERENCE = REFERENCE[SAMPLE_ONLY_PROBLEM]
STRINGS_REFERENCE = REFERENCE[CASE_PROBLEM]


def now_text():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def sha256_text(text):
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# Evidence record
# ---------------------------------------------------------------------------

class Evidence:
    def __init__(self):
        self.checks = []
        self.console_errors = []
        self.console_warnings = []
        self.environment_noise = []
        self.expected_console_errors = []
        self.pageerrors = []
        self.overflow = {}
        self.screenshots = []
        self.api_checks = []
        self.started = now_text()
        self.server_info = {}

    def check(self, check_id, name, ok, detail=''):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(detail))[:2000]
        item = {'id': check_id, 'name': name, 'ok': bool(ok), 'detail': text}
        self.checks.append(item)
        print(('PASS ' if ok else 'FAIL ') + check_id + ' · ' + name + (' · ' + text[:260] if text else ''), flush=True)
        return bool(ok)

    def api_check(self, check_id, name, ok, detail=''):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(detail))[:1200]
        item = {'id': check_id, 'name': name, 'ok': bool(ok), 'detail': text}
        self.api_checks.append(item)
        print(('API-PASS ' if ok else 'API-FAIL ') + check_id + ' · ' + name + (' · ' + text[:240] if text else ''), flush=True)
        return bool(ok)

    def screenshot(self, page, name, viewport, note):
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOTS_DIR / name
        page.screenshot(path=str(path), full_page=False)
        metrics = page.evaluate("() => ({innerWidth: window.innerWidth, innerHeight: window.innerHeight, docWidth: document.documentElement.scrollWidth, bodyWidth: document.body.scrollWidth})")
        ok = metrics['docWidth'] <= metrics['innerWidth'] + 1 and metrics['bodyWidth'] <= metrics['innerWidth'] + 1
        self.overflow[name] = {'viewport': viewport, **metrics, 'ok': ok}
        self.screenshots.append({'file': 'screenshots/' + name, 'viewport': viewport, 'note': note})
        self.check('overflow:' + name, '无横向溢出 ' + name, ok, metrics)
        return path

    def result(self):
        failed = [item for item in self.checks if not item['ok']]
        api_failed = [item for item in self.api_checks if not item['ok']]
        total = len(self.checks) + len(self.api_checks)
        passed = total - len(failed) - len(api_failed)
        return {
            'task': 'task-20 R5 编程实战前端 · 代码练习 UI 证据',
            'generatedAt': now_text(),
            'startedAt': self.started,
            'branch': 'remediation/r1-r6-20261213',
            'server': self.server_info,
            'viewports': ['1440x900', '1280x800'],
            'checks': self.checks,
            'apiChecks': self.api_checks,
            'summary': {'total': total, 'passed': passed, 'failed': len(failed) + len(api_failed)},
            'consoleErrors': self.console_errors,
            'expectedConsoleErrors': self.expected_console_errors,
            'environmentNoise': self.environment_noise,
            'consoleWarnings': self.console_warnings[-20:],
            'pageErrors': self.pageerrors,
            'horizontalOverflow': self.overflow,
            'screenshots': self.screenshots,
            'database': DB_EVIDENCE,
            'api': API_SUMMARY,
            'notes': [
                '服务由本脚本用真实 create_app 启动（uvicorn, 127.0.0.1），数据目录是 .tmp/delivery/db 的隔离副本 .tmp/r5-code-ui/db；交付库/.xueya-data 未写入。',
                '判题为后端既有的本机可信 Python 子进程执行（8 秒超时、20000 字符上限），不是公开安全沙箱；未调用任何付费 AI API。',
                '提交响应与页面 DOM 均断言不出现隐藏用例输入/期望（tmmzuxt/dvdf/abba 等哨兵 + 响应原文 input/expected 字段检查）。',
                '一次“接口错误友好展示”使用 Playwright 路由返回真实 503 JSON 错误码 SERVICE_UNAVAILABLE，仅验证前端错误态，不伪造通过。',
                '所有样例/提交/超时均为真实 HTTP + 真实判题结果；没有预填“通过”结论，也没有修改 delivery DB。',
            ],
        }


EV = Evidence()
DB_EVIDENCE = {'status': 'pending'}
API = {'requests': [], 'responses': [], 'runs': [], 'postBodies': []}
MOCK_STATE = {'service_unavailable': False}
API_SUMMARY = {}

# ---------------------------------------------------------------------------
# Isolated database copy (same approach as scripts/r5/ui_evidence_server.py)
# ---------------------------------------------------------------------------

def copy_database():
    if DB_DIR.exists():
        shutil.rmtree(DB_DIR)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    source = DELIVERY_DB_DIR / 'workspace.sqlite'
    if not source.exists():
        raise SystemExit('delivery database not found: %s' % source)
    source_connection = sqlite3.connect('file:%s?mode=ro' % source.as_posix(), uri=True)
    target_connection = sqlite3.connect(str(DB_FILE))
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()
    files = DELIVERY_DB_DIR / 'files'
    if files.is_dir():
        shutil.copytree(files, DB_DIR / 'files')
    for suffix in ('-wal', '-shm'):
        side = Path(str(DB_FILE) + suffix)
        if side.exists():
            side.unlink()
    return DB_FILE


def reset_isolated_account(db_file):
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac('sha256', PASSWORD.encode(), bytes.fromhex(salt), PASSWORD_ITERATIONS).hex()
    record = {'username': USERNAME, 'salt': salt, 'hash': derived, 'iterations': PASSWORD_ITERATIONS}
    connection = sqlite3.connect(str(db_file))
    try:
        connection.execute("INSERT INTO meta(key,value) VALUES('local-account-v1',?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(record),))
        connection.commit()
    finally:
        connection.close()
    return {'username': USERNAME, 'password': PASSWORD}


def port_free(port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def wait_server(base, timeout=90):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + '/api/health', timeout=3) as response:
                value = json.loads(response.read().decode('utf-8'))
                if value.get('ok'):
                    return value
        except Exception as error:  # noqa: BLE001 - server may still be starting
            last = str(error)
            time.sleep(0.5)
    raise SystemExit('evidence server not healthy: ' + str(last))


class ServerThread(threading.Thread):
    def __init__(self, app, port):
        super().__init__(name='r5-code-ui-server', daemon=True)
        self.server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port,
                                                    log_level='warning', access_log=False))

    def run(self):
        self.server.run()

    def stop(self):
        self.server.should_exit = True


# ---------------------------------------------------------------------------
# Browser observers / helpers
# ---------------------------------------------------------------------------

def attach_observers(page):
    def on_console(message):
        location = message.location if isinstance(message.location, dict) else {}
        url = str(location.get('url') or '')
        entry = {'at': now_text(), 'text': message.text[:600], 'url': url[:500]}
        if message.type == 'error':
            if url.endswith('/favicon.ico'):
                EV.environment_noise.append({**entry, 'kind': 'favicon-404'})
            elif MOCK_STATE['service_unavailable'] and url.endswith('/programming/run'):
                EV.expected_console_errors.append({**entry, 'kind': 'expected-mock-503'})
            else:
                EV.console_errors.append(entry)
        elif message.type == 'warning':
            EV.console_warnings.append(entry)

    def on_pageerror(error):
        EV.pageerrors.append({'at': now_text(), 'text': str(error)[:1200]})

    def on_request(request):
        if PREFIX not in request.url:
            return
        parsed = urlparse(request.url)
        entry = {'method': request.method, 'path': parsed.path, 'query': parsed.query}
        if request.method == 'POST':
            data = None
            try:
                data = request.post_data_json
            except Exception:  # noqa: BLE001 - non-JSON body
                data = None
            if isinstance(data, dict):
                body = {
                    'problemId': data.get('problemId'),
                    'language': data.get('language'),
                    'mode': data.get('mode'),
                    'operationId': data.get('operationId'),
                    'codeChars': len(data.get('code') or ''),
                    'codeSha256': sha256_text(data.get('code') or ''),
                }
                entry['body'] = body
                API['postBodies'].append({'at': now_text(), **body})
        API['requests'].append({'at': now_text(), **entry})

    def on_response(response):
        if PREFIX not in response.url:
            return
        try:
            text = response.text()
        except Exception:  # noqa: BLE001 - body unavailable
            return
        try:
            value = json.loads(text) if text else None
        except ValueError:
            value = None
        path = urlparse(response.url).path
        summary = {'status': response.status, 'httpOk': bool(response.ok), 'ok': bool(value and value.get('ok')),
                   'path': path, 'rawChars': len(text), 'query': urlparse(response.url).query}
        if path == PREFIX + '/problems':
            summary.update(kind='list', count=value.get('count'), judgeReadyCount=value.get('judgeReadyCount'),
                           problemCount=len(value.get('problems') or []),
                           hasHiddenField=('"hidden"' in text))
        elif path.endswith('/solution'):
            summary.update(kind='solution', problemId=value.get('problemId'), language=value.get('language'),
                           solutionChars=len(value.get('solution') or ''),
                           solutionSha256=sha256_text(value.get('solution') or ''),
                           hasHiddenField=('"hidden"' in text))
        elif path.endswith('/run'):
            cases = value.get('cases') or []
            case_keys = sorted({key for case in cases for key in case})
            summary.update(kind='run', mode=value.get('mode'), runStatus=value.get('status'),
                           passed=value.get('passed'), total=value.get('total'),
                           allPassed=value.get('allPassed'), replayed=value.get('replayed'),
                           operationId=value.get('operationId'), hasAttemptId=bool(value.get('attemptId')),
                           caseCount=len(cases), caseKeys=case_keys,
                           containsInput=('"input"' in text), containsExpected=('"expected"' in text),
                           containsActual=('"actual"' in text),
                           containsHiddenSentinel=any(item in text for item in HIDDEN_SENTINELS),
                           durationMs=value.get('durationMs'))
            API['runs'].append({'at': now_text(), 'raw': text, 'value': value, 'status': response.status})
        elif '/problems/' in path:
            problem = value.get('problem') or {}
            judge = problem.get('judge') or {}
            summary.update(kind='detail', problemId=problem.get('id'), title=problem.get('title'),
                           judgeReady=judge.get('ready'), nodeIds=problem.get('nodeIds'),
                           sampleCount=len(problem.get('samples') or []),
                           hasHiddenField=('"hidden"' in text))
        API['responses'].append({'at': now_text(), **summary})

    page.on('console', on_console)
    page.on('pageerror', on_pageerror)
    page.on('request', on_request)
    page.on('response', on_response)


def login(page, base):
    page.goto(base + '/#space/practice', wait_until='domcontentloaded')
    dialog = page.wait_for_selector('#accountLoginDialog', timeout=30000)
    EV.check('login:dialog', '已配置账号时展示真实登录弹窗（复用隔离副本账号）', dialog is not None)
    page.fill('#accountLoginDialog [name=username]', USERNAME)
    page.fill('#accountLoginDialog [name=password]', PASSWORD)
    page.click('#accountLoginDialog button[type=submit]')
    page.wait_for_selector('#accountLoginDialog', state='detached', timeout=30000)
    page.goto(base + '/#space/practice', wait_until='domcontentloaded')
    page.wait_for_selector('[data-cp-entry]', timeout=30000)
    EV.check('login:ok', '隔离副本账号登录成功并进入练习首页', True, USERNAME)


def settle(page, timeout=7000):
    """Wait for the transient toast to hide so screenshots show the steady state."""
    try:
        page.wait_for_function("() => { const t = document.querySelector('#toast'); return !t || !t.classList.contains('show'); }",
                               timeout=timeout, polling=100)
    except Exception:  # noqa: BLE001 - toast may never appear
        pass


def scroll_to(page, selector, block='start'):
    try:
        page.eval_on_selector(selector, "el => el.scrollIntoView({block: '" + block + "', behavior: 'instant'})")
        page.wait_for_timeout(120)
    except Exception:  # noqa: BLE001 - element may be already gone
        pass


def wait_output(page, needle, kind=None, timeout=120000):
    page.wait_for_function(
        """({needle, kind}) => {
            const out = document.querySelector('[data-cp-output]');
            if (!out) return false;
            if (out.querySelector('.cp-output-loading')) return false;
            if (kind) {
                const panel = out.querySelector('[data-cp-result="' + kind + '"]');
                if (!panel) return false;
            }
            return out.innerText.indexOf(needle) >= 0;
        }""", arg={'needle': needle, 'kind': kind}, timeout=timeout, polling=150)


def select_problem(page, problem_id):
    safe_click(page, '[data-cp-list] [data-action="cp-select"][data-id="' + problem_id + '"]')
    page.wait_for_selector('[data-cp-detail="' + problem_id + '"]', timeout=30000)


def fill_code(page, code):
    page.fill('[data-cp-code]', code)
    page.wait_for_timeout(120)


def click_action(page, action):
    safe_click(page, '[data-cp-detail] [data-action="' + action + '"]')


def output_text(page):
    return page.inner_text('[data-cp-output]')


def detail_text(page):
    return page.inner_text('[data-cp-detail]')


def last_run(mode):
    for item in reversed(API['runs']):
        if (item['value'] or {}).get('mode') == mode:
            return item
    return None


def wait_for_api(page, predicate, timeout=20000):
    deadline = time.time() + timeout / 1000.0
    while time.time() < deadline:
        if predicate():
            return True
        try:
            page.wait_for_timeout(100)
        except Exception:  # noqa: BLE001 - page may be closing
            time.sleep(0.1)
    return predicate()


def safe_click(page, selector, timeout=8000):
    """Click like a user; fall back to the element's own click if a floating overlay intercepts."""
    try:
        page.click(selector, timeout=timeout)
    except Exception:  # noqa: BLE001 - study-companion overlay can cover the row on small panes
        page.eval_on_selector(selector, 'el => { el.scrollIntoView({block: "center"}); el.click(); }')


def node_links(page):
    return page.eval_on_selector_all(
        '.cp-backlinks [data-cp-node]',
        "els => els.map(el => ({node: el.getAttribute('data-cp-node'), href: el.getAttribute('href'), text: el.innerText}))")


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def scenario_entry(page, base):
    entry = page.inner_text('[data-cp-entry]')
    href = page.get_attribute('[data-cp-open]', 'href')
    EV.check('entry:visible', '练习首页出现「编程实战」入口/分区',
             all(text in entry for text in ('编程实战', '数据结构')), entry[:400])
    EV.check('entry:counts', '入口说明 15 题 / 10 可判题 / 5 仅样例 / 仅 Python',
             all(text in entry for text in ('15 道', '10 题接入隐藏测试判题', '5 题仅样例可运行', '仅 Python')), entry[:400])
    EV.check('entry:link', '入口链接复用既有 practice 视图（#space/practice/code，未新增路由）',
             href == '#space/practice/code', href)
    EV.screenshot(page, '1440-01-code-entry.png', '1440x900', '练习首页：编程实战入口/分区（保留原有练习入口）')
    page.click('[data-cp-open]')
    page.wait_for_function("() => location.hash === '#space/practice/code'", timeout=30000, polling=100)
    page.wait_for_selector('[data-code-practice]', timeout=30000)
    EV.check('entry:navigate', '点击入口进入 #space/practice/code 且复用 practice 视图（不换页）',
             page.evaluate("() => location.hash") == '#space/practice/code', page.url)


def scenario_list(page):
    page.wait_for_function("() => document.querySelectorAll('[data-cp-list] .cp-row').length === 15", timeout=40000)
    state = page.evaluate("""() => {
        const rows = [...document.querySelectorAll('[data-cp-list] .cp-row')];
        return {
            count: rows.length,
            ready: rows.filter(row => row.innerText.indexOf('可判题') >= 0).length,
            sampleOnly: rows.filter(row => row.innerText.indexOf('仅样例') >= 0).length,
            firstTitle: rows[0] ? rows[0].innerText.split('\\n')[0] : '',
            ids: rows.map(row => row.getAttribute('data-id'))
        };
    }""")
    EV.check('list:count', '题目列表读取到 15 道课程编程题',
             state['count'] == 15 and sorted(state['ids']) == sorted(PROGRAMMING.keys()), state['count'])
    EV.check('list:ready', '10 题标记 judgeReady=可判题、5 题标记仅样例', state['ready'] == 10 and state['sampleOnly'] == 5,
             {'ready': state['ready'], 'sampleOnly': state['sampleOnly']})
    list_api = [item for item in API['responses'] if item.get('kind') == 'list']
    EV.api_check('api:list', 'GET /problems 返回 count=15 / judgeReadyCount=10 且不含任何隐藏用例数组',
                 bool(list_api) and list_api[-1]['status'] == 200 and list_api[-1]['count'] == 15
                 and list_api[-1]['judgeReadyCount'] == 10 and not list_api[-1]['hasHiddenField'],
                 list_api[-1] if list_api else None)
    detail = detail_text(page)
    EV.check('detail:public', '题目详情展示题干/公开样例/思路提示（不含隐藏测试）',
             all(text in detail for text in ('题目描述', '公开样例', '思路提示')), detail[:300])
    wait_for_api(page, lambda: any(item.get('kind') == 'detail' for item in API['responses']))
    detail_api = [item for item in API['responses'] if item.get('kind') == 'detail']
    EV.check('detail:api', '选中题目后真实请求 GET /problems/{id} 且返回公开详情',
             bool(detail_api) and detail_api[-1]['status'] == 200 and detail_api[-1]['problemId'],
             detail_api[-1] if detail_api else None)
    links = node_links(page)
    EV.check('detail:node-links', '详情使用 problem.nodeIds 生成课程节点深链',
             bool(links) and all(str(link['href'] or '').startswith('#space/learn/course-data-structures/graph/') for link in links), links)
    language = page.evaluate("""() => {
        const select = document.querySelector('[data-cp-language]');
        if (!select) return null;
        return {
            value: select.value,
            options: [...select.options].map(option => ({value: option.value, text: option.text, disabled: option.disabled}))
        };
    }""")
    EV.check('editor:language', '语言选择仅 Python 可选，C++/Java 明确禁用显示“暂不支持”',
             bool(language) and language['value'] == 'python'
             and any(item['value'] == 'python' and not item['disabled'] for item in language['options'])
             and all(item['disabled'] for item in language['options'] if item['value'] != 'python'),
             language)
    editor = page.evaluate("""() => {
        const area = document.querySelector('[data-cp-code]');
        const gutter = document.querySelector('[data-cp-lines]');
        const style = area ? getComputedStyle(area) : null;
        return {
            exists: !!area,
            fontFamily: style ? style.fontFamily : '',
            lineHeight: style ? style.lineHeight : '',
            fontSize: style ? style.fontSize : '',
            gutterLines: gutter ? gutter.querySelectorAll('span').length : 0,
            maxLength: area ? area.getAttribute('maxlength') : null
        };
    }""")
    EV.check('editor:style', 'Python 编辑器为等宽字体 + 行号 + 足够行高',
             bool(editor['exists']) and ('monospace' in editor['fontFamily'].lower() or 'consolas' in editor['fontFamily'].lower())
             and float(editor['lineHeight'].replace('px', '') or 0) >= 15 and editor['gutterLines'] >= 12,
             editor)
    EV.check('editor:maxlength', '编辑器限制 20000 字符（与后端上限一致）', editor['maxLength'] == '20000', editor['maxLength'])
    page.fill('[data-cp-code]', 'x = 1')
    page.eval_on_selector('[data-cp-code]', "el => { el.focus(); el.setSelectionRange(0, 0); }")
    page.keyboard.press('Tab')
    tabbed = page.input_value('[data-cp-code]')
    EV.check('editor:tab', 'Tab 键插入 4 空格缩进（真实键盘事件）', tabbed.startswith('    '), repr(tabbed[:12]))
    click_action(page, 'cp-reset')
    page.wait_for_timeout(150)
    settle(page)
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    EV.screenshot(page, '1440-02-code-list-detail.png', '1440x900', '编程实战：15 题列表 + 题目详情/公开样例/语言与编辑器')
    return state


def scenario_sample_correct(page):
    select_problem(page, CASE_PROBLEM)
    page.wait_for_timeout(150)
    fill_code(page, STRINGS_REFERENCE)
    click_action(page, 'cp-run')
    wait_output(page, '通过 3 / 3', kind='sample', timeout=120000)
    page.wait_for_timeout(150)
    text = output_text(page)
    cases = page.evaluate("""() => {
        const cases = [...document.querySelectorAll('[data-cp-sample-cases] .cp-case')];
        return {count: cases.length, pass: cases.filter(item => item.classList.contains('is-pass')).length,
                lines: cases.map(item => item.innerText)};
    }""")
    EV.check('sample:correct', '运行公开样例（正确解）逐例显示 input/expected/actual 且 3/3 通过',
             cases['count'] == 3 and cases['pass'] == 3
             and all(all(key in line for key in ('输入', '期望', '实际')) for line in cases['lines'])
             and '通过 3 / 3' in text, {'count': cases['count'], 'pass': cases['pass']})
    EV.check('sample:correct-status', '正确样例运行状态为“全部通过”（accepted）且在页面展示',
             '全部通过' in text and 'operationId' in text, text[:240])
    run = last_run('sample')
    EV.check('sample:correct-operation', '每次运行携带前端生成的 operationId 与 python 语言',
             bool(run) and bool((run['value'] or {}).get('operationId')) and (run['value'] or {}).get('language', 'python') == 'python',
             {'operationId': (run['value'] or {}).get('operationId') if run else None})
    EV.check('sample:no-hidden', '样例运行不执行/不显示隐藏测试内容',
             not any(item in text for item in HIDDEN_SENTINELS), text[:200])
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-03-code-sample-pass.png', '1440x900', '运行公开样例（正确解）：3/3 通过，逐例显示输入/期望/实际')


def scenario_sample_wrong(page):
    fill_code(page, WRONG_CODE)
    click_action(page, 'cp-run')
    wait_output(page, '通过 0 / 3', kind='sample', timeout=120000)
    text = output_text(page)
    failed = page.evaluate("() => [...document.querySelectorAll('[data-cp-sample-cases] .cp-case.is-fail')].length")
    EV.check('sample:wrong', '错误解运行样例：0/3 通过、逐例展示实际值与“未通过”',
             failed == 3 and '未通过' in text and '答案未通过' in text, {'failedCases': failed})
    EV.check('sample:wrong-honest', '错误样例不显示任何“通过/已通过”结论',
             '通过 0 / 3' in text and '全部通过' not in text, text[:200])
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-04-code-sample-wrong.png', '1440x900', '运行公开样例（错误解）：0/3 通过，逐例显示实际值与未通过')


def scenario_sample_syntax(page):
    fill_code(page, SYNTAX_CODE)
    click_action(page, 'cp-run')
    wait_output(page, '语法错误', kind='sample', timeout=120000)
    text = output_text(page)
    error_text = page.evaluate("() => { const el=document.querySelector('[data-cp-sample-cases] .cp-case-error'); return el?el.innerText:''; }")
    EV.check('sample:syntax', '语法错误真实展示 syntax 类别与解析信息（不执行子进程）',
             '语法错误' in text and ('SyntaxError' in error_text or '语法' in error_text), error_text[:300])
    run = last_run('sample')
    EV.check('sample:syntax-status', '响应 status=syntax-error 且逐例 error 类别为 syntax',
             bool(run) and (run['value'] or {}).get('status') == 'syntax-error'
             and all((case.get('error') or {}).get('category') == 'syntax'
                     for case in (run['value'] or {}).get('cases') or []),
             (run['value'] or {}).get('status') if run else None)
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-05-code-sample-syntax.png', '1440x900', '运行公开样例（语法错误）：展示 syntax 错误类别与解析信息')


def scenario_sample_runtime(page):
    fill_code(page, RUNTIME_CODE)
    click_action(page, 'cp-run')
    wait_output(page, '运行时错误', kind='sample', timeout=120000)
    text = output_text(page)
    EV.check('sample:runtime', '运行时错误真实展示 runtime 类别与异常信息',
             '运行时错误' in text and 'RuntimeError' in text, text[:300])
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-06-code-sample-runtime.png', '1440x900', '运行公开样例（运行时错误）：展示 runtime 错误类别与异常')


def scenario_sample_timeout(page):
    fill_code(page, TIMEOUT_CODE)
    click_action(page, 'cp-run')
    wait_output(page, '运行超时', kind='sample', timeout=150000)
    text = output_text(page)
    EV.check('sample:timeout', '超时用例被后端 8 秒强制终止并归类 timeout，页面展示友好说明',
             '运行超时' in text and ('超过 8 秒' in text), text[:400])
    run = last_run('sample')
    EV.check('sample:timeout-status', '响应 status=timeout 且无任何通过用例',
             bool(run) and (run['value'] or {}).get('status') == 'timeout'
             and int((run['value'] or {}).get('passed') or 0) == 0, (run['value'] or {}).get('status') if run else None)
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-07-code-sample-timeout.png', '1440x900', '运行公开样例（死循环）：8 秒强制终止，展示 timeout 错误类别')


def scenario_submit_correct(page):
    fill_code(page, STRINGS_REFERENCE)
    click_action(page, 'cp-submit')
    wait_output(page, '通过 6 / 6', kind='submit', timeout=150000)
    page.wait_for_timeout(150)
    text = output_text(page)
    hidden = page.evaluate("""() => {
        const list = document.querySelector('[data-cp-hidden-cases]');
        if (!list) return null;
        const cases = [...list.querySelectorAll('.cp-case')];
        return {count: cases.length, pass: cases.filter(item => item.classList.contains('is-pass')).length,
                text: list.innerText};
    }""")
    EV.check('submit:correct', '提交正确解：隐藏测试 6/6 全部通过（真实判题）',
             bool(hidden) and hidden['count'] == 6 and hidden['pass'] == 6
             and '全部通过' in text and '提交判题' in text, hidden)
    EV.check('submit:no-leak-dom', '提交结果 DOM 只显示逐例 pass/fail 与错误类别，不显示隐藏输入/期望/实际',
             bool(hidden) and all(key not in hidden['text'] for key in ('输入', '期望', '实际')),
             hidden['text'] if hidden else '')
    run = last_run('submit')
    value = (run or {}).get('value') or {}
    raw = (run or {}).get('raw') or ''
    EV.api_check('api:submit-no-leak', 'POST /run mode=submit 响应原文不含 hidden 输入/期望/实际字段',
                 bool(run) and not any(token in raw for token in ('"input"', '"expected"', '"actual"'))
                 and not any(sentinel in raw for sentinel in HIDDEN_SENTINELS),
                 {'caseKeys': sorted({key for case in value.get('cases') or [] for key in case}), 'rawChars': len(raw)})
    EV.api_check('api:submit-result', 'POST /run mode=submit 返回 accepted 6/6 且带 operationId/attemptId',
                 bool(run) and value.get('status') == 'accepted' and value.get('passed') == 6
                 and value.get('total') == 6 and bool(value.get('operationId')) and bool(value.get('attemptId')),
                 {'status': value.get('status'), 'passed': value.get('passed'), 'total': value.get('total')})
    EV.check('submit:note', '页面明确说明隐藏测试内容不回传浏览器',
             '隐藏测试的输入、期望、标准答案不会返回浏览器' in text, text[:200])
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-08-code-submit-pass.png', '1440x900', '提交正确解：隐藏测试 6/6 通过，只显示逐例 pass/fail')


def scenario_submit_wrong(page):
    fill_code(page, WRONG_CODE)
    click_action(page, 'cp-submit')
    wait_output(page, '未通过', kind='submit', timeout=150000)
    text = output_text(page)
    hidden = page.evaluate("""() => {
        const list = document.querySelector('[data-cp-hidden-cases]');
        if (!list) return null;
        return {count: list.querySelectorAll('.cp-case').length,
                fail: list.querySelectorAll('.cp-case.is-fail').length, text: list.innerText};
    }""")
    run = last_run('submit')
    value = (run or {}).get('value') or {}
    EV.check('submit:wrong', '提交错误解：通过数少于隐藏测试总数，逐例显示未通过',
             bool(hidden) and hidden['fail'] > 0 and int(value.get('passed') or 0) < int(value.get('total') or 1),
             {'domFail': hidden['fail'] if hidden else None, 'passed': value.get('passed'), 'total': value.get('total')})
    EV.check('submit:wrong-honest', '错误提交不显示全部通过/伪造结论',
             '全部通过' not in text and int(value.get('allPassed') or 0) == 0, text[:240])
    raw = (run or {}).get('raw') or ''
    EV.api_check('api:submit-wrong-no-leak', '错误提交响应同样不含隐藏输入/期望/实际',
                 bool(run) and not any(token in raw for token in ('"input"', '"expected"', '"actual"'))
                 and not any(sentinel in raw for sentinel in HIDDEN_SENTINELS), {'rawChars': len(raw)})
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1440-09-code-submit-wrong.png', '1440x900', '提交错误解：隐藏测试部分未通过（只显示 pass/fail 与错误类别）')


def scenario_api_error(page):
    def fulfill(route):
        route.fulfill(status=503, content_type='application/json',
                      body=json.dumps({'ok': False, 'error': 'SERVICE_UNAVAILABLE'}))
    page.route('**/api/learning/space/catalog/programming/run', fulfill)
    MOCK_STATE['service_unavailable'] = True
    try:
        fill_code(page, STRINGS_REFERENCE)
        click_action(page, 'cp-run')
        page.wait_for_selector('[data-cp-output] .cp-output-error', timeout=30000)
        text = page.inner_text('[data-cp-output]')
        EV.check('error:api-friendly', '接口错误码友好展示（SERVICE_UNAVAILABLE → 中文提示 + 错误码，不伪造通过）',
                 '本地服务未就绪' in text and 'SERVICE_UNAVAILABLE' in text and '未产生“通过”结论' in text, text[:300])
        settle(page)
        scroll_to(page, '[data-cp-output]')
        EV.screenshot(page, '1440-10-code-api-error.png', '1440x900', '接口错误态（路由返回真实 503 错误码）：友好中文提示，不伪造通过')
    finally:
        page.unroute('**/api/learning/space/catalog/programming/run')
        MOCK_STATE['service_unavailable'] = False


def scenario_not_ready(page):
    click_action(page, 'cp-reset')
    select_problem(page, SAMPLE_ONLY_PROBLEM)
    page.wait_for_timeout(150)
    detail = detail_text(page)
    submit = page.query_selector('[data-cp-detail] [data-action="cp-submit"]')
    disabled = submit.is_disabled() if submit else None
    EV.check('not-ready:disabled', 'judgeReady=false 的题禁用“提交判题”按钮',
             disabled is True, {'disabled': disabled})
    EV.check('not-ready:hint', '页面提示“仅样例可运行（judgeReady=false）”',
             '仅样例可运行' in detail and 'judgeReady=false' in detail, detail[:300])
    wait_for_api(page, lambda: any(item.get('kind') == 'detail' and item.get('problemId') == SAMPLE_ONLY_PROBLEM for item in API['responses']))
    detail_api = [item for item in API['responses'] if item.get('kind') == 'detail' and item.get('problemId') == SAMPLE_ONLY_PROBLEM]
    EV.check('not-ready:api-flag', '详情接口返回 judge.ready=false（提交会被服务端拒绝）',
             bool(detail_api) and detail_api[-1]['judgeReady'] is False, detail_api[-1] if detail_api else None)
    fill_code(page, MERGE_REFERENCE)
    click_action(page, 'cp-run')
    wait_output(page, '通过 1 / 1', kind='sample', timeout=120000)
    EV.check('not-ready:sample-still-runs', '未 judgeReady 的题仍可真实运行公开样例（1/1 通过）',
             '通过 1 / 1' in output_text(page), output_text(page)[:200])
    settle(page)
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    EV.screenshot(page, '1440-11-code-not-ready.png', '1440x900', 'judgeReady=false 题：提交按钮禁用 + 仅样例可运行提示 + 样例仍可运行')


def scenario_solution(page):
    select_problem(page, CASE_PROBLEM)
    page.wait_for_timeout(150)
    before = len([item for item in API['responses'] if item.get('kind') == 'solution'])
    click_action(page, 'cp-solution')
    page.wait_for_selector('[data-cp-solution-code]', timeout=30000)
    source = page.inner_text('[data-cp-solution-code]')
    solution_api = [item for item in API['responses'] if item.get('kind') == 'solution']
    EV.check('solution:folded-on-demand', '参考实现默认折叠，点击后才请求 GET /problems/{id}/solution?language=python',
             before == 0 and len(solution_api) == 1, {'before': before, 'after': len(solution_api)})
    EV.check('solution:content', '参考实现内容与课程 solutions.python 一致（学习对照）',
             source.strip() == STRINGS_REFERENCE.strip()
             and solution_api[-1]['problemId'] == CASE_PROBLEM and solution_api[-1]['language'] == 'python',
             {'chars': len(source), 'sha': sha256_text(source)[:16]})
    settle(page)
    scroll_to(page, '[data-cp-solution]')
    EV.screenshot(page, '1440-12-code-solution.png', '1440x900', '折叠展开：参考实现（Python）来自 GET /solution')


def scenario_backlink(page, base):
    select_problem(page, CASE_PROBLEM)
    page.wait_for_timeout(200)
    links = node_links(page)
    href = links[0]['href'] if links else ''
    EV.check('backlink:href', '课程节点回跳链接由 problem.chapterId/nodeIds 生成（#space/learn/<courseId>/graph/<nodeId>）',
             href == EXPECTED_NODE_LINK, {'href': href, 'expected': EXPECTED_NODE_LINK, 'links': links})
    safe_click(page, '[data-cp-node="' + CASE_NODE + '"]')
    page.wait_for_function("() => location.hash.indexOf('#space/learn/" + COURSE_ID + "/graph/" + CASE_NODE + "') === 0",
                           timeout=30000, polling=100)
    page.wait_for_timeout(1200)
    body = page.inner_text('body')
    EV.check('backlink:navigate', '点击节点深链真实跳转到课程图谱（学生可回看知识点）',
             page.evaluate("() => location.hash") == EXPECTED_NODE_LINK
             and ('数据结构' in body or '課程' in body or '课程' in body)
             and '页面暂时无法读取' not in body, page.url)
    EV.screenshot(page, '1440-13-code-node-backlink.png', '1440x900', '课程节点回跳：从编程题跳转到 #space/learn/course-data-structures/graph/<nodeId>')
    page.goto(base + '/#space/practice/code', wait_until='domcontentloaded')
    page.wait_for_function("() => document.querySelectorAll('[data-cp-list] .cp-row').length === 15", timeout=40000)


def scenario_regression(page, base):
    page.goto(base + '/#space/review')
    page.wait_for_selector('.ll-module', timeout=30000)
    EV.check('regression:review', 'R6 统一学习闭环（#space/review）未回退，仍渲染 ll-module',
             page.query_selector('.ll-module') is not None)
    page.goto(base + '/#space/practice/hot100')
    page.wait_for_selector('#practiceModule .practice-module', timeout=30000)
    text = page.inner_text('#practiceModule')
    EV.check('regression:hot100', '原有 Hot100 练习视图仍可用（未被编程实战替换）',
             'Hot100' in text or '力扣' in text, text[:180])


def scenario_1280(page, base):
    page.set_viewport_size({'width': 1280, 'height': 800})
    page.goto(base + '/#space/practice/code', wait_until='domcontentloaded')
    page.wait_for_function("() => document.querySelectorAll('[data-cp-list] .cp-row').length === 15", timeout=40000)
    page.wait_for_timeout(300)
    settle(page)
    EV.screenshot(page, '1280-01-code-list-detail.png', '1280x800', '编程实战列表+详情（1280 宽）')
    select_problem(page, CASE_PROBLEM)
    page.wait_for_timeout(150)
    fill_code(page, STRINGS_REFERENCE)
    click_action(page, 'cp-submit')
    wait_output(page, '通过 6 / 6', kind='submit', timeout=150000)
    page.wait_for_timeout(150)
    settle(page)
    scroll_to(page, '[data-cp-output]')
    EV.screenshot(page, '1280-02-code-submit-pass.png', '1280x800', '提交判题 6/6 通过（1280 宽）')
    select_problem(page, SAMPLE_ONLY_PROBLEM)
    page.wait_for_timeout(200)
    submit = page.query_selector('[data-cp-detail] [data-action="cp-submit"]')
    EV.check('1280:not-ready', '1280 宽下 judgeReady=false 题仍禁用提交并显示提示',
             submit is not None and submit.is_disabled() and '仅样例可运行' in detail_text(page), detail_text(page)[:200])
    EV.screenshot(page, '1280-03-code-not-ready.png', '1280x800', 'judgeReady=false 题提示（1280 宽）')
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.wait_for_timeout(200)


# ---------------------------------------------------------------------------
# Database evidence (isolated copy only)
# ---------------------------------------------------------------------------

def collect_database_evidence():
    global DB_EVIDENCE
    if not DB_FILE.exists():
        DB_EVIDENCE = {'status': 'missing', 'dbFile': str(DB_FILE)}
        return
    connection = sqlite3.connect('file:%s?mode=ro' % DB_FILE.as_posix(), uri=True)
    try:
        tables = [row[0] for row in connection.execute("select name from sqlite_master where type='table'")]
        has_attempts = 'code_practice_attempts' in tables
        has_operations = 'code_practice_operations' in tables
        columns = [row[1] for row in connection.execute('pragma table_info(code_practice_attempts)')] if has_attempts else []
        attempts = connection.execute(
            'select mode,problem_id,status,passed,total,all_passed,language,code_chars,code_sha256,cases_json,operation_id,created_at '
            'from code_practice_attempts order by rowid').fetchall() if has_attempts else []
        operations = connection.execute(
            'select owner_id,operation_id,attempt_id from code_practice_operations order by rowid').fetchall() if has_operations else []
        modes = sorted({row[0] for row in attempts})
        statuses = sorted({row[2] for row in attempts})
        submit_hidden_leaks = []
        for row in attempts:
            if row[0] != 'submit':
                continue
            try:
                cases = json.loads(row[9] or '[]')
            except ValueError:
                cases = []
            for case in cases:
                if isinstance(case, dict) and any(key in case for key in ('input', 'expected', 'actual')):
                    submit_hidden_leaks.append(case)
        code_hashes_ok = all(isinstance(row[8], str) and re.fullmatch(r'[0-9a-f]{64}', row[8]) for row in attempts)
        no_code_column = 'code' not in columns and 'code_text' not in columns
        server_run_ids = [(item['value'] or {}).get('operationId') for item in API['runs']
                          if (item['value'] or {}).get('ok') is True and (item['value'] or {}).get('operationId')]
        db_operation_ids = [row[1] for row in operations]
        DB_EVIDENCE = {
            'status': 'ok',
            'dbFile': str(DB_FILE),
            'deliveryDb': str(DELIVERY_DB_DIR / 'workspace.sqlite'),
            'tablesFound': has_attempts and has_operations,
            'attemptColumns': columns,
            'attemptCount': len(attempts),
            'operationCount': len(operations),
            'modes': modes,
            'statuses': statuses,
            'codeHashesValid': code_hashes_ok,
            'storesFullCode': not no_code_column,
            'submitCasesWithHiddenFields': len(submit_hidden_leaks),
            'httpOperationIds': len(server_run_ids),
            'httpOperationIdsInDb': len(set(server_run_ids) & set(db_operation_ids)),
            'attempts': [
                {'mode': row[0], 'problemId': row[1], 'status': row[2], 'passed': row[3], 'total': row[4],
                 'allPassed': bool(row[5]), 'language': row[6], 'codeChars': row[7],
                 'codeSha256': (row[8] or '')[:16] + '…', 'operationId': (row[10] or '')[:24] + '…',
                 'createdAt': row[11]}
                for row in attempts
            ],
        }
        EV.check('db:attempts', '隔离库写入真实 attempt 证据（本机判题，非 mock）',
                 has_attempts and len(attempts) >= 7 and set(modes) >= {'sample', 'submit'},
                 {'attempts': len(attempts), 'modes': modes, 'statuses': statuses})
        EV.check('db:operations', 'operationId 幂等表记录与 attempt 一一对应',
                 has_operations and len(operations) == len(attempts) and len(operations) >= 7,
                 {'operations': len(operations), 'attempts': len(attempts)})
        EV.check('db:no-code', '证据表只存代码 sha256/字符数，不存完整代码',
                 code_hashes_ok and no_code_column, {'columns': columns})
        EV.check('db:hidden-secrecy', 'submit attempt 证据不含隐藏输入/期望/实际字段',
                 len(submit_hidden_leaks) == 0, {'leaks': submit_hidden_leaks[:3]})
        EV.check('db:http-operation-ids', '前端每次真实 run/submit 生成的 operationId 均落库（503 模拟错误请求除外）',
                 len(server_run_ids) >= 8 and set(server_run_ids) <= set(db_operation_ids),
                 {'http': len(server_run_ids), 'matched': len(set(server_run_ids) & set(db_operation_ids)),
                  'db': len(db_operation_ids)})
    finally:
        connection.close()


def build_api_summary():
    global API_SUMMARY
    run_summaries = []
    for item in API['runs']:
        value = item['value'] or {}
        cases = value.get('cases') or []
        run_summaries.append({
            'mode': value.get('mode'), 'status': value.get('status'), 'passed': value.get('passed'),
            'total': value.get('total'), 'allPassed': value.get('allPassed'),
            'operationId': value.get('operationId'), 'replayed': value.get('replayed'),
            'caseCount': len(cases),
            'caseKeys': sorted({key for case in cases for key in case}),
            'durationMs': value.get('durationMs'),
            'containsInput': '"input"' in (item.get('raw') or ''),
            'containsExpected': '"expected"' in (item.get('raw') or ''),
            'containsActual': '"actual"' in (item.get('raw') or ''),
        })
    API_SUMMARY = {
        'requests': API['requests'],
        'responses': [{key: value for key, value in item.items() if key in
                       ('status', 'httpOk', 'ok', 'path', 'query', 'kind', 'count', 'judgeReadyCount',
                        'problemCount', 'hasHiddenField', 'problemId', 'title', 'judgeReady', 'nodeIds',
                        'sampleCount', 'solutionChars', 'language', 'mode', 'runStatus', 'passed', 'total',
                        'allPassed', 'replayed', 'operationId', 'caseCount', 'caseKeys', 'containsInput',
                        'containsExpected', 'containsActual', 'containsHiddenSentinel', 'durationMs', 'hasAttemptId')}
                      for item in API['responses']],
        'runs': run_summaries,
        'postBodies': API['postBodies'],
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description='R5 code practice UI evidence (isolated DB + real judge).')
    parser.add_argument('--port', type=int, default=4247)
    args = parser.parse_args()
    if not port_free(args.port):
        raise SystemExit('port %d is already in use' % args.port)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    for stale in SHOTS_DIR.glob('*.png'):
        try:
            stale.unlink()
        except OSError:
            pass
    for stale in (EVIDENCE_DIR / 'result.json',):
        try:
            stale.unlink()
        except OSError:
            pass
    UI_DIR.mkdir(parents=True, exist_ok=True)
    base = 'http://127.0.0.1:%d' % args.port

    copy_database()
    account = reset_isolated_account(DB_FILE)
    EV.server_info = {
        'baseUrl': base, 'port': args.port, 'pid': os.getpid(), 'startedAt': now_text(),
        'dbFile': str(DB_FILE), 'deliveryDb': str(DELIVERY_DB_DIR / 'workspace.sqlite'),
        'catalogEnabled': True, 'paidApiCalls': 0, 'model': 'none (no AI used)',
        'account': account,
        'dataset': {'problems': len(PROGRAMMING), 'judgeReady': len(READY_IDS),
                    'sampleOnly': len(SAMPLE_ONLY_IDS), 'courseId': COURSE_ID,
                    'hiddenCases': sum(len(meta.get('hidden') or []) for meta in DATASET['problems'].values())},
    }
    write_json(SERVER_INFO, EV.server_info)

    config = Config(data_dir=DB_DIR, catalog_enabled=True, auto_import_demo=False,
                    auto_import_stack=False, auto_import_corpus=False)
    app = create_app(config, start_jobs=False)
    server = ServerThread(app, args.port)
    server.start()
    health = wait_server(base)
    EV.check('server:healthy', '真实 create_app + uvicorn 隔离服务 /api/health 可用', True, {'base': base, 'catalogEnabled': health.get('catalogEnabled')})
    EV.check('server:isolated-db', '使用 .tmp/delivery/db 的隔离副本（交付库未写入）',
             str(DB_FILE).endswith('.tmp\\r5-code-ui\\db\\workspace.sqlite') or str(DB_FILE).endswith('.tmp/r5-code-ui/db/workspace.sqlite'), str(DB_FILE))
    EV.check('server:no-paid-ai', '本证据不调用付费 AI（无模型/无 token）', True, 'no AI call')

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=browser_path(), headless=True,
                                                 args=['--disable-dev-shm-usage'])
            EV.check('server:browser', '使用本机已安装浏览器进行真实页面操作', True, browser_path())
            context = browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
            context.route('**/*', lambda route: route.continue_()
                          if route.request.url.startswith(base + '/') else route.abort())
            page = context.new_page()
            attach_observers(page)
            try:
                login(page, base)
                scenario_entry(page, base)
                scenario_list(page)
                scenario_sample_correct(page)
                scenario_sample_wrong(page)
                scenario_sample_syntax(page)
                scenario_sample_runtime(page)
                scenario_api_error(page)
                scenario_sample_timeout(page)
                scenario_submit_correct(page)
                scenario_submit_wrong(page)
                scenario_solution(page)
                scenario_not_ready(page)
                scenario_backlink(page, base)
                scenario_regression(page, base)
                scenario_1280(page, base)
            except Exception:  # noqa: BLE001 - keep evidence on failure
                EV.check('flow:uncaught', '证据流程未中断', False, traceback.format_exc()[-3500:])
                try:
                    page.screenshot(path=str(SHOTS_DIR / '999-flow-error.png'), full_page=False)
                    EV.screenshots.append({'file': 'screenshots/999-flow-error.png', 'viewport': 'as-is', 'note': '流程异常时的页面快照'})
                except Exception:  # noqa: BLE001
                    pass
            finally:
                browser.close()
    finally:
        server.stop()
        server.join(timeout=30)

    collect_database_evidence()
    EV.check('console:no-errors', '页面无未预期的 console error', not EV.console_errors, EV.console_errors[-3:])
    EV.check('pageerror:none', '页面无 pageerror', not EV.pageerrors, EV.pageerrors[-3:])
    build_api_summary()
    result = EV.result()
    write_json(EVIDENCE_DIR / 'result.json', result)
    failed = [item for item in result['checks'] if not item['ok']] + [item for item in result['apiChecks'] if not item['ok']]
    print('\nchecks: %d passed / %d failed' % (result['summary']['passed'], result['summary']['failed']), flush=True)
    print('console errors: %d, pageerrors: %d, env noise: %d' % (
        len(result['consoleErrors']), len(result['pageErrors']), len(result.get('environmentNoise', []))), flush=True)
    print('result: %s' % (EVIDENCE_DIR / 'result.json'), flush=True)
    if failed or result['pageErrors'] or result['consoleErrors']:
        for item in failed:
            print('FAILED:', item['id'], item['name'], str(item['detail'])[:400], flush=True)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
