"""R5 pregenerated AI original exam papers (real API, per-paper checkpoint).

Task-22: five AI-original 408 papers (47 slots / 150 points, v2 per-question audit,
whole-paper validation) are pre-generated through the REAL user path:

    POST /exams/ai/requests -> real owner-scoped request -> real JobQueue segments
    -> real provider (OpenCode Go deepseek-v4.1-flash) -> per-question v2 audit
    -> atomic assembly of the owner-private ai_original paper.

All runs use an isolated database copy (.tmp/r5-pregenerated/db copied once from
.tmp/delivery/db) so the delivery database and production data are never modified.
Each paper is an independent invocation with its own checkpoint
(.tmp/r5-pregenerated/checkpoints/paper-NN.json) and its own evidence JSON
(docs/redesign/第二轮整改/R4_证据/r5/pregenerated/paper-NN.json).

Guards (a run stops and saves its checkpoint instead of silently paying again):
  * one paper generation exceeding --max-wait seconds (default 3600 = 60 min) is
    cancelled through the real cancel API and recorded as a timeout;
  * provider/allowance blockers (AI_UNAVAILABLE covers HTTP 402 / insufficient
    allowance, AI_TIMEOUT, auth) stop the whole run immediately;
  * --max-consecutive-failures (default 2) audit failures stop the run;
  * --max-total-seconds caps the whole invocation.
No paper is fabricated: a request that is not succeeded produces no paper and is
recorded truthfully with its error code/reason/positions.

Usage:
  python scripts/r5/pregenerate_papers.py --preflight
  python scripts/r5/pregenerate_papers.py --papers 1 --max-wait 3600
  python scripts/r5/pregenerate_papers.py --papers 2,3
  python scripts/r5/pregenerate_papers.py --status
  python scripts/r5/pregenerate_papers.py --report-only
  python scripts/r5/pregenerate_papers.py --papers 1 --exam-only

Resume semantics: the manifest (.tmp/r5-pregenerated/manifest.json) records every
request per paper. A later invocation with the same --papers resumes a non-succeeded
request from its persisted approved drafts by queueing the next real job segment
(approved slots are never paid twice); a failed request whose slots exhausted the
per-slot retry limit is NOT resumable by design (the backend publishes no partial
paper) and needs --retry-failed, which opens a new paid attempt.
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
from backend.xueya.catalog_ai_exam import RETRY_LIMIT, TOTAL_QUESTIONS, TOTAL_SCORE
from backend.xueya.common import AppError
from backend.xueya.config import load_config

DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
WORK_DIR = ROOT / '.tmp' / 'r5-pregenerated'
DB_DIR = WORK_DIR / 'db'
DB_PATH = DB_DIR / 'workspace.sqlite'
MANIFEST_PATH = WORK_DIR / 'manifest.json'
CHECKPOINT_DIR = WORK_DIR / 'checkpoints'
EVIDENCE_DIR = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r5' / 'pregenerated'
REPORT_PATH = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R5_预生成五套卷记录.md'
CATALOG = '/api/learning/space/catalog'
TARGET_PAPERS = 5
ACCOUNT_USERNAME = 'r5-pregenerated'
ACCOUNT_PASSWORD = 'R5Pregen2026a'
TERMINAL = ('succeeded', 'failed', 'cancelled')
JOB_TERMINAL = ('succeeded', 'failed', 'cancelled', 'unknown')
PROVIDER_BLOCK_CODES = frozenset((
    'AI_UNAVAILABLE', 'AI_TIMEOUT', 'AI_CONNECTION_FAILED', 'AI_INVALID_BASE_URL',
    'AI_AUTH_REQUIRED', 'AI_QUOTA_EXCEEDED', 'AI_RATE_LIMITED', 'AI_CANCELLED',
))
EXPECTED_SUBJECT_SCORES = {'数据结构': 45, '计算机组成原理': 45, '操作系统': 35, '计算机网络': 25}
EXPECTED_COMPREHENSIVE_POINTS = [13, 10, 10, 13, 8, 7, 9]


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


def append_jsonl(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(value, ensure_ascii=False) + '\n')


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value != value or value in (float('inf'), float('-inf')):
        return None
    return value


def usage_of_rows(rows):
    prompt = completion = 0
    statuses = {}
    list_cost = usage_cost = 0.0
    allowance = None
    billing_sources = set()
    reported_calls = 0
    for row in rows:
        statuses[row['status']] = statuses.get(row['status'], 0) + 1
        usage = json.loads(row['usage_json']) if row['usage_json'] else None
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
            'allowanceLast': allowance, 'billingSources': sorted(billing_sources),
            'billingStatus': 'reported' if has_amount else 'not_reported'}


def request_usage(request):
    usage = (request or {}).get('usage') or {}
    return {'modelCalls': usage.get('modelCalls'),
            'completedCalls': usage.get('completedCalls'),
            'failedCalls': usage.get('failedCalls'),
            'promptTokens': usage.get('promptTokens'),
            'completionTokens': usage.get('completionTokens'),
            'totalTokens': usage.get('totalTokens'),
            'amount': usage.get('amount'),
            'amountStatus': usage.get('amountStatus') or 'unknown',
            'listCost': usage.get('listCost'), 'cost': usage.get('cost'),
            'allowanceLast': usage.get('allowance'),
            'billingSource': usage.get('billingSource'),
            'completedQuestions': usage.get('completedQuestions'),
            'purposeCounts': usage.get('purposeCounts') or {}}


def copy_database(fresh=False):
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists() and not fresh:
        return 'reused'
    for suffix in ('-wal', '-shm'):
        side = Path(str(DB_PATH) + suffix)
        if side.exists():
            side.unlink()
    if DB_PATH.exists():
        DB_PATH.unlink()
    if not DELIVERY_DB.exists():
        raise SystemExit('delivery database missing: ' + str(DELIVERY_DB))
    source = sqlite3.connect(str(DELIVERY_DB))
    destination = sqlite3.connect(str(DB_PATH))
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return 'created'


def db_open():
    connection = sqlite3.connect(str(DB_PATH), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA busy_timeout=15000')
    return connection


def one(connection, sql, params=()):
    row = connection.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def all_rows(connection, sql, params=()):
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def expected_slot_map():
    from backend.xueya.catalog_exam import expected_slots
    return {int(slot['position']): slot for slot in expected_slots()}


class PaperRun:
    """One invocation: pre-generate the requested papers sequentially (real API)."""

    def __init__(self, args):
        self.args = args
        self.manifest = read_json(MANIFEST_PATH) or {'papers': {}, 'createdAt': now_text()}
        self.manifest.setdefault('papers', {})
        if not self.manifest.get('runTag'):
            self.manifest['runTag'] = 'r5-pre-' + time.strftime('%Y%m%d')
        self.run_tag = self.manifest['runTag']
        self.started = time.time()
        self.evidence = {
            'task': 'task-22 R5 五套 AI 原创预生成卷',
            'runTag': self.run_tag,
            'startedAt': now_text(),
            'database': str(DB_PATH),
            'deliveryDatabase': str(DELIVERY_DB),
            'requestedPapers': list(self.args.papers),
            'paperResults': [],
            'consecutiveFailures': 0,
            'stoppedBy': None,
            'status': 'running',
        }
        self.client = None
        self.headers = {}
        self.owner = None
        self.service = None
        self.platform = None
        self.failures_in_a_row = 0

    # ---------------------------------------------------------------- manifest
    def save_manifest(self):
        self.manifest['updatedAt'] = now_text()
        self.manifest['database'] = str(DB_PATH)
        self.manifest['deliveryDatabase'] = str(DELIVERY_DB)
        self.manifest['model'] = self.evidence.get('model')
        write_json(MANIFEST_PATH, self.manifest)

    def attempts(self, index):
        return (self.manifest['papers'].get(str(index)) or {}).get('attempts') or []

    def last_attempt(self, index):
        attempts = self.attempts(index)
        return attempts[-1] if attempts else None

    def record_attempt(self, index, attempt):
        entry = self.manifest['papers'].setdefault(str(index),
                                                   {'paperIndex': index, 'attempts': []})
        attempts = entry.setdefault('attempts', [])
        for position, existing in enumerate(attempts):
            if existing.get('attempt') == attempt.get('attempt'):
                attempts[position] = attempt
                break
        else:
            attempts.append(attempt)
        self.save_manifest()

    # ------------------------------------------------------------------- setup
    def preflight(self):
        database_action = copy_database(fresh=self.args.fresh)
        config = dataclasses.replace(load_config(), data_dir=DB_DIR, catalog_enabled=True)
        if not config.api_key:
            print('BLOCKED: api_key missing, real API not configured')
            return 5
        app = create_app(config, start_jobs=True)
        with TestClient(app, base_url='http://127.0.0.1') as client:
            db = app.state.platform.db
            if not schema_ready(db):
                apply_schema(db)
            username, token, owner = self._ensure_account(client)
            info = {
                'database': str(DB_PATH), 'databaseAction': database_action,
                'catalogSchemaReady': schema_ready(db), 'model': config.model,
                'baseUrl': config.base_url, 'account': username, 'owner': owner,
                'papersOnDisk': glob_papers(),
                'existingRequests': one(db, 'SELECT COUNT(*) n FROM generation_requests')['n'],
                'existingAiPapers': one(db, "SELECT COUNT(*) n FROM papers "
                                           "WHERE mode='ai_original'")['n'],
                'manifestPapers': {key: {'attempts': len(value.get('attempts') or []),
                                         'lastStatus': ((value.get('attempts') or [{}])[-1] or {}).get('status')}
                                   for key, value in self.manifest['papers'].items()},
                'targetPapers': TARGET_PAPERS,
            }
            print(json.dumps(info, ensure_ascii=False, indent=2), flush=True)
        return 0

    def _ensure_account(self, client):
        """Register the dedicated batch account once; every later run logs in."""
        register = client.post('/api/account/register',
                               json={'username': ACCOUNT_USERNAME,
                                     'password': ACCOUNT_PASSWORD,
                                     'confirmPassword': ACCOUNT_PASSWORD})
        login = client.post('/api/account/login',
                            json={'username': ACCOUNT_USERNAME,
                                  'password': ACCOUNT_PASSWORD})
        if login.status_code != 200:
            detail = {'registerStatus': register.status_code,
                      'registerBody': register.text[:400],
                      'loginStatus': login.status_code,
                      'loginBody': login.text[:400]}
            raise SystemExit('account login failed: ' + json.dumps(detail, ensure_ascii=False))
        token = client.get('/api/platform/bootstrap').json().get('token')
        if not token:
            raise SystemExit('local token unavailable from /api/platform/bootstrap')
        status = client.get('/api/account/status', headers={'X-Xueya-Token': token}).json()
        owner = status.get('dataOwner')
        if not owner:
            raise SystemExit('account owner unavailable from /api/account/status')
        return ACCOUNT_USERNAME, token, owner

    # --------------------------------------------------------------------- run
    def run(self):
        try:
            return self._run()
        except Exception as error:  # evidence must survive any failure, never fabricate
            self.evidence['status'] = 'exception'
            self.evidence['error'] = {'type': type(error).__name__,
                                      'message': str(error)[:800],
                                      'traceback': traceback.format_exc()[-4000:]}
            write_json(WORK_DIR / ('run-' + time.strftime('%Y%m%d-%H%M%S') + '.json'),
                       self.evidence)
            print('EXCEPTION ' + type(error).__name__ + ': ' + str(error)[:600], flush=True)
            try:
                self.write_report()
            except Exception:
                pass
            return 1
        finally:
            self.save_manifest()

    def _run(self):
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
        database_action = copy_database(fresh=self.args.fresh)
        config = dataclasses.replace(load_config(), data_dir=DB_DIR, catalog_enabled=True)
        self.evidence.update({'databaseAction': database_action, 'model': config.model,
                              'baseUrl': config.base_url,
                              'budgets': {'runModelCalls': config.run_model_calls,
                                          'runOutputTokens': config.run_output_tokens,
                                          'runTimeoutSeconds': config.run_timeout,
                                          'maxOutputTokens': config.max_output_tokens}})
        if not config.api_key:
            self.evidence['status'] = 'blocked'
            self.evidence['error'] = {'type': 'NoApiKey',
                                      'message': 'api_key 未配置，真实路径未执行'}
            self._save_run()
            self.write_report()
            print('BLOCKED: api_key missing; real path was not executed', flush=True)
            return 5
        print('database=' + str(DB_PATH) + ' (' + database_action + ') model=' + config.model,
              flush=True)
        app = create_app(config, start_jobs=True)
        with TestClient(app, base_url='http://127.0.0.1') as client:
            db = app.state.platform.db
            if not schema_ready(db):
                apply_schema(db)
            service = getattr(app.state, 'catalog_ai_exam', None)
            if service is None:
                from backend.xueya.catalog_ai_exam import install_ai_exam
                service = install_ai_exam(app)
            self.service = service
            self.platform = app.state.platform
            username, token, owner = self._ensure_account(client)
            self.client = client
            self.headers = {'X-Xueya-Token': token}
            self.owner = owner
            self.evidence.update({'account': username, 'owner': owner,
                                  'catalogSchemaReady': schema_ready(db)})
            print('account=' + username + ' owner=' + str(owner), flush=True)
            code = self._run_papers()
            self.evidence['finishedAt'] = now_text()
            self.evidence['elapsedSeconds'] = round(time.time() - self.started, 1)
            self.evidence['usageTotals'] = self._usage_totals()
            self._save_run()
            self.write_report()
            return code

    def _save_run(self):
        write_json(EVIDENCE_DIR / ('run-' + self.run_tag + '.json'), self.evidence)
        write_json(WORK_DIR / 'last-run.json', self.evidence)

    def _usage_totals(self):
        """Sum every real attempt recorded in the manifest (retries included)."""
        totals = {'modelCalls': 0, 'promptTokens': 0, 'completionTokens': 0,
                  'totalTokens': 0, 'listCost': 0.0, 'cost': 0.0,
                  'allowanceLast': None, 'papers': 0, 'attempts': 0,
                  'requests': 0, 'amountStatus': 'unknown'}
        papers_with_calls = set()
        for index in range(1, TARGET_PAPERS + 1):
            for entry in self.attempts(index):
                totals['attempts'] += 1
                usage = entry.get('usage') or {}
                if not usage.get('modelCalls'):
                    continue
                totals['requests'] += 1
                papers_with_calls.add(index)
                totals['modelCalls'] += int(usage.get('modelCalls') or 0)
                totals['promptTokens'] += int(usage.get('promptTokens') or 0)
                totals['completionTokens'] += int(usage.get('completionTokens') or 0)
                totals['totalTokens'] += int(usage.get('totalTokens') or 0)
                if usage.get('listCost') is not None:
                    totals['listCost'] = round(totals['listCost'] + float(usage['listCost']), 12)
                    totals['amountStatus'] = 'reported'
                if usage.get('cost') is not None:
                    totals['cost'] = round(totals['cost'] + float(usage['cost']), 12)
                if usage.get('allowanceLast') is not None:
                    totals['allowanceLast'] = usage['allowanceLast']
        totals['papers'] = len(papers_with_calls)
        return totals

    def _run_papers(self):
        for index in self.args.papers:
            total_elapsed = time.time() - self.started
            if self.args.max_total_seconds and total_elapsed > self.args.max_total_seconds:
                self.evidence['stoppedBy'] = {'reason': 'max-total-seconds',
                                              'elapsedSeconds': round(total_elapsed, 1)}
                print('STOP: total time budget exhausted before paper %d' % index, flush=True)
                return 3
            code = self._run_one_paper(index)
            if code == 0:
                self.failures_in_a_row = 0
                continue
            if code == 4:  # provider/allowance blocker: never keep paying
                return 4
            if code == 3:  # single paper timeout: stop by default
                return 3
            self.failures_in_a_row += 1
            self.evidence['consecutiveFailures'] = self.failures_in_a_row
            if self.failures_in_a_row >= self.args.max_consecutive_failures:
                self.evidence['stoppedBy'] = {'reason': 'consecutive-failures',
                                              'failures': self.failures_in_a_row}
                print('STOP: %d consecutive paper failures' % self.failures_in_a_row,
                      flush=True)
                return 2
        return 0

    # ------------------------------------------------------------- paper state
    def _resolve(self, index):
        """Return (action, attempt_or_none): skip/resume/create/new-attempt/not-resumable."""
        last = self.last_attempt(index)
        if last is None:
            return 'create', None
        if last.get('status') == 'succeeded' and last.get('paperId'):
            return 'skip', last
        request_id = last.get('requestId')
        if request_id and not self.args.retry_failed:
            state = self._state_of(request_id)
            if state is not None:
                status = state.get('status')
                attempts = state.get('attempts') or {}
                exhausted = [position for position, value in attempts.items()
                             if int(value or 0) > RETRY_LIMIT]
                error = state.get('error') or {}
                if status == 'succeeded':
                    return 'skip', last
                if status in ('queued', 'running'):
                    return 'resume', last
                if status in ('failed', 'cancelled'):
                    if exhausted or error.get('code') == 'AI_EXAM_AUDIT_RETRY_EXHAUSTED':
                        return 'not-resumable', last
                    return 'resume', last
        if last.get('status') in TERMINAL and self.args.retry_failed:
            return 'new-attempt', last
        if last.get('status') in ('running', 'queued'):
            return 'resume', last
        return 'blocked', last

    def _run_one_paper(self, index):
        action, last = self._resolve(index)
        if action == 'skip':
            print('paper %d: already succeeded paperId=%s' % (index, last.get('paperId')),
                  flush=True)
            self.evidence['paperResults'].append({'paperIndex': index, 'action': 'skip',
                                                  'paperId': last.get('paperId'),
                                                  'requestId': last.get('requestId')})
            return 0
        if action == 'not-resumable':
            print('paper %d: previous attempt not resumable (slot retry exhausted); '
                  'use --retry-failed for a new paid attempt' % index, flush=True)
            self.evidence['paperResults'].append({'paperIndex': index,
                                                  'action': 'not-resumable',
                                                  'error': last.get('error')})
            return 2
        if action == 'blocked':
            print('paper %d: previous attempt blocked; use --retry-failed' % index, flush=True)
            self.evidence['paperResults'].append({'paperIndex': index, 'action': 'blocked',
                                                  'error': last.get('error')})
            return 2
        if action in ('create', 'new-attempt'):
            attempt_number = 1
            if last is not None:
                attempt_number = int(last.get('attempt') or 1) + 1
            if self.args.attempt:
                attempt_number = self.args.attempt
            operation_id = '%s-p%02d-a%d' % (self.run_tag, index, attempt_number)
            attempt = {'paperIndex': index, 'attempt': attempt_number,
                       'operationId': operation_id, 'createdAt': now_text(),
                       'status': 'queued', 'requestId': None, 'paperId': None}
            self.record_attempt(index, attempt)
            print('paper %d: create request %s' % (index, operation_id), flush=True)
            created = self.client.post(CATALOG + '/exams/ai/requests', headers=self.headers,
                                       json={'operationId': operation_id,
                                             'note': 'R5 预生成原创整卷 #%d（真实 API，逐题 v2 审核）' % index})
            if created.status_code != 200:
                blocked = ('AI_UNAVAILABLE' in created.text)
                attempt.update(status='create-failed',
                               error={'code': 'CREATE_REQUEST_FAILED',
                                      'reason': created.text[:600]})
                self.record_attempt(index, attempt)
                self._finish_paper(index, attempt, None, failure_code=4 if blocked else 2)
                return 4 if blocked else 2
            snapshot = created.json()['request']
            attempt.update(requestId=snapshot['requestId'], status=snapshot['status'],
                           stage=snapshot.get('stage'))
            self.record_attempt(index, attempt)
            request_id = snapshot['requestId']
        else:
            request_id = last['requestId']
            attempt = dict(last)
            attempt['resumedAt'] = now_text()
            state = self._state_of(request_id) or {}
            print('paper %d: resume request %s (segments=%s)' % (
                index, request_id, state.get('segments')), flush=True)
            try:
                self._resume_request(request_id)
            except AppError as error:
                attempt.update(status='resume-failed',
                               error={'code': error.code, 'reason': str(error)[:600]})
                self.record_attempt(index, attempt)
                self._finish_paper(index, attempt, None, failure_code=2)
                return 2
            attempt.update(status='running')
            self.record_attempt(index, attempt)
        return self._poll_and_finish(index, attempt, request_id)

    def _state_of(self, request_id):
        try:
            return self.service._load_state(self.owner, request_id)
        except AppError:
            return None

    def _resume_request(self, request_id):
        """Queue the next real segment of an existing request (drafts are reused)."""
        state = self._state_of(request_id)
        if state is None:
            raise AppError('AI_EXAM_REQUEST_NOT_FOUND')
        if state.get('status') == 'succeeded':
            return None
        job_id = state.get('jobId')
        if job_id:
            deadline = time.time() + 40
            while time.time() < deadline:
                job = self.platform.jobs.get(job_id, self.owner)
                if job is None or job.get('status') in JOB_TERMINAL:
                    break
                time.sleep(2.0)
        return self.service._submit_segment(self.owner, request_id,
                                            state.get('operationId'),
                                            int(state.get('segments') or 0) + 1)

    # ---------------------------------------------------------------- polling
    def _poll_and_finish(self, index, attempt, request_id):
        url = CATALOG + '/exams/ai/requests/' + request_id
        poll_path = EVIDENCE_DIR / ('paper-%02d-poll.jsonl' % index)
        checkpoint_path = CHECKPOINT_DIR / ('paper-%02d.json' % index)
        deadline = time.time() + self.args.max_wait
        snapshot = None
        polls = 0
        while True:
            if time.time() > deadline:
                return self._handle_timeout(index, attempt, request_id, url, snapshot)
            try:
                response = self.client.get(url, headers=self.headers)
            except Exception as error:
                append_jsonl(poll_path, {'at': now_text(), 'type': 'poll-error',
                                         'error': type(error).__name__ + ':' + str(error)[:200]})
                time.sleep(self.args.poll_interval)
                continue
            if response.status_code != 200:
                append_jsonl(poll_path, {'at': now_text(), 'type': 'poll-http-error',
                                         'httpStatus': response.status_code,
                                         'body': response.text[:300]})
                time.sleep(self.args.poll_interval)
                continue
            snapshot = response.json()['request']
            polls += 1
            run_elapsed = time.time() - self.started
            paper_elapsed = time.time() - self._attempt_started(attempt)
            progress = snapshot.get('progress') or {}
            usage = request_usage(snapshot)
            record = {'at': now_text(), 'runTag': self.run_tag, 'paperIndex': index,
                      'requestId': request_id,
                      'elapsedSeconds': round(paper_elapsed, 1),
                      'runElapsedSeconds': round(run_elapsed, 1),
                      'status': snapshot.get('status'), 'stage': snapshot.get('stage'),
                      'approved': progress.get('approved'),
                      'audited': progress.get('audited'),
                      'evaluations': progress.get('evaluations'),
                      'percent': progress.get('percent'),
                      'paperId': snapshot.get('paperId'),
                      'error': (snapshot.get('error') or {}).get('code')
                      if snapshot.get('error') else None,
                      'usage': usage}
            append_jsonl(poll_path, record)
            write_json(checkpoint_path,
                       {'updatedAt': now_text(), 'runTag': self.run_tag,
                        'paperIndex': index, 'attempt': attempt.get('attempt'),
                        'operationId': attempt.get('operationId'),
                        'requestId': request_id, 'polls': polls,
                        'elapsedSeconds': round(paper_elapsed, 1),
                        'snapshot': {'status': snapshot.get('status'),
                                     'stage': snapshot.get('stage'),
                                     'progress': progress,
                                     'paperId': snapshot.get('paperId'),
                                     'error': snapshot.get('error'),
                                     'usage': usage}})
            if polls == 1 or polls % 12 == 0 or snapshot.get('status') in TERMINAL:
                print(json.dumps({key: record[key] for key in
                                  ('at', 'paperIndex', 'status', 'stage', 'approved',
                                   'audited', 'paperId', 'error')},
                                 ensure_ascii=False), flush=True)
            status = snapshot.get('status')
            if status in TERMINAL:
                return self._finish_paper(index, attempt, snapshot, request_id=request_id)
            if self.args.max_total_seconds and run_elapsed > self.args.max_total_seconds:
                self.evidence['stoppedBy'] = {'reason': 'max-total-seconds',
                                              'seconds': round(run_elapsed, 1)}
                return self._cancel_request(index, attempt, request_id, url, snapshot, code=3)
            time.sleep(self.args.poll_interval)

    @staticmethod
    def _attempt_started(attempt):
        # A cross-device resume may happen hours after the original attempt was
        # created; prefer the latest resume timestamp so max-wait measures the
        # current segment, not wall time between machines.
        text = attempt.get('resumedAt') or attempt.get('createdAt') or now_text()
        try:
            return time.mktime(time.strptime(text[:19], '%Y-%m-%dT%H:%M:%S'))
        except ValueError:
            return time.time()

    def _cancel_request(self, index, attempt, request_id, url, snapshot, *, code):
        try:
            cancelled = self.client.post(url + '/cancel', headers=self.headers)
            if cancelled.status_code != 200:
                append_jsonl(EVIDENCE_DIR / ('paper-%02d-poll.jsonl' % index),
                             {'at': now_text(), 'type': 'cancel-http-error',
                              'httpStatus': cancelled.status_code,
                              'body': cancelled.text[:300]})
        except Exception as error:
            append_jsonl(EVIDENCE_DIR / ('paper-%02d-poll.jsonl' % index),
                         {'at': now_text(), 'type': 'cancel-error',
                          'error': type(error).__name__ + ':' + str(error)[:200]})
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                response = self.client.get(url, headers=self.headers)
                if response.status_code == 200:
                    snapshot = response.json()['request']
                    if snapshot.get('status') in TERMINAL:
                        break
            except Exception:
                pass
            time.sleep(2.0)
        attempt.update(status=(snapshot or {}).get('status') or 'cancel-requested',
                       cancelled=True, finishedAt=now_text())
        self.record_attempt(index, attempt)
        print('paper %d: cancelled request %s status=%s' % (
            index, request_id, (snapshot or {}).get('status')), flush=True)
        return code

    def _handle_timeout(self, index, attempt, request_id, url, snapshot):
        self.evidence['stoppedBy'] = {'reason': 'paper-timeout',
                                      'paperIndex': index,
                                      'maxWaitSeconds': self.args.max_wait}
        print('paper %d: TIMEOUT after %.0fs; cancelling and saving checkpoint'
              % (index, self.args.max_wait), flush=True)
        code = self._cancel_request(index, attempt, request_id, url, snapshot, code=3)
        attempt.update(error={'code': 'PAPER_TIMEOUT',
                              'reason': '单套超过 %ss 上限，已通过真实 cancel 接口停止，未发布部分卷'
                                        % int(self.args.max_wait)})
        self.record_attempt(index, attempt)
        write_json(CHECKPOINT_DIR / ('paper-%02d.json' % index),
                   {'updatedAt': now_text(), 'paperIndex': index,
                    'requestId': request_id, 'status': 'timeout',
                    'maxWaitSeconds': self.args.max_wait,
                    'lastSnapshot': snapshot})
        return code

    # ---------------------------------------------------------------- finishing
    def _finish_paper(self, index, attempt, snapshot, request_id=None, failure_code=None):
        if failure_code is not None:  # create/resume failure path
            attempt['finishedAt'] = now_text()
            self.record_attempt(index, attempt)
            self.evidence['paperResults'].append({'paperIndex': index,
                                                  'action': attempt.get('status'),
                                                  'error': attempt.get('error')})
            try:
                self.write_report()
            except Exception:
                pass
            return failure_code
        request_id = request_id or attempt.get('requestId')
        status = snapshot.get('status')
        usage = request_usage(snapshot)
        attempt.update(status=status, paperId=snapshot.get('paperId'),
                       finishedAt=now_text(),
                       elapsedSeconds=round(time.time() - self._attempt_started(attempt), 1),
                       usage=usage, error=snapshot.get('error'))
        evidence = {'task': 'task-22 R5 五套 AI 原创预生成卷',
                    'paperIndex': index, 'attempt': attempt.get('attempt'),
                    'runTag': self.run_tag, 'operationId': attempt.get('operationId'),
                    'requestId': request_id, 'paperId': snapshot.get('paperId'),
                    'status': status,
                    'startedAt': attempt.get('createdAt'), 'finishedAt': now_text(),
                    'elapsedSeconds': attempt.get('elapsedSeconds'),
                    'database': str(DB_PATH), 'deliveryDatabase': str(DELIVERY_DB),
                    'model': self.evidence.get('model'),
                    'baseUrl': self.evidence.get('baseUrl'),
                    'owner': self.owner, 'request': snapshot, 'usage': usage,
                    'error': snapshot.get('error'), 'checks': None,
                    'paper': None, 'exam': None}
        if status == 'succeeded':
            code = self._validate_success(index, attempt, snapshot, evidence)
        elif self._is_provider_block(snapshot.get('error')):
            code = 4
            self.evidence['stoppedBy'] = {'reason': 'provider-blocker',
                                          'paperIndex': index,
                                          'error': snapshot.get('error')}
            print('paper %d: PROVIDER BLOCKER %s' % (index, snapshot.get('error')),
                  flush=True)
        else:
            code = 2
        attempt['evidence'] = str(EVIDENCE_DIR / ('paper-%02d.json' % index))
        attempt['checks'] = evidence.get('checks')
        self.record_attempt(index, attempt)
        write_json(EVIDENCE_DIR / ('paper-%02d.json' % index), evidence)
        self.evidence['paperResults'].append({'paperIndex': index, 'status': status,
                                              'requestId': request_id,
                                              'paperId': snapshot.get('paperId'),
                                              'checks': evidence.get('checks'),
                                              'error': snapshot.get('error')})
        try:
            self.write_report()
        except Exception:
            pass
        return code

    @staticmethod
    def _is_provider_block(error):
        if not isinstance(error, dict):
            return False
        code = str(error.get('code') or '')
        reason = str(error.get('reason') or '').lower()
        if code in PROVIDER_BLOCK_CODES:
            return True
        for marker in ('insufficient', 'allowance', 'quota', '402', 'rate limit',
                       'unauthorized', 'invalid api key'):
            if marker in reason:
                return True
        return False

    def _validate_success(self, index, attempt, snapshot, evidence):
        paper_id = snapshot.get('paperId')
        result = self._http_paper(paper_id)
        evidence['paper'] = result.get('paper')
        if result.get('error'):
            evidence['checks'] = {'passed': False,
                                  'failures': ['http-paper-read: ' + result['error']]}
            return 2
        connection = db_open()
        try:
            database = self._db_snapshot(connection, paper_id,
                                         snapshot.get('requestId'), self.owner)
        finally:
            connection.close()
        evidence['db'] = database
        checks = self._paper_checks(database, self.owner, snapshot)
        evidence['checks'] = checks
        if self.args.exam_check:
            evidence['exam'] = self._exam_check(paper_id, index)
        print('paper %d: SUCCEEDED paperId=%s checks=%s' % (
            index, paper_id,
            'passed' if checks.get('passed')
            else ('failed:' + ','.join(checks.get('failures') or []))), flush=True)
        return 0 if checks.get('passed') else 2

    # ------------------------------------------------------------------ checks
    def _http_paper(self, paper_id):
        try:
            response = self.client.get(CATALOG + '/exams/' + paper_id, headers=self.headers)
        except Exception as error:
            return {'error': type(error).__name__ + ':' + str(error)[:300]}
        if response.status_code != 200:
            return {'error': 'http-' + str(response.status_code) + ': ' + response.text[:300]}
        paper = response.json().get('paper') or {}
        questions = paper.get('questions') or []
        body = {
            'id': paper.get('id'), 'mode': paper.get('mode'),
            'status': paper.get('status'), 'questionCount': len(questions),
            'totalScore': paper.get('totalScore'),
            'durationMinutes': paper.get('durationMinutes'),
            'blueprintVersion': paper.get('blueprintVersion'),
            'subjectStats': paper.get('subjectStats'),
            'questions': [{'position': item.get('position'),
                           'questionId': item.get('questionId'),
                           'points': item.get('points')} for item in questions],
        }
        return {'paper': body}

    def _db_snapshot(self, connection, paper_id, request_id, owner):
        output = {}
        paper = one(connection, 'SELECT * FROM papers WHERE id=?', (paper_id,))
        if paper is None:
            return {'paperMissing': True, 'paperId': paper_id}
        source = json.loads(paper['source_ref']) if paper['source_ref'] else {}
        rows = all_rows(connection,
                        'SELECT position,question_id,points,body_snapshot '
                        'FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
        question_ids = [row['question_id'] for row in rows]
        subject_scores, prompts = {}, set()
        for row in rows:
            body = json.loads(row['body_snapshot']) if row['body_snapshot'] else {}
            subject = body.get('subject')
            subject_scores[subject] = subject_scores.get(subject, 0) + row['points']
            prompts.add((body.get('prompt') or '').strip())
        output['paper'] = {
            'id': paper['id'], 'blueprintId': paper['blueprint_id'],
            'mode': paper['mode'], 'status': paper['status'],
            'ownerId': paper['owner_id'], 'totalScore': paper['total_score'],
            'durationMinutes': paper['duration_minutes'],
            'createdAt': paper['created_at'],
            'blueprintVersion': source.get('blueprintVersion'),
            'realtime': source.get('realtime'),
            'templateReused': source.get('templateReused'),
            'generationMode': source.get('generationMode'),
            'auditVersion': source.get('auditVersion'),
            'rulesVersion': source.get('rulesVersion'),
            'sourceRequestId': source.get('requestId'),
            'sourceUsage': source.get('usage'),
            'slotCount': len(source.get('slots') or []),
            'questionCount': len(rows),
            'positions': [row['position'] for row in rows],
            'points': [row['points'] for row in rows],
            'totalPoints': sum(row['points'] for row in rows),
            'uniqueQuestionIds': len(set(question_ids)),
            'uniquePrompts': len(prompts),
            'subjectScores': subject_scores,
        }
        if question_ids:
            placeholders = ','.join('?' for _ in question_ids)
            params = tuple(question_ids)
            output['questions'] = {
                'rows': one(connection, 'SELECT COUNT(*) n FROM questions WHERE id IN ('
                            + placeholders + ')', params)['n'],
                'personal': one(connection, "SELECT COUNT(*) n FROM questions WHERE id IN ("
                                + placeholders + ") AND visibility='personal'", params)['n'],
                'ownerMatched': one(connection, 'SELECT COUNT(*) n FROM questions WHERE id IN ('
                                    + placeholders + ') AND owner_id=?',
                                    params + (owner,))['n'],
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
                                            "WHERE question_id IN (" + placeholders
                                            + ") AND verdict='approved' AND "
                                            "failure_reasons_json NOT IN ('[]','')", params)['n'],
                'reviewsApprovedV2': one(connection, "SELECT COUNT(*) n FROM question_reviews "
                                          "WHERE question_id IN (" + placeholders
                                          + ") AND result='approved-v2'", params)['n'],
                'publications': one(connection, 'SELECT COUNT(*) n FROM question_publications '
                                    'WHERE question_id IN (' + placeholders + ')', params)['n'],
            }
        output['paperAnswers'] = one(connection, 'SELECT COUNT(*) n FROM paper_answers '
                                    'WHERE paper_id=?', (paper_id,))['n']
        context_keys = []
        try:
            for row in all_rows(connection, "SELECT key,value FROM meta WHERE "
                                            "key LIKE 'invocation-context:%'"):
                try:
                    context = json.loads(row['value'])
                except ValueError:
                    continue
                if isinstance(context, dict) and context.get('requestId') == request_id:
                    context_keys.append(row['key'].split(':', 1)[1])
        except sqlite3.Error:
            pass
        invocations = []
        if context_keys:
            placeholders = ','.join('?' for _ in context_keys)
            invocations = all_rows(connection,
                                   'SELECT id,status,provider,usage_json,billing_status,at '
                                   'FROM invocations WHERE id IN (' + placeholders + ')',
                                   tuple(context_keys))
        output['invocations'] = usage_of_rows(invocations)
        purposes = {}
        for key in context_keys:
            row = one(connection, 'SELECT value FROM meta WHERE key=?',
                      ('invocation-context:' + key,))
            if row:
                try:
                    purpose = (json.loads(row['value']) or {}).get('purpose')
                except ValueError:
                    purpose = None
                if purpose:
                    purposes[purpose] = purposes.get(purpose, 0) + 1
        output['invocationPurposes'] = purposes
        request = one(connection, 'SELECT owner_id,status,request_json FROM generation_requests '
                                  'WHERE id=?', (request_id,))
        if request:
            state = json.loads(request['request_json'])
            output['request'] = {'ownerId': request['owner_id'],
                                 'status': request['status'],
                                 'segments': state.get('segments'),
                                 'attempts': state.get('attempts'),
                                 'rejections': state.get('rejections'),
                                 'stage': state.get('stage'),
                                 'blueprintVersion': (state.get('blueprint') or {}).get('version')}
        output['aiOriginalPapersInCopy'] = one(
            connection, "SELECT COUNT(*) n FROM papers WHERE mode='ai_original'")['n']
        return output

    def _paper_checks(self, database, owner, snapshot):
        failures = []
        expected = expected_slot_map()
        paper = database.get('paper') or {}
        questions = database.get('questions') or {}
        if database.get('paperMissing'):
            return {'passed': False, 'failures': ['paper row missing']}
        if paper.get('mode') != 'ai_original':
            failures.append('mode=' + str(paper.get('mode')))
        if paper.get('status') != 'ready':
            failures.append('paper-status=' + str(paper.get('status')))
        if paper.get('blueprintVersion') != 2:
            failures.append('blueprintVersion=' + str(paper.get('blueprintVersion')))
        if paper.get('realtime') is not True:
            failures.append('realtime-source-flag=' + str(paper.get('realtime')))
        if paper.get('templateReused') is not False:
            failures.append('templateReused=' + str(paper.get('templateReused')))
        if paper.get('generationMode') != 'realtime-ai-original':
            failures.append('generationMode=' + str(paper.get('generationMode')))
        if paper.get('sourceRequestId') != snapshot.get('requestId'):
            failures.append('source-request-mismatch')
        if paper.get('ownerId') != owner:
            failures.append('paper-owner-mismatch')
        if paper.get('questionCount') != TOTAL_QUESTIONS:
            failures.append('questionCount=' + str(paper.get('questionCount')))
        if paper.get('positions') != list(range(1, TOTAL_QUESTIONS + 1)):
            failures.append('positions-not-1..47')
        if paper.get('totalPoints') != TOTAL_SCORE:
            failures.append('totalPoints=' + str(paper.get('totalPoints')))
        if paper.get('totalScore') != TOTAL_SCORE:
            failures.append('totalScore=' + str(paper.get('totalScore')))
        if paper.get('uniqueQuestionIds') != TOTAL_QUESTIONS:
            failures.append('uniqueQuestionIds=' + str(paper.get('uniqueQuestionIds')))
        if paper.get('uniquePrompts') != TOTAL_QUESTIONS:
            failures.append('uniquePrompts=' + str(paper.get('uniquePrompts')))
        if paper.get('subjectScores') != EXPECTED_SUBJECT_SCORES:
            failures.append('subjectScores=' + json.dumps(paper.get('subjectScores'),
                                                          ensure_ascii=False))
        comprehensive_points = [expected[position]['points']
                                for position in range(41, TOTAL_QUESTIONS + 1)]
        if comprehensive_points != EXPECTED_COMPREHENSIVE_POINTS:
            failures.append('blueprint-comprehensive-points-mismatch')
        if questions.get('rows') != TOTAL_QUESTIONS:
            failures.append('questions-rows=' + str(questions.get('rows')))
        if questions.get('personal') != TOTAL_QUESTIONS:
            failures.append('personal=' + str(questions.get('personal')))
        if questions.get('ownerMatched') != TOTAL_QUESTIONS:
            failures.append('questions-owner=' + str(questions.get('ownerMatched')))
        if questions.get('approvedVersions') != TOTAL_QUESTIONS:
            failures.append('approvedVersions=' + str(questions.get('approvedVersions')))
        if questions.get('auditsApproved') != TOTAL_QUESTIONS:
            failures.append('auditsApproved=' + str(questions.get('auditsApproved')))
        if questions.get('auditFailureReasons'):
            failures.append('audit-failure-reasons=' + str(questions.get('auditFailureReasons')))
        if questions.get('publications'):
            failures.append('question_publications=' + str(questions.get('publications')))
        if database.get('paperAnswers') != TOTAL_QUESTIONS:
            failures.append('paperAnswers=' + str(database.get('paperAnswers')))
        progress = snapshot.get('progress') or {}
        if snapshot.get('status') != 'succeeded' or progress.get('approved') != TOTAL_QUESTIONS:
            failures.append('request-not-fully-approved')
        request_row = database.get('request') or {}
        if request_row.get('status') != 'succeeded':
            failures.append('generation-requests-status=' + str(request_row.get('status')))
        if request_row.get('ownerId') != owner:
            failures.append('request-owner-mismatch')
        return {'passed': not failures, 'failures': failures,
                'questionCount': paper.get('questionCount'),
                'totalPoints': paper.get('totalPoints'),
                'ownerPrivate': (paper.get('ownerId') == owner
                                 and questions.get('personal') == TOTAL_QUESTIONS
                                 and questions.get('ownerMatched') == TOTAL_QUESTIONS
                                 and questions.get('publications') == 0),
                'auditsApproved': questions.get('auditsApproved'),
                'approvedVersions': questions.get('approvedVersions'),
                'publicPoolUntouched': questions.get('publications') == 0,
                'accountOwner': owner}

    # -------------------------------------------------------------------- exam
    def _exam_check(self, paper_id, index):
        """Real open/answer/submit round-trip through the catalog exam API."""
        result = {'paperId': paper_id, 'checkedAt': now_text()}
        try:
            start = self.client.post(CATALOG + '/exams/' + paper_id + '/start',
                                     headers=self.headers)
            if start.status_code != 200:
                result['error'] = 'start-' + str(start.status_code) + ': ' + start.text[:300]
                return result
            running = start.json()['paper']
            result['start'] = {'httpStatus': start.status_code,
                               'status': running.get('status'),
                               'remainingSeconds': running.get('remainingSeconds')}
            answers, self_scores = {}, {}
            for item in running.get('questions') or []:
                body = item.get('body') or {}
                if body.get('type') == 'single':
                    answers[item['questionId']] = 0
                else:
                    answers[item['questionId']] = {
                        part['id']: 'R5 预生成卷验证作答-' + str(part['id'])
                        for part in (body.get('parts') or [])}
                    self_scores[item['questionId']] = item['points']
            save = self.client.post(CATALOG + '/exams/' + paper_id + '/answers',
                                    headers=self.headers, json={'answers': answers})
            result['saveAnswers'] = {'httpStatus': save.status_code,
                                     'answeredCount': len(answers)}
            submit = self.client.post(CATALOG + '/exams/' + paper_id + '/submit',
                                      headers=self.headers, json={'selfScores': self_scores})
            if submit.status_code != 200:
                result['error'] = 'submit-' + str(submit.status_code) + ': ' + submit.text[:300]
                return result
            report = submit.json()['paper']['result']
            result['submit'] = {'httpStatus': submit.status_code,
                                'questionCount': len(report.get('questions') or []),
                                'score': report.get('score'),
                                'maxScore': report.get('maxScore'),
                                'objectiveScore': report.get('objectiveScore'),
                                'subjectiveScore': report.get('subjectiveScore'),
                                'pendingPoints': report.get('pendingPoints'),
                                'scoringMode': report.get('scoringMode'),
                                'blueprintVersion': report.get('blueprintVersion'),
                                'subjectStats': report.get('subjectStats')}
            result['ok'] = True
        except Exception as error:
            result['error'] = type(error).__name__ + ':' + str(error)[:300]
        return result

    # ------------------------------------------------------------------ report
    def write_report(self):
        papers = []
        for index in range(1, TARGET_PAPERS + 1):
            evidence = read_json(EVIDENCE_DIR / ('paper-%02d.json' % index))
            last = self.last_attempt(index)
            papers.append({'index': index, 'evidence': evidence, 'last': last})
        completed = [item for item in papers
                     if (item['evidence'] or {}).get('status') == 'succeeded'
                     and ((item['evidence'] or {}).get('checks') or {}).get('passed')]
        lines = []
        add = lines.append
        add('# R5 预生成五套 AI 原创卷记录')
        add('')
        add('> 任务卡：task-22（R5 五套 AI 原创预生成卷）· 分支 remediation/r1-r6-20261213')
        add('> 未 git commit / 未切分支 / 未 push；未修改 backend/**、frontend/**、app.js、index.html、.env、')
        add('> 其他 Agent 证据与 .tmp/delivery。')
        add('> 生成脚本：scripts/r5/pregenerate_papers.py')
        add('> 证据目录：docs/redesign/第二轮整改/R4_证据/r5/pregenerated/')
        add('')
        add('## 0. 结论摘要（真实完成数）')
        add('')
        add('- 目标：5 套；真实完成并通过整卷校验：**%d 套**。' % len(completed))
        unfinished = [item['index'] for item in papers if item['index'] not in
                      [done['index'] for done in completed]]
        add('- 未完成套号：%s；失败/未开始原因逐套见第 3 节，未伪造任何完成。'
            % (', '.join(str(index) for index in unfinished) or '无'))
        last_run = read_json(WORK_DIR / 'last-run.json') or {}
        add('- 最近一次生成运行：status=%s；startedAt=%s；finishedAt=%s；stoppedBy=%s。'
            % (last_run.get('status'), last_run.get('startedAt'),
               last_run.get('finishedAt'),
               json.dumps(last_run.get('stoppedBy'), ensure_ascii=False)))
        add('')
        add('| 套号 | 尝试 | 状态 | operationId | requestId | paperId | 47题/150分 | 逐题审核 approved | owner 私有 | 用时(s) | 模型调用 | 总 token | list_cost | allowance(末次) |')
        add('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
        for item in papers:
            index = item['index']
            evidence = item['evidence'] or {}
            last = item['last'] or {}
            checks = evidence.get('checks') or {}
            usage = evidence.get('usage') or {}
            request = evidence.get('request') or {}
            status = evidence.get('status') or last.get('status') or '未开始'
            approved = checks.get('auditsApproved')
            if approved is None:
                approved = (request.get('progress') or {}).get('approved')
            add('| %d | %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
                index, len(self.attempts(index)), status,
                evidence.get('operationId') or last.get('operationId') or '-',
                evidence.get('requestId') or last.get('requestId') or '-',
                evidence.get('paperId') or request.get('paperId') or last.get('paperId') or '-',
                ('通过' if checks.get('passed') else '未通过') if checks else '-',
                ('%s/47' % approved) if approved is not None else '-',
                ('是' if checks.get('ownerPrivate') else '否') if checks else '-',
                evidence.get('elapsedSeconds') or last.get('elapsedSeconds') or '-',
                usage.get('modelCalls') or '-', usage.get('totalTokens') or '-',
                usage.get('listCost') if usage.get('listCost') is not None else '-',
                usage.get('allowanceLast') if usage.get('allowanceLast') is not None else '-'))
        add('')
        add('## 1. 任务与范围')
        add('')
        add('- 要求：用 R5 真实命题后端生成 AI 原创整卷，每套 47 题 / 150 分（40 道单选各 2 分')
        add('  + 综合题 41-47 题 13/10/10/13/8/7/9 分），逐题 v2 四层审核全部 approved，')
        add('  整卷校验通过，试卷为 owner 私有（visibility=personal，不进公共题池），并逐套记录')
        add('  paperId / 请求 id / 调用数 / token / list_cost / allowance。')
        add('- 真实路径：真实 load_config()（OpenCode Go %s）→ 真实注册/登录账号 → 真实 HTTP'
            % str(self.evidence.get('model') or 'deepseek-v4.1-flash'))
        add('  POST /api/learning/space/catalog/exams/ai/requests → 真实 JobQueue 分段作业 →')
        add('  真实模型逐题生成 + 结构/确定性/独立求解/语义教学四层审核 → 单事务组装整卷。')
        add('- 隔离：数据库为 .tmp/delivery/db/workspace.sqlite 的一次性副本')
        add('  .tmp/r5-pregenerated/db/workspace.sqlite；交付库、生产库、.tmp/delivery 均未被修改。')
        add('- 本脚本不调用 /ai-score，不复用旧 ai-exams 预生成模板（source_ref.templateReused=false），')
        add('  不写 question_publications。')
        add('')
        add('## 2. 预生成卷与实时命题的明确区别')
        add('')
        add('| 维度 | 实时 AI 原创卷（产品入口） | 本任务预生成卷（验收/演示用） |')
        add('|---|---|---|')
        add('| 触发方式 | 用户在 408 模拟考试页点击创建，本人账号 live 触发 | 验收脚本离线批量触发（scripts/r5/pregenerate_papers.py） |')
        add('| 生成流水线 | R5 后端 catalog_ai_exam（请求→JobQueue 分段→真实模型→v2 逐题审核→整卷组装） | 同一条真实流水线（同 API、同作业、同审核、同装配），未走 fake/离线模板 |')
        add('| 时长与交互 | 用户在页面等待/轮询，可取消 | 无人值守轮询到终态，每套独立 checkpoint，单套超时 60 分钟守卫 |')
        add('| 产物归属 | 触发账号 owner 私有 ai_original 试卷，出现在该账号试卷列表 | 同一 owner 私有语义，但保存在隔离 DB 副本，不回写交付库 |')
        add('| 数量与稳定性 | 每次 1 套，失败不发布部分卷 | 目标 5 套预先跑通；失败原因如实记录并可精确续跑 |')
        add('| 计费口径 | 真实 provider usage（list_cost/allowance/cost） | 同左，逐套记录并汇总，不虚构金额 |')
        add('')
        add('注意：后端把该流水线的 source_ref 标记为 realtime=true / generationMode=realtime-ai-original')
        add('（流水线本身即实时命题流水线），因此“预生成”在本任务中指的是触发方式与保存位置')
        add('（脚本离线批量触发 + 隔离副本留存），不是另一套离线模板引擎；题面/审核/装配完全同源。')
        add('')
        add('## 3. 每套真实结果与整卷校验')
        add('')
        for item in papers:
            index = item['index']
            evidence = item['evidence'] or {}
            last = item['last'] or {}
            add('### 第 %d 套' % index)
            add('')
            if not evidence:
                add('- 状态：未开始/无证据（manifest 最近一次：%s）。'
                    % (json.dumps(last, ensure_ascii=False)[:400] if last else '无'))
                add('')
                continue
            request = evidence.get('request') or {}
            checks = evidence.get('checks') or {}
            db = evidence.get('db') or {}
            paper = db.get('paper') or evidence.get('paper') or {}
            usage = evidence.get('usage') or {}
            add('- 状态：**%s**；请求号 `%s`；operationId `%s`。'
                % (evidence.get('status'), evidence.get('requestId'),
                   evidence.get('operationId')))
            if evidence.get('paperId') or request.get('paperId'):
                add('- paperId：`%s`。' % (evidence.get('paperId') or request.get('paperId')))
            add('- 用时：%s 秒；请求累计模型调用 %s 次（成功 %s / 失败 %s）。'
                % (evidence.get('elapsedSeconds'), usage.get('modelCalls'),
                   usage.get('completedCalls'), usage.get('failedCalls')))
            if evidence.get('status') == 'succeeded':
                add('- 整卷：%s 题 / %s 分 / %s 分钟；题号连续 %s-%s；唯一题干 %s；科目分值 %s。'
                    % (paper.get('questionCount'), paper.get('totalPoints'),
                       paper.get('durationMinutes'), (paper.get('positions') or ['-'])[0],
                       (paper.get('positions') or ['-'])[-1], paper.get('uniquePrompts'),
                       json.dumps(paper.get('subjectScores'), ensure_ascii=False)))
                add('- 逐题审核：question_versions approved=%s/47；question_audits verdict=approved=%s/47；'
                    'question_reviews approved-v2=%s/47；audit 版本 %s。'
                    % ((db.get('questions') or {}).get('approvedVersions'),
                       (db.get('questions') or {}).get('auditsApproved'),
                       (db.get('questions') or {}).get('reviewsApprovedV2'),
                       (db.get('questions') or {}).get('auditVersions')))
                add('- owner 私有：paper.ownerId=%s、personal 题=%s/47、questions.owner_id 匹配=%s/47、'
                    'question_publications=%s（不进公共题池）。'
                    % (paper.get('ownerId'), (db.get('questions') or {}).get('personal'),
                       (db.get('questions') or {}).get('ownerMatched'),
                       (db.get('questions') or {}).get('publications')))
                add('- 校验结论：**%s**%s。'
                    % ('通过' if checks.get('passed') else '未通过',
                       '' if checks.get('passed')
                       else '；失败项：' + json.dumps(checks.get('failures'), ensure_ascii=False)))
                if evidence.get('exam'):
                    add('- 开考/交卷验证：%s。'
                        % json.dumps(evidence['exam'], ensure_ascii=False)[:800])
            else:
                add('- 失败/中断原因：%s。'
                    % json.dumps(evidence.get('error'), ensure_ascii=False))
                progress = request.get('progress') or {}
                add('- 未完成进度：approved %s/47；不发布部分卷（后端保证）。'
                    % progress.get('approved'))
            attempts = self.attempts(index)
            if len(attempts) > 1:
                add('- 尝试历史（每次新尝试都是真实付费请求，逐次如实记录）：')
                for entry in attempts:
                    add('  - 第 %s 次（%s）：status=%s；operationId=%s；requestId=%s；'
                        'paperId=%s；模型调用=%s；listCost=%s；error=%s'
                        % (entry.get('attempt'), entry.get('createdAt'),
                           entry.get('status'), entry.get('operationId'),
                           entry.get('requestId'), entry.get('paperId'),
                           (entry.get('usage') or {}).get('modelCalls'),
                           (entry.get('usage') or {}).get('listCost'),
                           json.dumps(entry.get('error'), ensure_ascii=False)[:300]))
            add('- 证据文件：docs/redesign/第二轮整改/R4_证据/r5/pregenerated/paper-%02d.json。'
                % index)
            add('')
        add('## 4. 真实 API 用量与计费')
        add('')
        totals = self._usage_totals()
        add('- 真实请求次数（含重试/新尝试）：%d 次；其中产生模型调用的尝试：%d 次，'
            '覆盖套数：%d 套。'
            % (totals['attempts'], totals['requests'], totals['papers']))
        add('- 全部尝试累计模型调用：%s 次；prompt tokens：%s；completion tokens：%s；'
            'total tokens：%s。'
            % (totals['modelCalls'], totals['promptTokens'],
               totals['completionTokens'], totals['totalTokens']))
        if totals.get('amountStatus') == 'reported':
            add('- list_cost 合计：%s；billed cost 合计：%s（OpenCode Go 订阅覆盖时 cost=0）；'
                'allowance 末次观测：%s。金额来自 provider usage，未编造。'
                % (totals['listCost'], totals['cost'], totals['allowanceLast']))
        else:
            add('- 金额：unknown（provider 未返回金额；未编造）。')
        add('- token 口径：provider 返回的 usage；调用次数来自请求账本与平台 invocations。')
        add('')
        add('## 5. 守卫、失败与中断记录')
        add('')
        add('- 单套超时（默认 3600 秒 = 60 分钟）：通过真实 POST .../cancel 取消，保存 checkpoint，')
        add('  不产生部分卷；默认停止本轮后续套数（避免继续消耗时间/额度）。')
        add('- 供应商/额度阻断（HTTP 402 / insufficient allowance / AI_UNAVAILABLE / AI_TIMEOUT 等）：')
        add('  立即停止整套运行并保存证据，不自动重试付费调用。')
        add('- 连续 %d 套失败（审核重试耗尽等）：停止并如实报告。'
            % self.args.max_consecutive_failures)
        last_run = read_json(WORK_DIR / 'last-run.json') or {}
        add('- 最近一次生成运行停止原因：%s。'
            % json.dumps(last_run.get('stoppedBy'), ensure_ascii=False))
        add('- 每个真实尝试的失败原因见第 3 节“尝试历史”；所有新尝试均为显式付费重试，不是自动重试。')
        add('')
        add('## 6. 精确续跑命令')
        add('')
        add('    # 1) 查看当前状态（只读 manifest/证据，不调用模型、不计费）')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --status')
        add('')
        add('    # 2) 预检（复制/检查隔离 DB、启动真实应用、注册/登录批量账号；不创建请求、不调用模型）')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --preflight')
        add('')
        add('    # 3) 续跑某一套（自动续跑该套未成功的请求：从已 approved 草稿继续，')
        add('    #    不重复支付已完成槽位；供应商中断/超时/取消的请求可原请求续跑）')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --papers 2 --max-wait 3600 --poll-interval 5')
        add('')
        add('    # 4) 依次跑剩下的套（未开始的套新建请求；已成功的套自动跳过）')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --papers 2,3,4,5')
        add('')
        add('    # 5) 某套因“槽位审核重试耗尽”失败（后端不发布部分卷、原请求不可续跑）时，')
        add('    #    需显式开新尝试（会重新计费该套全部槽位，属于有意的付费重试）：')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --papers 3 --retry-failed')
        add('')
        add('    # 6) 成功套追加真实开考/交卷验证（不重复生成）：')
        add('    .venv\\Scripts\\python.exe scripts/r5/pregenerate_papers.py --papers 1 --exam-check')
        add('')
        add('## 7. 限制与风险')
        add('')
        add('- 真实模型存在延迟、限流与额度中断；本轮如实记录成功/失败，不重试付费调用、不伪造完成。')
        add('- v2 四层审核通过只代表本次模型输出通过自动审核，不等同人工审题。')
        add('- 预生成卷保存在隔离 DB 副本 .tmp/r5-pregenerated/db，不回写交付库/生产库；')
        add('  若需进入产品数据，应由 lead 在交付库上重放同一真实流水线（本任务不改共享数据）。')
        add('- 后端“失败不发布部分卷”：同一次请求若某槽位 3 轮审核仍未通过，整卷失败；')
        add('  已完成槽位的草稿仍在请求行中，但该请求按设计不可续跑，只能开新尝试（重新计费）。')
        add('')
        add('## 8. 证据文件清单')
        add('')
        add('- docs/redesign/第二轮整改/R4_证据/r5/pregenerated/paper-01.json … paper-05.json：')
        add('  每套请求/整卷/校验/用量。')
        add('- docs/redesign/第二轮整改/R4_证据/r5/pregenerated/paper-NN-poll.jsonl：真实轮询采样。')
        add('- docs/redesign/第二轮整改/R4_证据/r5/pregenerated/run-%s.json：本轮汇总（%s）。'
            % (self.run_tag, self.evidence.get('status')))
        add('- .tmp/r5-pregenerated/manifest.json：逐套请求/尝试/状态（续跑依据）。')
        add('- .tmp/r5-pregenerated/checkpoints/paper-NN.json：逐套 checkpoint。')
        add('- .tmp/r5-pregenerated/db/workspace.sqlite：隔离数据库副本（5 套试卷与审核记录实体）。')
        add('')
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    # --------------------------------------------------------------- exam only
    def run_exam_only(self):
        """Real open/answer/submit validation for already succeeded papers.

        Deliberately starts the app with start_jobs=False: no generation job can be
        queued/recovered, so this cannot pay for a model call or disturb a finished run.
        """
        database_action = copy_database(fresh=False)
        config = dataclasses.replace(load_config(), data_dir=DB_DIR, catalog_enabled=True)
        if not config.api_key:
            print('BLOCKED: api_key missing')
            return 5
        app = create_app(config, start_jobs=False)
        with TestClient(app, base_url='http://127.0.0.1') as client:
            db = app.state.platform.db
            if not schema_ready(db):
                apply_schema(db)
            username, token, owner = self._ensure_account(client)
            self.client = client
            self.headers = {'X-Xueya-Token': token}
            self.owner = owner
            print('database=' + str(DB_PATH) + ' (' + database_action + ') account=' + username,
                  flush=True)
            checked = 0
            for index in self.args.papers:
                path = EVIDENCE_DIR / ('paper-%02d.json' % index)
                evidence = read_json(path) or {}
                paper_id = evidence.get('paperId') or \
                    (evidence.get('request') or {}).get('paperId')
                if evidence.get('status') != 'succeeded' or not paper_id:
                    print('paper %d: skipped (status=%s paperId=%s)'
                          % (index, evidence.get('status'), paper_id), flush=True)
                    continue
                result = self._exam_check(paper_id, index)
                evidence['exam'] = result
                evidence.setdefault('examChecks', []).append(
                    {'at': now_text(), 'result': result})
                write_json(path, evidence)
                checked += 1
                print('paper %d: exam-check %s score=%s/%s'
                      % (index, 'ok' if result.get('ok') else 'FAILED',
                         (result.get('submit') or {}).get('score'),
                         (result.get('submit') or {}).get('maxScore')), flush=True)
            self.write_report()
            print('exam-only done, checked=%d, report=%s' % (checked, REPORT_PATH), flush=True)
        return 0

    # ------------------------------------------------------------------ status
    def status(self):
        print('runTag=' + str(self.run_tag))
        print('database=' + str(DB_PATH) + ' exists=' + str(DB_PATH.exists()))
        for index in range(1, TARGET_PAPERS + 1):
            evidence = read_json(EVIDENCE_DIR / ('paper-%02d.json' % index)) or {}
            last = self.last_attempt(index) or {}
            print('paper %d: evidence.status=%s paperId=%s requestId=%s manifest.status=%s'
                  ' checks.passed=%s' % (
                      index, evidence.get('status'),
                      evidence.get('paperId')
                      or (evidence.get('request') or {}).get('paperId'),
                      evidence.get('requestId') or last.get('requestId'),
                      last.get('status'), (evidence.get('checks') or {}).get('passed')))
        return 0


def glob_papers():
    if not EVIDENCE_DIR.exists():
        return []
    return sorted(path.name for path in EVIDENCE_DIR.glob('paper-*.json'))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--papers', default='1,2,3,4,5',
                        help='comma separated paper indexes (1-5), default all')
    parser.add_argument('--max-wait', type=float, default=3600,
                        help='per-paper wait limit in seconds; timeout cancels for real (default 3600)')
    parser.add_argument('--poll-interval', type=float, default=5.0)
    parser.add_argument('--max-total-seconds', type=float, default=14400,
                        help='whole invocation time limit (default 4h; 0 = unlimited)')
    parser.add_argument('--max-consecutive-failures', type=int, default=2)
    parser.add_argument('--attempt', type=int, default=0,
                        help='force attempt index for new requests (0 = automatic)')
    parser.add_argument('--retry-failed', action='store_true',
                        help='open a new paid request for a failed/not-resumable paper')
    parser.add_argument('--fresh', action='store_true',
                        help='re-copy the isolated DB from delivery (discards earlier papers)')
    parser.add_argument('--exam-check', action='store_true',
                        help='also run a real open/answer/submit report on succeeded papers')
    parser.add_argument('--preflight', action='store_true',
                        help='only check DB/config/account; no request, no model call')
    parser.add_argument('--status', action='store_true', help='read-only progress view')
    parser.add_argument('--report-only', action='store_true',
                        help='regenerate the markdown report from existing evidence only '
                             '(no app, no DB connection, no model call)')
    parser.add_argument('--exam-only', action='store_true',
                        help='run the real open/answer/submit report validation on already '
                             'succeeded papers (no model call, jobs disabled)')
    options = parser.parse_args(argv)
    indexes = []
    for part in str(options.papers).replace(' ', '').split(','):
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            raise SystemExit('invalid paper index: %r' % part)
        if value not in range(1, TARGET_PAPERS + 1):
            raise SystemExit('invalid paper index: %d' % value)
        if value not in indexes:
            indexes.append(value)
    if not indexes:
        raise SystemExit('no paper index requested')
    options.papers = indexes
    options.max_consecutive_failures = max(1, int(options.max_consecutive_failures))
    options.poll_interval = max(1.0, min(60.0, float(options.poll_interval)))
    options.max_wait = max(60.0, float(options.max_wait))
    return options


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    options = parse_args(argv)
    runner = PaperRun(options)
    if options.status:
        return runner.status()
    if options.report_only:
        runner.write_report()
        print('report=' + str(REPORT_PATH))
        return 0
    if options.preflight:
        return runner.preflight()
    if options.exam_only:
        return runner.run_exam_only()
    return runner.run()


if __name__ == '__main__':
    raise SystemExit(main())
