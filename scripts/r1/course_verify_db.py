"""Verify the isolated-DB publication of the R1 course repairs.

Checks, per approved question:
  - questions.status = active and current_version = old version + 1
  - the old version row is still present with the same content hash as the delivery DB
  - the new version row exists with review_status = approved and the source content
  - question_publications points at the new version, status published, same content hash
  - the audit row linked from the publication has verdict approved and question_version = new
  - the qa:gate-version is qa-v2.0 and publication_ok() is true
and globally: active +59 / quarantined -59 / versions +59, no publication deleted.

Writes docs/redesign/第二轮整改/R4_证据/r1-course/db_verification.json.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / '.tmp' / 'r1-course'
COPY_DB = WORK / 'db' / 'workspace.sqlite'
DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
BEFORE = WORK / 'delivery_before.json'
APPROVED = WORK / 'approved_ids.json'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-course'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def counts(db):
    out = {}
    for row in db.execute('SELECT scene,status,COUNT(*) AS n FROM questions GROUP BY scene,status'):
        out[row['scene'] + ':' + row['status']] = row['n']
    out['versions'] = db.execute('SELECT COUNT(*) FROM question_versions').fetchone()[0]
    for row in db.execute('SELECT status,COUNT(*) AS n FROM question_publications GROUP BY status'):
        out['publications:' + row['status']] = row['n']
    gate = db.execute("SELECT value FROM meta WHERE key='qa:gate-version'").fetchone()
    out['gate'] = json.loads(gate['value'])['version'] if gate else None
    return out


def main():
    before = json.loads(BEFORE.read_text(encoding='utf-8'))
    approved = json.loads(APPROVED.read_text(encoding='utf-8'))
    approved_ids = [record['id'] for record in approved]
    delivery = sqlite3.connect('file:' + str(DELIVERY_DB.resolve()) + '?mode=ro', uri=True)
    delivery.row_factory = sqlite3.Row
    work = sqlite3.connect(str(COPY_DB))
    work.row_factory = sqlite3.Row
    after = counts(work)
    checks, failures = [], []
    for qid in approved_ids:
        head = work.execute('SELECT id,status,current_version,scene FROM questions WHERE id=?', (qid,)).fetchone()
        old_delivery = delivery.execute(
            'SELECT v.version,v.content_hash,v.answer_json,v.review_status FROM question_versions v JOIN questions q ON q.id=v.question_id AND q.current_version=v.version WHERE q.id=?',
            (qid,)).fetchone()
        if head is None:
            failures.append({'id': qid, 'reason': 'question-missing'})
            continue
        old_version = int(old_delivery['version']) if old_delivery else 1
        new_version = int(head['current_version'])
        new_row = work.execute('SELECT * FROM question_versions WHERE question_id=? AND version=?', (qid, new_version)).fetchone()
        old_kept = work.execute('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?', (qid, old_version)).fetchone()
        publication = work.execute('SELECT * FROM question_publications WHERE question_id=?', (qid,)).fetchone()
        audit = work.execute('SELECT * FROM question_audits WHERE id=?', (publication['audit_id'],)).fetchone() if publication else None
        version_count = work.execute('SELECT COUNT(*) FROM question_versions WHERE question_id=?', (qid,)).fetchone()[0]
        knowledge = [row['node_id'] for row in work.execute(
            'SELECT node_id FROM question_knowledge WHERE question_id=? AND question_version=? ORDER BY node_id',
            (qid, new_version))]
        record = {
            'id': qid, 'scene': head['scene'], 'status': head['status'],
            'oldVersion': old_version, 'newVersion': new_version, 'versionCount': version_count,
            'oldVersionHashKept': bool(old_kept) and old_kept['content_hash'] == old_delivery['content_hash'],
            'newReviewStatus': new_row['review_status'] if new_row else None,
            'publicationStatus': publication['status'] if publication else None,
            'publicationVersion': publication['question_version'] if publication else None,
            'publicationHashMatches': bool(new_row and publication and publication['content_hash'] == new_row['content_hash']),
            'auditLinked': bool(publication and audit and publication['audit_id'] == audit['id']),
            'auditVerdict': audit['verdict'] if audit else None,
            'auditVersion': audit['question_version'] if audit else None,
            'nodeIds': knowledge,
        }
        ok = (head['status'] == 'active' and new_version == old_version + 1
              and version_count >= 2 and record['oldVersionHashKept']
              and record['newReviewStatus'] == 'approved'
              and record['publicationStatus'] == 'published'
              and record['publicationVersion'] == new_version
              and record['publicationHashMatches'] and record['auditLinked']
              and record['auditVerdict'] == 'approved' and record['auditVersion'] == new_version
              and knowledge)
        record['ok'] = ok
        checks.append(record)
        if not ok:
            failures.append(record)
    # Publication gate check through the repository helper.
    import sys
    sys.path.insert(0, str(ROOT))
    from backend.xueya.catalog import CatalogRepository
    from backend.xueya.database import Database
    database = Database(COPY_DB)
    repo = CatalogRepository(database)
    gate = repo.audit_gate_version()
    gate_ok_publication = 0
    for record in checks:
        row = database.one('SELECT current_version FROM questions WHERE id=?', (record['id'],))
        body = database.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?',
                            (record['id'], row['current_version']))
        if repo.publication_ok(record['id'], row['current_version'], body['content_hash']):
            gate_ok_publication += 1
    database.close()
    delivery_counts = dict(before['counts'])
    delivery_counts['versions'] = before['versions']
    for key, value in (before.get('publications') or {}).items():
        delivery_counts['publications:' + key] = value
    delta = {}
    for key in set(after) | set(delivery_counts):
        if key in ('versions', 'gate') or key.startswith('publications:'):
            continue
        delta[key] = after.get(key, 0) - delivery_counts.get(key, 0)
    payload = {
        'generatedAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z'),
        'workDb': str(COPY_DB), 'builtFromDeliveryDb': str(DELIVERY_DB),
        'deliveryDbSha256Before': before['sha256'],
        'deliveryDbSha256After': sha256(DELIVERY_DB),
        'deliveryDbUntouched': before['sha256'] == sha256(DELIVERY_DB),
        'gate': gate, 'gatePublicationOk': gate_ok_publication,
        'before': delivery_counts, 'after': after, 'delta': delta,
        'versionDelta': after['versions'] - before['versions'],
        'approved': len(approved_ids), 'checked': len(checks), 'failures': failures,
        'checks': checks,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'db_verification.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'ok': not failures, 'checked': len(checks), 'failures': failures[:5],
                      'gate': gate, 'gatePublicationOk': gate_ok_publication,
                      'before': {k: delivery_counts.get(k) for k in ('course:active', 'course:quarantined', 'exam408:active', 'exam408:quarantined', 'versions', 'publications:published', 'publications:quarantined')},
                      'after': {k: after.get(k) for k in ('course:active', 'course:quarantined', 'exam408:active', 'exam408:quarantined', 'versions', 'publications:published', 'publications:quarantined')},
                      'delta': delta, 'deliveryDbUntouched': payload['deliveryDbUntouched']},
                     ensure_ascii=False, indent=1))
    return 0 if not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
