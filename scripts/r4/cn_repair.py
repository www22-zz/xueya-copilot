"""Merge v2 audit reports and repair rejected R4 CN questions, then re-audit.

Rounds (each is a real API call batch of <=3 questions):
  repair-r1: every rejected model-generated question gets one corrective rewrite based on
             the recorded failureReasons / independent solve / semantic issues.
  repair-r2: any still-rejected question is repaired once more.
Only questions whose body actually changed are re-audited; legacy R1 questions are never
touched. Final merged report (latest record per id) is
backend/xueya/data/redesign/audit/audit-v2-cn-r4-final.json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import structural_check
from scripts.ai_content_client import call, load_env, parse_json
from scripts.r4.cn_common import AUDIT_DIR, ROOT, WORK, load_json, write_json

PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')
REPAIRS = WORK / 'repairs.json'
CANDIDATE = WORK / 'course-candidate.json'
BASE_REPORTS = ['audit-v2-cn-r4-batch-*.json', 'audit-v2-cn-r4-authored.json',
                'audit-v2-cn-r4-repair-r*.json', 'audit-v2-cn-r4-supplement*.json',
                'audit-v2-cn-r4-authsupp-*.json']

SYSTEM = ('你是 408 考研计算机网络审校专家。下面给出被 v2 审核拒绝的题目及拒绝原因。'
          '请按拒绝原因实质修改题目（可改题干、选项、答案、解析、小问参考答案），保证只有一个确定答案、'
          '题干自足、解析与答案一致；不得复制教材或真题原文。只输出 JSON。')

PROMPT = ('请逐题修复下列被拒题目。修复要求：\n'
          '1. 单选必须 4 个不重复选项、answer 为唯一正确下标；多选 4 个选项、answer 为升序下标数组；'
          '填空题干必须恰好一个 ____（若原题有多个空，必须合并为一个空），answer 为字符串数组，'
          '包含所有等价可接受写法（纯数值+带单位，如 ["0.184","0.184帧/时隙"]）；'
          '数值计算题若存在取整/近似，必须在题干中写明约定（如“按 log2(1001)≈9.97 计算，保留三位小数”），'
          '不要在答案里同时保留近似值和精确值两种可能；'
          '综合题保留 2~3 个小问（parts: id/label/points/reference，分值和为 10）。\n'
          '2. 若拒绝原因是独立求解不一致，请以可复核推导为准修正答案或解析；若原因是歧义，'
          '请在题干中补齐约定条件；若原因是解释与答案不一致，请重写解析。\n'
          '3. explanation 至少 80 字并写明正确答案与关键推导；禁止“无法确定/选项中没有正确答案”等表述。\n'
          '4. 保持每题的 slot 与 type 不变。\n\n'
          '待修题目：\n{items}\n\n'
          '输出 {"questions":[{"slot":"q1","type":"single","prompt":"...","options":["..."],"answer":0,'
          '"parts":[{"id":"p1","label":"...","points":5,"reference":"..."}],'
          '"explanation":"...","difficulty":"基础|中等|较难"}]}')


def report_paths():
    paths = []
    for pattern in BASE_REPORTS:
        paths.extend(sorted(AUDIT_DIR.glob(pattern)))
    return paths


def merge():
    records = {}
    sources = []
    for path in report_paths():
        payload = load_json(path)
        sources.append({'report': path.name, 'total': payload.get('total')})
        for record in payload.get('questions') or []:
            records[record['id']] = record
    payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
               'model': 'mimo-v2.6-pro',
               'generatedAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z'),
               'total': len(records),
               'approved': sum(1 for record in records.values() if record.get('verdict') == 'approved'),
               'rejected': sum(1 for record in records.values() if record.get('verdict') != 'approved'),
               'reports': sources, 'questions': sorted(records.values(), key=lambda record: record['id'])}
    write_json(AUDIT_DIR / 'audit-v2-cn-r4-final.json', payload)
    return payload


def rejected_records(payload):
    return [record for record in payload.get('questions') or []
            if record.get('verdict') != 'approved' and record.get('type') != 'legacy']


def repair_batch(batch):
    pack = load_json(WORK / 'content-pack.json') if (WORK / 'content-pack.json').exists() else {}
    items = []
    for index, record in enumerate(batch, start=1):
        question = record['_question']
        node_id = (question.get('nodeIds') or [''])[0]
        content = pack.get(node_id) or {}
        items.append(json.dumps({'slot': 'q' + str(index), 'id': question['id'], 'type': question['type'],
                                 'node': node_id,
                                 'knowledge': (content.get('contentL2') or content.get('contentL1') or '')[:400],
                                 'prompt': question['prompt'], 'options': question.get('options'),
                                 'answer': question.get('answer'), 'parts': question.get('parts'),
                                 'explanation': question.get('explanation'),
                                 'failureReasons': record.get('failureReasons'),
                                 'independent': (record.get('independent') or {}).get('result'),
                                 'semanticIssues': ((record.get('semantic') or {}).get('result') or {}).get('issues')},
                                ensure_ascii=False))
    messages = [{'role': 'system', 'content': SYSTEM},
                {'role': 'user', 'content': PROMPT.replace('{items}', '\n'.join(items))}]
    record = call('r4cn:qrepair:' + batch[0]['id'], messages, model=load_env()[2],
                  max_tokens=8192, temperature=0.2, thinking={'type': 'disabled'}, timeout=240)
    value = parse_json(record['content'])
    return value.get('questions') or []


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--round', type=int, default=1)
    parser.add_argument('--merge-only', action='store_true')
    parser.add_argument('--audit', action='store_true', help='run the v2 audit on the repair file')
    options = parser.parse_args(argv)
    if options.merge_only:
        payload = merge()
        print(json.dumps({'merged': payload['total'], 'approved': payload['approved'],
                          'rejected': payload['rejected']}, ensure_ascii=False))
        return 0
    payload = merge()
    candidate = load_json(CANDIDATE)
    by_id = {question['id']: question for question in candidate.get('questions') or []}
    authored_ids = {question['id'] for question in (load_json(WORK / 'authored-questions.json').get('questions') or [])}
    import re as _re
    legacy = _re.compile(r'cn-c[0-9]{2}-n[0-9]-q[0-9]+')
    rejected = [record for record in payload.get('questions') or [] if record.get('verdict') != 'approved']
    rejected = [record for record in rejected
                if record['id'] in by_id and record['id'] not in authored_ids
                and not legacy.fullmatch(record['id'])]
    print('rejected model questions:', len(rejected), flush=True)
    batches = [rejected[index:index + 3] for index in range(0, len(rejected), 3)]
    repairs = load_json(REPAIRS) if REPAIRS.exists() else {}
    produced = 0
    import concurrent.futures

    def work(batch):
        for record in batch:
            record['_question'] = by_id[record['id']]
        return batch, repair_batch(batch)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(work, batch) for batch in batches]
        for future in concurrent.futures.as_completed(futures):
            try:
                batch, items = future.result()
            except Exception as error:
                print('repair batch error', type(error).__name__, str(error)[:200], flush=True)
                continue
            by_slot = {item.get('slot'): item for item in items if isinstance(item, dict)}
            for index, record in enumerate(batch, start=1):
                item = by_slot.get('q' + str(index))
                if not item:
                    continue
                question = dict(by_id[record['id']])
                for key in ('type', 'prompt', 'options', 'answer', 'explanation', 'difficulty'):
                    if key in item and item[key] is not None:
                        question[key] = item[key]
                if question['type'] == 'short':
                    parts = item.get('parts')
                    if isinstance(parts, list) and parts:
                        question['parts'] = parts
                check = structural_check(question)
                if not check.ok:
                    print('repair local-reject', record['id'], check.errors, flush=True)
                    continue
                repairs[record['id']] = question
                produced += 1
            write_json(REPAIRS, repairs)
            print('repair batch ok ->', produced, 'total repairs', len(repairs), flush=True)
    questions = list(repairs.values())
    chunk_files = []
    for index in range(0, len(questions), 6):
        path = WORK / 'batches' / ('repair-r%d-%02d.json' % (options.round, index // 6 + 1))
        write_json(path, {'questions': questions[index:index + 6]})
        chunk_files.append(path)
    print('repairs written:', len(questions), 'chunks:', len(chunk_files), flush=True)
    if options.audit:
        import concurrent.futures

        def audit_chunk(path):
            out = AUDIT_DIR / ('audit-v2-cn-r4-repair-r%d-%02d.json' % (options.round, chunk_files.index(path) + 1))
            result = subprocess.run([PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(path),
                                     '--batch-size', '2', '--workers', '2', '--out', str(out)],
                                    cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=5400)
            return path.name, result.returncode, result.stdout[-600:], result.stderr[-600:]

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for name, code, stdout, stderr in pool.map(audit_chunk, chunk_files):
                print(name, 'exit', code, stdout.strip().splitlines()[-1] if stdout.strip() else '', flush=True)
                if code != 0:
                    print(stderr, flush=True)
        merged = merge()
        print(json.dumps({'approved': merged['approved'], 'rejected': merged['rejected']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
