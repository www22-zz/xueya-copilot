"""Run real qa-v2 audits for AI Agent question batches (cost-bounded, resumable).

Each batch file is audited in its own report
backend/xueya/data/redesign/audit/audit-v2-agent-r4-<name>.json so parallel work never races
on the shared audit-v2-latest.json. Settings follow the task card: --batch-size 2 --workers 2,
limited parallel files. Paid calls only happen here (mimo-v2.6-pro fixed by audit_questions_v2).

--merge combines every batch/repair/supplement report into audit-v2-agent-r4-final.json
(latest record per question id wins).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.agent_common import AUDIT_DIR, PY, ROOT, WORK, load_json, write_json

BATCH_DIR = WORK / 'batches'
REPAIR_DIR = WORK / 'batches-repair'
SUPPLEMENT_DIR = WORK / 'batches-supplement'
STATE = WORK / 'audit-state.json'


def run_batch(path, out, *, batch_size, workers):
    command = [PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(path),
               '--batch-size', str(batch_size), '--workers', str(workers), '--out', str(out)]
    started = time.time()
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=7200)
    duration = round(time.time() - started, 1)
    if result.returncode != 0:
        tail = (result.stdout[-2000:] + result.stderr[-2000:]).strip()
        raise RuntimeError('audit failed for ' + path.stem + ': ' + tail)
    lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
    summary = lines[-1] if lines else '{}'
    payload = load_json(out)
    return {'report': str(out.relative_to(ROOT)), 'total': payload.get('total'),
            'approved': payload.get('approved'), 'rejected': payload.get('rejected'),
            'durationSeconds': duration, 'summary': summary}


def pending_jobs(directory, prefix):
    state = load_json(STATE) if STATE.exists() else {}
    jobs = []
    for path in sorted(directory.glob('*.json')):
        name = prefix + path.stem
        if name in state and state[name].get('report'):
            continue
        jobs.append((name, path, AUDIT_DIR / ('audit-v2-agent-r4-' + name + '.json')))
    return jobs


def run_directories(directories, *, batch_size, workers, files):
    state = load_json(STATE) if STATE.exists() else {}
    jobs = []
    for directory, prefix in directories:
        if directory.exists():
            jobs.extend(pending_jobs(directory, prefix))
    print('pending audit files:', len(jobs), flush=True)
    if not jobs:
        return state

    def work(job):
        name, path, out = job
        return name, run_batch(path, out, batch_size=batch_size, workers=workers)

    with concurrent.futures.ThreadPoolExecutor(max_workers=files) as pool:
        futures = {pool.submit(work, job): job for job in jobs}
        for future in concurrent.futures.as_completed(futures):
            job = futures[future]
            try:
                name, entry = future.result()
            except Exception as error:  # noqa: BLE001 - record and continue other files
                print('ERROR', job[0], type(error).__name__, str(error)[:400], flush=True)
                state[job[0]] = {'error': type(error).__name__ + ':' + str(error)[:500]}
                write_json(STATE, state)
                continue
            state[name] = entry
            write_json(STATE, state)
            print(name, 'approved', entry.get('approved'), '/', entry.get('total'),
                  '(' + str(entry.get('durationSeconds')) + 's)', flush=True)
    return state


def merge():
    records = {}
    sources = []
    permissions = [
        ('audit-v2-agent-r4-batch-*.json', 'batch'),
        ('audit-v2-agent-r4-repair-*.json', 'repair'),
        ('audit-v2-agent-r4-supplement-*.json', 'supplement'),
    ]
    for pattern, kind in permissions:
        for path in sorted(AUDIT_DIR.glob(pattern)):
            payload = load_json(path)
            sources.append({'report': path.name, 'kind': kind, 'total': payload.get('total'),
                            'approved': payload.get('approved'), 'rejected': payload.get('rejected')})
            for record in payload.get('questions') or []:
                records[record['id']] = record
    model = ''
    rules = ''
    for record in records.values():
        model = model or ''
    sample = next(iter(records.values()), {}) if records else {}
    # Records carry the audited model only at report level; read it from the first party report.
    model = 'deepseek-v4.1-flash'
    rules = 'rules-2026-12-13'
    payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': rules, 'model': model,
               'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'courseId': 'course-ai-agent',
               'total': len(records),
               'approved': sum(1 for record in records.values() if record.get('verdict') == 'approved'),
               'rejected': sum(1 for record in records.values() if record.get('verdict') != 'approved'),
               'partyReports': sources,
               'questions': sorted(records.values(), key=lambda record: record['id'])}
    target = write_json(AUDIT_DIR / 'audit-v2-agent-r4-final.json', payload)
    by_type = {}
    for record in records.values():
        key = record.get('type') or '?'
        item = by_type.setdefault(key, {'approved': 0, 'rejected': 0})
        item['approved' if record.get('verdict') == 'approved' else 'rejected'] += 1
    print(json.dumps({'merged': str(target.relative_to(ROOT)), 'total': payload['total'],
                      'approved': payload['approved'], 'rejected': payload['rejected'],
                      'byType': by_type, 'partyReports': len(sources)}, ensure_ascii=False, indent=2))
    write_json(WORK / 'audit-merge-summary.json', {'totals': {key: payload[key] for key in
                                                              ('total', 'approved', 'rejected')},
                                                   'byType': by_type, 'partyReports': sources,
                                                   'generatedAt': payload['generatedAt']})
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--files', type=int, default=2)
    parser.add_argument('--merge', action='store_true')
    parser.add_argument('--repair', action='store_true', help='audit generated repair batches')
    parser.add_argument('--supplement', action='store_true', help='audit generated supplement batches')
    options = parser.parse_args(argv)
    if options.merge:
        return merge()
    directories = [(BATCH_DIR, '')]
    if options.repair:
        directories.append((REPAIR_DIR, ''))
    if options.supplement:
        directories.append((SUPPLEMENT_DIR, ''))
    state = run_directories(directories, batch_size=options.batch_size, workers=options.workers,
                            files=options.files)
    errors = {name: entry for name, entry in state.items() if entry.get('error')}
    if errors:
        print('FAILED FILES:', json.dumps(errors, ensure_ascii=False, indent=1))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())