# -*- coding: utf-8 -*-
"""为 50 个数据库课程叶节点生成原创 L1/L2 教学内容（真实 DeepSeek API，小批量，可续跑）。

输出 .tmp/r4-db/content-pack.json，键为 node id，值为：
  goals[], contentL1, contentL2, example, misconceptions[], difficulty
来源仅为 outline 的 sourceRefs 主题参考；reference_only 来源只做原创转述，不复制原文。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.newcourses.db_common import (CONTENT_PACK, GEN_MODEL, load_json, outline_nodes,
                                             write_json)

BATCH = 5
WORKERS = 2
SALT = ''

SYSTEM = (
    '你是数据库系统课程（本科与工程实践方向）的资深教师，擅长把抽象概念讲透。'
    '你只写原创中文讲义，绝不复制任何教材、课件、官方文档原文；只输出 JSON。'
)

USER_TEMPLATE = (
    '请为下列 {count} 个数据库课程知识点撰写平台课程内容（原创转述）。\n'
    '通用要求：\n'
    '1. 中文、准确、面向本科生；公式用纯文本（如 R÷S、π_A(R)、log2(n)、O(log n)），不用 Markdown 标题符号。\n'
    '2. contentL1（220~380 字）：定义 + 直观解释 + 一个生活化或工程化小例子，让初学者建立直觉。\n'
    '3. contentL2（600~1000 字）：原理/推导/算法步骤/机制细节/常见误区；必须给出可检验的技术信息，'
    '可用“要点：”“步骤：”“误区：”分点。关系代数、范式、封锁协议、WAL/ARIES、B+ 树、连接算法等要写清条件与结论。'
    '涉及 SQL 时写标准 SQL 并说明方言差异；不得编造 PostgreSQL/SQLite 不存在的语法。\n'
    '4. example（80~160 字）：具体、可核对的小例子或小计算。\n'
    '5. misconceptions：2~3 条学生常见错误认识，每条一句。\n'
    '6. goals：2~4 条学习目标，动词开头。\n'
    '7. difficulty：从“基础”“中等”“较难”中选一个（L1 多为基础，L2 多为中等，L3 为较难）。\n'
    '8. 来源仅作主题组织参考：reference_only 来源（教材/课程站）不得复制或紧贴原文改写；'
    '工具实现节点只依据公开官方文档描述机制。不得出现“视版本而定”“可能不同”这类含糊表述。\n'
    '9. 不得出现与知识点无关的泛泛而谈；每段都要有可检验的技术信息。\n\n'
    '知识点列表（JSON）：\n{nodes}\n\n'
    '只输出 JSON：{{"nodes":[{{"id":"节点id","contentL1":"...","contentL2":"...","example":"...",'
    '"misconceptions":["..."],"goals":["..."],"difficulty":"基础"}}]}}'
)

DIFFICULTIES = {'基础', '中等', '较难'}


def tasks():
    items = []
    for chapter, node in outline_nodes():
        items.append({
            'id': node['id'], 'title': node['title'], 'level': node['level'], 'kind': node['kind'],
            'summary': node.get('summary', ''), 'chapter': chapter['title'],
            'chapterSummary': chapter.get('summary', ''),
            'recommendedTypes': node.get('recommendedTypes') or [],
            'sourceRefs': node.get('sourceRefs') or [],
        })
    return items


def render(items):
    return '\n'.join(json.dumps(item, ensure_ascii=False) for item in items)


def generate(batch):
    messages = [{'role': 'system', 'content': SYSTEM},
                {'role': 'user', 'content': USER_TEMPLATE.format(count=len(batch), nodes=render(batch))}]
    purpose = 'r4db:content' + ((':' + SALT) if SALT else '') + ':' + batch[0]['id'] + '-' + batch[-1]['id']
    record = call(purpose, messages,
                  model=GEN_MODEL, max_tokens=10192, temperature=0.35,
                  thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    nodes = value.get('nodes') or []
    known = {item['id']: item for item in batch}
    out = {}
    for item in nodes:
        if not isinstance(item, dict):
            continue
        node_id = item.get('id')
        if node_id not in known:
            continue
        out[node_id] = {
            'goals': [str(x) for x in (item.get('goals') or [])][:5],
            'contentL1': str(item.get('contentL1') or '').strip(),
            'contentL2': str(item.get('contentL2') or '').strip(),
            'example': str(item.get('example') or '').strip(),
            'misconceptions': [str(x) for x in (item.get('misconceptions') or [])][:4],
            'difficulty': item.get('difficulty') if item.get('difficulty') in DIFFICULTIES else '中等',
        }
    return out


def weak_problems(value):
    problems = []
    if len(value.get('contentL1') or '') < 180:
        problems.append('L1short')
    if len(value.get('contentL2') or '') < 480:
        problems.append('L2short')
    if len(value.get('example') or '') < 40:
        problems.append('example')
    if len(value.get('misconceptions') or []) < 2:
        problems.append('misc')
    if len(value.get('goals') or []) < 2:
        problems.append('goals')
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--repair-weak', action='store_true')
    parser.add_argument('--batch', type=int, default=BATCH)
    parser.add_argument('--workers', type=int, default=WORKERS)
    parser.add_argument('--salt', default='', help='cache-busting purpose salt for repair rounds')
    options = parser.parse_args(argv)
    global SALT
    SALT = options.salt
    existing = load_json(CONTENT_PACK) if CONTENT_PACK.exists() else {}
    if options.repair_weak:
        for item in tasks():
            if item['id'] in existing and weak_problems(existing[item['id']]):
                existing.pop(item['id'])
    pending = [item for item in tasks() if item['id'] not in existing]
    print('pending nodes:', len(pending), 'cached:', len(existing), flush=True)
    batches = [pending[i:i + options.batch] for i in range(0, len(pending), options.batch)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=options.workers) as pool:
        futures = {pool.submit(generate, batch): batch for batch in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            try:
                out = future.result()
            except Exception as error:
                print('batch error', batch[0]['id'], type(error).__name__, str(error)[:300], flush=True)
                continue
            existing.update(out)
            write_json(CONTENT_PACK, existing)
            print('batch ok', batch[0]['id'], '->', len(out), 'total', len(existing), flush=True)
    missing = [item['id'] for item in tasks() if item['id'] not in existing]
    print('missing after run:', missing, flush=True)
    for item in tasks():
        value = existing.get(item['id']) or {}
        problems = weak_problems(value)
        if problems:
            print('CHECK', item['id'], problems, len(value.get('contentL1') or ''), len(value.get('contentL2') or ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())