"""Publish audited R4 DS/CO content into the isolated course DB copy and verify.

Sequence (documented because import only inserts questions whose review is already
approved, while publication must come from apply_question_audit):
  1. apply_question_audit --apply --update-source  (pre-import: writes v2 audit evidence
     and approved review into the course JSON; DB has no question rows yet so no publish)
  2. import_course_incremental --apply             (creates/updates nodes and inserts the
     approved question bodies as version 1)
  3. apply_question_audit --apply --update-source  (content hash changes once subject/topic
     are attached, so this appends version 2 and publishes it through the gate)
  4. import_course_incremental --verify-only       (per-leaf published coverage)

Usage:
  python -m scripts.r4.co_ds_publish --course ds            # dry-run plan only
  python -m scripts.r4.co_ds_publish --course ds --apply
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.co_ds_common import AUDIT, COURSE_INFO, WORK_CO, WORK_DS, load_json, write_json

WORKS = {'ds': WORK_DS, 'co': WORK_CO}
ROOT = Path(__file__).resolve().parents[2]


def python():
    return str(Path(sys.executable))


def run(args, *, expect=(0,)):
    started = time.time()
    completed = subprocess.run([python()] + args, cwd=str(ROOT), capture_output=True, text=True,
                               encoding='utf-8', errors='replace')
    result = {'args': args, 'returncode': completed.returncode,
              'stdout': completed.stdout, 'stderr': completed.stderr[-4000:],
              'seconds': round(time.time() - started, 1)}
    if completed.returncode not in expect:
        raise SystemExit(json.dumps({'failed': result}, ensure_ascii=False, indent=1))
    return result


def db_path(key):
    return WORKS[key] / 'db' / 'workspace.sqlite'


def published_counts(db_file):
    import sqlite3
    db = sqlite3.connect(str(db_file))
    db.row_factory = sqlite3.Row
    totals = db.execute("SELECT status, COUNT(*) AS n FROM questions GROUP BY status").fetchall()
    versions = db.execute('SELECT COUNT(*) AS n FROM question_versions').fetchone()['n']
    publications = db.execute("SELECT status, COUNT(*) AS n FROM question_publications GROUP BY status").fetchall()
    audits = db.execute("SELECT verdict, COUNT(*) AS n FROM question_audits GROUP BY verdict").fetchall()
    db.close()
    return {'questions': {row['status']: row['n'] for row in totals},
            'versions': versions,
            'publications': {row['status']: row['n'] for row in publications},
            'audits': {row['verdict']: row['n'] for row in audits}}


def r4_questions(info):
    course = load_json(info['file'])
    return [item for item in course.get('questions') or [] if '-r4q' in str(item.get('id') or '')]


def verify_question_rows(db_file, questions):
    import sqlite3
    db = sqlite3.connect(str(db_file))
    db.row_factory = sqlite3.Row
    checked, failures = [], []
    for item in questions:
        question_id = item['id']
        head = db.execute('SELECT * FROM questions WHERE id=?', (question_id,)).fetchone()
        if head is None:
            failures.append({'id': question_id, 'reason': 'question-missing'})
            continue
        body = db.execute('SELECT * FROM question_versions WHERE question_id=? AND version=?',
                          (question_id, head['current_version'])).fetchone()
        publication = db.execute('SELECT * FROM question_publications WHERE question_id=?', (question_id,)).fetchone()
        audit = db.execute('SELECT * FROM question_audits WHERE question_id=? ORDER BY created_at DESC',
                           (question_id,)).fetchone()
        knowledge = db.execute('SELECT node_id, role FROM question_knowledge WHERE question_id=? AND question_version=?',
                               (question_id, head['current_version'])).fetchall()
        # Publication hash always equals the current version hash. The audit row keeps the
        # source-content hash it was produced from (the importer attaches subject/topic/
        # courseId/sourceRef metadata), so the two hashes legitimately differ; the audit
        # row is linked through question_publications.audit_id instead.
        ok = (head['status'] == 'active' and body is not None
              and body['review_status'] == 'approved'
              and publication is not None and publication['status'] == 'published'
              and int(publication['question_version']) == int(head['current_version'])
              and publication['content_hash'] == body['content_hash']
              and audit is not None and audit['verdict'] == 'approved'
              and publication['audit_id'] == audit['id']
              and [row['node_id'] for row in knowledge] == item['nodeIds'])
        record = {'id': question_id, 'version': head['current_version'], 'type': body['type'] if body else None,
                  'status': head['status'], 'reviewStatus': body['review_status'] if body else None,
                  'published': publication['status'] if publication else None,
                  'contentHashMatch': bool(publication and body and publication['content_hash'] == body['content_hash']),
                  'auditVerdict': audit['verdict'] if audit else None,
                  'auditLinked': bool(publication and audit and publication['audit_id'] == audit['id']),
                  'nodeIds': [row['node_id'] for row in knowledge], 'ok': ok}
        checked.append(record)
        if not ok:
            failures.append({'id': question_id, 'record': record})
    db.close()
    return checked, failures


def node_coverage(db_file, course_id):
    import sqlite3
    db = sqlite3.connect(str(db_file))
    db.row_factory = sqlite3.Row
    rows = db.execute("""
        SELECT k.id AS node_id, k.title,
               (SELECT COUNT(*) FROM question_knowledge qk
                JOIN questions q ON q.id=qk.question_id AND q.current_version=qk.question_version AND q.status='active'
                JOIN question_versions v ON v.question_id=qk.question_id AND v.version=qk.question_version AND v.review_status='approved'
                JOIN question_publications p ON p.question_id=qk.question_id AND p.question_version=qk.question_version
                     AND p.content_hash=v.content_hash AND p.status='published'
                WHERE qk.node_id=k.id) AS published
        FROM knowledge_nodes k
        WHERE k.course_id=? AND k.parent_id IS NOT NULL
        ORDER BY k.sort, k.title
    """, (course_id,)).fetchall()
    db.close()
    return {row['node_id']: {'title': row['title'], 'published': row['published']} for row in rows}


def evidence_dir(key):
    return COURSE_INFO[key]['evidence']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', required=True, choices=['ds', 'co'])
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--baseline-db', default='', help='DB snapshot to use for the before-state counts')
    parser.add_argument('--data-dir', default='',
                        help='directory containing workspace.sqlite; default is the isolated R4 copy')
    options = parser.parse_args(argv)
    key = options.course
    info = COURSE_INFO[key]
    work = WORKS[key]
    db = (Path(options.data_dir) / 'workspace.sqlite') if options.data_dir else db_path(key)
    report = AUDIT / (info['report_prefix'] + '-merged.json')
    merged = load_json(report)
    approved = [record for record in merged['questions'] if record['verdict'] == 'approved']
    approved_ids = {record['id'] for record in approved}
    accepted = [item for item in r4_questions(info) if item['id'] in approved_ids]
    questions = accepted
    plan = {'course': info['id'], 'db': str(db), 'report': str(report),
            'authored': len(questions), 'approved': len(approved), 'rejected': len(merged['questions']) - len(approved),
            'acceptedForImport': len(accepted)}
    if not options.apply:
        print(json.dumps({**plan, 'dryRun': True}, ensure_ascii=False, indent=1))
        return 0
    work.mkdir(parents=True, exist_ok=True)
    backup = work / 'db' / ('workspace.before-r4-' + time.strftime('%H%M%S') + '.sqlite')
    shutil.copy2(db, backup)
    steps = []
    before = published_counts(Path(options.baseline_db) if options.baseline_db else db)
    steps.append(run(['-m', 'scripts.apply_question_audit', '--report', str(report),
                      '--source', str(info['file']), '--data-dir', str(db.parent), '--apply', '--update-source']))
    steps.append(run(['-m', 'scripts.import_course_incremental', '--course-file', str(info['file']),
                      '--data-dir', str(db.parent), '--apply']))
    steps.append(run(['-m', 'scripts.apply_question_audit', '--report', str(report),
                      '--source', str(info['file']), '--data-dir', str(db.parent), '--apply', '--update-source']))
    steps.append(run(['-m', 'scripts.import_course_incremental', '--course-file', str(info['file']),
                      '--data-dir', str(db.parent), '--verify-only'], expect=(0, 1)))
    verify = steps[-1]
    after = published_counts(db)
    coverage = node_coverage(db, info['id'])
    checked, failures = verify_question_rows(db, accepted)
    verify_payload = json.loads(verify['stdout'])
    payload = {'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'plan': plan,
               'backup': str(backup), 'before': before, 'after': after,
               'steps': [{'args': step['args'], 'returncode': step['returncode'],
                          'seconds': step['seconds'],
                          'stdout': step['stdout'][-2500:] if index < len(steps) - 1 else ''}
                         for index, step in enumerate(steps)],
               'verifyOnly': verify_payload,
               'coverage': coverage,
               'questionChecks': {'checked': len(checked), 'failures': failures},
               'gaps': verify_payload.get('gaps') or {},
               'leaves': verify_payload.get('leaves'), 'covered': verify_payload.get('covered')}
    write_json(work / 'publish-evidence.json', payload)
    write_json(evidence_dir(key) / 'verify-only-final.json', verify_payload)
    write_json(evidence_dir(key) / 'db-question-checks.json', {'checked': len(checked), 'failures': failures})
    print(json.dumps({'course': info['id'], 'before': before, 'after': after,
                      'leaves': verify_payload.get('leaves'), 'covered': verify_payload.get('covered'),
                      'gaps': verify_payload.get('gaps'), 'questionFailures': failures[:5],
                      'questionFailuresCount': len(failures)}, ensure_ascii=False, indent=1))
    return 0 if not verify_payload.get('gaps') and not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
