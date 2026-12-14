"""R5 code practice end-to-end evidence probe (isolated DB, real HTTP, no paid API).

Creates a throw-away platform database under .tmp/r5-code/db, installs the R5 code
practice router, drives the real HTTP contract with TestClient and writes evidence to
docs/redesign/第二轮整改/R4_证据/r5-code/:

    api-probe.json       real request results + DB evidence (no hidden data, no code)
    hidden-coverage.json per-problem sample/hidden coverage and judgeReady state

Run from the repository root:

    .venv/Scripts/python.exe scripts/r5/code_practice_probe.py
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.xueya.app import create_app  # noqa: E402
from backend.xueya.code_practice import CODE_TIMEOUT_SECONDS, install_code_practice  # noqa: E402
from backend.xueya.common import utc_now  # noqa: E402
from backend.xueya.config import Config  # noqa: E402

PREFIX = '/api/learning/space/catalog/programming'
COURSE_ID = 'course-data-structures'
PASSWORD = 'Password123'
COOKIE = 'xueya_session'
DB_ROOT = ROOT / '.tmp/r5-code'
DB_DIR = DB_ROOT / 'db'
EVIDENCE_DIR = ROOT / 'docs/redesign/第二轮整改/R4_证据/r5-code'
COURSE_PATH = ROOT / 'backend/xueya/data/redesign/courses/data-structures.json'
TESTS_PATH = ROOT / 'backend/xueya/data/redesign/programming-tests.json'

READY_PROBLEM = 'prog-ds-hot100-complexity-09'
SUBMIT_PROBLEM = 'prog-ds-hot100-strings-09'
SAMPLE_ONLY = 'prog-ds-hot100-linear-10'

checks = []


def check(name, condition, detail=None):
    checks.append({'name': name, 'ok': bool(condition), 'detail': detail})
    print(('PASS ' if condition else 'FAIL ') + name + ((' :: ' + str(detail)) if detail and not condition else ''))


def load_data():
    course = json.loads(COURSE_PATH.read_text(encoding='utf-8'))
    problems = {row['id']: row for row in course['programming']}
    dataset = json.loads(TESTS_PATH.read_text(encoding='utf-8'))
    return course, problems, dataset


def reset_isolated_db():
    root = DB_ROOT.resolve()
    target = DB_DIR.resolve()
    if root not in target.parents:
        raise SystemExit('refusing to clean DB path outside .tmp/r5-code: %s' % target)
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)


def hidden_coverage(dataset):
    rows = []
    for problem_id, meta in dataset['problems'].items():
        rows.append({'problemId': problem_id, 'judgeReady': meta['judgeReady'],
                     'sampleCases': len(meta['samples']), 'hiddenCases': len(meta['hidden']),
                     'comparator': meta['comparator'],
                     'kind': meta['entry'].get('kind'),
                     'referenceVerified': bool(meta['verification'].get('referenceCaseRuns')),
                     'independentChecker': meta['verification'].get('independentChecker'),
                     'independentCasesMatched': meta['verification'].get('independentCasesMatched')})
    return {'version': dataset['version'], 'stats': dataset['stats'], 'problems': rows,
            'judgeReadyCount': dataset['stats']['judgeReadyProblems'],
            'sampleOnlyCount': dataset['stats']['sampleOnlyProblems'],
            'policy': dataset['judgePolicy']}


def main():
    reset_isolated_db()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    course, problems, dataset = load_data()
    reference = {problem_id: row['solutions']['python'] for problem_id, row in problems.items()}

    app = create_app(Config(data_dir=DB_DIR, auto_import_demo=False,
                            auto_import_stack=False, auto_import_corpus=False), start_jobs=False)
    install_code_practice(app)
    observed = {'requests': [], 'db': {}, 'dataset': {}}

    def record(name, response, extra=None):
        entry = {'name': name, 'status': response.status_code,
                 'error': (response.json().get('error') if response.headers.get('content-type', '').startswith('application/json') else None)}
        if extra:
            entry.update(extra)
        observed['requests'].append(entry)

    with TestClient(app, base_url='http://127.0.0.1') as client:
        token = client.get('/api/platform/bootstrap').json()['token']
        headers = {'X-Xueya-Token': token}
        setup = client.post('/api/account/setup', json={'username': 'alice', 'password': PASSWORD}, headers=headers)
        alice_cookie = client.cookies.get(COOKIE)
        register = client.post('/api/account/register', json={
            'username': 'bob', 'password': PASSWORD, 'confirmPassword': PASSWORD})
        bob_cookie = client.cookies.get(COOKIE)
        login = client.post('/api/account/login', json={'username': 'alice', 'password': PASSWORD})
        alice_cookie = client.cookies.get(COOKIE)
        check('accounts configured (alice/bob)', setup.status_code == 200 and register.status_code == 200
              and login.status_code == 200 and bool(alice_cookie) and bool(bob_cookie))

        def as_user(name):
            client.cookies.clear()
            client.cookies.set(COOKIE, alice_cookie if name == 'alice' else bob_cookie)

        def api(method, path, user='alice', body=None, token_ok=True, **kwargs):
            as_user(user)
            call = getattr(client, method)
            if body is None:
                response = call(PREFIX + path, headers=(headers if token_ok else {}), **kwargs)
            else:
                response = call(PREFIX + path, json=body, headers=(headers if token_ok else {}), **kwargs)
            return response

        def run(body, user='alice', token_ok=True):
            return api('post', '/run', user=user, body=body, token_ok=token_ok)

        # ---------------------------------------------------------- catalog
        listing = api('get', '/problems?courseId=' + COURSE_ID)
        listing_body = listing.json()
        record('catalog list', listing, {'count': listing_body.get('count'),
                                         'judgeReadyCount': listing_body.get('judgeReadyCount')})
        check('catalog list 15 problems / 10 judgeReady', listing.status_code == 200
              and listing_body.get('count') == 15 and listing_body.get('judgeReadyCount') == 10)
        check('catalog list marks judgeReady=false problems',
              sum(1 for row in listing_body['problems'] if not row['judge']['ready']) == 5
              and all('judgeReady=false' in row['judge']['note']
                      for row in listing_body['problems'] if not row['judge']['ready']))
        detail = api('get', '/problems/' + READY_PROBLEM)
        detail_body = detail.json().get('problem') or {}
        record('problem detail', detail)
        check('problem detail keeps course node back-jump metadata',
              detail.status_code == 200 and detail_body.get('chapterId')
              and detail_body.get('nodes') and detail_body['nodes'][0]['id'] in detail_body['nodeIds'])
        solution = api('get', '/problems/' + READY_PROBLEM + '/solution?language=python')
        record('reference solution', solution)
        check('python reference solution matches course content',
              solution.status_code == 200 and solution.json()['solution'] == reference[READY_PROBLEM])

        # ------------------------------------------------ sample mode execution
        good_sample = run({'problemId': READY_PROBLEM, 'language': 'python',
                           'code': reference[READY_PROBLEM], 'mode': 'sample',
                           'operationId': 'probe-sample-good'})
        good_body = good_sample.json()
        record('sample correct solution', good_sample, {'status': good_body.get('status'),
                                                        'passed': good_body.get('passed'),
                                                        'total': good_body.get('total')})
        check('sample mode correct solution accepted with input/expected/actual',
              good_sample.status_code == 200 and good_body.get('status') == 'accepted'
              and good_body.get('passed') == good_body.get('total') == 3
              and all({'input', 'expected', 'actual'} <= set(case) for case in good_body['cases']))
        wrong_code = 'class Solution:\n    def searchInsert(self, nums, target):\n        return -1\n'
        bad_sample = run({'problemId': READY_PROBLEM, 'language': 'python', 'code': wrong_code,
                          'mode': 'sample', 'operationId': 'probe-sample-wrong'})
        bad_body = bad_sample.json()
        record('sample wrong solution', bad_sample, {'status': bad_body.get('status')})
        check('sample mode wrong solution reports wrong-answer with actual values',
              bad_sample.status_code == 200 and bad_body.get('status') == 'wrong-answer'
              and bad_body.get('passed') == 0
              and all(case.get('actual') == '-1' for case in bad_body['cases']))
        replay = run({'problemId': READY_PROBLEM, 'language': 'python',
                      'code': reference[READY_PROBLEM], 'mode': 'sample',
                      'operationId': 'probe-sample-good'})
        record('sample replay', replay, {'replayed': replay.json().get('replayed')})
        check('operationId replay returns the same attempt without a second run',
              replay.status_code == 200 and replay.json().get('replayed') is True
              and replay.json().get('attemptId') == good_body.get('attemptId'))

        # ------------------------------------------------ submit / hidden secrecy
        submit = run({'problemId': SUBMIT_PROBLEM, 'language': 'python',
                      'code': reference[SUBMIT_PROBLEM], 'mode': 'submit',
                      'operationId': 'probe-submit-good'})
        submit_body = submit.json()
        submit_text = submit.text
        record('submit correct solution', submit, {'status': submit_body.get('status'),
                                                   'passed': submit_body.get('passed'),
                                                   'total': submit_body.get('total')})
        check('submit mode accepts the reference solution (6 hidden cases)',
              submit.status_code == 200 and submit_body.get('status') == 'accepted'
              and submit_body.get('passed') == submit_body.get('total') == 6)
        check('submit response exposes only per-case pass/fail + category',
              all(set(case) == {'index', 'passed', 'error'} for case in submit_body['cases']))
        hidden_markers = [case['args'] for case in dataset['problems'][SUBMIT_PROBLEM]['hidden']]
        hidden_strings = [args[0] for args in hidden_markers
                          if args and isinstance(args[0], str) and len(args[0]) >= 3]
        check('submit response never leaks hidden inputs/expected',
              all(value not in submit_text for value in hidden_strings)
              and '"expected"' not in submit_text and '"args"' not in submit_text)

        # ------------------------------------------------ error classification
        syntax = run({'problemId': READY_PROBLEM, 'language': 'python',
                      'code': 'class Solution(:\n    pass\n', 'mode': 'sample',
                      'operationId': 'probe-syntax'})
        record('syntax error', syntax, {'status': syntax.json().get('status')})
        check('syntax errors are classified as syntax',
              syntax.status_code == 200 and syntax.json()['status'] == 'syntax-error'
              and all(case['error']['category'] == 'syntax' for case in syntax.json()['cases']))
        runtime_code = ('class Solution:\n    def searchInsert(self, nums, target):\n'
                        '        raise RuntimeError("boom")\n')
        runtime = run({'problemId': READY_PROBLEM, 'language': 'python', 'code': runtime_code,
                       'mode': 'sample', 'operationId': 'probe-runtime'})
        record('runtime error', runtime, {'status': runtime.json().get('status')})
        check('runtime errors are classified as runtime',
              runtime.status_code == 200 and runtime.json()['status'] == 'runtime-error'
              and all(case['error']['category'] == 'runtime' for case in runtime.json()['cases']))
        app.state.code_practice_timeout_seconds = 1.0
        try:
            timeout_code = ('class Solution:\n    def searchInsert(self, nums, target):\n'
                            '        while True:\n            pass\n')
            timeout = run({'problemId': READY_PROBLEM, 'language': 'python', 'code': timeout_code,
                           'mode': 'submit', 'operationId': 'probe-timeout'})
            timeout_body = timeout.json()
            record('timeout', timeout, {'status': timeout_body.get('status'),
                                        'durationMs': timeout_body.get('durationMs')})
            check('timeout kills the child and reports timeout error category',
                  timeout.status_code == 200 and timeout_body.get('status') == 'timeout'
                  and all(case.get('error') == 'timeout' for case in timeout_body['cases']))
        finally:
            app.state.code_practice_timeout_seconds = CODE_TIMEOUT_SECONDS

        # ------------------------------------------------ validation boundaries
        too_long = run({'problemId': READY_PROBLEM, 'language': 'python', 'code': '#' * 20001,
                        'mode': 'sample', 'operationId': 'probe-long'})
        record('code too long', too_long)
        check('code longer than 20000 chars is rejected with 413',
              too_long.status_code == 413 and too_long.json()['error'] == 'CODE_TOO_LARGE')
        bad_language = run({'problemId': READY_PROBLEM, 'language': 'javascript', 'code': 'x = 1',
                            'mode': 'sample', 'operationId': 'probe-lang'})
        record('unsupported language', bad_language)
        check('non-python language is LANGUAGE_NOT_SUPPORTED',
              bad_language.status_code == 400
              and bad_language.json()['error'] == 'LANGUAGE_NOT_SUPPORTED')
        not_ready = run({'problemId': SAMPLE_ONLY, 'language': 'python',
                         'code': reference[SAMPLE_ONLY], 'mode': 'submit',
                         'operationId': 'probe-not-ready'})
        record('submit judgeReady=false problem', not_ready)
        check('judgeReady=false problem rejects submit with PROBLEM_NOT_JUDGE_READY',
              not_ready.status_code == 400
              and not_ready.json()['error'] == 'PROBLEM_NOT_JUDGE_READY')
        sample_only = run({'problemId': SAMPLE_ONLY, 'language': 'python',
                           'code': reference[SAMPLE_ONLY], 'mode': 'sample',
                           'operationId': 'probe-sample-only'})
        record('sample run judgeReady=false problem', sample_only,
               {'status': sample_only.json().get('status')})
        check('judgeReady=false problem still supports sample runs',
              sample_only.status_code == 200 and sample_only.json()['allPassed'] is True)

        # ------------------------------------------------ auth + isolation
        no_token = api('get', '/problems?courseId=' + COURSE_ID, token_ok=False)
        record('missing token', no_token)
        check('missing X-Xueya-Token is 401', no_token.status_code == 401
              and no_token.json()['error'] == 'AUTH_REQUIRED')
        client.cookies.clear()
        anonymous = client.get(PREFIX + '/problems?courseId=' + COURSE_ID, headers=headers)
        record('anonymous', anonymous)
        check('anonymous request is 401', anonymous.status_code == 401)
        as_user('alice')
        non_loopback = client.get(PREFIX + '/problems?courseId=' + COURSE_ID,
                                  headers={**headers, 'Host': 'evil.invalid'})
        record('non-loopback host', non_loopback)
        check('non-loopback Host is 403 ORIGIN_FORBIDDEN',
              non_loopback.status_code == 403 and non_loopback.json()['error'] == 'ORIGIN_FORBIDDEN')

        alice_run = run({'problemId': SUBMIT_PROBLEM, 'language': 'python', 'code': wrong_code,
                         'mode': 'submit', 'operationId': 'probe-iso'}, user='alice')
        bob_run = run({'problemId': SUBMIT_PROBLEM, 'language': 'python',
                       'code': reference[SUBMIT_PROBLEM], 'mode': 'submit',
                       'operationId': 'probe-iso'}, user='bob')
        record('alice isolation run', alice_run)
        record('bob same-operationId run', bob_run)
        check('same operationId is isolated per account (no cross-account replay)',
              alice_run.status_code == 200 and bob_run.status_code == 200
              and bob_run.json()['replayed'] is False
              and bob_run.json()['attemptId'] != alice_run.json()['attemptId'])
        alice_attempts = api('get', '/attempts', user='alice').json()
        bob_attempts = api('get', '/attempts', user='bob').json()
        alice_ids = {item['attemptId'] for item in alice_attempts['attempts']}
        bob_ids = {item['attemptId'] for item in bob_attempts['attempts']}
        check('attempt evidence is owner-scoped',
              alice_run.json()['attemptId'] in alice_ids
              and alice_run.json()['attemptId'] not in bob_ids
              and bob_run.json()['attemptId'] in bob_ids
              and bob_run.json()['attemptId'] not in alice_ids)

        # ------------------------------------------------ DB evidence
        db = app.state.platform.db
        attempts = db.all('SELECT * FROM code_practice_attempts ORDER BY rowid')
        operations = db.all('SELECT * FROM code_practice_operations ORDER BY rowid')
        owners = {row['owner_id'] for row in attempts}
        dumped = json.dumps(attempts, ensure_ascii=False)
        check('evidence DB stores attempts for both owners', len(attempts) > 0 and len(owners) == 2,
              {'attempts': len(attempts), 'owners': len(owners)})
        check('evidence DB never stores the full source code',
              'class Solution' not in dumped and 'def searchInsert' not in dumped
              and all(len(row['code_sha256']) == 64 for row in attempts))
        check('evidence DB never stores hidden inputs/expected',
              'tmmzuxt' not in dumped and '"args"' not in dumped and '"expected"' not in dumped)
        check('every attempt has owner/problem/mode/passed/total/operationId/timestamp',
              all(row['owner_id'] and row['problem_id'] and row['mode'] in ('sample', 'submit')
                  and row['total'] > 0 and row['created_at'] and row['operation_id']
                  for row in attempts))
        observed['db'] = {
            'path': str((DB_DIR / 'workspace.sqlite').relative_to(ROOT)).replace('\\', '/'),
            'attempts': [{'owner_id': row['owner_id'], 'problem_id': row['problem_id'],
                          'mode': row['mode'], 'status': row['status'], 'passed': row['passed'],
                          'total': row['total'], 'all_passed': bool(row['all_passed']),
                          'code_sha256': row['code_sha256'], 'code_chars': row['code_chars'],
                          'duration_ms': row['duration_ms'], 'operation_id': row['operation_id'],
                          'created_at': row['created_at']} for row in attempts],
            'operations': len(operations),
            'policy': {'code': 'only sha256 + char count stored, never the source',
                       'hidden': 'never stored in attempt evidence',
                       'idempotency': 'code_practice_operations(owner_id, operation_id) -> attempt'},
        }

    failed = [item for item in checks if not item['ok']]
    evidence = {
        'generatedAt': utc_now(),
        'module': 'backend/xueya/code_practice.py',
        'prefix': PREFIX,
        'environment': {'python': sys.version.split()[0], 'executable': sys.executable,
                        'timeoutSeconds': CODE_TIMEOUT_SECONDS,
                        'maxCodeChars': 20000, 'paidApiCalls': 0},
        'checks': checks,
        'passed': len(checks) - len(failed),
        'failed': len(failed),
        'requests': observed['requests'],
        'db': observed['db'],
        'coverage': hidden_coverage(dataset),
        'security': {'execution': 'local-trusted-subprocess (not a public sandbox)',
                     'isolation': 'separate process, -I -B -X utf8, no shell, repo .tmp run dir',
                     'auth': 'loopback Host + X-Xueya-Token + account cookie owner scope'},
    }
    (EVIDENCE_DIR / 'api-probe.json').write_text(
        json.dumps(evidence, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (EVIDENCE_DIR / 'hidden-coverage.json').write_text(
        json.dumps(hidden_coverage(dataset), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('')
    print('checks: %s passed, %s failed' % (len(checks) - len(failed), len(failed)))
    print('evidence: %s' % (EVIDENCE_DIR / 'api-probe.json'))
    print('coverage: %s' % (EVIDENCE_DIR / 'hidden-coverage.json'))
    print('db: %s' % (DB_DIR / 'workspace.sqlite'))
    if failed:
        raise SystemExit('probe failed: %r' % [item['name'] for item in failed])


if __name__ == '__main__':
    main()
