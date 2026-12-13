"""Run qa-v2 audits for the R4 computer-network candidate batches (real API).

Each batch is audited in an isolated report file
backend/xueya/data/redesign/audit/audit-v2-cn-r4-<batch>.json so parallel content
agents never race on the shared audit-v2-latest.json. --merge combines every batch
report into audit-v2-cn-r4-final.json (latest record per question id wins).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import AUDIT_DIR, ROOT, WORK, load_json, write_json

BATCH_DIR = WORK / 'batches'
STATE = WORK / 'audit-state.json'
PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')


def run_batch(path, *, batch_size, workers):
    name = path.stem
    out = AUDIT_DIR / ('audit-v2-cn-r4-' + name + '.json')
    command = [PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(path),
               '--batch-size', str(batch_size), '--workers', str(workers), '--out', str(out)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=3600)
    if result.returncode != 0:
        print(result.stdout[-2000:])
        print(result.stderr[-2000:])
        raise SystemExit('audit failed for ' + name)
    tail = [line for line in result.stdout.strip().splitlines() if line.strip()]
    summary = tail[-1] if tail else '{}'
    return out, summary


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--only', default='', help='comma separated batch names (batch-01)')
    parser.add_argument('--batch-size', type=int, default=3)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--include-authored', action='store_true')
    parser.add_argument('--merge', action='store_true')
    parser.add_argument('--files', type=int, default=3, help='parallel per-file audit processes')
    options = parser.parse_args(argv)
    if options.merge:
        records = {}
        sources = []
        for path in sorted(AUDIT_DIR.glob('audit-v2-cn-r4-batch-*.json')):
            payload = load_json(path)
            sources.append({'report': path.name, 'total': payload.get('total'),
                            'approved': payload.get('approved'), 'rejected': payload.get('rejected')})
            for record in payload.get('questions') or []:
                records[record['id']] = record
        for extra in (AUDIT_DIR / 'audit-v2-cn-r4-authored.json',):
            if extra.exists():
                payload = load_json(extra)
                sources.append({'report': extra.name, 'total': payload.get('total'),
                                'approved': payload.get('approved'), 'rejected': payload.get('rejected')})
                for record in payload.get('questions') or []:
                    records[record['id']] = record
        payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
                   'model': 'mimo-v2.6-pro', 'generatedAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z'),
                   'total': len(records),
                   'approved': sum(1 for r in records.values() if r.get('verdict') == 'approved'),
                   'rejected': sum(1 for r in records.values() if r.get('verdict') != 'approved'),
                   'partyReports': sources, 'questions': sorted(records.values(), key=lambda r: r['id'])}
        target = write_json(AUDIT_DIR / 'audit-v2-cn-r4-final.json', payload)
        print(json.dumps({'merged': str(target), 'total': payload['total'], 'approved': payload['approved'],
                          'rejected': payload['rejected']}, ensure_ascii=False))
        return 0
    state = load_json(STATE) if STATE.exists() else {}
    only = [x.strip() for x in options.only.split(',') if x.strip()]
    candidates = sorted(BATCH_DIR.glob('batch-*.json'))
    if options.include_authored:
        authored = load_json(WORK / 'authored-questions.json')
        path = BATCH_DIR / 'authored.json'
        write_json(path, {'questions': authored['questions']})
        candidates.append(path)
    pending = []
    for path in candidates:
        name = path.stem
        if only and name not in only:
            continue
        if name in state and state[name].get('report'):
            print('skip', name, '(already audited)', flush=True)
            continue
        pending.append(path)
    import concurrent.futures

    def work(path):
        report, summary = run_batch(path, batch_size=options.batch_size, workers=2)
        payload = load_json(report)
        return path.stem, {'report': str(report.relative_to(ROOT)), 'total': payload.get('total'),
                           'approved': payload.get('approved'), 'rejected': payload.get('rejected')}, summary

    with concurrent.futures.ThreadPoolExecutor(max_workers=options.files) as pool:
        futures = [pool.submit(work, path) for path in pending]
        for future in concurrent.futures.as_completed(futures):
            try:
                name, entry, summary = future.result()
            except Exception as error:
                print('audit file error', type(error).__name__, str(error)[:300], flush=True)
                continue
            state[name] = entry
            write_json(STATE, state)
            print(name, entry.get('approved'), 'approved /', entry.get('total'), summary[-200:], flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
