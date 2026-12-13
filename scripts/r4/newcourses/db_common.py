# -*- coding: utf-8 -*-
"""共享路径与工具：R4 数据库课程（course-database）建设。

课程：数据库（通用扩展课），outline docs/redesign/第二轮整改/课程大纲/courses/05-database.json
工作目录：.tmp/r4-db/（DB 隔离副本、内容包、候选题、审核批次、账本基线）
证据：docs/redesign/第二轮整改/R4_证据/db-course/
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '05-database.json'
COURSE_FILE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'database.json'
AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
WORK = ROOT / '.tmp' / 'r4-db'
DB_DIR = WORK / 'db'
CONTENT_PACK = WORK / 'content-pack.json'
PLAN_FILE = WORK / 'plan.json'
GENERATED = WORK / 'generated-questions.json'
CANDIDATE_DIR = WORK / 'candidates'
BATCH_DIR = WORK / 'batches'
REPAIR_DIR = WORK / 'repairs'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'db-course'
COURSE_ID = 'course-database'
COURSE_NAME = '数据库'
GENERATOR = 'r4-db-content-agent'
VERIFIER = 'deepseek-v4.1-flash (qa-v2.0 independent+semantic)'
AUDIT_MODEL = 'deepseek-v4.1-flash'
GEN_MODEL = 'deepseek-v4.1-flash'


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def outline():
    return load_json(OUTLINE)


def outline_nodes():
    """按大纲顺序返回 (chapter, node) 列表，共 50 个叶节点。"""
    items = []
    for chapter in outline()['chapters']:
        for node in chapter['nodes']:
            items.append((chapter, node))
    return items


def node_ids():
    return [node['id'] for _chapter, node in outline_nodes()]


def leaf_types():
    """每叶节点 3 道题：single + fill + (multiple 或 short)，全局 short=25、multiple=25。"""
    chapters = outline()['chapters']
    l3 = [node['id'] for chapter in chapters for node in chapter['nodes'] if node['level'] == 'L3']
    others = [node['id'] for chapter in chapters for node in chapter['nodes'] if node['level'] != 'L3']
    short_needed = 25 - len(l3)
    short_set = set(l3)
    picked = 0
    for index, node_id in enumerate(others):
        if picked < short_needed and index % 2 == 0:
            short_set.add(node_id)
            picked += 1
    assert picked == short_needed, (picked, short_needed)
    return {node_id: ['single', 'fill', ('short' if node_id in short_set else 'multiple')]
            for node_id in node_ids()}


def content_excerpt(node_id, pack, limit=520):
    content = pack.get(node_id) or {}
    text = content.get('contentL2') or content.get('contentL1') or ''
    return text[:limit]


def chapter_of(node_id):
    return node_id.rsplit('-n', 1)[0]
