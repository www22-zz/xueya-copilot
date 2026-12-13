"""End-to-end verification of the R4 AI Agent course on an isolated delivery-DB copy.

Real command sequence (no fabricated data; the shared delivery DB and other courses are untouched):
  1. copy .tmp/delivery/db/workspace.sqlite -> .tmp/r4-agent/db/workspace.sqlite (--fresh) + baseline
  2. scripts.import_course_incremental --apply           (create course/chapters/nodes, insert approved questions)
  3. scripts.apply_question_audit --apply --update-source (publish exactly the qa-v2 approved set)
  4. scripts.r4.agent_build_course --stage sync           (chapter questions = top-level questions)
  5. scripts.import_course_incremental --verify-only      (gaps must be empty)
  6. custom SQL checks: gate, chapter/leaf shape, per-leaf published>=3 and >=2 types,
     published totals = baseline + approved, other courses unchanged, attempts unchanged
Evidence: docs/redesign/第二轮整改/R4_证据/agent/verify-final.json|txt
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.agent_common import (AUDIT_DIR, COURSE_FILE, COURSE_ID, DB_DIR, DELIVERY_DB, EVIDENCE,
                                     PY, ROOT, WORK, load_json, write_json)

FINAL_REPORT = AUDIT_DIR / 'audit-v2-agent-r4-final.json'
BASELINE = WORK / 'baseline.json'
STEPS = WORK / 'verify-steps.json'


def run(command, description, *, allow_failure=False):
    print('$', ' '.join(str(item) for item in command), flush=True)
    started = time.time()
    result = subprocess.run([str(item) for item in command], cwd=ROOT, capture_output=True,
                            text=True, encoding='utf-8', timeout=3600)
    duration = round(time.time() - started, 1)
    print(description, 'exit', result.returncode, '(' + str(duration) + 's)', flush=True)
    if result.returncode != 0 and not allow_failure:
        print(result.stdout[-4000:])
        print(result.stderr[-4000:])
        raise SystemExit('step failed: ' + description)
    return result


def connect(data_dir):
    connection = sqlite3.connect(str(Path(data_dir) / 'workspace.sqlite'))
    connection.row_factory = sqlite3.Row
    return connection


def snapshot(data_dir):
    db = connect(data_dir)
    try:
        meta = {row['key']: row['value'] for row in db.execute('SELECT key,value FROM meta').fetchall()}
        try:
            gate = json.loads(meta.get('qa:gate-version') or '{}').get('version')
        except ValueError:
            gate = None
        per_course = {}
        rows = db.execute(
            "SELECT v.course_id AS course_id, COUNT(*) AS published FROM questions q "
            "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
            "GROUP BY v.course_id").fetchall()
        for row in rows:
            # Normalise keys so the JSON round-trip used for the baseline comparison is stable
            # (legacy questions have no course_version course_id and would become None).
            per_course[str(row['course_id'])] = row['published']
        return {'gate': gate,
                'courses': db.execute('SELECT COUNT(*) AS c FROM course_catalog').fetchone()['c'],
                'questions': db.execute('SELECT COUNT(*) AS c FROM questions').fetchone()['c'],
                'questionVersions': db.execute('SELECT COUNT(*) AS c FROM question_versions').fetchone()['c'],
                'published': db.execute(
                    "SELECT COUNT(*) AS c FROM question_publications WHERE status='published'").fetchone()['c'],
                'quarantined': db.execute(
                    "SELECT COUNT(*) AS c FROM question_publications WHERE status='quarantined'").fetchone()['c'],
                'attempts': db.execute('SELECT COUNT(*) AS c FROM attempts').fetchone()['c'],
                'knowledgeNodes': db.execute('SELECT COUNT(*) AS c FROM knowledge_nodes').fetchone()['c'],
                'audits': db.execute('SELECT COUNT(*) AS c FROM question_audits').fetchone()['c'],
                'publishedByCourse': per_course}
    finally:
        db.close()


def course_file_summary():
    payload = load_json(COURSE_FILE)
    questions = payload.get('questions') or []
    by_type = {}
    for question in questions:
        by_type[question['type']] = by_type.get(question['type'], 0) + 1
    return {'chapters': len(payload.get('chapters') or []),
            'nodes': sum(len(chapter.get('nodes') or []) for chapter in payload.get('chapters') or []),
            'questions': len(questions), 'quarantined': len(payload.get('quarantinedQuestions') or []),
            'byType': by_type,
            'approved': sum(1 for question in questions
                            if (question.get('review') or {}).get('status') == 'approved_v2')}


def custom_checks(data_dir, baseline):
    db = connect(data_dir)
    try:
        course = db.one if False else None
        course_row = db.execute('SELECT * FROM course_catalog WHERE id=?', (COURSE_ID,)).fetchone()
        course = dict(course_row) if course_row else None
        chapters = db.execute('SELECT id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NULL '
                              'ORDER BY sort', (COURSE_ID,)).fetchall()
        leaves = db.execute('SELECT id,title,content_l1,content_l2,goals_json FROM knowledge_nodes '
                            'WHERE course_id=? AND parent_id IS NOT NULL ORDER BY id',
                            (COURSE_ID,)).fetchall()
        published_rows = db.execute(
            "SELECT q.id, v.type, v.content_hash, v.version, q.current_version, qk.node_id "
            "FROM questions q "
            "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
            "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
            "WHERE v.course_id=? AND q.status='active' ORDER BY q.id", (COURSE_ID,)).fetchall()
        per_node, per_node_types = {}, {}
        for row in published_rows:
            per_node[row['node_id']] = per_node.get(row['node_id'], 0) + 1
            per_node_types.setdefault(row['node_id'], {})[row['type']] = \
                per_node_types.setdefault(row['node_id'], {}).get(row['type'], 0) + 1
        gaps = {leaf['id']: per_node.get(leaf['id'], 0) for leaf in leaves
                if per_node.get(leaf['id'], 0) < 3}
        single_type = {node_id: types for node_id, types in per_node_types.items() if len(types) < 2}
        empty_content = [leaf['id'] for leaf in leaves
                         if not (leaf['content_l1'] or '').strip() or not (leaf['content_l2'] or '').strip()
                         or not json.loads(leaf['goals_json'] or '[]')]
        meta = {row['key']: row['value'] for row in db.execute('SELECT key,value FROM meta').fetchall()}
        gate = json.loads(meta.get('qa:gate-version') or '{}').get('version')
        after = snapshot(data_dir)
        other_courses = {key: value for key, value in after['publishedByCourse'].items()
                         if key != COURSE_ID}
        baseline_other = {key: value for key, value in baseline['publishedByCourse'].items()
                          if key != COURSE_ID}
        published_ids = {row['id'] for row in published_rows}
        course_payload = load_json(COURSE_FILE)
        file_approved_ids = {question['id'] for question in course_payload.get('questions') or []
                             if (question.get('review') or {}).get('status') == 'approved_v2'}
        audits = db.execute("SELECT COUNT(*) AS c FROM question_audits WHERE question_id LIKE 'ag-%'").fetchone()['c']
        result = {
            'gate': gate,
            'course': {'id': course['id'], 'kind': course['kind'], 'visibility': course['visibility'],
                       'status': course['status'], 'name': course['name']} if course else None,
            'chapterCount': len(chapters),
            'chapters': [dict(row) for row in chapters],
            'leafCount': len(leaves),
            'emptyContentNodes': empty_content,
            'publishedByNode': per_node,
            'typesByNode': per_node_types,
            'gaps': gaps,
            'singleTypeNodes': single_type,
            'courseQuestionAuditRows': audits,
            'publishedForCourse': len(published_rows),
            'fileApproved': len(file_approved_ids),
            'publishedMissingFromFile': sorted(published_ids - file_approved_ids),
            'fileApprovedNotPublished': sorted(file_approved_ids - published_ids),
            'publishedTotals': {key: after[key] for key in
                                ('courses', 'questions', 'questionVersions', 'published',
                                 'quarantined', 'attempts', 'knowledgeNodes', 'audits')},
            'publishedDelta': {'baseline': baseline['published'],
                               'expected': baseline['published'] + len(file_approved_ids),
                               'actual': after['published'],
                               'newlyPublished': after['published'] - baseline['published']},
            'otherCoursesUnchanged': other_courses == baseline_other,
            'attemptsUnchanged': after['attempts'] == baseline['attempts'],
        }
        result['ok'] = (gate == 'qa-v2.0' and course is not None and course['status'] == 'published'
                        and course['visibility'] == 'public' and len(chapters) == 9
                        and len(leaves) == 48 and not gaps and not single_type and not empty_content
                        and not result['publishedMissingFromFile']
                        and not result['fileApprovedNotPublished']
                        and after['published'] == baseline['published'] + len(file_approved_ids)
                        and result['otherCoursesUnchanged'] and result['attemptsUnchanged']
                        and audits >= len(file_approved_ids))
        return result
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(DB_DIR))
    parser.add_argument('--course-file', default=str(COURSE_FILE))
    parser.add_argument('--report', default=str(FINAL_REPORT))
    parser.add_argument('--fresh', action='store_true', help='copy the delivery DB first')
    parser.add_argument('--skip-import', action='store_true')
    parser.add_argument('--skip-apply', action='store_true')
    options = parser.parse_args(argv)
    data_dir = Path(options.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    steps = {}
    if options.fresh:
        source = DELIVERY_DB
        target = data_dir / 'workspace.sqlite'
        shutil.copy2(source, target)
        import hashlib
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        baseline = snapshot(data_dir)
        baseline.update({'source': str(source.relative_to(ROOT)), 'target': str(target.relative_to(ROOT)),
                         'sha256': digest, 'copiedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')})
        write_json(BASELINE, baseline)
        steps['databaseCopy'] = {key: baseline[key] for key in
                                 ('source', 'target', 'sha256', 'copiedAt')}
        steps['baseline'] = baseline
        print(json.dumps({'databaseCopy': steps['databaseCopy'],
                          'baseline': {key: baseline[key] for key in
                                       ('published', 'questions', 'attempts', 'gate')}},
                         ensure_ascii=False, indent=2))
    if not BASELINE.exists():
        raise SystemExit('baseline missing: run with --fresh first')
    baseline = load_json(BASELINE)
    if not options.skip_import:
        result = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', options.course_file,
                      '--data-dir', data_dir, '--apply'], 'incremental import --apply')
        text = result.stdout
        steps['incrementalImport'] = json.loads(text[text.find('{'):]) if '{' in text else {'raw': text[-2000:]}
    if not options.skip_apply:
        result = run([PY, '-m', 'scripts.apply_question_audit', '--report', options.report,
                      '--source', options.course_file, '--data-dir', data_dir, '--apply',
                      '--update-source'], 'apply qa-v2 audit --apply --update-source')
        text = result.stdout
        steps['applyAudit'] = json.loads(text[text.find('{'):]) if '{' in text else {'raw': text[-2000:]}
        result = run([PY, '-m', 'scripts.r4.agent_build_course', '--stage', 'sync'], 'sync chapter questions')
        steps['sync'] = {'stdout': result.stdout.strip()[-500:]}
    verify = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', options.course_file,
                  '--data-dir', data_dir, '--verify-only'], 'verify-only', allow_failure=True)
    try:
        verify_payload = json.loads(verify.stdout[verify.stdout.find('{'):])
    except ValueError:
        verify_payload = {'raw': verify.stdout[-3000:]}
    steps['verifyOnly'] = verify_payload
    steps['customChecks'] = custom_checks(data_dir, baseline)
    steps['courseFile'] = course_file_summary()
    steps['ok'] = bool(steps['customChecks'].get('ok')) and not steps['verifyOnly'].get('gaps')
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    write_json(EVIDENCE / 'verify-final.json', steps)
    checks = steps['customChecks']
    lines = [
        'course=' + COURSE_ID,
        'gate=' + str(checks.get('gate')),
        'chapters=' + str(checks.get('chapterCount')),
        'leaves=' + str(checks.get('leafCount')),
        'gaps=' + json.dumps(checks.get('gaps'), ensure_ascii=False),
        'singleTypeNodes=' + json.dumps(checks.get('singleTypeNodes'), ensure_ascii=False),
        'emptyContentNodes=' + json.dumps(checks.get('emptyContentNodes'), ensure_ascii=False),
        'publishedForCourse=' + str(checks.get('publishedForCourse')),
        'fileApproved=' + str(checks.get('fileApproved')),
        'publishedDelta=' + json.dumps(checks.get('publishedDelta'), ensure_ascii=False),
        'otherCoursesUnchanged=' + str(checks.get('otherCoursesUnchanged')),
        'attemptsUnchanged=' + str(checks.get('attemptsUnchanged')),
        'byType=' + json.dumps(steps['courseFile'].get('byType'), ensure_ascii=False),
        'ok=' + str(steps['ok']),
    ]
    (EVIDENCE / 'verify-final.txt').write_text(chr(10).join(lines) + chr(10), encoding='utf-8')
    write_json(STEPS, steps)
    print(json.dumps({'ok': steps['ok'], 'gate': checks.get('gate'),
                      'chapters': checks.get('chapterCount'), 'leaves': checks.get('leafCount'),
                      'gaps': checks.get('gaps'), 'singleTypeNodes': checks.get('singleTypeNodes'),
                      'publishedDelta': checks.get('publishedDelta'),
                      'byType': steps['courseFile'].get('byType')}, ensure_ascii=False, indent=2))
    return 0 if steps['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())