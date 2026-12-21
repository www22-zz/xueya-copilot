# -*- coding: utf-8 -*-
"""批量运行 R4 机器学习候选题的 qa-v2.0 真实审核（scripts.audit_questions_v2）。

前置：DeepSeek API 可用且已获授权。审核固定 STRONG_MODEL=mimo-v2.6-pro（由
audit_questions_v2 决定），默认 --batch-size 2 --workers 2。逐章生成报告
backend/xueya/data/redesign/audit/audit-v2-ml-r4-<chapter>.json；
rejected 按 failureReasons 修题后可用 --input + --ids 定向重审（只重审失败 id）。

用法：
  python -m scripts.r4.ml_audit_all                     # 10 章顺序审核，跳过已存在报告
  python -m scripts.r4.ml_audit_all --force             # 强制重审全部章
  python -m scripts.r4.ml_audit_all --input .tmp/r4-ml/fix-01.json --ids ml-c01-n01-q1,ml-c02-n03-q2 --out-report audit-v2-ml-r4-fix-01.json
  python -m scripts.r4.ml_audit_all --assemble-only     # 仅重新组装逐章 candidates
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.r4.ml_generate import GEN, WORK, assemble, load  # noqa: E402

AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
RUN_LOG = WORK / 'audit-run-log.json'


def run_audit(candidates_file, report_name, batch_size, workers, ids=''):
    report = AUDIT_DIR / report_name
    command = [sys.executable, '-m', 'scripts.audit_questions_v2', '--source', 'custom',
               '--file', str(candidates_file), '--batch-size', str(batch_size),
               '--workers', str(workers), '--out', str(report)]
    if ids:
        command.extend(['--ids', ids])
    started = time.time()
    print('$', ' '.join(command), flush=True)
    completed = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                               encoding='utf-8', errors='replace')
    record = {'candidates': str(candidates_file), 'report': str(report), 'ids': ids,
              'exitCode': completed.returncode, 'elapsedSeconds': round(time.time() - started, 1),
              'stdoutTail': completed.stdout[-3000:], 'stderrTail': completed.stderr[-2000:]}
    if completed.returncode != 0:
        print(json.dumps({'error': 'audit failed', **record}, ensure_ascii=False), flush=True)
    else:
        summary = {}
        if report.exists():
            payload = json.loads(report.read_text(encoding='utf-8'))
            summary = {'total': payload.get('total'), 'approved': payload.get('approved'),
                       'rejected': payload.get('rejected')}
        record['summary'] = summary
        print(json.dumps({'report': report.name, **summary}, ensure_ascii=False), flush=True)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chapters', default='')
    parser.add_argument('--input', default='')
    parser.add_argument('--ids', default='')
    parser.add_argument('--out-report', default='')
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--assemble-only', action='store_true')
    parser.add_argument('--run-log', default=str(RUN_LOG))
    options = parser.parse_args(argv)
    outline, content, plan, nodes, chapters = load()
    # 用最新 .tmp/r4-ml/gen/<node>.json 重新组装逐章 candidates（修题后保持一致）
    stats = assemble(plan, nodes, content, WORK)
    print(json.dumps({'assembled': stats['total'], 'chapters': [c['chapter'] for c in stats['chapters']]},
                     ensure_ascii=False))
    if options.assemble_only:
        return 0
    log = []
    if options.input:
        if not options.out_report:
            raise SystemExit('--out-report is required with --input')
        log.append(run_audit(Path(options.input), options.out_report,
                             options.batch_size, options.workers, options.ids))
    else:
        wanted = list(chapters)
        if options.chapters:
            selected = {item.strip() for item in options.chapters.split(',') if item.strip()}
            wanted = [chapter for chapter in chapters if chapter in selected or chapter.replace('ml-', '') in selected]
        for chapter_id in wanted:
            candidates = WORK / ('candidates-' + chapter_id + '.json')
            report_name = 'audit-v2-ml-r4-' + chapter_id.replace('ml-', '') + '.json'
            if not candidates.exists():
                print(json.dumps({'skip': chapter_id, 'reason': 'candidates missing'}, ensure_ascii=False))
                continue
            payload = json.loads(candidates.read_text(encoding='utf-8'))
            if not payload.get('questions'):
                print(json.dumps({'skip': chapter_id, 'reason': 'no questions'}, ensure_ascii=False))
                continue
            existing = AUDIT_DIR / report_name
            if existing.exists() and not options.force:
                print(json.dumps({'skip': chapter_id, 'reason': 'report exists', 'report': report_name},
                                 ensure_ascii=False))
                continue
            log.append(run_audit(candidates, report_name, options.batch_size, options.workers))
    Path(options.run_log).parent.mkdir(parents=True, exist_ok=True)
    payload = {'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'model': 'deepseek-v4.1-flash',
               'batchSize': options.batch_size, 'workers': options.workers, 'runs': log}
    Path(options.run_log).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    ok = [item for item in log if item.get('exitCode') == 0]
    print(json.dumps({'runs': len(log), 'succeeded': len(ok),
                      'approved': sum((item.get('summary') or {}).get('approved') or 0 for item in ok),
                      'rejected': sum((item.get('summary') or {}).get('rejected') or 0 for item in ok),
                      'runLog': options.run_log}, ensure_ascii=False, indent=1))
    return 0 if len(ok) == len(log) else 1


if __name__ == '__main__':
    raise SystemExit(main())
