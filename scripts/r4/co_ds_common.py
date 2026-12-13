"""Shared helpers for R4 data-structures / computer-organization course build.

Write scope: scripts/r4/ds_*.py, scripts/r4/co_*.py, .tmp/r4-ds/, .tmp/r4-co/,
courses/data-structures.json, courses/computer-organization.json.

Baseline (delivery DB snapshot 2026-12-13 15:41, copied to .tmp/r4-ds/db and
.tmp/r4-co/db):
  DS 60 leaves, 21 covered, 58 questions short of 3/leaf
  CO 42 leaves, 14 covered, 33 questions short of 3/leaf
New outline nodes (kept legacy node ids, appended nodes):
  DS  ds-c04-n7 KMP next/nextval, ds-c05-n7 union-find, ds-c06-n7 critical path,
      ds-c08-n7 external merge sort
  CO  co-c02-n7 check codes, co-c02-n8 adder/mul-div, co-c04-n7 machine-level code,
      co-c05-n7 hardwired/microprogrammed controller
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COURSES = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
WORK_DS = ROOT / '.tmp' / 'r4-ds'
WORK_CO = ROOT / '.tmp' / 'r4-co'
EVID_DS = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'ds'
EVID_CO = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'co'
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses'

COURSE_INFO = {
    'ds': {'id': 'course-data-structures', 'name': '数据结构',
           'file': COURSES / 'data-structures.json',
           'work': WORK_DS, 'evidence': EVID_DS,
           'outline': OUTLINE / '01-data-structures.json',
           'report_prefix': 'audit-v2-ds-r4'},
    'co': {'id': 'course-computer-organization', 'name': '计算机组成原理',
           'file': COURSES / 'computer-organization.json',
           'work': WORK_CO, 'evidence': EVID_CO,
           'outline': OUTLINE / '02-computer-organization.json',
           'report_prefix': 'audit-v2-co-r4'},
}


def load_json(path):
    # utf-8-sig tolerates the BOM PowerShell writes for captured JSON output.
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def course_payload(key):
    return load_json(COURSE_INFO[key]['file'])


def course_questions(payload):
    return payload.get('questions') or []


def _hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# ---------------------------------------------------------------- question builders
def question(qtype, node, prompt, explanation, *, options=None, answer=None,
             parts=None, difficulty='中等', verification=None):
    item = {'type': qtype, 'prompt': prompt, 'explanation': explanation,
            'difficulty': difficulty, 'nodeIds': [node],
            'sourceType': 'ai_original', 'licenseStatus': 'original',
            'review': {'status': 'candidate_v2', 'method': 'r4-authored-awaiting-audit'}}
    if options is not None:
        item['options'] = options
    if answer is not None:
        item['answer'] = answer
    if parts is not None:
        item['parts'] = parts
    if verification is not None:
        item['verification'] = verification
    return item


def single(node, prompt, options, answer, explanation, difficulty='中等'):
    return question('single', node, prompt, explanation, options=options,
                    answer=answer, difficulty=difficulty)


def multiple(node, prompt, options, answer, explanation, difficulty='中等'):
    return question('multiple', node, prompt, explanation, options=options,
                    answer=answer, difficulty=difficulty)


def fill(node, prompt, answer, explanation, difficulty='中等', verification=None):
    accepted = answer if isinstance(answer, list) else [answer]
    return question('fill', node, prompt, explanation, answer=accepted,
                    difficulty=difficulty, verification=verification)


SHORT_ANSWER_POINTER = '见各小问的参考答案与评分点。'


def short(node, prompt, parts, explanation, difficulty='较难', verification=None):
    """Short questions carry an answer pointer (project convention for course shorts:
    grading uses parts[].reference; the answer field keeps the platform schema happy)."""
    cleaned = []
    for index, part in enumerate(parts, start=1):
        cleaned.append({'id': part.get('id') or 'p' + str(index),
                        'label': part['label'],
                        'points': part.get('points', 5),
                        'reference': part['reference']})
    return question('short', node, prompt, explanation, parts=cleaned, answer=SHORT_ANSWER_POINTER,
                    difficulty=difficulty, verification=verification)


def assign_ids(questions, key):
    """Assign node-local ids '<node>-r4q<n>' in list order, one counter per node."""
    counters = {}
    out = []
    used = set()
    for item in questions:
        node = item['nodeIds'][0]
        counters[node] = counters.get(node, 0) + 1
        question_id = node + '-r4q' + str(counters[node])
        while question_id in used:
            counters[node] += 1
            question_id = node + '-r4q' + str(counters[node])
        used.add(question_id)
        value = dict(item)
        value['id'] = question_id
        value['courseId'] = COURSE_INFO[key]['id']
        out.append(value)
    return out
