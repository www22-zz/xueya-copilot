"""Snapshot the delivery DB state for the R1 course batch (read-only)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
OUT = ROOT / '.tmp' / 'r1-course' / 'delivery_before.json'
IDS = json.loads((ROOT / '.tmp' / 'r1-course' / 'approved_ids.json').read_text(encoding='utf-8'))


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def main():
    db = sqlite3.connect('file:' + str(DB.resolve()) + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    counts = {}
    for row in db.execute('SELECT scene,status,COUNT(*) AS n FROM questions GROUP BY scene,status'):
        counts[row['scene'] + ':' + row['status']] = row['n']
    versions = db.execute('SELECT COUNT(*) FROM question_versions').fetchone()[0]
    publications = {}
    for row in db.execute('SELECT status,COUNT(*) AS n FROM question_publications GROUP BY status'):
        publications[row['status']] = row['n']
    gate = db.execute("SELECT value FROM meta WHERE key='qa:gate-version'").fetchone()
    course_ids = {record['id'] for record in IDS}
    states = {}
    for qid in sorted(course_ids):
        head = db.execute('SELECT status,current_version,scene FROM questions WHERE id=?', (qid,)).fetchone()
        pub = db.execute('SELECT status,question_version FROM question_publications WHERE question_id=?', (qid,)).fetchone()
        nver = db.execute('SELECT COUNT(*) FROM question_versions WHERE question_id=?', (qid,)).fetchone()[0]
        states[qid] = {'status': head['status'] if head else None,
                       'currentVersion': head['current_version'] if head else None,
                       'versions': nver,
                       'publication': pub['status'] if pub else None}
    db.close()
    payload = {'db': str(DB), 'sha256': sha256(DB), 'counts': counts, 'versions': versions,
               'publications': publications, 'gate': json.loads(gate['value']) if gate else None,
               'targets': {'total': len(course_ids),
                           'quarantined': sum(1 for s in states.values() if s['status'] == 'quarantined')},
               'states': states}
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'out': str(OUT), 'sha256': payload['sha256'], 'counts': counts,
                      'versions': versions, 'publications': publications, 'gate': payload['gate'],
                      'targets': payload['targets']}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
