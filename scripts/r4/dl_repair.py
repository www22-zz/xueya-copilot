# -*- coding: utf-8 -*-
"""按审核失败原因修题并输出修复批次（只含失败 id，重审时也只审这些题）。

流程：读取失败批次报告 -> 对每道 rejected 题带 failureReasons/独立解题结果让模型重写
-> 本地结构检查 -> 写入 .tmp/r4-dl/repairs.json 覆盖表与 repairs/repair-r<round>-audit-*.json
（后者为定向重审输入，仅包含失败 id）。题目 id/type/nodeIds 保持不变；prompt/options/parts
必须实质改动以触发新的独立求解。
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
from scripts.r4.dl_common import (GEN_MODEL, GENERATED, PLAN_FILE, REPAIR_DIR, WORK,
                                  load_json, write_json)

BATCH_SIZE = 3
WORKERS = 2
DIFFICULTIES = {'基础', '中等', '较难'}

SYSTEM = (
    '你是深度学习课程命题修题专家。根据审核失败原因重写题目，保证题目原创、唯一确定、'
    '条件完整、答案可复核；不得保留任何“可能/取决于/视情况”表述；实践题限定 CPU/小数据/分钟级，'
    '不得编造 GPU 结果、准确率或时长。只输出 JSON。'
)

TYPE_RULES = {
    'single': '单选题：options 恰好 4 项，answer 为 0~3 整数；正确项与干扰项都要明确可判。',
    'multiple': '多选题：options 恰好 4 项，恰有 2 项正确；answer 为升序下标数组；不得用“以上都对”。',
    'fill': '填空题：题干必须且只能有一处 ____；answer 为 1~3 个等价简短写法（术语/缩写/数值+单位）。',
    'short': '简答题：题干 2 个小问；parts 每项含 id/label/points(正整数，合计 10)/reference(>=80字可复核答案)。',
}

USER_TEMPLATE = (
    '下列 {count} 道深度学习课程题在独立审核中未通过。请根据 failureReasons 与独立解题结果逐题重写：\n'
    '1. 保留原题的 slot(id)、题型与知识点；可以整体重写题干、选项、小问与解析，但必须仍然考查同一知识点。\n'
    '2. 必须修正导致失败的根本原因：条件缺失/多解/歧义、选项不唯一、数值约定不清、填空可能有多种写法、'
    '简答小问答案无法独立核对等。即使原题看起来正确，也要实质改写题干或选项使表述更确定（不能不改就重交）。\n'
    '3. explanation 必须实质解释正确答案与全部干扰项（或逐小问推导），>=80 字并明确写出答案。\n'
    '4. 不使用 code 题型；不考版本相关的框架 API 细节；不得出现 GPU/大规模训练/SOTA/准确率提升等表述。\n\n'
    '题型要求：\n{rules}\n\n'
    '待修题目（JSON，含审核失败原因与独立解题结果摘要）：\n{items}\n\n'
    '输出 JSON：{{"questions":[{{"slot":"题目id","type":"...","prompt":"...","options":["..."],'
    '"answer":0或[0,2],"parts":[{{"id":"p1","label":"...","points":5,"reference":"..."}}],'
    '"explanation":"...","difficulty":"基础|中等|较难"}}]}}'
)


def blank_count(prompt):
    return len(re.findall(r'_{3,}', prompt or ''))


def load_rejections(report_paths):
    rejected = {}
    for path in report_paths:
        payload = load_json(path)
        for row in payload.get('questions') or []:
            if row.get('verdict') != 'approved':
                previous = rejected.get(row['id']) or {'reportFiles': []}
                previous['reportFiles'].append(Path(path).name)
                previous['record'] = row
                rejected[row['id']] = previous
    return rejected


def tasks(report_paths):
    plan = {task['qid']: task for task in load_json(PLAN_FILE)['tasks']}
    store = load_json(GENERATED) if GENERATED.exists() else {}
    repairs_path = WORK / 'repairs.json'
    repairs = load_json(repairs_path) if repairs_path.exists() else {}
    rejected = load_rejections(report_paths)
    out = []
    for qid in sorted(rejected):
        task = plan.get(qid)
        if not task:
            continue
        current = repairs.get(qid) or store.get(qid)
        if not current:
            continue
        record = rejected[qid]['record']
        independent = (record.get('independent') or {}).get('result') or {}
        out.append({
            'key': qid, 'qid': qid, 'type': task['type'], 'nodeId': task['nodeId'],
            'chapter': task['chapter'], 'title': task['title'], 'summary': task['summary'],
            'current': current,
            'failureReasons': record.get('failureReasons') or [],
            'deterministic': record.get('deterministic'),
            'independentSummary': json.dumps(independent, ensure_ascii=False)[:1400],
            'reportFiles': rejected[qid]['reportFiles'],
        })
    return out


def render(task):
    current = task['current']
    return json.dumps({'slot': task['qid'], 'type': task['type'], 'knowledgeNode': task['title'],
                       'nodeSummary': task['summary'],
                       'currentQuestion': {'prompt': current.get('prompt'), 'options': current.get('options'),
                                           'answer': current.get('answer'), 'parts': current.get('parts'),
                                           'explanation': current.get('explanation')},
                       'failureReasons': task['failureReasons'],
                       'independentResult': task['independentSummary']}, ensure_ascii=False)


def generate(batch):
    rules = '\n'.join('- ' + TYPE_RULES[item['type']] for item in batch)
    prompt = (USER_TEMPLATE.replace('{count}', str(len(batch))).replace('{rules}', rules)
              .replace('{items}', '\n'.join(render(item) for item in batch)))
    messages = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt}]
    record = call('r4dl:qrepair:' + batch[0]['key'], messages, model=GEN_MODEL,
                  max_tokens=10192, temperature=0.35, thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    return value.get('questions') or []


def normalise(item, task):
    current = task['current']
    out = {
        'type': task['type'],
        'prompt': str(item.get('prompt') or '').strip(),
        'options': item.get('options'),
        'answer': item.get('answer'),
        'explanation': str(item.get('explanation') or '').strip(),
        'difficulty': item.get('difficulty') if item.get('difficulty') in DIFFICULTIES else '中等',
        'id': task['qid'],
        'nodeIds': current.get('nodeIds') or [task['nodeId']],
        'courseId': current.get('courseId'),
        'sourceType': 'ai_original',
        'licenseStatus': 'original',
        'review': {'status': 'candidate_v2', 'method': 'r4-repaired-awaiting-audit', 'generatorModel': GEN_MODEL},
        'repair': {'round': task.get('round', 0), 'failureReasons': task['failureReasons'][:4],
                   'reports': task['reportFiles']},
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


def local_problems(question, task):
    check = structural_check(question)
    problems = list(check.errors)
    qtype = question['type']
    prompt = question.get('prompt') or ''
    options = question.get('options') or []
    explanation = question.get('explanation') or ''
    if qtype == 'fill':
        if blank_count(prompt) != 1:
            problems.append('fill-blank-count:' + str(blank_count(prompt)))
        answer = question.get('answer')
        values = answer if isinstance(answer, list) else [answer]
        for value in values:
            if not str(value or '').strip() or len(str(value)) > 24:
                problems.append('fill-answer-bad')
        if len(values) > 4:
            problems.append('fill-answer-too-many')
    if qtype == 'multiple':
        answer = question.get('answer')
        if not isinstance(answer, list) or not (2 <= len(answer) <= 3):
            problems.append('multiple-answer-count')
        if isinstance(answer, list) and answer != sorted(answer):
            problems.append('multiple-answer-order')
    if qtype == 'short':
        parts = question.get('parts') or []
        if not (2 <= len(parts) <= 3):
            problems.append('short-parts-count')
        total = sum(part.get('points') or 0 for part in parts)
        if total != 10:
            problems.append('short-points:' + str(total))
        for part in parts:
            if len(str(part.get('reference') or '')) < 60:
                problems.append('short-part-reference')
    if len(explanation) < 80:
        problems.append('explanation-short')
    if any('以上都' in str(option) for option in options):
        problems.append('option-above-all')
    if prompt and prompt == (task['current'].get('prompt') or ''):
        problems.append('prompt-unchanged')
    return sorted(set(problems))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', action='append', default=[], help='失败批次审核报告，可多次；缺省读取全部 audit-v2-dl-r4-*.json')
    parser.add_argument('--round', type=int, default=1)
    parser.add_argument('--workers', type=int, default=WORKERS)
    parser.add_argument('--batch', type=int, default=BATCH_SIZE)
    parser.add_argument('--only', default='', help='逗号分隔的待修 id')
    options = parser.parse_args(argv)
    if options.report:
        report_paths = [Path(item) for item in options.report]
    else:
        report_paths = sorted((Path(__file__).resolve().parents[2] / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit').glob('audit-v2-dl-r4-*.json'))
    pending = tasks(report_paths)
    only = [x.strip() for x in options.only.split(',') if x.strip()]
    if only:
        pending = [task for task in pending if task['qid'] in set(only)]
    for task in pending:
        task['round'] = options.round
    print('failed ids:', len(pending), flush=True)
    if not pending:
        return 0
    batches = [pending[i:i + options.batch] for i in range(0, len(pending), options.batch)]
    repairs_path = WORK / 'repairs.json'
    repairs = load_json(repairs_path) if repairs_path.exists() else {}
    updated = []
    local_rejected = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=options.workers) as pool:
        futures = {pool.submit(generate, batch): batch for batch in batches}
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            try:
                items = future.result()
            except Exception as error:
                print('repair batch error', batch[0]['key'], type(error).__name__, str(error)[:200], flush=True)
                continue
            by_slot = {str(item.get('slot')): item for item in items if isinstance(item, dict)}
            for task in batch:
                item = by_slot.get(task['qid'])
                if not item:
                    local_rejected.append({'id': task['qid'], 'problems': ['missing-slot']})
                    continue
                value = normalise(item, task)
                problems = local_problems(value, task)
                if problems:
                    local_rejected.append({'id': task['qid'], 'problems': problems})
                    print('local-reject', task['qid'], problems, flush=True)
                    continue
                repairs[task['qid']] = value
                updated.append(value)
                print('repaired', task['qid'], flush=True)
    if updated:
        write_json(repairs_path, repairs)
        REPAIR_DIR.mkdir(parents=True, exist_ok=True)
        written = []
        for index in range(0, len(updated), 4):
            chunk = updated[index:index + 4]
            path = REPAIR_DIR / ('repair-r%d-audit-%02d.json' % (options.round, index // 4 + 1))
            write_json(path, {'questions': chunk})
            written.append({'file': path.name, 'questions': len(chunk)})
        print('repair candidates:', written)
    write_json(WORK / ('repair-r%d-local-rejects.json' % options.round), local_rejected)
    print(json.dumps({'round': options.round, 'failed': len(pending), 'repaired': len(updated),
                      'localRejected': len(local_rejected)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
