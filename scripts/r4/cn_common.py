"""Shared helpers for R4 computer-network course construction.

Course: 计算机网络 (408), outline docs/redesign/第二轮整改/课程大纲/courses/04-computer-network.json
Work dirs: scripts/r4/ (tracked), .tmp/r4-cn/ (scratch), docs/redesign/第二轮整改/R4_证据/cn/ (evidence)
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '04-computer-network.json'
COURSE_FILE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'computer-network.json'
WORK = ROOT / '.tmp' / 'r4-cn'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'cn'
AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
R1_COURSES_REPORT = AUDIT_DIR / 'audit-v2-courses.json'
COURSE_ID = 'course-computer-network'
COURSE_NAME = '计算机网络'


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def outline():
    return load_json(OUTLINE)


def current_course():
    return load_json(COURSE_FILE)


def outline_nodes():
    """Flat list of (chapter, node) pairs in outline order."""
    items = []
    for chapter in outline()['chapters']:
        for node in chapter['nodes']:
            items.append((chapter, node))
    return items


def node_ids():
    return [node['id'] for _chapter, node in outline_nodes()]


# ---------------------------------------------------------------------------
# Legacy (R1 6-chapter, 36-node) -> R4 outline node mapping.
# Only approved_v2 legacy questions are migrated; nodeIds are remapped and the rest
# of the question body is kept byte-identical so the R1 audit content hashes stay valid.
LEGACY_NODE_MAP = {
    'cn-c01-n1': 'cn-c01-n01',
    'cn-c01-n2': 'cn-c01-n04',
    'cn-c01-n3': 'cn-c01-n04',
    'cn-c01-n4': 'cn-c01-n05',
    'cn-c01-n5': 'cn-c01-n03',
    'cn-c01-n6': 'cn-c01-n03',
    'cn-c02-n1': 'cn-c02-n01',
    'cn-c02-n2': 'cn-c02-n02',
    'cn-c02-n3': 'cn-c02-n03',
    'cn-c02-n4': 'cn-c02-n05',
    'cn-c02-n5': 'cn-c04-n01',
    'cn-c02-n6': 'cn-c02-n05',
    'cn-c03-n1': 'cn-c03-n03',
    'cn-c03-n2': 'cn-c03-n05',
    'cn-c03-n3': 'cn-c03-n05',
    'cn-c03-n4': 'cn-c03-n05',
    'cn-c03-n5': 'cn-c04-n03',
    'cn-c03-n6': 'cn-c04-n06',
    'cn-c04-n1': 'cn-c06-n04',
    'cn-c04-n2': 'cn-c06-n02',
    'cn-c04-n3': 'cn-c07-n01',
    'cn-c04-n4': 'cn-c07-n02',
    'cn-c04-n5': 'cn-c06-n05',
    'cn-c04-n6': 'cn-c06-n06',
    'cn-c05-n1': 'cn-c08-n02',
    'cn-c05-n2': 'cn-c08-n03',
    'cn-c05-n3': 'cn-c08-n04',
    'cn-c05-n4': 'cn-c08-n04',
    'cn-c05-n5': 'cn-c08-n05',
    'cn-c05-n6': 'cn-c08-n06',
    'cn-c06-n1': 'cn-c09-n02',
    'cn-c06-n2': 'cn-c09-n04',
    'cn-c06-n3': 'cn-c09-n03',
    'cn-c06-n4': 'cn-c06-n05',
    'cn-c06-n5': 'cn-c09-n05',
    'cn-c06-n6': 'cn-c09-n06',
}

# Nodes that get an extra L3 short/comprehensive question on top of the >=3 base set.
SHORT_NODES = [
    'cn-c01-n03', 'cn-c02-n02', 'cn-c03-n05', 'cn-c03-n06', 'cn-c04-n03',
    'cn-c06-n02', 'cn-c06-n04', 'cn-c07-n01', 'cn-c08-n05', 'cn-c08-n06',
    'cn-c09-n06',
]

# Calculation questions authored in cn_calc_questions.py with deterministic verification
# blocks (solvers in backend/xueya/exam_verifiers.py: subnet / rtt_ms / tcp_slow_start).
AUTHORED_NODE_TYPES = {
    'cn-c01-n03': ['fill'],
    'cn-c06-n03': ['fill'],
    'cn-c06-n04': ['short'],
    'cn-c08-n05': ['short'],
}


def resolve_plan_questions(plan, generated, authored):
    """Assign deterministic question ids exactly as the course build does.

    Plan tasks for a node are consumed in plan order; authored tasks resolve to the
    hand-written question of the same type (which already carries an explicit id),
    model tasks resolve to the generated question of the same type. Ids use the
    pattern nodeId + '-q' + index so audit batches, repair files and the built
    course JSON always agree.
    """
    per_node_tasks = {}
    for task in plan['tasks']:
        per_node_tasks.setdefault(task['nodeId'], []).append(task)
    generated_by_node = {}
    for question in generated:
        generated_by_node.setdefault(question['nodeIds'][0], []).append(dict(question))
    authored_by_node = {}
    for question in authored:
        for node_id in question.get('nodeIds') or []:
            authored_by_node.setdefault(node_id, []).append(dict(question))
    out, unresolved = [], []
    for _chapter, node in outline_nodes():
        node_id = node['id']
        tasks = per_node_tasks.get(node_id, [])
        generated_questions = list(generated_by_node.get(node_id, []))
        authored_questions = list(authored_by_node.get(node_id, []))
        index = 0
        for task in tasks:
            item = None
            if task['authored']:
                for candidate in authored_questions:
                    if candidate['type'] == task['type']:
                        item = candidate
                        authored_questions.remove(candidate)
                        break
            else:
                for candidate in generated_questions:
                    if candidate['type'] == task['type']:
                        item = candidate
                        generated_questions.remove(candidate)
                        break
            if item is None:
                unresolved.append({'nodeId': node_id, 'type': task['type'], 'authored': task['authored']})
                continue
            index += 1
            question = dict(item)
            if not (task['authored'] and item.get('id')):
                question['id'] = node_id + '-q' + str(index)
            question['nodeIds'] = [node_id]
            out.append(question)
        for extra in generated_questions:
            index += 1
            question = dict(extra)
            question['id'] = node_id + '-q' + str(index)
            question['nodeIds'] = [node_id]
            out.append(question)
    return out, unresolved
