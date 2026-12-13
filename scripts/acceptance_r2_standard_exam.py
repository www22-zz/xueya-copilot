"""P0-2 acceptance: real HTTP walk through a 47-question v2 standard exam.

Runs against a throwaway copy of the isolated delivery database, starts the real
FastAPI app (no model calls), registers local accounts, assembles the paper,
saves/reloads answers, submits, checks report conservation, verifies duplicate
submit idempotency, cross-account isolation and the deadline boundary.

Evidence is written to docs/redesign/第二轮整改/R2_证据/ as JSON. This script is
offline except for loopback HTTP; it never calls a paid AI endpoint.
"""
from __future__ import annotations

import json
import shutil
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import uvicorn

from backend.xueya.app import create_app
from backend.xueya.config import Config

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
WORK = ROOT / '.tmp' / 'r2-accept'
DB_DIR = WORK / 'db'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R2_证据'
SUBJECTS = ('数据结构', '计算机组成原理', '操作系统', '计算机网络')
COMPREHENSIVE = [(41, '数据结构', 13.0), (42, '数据结构', 10.0), (43, '计算机组成原理', 10.0),
                 (44, '计算机组成原理', 13.0), (45, '操作系统', 8.0), (46, '操作系统', 7.0),
                 (47, '计算机网络', 9.0)]
PASSWORD = 'Fixture123'
STEPS = []


class NoModel:
    async def generate(self, *args, **kwargs):
        raise AssertionError('acceptance must never call a model')


def check(name, condition, detail=None):
    STEPS.append({'name': name, 'ok': bool(condition), 'detail': detail})
    if not condition:
        print(json.dumps({'step': name, 'ok': False, 'detail': detail}, ensure_ascii=False), flush=True)


def now_ms():
    return int(time.time() * 1000)


def iso_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    target_db = DB_DIR / 'workspace.sqlite'
    for suffix in ('', '-wal', '-shm'):
        candidate = Path(str(target_db) + suffix)
        if candidate.exists():
            candidate.unlink()
    shutil.copy2(SOURCE_DB, target_db)
    app = create_app(Config(root=ROOT, data_dir=DB_DIR, api_key='', catalog_enabled=True,
                            auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False,
                            preserve_legacy_data=True), provider=NoModel())
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    base = 'http://127.0.0.1:%d' % sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', timeout_graceful_shutdown=3))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    started = now_ms()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started, 'server did not start'
        with httpx.Client(base_url=base, timeout=60.0, follow_redirects=False) as client:
            run_acceptance(app, client)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        try:
            app.state.provider = None
        except Exception:
            pass
    payload = {
        'generatedAt': iso_now(),
        'baseUrl': base,
        'database': '.tmp/r2-accept/db/workspace.sqlite',
        'durationSeconds': round((now_ms() - started) / 1000, 2),
        'steps': STEPS,
        'passed': all(step['ok'] for step in STEPS),
        'paidApiCalls': 0,
    }
    stamp = time.strftime('%Y%m%d-%H%M%S')
    (EVIDENCE / ('standard-exam-acceptance-' + stamp + '.json')).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    (EVIDENCE / 'standard-exam-acceptance-latest.json').write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': payload['passed'], 'steps': len(STEPS),
                      'evidence': str(EVIDENCE / ('standard-exam-acceptance-' + stamp + '.json')),
                      'durationSeconds': payload['durationSeconds']}, ensure_ascii=False))
    return 0 if payload['passed'] else 1


def login(client, username):
    response = client.post('/api/account/register', json={
        'username': username, 'password': PASSWORD, 'confirmPassword': PASSWORD})
    if response.status_code != 200 or not response.json().get('ok'):
        body = response.json() if response.headers.get('content-type', '').startswith('application/json') else {}
        if body.get('error') not in ('USERNAME_TAKEN',):
            raise AssertionError('register failed: %s %s' % (response.status_code, response.text[:300]))
        response = client.post('/api/account/login', json={'username': username, 'password': PASSWORD})
        assert response.status_code == 200 and response.json().get('ok'), response.text[:300]
    token = client.get('/api/platform/bootstrap').json()['token']
    return {'X-Xueya-Token': token, 'Content-Type': 'application/json'}


