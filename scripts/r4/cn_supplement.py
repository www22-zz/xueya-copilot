"""Generate supplemental questions for leaf nodes still below 3 approved (or single-typed).

Runs after the v2 audit + repair rounds. Uses the same real DeepSeek API and the same
structural precheck; outputs .tmp/r4-cn/supplement-questions.json (ids continue the
nodeId-q<index> sequence) and audit chunks audit-v2-cn-r4-supplement-<n>.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import structural_check
from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.cn_common import (AUDIT_DIR, COURSE_FILE, LEGACY_NODE_MAP, ROOT, WORK,
                                  load_json, outline_nodes, write_json)

PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')
SUPPLEMENT = WORK / 'supplement-questions.json'
SYSTEM = ('你是 408 考研计算机网络命题专家。命制原创中文题目，禁止复制教材课件真题原文；'
          '每题只有一个确定答案，不得出现“可能/取决于”多解表述。只输出 JSON。')
TYPES = {
    'single': '单选题：4 个不重复选项，answer 为正确下标（0-3）；干扰项基于真实易错点。',
    'fill': '填空题：题干恰好一处 ____；answer 为字符串数组，含纯数值与带单位等价写法，'
            '计算题在题干写明取整/近似约定；答案简短（数值或术语）。',
    'multiple': '多选题：4 个选项、恰 2~3 项正确，answer 为升序下标数组；选项互相独立。',
}
PROMPT = ('请为下列 {count} 个知识点各补 1 道题（题型已指定）。题干自足、可复核；'
          'explanation 至少 80 字并写明正确答案与关键推导，禁止“无法确定/选项中没有正确答案”。\n'
          '输出 {"questions":[{"slot":"t1","type":"...","prompt":"...","options":["..."],"answer":0,'
          '"parts":null,"explanation":"...","difficulty":"基础|中等|较难"}]}。\n\n任务：\n{tasks}')


def load_state():
    candidate = load_json(WORK / 'course-candidate.json')
    report = load_json(AUDIT_DIR / 'audit-v2-cn-r4-final.json')
    by_id = {record['id']: record for record in report.get('questions') or []}
    if (AUDIT_DIR / 'audit-v2-cn-r4-authored.json').exists():
        for record in load_json(AUDIT_DIR / 'audit-v2-cn-r4-authored.json').get('questions') or []:
            by_id[record['id']] = record
    current = load_json(COURSE_FILE)
    per = {}
    for _chapter, node in outline_nodes():
        per[node['id']] = {'title': node['title'], 'approved': 0, 'types': {}}
    for question in current.get('questions') or []:
        if (question.get('review') or {}).get('status') != 'approved_v2':
            continue
        for old in question.get('nodeIds') or []:
            node_id = LEGACY_NODE_MAP.get(old)
            if node_id and node_id in per:
                per[node_id]['approved'] += 1
                per[node_id]['types'][question['type']] = per[node_id]['types'].get(question['type'], 0) + 1
    for question in candidate.get('questions') or []:
        if not question['id'].startswith('cn-c'):
            continue
        node_id = (question.get('nodeIds') or [None])[0]
        if node_id not in per:
            continue
        record = by_id.get(question['id'])
        if record and record.get('verdict') == 'approved':
            per[node_id]['approved'] += 1
            per[node_id]['types'][question['type']] = per[node_id]['types'].get(question['type'], 0) + 1
    for question in (load_json(SUPPLEMENT)['questions'] if SUPPLEMENT.exists() else []):
        node_id = question['nodeIds'][0]
        record = by_id.get(question['id'])
        if record and record.get('verdict') == 'approved':
            per[node_id]['approved'] += 1
            per[node_id]['types'][question['type']] = per[node_id]['types'].get(question['type'], 0) + 1
    return candidate, per


def next_index(candidate, node_id):
    used = []
    for question in candidate.get('questions') or []:
        if (question.get('nodeIds') or [None])[0] != node_id:
            continue
        tail = question['id'].rsplit('-q', 1)[-1]
        if tail.isdigit():
            used.append(int(tail))
    for question in (load_json(SUPPLEMENT)['questions'] if SUPPLEMENT.exists() else []):
        if question['nodeIds'][0] != node_id:
            continue
        tail = question['id'].rsplit('-q', 1)[-1]
        if tail.isdigit():
            used.append(int(tail))
    return (max(used) if used else 0) + 1


def build_tasks():
    candidate, per = load_state()
    pack = load_json(WORK / 'content-pack.json') if (WORK / 'content-pack.json').exists() else {}
    tasks = []
    for node_id, value in per.items():
        need = 3 - value['approved']
        if need > 0:
            types = ['fill', 'single', 'multiple'][:min(need + 1, 3)]
        elif len(value['types']) < 2:
            types = ['fill', 'multiple']
        else:
            continue
        content = pack.get(node_id) or {}
        for index, qtype in enumerate(types):
            tasks.append({'nodeId': node_id, 'type': qtype, 'title': value['title'],
                          'excerpt': (content.get('contentL2') or content.get('contentL1') or '')[:380],
                          'existingTypes': value['types']})
    for index, task in enumerate(tasks, start=1):
        task['index'] = index
        task['id'] = task['nodeId'] + '-q' + str(next_index(candidate, task['nodeId']))
    return candidate, tasks


def generate(batch):
    tasks = '\n'.join(json.dumps({'slot': 't' + str(item['index']), 'type': item['type'], 'node': item['title'],
                                   'knowledge': item['excerpt'], 'alreadyHaveTypes': item['existingTypes']},
                                  ensure_ascii=False) for item in batch)
    rules = '\n'.join('- ' + TYPES[item['type']] for item in batch)
    prompt = PROMPT.replace('{count}', str(len(batch))).replace('{tasks}', tasks) + '\n题型要求：\n' + rules
    record = call('r4cn:qsupp:' + batch[0]['id'], [{'role': 'system', 'content': SYSTEM},
                                                   {'role': 'user', 'content': prompt}],
                  model=load_env()[2], max_tokens=8192, temperature=0.4,
                  thinking={'type': 'disabled'}, timeout=240)
    return parse_json(record['content']).get('questions') or []


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--audit', action='store_true')
    options = parser.parse_args(argv)
    candidate, tasks = build_tasks()
    print('supplement tasks:', len(tasks), flush=True)
    if not tasks:
        print('no supplemental tasks needed')
        return 0
    produced = []
    batches = [tasks[index:index + 3] for index in range(0, len(tasks), 3)]
    existing = load_json(SUPPLEMENT) if SUPPLEMENT.exists() else {'questions': []}
    have = {question['id'] for question in existing['questions']}
    def produce(batch):
        try:
            return batch, generate(batch)
        except Exception as error:
            print('supplement batch error', type(error).__name__, str(error)[:200], flush=True)
            return batch, []

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(produce, batches))
    for batch, items in results:
        by_slot = {str(item.get('slot')): item for item in items if isinstance(item, dict)}
        for task in batch:
            item = by_slot.get('t' + str(task['index']))
            if not item or task['id'] in have:
                continue
            question = {'id': task['id'], 'type': item.get('type') or task['type'],
                        'prompt': item.get('prompt') or '', 'options': item.get('options'),
                        'answer': item.get('answer'), 'parts': None,
                        'explanation': item.get('explanation') or '',
                        'difficulty': item.get('difficulty') or '中等',
                        'nodeIds': [task['nodeId']], 'courseId': 'course-computer-network',
                        'sourceType': 'ai_original', 'licenseStatus': 'original',
                        'review': {'status': 'candidate_v2', 'method': 'r4-supplement-awaiting-audit'}}
            if question['type'] == 'short':
                question['parts'] = item.get('parts')
            check = structural_check(question)
            if not check.ok:
                print('supplement local-reject', task['id'], check.errors, flush=True)
                continue
            existing['questions'].append(question)
            have.add(task['id'])
            produced.append(question)
    write_json(SUPPLEMENT, existing)
    print('supplement generated:', len(produced), 'total', len(existing['questions']), flush=True)
    if options.audit and existing['questions']:
        chunk_files = []
        for index in range(0, len(existing['questions']), 6):
            path = WORK / 'batches' / ('supplement-%02d.json' % (index // 6 + 1))
            write_json(path, {'questions': existing['questions'][index:index + 6]})
            chunk_files.append(path)
        def audit_chunk(pair):
            number, path = pair
            out = AUDIT_DIR / ('audit-v2-cn-r4-supplement-%02d.json' % number)
            result = subprocess.run([PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(path),
                                     '--batch-size', '2', '--workers', '2', '--out', str(out)],
                                    cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=5400)
            return path.name, result.returncode, result.stdout[-400:], result.stderr[-400:]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for name, code, stdout, stderr in pool.map(audit_chunk, list(enumerate(chunk_files, start=1))):
                print(name, 'exit', code, stdout.strip().splitlines()[-1] if stdout.strip() else '', flush=True)
                if code != 0:
                    print(stderr, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
