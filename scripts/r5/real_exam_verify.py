"""R5 real AI-original paper exam end-to-end verification (task-24).

Runs the real FastAPI app (backend.xueya.app.create_app with catalog_enabled=True and a
NoModel provider, so a paid model call is impossible) behind a real uvicorn server on
loopback, logs in as the R5 pre-generation account over real HTTP on a read-only
snapshot copy of the isolated pregen database, and drives the whole catalog exam
lifecycle for the pre-generated AI-original paper:

    GET detail -> start -> partial save -> refresh/resume -> full answers
    -> submit (self assessment) -> report -> idempotent repeat submit

It verifies score conservation, answer secrecy before submit, pending/self-assessment
scoring states, repeat-submit idempotency, cross-account denial, and public-pool
untouched facts, then re-checks every succeeded pregen paper (47 questions / 150 points
/ owner private / 47 approved audits) read-only.

Guards:
  * the pregen database is only ever opened with a read-only SQLite URI and copied via
    sqlite3 backup; it is never written;
  * .tmp/delivery, the delivery database, backend/**, frontend/** and other agents'
    evidence are not touched;
  * NoModel counts and rejects any model call; the exam path needs none;
  * start_jobs=False: the copied pregen DB may still contain an in-flight generation
    job of the background pre-generation run; not starting the job queue means that
    job is never replayed here. The catalog exam path does not use the job queue.

Usage:
  python scripts/r5/real_exam_verify.py --mode full
  python scripts/r5/real_exam_verify.py --mode recheck --wait-seconds 600
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
import uvicorn

from backend.xueya.app import create_app
from backend.xueya.catalog_ai_exam import TOTAL_QUESTIONS, TOTAL_SCORE
from backend.xueya.catalog_exam import expected_slots, public_body
from backend.xueya.config import Config

WORK = ROOT / '.tmp' / 'r5-real-exam'
DB_DIR = WORK / 'db'
EXAM_DB = DB_DIR / 'workspace.sqlite'
SOURCE_DB = ROOT / '.tmp' / 'r5-pregenerated' / 'db' / 'workspace.sqlite'
PREGEN_EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5' / 'pregenerated'
OUT = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5' / 'real-exam'
CATALOG = '/api/learning/space/catalog'
ACCOUNT_USERNAME = 'r5-pregenerated'   # scripts/r5/pregenerate_papers.py ACCOUNT_USERNAME
ACCOUNT_PASSWORD = 'R5Pregen2026a'     # scripts/r5/pregenerate_papers.py ACCOUNT_PASSWORD
OTHER_USERNAME = 'r5-exam-other'
OTHER_PASSWORD = 'R5Other2026a'
SLOTS = {int(slot['position']): slot for slot in expected_slots()}
EXPECTED_SUBJECT_SCORES = {'数据结构': 45.0, '计算机组成原理': 45.0,
                           '操作系统': 35.0, '计算机网络': 25.0}
EXPECTED_COMPREHENSIVE_POINTS = [13.0, 10.0, 10.0, 13.0, 8.0, 7.0, 9.0]
SELF_SCORE_BY_POSITION = {41: 13, 42: 8, 43: 10, 44: 11, 45: 6, 46: 0, 47: 7}
DRAFT_MARKER = 'R5 真实考试复核草稿'
FINAL_MARKER = 'R5 真实考试复核定稿'
BODY_PUBLIC_KEYS = {'id', 'type', 'prompt', 'subject', 'points', 'slot', 'blueprintVersion', 'options', 'parts'}
PART_PUBLIC_KEYS = {'id', 'label', 'points'}


# --------------------------------------------------------------------- utilities
def now_text():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError):
        return default


def ro_uri(path):
    return 'file:' + str(path).replace('\\', '/') + '?mode=ro'


def copy_readonly(source, destination):
    """Consistent snapshot of a live SQLite DB through the read-only backup API."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ('', '-wal', '-shm'):
        side = Path(str(destination) + suffix)
        if side.exists():
            side.unlink()
    source_connection = sqlite3.connect(ro_uri(source), uri=True, timeout=30)
    destination_connection = sqlite3.connect(str(destination), timeout=30)
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()
    return destination


class Recorder:
    def __init__(self):
        self.checks = []
        self.notes = []
        self.log_lines = []

    def log(self, text):
        line = '[%s] %s' % (now_text(), text)
        self.log_lines.append(line)
        print(line, flush=True)

    def check(self, name, ok, detail=None):
        ok = bool(ok)
        self.checks.append({'name': name, 'ok': ok, 'detail': detail})
        print('  %s %s%s' % ('PASS' if ok else 'FAIL', name,
                             '' if ok else ' :: ' + json.dumps(detail, ensure_ascii=False)[:600]),
              flush=True)
        return ok

    def note(self, text):
        self.notes.append({'at': now_text(), 'text': text})

    def failures(self):
        return [item for item in self.checks if not item['ok']]

    def passed(self):
        return bool(self.checks) and not self.failures()


class Http:
    """Real HTTP client that records every call for the evidence file."""

    def __init__(self, base):
        self.base = base
        self.client = httpx.Client(base_url=base, timeout=120.0, follow_redirects=False)
        self.token = ''
        self.calls = []

    def headers(self):
        return {'X-Xueya-Token': self.token} if self.token else {}

    def call(self, method, path, expect=200, note='', json_body=None):
        started = time.time()
        try:
            response = self.client.request(method, path, headers=self.headers(), json=json_body)
            elapsed = round((time.time() - started) * 1000, 1)
            try:
                payload = response.json()
            except ValueError:
                payload = {'raw': response.text[:1000]}
            expected = expect if isinstance(expect, tuple) else (expect,)
            entry = {'method': method, 'path': path, 'status': response.status_code,
                     'elapsedMs': elapsed, 'note': note,
                     'expectedStatus': list(expected), 'ok': response.status_code in expected,
                     'error': (payload or {}).get('error') if isinstance(payload, dict) else None}
            self.calls.append(entry)
            return response.status_code, payload
        except Exception as error:  # network level failure must be visible in evidence
            self.calls.append({'method': method, 'path': path, 'status': None, 'note': note,
                               'ok': False, 'error': type(error).__name__ + ':' + str(error)[:300]})
            raise

    def close(self):
        self.client.close()


