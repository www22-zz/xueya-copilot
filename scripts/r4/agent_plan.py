"""Question plan for the R4 AI Agent course: 48 leaves x 3 questions + 6 extras = 150.

Type mix is assigned deterministically so every leaf ends up with at least two question
types (never a single-type leaf) and the course overall keeps single/multiple/fill/short
balanced. The plan is the single source of truth for generation, audit batches, ids and
the final course build (nodeId + '-q' + index).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.agent_common import WORK, outline_chapters, outline_nodes, write_json

PLAN = WORK / 'plan.json'

# Extra question on six key method/tool/practice nodes (mostly L2/L3, higher teaching value).
EXTRA_NODE_TYPES = {
    'ag-c01-n04': 'multiple',
    'ag-c03-n01': 'fill',
    'ag-c04-n02': 'short',
    'ag-c05-n02': 'multiple',
    'ag-c07-n01': 'fill',
    'ag-c09-n06': 'short',
}

# Deterministic rotation on the node position inside its chapter:
#   pos 0/3 -> single, multiple, short      pos 1/4 -> single, fill, single
#   pos 2/5 -> single, single, fill
# so every chapter repeats a stable pattern and no leaf ends up with a single question type.
SECOND_TYPES = ('multiple', 'fill', 'single')
THIRD_TYPES = ('short', 'single', 'fill')


def build_tasks():
    tasks = []
    for chapter in outline_chapters():
        for position, node in enumerate(chapter['nodes']):
            node_id = node['id']
            types = ['single', SECOND_TYPES[position % 3], THIRD_TYPES[position % 3]]
            extra = EXTRA_NODE_TYPES.get(node_id)
            if extra:
                types.append(extra)
            for offset, qtype in enumerate(types, start=1):
                tasks.append({
                    'slot': node_id + '#' + str(offset),
                    'nodeId': node_id,
                    'nodeTitle': node['title'],
                    'nodeLevel': node['level'],
                    'nodeKind': node['kind'],
                    'nodeSummary': node['summary'],
                    'chapterId': chapter['id'],
                    'chapterTitle': chapter['title'],
                    'position': position,
                    'type': qtype,
                    'index': len(tasks) + 1,
                })
    return tasks


def main():
    tasks = build_tasks()
    per_node = {}
    for task in tasks:
        per_node.setdefault(task['nodeId'], []).append(task['type'])
    plan = {'courseId': 'course-ai-agent', 'chapters': len(outline_chapters()),
            'nodes': len(outline_nodes()), 'questions': len(tasks),
            'typeCounts': {qtype: sum(1 for task in tasks if task['type'] == qtype)
                           for qtype in ('single', 'multiple', 'fill', 'short')},
            'perNode': per_node, 'tasks': tasks}
    write_json(PLAN, plan)
    print(json.dumps({key: plan[key] for key in ('courseId', 'chapters', 'nodes', 'questions', 'typeCounts')},
                     ensure_ascii=False, indent=2))
    single_type = {node_id: types for node_id, types in per_node.items() if len(set(types)) < 2}
    print('single-type nodes:', single_type)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())