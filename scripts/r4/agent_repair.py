"""Repair loop for rejected AI Agent questions.

Reads the merged v2 report, lists rejected ids with their failure reasons, applies revised
question bodies from .tmp/r4-agent/repairs.json when present, and writes small repair batch
files (batches-repair/repair-NN.json, two questions per file) so only failed ids are re-audited.
No question is marked approved here; approval stays with the real qa-v2 audit.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import structural_check
from scripts.r4.agent_common import AUDIT_DIR, WORK, load_json, write_json

FINAL = AUDIT_DIR / 'audit-v2-agent-r4-final.json'
ALL = WORK / 'questions-all.json'
REPAIR_DIR = WORK / 'batches-repair'
REVISED = WORK / 'repairs.json'


def rejected_records():
    report = load_json(FINAL)
    return [record for record in report.get('questions') or [] if record.get('verdict') != 'approved']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-batches', action='store_true')
    parser.add_argument('--per-file', type=int, default=2)
    options = parser.parse_args(argv)
    if not FINAL.exists():
        raise SystemExit('merge report missing: run scripts.r4.agent_audit --merge first')
    pool = {question['id']: question for question in load_json(ALL)['questions']}
    revised = load_json(REVISED) if REVISED.exists() else {}
    rejected = rejected_records()
    summary = []
    questions = []
    for record in rejected:
        question_id = record['id']
        candidate = revised.get(question_id) or pool.get(question_id)
        item = {'id': question_id, 'reasons': record.get('failureReasons') or [],
                'type': record.get('type'), 'revised': question_id in revised}
        if candidate is None:
            item['problem'] = 'question body not found'
            summary.append(item)
            continue
        body = {key: value for key, value in candidate.items()
                if key not in ('review', 'audit', 'previousReviews', '_localWarnings')}
        body.setdefault('courseId', 'course-ai-agent')
        body.setdefault('subject', 'AI Agent')
        body.setdefault('sourceType', 'ai_original')
        body.setdefault('licenseStatus', 'original')
        body.setdefault('scene', 'course')
        check = structural_check(body)
        if not check.ok:
            item['problem'] = 'revised body fails structural check: ' + ','.join(check.errors)
            summary.append(item)
            continue
        item['structuralOk'] = True
        summary.append(item)
        questions.append(body)
    write_json(WORK / 'rejected-summary.json', {'rejected': summary, 'count': len(summary),
                                                'pendingReaudit': len(questions)})
    if options.write_batches and questions:
        REPAIR_DIR.mkdir(parents=True, exist_ok=True)
        for path in REPAIR_DIR.glob('repair-*.json'):
            path.unlink()
        size = max(1, options.per_file)
        for index in range(0, len(questions), size):
            chunk = questions[index:index + size]
            write_json(REPAIR_DIR / ('repair-%02d.json' % (index // size + 1)), {'questions': chunk})
    print(json.dumps({'rejected': len(summary), 'structuralOk': len(questions),
                      'batchesWritten': 0 if not options.write_batches or not questions
                      else (len(questions) + max(1, options.per_file) - 1) // max(1, options.per_file),
                      'rejectedSummary': summary[:40]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
