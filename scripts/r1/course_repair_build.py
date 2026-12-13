"""Build the R1 course-quarantine repair candidate file from authored content.

Reads authored repairs (.tmp/r1-course/author_*.json), merges them with the current
course questions (same id/nodeIds kept), sets questionVersion = current DB version + 1,
runs the offline structural/deterministic pre-checks and writes the candidate payload
consumed by scripts.audit_questions_v2 --source custom.

Usage:
  python -m scripts.r1.course_repair_build --author .tmp/r1-course/author_co.json \
      --out .tmp/r1-course/repairs_co.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from backend.xueya.question_audit import deterministic_check, structural_check

ROOT = Path(__file__).resolve().parents[2]
COURSES = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'
DEFAULT_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
CONTENT_FIELDS = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                  'difficulty', 'sourceType', 'licenseStatus')


def load_courses():
    index = {}
    for path in sorted(COURSES.glob('*.json')):
        payload = json.loads(path.read_text(encoding='utf-8'))
        for question in payload.get('questions') or []:
            index[question.get('id')] = (path, question)
    return index


def db_versions(path):
    if not Path(path).exists():
        return {}
    db = sqlite3.connect('file:' + str(Path(path).resolve()) + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    rows = db.execute('SELECT id, current_version, status FROM questions').fetchall()
    db.close()
    return {row['id']: (row['current_version'], row['status']) for row in rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--author', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--db', default=str(DEFAULT_DB))
    options = parser.parse_args(argv)
    authored = json.loads(Path(options.author).read_text(encoding='utf-8'))['questions']
    courses = load_courses()
    versions = db_versions(options.db)
    questions, failures = [], []
    for qid, content in authored.items():
        if qid not in courses:
            failures.append({'id': qid, 'reason': 'question-not-in-course-json'})
            continue
        path, original = courses[qid]
        current, status = versions.get(qid, (1, 'unknown'))
        candidate = {'id': qid, 'nodeIds': list(original.get('nodeIds') or [])}
        for field in CONTENT_FIELDS:
            if field in content:
                candidate[field] = content[field]
            elif field in original:
                candidate[field] = original[field]
        if 'verification' in content:
            candidate['verification'] = content['verification']
        candidate['version'] = int(current) + 1
        candidate['questionVersion'] = int(current) + 1
        structural = structural_check(candidate)
        deterministic = deterministic_check(candidate)
        if not structural.ok:
            failures.append({'id': qid, 'reason': 'structural', 'errors': structural.errors})
            continue
        if deterministic.get('status') == 'fail':
            failures.append({'id': qid, 'reason': 'deterministic', 'detail': deterministic})
            continue
        candidate['_meta'] = {'courseFile': path.name, 'oldVersion': int(current),
                              'oldStatus': status,
                              'structuralWarnings': structural.warnings,
                              'deterministicStatus': deterministic.get('status')}
        questions.append(candidate)
    payload = {'batch': Path(options.author).stem, 'total': len(questions),
               'failures': failures, 'questions': questions}
    out = Path(options.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'out': str(out), 'prepared': len(questions), 'failures': failures,
                      'warnings': {q['id']: q['_meta']['structuralWarnings']
                                   for q in questions if q['_meta']['structuralWarnings']}},
                     ensure_ascii=False, indent=1))
    return 0 if not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
