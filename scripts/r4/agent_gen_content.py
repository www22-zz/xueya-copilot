"""Generate original L1/L2 course content for the 48 AI Agent outline nodes (real API).

Batches of three nodes per call through the configured DeepSeek API (scripts/ai_content_client.py,
which caches by exact prompt/model in .tmp/ai-content/cache). Every node is validated locally
(lengths, required fields, no placeholder text) before it enters .tmp/r4-agent/content-pack.json;
weak/truncated nodes can be re-generated with --repair.

Original writing only: the prompt names the five outline sources and their copy policy, forbids
copying vendor docs/blogs/textbooks, forbids invented deployment/attack/benchmark numbers, and
requires general principles to be separated from specific tool/protocol versions (MCP 2025-06-18).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.agent_common import (SOURCE_POLICY, WORK, load_json, outline_chapters, outline_nodes,
                                     write_json)

PACK = WORK / 'content-pack.json'
BATCH_SIZE = 3
MIN_LENGTHS = {'contentL1': 120, 'contentL2': 380, 'example': 40}
FENCE = chr(96) * 3

SYSTEM = (
    '你是大学“AI Agent”前沿课程的中文教材作者，熟悉大模型应用工程与协议标准。写作要求：\n'
    '1. 全部原创撰写，禁止复制或改写任何厂商文档、工程博客、教材、公开课原文；只能转述概念，'
    '并以自己的语言组织，概念必须准确。\n'
    '2. 明确区分“通用原理/概念”与“具体工具或协议实现”：讲通用机制时不绑定某厂商；'
    '涉及具体工具/协议时说明其定位与核对版本（例如 MCP 规范以 2025-06-18 版为准），'
    '不得把某厂商当前接口写成普遍定义。\n'
    '3. 不虚构线上部署、攻击演示、付费压测、模型能力数值或基准成绩；需要例子时用可复核的小规模本地场景'
    '（如本地 mock 工具、几行示例数据、单机脚本），不写“某公司生产环境提升 X%”这类无法复核的数据。\n'
    '4. 风险与安全主题只做防御性原理与检查清单描述，不提供可执行的攻击步骤。\n'
    '5. 中文表述准确简洁，术语首次出现给英文（如“工具调用（tool calling）”）；面向具备 Python 与 '
    'LLM API 基础的高年级本科生和研究生。\n'
    '6. 只输出 JSON，不要解释性文字。'
)

USER_TEMPLATE = (
    '为下列 {count} 个课程节点撰写正文，供课程知识图谱详情页展示。每个节点输出字段：\n'
    '- contentL1：定义 + 直观解释 + 一个贴近日常的短例子，150~300 字；面向第一次接触该概念的读者，'
    '不堆术语。\n'
    '- contentL2：原理/机制/流程/推导或工程要点，可含分步推导、短伪代码（用三个反引号围栏，短小），'
    '或对照说明；必须指出至少一个常见误区；450~750 字，要有实质信息量而非同义反复。\n'
    '- example：一个具体可复核的应用场景或小例子，80~150 字，不虚构真实系统运行数据。\n'
    '- goals：2~3 条学习目标，每条 12~30 字，动词开头（如“能区分……”“掌握……”）。\n'
    '- misconceptions：2 条常见错误理解，每条 15~40 字。\n'
    '- difficulty：基础 / 中等 / 较难 三选一。\n\n'
    '写作边界：\n'
    '- 每个节点给出了来源与许可策略，按策略转述；reference_only 来源只可参考其概念分类，'
    '不得复述原文措辞。\n'
    '- level=L1 侧重直观定义与边界；level=L2 侧重机制、推导、工程权衡与误区；level=L3 侧重综合实践方法。\n'
    '- kind=tool 的节点必须写明“具体实现、以官方文档当前版本为准”，不得把该工具的做法当成通用原理。\n\n'
    '节点清单（JSON）：\n{nodes}\n\n'
    '输出 JSON：{{"nodes":[{{"id":"...","contentL1":"...","contentL2":"...","example":"...",'
    '"goals":["..."],"misconceptions":["..."],"difficulty":"..."}}]}}'
)

HINTS = {
    'ag-c06-n05': ('这是工具生态节点：只按“编排能力/工具抽象/状态与记忆管理/可观测性/部署方式”等能力类别做'
                   '原创概述，明确说明具体框架版本与 API 以其官方文档为准，不虚构功能矩阵细节。'),
    'ag-c07-n01': ('MCP 节点：按 2025-06-18 版规范概念描述 Host/Client/Server 三角色与'
                   '工具/资源/提示三类能力（工具/资源/提示为能力类别，实现细节以规范为准）；'
                   '不要复制规范原文条款，不要编造规范中不存在的字段。'),
    'ag-c07-n02': ('A2A 节点只做概念级说明：业界存在面向 Agent 间协作的协议草案/规范，'
                   '共同关注能力发现、任务委派与消息格式；不同厂商实现不同，不虚构版本号、标准编号或条款编号。'),
    'ag-c07-n04': ('开源框架对比节点：只做概念级对比（能力类别与选型维度），不列版本号、不编造性能或功能细节；'
                   '明确以各项目官方文档为准。'),
    'ag-c07-n05': ('协议安全边界节点：只写防御性检查清单与风险面，不提供攻击步骤或可执行利用方法。'),
    'ag-c09-n01': ('提示注入节点：只讲攻击面分类与防御原则（最小权限、内容隔离、来源标注、人审），'
                   '禁止给出可直接执行的注入 payload 或绕过步骤。'),
    'ag-c09-n02': ('工具沙箱节点：区分“隔离执行环境（容器/受限网络/只读挂载）”与“仅超时限制的子进程”，'
                   '不得把超时子进程称为沙箱。'),
    'ag-c09-n05': ('部署形态节点：只写通用形态与成本控制方法，不虚构线上部署规模、QPS、成本数字。'),
    'ag-c09-n06': ('L3 实践节点：描述如何用本地 mock 工具搭建最小 Agent 循环并记录真实轨迹（步数、工具调用、'
                   '观察结果）用于评估；明确不虚构线上部署与压测结果。'),
    'ag-c05-n03': ('向量检索节点：只讲嵌入相似度、分块、top-k、重排序的通用原理与权衡，'
                   '不编造具体嵌入模型维度或召回率数字。'),
    'ag-c08-n03': ('基准测试节点：说明公开基准的适用性与污染风险，不编造具体基准分数或排名。'),
}


def batches():
    pairs = list(outline_nodes())
    return [pairs[index:index + BATCH_SIZE] for index in range(0, len(pairs), BATCH_SIZE)]


def chapter_title(chapter_id):
    for chapter in outline_chapters():
        if chapter['id'] == chapter_id:
            return chapter['title']
    return ''


def node_payload(node, chapter_id):
    item = {'id': node['id'], 'title': node['title'], 'level': node.get('level'), 'kind': node.get('kind'),
            'summary': node.get('summary'), 'sourceRefs': node.get('sourceRefs'),
            'sourcePolicy': [SOURCE_POLICY.get(ref, ref) for ref in node.get('sourceRefs') or []]}
    if chapter_id:
        item['chapter'] = chapter_title(chapter_id)
    if node['id'] in HINTS:
        item['hint'] = HINTS[node['id']]
    return item


def generate(batch):
    """batch is a list of (chapter_id, node) pairs."""
    nodes_payload = [node_payload(node, chapter_id) for chapter_id, node in batch]
    prompt = USER_TEMPLATE.replace('{count}', str(len(batch))).replace(
        '{nodes}', json.dumps(nodes_payload, ensure_ascii=False, indent=1))
    messages = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt}]
    record = call('r4agent:content:' + batch[0][1]['id'], messages, model=load_env()[2],
                  max_tokens=8192, temperature=0.3, thinking={'type': 'disabled'}, timeout=300)
    value = parse_json(record['content'])
    return value.get('nodes') or []


def validate(item):
    problems = []
    if not isinstance(item, dict) or not str(item.get('id') or '').strip():
        return ['missing-id']
    for field, minimum in MIN_LENGTHS.items():
        text = str(item.get(field) or '').strip()
        if len(text) < minimum:
            problems.append(field + '-too-short:' + str(len(text)))
    content_l2 = str(item.get('contentL2') or '')
    if FENCE in content_l2 and content_l2.count(FENCE) % 2:
        problems.append('unclosed-code-fence')
    goals = item.get('goals') or []
    if not isinstance(goals, list) or len(goals) < 2 or any(len(str(goal).strip()) < 6 for goal in goals):
        problems.append('goals-invalid')
    misconceptions = item.get('misconceptions') or []
    if not isinstance(misconceptions, list) or len(misconceptions) < 2:
        problems.append('misconceptions-invalid')
    if str(item.get('difficulty') or '') not in ('基础', '中等', '较难'):
        problems.append('difficulty-invalid')
    body = str(item.get('contentL1') or '') + str(item.get('contentL2') or '')
    for marker in ('TODO', '占位', '待补'):
        if marker in body:
            problems.append('placeholder:' + marker)
    return problems


def normalise(item, node):
    return {'id': node['id'], 'contentL1': str(item.get('contentL1') or '').strip(),
            'contentL2': str(item.get('contentL2') or '').strip(),
            'example': str(item.get('example') or '').strip(),
            'goals': [str(goal).strip() for goal in (item.get('goals') or [])][:4],
            'misconceptions': [str(value).strip() for value in (item.get('misconceptions') or [])][:3],
            'difficulty': str(item.get('difficulty') or '中等')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', default='', help='comma separated node ids')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--force', action='store_true', help='re-generate even if a valid pack entry exists')
    options = parser.parse_args(argv)
    pack = load_json(PACK) if PACK.exists() else {}
    wanted = {value.strip() for value in options.only.split(',') if value.strip()}
    pending = []
    for batch in batches():
        if wanted:
            batch = [item for item in batch if item[1]['id'] in wanted]
            if not batch:
                continue
        if not options.force and all(node['id'] in pack and not validate(pack[node['id']])
                                     for _chapter_id, node in batch):
            continue
        pending.append(batch)
    print('pack entries:', len(pack), 'pending batches:', len(pending), flush=True)
    failures = []
    if pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=options.workers) as pool:
            futures = {pool.submit(generate, batch): batch for batch in pending}
            for future in concurrent.futures.as_completed(futures):
                batch = futures[future]
                ids = [node['id'] for _chapter_id, node in batch]
                try:
                    items = future.result()
                except Exception as error:  # noqa: BLE001 - report and retry later
                    failures.append({'batch': ids, 'error': type(error).__name__ + ':' + str(error)[:300]})
                    print('batch error', ids, type(error).__name__, str(error)[:200], flush=True)
                    continue
                by_id = {str(item.get('id')): item for item in items if isinstance(item, dict)}
                for _chapter_id, node in batch:
                    item = by_id.get(node['id'])
                    if item is None:
                        failures.append({'node': node['id'], 'error': 'missing-in-response'})
                        print('missing node', node['id'], flush=True)
                        continue
                    problems = validate(item)
                    if problems:
                        failures.append({'node': node['id'], 'errors': problems})
                        print('invalid node', node['id'], problems, flush=True)
                        continue
                    pack[node['id']] = normalise(item, node)
                    print('ok', node['id'], 'L1', len(pack[node['id']]['contentL1']),
                          'L2', len(pack[node['id']]['contentL2']), flush=True)
                write_json(PACK, pack)
    write_json(WORK / 'content-failures.json', failures)
    missing = [node['id'] for _chapter, node in outline_nodes() if node['id'] not in pack]
    print('pack size:', len(pack), 'of', len(outline_nodes()), 'failures:', len(failures))
    print('missing:', missing)
    return 0 if not missing and not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
