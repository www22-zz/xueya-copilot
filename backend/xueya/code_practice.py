"""R5 code practice judge for the catalog programming exercises (additive module).

Scope
-----
This module backs the 15 programming exercises already published inside
backend/xueya/data/redesign/courses/data-structures.json (field "programming") with a
real editor/run/judge API. It never edits catalog_api.py: the lead wires it in with
one call after install_catalog(app):

    from .code_practice import install_code_practice
    install_code_practice(app)

HTTP surface (prefix /api/learning/space/catalog/programming):

    GET  /problems?courseId=course-data-structures     -> public problem list (no code)
    GET  /problems/{problemId}                         -> public problem detail
    GET  /problems/{problemId}/solution?language=python -> curated reference solution
    POST /run  {problemId, language, code, mode: sample|submit, operationId}
    GET  /attempts[?problemId=&limit=]                 -> own attempt evidence only

Hidden tests live server-side in
backend/xueya/data/redesign/programming-tests.json and are never returned to the
browser. "sample" mode runs only the public sample cases and reports
input/expected/actual; "submit" mode runs the hidden cases and reports only per-case
pass/fail plus an error category (syntax/runtime/timeout), never hidden inputs or
expected values.

Authentication is the catalog contract: loopback Host only, a valid X-Xueya-Token and,
when a local account is configured, a logged-in account cookie. Attempts and
idempotency keys are partitioned by the server-derived account owner; a
client-supplied owner is never accepted.

Execution model
---------------
Python is executed in a separate interpreter (sys.executable) started with
-I -B -X utf8 (isolated, no user site, no bytecode). The child runs in a throw-away
working directory under the repository .tmp/r5-code/runs directory, receives a
minimal environment, is killed after 8 seconds and its captured output is capped.
Individual cases are written back incrementally so a timeout can still report the
cases that finished before the kill.

This is local trusted execution, not a security sandbox. User code can still read the
user's files, open sockets and spawn processes; only run code you trust. Language
support is Python only by design (LANGUAGE_NOT_SUPPORTED for everything else).
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .account_scope import account_owner
from .common import AppError, digest, dumps, require, utc_now

PREFIX = '/api/learning/space/catalog/programming'
LANGUAGE = 'python'
SUPPORTED_LANGUAGES = ('python',)
CODE_TIMEOUT_SECONDS = 8.0
MAX_CODE_CHARS = 20000
MAX_CAPTURE_BYTES = 65536
MAX_RESULT_BYTES = 262144
MAX_CASE_DISPLAY_CHARS = 4000
MAX_CASES_PER_RUN = 12
MAX_ATTEMPT_LIMIT = 100
MAX_OPERATION_ID = 150
MAX_SOLUTION_CHARS = 20000
DATA_DIR = Path(__file__).with_name('data') / 'redesign'
COURSE_PATH = DATA_DIR / 'courses' / 'data-structures.json'
TESTS_PATH = DATA_DIR / 'programming-tests.json'
DATASET_VERSION = 'r5-code-1'
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUN_ROOT = REPO_ROOT / '.tmp' / 'r5-code' / 'runs'
RUN_ROOT_ENV = 'XUEYA_CODE_PRACTICE_TMP'

SECURITY_NOTE = (
    '本机可信执行：独立 Python 子进程（-I -B -X utf8、无 shell）+ 仓库 .tmp 临时目录 + '
    '最小环境变量 + 8 秒超时并强制终止 + 输出上限 64KB + 20,000 字符代码上限。'
    '这不是公开安全沙箱，用户代码仍可能访问本机文件/网络；只运行你自己信任的代码。'
    '语言仅支持 Python；隐藏测试输入/期望只存在于服务端，提交接口绝不回传。'
)

READY_NOTE = (
    '已接入隐藏测试判题：提交只返回逐例 pass/fail 与错误类别（syntax/runtime/timeout），'
    '不返回隐藏输入、期望或标准答案。'
)
SAMPLE_ONLY_NOTE = (
    '该题当前仅支持样例运行：判题未接入（缺少经参考实现执行验证的隐藏测试），'
    '因此 judgeReady=false，提交会返回 PROBLEM_NOT_JUDGE_READY。'
)

SCHEMA_STATEMENTS = (
    'CREATE TABLE IF NOT EXISTS code_practice_attempts ('
    ' id TEXT PRIMARY KEY,'
    ' owner_id TEXT NOT NULL,'
    ' operation_id TEXT NOT NULL,'
    ' problem_id TEXT NOT NULL,'
    ' mode TEXT NOT NULL,'
    ' language TEXT NOT NULL,'
    ' status TEXT NOT NULL,'
    ' passed INTEGER NOT NULL,'
    ' total INTEGER NOT NULL,'
    ' all_passed INTEGER NOT NULL,'
    ' code_sha256 TEXT NOT NULL,'
    ' code_chars INTEGER NOT NULL,'
    ' duration_ms INTEGER,'
    ' cases_json TEXT NOT NULL,'
    ' created_at TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS idx_code_practice_attempts_owner '
    'ON code_practice_attempts(owner_id, created_at)',
    'CREATE INDEX IF NOT EXISTS idx_code_practice_attempts_problem '
    'ON code_practice_attempts(owner_id, problem_id, created_at)',
    'CREATE TABLE IF NOT EXISTS code_practice_operations ('
    ' owner_id TEXT NOT NULL,'
    ' operation_id TEXT NOT NULL,'
    ' request_hash TEXT NOT NULL,'
    ' attempt_id TEXT NOT NULL,'
    ' result_json TEXT NOT NULL,'
    ' created_at TEXT NOT NULL,'
    ' PRIMARY KEY(owner_id, operation_id))',
)


# ---------------------------------------------------------------------------
# Data loading (course programming field + hidden tests)
# ---------------------------------------------------------------------------

class ProgrammingContent:
    """Read-only view over the published course programming content and tests."""

    def __init__(self):
        self._course_cache = None
        self._tests_cache = None

    @staticmethod
    def _read(path):
        require(path.is_file(), 'PROGRAMMING_CONTENT_NOT_BUILT')
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise AppError('PROGRAMMING_CONTENT_NOT_BUILT') from error
        require(isinstance(value, dict), 'PROGRAMMING_CONTENT_NOT_BUILT')
        return key, value

    def course_document(self):
        key, value = self._read(COURSE_PATH)
        cache = self._course_cache
        if cache and cache[0] == key:
            return cache[1]
        self._course_cache = (key, value)
        return value

    def tests_document(self):
        try:
            key, value = self._read(TESTS_PATH)
        except AppError:
            return {}
        cache = self._tests_cache
        if cache and cache[0] == key:
            return cache[1]
        self._tests_cache = (key, value)
        return value

    # ------------------------------------------------------------- course view
    def course(self):
        value = self.course_document()
        course = value.get('course') if isinstance(value.get('course'), dict) else {}
        return course

    def problems(self):
        value = self.course_document()
        rows = value.get('programming')
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    def programming_note(self):
        value = self.course_document()
        return value.get('programmingNote')

    def chapters(self):
        value = self.course_document()
        return [row for row in value.get('chapters') or [] if isinstance(row, dict)]

    def problem_map(self):
        return {row.get('id'): row for row in self.problems() if isinstance(row.get('id'), str)}

    def chapter_titles(self):
        return {row.get('id'): row.get('title') for row in self.chapters()}

    def node_index(self):
        index = {}
        for chapter in self.chapters():
            for node in chapter.get('nodes') or []:
                if isinstance(node, dict) and isinstance(node.get('id'), str):
                    index[node['id']] = {'id': node['id'], 'title': node.get('title'),
                                         'chapterId': chapter.get('id'), 'chapterTitle': chapter.get('title')}
        return index

    # ----------------------------------------------------------------- tests
    def tests(self):
        value = self.tests_document()
        rows = value.get('problems')
        if not isinstance(rows, dict):
            return {}
        return {problem_id: row for problem_id, row in rows.items()
                if isinstance(problem_id, str) and isinstance(row, dict)}

    def problem_meta(self, problem_id):
        meta = self.tests().get(problem_id)
        if not isinstance(meta, dict):
            return None
        entry = meta.get('entry')
        samples = meta.get('samples')
        hidden = meta.get('hidden')
        if not isinstance(entry, dict) or not isinstance(samples, list) or not isinstance(hidden, list):
            return None
        return meta

    @staticmethod
    def is_judge_ready(meta):
        return bool(meta) and bool(meta.get('judgeReady')) and len(meta.get('hidden') or []) > 0


_CONTENT = ProgrammingContent()


# ---------------------------------------------------------------------------
# Public DTO assembly
# ---------------------------------------------------------------------------

def _text(value, limit=4000):
    if not isinstance(value, str):
        return ''
    return value if len(value) <= limit else value[:limit] + '…'


def _judge_view(meta):
    if not meta:
        return {'ready': False, 'kind': 'unavailable', 'languages': list(SUPPORTED_LANGUAGES),
                'sampleCount': 0, 'hiddenTestCount': 0, 'note': SAMPLE_ONLY_NOTE}
    entry = meta.get('entry') or {}
    hidden = meta.get('hidden') or []
    samples = meta.get('samples') or []
    kind = 'design' if entry.get('kind') == 'design-ops' else 'function'
    label = entry.get('className') if kind == 'design' else (
        '%s.%s()' % (entry.get('className') or 'Solution', entry.get('method') or '?'))
    ready = ProgrammingContent.is_judge_ready(meta)
    return {
        'ready': ready,
        'kind': kind,
        'entryLabel': label,
        'languages': list(SUPPORTED_LANGUAGES),
        'sampleCount': len(samples),
        'hiddenTestCount': len(hidden) if ready else 0,
        'note': READY_NOTE if ready else SAMPLE_ONLY_NOTE,
        'policy': {
            'sample': '样例模式只运行公开样例，返回 input/expected/actual。',
            'submit': '提交模式只运行隐藏测试，逐例返回 pass/fail 与错误类别，不回传隐藏输入/期望。',
            'language': '仅 Python（本机 CPython 子进程）；其它语言明确不支持。',
        },
    }


def _runnable(meta):
    return bool(meta) and len(meta.get('samples') or []) > 0


def public_problem(problem, meta):
    chapter_titles = _CONTENT.chapter_titles()
    node_index = _CONTENT.node_index()
    chapter_id = problem.get('chapterId')
    nodes = []
    for node_id in problem.get('nodeIds') or []:
        node = node_index.get(node_id)
        nodes.append({'id': node_id, 'title': node.get('title') if node else None,
                      'chapterId': node.get('chapterId') if node else None})
    samples = []
    for sample in problem.get('samples') or []:
        if isinstance(sample, dict):
            samples.append({'input': _text(sample.get('input'), 2000),
                            'output': _text(sample.get('output'), 2000),
                            'explanation': _text(sample.get('explanation'))})
    return {
        'id': problem.get('id'),
        'title': _text(problem.get('title'), 200),
        'prompt': _text(problem.get('prompt')),
        'chapterId': chapter_id,
        'chapterTitle': chapter_titles.get(chapter_id),
        'nodeIds': list(problem.get('nodeIds') or []),
        'nodes': nodes,
        'hints': [_text(item, 600) for item in problem.get('hints') or [] if isinstance(item, str)],
        'samples': samples,
        'complexity': problem.get('complexity') if isinstance(problem.get('complexity'), dict) else None,
        'pitfalls': _text(problem.get('pitfalls')),
        'sourceQuestionId': problem.get('sourceQuestionId'),
        'sourceStatus': problem.get('sourceStatus'),
        'publishedJudgeStatus': problem.get('judgeStatus'),
        'verificationNote': _text(problem.get('verificationNote')),
        'languages': list(SUPPORTED_LANGUAGES),
        'runnable': _runnable(meta),
        'judge': _judge_view(meta),
    }


def public_problem_list(course_id):
    course = _CONTENT.course()
    actual_id = course.get('id')
    configured_id = course_id if isinstance(course_id, str) else ''
    if configured_id and configured_id != actual_id:
        return {'courseId': configured_id, 'programmingNote': None, 'count': 0, 'judgeReadyCount': 0,
                'problems': [], 'note': '该课程暂无编程实践内容',
                'limits': _limits(), 'security': _security_view()}
    problems = []
    ready = 0
    for problem in _CONTENT.problems():
        meta = _CONTENT.problem_meta(problem.get('id'))
        item = public_problem(problem, meta)
        if item['judge']['ready']:
            ready += 1
        problems.append(item)
    return {'courseId': actual_id, 'programmingNote': _text(_CONTENT.programming_note(), 1000),
            'count': len(problems), 'judgeReadyCount': ready, 'problems': problems,
            'limits': _limits(), 'security': _security_view()}


def _limits():
    return {'languages': list(SUPPORTED_LANGUAGES), 'codeMaxChars': MAX_CODE_CHARS,
            'timeoutSeconds': CODE_TIMEOUT_SECONDS, 'maxCasesPerRun': MAX_CASES_PER_RUN,
            'maxSolutionChars': MAX_SOLUTION_CHARS}


def _security_view():
    return {'execution': 'local-trusted-subprocess', 'isolation': 'separate-process-minimal-env-tempdir',
            'languageSupport': list(SUPPORTED_LANGUAGES), 'note': SECURITY_NOTE,
            'hiddenTests': 'server-side only; submit returns per-case pass/fail + error category',
            'publicSandbox': False}


def public_solution(problem_id, language):
    problem = _CONTENT.problem_map().get(problem_id)
    require(problem is not None, 'PROBLEM_NOT_FOUND')
    language = (language or LANGUAGE).strip().lower() if isinstance(language, str) else ''
    require(language in SUPPORTED_LANGUAGES, 'LANGUAGE_NOT_SUPPORTED')
    solutions = problem.get('solutions') if isinstance(problem.get('solutions'), dict) else {}
    source = solutions.get(language)
    require(isinstance(source, str) and source.strip(), 'SOLUTION_NOT_AVAILABLE')
    return {'problemId': problem_id, 'language': language,
            'solution': _text(source, MAX_SOLUTION_CHARS),
            'languages': list(SUPPORTED_LANGUAGES),
            'source': '课程原创参考实现（curated reference）',
            'note': '参考实现用于学习对照；判题使用独立的隐藏测试，不会因为参考实现写法不同而判错。'}


# ---------------------------------------------------------------------------
# Child-process execution (local trusted execution, not a sandbox)
# ---------------------------------------------------------------------------

_DRIVER_SOURCE = r'''# R5 code practice driver (server generated; never shipped to the browser)
import io
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
OUTPUT_LIMIT = 4096


class _Capped(io.TextIOBase):
    def __init__(self, limit=OUTPUT_LIMIT):
        self._limit = limit
        self._parts = []
        self._size = 0
        self.truncated = False

    def write(self, text):
        if not isinstance(text, str):
            text = str(text)
        if self._size >= self._limit:
            self.truncated = True
            return len(text)
        keep = text[:self._limit - self._size]
        self._parts.append(keep)
        self._size += len(keep)
        if len(keep) < len(text):
            self.truncated = True
        return len(text)

    def flush(self):
        return None

    def text(self):
        value = ''.join(self._parts)
        return value + ('…（输出超过上限，已截断）' if self.truncated else '')


class ListNode:
    def __init__(self, val=0, next=None):
        self.val = val
        self.next = next


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right


def _build_linked_list(values):
    if not values:
        return None
    head = tail = None
    for value in values:
        node = ListNode(value)
        if head is None:
            head = node
        else:
            tail.next = node
        tail = node
    return head


def _serialize_linked_list(node):
    seen = set()
    values = []
    while node is not None:
        marker = id(node)
        if marker in seen:
            raise RuntimeError('返回的链表中存在环')
        seen.add(marker)
        values.append(node.val)
        node = node.next
    return values


def _build_tree(values):
    if not values or values[0] is None:
        return None
    root = TreeNode(values[0])
    queue = [root]
    index = 1
    while queue and index < len(values):
        node = queue.pop(0)
        if index < len(values):
            value = values[index]
            index += 1
            if value is not None:
                node.left = TreeNode(value)
                queue.append(node.left)
        if index < len(values):
            value = values[index]
            index += 1
            if value is not None:
                node.right = TreeNode(value)
                queue.append(node.right)
    return root


def _serialize_tree(node):
    if node is None:
        return []
    values = []
    queue = [node]
    while queue:
        current = queue.pop(0)
        if current is None:
            values.append(None)
            continue
        values.append(current.val)
        queue.append(current.left)
        queue.append(current.right)
    while values and values[-1] is None:
        values.pop()
    return values


_ADAPTERS = {'raw': lambda value: value,
             'linked_list': _build_linked_list,
             'binary_tree': _build_tree}
_RESULTS = {'raw': lambda value: value,
            'linked_list': _serialize_linked_list,
            'binary_tree': _serialize_tree}


def format_error(error):
    try:
        message = str(error)
    except BaseException:
        message = '<无法格式化的异常>'
    text = type(error).__name__ + (': ' + message if message else '')
    text = ' '.join(text.split())
    return text[:400]


def _build_args(case, entry):
    adapters = entry.get('argAdapters') or []
    args = []
    for position, value in enumerate(case.get('args') or []):
        name = adapters[position] if position < len(adapters) else 'raw'
        builder = _ADAPTERS.get(name)
        if builder is None:
            raise RuntimeError('未知参数适配器: %s' % name)
        args.append(builder(value))
    return args


def _design_ops(case, entry, namespace):
    class_name = entry.get('className')
    operations = case.get('args') or []
    if not class_name:
        raise RuntimeError('缺少设计类名')
    factory = namespace.get(class_name)
    if not callable(factory):
        raise RuntimeError('未在代码中找到 class %s。' % class_name)
    if not operations or not isinstance(operations[0], list) or not operations[0]:
        raise RuntimeError('缺少操作序列')
    if operations[0][0] != class_name:
        raise RuntimeError('操作序列第一步必须是 %s()。' % class_name)
    instance = factory()
    void_ops = set(entry.get('voidOps') or [])
    outputs = []
    for operation in operations[1:]:
        if not isinstance(operation, list) or not operation:
            raise RuntimeError('非法操作')
        name = operation[0]
        method = getattr(instance, name, None)
        if not callable(method):
            raise RuntimeError('未找到方法 %s()。' % name)
        value = method(*operation[1:])
        outputs.append(None if name in void_ops else value)
    return outputs


def run_case(case, namespace, entry):
    kind = entry.get('kind')
    result_adapter = _RESULTS.get(entry.get('resultAdapter') or 'raw')
    if result_adapter is None:
        raise RuntimeError('未知返回值适配器')
    if kind == 'solution-method':
        class_name = entry.get('className') or 'Solution'
        factory = namespace.get(class_name)
        if not callable(factory):
            raise RuntimeError('未在代码中找到 class %s。' % class_name)
        instance = factory()
        method = getattr(instance, str(entry.get('method') or ''), None)
        if not callable(method):
            raise RuntimeError('未找到方法 %s()。' % entry.get('method'))
        result = method(*_build_args(case, entry))
    elif kind == 'design-ops':
        result = _design_ops(case, entry, namespace)
    else:
        raise RuntimeError('未知题型入口: %s' % kind)
    actual = result_adapter(result)
    try:
        json.dumps(actual, ensure_ascii=False)
    except (TypeError, ValueError) as error:
        raise RuntimeError('返回值无法序列化为 JSON') from error
    return actual


def write_result(value):
    path = os.path.join(BASE, 'result.json')
    temporary = path + '.tmp'
    with open(temporary, 'w', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False)
    os.replace(temporary, path)


def main():
    out = _Capped()
    err = _Capped()
    real_stdout, real_stderr = sys.stdout, sys.stderr
    try:
        with open(os.path.join(BASE, 'payload.json'), encoding='utf-8') as handle:
            payload = json.load(handle)
        with open(os.path.join(BASE, 'user_code.py'), encoding='utf-8') as handle:
            source = handle.read()
    except BaseException as error:
        write_result({'fatal': '读取运行计划失败：' + format_error(error)})
        return
    cases = payload.get('cases') or []
    entry = payload.get('entry') or {}
    namespace = {'ListNode': ListNode, 'TreeNode': TreeNode, '__name__': 'solution'}
    sys.stdout, sys.stderr = out, err
    try:
        try:
            import typing
            namespace.update({name: value for name, value in vars(typing).items()
                              if not name.startswith('_')})
        except BaseException:
            pass
        try:
            exec(compile(source, 'solution.py', 'exec'), namespace)
            import_error = None
        except BaseException as error:
            import_error = format_error(error)
        results = []
        for case in cases:
            index = case.get('index')
            if import_error is not None:
                results.append({'index': index, 'error': {'category': 'runtime', 'message': import_error}})
            else:
                started = time.perf_counter()
                try:
                    actual = run_case(case, namespace, entry)
                    results.append({'index': index, 'actual': actual,
                                    'durationMs': round((time.perf_counter() - started) * 1000, 2)})
                except BaseException as error:
                    results.append({'index': index,
                                    'error': {'category': 'runtime', 'message': format_error(error)},
                                    'durationMs': round((time.perf_counter() - started) * 1000, 2)})
            write_result({'cases': results, 'pending': True})
        write_result({'cases': results, 'stdout': out.text(), 'stderr': err.text()})
    finally:
        sys.stdout, sys.stderr = real_stdout, real_stderr


main()
'''


def _run_root():
    configured = os.environ.get(RUN_ROOT_ENV)
    root = Path(configured).expanduser() if configured else DEFAULT_RUN_ROOT
    root.mkdir(parents=True, exist_ok=True)
    return root


def _make_workspace():
    root = _run_root().resolve()
    for _ in range(20):
        candidate = root / ('run-' + secrets.token_hex(8))
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate
    raise AppError('CODE_PRACTICE_TMP_FAILED')


def _child_environment(directory):
    environment = {'TEMP': str(directory), 'TMP': str(directory),
                   'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8',
                   'PYTHONUTF8': '1'}
    for name in ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'OS',
                 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE'):
        value = os.environ.get(name)
        if value:
            environment[name] = value
    return environment


def _trim(text, limit=MAX_CAPTURE_BYTES):
    text = text or ''
    if len(text) <= limit:
        return text
    return text[:limit] + '\n…（已截断）'


def _syntax_error(source):
    try:
        ast.parse(source)
    except SyntaxError as error:
        line = error.lineno or 0
        message = ' '.join((error.msg or 'invalid syntax').split())[:200]
        return 'SyntaxError: %s（第 %s 行）' % (message, line) if line else 'SyntaxError: %s' % message
    except (ValueError, MemoryError, RecursionError):
        return 'SyntaxError: 代码无法解析'
    return None


def execute_cases(code, entry, cases, timeout_seconds=CODE_TIMEOUT_SECONDS):
    """Run the given cases against code in one isolated child interpreter."""
    directory = _make_workspace()
    started = time.perf_counter()
    try:
        root = directory
        (root / 'driver.py').write_text(_DRIVER_SOURCE, encoding='utf-8')
        payload = {'entry': entry, 'cases': cases}
        (root / 'payload.json').write_text(dumps(payload), encoding='utf-8')
        (root / 'user_code.py').write_text(code, encoding='utf-8')
        command = [sys.executable or 'python', '-I', '-B', '-X', 'utf8', str(root / 'driver.py')]
        completed = None
        timed_out = False
        try:
            completed = subprocess.run(command, cwd=str(root), env=_child_environment(root),
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, timeout=max(0.2, float(timeout_seconds)),
                                       check=False)
        except subprocess.TimeoutExpired:
            timed_out = True
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        raw = b''
        result_path = root / 'result.json'
        if result_path.is_file():
            try:
                raw = result_path.read_bytes()[:MAX_RESULT_BYTES]
            except OSError:
                raw = b''
        value = {}
        if raw:
            try:
                value = json.loads(raw.decode('utf-8', errors='replace'))
            except (ValueError, TypeError):
                value = {}
        if not isinstance(value, dict):
            value = {}
        stderr_text = ''
        if completed is not None and completed.stderr:
            stderr_text = completed.stderr.decode('utf-8', errors='replace')
        stdout_text = ''
        if completed is not None and completed.stdout:
            stdout_text = completed.stdout.decode('utf-8', errors='replace')
        fatal = value.get('fatal') if isinstance(value.get('fatal'), str) else None
        if fatal is None and not timed_out and completed is not None and 'cases' not in value:
            diagnostic = (stderr_text or stdout_text).strip().splitlines()
            fatal = '本地执行器未返回结果' + ('：' + diagnostic[-1][:300] if diagnostic else '。')
        return {'timedOut': timed_out, 'durationMs': elapsed,
                'cases': [item for item in value.get('cases') or [] if isinstance(item, dict)],
                'fatal': fatal,
                'stdout': _trim(stdout_text), 'stderr': _trim(stderr_text)}
    finally:
        shutil.rmtree(str(directory), ignore_errors=True)


# ---------------------------------------------------------------------------
# Comparison + rendering (parent side; hidden expectations never enter the child)
# ---------------------------------------------------------------------------

def _equal(expected, actual):
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return float(expected) == float(actual)
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            _equal(left, right) for left, right in zip(expected, actual))
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return False
        return all(_equal(expected[key], actual[key]) for key in expected)
    if expected is None or actual is None:
        return expected is actual
    return type(expected) is type(actual) and expected == actual


def _json_key(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def compare(comparator, expected, actual):
    if comparator == 'unordered-scalars':
        if not isinstance(expected, list) or not isinstance(actual, list):
            return False
        return sorted(_json_key(item) for item in expected) == sorted(_json_key(item) for item in actual)
    if comparator == 'unordered-pair':
        if not isinstance(expected, list) or not isinstance(actual, list):
            return False
        if len(expected) != 2 or len(actual) != 2:
            return False
        return sorted(_json_key(item) for item in expected) == sorted(_json_key(item) for item in actual)
    return _equal(expected, actual)


def _display(value):
    if value is None:
        return None
    try:
        return _text(json.dumps(value, ensure_ascii=False), MAX_CASE_DISPLAY_CHARS)
    except (TypeError, ValueError):
        return _text(str(value), MAX_CASE_DISPLAY_CHARS)


def render_input(entry, args):
    if entry.get('kind') == 'design-ops':
        pieces = []
        for operation in args or []:
            if not isinstance(operation, list) or not operation:
                continue
            pieces.append('%s(%s)' % (operation[0], ', '.join(_display(value) or 'null'
                                                              for value in operation[1:])))
        return _text('; '.join(pieces), MAX_CASE_DISPLAY_CHARS)
    names = entry.get('argNames') or []
    pieces = []
    for position, value in enumerate(args or []):
        name = names[position] if position < len(names) else 'arg%s' % position
        pieces.append('%s = %s' % (name, _display(value) if value is not None else 'null'))
    return _text(', '.join(pieces), MAX_CASE_DISPLAY_CHARS)


def _code_hash(source):
    """Stable evidence digest of the submitted code (the code itself is never stored)."""
    return hashlib.sha256(source.encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# Judge service: validation, execution, evidence and idempotency
# ---------------------------------------------------------------------------

class CodePracticeService:
    """Judging, attempt evidence and operationId idempotency for one platform DB."""

    def __init__(self, db, *, timeout_seconds=CODE_TIMEOUT_SECONDS):
        self.db = db
        self.timeout_seconds = float(timeout_seconds)
        self._schema_ready = False

    def ensure_schema(self):
        if self._schema_ready:
            return self
        with self.db.transaction():
            for statement in SCHEMA_STATEMENTS:
                self.db.execute(statement)
        self._schema_ready = True
        return self

    # ------------------------------------------------------------- validation
    @staticmethod
    def _problem(value):
        problem_id = value.get('problemId')
        require(isinstance(problem_id, str) and 0 < len(problem_id) <= 150
                and bool(re.fullmatch(r'[\w.:-]+', problem_id)), 'PROBLEM_NOT_FOUND')
        problem = _CONTENT.problem_map().get(problem_id)
        require(problem is not None, 'PROBLEM_NOT_FOUND')
        return problem_id, problem

    @staticmethod
    def _language(value):
        language = value.get('language')
        require(isinstance(language, str) and bool(language.strip()), 'LANGUAGE_NOT_SUPPORTED')
        language = language.strip().lower()
        require(language in SUPPORTED_LANGUAGES, 'LANGUAGE_NOT_SUPPORTED')
        return language

    @staticmethod
    def _mode(value):
        mode = value.get('mode')
        require(mode in ('sample', 'submit'), 'INVALID_MODE')
        return mode

    @staticmethod
    def _code(value):
        code = value.get('code')
        require(isinstance(code, str), 'INVALID_CODE')
        require(len(code) > 0, 'INVALID_CODE')
        require('\x00' not in code, 'INVALID_CODE')
        require(len(code) <= MAX_CODE_CHARS, 'CODE_TOO_LARGE')
        return code

    @staticmethod
    def _operation_id(value):
        operation_id = value.get('operationId')
        require(isinstance(operation_id, str) and 0 < len(operation_id) <= MAX_OPERATION_ID
                and bool(re.fullmatch(r'[\w.:-]+', operation_id)), 'INVALID_OPERATION_ID')
        return operation_id

    # ------------------------------------------------------------------ run
    def run(self, owner_id, value):
        self.ensure_schema()
        problem_id, problem = self._problem(value)
        language = self._language(value)
        mode = self._mode(value)
        code = self._code(value)
        operation_id = self._operation_id(value)
        meta = _CONTENT.problem_meta(problem_id)
        if mode == 'submit':
            require(ProgrammingContent.is_judge_ready(meta), 'PROBLEM_NOT_JUDGE_READY')
            cases = list(meta.get('hidden') or [])
        else:
            require(_runnable(meta), 'PROBLEM_NOT_SAMPLE_RUNNABLE')
            cases = list(meta.get('samples') or [])
        require(0 < len(cases) <= MAX_CASES_PER_RUN, 'PROGRAMMING_TESTS_INVALID')
        entry = meta.get('entry') if isinstance(meta.get('entry'), dict) else {}
        entry = {key: entry.get(key) for key in
                 ('kind', 'className', 'method', 'argAdapters', 'resultAdapter', 'voidOps', 'argNames')}
        comparator = meta.get('comparator') if isinstance(meta.get('comparator'), str) else 'exact'
        request_hash = digest({'kind': 'code-practice-run', 'problemId': problem_id, 'mode': mode,
                               'language': language, 'code': digest({'source': code}),
                               'dataset': DATASET_VERSION, 'engine': 1})
        with self.db.transaction():
            existing = self.db.one('SELECT request_hash,result_json FROM code_practice_operations '
                                   'WHERE owner_id=? AND operation_id=?', (owner_id, operation_id))
        if existing:
            require(existing.get('request_hash') == request_hash, 'IDEMPOTENCY_CONFLICT')
            result = json.loads(existing['result_json'])
            result['replayed'] = True
            return result
        started = time.perf_counter()
        syntax = _syntax_error(code)
        if syntax:
            executed = {'timedOut': False, 'cases': [], 'fatal': None, 'syntax': syntax}
        else:
            prepared = [{'index': index, 'args': case.get('args') or []}
                        for index, case in enumerate(cases)]
            executed = execute_cases(code, entry, prepared, self.timeout_seconds)
        result = self._assemble(problem, problem_id, meta, mode, language, cases,
                                comparator, executed, started)
        result['operationId'] = operation_id
        result['replayed'] = False
        with self.db.transaction():
            stored = self.db.one('SELECT request_hash,result_json FROM code_practice_operations '
                                 'WHERE owner_id=? AND operation_id=?', (owner_id, operation_id))
            if stored:
                require(stored.get('request_hash') == request_hash, 'IDEMPOTENCY_CONFLICT')
                replay = json.loads(stored['result_json'])
                replay['replayed'] = True
                return replay
            stamp = result['createdAt']
            attempt_id = 'cpa-' + digest([owner_id, operation_id, request_hash, stamp])[:40]
            result['attemptId'] = attempt_id
            case_evidence = [{'index': item['index'], 'passed': item['passed'], 'error': item['error']}
                             for item in result['cases']]
            self.db.execute(
                'INSERT INTO code_practice_attempts(id,owner_id,operation_id,problem_id,mode,language,'
                'status,passed,total,all_passed,code_sha256,code_chars,duration_ms,cases_json,created_at) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (attempt_id, owner_id, operation_id, problem_id, mode, language, result['status'],
                 result['passed'], result['total'], 1 if result['allPassed'] else 0,
                 _code_hash(code), len(code), int(result['durationMs']),
                 dumps(case_evidence), stamp))
            self.db.execute('INSERT INTO code_practice_operations(owner_id,operation_id,request_hash,'
                            'attempt_id,result_json,created_at) VALUES(?,?,?,?,?,?)',
                            (owner_id, operation_id, request_hash, attempt_id, dumps(result), stamp))
        return result

    def _assemble(self, problem, problem_id, meta, mode, language, cases, comparator,
                  executed, started):
        syntax = executed.get('syntax')
        timed_out = bool(executed.get('timedOut'))
        fatal = executed.get('fatal')
        entries = {}
        for item in executed.get('cases') or []:
            index = item.get('index')
            if isinstance(index, int):
                entries[index] = item
        output_cases = []
        passed = 0
        categories = set()
        for index, case in enumerate(cases):
            expected = case.get('expected')
            item = entries.get(index)
            actual = None
            error = None
            passed_case = False
            duration = None
            message = None
            if syntax:
                error = 'syntax'
            elif item is None:
                error = 'timeout' if (timed_out or fatal) else 'runtime'
            else:
                duration = item.get('durationMs')
                failure = item.get('error')
                if isinstance(failure, dict):
                    category = failure.get('category')
                    error = category if category in ('syntax', 'runtime', 'timeout') else 'runtime'
                    message = failure.get('message')
                else:
                    actual = item.get('actual')
                    passed_case = compare(comparator, expected, actual)
            if error is not None:
                categories.add(error)
                passed_case = False
            if passed_case:
                passed += 1
            if mode == 'sample':
                output_cases.append({
                    'index': index,
                    'input': render_input(meta.get('entry') or {}, case.get('args') or []),
                    'expected': _display(expected),
                    'actual': _display(actual) if actual is not None else None,
                    'passed': passed_case,
                    'error': None if error is None else {
                        'category': error,
                        'message': _sample_error_message(error, syntax, fatal, timed_out, message)},
                    'durationMs': duration,
                })
            else:
                output_cases.append({'index': index, 'passed': passed_case, 'error': error})
        total = len(cases)
        if syntax:
            status = 'syntax-error'
        elif timed_out and len(entries) < total:
            status = 'timeout'
        elif passed == total:
            status = 'accepted'
        elif 'runtime' in categories:
            status = 'runtime-error'
        else:
            status = 'wrong-answer'
        judge_ready = ProgrammingContent.is_judge_ready(meta)
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        result = {
            'mode': mode,
            'problemId': problem_id,
            'title': _text(problem.get('title'), 200),
            'language': language,
            'judgeReady': judge_ready,
            'status': status,
            'passed': passed,
            'total': total,
            'allPassed': passed == total and total > 0,
            'cases': output_cases,
            'durationMs': duration_ms,
            'createdAt': utc_now(),
            'execution': {
                'engine': 'local-trusted-subprocess',
                'timeoutSeconds': self.timeout_seconds,
                'maxCodeChars': MAX_CODE_CHARS,
                'outputLimitBytes': MAX_CAPTURE_BYTES,
                'isolatedProcess': True,
                'shell': False,
                'languageSupport': list(SUPPORTED_LANGUAGES),
                'publicSandbox': False,
                'note': SECURITY_NOTE,
            },
        }
        if mode == 'sample':
            result['judge'] = {'mode': 'sample', 'sampleCount': total,
                               'note': '样例运行只执行公开样例；隐藏测试不会在样例模式中执行。'}
        else:
            result['judge'] = {'mode': 'submit', 'hiddenTestCount': total,
                               'note': '提交模式逐例返回 pass/fail 与错误类别，不返回隐藏输入、期望或标准答案。'}
        return result

    # -------------------------------------------------------------- evidence
    def attempts(self, owner_id, *, problem_id=None, limit=50):
        self.ensure_schema()
        limit = max(1, min(MAX_ATTEMPT_LIMIT, int(limit)))
        if problem_id:
            rows = self.db.all('SELECT * FROM code_practice_attempts WHERE owner_id=? AND problem_id=? '
                               'ORDER BY created_at DESC, rowid DESC LIMIT ?', (owner_id, problem_id, limit))
        else:
            rows = self.db.all('SELECT * FROM code_practice_attempts WHERE owner_id=? '
                               'ORDER BY created_at DESC, rowid DESC LIMIT ?', (owner_id, limit))
        return {'count': len(rows), 'attempts': [self._attempt_view(row) for row in rows],
                'policy': {'owner': '只返回当前登录账号自己的 attempt 证据，跨账号不可见。',
                           'code': '证据只保存代码 sha256 与字符数，不保存完整代码。',
                           'hidden': '证据不包含隐藏测试输入/期望。'}}

    @staticmethod
    def _attempt_view(row):
        try:
            cases = json.loads(row.get('cases_json') or '[]')
        except (ValueError, TypeError):
            cases = []
        return {'attemptId': row.get('id'), 'problemId': row.get('problem_id'),
                'mode': row.get('mode'), 'language': row.get('language'),
                'status': row.get('status'), 'passed': row.get('passed'), 'total': row.get('total'),
                'allPassed': bool(row.get('all_passed')), 'codeSha256': row.get('code_sha256'),
                'codeChars': row.get('code_chars'), 'durationMs': row.get('duration_ms'),
                'operationId': row.get('operation_id'), 'createdAt': row.get('created_at'),
                'cases': cases if isinstance(cases, list) else []}


def _sample_error_message(error, syntax, fatal, timed_out, message):
    if error == 'syntax' and isinstance(syntax, str):
        return syntax
    if isinstance(message, str) and message:
        return _text(message, 400)
    if error == 'timeout':
        return '运行超过 %s 秒，已强制终止子进程。' % int(CODE_TIMEOUT_SECONDS)
    if fatal:
        return _text(fatal, 400)
    if error == 'runtime':
        return '本地执行器未返回该用例的结果。'
    return None


# ---------------------------------------------------------------------------
# HTTP installation (single-line wiring by the lead)
# ---------------------------------------------------------------------------

class _TokenMissing(Exception):
    """Missing/invalid app token; mapped to 401 like the billable middleware."""


def install_code_practice(app):
    """Mount the R5 code practice router (one-line integration by the lead)."""
    from .app import json_body, success

    if getattr(app.state, 'code_practice_installed', False):
        return app
    app.state.code_practice_installed = True

    async def token_missing_handler(request, error):
        return JSONResponse({'ok': False, 'error': 'AUTH_REQUIRED'}, status_code=401)

    app.add_exception_handler(_TokenMissing, token_missing_handler)
    router = APIRouter(prefix=PREFIX)

    def authorize(request: Request):
        require(bool(re.fullmatch(r'(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?',
                                  request.headers.get('host', ''))), 'ORIGIN_FORBIDDEN')
        supplied = request.headers.get('origin')
        require(not supplied or supplied == str(request.base_url).rstrip('/'), 'ORIGIN_FORBIDDEN')
        expected = getattr(app.state, 'token', '') or ''
        supplied_token = request.headers.get('x-xueya-token', '')
        if not expected or not secrets.compare_digest(supplied_token, expected):
            raise _TokenMissing()
        return True

    def owner(request: Request) -> str:
        account = getattr(app.state, 'account', None)
        if account is not None and account.record():
            require(account.authorized(request), 'AUTH_REQUIRED')
            record = account.current(request)
            require(record is not None, 'AUTH_REQUIRED')
            return account_owner(record)
        return 'local-user'

    def service() -> CodePracticeService:
        platform = getattr(app.state, 'platform', None)
        require(platform is not None, 'PLATFORM_DISABLED')
        timeout = getattr(app.state, 'code_practice_timeout_seconds', CODE_TIMEOUT_SECONDS)
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = CODE_TIMEOUT_SECONDS
        timeout = max(0.2, min(30.0, timeout))
        current = getattr(app.state, 'code_practice_service', None)
        if current is None or current.db is not platform.db or current.timeout_seconds != timeout:
            current = CodePracticeService(platform.db, timeout_seconds=timeout)
            app.state.code_practice_service = current
        return current

    def int_param(request, name, fallback, maximum):
        raw = request.query_params.get(name)
        if raw is None or raw == '':
            return fallback
        try:
            value = int(raw)
        except ValueError as error:
            raise AppError('INVALID_LIMIT') from error
        require(1 <= value <= maximum, 'INVALID_LIMIT')
        return value

    @router.get('/problems')
    async def problems(request: Request):
        authorize(request)
        owner(request)
        course_id = request.query_params.get('courseId') or ''
        return success(**public_problem_list(course_id))

    @router.get('/problems/{problem_id}')
    async def problem_detail(request: Request, problem_id: str):
        authorize(request)
        owner(request)
        problem = _CONTENT.problem_map().get(problem_id)
        require(problem is not None, 'PROBLEM_NOT_FOUND')
        payload = public_problem(problem, _CONTENT.problem_meta(problem_id))
        payload['solutions'] = {'languages': list(SUPPORTED_LANGUAGES),
                                'endpoint': '%s/problems/%s/solution?language=python' % (PREFIX, problem_id)}
        payload['attemptsEndpoint'] = '%s/attempts?problemId=%s' % (PREFIX, problem_id)
        return success(problem=payload)

    @router.get('/problems/{problem_id}/solution')
    async def problem_solution(request: Request, problem_id: str):
        authorize(request)
        owner(request)
        language = request.query_params.get('language') or LANGUAGE
        return success(**public_solution(problem_id, language))

    @router.post('/run')
    async def run(request: Request):
        authorize(request)
        who = owner(request)
        value = await json_body(request, 131072)
        result = await asyncio.to_thread(service().run, who, value)
        return success(**result)

    @router.get('/attempts')
    async def attempts(request: Request):
        authorize(request)
        who = owner(request)
        problem_id = request.query_params.get('problemId') or None
        if problem_id:
            problem_id = problem_id.strip()
            require(0 < len(problem_id) <= 150 and bool(re.fullmatch(r'[\w.:-]+', problem_id)),
                    'INVALID_ID')
        limit = int_param(request, 'limit', 50, MAX_ATTEMPT_LIMIT)
        return success(**await asyncio.to_thread(service().attempts, who, problem_id=problem_id, limit=limit))

    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
    return app
