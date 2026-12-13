"""Aggregate R4 computer-organization authored questions and node-level demand check."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4 import co_questions_01, co_questions_02, co_questions_03, co_questions_04
from scripts.r4.co_ds_common import WORK_CO, assign_ids, course_payload, write_json
from backend.xueya.question_audit import deterministic_check, structural_check


def all_questions():
    items = []
    for module in (co_questions_01, co_questions_02, co_questions_03, co_questions_04):
        items.extend(module.QUESTIONS)
    return assign_ids(items, 'co')


def demand():
    baseline = json.loads((WORK_CO / 'baseline.json').read_text(encoding='utf-8-sig'))
    need = {}
    for node in baseline['nodes']:
        if node['need'] > 0:
            need[node['nodeId']] = node['need']
    for node in ('co-c02-n7', 'co-c02-n8', 'co-c04-n7', 'co-c05-n7'):
        need[node] = 3
    return need


def lint(questions):
    demand_map = demand()
    provided = {}
    for item in questions:
        for node in item['nodeIds']:
            provided[node] = provided.get(node, 0) + 1
    payload = course_payload('co')
    leaves = {node['id'] for chapter in payload['chapters'] for node in chapter['nodes']}
    errors = []
    for node in provided:
        if node not in leaves:
            errors.append(f'{node}: not a course leaf')
    for node, want in sorted(demand_map.items()):
        got = provided.get(node, 0)
        if got < want:
            errors.append(f'{node}: provided {got}, need {want} (extras allowed)')
    structural, deterministic = [], []
    for item in questions:
        check = structural_check(item)
        if not check.ok:
            structural.append({'id': item['id'], 'errors': check.errors})
        det = deterministic_check(item)
        if det.get('status') == 'fail':
            deterministic.append({'id': item['id'], 'reason': det.get('reason')})
    by_type = {}
    for item in questions:
        by_type[item['type']] = by_type.get(item['type'], 0) + 1
    return {'count': len(questions), 'byType': by_type, 'demandErrors': errors,
            'structuralErrors': structural, 'deterministicFailures': deterministic}


def main():
    questions = all_questions()
    report = lint(questions)
    write_json(WORK_CO / 'questions.json', {'questions': questions, 'lint': report})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not (report['demandErrors'] or report['structuralErrors'] or report['deterministicFailures']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
