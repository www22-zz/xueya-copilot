"""Stage 12 · R5 programming practice judge (real execution, hidden-test secrecy, evidence).

These tests exercise the real HTTP surface installed by
backend/xueya/code_practice.py: they create real child Python processes, real SQLite
evidence and real account cookies. No paid model API is called.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.code_practice import install_code_practice
from backend.xueya.config import Config

PREFIX = '/api/learning/space/catalog/programming'
COURSE_ID = 'course-data-structures'
ROOT = Path(__file__).resolve().parents[2]
COURSE_PATH = ROOT / 'backend/xueya/data/redesign/courses/data-structures.json'
TESTS_PATH = ROOT / 'backend/xueya/data/redesign/programming-tests.json'
COOKIE = 'xueya_session'
PASSWORD = 'Password123'

READY_PROBLEM = 'prog-ds-hot100-complexity-09'      # 搜索插入位置
READY_SUBMIT = 'prog-ds-hot100-search-09'           # 两数之和（隐藏用例含独特字符串? 用 strings-09 做泄漏检查）
LEAK_PROBLEM = 'prog-ds-hot100-strings-09'          # 无重复字符的最长子串（隐藏用例含 tmmzuxt）
SAMPLE_ONLY_PROBLEM = 'prog-ds-hot100-linear-10'    # 合并两个有序链表（judgeReady=false）

COURSE = json.loads(COURSE_PATH.read_text(encoding='utf-8'))
PROBLEMS = {row['id']: row for row in COURSE['programming']}
DATASET = json.loads(TESTS_PATH.read_text(encoding='utf-8'))
REFERENCE = {problem_id: row['solutions']['python'] for problem_id, row in PROBLEMS.items()}
READY_IDS = sorted(problem_id for problem_id, meta in DATASET['problems'].items() if meta['judgeReady'])
ALL_IDS = sorted(DATASET['problems'])
HIDDEN_VALUES = ['tmmzuxt', 'dvdf', 'abba']


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('r5-code-practice')
    app = create_app(Config(data_dir=tmp / 'data', auto_import_demo=False,
                            auto_import_stack=False, auto_import_corpus=False),
                     start_jobs=False)
    install_code_practice(app)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        token = client.get('/api/platform/bootstrap').json()['token']
        setup = client.post('/api/account/setup', json={'username': 'alice', 'password': PASSWORD},
                            headers={'X-Xueya-Token': token})
        assert setup.status_code == 200
        alice_cookie = client.cookies.get(COOKIE)
        register = client.post('/api/account/register', json={
            'username': 'bob', 'password': PASSWORD, 'confirmPassword': PASSWORD})
        assert register.status_code == 200
        bob_cookie = client.cookies.get(COOKIE)
        login = client.post('/api/account/login', json={'username': 'alice', 'password': PASSWORD})
        assert login.status_code == 200
        alice_cookie = client.cookies.get(COOKIE)
        assert alice_cookie and bob_cookie
        yield SimpleNamespace(app=app, client=client, token=token,
                              cookies={'alice': alice_cookie, 'bob': bob_cookie})
        client.cookies.clear()


def switch(env, user):
    env.client.cookies.clear()
    env.client.cookies.set(COOKIE, env.cookies[user])


def headers(env, token=True):
    return {'X-Xueya-Token': env.token} if token else {}


def get(env, path, user='alice', token=True, **kwargs):
    switch(env, user)
    return env.client.get(PREFIX + path, headers=headers(env, token), **kwargs)


def post(env, path, body, user='alice', token=True):
    switch(env, user)
    return env.client.post(PREFIX + path, json=body, headers=headers(env, token))


def run_body(problem_id, code, mode, operation_id, language='python'):
    return {'problemId': problem_id, 'language': language, 'code': code,
            'mode': mode, 'operationId': operation_id}


def sample_case_keys(case):
    return set(case)


# ---------------------------------------------------------------------------
# Catalog contract
# ---------------------------------------------------------------------------

def test_problem_catalog_public_contract(env):
    response = get(env, '/problems?courseId=' + COURSE_ID)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['ok'] is True
    assert body['courseId'] == COURSE_ID
    assert body['count'] == 15
    assert body['judgeReadyCount'] == len(READY_IDS) == 10
    assert body['limits'] == {'languages': ['python'], 'codeMaxChars': 20000,
                              'timeoutSeconds': 8.0, 'maxCasesPerRun': 12,
                              'maxSolutionChars': 20000}
    assert body['security']['publicSandbox'] is False
    assert body['security']['languageSupport'] == ['python']
    problems = {row['id']: row for row in body['problems']}
    assert set(problems) == set(ALL_IDS)
    for problem_id, row in problems.items():
        assert row['title'] and row['prompt']
        assert row['languages'] == ['python']
        assert row['chapterId'] and row['chapterTitle']
        assert row['nodeIds'] and row['nodes'] and row['nodes'][0]['id'] == row['nodeIds'][0]
        assert row['samples']
        assert 'solutions' not in row and 'solution' not in row
        assert row['judge']['ready'] is (problem_id in READY_IDS)
        assert row['judge']['languages'] == ['python']
        assert 'hidden' not in row
        if row['judge']['ready']:
            assert row['judge']['hiddenTestCount'] >= 3
            assert row['judge']['note'] == '已接入隐藏测试判题：提交只返回逐例 pass/fail 与错误类别（syntax/runtime/timeout），不返回隐藏输入、期望或标准答案。'
        else:
            assert row['judge']['hiddenTestCount'] == 0
            assert 'judgeReady=false' in row['judge']['note']
    # Hidden input values never appear in the public catalog payload.
    catalog_text = response.text
    for value in HIDDEN_VALUES:
        assert value not in catalog_text

    detail = get(env, '/problems/' + LEAK_PROBLEM)
    assert detail.status_code == 200
    detail_body = detail.json()['problem']
    assert detail_body['id'] == LEAK_PROBLEM
    assert detail_body['judge']['ready'] is True
    assert detail_body['solutions'] == {'languages': ['python'],
                                        'endpoint': PREFIX + '/problems/' + LEAK_PROBLEM + '/solution?language=python'}
    assert detail_body['samples']
    assert 'hidden' not in detail_body
    for value in HIDDEN_VALUES:
        assert value not in detail.text

    solution = get(env, '/problems/' + LEAK_PROBLEM + '/solution?language=python')
    assert solution.status_code == 200, solution.text
    payload = solution.json()
    assert payload['problemId'] == LEAK_PROBLEM
    assert payload['language'] == 'python'
    assert payload['solution'] == REFERENCE[LEAK_PROBLEM]
    bad_language = get(env, '/problems/' + LEAK_PROBLEM + '/solution?language=javascript')
    assert bad_language.status_code == 400
    assert bad_language.json()['error'] == 'LANGUAGE_NOT_SUPPORTED'
    missing = get(env, '/problems/does-not-exist')
    assert missing.status_code == 404
    assert missing.json()['error'] == 'PROBLEM_NOT_FOUND'
    other_course = get(env, '/problems?courseId=course-operating-system')
    assert other_course.status_code == 200
    assert other_course.json()['count'] == 0


def test_auth_boundaries(env):
    # Anonymous (no account cookie) is blocked by the account middleware: 401.
    env.client.cookies.clear()
    anonymous = env.client.get(PREFIX + '/problems', headers=headers(env))
    assert anonymous.status_code == 401
    assert anonymous.json()['error'] == 'LOGIN_REQUIRED'

    # Logged in but missing / wrong app token: 401 (same code as catalog auth).
    switch(env, 'alice')
    no_token = env.client.get(PREFIX + '/problems')
    assert no_token.status_code == 401
    assert no_token.json()['error'] == 'AUTH_REQUIRED'
    wrong_token = env.client.get(PREFIX + '/problems', headers={'X-Xueya-Token': 'wrong'})
    assert wrong_token.status_code == 401
    assert wrong_token.json()['error'] == 'AUTH_REQUIRED'

    # Token + cookie but non-loopback Host: 403 before any judging.
    non_loopback = env.client.get(PREFIX + '/problems',
                                  headers={**headers(env), 'Host': 'evil.invalid'})
    assert non_loopback.status_code == 403
    assert non_loopback.json()['error'] == 'ORIGIN_FORBIDDEN'

    # Cross-site Origin is rejected as well.
    cross_site = env.client.get(PREFIX + '/problems',
                                headers={**headers(env), 'Origin': 'https://evil.invalid'})
    assert cross_site.status_code == 403
    assert cross_site.json()['error'] == 'ORIGIN_FORBIDDEN'

    # POST /run has the same boundary.
    env.client.cookies.clear()
    anonymous_run = env.client.post(PREFIX + '/run', json=run_body(READY_PROBLEM, 'x', 'sample', 'auth-1'),
                                    headers=headers(env))
    assert anonymous_run.status_code == 401
    switch(env, 'alice')
    no_token_run = env.client.post(PREFIX + '/run', json=run_body(READY_PROBLEM, 'x', 'sample', 'auth-2'))
    assert no_token_run.status_code == 401
    assert env.client.get('/api/health').status_code == 200


# ---------------------------------------------------------------------------
# Real execution: sample / submit
# ---------------------------------------------------------------------------

def test_sample_mode_correct_solution_and_idempotent_replay(env):
    response = post(env, '/run', run_body(READY_PROBLEM, REFERENCE[READY_PROBLEM], 'sample', 'stage12-sample-ok'))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['ok'] is True
    assert body['mode'] == 'sample'
    assert body['status'] == 'accepted'
    assert body['passed'] == body['total'] == 3
    assert body['allPassed'] is True
    assert body['operationId'] == 'stage12-sample-ok'
    assert body['replayed'] is False
    assert body['attemptId'].startswith('cpa-')
    assert body['execution']['timeoutSeconds'] == 8.0
    assert body['execution']['publicSandbox'] is False
    assert body['execution']['shell'] is False
    first = body['cases'][0]
    assert set(first) == {'index', 'input', 'expected', 'actual', 'passed', 'error', 'durationMs'}
    assert first['input'] == 'nums = [1, 3, 5, 6], target = 5'
    assert first['expected'] == '2'
    assert first['actual'] == '2'
    assert first['passed'] is True and first['error'] is None
    assert all(case['passed'] and case['error'] is None for case in body['cases'])

    replay = post(env, '/run', run_body(READY_PROBLEM, REFERENCE[READY_PROBLEM], 'sample', 'stage12-sample-ok'))
    assert replay.status_code == 200
    replay_body = replay.json()
    assert replay_body['replayed'] is True
    assert replay_body['attemptId'] == body['attemptId']
    assert replay_body['cases'] == body['cases']

    conflict = post(env, '/run', run_body(READY_PROBLEM, REFERENCE[READY_PROBLEM] + '\n# changed', 'sample',
                                          'stage12-sample-ok'))
    assert conflict.status_code == 409
    assert conflict.json()['error'] == 'IDEMPOTENCY_CONFLICT'


def test_sample_mode_wrong_solution_reports_input_expected_actual(env):
    wrong = 'class Solution:\n    def searchInsert(self, nums, target):\n        return -1\n'
    response = post(env, '/run', run_body(READY_PROBLEM, wrong, 'sample', 'stage12-sample-wrong'))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['status'] == 'wrong-answer'
    assert body['passed'] == 0
    assert body['total'] == 3
    assert body['allPassed'] is False
    assert all(case['passed'] is False and case['actual'] == '-1' for case in body['cases'])
    assert body['cases'][0]['expected'] == '2'
    assert body['cases'][0]['input'] == 'nums = [1, 3, 5, 6], target = 5'


def test_submit_accepted_and_hidden_tests_never_leaked(env):
    response = post(env, '/run', run_body(LEAK_PROBLEM, REFERENCE[LEAK_PROBLEM], 'submit', 'stage12-submit-ok'))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['status'] == 'accepted'
    assert body['passed'] == body['total'] == 6
    assert body['allPassed'] is True
    assert body['judge']['mode'] == 'submit'
    assert body['judge']['hiddenTestCount'] == 6
    for case in body['cases']:
        assert set(case) == {'index', 'passed', 'error'}
        assert case['passed'] is True and case['error'] is None
    text = response.text
    for value in HIDDEN_VALUES:
        assert value not in text
    assert '"expected"' not in text and '"args"' not in text and '"input"' not in text

    # A failing submit only exposes per-case pass/fail + category, never expectations.
    failing = 'class Solution:\n    def lengthOfLongestSubstring(self, s):\n        return 999\n'
    failed = post(env, '/run', run_body(LEAK_PROBLEM, failing, 'submit', 'stage12-submit-wrong'))
    assert failed.status_code == 200
    failed_body = failed.json()
    assert failed_body['status'] == 'wrong-answer'
    assert failed_body['passed'] == 0
    for case in failed_body['cases']:
        assert set(case) == {'index', 'passed', 'error'}
        assert case['passed'] is False
    for value in HIDDEN_VALUES:
        assert value not in failed.text

    # Sample mode never runs hidden cases: the hidden-only value cannot show up.
    sample = post(env, '/run', run_body(LEAK_PROBLEM, REFERENCE[LEAK_PROBLEM], 'sample', 'stage12-sample-hidden'))
    assert sample.status_code == 200
    assert sample.json()['mode'] == 'sample'
    assert 'tmmzuxt' not in sample.text


def test_syntax_runtime_and_timeout_classification(env):
    syntax_code = 'class Solution(:\n    pass\n'
    syntax = post(env, '/run', run_body(READY_PROBLEM, syntax_code, 'sample', 'stage12-syntax-sample'))
    assert syntax.status_code == 200, syntax.text
    syntax_body = syntax.json()
    assert syntax_body['status'] == 'syntax-error'
    assert syntax_body['passed'] == 0
    assert all(case['error']['category'] == 'syntax' for case in syntax_body['cases'])
    assert 'SyntaxError' in syntax_body['cases'][0]['error']['message']
    syntax_submit = post(env, '/run', run_body(READY_PROBLEM, syntax_code, 'submit', 'stage12-syntax-submit'))
    assert syntax_submit.status_code == 200
    assert syntax_submit.json()['status'] == 'syntax-error'
    assert all(case['error'] == 'syntax' for case in syntax_submit.json()['cases'])

    runtime_code = ('class Solution:\n'
                    '    def searchInsert(self, nums, target):\n'
                    '        raise RuntimeError("boom")\n')
    runtime = post(env, '/run', run_body(READY_PROBLEM, runtime_code, 'sample', 'stage12-runtime-sample'))
    assert runtime.status_code == 200, runtime.text
    runtime_body = runtime.json()
    assert runtime_body['status'] == 'runtime-error'
    assert all(case['error']['category'] == 'runtime' for case in runtime_body['cases'])
    assert 'RuntimeError' in runtime_body['cases'][0]['error']['message']
    runtime_submit = post(env, '/run', run_body(READY_PROBLEM, runtime_code, 'submit', 'stage12-runtime-submit'))
    assert runtime_submit.status_code == 200
    submit_body = runtime_submit.json()
    assert submit_body['status'] == 'runtime-error'
    assert all(case['error'] == 'runtime' for case in submit_body['cases'])
    assert 'boom' not in runtime_submit.text

    # Whole-run timeout: the child is killed and every unreturned case is a timeout.
    env.app.state.code_practice_timeout_seconds = 1.0
    try:
        timeout_code = ('class Solution:\n'
                        '    def searchInsert(self, nums, target):\n'
                        '        while True:\n'
                        '            pass\n')
        timeout = post(env, '/run', run_body(READY_PROBLEM, timeout_code, 'submit', 'stage12-timeout'))
        assert timeout.status_code == 200, timeout.text
        timeout_body = timeout.json()
        assert timeout_body['status'] == 'timeout'
        assert timeout_body['passed'] == 0
        assert all(case['error'] == 'timeout' for case in timeout_body['cases'])
        assert timeout_body['durationMs'] >= 800
        # The server process is still healthy after the kill.
        assert get(env, '/problems?courseId=' + COURSE_ID).status_code == 200
    finally:
        env.app.state.code_practice_timeout_seconds = 8.0


def test_request_validation_limits(env):
    too_long = 'x = 1\n' + ('#' * 20000)
    assert len(too_long) > 20000
    response = post(env, '/run', run_body(READY_PROBLEM, too_long, 'sample', 'stage12-long'))
    assert response.status_code == 413
    assert response.json()['error'] == 'CODE_TOO_LARGE'

    empty = post(env, '/run', run_body(READY_PROBLEM, '', 'sample', 'stage12-empty'))
    assert empty.status_code == 400 and empty.json()['error'] == 'INVALID_CODE'

    language = post(env, '/run', {**run_body(READY_PROBLEM, 'x = 1', 'sample', 'stage12-lang'),
                                  'language': 'javascript'})
    assert language.status_code == 400
    assert language.json()['error'] == 'LANGUAGE_NOT_SUPPORTED'

    missing_language = post(env, '/run', {'problemId': READY_PROBLEM, 'code': 'x = 1',
                                          'mode': 'sample', 'operationId': 'stage12-lang2'})
    assert missing_language.status_code == 400
    assert missing_language.json()['error'] == 'LANGUAGE_NOT_SUPPORTED'

    bad_mode = post(env, '/run', run_body(READY_PROBLEM, 'x = 1', 'judge', 'stage12-mode'))
    assert bad_mode.status_code == 400 and bad_mode.json()['error'] == 'INVALID_MODE'

    bad_operation = post(env, '/run', run_body(READY_PROBLEM, 'x = 1', 'sample', 'bad operation id!'))
    assert bad_operation.status_code == 400
    assert bad_operation.json()['error'] == 'INVALID_OPERATION_ID'

    unknown = post(env, '/run', run_body('prog-does-not-exist', 'x = 1', 'sample', 'stage12-unknown'))
    assert unknown.status_code == 404 and unknown.json()['error'] == 'PROBLEM_NOT_FOUND'

    not_ready = post(env, '/run', run_body(SAMPLE_ONLY_PROBLEM, REFERENCE[SAMPLE_ONLY_PROBLEM], 'submit',
                                           'stage12-not-ready'))
    assert not_ready.status_code == 400
    assert not_ready.json()['error'] == 'PROBLEM_NOT_JUDGE_READY'


def test_cross_account_isolation_and_evidence(env):
    wrong = 'class Solution:\n    def twoSum(self, nums, target):\n        return []\n'
    alice = post(env, '/run', run_body(READY_SUBMIT, wrong, 'submit', 'stage12-iso-op'), user='alice')
    assert alice.status_code == 200, alice.text
    alice_body = alice.json()
    alice_attempt = alice_body['attemptId']
    alice_before = get(env, '/attempts?problemId=' + READY_SUBMIT, user='alice').json()

    # Same operationId for another account is a different attempt (never replayed).
    bob = post(env, '/run', run_body(READY_SUBMIT, REFERENCE[READY_SUBMIT], 'submit', 'stage12-iso-op'), user='bob')
    assert bob.status_code == 200, bob.text
    bob_body = bob.json()
    assert bob_body['replayed'] is False
    assert bob_body['attemptId'] != alice_attempt
    assert bob_body['status'] == 'accepted'

    # Replaying alice's operationId is idempotent and adds no second attempt.
    replay = post(env, '/run', run_body(READY_SUBMIT, wrong, 'submit', 'stage12-iso-op'), user='alice')
    assert replay.status_code == 200
    assert replay.json()['replayed'] is True
    assert replay.json()['attemptId'] == alice_attempt
    alice_after = get(env, '/attempts?problemId=' + READY_SUBMIT, user='alice').json()
    assert alice_after['count'] == alice_before['count']

    alice_attempts = {item['attemptId'] for item in alice_after['attempts']}
    bob_attempts = {item['attemptId'] for item in
                    get(env, '/attempts?problemId=' + READY_SUBMIT, user='bob').json()['attempts']}
    assert alice_attempt in alice_attempts and alice_attempt not in bob_attempts
    assert bob_body['attemptId'] in bob_attempts and bob_body['attemptId'] not in alice_attempts

    # Evidence rows never store the full code and never store hidden data.
    for item in alice_after['attempts']:
        assert set(item) >= {'attemptId', 'problemId', 'mode', 'language', 'status', 'passed',
                             'total', 'allPassed', 'codeSha256', 'codeChars', 'operationId', 'createdAt'}
        assert 'code' not in item and 'source' not in item
        assert len(item['codeSha256']) == 64
        assert item['codeChars'] == len(wrong)
    assert alice_after['attempts'][0]['codeSha256'] == hashlib.sha256(wrong.encode()).hexdigest()
    db = env.app.state.platform.db
    rows = db.all('SELECT * FROM code_practice_attempts ORDER BY rowid')
    assert rows
    for row in rows:
        dumped = json.dumps(row, ensure_ascii=False)
        assert 'class Solution' not in dumped
        assert 'tmmzuxt' not in dumped
    owner_rows = {row['owner_id'] for row in rows}
    assert len(owner_rows) == 2

    conflict = post(env, '/run', run_body(READY_SUBMIT, REFERENCE[READY_SUBMIT], 'submit', 'stage12-iso-op'),
                    user='alice')
    assert conflict.status_code == 409
    assert conflict.json()['error'] == 'IDEMPOTENCY_CONFLICT'


# ---------------------------------------------------------------------------
# Dataset contract and full reference coverage
# ---------------------------------------------------------------------------

def test_hidden_dataset_contract():
    assert DATASET['version'] == 'r5-code-1'
    assert DATASET['engine']['language'] == 'python'
    assert DATASET['stats']['totalProblems'] == 15
    assert DATASET['stats']['judgeReadyProblems'] == 10
    assert DATASET['stats']['sampleOnlyProblems'] == 5
    assert DATASET['stats']['sampleCases'] == 36
    assert DATASET['stats']['hiddenCases'] == 56
    assert set(DATASET['problems']) == set(PROBLEMS) == set(ALL_IDS)
    for problem_id, meta in DATASET['problems'].items():
        declared = PROBLEMS[problem_id]['samples']
        assert len(meta['samples']) == len(declared)
        assert meta['entry']['kind'] in ('solution-method', 'design-ops')
        assert meta['comparator'] in ('exact', 'unordered-scalars', 'unordered-pair')
        assert meta['verification']['referenceSha256'] == hashlib.sha256(
            REFERENCE[problem_id].encode('utf-8')).hexdigest()
        assert meta['verification']['referenceCaseRuns'] == len(meta['samples']) + len(meta['hidden'])
        if meta['judgeReady']:
            assert len(meta['hidden']) >= 3
            assert all('expected' in case and 'args' in case for case in meta['hidden'])
        else:
            assert meta['hidden'] == []
        assert all('expected' in case and 'args' in case for case in meta['samples'])


def test_every_problem_reference_solution_passes_samples_and_ready_submits(env):
    for problem_id in ALL_IDS:
        code = REFERENCE[problem_id]
        sample = post(env, '/run', run_body(problem_id, code, 'sample', 'ref-sample-' + problem_id))
        assert sample.status_code == 200, (problem_id, sample.text)
        body = sample.json()
        assert body['allPassed'] is True, (problem_id, body['cases'])
        assert body['passed'] == body['total'] >= 1
        if problem_id in READY_IDS:
            submit = post(env, '/run', run_body(problem_id, code, 'submit', 'ref-submit-' + problem_id))
            assert submit.status_code == 200, (problem_id, submit.text)
            submitted = submit.json()
            assert submitted['allPassed'] is True, (problem_id, submitted['cases'])
            assert submitted['passed'] == submitted['total'] >= 3
            assert all(set(case) == {'index', 'passed', 'error'} for case in submitted['cases'])
        else:
            rejected = post(env, '/run', run_body(problem_id, code, 'submit', 'ref-submit-' + problem_id))
            assert rejected.status_code == 400
            assert rejected.json()['error'] == 'PROBLEM_NOT_JUDGE_READY'


# ---------------------------------------------------------------------------
# Legacy no-account local mode still works (catalog contract fallback owner)
# ---------------------------------------------------------------------------

def test_local_user_mode_without_configured_account(tmp_path):
    app = create_app(Config(data_dir=tmp_path / 'local-data', auto_import_demo=False,
                            auto_import_stack=False, auto_import_corpus=False),
                     start_jobs=False)
    install_code_practice(app)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        token = client.get('/api/platform/bootstrap').json()['token']
        assert client.get(PREFIX + '/problems?courseId=' + COURSE_ID).status_code == 401
        response = client.post(PREFIX + '/run',
                               json=run_body(READY_PROBLEM, REFERENCE[READY_PROBLEM], 'sample', 'local-1'),
                               headers={'X-Xueya-Token': token})
        assert response.status_code == 200, response.text
        assert response.json()['allPassed'] is True
        attempts = client.get(PREFIX + '/attempts', headers={'X-Xueya-Token': token})
        assert attempts.status_code == 200
        assert attempts.json()['count'] == 1
        assert attempts.json()['attempts'][0]['operationId'] == 'local-1'


def test_install_is_idempotent(env):
    def route_paths():
        paths = []
        for route in env.app.router.routes:
            inner = getattr(route, 'original_router', None)
            if inner is not None:
                paths.extend(getattr(item, 'path', '') for item in inner.routes)
            else:
                paths.append(getattr(route, 'path', ''))
        return paths

    before = route_paths()
    install_code_practice(env.app)
    install_code_practice(env.app)
    after = route_paths()
    assert before == after
    for suffix in ('/problems', '/problems/{problem_id}', '/run', '/attempts'):
        assert after.count(PREFIX + suffix) == 1
    switch(env, 'alice')
    assert env.client.get(PREFIX + '/problems?courseId=' + COURSE_ID,
                          headers=headers(env)).status_code == 200
