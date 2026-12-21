# -*- coding: utf-8 -*-
"""为数据库课程 150 个命题槽生成原创候选题目（真实 DeepSeek API，小批量 4 题，可续跑）。

- 输入：.tmp/r4-db/plan.json（50 叶 × 3 题：single/fill + multiple/short）与 content-pack.json
- 每题先过本地生产结构检查（backend.xueya.question_audit.structural_check）与题型专项检查，
  只有结构合规的题才写入候选文件，减少审核 token 浪费。
- 输出：
  .tmp/r4-db/generated-questions.json   按 qid 保存的候选题（review.status=candidate_v2）
  .tmp/r4-db/candidates-db-chNN.json    按章分组的审核输入 {"questions": [...]}
  .tmp/r4-db/generated-ids.json         本轮全部新题 id（供 token 归集）
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.ai_content_client import call, parse_json
from backend.xueya.question_audit import structural_check
from scripts.r4.newcourses.db_common import (CANDIDATE_DIR, COURSE_ID, GENERATED, GEN_MODEL,
                                             PLAN_FILE, content_excerpt, load_json, write_json)

BATCH_SIZE = 4
WORKERS = 3
DIFFICULTIES = {'基础', '中等', '较难'}

SYSTEM = (
    '你是数据库系统课程（本科与工程实践方向）的命题专家。命制原创中文题目，禁止复制教材、课件、'
    '习题或官方文档原文；每题只有一个确定答案，不得出现“可能/取决于/视情况/若题目未说明”这类多解表述。只输出 JSON。'
)

TYPE_RULES = {
    'single': ('单选题：options 数组恰好 4 项，只有一个正确；answer 为正确项下标（0~3 整数）。'
               '四选项长度接近，干扰项基于真实易错点（如把 2PL 与严格 2PL 混淆、把 BCNF 当 3NF 的充分条件等），'
               '不得出现“以上都对/以上都不对”。'),
    'multiple': ('多选题：options 数组恰好 4 项，其中恰有 2~3 项正确；answer 为升序下标数组。'
                 '每个选项都是独立可判定的陈述，不得使用“A 和 B 都正确”这类组合项，也不得使用“以上都对”。'),
    'fill': ('填空题：题干中必须且只能出现一处连续下划线 ____；answer 为字符串数组，列出 1~3 个等价可接受写法'
             '（如中英文术语、常见缩写、数值+单位两种写法），答案必须是简短术语或数值，不得是长句；'
             '不得出现两个空。'),
    'short': ('简答/计算/综合分析题：题干给出完整已知条件与 2~3 个小问，用 parts 数组表示；'
              '每个小问必须有 id（p1/p2/p3）、label（小问文字）、points（正整数，各小问分值之和为 10）、'
              'reference（可复核的详细参考答案与推导/计算步骤，>=60 字）。'),
}

SCHEMA = (
    '输出 JSON：{"questions":[{"slot":"t1","type":"single|multiple|fill|short","prompt":"题干",'
    '"options":["..."],"answer":0或[0,2],"parts":[{"id":"p1","label":"...","points":5,"reference":"..."}],'
    '"explanation":"完整解析（>=80字：为什么对、为什么错/分步计算，并明确写出正确答案）","difficulty":"基础|中等|较难"}]}。'
    'options 仅单选/多选用；parts 仅综合题用，其余类型不带 parts。'
)

USER_TEMPLATE = (
    '请按下列 {count} 个命题任务，各命制 1 道原创题。题目面向数据库系统课程练习，'
    '难度与知识点匹配；题干完整自足（不依赖图/表/外部数据）；涉及数值、范式、调度、日志等必须能用题面数据复核。\n\n'
    '题型要求：\n{rules}\n\n'
    '通用要求：\n'
    '1. explanation 必须实质解释正确项与干扰项，不得出现“选项中没有正确答案”“修正题意”“无法确定”等未落实修改的表述。\n'
    '2. 题干不得内嵌 A./B. 选项，不得泄露答案；不得使用“下列说法错误的是”除非明确只有一项错误。\n'
    '3. 同一节点的 2~3 道题要从不同角度覆盖（概念辨析/机制推导/场景应用），不得模板换数字近重复；'
    '不同节点的题也不得套用同一句式模板。\n'
    '4. 内容依据给你的知识点摘要进行原创命题；reference_only 来源只可转述概念，不得照抄原文。\n'
    '5. 不使用 code 题型；SQL 相关只能以文字/选项描述，不要求写出完整可执行代码。\n\n'
    '命题任务（JSON）：\n{tasks}\n\n' + SCHEMA
)


def tasks():
    plan = load_json(PLAN_FILE)
    pack = load_json(WORK / 'content-pack.json') if (WORK := Path(__file__).resolve().parents[3] / '.tmp' / 'r4-db') else {}
    pack = load_json(Path(__file__).resolve().parents[3] / '.tmp' / 'r4-db' / 'content-pack.json')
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
                         if item['qid'] in store][:4],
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
    record = call('r4db:qgen:' + batch[0]['key'], messages, model=GEN_MODEL,
                  max_tokens=10192, temperature=0.45, thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    return value.get('questions') or []


def blank_count(prompt):
    return len(re.findall(r'_{3,}', prompt or ''))


def local_problems(question):
    check = structural_check(question)
    problems = list(check.errors)
    qtype = question.get('type')
    prompt = question.get('prompt') or ''
    options = question.get('options') or []
    explanation = question.get('explanation') or ''
    if len(prompt) < 20:
        problems.append('prompt-short')
    if any('以上都' in str(option) for option in options):
        problems.append('option-above-all')
    if qtype == 'fill':
        if blank_count(prompt) != 1:
            problems.append('fill-blank-count:' + str(blank_count(prompt)))
        answer = question.get('answer')
        values = answer if isinstance(answer, list) else [answer]
        if not values:
            problems.append('fill-no-answer')
        for value in values:
            if not str(value or '').strip() or len(str(value)) > 30:
                problems.append('fill-answer-bad')
        if len(values) > 4:
            problems.append('fill-answer-too-many')
    if qtype == 'single':
        if isinstance(question.get('answer'), int) and not (0 <= question['answer'] <= 3):
            problems.append('single-answer-range')
    if qtype == 'multiple':
        answer = question.get('answer')
        if not isinstance(answer, list) or not (2 <= len(answer) <= 3):
            problems.append('multiple-answer-count')
    if qtype == 'short':
        parts = question.get('parts') or []
        if not (2 <= len(parts) <= 3):
            problems.append('short-parts-count')
        else:
            total = 0
            for part in parts:
                if not str(part.get('label') or '').strip():
                    problems.append('short-part-label')
                if not str(part.get('reference') or '').strip() or len(str(part.get('reference'))) < 40:
                    problems.append('short-part-reference')
                total += part.get('points') or 0
            if total != 10:
                problems.append('short-points:' + str(total))
    if len(explanation) < 60:
        problems.append('explanation-short')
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


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', type=int, default=WORKERS)
    parser.add_argument('--batch', type=int, default=BATCH_SIZE)
    options = parser.parse_args(argv)
    all_tasks = tasks()
    store = load_json(GENERATED) if GENERATED.exists() else {}
    skipped = set()
    for extra_path in (Path(__file__).resolve().parents[3] / '.tmp' / 'r4-db' / 'offline-questions.json',
                       Path(__file__).resolve().parents[3] / '.tmp' / 'r4-db' / 'repairs.json'):
        if extra_path.exists():
            skipped.update(load_json(extra_path).keys())
    pending = [task for task in all_tasks if task['key'] not in store and task['key'] not in skipped]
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
    # 按章输出审核候选文件
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    for path in CANDIDATE_DIR.glob('candidates-*.json'):
        path.unlink()
    chapters = {}
    for task in all_tasks:
        if task['key'] in store:
            chapters.setdefault(task['chapterId'], []).append(store[task['key']])
    written = []
    for chapter_id in sorted(chapters):
        items = sorted(chapters[chapter_id], key=lambda q: q['id'])
        path = CANDIDATE_DIR / ('candidates-' + chapter_id.replace('db-', '') + '.json')
        write_json(path, {'questions': items})
        written.append({'batch': chapter_id, 'questions': len(items), 'file': str(path)})
    write_json(Path(__file__).resolve().parents[3] / '.tmp' / 'r4-db' / 'generated-ids.json',
               sorted(store.keys()))
    print(json.dumps({'generated': len(store), 'batches': written, 'localRejects': len(rejected)},
                     ensure_ascii=False, indent=1))
    for item in rejected:
        print('REJECT', item)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
