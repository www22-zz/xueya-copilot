"""Append approved R4 expansion candidates to the 408 bank source.

Only IDs approved by the corresponding qa-v2.0 report are appended. Existing IDs are
never overwritten. Publication/import remains the responsibility of the importer and
apply_question_audit.py.
"""
from __future__ import annotations
import argparse, json, shutil, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'backend/xueya/data/redesign/exam408-generated.json'
CASES = [
    (ROOT / 'backend/xueya/data/redesign/r4-expansion/ds/candidates.json',
     ROOT / 'backend/xueya/data/redesign/r4-expansion/ds/audit-v2-r4x-ds-01.json'),
    (ROOT / 'backend/xueya/data/redesign/r4-expansion/co/candidates.json',
     ROOT / 'backend/xueya/data/redesign/r4-expansion/co/audit-v2-r4x-co-01.json'),
]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    options = parser.parse_args(argv)
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    known = {q['id'] for q in bank['questions']}
    added = []
    for candidate_path, report_path in CASES:
        if not candidate_path.exists() or not report_path.exists():
            raise SystemExit('missing ' + str(candidate_path))
        candidates = {q['id']: q for q in json.loads(candidate_path.read_text(encoding='utf-8'))['questions']}
        report = json.loads(report_path.read_text(encoding='utf-8'))
        for record in report['questions']:
            if record.get('verdict') != 'approved':
                continue
            qid = record['id']
            if qid in known:
                continue
            q = dict(candidates[qid])
            q['id'] = qid
            q['scene'] = 'exam408'
            q['visibility'] = 'public_fixed'
            q['version'] = 1
            q['questionVersion'] = 1
            q['review'] = {'status': 'pending_import', 'method': 'qa-v2.0', 'auditVersion': record.get('auditVersion')}
            q['audit'] = {'auditVersion': record.get('auditVersion'), 'verdict': 'approved',
                          'contentHash': record.get('contentHash'), 'model': record.get('model')}
            bank['questions'].append(q)
            known.add(qid)
            added.append(qid)
    if options.write:
        backup = ROOT / '.tmp' / 'delivery' / 'backups' / ('exam408-before-r4x-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BANK, backup)
        BANK.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'added': len(added), 'ids': added, 'backup': str(backup)}, ensure_ascii=False))
    else:
        print(json.dumps({'dryRun': True, 'added': len(added), 'ids': added}, ensure_ascii=False))


if __name__ == '__main__':
    raise SystemExit(main())
