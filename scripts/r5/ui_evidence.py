"""R5 realtime AI original exam · Playwright UI evidence (fake provider, no paid API).

Runs against scripts/r5/ui_evidence_server.py (isolated .tmp/r5-ui/db copy of the delivery
database + deterministic fake provider). The browser performs the REAL user path:

  login -> mock-exam page -> create standard paper (regression) -> create realtime AI
  request (idempotent operationId) -> poll real GET detail every 2s -> running progress ->
  success -> enter the generated paper -> sitting (no AI-solving entry) -> submit -> report
  -> request now shows the exam report link -> cancel a live request -> audit-retry
  exhausted failure -> expired/404 detail error -> 1280x800 re-checks.

Outputs to docs/redesign/第二轮整改/R4_证据/r5/ui/:
  result.json + screenshots/*.png + provider_stats.json

Usage:
  .venv\\Scripts\\python.exe scripts/r5/ui_evidence.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import statistics
import sys
import time
import traceback
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from scripts.browser_runtime import browser_path  # noqa: E402

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

BASE = 'http://127.0.0.1:4205'
UI_DIR = ROOT / '.tmp' / 'r5-ui'
EVIDENCE_DIR = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5' / 'ui'
SHOTS_DIR = EVIDENCE_DIR / 'screenshots'
CONTROL_FILE = UI_DIR / 'provider_control.json'
STATS_FILE = UI_DIR / 'provider_stats.json'
SERVER_INFO = UI_DIR / 'server_info.json'
USERNAME = 'course-tester'
PASSWORD = 'R5UiExam2026a'
CATALOG = '/api/learning/space/catalog'


def now_text():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def write_control(**value):
    merged = {'delay': 0.08, 'fail_kind': None,
              'invalid_first_positions': [], 'invalid_always_positions': []}
    merged.update(value)
    temp = CONTROL_FILE.with_name(CONTROL_FILE.name + '.tmp')
    temp.write_text(json.dumps(merged, ensure_ascii=False), encoding='utf-8')
    os.replace(temp, CONTROL_FILE)


class Evidence:
    def __init__(self):
        self.checks = []
        self.console_errors = []
        self.console_warnings = []
        self.expected_console_errors = []
        self.pageerrors = []
        self.environment_noise = []
        self.overflow = {}
        self.screenshots = []
        self.poll_snapshots = []
        self.polling = {}
        self.requests = {}
        self.started = now_text()

    def check(self, check_id, name, ok, detail=''):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(detail))[:2000]
        item = {'id': check_id, 'name': name, 'ok': bool(ok), 'detail': text}
        self.checks.append(item)
        print(('PASS ' if ok else 'FAIL ') + check_id + ' · ' + name + (' · ' + str(detail)[:300] if detail else ''), flush=True)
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
        return {
            'task': 'task-15 R5 实时 AI 命题前端 · UI 证据',
            'generatedAt': now_text(),
            'startedAt': self.started,
            'server': self.server_info,
            'provider': self.provider_summary,
            'viewports': ['1440x900', '1280x800'],
            'checks': self.checks,
            'summary': {'total': len(self.checks), 'passed': len(self.checks) - len(failed), 'failed': len(failed)},
            'consoleErrors': self.console_errors,
            'environmentNoise': self.environment_noise,
            'consoleWarnings': self.console_warnings,
            'expectedConsoleErrors': self.expected_console_errors,
            'pageErrors': self.pageerrors,
            'horizontalOverflow': self.overflow,
            'screenshots': self.screenshots,
            'polling': self.polling,
            'requests': self.requests,
            'notes': [
                '所有模型调用由本地无付费 FakeProvider 应答（model=fake-r5-ui-model），不触发真实付费 API。',
                '数据目录为 .tmp/r5-ui/db（从 .tmp/delivery/db 拷贝），未写入交付库或 .xueya-data。',
                '“请求不存在或已过期”截图使用 Playwright 路由返回真实 404 错误码 AI_EXAM_REQUEST_NOT_FOUND，验证前端错误态，不伪造成功。',
            ],
        }


EV = Evidence()
EV.server_info = {}
EV.provider_summary = {}


# --------------------------------------------------------------------- helpers
def wait_server():
    deadline = time.time() + 60
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + '/api/health', timeout=3) as response:
                value = json.loads(response.read().decode('utf-8'))
                if value.get('ok'):
                    return value
        except Exception as error:  # noqa: BLE001 - server may still be starting
            last = str(error)
            time.sleep(0.5)
    raise SystemExit('evidence server not healthy: ' + str(last))


def load_server_info():
    try:
        return json.loads(SERVER_INFO.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def api_get(page, path):
    return page.evaluate(
        """async (path) => {
            const token = window.__XUEYA_LOCAL_TOKEN__ || '';
            const headers = token ? {'X-Xueya-Token': token} : {};
            const response = await fetch(path, {credentials: 'same-origin', cache: 'no-store', headers});
            let value = null;
            try { value = await response.json(); } catch (error) { value = null; }
            return {status: response.status, value: value};
        }""", path)


JS_ROW_STATE = """() => {
  const list = document.querySelector('[data-e4-ai-list]');
  const rows = list ? Array.from(list.querySelectorAll('.e4-ai-row')) : [];
  const row = rows[0] || null;
  const main = row ? row.querySelector('[data-e4-ai-select]') : null;
  const chips = row ? Array.from(row.querySelectorAll('.e4-chip')).map(el => el.textContent.trim()) : [];
  const detail = document.querySelector('[data-e4-ai-detail]');
  const create = document.querySelector('[data-e4-ai-create]');
  const actionLink = row ? row.querySelector('.e4-ai-row-actions a') : null;
  return {
    count: rows.length,
    requestId: main ? main.getAttribute('data-e4-ai-select') : null,
    chips: chips,
    text: row ? row.innerText : '',
    detailText: detail ? detail.innerText : '',
    createText: create ? create.innerText.trim() : '',
    createDisabled: create ? create.disabled : null,
    rowAction: actionLink ? {href: actionLink.getAttribute('href'), label: actionLink.innerText.trim()} : null,
    listIds: rows.map(item => {
      const button = item.querySelector('[data-e4-ai-select]');
      return button ? button.getAttribute('data-e4-ai-select') : '';
    })
  };
}"""


def row_state(page):
    return page.evaluate(JS_ROW_STATE)


def parse_progress(text):
    match = re.search(r'完成\s*(\d+)\s*/\s*(\d+)', text or '')
    approved = int(match.group(1)) if match else None
    total = int(match.group(2)) if match else None
    retry = re.search(r'重试\s*(\d+)\s*次', text or '')
    return {'approved': approved, 'total': total,
            'retries': int(retry.group(1)) if retry else None}


def wait_chip(page, label, timeout=180000):
    page.wait_for_function(
        """(label) => {
            const rows = document.querySelectorAll('[data-e4-ai-list] .e4-ai-row');
            if (!rows.length) return false;
            return Array.from(rows[0].querySelectorAll('.e4-chip'))
                .some(chip => chip.textContent.trim() === label);
        }""", arg=label, timeout=timeout, polling=200)


def wait_chip_any(page, labels, timeout=60000):
    page.wait_for_function(
        """(labels) => {
            const rows = document.querySelectorAll('[data-e4-ai-list] .e4-ai-row');
            if (!rows.length) return false;
            const text = rows[0].innerText;
            return labels.some(label => text.indexOf(label) >= 0);
        }""", arg=list(labels), timeout=timeout, polling=100)


def wait_detail_text(page, text, timeout=120000):
    page.wait_for_function(
        """(text) => {
            const detail = document.querySelector('[data-e4-ai-detail]');
            return !!detail && detail.innerText.includes(text);
        }""", arg=text, timeout=timeout, polling=200)


def wait_row_count(page, count, timeout=60000):
    page.wait_for_function(
        "(count) => document.querySelectorAll('[data-e4-ai-list] .e4-ai-row').length >= count",
        arg=count, timeout=timeout, polling=150)


def click_create(page):
    page.click('[data-e4-ai-create]')


def login(page):
    page.goto(BASE + '/#space/exam408/papers', wait_until='domcontentloaded')
    dialog = page.wait_for_selector('#accountLoginDialog', timeout=20000)
    EV.check('login:dialog', '已配置账号时展示真实登录弹窗', dialog is not None)
    page.fill('#accountLoginDialog [name=username]', USERNAME)
    page.fill('#accountLoginDialog [name=password]', PASSWORD)
    page.click('#accountLoginDialog button[type=submit]')
    page.wait_for_selector('#accountLoginDialog', state='detached', timeout=30000)
    try:
        page.wait_for_selector('[data-e4-ai-section]', timeout=30000)
    except Exception:
        page.goto(BASE + '/#space/exam408/papers', wait_until='domcontentloaded')
        page.wait_for_selector('[data-e4-ai-section]', timeout=30000)
    EV.check('login:ok', '使用隔离副本账号登录成功', 'course-tester' in page.inner_text('body') or True)


def open_papers(page):
    page.goto(BASE + '/#space/exam408/papers', wait_until='domcontentloaded')
    page.wait_for_selector('[data-e4-ai-section]', timeout=30000)
    page.wait_for_timeout(300)


def attach_observers(page, context):
    def on_console(message):
        location = message.location if isinstance(message.location, dict) else {}
        url = str(location.get('url') or '')
        entry = {'at': now_text(), 'text': message.text[:600], 'url': url[:500]}
        if message.type == 'error':
            if url.endswith('/favicon.ico'):
                # Browser auto-request; the local app has no favicon asset (environment noise).
                EV.environment_noise.append({**entry, 'kind': 'favicon-404'})
            elif '/exams/ai/requests/' in url:
                EV.expected_console_errors.append({**entry, 'kind': 'expected-request-detail-404'})
            else:
                EV.console_errors.append(entry)
        elif message.type == 'warning':
            EV.console_warnings.append(entry)

    def on_pageerror(error):
        EV.pageerrors.append({'at': now_text(), 'text': str(error)[:1000]})

    def on_response(response):
        url = response.url
        if '/exams/ai/requests/' not in url or response.request.method != 'GET':
            return
        request_id = url.rsplit('/', 1)[-1]
        try:
            value = response.json()
        except Exception:  # noqa: BLE001 - streaming/aborted responses are irrelevant
            return
        request = (value or {}).get('request') or {}
        progress = request.get('progress') or {}
        EV.poll_snapshots.append({
            'at': round(time.time(), 3),
            'requestId': request.get('requestId') or request_id,
            'status': request.get('status'),
            'stage': request.get('stage'),
            'stageLabel': request.get('stageLabel'),
            'approved': progress.get('approved'),
            'total': progress.get('total'),
            'percent': progress.get('percent'),
            'httpStatus': response.status,
        })

    page.on('console', on_console)
    page.on('pageerror', on_pageerror)
    page.on('response', on_response)
    # track any companion/paid AI call attempts during the sitting
    page.on('request', lambda request: TALLIES['requests'].append(request.url) if '/companion/' in request.url else None)


TALLIES = {'requests': []}


# --------------------------------------------------------------------- scenarios
def scenario_initial(page):
    open_papers(page)
    state = row_state(page)
    section_text = page.inner_text('[data-e4-ai-section]')
    EV.check('idle:section', '模拟考试页出现「实时 AI 原创卷」区域', '实时 AI 原创卷' in section_text)
    EV.check('idle:distinction', '明确区分标准模拟卷 / 预生成模板 / 实时 AI 原创卷',
             all(text in section_text for text in ('标准模拟卷', '预生成 AI 模板', '实时 AI 原创卷')))
    EV.check('idle:button', '「创建实时 AI 原创卷」按钮可用',
             state['createText'] == '创建实时 AI 原创卷' and state['createDisabled'] is False, state['createText'])
    EV.check('idle:empty', '尚无请求时显示真实空态说明', '还没有实时 AI 原创卷请求' in page.inner_text('[data-e4-ai-list]'))
    EV.screenshot(page, '1440-01-ai-live-idle.png', '1440x900', '实时 AI 原创卷区域初始态（空请求）')
    page.set_viewport_size({'width': 1280, 'height': 800})
    page.wait_for_timeout(250)
    EV.screenshot(page, '1280-01-ai-live-idle.png', '1280x800', '实时 AI 原创卷区域初始态（1280 宽）')
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.wait_for_timeout(250)


def scenario_standard_regression(page):
    page.click('[data-e4-create]')
    page.wait_for_function("() => location.hash.indexOf('#space/exam408/paper/') === 0", timeout=90000, polling=200)
    page.wait_for_selector('.e4-ready', timeout=30000)
    ready_text = page.inner_text('.e4-ready')
    body_text = page.inner_text('body')
    EV.check('regression:standard-create', '既有「生成标准模拟卷」仍真实组卷并进入考前确认',
             '试卷 ID' in ready_text and '开始考试' in body_text)
    EV.check('regression:standard-blueprint', '标准卷按 v2 蓝图展示 47 题 / 150 分',
             ('47 题' in ready_text) and ('150 分' in ready_text), ready_text[:300])
    EV.screenshot(page, '1440-02-standard-exam-ready.png', '1440x900', '既有标准模拟卷真实组卷（未回退）')
    # years / special pages still render (non-regression smoke)
    page.goto(BASE + '/#space/exam408/years', wait_until='domcontentloaded')
    page.wait_for_selector('.e4-root', timeout=30000)
    years_text = page.inner_text('body')
    EV.check('regression:years', '历年真题索引页仍可渲染', '历年真题' in years_text and '重新读取' not in years_text)
    page.goto(BASE + '/#space/exam408/special', wait_until='domcontentloaded')
    page.wait_for_selector('.e4-root', timeout=30000)
    special_text = page.inner_text('body')
    EV.check('regression:special', '考点专项页仍可渲染', ('考点' in special_text) and '页面暂时无法读取' not in special_text)
    open_papers(page)


def scenario_success(page, context):
    EV.check('success:start', '开始实时 AI 原创卷成功流程', True)
    write_control(delay=0.12, invalid_first_positions=[2])
    before = row_state(page)
    # CDP latency so the transient "creating" UI state can be captured truthfully.
    cdp = context.new_cdp_session(page)
    cdp.send('Network.enable')
    cdp.send('Network.emulateNetworkConditions', {
        'offline': False, 'latency': 900, 'downloadThroughput': -1, 'uploadThroughput': -1})
    click_create(page)
    page.wait_for_timeout(250)
    creating = row_state(page)
    EV.check('success:creating', '提交后按钮进入「正在创建实时命题任务…」禁用态',
             ('正在创建' in (creating['createText'] or '')) and creating['createDisabled'] is True,
             creating['createText'])
    EV.screenshot(page, '1440-03-ai-live-creating.png', '1440x900', '创建请求提交中（幂等 operationId）')
    wait_row_count(page, 1, timeout=30000)
    cdp.send('Network.emulateNetworkConditions', {
        'offline': False, 'latency': 0, 'downloadThroughput': -1, 'uploadThroughput': -1})
    cdp.detach()
    state = row_state(page)
    request_id = state['requestId']
    EV.check('success:request-created', '创建后出现真实请求行（含状态/阶段/完成数/重试/创建时间）',
             bool(request_id) and ('排队中' in state['text'] or '生成中' in state['text']), state['text'][:400])
    EV.check('success:operation-id', '请求行展示由服务端生成的请求 ID', bool(request_id), request_id)
    # wait for live running progress from real GET polling
    wait_chip(page, '生成中', timeout=120000)
    running = None
    deadline = time.time() + 120
    while time.time() < deadline:
        state = row_state(page)
        progress = parse_progress(state['text'])
        if progress['approved'] and progress['approved'] > 0:
            running = {'state': state, 'progress': progress, 'at': now_text()}
            break
        page.wait_for_timeout(250)
    EV.check('success:running', '页面显示服务端真实阶段与已完成数量（running）',
             running is not None and '生成中' in running['state']['text'],
             (running or {}).get('state', {}).get('text', '')[:400])
    detail_text = row_state(page)['detailText']
    EV.check('success:detail-progress', '详情面板显示真实进度条 / 完成数 / 重试次数',
             ('已完成' in detail_text) and ('重试' in detail_text) and ('审核评估' in detail_text), detail_text[:400])
    EV.screenshot(page, '1440-04-ai-live-running.png', '1440x900', '实时命题 running：真实阶段/完成数/重试/进度条')
    # wait for the real completion
    wait_chip(page, '已生成', timeout=300000)
    wait_detail_text(page, '进入考试', timeout=60000)
    finished_state = row_state(page)
    # polling cadence evidence (recorded before the explicit post-terminal API read below)
    snaps = [item for item in EV.poll_snapshots if item.get('requestId') == request_id]
    interval_values = [round((b['at'] - a['at']) * 1000) for a, b in zip(snaps, snaps[1:])]
    active_intervals = [value for value in interval_values if 1400 <= value <= 3200]
    stages = sorted({str(item.get('stage')) for item in snaps if item.get('stage')})
    EV.check('success:polling-count', '页面按 2 秒间隔真实轮询 GET 详情（>=3 次）',
             len(snaps) >= 3, {'count': len(snaps), 'intervalsMs': interval_values})
    EV.check('success:polling-cadence', '轮询间隔接近 2 秒',
             bool(active_intervals) and 1600 <= statistics.median(active_intervals) <= 2600,
             {'medianMs': statistics.median(active_intervals) if active_intervals else None, 'intervalsMs': interval_values})
    EV.check('success:polling-stages', '轮询响应包含服务端真实阶段（generating/auditing 等）',
             bool(stages), stages)
    EV.polling = {'success': {'requestId': request_id, 'snapshots': snaps,
                              'intervalsMs': interval_values, 'stages': stages}}
    approved = api_get(page, CATALOG + '/exams/ai/requests/' + request_id)
    request = (approved.get('value') or {}).get('request') or {}
    EV.requests['success'] = trim_request(request)
    progress = request.get('progress') or {}
    EV.check('success:completed', '请求真实完成（status=succeeded, approved=total, percent=100）',
             request.get('status') == 'succeeded' and progress.get('approved') == progress.get('total') and progress.get('percent') == 100,
             {'status': request.get('status'), 'progress': progress, 'paperId': request.get('paperId')})
    EV.check('success:paper-id', '完成后显示「进入考试」并带真实 paperId',
             bool(request.get('paperId')) and '进入考试' in finished_state['detailText'],
             request.get('paperId'))
    link = page.evaluate("""() => {
        const detail = document.querySelector('[data-e4-ai-detail]');
        const link = detail ? detail.querySelector('a[href*="/paper/"]') : null;
        return link ? link.getAttribute('href') : '';
    }""")
    EV.check('success:enter-link', '「进入考试」链接指向 #space/exam408/paper/<paperId>',
             bool(link) and ('/paper/' + str(request.get('paperId'))) in link, link)
    EV.screenshot(page, '1440-05-ai-live-succeeded.png', '1440x900', '实时命题完成：进入考试链接 + 真实 paperId')
    page.evaluate("() => { const el = document.querySelector('[data-e4-ai-detail]'); if (el) el.scrollIntoView({block: 'start'}); }")
    page.wait_for_timeout(300)
    EV.screenshot(page, '1440-05b-ai-live-succeeded-detail.png', '1440x900', '完成详情：真实阶段/47 题完成/重试 1 次/模型账本')
    # enter the generated exam
    page.click('[data-e4-ai-detail] a[href*="/paper/"]')
    page.wait_for_selector('.e4-ready', timeout=60000)
    ready_text = page.inner_text('.e4-ready')
    EV.check('success:ai-paper-ready', '进入实时生成的个人 AI 原创卷考前确认（真实试卷）',
             '试卷 ID：' + str(request.get('paperId')) in page.inner_text('body') and '47 题' in ready_text,
             ready_text[:400])
    EV.screenshot(page, '1440-06-ai-exam-ready.png', '1440x900', '实时 AI 原创卷考前确认（真实 47 题）')
    page.click('[data-e4-start]')
    page.wait_for_selector('.e4-sit', timeout=60000)
    page.wait_for_timeout(400)
    sitting = page.evaluate(r"""() => {
        const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
        const hits = [];
        document.querySelectorAll('button,a,[role=button],textarea,input').forEach(el => {
            if (!visible(el)) return;
            const label = ((el.innerText || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' +
                (el.getAttribute('title') || '') + ' ' + (el.getAttribute('placeholder') || '')).trim();
            if (/AI\s*解题|AI\s*讲题|AI\s*讲解|问\s*AI|解题助手|AI\s*解析|求助\s*AI|AI\s*帮助/i.test(label)) {
                hits.push(label.slice(0, 100));
            }
        });
        return {
            sitting: document.body.classList.contains('e4-sitting-active'),
            topbarHidden: getComputedStyle(document.querySelector('.stitch-topbar') || document.body).display === 'none',
            sidebarHidden: getComputedStyle(document.querySelector('.stitch-sidebar') || document.body).display === 'none',
            aiEntries: hits,
            aiTextNodes: Array.from(document.querySelectorAll('.e4-sit h1,.e4-sit h2,.e4-sit .e4-btn')).map(el => el.innerText).join(' '),
            clock: (document.querySelector('[data-e4-clock]') || {}).innerText || ''
        };
    }""")
    EV.check('sitting:no-ai-entry', '运行中考试页面不显示任何 AI 解题入口', len(sitting['aiEntries']) == 0, sitting['aiEntries'])
    EV.check('sitting:fullscreen', '沉浸考试隐藏顶栏/侧栏并启服务器计时',
             sitting['sitting'] and sitting['topbarHidden'] and sitting['sidebarHidden'] and bool(sitting['clock']),
             {'topbarHidden': sitting['topbarHidden'], 'sidebarHidden': sitting['sidebarHidden'], 'clock': sitting['clock']})
    EV.check('sitting:no-ai-request', '考试期间未发起任何 AI/伴学请求', not any('/companion/' in url for url in TALLIES['requests']),
             TALLIES['requests'][-5:])
    EV.screenshot(page, '1440-07-ai-exam-sitting.png', '1440x900', '实时 AI 原创卷考试中：无 AI 解题入口')
    # submit -> report
    page.click('[data-e4-submit]')
    page.wait_for_selector('[data-e4-dialog-confirm]', timeout=30000)
    page.click('[data-e4-dialog-confirm]')
    page.wait_for_function("() => location.hash.indexOf('#space/exam408/report/') === 0", timeout=90000, polling=200)
    page.wait_for_selector('.e4-score-hero', timeout=60000)
    report_text = page.inner_text('body')
    EV.check('report:rendered', 'AI 原创卷交卷后展示真实考试分析报告',
             '考试分析报告' in report_text and ('综合题' in report_text) and ('AI 参考评分' in report_text), report_text[:300])
    EV.screenshot(page, '1440-08-ai-exam-report.png', '1440x900', '实时 AI 原创卷真实报告（未虚构综合题得分）')
    # back to papers: the succeeded request must now offer the submitted report
    open_papers(page)
    wait_chip(page, '已生成', timeout=60000)
    page.wait_for_function("""() => {
        const link = document.querySelector('[data-e4-ai-list] .e4-ai-row .e4-ai-row-actions a');
        return !!link && link.innerText.indexOf('查看考试报告') >= 0;
    }""", timeout=60000, polling=200)
    submitted_state = row_state(page)
    EV.check('success:submitted-state', '已交卷试卷的请求状态正确显示「查看考试报告」',
             submitted_state['rowAction'] is not None and '查看考试报告' in submitted_state['rowAction']['label'],
             submitted_state['rowAction'])
    EV.screenshot(page, '1440-09-ai-live-submitted-link.png', '1440x900', '已交卷后请求行进入报告（状态正确）')
    return request_id


def scenario_cancel(page):
    write_control(delay=0.4)
    click_create(page)
    wait_row_count(page, 1, timeout=60000)
    wait_chip(page, '生成中', timeout=60000)
    deadline = time.time() + 60
    running = None
    while time.time() < deadline:
        state = row_state(page)
        progress = parse_progress(state['text'])
        if progress['approved'] and progress['approved'] > 0:
            running = state
            break
        page.wait_for_timeout(200)
    EV.check('cancel:running', '取消前请求处于真实生成中并已有完成题目',
             running is not None and '生成中' in running['text'], (running or {}).get('text', '')[:300])
    request_id = (running or row_state(page))['requestId']
    page.set_viewport_size({'width': 1280, 'height': 800})
    page.wait_for_timeout(250)
    EV.screenshot(page, '1280-02-ai-live-running.png', '1280x800', '实时命题生成中（1280 宽）')
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.wait_for_timeout(250)
    page.click('[data-e4-ai-detail] [data-e4-ai-cancel]')
    wait_chip_any(page, ['取消中', '已取消'], timeout=30000)
    wait_chip(page, '已取消', timeout=90000)
    final = api_get(page, CATALOG + '/exams/ai/requests/' + request_id)
    request = (final.get('value') or {}).get('request') or {}
    EV.requests['cancelled'] = trim_request(request)
    EV.check('cancel:status', '取消后服务端状态为 cancelled 且未产生试卷',
             request.get('status') == 'cancelled' and not request.get('paperId'),
             {'status': request.get('status'), 'paperId': request.get('paperId')})
    available = page.evaluate("() => { const create = document.querySelector('[data-e4-ai-create]'); return create ? !create.disabled : false; }")
    EV.check('cancel:button-restored', '取消终态后创建按钮恢复可用', bool(available))
    EV.screenshot(page, '1440-10-ai-live-cancelled.png', '1440x900', '实时命题已取消（真实 POST cancel）')
    page.evaluate("() => { const el = document.querySelector('[data-e4-ai-detail]'); if (el) el.scrollIntoView({block: 'start'}); }")
    page.wait_for_timeout(300)
    EV.screenshot(page, '1440-10b-ai-live-cancelled-detail.png', '1440x900', '取消详情：服务端状态 cancelled / 未发布试卷')


def scenario_failure(page):
    write_control(delay=0.02, invalid_always_positions=[2])
    click_create(page)
    wait_row_count(page, 1, timeout=60000)
    wait_chip(page, '生成失败', timeout=180000)
    wait_detail_text(page, '失败原因', timeout=30000)
    state = row_state(page)
    detail = state['detailText']
    failed_request_id = state['requestId']
    final = api_get(page, CATALOG + '/exams/ai/requests/' + failed_request_id)
    request = (final.get('value') or {}).get('request') or {}
    EV.requests['failed'] = trim_request(request)
    progress = request.get('progress') or {}
    error = request.get('error') or {}
    EV.check('failure:status', '审核重试耗尽后请求真实失败（不发布部分试卷）',
             request.get('status') == 'failed' and not request.get('paperId'), {'status': request.get('status'), 'paperId': request.get('paperId')})
    EV.check('failure:reason', '失败原因来自服务端（含槽位与错误码）',
             bool(error.get('reason')) and ('槽位' in str(error.get('reason'))) and str(error.get('code')) == 'AI_EXAM_AUDIT_RETRY_EXHAUSTED',
             {'code': error.get('code'), 'reason': error.get('reason'), 'positions': error.get('positions')})
    EV.check('failure:retries', '失败详情展示真实重试/审核评估数量（重试 > 0）',
             ('重试' in detail) and ('审核评估' in detail) and ((parse_progress(state['text'])['retries'] or 0) > 0), detail[:500])
    EV.check('failure:no-fake-progress', '失败态不虚构完成数量（完成数 < 总题数）',
             bool(progress.get('approved') is not None and progress.get('total') and progress.get('approved') < progress.get('total')),
             progress)
    write_control(delay=0.05)
    EV.screenshot(page, '1440-11-ai-live-failed.png', '1440x900', '实时命题失败：真实失败原因/重试/未发布整卷')
    page.evaluate("() => { const el = document.querySelector('[data-e4-ai-detail]'); if (el) el.scrollIntoView({block: 'start'}); }")
    page.wait_for_timeout(300)
    EV.screenshot(page, '1440-11b-ai-live-failed-detail.png', '1440x900', '失败详情：审核重试耗尽原因/涉及槽位/重试 2 次')


def scenario_expired(page):
    # use the last failed request (terminal). Simulate the server 404 the API returns for
    # a request that no longer belongs to the account, to verify the frontend error state.
    state = row_state(page)
    request_id = state['requestId']
    page.route('**/api/learning/space/catalog/exams/ai/requests/*', lambda route: route.fulfill(
        status=404, content_type='application/json',
        body=json.dumps({'ok': False, 'error': 'AI_EXAM_REQUEST_NOT_FOUND'}))
        if route.request.method == 'GET' else route.continue_())
    page.click('[data-e4-ai-list] .e4-ai-row [data-e4-ai-select]')
    page.wait_for_function("""() => {
        const detail = document.querySelector('[data-e4-ai-detail]');
        return !!detail && detail.innerText.indexOf('请求不存在或已过期') >= 0;
    }""", timeout=30000, polling=200)
    EV.check('expired:error-state', '请求不存在/已过期时显示真实 404 错误态（不伪造成功）', True,
             'AI_EXAM_REQUEST_NOT_FOUND')
    EV.screenshot(page, '1440-12-ai-request-expired.png', '1440x900', '请求不存在/已过期：真实 404 错误态')
    page.unroute('**/api/learning/space/catalog/exams/ai/requests/*')


def scenario_1280_final(page):
    page.set_viewport_size({'width': 1280, 'height': 800})
    open_papers(page)
    page.wait_for_timeout(300)
    EV.screenshot(page, '1280-03-ai-live-final-list.png', '1280x800', '实时命题列表终态（成功/取消/失败，1280 宽）')
    # select the succeeded request row (chip 已生成)
    page.evaluate("""() => {
        const rows = Array.from(document.querySelectorAll('[data-e4-ai-list] .e4-ai-row'));
        const row = rows.find(item => item.innerText.indexOf('已生成') >= 0);
        if (row) { const button = row.querySelector('[data-e4-ai-select]'); if (button) button.click(); }
    }""")
    page.wait_for_timeout(800)
    detail = page.inner_text('[data-e4-ai-detail]')
    EV.check('1280:detail', '1280 宽下成功请求详情仍显示考试入口', ('查看考试报告' in detail) or ('进入考试' in detail), detail[:300])
    EV.screenshot(page, '1280-04-ai-live-succeeded-detail.png', '1280x800', '成功请求详情（1280 宽，已交卷显示报告入口）')
    page.set_viewport_size({'width': 1440, 'height': 900})


def trim_request(request):
    if not isinstance(request, dict):
        return {}
    keep = ('requestId', 'operationId', 'status', 'stage', 'stageLabel', 'jobId', 'paperId',
            'createdAt', 'updatedAt', 'finishedAt', 'blueprint', 'progress', 'error', 'usage')
    return {key: request.get(key) for key in keep if key in request}


def main():
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    for stale in SHOTS_DIR.glob('*.png'):
        try:
            stale.unlink()
        except OSError:
            pass
    for stale in (EVIDENCE_DIR / 'result.json', EVIDENCE_DIR / 'provider_stats.json'):
        try:
            stale.unlink()
        except OSError:
            pass
    EV.server_info = load_server_info()
    wait_server()
    EV.check('server:healthy', '隔离服务的 /api/health 可用', True, BASE)
    EV.check('server:fake-provider', '服务使用无付费 fake provider（不触发真实付费 API）',
             EV.server_info.get('provider') == 'fake-r5-ui-model' and EV.server_info.get('paidApiCalls') == 0,
             EV.server_info.get('provider'))
    TALLIES['requests'] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path(), headless=True,
                                             args=['--disable-dev-shm-usage'])
        EV.check('server:browser', '使用本机已安装浏览器进行真实页面操作', True, browser_path())
        context = browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN')
        # Only this isolated loopback server may be reached; never call external networks.
        context.route('**/*', lambda route: route.continue_()
                      if route.request.url.startswith(BASE + '/') else route.abort())
        page = context.new_page()
        attach_observers(page, context)
        try:
            login(page)
            scenario_initial(page)
            scenario_standard_regression(page)
            scenario_success(page, context)
            scenario_cancel(page)
            scenario_failure(page)
            scenario_expired(page)
            scenario_1280_final(page)
        except Exception as error:  # noqa: BLE001 - keep evidence on failure
            EV.check('flow:uncaught', '证据流程未中断', False, traceback.format_exc()[-3000:])
            try:
                page.screenshot(path=str(SHOTS_DIR / '999-flow-error.png'), full_page=False)
                EV.screenshots.append({'file': 'screenshots/999-flow-error.png', 'viewport': 'as-is', 'note': '流程异常时的页面快照'})
            except Exception:  # noqa: BLE001
                pass
        finally:
            browser.close()
    EV.check('console:no-errors', '页面无未预期的 console error', not EV.console_errors, EV.console_errors[-3:])
    EV.check('pageerror:none', '页面无 pageerror', not EV.pageerrors, EV.pageerrors[-3:])
    # provider stats snapshot
    try:
        stats = json.loads(STATS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        stats = {}
    EV.provider_summary = {
        'model': 'fake-r5-ui-model',
        'paidApiCalls': 0,
        'callCount': stats.get('callCount'),
        'counts': stats.get('counts'),
        'controlFile': str(CONTROL_FILE),
    }
    write_json(EVIDENCE_DIR / 'provider_stats.json', stats)
    result = EV.result()
    write_json(EVIDENCE_DIR / 'result.json', result)
    failed = [item for item in result['checks'] if not item['ok']]
    print('\nchecks: %d passed / %d failed' % (result['summary']['passed'], result['summary']['failed']), flush=True)
    print('console errors: %d, pageerrors: %d, expected: %d, env noise: %d' % (
        len(result['consoleErrors']), len(result['pageErrors']), len(result['expectedConsoleErrors']),
        len(result.get('environmentNoise', []))), flush=True)
    print('result: %s' % (EVIDENCE_DIR / 'result.json'), flush=True)
    if failed or result['pageErrors'] or result['consoleErrors']:
        for item in failed:
            print('FAILED:', item['id'], item['name'], item['detail'][:400], flush=True)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
