"""Generate original R4 exam/course questions for the 10x52 outline nodes.

Small batches (4 questions) through the real DeepSeek API (cache in .tmp/ai-content/cache).
Every generated item is checked locally with the production structural_check before it is
written to a candidates file, so only structurally plausible questions cost audit tokens.
Outputs (resumable):
  .tmp/r4-cn/generated-questions.json   generated items keyed by plan slot
  .tmp/r4-cn/batches/batch-<n>.json     {"questions":[...]} ready for
                                        scripts.audit_questions_v2 --source custom
"""
from __future__ import annotations

import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.cn_common import WORK, current_course, load_json, outline_nodes, write_json
from backend.xueya.question_audit import structural_check

PACK = WORK / 'content-pack.json'
PLAN = WORK / 'plan.json'
STORE = WORK / 'generated-questions.json'
BATCH_DIR = WORK / 'batches'
BATCH_SIZE = 6

SYSTEM = (
    '你是 408 考研计算机网络命题专家。命制原创中文题目，禁止复制教材、课件、真题原文；'
    '每题只有一个确定答案，不得出现“可能/取决于/若题目未说明”这类多解表述。只输出 JSON。'
)

TYPE_RULES = {
    'single': ('单选题：4 个选项（options 数组，恰好 4 项），只有一个正确；answer 为正确选项下标（0~3 的整数）。'
               '四个选项表述长度接近，干扰项要基于真实易错点，不得出现“以上都对/以上都不对”。'),
    'multiple': ('多选题：4 个选项（options 数组，恰好 4 项），其中恰有 2~3 项正确；answer 为升序下标数组。'
                 '各选项必须是独立可判定的陈述，不得使用“A和B都正确”这类组合选项。'),
    'fill': ('填空题：题干中必须且只能出现一处连续下划线 ____（4 个下划线）；answer 为字符串数组，'
             '列出 1~3 个等价可接受写法（纯数值答案同时给出“数值”和“数值+单位”两种写法，如 ["28.32","28.32ms"]）。'
             '答案必须是简短数值或术语，不得是长句。'),
    'short': ('简答/计算综合题：题干给出完整已知条件，包含 2~3 个小问，用 parts 数组表示；'
              '每个小问必须有 id（p1/p2/p3）、label（小问文字）、points（正整数，各小问分值之和为 10）、'
              'reference（可复核的详细参考答案与计算步骤）。'),
}

SCHEMA = (
    '输出 JSON 形如：{"questions":[{"slot":"t1","type":"single|multiple|fill|short",'
    '"prompt":"题干","options":["..."],"answer":0,"parts":[{"id":"p1","label":"...","points":5,"reference":"..."}],'
    '"explanation":"完整解析（>=80字，含推导/计算过程，并明确写出正确答案）","difficulty":"基础|中等|较难"}]}。'
    'options 仅单选/多选用；parts 仅综合题用，其余类型不带 parts 或为 null。'
)

USER_TEMPLATE = (
    '请按下列 {count} 个命题任务，各命制 1 道原创题。题目面向 408 考研计算机网络课程练习，'
    '难度与知识点匹配，题干完整自足（不依赖图/表），数值计算必须能用题面数据复核。\n\n'
    '题型要求：\n{rules}\n\n'
    '通用要求：\n'
    '1. 每题 explanation 必须写出为什么正确/错误，计算题给出分步数值；不得出现“选项中没有正确答案”'
    '“修正题意”“无法确定”等未落实修改的表述。\n'
    '2. 题干不得内嵌 A./B. 选项，不得泄露答案；不得使用“下列说法错误的是”这类容易产生歧义的表述时'
    '须明确只有一项错误。\n'
    '3. 单选题实现类/协议类题目要有具体场景或数值；避免纯记忆题扎堆。\n'
    '4. 同一节点的题不得与已有题近重复。\n\n'
    '命题任务：\n{tasks}\n\n' + SCHEMA
)


def build_tasks():
    plan = load_json(PLAN)
    pack = load_json(PACK)
    nodes = {node['id']: (chapter, node) for chapter, node in outline_nodes()}
    course = current_course()
    legacy_by_node = {}
    for question in course.get('questions') or []:
        if (question.get('review') or {}).get('status') != 'approved_v2':
            continue
        for node_id in question.get('nodeIds') or []:
            legacy_by_node.setdefault(node_id, []).append(question['prompt'][:70])
    tasks = []
    slots = {}
    for item in plan['tasks']:
        if item['authored']:
            continue
        key = item['nodeId'] + '#' + str(len(slots.get(item['nodeId'], []))) + '#' + item['type']
        slots.setdefault(item['nodeId'], []).append(key)
        chapter, node = nodes[item['nodeId']]
        content = pack.get(item['nodeId']) or {}
        tasks.append({'key': key, 'nodeId': item['nodeId'], 'type': item['type'],
                      'title': item['title'], 'chapter': item['chapter'], 'level': item['level'],
                      'kind': item['kind'], 'summary': item['summary'],
                      'excerpt': (content.get('contentL2') or content.get('contentL1') or item['summary'])[:420],
                      'existing': legacy_by_node.get(item['nodeId'], [])[:3]})
    for index, task in enumerate(tasks, start=1):
        task['index'] = index
    return tasks