def api(client, headers, method, path, **kwargs):
    response = client.request(method, path, headers=headers, **kwargs)
    try:
        body = response.json()
    except ValueError:
        body = {'raw': response.text[:500]}
    return response.status_code, body


def run_acceptance(app, client):
    headers = login(client, 'r2accept')
    status_code, body = api(client, headers, 'GET', '/api/learning/space/catalog/status')
    check('catalog-status', status_code == 200 and body.get('ok'), {'status': status_code, 'counts': body.get('counts')})

    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams',
                            json={'seed': 'r2-acceptance-20261213'})
    check('create-standard-v2-paper', status_code == 200 and body.get('ok'), {'status': status_code, 'error': body.get('error'), 'gaps': body.get('gaps')})
    paper = body.get('paper') or {}
    paper_id = paper.get('id') or ''
    questions = paper.get('questions') or []
    check('paper-question-count', len(questions) == 47, len(questions))
    check('paper-blueprint-version', paper.get('blueprintVersion') == 2, paper.get('blueprintVersion'))
    check('paper-total-score', abs(float(paper.get('total_score') or 0) - 150.0) < 1e-6, paper.get('total_score'))
    check('paper-duration', paper.get('duration_minutes') == 180, paper.get('duration_minutes'))
    positions = [item['position'] for item in questions]
    check('positions-1-47', positions == list(range(1, 48)), positions[:3] + ['...'] + positions[-3:])
    singles = [item for item in questions if item['position'] <= 40]
    check('single-count-and-points', len(singles) == 40 and all(abs(float(item['points']) - 2.0) < 1e-6 for item in singles),
          {'count': len(singles), 'badPoints': [item['position'] for item in singles if abs(float(item['points']) - 2.0) >= 1e-6]})
    expected_subject = {}
    for position in range(1, 12):
        expected_subject[position] = '数据结构'
    for position in range(12, 23):
        expected_subject[position] = '计算机组成原理'
    for position in range(23, 33):
        expected_subject[position] = '操作系统'
    for position in range(33, 41):
        expected_subject[position] = '计算机网络'
    check('single-subject-layout', all(expected_subject[item['position']] == item['body']['subject'] for item in singles),
          [item['position'] for item in singles if expected_subject[item['position']] != item['body']['subject']])
    by_position = {item['position']: item for item in questions}
    comprehensive = []
    for position, subject, points in COMPREHENSIVE:
        item = by_position.get(position) or {}
        body = item.get('body') or {}
        comprehensive.append({'position': position, 'subject': body.get('subject'), 'points': item.get('points'),
                              'type': body.get('type'), 'questionId': item.get('questionId')})
    check('comprehensive-slots', all(item['subject'] == subject and abs(float(item['points']) - points) < 1e-6 and item['type'] == 'short'
                                     for item, (_, subject, points) in zip(comprehensive, COMPREHENSIVE)), comprehensive)
    check('unique-question-ids', len({item['questionId'] for item in questions}) == 47,
          len({item['questionId'] for item in questions}))
    # Answer isolation before start/submit: no answers, rubrics or explanations may leak.
    serialized = json.dumps(questions, ensure_ascii=False)
    check('answer-isolation-before-start',
          '"answer"' not in serialized and '"reference"' not in serialized and '"explanation"' not in serialized
          and not paper.get('savedAnswers') and not paper.get('result'),
          {'hasAnswer': '"answer"' in serialized, 'hasReference': '"reference"' in serialized})
    check('blueprint-metadata', paper.get('blueprintId') and paper.get('snapshotHash'), paper.get('blueprintId'))
    check('audit-gate-version', paper.get('auditGateVersion') == 'qa-v2.0', paper.get('auditGateVersion'))

    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/start' % paper_id)
    paper = body.get('paper') or {}
    check('start-exam', status_code == 200 and body.get('ok') and paper.get('status') == 'running', {'status': paper.get('status')})
    check('deadline-180-minutes', 10790 <= int(paper.get('remainingSeconds') or 0) <= 10800, paper.get('remainingSeconds'))

    # partial save, then refresh and verify persistence
    partial = {}
    for item in singles[:5]:
        partial[item['questionId']] = item['position'] % 4
    first_short = by_position[41]
    partial[first_short['questionId']] = {part['id']: '第 %s 小问的初步作答内容。' % part['id'] for part in first_short['body'].get('parts') or []}
    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/answers' % paper_id,
                            json={'answers': partial})
    check('save-partial-answers', status_code == 200 and body.get('ok'), {'status': status_code, 'error': body.get('error')})
    status_code, body = api(client, headers, 'GET', '/api/learning/space/catalog/exams/%s' % paper_id)
    saved = (body.get('paper') or {}).get('savedAnswers') or {}
    check('refresh-keeps-answers', status_code == 200 and set(saved) == set(partial), {'saved': len(saved), 'expected': len(partial)})

    answers = {}
    for item in singles:
        answers[item['questionId']] = item['position'] % 4
    for position in range(41, 48):
        item = by_position[position]
        answers[item['questionId']] = {'p1': '第 41-47 题综合作答：第 %d 题 p1 步骤与结论。' % position,
                                       'p2': '第 %d 题 p2 步骤与结论。' % position,
                                       'p3': '第 %d 题 p3 步骤与结论。' % position}
    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/answers' % paper_id,
                            json={'answers': answers})
    check('save-full-answers', status_code == 200 and body.get('ok'), {'status': status_code, 'error': body.get('error')})

    self_scores = {by_position[position]['questionId']: points for position, _, points in COMPREHENSIVE}
    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/submit' % paper_id,
                            json={'selfScores': self_scores})
    paper = body.get('paper') or {}
    result = paper.get('result') or {}
    check('submit-exam', status_code == 200 and body.get('ok') and paper.get('status') == 'submitted', {'status': paper.get('status')})
    report_questions = result.get('questions') or []
    check('report-question-count', len(report_questions) == 47, len(report_questions))
    check('report-conservation',
          abs(float(result.get('score') or 0) - (float(result.get('objectiveScore') or 0) + float(result.get('subjectiveScore') or 0))) < 1e-6
          and abs(float(result.get('maxScore') or 0) - 150.0) < 1e-6
          and abs(float(result.get('subjectiveScore') or 0) - 70.0) < 1e-6,
          {key: result.get(key) for key in ('score', 'objectiveScore', 'subjectiveScore', 'pendingPoints', 'maxScore')})
    check('report-self-assessment-complete',
          result.get('pendingPoints') == 0 and result.get('scoringMode') == 'self-assessment'
          and all(item.get('status') == 'self-assessed' or item.get('type') == 'single'
                  for item in report_questions if item.get('type') == 'short'),
          {'scoringMode': result.get('scoringMode'), 'pendingPoints': result.get('pendingPoints')})
    check('report-subject-stats-conserve',
          abs(sum(float(entry.get('score') or 0) for entry in (result.get('subjectStats') or {}).values())
              - float(result.get('score') or 0)) < 1e-6,
          await_subject_stats(result.get('subjectStats') or {}))
    check('report-reveals-answers-after-submit',
          all('answer' in item for item in report_questions),
          len(report_questions))
    check('report-short-scores-full', all(abs(float(item.get('score') or 0) - float(item.get('points') or 0)) < 1e-6
                                         for item in report_questions if item.get('type') == 'short'),
          [item.get('position') for item in report_questions if item.get('type') == 'short'])
    check('report-flag-not-expired', result.get('settledAfterDeadline') is False, result.get('settledAfterDeadline'))

    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/submit' % paper_id, json={})
    duplicate = body.get('paper') or {}
    duplicate_result = duplicate.get('result') or {}
    check('duplicate-submit-idempotent',
          status_code == 200 and body.get('ok') and duplicate.get('id') == paper_id
          and duplicate_result.get('score') == result.get('score')
          and duplicate_result.get('submittedAt') == result.get('submittedAt'),
          {'score': duplicate_result.get('score'), 'submittedAt': duplicate_result.get('submittedAt')})

    # cross-account negative
    other = httpx.Client(base_url=client.base_url, timeout=60.0)
    try:
        other_headers = login(other, 'r2other')
        status_code, body = api(other, other_headers, 'GET', '/api/learning/space/catalog/exams/%s' % paper_id)
        check('cross-account-get-forbidden', status_code in (403, 404) and not body.get('ok'),
              {'status': status_code, 'error': body.get('error')})
        status_code, body = api(other, other_headers, 'POST', '/api/learning/space/catalog/exams/%s/submit' % paper_id, json={})
        check('cross-account-submit-forbidden', status_code in (403, 404, 409) and not body.get('ok'),
              {'status': status_code, 'error': body.get('error')})
        status_code, body = api(other, other_headers, 'GET', '/api/learning/space/catalog/exams/%s/report' % paper_id)
        check('cross-account-report-forbidden', status_code in (403, 404) and not body.get('ok'),
              {'status': status_code, 'error': body.get('error')})
    finally:
        other.close()

    # deadline boundary on a second paper
    status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams',
                            json={'seed': 'r2-acceptance-deadline-20261213'})
    second = body.get('paper') or {}
    second_id = second.get('id') or ''
    check('create-second-paper', status_code == 200 and bool(second_id), {'status': status_code, 'error': body.get('error')})
    if second_id:
        api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/start' % second_id)
        second_by_position = {item['position']: item for item in second.get('questions') or []}
        draft = {second_by_position[1]['questionId']: 0}
        api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/answers' % second_id, json={'answers': draft})
        now_seconds = int(time.time())
        app.state.platform.db.execute('UPDATE papers SET started_at=?, deadline=? WHERE id=?',
                                      (now_seconds - 10802, now_seconds - 2, second_id))
        status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/answers' % second_id,
                                json={'answers': {second_by_position[2]['questionId']: 1}})
        check('deadline-rejects-new-answers', status_code == 400 and body.get('error') == 'EXAM_TIME_EXPIRED',
              {'status': status_code, 'error': body.get('error')})
        status_code, body = api(client, headers, 'POST', '/api/learning/space/catalog/exams/%s/submit' % second_id, json={})
        timeout_paper = body.get('paper') or {}
        timeout_result = timeout_paper.get('result') or {}
        check('deadline-settles-draft',
              status_code == 200 and body.get('ok') and timeout_paper.get('status') == 'submitted'
              and timeout_result.get('settledAfterDeadline') is True
              and timeout_result.get('scoringMode') == 'timeout-settlement'
              and abs(float(timeout_result.get('pendingPoints') or 0) - 70.0) < 1e-6,
              {'status': timeout_result.get('scoringMode'), 'pendingPoints': timeout_result.get('pendingPoints'),
               'score': timeout_result.get('score')})
        check('deadline-settlement-bounded',
              float(timeout_result.get('score') or 0) <= 80.0 + 1e-6
              and abs(float(timeout_result.get('score') or 0) - float(timeout_result.get('objectiveScore') or 0)) < 1e-6,
              {'score': timeout_result.get('score'), 'objective': timeout_result.get('objectiveScore')})


def await_subject_stats(stats):
    return {subject: {'score': entry.get('score'), 'maxScore': entry.get('maxScore')} for subject, entry in stats.items()}


if __name__ == '__main__':
    raise SystemExit(main())
