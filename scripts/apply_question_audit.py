"""Apply a v2 audit report to source content and the catalog publication gate.

Approved records become published; rejected records become quarantined. Source files
keep previous review evidence and gain an audit block. The catalog DB receives an
immutable audit row, a publication row, and (when content changed) a new question
version. No old version is deleted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import dumps, require, utc_now
from backend.xueya.database import Database

ROOT = Path(__file__).resolve().parents[1]


def audit_id(record):
    return 'audit-' + __import__('backend.xueya.common', fromlist=['digest']).digest(
        [record['id'], record.get('questionVersion'), record.get('contentHash'), record.get('auditVersion', 'qa-v2.0')])[:40]


def record_row(record):
    return (audit_id(record), record['id'], int(record.get('questionVersion') or 1),
            record.get('contentHash'), record.get('auditVersion', 'qa-v2.0'),
            record.get('scene', ''), record.get('subject', ''), record.get('type', ''),
            1 if record.get('structural', {}).get('ok') else 0,
            record.get('deterministic', {}).get('status', 'not_applicable'),
            record.get('independent', {}).get('status', 'pending'),
            record.get('semantic', {}).get('status', 'pending'),
            'pass' if record.get('verdict') == 'approved' else 'fail',
            record.get('verdict', 'rejected'), dumps(record.get('failureReasons') or []),
            dumps(record.get('independent') or {}), dumps(record.get('semantic') or {}),
            dumps(record.get('deterministic') or {}), record.get('model', ''), record.get('contentHash', ''),
            record.get('auditedAt') or utc_now())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', default=str(ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-latest.json'))
    parser.add_argument('--source', default=str(ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'))
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp' / 'delivery' / 'db'))
    parser.add_argument('--update-source', action='store_true')
    parser.add_argument('--activate-gate', action='store_true')
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    report = json.loads(Path(options.report).read_text(encoding='utf-8'))
    source = json.loads(Path(options.source).read_text(encoding='utf-8'))
    records = {row['id']: row for row in report.get('questions') or []}
    db = Database(Path(options.data_dir) / 'workspace.sqlite')
    try:
        if not schema_ready(db):
            apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        summary = {'approved': 0, 'rejected': 0, 'sourceUpdated': 0, 'dbVersionUpdated': 0}
        with db.transaction():
            for question in source.get('questions') or []:
                record = records.get(question.get('id'))
                if not record:
                    continue
                changed = False
                old_review = question.get('review')
                question['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                                     'auditId': audit_id(record), 'contentHash': record.get('contentHash'),
                                     'verdict': record.get('verdict'), 'model': record.get('model'),
                                     'failureReasons': record.get('failureReasons') or [],
                                     'auditedAt': record.get('auditedAt') or utc_now()}
                if record.get('verdict') == 'approved':
                    summary['approved'] += 1
                    question['review'] = {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
                                          'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                                          'auditId': audit_id(record), 'rulesVersion': record.get('rulesVersion')}
                    if old_review and old_review.get('status') != 'approved_v2':
                        question.setdefault('previousReviews', []).append(old_review)
                    changed = True
                else:
                    summary['rejected'] += 1
                    question['review'] = {'status': 'rejected_v2', 'method': 'qa-v2-independent+semantic',
                                          'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                                          'auditId': audit_id(record), 'rulesVersion': record.get('rulesVersion')}
                    if old_review and old_review.get('status') != 'rejected_v2':
                        question.setdefault('previousReviews', []).append(old_review)
                    changed = True
                if options.apply and options.update_source and changed:
                    summary['sourceUpdated'] += 1
                # DB audit row and gate update.
                db.execute('INSERT OR REPLACE INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,qtype,'
                           'structural_ok,deterministic_status,independent_status,semantic_status,teaching_status,verdict,failure_reasons_json,'
                           'independent_json,semantic_json,deterministic_json,model,input_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           record_row(record))
                current_row = db.one('SELECT v.* FROM question_versions v JOIN questions q ON q.id=v.question_id AND v.version=q.current_version WHERE q.id=?', (question['id'],))
                if record.get('verdict') == 'approved':
                    if options.apply:
                        db.execute('UPDATE questions SET status=? WHERE id=?', ('active', question['id']))
                        current = db.one('SELECT current_version FROM questions WHERE id=?', (question['id'],))
                        if current:
                            current_hash = db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?',
                                                  (question['id'], current['current_version']))
                            if not current_hash or current_hash.get('content_hash') != record.get('contentHash'):
                                # Insert the repaired source version because the content hash changed.
                                knowledge = [{'nodeId': row['node_id'], 'role': row.get('role') or 'primary'} for row in db.all(
                                    'SELECT node_id,role FROM question_knowledge WHERE question_id=? ORDER BY node_id', (question['id'],))]
                                body = dict(question)
                                # Course source files omit subject/topic/courseId; inherit them from the current DB version.
                                for field in ('subject', 'topic', 'courseId'):
                                    if not body.get(field) and current_row:
                                        body[field] = current_row.get(field)
                                body['knowledge'] = knowledge
                                body['reviewStatus'] = 'approved'
                                target_version = int(question.get('version') or (current['current_version'] + 1))
                                if target_version <= int(current['current_version']):
                                    target_version = int(current['current_version']) + 1
                                body['version'] = target_version
                                repo.replace_question_version(body)
                                summary['dbVersionUpdated'] += 1
                        actual = db.one('SELECT q.current_version,v.content_hash FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.id=?', (question['id'],))
                        if actual:
                            repo.publish_question(question['id'], actual['current_version'], actual['content_hash'], audit_id(record))
                else:
                    if options.apply:
                        db.execute('UPDATE questions SET status=? WHERE id=?', ('quarantined', question['id']))
                        actual = db.one('SELECT q.current_version,v.content_hash FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.id=?', (question['id'],))
                        if actual:
                            repo.quarantine_question(question['id'], actual['current_version'], actual['content_hash'], audit_id(record))
            if options.apply:
                # Only enable the gate when the caller explicitly asks; tests can run legacy mode otherwise.
                if options.activate_gate:
                    repo.set_audit_gate('qa-v2.0')
            if not options.apply:
                raise _Rollback()
    except _Rollback:
        print(json.dumps({'dryRun': True, 'report': report.get('total'), 'approved': report.get('approved'),
                          'rejected': report.get('rejected')}, ensure_ascii=False))
        return 0
    finally:
        db.close()
    if options.apply and options.update_source:
        Path(options.source).write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'dryRun': False, 'report': report.get('total'), **summary}, ensure_ascii=False))
    return 0


class _Rollback(Exception):
    pass


if __name__ == '__main__':
    raise SystemExit(main())
