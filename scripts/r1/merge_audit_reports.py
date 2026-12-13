
"""Merge per-batch R1 audit reports into one consolidated report (latest record per id)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
REPAIRS = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
OUT = AUDIT / 'audit-v2-repairs408-merged.json'
ORDER = ['audit-v2-repairs408-001.json', 'audit-v2-repairs408-001b.json',
         'audit-v2-repairs408-002.json', 'audit-v2-repairs408-002b.json',
         'audit-v2-repairs408-002c.json', 'audit-v2-repairs408-002d.json']


def main():
    records = {}
    sources = []
    for name in ORDER:
        path = AUDIT / name
        if not path.exists():
            continue
        report = json.loads(path.read_text(encoding='utf-8'))
        sources.append({'report': name, 'total': report.get('total'),
                        'approved': report.get('approved'), 'rejected': report.get('rejected')})
        for record in report.get('questions') or []:
            records[record['id']] = record
    candidates = json.loads(REPAIRS.read_text(encoding='utf-8'))
    ids = [q['id'] for q in candidates['questions']]
    merged = [records[qid] for qid in ids if qid in records]
    missing = [qid for qid in ids if qid not in records]
    approved = [r for r in merged if r['verdict'] == 'approved']
    rejected = [r for r in merged if r['verdict'] != 'approved']
    report = {
        'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
        'model': merged[0].get('model') if merged else 'mimo-v2.6-pro',
        'generatedAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z'),
        'scope': 'R1 isolated 408 rejected questions repaired to new versions (batch 1: OS/CN + batch 2: CO/DS)',
        'sources': sources, 'missing': missing,
        'total': len(merged), 'approved': len(approved), 'rejected': len(rejected),
        'questions': merged,
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    by_subject = {}
    for record in merged:
        key = record.get('subject') or 'unknown'
        bucket = by_subject.setdefault(key, {'approved': 0, 'rejected': 0})
        bucket['approved' if record['verdict'] == 'approved' else 'rejected'] += 1
    print(json.dumps({'merged': str(OUT), 'total': len(merged), 'approved': len(approved),
                      'rejected': len(rejected), 'missingIds': missing,
                      'rejectedIds': [r['id'] for r in rejected], 'bySubject': by_subject,
                      'sources': sources}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
