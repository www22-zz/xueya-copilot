# -*- coding: utf-8 -*-
"""按文件顺序运行 audit_questions_v2（CLI 原样调用；batch-size 2 / workers 2）。

每个候选文件生成独立报告 backend/xueya/data/redesign/audit/audit-v2-dl-r4-<tag>.json，
便于按批次修复与合并；不写共享 audit-v2-latest.json，避免与其他内容 Agent 竞争。
--merge 把全部批次报告合并为 audit-v2-dl-r4-final.json（同 id 以最近一次为准）。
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

from scripts.r4.dl_common import AUDIT_DIR, ROOT, WORK, load_json, write_json

STATE = WORK / 'audit-state.json'


def run_one(path, options):
    tag = path.stem.replace('candidates-', '').replace('dl-dl-', 'dl-')
    out = AUDIT_DIR / (options.prefix + tag + '.json')
    log = WORK / ('audit-' + tag + '.log')
    command = [sys.executable, '-m', 'scripts.audit_questions_v2', '--source', 'custom',
               '--file', str(path), '--batch-size', str(options.batch_size),
               '--workers', str(options.workers), '--out', str(out)]
    print('audit', path.name, '->', out.name, flush=True)
    with log.open('w', encoding='utf-8') as stream:
        code = subprocess.run(command, cwd=str(ROOT), stdout=stream, stderr=subprocess.STDOUT).returncode
    return {'file': path.name, 'report': out.name, 'exit': code}


def merge():
    records = {}
    sources = []
    for path in sorted(AUDIT_DIR.glob('audit-v2-dl-r4-*.json')):
        if path.name == 'audit-v2-dl-r4-final.json':
            continue
        payload = load_json(path)
        sources.append({'report': path.name, 'total': payload.get('total'),
                        'approved': payload.get('approved'), 'rejected': payload.get('rejected')})
        for record in payload.get('questions') or []:
            records[record['id']] = record
    payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
               'model': 'deepseek-v4.1-flash',
               'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'total': len(records),
               'approved': sum(1 for r in records.values() if r.get('verdict') == 'approved'),
               'rejected': sum(1 for r in records.values() if r.get('verdict') != 'approved'),
               'sourceBatches': sources,
               'questions': sorted(records.values(), key=lambda r: r['id'])}
    target = write_json(AUDIT_DIR / 'audit-v2-dl-r4-final.json', payload)
    print(json.dumps({'merged': str(target), 'total': payload['total'], 'approved': payload['approved'],
                      'rejected': payload['rejected']}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--glob', default='candidates/candidates-dl-*.json')
    parser.add_argument('--prefix', default='audit-v2-dl-r4-')
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--files', type=int, default=1, help='并行审核文件数（每个文件内部 workers 仍为 2）')
    parser.add_argument('--force', action='store_true', help='忽略 audit-state 重新审核')
    parser.add_argument('--only', default='', help='逗号分隔的批次名（如 ch01）')
    parser.add_argument('--merge', action='store_true')
    parser.add_argument('--skip-merge', action='store_true')
    options = parser.parse_args(argv)
    if options.merge:
        return merge()
    files = sorted(WORK.glob(options.glob))
    if not files:
        raise SystemExit('no candidate files: ' + options.glob)
    only = [x.strip() for x in options.only.split(',') if x.strip()]
    if only:
        files = [path for path in files if any(token in path.stem for token in only)]
    state = load_json(STATE) if STATE.exists() else {}
    pending = [path for path in files if options.force or path.name not in state]
    print('files:', len(files), 'pending:', len(pending), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, options.files)) as pool:
        futures = {pool.submit(run_one, path, options): path for path in pending}
        for future in concurrent.futures.as_completed(futures):
            path = futures[future]
            try:
                entry = future.result()
            except Exception as error:
                print('audit file error', path.name, type(error).__name__, str(error)[:300], flush=True)
                continue
            report_path = AUDIT_DIR / entry['report']
            summary = {}
            if report_path.exists():
                payload = load_json(report_path)
                summary = {'total': payload.get('total'), 'approved': payload.get('approved'),
                           'rejected': payload.get('rejected')}
            state[path.name] = {**entry, **summary}
            write_json(STATE, state)
            print('done', path.name, entry['exit'], summary, flush=True)
    if not options.skip_merge and not only:
        merge()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
