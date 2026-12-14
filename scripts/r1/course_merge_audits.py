"""Merge R1 course-quarantine audit reports and split approved records for apply.

Usage:
  python -m scripts.r1.course_merge_audits
Writes:
  backend/xueya/data/redesign/audit/audit-v2-repairs-courses-merged.json
  .tmp/r1-course/approved-report.json   (approved-only records consumed by apply_question_audit)
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
OUT = AUDIT / 'audit-v2-repairs-courses-merged.json'
APPROVED_OUT = ROOT / '.tmp' / 'r1-course' / 'approved-report.json'
CANDIDATES = [ROOT / '.tmp' / 'r1-course' / 'repairs_co.json',
              ROOT / '.tmp' / 'r1-course' / 'repairs_ds.json']
ORDER = ['audit-v2-repairs-courses-001.json', 'audit-v2-repairs-courses-001b.json',
         'audit-v2-repairs-courses-002.json', 'audit-v2-repairs-courses-002b.json',
         'audit-v2-repairs-courses-002c.json', 'audit-v2-repairs-courses-002d.json',
         'audit-v2-repairs-courses-002e.json']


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
    ids = []
    for path in CANDIDATES:
        payload = json.loads(path.read_text(encoding='utf-8'))
        ids.extend([question['id'] for question in payload['questions']])
    merged = [records[qid] for qid in ids if qid in records]
    missing = [qid for qid in ids if qid not in records]
    approved = [record for record in merged if record['verdict'] == 'approved']
    rejected = [record for record in merged if record['verdict'] != 'approved']
    by_subject = {}
    for record in merged:
        key = 'co' if record['id'].startswith('co-') else 'ds' if record['id'].startswith('ds-') else 'other'
        bucket = by_subject.setdefault(key, {'approved': 0, 'rejected': 0})
        bucket['approved' if record['verdict'] == 'approved' else 'rejected'] += 1
    report = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
              'model': merged[0].get('model') if merged else '',
              'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'scope': 'R1 course quarantined questions repaired to new versions (CO + DS)',
              'sources': sources, 'missing': missing,
              'total': len(merged), 'approved': len(approved), 'rejected': len(rejected),
              'bySubject': by_subject, 'questions': merged}
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    approved_report = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
                       'model': report['model'], 'generatedAt': report['generatedAt'],
                       'scope': report['scope'] + ' (approved only)',
                       'total': len(approved), 'approved': len(approved), 'rejected': 0,
                       'questions': approved}
    APPROVED_OUT.parent.mkdir(parents=True, exist_ok=True)
    APPROVED_OUT.write_text(json.dumps(approved_report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'merged': str(OUT), 'approvedReport': str(APPROVED_OUT),
                      'total': len(merged), 'approved': len(approved), 'rejected': len(rejected),
                      'missingIds': missing, 'rejectedIds': [r['id'] for r in rejected],
                      'bySubject': by_subject, 'sources': sources}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
