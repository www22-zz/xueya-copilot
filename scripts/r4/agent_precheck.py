"""Local structural pre-check for AI Agent question candidates (no paid API).

Loads the offline-authored question modules (base slots + supplements), verifies base slots
against plan.json (node, type, order), assigns deterministic ids (nodeId + '-q' + index) in plan
order, runs the production backend.xueya.question_audit.structural_check on every item, and writes
audit batch files:
  .tmp/r4-agent/batches/batch-NN.json              base questions (3 per file)
  .tmp/r4-agent/batches-supplement/supplement-NN.json  supplements (3 per file)

Nothing here marks a question approved: approval can only come from a real qa-v2 audit run.
"""
from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import structural_check
from scripts.r4.agent_common import COURSE_ID, WORK, load_json, write_json

BATCH_DIR = WORK / 'batches'
SUPPLEMENT_DIR = WORK / 'batches-supplement'
SLOTS = WORK / 'questions-all.json'
BATCH_SIZE = 3
MODULES = ['scripts.r4.agent_q_01_02', 'scripts.r4.agent_q_03', 'scripts.r4.agent_q_04_05',
           'scripts.r4.agent_q_06_07', 'scripts.r4.agent_q_08_09', 'scripts.r4.agent_q_supplement',
           'scripts.r4.agent_q_supplement2']
SUPPLEMENT_ID = re.compile(r'^ag-c\d{2}-n\d{2}-q\d+$')


def load_questions():
    questions = []
    loaded = []
    for name in MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError:
            continue
        loaded.append(name)
        questions.extend(module.QUESTIONS)
    return questions, loaded


def required_fields(qtype):
    if qtype in ('single', 'multiple'):
        return ['prompt', 'options', 'answer', 'explanation']
    if qtype == 'fill':
        return ['prompt', 'answer', 'explanation']
    if qtype == 'short':
        return ['prompt', 'parts', 'explanation']
    return ['prompt', 'explanation']


def enrich(item, node_id, method):
    item['nodeIds'] = [node_id]
    item['courseId'] = COURSE_ID
    item['subject'] = 'AI Agent'
    item['topic'] = node_id
    item['sourceType'] = 'ai_original'
    item['licenseStatus'] = 'original'
    item['scene'] = 'course'
    item['review'] = {'status': 'candidate_v2', 'method': method}
    return item


