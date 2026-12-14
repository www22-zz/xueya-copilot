"""Integrate approved R1 leftover course-scene repairs into course JSON sources."""
from __future__ import annotations
import argparse, json, shutil, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'backend/xueya/data/redesign'
CANDIDATES = DATA / 'r1-leftover-repairs.json'
REPORT = DATA / 'audit/audit-v2-leftover-courses.json'
BODY = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty', 'subject',
        'topic', 'courseId', 'sourceType', 'sourceRef', 'licenseStatus', 'verification')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    options = parser.parse_args(argv)
    candidates = {q['id']: q for q in json.loads(CANDIDATES.read_text(encoding='utf-8'))['questions']}
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    approved = {r['id']: r for r in report['questions'] if r['verdict'] == 'approved'}
    files = {}
    for name in ('data-structures.json', 'computer-organization.json'):
        path = DATA / 'courses' / name
        payload = json.loads(path.read_text(encoding='utf-8'))
        files[name] = (path, payload)
    changed = {}
    for qid, record in approved.items():
        cand = candidates.get(qid)
        if not cand:
            continue
        filename = cand.get('courseFile')
        if not filename or filename not in files:
            raise SystemExit('unknown courseFile for ' + qid)
        path, payload = files[filename]
        target = next((q for q in payload['questions'] if q.get('id') == qid), None)
        if target is None:
            raise SystemExit('question missing from course source: ' + qid)
        old = json.loads(json.dumps(target, ensure_ascii=False))
        for field in BODY:
            if field in cand:
                target[field] = cand[field]
        target['id'] = qid
        target['nodeIds'] = cand.get('nodeIds') or old.get('nodeIds') or []
        target['version'] = int(record.get('questionVersion') or 2)
        target['questionVersion'] = target['version']
        target.setdefault('previousVersions', []).append({
            'version': old.get('version', 1),
            'body': {k: old.get(k) for k in ('prompt','options','parts','answer','explanation')}})
        target['review'] = {'status': 'pending_apply', 'method': 'r1-leftover-course-approved',
                            'auditVersion': record.get('auditVersion', 'qa-v2.0')}
        changed.setdefault(filename, []).append(qid)
    if options.write:
        backup = ROOT / '.tmp' / 'delivery' / 'backups' / ('course-leftover-' + time.strftime('%Y%m%d-%H%M%S'))
        backup.mkdir(parents=True, exist_ok=True)
        for name, (path, payload) in files.items():
            shutil.copy2(path, backup / name)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'written': changed, 'backup': str(backup)}, ensure_ascii=False))
    else:
        print(json.dumps({'dryRun': True, 'changed': changed}, ensure_ascii=False))


if __name__ == '__main__':
    raise SystemExit(main())
