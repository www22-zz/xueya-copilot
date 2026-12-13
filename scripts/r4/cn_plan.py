"""Compute the R4 question build plan from the legacy approved question set.

Reads the current course JSON (108 questions, 93 approved_v2), remaps the approved
ones onto the 10x52 outline nodes and produces a deterministic generation plan:
every leaf node ends with >=3 approved questions of at least two types, plus L3
short/comprehensive questions on the key nodes. Writes .tmp/r4-cn/plan.json.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import (AUTHORED_NODE_TYPES, LEGACY_NODE_MAP, SHORT_NODES,
                                  WORK, current_course, outline_nodes, write_json)

TARGET_PER_NODE = 3


def approved(q):
    return (q.get('review') or {}).get('status') == 'approved_v2'


def legacy_questions():
    """Approved legacy questions with remapped node ids (body untouched)."""
    payload = current_course()
    out = []
    for question in payload.get('questions') or []:
        if not approved(question):
            continue
        old_nodes = question.get('nodeIds') or []
        mapped = []
        for node_id in old_nodes:
            target = LEGACY_NODE_MAP.get(node_id)
            if target and target not in mapped:
                mapped.append(target)
        if not mapped:
            raise SystemExit('unmapped approved question: ' + question['id'])
        item = dict(question)
        item['nodeIds'] = mapped
        out.append(item)
    return out


def main():
    nodes = outline_nodes()
    legacy = legacy_questions()
    coverage = {node['id']: [] for _chapter, node in nodes}
    for question in legacy:
        for node_id in question['nodeIds']:
            coverage[node_id].append({'id': question['id'], 'type': question['type'], 'origin': 'legacy'})
    tasks = []
    for chapter, node in nodes:
        node_id = node['id']
        existing = coverage[node_id]
        types = {item['type'] for item in existing}
        deficit = max(0, TARGET_PER_NODE - len(existing))
        plan_types = []
        if deficit:
            # Fill the count gap, starting with a non-single type for diversity.
            if not existing or types == {'single'}:
                plan_types.append('fill')
            while len(plan_types) < deficit:
                plan_types.append('multiple' if (node.get('kind') == 'concept' and 'multiple' not in plan_types
                                                 and 'single' in plan_types) else 'single')
            plan_types = plan_types[:deficit]
        elif types == {'single'}:
            plan_types = ['fill']
        if deficit:
            # Concept nodes additionally get one multiple-choice question for type breadth.
            if node.get('kind') == 'concept' and 'multiple' not in plan_types and 'single' in plan_types:
                plan_types[-1] = 'multiple'
        if node_id in SHORT_NODES:
            plan_types.append('short')
        for qtype in plan_types:
            tasks.append({'nodeId': node_id, 'type': qtype,
                          'chapter': chapter['title'], 'title': node['title'],
                          'level': node['level'], 'kind': node['kind'],
                          'summary': node['summary'],
                          'existing': [item['id'] for item in existing],
                          'authored': node_id in AUTHORED_NODE_TYPES and qtype in AUTHORED_NODE_TYPES[node_id]})
    plan = {
        'legacyApproved': len(legacy),
        'legacyNodeCounts': {key: len(value) for key, value in coverage.items()},
        'tasks': tasks,
        'typeCounts': {qtype: sum(1 for item in tasks if item['type'] == qtype and not item['authored'])
                       for qtype in ('single', 'multiple', 'fill', 'short')},
        'authoredTasks': [item for item in tasks if item['authored']],
    }
    write_json(WORK / 'plan.json', plan)
    print('legacy approved:', len(legacy))
    print('nodes:', len(nodes), 'with legacy:', sum(1 for v in coverage.values() if v))
    print('tasks:', len(tasks), 'model-generated:', sum(1 for t in tasks if not t['authored']),
          'authored:', sum(1 for t in tasks if t['authored']))
    print('type counts:', plan['typeCounts'])
    for item in tasks:
        print(item['nodeId'], item['type'], 'authored' if item['authored'] else '', item['title'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