def main():
    plan = load_json(WORK / 'plan.json')
    tasks = plan['tasks']
    by_slot = {task['slot']: task for task in tasks}
    known_nodes = {task['nodeId'] for task in tasks}
    # Deterministic per-node ids in plan order: nodeId-q1..qN.
    planned_ids = {}
    counters = {}
    for task in sorted(tasks, key=lambda item: item['index']):
        counters[task['nodeId']] = counters.get(task['nodeId'], 0) + 1
        planned_ids[task['slot']] = task['nodeId'] + '-q' + str(counters[task['nodeId']])
    questions, loaded = load_questions()
    errors = []
    seen = set()
    normalised = []
    supplements = []
    for index, question in enumerate(questions, start=1):
        slot = question.get('slot')
        if not slot:
            errors.append({'index': index, 'error': 'missing-slot'})
            continue
        if slot in seen:
            errors.append({'index': index, 'slot': slot, 'error': 'duplicate-slot'})
            continue
        seen.add(slot)
        task = by_slot.get(slot)
        if task is None:
            # Supplements carry an explicit id or derive it from the slot ('node#N' -> 'node-qN').
            node_id = (question.get('nodeIds') or [None])[0] or slot.split('#')[0]
            explicit_id = question.get('id') or (node_id + '-q' + slot.split('#')[1])
            if not explicit_id or not SUPPLEMENT_ID.match(str(explicit_id)):
                errors.append({'index': index, 'slot': slot, 'error': 'slot-not-in-plan'})
                continue
            if node_id not in known_nodes:
                errors.append({'index': index, 'slot': slot, 'error': 'unknown-node'})
                continue
            explicit = {key: value for key, value in question.items() if key != 'slot'}
            explicit['id'] = str(explicit_id)
            enrich(explicit, node_id, 'r4-agent-offline-authored-supplement')
            check = structural_check(dict(explicit))
            if not check.ok:
                errors.append({'index': index, 'slot': slot, 'id': explicit['id'],
                               'error': 'structural', 'details': check.errors})
                continue
            supplements.append(explicit)
            continue
        if question.get('type') != task['type']:
            errors.append({'index': index, 'slot': slot, 'error': 'type-mismatch',
                           'expected': task['type'], 'actual': question.get('type')})
            continue
        missing = [field for field in required_fields(task['type'])
                   if question.get(field) in (None, '', [])]
        if missing:
            errors.append({'index': index, 'slot': slot, 'error': 'missing-fields', 'fields': missing})
            continue
        item = {key: value for key, value in question.items() if key not in ('slot', 'nodeId')}
        item['id'] = planned_ids[slot]
        enrich(item, task['nodeId'], 'r4-agent-offline-authored')
        check = structural_check(dict(item))
        if not check.ok:
            errors.append({'index': index, 'slot': slot, 'id': item['id'], 'error': 'structural',
                           'details': check.errors})
            continue
        normalised.append(item)
    missing_slots = [task['slot'] for task in tasks if task['slot'] not in seen]
    known_ids = {item['id'] for item in normalised}
    for item in supplements:
        if item['id'] in known_ids:
            errors.append({'id': item['id'], 'error': 'duplicate-supplement-id'})
            continue
        known_ids.add(item['id'])
        normalised.append(item)
    by_node = {}
    for item in normalised:
        by_node.setdefault(item['nodeIds'][0], []).append(item)
    for items in by_node.values():
        items.sort(key=lambda question: question['id'])
    write_json(SLOTS, {'courseId': COURSE_ID, 'loadedModules': loaded, 'questions': normalised,
                       'supplementIds': [item['id'] for item in supplements],
                       'errors': errors, 'missingSlots': missing_slots})
    supplement_ids = {item['id'] for item in supplements}
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for path in BATCH_DIR.glob('batch-*.json'):
        path.unlink()
    base_questions = sorted([item for item in normalised if item['id'] not in supplement_ids],
                            key=lambda question: question['id'])
    for number, chunk in enumerate([base_questions[index:index + BATCH_SIZE]
                                    for index in range(0, len(base_questions), BATCH_SIZE)], start=1):
        write_json(BATCH_DIR / ('batch-%02d.json' % number), {'questions': chunk})
    SUPPLEMENT_DIR.mkdir(parents=True, exist_ok=True)
    for path in SUPPLEMENT_DIR.glob('supplement-*.json'):
        path.unlink()
    supplement_questions = sorted([item for item in normalised if item['id'] in supplement_ids],
                                  key=lambda question: question['id'])
    for number, chunk in enumerate([supplement_questions[index:index + BATCH_SIZE]
                                    for index in range(0, len(supplement_questions), BATCH_SIZE)],
                                   start=1):
        write_json(SUPPLEMENT_DIR / ('supplement-%02d.json' % number), {'questions': chunk})
    type_counts = {}
    for item in normalised:
        type_counts[item['type']] = type_counts.get(item['type'], 0) + 1
    summary = {'loadedModules': loaded, 'questions': len(normalised), 'planned': len(tasks),
               'supplements': len(supplements),
               'baseBatches': len(base_questions) and ((len(base_questions) + BATCH_SIZE - 1) // BATCH_SIZE),
               'supplementBatches': (len(supplement_questions) + BATCH_SIZE - 1) // BATCH_SIZE
               if supplement_questions else 0,
               'missingSlots': len(missing_slots), 'errors': len(errors), 'typeCounts': type_counts,
               'nodesCovered': len(by_node),
               'nodesBelow3': {node_id: len(items) for node_id, items in by_node.items() if len(items) < 3}}
    write_json(WORK / 'precheck.json', {'summary': summary, 'errors': errors, 'missingSlots': missing_slots})
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        print('first errors:', json.dumps(errors[:10], ensure_ascii=False, indent=1))
    if missing_slots:
        print('first missing slots:', missing_slots[:20])
    return 0 if not errors and not missing_slots else 1


if __name__ == '__main__':
    raise SystemExit(main())