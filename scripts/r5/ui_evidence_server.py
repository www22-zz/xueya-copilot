"""R5 live AI original exam · isolated UI-evidence server (fake provider, no paid API).

Purpose
-------
Serve the real FastAPI application (create_app, catalog + realtime AI exam job queue) on
127.0.0.1 for the Playwright UI evidence script, against an ISOLATED copy of the delivery
database under .tmp/r5-ui/db. All model calls are answered by a deterministic in-process
FakeProvider that emits valid v2-blueprint JSON (generation / independent-solve / semantic
review), so a realtime request can genuinely run to completion without any paid API call.

The delivery database and the production .xueya-data are never opened for writing: only a
sqlite backup + file tree copy into .tmp/r5-ui/db is used.

Control channel (file based, consumed by the fake provider before every call)
-----------------------------------------------------------------------------
.tmp/r5-ui/provider_control.json
    {
      "delay": 0.12,                     # seconds slept per fake model call
      "fail_kind": null,                 # "generate" | "independent-solve" | "semantic-review"
      "invalid_first_positions": [2],    # slot invalid only on its first generation round
      "invalid_always_positions": []     # slot invalid on every round (audit-retry exhausted)
    }

Observability
-------------
.tmp/r5-ui/provider_stats.json is rewritten atomically after every call:
    {"callCount": N, "counts": {...}, "calls": [{kind, positions, at}], "control": {...}}

Usage
-----
    .venv\\Scripts\\python.exe scripts/r5/ui_evidence_server.py --port 4205
    (then run scripts/r5/ui_evidence.py; it drives the browser and writes evidence)

Run flags: --reuse-db keeps the previous copy (default resets it from .tmp/delivery/db).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from backend.xueya.app import create_app  # noqa: E402
from backend.xueya.config import Config  # noqa: E402

DELIVERY_DB_DIR = ROOT / '.tmp' / 'delivery' / 'db'
UI_DIR = ROOT / '.tmp' / 'r5-ui'
DB_DIR = UI_DIR / 'db'
CONTROL_FILE = UI_DIR / 'provider_control.json'
STATS_FILE = UI_DIR / 'provider_stats.json'
DB_FILE = DB_DIR / 'workspace.sqlite'

# Isolated copy credentials (only the disposable copy is touched).
USERNAME = 'course-tester'
PASSWORD = 'R5UiExam2026a'
PASSWORD_ITERATIONS = 600000

DEFAULT_CONTROL = {
    'delay': 0.08,
    'fail_kind': None,
    'invalid_first_positions': [],
    'invalid_always_positions': [],
}


def now_text():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def write_json_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def read_control():
    try:
        value = json.loads(CONTROL_FILE.read_text(encoding='utf-8'))
        if isinstance(value, dict):
            merged = dict(DEFAULT_CONTROL)
            merged.update(value)
            return merged
    except (OSError, ValueError):
        pass
    return dict(DEFAULT_CONTROL)


def reset_control():
    write_json_atomic(CONTROL_FILE, dict(DEFAULT_CONTROL))


def copy_database():
    """Copy the delivery database (and its file tree) into the isolated UI directory."""
    if DB_DIR.exists():
        shutil.rmtree(DB_DIR)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    source = DELIVERY_DB_DIR / 'workspace.sqlite'
    if not source.exists():
        raise SystemExit('delivery database not found: %s (run the delivery migration first)' % source)
    source_connection = sqlite3.connect('file:%s?mode=ro' % source.as_posix(), uri=True)
    target_connection = sqlite3.connect(str(DB_FILE))
    try:
        source_connection.backup(target_connection)
    finally:
        target_connection.close()
        source_connection.close()
    files = DELIVERY_DB_DIR / 'files'
    if files.is_dir():
        shutil.copytree(files, DB_DIR / 'files')
    # Never carry over WAL/SHM side files from the source copy.
    for suffix in ('-wal', '-shm'):
        side = Path(str(DB_FILE) + suffix)
        if side.exists():
            side.unlink()
    return DB_FILE


def reset_isolated_account(db_file):
    """Reset the copied local account password (only the disposable .tmp copy)."""
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac('sha256', PASSWORD.encode(), bytes.fromhex(salt), PASSWORD_ITERATIONS).hex()
    record = {'username': USERNAME, 'salt': salt, 'hash': derived, 'iterations': PASSWORD_ITERATIONS}
    connection = sqlite3.connect(str(db_file))
    try:
        connection.execute(
            "INSERT INTO meta(key,value) VALUES('local-account-v1',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(record),))
        connection.commit()
    finally:
        connection.close()
    return {'username': USERNAME, 'password': PASSWORD}


class FakeProvider:
    """Deterministic external-model stand-in; emits valid blueprint JSON per stage.

    The three prompt markers are the same stages the real service sends. Generated
    questions follow the v2 slot contract (single: 4 options + 0-3 answer; short: parts
    whose points sum to the slot points). The independent-solve payload never receives
    the reference answer; the review stage sees both and always approves, which lets the
    real four-layer audit pass with genuinely recomputed questions.
    """

    def __init__(self):
        self.answers = {}
        self.invalid_done = set()
        self.calls = []
        self.lock = asyncio.Lock()

    async def generate(self, messages, **kwargs):
        control = read_control()
        system = str(messages[0].get('content') or '')
        payload = json.loads(messages[1]['content'])
        if '【原创命题】' in system:
            kind = 'generate'
        elif '【独立求解】' in system:
            kind = 'independent-solve'
        elif '【独立审校】' in system:
            kind = 'semantic-review'
        else:
            raise AssertionError('unexpected prompt: ' + system[:120])
        async with self.lock:
            self.calls.append({
                'seq': len(self.calls) + 1,
                'kind': kind,
                'positions': [int(item.get('position') or 0) for item in (payload.get('slots') or payload.get('questions') or [])],
                'at': now_text(),
            })
            self.write_stats(control)
        delay = control.get('delay') or 0
        try:
            delay = max(0.0, float(delay))
        except (TypeError, ValueError):
            delay = 0.0
        if delay:
            await asyncio.sleep(delay)
        if control.get('fail_kind') == kind:
            raise RuntimeError('fake provider injected failure: ' + kind)
        if kind == 'generate':
            content = {'questions': self.generate_questions(payload, control)}
        elif kind == 'independent-solve':
            content = {'answers': self.solve_questions(payload)}
        else:
            content = {'reviews': self.review_questions(payload)}
        return {
            'content': json.dumps(content, ensure_ascii=False),
            'model': 'fake-r5-ui-model',
            'usage': {'prompt_tokens': 120, 'completion_tokens': 60, 'total_tokens': 180},
        }

    # ----------------------------------------------------------- observability
    def counts(self):
        counts = {'generate': 0, 'independent-solve': 0, 'semantic-review': 0}
        for call in self.calls:
            counts[call['kind']] = counts.get(call['kind'], 0) + 1
        return counts

    def write_stats(self, control):
        write_json_atomic(STATS_FILE, {
            'pid': os.getpid(),
            'updatedAt': now_text(),
            'callCount': len(self.calls),
            'counts': self.counts(),
            'calls': self.calls[-800:],
            'control': control,
        })

    # ------------------------------------------------------------- generation
    def generate_questions(self, payload, control):
        output = []
        always = {int(item) for item in (control.get('invalid_always_positions') or [])}
        first = {int(item) for item in (control.get('invalid_first_positions') or [])}
        for slot in payload.get('slots') or []:
            position = int(slot['position'])
            subject = str(slot.get('subject') or '')
            invalid = position in always or (position in first and position not in self.invalid_done)
            if position in first:
                self.invalid_done.add(position)
            if slot.get('type') == 'short':
                part_points = [int(value) for value in (slot.get('partPoints') or [slot.get('points') or 1])]
                parts = []
                for index, points in enumerate(part_points):
                    parts.append({
                        'id': 'p%d' % (index + 1),
                        'label': '第%d小问：说明原理并完成计算。' % (index + 1),
                        'points': points,
                        'reference': '证据参考解答 %d-%d：按题述条件逐步推导并给出结论。' % (position, index + 1),
                    })
                prompt = ('证据题库·%s 第%d题：某系统按题述条件运行，请分小问说明原理并计算（共%d分）。'
                          '本题为无付费假 provider 生成的第%d号综合题。' % (subject, position, int(slot.get('points') or 0), position))
                self.answers[prompt] = {'type': 'short', 'parts': [part['id'] for part in parts]}
                output.append({
                    'position': position, 'type': 'short', 'subject': subject,
                    'topic': '证据考点', 'difficulty': '中等', 'prompt': prompt,
                    'parts': parts,
                    'answer': '证据参考答案 %d：分小问给出完整作答与结论。' % position,
                    'explanation': '证据评分说明 %d：按小问给分，推导完整、结论明确，仅用于 UI 证据。' % position,
                })
                continue
            answer = position % 4
            if invalid:
                output.append({
                    'position': position, 'type': 'single', 'subject': subject,
                    'topic': '证据考点', 'difficulty': '中等',
                    'prompt': '证据题库·%s 第%d题：故意生成越界答案，等待服务端审核拒绝后重试（仅用于 UI 证据）。' % (subject, position),
                    'options': ['证据选项 A', '证据选项 B', '证据选项 C', '证据选项 D'],
                    'answer': 9,
                    'explanation': '证据解析：首次生成故意越界，服务端审核拒绝后会触发重新生成。',
                })
                continue
            options = ['证据选项 %d-%d：%s相关结论 %d' % (position, index, subject, index) for index in range(4)]
            prompt = ('证据题库·%s 第%d题：某算法按题述输入依次执行，下列计算结果或判断中正确的是（ ）。'
                      '本题为无付费假 provider 生成的第%d号实时原创单选题。' % (subject, position, position))
            explanation = ('证据解析 %d：逐项代入题干条件核对%s的定义与计算过程，只有%s项满足全部条件，故选%s。'
                           % (position, subject, chr(65 + answer), chr(65 + answer)))
            self.answers[prompt] = {'type': 'single', 'answer': answer}
            output.append({
                'position': position, 'type': 'single', 'subject': subject,
                'topic': '证据考点', 'difficulty': '中等', 'prompt': prompt,
                'options': options, 'answer': answer, 'explanation': explanation,
            })
        return output

    # ---------------------------------------------------------------- solve
    def solve_questions(self, payload):
        output = []
        for question in payload.get('questions') or []:
            position = int(question['position'])
            known = self.answers.get(question.get('prompt'))
            if known is None:
                output.append({'position': position, 'derivation': '未知题目',
                               'unique': False, 'ambiguities': ['unknown-question']})
                continue
            if question.get('type') == 'single':
                output.append({
                    'position': position,
                    'derivation': '独立推导后唯一正确项为第 %s 项。' % known['answer'],
                    'optionChecks': ['A: 逐项核对', 'B: 逐项核对', 'C: 逐项核对', 'D: 逐项核对'],
                    'finalAnswer': known['answer'], 'unique': True, 'ambiguities': [],
                })
                continue
            output.append({
                'position': position,
                'derivation': '逐小问独立推导，条件充分且答案唯一。',
                'parts': {part_id: {'steps': '独立推导步骤', 'answer': '独立求解结论-' + part_id}
                          for part_id in known['parts']},
                'unique': True, 'ambiguities': [],
            })
        return output

    # --------------------------------------------------------------- review
    @staticmethod
    def review_questions(payload):
        return [{
            'position': int(question['position']),
            'semantic': 'consistent', 'teaching': 'pass',
            'finalAnswerMatches': True, 'issues': [], 'correctedAnswer': None,
        } for question in payload.get('questions') or []]


def main():
    parser = argparse.ArgumentParser(description='R5 realtime AI exam UI evidence server (fake provider).')
    parser.add_argument('--port', type=int, default=4205)
    parser.add_argument('--reuse-db', action='store_true', help='keep the existing .tmp/r5-ui/db copy')
    args = parser.parse_args()

    UI_DIR.mkdir(parents=True, exist_ok=True)
    if args.reuse_db and DB_FILE.exists():
        print('[r5-ui] reuse isolated db: %s' % DB_FILE, flush=True)
    else:
        copy_database()
        print('[r5-ui] copied delivery db -> %s' % DB_FILE, flush=True)
    account = reset_isolated_account(DB_FILE)
    reset_control()
    write_json_atomic(STATS_FILE, {'pid': os.getpid(), 'updatedAt': now_text(),
                                   'callCount': 0, 'counts': {}, 'calls': [], 'control': read_control()})
    write_json_atomic(UI_DIR / 'server_info.json', {
        'pid': os.getpid(), 'port': args.port, 'startedAt': now_text(),
        'dbFile': str(DB_FILE), 'deliveryDb': str(DELIVERY_DB_DIR / 'workspace.sqlite'),
        'provider': 'fake-r5-ui-model', 'paidApiCalls': 0, 'account': account,
        'controlFile': str(CONTROL_FILE), 'statsFile': str(STATS_FILE),
    })
    provider = FakeProvider()
    config = Config(data_dir=DB_DIR, catalog_enabled=True, model='fake-r5-ui-model',
                    auto_import_demo=False, auto_import_stack=False, auto_import_corpus=False)
    app = create_app(config, provider=provider, start_jobs=True)
    print('[r5-ui] fake provider: no real API key, no paid calls', flush=True)
    print('[r5-ui] account: %s / %s (isolated copy only)' % (account['username'], account['password']), flush=True)
    print('[r5-ui] serving http://127.0.0.1:%d' % args.port, flush=True)
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)


if __name__ == '__main__':
    main()
