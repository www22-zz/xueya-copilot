# -*- coding: utf-8 -*-
"""共享路径与工具：R4 深度学习课程（course-deep-learning）建设。

课程：深度学习（通用/前沿扩展课，不在 408 考纲内）
大纲：docs/redesign/第二轮整改/课程大纲/courses/07-deep-learning.json（10 章 49 叶节点）
工作目录：.tmp/r4-dl/（DB 隔离副本、内容包、候选题、审核批次、修复、账本基线）
证据目录：docs/redesign/第二轮整改/R4_证据/dl/
写作用域：backend/xueya/data/redesign/courses/deep-learning.json、scripts/r4/dl_*.py、
          backend/xueya/data/redesign/audit/audit-v2-dl-r4-*.json、
          docs/redesign/第二轮整改/R4_深度学习课程建设记录.md、R4_证据/dl/、.tmp/r4-dl/

约束（红线）：全部实践内容限定 CPU、小数据集、分钟级；不声称 GPU 训练/集群/SOTA/伪造准确率与时长；
参考来源仅做原创转述（reference_only 只概念转述并署名），不复制教材/课件/代码原文；不调用 /ai-score。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '07-deep-learning.json'
COURSE_FILE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'deep-learning.json'
AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
WORK = ROOT / '.tmp' / 'r4-dl'
DB_DIR = WORK / 'db'
CONTENT_PACK = WORK / 'content-pack.json'
PLAN_FILE = WORK / 'plan.json'
GENERATED = WORK / 'generated-questions.json'
CANDIDATE_DIR = WORK / 'candidates'
REPAIR_DIR = WORK / 'repairs'
BASELINE = WORK / 'baseline.json'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'dl'

COURSE_ID = 'course-deep-learning'
COURSE_NAME = '深度学习'
GENERATOR = ('r4-dl-course-agent（内容：12 节点 mimo-v2.6-flash 生成[模型切换前] + 37 节点离线原创；'
             '题目：147 题离线原创）')
VERIFIER = 'deepseek-v4.1-flash（OpenCode Go；qa-v2.0 独立求解+语义审核）'
# 2026-12-13 lead 统一切换：文本生成与审核均使用 OpenCode Go 的 deepseek-v4.1-flash。
AUDIT_MODEL = 'deepseek-v4.1-flash'
GEN_MODEL = 'deepseek-v4.1-flash'
OUTLINE_FILE_LABEL = 'docs/redesign/第二轮整改/课程大纲/courses/07-deep-learning.json'

# 叶节点第三题题型：L3 与部分 method 节点用 short（简答/计算，>=2 小问），其余用 multiple。
# question id 固定为 <nodeId>-q<k>，与审核批次、修复文件、课程 JSON、DB 完全一致。
NODE_EXTRA_TYPE = {
    # 明确给 short 的节点（L3 实践节点 + 关键推导/机制节点），其余节点第三题用 multiple。
    'dl-c01-n04': 'short', 'dl-c02-n03': 'short', 'dl-c02-n04': 'short', 'dl-c02-n05': 'short',
    'dl-c03-n02': 'short', 'dl-c03-n04': 'short', 'dl-c03-n06': 'short',
    'dl-c04-n01': 'short', 'dl-c04-n03': 'short', 'dl-c04-n04': 'short', 'dl-c04-n05': 'short', 'dl-c04-n06': 'short',
    'dl-c05-n01': 'short', 'dl-c05-n02': 'short', 'dl-c05-n03': 'short', 'dl-c05-n05': 'short',
    'dl-c06-n01': 'short', 'dl-c06-n02': 'short', 'dl-c06-n03': 'short', 'dl-c06-n04': 'short',
    'dl-c07-n01': 'short', 'dl-c07-n02': 'short', 'dl-c07-n03': 'short', 'dl-c07-n06': 'short',
    'dl-c08-n01': 'short', 'dl-c08-n02': 'short', 'dl-c08-n03': 'short',
    'dl-c09-n01': 'short', 'dl-c09-n04': 'short',
    'dl-c10-n01': 'short', 'dl-c10-n02': 'short', 'dl-c10-n03': 'short', 'dl-c10-n05': 'short',
}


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
    """按大纲顺序返回 (chapter, node) 列表（10 章 49 叶）。"""
    items = []
    for chapter in outline()['chapters']:
        for node in chapter['nodes']:
            items.append((chapter, node))
    return items


def node_ids():
    return [node['id'] for _chapter, node in outline_nodes()]


def leaf_types():
    """每叶节点 3 道题：single + fill + (short 或 multiple)，全局三题型混合。"""
    types = {}
    for _chapter, node in outline_nodes():
        third = NODE_EXTRA_TYPE.get(node['id'], 'multiple')
        types[node['id']] = ['single', 'fill', third]
    return types


def content_excerpt(node_id, pack, limit=560):
    content = pack.get(node_id) or {}
    text = content.get('contentL2') or content.get('contentL1') or ''
    return text[:limit]


def chapter_of(node_id):
    return node_id.rsplit('-n', 1)[0]


def source_scope(source):
    """materialize 大纲来源的 scope（列表）为 content_sources.scope 需要的字符串。"""
    value = source.get('scope')
    if isinstance(value, (list, tuple)):
        return '/'.join(str(item) for item in value) or '深度学习'
    return str(value or '深度学习')


def normalise_source(source):
    """把大纲来源登记映射为 content_sources 需要的标量字段（列表/None 会被 SQLite 拒绝）。"""
    item = {key: source.get(key) for key in
            ('id', 'type', 'title', 'publisher', 'version', 'url', 'accessedAt',
             'licenseStatus', 'license', 'usePolicy')}
    item['scope'] = source_scope(source)
    item['note'] = str(source.get('note') or source.get('usePolicy') or '')
    for key in ('publisher', 'version', 'license', 'usePolicy', 'title'):
        item[key] = str(item.get(key) or '')
    return item


def baseline_bytes():
    """本 Agent 开始时的 API 账本字节数（token 只统计此后的真实调用）。"""
    log = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
    return log.stat().st_size if log.exists() else 0


def record_baseline():
    value = {'callsLogBytes': baseline_bytes(), 'at': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z')}
    write_json(BASELINE, value)
    return value
