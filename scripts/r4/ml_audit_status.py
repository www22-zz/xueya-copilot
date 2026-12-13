# -*- coding: utf-8 -*-
"""汇总 R4 机器学习审核报告：逐章/逐题型通过数、rejected 明细（含 failureReasons）。

用法：
  python -m scripts.r4.ml_audit_status --report backend/xueya/data/redesign/audit/audit-v2-ml-r4-final.json
  python -m scripts.r4.ml_audit_status --report ... --json-out .tmp/r4-ml/audit-status.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True)
    parser.add_argument('--json-out', default='')
    options = parser.parse_args(argv)
    payload = json.loads(Path(options.report).read_text(encoding='utf-8'))
    rows = payload.get('questions') or []
    by_verdict_type = {}
    by_chapter = {}
    rejected = []
    for row in rows:
        key = (row.get('type') or '') + ':' + row.get('verdict', '')
        by_verdict_type[key] = by_verdict_type.get(key, 0) + 1
        chapter = (row.get('id') or '').rsplit('-n', 1)[0]
        entry = by_chapter.setdefault(chapter, {'total': 0, 'approved': 0, 'rejected': 0})
        entry['total'] += 1
        entry['approved' if row.get('verdict') == 'approved' else 'rejected'] += 1
        if row.get('verdict') != 'approved':
            rejected.append({'id': row.get('id'), 'type': row.get('type'),
                             'failureReasons': (row.get('failureReasons') or [])[:6]})
    summary = {'report': options.report, 'total': len(rows),
               'approved': sum(1 for row in rows if row.get('verdict') == 'approved'),
               'rejected': len(rejected), 'byVerdictType': by_verdict_type,
               'byChapter': by_chapter, 'rejectedDetail': rejected}
    if options.json_out:
        path = Path(options.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({key: summary[key] for key in ('total', 'approved', 'rejected', 'byVerdictType', 'byChapter')},
                     ensure_ascii=False, indent=1))
    if rejected:
        print(json.dumps({'rejectedDetail': rejected}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
