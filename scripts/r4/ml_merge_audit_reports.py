# -*- coding: utf-8 -*-
"""合并 R4 机器学习多批 audit_questions_v2 报告为最终汇总报告（apply 可直接使用）。

同一题 id 出现在多批报告时取最新记录（按文件 mtime 顺序，后者覆盖前者），
并输出 approved/rejected 统计与逐题来源批次。

用法：
  python -m scripts.r4.ml_merge_audit_reports
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pattern', default=str(AUDIT / 'audit-v2-ml-r4-*.json'))
    parser.add_argument('--exclude', default='audit-v2-ml-r4-final.json,audit-v2-ml-r4-merged.json')
    parser.add_argument('--out', default=str(AUDIT / 'audit-v2-ml-r4-final.json'))
    options = parser.parse_args(argv)
    excluded = {name.strip() for name in options.exclude.split(',') if name.strip()}
    files = sorted((Path(path) for path in glob.glob(str(Path(options.pattern)))), key=lambda path: path.stat().st_mtime)
    files = [path for path in files if path.name not in excluded and path.name != Path(options.out).name]
    if not files:
        raise SystemExit('no reports matched: %s' % options.pattern)
    records = {}
    order = []
    batches = []
    for path in files:
        payload = json.loads(path.read_text(encoding='utf-8'))
        batches.append({'file': path.name, 'generatedAt': payload.get('generatedAt'),
                        'total': payload.get('total'), 'approved': payload.get('approved'),
                        'rejected': payload.get('rejected')})
        report_model = payload.get('model')
        report_rules = payload.get('rulesVersion')
        report_version = payload.get('auditVersion', 'qa-v2.0')
        for row in payload.get('questions') or []:
            # 逐题行不含 model/rulesVersion，合并时从报告头补齐，便于 apply/课程 JSON
            # 如实记录审核模型与规则版本（不改变 verdict/contentHash）。
            row = dict(row)
            row.setdefault('model', report_model)
            row.setdefault('rulesVersion', report_rules)
            row.setdefault('auditVersion', report_version)
            records[row['id']] = row
            order.append(row['id'])
    final_ids = list(dict.fromkeys(order))
    questions = [records[qid] for qid in final_ids]
    approved = sum(1 for row in questions if row['verdict'] == 'approved')
    by_type = {}
    for row in questions:
        key = (row.get('type') or '') + ':' + row['verdict']
        by_type[key] = by_type.get(key, 0) + 1
    report = {
        'auditVersion': 'qa-v2.0',
        'rulesVersion': questions[0].get('rulesVersion') if questions else None,
        'model': questions[0].get('model') if questions else None,
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'total': len(questions),
        'approved': approved,
        'rejected': len(questions) - approved,
        'sourceBatches': batches,
        'byTypeVerdict': by_type,
        'questions': questions,
    }
    out = Path(options.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'out': str(out), 'batches': len(files), 'total': report['total'],
                      'approved': report['approved'], 'rejected': report['rejected'],
                      'byTypeVerdict': by_type, 'batchesDetail': batches}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
