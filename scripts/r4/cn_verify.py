"""End-to-end verification of the R4 CN course on an isolated database copy.

Run order (each step is a real command, no data is fabricated):
  1. copy .tmp/delivery/db/workspace.sqlite -> .tmp/r4-cn/db/workspace.sqlite (--fresh)
  2. scripts.import_course_incremental --apply   (create/update chapters+nodes, insert new approved)
  3. scripts.apply_question_audit --apply        (v2 gate publishes only the R4 new-question report;
                                                  legacy questions are NOT re-audited or re-versioned)
  4. scripts.r4.cn_outline_migration --apply     (remap legacy node references, delete old leaves)
  5. scripts.import_course_incremental --verify-only (52 leaves, gaps empty)
  6. custom SQL checks: gate, graph shape, type mix, publication counts, old ids absent
Evidence JSON/TXT goes to docs/redesign/第二轮整改/R4_证据/cn/.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import (AUDIT_DIR, COURSE_FILE, COURSE_ID, EVIDENCE, ROOT, WORK, load_json, write_json)

PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')
DEFAULT_DB = WORK / 'db'
NEW_QUESTION_ID = re.compile(r'^cn-c\d{2}-n\d{2}-q\d+$')
LEGACY_QUESTION_ID = re.compile(r'^cn-c\d{2}-n\d-q\d+$')


def run(command, description, allow_failure=False):
    print('$', ' '.join(str(x) for x in command), flush=True)
    result = subprocess.run([str(x) for x in command], cwd=ROOT, capture_output=True, text=True,
                            encoding='utf-8', timeout=3600)
    print(description, 'exit', result.returncode, flush=True)
    if result.returncode != 0 and not allow_failure:
        print(result.stdout[-4000:])
        print(result.stderr[-4000:])
        raise SystemExit('step failed: ' + description)
    return result


def only_new_question_report(course_payload):
    report = load_json(AUDIT_DIR / 'audit-v2-cn-r4-final.json')
    new_ids = {question['id'] for question in course_payload.get('questions') or [] if NEW_QUESTION_ID.match(question['id'])}
    records = [record for record in report.get('questions') or [] if record['id'] in new_ids]
    payload = {**report, 'total': len(records),
               'approved': sum(1 for record in records if record.get('verdict') == 'approved'),
               'rejected': sum(1 for record in records if record.get('verdict') != 'approved'),
               'questions': records,
               'scope': 'R4 new questions only; legacy R1 evidence is not re-run'}
    path = WORK / 'audit-report-new-only.json'
    write_json(path, payload)
    return path, payload


def connect(data_dir):
    connection = sqlite3.connect(str(Path(data_dir) / 'workspace.sqlite'))
    connection.row_factory = sqlite3.Row
    return connection


def custom_checks(data_dir, course_payload, report_payload, baseline):
    db = connect(data_dir)
    try:
        meta = {row['key']: row['value'] for row in db.execute('SELECT key,value FROM meta').fetchall()}
        gate = json.loads(meta.get('qa:gate-version') or '{}')
        course = dict(db.execute('SELECT * FROM course_catalog WHERE id=?', (COURSE_ID,)).fetchone())
        chapters = db.execute("SELECT id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NULL ORDER BY sort",
                              (COURSE_ID,)).fetchall()
        leaves = db.execute("SELECT id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL",
                            (COURSE_ID,)).fetchall()
        old_ids = [row['id'] for row in leaves if not re.match(r'^cn-c\d{2}-n\d{2}$', row['id'])]
        published_rows = db.execute(
            "SELECT q.id,v.type,v.content_hash,v.version,q.current_version,qk.node_id "
            "FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
            "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
            "WHERE v.course_id=? AND q.status='active' ORDER BY q.id", (COURSE_ID,)).fetchall()
        per_node, per_node_types = {}, {}
        for row in published_rows:
            per_node[row['node_id']] = per_node.get(row['node_id'], 0) + 1
            per_node_types.setdefault(row['node_id'], {}).setdefault(row['type'], 0)
            per_node_types[row['node_id']][row['type']] += 1
        gaps = {node['id']: per_node.get(node['id'], 0) for node in leaves if per_node.get(node['id'], 0) < 3}
        single_type = {node_id: types for node_id, types in per_node_types.items() if len(types) < 2}
        report_approved = {record['id'] for record in report_payload.get('questions') or []
                           if record.get('verdict') == 'approved'}
        approved_in_db = {row['id'] for row in published_rows}
        missing_report = sorted(report_approved - approved_in_db)
        total_published = db.execute("SELECT COUNT(*) c FROM question_publications WHERE status='published'").fetchone()['c']
        baseline_published = baseline['published']
        expected_published = baseline_published + len(report_approved & approved_in_db)
        counts = {
            'questions': db.execute('SELECT COUNT(*) c FROM questions').fetchone()['c'],
            'questionVersions': db.execute('SELECT COUNT(*) c FROM question_versions').fetchone()['c'],
            'published': total_published,
            'attempts': db.execute('SELECT COUNT(*) c FROM attempts').fetchone()['c'],
        }
        legacy_published = db.execute(
            "SELECT COUNT(*) c FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "WHERE v.course_id=? AND q.status='active' AND q.id IN (" +
            ','.join('?' for _ in [1]) + ')', (COURSE_ID, 'x')).fetchone()['c'] if False else None
        result = {
            'gate': gate.get('version'),
            'courseDescription': course['description'] if course else None,
            'chapters': [dict(row) for row in chapters],
            'chapterCount': len(chapters),
            'leafCount': len(leaves),
            'unexpectedLeafIds': old_ids,
            'publishedByNode': per_node,
            'typesByNode': per_node_types,
            'gaps': gaps,
            'singleTypeNodes': single_type,
            'publishedTotals': counts,
            'reportApproved': len(report_approved),
            'reportApprovedPublished': len(report_approved & approved_in_db),
            'reportApprovedMissing': missing_report,
            'courseQuestionIds': len([q for q in course_payload.get('questions') or [] if NEW_QUESTION_ID.match(q['id'])]),
        }
        result['publishedDelta'] = {'baseline': baseline_published, 'expected': expected_published,
                                    'actual': total_published,
                                    'newlyPublished': total_published - baseline_published}
        result['ok'] = (result['gate'] == 'qa-v2.0' and result['chapterCount'] == 10
                        and result['leafCount'] == 52 and not gaps and not single_type
                        and not old_ids and not missing_report
                        and total_published == expected_published)
        return result
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(DEFAULT_DB))
    parser.add_argument('--course-file', default=str(COURSE_FILE))
    parser.add_argument('--fresh', action='store_true', help='copy .tmp/delivery/db/workspace.sqlite first')
    parser.add_argument('--skip-import', action='store_true')
    parser.add_argument('--skip-apply', action='store_true')
    parser.add_argument('--skip-migration', action='store_true')
    parser.add_argument('--baseline-published', type=int, default=634)
    options = parser.parse_args(argv)
    data_dir = Path(options.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    course_payload = load_json(options.course_file)
    steps = {}
    if options.fresh:
        source = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
        shutil.copy2(source, data_dir / 'workspace.sqlite')
        steps['databaseCopy'] = {'from': str(source), 'to': str(data_dir / 'workspace.sqlite')}
        baseline_db = connect(data_dir)
        try:
            baseline = {'published': baseline_db.execute(
                "SELECT COUNT(*) c FROM question_publications WHERE status='published'").fetchone()['c'],
                'questions': baseline_db.execute('SELECT COUNT(*) c FROM questions').fetchone()['c'],
                'questionVersions': baseline_db.execute('SELECT COUNT(*) c FROM question_versions').fetchone()['c'],
                'attempts': baseline_db.execute('SELECT COUNT(*) c FROM attempts').fetchone()['c']}
        finally:
            baseline_db.close()
        write_json(WORK / 'baseline-published.json', baseline)
        steps['baseline'] = baseline
    # Phase A: remap legacy question knowledge links off the legacy 36 leaf nodes and delete those
    # leaves BEFORE the incremental import. The import would otherwise violate the schema's
    # UNIQUE(course_id,parent_id,title) constraint because some outline nodes reuse legacy titles.
    manifest_path = WORK / 'cn-node-migration-manifest.json'
    if not options.skip_migration:
        result = run([PY, '-m', 'scripts.r4.cn_outline_migration', '--data-dir', data_dir, '--apply',
                      '--manifest', manifest_path, '--allow-missing-targets'],
                     'outline node migration (pre-import remap)')
        steps['migrationPhaseA'] = {'manifest': str(manifest_path), 'stdout': result.stdout[-3000:]}
    if not options.skip_import:
        result = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', options.course_file,
                      '--data-dir', data_dir, '--apply'], 'incremental import')
        steps['incrementalImport'] = json.loads(result.stdout[result.stdout.find('{'):]) if '{' in result.stdout else {}
        if not steps['incrementalImport']:
            steps['incrementalImport'] = {'raw': result.stdout[-2000:]}
    if not options.skip_apply:
        report_path, report_payload = only_new_question_report(course_payload)
        result = run([PY, '-m', 'scripts.apply_question_audit', '--report', report_path,
                      '--source', options.course_file, '--data-dir', data_dir, '--apply'], 'apply v2 audit')
        steps['applyAudit'] = json.loads(result.stdout[result.stdout.find('{'):]) if '{' in result.stdout else {'raw': result.stdout[-2000:]}
    if not options.skip_migration:
        result = run([PY, '-m', 'scripts.r4.cn_outline_migration', '--data-dir', data_dir, '--apply',
                      '--manifest', manifest_path],
                     'outline node migration (coverage refresh)')
        steps['migrationPhaseB'] = {'manifest': str(manifest_path), 'stdout': result.stdout[-3000:]}
    verify = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', options.course_file,
                  '--data-dir', data_dir, '--verify-only'], 'verify-only', allow_failure=True)
    verify_payload = None
    try:
        verify_payload = json.loads(verify.stdout[verify.stdout.find('{'):])
    except ValueError:
        verify_payload = {'raw': verify.stdout[-3000:]}
    steps['verifyOnly'] = verify_payload
    baseline = {'published': options.baseline_published}
    if (WORK / 'baseline-published.json').exists():
        baseline = load_json(WORK / 'baseline-published.json')
    checks = custom_checks(data_dir, course_payload, load_json(WORK / 'audit-report-new-only.json'), baseline)
    steps['customChecks'] = checks
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    write_json(EVIDENCE / 'verify-final.json', steps)
    manifest_source = WORK / 'cn-node-migration-manifest.json'
    if manifest_source.exists():
        write_json(EVIDENCE / 'cn-node-migration-manifest.json', load_json(manifest_source))
    lines = ['course=' + COURSE_ID,
             'gate=' + str(checks['gate']),
             'chapters=' + str(checks['chapterCount']),
             'leaves=' + str(checks['leafCount']),
             'gaps=' + json.dumps(checks['gaps'], ensure_ascii=False),
             'singleTypeNodes=' + json.dumps(checks['singleTypeNodes'], ensure_ascii=False),
             'unexpectedLeafIds=' + json.dumps(checks['unexpectedLeafIds'], ensure_ascii=False),
             'publishedTotals=' + json.dumps(checks['publishedTotals'], ensure_ascii=False),
             'reportApproved=' + str(checks['reportApproved']),
             'reportApprovedPublished=' + str(checks['reportApprovedPublished']),
             'ok=' + str(checks['ok'])]
    (EVIDENCE / 'verify-final.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'ok': checks['ok'], 'evidence': str(EVIDENCE / 'verify-final.json'),
                      'gate': checks['gate'], 'chapters': checks['chapterCount'],
                      'leaves': checks['leafCount'], 'gaps': checks['gaps'],
                      'singleTypeNodes': checks['singleTypeNodes'],
                      'publishedTotals': checks['publishedTotals']}, ensure_ascii=False, indent=2))
    return 0 if checks['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
