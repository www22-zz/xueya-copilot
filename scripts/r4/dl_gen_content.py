# -*- coding: utf-8 -*-
"""为 49 个深度学习课程叶节点生成原创 L1/L2 教学内容（真实 DeepSeek API，小批量 4 节点，可续跑）。

输出 .tmp/r4-dl/content-pack.json，键为 node id，值为：
  goals[], contentL1, contentL2, example, misconceptions[], difficulty
来源仅为大纲登记的 sourceRefs 主题参考：CC（d2l）与 reference_only（6.S191/CS231n/PyTorch 教程）
一律原创转述，不复制正文/代码；全部实践限定 CPU、小数据集、分钟级，不写 GPU 训练/SOTA/伪造指标。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ai_content_client import call, parse_json
from scripts.r4.dl_common import (CONTENT_PACK, GEN_MODEL, ROOT, load_json, outline_nodes,
                                  record_baseline, write_json)

BATCH = 4
WORKERS = 2
SALT = ''

IMPLEMENTATION_BOUNDARY = (
    '本课程所有实践节点统一限定为：CPU 环境、小数据集（如 MNIST 子集/字符级小语料）、分钟级训练；'
    '不得声称使用 GPU/TPU/集群、不得编造准确率提升、损失数值或训练时长，不得声称达到 SOTA；'
    '大模型训练/微调不在本课程范围，只讲架构与概念。'
)

SYSTEM = (
    '你是深度学习课程（本科与入门研究者方向）的资深教师，擅长把抽象概念与推导讲透，同时坚持实验边界诚实。'
    '你只写原创中文讲义，绝不复制任何教材、课件、课程站或开源教程的原文/代码；只输出 JSON。'
)

USER_TEMPLATE = (
    '请为下列 {count} 个深度学习课程知识点撰写平台课程内容（原创转述）。\n'
    '通用要求：\n'
    '1. 中文、准确、面向本科生；数学公式用纯文本（如 y=Wx+b、softmax(z_i)=exp(z_i)/sum_j exp(z_j)、'
    'dL/dW、O(n^2)、sqrt(2/n)），不用 Markdown 标题符号。\n'
    '2. contentL1（220~380 字）：定义 + 直观解释 + 一个生活化或工程化小例子，让初学者建立直觉。\n'
    '3. contentL2（600~1000 字）：原理/推导/机制细节/常见误区；必须给出可检验的技术信息，'
    '可用“要点：”“步骤：”“误区：”分点。反向传播、广播、卷积输出尺寸、注意力缩放、损失函数、'
    '优化器更新公式、BatchNorm 统计量、VAE 的 ELBO 与重参数化等要写清条件与结论。\n'
    '4. 实践（L3）节点：contentL2 末尾用“L3 练习：”写明 CPU 小实验的目标、步骤与应当观察到的定性现象，'
    '不得写虚假数值、准确率、GPU 或训练时长。\n'
    '5. example（80~160 字）：具体、可核对的小例子或小计算（如形状推导、参数量估算、卷积输出尺寸）。\n'
    '6. misconceptions：2~3 条学生常见错误认识，每条一句。\n'
    '7. goals：2~4 条学习目标，动词开头。\n'
    '8. difficulty：从“基础”“中等”“较难”中选一个（L1 多为基础，L2 多为中等，L3 为较难）。\n'
    '9. 来源仅作主题组织参考：d2l 为 CC BY-SA（只参考术语与章节结构并署名），6.S191/CS231n/PyTorch 教程为'
    'reference_only/authorized（只引用概念与 API 要点），不得整段搬运或紧贴原文改写。\n'
    '10. ' + IMPLEMENTATION_BOUNDARY + '\n'
    '11. 不得出现“视版本而定”“可能不同”“通常能提升准确率”这类含糊或不可检验表述；涉及框架 API 写通用语义。\n\n'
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
    purpose = 'r4dl:content' + ((':' + SALT) if SALT else '') + ':' + batch[0]['id'] + '-' + batch[-1]['id']
    record = call(purpose, messages, model=GEN_MODEL, max_tokens=10192, temperature=0.35,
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


def forbidden_claims(value):
    """诚实边界检查：禁止 GPU/SOTA/伪造指标表述（不误报普通“准确率”概念解释）。"""
    text = (value.get('contentL1') or '') + (value.get('contentL2') or '') + (value.get('example') or '')
    bad = []
    for marker in ('我们使用 GPU', '使用 8 卡', 'GPU 集群', '训练了', '跑出', '达到 SOTA', 'state-of-the-art',
                   '准确率提升到', '准确率达到 9', '训练时长', '显存占用'):
        if marker in text:
            bad.append(marker)
    return bad


def manual_content():
    """离线手写内容（真实 API 不可用时的替代路径）；4 个批次模块合并。"""
    import importlib
    merged = {}
    for name in ('dl_content_manual', 'dl_content_manual_2', 'dl_content_manual_3', 'dl_content_manual_4'):
        try:
            module = importlib.import_module('scripts.r4.' + name)
        except ImportError:
            continue
        merged.update(getattr(module, 'CONTENT', {}) or {})
    return merged


def merge_manual(overwrite=False):
    existing = load_json(CONTENT_PACK) if CONTENT_PACK.exists() else {}
    manual = manual_content()
    added, replaced = 0, 0
    for node_id, value in manual.items():
        if node_id not in existing:
            existing[node_id] = value
            added += 1
        elif overwrite:
            existing[node_id] = value
            replaced += 1
    write_json(CONTENT_PACK, existing)
    print(json.dumps({'contentPack': str(CONTENT_PACK), 'manualNodes': len(manual),
                      'added': added, 'replaced': replaced, 'total': len(existing)}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--merge-manual', action='store_true')
    parser.add_argument('--overwrite-manual', action='store_true')
    parser.add_argument('--repair-weak', action='store_true')
    parser.add_argument('--batch', type=int, default=BATCH)
    parser.add_argument('--workers', type=int, default=WORKERS)
    parser.add_argument('--salt', default='', help='cache-busting purpose salt for repair rounds')
    options = parser.parse_args(argv)
    global SALT
    SALT = options.salt
    if options.merge_manual or options.overwrite_manual:
        return merge_manual(overwrite=options.overwrite_manual)
    if not (ROOT / '.tmp' / 'r4-dl' / 'baseline.json').exists():
        print('baseline recorded:', record_baseline(), flush=True)
    existing = load_json(CONTENT_PACK) if CONTENT_PACK.exists() else {}
    if options.repair_weak:
        for item in tasks():
            if item['id'] in existing and (weak_problems(existing[item['id']]) or forbidden_claims(existing[item['id']])):
                existing.pop(item['id'])
        write_json(CONTENT_PACK, existing)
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
        problems = weak_problems(value) + ['forbidden:' + marker for marker in forbidden_claims(value)]
        if problems:
            print('CHECK', item['id'], problems, len(value.get('contentL1') or ''), len(value.get('contentL2') or ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
