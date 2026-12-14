"""Integrate approved direct-generation batches into the 408 bank source.

The direct generator's per-batch audit report may list questions in a different order
than the candidate file, so audits are matched by question id, never by zip order.
Only approved records are appended; publication still uses apply_question_audit.py.
"""
from __future__ import annotations
import argparse, json, shutil, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'backend/xueya/data/redesign/exam408-generated.json'
EXPANSION = ROOT / 'backend/xueya/data/redesign/r4-expansion'
TMP = ROOT / '.tmp/r4-expansion'
BODY = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty', 'subject',
        'topic', 'courseId', 'sourceType', 'sourceRef', 'licenseStatus', 'verification')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--prefixes', default='')
    options = parser.parse_args(argv)
    prefixes = [x.strip() for x in options.prefixes.split(',') if x.strip()] or [
        d.name for d in EXPANSION.iterdir() if d.is_dir() and '_gen' in d.name]
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    known = {q['id'] for q in bank['questions']}
    audit_records = {}
    added = []
    for prefix in prefixes:
        cand_path = EXPANSION / prefix / 'candidates.json'
        if not cand_path.exists():
            continue
        cands = json.loads(cand_path.read_text(encoding='utf-8')).get('questions') or []
        reports = {}
        for report_path in sorted((TMP / prefix).glob('audit-*.json')):
            report = json.loads(report_path.read_text(encoding='utf-8'))
            for rec in report.get('questions') or []:
                reports[rec['id']] = rec
        for cand in cands:
            qid = cand.get('id')
            rec = reports.get(qid)
            if not rec or rec.get('verdict') != 'approved' or qid in known:
                continue
            q = dict(cand)
            q.pop('audit', None)
            q['id'] = qid
            q['scene'] = 'exam408'
            q['visibility'] = 'public_fixed'
            q['version'] = 1
            q['questionVersion'] = 1
            q['review'] = {'status': 'pending_import', 'method': 'qa-v2.0', 'auditVersion': rec.get('auditVersion')}
            q['audit'] = {'auditVersion': rec.get('auditVersion'), 'verdict': 'approved',
                          'contentHash': rec.get('contentHash'), 'model': rec.get('model')}
            bank['questions'].append(q)
            known.add(qid)
            added.append(qid)
            audit_records[qid] = rec
    report_payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
                      'model': 'deepseek-v4.1-flash',
                      'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                      'total': len(audit_records),
                      'approved': sum(1 for r in audit_records.values() if r.get('verdict') == 'approved'),
                      'rejected': 0,
                      'questions': list(audit_records.values())}
    report_path = ROOT / '.tmp/r4-expansion/direct-merged-report.json'
    report_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    if options.write:
        backup = ROOT / '.tmp/delivery/backups' / ('exam408-before-direct-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BANK, backup)
        BANK.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'written': str(BANK), 'backup': str(backup), 'added': len(added),
                          'report': str(report_path), 'prefixes': prefixes}, ensure_ascii=False))
    else:
        print(json.dumps({'dryRun': True, 'added': len(added), 'report': str(report_path)}, ensure_ascii=False))


if __name__ == '__main__':
    raise SystemExit(main())
