# -*- coding: utf-8 -*-
"""按文件顺序运行 audit_questions_v2（CLI 原样调用；batch-size 2 / workers 2）。

每个候选文件生成独立报告 backend/xueya/data/redesign/audit/audit-v2-db-r4-<tag>.json，
便于按批次修复与合并。stdout 记录到 .tmp/r4-db/audit-<tag>.log。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
WORK = ROOT / '.tmp' / 'r4-db'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', default='candidates', help='相对 .tmp/r4-db 的候选目录')
    parser.add_argument('--glob', default='candidates-c*.json')
    parser.add_argument('--prefix', default='audit-v2-db-r4-')
    parser.add_argument('--tag-from', default='db-')
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    options = parser.parse_args(argv)
    files = sorted((WORK / options.dir).glob(options.glob))
    if not files:
        raise SystemExit('no candidate files: ' + options.glob)
    print('batches:', len(files), flush=True)
    summary = []
    for path in files:
        tag = path.stem
        if tag.startswith(options.tag_from):
            tag = tag[len(options.tag_from):]
        tag = tag.replace('candidates-', '')
        out = AUDIT_DIR / (options.prefix + tag + '.json')
        log = WORK / ('audit-' + tag + '.log')
        print('audit', path.name, '->', out.name, flush=True)
        command = [sys.executable, '-m', 'scripts.audit_questions_v2', '--source', 'custom',
                   '--file', str(path), '--batch-size', str(options.batch_size),
                   '--workers', str(options.workers), '--out', str(out)]
        with log.open('w', encoding='utf-8') as stream:
            code = subprocess.run(command, cwd=str(ROOT), stdout=stream, stderr=subprocess.STDOUT).returncode
        summary.append({'file': path.name, 'report': out.name, 'exit': code})
        print('done', path.name, 'exit', code, flush=True)
    print(summary, flush=True)
    return 0 if all(item['exit'] == 0 for item in summary) else 1


if __name__ == '__main__':
    raise SystemExit(main())
