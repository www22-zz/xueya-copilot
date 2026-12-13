#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R4 课程教学目录校验（仅标准库）。

用法:
    python docs/redesign/第二轮整改/课程大纲/validate.py
退出码 0=PASS，1=FAIL。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEVELS = {"L1", "L2", "L3"}
KINDS = {"concept", "method", "tool", "practice"}
TYPES = {"single", "multiple", "boolean", "fill", "short", "code"}
SCOPES = {"408", "通用", "前沿"}
LICENSES = {"authorized", "public_domain", "cc", "reference_only", "index_only", "unknown"}
CORE_COURSES = {"course-data-structures", "course-computer-organization",
                "course-operating-system", "course-computer-network"}
FILES = [
    "courses/01-data-structures.json",
    "courses/02-computer-organization.json",
    "courses/03-operating-system.json",
    "courses/04-computer-network.json",
    "courses/05-database.json",
    "courses/06-machine-learning.json",
    "courses/07-deep-learning.json",
    "courses/08-ai-agent.json",
]

errors = []
warnings = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def load(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def check_sources_registry():
    p = ROOT / "sources.json"
    if not p.exists():
        err("缺少 sources.json")
        return {}
    reg = load(p)
    for key in ("schemaVersion", "registryVersion", "accessedAt", "licenseStatusVocabulary", "sources"):
        if key not in reg:
            err(f"sources.json 缺少字段 {key}")
    srcs = reg.get("sources") or []
    if len(srcs) < 20:
        err(f"sources.json 来源过少: {len(srcs)}")
    seen = set()
    for s in srcs:
        sid = s.get("id")
        if not sid:
            err("来源缺少 id")
            continue
        if sid in seen:
            err(f"来源 id 重复: {sid}")
        seen.add(sid)
        if s.get("licenseStatus") not in LICENSES:
            err(f"{sid} 许可状态非法: {s.get('licenseStatus')}")
        if not str(s.get("url", "")).startswith("https://"):
            err(f"{sid} URL 非 https")
        if s.get("accessedAt") != reg.get("accessedAt"):
            err(f"{sid} 访问日期与登记不一致")
        for key in ("publisher", "version", "evidence", "usePolicy", "license"):
            if not s.get(key):
                err(f"{sid} 缺少 {key}")
    return {s["id"]: s for s in srcs if s.get("id")}


def check_course(path, global_srcs):
    name = str(path)
    if not path.exists():
        err(f"缺少课程文件 {name}")
        return None
    c = load(path)
    required = ["schemaVersion", "id", "name", "nameEn", "version", "generatedAt", "status",
                "scope", "description", "audience", "prerequisites", "sources", "exam408",
                "chapters", "stats", "handoff"]
    for key in required:
        if key not in c:
            err(f"{name}: 缺字段 {key}")
    if c.get("schemaVersion") != "1.0.0":
        err(f"{name}: schemaVersion 非 1.0.0")
    if not re.match(r"^\d{4}\.\d{2}-r4\.\d+$", str(c.get("version", ""))):
        err(f"{name}: version 格式非法")
    if c.get("status") != "outline_ready":
        warn(f"{name}: status={c.get('status')}（本轮应为 outline_ready）")
    scope = c.get("scope") or []
    if not scope or any(s not in SCOPES for s in scope):
        err(f"{name}: 课程 scope 非法 {scope}")

    # 来源：课程内嵌来源需命中全局登记且字段完整
    course_srcs = {}
    for s in c.get("sources") or []:
        sid = s.get("id")
        if not sid:
            err(f"{name}: 内嵌来源缺 id")
            continue
        if sid in course_srcs:
            err(f"{name}: 内嵌来源重复 {sid}")
        course_srcs[sid] = s
        if sid not in global_srcs:
            err(f"{name}: 来源 {sid} 不在全局登记")
        g = global_srcs.get(sid, {})
        for key in ("licenseStatus", "url", "publisher", "accessedAt"):
            if s.get(key) != g.get(key):
                warn(f"{name}: 来源 {sid} 的 {key} 与全局登记不一致")
        if s.get("licenseStatus") not in LICENSES:
            err(f"{name}: 来源 {sid} 许可状态非法")
    if not course_srcs:
        err(f"{name}: sources 为空")

    # exam408
    ex = c.get("exam408") or {}
    if not isinstance(ex.get("covered"), bool):
        err(f"{name}: exam408.covered 缺失")
    if c.get("id") in CORE_COURSES:
        if ex.get("covered") is not True:
            err(f"{name}: 408 课程 exam408.covered 应为 true")
        if not ex.get("gaps408"):
            err(f"{name}: 408 课程必须给出 exam408.gaps408 缺口清单")
        if not ex.get("syllabusVersion"):
            err(f"{name}: 408 课程必须记录 syllabusVersion")
    else:
        if ex.get("covered") is not False:
            err(f"{name}: 扩展课 exam408.covered 应为 false")
        if not c.get("implementationBoundary"):
            err(f"{name}: 扩展课必须给出 implementationBoundary")
        if not c.get("conceptVsImplementation"):
            err(f"{name}: 扩展课必须给出 conceptVsImplementation（区分概念与工具实现）")

    # chapters
    chapters = c.get("chapters") or []
    if not (8 <= len(chapters) <= 14):
        err(f"{name}: 章节数 {len(chapters)} 不在 8-14")
    ch_ids = set()
    total_nodes = 0
    for idx, ch in enumerate(chapters, 1):
        cid = ch.get("id")
        if not cid or cid in ch_ids:
            err(f"{name}: 章节 id 缺失或重复 {cid}")
        ch_ids.add(cid)
        if ch.get("order") != idx:
            err(f"{name}: {cid} order={ch.get('order')} 应为 {idx}")
        if ch.get("scope") not in SCOPES:
            err(f"{name}: {cid} scope 非法")
        if not ch.get("title") or not ch.get("summary"):
            err(f"{name}: {cid} 缺标题或摘要")
        if not isinstance(ch.get("exam408"), dict) or not isinstance((ch.get("exam408") or {}).get("covered"), bool):
            err(f"{name}: {cid} 缺 exam408.covered")
        nodes = ch.get("nodes") or []
        if not nodes:
            err(f"{name}: {cid} 无节点")
        if len(nodes) > 12:
            warn(f"{name}: {cid} 节点数 {len(nodes)} 偏多")
        nids = set()
        for n in nodes:
            nid = n.get("id")
            if not nid or nid in nids:
                err(f"{name}: 节点 id 缺失或重复 {nid}")
            nids.add(nid)
            if not str(nid or "").startswith(cid + "-n"):
                err(f"{name}: 节点 {nid} 前缀与章节 {cid} 不匹配")
            if n.get("level") not in LEVELS:
                err(f"{name}: {nid} level 非法")
            if n.get("kind") not in KINDS:
                err(f"{name}: {nid} kind 非法")
            if not n.get("title") or not n.get("summary"):
                err(f"{name}: {nid} 缺标题或摘要")
            refs = n.get("sourceRefs") or []
            if not refs:
                err(f"{name}: {nid} sourceRefs 为空")
            for r in refs:
                if r not in course_srcs:
                    err(f"{name}: {nid} 引用了未登记来源 {r}")
                elif r not in global_srcs:
                    err(f"{name}: {nid} 来源 {r} 不在全局登记")
            types = n.get("recommendedTypes") or []
            if not types:
                err(f"{name}: {nid} recommendedTypes 为空")
            for t in types:
                if t not in TYPES:
                    err(f"{name}: {nid} 题型非法 {t}")
            total_nodes += 1
    for ch in chapters:
        for pre in ch.get("prerequisites") or []:
            if pre not in ch_ids:
                err(f"{name}: {ch.get('id')} 先修章节 {pre} 不存在")
            if pre == ch.get("id"):
                err(f"{name}: {ch.get('id')} 先修指向自身")
    if not (40 <= total_nodes <= 100):
        err(f"{name}: 节点总数 {total_nodes} 不在 40-100")

    st = c.get("stats") or {}
    if st.get("chapters") != len(chapters):
        err(f"{name}: stats.chapters 不一致")
    if st.get("nodes") != total_nodes:
        err(f"{name}: stats.nodes={st.get('nodes')} 实际 {total_nodes}")
    return {"id": c.get("id"), "name": c.get("name"), "chapters": len(chapters),
            "nodes": total_nodes, "sources": len(course_srcs)}


def main():
    global_srcs = check_sources_registry()
    rows = []
    for rel in FILES:
        info = check_course(ROOT / rel, global_srcs)
        if info:
            rows.append(info)
    print("R4 课程教学目录校验")
    print("=" * 72)
    print(f"全局来源登记: {len(global_srcs)} 条")
    print(f"{'课程ID':38s}{'章节':>4s}{'节点':>5s}{'来源':>5s}")
    for r in rows:
        print(f"{r['id']:38s}{r['chapters']:>4d}{r['nodes']:>5d}{r['sources']:>5d}")
    print("=" * 72)
    if warnings:
        print(f"WARN {len(warnings)} 条:")
        for w in warnings:
            print("  - " + w)
    if errors:
        print(f"FAIL {len(errors)} 条:")
        for e in errors:
            print("  - " + e)
        return 1
    print(f"PASS: 8 门课程目录结构、来源引用、408 覆盖/缺口与词表校验通过（0 error, {len(warnings)} warning）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
