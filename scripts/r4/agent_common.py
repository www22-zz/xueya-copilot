"""Shared configuration for R4 AI Agent course construction (task-19).

Course: AI Agent (前沿), outline docs/redesign/第二轮整改/课程大纲/courses/08-ai-agent.json
(9 chapters / 48 nodes).  Work dirs: scripts/r4/agent_*.py (tracked), .tmp/r4-agent/
(scratch + isolated DB copy), docs/redesign/第二轮整改/R4_证据/agent/ (evidence).

Sources are fixed by the outline: HF Agents Course (Apache-2.0, authorized),
Anthropic "Building Effective Agents" (reference_only), d2l (CC BY-SA 4.0),
ReAct paper (CC BY 4.0), MCP Specification 2025-06-18 (Apache-2.0 / CC-BY-4.0 docs).
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '08-ai-agent.json'
SOURCES_REGISTRY = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'sources.json'
COURSE_FILE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'ai-agent.json'
AUDIT_DIR = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
WORK = ROOT / '.tmp' / 'r4-agent'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'agent'
DB_DIR = WORK / 'db'
DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'

COURSE_ID = 'course-ai-agent'
COURSE_NAME = 'AI Agent'
COURSE_CATEGORY = '前沿课程'
PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')

# Copy / license policy for the five outline sources (must match sources.json registration).
SOURCE_POLICY = {
    'src-hf-agents-course': 'authorized: Apache-2.0 课程仓库，可署名转述单元结构与概念，不复制课程正文',
    'src-anthropic-agents': 'reference_only: 工程博客版权未开放，只做书目/链接与原创概述，不复制原文',
    'src-d2l': 'cc: 正文 CC BY-SA 4.0，可署名转述并相同方式共享，不整段复制',
    'src-react-paper': 'cc: CC BY 4.0，可署名引用 ReAct 循环概念，不整段摘录',
    'src-mcp-spec': 'authorized: 规范 Apache-2.0 / 文档 CC-BY-4.0，可引用协议概念并记录版本 2025-06-18',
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


def outline_chapters():
    return outline()['chapters']


def outline_nodes():
    """Flat list of (chapter, node) pairs in outline order."""
    items = []
    for chapter in outline_chapters():
        for node in chapter['nodes']:
            items.append((chapter, node))
    return items


def node_ids():
    return [node['id'] for _chapter, node in outline_nodes()]


def chapter_of(node_id):
    for chapter in outline_chapters():
        for node in chapter['nodes']:
            if node['id'] == node_id:
                return chapter
    raise KeyError(node_id)


def node_of(node_id):
    for _chapter, node in outline_nodes():
        if node['id'] == node_id:
            return node
    raise KeyError(node_id)


def course_sources():
    """Source entries embedded in the runtime course JSON (outline registration)."""
    out = []
    for source in outline().get('sources') or []:
        out.append({key: source.get(key) for key in
                    ('id', 'type', 'title', 'publisher', 'version', 'url', 'accessedAt',
                     'licenseStatus', 'license', 'usePolicy')})
    return out


def source_ref_text(node):
    refs = node.get('sourceRefs') or []
    return '; '.join(SOURCE_POLICY.get(ref, ref) for ref in refs)