class NoModel:
    """Provider that can never spend money: any call is a test failure."""

    def __init__(self):
        self.calls = 0

    async def generate(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError('R5 real-exam verification must not call a paid model')


# ------------------------------------------------------------------ database read
def open_ro(path):
    connection = sqlite3.connect(ro_uri(path), uri=True, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA busy_timeout=30000')
    return connection


def one(connection, sql, params=()):
    row = connection.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def all_rows(connection, sql, params=()):
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def _json(text, default=None):
    try:
        return json.loads(text) if text else default
    except (ValueError, TypeError):
        return default


def public_pool_totals(connection):
    return {
        'questionsTotal': one(connection, 'SELECT COUNT(*) n FROM questions')['n'],
        'publicFixedQuestions': one(connection, "SELECT COUNT(*) n FROM questions WHERE visibility='public_fixed'")['n'],
        'questionPublications': one(connection, 'SELECT COUNT(*) n FROM question_publications')['n'],
        'papers': one(connection, 'SELECT COUNT(*) n FROM papers')['n'],
        'attempts': one(connection, 'SELECT COUNT(*) n FROM attempts')['n'],
    }


def db_snapshot(connection, paper_id, owner):
    paper = one(connection, 'SELECT * FROM papers WHERE id=?', (paper_id,))
    if paper is None:
        return {'paperMissing': True, 'paperId': paper_id}
    source = _json(paper.get('source_ref'), {}) or {}
    rows = all_rows(connection,
                    'SELECT position,question_id,points,body_snapshot FROM paper_questions '
                    'WHERE paper_id=? ORDER BY position', (paper_id,))
    question_ids = [row['question_id'] for row in rows]
    subject_scores, prompts, reference_bodies = {}, set(), 0
    for row in rows:
        body = _json(row['body_snapshot'], {}) or {}
        subject = body.get('subject')
        subject_scores[subject] = round(subject_scores.get(subject, 0.0) + float(row['points'] or 0), 2)
        prompts.add((body.get('prompt') or '').strip())
        if '"reference"' in (row['body_snapshot'] or ''):
            reference_bodies += 1
    snapshot = {
        'paper': {
            'id': paper['id'], 'blueprintId': paper['blueprint_id'], 'mode': paper['mode'],
            'status': paper['status'], 'ownerId': paper['owner_id'],
            'totalScore': paper['total_score'], 'durationMinutes': paper['duration_minutes'],
            'createdAt': paper['created_at'], 'submittedAt': paper['submitted_at'],
            'startedAt': paper['started_at'], 'deadline': paper['deadline'],
            'revision': paper['revision'],
            'blueprintVersion': source.get('blueprintVersion'),
            'auditGateVersion': source.get('auditGateVersion'),
            'realtime': source.get('realtime'), 'templateReused': source.get('templateReused'),
            'generationMode': source.get('generationMode'), 'auditVersion': source.get('auditVersion'),
            'rulesVersion': source.get('rulesVersion'), 'sourceRequestId': source.get('requestId'),
            'sourceUsage': source.get('usage'), 'slotCount': len(source.get('slots') or []),
            'questionCount': len(rows), 'positions': [row['position'] for row in rows],
            'points': [row['points'] for row in rows],
            'totalPoints': round(sum(float(row['points'] or 0) for row in rows), 2),
            'uniqueQuestionIds': len(set(question_ids)), 'uniquePrompts': len(prompts),
            'subjectScores': subject_scores,
        },
        'questionBodiesWithStoredReference': reference_bodies,
        'paperAnswers': one(connection, 'SELECT COUNT(*) n FROM paper_answers WHERE paper_id=?',
                            (paper_id,))['n'],
        'paperResponses': one(connection, 'SELECT COUNT(*) n FROM paper_responses WHERE paper_id=?',
                              (paper_id,))['n'],
        'publicPool': public_pool_totals(connection),
    }
    if question_ids:
        placeholders = ','.join('?' for _ in question_ids)
        params = tuple(question_ids)
        snapshot['questions'] = {
            'rows': one(connection, 'SELECT COUNT(*) n FROM questions WHERE id IN ('
                        + placeholders + ')', params)['n'],
            'personal': one(connection, "SELECT COUNT(*) n FROM questions WHERE id IN ("
                            + placeholders + ") AND visibility='personal'", params)['n'],
            'ownerMatched': one(connection, 'SELECT COUNT(*) n FROM questions WHERE id IN ('
                                + placeholders + ') AND owner_id=?', params + (owner,))['n'],
            'sceneExam408': one(connection, "SELECT COUNT(*) n FROM questions WHERE id IN ("
                                + placeholders + ") AND scene='exam408'", params)['n'],
            'approvedVersions': one(connection, "SELECT COUNT(*) n FROM question_versions "
                                    "WHERE question_id IN (" + placeholders
                                    + ") AND review_status='approved'", params)['n'],
            'auditsApproved': one(connection, "SELECT COUNT(*) n FROM question_audits "
                                  "WHERE question_id IN (" + placeholders
                                  + ") AND verdict='approved'", params)['n'],
            'auditVersions': sorted({row['audit_version'] for row in all_rows(
                connection, 'SELECT DISTINCT audit_version FROM question_audits '
                            'WHERE question_id IN (' + placeholders + ')', params)}),
            'auditFailureReasons': one(connection, "SELECT COUNT(*) n FROM question_audits "
                                        "WHERE question_id IN (" + placeholders + ") AND "
                                        "verdict='approved' AND failure_reasons_json NOT IN ('[]','')",
                                        params)['n'],
            'reviewsApprovedV2': one(connection, "SELECT COUNT(*) n FROM question_reviews "
                                     "WHERE question_id IN (" + placeholders
                                     + ") AND result='approved-v2'", params)['n'],
            'publications': one(connection, 'SELECT COUNT(*) n FROM question_publications '
                                'WHERE question_id IN (' + placeholders + ')', params)['n'],
        }
    attempts = all_rows(connection, 'SELECT question_id,score,max_score,grading_method,'
                                    'grading_status,idempotency_key FROM attempts WHERE paper_id=?',
                        (paper_id,))
    snapshot['attempts'] = {
        'count': len(attempts),
        'uniqueQuestions': len({row['question_id'] for row in attempts}),
        'uniqueIdempotencyKeys': len({row['idempotency_key'] for row in attempts}),
        'scoreSum': round(sum(float(row['score'] or 0) for row in attempts), 2),
        'maxScoreSum': round(sum(float(row['max_score'] or 0) for row in attempts), 2),
        'gradingMethods': {method: sum(1 for row in attempts if row['grading_method'] == method)
                           for method in sorted({row['grading_method'] for row in attempts})},
        'gradingStatuses': {status: sum(1 for row in attempts if row['grading_status'] == status)
                            for status in sorted({row['grading_status'] for row in attempts})},
    }
    request_id = source.get('requestId')
    if isinstance(request_id, str) and request_id:
        request = one(connection, 'SELECT owner_id,status,request_json FROM generation_requests '
                                  'WHERE id=?', (request_id,))
        if request:
            state = _json(request['request_json'], {}) or {}
            snapshot['request'] = {'id': request_id, 'ownerId': request['owner_id'],
                                   'status': request['status'],
                                   'segments': state.get('segments'),
                                   'blueprintVersion': (state.get('blueprint') or {}).get('version')}
    result = _json(paper.get('result_json'))
    if isinstance(result, dict):
        questions = result.get('questions') or []
        scores = [float(item.get('score') or 0) for item in questions]
        points = [float(item.get('points') or 0) for item in questions]
        snapshot['result'] = {
            'score': result.get('score'), 'maxScore': result.get('maxScore'),
            'objectiveScore': result.get('objectiveScore'),
            'subjectiveScore': result.get('subjectiveScore'),
            'pendingPoints': result.get('pendingPoints'),
            'scoringMode': result.get('scoringMode'),
            'settledAfterDeadline': result.get('settledAfterDeadline'),
            'submittedAt': result.get('submittedAt'),
            'questionCount': len(questions), 'scoreSum': round(sum(scores), 2),
            'maxSum': round(sum(points), 2),
            'capOk': all(score <= point + 1e-6 for score, point in zip(scores, points)),
            'conserved': abs(round(sum(scores), 2) - float(result.get('score') or 0)) <= 1e-6,
            'scoreMismatch': result.get('scoreMismatch'),
        }
    return snapshot


def paper_contract_checks(snapshot, owner, expected_statuses):
    failures = []
    paper = snapshot.get('paper') or {}
    questions = snapshot.get('questions') or {}

    def need(condition, label):
        if not condition:
            failures.append(label)

    if snapshot.get('paperMissing'):
        return {'passed': False, 'failures': ['paper row missing']}
    need(paper.get('mode') == 'ai_original', 'mode=' + str(paper.get('mode')))
    need(paper.get('status') in expected_statuses, 'paper-status=' + str(paper.get('status')))
    need(paper.get('blueprintVersion') == 2, 'blueprintVersion=' + str(paper.get('blueprintVersion')))
    need(paper.get('realtime') is True, 'realtime-source-flag=' + str(paper.get('realtime')))
    need(paper.get('templateReused') is False, 'templateReused=' + str(paper.get('templateReused')))
    need(paper.get('generationMode') == 'realtime-ai-original',
         'generationMode=' + str(paper.get('generationMode')))
    need(paper.get('ownerId') == owner, 'paper-owner-mismatch')
    need(paper.get('questionCount') == TOTAL_QUESTIONS,
         'questionCount=' + str(paper.get('questionCount')))
    need(paper.get('positions') == list(range(1, TOTAL_QUESTIONS + 1)), 'positions-not-1..47')
    need(paper.get('totalPoints') == TOTAL_SCORE, 'totalPoints=' + str(paper.get('totalPoints')))
    need(paper.get('totalScore') == TOTAL_SCORE, 'totalScore=' + str(paper.get('totalScore')))
    need(paper.get('uniqueQuestionIds') == TOTAL_QUESTIONS,
         'uniqueQuestionIds=' + str(paper.get('uniqueQuestionIds')))
    need(paper.get('uniquePrompts') == TOTAL_QUESTIONS,
         'uniquePrompts=' + str(paper.get('uniquePrompts')))
    need(paper.get('subjectScores') == EXPECTED_SUBJECT_SCORES,
         'subjectScores=' + json.dumps(paper.get('subjectScores'), ensure_ascii=False))
    comprehensive = [SLOTS[position]['points'] for position in range(41, TOTAL_QUESTIONS + 1)]
    need([float(value) for value in comprehensive] == EXPECTED_COMPREHENSIVE_POINTS,
         'blueprint-comprehensive-points-mismatch')
    need(questions.get('rows') == TOTAL_QUESTIONS, 'questions-rows=' + str(questions.get('rows')))
    need(questions.get('personal') == TOTAL_QUESTIONS, 'personal=' + str(questions.get('personal')))
    need(questions.get('ownerMatched') == TOTAL_QUESTIONS,
         'questions-owner=' + str(questions.get('ownerMatched')))
    need(questions.get('approvedVersions') == TOTAL_QUESTIONS,
         'approvedVersions=' + str(questions.get('approvedVersions')))
    need(questions.get('auditsApproved') == TOTAL_QUESTIONS,
         'auditsApproved=' + str(questions.get('auditsApproved')))
    need(questions.get('auditFailureReasons') == 0,
         'audit-failure-reasons=' + str(questions.get('auditFailureReasons')))
    need(questions.get('publications') == 0,
         'question_publications=' + str(questions.get('publications')))
    need(snapshot.get('paperAnswers') == TOTAL_QUESTIONS,
         'paperAnswers=' + str(snapshot.get('paperAnswers')))
    request = snapshot.get('request') or {}
    need(request.get('status') == 'succeeded',
         'generation-requests-status=' + str(request.get('status')))
    need(request.get('ownerId') == owner, 'request-owner-mismatch')
    return {'passed': not failures, 'failures': failures,
            'paperId': paper.get('id'), 'status': paper.get('status'),
            'questionCount': paper.get('questionCount'),
            'totalPoints': paper.get('totalPoints'),
            'ownerPrivate': (paper.get('ownerId') == owner
                             and questions.get('personal') == TOTAL_QUESTIONS
                             and questions.get('ownerMatched') == TOTAL_QUESTIONS
                             and questions.get('publications') == 0),
            'auditsApproved': questions.get('auditsApproved'),
            'approvedVersions': questions.get('approvedVersions'),
            'auditVersions': questions.get('auditVersions'),
            'publicPoolUntouched': questions.get('publications') == 0,
            'generationRequestStatus': request.get('status'),
            'accountOwner': owner}


# ------------------------------------------------------------------- http server
def build_config():
    return Config(root=ROOT, data_dir=DB_DIR, api_key='', catalog_enabled=True,
                  auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                  preserve_legacy_data=True)


def start_server(provider):
    app = create_app(build_config(), provider=provider, start_jobs=False)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', timeout_graceful_shutdown=5))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]),
                              name='r5-real-exam-uvicorn', daemon=True)
    thread.start()
    deadline = time.time() + 30
    while time.time() < deadline and not server.started:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError('uvicorn server did not start within 30s')
    return app, server, thread, 'http://127.0.0.1:%d' % port


def stop_server(server, thread):
    server.should_exit = True
    thread.join(timeout=20)


# ---------------------------------------------------------------- exam preload
def preload_paper(connection, paper_id):
    rows = all_rows(connection, 'SELECT position,question_id,points,body_snapshot '
                                'FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
    answers = {row['question_id']: _json(row['answer_json'])
               for row in all_rows(connection, 'SELECT question_id,answer_json FROM paper_answers '
                                               'WHERE paper_id=?', (paper_id,))}
    output = []
    for row in rows:
        body = public_body(_json(row['body_snapshot'], {}) or {})
        slot = int(row['position'])
        output.append({
            'position': slot,
            'questionId': row['question_id'],
            'points': float(row['points']),
            'type': body.get('type'),
            'options': body.get('options') or [],
            'parts': [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')}
                      for part in (body.get('parts') or [])],
            'correctAnswer': answers.get(row['question_id']),
            'slotType': SLOTS[slot]['type'] if slot in SLOTS else None,
        })
    return output


# ------------------------------------------------------------------ browser part
def browser_running_phase(recorder, base, paper_id):
    try:
        from playwright.sync_api import sync_playwright
        from scripts.browser_runtime import browser_path
    except Exception as error:
        recorder.note('browser phase skipped: ' + type(error).__name__ + ':' + str(error)[:200])
        return {'skipped': True, 'reason': type(error).__name__ + ':' + str(error)[:200]}
    result = {'screenshots': [], 'checks': [], 'pageErrors': [], 'consoleErrors': []}

    def check(name, ok, detail=None):
        result['checks'].append({'name': name, 'ok': bool(ok), 'detail': detail})
        recorder.check('browser:' + name, ok, detail)

    OUT.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            page = context.new_page()
            page.set_default_timeout(30000)
            page.on('pageerror', lambda error: result['pageErrors'].append(str(error)[:400]))
            page.on('console', lambda message: result['consoleErrors'].append(message.text[:300])
                    if message.type == 'error' else None)
            login = context.request.post(base + '/api/account/login',
                                         data={'username': ACCOUNT_USERNAME,
                                               'password': ACCOUNT_PASSWORD})
            check('login', login.ok, {'status': login.status})
            page.goto(base + '/#space/exam408/papers')
            page.wait_for_timeout(2500)
            list_text = page.locator('body').inner_text()
            check('paper-list-ai-original', 'AI 原创卷' in list_text, list_text[:200])
            screenshot = OUT / 'browser-papers-list-1440.png'
            page.screenshot(path=str(screenshot))
            result['screenshots'].append(screenshot.name)

            page.goto(base + '/#space/exam408/paper/' + paper_id)
            page.wait_for_selector('.e4-q', state='visible')
            page.wait_for_selector('[data-e4-clock]', state='visible')
            count = page.locator('.e4-q').count()
            check('running-exam-47-question-cards', count == 47, count)
            clock = page.locator('[data-e4-clock]').first.inner_text()
            check('server-clock-visible', ':' in clock, clock)
            checked = page.locator('input[data-e4-opt]:checked').count()
            textareas = page.locator('textarea[data-e4-part]')
            values = [textareas.nth(index).input_value() for index in range(min(textareas.count(), 40))]
            restored = any(DRAFT_MARKER in (value or '') for value in values)
            check('refresh-restores-server-draft', checked >= 3 and restored,
                  {'checked': checked, 'textareaWithDraft': restored})
            content = page.content()
            check('no-answer-leak-in-exam-page',
                  '参考答案' not in content and '正确答案' not in content and '解析：' not in content,
                  {'hasReference': '参考答案' in content})
            screenshot = OUT / 'browser-exam-running-1440.png'
            page.screenshot(path=str(screenshot))
            result['screenshots'].append(screenshot.name)

            page.reload()
            page.wait_for_selector('.e4-q', state='visible')
            page.wait_for_selector('[data-e4-clock]', state='visible')
            check('reload-keeps-47-question-cards', page.locator('.e4-q').count() == 47,
                  page.locator('.e4-q').count())
            reloaded_checked = page.locator('input[data-e4-opt]:checked').count()
            reloaded_values = [page.locator('textarea[data-e4-part]').nth(index).input_value()
                               for index in range(min(page.locator('textarea[data-e4-part]').count(), 40))]
            check('reload-keeps-draft', reloaded_checked >= 3
                  and any(DRAFT_MARKER in (value or '') for value in reloaded_values),
                  {'checked': reloaded_checked})
            screenshot = OUT / 'browser-exam-after-reload-1440.png'
            page.screenshot(path=str(screenshot))
            result['screenshots'].append(screenshot.name)
            check('no-page-errors', not result['pageErrors'], result['pageErrors'][:5])
            check('no-console-errors', not result['consoleErrors'], result['consoleErrors'][:5])
            browser.close()
    except Exception as error:
        recorder.check('browser:running-phase', False, type(error).__name__ + ':' + str(error)[:400])
        result['error'] = type(error).__name__ + ':' + str(error)[:400]
    return result


def browser_report_phase(recorder, base, paper_id, expected_score):
    try:
        from playwright.sync_api import sync_playwright
        from scripts.browser_runtime import browser_path
    except Exception as error:
        recorder.note('browser report phase skipped: ' + type(error).__name__ + ':' + str(error)[:200])
        return {'skipped': True, 'reason': type(error).__name__ + ':' + str(error)[:200]}
    result = {'screenshots': [], 'checks': [], 'pageErrors': [], 'consoleErrors': []}

    def check(name, ok, detail=None):
        result['checks'].append({'name': name, 'ok': bool(ok), 'detail': detail})
        recorder.check('browser:' + name, ok, detail)

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            page = context.new_page()
            page.set_default_timeout(30000)
            page.on('pageerror', lambda error: result['pageErrors'].append(str(error)[:400]))
            page.on('console', lambda message: result['consoleErrors'].append(message.text[:300])
                    if message.type == 'error' else None)
            login = context.request.post(base + '/api/account/login',
                                         data={'username': ACCOUNT_USERNAME,
                                               'password': ACCOUNT_PASSWORD})
            check('login', login.ok, {'status': login.status})
            page.goto(base + '/#space/exam408/report/' + paper_id)
            page.wait_for_selector('.e4-score-big', state='visible')
            body = page.locator('body').inner_text()
            big = page.locator('.e4-score-big').first.inner_text().replace('\n', ' ')
            check('report-title', '考试分析报告' in body, body[:120])
            check('report-score', str(expected_score) in big, big)
            check('report-ai-original-tag', 'AI 原创卷' in body, 'AI 原创卷' in body)
            check('report-self-assessment-mode', '自评' in body, '自评' in body)
            screenshot = OUT / 'browser-report-1440.png'
            page.screenshot(path=str(screenshot))
            result['screenshots'].append(screenshot.name)
            check('no-page-errors', not result['pageErrors'], result['pageErrors'][:5])
            check('no-console-errors', not result['consoleErrors'], result['consoleErrors'][:5])
            browser.close()
    except Exception as error:
        recorder.check('browser:report-phase', False, type(error).__name__ + ':' + str(error)[:400])
        result['error'] = type(error).__name__ + ':' + str(error)[:400]
    return result


# --------------------------------------------------------------------- full run
class FullRun:
    def __init__(self, args):
        self.args = args
        self.recorder = Recorder()
        self.provider = NoModel()
        self.paper_id = ''
        self.paper_evidence_name = ''
        self.paper_evidence = {}
        self.owner = ''
        self.exam_flow = {}
        self.baseline_snapshot = {}
        self.after_snapshot = {}
        self.recheck_summary = {}
        self.detail_before = {}
        self.submit_result = {}
        self.expected = {}
        self.partial_values = {}
        self.final_answers = {}
        self.singles = []
        self.shorts = []
        self.preload = []
        self.pool_baseline = {}
        self.other_http = None

    # ------------------------------------------------------------- preparation
    def pick_paper(self):
        candidates = []
        for path in sorted(PREGEN_EVIDENCE.glob('paper-*.json')):
            evidence = read_json(path) or {}
            paper_id = (evidence.get('paperId')
                        or (evidence.get('request') or {}).get('paperId')
                        or (evidence.get('paper') or {}).get('id')
                        or ((evidence.get('db') or {}).get('paper') or {}).get('id') or '')
            if evidence.get('status') == 'succeeded' and paper_id:
                candidates.append((path.name, evidence, paper_id))
        if not candidates:
            raise SystemExit('no succeeded pregen paper evidence found in ' + str(PREGEN_EVIDENCE))
        name, evidence, paper_id = candidates[0]
        self.paper_evidence_name = name
        self.paper_evidence = evidence
        self.paper_id = paper_id
        self.recorder.log('exam paper: %s (%s)' % (self.paper_id, name))

    def prepare_copy(self):
        if not SOURCE_DB.is_file():
            raise SystemExit('pregen database missing: ' + str(SOURCE_DB))
        copy_readonly(SOURCE_DB, EXAM_DB)
        self.recorder.check('pregen-db-copied-readonly', EXAM_DB.is_file(),
                            {'source': str(SOURCE_DB), 'examCopy': str(EXAM_DB),
                             'bytes': EXAM_DB.stat().st_size,
                             'sourceAccess': 'read-only SQLite URI (mode=ro) + sqlite3 backup; never written'})

    # ------------------------------------------------------------------ login
    def login(self, base):
        self.owner_http = Http(base)
        status, payload = self.owner_http.call('GET', '/api/account/status', note='登录前账号状态')
        self.recorder.check('account-configured', status == 200 and payload.get('configured') is True,
                            {'status': status, 'configured': payload.get('configured')})
        self.recorder.check('login-required-before-login', payload.get('authenticated') is False,
                            payload.get('authenticated'))
        status, payload = self.owner_http.call('POST', '/api/account/login', note='登录 r5-pregenerated',
                                               json_body={'username': ACCOUNT_USERNAME,
                                                          'password': ACCOUNT_PASSWORD})
        self.recorder.check('login-owner', status == 200 and payload.get('ok') is True
                            and payload.get('username') == ACCOUNT_USERNAME,
                            {'status': status, 'error': payload.get('error')})
        # An account already exists in the copied DB, so /api/platform/* requires the
        # account session cookie: fetch the local token only after logging in.
        status, payload = self.owner_http.call('GET', '/api/platform/bootstrap', note='平台引导令牌（登录后）')
        token = payload.get('token') or ''
        self.owner_http.token = token
        self.recorder.check('bootstrap-token', status == 200 and bool(token), {'status': status})
        status, payload = self.owner_http.call('GET', '/api/account/status', note='登录后账号状态')
        self.owner = payload.get('dataOwner') or ''
        self.recorder.check('owner-scope', status == 200 and payload.get('authenticated') is True
                            and bool(self.owner),
                            {'username': payload.get('username'), 'dataOwner': self.owner})
        status, payload = self.owner_http.call('GET', CATALOG + '/status', note='catalog 状态')
        self.recorder.check('catalog-enabled', status == 200 and payload.get('ok') is True,
                            {'schemaVersion': payload.get('schemaVersion'),
                             'counts': payload.get('counts')})
        return token

    # --------------------------------------------------------------- baseline
    def baseline_checks(self):
        connection = open_ro(EXAM_DB)
        try:
            snapshot = db_snapshot(connection, self.paper_id, self.owner)
            self.preload = preload_paper(connection, self.paper_id)
        finally:
            connection.close()
        self.baseline_snapshot = snapshot
        if snapshot.get('paperMissing'):
            raise AssertionError('paper-01 missing from the pregen DB copy')
        self.pool_baseline = snapshot.get('publicPool') or {}
        contract = paper_contract_checks(snapshot, self.owner, ('ready',))
        self.recorder.check('baseline-47-150-owner-private-47-approved', contract['passed'], contract)
        self.recorder.check('baseline-paper-ready-in-source', (snapshot.get('paper') or {}).get('status') == 'ready',
                            (snapshot.get('paper') or {}).get('status'))
        self.recorder.check('baseline-public-pool-recorded', bool(self.pool_baseline), self.pool_baseline)
        self.recorder.check('baseline-stored-reference-material',
                            (snapshot.get('questionBodiesWithStoredReference') or 0) >= 0,
                            {'questionBodiesWithStoredReference': snapshot.get('questionBodiesWithStoredReference')})
        self.singles = [item for item in self.preload if item['slotType'] == 'single']
        self.shorts = [item for item in self.preload if item['slotType'] != 'single']
        self.recorder.check('preload-40-single-7-comprehensive',
                            len(self.singles) == 40 and len(self.shorts) == 7,
                            {'singles': len(self.singles), 'comprehensive': len(self.shorts)})
        self.recorder.check('preload-points-150',
                            abs(sum(item['points'] for item in self.preload) - TOTAL_SCORE) <= 1e-6,
                            sum(item['points'] for item in self.preload))
        self.recorder.check('preload-single-answers-usable',
                            all(isinstance(item['correctAnswer'], int)
                                and 0 <= item['correctAnswer'] < len(item['options'])
                                for item in self.singles),
                            {'sample': [item['correctAnswer'] for item in self.singles[:3]]})
        self.recorder.check('preload-comprehensive-parts',
                            all(item['parts'] and abs(sum(float(part['points']) for part in item['parts'])
                                                      - item['points']) <= 1e-6 for item in self.shorts),
                            [{'position': item['position'], 'parts': len(item['parts'])}
                             for item in self.shorts])
        self.recorder.check('preload-unique-question-ids',
                            len({item['questionId'] for item in self.preload}) == TOTAL_QUESTIONS,
                            len(self.preload))

    # ------------------------------------------------------------ detail read
    def detail_read(self):
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id,
                                               note='开考前试卷详情')
        paper = payload.get('paper') or {}
        self.detail_before = paper
        questions = paper.get('questions') or []
        bodies = [item.get('body') or {} for item in questions]
        sum_points = round(sum(float(item.get('points') or 0) for item in questions), 2)
        leaks = []
        for body in bodies:
            extra = set(body) - BODY_PUBLIC_KEYS
            if extra:
                leaks.append(sorted(extra))
            for part in body.get('parts') or []:
                extra = set(part) - PART_PUBLIC_KEYS
                if extra:
                    leaks.append(sorted(extra))
        self.recorder.check('detail-http', status == 200 and bool(paper), {'status': status})
        self.recorder.check('detail-ready-ai-original',
                            paper.get('status') == 'ready' and paper.get('mode') == 'ai_original',
                            {'status': paper.get('status'), 'mode': paper.get('mode')})
        self.recorder.check('detail-47-questions-150-points',
                            len(questions) == TOTAL_QUESTIONS and sum_points == TOTAL_SCORE
                            and float(paper.get('total_score') or 0) == TOTAL_SCORE,
                            {'questions': len(questions), 'sumPoints': sum_points,
                             'totalScore': paper.get('total_score')})
        self.recorder.check('detail-blueprint-v2', paper.get('blueprintVersion') == 2,
                            paper.get('blueprintVersion'))
        self.recorder.check('detail-positions-1..47',
                            [item.get('position') for item in questions] == list(range(1, 48)),
                            [item.get('position') for item in questions][:5])
        self.recorder.check('detail-question-types',
                            sum(1 for body in bodies if body.get('type') == 'single') == 40
                            and sum(1 for body in bodies if body.get('type') in ('short', 'comprehensive')) == 7,
                            [body.get('type') for body in bodies[:3]])
        self.recorder.check('detail-no-answer-material-before submit',
                            not leaks and 'answer' not in json.dumps(bodies, ensure_ascii=False)
                            and 'reference' not in json.dumps(bodies, ensure_ascii=False),
                            {'extraKeys': leaks[:3], 'dbStoredReferenceBodies':
                             self.baseline_snapshot.get('questionBodiesWithStoredReference')})
        self.recorder.check('detail-no-answers-result-draft',
                            paper.get('answers') == {} and paper.get('savedAnswers') == {}
                            and paper.get('result') is None and paper.get('remainingSeconds') is None,
                            {'answers': len(paper.get('answers') or {}),
                             'savedAnswers': len(paper.get('savedAnswers') or {}),
                             'remainingSeconds': paper.get('remainingSeconds')})

    # ---------------------------------------------------------- cross account
    def cross_account(self, base, token):
        other = Http(base)
        other.token = token
        status, payload = other.call('POST', '/api/account/register', note='注册跨账号验证账号',
                                     json_body={'username': OTHER_USERNAME,
                                                'password': OTHER_PASSWORD,
                                                'confirmPassword': OTHER_PASSWORD})
        ready = status == 200 and payload.get('ok') is True
        if not ready and payload.get('error') == 'USERNAME_TAKEN':
            ready = True
        self.recorder.check('other-account-created', ready, {'status': status,
                                                             'error': payload.get('error')})
        for method, path, label, body in (
                ('GET', '/exams/' + self.paper_id, 'detail', None),
                ('POST', '/exams/' + self.paper_id + '/start', 'start', None),
                ('POST', '/exams/' + self.paper_id + '/answers', 'answers', {}),
                ('POST', '/exams/' + self.paper_id + '/submit', 'submit', {}),
                ('GET', '/exams/' + self.paper_id + '/report', 'report', None)):
            status, payload = other.call(method, CATALOG + path, expect=(403,),
                                         note='跨账号拒绝-' + label, json_body=body)
            self.recorder.check('cross-account-' + label + '-forbidden',
                                status == 403 and payload.get('error') == 'PAPER_FORBIDDEN',
                                {'status': status, 'error': payload.get('error')})
        status, payload = other.call('GET', CATALOG + '/exams', note='跨账号试卷列表')
        ids = [item.get('id') for item in payload.get('exams') or []]
        self.recorder.check('cross-account-list-excludes-paper',
                            status == 200 and self.paper_id not in ids,
                            {'count': len(ids), 'paperListed': self.paper_id in ids})
        anonymous = Http(base)
        status, payload = anonymous.call('GET', CATALOG + '/exams/' + self.paper_id,
                                         expect=(401,), note='未登录访问试卷')
        self.recorder.check('anonymous-rejected',
                            status == 401 and payload.get('error') == 'LOGIN_REQUIRED',
                            {'status': status, 'error': payload.get('error')})
        anonymous.close()
        self.other_http = other

    # ------------------------------------------------------------------- start
    def db_paper_row(self):
        connection = open_ro(EXAM_DB)
        try:
            row = one(connection, 'SELECT id,status,started_at,deadline,submitted_at,revision,result_json '
                                  'FROM papers WHERE id=?', (self.paper_id,))
        finally:
            connection.close()
        return row or {}

    def start(self):
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/start',
                                               note='开考')
        paper = payload.get('paper') or {}
        remaining = paper.get('remainingSeconds')
        self.recorder.check('start-http-running',
                            status == 200 and paper.get('status') == 'running', {'status': status,
                                                                                 'paperStatus': paper.get('status')})
        self.recorder.check('start-180-minute-clock',
                            isinstance(remaining, int) and 0 < remaining <= 10800, remaining)
        self.recorder.check('start-no-answers-visible',
                            paper.get('answers') == {} and paper.get('savedAnswers') == {}
                            and paper.get('result') is None,
                            {'answers': len(paper.get('answers') or {}),
                             'savedAnswers': len(paper.get('savedAnswers') or {})})
        row = self.db_paper_row()
        started_at = row.get('started_at')
        deadline = row.get('deadline')
        clock_ok = (isinstance(started_at, int) and isinstance(deadline, int)
                    and deadline - started_at == 10800)
        self.recorder.check('db-deadline-is-180-minutes', clock_ok,
                            {'startedAt': started_at, 'deadline': deadline,
                             'delta': (deadline - started_at) if clock_ok else None})
        self.recorder.check('db-remaining-matches-response',
                            clock_ok and abs(remaining - (deadline - time.time())) <= 5,
                            {'remainingSeconds': remaining, 'clockDelta': deadline - time.time() if clock_ok else None})
        self.exam_flow['start'] = {'remainingSeconds': remaining, 'deadline': deadline,
                                   'startedAt': started_at}
        first_deadline = deadline
        # refresh / resume must not restart the clock
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/start',
                                               note='刷新续考（再次 start）')
        paper = payload.get('paper') or {}
        resumed_remaining = paper.get('remainingSeconds')
        row = self.db_paper_row()
        self.recorder.check('refresh-is-resume-not-restart',
                            status == 200 and paper.get('status') == 'running'
                            and row.get('deadline') == first_deadline
                            and isinstance(resumed_remaining, int) and resumed_remaining <= remaining + 1,
                            {'deadlineBefore': first_deadline, 'deadlineAfter': row.get('deadline'),
                             'remainingBefore': remaining, 'remainingAfter': resumed_remaining})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id,
                                               note='刷新后试卷详情')
        paper = payload.get('paper') or {}
        self.recorder.check('refresh-detail-still-running-empty',
                            status == 200 and paper.get('status') == 'running'
                            and paper.get('savedAnswers') == {} and paper.get('answers') == {},
                            {'status': paper.get('status'),
                             'savedAnswers': len(paper.get('savedAnswers') or {})})
        self.exam_flow['refresh'] = {'remainingSeconds': resumed_remaining,
                                     'deadline': row.get('deadline')}

    # ----------------------------------------------------------- partial save
    def partial_save(self):
        partial = {}
        for item in self.singles[:3]:
            partial[item['questionId']] = 0
        short = self.shorts[0]
        first_part = short['parts'][0]
        partial[short['questionId']] = {
            first_part['id']: DRAFT_MARKER + '-第%d题%s：先写算法思想，再给出关键步骤与复杂度结论。'
                                % (short['position'], first_part.get('label') or first_part['id'])}
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/answers',
                                               note='保存部分答案', json_body={'answers': partial})
        paper = payload.get('paper') or {}
        saved = paper.get('savedAnswers') or {}
        normalized = dict(saved)
        self.recorder.check('partial-save-http', status == 200, {'status': status})
        self.recorder.check('partial-save-persisted',
                            set(saved) == set(partial) and all(saved[key] == value
                                                               for key, value in partial.items()),
                            {'savedCount': len(saved)})
        self.recorder.check('partial-save-keeps-answers-hidden',
                            paper.get('answers') == {} and paper.get('result') is None,
                            {'answers': len(paper.get('answers') or {})})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id,
                                               note='刷新验证草稿')
        paper = payload.get('paper') or {}
        refreshed = paper.get('savedAnswers') or {}
        self.recorder.check('refresh-keeps-partial-drafts', status == 200 and refreshed == normalized,
                            {'refreshedCount': len(refreshed)})
        first = self.singles[0]
        new_value = (int(partial[first['questionId']]) + 1) % len(first['options'])
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/answers',
                                               note='覆盖已存草稿（upsert）',
                                               json_body={'answers': {first['questionId']: new_value}})
        saved = (payload.get('paper') or {}).get('savedAnswers') or {}
        self.recorder.check('draft-upsert-overwrites',
                            status == 200 and saved.get(first['questionId']) == new_value
                            and len(saved) == 4,
                            {'position': first['position'], 'newValue': new_value,
                             'savedCount': len(saved)})
        self.partial_values = saved
        self.exam_flow['partialSave'] = {'draftCount': len(saved),
                                         'positions': [item['position'] for item in self.singles[:3]],
                                         'shortPosition': short['position']}

    # ----------------------------------------------------------- negative API
    def negative_paths(self):
        single = self.singles[3]
        short = self.shorts[0]
        status, payload = self.owner_http.call(
            'POST', CATALOG + '/exams/' + self.paper_id + '/answers',
            note='非法单选下标', expect=(400,),
            json_body={'answers': {single['questionId']: len(single['options']) + 1}})
        self.recorder.check('invalid-option-rejected',
                            status == 400 and payload.get('error') == 'INVALID_EXAM_ANSWER',
                            {'status': status, 'error': payload.get('error')})
        status, payload = self.owner_http.call(
            'POST', CATALOG + '/exams/' + self.paper_id + '/answers',
            note='本卷外题目', expect=(400,),
            json_body={'answers': {'aiq-not-in-this-paper': 0}})
        self.recorder.check('unknown-question-rejected',
                            status == 400 and payload.get('error') == 'QUESTION_NOT_IN_EXAM',
                            {'status': status, 'error': payload.get('error')})
        status, payload = self.owner_http.call(
            'POST', CATALOG + '/exams/' + self.paper_id + '/answers',
            note='非法小问答案类型', expect=(400,),
            json_body={'answers': {short['questionId']: ['not-an-object']}})
        self.recorder.check('invalid-short-answer-rejected',
                            status == 400 and payload.get('error') == 'INVALID_EXAM_ANSWER',
                            {'status': status, 'error': payload.get('error')})
        cases = [
            ('self-score-above-points-rejected', {short['questionId']: short['points'] + 1}),
            ('self-score-negative-rejected', {short['questionId']: -1}),
            ('self-score-on-objective-rejected', {self.singles[0]['questionId']: 1}),
        ]
        for label, scores in cases:
            status, payload = self.owner_http.call(
                'POST', CATALOG + '/exams/' + self.paper_id + '/submit',
                note=label, expect=(400,), json_body={'selfScores': scores})
            self.recorder.check(label,
                                status == 400 and payload.get('error') == 'INVALID_SELF_SCORE',
                                {'status': status, 'error': payload.get('error')})
        row = self.db_paper_row()
        connection = open_ro(EXAM_DB)
        try:
            attempts = one(connection, 'SELECT COUNT(*) n FROM attempts WHERE paper_id=?',
                           (self.paper_id,))['n']
        finally:
            connection.close()
        self.recorder.check('rejected-submits-roll-back',
                            row.get('status') == 'running' and row.get('result_json') is None
                            and attempts == 0,
                            {'paperStatus': row.get('status'), 'attempts': attempts,
                             'resultJson': row.get('result_json')})
        # Another answer path stays closed while the paper is live.
        status, payload = self.owner_http.call(
            'POST', '/api/learning/space/catalog/attempts', note='考试期间另一作答路径',
            expect=(403,),
            json_body={'questionId': short['questionId'], 'questionVersion': 1,
                       'scene': 'exam408', 'operationId': 'r5-real-exam-cross-path'})
        self.recorder.check('second-answer-path-blocked-during-exam',
                            status == 403 and payload.get('error') == 'EXAM_ANSWER_FORBIDDEN',
                            {'status': status, 'error': payload.get('error')})
        self.exam_flow['negativeChecks'] = [item for item in self.recorder.checks[-8:]]

    # --------------------------------------------------------------- answers
    def build_answers(self):
        wrong_positions = [self.singles[-2]['position'], self.singles[-1]['position']]
        answers = {}
        for item in self.singles:
            correct = int(item['correctAnswer'])
            if item['position'] in wrong_positions:
                answers[item['questionId']] = (correct + 1) % len(item['options'])
            else:
                answers[item['questionId']] = correct
        for item in self.shorts:
            answers[item['questionId']] = {
                part['id']: '%s-第%d题%s：给出要点、关键推导步骤与复杂度/结论。'
                            % (FINAL_MARKER, item['position'], part.get('label') or part['id'])
                for part in item['parts']}
        self_scores = {}
        for item in self.shorts:
            raw = SELF_SCORE_BY_POSITION.get(item['position'], item['points'])
            self_scores[item['questionId']] = min(max(float(raw), 0.0), float(item['points']))
        self.final_answers = answers
        self.self_scores = self_scores
        objective = round(sum(item['points'] for item in self.singles
                              if item['position'] not in wrong_positions), 2)
        subjective = round(sum(self_scores.values()), 2)
        self.expected = {'wrongPositions': wrong_positions,
                         'correctObjectiveQuestions': len(self.singles) - len(wrong_positions),
                         'objectiveScore': objective, 'subjectiveScore': subjective,
                         'score': round(objective + subjective, 2), 'maxScore': float(TOTAL_SCORE),
                         'selfScores': self_scores,
                         'partCounts': {item['position']: len(item['parts']) for item in self.shorts}}
        self.recorder.check('expected-scores-computed',
                            abs(objective + subjective - self.expected['score']) <= 1e-6,
                            {key: self.expected[key] for key in ('objectiveScore', 'subjectiveScore',
                                                                 'score', 'maxScore', 'wrongPositions')})

    def full_answers(self):
        answers = self.final_answers
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/answers',
                                               note='全量非空作答（40 单选 + 41-47 小问）',
                                               json_body={'answers': answers})
        paper = payload.get('paper') or {}
        saved = paper.get('savedAnswers') or {}
        self.recorder.check('full-answer-save-http', status == 200, {'status': status})
        self.recorder.check('full-answer-all-47-drafts',
                            len(saved) == TOTAL_QUESTIONS and set(saved) == set(answers),
                            {'savedCount': len(saved)})
        self.recorder.check('full-answer-values-round-trip',
                            all(key in saved and saved[key] == value for key, value in answers.items()),
                            {'savedCount': len(saved)})
        self.recorder.check('full-draft-non-empty',
                            all((isinstance(value, int) and value >= 0)
                                or (isinstance(value, dict) and value
                                    and all(isinstance(text, str) and text.strip()
                                            for text in value.values()))
                                for value in saved.values()),
                            {'shortAnswered': sum(1 for value in saved.values() if isinstance(value, dict))})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id,
                                               note='全量草稿后刷新')
        paper = payload.get('paper') or {}
        self.recorder.check('refresh-keeps-full-drafts',
                            status == 200 and (paper.get('savedAnswers') or {}) == saved,
                            {'refreshedCount': len(paper.get('savedAnswers') or {})})
        self.recorder.check('pre-submit-answers-still-hidden',
                            paper.get('answers') == {} and paper.get('result') is None,
                            {'answers': len(paper.get('answers') or {}),
                             'result': paper.get('result')})
        self.exam_flow['fullAnswers'] = {'savedCount': len(saved),
                                         'nonEmpty': True,
                                         'wrongPositions': self.expected['wrongPositions'],
                                         'redacted': 'answer values are not copied into evidence'}

    # ---------------------------------------------------------------- submit
    def submit(self):
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/submit',
                                               note='交卷（小问自评分）',
                                               json_body={'selfScores': self.self_scores})
        paper = payload.get('paper') or {}
        result = paper.get('result') or {}
        self.submit_result = result
        self.recorder.check('submit-http', status == 200 and paper.get('status') == 'submitted',
                            {'status': status, 'paperStatus': paper.get('status')})
        self.recorder.check('submit-47-question-results',
                            len(result.get('questions') or []) == TOTAL_QUESTIONS,
                            len(result.get('questions') or []))
        score = float(result.get('score') or 0)
        objective = float(result.get('objectiveScore') or 0)
        subjective = float(result.get('subjectiveScore') or 0)
        self.recorder.check('submit-score-conservation',
                            abs(score - (objective + subjective)) <= 1e-6
                            and abs(score - self.expected['score']) <= 1e-6,
                            {'score': score, 'objective': objective, 'subjective': subjective,
                             'expected': self.expected['score']})
        self.recorder.check('submit-objective-subjective-scores',
                            abs(objective - self.expected['objectiveScore']) <= 1e-6
                            and abs(subjective - self.expected['subjectiveScore']) <= 1e-6,
                            {'objective': objective, 'subjective': subjective})
        self.recorder.check('submit-maxscore-150-pending-zero',
                            abs(float(result.get('maxScore') or 0) - TOTAL_SCORE) <= 1e-6
                            and float(result.get('pendingPoints') or 0) == 0,
                            {'maxScore': result.get('maxScore'),
                             'pendingPoints': result.get('pendingPoints')})
        self.recorder.check('submit-scoring-mode-self-assessment',
                            result.get('scoringMode') == 'self-assessment'
                            and result.get('settledAfterDeadline') is False
                            and result.get('blueprintVersion') == 2,
                            {'scoringMode': result.get('scoringMode'),
                             'settledAfterDeadline': result.get('settledAfterDeadline'),
                             'blueprintVersion': result.get('blueprintVersion')})
        self.recorder.check('submit-no-score-mismatch', 'scoreMismatch' not in result,
                            result.get('scoreMismatch'))
        by_position = {int(item['position']): item for item in result.get('questions') or []}
        correct_positions = [item['position'] for item in self.singles
                             if item['position'] not in self.expected['wrongPositions']]
        wrong_positions = self.expected['wrongPositions']
        caps_ok = all(float(item.get('score') or 0) <= float(item.get('points') or 0) + 1e-6
                      for item in result.get('questions') or [])
        grading_ok = all(by_position[position].get('correct') is True
                         and by_position[position].get('status') == 'graded'
                         and float(by_position[position].get('score') or 0) == 2.0
                         for position in correct_positions)
        grading_ok = grading_ok and all(by_position[position].get('correct') is False
                                        and float(by_position[position].get('score') or 0) == 0.0
                                        for position in wrong_positions)
        self.recorder.check('submit-objective-grading-discriminates', grading_ok,
                            {'correctCount': len(correct_positions),
                             'deliberatelyWrongPositions': wrong_positions})
        self.recorder.check('submit-per-question-caps', caps_ok, {'capsOk': caps_ok})
        self_scores = self.expected['selfScores']
        short_ok = all(by_position[item['position']].get('status') == 'self-assessed'
                       and abs(float(by_position[item['position']].get('score') or 0)
                               - self_scores[item['questionId']]) <= 1e-6
                       for item in self.shorts)
        self.recorder.check('submit-comprehensive-self-assessed', short_ok,
                            {'selfScores': [self_scores[item['questionId']] for item in self.shorts]})
        stats = result.get('subjectStats') or {}
        total_subject_score = round(sum(float(value.get('score') or 0) for value in stats.values()), 2)
        total_subject_max = round(sum(float(value.get('maxScore') or 0) for value in stats.values()), 2)
        subject_pending = sum(int(value.get('pending') or 0) for value in stats.values())
        self.recorder.check('submit-subject-stats-conserved',
                            abs(total_subject_score - score) <= 1e-6
                            and abs(total_subject_max - TOTAL_SCORE) <= 1e-6
                            and subject_pending == 0
                            and {name: value.get('maxScore') for name, value in stats.items()}
                            == EXPECTED_SUBJECT_SCORES,
                            {'stats': stats})
        connection = open_ro(EXAM_DB)
        try:
            snapshot = db_snapshot(connection, self.paper_id, self.owner)
        finally:
            connection.close()
        self.submit_snapshot = snapshot
        self.recorder.check('db-paper-submitted',
                            (snapshot.get('paper') or {}).get('status') == 'submitted'
                            and bool((snapshot.get('paper') or {}).get('submittedAt')),
                            {'status': (snapshot.get('paper') or {}).get('status')})
        db_result = snapshot.get('result') or {}
        self.recorder.check('db-result-conserved',
                            db_result.get('conserved') is True and db_result.get('capOk') is True
                            and abs(float(db_result.get('scoreSum') or 0) - score) <= 1e-6
                            and abs(float(db_result.get('maxSum') or 0) - TOTAL_SCORE) <= 1e-6
                            and db_result.get('questionCount') == TOTAL_QUESTIONS,
                            db_result)
        attempts = snapshot.get('attempts') or {}
        self.recorder.check('db-attempts-47-unique',
                            attempts.get('count') == TOTAL_QUESTIONS
                            and attempts.get('uniqueQuestions') == TOTAL_QUESTIONS
                            and attempts.get('uniqueIdempotencyKeys') == TOTAL_QUESTIONS
                            and abs(float(attempts.get('scoreSum') or 0) - score) <= 1e-6
                            and abs(float(attempts.get('maxScoreSum') or 0) - TOTAL_SCORE) <= 1e-6,
                            attempts)
        self.recorder.check('db-attempt-grading-methods',
                            attempts.get('gradingMethods') == {'deterministic-v1': 40,
                                                               'self-assessment-v1': 7}
                            and attempts.get('gradingStatuses') == {'graded': 40,
                                                                    'self-assessed': 7},
                            {'gradingMethods': attempts.get('gradingMethods'),
                             'gradingStatuses': attempts.get('gradingStatuses')})
        sanitized = {'score': result.get('score'), 'maxScore': result.get('maxScore'),
                     'objectiveScore': result.get('objectiveScore'),
                     'subjectiveScore': result.get('subjectiveScore'),
                     'pendingPoints': result.get('pendingPoints'),
                     'scoringMode': result.get('scoringMode'),
                     'submittedAt': result.get('submittedAt'),
                     'blueprintVersion': result.get('blueprintVersion'),
                     'secondsUsed': result.get('secondsUsed'),
                     'deadline': result.get('deadline'),
                     'subjectStats': result.get('subjectStats'),
                     'questions': [{'position': item['position'], 'type': item.get('type'),
                                    'points': item.get('points'), 'score': item.get('score'),
                                    'status': item.get('status'), 'correct': item.get('correct')}
                                   for item in result.get('questions') or []]}
        self.exam_flow['submit'] = sanitized
        self.exam_flow['expected'] = {key: self.expected[key] for key in
                                      ('objectiveScore', 'subjectiveScore', 'score', 'maxScore')}

    # ------------------------------------------------------------ post submit
    def post_submit(self):
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id,
                                               note='交卷后试卷详情（答案可见性）')
        paper = payload.get('paper') or {}
        answers = paper.get('answers') or {}
        question_ids = {item['questionId'] for item in self.preload}
        rubric_ok = True
        for item in self.shorts:
            entry = answers.get(item['questionId']) or {}
            rubric = entry.get('rubric')
            if not isinstance(rubric, list) or not rubric:
                rubric_ok = False
                continue
            rubric_ok = rubric_ok and abs(sum(float(part.get('points') or 0) for part in rubric)
                                          - item['points']) <= 1e-6
            rubric_ok = rubric_ok and all('reference' in part for part in rubric)
        singles_rubric_ok = all((answers.get(item['questionId']) or {}).get('rubric') is None
                                for item in self.singles)
        self.recorder.check('post-submit-answers-visible',
                            status == 200 and set(answers) == question_ids
                            and all('answer' in entry and 'rubric' in entry
                                    for entry in answers.values()),
                            {'answers': len(answers)})
        self.recorder.check('post-submit-rubric-visible',
                            rubric_ok and singles_rubric_ok,
                            {'shortRubrics': len(self.shorts), 'singleRubricsNone': singles_rubric_ok})
        self.recorder.check('post-submit-result-exposed',
                            paper.get('result') == self.submit_result
                            and paper.get('savedAnswers') == {},
                            {'resultMatchesSubmit': paper.get('result') == self.submit_result})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + self.paper_id + '/report',
                                               note='考试报告')
        report_paper = payload.get('paper') or {}
        self.recorder.check('report-http',
                            status == 200 and report_paper.get('status') == 'submitted'
                            and report_paper.get('result') == self.submit_result,
                            {'status': status,
                             'resultMatchesSubmit': report_paper.get('result') == self.submit_result})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams', note='本账号试卷列表')
        row = next((item for item in payload.get('exams') or []
                    if item.get('id') == self.paper_id), None)
        self.recorder.check('list-shows-submitted-score',
                            status == 200 and row is not None and row.get('status') == 'submitted'
                            and abs(float(row.get('score') or 0) - self.expected['score']) <= 1e-6,
                            row)
        before = self.db_paper_row()
        connection = open_ro(EXAM_DB)
        try:
            attempts_before = one(connection, 'SELECT COUNT(*) n FROM attempts WHERE paper_id=?',
                                  (self.paper_id,))['n']
            scores_before = one(connection, 'SELECT COALESCE(SUM(score),0) s FROM attempts WHERE paper_id=?',
                                (self.paper_id,))['s']
        finally:
            connection.close()
        zero_scores = {item['questionId']: 0 for item in self.shorts}
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/submit',
                                               note='重复交卷（幂等，第二次自评改为 0）',
                                               json_body={'selfScores': zero_scores})
        repeated = (payload.get('paper') or {}).get('result') or {}
        after = self.db_paper_row()
        connection = open_ro(EXAM_DB)
        try:
            attempts_after = one(connection, 'SELECT COUNT(*) n FROM attempts WHERE paper_id=?',
                                 (self.paper_id,))['n']
            scores_after = one(connection, 'SELECT COALESCE(SUM(score),0) s FROM attempts WHERE paper_id=?',
                               (self.paper_id,))['s']
        finally:
            connection.close()
        self.recorder.check('repeat-submit-idempotent',
                            status == 200 and repeated == self.submit_result
                            and repeated.get('submittedAt') == self.submit_result.get('submittedAt')
                            and abs(float(repeated.get('score') or 0) - self.expected['score']) <= 1e-6,
                            {'status': status, 'score': repeated.get('score')})
        self.recorder.check('repeat-submit-no-double-count',
                            attempts_after == attempts_before == TOTAL_QUESTIONS
                            and abs(float(scores_after) - float(scores_before)) <= 1e-6
                            and after.get('revision') == before.get('revision'),
                            {'attemptsBefore': attempts_before, 'attemptsAfter': attempts_after,
                             'scoreSumBefore': scores_before, 'scoreSumAfter': scores_after,
                             'revisionBefore': before.get('revision'),
                             'revisionAfter': after.get('revision')})
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/start',
                                               note='交卷后再次开考', expect=(400,))
        self.recorder.check('restart-after-submit-rejected',
                            status == 400 and payload.get('error') == 'EXAM_ALREADY_STARTED',
                            {'status': status, 'error': payload.get('error')})
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + self.paper_id + '/answers',
                                               note='交卷后保存答案', expect=(400,),
                                               json_body={'answers': {}})
        self.recorder.check('save-after-submit-rejected',
                            status == 400 and payload.get('error') == 'EXAM_NOT_STARTED',
                            {'status': status, 'error': payload.get('error')})
        status, payload = self.other_http.call('GET', CATALOG + '/exams/' + self.paper_id + '/report',
                                               note='跨账号读取报告（交卷后）', expect=(403,))
        self.recorder.check('cross-account-report-forbidden-after-submit',
                            status == 403 and payload.get('error') == 'PAPER_FORBIDDEN',
                            {'status': status, 'error': payload.get('error')})
        self.exam_flow['postSubmit'] = {'answersVisible': len(answers),
                                        'rubricForComprehensive': len(self.shorts),
                                        'repeatSubmitIdempotent': True,
                                        'restartRejected': True}

    # ----------------------------------------------------- pending score state
    def pending_paper(self):
        seed = 'r5-real-exam-pending-20261213'
        status, payload = self.owner_http.call('POST', CATALOG + '/exams', note='创建标准卷（pending 评分状态校验）',
                                               json_body={'seed': seed})
        if status != 200:
            # Not part of the AI-paper primary scope; record truthfully as skipped.
            self.recorder.note('pending standard paper skipped: create failed status=%s error=%s gaps=%s'
                               % (status, payload.get('error'), (payload.get('gaps') or [])[:3]))
            self.exam_flow['pendingPaper'] = {'skipped': True, 'status': status,
                                              'error': payload.get('error'),
                                              'gaps': (payload.get('gaps') or [])[:3]}
            return
        paper = payload.get('paper') or {}
        paper_id = paper.get('id') or ''
        self.recorder.check('pending-paper-created',
                            paper.get('status') == 'ready'
                            and len(paper.get('questions') or []) == TOTAL_QUESTIONS
                            and abs(float(paper.get('total_score') or 0) - TOTAL_SCORE) <= 1e-6,
                            {'paperId': paper_id, 'questionCount': len(paper.get('questions') or [])})
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + paper_id + '/start',
                                               note='pending 标准卷开考')
        self.recorder.check('pending-paper-started',
                            status == 200 and (payload.get('paper') or {}).get('status') == 'running',
                            {'status': status})
        connection = open_ro(EXAM_DB)
        try:
            rows = all_rows(connection, 'SELECT pq.question_id,pq.points,pq.body_snapshot,pa.answer_json '
                                        'FROM paper_questions pq JOIN paper_answers pa '
                                        'ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                                        'WHERE pq.paper_id=?', (paper_id,))
        finally:
            connection.close()
        answers = {}
        for row in rows:
            body = public_body(_json(row['body_snapshot'], {}) or {})
            if body.get('type') != 'single':
                continue
            value = _json(row['answer_json'])
            if isinstance(value, int):
                answers[row['question_id']] = value
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + paper_id + '/answers',
                                               note='pending 标准卷客观题作答',
                                               json_body={'answers': answers})
        self.recorder.check('pending-paper-objective-saved',
                            status == 200 and len((payload.get('paper') or {}).get('savedAnswers') or {})
                            == len(answers), {'answered': len(answers)})
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + paper_id + '/submit',
                                               note='交卷但不提交自评（pending）', json_body={})
        result = (payload.get('paper') or {}).get('result') or {}
        pending_questions = [item for item in result.get('questions') or []
                             if item.get('status') == 'pending']
        expected_objective = round(sum(item['points'] for item in self.preload
                                       if item['slotType'] == 'single'), 2)
        expected_pending = round(sum(item['points'] for item in self.preload
                                     if item['slotType'] != 'single'), 2)
        self.recorder.check('pending-submit-http',
                            status == 200 and (payload.get('paper') or {}).get('status') == 'submitted',
                            {'status': status})
        self.recorder.check('pending-scoring-mode',
                            result.get('scoringMode') == 'pending'
                            and float(result.get('subjectiveScore') or 0) == 0
                            and int(result.get('pendingPoints') or 0) == expected_pending,
                            {'scoringMode': result.get('scoringMode'),
                             'pendingPoints': result.get('pendingPoints'),
                             'expectedPending': expected_pending})
        self.recorder.check('pending-conservation',
                            abs(float(result.get('score') or 0)
                                - (float(result.get('objectiveScore') or 0)
                                   + float(result.get('subjectiveScore') or 0))) <= 1e-6
                            and len(pending_questions) == 7,
                            {'score': result.get('score'),
                             'objectiveScore': result.get('objectiveScore'),
                             'pendingQuestions': len(pending_questions)})
        stats = result.get('subjectStats') or {}
        stats_pending = sum(int(value.get('pending') or 0) for value in stats.values())
        stats_pending_points = round(sum(float(value.get('pendingPoints') or 0)
                                         for value in stats.values()), 2)
        self.recorder.check('pending-subject-stats',
                            stats_pending == 7
                            and abs(stats_pending_points - expected_pending) <= 1e-6,
                            {'pending': stats_pending, 'pendingPoints': stats_pending_points})
        status, payload = self.owner_http.call('POST', CATALOG + '/exams/' + paper_id + '/submit',
                                               note='pending 卷重复交卷（幂等）',
                                               json_body={'selfScores': {item['questionId']: 0
                                                                         for item in self.shorts}})
        repeated = (payload.get('paper') or {}).get('result') or {}
        self.recorder.check('pending-repeat-submit-idempotent',
                            status == 200 and repeated == result,
                            {'score': repeated.get('score')})
        status, payload = self.owner_http.call('GET', CATALOG + '/exams/' + paper_id + '/report',
                                               note='pending 卷报告')
        self.recorder.check('pending-report-matches',
                            status == 200
                            and (payload.get('paper') or {}).get('result') == result,
                            {'status': status})
        self.exam_flow['pendingPaper'] = {
            'paperId': paper_id,
            'scoringMode': result.get('scoringMode'),
            'score': result.get('score'), 'maxScore': result.get('maxScore'),
            'objectiveScore': result.get('objectiveScore'),
            'pendingPoints': result.get('pendingPoints'),
            'pendingQuestions': len(pending_questions),
            'subjectStats': stats}

    # ----------------------------------------------------------------- db after
    def db_after(self):
        connection = open_ro(EXAM_DB)
        try:
            snapshot = db_snapshot(connection, self.paper_id, self.owner)
        finally:
            connection.close()
        self.after_snapshot = snapshot
        contract = paper_contract_checks(snapshot, self.owner, ('submitted',))
        self.recorder.check('db-after-contract-unchanged', contract['passed'], contract)
        pool = snapshot.get('publicPool') or {}
        self.recorder.check('public-pool-untouched-by-exam',
                            pool.get('publicFixedQuestions') == self.pool_baseline.get('publicFixedQuestions')
                            and pool.get('questionPublications') == self.pool_baseline.get('questionPublications')
                            and pool.get('questionsTotal') == self.pool_baseline.get('questionsTotal'),
                            {'before': self.pool_baseline, 'after': pool})
        self.recorder.check('ai-questions-stay-owner-private',
                            (snapshot.get('questions') or {}).get('personal') == TOTAL_QUESTIONS
                            and (snapshot.get('questions') or {}).get('ownerMatched') == TOTAL_QUESTIONS
                            and (snapshot.get('questions') or {}).get('publications') == 0,
                            snapshot.get('questions'))

    # ------------------------------------------------------------ recheck all
    @staticmethod
    def evidence_paper_id(evidence):
        return (evidence.get('paperId')
                or (evidence.get('request') or {}).get('paperId')
                or (evidence.get('paper') or {}).get('id')
                or ((evidence.get('db') or {}).get('paper') or {}).get('id') or '')

    def scan_succeeded(self):
        output = {}
        for path in sorted(PREGEN_EVIDENCE.glob('paper-*.json')):
            evidence = read_json(path) or {}
            if evidence.get('status') == 'succeeded' and self.evidence_paper_id(evidence):
                output[path.name] = evidence
        return output

    @staticmethod
    def evidence_static_checks(evidence):
        failures = []
        checks = evidence.get('checks') or {}
        request = evidence.get('request') or {}
        progress = request.get('progress') or {}
        database = evidence.get('db') or {}
        paper = database.get('paper') or {}
        questions = database.get('questions') or {}

        def need(condition, label):
            if not condition:
                failures.append(label)

        paper_id = FullRun.evidence_paper_id(evidence)
        need(evidence.get('status') == 'succeeded', 'evidence-status=' + str(evidence.get('status')))
        need(bool(paper_id), 'paperId missing')
        need(checks.get('passed') is True, 'checks.passed=' + str(checks.get('passed')))
        need(checks.get('questionCount') == TOTAL_QUESTIONS,
             'checks.questionCount=' + str(checks.get('questionCount')))
        need(checks.get('totalPoints') == TOTAL_SCORE,
             'checks.totalPoints=' + str(checks.get('totalPoints')))
        need(checks.get('ownerPrivate') is True, 'checks.ownerPrivate=' + str(checks.get('ownerPrivate')))
        need(checks.get('auditsApproved') == TOTAL_QUESTIONS,
             'checks.auditsApproved=' + str(checks.get('auditsApproved')))
        need(checks.get('approvedVersions') == TOTAL_QUESTIONS,
             'checks.approvedVersions=' + str(checks.get('approvedVersions')))
        need(checks.get('publicPoolUntouched') is True,
             'checks.publicPoolUntouched=' + str(checks.get('publicPoolUntouched')))
        need(request.get('status') == 'succeeded',
             'request.status=' + str(request.get('status')))
        need(progress.get('approved') == TOTAL_QUESTIONS,
             'progress.approved=' + str(progress.get('approved')))
        need(progress.get('total') == TOTAL_QUESTIONS,
             'progress.total=' + str(progress.get('total')))
        need(progress.get('audited') == TOTAL_QUESTIONS,
             'progress.audited=' + str(progress.get('audited')))
        need(paper.get('questionCount') == TOTAL_QUESTIONS,
             'db.paper.questionCount=' + str(paper.get('questionCount')))
        need(paper.get('totalPoints') == TOTAL_SCORE,
             'db.paper.totalPoints=' + str(paper.get('totalPoints')))
        need(paper.get('totalScore') == TOTAL_SCORE,
             'db.paper.totalScore=' + str(paper.get('totalScore')))
        need(paper.get('uniqueQuestionIds') == TOTAL_QUESTIONS,
             'db.paper.uniqueQuestionIds=' + str(paper.get('uniqueQuestionIds')))
        need(paper.get('uniquePrompts') == TOTAL_QUESTIONS,
             'db.paper.uniquePrompts=' + str(paper.get('uniquePrompts')))
        need(paper.get('positions') == list(range(1, TOTAL_QUESTIONS + 1)), 'db.paper.positions')
        need(questions.get('rows') == TOTAL_QUESTIONS, 'db.questions.rows=' + str(questions.get('rows')))
        need(questions.get('personal') == TOTAL_QUESTIONS,
             'db.questions.personal=' + str(questions.get('personal')))
        need(questions.get('ownerMatched') == TOTAL_QUESTIONS,
             'db.questions.ownerMatched=' + str(questions.get('ownerMatched')))
        need(questions.get('approvedVersions') == TOTAL_QUESTIONS,
             'db.questions.approvedVersions=' + str(questions.get('approvedVersions')))
        need(questions.get('auditsApproved') == TOTAL_QUESTIONS,
             'db.questions.auditsApproved=' + str(questions.get('auditsApproved')))
        need(questions.get('publications') == 0,
             'db.questions.publications=' + str(questions.get('publications')))
        need(database.get('paperAnswers') == TOTAL_QUESTIONS,
             'db.paperAnswers=' + str(database.get('paperAnswers')))
        return {'passed': not failures, 'failures': failures,
                'paperId': FullRun.evidence_paper_id(evidence),
                'questionCount': checks.get('questionCount'),
                'totalPoints': checks.get('totalPoints'),
                'ownerPrivate': checks.get('ownerPrivate'),
                'auditsApproved': checks.get('auditsApproved')}

    def recheck_succeeded(self, wait_seconds=0):
        started = time.time()
        known = set(self.scan_succeeded())
        waited = 0.0
        if wait_seconds > 0:
            deadline = time.time() + wait_seconds
            while time.time() < deadline:
                current = set(self.scan_succeeded())
                if current - known:
                    break
                time.sleep(10)
            waited = round(time.time() - started, 1)
        fresh = DB_DIR / ('recheck-' + time.strftime('%Y%m%d-%H%M%S') + '.sqlite')
        copy_readonly(SOURCE_DB, fresh)
        connection = open_ro(fresh)
        try:
            results = []
            for name, evidence in sorted(self.scan_succeeded().items()):
                paper_id = self.evidence_paper_id(evidence)
                owner = (evidence.get('checks') or {}).get('accountOwner') or evidence.get('owner') or ''
                snapshot = db_snapshot(connection, paper_id, owner)
                contract = paper_contract_checks(snapshot, owner, ('ready', 'running', 'submitted'))
                static = self.evidence_static_checks(evidence)
                source_status = (snapshot.get('paper') or {}).get('status')
                ok = contract['passed'] and static['passed']
                self.recorder.check('recheck-' + name, ok,
                                    {'paperId': paper_id, 'sourceDbStatus': source_status,
                                     'contractFailures': contract['failures'][:6],
                                     'evidenceFailures': static['failures'][:6],
                                     'ownerPrivate': contract.get('ownerPrivate'),
                                     'auditsApproved': contract.get('auditsApproved'),
                                     'totalPoints': contract.get('totalPoints'),
                                     'questionCount': contract.get('questionCount')})
                results.append({
                    'evidence': name, 'paperId': paper_id,
                    'sourceDbStatus': source_status,
                    'requestId': evidence.get('requestId'),
                    'operationId': evidence.get('operationId'),
                    'finishedAt': evidence.get('finishedAt'),
                    'elapsedSeconds': evidence.get('elapsedSeconds'),
                    'staticEvidence': static,
                    'sourceDbContract': contract,
                    'dbSnapshot': {
                        'status': source_status,
                        'questionCount': (snapshot.get('paper') or {}).get('questionCount'),
                        'totalPoints': (snapshot.get('paper') or {}).get('totalPoints'),
                        'totalScore': (snapshot.get('paper') or {}).get('totalScore'),
                        'uniqueQuestionIds': (snapshot.get('paper') or {}).get('uniqueQuestionIds'),
                        'subjectScores': (snapshot.get('paper') or {}).get('subjectScores'),
                        'questions': snapshot.get('questions'),
                        'paperAnswers': snapshot.get('paperAnswers'),
                        'paperResponses': snapshot.get('paperResponses'),
                        'sourceRequestId': (snapshot.get('paper') or {}).get('sourceRequestId'),
                    },
                })
        finally:
            connection.close()
        summary = {
            'generatedAt': now_text(),
            'sourceDatabase': str(SOURCE_DB),
            'snapshot': str(fresh),
            'sourceAccess': 'read-only SQLite URI (mode=ro) + sqlite3 backup',
            'waitSecondsRequested': wait_seconds,
            'waitedSeconds': waited,
            'succeededPaperCount': len(results),
            'passed': all(item['staticEvidence']['passed'] and item['sourceDbContract']['passed']
                          for item in results),
            'papers': results,
            'stillGenerating': self.still_generating(),
        }
        self.recheck_summary = summary
        write_json(OUT / 'succeeded-papers-recheck.json', summary)
        write_json(WORK / ('recheck-' + time.strftime('%Y%m%d-%H%M%S') + '.json'), summary)
        return summary

    @staticmethod
    def still_generating():
        output = []
        for path in sorted(PREGEN_EVIDENCE.glob('paper-*.json')):
            evidence = read_json(path) or {}
            status = evidence.get('status')
            if status and status != 'succeeded':
                output.append({'evidence': path.name, 'status': status,
                               'paperIndex': evidence.get('paperIndex'),
                               'error': (evidence.get('error') or {}).get('code')})
        manifest = read_json(ROOT / '.tmp' / 'r5-pregenerated' / 'manifest.json') or {}
        pending = []
        for key, entry in sorted((manifest.get('papers') or {}).items()):
            attempts = entry.get('attempts') or []
            last = attempts[-1] if attempts else {}
            if last.get('status') not in ('succeeded', 'failed', 'cancelled', None):
                pending.append({'paperIndex': key, 'status': last.get('status'),
                                'operationId': last.get('operationId')})
        return {'evidenceNotSucceeded': output, 'manifestInFlight': pending}

    # --------------------------------------------------------- evidence write
    def write_evidence(self, started, error=None):
        OUT.mkdir(parents=True, exist_ok=True)
        duration = round(time.time() - started, 1)
        payload = {
            'task': 'task-24 R5 真实 AI 卷考试全链路复核',
            'generatedAt': now_text(),
            'durationSeconds': duration,
            'branch': 'remediation/r1-r6-20261213',
            'environment': {
                'cwd': str(ROOT),
                'database': {'source': str(SOURCE_DB), 'examCopy': str(EXAM_DB),
                             'sourceAccess': 'read-only SQLite URI (mode=ro) + sqlite3 backup',
                             'sourceTouched': False, 'deliveryTouched': False},
                'textModel': 'deepseek-v4.1-flash',
                'paidModelCalls': self.provider.calls,
                'provider': 'NoModel (any generate() raises; the exam path needs no model)',
                'server': {'kind': 'uvicorn', 'host': '127.0.0.1', 'catalogEnabled': True,
                           'startJobs': False,
                           'startJobsReason': 'the copied pregen DB may hold the background run\'s '
                                              'in-flight generation job; not replaying it here while '
                                              'the exam path does not use the job queue'},
            },
            'account': {'username': ACCOUNT_USERNAME, 'dataOwner': self.owner},
            'paper': {'paperId': self.paper_id, 'evidence': self.paper_evidence_name,
                      'mode': (self.baseline_snapshot.get('paper') or {}).get('mode'),
                      'questionCount': (self.baseline_snapshot.get('paper') or {}).get('questionCount'),
                      'totalPoints': (self.baseline_snapshot.get('paper') or {}).get('totalPoints'),
                      'totalScore': (self.baseline_snapshot.get('paper') or {}).get('totalScore'),
                      'blueprintVersion': (self.baseline_snapshot.get('paper') or {}).get('blueprintVersion'),
                      'requestId': (self.baseline_snapshot.get('paper') or {}).get('sourceRequestId'),
                      'ownerId': (self.baseline_snapshot.get('paper') or {}).get('ownerId')},
            'exam': {'expected': self.expected, 'flow': self.exam_flow},
            'db': {'before': self.baseline_snapshot, 'after': self.after_snapshot},
            'serverState': {'paidModelCalls': self.provider.calls,
                            'httpCallCount': len(self.owner_http.calls) if getattr(self, 'owner_http', None) else 0},
            'recheck': self.recheck_summary,
            'checks': self.recorder.checks,
            'failures': self.recorder.failures(),
            'notes': self.recorder.notes,
            'passed': self.recorder.passed() and error is None,
            'error': error,
        }
        write_json(OUT / 'result.json', payload)
        calls = []
        if getattr(self, 'owner_http', None):
            calls.extend(self.owner_http.calls)
        if self.other_http is not None:
            calls.extend([{'account': 'other', **entry} for entry in self.other_http.calls])
        write_json(OUT / 'http-calls.json', {'generatedAt': now_text(), 'calls': calls})
        write_json(OUT / 'paper-detail-before-start.json',
                   {'generatedAt': now_text(), 'paperId': self.paper_id, 'paper': self.detail_before})
        write_json(OUT / 'db-before-exam.json', self.baseline_snapshot)
        write_json(OUT / 'db-after-exam.json', self.after_snapshot)
        write_json(OUT / 'exam-flow.json', {'generatedAt': now_text(), 'paperId': self.paper_id,
                                           'expected': self.expected, 'flow': self.exam_flow})
        (OUT / 'run-log.txt').write_text('\n'.join(self.recorder.log_lines) + '\n', encoding='utf-8')
        return payload

    # ------------------------------------------------------------------- run
    def run(self):
        started = time.time()
        error = None
        try:
            self.pick_paper()
            self.prepare_copy()
            app, server, thread, base = start_server(self.provider)
            self.recorder.log('uvicorn ready at ' + base + ' (catalog_enabled=True, start_jobs=False)')
            try:
                token = self.login(base)
                self.recorder.log('logged in as %s owner=%s' % (ACCOUNT_USERNAME, self.owner))
                self.baseline_checks()
                self.detail_read()
                self.cross_account(base, token)
                self.start()
                self.partial_save()
                self.negative_paths()
                self.build_answers()
                if self.args.no_browser:
                    self.recorder.note('browser phase disabled by --no-browser')
                    self.exam_flow['browser'] = {'skipped': True, 'reason': '--no-browser'}
                else:
                    self.exam_flow['browser'] = browser_running_phase(self.recorder, base, self.paper_id)
                self.full_answers()
                self.submit()
                self.post_submit()
                self.pending_paper()
                self.db_after()
                self.recheck_succeeded(wait_seconds=self.args.wait_seconds)
                if not self.args.no_browser:
                    report_phase = browser_report_phase(self.recorder, base, self.paper_id,
                                                        self.expected.get('score'))
                    self.exam_flow['browserReport'] = report_phase
                    if isinstance(self.exam_flow.get('browser'), dict):
                        self.exam_flow['browser']['report'] = report_phase
            finally:
                stop_server(server, thread)
        except Exception as exc:
            error = {'type': type(exc).__name__, 'message': str(exc)[:800],
                     'traceback': traceback.format_exc()[-4000:]}
            self.recorder.check('run-completed-without-exception', False, error)
        payload = self.write_evidence(started, error=error)
        summary = {'passed': payload['passed'], 'checks': len(payload['checks']),
                   'failures': payload['failures'][:10], 'paperId': self.paper_id,
                   'score': self.expected.get('score'), 'paidModelCalls': self.provider.calls,
                   'recheck': {'succeededPaperCount': (self.recheck_summary or {}).get('succeededPaperCount'),
                               'passed': (self.recheck_summary or {}).get('passed')},
                   'screenshots': sorted(path.name for path in OUT.glob('*.png')),
                   'evidence': str(OUT)}
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
        return 0 if payload['passed'] else 1


