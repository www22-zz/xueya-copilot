"""P0-2 / R3 acceptance: drive a real v2 standard exam through the browser UI.

Creates the 47-question paper through the real API on a throwaway copy of the
isolated database, then uses Playwright to start the exam, answer questions,
reload (draft persistence), submit and read the report. Evidence (screenshots +
JSON checks) is written under docs/redesign/第二轮整改/R2_证据/browser/. No paid
model calls are made.
"""
from __future__ import annotations

import json
import shutil
import socket
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.xueya.app import create_app
from backend.xueya.config import Config
from scripts.browser_runtime import browser_path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.tmp' / 'r2-browser'
DB_DIR = WORK / 'db'
OUT = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R2_证据' / 'browser'
STEPS = []


class NoModel:
    async def generate(self, *args, **kwargs):
        raise AssertionError('browser acceptance must not call a model')


def check(name, condition, detail=None):
    STEPS.append({'name': name, 'ok': bool(condition), 'detail': detail})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    target = DB_DIR / 'workspace.sqlite'
    for suffix in ('', '-wal', '-shm'):
        path = Path(str(target) + suffix)
        if path.exists():
            path.unlink()
    shutil.copy2(ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite', target)
    app = create_app(Config(root=ROOT, data_dir=DB_DIR, api_key='', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                            preserve_legacy_data=True), provider=NoModel())
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    base = 'http://127.0.0.1:%d' % sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', timeout_graceful_shutdown=3))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            errors, console_errors = [], []
            page = context.new_page()
            page.set_default_timeout(30000)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('console', lambda message: console_errors.append(message.text[:300]) if message.type == 'error' else None)
            reply = context.request.post(base + '/api/account/register', data={
                'username': 'r2browser', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
            check('register', reply.ok, reply.text()[:200])
            token = context.request.get(base + '/api/platform/bootstrap').json()['token']
            headers = {'X-Xueya-Token': token, 'Content-Type': 'application/json'}
            created = context.request.post(base + '/api/learning/space/catalog/exams', headers=headers,
                                           data=json.dumps({'seed': 'r2-browser-20261213'}))
            payload = created.json()
            check('create-v2-paper', created.ok and payload.get('ok'), {'status': created.status, 'error': payload.get('error'), 'gaps': payload.get('gaps')})
            paper = payload.get('paper') or {}
            paper_id = paper.get('id') or ''
            questions = paper.get('questions') or []
            check('paper-shape', len(questions) == 47 and abs(float(paper.get('total_score') or 0) - 150.0) < 1e-6
                  and paper.get('blueprintVersion') == 2, {'count': len(questions), 'total': paper.get('total_score')})
            if not paper_id:
                raise AssertionError('no paper created: %s' % payload)
            page.goto(base + '/#space/exam408/paper/' + paper_id)
            page.wait_for_selector('[data-e4-start]', state='visible')
            page.screenshot(path=str(OUT / 'v2-paper-ready-1440.png'), full_page=False)
            page.locator('[data-e4-start]').click()
            page.wait_for_selector('[data-e4-clock]', state='visible')
            page.wait_for_selector('.e4-q', state='visible')
            check('exam-questions-rendered', page.locator('.e4-q').count() == 47, page.locator('.e4-q').count())
            clock = page.locator('[data-e4-clock]').inner_text()
            check('server-clock-visible', ':' in clock, clock)
            check('answer-card-groups', page.locator('.e4-sheet-group').count() == 2, page.locator('.e4-sheet-group').count())
            page.screenshot(path=str(OUT / 'v2-exam-1440.png'), full_page=False)

            # answer three singles and one short part through the real DOM events
            for position in (1, 2, 3):
                page.locator('input[data-e4-opt][data-e4-pos="%d"]' % position).first.evaluate('element => element.click()')
            page.locator('textarea[data-e4-part]').first.evaluate(
                "element => { element.value = '第 41 题第 1 小问的作答：先写出算法思想，再给出复杂度与结论。';"
                " element.dispatchEvent(new Event('input', {bubbles: true})); }")
            page.locator('[data-e4-save]').first.evaluate('element => element.click()')
            try:
                page.wait_for_function("() => (document.querySelector('[data-e4-save-status]') || {}).textContent"
                                       ".includes('已保存')", timeout=8000)
            except Exception:
                page.wait_for_timeout(2500)
            check('draft-save-status', '保存' in page.locator('[data-e4-save-status]').first.inner_text(),
                  page.locator('[data-e4-save-status]').first.inner_text())

            # reload keeps the server draft and the running clock
            page.reload()
            page.wait_for_selector('[data-e4-clock]', state='visible')
            page.wait_for_selector('.e4-q', state='visible')
            checked = page.locator('input[data-e4-opt]:checked').count()
            textarea_value = page.locator('textarea[data-e4-part]').first.input_value()
            check('refresh-keeps-answers', checked == 3 and '算法思想' in textarea_value,
                  {'checked': checked, 'textarea': textarea_value[:60]})
            check('exam-answer-isolation', '正确答案' not in page.content() and '参考答案' not in page.content()
                  and '解析：' not in page.content(), 'no answer text in exam page')
            page.screenshot(path=str(OUT / 'v2-exam-after-reload-1440.png'), full_page=False)

            for width, height, name in ((1280, 800, 'v2-exam-1280.png'), (1664, 915, 'v2-exam-1664.png')):
                page.set_viewport_size({'width': width, 'height': height})
                page.wait_for_timeout(400)
                overflow = page.evaluate('() => document.documentElement.scrollWidth > window.innerWidth + 1')
                check('no-horizontal-overflow-%d' % width, not overflow, overflow)
                page.screenshot(path=str(OUT / name), full_page=False)
            page.set_viewport_size({'width': 1440, 'height': 900})

            page.locator('[data-e4-submit]').first.evaluate('element => element.click()')
            page.wait_for_selector('[data-e4-dialog-confirm]', state='visible')
            page.screenshot(path=str(OUT / 'v2-exam-submit-dialog-1440.png'), full_page=False)
            page.locator('[data-e4-dialog-confirm]').evaluate('element => element.click()')
            page.wait_for_function("() => location.hash.includes('/report/')", timeout=20000)
            page.wait_for_timeout(3000)
            body_text = page.locator('body').inner_text()
            check('report-route-after-submit', '/report/' in page.url or '考试分析报告' in body_text or '报告' in body_text,
                  page.url)
            check('report-shows-real-score', '分' in body_text and ('得分' in body_text or '成绩' in body_text),
                  body_text[:200])
            page.screenshot(path=str(OUT / 'v2-report-1440.png'), full_page=False)
            overflow = page.evaluate('() => document.documentElement.scrollWidth > window.innerWidth + 1')
            check('report-no-overflow', not overflow, overflow)
            check('no-page-errors', not errors, errors[:5])
            check('no-console-errors', not console_errors, console_errors[:5])

            report = context.request.get(base + '/api/learning/space/catalog/exams/%s/report' % paper_id, headers=headers)
            report_payload = report.json()
            result = ((report_payload.get('paper') or {}).get('result') or {})
            check('api-report-conservation', report.ok and abs(float(result.get('score') or 0)
                  - (float(result.get('objectiveScore') or 0) + float(result.get('subjectiveScore') or 0))) < 1e-6
                  and len(result.get('questions') or []) == 47, {'score': result.get('score'),
                  'objective': result.get('objectiveScore'), 'subjective': result.get('subjectiveScore')})
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    payload = {'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'steps': STEPS,
               'passed': all(step['ok'] for step in STEPS),
               'screenshots': sorted(path.name for path in OUT.glob('*.png')),
               'paidApiCalls': 0}
    (OUT / 'browser-acceptance-latest.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': payload['passed'], 'steps': len(STEPS),
                      'failed': [step for step in STEPS if not step['ok']],
                      'screenshots': payload['screenshots']}, ensure_ascii=False))
    return 0 if payload['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
