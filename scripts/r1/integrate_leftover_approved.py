"""Integrate the 15 approved R1 leftover 408 repairs into the bank source.

Only the approved IDs from audit-v2-leftover-merged.json are copied. Rejected and
course-scene candidates are deliberately ignored. The actual publication/DB version
write is still performed by scripts/apply_question_audit.py, never by hand.
"""
from __future__ import annotations
import argparse, json, shutil, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'backend/xueya/data/redesign/exam408-generated.json'
CANDIDATES = ROOT / 'backend/xueya/data/redesign/r1-leftover-repairs.json'
REPORT = ROOT / 'backend/xueya/data/redesign/audit/audit-v2-leftover-merged.json'
BODY = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty', 'subject',
        'topic', 'courseId', 'sourceType', 'sourceRef', 'licenseStatus', 'verification')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    options = parser.parse_args(argv)
    bank_path = BANK
    bank = json.loads(bank_path.read_text(encoding='utf-8'))
    candidates = {q['id']: q for q in json.loads(CANDIDATES.read_text(encoding='utf-8'))['questions']}
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    approved = [r for r in report['questions'] if r['verdict'] == 'approved']
    by_id = {q['id']: q for q in bank['questions']}
    missing = [r['id'] for r in approved if r['id'] not in candidates or r['id'] not in by_id]
    if missing:
        raise SystemExit('missing approved candidate/bank rows: ' + ','.join(missing))
    changed = []
    for record in approved:
        qid = record['id']
        old = json.loads(json.dumps(by_id[qid], ensure_ascii=False))
        new = by_id[qid]
        for field in BODY:
            if field in candidates[qid]:
                new[field] = candidates[qid][field]
        new['version'] = int(record.get('questionVersion') or 2)
        new['questionVersion'] = new['version']
        previous = old.get('previousVersions') or []
        previous.append({'version': old.get('version', 1),
                         'body': {k: old.get(k) for k in ('prompt','options','parts','answer','explanation')}})
        new['previousVersions'] = previous
        new['review'] = {'status': 'pending_apply', 'method': 'r1-leftover-approved',
                         'auditVersion': record.get('auditVersion', 'qa-v2.0')}
        new['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                        'verdict': 'approved', 'contentHash': record.get('contentHash'),
                        'model': record.get('model')}
        changed.append(qid)
    if options.write:
        backup = ROOT / '.tmp' / 'delivery' / 'backups' / ('exam408-before-leftover-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bank_path, backup)
        bank['counts'] = {'questions': len(bank['questions']), 'repairsBatch': 'r1-leftover-15'}
        bank_path.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'written': str(bank_path), 'backup': str(backup), 'changed': len(changed),
                          'ids': changed}, ensure_ascii=False))
    else:
        print(json.dumps({'dryRun': True, 'changed': len(changed), 'ids': changed}, ensure_ascii=False))


if __name__ == '__main__':
    raise SystemExit(main())