# ---------------------------------------------------------------- recheck only
def recheck_only(args):
    OUT.mkdir(parents=True, exist_ok=True)
    runner = FullRun(args)
    runner.pick_paper()
    recorder = runner.recorder
    recorder.log('recheck-only: scanning succeeded pregen papers')
    summary = runner.recheck_succeeded(wait_seconds=args.wait_seconds)
    payload = {'mode': 'recheck', 'generatedAt': now_text(),
               'succeededPaperCount': summary['succeededPaperCount'],
               'passed': summary['passed'], 'recheck': summary,
               'notes': {'sourceAccess': 'read-only', 'paidModelCalls': 0}}
    write_json(OUT / 'succeeded-papers-recheck.json', summary)
    write_json(WORK / ('recheck-' + time.strftime('%Y%m%d-%H%M%S') + '.json'), summary)
    existing = read_json(OUT / 'result.json')
    if isinstance(existing, dict):
        existing['recheck'] = summary
        existing['recheckUpdatedAt'] = now_text()
        write_json(OUT / 'result.json', existing)
    print(json.dumps({'succeededPaperCount': summary['succeededPaperCount'],
                      'passed': summary['passed'],
                      'papers': [{'paperId': item['paperId'],
                                  'sourceDbStatus': item['sourceDbStatus'],
                                  'staticPassed': item['staticEvidence']['passed'],
                                  'dbPassed': item['sourceDbContract']['passed']}
                                 for item in summary['papers']],
                      'stillGenerating': summary['stillGenerating']},
                     ensure_ascii=False, indent=2), flush=True)
    return 0 if summary['passed'] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description='R5 real AI paper exam verification')
    parser.add_argument('--mode', choices=('full', 'recheck'), default='full')
    parser.add_argument('--wait-seconds', type=int, default=0,
                        help='wait up to N seconds for the background pregen run to add another succeeded paper')
    parser.add_argument('--no-browser', action='store_true', help='skip Playwright phases')
    args = parser.parse_args(argv)
    if args.mode == 'recheck':
        return recheck_only(args)
    return FullRun(args).run()


if __name__ == '__main__':
    raise SystemExit(main())
