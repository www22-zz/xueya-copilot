"""Real formal/isolated QA audit. No request interception, mocks, or automatic retries.

Uses an existing dedicated test account and the configured upstream model. The password
file is read locally; credentials and headers other than the request ID are never saved.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from scripts import production_release_smoke as smoke
from scripts.real_api_probe import raw_stream, settings
from backend.xueya.auto_rag import SEARCH_TOOL, auto_rag_messages

QUESTIONS = [
    ('greeting', '你好。', False),
    ('bubble-sort', '什么是冒泡排序？请用两句话回答。', False),
    ('quick-sort-thinking', '什么是快速排序？请用两句话回答。', True),
]


def ms(start):
    return round((time.perf_counter() - start) * 1000, 2)


def persist(path, evidence):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')


def login(client, args):
    response = client.post('/api/account/login', json={
        'username': args.username,
        'password': args.password_file.read_text(encoding='utf-8-sig').strip(),
    })
    response.raise_for_status()
    return client.cookies.get('xueya_session')


def direct(args, record):
    config, _ = settings()
    for label, question, deep in QUESTIONS:
        row = {'scenario': label, 'id': str(uuid4()), 'deep': deep}
        try:
            result = raw_stream({
                'model': config.model, 'temperature': .2,
                'messages': auto_rag_messages(question, page='#space/ask'),
                'stream': True, 'max_completion_tokens': min(config.max_output_tokens, config.answer_output_tokens),
                'stream_options': {'include_usage': True},
                'thinking': {'type': 'enabled' if deep else 'disabled'},
                'tools': [SEARCH_TOOL], 'tool_choice': 'auto',
            }, timeout=args.timeout)
            row.update({key: value for key, value in result.items() if key not in ('errorBody', 'reasoningPreview')})
        except Exception as error:
            row['error'] = type(error).__name__
        record(row)


def backend(args, record):
    with httpx.Client(base_url=args.base_url, trust_env=False, timeout=args.timeout,
                      headers={'Origin': args.base_url}) as client:
        start = time.perf_counter()
        try:
            login(client, args)
            token = client.get('/api/platform/bootstrap').json()['token']
        except Exception as error:
            record({'scenario': 'backend-login/bootstrap', 'elapsedMs': ms(start), 'error': type(error).__name__})
            return
        for label, question, deep in QUESTIONS:
            start = time.perf_counter()
            row = {'scenario': label, 'clientId': str(uuid4()), 'deep': deep, 'stages': []}
            try:
                with client.stream('POST', '/api/agent/stream', headers={'X-Xueya-Token': token}, json={
                    'question': question, 'mode': 'ask', 'deepThink': deep,
                    'courseId': 'course-default', 'scopeKind': 'default', 'page': '#space/ask',
                    'webSearch': False, 'sources': [],
                }) as response:
                    row.update(status=response.status_code, headersMs=ms(start), requestId=response.headers.get('X-Request-ID'))
                    for line in response.iter_lines():
                        if not line.startswith('data:'):
                            continue
                        event = json.loads(line[5:])
                        kind = event.get('type')
                        if kind in ('reasoning', 'content', 'draft') and event.get('text'):
                            row.setdefault('first' + kind.title() + 'Ms', ms(start))
                        if kind in ('workflow', 'error'):
                            row['stages'].append({'ms': ms(start), 'type': kind, 'stage': event.get('stage'),
                                                  'status': event.get('status'), 'error': event.get('error')})
                        if kind == 'done':
                            row.update(doneMs=ms(start), timings=event.get('timings'), answerStatus=event.get('answerStatus'),
                                       engine=event.get('engine'), answer=event.get('answer'), reason=event.get('reason'))
            except Exception as error:
                row['error'] = type(error).__name__
            row['elapsedMs'] = ms(start)
            record(row)


def send_browser_question(page, question, timeout, *, companion=False):
    """Use an actual pointer click and read the visible response until completion."""
    if companion:
        smoke.open_companion(page)
        messages = page.locator('.companion-message.is-assistant')
        input_box = page.locator('[data-companion-input]')
        send_button = page.locator('[data-companion-send]')
        stop_button = page.locator('[data-companion-stop]:visible')
        read_message = smoke.read_companion_message
        pending_key = 'pending'
    else:
        smoke.ensure_main_ask(page)
        messages = page.locator('.ai-message')
        input_box = page.locator('#chatInput')
        send_button = smoke.find_main_send(page).first
        stop_button = page.locator('[data-stop-chat]:visible')
        read_message = smoke.read_main_message
        pending_key = 'loading'
    index = messages.count()
    input_box.fill(question)
    started = time.perf_counter()
    send_button.click(timeout=timeout * 1000)
    first = None
    while time.perf_counter() - started < timeout:
        if messages.count() > index:
            final = read_message(page, index)
            if final['text'] and first is None:
                first = ms(started)
            if first is not None and not final.get(pending_key) and stop_button.count() == 0:
                break
        page.wait_for_timeout(25)
    final = read_message(page, index)
    return {'question': question, 'firstVisibleMs': first, 'elapsedMs': ms(started),
            'final': final, 'pending': stop_button.count() > 0}


def browser(args, record):
    from playwright.sync_api import sync_playwright
    smoke.configure_local_temp()
    with httpx.Client(base_url=args.base_url, trust_env=False, timeout=args.timeout,
                      headers={'Origin': args.base_url}) as client:
        cookie = login(client, args)
    from scripts.browser_runtime import browser_path
    with sync_playwright() as pw:
        instance = pw.chromium.launch(headless=not args.headful, executable_path=browser_path())
        context = instance.new_context(viewport={'width': 1280, 'height': 900}, locale='zh-CN')
        context.add_cookies([{'name': 'xueya_session', 'value': cookie, 'url': args.base_url}])
        page = context.new_page()
        requests, streams, errors = [], [], []
        start = time.perf_counter()
        requests_by_object = {}
        def on_request(request):
            path = urlsplit(request.url).path
            if path.startswith('/api/'):
                item = {'path': path, 'method': request.method, 'startedMs': ms(start)}
                requests.append(item)
                requests_by_object[request] = item
        def on_response(response):
            request = response.request
            if request in requests_by_object:
                item = requests_by_object[request]
                item.update(headersMs=ms(start), status=response.status)
                if item['path'] in smoke.STREAM_PATHS:
                    item['requestId'] = response.headers.get('x-request-id')
        def on_finished(request):
            if request not in requests_by_object:
                return
            item = requests_by_object[request]
            item['finishedMs'] = ms(start)
            if item['path'] in smoke.STREAM_PATHS:
                try:
                    response = request.response()
                    summary = smoke.parse_sse_summary(response.text())
                    for line in response.text().splitlines():
                        if line.startswith('data:'):
                            event = json.loads(line[5:])
                            if event.get('type') == 'done':
                                summary['fullTimings'] = event.get('timings') or (event.get('reply') or {}).get('timings')
                    streams.append({**item, 'sse': summary})
                except Exception as error:
                    streams.append({**item, 'error': type(error).__name__})
        def on_failed(request):
            if request in requests_by_object:
                requests_by_object[request].update(failed=request.failure, finishedMs=ms(start))
        page.on('request', on_request)
        page.on('response', on_response)
        page.on('requestfinished', on_finished)
        page.on('requestfailed', on_failed)
        page.on('pageerror', lambda error: errors.append(str(error)[:200]))
        try:
            page.goto(args.base_url + '/#space/ask', wait_until='domcontentloaded', timeout=args.timeout * 1000)
            page.wait_for_function('window.XueyaPlatform?.available === true', timeout=args.timeout * 1000)
            page.wait_for_selector('#chatInput', timeout=args.timeout * 1000)
            # Observe the existing parser without cloning the response, changing
            # fetch, or intercepting requests. The actual parser still owns I/O.
            page.evaluate('''() => {
                const original = window.XueyaSSE.readSSE;
                window.__codexQaEvents = [];
                document.addEventListener('click', e => {
                    if (e.target.closest('button[aria-label="发送问题"], [data-companion-send], [data-stop-chat]'))
                        window.__codexQaEvents.push({type:'click', ms:performance.now()});
                }, true);
                document.addEventListener('submit', () => window.__codexQaEvents.push({type:'submit', ms:performance.now()}), true);
                window.XueyaSSE.readSSE = async function* (...args) {
                    const seen = new Set();
                    for await (const data of original(...args)) {
                        try {
                            const event = JSON.parse(data);
                            if (!seen.has(event.type) || event.type === 'done') {
                                seen.add(event.type);
                                window.__codexQaEvents.push({type:event.type, ms:performance.now(),
                                    ...(event.type === 'done' ? {timings:event.timings || event.reply?.timings,
                                        answerStatus:event.answerStatus || event.reply?.answerStatus} : {})});
                            }
                        } catch (_) {}
                        yield data;
                    }
                };
            }''')
            record({'scenario': 'cold-entry', 'elapsedMs': ms(start), 'uiBuild': page.evaluate('window.XUEYA_UI_BUILD'),
                    'requestsStarted': len(requests)})
            cases = [
                ('cold-greeting', '你好。', False, False, True),
                ('same-session-bubble', '什么是冒泡排序？请用两句话回答。', False, False, False),
                ('follow-up', '它的平均时间复杂度是多少？', False, False, False),
                ('new-session-bubble', '什么是冒泡排序？请用两句话回答。', False, False, True),
                ('thinking', '什么是快速排序？请用两句话回答。', True, False, True),
                ('course-rag', '依据当前课程资料回答队列的基本操作是什么？请引用资料。', False, False, True),
                ('course-rag-repeat', '依据当前课程资料回答队列的基本操作是什么？请引用资料。', False, False, True),
                ('companion', '什么是冒泡排序？请用两句话回答。', False, True, False),
                ('companion-repeat', '什么是快速排序？请用两句话回答。', False, True, False),
            ]
            for label, question, deep, companion, fresh in cases:
                if label.startswith('course-rag') and args.skip_rag:
                    continue
                if args.scenarios and label not in args.scenarios:
                    continue
                if fresh and not companion:
                    smoke.close_companion(page)
                    button = page.locator('[data-new-session]:visible').first
                    if button.count() and button.is_enabled():
                        button.click()
                    toggle = page.locator('[data-toggle-deep-think]:visible').first
                    if toggle.count() and (toggle.get_attribute('aria-pressed') == 'true') != deep:
                        toggle.click()
                offset = len(requests); stream_offset = len(streams)
                click_window = ms(start)
                page.evaluate('window.__codexQaEvents = []')
                try:
                    result = send_browser_question(page, question, args.timeout, companion=companion)
                    page.wait_for_timeout(250)
                    result.update(scenario=label, clickWindowMs=click_window, requests=requests[offset:], streams=streams[stream_offset:],
                                  browserEvents=page.evaluate('window.__codexQaEvents'))
                    record(result)
                except Exception as error:
                    record({'scenario': label, 'error': type(error).__name__, 'requests': requests[offset:]})
            if not args.scenarios or 'cancel' in args.scenarios:
                smoke.close_companion(page)
                page.locator('[data-new-session]:visible').first.click()
                toggle = page.locator('[data-toggle-deep-think]:visible').first
                if toggle.count() and toggle.get_attribute('aria-pressed') == 'true':
                    toggle.click()
                offset = len(requests)
                page.evaluate('window.__codexQaEvents = []')
                page.locator('#chatInput').fill('请详细讲解排序算法，至少800字，直接输出正文。')
                smoke.find_main_send(page).first.click()
                stop = page.locator('[data-stop-chat]:visible').first
                stop.wait_for(timeout=args.timeout*1000)
                deadline = time.perf_counter() + 10
                while time.perf_counter() < deadline and not any(r['path'] in smoke.MAIN_STREAM_PATHS for r in requests[offset:]):
                    page.wait_for_timeout(50)
                page.wait_for_timeout(800)
                stop_clicked = stop.count() > 0
                if stop_clicked:
                    stop.click()
                page.wait_for_timeout(500)
                message = smoke.read_main_message(page, page.locator('.ai-message').count()-1)
                record({'scenario': 'cancel', 'stopClicked': stop_clicked, 'final': message,
                        'requests': requests[offset:], 'browserEvents': page.evaluate('window.__codexQaEvents')})
                # A normal follow-up proves the controller and UI were released.
                offset = len(requests)
                page.evaluate('window.__codexQaEvents = []')
                result = send_browser_question(page, '什么是二分查找？请用两句话回答。', args.timeout)
                result.update(scenario='cancel-recovery', requests=requests[offset:],
                              browserEvents=page.evaluate('window.__codexQaEvents'))
                record(result)
            record({'scenario': 'browser-state', 'pageErrors': errors, 'requests': requests,
                    'serviceWorker': page.evaluate('''async () => ({controlled: !!navigator.serviceWorker.controller,
                        keys: await caches.keys()})''')})
        finally:
            instance.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:4173')
    parser.add_argument('--username', required=True)
    parser.add_argument('--password-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stage', choices=('direct','backend','browser'), required=True)
    parser.add_argument('--timeout', type=int, default=60)
    parser.add_argument('--headful', action='store_true')
    parser.add_argument('--skip-rag', action='store_true')
    parser.add_argument('--scenarios', nargs='*', default=[])
    args = parser.parse_args()
    evidence = {'stage': args.stage, 'baseUrl': args.base_url, 'rows': []}
    def record(row):
        evidence['rows'].append(row)
        persist(args.output, evidence)
        print(json.dumps({key: row.get(key) for key in ('scenario','error','elapsedMs','firstVisibleMs','firstContentMs','answerStatus','requestId')}, ensure_ascii=True), flush=True)
    {'direct': direct, 'backend': backend, 'browser': browser}[args.stage](args, record)


if __name__ == '__main__':
    main()
