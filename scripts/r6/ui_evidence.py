"""R6 learning-loop UI evidence: isolated delivery-DB copy + real FastAPI service + Playwright.

What it proves (all numbers come from the real service, never mocked):
  1. #space/review renders GET learning-loop/review, /summary and /weak-points;
     scene tabs use real sceneCounts; quarantined / answerHidden / history states render.
  2. A real wrong attempt is created through POST /catalog/attempts, appears in the
     unified review list with its real answer/explanation.
  3. Retry: POST learning-loop/retry returns a public body (no answer), the UI submits
     through the existing POST /catalog/attempts, then review+summary refresh and the
     mastered question really leaves the wrong list.
  4. retry idempotency (same operationId replays, different payload -> 409) via raw fetch.
  5. Empty state for a freshly registered account (zero attempts, no fabricated rows).

Only .tmp/r6-ui/db (a sqlite backup copy) is written. No paid model call is made.
Run: .venv\\Scripts\\python.exe -m scripts.r6.ui_evidence
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.xueya.app import create_app
from backend.xueya.config import Config

WORK = ROOT / '.tmp' / 'r6-ui'
DB_DIR = WORK / 'db'
DB_FILE = DB_DIR / 'workspace.sqlite'
SOURCE_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r6-ui'
RESULT_FILE = EVIDENCE / 'result.json'
# This machine has no Google Chrome; Playwright drives the installed Chromium-based
# Microsoft Edge (same engine family). CHROME_PATH overrides the lookup when available.
BROWSER_CANDIDATES = [
    Path(os.environ.get('CHROME_PATH', 'C:/Program Files/Google/Chrome/Application/chrome.exe')),
    Path('C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'),
    Path(os.environ.get('LOCALAPPDATA', '')) / 'Google/Chrome/Application/chrome.exe',
    Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'),
    Path('C:/Program Files/Microsoft/Edge/Application/msedge.exe'),
]
CHROME = next((str(item) for item in BROWSER_CANDIDATES if item.is_file()), None)
BROWSER_LABEL = CHROME.split('/')[-1] if CHROME else None
USERNAME = 'course-tester'
PASSWORD = 'R6UiReview2026'
LL = '/api/learning/space/catalog/learning-loop'
ATTEMPTS = '/api/learning/space/catalog/attempts'
VIEWPORTS = ((1440, 900), (1280, 800))

checks = []
screenshots = []
api_summaries = {}
fixtures = []
console_errors = []
page_errors = []
retry_records = []
failure = None


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def check(name, ok, detail=None):
    checks.append({'name': name, 'ok': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + name, flush=True)
    if not ok:
        raise AssertionError(name + ' :: ' + json.dumps(detail, ensure_ascii=False, default=str)[:1500])
    return True


def warn(name, ok, detail=None):
    checks.append({'name': name, 'ok': bool(ok), 'detail': detail, 'soft': True})
    print(('PASS ' if ok else 'WARN ') + name, flush=True)


def owner_for(username):
    return 'account-' + hashlib.sha256(username.encode()).hexdigest()[:40]


def copy_database():
    DB_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in ('', '-wal', '-shm'):
        candidate = Path(str(DB_FILE) + suffix)
        if candidate.exists():
            candidate.unlink()
    source = sqlite3.connect('file:' + str(SOURCE_DB) + '?mode=ro', uri=True)
    target = sqlite3.connect(str(DB_FILE))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return {'source': str(SOURCE_DB), 'sourceSha256': sha256(SOURCE_DB),
            'copy': str(DB_FILE), 'copySha256': sha256(DB_FILE),
            'sourceBytes': SOURCE_DB.stat().st_size,
            'note': 'sqlite backup snapshot; delivery DB is opened read-only and never mutated'}


def reset_isolated_account():
    import secrets
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac('sha256', PASSWORD.encode(), bytes.fromhex(salt), 600000).hex()
    record = {'username': USERNAME, 'salt': salt, 'hash': derived, 'iterations': 600000}
    connection = sqlite3.connect(str(DB_FILE))
    try:
        connection.execute("INSERT INTO meta(key,value) VALUES('local-account-v1',?) "
                           'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                           (json.dumps(record),))
        connection.commit()
    finally:
        connection.close()


def read_rows(sql, params=()):
    connection = sqlite3.connect('file:' + str(DB_FILE) + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()


def write_rows(sql, params=()):
    connection = sqlite3.connect(str(DB_FILE))
    try:
        cursor = connection.execute(sql, params)
        connection.commit()
        return cursor.rowcount
    finally:
        connection.close()


def pick_candidates(owner):
    rows = read_rows(
        "SELECT q.id, q.current_version AS version, q.scene, v.type, v.options_json, v.answer_json, v.subject"
        ' FROM questions q'
        ' JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version'
        ' JOIN question_publications p ON p.question_id=q.id AND p.status=?'
        " WHERE q.status='active' AND q.scene='course' AND q.visibility='public_fixed' AND v.type='single'"
        " AND v.review_status='approved'"
        " AND v.license_status IN ('original','authorized','public_domain','cc_by','cc_by_sa')"
        ' AND p.question_version=q.current_version AND p.content_hash=v.content_hash'
        ' AND q.id<>?'
        ' AND NOT EXISTS (SELECT 1 FROM attempts a WHERE a.question_id=q.id AND a.owner_id=?)'
        ' ORDER BY q.id LIMIT 6', ('published', 'ds-c01-n1-q3', owner))
    output = []
    for row in rows:
        options = json.loads(row['options_json'] or '[]')
        answer = json.loads(row['answer_json'])
        if not isinstance(options, list) or len(options) < 2 or not isinstance(answer, int):
            continue
        output.append({'id': row['id'], 'version': int(row['version']), 'scene': row['scene'],
                       'options': options, 'answer': answer, 'subject': row['subject']})
    return output


def question_answer(question_id):
    rows = read_rows('SELECT v.answer_json FROM questions q JOIN question_versions v '
                     'ON v.question_id=q.id AND v.version=q.current_version WHERE q.id=?', (question_id,))
    return json.loads(rows[0]['answer_json']) if rows else None


def set_publication(question_id, status):
    changed = write_rows('UPDATE question_publications SET status=? WHERE question_id=?', (status, question_id))
    fixtures.append({'kind': 'publication-status', 'questionId': question_id, 'status': status,
                     'changedRows': changed, 'synthetic': True,
                     'note': 'gate-state fixture on the isolated copy only; reverted after screenshot'})
    return changed


def create_active_exam(question_id, version):
    stamp = now_iso()
    paper_id = 'r6-ui-fixture-paper'
    write_rows('DELETE FROM paper_questions WHERE paper_id=?', (paper_id,))
    write_rows('DELETE FROM papers WHERE id=?', (paper_id,))
    write_rows('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
               'snapshot_hash,source_ref,created_at,updated_at,started_at,deadline,submitted_at,revision,result_json) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (paper_id, None, 'full', None, owner_for(USERNAME), 'running', 100, 120,
                'r6-ui-fixture', None, stamp, stamp, int(time.time()), int(time.time()) + 3600, None, 1, None))
    write_rows('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
               'VALUES(?,?,?,?,?,?)', (paper_id, 1, question_id, int(version), 1, '{}'))
    fixtures.append({'kind': 'running-exam', 'questionId': question_id, 'paperId': paper_id,
                     'deadline': 'now+3600s', 'synthetic': True,
                     'note': 'future-deadline running paper on the isolated copy only; deleted after screenshot'})


def remove_active_exam():
    write_rows('DELETE FROM paper_questions WHERE paper_id=?', ('r6-ui-fixture-paper',))
    write_rows('DELETE FROM papers WHERE id=?', ('r6-ui-fixture-paper',))


def trim_review(payload):
    if not isinstance(payload, dict):
        return payload
    return {'ok': payload.get('ok'), 'scene': payload.get('scene'), 'count': payload.get('count'),
            'limited': payload.get('limited'), 'counts': payload.get('counts'),
            'sceneCounts': payload.get('sceneCounts'), 'attempts': payload.get('attempts'),
            'activeExamQuestions': payload.get('activeExamQuestions'), 'legacy': payload.get('legacy'),
            'questions': [{key: item.get(key) for key in (
                'questionId', 'type', 'scenes', 'quarantined', 'answerHidden', 'questionAvailable',
                'retryable', 'wrongCount', 'attemptCount', 'publicationStatus', 'contentChanged')}
                for item in (payload.get('questions') or [])[:6]]}


def trim_summary(payload):
    if not isinstance(payload, dict):
        return payload
    return {'ok': payload.get('ok'), 'summary': payload.get('summary'), 'scenes': payload.get('scenes')}


def trim_mastery(payload):
    if not isinstance(payload, dict):
        return payload
    return {'ok': payload.get('ok'),
            'courses': [{key: course.get(key) for key in ('courseId', 'name', 'questionCount', 'attempted', 'mastered', 'accuracy')}
                        for course in (payload.get('courses') or [])],
            'subjects': [{key: subject.get(key) for key in ('subject', 'questionCount', 'attempted', 'mastered', 'accuracy')}
                         for subject in (payload.get('subjects') or [])]}


def trim_weak(payload):
    if not isinstance(payload, dict):
        return payload
    return {'ok': payload.get('ok'), 'totals': payload.get('totals'),
            'courses': [{'courseId': course.get('courseId'), 'name': course.get('name'),
                         'weakNodes': course.get('weakNodes'), 'unlearnedNodes': course.get('unlearnedNodes'),
                         'masteredNodes': course.get('masteredNodes'), 'attemptedNodes': course.get('attemptedNodes')}
                        for course in (payload.get('courses') or [])]}


class Evidence:
    def __init__(self, base):
        self.base = base
        self.context = None
        self.page = None
        self.token = None

    def raw(self, path, method='POST', body=None):
        """Raw HTTP through Playwright APIRequestContext (keeps intentional 409s out of the page console)."""
        headers = {'X-Xueya-Token': self.token, 'Content-Type': 'application/json'}
        data = None if body is None else json.dumps(body, ensure_ascii=False)
        response = self.context.request.fetch(self.base + path, method=method, headers=headers, data=data)
        try:
            payload = response.json()
        except Exception:
            payload = None
        return {'status': response.status, 'ok': response.ok, 'payload': payload}

    def js_call(self, path, method='GET', body=None, token=True):
        body_json = 'null' if body is None else json.dumps(body, ensure_ascii=False)
        headers = "{'X-Xueya-Token': window.XueyaPlatform.token" + (", 'Content-Type': 'application/json'" if body is not None else '') + '}'
        script = ('(async () => {'
                  ' const options = {method: ' + json.dumps(method) + ', headers: ' + headers + '};'
                  + (' options.body = JSON.stringify(' + body_json + ');' if body is not None else '')
                  + ' const response = await fetch(' + json.dumps(path) + ', options);'
                  ' let payload = null; try { payload = await response.json(); } catch (error) {}'
                  ' return {status: response.status, ok: response.ok, payload: payload};'
                  '})()')
        return self.page.evaluate(script)

    def fetch_json(self, path, method='GET', body=None):
        result = self.js_call(path, method, body)
        return result

    def review(self, scene='all'):
        suffix = '' if scene == 'all' else '?scene=' + scene
        return self.fetch_json(LL + '/review' + suffix)

    def snapshot(self):
        payload = self.page.evaluate(
            '(async () => {'
            ' const get = async (path) => { const response = await fetch(path, {headers:{"X-Xueya-Token":window.XueyaPlatform.token}}); return response.json(); };'
            ' return {review: await get(' + json.dumps(LL + '/review?scene=all') + '),'
            ' summary: await get(' + json.dumps(LL + '/summary') + '),'
            ' weak: await get(' + json.dumps(LL + '/weak-points') + ')};'
            '})()')
        return payload

    def wait_review_ready(self):
        self.page.wait_for_function(
            '() => document.querySelector(".ll-module") && '
            '(document.querySelector(".ll-empty") || document.querySelector(".ll-row") || document.querySelector(".ll-error"))',
            timeout=30000)

    def wait_rows(self, expected):
        self.page.wait_for_function(
            '() => document.querySelectorAll(".ll-row").length === ' + str(expected), timeout=20000)

    def shot(self, name, description, viewport=None):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / name
        if viewport:
            self.page.set_viewport_size({'width': viewport[0], 'height': viewport[1]})
            self.page.wait_for_timeout(120)
        self.page.screenshot(path=str(path), animations='disabled')
        screenshots.append({'file': name, 'viewport': viewport or 'current', 'description': description})
        print('SHOT ' + name, flush=True)
        return path

    def overflow(self):
        return self.page.evaluate('({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})')


def wait_server(server, deadline_seconds=20):
    deadline = time.monotonic() + deadline_seconds
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError('uvicorn did not start in time')
        time.sleep(0.04)


def result_payload(database, base, port):
    return {
        'generatedAt': now_iso(),
        'branch': 'remediation/r1-r6-20261213',
        'mode': 'isolated delivery-DB copy + real FastAPI service + Playwright system Chromium browser',
        'browser': BROWSER_LABEL,
        'paidApiCalls': 0,
        'database': database,
        'server': {'baseUrl': base, 'port': port, 'catalogEnabled': True},
        'account': {'username': USERNAME, 'passwordMasked': True, 'owner': owner_for(USERNAME)},
        'checks': checks,
        'apiSummaries': api_summaries,
        'retryRecords': retry_records,
        'fixtures': fixtures,
        'screenshots': screenshots,
        'consoleErrors': console_errors,
        'pageErrors': page_errors,
        'failure': failure,
        'testCommands': [
            'node --check frontend/js/practice-view.js',
            'node scripts/test.js --frontend',
            '.venv\\Scripts\\python.exe -m scripts.r6.ui_evidence',
            '.venv\\Scripts\\python.exe -m pytest -q tests/python/test_stage11_learning_loop.py tests/python/test_frontend_api_contract.py',
        ],
        'notes': [
            'All summary/review numbers recorded here are read back from the real service JSON.',
            'The wrong attempt on the selected published course question is created through POST /api/learning/space/catalog/attempts.',
            'quarantine / running-exam states are DB fixtures on the isolated copy only (marked synthetic) and are reverted after screenshots.',
            'No backend file was modified; only frontend/js/practice-view.js and frontend/css/practice.css.',
        ],
    }


def run_browser(browser, base, candidate):
    evidence = Evidence(base)
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
    evidence.context = context
    login = context.request.post(base + '/api/account/login',
                                 data=json.dumps({'username': USERNAME, 'password': PASSWORD}),
                                 headers={'Content-Type': 'application/json'})
    check('隔离副本账号登录成功（真实 /api/account/login）', login.ok, {'status': login.status})
    bootstrap = context.request.get(base + '/api/platform/bootstrap')
    evidence.token = bootstrap.json()['token']
    check('从 /api/platform/bootstrap 取得真实本地 token', bool(evidence.token), {'tokenLength': len(evidence.token)})
    page = context.new_page()
    evidence.page = page
    page.set_default_timeout(20000)
    page.on('pageerror', lambda error: page_errors.append(str(error)))
    page.on('console', lambda message: console_errors.append(message.type + ': ' + message.text)
            if message.type == 'error' else None)
    captured = []
    page.on('response', lambda response: capture_response(response, captured))
    page.goto(base + '/#space/review', wait_until='domcontentloaded')
    evidence.wait_review_ready()

    baseline = evidence.snapshot()
    mastery_baseline = evidence.fetch_json(LL + '/mastery')['payload']
    api_summaries['before'] = {'review': trim_review(baseline['review']), 'summary': trim_summary(baseline['summary']),
                               'weakPoints': trim_weak(baseline['weak']), 'mastery': trim_mastery(mastery_baseline)}
    review = baseline['review']
    summary = baseline['summary']['summary']
    check('review 接口返回真实数据', isinstance(review, dict) and review.get('ok') is True,
          {'counts': review.get('counts')})
    check('summary 接口返回真实数据', isinstance(summary, dict) and summary.get('attempts'),
          {'attempts': summary.get('attempts')})
    check('页面出现学习闭环模块', page.locator('.ll-module').count() == 1, {})
    check('场景页签为 全部/课程练习/408 考试', page.locator('.ll-tabs .ll-tab').count() == 3,
          {'tabs': page.locator('.ll-tabs .ll-tab').all_inner_texts()})
    tab_counts = page.locator('.ll-tabs .ll-tab-count').all_inner_texts()
    expected_tabs = [str(review['sceneCounts'][scene]) for scene in ('all', 'course', 'exam408')]
    check('页签计数等于真实 sceneCounts', tab_counts == expected_tabs,
          {'rendered': tab_counts, 'sceneCounts': review['sceneCounts']})
    rendered_rows = page.locator('.ll-row').count()
    check('统一列表条数等于 review.count', rendered_rows == review['count'],
          {'rendered': rendered_rows, 'apiCount': review['count']})
    stat_texts = page.locator('.ll-stat').all_inner_texts()
    check('概览显示真实作答数', any(str(summary['attempts']['total']) in text and '真实作答' in text for text in stat_texts),
          {'stats': stat_texts})
    weak_text = page.locator('.ll-weak').inner_text()
    check('薄弱知识点面板显示未学习不计算百分比提示', '不计算百分比' in weak_text, {'weakText': weak_text[:500]})
    first_viewport = evidence.overflow()
    check('1440x900 无横向溢出', first_viewport['scrollWidth'] <= first_viewport['innerWidth'], first_viewport)
    evidence.shot('r6-review-overview-1440x900.png', '统一错题本：概览/薄弱知识点/场景页签/真实错题列表（1440x900）', (1440, 900))
    second_viewport = evidence.overflow()
    check('1280x800 无横向溢出', second_viewport['scrollWidth'] <= second_viewport['innerWidth'], second_viewport)
    evidence.shot('r6-review-overview-1280x800.png', '统一错题本 1280x800', (1280, 800))
    page.set_viewport_size({'width': 1440, 'height': 900})

    # /mastery portrait: real course/subject numbers, unlearned accuracy stays null ("—").
    page.click('.ll-mastery > summary')
    page.wait_for_selector('.ll-mastery[open]')
    mastery_courses = mastery_baseline.get('courses') or []
    mastery_rows = page.locator('.ll-mastery-table').first.locator('tbody tr').count()
    check('掌握画像 /mastery 真实课程数与接口一致', mastery_rows == len(mastery_courses),
          {'rendered': mastery_rows, 'api': len(mastery_courses)})
    if mastery_courses:
        first_course = mastery_courses[0]
        first_row = page.locator('.ll-mastery-table').first.locator('tbody tr').first.inner_text()
        zero_percent_ok = ('—' in first_row) if int(first_course.get('attempted') or 0) == 0 else True
        check('掌握画像未作答课程的正确率显示“—”不计算百分比',
              str(first_course.get('name') or '') in first_row and zero_percent_ok,
              {'row': first_row, 'attempted': first_course.get('attempted'), 'accuracy': first_course.get('accuracy')})
    page.evaluate('scrollTo(0, Math.max(0, document.querySelector(".ll-mastery").getBoundingClientRect().top + window.scrollY - 150))')
    page.wait_for_timeout(120)
    evidence.shot('r6-review-mastery-1440x900.png',
                  '课程/科目掌握画像（GET /mastery 真实数据）：未作答显示“—”，不计算百分比', (1440, 900))
    page.click('.ll-mastery > summary')
    page.wait_for_timeout(120)

    # Scene tabs use the real per-scene latest attempts.
    for scene, expected in (('course', review['sceneCounts']['course']), ('exam408', review['sceneCounts']['exam408'])):
        page.click('[data-action="ll-scene"][data-scene="' + scene + '"]')
        if expected:
            evidence.wait_rows(expected)
        else:
            page.wait_for_selector('.ll-empty')
        api_scene = evidence.review(scene)
        check('场景页签 ' + scene + ' 与 GET /review?scene=' + scene + ' 一致',
              api_scene['payload']['count'] == expected and page.locator('.ll-row').count() == expected,
              {'api': api_scene['payload']['count'], 'rendered': page.locator('.ll-row').count()})
    page.click('[data-action="ll-scene"][data-scene="all"]')
    evidence.wait_rows(review['count'])

    # Normal retryable item shows the real answer/explanation.
    retry_item = next(item for item in review['questions'] if item.get('retryable'))
    page.click('.ll-row[data-id="' + retry_item['questionId'] + '"]')
    page.wait_for_selector('.ll-answer')
    detail_text = page.locator('.ll-detail').inner_text()
    check('正常题显示标准答案与解析', '标准答案与解析' in detail_text and '标准答案：' in detail_text,
          {'questionId': retry_item['questionId']})
    check('正常题标注正确选项', page.locator('.ll-detail .ll-option.is-correct').count() >= 1, {})
    check('正常题显示真实错误次数', str(retry_item['wrongCount']) in detail_text, {'wrongCount': retry_item['wrongCount']})
    evidence.shot('r6-review-normal-answer-1440x900.png', '可复练正常题：真实答案/解析/错误次数（1440x900）', (1440, 900))

    # Orphaned history rows keep the record but never show an answer.
    orphan = next((item for item in review['questions'] if item.get('questionAvailable') is False), None)
    if orphan:
        page.click('.ll-row[data-id="' + orphan['questionId'] + '"]')
        page.wait_for_timeout(120)
        orphan_text = page.locator('.ll-detail').inner_text()
        check('题体缺失历史显示真实说明且不显示答案',
              '历史记录（题体已不存在）' in orphan_text and page.locator('.ll-detail .ll-answer').count() == 0,
              {'questionId': orphan['questionId'], 'text': orphan_text[:300]})

    # Real wrong attempt through the existing catalog attempts endpoint.
    wrong_answer = (candidate['answer'] + 1) % len(candidate['options'])
    attempt_body = {'questionId': candidate['id'], 'questionVersion': candidate['version'], 'scene': 'course',
                    'answer': wrong_answer, 'operationId': 'r6-ui-wrong-' + str(uuid.uuid4())}
    attempt = evidence.fetch_json(ATTEMPTS, 'POST', attempt_body)
    check('通过 POST /catalog/attempts 造真实错题作答',
          attempt['status'] == 200 and attempt['payload'].get('ok') is True
          and attempt['payload']['attempt']['grading_status'] == 'graded'
          and float(attempt['payload']['attempt']['score']) < float(attempt['payload']['attempt']['max_score']),
          {'status': attempt['status'], 'answer': wrong_answer, 'attempt': {key: attempt['payload'].get('attempt', {}).get(key)
                                                                           for key in ('id', 'score', 'max_score', 'grading_status')}})
    api_summaries['afterWrongAttempt'] = trim_summary(evidence.fetch_json(LL + '/summary')['payload'])
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()
    evidence.wait_rows(review['count'] + 1)
    page.click('.ll-row[data-id="' + candidate['id'] + '"]')
    page.wait_for_selector('.ll-answer')
    normal_text = page.locator('.ll-detail').inner_text()
    check('真实新错题显示题干/答案/解析', candidate['options'][0][:6] in normal_text and '标准答案与解析' in normal_text,
          {'questionId': candidate['id']})
    evidence.shot('r6-review-real-wrong-answer-1440x900.png',
                  '真实作答生成的错题：题干/选项/标准答案（1440x900）', (1440, 900))

    # Retry API idempotency + 409 conflict through raw fetch (spaceFetch drops 409 bodies).
    operation = 'r6-ui-idem-' + str(uuid.uuid4())
    first = evidence.raw(LL + '/retry', 'POST', {'questionIds': [candidate['id']], 'operationId': operation})
    second = evidence.raw(LL + '/retry', 'POST', {'questionIds': [candidate['id']], 'operationId': operation})
    conflict = evidence.raw(LL + '/retry', 'POST', {'questionIds': [candidate['id'], retry_item['questionId']],
                                                    'operationId': operation})
    record = evidence.raw(LL + '/retry/' + operation, 'GET')
    retry_records.append({
        'first': {'status': first['status'], 'replayed': first['payload'].get('replayed'),
                  'count': first['payload'].get('count'), 'answerIncluded': first['payload'].get('answerIncluded'),
                  'questionKeys': sorted((first['payload'].get('questions') or [{}])[0].keys()),
                  'hasAnswer': 'answer' in (first['payload'].get('questions') or [{}])[0]},
        'second': {'status': second['status'], 'replayed': second['payload'].get('replayed')},
        'conflict': {'status': conflict['status'], 'error': conflict['payload'].get('error')},
        'record': {'status': record['status'], 'questionIds': record['payload'].get('questionIds')},
    })
    first_question = (first['payload'].get('questions') or [{}])[0]
    check('复练返回 public body 且不含答案', first['status'] == 200 and first['payload'].get('answerIncluded') is False
          and 'answer' not in first_question and 'explanation' not in first_question,
          retry_records[-1]['first'])
    check('复练 operationId 幂等重放 replayed=true',
          second['status'] == 200 and second['payload'].get('replayed') is True, retry_records[-1]['second'])
    check('复练同 operationId 不同 payload 返回 409 IDEMPOTENCY_CONFLICT',
          conflict['status'] == 409 and conflict['payload'].get('error') == 'IDEMPOTENCY_CONFLICT',
          retry_records[-1]['conflict'])
    check('GET /retry/{operationId} 可查真实记录', record['status'] == 200
          and record['payload'].get('questionIds') == [candidate['id']], retry_records[-1]['record'])

    # Quarantined fixture: real review API keeps history, hides answer, blocks retry.
    set_publication(candidate['id'], 'quarantined')
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()
    page.click('.ll-row[data-id="' + candidate['id'] + '"]')
    page.wait_for_timeout(150)
    quarantine_text = page.locator('.ll-detail').inner_text()
    check('隔离题显示“已隔离”徽标与纠错说明', '已隔离' in quarantine_text
          and '该历史题未通过 R1 质量门禁' in quarantine_text, {'text': quarantine_text[:500]})
    check('隔离题不再显示答案/解析（服务端不返回 answer/explanation）',
          page.locator('.ll-detail .ll-answer').count() == 0
          and page.locator('.ll-detail .ll-option.is-correct').count() == 0
          and '标准答案：' not in quarantine_text, {'text': quarantine_text[:400]})
    check('隔离题不提供复练入口',
          page.locator('[data-action="ll-retry"][data-id="' + candidate['id'] + '"]').count() == 0, {})
    page.locator('.ll-detail .ll-note-danger').scroll_into_view_if_needed()
    evidence.shot('r6-review-quarantine-1440x900.png', 'R1 隔离题：已隔离徽标 + correctionNote，不显示答案（1440x900）', (1440, 900))
    set_publication(candidate['id'], 'published')
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()
    page.click('.ll-row[data-id="' + candidate['id'] + '"]')
    page.wait_for_selector('.ll-answer')
    check('隔离夹具回滚后答案恢复（真实 published 状态）', page.locator('.ll-detail .ll-answer').count() == 1, {})

    # Running-exam fixture: answerHidden state.
    create_active_exam(candidate['id'], candidate['version'])
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()
    page.click('.ll-row[data-id="' + candidate['id'] + '"]')
    page.wait_for_timeout(150)
    hidden_text = page.locator('.ll-detail').inner_text()
    check('运行中考试题显示“考试进行中，答案暂不可见”', '考试进行中，答案暂不可见' in hidden_text,
          {'text': hidden_text[:400]})
    check('运行中考试题隐藏答案与复练', page.locator('.ll-detail .ll-answer').count() == 0
          and page.locator('[data-action="ll-retry"][data-id="' + candidate['id'] + '"]').count() == 0, {})
    hidden_summary = evidence.fetch_json(LL + '/summary')['payload']
    check('summary.activeExamQuestions 反映真实考试中隐藏题', int(hidden_summary['summary'].get('activeExamQuestions') or 0) >= 1,
          {'activeExamQuestions': hidden_summary['summary'].get('activeExamQuestions')})
    page.locator('.ll-detail .ll-note-warn').scroll_into_view_if_needed()
    evidence.shot('r6-review-exam-hidden-1440x900.png', '运行中考试题：答案暂不可见、不可复练（1440x900）', (1440, 900))
    remove_active_exam()
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()

    # Retry flow: public body -> existing answer component -> catalog attempts -> refresh.
    before_retry = evidence.snapshot()
    before_review = before_retry['review']
    before_summary = before_retry['summary']['summary']
    page.click('.ll-row[data-id="' + retry_item['questionId'] + '"]')
    page.click('[data-action="ll-retry"][data-id="' + retry_item['questionId'] + '"]')
    page.wait_for_selector('.ll-retry')
    page.locator('.ll-retry').scroll_into_view_if_needed()
    retry_panel_text = page.locator('.ll-retry').inner_text()
    check('复练面板使用 retry 返回的公开题体且复练中隐藏标准答案',
          '标准答案：' not in retry_panel_text
          and page.locator('.ll-detail .ll-answer').count() == 0
          and page.locator('.ll-detail .ll-option.is-correct').count() == 0
          and retry_item['questionId'] in page.locator('.ll-detail').inner_text(),
          {'text': retry_panel_text[:400]})
    evidence.shot('r6-retry-answer-1440x900.png', '复练作答：retry public body 进入既有作答组件（1440x900）', (1440, 900))
    correct_answer = question_answer(retry_item['questionId'])
    ui_retry_requests = [entry for entry in captured
                         if '/learning-loop/retry' in entry.get('url', '')
                         and entry.get('request')
                         and entry['request'].get('questionIds') == [retry_item['questionId']]]
    if ui_retry_requests:
        ui_retry = ui_retry_requests[-1]
        response_body = ui_retry.get('response') or {}
        first_ui_question = (response_body.get('questions') or [{}])[0]
        ui_record = {'status': ui_retry.get('status'),
                     'requestKeys': sorted((ui_retry.get('request') or {}).keys()),
                     'answerIncluded': response_body.get('answerIncluded'),
                     'questionHasAnswer': 'answer' in first_ui_question,
                     'operationIdLooksUuid': len(str((ui_retry.get('request') or {}).get('operationId') or '')) == 36}
        retry_records.append({'ui': ui_record})
        check('UI 复练请求使用 crypto.randomUUID 且响应不含答案',
              ui_record['operationIdLooksUuid'] is True and ui_record['answerIncluded'] is False
              and ui_record['questionHasAnswer'] is False, ui_record)
    else:
        warn('未捕获 UI 复练网络响应（仅记录）', True, {})
    page.click('.ll-retry [data-action="ll-pick"][data-index="' + str(correct_answer) + '"]')
    page.click('.ll-retry [data-action="ll-retry-submit"]')
    page.wait_for_selector('.ll-notice-success', timeout=30000)
    page.locator('.ll-notice-success').scroll_into_view_if_needed()
    notice_text = page.locator('.ll-notice-success').inner_text()
    check('复练提交成功并显示真实判分结果', '回答正确' in notice_text, {'notice': notice_text})
    after_review = None
    after_summary = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        current = evidence.snapshot()
        after_review = current['review']
        after_summary = current['summary']['summary']
        ids = [item['questionId'] for item in after_review['questions']]
        if retry_item['questionId'] not in ids and after_summary['attempts']['total'] == before_summary['attempts']['total'] + 1:
            break
        time.sleep(0.2)
    check('复练后 review 真实移除该错题', after_review['counts']['all'] == before_review['counts']['all'] - 1,
          {'beforeAll': before_review['counts']['all'], 'afterAll': after_review['counts']['all'],
           'removed': retry_item['questionId'] not in [item['questionId'] for item in after_review['questions']]})
    check('复练后 summary 真实更新作答与错题统计',
          after_summary['attempts']['total'] == before_summary['attempts']['total'] + 1
          and after_summary['wrongQuestions'] == before_summary['wrongQuestions'] - 1
          and after_summary['masteredNodes'] == before_summary['masteredNodes'] + 1,
          {'before': {key: before_summary.get(key) for key in ('attempts', 'wrongQuestions', 'masteredNodes')},
           'after': {key: after_summary.get(key) for key in ('attempts', 'wrongQuestions', 'masteredNodes')}})
    api_summaries['beforeRetry'] = {'review': trim_review(before_review), 'summary': trim_summary(before_retry['summary'])}
    api_summaries['afterRetry'] = {'review': trim_review(after_review), 'summary': trim_summary({'ok': True, 'summary': after_summary})}
    evidence.shot('r6-retry-submitted-1440x900.png', '复练提交后：真实移除错题并更新统计（1440x900）', (1440, 900))

    # Reload proves the state is server-persisted, not a local illusion.
    page.reload(wait_until='domcontentloaded')
    evidence.wait_review_ready()
    persisted = evidence.snapshot()
    check('页面刷新后复练结果不丢失（服务端真实持久化）',
          persisted['review']['counts']['all'] == after_review['counts']['all']
          and retry_item['questionId'] not in [item['questionId'] for item in persisted['review']['questions']]
          and persisted['summary']['summary']['attempts']['total'] == after_summary['attempts']['total'],
          {'counts': persisted['review']['counts'], 'attempts': persisted['summary']['summary']['attempts']['total']})
    page.click('[data-action="ll-scene"][data-scene="course"]')
    expected_course = int(after_review['sceneCounts']['course'])
    if expected_course:
        evidence.wait_rows(expected_course)
    else:
        page.wait_for_selector('.ll-empty')
    course_ids = page.locator('.ll-row').evaluate_all('(rows) => rows.map((row) => row.dataset.id)')
    check('复练正确后该错题在课程场景中真实移除',
          retry_item['questionId'] not in course_ids and len(course_ids) == expected_course,
          {'rows': course_ids, 'sceneCountsCourse': expected_course})
    page.click('[data-action="ll-scene"][data-scene="all"]')
    page.wait_for_timeout(150)
    weak_before_nodes = []
    for course in (baseline['weak'].get('courses') or []):
        for node in (course.get('nodes') or []):
            if node.get('status') == 'weak':
                weak_before_nodes.append({'nodeId': node.get('nodeId'), 'title': node.get('title') or ''})
    weak_after = page.locator('.ll-weak').inner_text()
    retried_node = next((node['title'] for node in weak_before_nodes
                         if retry_item.get('nodeId') and node['nodeId'] == retry_item.get('nodeId')), None)
    if retried_node:
        check('复练掌握后该节点的薄弱知识点真实移出面板',
              retried_node not in weak_after, {'nodeTitle': retried_node, 'weakText': weak_after[:400]})
    else:
        warn('未找到复练题对应的薄弱节点标题（仅记录）', True, {'weakBefore': weak_before_nodes[:3]})
    api_summaries['afterReload'] = {'review': trim_review(persisted['review']), 'summary': trim_summary(persisted['summary'])}
    evidence.shot('r6-review-after-retry-1440x900.png', '复练并刷新后：课程场景清空、薄弱点更新（1440x900）', (1440, 900))

    # Console/page errors across the whole main-context flow.
    warn('主流程 console 无 error', not console_errors, console_errors[-8:])
    warn('主流程无 pageerror', not page_errors, page_errors[-8:])
    context.close()
    return evidence


def capture_response(response, captured):
    try:
        url = response.url
        if LL in url or '/catalog/attempts' in url:
            entry = {'url': url.split('127.0.0.1')[-1], 'status': response.status}
            if response.request.method == 'POST':
                try:
                    entry['request'] = response.request.post_data_json
                except Exception:
                    entry['request'] = None
                try:
                    entry['response'] = response.json()
                except Exception:
                    entry['response'] = None
            captured.append(entry)
    except Exception:
        return


def run_empty_state(browser, base):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block')
    credentials = {'username': 'r6empty', 'password': 'R6Empty2026', 'confirmPassword': 'R6Empty2026'}
    register = context.request.post(base + '/api/account/register', data=json.dumps(credentials),
                                    headers={'Content-Type': 'application/json'})
    check('新账号真实注册成功（空态账号）', register.ok, {'status': register.status})
    page = context.new_page()
    page.set_default_timeout(20000)
    empty_errors = []
    page.on('pageerror', lambda error: (page_errors.append('empty: ' + str(error)), empty_errors.append(str(error))))
    page.on('console', lambda message: console_errors.append('empty: ' + message.type + ': ' + message.text)
            if message.type == 'error' else None)
    page.goto(base + '/#space/review', wait_until='domcontentloaded')
    page.wait_for_selector('.ll-module', state='visible')
    page.wait_for_selector('.ll-empty', timeout=30000)
    empty_text = page.locator('.ll-empty').inner_text()
    check('空态账号显示“暂无真实错题记录”且无伪造条目', '暂无真实错题记录' in empty_text and page.locator('.ll-row').count() == 0,
          {'text': empty_text[:400]})
    empty_summary = page.evaluate(
        '(async () => (await (await fetch(' + json.dumps(LL + '/summary') + ', {headers:{"X-Xueya-Token":window.XueyaPlatform.token}})).json()))()')
    check('空态 summary 真实为 0 作答/0 错题',
          empty_summary['summary']['attempts']['total'] == 0 and empty_summary['summary']['wrongQuestions'] == 0,
          {'attempts': empty_summary['summary']['attempts'], 'wrongQuestions': empty_summary['summary']['wrongQuestions']})
    overflow = page.evaluate('({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})')
    check('空态 1440x900 无横向溢出', overflow['scrollWidth'] <= overflow['innerWidth'], overflow)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE / 'r6-review-empty-1440x900.png'
    page.screenshot(path=str(path), animations='disabled')
    screenshots.append({'file': 'r6-review-empty-1440x900.png',
                        'viewport': '1440x900', 'description': '新账号真实空态：0 作答、0 错题、不预填进度（1440x900）'})
    warn('空态 console 无 error', not empty_errors, empty_errors[-5:])
    context.close()


def main():
    global failure
    database = None
    base = ''
    port = 0
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    base = 'http://127.0.0.1:' + str(port)
    server = None
    try:
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        check('系统 Chromium 浏览器可用', bool(CHROME), {'browser': CHROME})
        database = copy_database()
        reset_isolated_account()
        owner = owner_for(USERNAME)
        candidates = pick_candidates(owner)
        check('隔离副本存在可作答的真实发布题（用于真实错题作答）', bool(candidates),
              {'candidates': [item['id'] for item in candidates]})
        candidate = candidates[0]
        config = Config(data_dir=DB_DIR, catalog_enabled=True, model='r6-ui-evidence',
                        auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                        require_local_token=True)
        app = create_app(config, start_jobs=False)
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        wait_server(server)
        print('serving ' + base + ' (isolated db ' + str(DB_FILE) + ')', flush=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=CHROME, headless=True)
            try:
                run_browser(browser, base, candidate)
                run_empty_state(browser, base)
            finally:
                browser.close()
        check('主流程与空态流程无 pageerror', not page_errors, page_errors[:8])
        check('主流程与空态流程无 console error', not console_errors, console_errors[:8])
        check('证据截图齐全',
              len([item for item in screenshots if item['file'].startswith('r6-')]) >= 8,
              [item['file'] for item in screenshots])
    except Exception as error:
        failure = {'error': repr(error), 'trace': traceback.format_exc()[-4000:]}
        print('FAILED: ' + repr(error), flush=True)
        print(traceback.format_exc(), flush=True)
    finally:
        try:
            if server is not None:
                server.should_exit = True
            sock.close()
        except Exception:
            pass
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        payload = result_payload(database, base, port)
        payload['ok'] = failure is None and all(item.get('ok') for item in checks if not item.get('soft'))
        RESULT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print('result -> ' + str(RESULT_FILE), flush=True)
        print(json.dumps({'ok': payload['ok'], 'checks': len(checks),
                          'failed': [item['name'] for item in checks if not item.get('ok')],
                          'screenshots': [item['file'] for item in screenshots],
                          'consoleErrors': console_errors,
                          'pageErrors': page_errors}, ensure_ascii=False, indent=2), flush=True)
    if failure is not None:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
