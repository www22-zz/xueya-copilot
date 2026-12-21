"""Generate original L1/L2 teaching content for the 52 outline nodes.

Real DeepSeek API calls in small batches (4 nodes), cached through scripts/ai_content_client.py.
Output: .tmp/r4-cn/content-pack.json  (resumable: existing node ids are skipped).
Content is original AI-authored text (not copied from textbooks); source ids only mark
which outline sources informed the topic.
"""
from __future__ import annotations

import concurrent.futures
import json
import sys

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2]))

from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.cn_common import WORK, load_json, outline_nodes, write_json

PACK = WORK / 'content-pack.json'
BATCH = 6

SYSTEM = (
    '你是 408 考研计算机网络与计算机专业本科教学的资深教师。写原创中文教学讲义，'
    '不复制任何教材、课件、真题原文。只输出 JSON。'
)

USER_TEMPLATE = (
    '请为下列 {count} 个知识点撰写平台课程内容。要求：\n'
    '1. 内容必须原创、准确、符合 408 考纲范围与本科计算机网络教学深度；用平实中文，公式用纯文本（如 2W、log2(4)=2、10^8 m/s）。\n'
    '2. contentL1：面向初学者的定义 + 直观解释 + 一个生活化小例子，260~420 字。\n'
    '3. contentL2：原理/推导/计算步骤/协议流程/常见误区，600~1000 字；关键公式、数值、步骤要具体；可用“要点：”“步骤：”“误区：”分点，不要使用 Markdown 标题符号。\n'
    '4. example：一个具体、可核对的小例子或小计算，80~160 字。\n'
    '5. misconceptions：2~3 条学生常见错误认识，每条一句。\n'
    '6. goals：2~4 条学习目标，动词开头。\n'
    '7. difficulty：从“基础”“中等”“较难”中选一个（L1 多为基础，L2 多为中等，L3 较难）。\n'
    '8. 不得出现“若题目未说明”“可能有多种答案”这类含糊表述；涉及数值必须给出确定结论。\n'
    '9. 不写与知识点无关的泛泛而谈；每段都要有可检验的技术信息。\n\n'
    '知识点列表：\n{nodes}\n\n'
    '只输出如下 JSON：{{"nodes":[{{"id":"节点id","contentL1":"...","contentL2":"...","example":"...",'
    '"misconceptions":["..."],"goals":["..."],"difficulty":"基础"}}]}}'
)

CHAPTER_POINTS = {}


def tasks():
    items = []
    for chapter, node in outline_nodes():
        points = (chapter.get('exam408') or {}).get('points') or []
        items.append({
            'id': node['id'], 'title': node['title'], 'level': node['level'], 'kind': node['kind'],
            'summary': node['summary'], 'chapter': chapter['title'], 'exam408': points,
            'recommendedTypes': node.get('recommendedTypes') or [],
        })
    return items


def render(items):
    lines = []
    for item in items:
        lines.append(json.dumps(item, ensure_ascii=False))
    return '\n'.join(lines)


def generate(batch):
    messages = [{'role': 'system', 'content': SYSTEM},
                {'role': 'user', 'content': USER_TEMPLATE.format(count=len(batch), nodes=render(batch))}]
    record = call('r4cn:content:' + batch[0]['id'] + '-' + batch[-1]['id'], messages,
                  model=load_env()[2], max_tokens=10192, temperature=0.35,
                  thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    nodes = value.get('nodes') or []
    out = {}
    for item in nodes:
        if not isinstance(item, dict):
            continue
        node_id = item.get('id')
        if node_id not in {x['id'] for x in batch}:
            continue
        out[node_id] = item
    return out


def weak_problems(value):
    problems = []
    if len(value.get('contentL1') or '') < 200:
        problems.append('L1short')
    if len(value.get('contentL2') or '') < 450:
        problems.append('L2short')
    if len(value.get('example') or '') < 40:
        problems.append('example')
    if not value.get('misconceptions'):
        problems.append('misc')
    if not value.get('goals'):
        problems.append('goals')
    return problems


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--repair-weak', action='store_true')
    parser.add_argument('--batch', type=int, default=BATCH)
    parser.add_argument('--workers', type=int, default=3)
    options = parser.parse_args(argv)
    existing = load_json(PACK) if PACK.exists() else {}
    if options.repair_weak:
        for item in tasks():
            if item['id'] in existing and weak_problems(existing[item['id']]):
                existing.pop(item['id'])
    pending = [item for item in tasks() if item['id'] not in existing]
    print('pending nodes:', len(pending), 'cached:', len(existing), flush=True)
    batches = [pending[i:i + options.batch] for i in range(0, len(pending), options.batch)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(generate, batch): batch for batch in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            try:
                out = future.result()
            except Exception as error:  # keep going; retry run resumes missing nodes
                print('batch error', batch[0]['id'], type(error).__name__, str(error)[:300], flush=True)
                continue
            existing.update(out)
            write_json(PACK, existing)
            print('batch ok', batch[0]['id'], '->', len(out), 'total', len(existing), flush=True)
    missing = [item['id'] for item in tasks() if item['id'] not in existing]
    print('missing after run:', missing, flush=True)
    # local sanity check
    for item in tasks():
        value = existing.get(item['id']) or {}
        problems = []
        if len(value.get('contentL1') or '') < 200:
            problems.append('L1short')
        if len(value.get('contentL2') or '') < 450:
            problems.append('L2short')
        if len(value.get('example') or '') < 40:
            problems.append('example')
        if not value.get('misconceptions'):
            problems.append('misc')
        if not value.get('goals'):
            problems.append('goals')
        if problems:
            print('CHECK', item['id'], problems, len(value.get('contentL1') or ''), len(value.get('contentL2') or ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
