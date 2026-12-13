# -*- coding: utf-8 -*-
"""合并数据库课程多批 audit_questions_v2 报告为一份最终汇总报告（apply 脚本可直接使用）。

同一题 id 出现在多批报告时取最新记录（按报告 generatedAt 排序，靠后的批次覆盖前面的），
修复记录因此总以修复后重审结果为准。输出 approved/rejected 统计与分批明细。
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from pathlib import Path

from scripts.r4.newcourses.db_common import AUDIT_DIR, write_json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pattern', default=str(AUDIT_DIR / 'audit-v2-db-r4-*.json'))
    parser.add_argument('--out', default=str(AUDIT_DIR / 'audit-v2-db-r4-final.json'))
    options = parser.parse_args(argv)
    out_path = Path(options.out)
    files = [Path(p) for p in glob.glob(options.pattern) if Path(p).name != out_path.name]
    if not files:
        raise SystemExit('no reports matched: ' + options.pattern)
    payloads = []
    for path in files:
        payload = json.loads(path.read_text(encoding='utf-8'))
        payload['_file'] = path
        payloads.append(payload)
    payloads.sort(key=lambda payload: (str(payload.get('generatedAt') or ''), payload['_file'].name))
    records = {}
    order = []
    batches = []
    for payload in payloads:
        batches.append({'file': payload['_file'].name, 'generatedAt': payload.get('generatedAt'),
                        'total': payload.get('total'), 'approved': payload.get('approved')})
        for row in payload.get('questions') or []:
            qid = row['id']
            records[qid] = row
            if qid not in order:
                order.append(qid)
    questions = [records[qid] for qid in order]
    approved = sum(1 for row in questions if row['verdict'] == 'approved')
    by_type = {}
    for row in questions:
        key = (row.get('type') or '') + ':' + row['verdict']
        by_type[key] = by_type.get(key, 0) + 1
    report = {
        'auditVersion': 'qa-v2.0',
        'rulesVersion': questions[0].get('rulesVersion') if questions else None,
        'model': 'mimo-v2.6-pro',
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'total': len(questions),
        'approved': approved,
        'rejected': len(questions) - approved,
        'sourceBatches': batches,
        'byTypeVerdict': by_type,
        'questions': questions,
    }
    write_json(out_path, report)
    print(json.dumps({'out': str(out_path), 'batches': len(files), 'total': report['total'],
                      'approved': report['approved'], 'rejected': report['rejected'],
                      'byTypeVerdict': by_type}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
