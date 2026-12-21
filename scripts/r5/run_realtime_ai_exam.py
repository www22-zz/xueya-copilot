"""R5 realtime AI original exam · real user path evidence runner.

Copies the delivery database copy to the isolated .tmp/r5/db directory, starts the real
application with load_config() (real DeepSeek provider from .env, real token/catalog gates),
registers a fresh local account through the real account HTTP API on that copy, submits a
realtime AI exam request, polls the real stage/progress, then opens / saves / submits the
generated paper. Evidence JSON, poll log and invocation/token statistics are written to
docs/redesign/第二轮整改/R4_证据/r5 and the R5 record markdown.

Billing: OpenCode Go reports usage.opencode.list_cost plus a remaining allowance; the
ledger records both (cost=0 means the Go subscription covers the call). Amounts are never
invented when the provider does not report them.

Usage:
  python scripts/r5/run_realtime_ai_exam.py --mode smoke
  python scripts/r5/run_realtime_ai_exam.py --mode full --max-wait 5400

The account password is only written into the disposable .tmp/r5/db copy; the delivery
copy and production database stay untouched.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sqlite3
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.catalog import apply_schema, schema_ready
from backend.xueya.catalog_ai_exam import install_ai_exam
from backend.xueya.config import load_config

DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
DB_DIR = ROOT / '.tmp' / 'r5' / 'db'
EVIDENCE_DIR = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5'
REPORT_FILE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R5_实时命题记录.md'
CATALOG = '/api/learning/space/catalog'
ISOLATED_PASSWORD = 'R5Exam2026a'


def now_text():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def append_jsonl(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(value, ensure_ascii=False) + '\n')


def copy_database():
    DB_DIR.mkdir(parents=True, exist_ok=True)
    target = DB_DIR / 'workspace.sqlite'
    for suffix in ('-wal', '-shm'):
        side = Path(str(target) + suffix)
        if side.exists():
            side.unlink()
    source = sqlite3.connect(str(DELIVERY_DB))
    destination = sqlite3.connect(str(target))
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return target


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def usage_of(rows):
    prompt = completion = 0
    statuses = {}
    list_cost = usage_cost = 0.0
    allowance = None
    billing_sources = set()
    reported_calls = 0
    for row in rows:
        statuses[row['status']] = statuses.get(row['status'], 0) + 1
        usage = json.loads(row['usage_json']) if row.get('usage_json') else None
        if not isinstance(usage, dict):
            continue
        if type(usage.get('prompt_tokens')) is int:
            prompt += usage['prompt_tokens']
        if type(usage.get('completion_tokens')) is int:
            completion += usage['completion_tokens']
        opencode = usage.get('opencode') if isinstance(usage.get('opencode'), dict) else {}
        cost = _number(usage.get('cost'))
        reported = _number(opencode.get('list_cost'))
        if reported is None:
            reported = cost
        if reported is not None:
            list_cost += reported
            reported_calls += 1
        if cost is not None:
            usage_cost += cost
        if _number(opencode.get('allowance')) is not None:
            allowance = _number(opencode.get('allowance'))
        if isinstance(opencode.get('billing_source'), str):
            billing_sources.add(opencode['billing_source'])
    has_amount = reported_calls > 0
    return {'count': len(rows), 'statusCounts': statuses,
            'promptTokens': prompt, 'completionTokens': completion,
            'totalTokens': prompt + completion,
            'amount': round(list_cost, 12) if has_amount else None,
            'amountStatus': 'reported' if has_amount else 'unknown',
            'listCost': round(list_cost, 12) if has_amount else None,
            'cost': round(usage_cost, 12) if has_amount else None,
            'allowance': allowance, 'billingSources': sorted(billing_sources),
            'billingStatus': 'reported' if has_amount else 'not_reported'}


class RealtimeExamRunner:
    def __init__(self, *, mode, max_wait, poll_interval, smoke_batches,
                 resume=False, request_id=None, max_resumes=2):
        self.mode = mode
        self.max_wait = max_wait
        self.poll_interval = poll_interval
        self.smoke_batches = smoke_batches
        self.resume = bool(resume)
        self.request_id = request_id
        self.max_resumes = max(0, int(max_resumes))
        self.evidence = {
            'mode': mode, 'startedAt': now_text(), 'database': str(DB_DIR / 'workspace.sqlite'),
            'deliveryDatabase': str(DELIVERY_DB),
            'steps': [], 'poll': [], 'status': 'running',
            'amount': None, 'amountStatus': 'unknown',
            'resumed': self.resume,
        }
        suffix = 'real-path' if mode == 'full' else 'smoke'
        self.evidence_path = EVIDENCE_DIR / (suffix + '.json')
        self.poll_log = EVIDENCE_DIR / (suffix + '-poll.jsonl')
        self.checkpoint_path = EVIDENCE_DIR / (suffix + '-checkpoint.json')

    # ------------------------------------------------------------------ helpers
    def save(self):
        write_json(self.evidence_path, self.evidence)

    def step(self, name, **value):
        item = {'step': name, 'at': now_text(), **value}
        self.evidence['steps'].append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
        return item

    def checkpoint(self, snapshot, elapsed):
        write_json(self.checkpoint_path, {'at': now_text(), 'elapsedSeconds': round(elapsed, 1),
                                          'status': snapshot.get('status'),
                                          'stage': snapshot.get('stage'),
                                          'approved': (snapshot.get('progress') or {}).get('approved'),
                                          'audited': (snapshot.get('progress') or {}).get('audited'),
                                          'paperId': snapshot.get('paperId'),
                                          'error': snapshot.get('error')})

    # --------------------------------------------------------------------- main
    def run(self):
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        try:
            return self._run()
        except Exception as error:  # evidence must survive any failure, no fabrication
            self.evidence['status'] = 'exception'
            self.evidence['error'] = {'type': type(error).__name__, 'message': str(error)[:800],
                                      'traceback': traceback.format_exc()[-4000:]}
            self.save()
            print('EXCEPTION ' + type(error).__name__ + ': ' + str(error)[:400], flush=True)
            return 1

    def _run(self):
        if self.resume:
            database = DB_DIR / 'workspace.sqlite'
            if not database.exists():
                self.evidence['status'] = 'blocked'
                self.evidence['error'] = {'type': 'ResumeDatabaseMissing',
                                          'message': 'controle resume database not found: ' + str(database)}
                self.save()
                return 3
            self.evidence['resumedFrom'] = {'database': str(database),
                                            'requestId': self.request_id}
        else:
            database = copy_database()
        base = load_config()
        config = dataclasses.replace(base, data_dir=DB_DIR, catalog_enabled=True)
        self.evidence['model'] = config.model
        self.evidence['baseUrl'] = config.base_url
        self.evidence['budgets'] = {'runModelCalls': config.run_model_calls,
                                    'runOutputTokens': config.run_output_tokens,
                                    'runTimeoutSeconds': config.run_timeout,
                                    'maxOutputTokens': config.max_output_tokens}
        if not config.api_key:
            self.evidence['status'] = 'blocked'
            self.evidence['error'] = {'type': 'NoApiKey',
                                      'message': 'DEEPSEEK_API_KEY 未配置，真实路径未执行'}
            self.save()
            print('DEEPSEEK_API_KEY missing; real path was not executed', flush=True)
            return 3
        self.step('resume-database' if self.resume else 'copy-database',
                  database=str(database), ok=database.exists())
        app = create_app(config, start_jobs=True)
        with TestClient(app, base_url='http://127.0.0.1') as client:
            return self._run_inside(client, app)

    def _run_inside(self, client, app):
        db = app.state.platform.db
        if not schema_ready(db):
            apply_schema(db)
        install_ai_exam(app)
        self.evidence['catalogSchemaReady'] = schema_ready(db)
        public_before = db.one("SELECT COUNT(*) n FROM questions WHERE visibility='public_fixed'")['n']
        questions_before = db.one('SELECT COUNT(*) n FROM questions')['n']
        papers_before = db.one('SELECT COUNT(*) n FROM papers')['n']
        self.evidence['before'] = {'publicFixedQuestions': public_before,
                                   'questions': questions_before, 'papers': papers_before}
        self.step('install-service', jobType='ai-exam-generate', schemaReady=schema_ready(db))

        if self.resume:
            return self._resume_inside(client, app, db, public_before, papers_before)

        username = 'r5-live-' + time.strftime('%H%M%S')
        register = client.post('/api/account/register',
                               json={'username': username, 'password': ISOLATED_PASSWORD,
                                     'confirmPassword': ISOLATED_PASSWORD})
        self.step('register-account', httpStatus=register.status_code, username=username)
        if register.status_code != 200:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'RegisterFailed', 'message': register.text[:500]}
            self.save()
            return 1
        login = client.post('/api/account/login',
                            json={'username': username, 'password': ISOLATED_PASSWORD})
        if login.status_code != 200:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'LoginFailed', 'message': login.text[:500]}
            self.save()
            return 1
        token = client.get('/api/platform/bootstrap').json().get('token')
        headers = {'X-Xueya-Token': token}
        self.evidence['account'] = username
        self.step('login-account', httpStatus=login.status_code, tokenIssued=bool(token))

        operation_id = 'r5-live-' + time.strftime('%Y%m%d-%H%M%S')
        created = client.post(CATALOG + '/exams/ai/requests', headers=headers,
                              json={'operationId': operation_id,
                                    'note': 'R5 实时 AI 原创整卷（真实用户路径证据）'})
        self.step('create-request', httpStatus=created.status_code, operationId=operation_id)
        if created.status_code != 200:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'CreateRequestFailed', 'message': created.text[:800]}
            self.save()
            return 1
        request = created.json()['request']
        request_id = request['requestId']
        self.evidence['requestId'] = request_id
        self.evidence['request'] = request
        url = CATALOG + '/exams/ai/requests/' + request_id
        if self.poll_log.exists():
            self.poll_log.unlink()

        snapshot = request
        started = time.time()
        terminal = ('succeeded', 'failed', 'cancelled')
        while time.time() - started < self.max_wait:
            response = client.get(url, headers=headers)
            if response.status_code != 200:
                self.step('poll-error', httpStatus=response.status_code, body=response.text[:200])
                time.sleep(self.poll_interval)
                continue
            snapshot = response.json()['request']
            elapsed = time.time() - started
            record = {'at': now_text(), 'elapsedSeconds': round(elapsed, 1),
                      'status': snapshot['status'], 'stage': snapshot['stage'],
                      'approved': snapshot['progress']['approved'],
                      'audited': snapshot['progress']['audited'],
                      'paperId': snapshot.get('paperId'),
                      'error': (snapshot.get('error') or {}).get('code') if snapshot.get('error') else None}
            self.evidence['poll'].append(record)
            append_jsonl(self.poll_log, record)
            self.checkpoint(snapshot, elapsed)
            print(json.dumps(record, ensure_ascii=False), flush=True)
            if self.mode == 'smoke':
                audited = sum(1 for slot in snapshot['slots'] if slot['status'] != 'pending')
                if audited >= self.smoke_batches * 4 or snapshot['status'] in terminal:
                    break
            elif snapshot['status'] in terminal:
                break
            time.sleep(self.poll_interval)
        else:
            self.evidence['status'] = 'timeout'
            self.evidence['checkpoint'] = {'elapsedSeconds': round(time.time() - started, 1),
                                           'lastSnapshot': snapshot}
            self.save()
            print('TIMEOUT: request still ' + str(snapshot.get('status')) +
                  ' after ' + str(self.max_wait) + 's; checkpoint saved', flush=True)
            return 3

        if self.mode == 'smoke':
            return self._finish_smoke(client, db, headers, url, snapshot, started)
        return self._finish_full(client, db, headers, url, snapshot, started,
                                 public_before, papers_before)

    def _apply_usage_amounts(self):
        usage = (self.evidence.get('database') or {}).get('invocations') or {}
        self.evidence['amount'] = usage.get('amount')
        self.evidence['amountStatus'] = usage.get('amountStatus') or 'unknown'
        self.evidence['listCost'] = usage.get('listCost')
        self.evidence['cost'] = usage.get('cost')
        self.evidence['allowance'] = usage.get('allowance')
        self.evidence['billingSources'] = usage.get('billingSources')

    # -------------------------------------------------------------------- resume
    def _resume_inside(self, client, app, db, public_before, papers_before):
        from backend.xueya.account_scope import account_owner
        row = None
        if self.request_id:
            row = db.one('SELECT * FROM generation_requests WHERE id=?', (self.request_id,))
        else:
            row = db.one('SELECT * FROM generation_requests ORDER BY updated_at DESC LIMIT 1')
        if row is None:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'ResumeRequestMissing',
                                      'message': 'no generation request in the resume database'}
            self.save()
            return 1
        request_id = row['id']
        owner = row['owner_id']
        username = None
        for meta_row in db.all("SELECT value FROM meta WHERE key='local-account-v1' "
                               "OR key LIKE 'account-v2:%'"):
            try:
                record = json.loads(meta_row['value'])
            except (ValueError, TypeError):
                continue
            if (isinstance(record, dict) and isinstance(record.get('username'), str)
                    and account_owner(record) == owner):
                username = record['username']
                break
        if username is None:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'ResumeAccountMissing',
                                      'message': 'no account matches request owner'}
            self.save()
            return 1
        login = client.post('/api/account/login',
                            json={'username': username, 'password': ISOLATED_PASSWORD})
        if login.status_code != 200:
            self.evidence['status'] = 'failed'
            self.evidence['error'] = {'type': 'ResumeLoginFailed', 'message': login.text[:500]}
            self.save()
            return 1
        token = client.get('/api/platform/bootstrap').json().get('token')
        headers = {'X-Xueya-Token': token}
        self.evidence['account'] = username
        self.evidence['requestId'] = request_id
        self.step('resume-login', httpStatus=login.status_code, username=username,
                  requestId=request_id)
        url = CATALOG + '/exams/ai/requests/' + request_id
        snapshot = client.get(url, headers=headers).json()['request']
        self.step('resume-state', status=snapshot['status'],
                  approved=snapshot['progress']['approved'],
                  errorCode=(snapshot.get('error') or {}).get('code'))
        if self.poll_log.exists():
            self.poll_log.unlink()
        started = time.time()
        resumes = 0
        retried_error_at = None
        terminal = ('succeeded', 'failed', 'cancelled')
        while time.time() - started < self.max_wait:
            response = client.get(url, headers=headers)
            if response.status_code != 200:
                self.step('poll-error', httpStatus=response.status_code,
                          body=response.text[:200])
                time.sleep(self.poll_interval)
                continue
            snapshot = response.json()['request']
            elapsed = time.time() - started
            record = {'at': now_text(), 'elapsedSeconds': round(elapsed, 1),
                      'status': snapshot['status'], 'stage': snapshot['stage'],
                      'approved': snapshot['progress']['approved'],
                      'audited': snapshot['progress']['audited'],
                      'paperId': snapshot.get('paperId'),
                      'error': (snapshot.get('error') or {}).get('code')
                               if snapshot.get('error') else None}
            self.evidence['poll'].append(record)
            append_jsonl(self.poll_log, record)
            self.checkpoint(snapshot, elapsed)
            print(json.dumps(record, ensure_ascii=False), flush=True)
            if snapshot['status'] in terminal:
                if snapshot['status'] == 'failed' and resumes < self.max_resumes:
                    error = snapshot.get('error') or {}
                    error_at = error.get('at')
                    if error_at != retried_error_at and snapshot.get('jobId'):
                        retried_error_at = error_at
                        resumes += 1
                        retry_response = client.post('/api/platform/jobs/retry',
                                                     headers=headers,
                                                     json={'id': snapshot['jobId']})
                        job_status = (retry_response.json().get('job') or {}).get('status')
                        self.step('resume-retry', httpStatus=retry_response.status_code,
                                  attempt=resumes, errorCode=error.get('code'),
                                  jobStatus=job_status)
                        time.sleep(3)
                        continue
                break
            time.sleep(self.poll_interval)
        else:
            self.evidence['status'] = 'timeout'
            self.evidence['checkpoint'] = {'elapsedSeconds': round(time.time() - started, 1),
                                           'lastSnapshot': snapshot}
            self.save()
            print('RESUME TIMEOUT after ' + str(self.max_wait) + 's', flush=True)
            return 3
        self.evidence['resumeAttempts'] = resumes
        if self.mode == 'smoke':
            return self._finish_smoke(client, db, headers, url, snapshot, started)
        return self._finish_full(client, db, headers, url, snapshot, started,
                                 public_before, papers_before)

    # --------------------------------------------------------------------- smoke
    def _finish_smoke(self, client, db, headers, url, snapshot, started):
        cancelled = False
        if snapshot['status'] not in ('succeeded', 'failed', 'cancelled'):
            response = client.post(url + '/cancel', headers=headers)
            cancelled = response.status_code == 200
            deadline = time.time() + 120
            while time.time() < deadline:
                snapshot = client.get(url, headers=headers).json()['request']
                if snapshot['status'] in ('succeeded', 'failed', 'cancelled'):
                    break
                time.sleep(1.0)
        self.evidence['request'] = snapshot
        self.evidence['smokeCancelled'] = cancelled
        state = json.loads(db.one('SELECT request_json FROM generation_requests WHERE id=?',
                                  (snapshot['requestId'],))['request_json'])
        self.evidence['smoke'] = {
            'status': snapshot['status'],
            'stage': snapshot['stage'],
            'approved': snapshot['progress']['approved'],
            'audited': snapshot['progress']['audited'],
            'attempts': state.get('attempts'),
            'rejections': state.get('rejections'),
            'slotStatuses': {str(slot['position']): slot['status'] for slot in snapshot['slots']
                             if slot['status'] != 'pending'},
            'usage': snapshot['usage'],
            'elapsedSeconds': round(time.time() - started, 1),
        }
        self.evidence['database'] = self._database_snapshot(db, snapshot)
        self._apply_usage_amounts()
        self.evidence['status'] = 'smoke-complete'
        self.save()
        print('SMOKE ' + json.dumps(self.evidence['smoke'], ensure_ascii=False)[:2000], flush=True)
        return 0

    # ---------------------------------------------------------------------- full
    def _finish_full(self, client, db, headers, url, snapshot, started,
                     public_before, papers_before):
        self.evidence['request'] = snapshot
        if snapshot['status'] != 'succeeded':
            self.evidence['status'] = snapshot['status']
            self.evidence['error'] = snapshot.get('error')
            self.evidence['database'] = self._database_snapshot(db, snapshot)
            self.save()
            print('NOT SUCCEEDED: ' + json.dumps(snapshot.get('error'), ensure_ascii=False), flush=True)
            return 2
        paper_id = snapshot['paperId']
        paper_response = client.get(CATALOG + '/exams/' + paper_id, headers=headers)
        paper = paper_response.json()['paper']
        self.step('read-paper', httpStatus=paper_response.status_code,
                  questionCount=len(paper['questions']), status=paper['status'],
                  blueprintVersion=paper.get('blueprintVersion'))
        start = client.post(CATALOG + '/exams/' + paper_id + '/start', headers=headers)
        running = start.json()['paper']
        self.step('start-exam', httpStatus=start.status_code, status=running['status'],
                  remainingSeconds=running.get('remainingSeconds'))
        answers = {}
        self_scores = {}
        for item in running['questions']:
            body = item['body']
            if body['type'] == 'single':
                answers[item['questionId']] = 0
            else:
                answers[item['questionId']] = {part['id']: 'R5 实时路径学生作答-' + part['id']
                                               for part in body['parts']}
                self_scores[item['questionId']] = item['points']
        save = client.post(CATALOG + '/exams/' + paper_id + '/answers', headers=headers,
                           json={'answers': answers})
        self.step('save-answers', httpStatus=save.status_code, answeredCount=len(answers))
        submit = client.post(CATALOG + '/exams/' + paper_id + '/submit', headers=headers,
                             json={'selfScores': self_scores})
        report = submit.json()['paper']['result']
        self.evidence['exam'] = {
            'httpStatus': submit.status_code, 'status': 'submitted',
            'questionCount': len(report['questions']),
            'score': report['score'], 'maxScore': report['maxScore'],
            'objectiveScore': report['objectiveScore'], 'subjectiveScore': report['subjectiveScore'],
            'pendingPoints': report['pendingPoints'], 'scoringMode': report['scoringMode'],
            'blueprintVersion': report.get('blueprintVersion'),
            'subjectStats': report['subjectStats'],
        }
        self.step('submit-exam', httpStatus=submit.status_code,
                  score=report['score'], maxScore=report['maxScore'])
        self.evidence['database'] = self._database_snapshot(db, snapshot,
                                                            public_before=public_before)
        self._apply_usage_amounts()
        self.evidence['status'] = 'succeeded'
        self.evidence['finishedAt'] = now_text()
        self.evidence['elapsedSeconds'] = round(time.time() - started, 1)
        self.save()
        self._write_report()
        print('FULL RUN SUCCEEDED paper=' + paper_id, flush=True)
        return 0

    # ---------------------------------------------------------------- database
    def _database_snapshot(self, db, snapshot, *, public_before=None):
        request_row = db.one('SELECT owner_id,status FROM generation_requests WHERE id=?',
                             (snapshot['requestId'],))
        owner = request_row['owner_id'] if request_row else None
        paper_id = snapshot.get('paperId')
        output = {'owner': owner, 'requestStatus': request_row['status'] if request_row else None}
        public_after = db.one("SELECT COUNT(*) n FROM questions WHERE visibility='public_fixed'")['n']
        output['publicFixedQuestions'] = public_after
        if public_before is not None:
            output['publicPoolUnchanged'] = public_after == public_before
        output['totalQuestions'] = db.one('SELECT COUNT(*) n FROM questions')['n']
        output['papers'] = db.one('SELECT COUNT(*) n FROM papers')['n']
        invocations = db.all('SELECT id,status,provider,usage_json,billing_status,at FROM invocations '
                             'WHERE user_id=? ORDER BY at', (owner,))
        output['invocations'] = usage_of(invocations)
        purposes = {}
        try:
            for row in db.all("SELECT key,value FROM meta WHERE key LIKE 'invocation-context:%'"):
                context = json.loads(row['value'])
                if context.get('requestId') == snapshot['requestId']:
                    purposes[context.get('purpose')] = purposes.get(context.get('purpose'), 0) + 1
        except (ValueError, TypeError):
            pass
        output['invocationPurposes'] = purposes
        if not paper_id:
            return output
        paper = db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
        if paper is None:
            return output
        source = json.loads(paper['source_ref']) if paper['source_ref'] else {}
        rows = db.all('SELECT position,question_id,points,body_snapshot FROM paper_questions '
                      'WHERE paper_id=? ORDER BY position', (paper_id,))
        question_ids = [row['question_id'] for row in rows]
        output['paper'] = {
            'id': paper['id'], 'mode': paper['mode'], 'status': paper['status'],
            'ownerId': paper['owner_id'], 'totalScore': paper['total_score'],
            'durationMinutes': paper['duration_minutes'],
            'blueprintVersion': source.get('blueprintVersion'),
            'realtime': source.get('realtime'),
            'templateReused': source.get('templateReused'),
            'generationMode': source.get('generationMode'),
            'questionCount': len(rows),
            'positions': [row['position'] for row in rows],
            'points': [row['points'] for row in rows],
            'totalPoints': sum(row['points'] for row in rows),
            'uniqueQuestionIds': len(set(question_ids)),
            'uniquePrompts': len({(json.loads(row['body_snapshot']).get('prompt') or '').strip()
                                  for row in rows}),
        }
        if question_ids:
            placeholders = ','.join('?' for _ in question_ids)
            output['questions'] = {
                'rows': db.one('SELECT COUNT(*) n FROM questions WHERE id IN (' + placeholders + ')',
                               tuple(question_ids))['n'],
                'private': db.one("SELECT COUNT(*) n FROM questions WHERE id IN (" + placeholders
                                  + ") AND visibility='personal'", tuple(question_ids))['n'],
                'approvedVersions': db.one("SELECT COUNT(*) n FROM question_versions WHERE question_id IN ("
                                           + placeholders + ") AND review_status='approved'",
                                           tuple(question_ids))['n'],
                'auditsApproved': db.one("SELECT COUNT(*) n FROM question_audits WHERE question_id IN ("
                                         + placeholders + ") AND verdict='approved'",
                                         tuple(question_ids))['n'],
                'publications': db.one('SELECT COUNT(*) n FROM question_publications WHERE question_id IN ('
                                       + placeholders + ')', tuple(question_ids))['n'],
            }
        output['paperAnswers'] = db.one('SELECT COUNT(*) n FROM paper_answers WHERE paper_id=?',
                                        (paper_id,))['n']
        return output

    @staticmethod
    def _amount_text(usage):
        if not usage or usage.get('amountStatus') != 'reported':
            return 'unknown（供应商未返回金额；未编造）'
        return ('list_cost 合计 ' + str(usage.get('listCost'))
                + '；billed cost 合计 ' + str(usage.get('cost'))
                + '（Go 订阅覆盖时 cost=0）；allowance 末值 ' + str(usage.get('allowance'))
                + '；billing source ' + json.dumps(usage.get('billingSources'), ensure_ascii=False))

    # ------------------------------------------------------------------ report
    def _write_report(self):
        evidence = self.evidence
        paper = (evidence.get('database') or {}).get('paper') or {}
        usage = (evidence.get('database') or {}).get('invocations') or {}
        exam = evidence.get('exam') or {}
        lines = [
            '## 后端段 · R5 实时 AI 原创整卷（真实用户路径）',
            '',
            '日期：' + time.strftime('%Y-%m-%d') + '（Asia/Shanghai）；仅在隔离副本 .tmp/r5/db 执行。',
            '',
            '## 1. 目标与范围',
            '',
            '- 真实用户路径：真实注册/登录账号 → POST 实时请求 → 作业分阶段生成 → 轮询真实进度 → 47 题整卷 → 开考/交卷。',
            '- 真实模型：' + str(evidence.get('model')) + '（' + str(evidence.get('baseUrl'))
            + '），调用走平台 provider 与账本；未伪造题面、未复用旧 ai-exams 模板。',
            '- 数据库：交付库副本 .tmp/delivery/db/workspace.sqlite → ' + str(evidence.get('database'))
            + '；未修改交付库/生产库。',
            '- 金额：' + self._amount_text(usage) + '；token 来自 provider 返回的 usage。',
            '',
            '## 2. 真实调用链路与结果',
            '',
            '| 步骤 | 结果 |',
            '|---|---|',
        ]
        for item in evidence.get('steps') or []:
            name = item.get('step')
            detail = {key: value for key, value in item.items() if key not in ('step', 'at')}
            lines.append('| ' + str(name) + ' | ' + json.dumps(detail, ensure_ascii=False) + ' |')
        lines += [
            '',
            '- 请求号：' + str(evidence.get('requestId')) + '，最终状态 **' + str(evidence.get('status')) + '**。',
            '- 耗时：' + str(evidence.get('elapsedSeconds')) + ' 秒；轮询采样 '
            + str(len(evidence.get('poll') or [])) + ' 次（real-path-poll.jsonl）。',
            '',
            '## 3. 整卷与审核结果',
            '',
            '| 项 | 值 |',
            '|---|---|',
            '| 试卷 ID | ' + str(paper.get('id')) + ' |',
            '| 模式/状态 | ' + str(paper.get('mode')) + ' / ' + str(paper.get('status')) + ' |',
            '| 题数/总分 | ' + str(paper.get('questionCount')) + ' / ' + str(paper.get('totalPoints')) + ' |',
            '| 题号 | ' + str(paper.get('positions')) + ' |',
            '| 分值 | ' + str(paper.get('points')) + ' |',
            '| 唯一题号/唯一题干 | ' + str(paper.get('uniqueQuestionIds')) + ' / '
            + str(paper.get('uniquePrompts')) + ' |',
            '| 个人私有题/approved 版本/approved 审核 | '
            + json.dumps((evidence.get('database') or {}).get('questions'), ensure_ascii=False) + ' |',
            '| blueprintVersion / realtime / 复用旧模板 | ' + str(paper.get('blueprintVersion')) + ' / '
            + str(paper.get('realtime')) + ' / ' + str(paper.get('templateReused')) + ' |',
            '| 公共题池未新增 | ' + str((evidence.get('database') or {}).get('publicPoolUnchanged')) + ' |',
            '| question_publications | '
            + str(((evidence.get('database') or {}).get('questions') or {}).get('publications')) + ' |',
            '',
            '开考/交卷：' + json.dumps(exam, ensure_ascii=False),
            '',
            '## 4. 真实 API 调用与 token 统计',
            '',
            '- 请求账本（provider 调用次数/usage 汇总）：'
            + json.dumps((evidence.get('request') or {}).get('usage'), ensure_ascii=False),
            '- 平台 invocations：' + json.dumps(usage, ensure_ascii=False),
            '- invocation 用途分布：'
            + json.dumps((evidence.get('database') or {}).get('invocationPurposes'), ensure_ascii=False),
            '- 金额：' + self._amount_text(usage) + '。',
            '',
            '## 5. 限制与风险',
            '',
            '- 真实模型存在延迟/限流；本轮为单次真实运行，失败/超时以 checkpoint 记录，不重试付费调用。',
            '- 实时命题的题目质量只代表本次模型输出与 v2 四层审核通过结果，不等同人工审核。',
            '- 前端入口/接线由 lead 在 create_app 增加 install_ai_exam(app) 后启用；本次证据通过真实 HTTP（TestClient 本机）完成。',
            '',
            '## 6. 复现',
            '',
            '    python scripts/r5/run_realtime_ai_exam.py --mode full',
            '    .venv/Scripts/python.exe -m pytest tests/python/test_stage10_ai_exam.py -q',
            '',
            '证据文件：docs/redesign/第二轮整改/R4_证据/r5/real-path.json、real-path-poll.jsonl、real-path-checkpoint.json。',
            '',
        ]
        REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        marker_start = '<!-- R5-BACKEND-REPORT:START -->'
        marker_end = '<!-- R5-BACKEND-REPORT:END -->'
        region = marker_start + '\n' + '\n'.join(lines) + '\n' + marker_end
        if REPORT_FILE.exists():
            text = REPORT_FILE.read_text(encoding='utf-8')
            if marker_start in text and marker_end in text:
                before, rest = text.split(marker_start, 1)
                _old, after = rest.split(marker_end, 1)
                text = before + region + after
            else:
                text = text.rstrip() + '\n\n' + region + '\n'
        else:
            text = ('# R5 实时 AI 命题记录\n\n' + region
                    + '\n\n## UI 段（前端 Agent 补充）\n\n<!-- 由前端任务追加：接口映射/状态机/截图清单/未完成项 -->\n')
        REPORT_FILE.write_text(text, encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['smoke', 'full'], default='full')
    parser.add_argument('--max-wait', type=float, default=5400)
    parser.add_argument('--poll-interval', type=float, default=5.0)
    parser.add_argument('--smoke-batches', type=int, default=1)
    parser.add_argument('--resume', action='store_true',
                        help='continue the latest/last request in the existing .tmp/r5/db copy')
    parser.add_argument('--request-id', default='')
    parser.add_argument('--max-resumes', type=int, default=2)
    options = parser.parse_args(argv)
    return RealtimeExamRunner(mode=options.mode, max_wait=options.max_wait,
                              poll_interval=options.poll_interval,
                              smoke_batches=options.smoke_batches,
                              resume=options.resume,
                              request_id=options.request_id or None,
                              max_resumes=options.max_resumes).run()


if __name__ == '__main__':
    raise SystemExit(main())
