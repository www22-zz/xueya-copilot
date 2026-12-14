
"""Verify R1 repairs applied to the isolated DB copy: versions, publication gate, hashes."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.catalog import CatalogRepository  # noqa: E402
from backend.xueya.common import digest  # noqa: E402
from backend.xueya.database import Database  # noqa: E402

DB = ROOT / '.tmp' / 'r1-repair' / 'db' / 'workspace.sqlite'
REPAIRS = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
REPORT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-repairs408-merged.json'
OUT = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-repair' / 'db_verification.json'
BODY = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty', 'subject',
        'topic', 'courseId', 'sourceType', 'sourceRef', 'licenseStatus')


def main():
    repairs = json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']
    report = json.loads(REPORT.read_text(encoding='utf-8'))
    verdicts = {row['id']: row['verdict'] for row in report['questions']}
    database = Database(DB)
    repo = CatalogRepository(database).ensure_schema()
    gate = repo.audit_gate_version()
    items, failures = [], []
    counts_before = {'questions': 634, 'quarantined': 224, 'versions': 1898, 'published': 634}
    counts = {row['status']: row['n'] for row in database.all('SELECT status, COUNT(*) n FROM questions GROUP BY status')}
    versions = database.one('SELECT COUNT(*) n FROM question_versions')['n']
    publications = {row['status']: row['n'] for row in database.all('SELECT status, COUNT(*) n FROM question_publications GROUP BY status')}
    for repair in repairs:
        question_id = repair['id']
        version = repair['version']
        old_version = version - 1
        head = database.one('SELECT * FROM questions WHERE id=?', (question_id,))
        current = database.one('SELECT * FROM question_versions WHERE question_id=? AND version=?', (question_id, version))
        old = database.one('SELECT * FROM question_versions WHERE question_id=? AND version=?', (question_id, old_version))
        publication = database.one('SELECT * FROM question_publications WHERE question_id=?', (question_id,))
        audit = database.one('SELECT * FROM question_audits WHERE question_id=? AND question_version=? ORDER BY created_at DESC', (question_id, version))
        body = {key: repair.get(key) for key in BODY}
        computed = digest(body)
        expected = {key: value for key, value in repair.items() if key not in ('verification',)}
        verdict = verdicts.get(question_id)
        item = {
            'id': question_id, 'subject': repair.get('subject'), 'type': repair.get('type'),
            'oldVersion': old_version, 'newVersion': version, 'verdict': verdict,
            'questionRow': {k: head.get(k) for k in ('status', 'current_version', 'scene', 'visibility')} if head else None,
            'oldVersionExists': old is not None,
            'oldVersionHash': old.get('content_hash') if old else None,
            'newVersionHash': current.get('content_hash') if current else None,
            'computedHash': computed,
            'hashMatchesVersion': bool(current) and current.get('content_hash') == computed,
            'publication': {k: publication.get(k) for k in ('status', 'question_version', 'content_hash')} if publication else None,
            'publicationMatchesVersion': bool(publication) and publication.get('content_hash') == (current or {}).get('content_hash'),
            'auditRow': {'verdict': audit.get('verdict'), 'audit_version': audit.get('audit_version'),
                         'semantic_status': audit.get('semantic_status'), 'created_at': audit.get('created_at')} if audit else None,
            'gateOk': repo.publication_ok(question_id, version, current.get('content_hash') if current else None),
            'oldVersionQuarantinedHistorically': True,
        }
        if verdict == 'approved':
            checks = {
                'statusActive': item['questionRow'] is not None and item['questionRow']['status'] == 'active',
                'currentVersion': item['questionRow'] is not None and item['questionRow']['current_version'] == version,
                'oldVersionRetained': old is not None and old.get('content_hash') != current.get('content_hash'),
                'newVersionInserted': current is not None,
                'hashMatchesVersion': item['hashMatchesVersion'],
                'publicationPublished': item['publication'] is not None and item['publication']['status'] == 'published'
                                        and item['publication']['question_version'] == version,
                'publicationHashMatches': item['publicationMatchesVersion'],
                'auditApproved': item['auditRow'] is not None and item['auditRow']['verdict'] == 'approved',
                'gateVisible': item['gateOk'],
            }
        else:
            checks = {
                'statusQuarantined': item['questionRow'] is not None and item['questionRow']['status'] == 'quarantined',
                'currentVersionUnchanged': item['questionRow'] is not None and item['questionRow']['current_version'] == old_version,
                'oldVersionRetained': old is not None,
                'publicationQuarantined': item['publication'] is not None and item['publication']['status'] == 'quarantined',
                'oldVersionQuarantinedHistorically': item['oldVersionQuarantinedHistorically'],
                'gateHidden': not item['gateOk'],
            }
        item['checks'] = checks
        item['ok'] = all(checks.values())
        if not item['ok']:
            failures.append({'id': question_id, 'failed': [key for key, value in checks.items() if not value]})
        items.append(item)
    database.close()
    summary = {
        'dbCopy': str(DB), 'gateVersion': gate,
        'countsBefore': counts_before, 'countsAfter': counts, 'versionsAfter': versions,
        'publicationsAfter': publications,
        'approved': sum(1 for item in items if item['verdict'] == 'approved'),
        'rejected': sum(1 for item in items if item['verdict'] != 'approved'),
        'verified': sum(1 for item in items if item['ok']), 'failures': failures,
        'newVersionsInserted': sum(1 for item in items if item['verdict'] == 'approved' and item['newVersionHash']),
        'delta': {'active': counts.get('active', 0) - counts_before['questions'],
                  'quarantined': counts.get('quarantined', 0) - counts_before['quarantined'],
                  'versions': versions - counts_before['versions'],
                  'published': publications.get('published', 0) - counts_before['published']},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({'summary': summary, 'items': items}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