def render(task):
    return json.dumps({'slot': 't' + str(task['index']), 'type': task['type'], 'node': task['title'],
                       'chapter': task['chapter'], 'summary': task['summary'], 'level': task['level'],
                       'knowledgeExcerpt': task['excerpt'], 'avoidRepeating': task['existing']},
                      ensure_ascii=False)


def generate(batch):
    rules = '\n'.join('- ' + TYPE_RULES[item['type']] for item in batch)
    prompt = (USER_TEMPLATE.replace('{count}', str(len(batch))).replace('{rules}', rules)
              .replace('{tasks}', '\n'.join(render(item) for item in batch)))
    messages = [{'role': 'system', 'content': SYSTEM},
                {'role': 'user', 'content': prompt}]
    record = call('r4cn:qgen:' + batch[0]['key'], messages, model=load_env()[2],
                  max_tokens=10192, temperature=0.45, thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    return value.get('questions') or []


def normalise(item, task):
    out = {'type': item.get('type') or task['type'], 'prompt': item.get('prompt') or '',
           'options': item.get('options'), 'answer': item.get('answer'),
           'explanation': item.get('explanation') or '', 'difficulty': item.get('difficulty') or '中等',
           'nodeIds': [task['nodeId']], 'courseId': 'course-computer-network',
           'sourceType': 'ai_original', 'licenseStatus': 'original',
           'review': {'status': 'candidate_v2', 'method': 'r4-generated-awaiting-audit'}}
    if out['type'] == 'short':
        parts = item.get('parts') or []
        cleaned = []
        for part in parts[:4]:
            if not isinstance(part, dict):
                continue
            cleaned.append({'id': str(part.get('id') or ('p' + str(len(cleaned) + 1))),
                            'label': str(part.get('label') or ''),
                            'points': part.get('points') if isinstance(part.get('points'), (int, float)) else 5,
                            'reference': str(part.get('reference') or '')})
        out['parts'] = cleaned
    else:
        out['parts'] = None
    return out


def main():
    tasks = build_tasks()
    store = load_json(STORE) if STORE.exists() else {}
    pending = [task for task in tasks if task['key'] not in store]
    print('tasks:', len(tasks), 'cached:', len(store), 'pending:', len(pending), flush=True)
    batches = [pending[i:i + BATCH_SIZE] for i in range(0, len(pending), BATCH_SIZE)]
    rejected_local = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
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
                item = by_slot.get('t' + str(task['index']))
                if not item:
                    continue
                value = normalise(item, task)
                check = structural_check(value)
                if not check.ok:
                    rejected_local.append({'task': task['key'], 'errors': check.errors})
                    print('local-reject', task['key'], check.errors, flush=True)
                    continue
                store[task['key']] = value
                produced += 1
            if produced:
                write_json(STORE, store)
            print('batch ok', batch[0]['key'], '->', produced, 'total', len(store), flush=True)
    # Assign deterministic ids (same resolver as the course build) and write audit batches.
    from scripts.r4.cn_common import AUTHORED_NODE_TYPES, resolve_plan_questions
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    plan = load_json(PLAN)
    authored = load_json(WORK / 'authored-questions.json')['questions'] if (WORK / 'authored-questions.json').exists() else []
    authored_ids = {question.get('id') for question in authored}
    resolved, unresolved_tasks = resolve_plan_questions(plan, list(store.values()), authored)
    ordered = [question for question in resolved if question.get('id') not in authored_ids]
    for path in BATCH_DIR.glob('batch-*.json'):
        path.unlink()
    for index in range(0, len(ordered), BATCH_SIZE):
        chunk = ordered[index:index + BATCH_SIZE]
        write_json(BATCH_DIR / ('batch-%02d.json' % (index // BATCH_SIZE + 1)), {'questions': chunk})
    write_json(WORK / 'new-questions.json', {'questions': ordered})
    print('generated:', len(ordered), 'candidate batches:', (len(ordered) + BATCH_SIZE - 1) // BATCH_SIZE,
          'local rejects:', len(rejected_local), 'unresolved tasks:', unresolved_tasks, flush=True)
    for item in rejected_local:
        print('REJECT', item['task'], item['errors'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
