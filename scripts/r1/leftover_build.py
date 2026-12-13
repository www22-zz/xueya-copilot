"""Build the R1 leftover repair candidate file (r1-leftover-repairs.json).

Reads the current delivery-DB copy (read-only) and the current course/bank JSON for
metadata, merges the authored repairs from scripts/r1/leftover_repairs.py, runs the
offline structural/deterministic pre-checks of backend/xueya/question_audit.py and
writes the candidate file consumed by scripts.audit_questions_v2 --source custom.

The delivery DB and the course/bank JSON are never written by this script.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.question_audit import (  # noqa: E402
    content_hash, deterministic_check, structural_check,
)
from scripts.r1.leftover_repairs import REPAIRS  # noqa: E402

DATA = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'
OUT_FILE = DATA / 'r1-leftover-repairs.json'
WORK = ROOT / '.tmp' / 'r1-leftover'
DB_COPY = WORK / 'db' / 'workspace.sqlite'
INVENTORY = WORK / 'quarantine_inventory.json'
BANK = DATA / 'exam408-generated.json'
COURSES = DATA / 'courses'
BODY_FIELDS = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
               'difficulty', 'subject', 'topic', 'courseId', 'sourceType', 'licenseStatus')


def load_bank_index():
    payload = json.loads(BANK.read_text(encoding='utf-8'))
    return {q['id']: q for q in payload.get('questions') or []}


def load_course_index():
    index = {}
    for path in sorted(COURSES.glob('*.json')):
        payload = json.loads(path.read_text(encoding='utf-8'))
        for question in payload.get('questions') or []:
            index[question['id']] = {'file': path.name, 'courseId': payload.get('id') or payload.get('courseId')}
    return index


def db_questions():
    db = sqlite3.connect('file:' + str(DB_COPY.resolve()) + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    heads = {}
    for row in db.execute('SELECT id,scene,status,current_version FROM questions'):
        heads[row['id']] = dict(row)
    versions = {}
    for row in db.execute('SELECT * FROM question_versions'):
        versions[(row['question_id'], row['version'])] = dict(row)
    knowledge = {}
    for row in db.execute('SELECT question_id,question_version,node_id FROM question_knowledge ORDER BY node_id'):
        knowledge.setdefault((row['question_id'], row['question_version']), []).append(row['node_id'])
    db.close()
    return heads, versions, knowledge


def body_from_row(row):
    return {
        'type': row['type'], 'prompt': row['prompt'],
        'options': json.loads(row['options_json']) if row['options_json'] else None,
        'parts': json.loads(row['parts_json']) if row['parts_json'] else None,
        'answer': json.loads(row['answer_json']),
        'explanation': row['explanation'], 'difficulty': row['difficulty'],
        'subject': row['subject'], 'topic': row['topic'], 'courseId': row['course_id'],
        'sourceType': row['source_type'], 'licenseStatus': row['license_status'],
    }


def main():
    inventory = json.loads(INVENTORY.read_text(encoding='utf-8'))
    old_reasons = {r['id']: (r.get('originalAudit') or {}).get('reasons') for r in inventory['questions']}
    heads, versions, knowledge = db_questions()
    bank_index = load_bank_index()
    course_index = load_course_index()
    questions, failures = [], []
    for qid, definition in REPAIRS.items():
        head = heads.get(qid)
        if head is None:
            failures.append({'id': qid, 'reason': 'question-not-found-in-db'})
            continue
        if head['status'] != 'quarantined':
            failures.append({'id': qid, 'reason': 'not-quarantined', 'status': head['status']})
            continue
        version = int(head['current_version'])
        row = versions.get((qid, version))
        if row is None:
            failures.append({'id': qid, 'reason': 'current-version-row-missing'})
            continue
        body = body_from_row(row)
        for field, value in definition['changes'].items():
            body[field] = value
        course_meta = course_index.get(qid)
        candidate = {'id': qid}
        candidate.update(body)
        candidate['nodeIds'] = knowledge.get((qid, version), [])
        candidate['scene'] = head['scene']
        if head['scene'] == 'course':
            candidate['course'] = course_meta['courseId'] if course_meta else body.get('courseId')
            candidate['courseFile'] = course_meta['file'] if course_meta else None
        else:
            candidate['course'] = None
            candidate['courseFile'] = None
            if qid not in bank_index:
                failures.append({'id': qid, 'reason': '408-question-not-in-bank-json'})
                continue
        candidate['version'] = version + 1
        candidate['questionVersion'] = version + 1
        candidate['_meta'] = {
            'oldVersion': version, 'oldStatus': head['status'],
            'repairSummary': definition['summary'], 'repairReasons': definition['reasons'],
            'oldFailureReasons': old_reasons.get(qid),
        }
        # Offline pre-checks used by the v2 gate before any model call.
        structural = structural_check(candidate)
        deterministic = deterministic_check(candidate)
        if not structural.ok:
            failures.append({'id': qid, 'reason': 'structural', 'errors': structural.errors})
            continue
        if deterministic.get('status') in ('fail', 'needs_manual'):
            failures.append({'id': qid, 'reason': 'deterministic', 'detail': deterministic})
            continue
        if content_hash(candidate) == row['content_hash']:
            failures.append({'id': qid, 'reason': 'content-unchanged'})
            continue
        candidate['_meta']['structuralWarnings'] = structural.warnings
        candidate['_meta']['deterministicStatus'] = deterministic.get('status')
        candidate['_meta']['newContentHash'] = content_hash(candidate)
        candidate['_meta']['oldContentHash'] = row['content_hash']
        questions.append(candidate)
    payload = {
        'batch': 'r1-leftover-20261213',
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'source': {
            'deliveryDbCopy': str(DB_COPY),
            'courseJson': 'backend/xueya/data/redesign/courses/*.json',
            'exam408BankJson': 'backend/xueya/data/redesign/exam408-generated.json',
            'repairDefinitions': 'scripts/r1/leftover_repairs.py',
            'note': 'questionVersion = delivery DB current_version + 1; ids/nodeIds/scene/course preserved',
        },
        'total': len(questions),
        'failures': failures,
        'questions': questions,
    }
    OUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    work_copy = WORK / 'candidates.json'
    work_copy.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    by_subject = {}
    by_scene = {}
    for q in questions:
        by_subject[q.get('subject')] = by_subject.get(q.get('subject'), 0) + 1
        by_scene[q.get('scene')] = by_scene.get(q.get('scene'), 0) + 1
    print(json.dumps({'out': str(OUT_FILE), 'prepared': len(questions), 'bySubject': by_subject,
                      'byScene': by_scene, 'failures': failures,
                      'deterministic': {q['id']: q['_meta']['deterministicStatus']
                                        for q in questions if q['_meta']['deterministicStatus'] != 'not_applicable'},
                      'warnings': {q['id']: q['_meta']['structuralWarnings']
                                   for q in questions if q['_meta']['structuralWarnings']}},
                     ensure_ascii=False, indent=1))
    return 0 if not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
