# -*- coding: utf-8 -*-
"""合并 R4 OS 多批 audit_questions_v2 报告为一份最终汇总报告（apply 脚本可直接使用）。

同一题 id 出现在多批报告时取"最新"记录（按报告生成时间/批次数先后，后者覆盖前者），
并输出 approved/rejected 统计与逐题来源批次。
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pattern', default=str(ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-os-r4-*.json'))
    parser.add_argument('--exclude', default='audit-v2-os-r4-final.json')
    parser.add_argument('--out', default=str(ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-os-r4-final.json'))
    options = parser.parse_args(argv)
    pattern_path = Path(options.pattern)
    files = sorted(Path(p) for p in glob.glob(str(pattern_path)))
    files = [p for p in files if p.name != options.exclude and p.name != Path(options.out).name]
    if not files:
        raise SystemExit('no reports matched: %s' % options.pattern)
    records = {}
    order = []
    batches = []
    for path in files:
        payload = json.loads(path.read_text(encoding='utf-8'))
        batches.append({'file': path.name, 'generatedAt': payload.get('generatedAt'),
                        'total': payload.get('total'), 'approved': payload.get('approved')})
        for row in payload.get('questions') or []:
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
