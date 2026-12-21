# -*- coding: utf-8 -*-
"""为深度学习课程 147 个命题槽生成原创候选题目（真实 DeepSeek API，小批量 3 题，可续跑）。

- 输入：.tmp/r4-dl/plan.json（49 叶 × 3 题：single + fill + short/multiple）与 content-pack.json
- 每题先过本地生产结构检查（backend.xueya.question_audit.structural_check）与题型专项检查，
  只有结构合规的题才写入候选文件，减少审核 token 浪费。
- 不使用 code 题型；实践题只按 CPU/小数据/分钟级描述，不编造 GPU 结果、准确率或时长。
- 输出：
  .tmp/r4-dl/generated-questions.json   按 qid 保存的候选题（review.status=candidate_v2）
  .tmp/r4-dl/candidates/candidates-dl-chNN.json  按章分组的审核输入 {"questions": [...]}
  .tmp/r4-dl/generated-ids.json         本轮全部新题 id（供 token 归集）
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ai_content_client import call, parse_json
from backend.xueya.question_audit import structural_check
from scripts.r4.dl_common import (CANDIDATE_DIR, CONTENT_PACK, COURSE_ID, GENERATED, GEN_MODEL,
                                  PLAN_FILE, WORK, content_excerpt, load_json, write_json)

BATCH_SIZE = 3
WORKERS = 3
DIFFICULTIES = {'基础', '中等', '较难'}

IMPLEMENTATION_BOUNDARY = (
    '本课程实践限定 CPU、小数据集与分钟级；不得出需要 GPU/大规模训练才能验证的题，'
    '不得在题干或解析中编造准确率、损失值、训练时长或 SOTA 结论。'
)

SYSTEM = (
    '你是深度学习课程（本科与入门研究者方向）的命题专家。命制原创中文题目，禁止复制教材、课件、'
    '课程站或开源教程的原文与代码；每题只有一个确定答案，不得出现“可能/取决于/视情况/若题目未说明”'
    '这类多解表述；以公认的深度学习定义、公式与机制为准，不考有争议或版本相关的 API 细节。只输出 JSON。'
)

TYPE_RULES = {
    'single': ('单选题：options 数组恰好 4 项，只有一个正确；answer 为正确项下标（0~3 整数）。'
               '四选项长度接近；干扰项基于真实易错点（如把 BatchNorm 训练/推理统计量混淆、'
               '把卷积输出尺寸公式写错、把 Adam 一阶/二阶矩混淆），不得出现“以上都对/以上都不对”。'
               '正确项必须能被独立推导或依据标准定义判定，不能依赖“通常/一般”的模糊表述。'),
    'multiple': ('多选题：options 数组恰好 4 项，其中恰有 2 项正确（最多 3 项）；answer 为升序下标数组。'
                 '每个选项都是独立可判定的陈述，不得使用“A 和 B 都正确”这类组合项，也不得使用“以上都对”；'
                 '错误选项要明确违反定义或公式，不能是模棱两可的措辞。'),
    'fill': ('填空题：题干中必须且只能出现一处连续下划线 ____；answer 为字符串数组，列出 1~3 个等价可接受写法'
             '（中英文术语、常见缩写、数值+单位两种写法）。答案必须是简短术语/符号/数值（<=20 字），不得是长句；'
             '不得出现两个空；上下文必须保证答案是唯一的。'),
    'short': ('简答/计算/综合分析题：题干给出完整已知条件与 2 个小问（可 3 个），用 parts 数组表示；'
              '每个小问必须有 id（p1/p2）、label（小问文字）、points（正整数，各小问分值之和为 10）、'
              'reference（可复核的详细参考答案与推导/计算步骤，>=80 字）。'
              '两个小问都要能从题干条件独立求解/论证，不得是“谈谈你的理解”这类开放题。'),
}

SCHEMA = (
    '输出 JSON：{"questions":[{"slot":"题目id","type":"single|multiple|fill|short","prompt":"题干",'
    '"options":["..."],"answer":0或[0,2],"parts":[{"id":"p1","label":"...","points":5,"reference":"..."}],'
    '"explanation":"完整解析（>=80字：为什么对、为什么错/分步推导，并明确写出正确答案）","difficulty":"基础|中等|较难"}]}。'
    'options 仅单选/多选用；parts 仅简答题用，其余类型不带 parts。'
)

USER_TEMPLATE = (
    '请按下列 {count} 个命题任务，各命制 1 道原创题。题目面向深度学习课程练习，'
    '难度与知识点匹配；题干完整自足（不依赖图/表/外部数据）；涉及形状、参数量、公式、'
    '计算复杂度的题必须能用题面数据复核。\n\n'
    '题型要求：\n{rules}\n\n'
    '通用要求：\n'
    '1. explanation 必须实质解释正确项与干扰项（或逐小问推导），不得出现“选项中没有正确答案”'
    '“修正题意”“无法确定”等未落实修改的表述，也不得出现“可能/通常”作为判定依据。\n'
    '2. 题干不得内嵌 A./B. 选项，不得泄露答案；不得使用“下列说法错误的是”除非明确只有一项错误。\n'
    '3. 同一节点的 3 道题要从不同角度覆盖（概念辨析/机制推导/场景应用/小计算），不得模板换数字近重复；'
    '不同节点的题也不得套用同一句式模板。\n'
    '4. 内容依据给你的知识点摘要进行原创命题；参考来源只可转述概念，不得照抄原文或代码。\n'
    '5. 不使用 code 题型；不考具体框架函数名/参数拼写等版本相关细节，可考张量形状语义与通用机制。\n'
    '6. ' + IMPLEMENTATION_BOUNDARY + '\n\n'
    '命题任务（JSON）：\n{tasks}\n\n' + SCHEMA
)


def tasks():
    plan = load_json(PLAN_FILE)
    pack = load_json(CONTENT_PACK) if CONTENT_PACK.exists() else {}
    store = load_json(GENERATED) if GENERATED.exists() else {}
    by_node = {}
    for task in plan['tasks']:
        by_node.setdefault(task['nodeId'], []).append(task)
    out = []
    for task in plan['tasks']:
        out.append({
            'key': task['qid'], 'qid': task['qid'], 'nodeId': task['nodeId'], 'type': task['type'],
            'chapter': task['chapter'], 'chapterId': task['chapterId'], 'title': task['title'],
            'level': task['level'], 'kind': task['kind'], 'summary': task['summary'],
            'excerpt': content_excerpt(task['nodeId'], pack),
            'nodeTypes': [item['type'] for item in by_node[task['nodeId']]],
            'existing': [store[item['qid']]['prompt'][:80] for item in by_node[task['nodeId']]
                         if item['qid'] in store][:3],
        })
    return out


def render(task):
    return json.dumps({'slot': task['qid'], 'type': task['type'], 'node': task['title'],
                       'chapter': task['chapter'], 'summary': task['summary'],
                       'level': task['level'], 'kind': task['kind'],
                       'knowledgeExcerpt': task['excerpt'],
                       'avoidRepeating': task['existing']}, ensure_ascii=False)


def generate(batch):
    rules = '\n'.join('- ' + TYPE_RULES[item['type']] for item in batch)
    prompt = (USER_TEMPLATE.replace('{count}', str(len(batch))).replace('{rules}', rules)
              .replace('{tasks}', '\n'.join(render(item) for item in batch)))
    messages = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt}]
    record = call('r4dl:qgen:' + batch[0]['key'], messages, model=GEN_MODEL,
                  max_tokens=10192, temperature=0.45, thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    return value.get('questions') or []


def blank_count(prompt):
    return len(re.findall(r'_{3,}', prompt or ''))


def forbidden_markers(question):
    text = (question.get('prompt') or '') + (question.get('explanation') or '')
    bad = []
    for marker in ('选项中没有正确答案', '无正确选项', '修正题意', '无法确定', '不能确定',
                   '使用 GPU', 'GPU 集群', '训练时长', '显存占用', '达到 SOTA', '达到 state-of-the-art',
                   '准确率达到 9', '准确率提升到'):
        if marker in text:
            bad.append(marker)
    return bad


def local_problems(question, min_explanation=80):
    check = structural_check(question)
    problems = list(check.errors)
    qtype = question.get('type')
    prompt = question.get('prompt') or ''
    options = question.get('options') or []
    explanation = question.get('explanation') or ''
    if len(prompt) < 15:
        problems.append('prompt-short')
    if any('以上都' in str(option) for option in options):
        problems.append('option-above-all')
    if any('下列说法错误' in str(option) for option in options):
        problems.append('option-error-wording')
    if qtype == 'fill':
        if blank_count(prompt) != 1:
            problems.append('fill-blank-count:' + str(blank_count(prompt)))
        answer = question.get('answer')
        values = answer if isinstance(answer, list) else [answer]
        if not values:
            problems.append('fill-no-answer')
        for value in values:
            if not str(value or '').strip() or len(str(value)) > 24:
                problems.append('fill-answer-bad')
        if len(values) > 4:
            problems.append('fill-answer-too-many')
    if qtype == 'single':
        if not isinstance(question.get('answer'), int) or not (0 <= question['answer'] <= 3):
            problems.append('single-answer-range')
        if isinstance(options, list) and len(options) != 4:
            problems.append('single-option-count')
    if qtype == 'multiple':
        answer = question.get('answer')
        if not isinstance(answer, list) or not (2 <= len(answer) <= 3):
            problems.append('multiple-answer-count')
        if isinstance(answer, list) and any(not isinstance(x, int) for x in answer):
            problems.append('multiple-answer-type')
        if isinstance(answer, list) and answer != sorted(answer):
            problems.append('multiple-answer-order')
    if qtype == 'short':
        parts = question.get('parts') or []
        if not (2 <= len(parts) <= 3):
            problems.append('short-parts-count')
        else:
            total = 0
            for part in parts:
                if not str(part.get('label') or '').strip():
                    problems.append('short-part-label')
                if not str(part.get('reference') or '').strip() or len(str(part.get('reference'))) < 60:
                    problems.append('short-part-reference')
                total += part.get('points') or 0
            if total != 10:
                problems.append('short-points:' + str(total))
    if len(explanation) < min_explanation:
        problems.append('explanation-short')
    problems.extend('forbidden:' + marker for marker in forbidden_markers(question))
    return sorted(set(problems))


def normalise(item, task):
    out = {
        'type': task['type'],
        'prompt': str(item.get('prompt') or '').strip(),
        'options': item.get('options'),
        'answer': item.get('answer'),
        'explanation': str(item.get('explanation') or '').strip(),
        'difficulty': item.get('difficulty') if item.get('difficulty') in DIFFICULTIES else '中等',
        'id': task['qid'],
        'nodeIds': [task['nodeId']],
        'courseId': COURSE_ID,
        'sourceType': 'ai_original',
        'licenseStatus': 'original',
        'review': {'status': 'candidate_v2', 'method': 'r4-generated-awaiting-audit', 'generatorModel': GEN_MODEL},
    }
    if task['type'] == 'short':
        cleaned = []
        for part in (item.get('parts') or [])[:3]:
            if not isinstance(part, dict):
                continue
            cleaned.append({'id': str(part.get('id') or ('p' + str(len(cleaned) + 1))),
                            'label': str(part.get('label') or ''),
                            'points': part.get('points') if isinstance(part.get('points'), int) else 5,
                            'reference': str(part.get('reference') or '')})
        out['parts'] = cleaned
    else:
        out['parts'] = None
    return out


def manual_questions():
    """离线手写题库（真实 API 不可用时的替代路径）；所有条目仍需真实 v2 审核才能发布。"""
    import importlib
    merged = {}
    for name in ('dl_questions_manual_1', 'dl_questions_manual_2', 'dl_questions_manual_3',
                 'dl_questions_manual_4', 'dl_questions_manual_5'):
        try:
            module = importlib.import_module('scripts.r4.' + name)
        except ImportError:
            continue
        merged.update(getattr(module, 'QUESTIONS', {}) or {})
    return merged


def normalise_manual(item, task):
    out = {
        'type': task['type'],
        'prompt': str(item.get('prompt') or '').strip(),
        'options': item.get('options'),
        'answer': item.get('answer'),
        'explanation': str(item.get('explanation') or '').strip(),
        'difficulty': item.get('difficulty') if item.get('difficulty') in DIFFICULTIES else '中等',
        'id': task['qid'],
        'nodeIds': [task['nodeId']],
        'courseId': COURSE_ID,
        'sourceType': 'ai_original',
        'licenseStatus': 'original',
        'review': {'status': 'candidate_v2', 'method': 'r4-offline-authored-awaiting-audit',
                   'generatorModel': 'offline-authored'},
    }
    if task['type'] == 'short':
        cleaned = []
        for part in item.get('parts') or []:
            if not isinstance(part, dict):
                continue
            cleaned.append({'id': str(part.get('id') or ('p' + str(len(cleaned) + 1))),
                            'label': str(part.get('label') or ''),
                            'points': part.get('points') if isinstance(part.get('points'), int) else 5,
                            'reference': str(part.get('reference') or '')})
        out['parts'] = cleaned
    else:
        out['parts'] = None
    return out


def merge_manual(overwrite=False):
    plan = load_json(PLAN_FILE)
    tasks_by_qid = {task['qid']: task for task in plan['tasks']}
    store = load_json(GENERATED) if GENERATED.exists() else {}
    manual = manual_questions()
    added, rejected = 0, []
    for qid in sorted(manual):
        task = tasks_by_qid.get(qid)
        if task is None:
            rejected.append({'task': qid, 'problems': ['unknown-qid']})
            continue
        value = normalise_manual(manual[qid], task)
        problems = local_problems(value, min_explanation=50)
        if problems:
            rejected.append({'task': qid, 'problems': problems})
            print('manual-reject', qid, problems, flush=True)
            continue
        if qid in store and not overwrite:
            continue
        store[qid] = value
        added += 1
    write_json(GENERATED, store)
    write_json(WORK / 'manual-rejects.json', rejected)
    written = write_candidates(plan['tasks'], store)
    print(json.dumps({'manualSources': len(manual), 'added': added, 'storeTotal': len(store),
                      'rejected': len(rejected), 'batches': written}, ensure_ascii=False, indent=1))
    return 0


def write_candidates(plan_tasks, store):
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    for path in CANDIDATE_DIR.glob('candidates-dl-*.json'):
        path.unlink()
    chapters = {}
    for task in plan_tasks:
        key = task.get('key') or task.get('qid')
        if key in store:
            chapters.setdefault(task['chapterId'], []).append(store[key])
    written = []
    for chapter_id in sorted(chapters):
        items = sorted(chapters[chapter_id], key=lambda q: q['id'])
        path = CANDIDATE_DIR / ('candidates-dl-' + chapter_id + '.json')
        write_json(path, {'questions': items})
        written.append({'batch': chapter_id, 'questions': len(items), 'file': path.name})
    return written


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', type=int, default=WORKERS)
    parser.add_argument('--batch', type=int, default=BATCH_SIZE)
    parser.add_argument('--only-missing', action='store_true')
    parser.add_argument('--merge-manual', action='store_true')
    parser.add_argument('--overwrite-manual', action='store_true')
    options = parser.parse_args(argv)
    if options.merge_manual or options.overwrite_manual:
        return merge_manual(overwrite=options.overwrite_manual)
    all_tasks = tasks()
    store = load_json(GENERATED) if GENERATED.exists() else {}
    pending = [task for task in all_tasks if task['key'] not in store]
    print('tasks:', len(all_tasks), 'cached:', len(store), 'pending:', len(pending), flush=True)
    batches = [pending[i:i + options.batch] for i in range(0, len(pending), options.batch)]
    rejected = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=options.workers) as pool:
        futures = {pool.submit(generate, batch): batch for batch in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            try:
                items = future.result()
            except Exception as error:
                print('batch error', batch[0]['key'], type(error).__name__, str(error)[:200], flush=True)
                continue
            by_slot = {str(item.get('slot')): item for item in items if isinstance(item, dict)}
            produced = 0
            for task in batch:
                item = by_slot.get(task['key'])
                if not item:
                    rejected.append({'task': task['key'], 'reason': 'missing-slot'})
                    continue
                value = normalise(item, task)
                problems = local_problems(value)
                if problems:
                    rejected.append({'task': task['key'], 'problems': problems})
                    print('local-reject', task['key'], problems, flush=True)
                    continue
                store[task['key']] = value
                produced += 1
            if produced:
                write_json(GENERATED, store)
            print('batch ok', batch[0]['key'], '->', produced, 'total', len(store), flush=True)
    written = write_candidates(all_tasks, store)
    write_json(__import__('pathlib').Path(__file__).resolve().parents[2] / '.tmp' / 'r4-dl' / 'generated-ids.json',
               sorted(store.keys()))
    print(json.dumps({'generated': len(store), 'batches': written, 'localRejects': len(rejected)},
                     ensure_ascii=False, indent=1))
    write_json(__import__('pathlib').Path(__file__).resolve().parents[2] / '.tmp' / 'r4-dl' / 'gen-local-rejects.json',
               rejected)
    for item in rejected:
        print('REJECT', item)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
