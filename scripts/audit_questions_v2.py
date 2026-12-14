"""R1 v2 offline audit runner.

For each candidate:
  structural -> deterministic (if parseable) -> independent solve (no answer shown)
  -> semantic/teaching review comparing original answer/explanation with solve.
Only questions passing all applicable checks are marked approved_v2. Results are
checkpointed by content hash, audit rules version and model. No network result is
trusted without the deterministic comparison and the separate review stage.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import re
import time
from pathlib import Path

from scripts.ai_content_client import STRONG_MODEL, call, parse_json
from backend.xueya.question_audit import (
    AUDIT_VERSION, RULES_VERSION, audit_payload, content_hash, deterministic_check,
    independent_answer_matches, structural_check,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'
CACHE = ROOT / '.tmp' / 'qa-audit' / 'cache'
OUT = DATA / 'audit'
MODEL = STRONG_MODEL


def compact_question(q):
    return {'id': q.get('id'), 'type': q.get('type'), 'prompt': q.get('prompt'),
            'options': q.get('options'),
            'parts': [{'id': p.get('id'), 'label': p.get('label'), 'points': p.get('points')} for p in q.get('parts') or []]}


def cache_path(stage, questions, extra=None):
    payload = json.dumps({'stage': stage, 'questions': [compact_question(q) for q in questions],
                          'extra': extra, 'version': AUDIT_VERSION, 'model': MODEL},
                         ensure_ascii=False, sort_keys=True)
    return CACHE / (hashlib.sha256(payload.encode()).hexdigest() + '.json')


def cached_call(stage, questions, prompt_builder, max_tokens=8192, extra=None):
    q = questions[0]
    path = cache_path(stage, questions, extra)
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    messages = prompt_builder(questions)
    record = call('qa2:' + stage + ':' + q.get('id', ''), messages, model=MODEL,
                  max_tokens=max_tokens, temperature=0, thinking={'type': 'disabled'}, timeout=180)
    value = parse_json(record['content'])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'value': value, 'usage': record.get('usage'), 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z')},
                               ensure_ascii=False), encoding='utf-8')
    return {'value': value, 'usage': record.get('usage')}


def solve_batch(batch):
    def builder(items):
        return [
            {'role': 'system', 'content': ('你是严格的 408/计算机课程独立解题与审校专家。不得假设题目给出的答案正确；'
                                           '必须完整推导、计算或逐项论证，检查全部选项/小问，结论必须可复核。'
                                           '若题目条件不足、存在多解或无正确选项，在 ambiguities 中明确说明。只输出 JSON。')},
            {'role': 'user', 'content': ('请独立解答以下题目，不要只给选项下标：'
                                         '单选题给推导、每个选项成立性、最终选项下标；'
                                         '多选题给逐项判断与升序下标数组；填空题必须把答案文本直接写入 finalAnswer'
                                         '（字符串；多个可接受表述用数组），不要填选项下标；'
                                         '综合题逐小问给步骤和结论。输出格式：'
                                         '{"answers":[{"id":"...","derivation":"...",'
                                         '"optionChecks":["A: ..."],"finalAnswer":0,'
                                         '"parts":{"p1":{"steps":"...","answer":"..."}},'
                                         '"unique":true,"ambiguities":[]}]}。题目：' + json.dumps([compact_question(q) for q in items], ensure_ascii=False))},
        ]
    return cached_call('solve', batch, builder, max_tokens=10192)['value']


def review_batch(batch, solved):
    def builder(items):
        full = []
        for q in items:
            full.append({**compact_question(q), 'answer': q.get('answer'), 'explanation': q.get('explanation'),
                         'independent': solved.get(q.get('id'))})
        return [
            {'role': 'system', 'content': ('你是独立审校人。对照题目、全部选项、标准答案、解析和独立解题结果，'
                                           '实质核对推导与数值，不能只看选项下标。检查解析是否与答案一致、'
                                           '是否有未落实的修题提示、干扰项是否合理、知识点是否匹配。'
                                           '若 independent 带有 programVerified=true，表示该题的可计算部分已由可信'
                                           '参数化求解器独立计算（programVerification.computed 为数值基准）；'
                                           '此时不要自行重算或质疑程序算术，重点核对标准答案、解析、参考文本'
                                           '是否与程序结果一致，并判断教学可发布性。只输出 JSON。')},
            {'role': 'user', 'content': ('请逐题判断：independent 与标准答案是否实质一致；解析是否一致；'
                                         '教学上是否可发布。输出 {"reviews":[{"id":"...",'
                                         '"semantic":"consistent|inconsistent|uncertain",'
                                         '"teaching":"pass|fail","finalAnswerMatches":true,'
                                         '"issues":["..."],"correctedAnswer":null}]}。题目：'
                                         + json.dumps(full, ensure_ascii=False))},
        ]
    extra = {q.get('id'): solved.get(q.get('id')) for q in batch}
    return cached_call('review', batch, builder, max_tokens=8192, extra=extra)['value']


def audit_question(q):
    structural = structural_check(q)
    deterministic = deterministic_check(q)
    solved = {}
    reviewed = {}
    if structural.ok and deterministic.get('status') != 'fail':
        # The solve batch is filled by the caller; audit_question is only for standalone checks.
        pass
    return structural, deterministic


def chunked(items, size):
    for index in range(0, len(items), size):
        yield items[index:index + size]


def pre_rejected(q):
    structural = structural_check(q)
    deterministic = deterministic_check(q)
    if structural.ok and deterministic.get('status') != 'fail':
        return None
    return {'id': q.get('id'), 'questionVersion': q.get('version', 1), 'contentHash': content_hash(q),
            'subject': q.get('subject', ''), 'type': q.get('type', ''), 'scene': q.get('scene', ''),
            'structural': structural.as_dict(), 'deterministic': deterministic,
            'independent': {'status': 'skipped', 'reason': 'pre-model structural/deterministic failure'},
            'semantic': {'status': 'skipped', 'reason': 'pre-model structural/deterministic failure'},
            'verdict': 'rejected',
            'failureReasons': ['structural:' + x for x in structural.errors] +
                              (['deterministic:' + str(deterministic.get('reason'))] if deterministic.get('status') == 'fail' else [])}


def program_verification(question):
    """Return program-verified independent evidence for calculable questions.

    For questions carrying a parameterised verification block the audited values
    are computed by trusted code in backend/xueya/exam_verifiers.py.  That program
    result is the independent solve: language models repeatedly mis-executed such
    calculations (hash probes, FIFO simulation, banker matrices), so the second
    model is only asked to review textual consistency and teaching quality.
    """
    deterministic = deterministic_check(question)
    if deterministic.get('status') != 'pass':
        return None
    if not isinstance(question.get('verification'), dict) or not question['verification'].get('checks'):
        return None
    checks = deterministic.get('checks') or []
    if not checks:
        return None
    return {'programVerified': True,
            'note': '由 backend/xueya/exam_verifiers.py 参数化求解器独立计算，computed 为数值基准',
            'checks': checks}


def process_batch(batch):
    rejected = []
    eligible = []
    for q in batch:
        item = pre_rejected(q)
        if item:
            rejected.append(item)
        else:
            eligible.append(q)
    if not eligible:
        return rejected
    solved = {}
    llm_batch = []
    for q in eligible:
        program = program_verification(q)
        if program:
            solved[q.get('id')] = program
        else:
            llm_batch.append(q)
    if llm_batch:
        solved_record = solve_batch(llm_batch)
        solved.update({item.get('id'): item for item in solved_record.get('answers') or []
                       if isinstance(item, dict)})
    review_record = review_batch(eligible, solved)
    reviews = {item.get('id'): item for item in review_record.get('reviews') or [] if isinstance(item, dict)}
    output = list(rejected)
    for q in eligible:
        structural = structural_check(q)
        deterministic = deterministic_check(q)
        independent = solved.get(q.get('id'))
        independent_status = 'ok'; independent_reason = ''
        if not isinstance(independent, dict):
            independent_status, independent_reason = 'missing', 'independent solve missing'
        elif independent.get('programVerified'):
            independent_status, independent_reason = 'ok', ''
        elif independent.get('unique') is False or (independent.get('ambiguities') or []):
            independent_status, independent_reason = 'ambiguous', '; '.join(str(x) for x in (independent.get('ambiguities') or []))[:300]
        elif not independent_answer_matches(q, independent):
            independent_status, independent_reason = 'mismatch', '独立求解与标准答案不一致'
        sem = reviews.get(q.get('id'))
        semantic_status, semantic_reason = 'missing', 'semantic review missing'
        if isinstance(sem, dict):
            if sem.get('semantic') == 'consistent' and sem.get('teaching') == 'pass' and sem.get('finalAnswerMatches') is True:
                semantic_status = 'ok'
            else:
                semantic_status = 'fail'
                semantic_reason = '; '.join(str(x) for x in (sem.get('issues') or []))[:300] or 'semantic review failed'
        independent_obj = {'status': independent_status, 'reason': independent_reason, 'result': independent}
        semantic_obj = {'status': semantic_status, 'reason': semantic_reason, 'result': sem}
        record = audit_payload(q, structural, deterministic, independent_obj, semantic_obj, MODEL)
        output.append({'id': q.get('id'), 'questionVersion': q.get('version', 1), 'contentHash': record['contentHash'],
                       'subject': q.get('subject', ''), 'type': q.get('type', ''), 'scene': q.get('scene', ''),
                       'structural': structural.as_dict(), 'deterministic': deterministic,
                       'independent': independent_obj, 'semantic': semantic_obj,
                       'verdict': record['verdict'], 'failureReasons': record['failureReasons']})
    return output


def run(items, *, batch_size=4, limit=0, ids=None, workers=1, out=None):
    OUT.mkdir(parents=True, exist_ok=True)
    selected = items
    if ids:
        wanted = set(ids)
        selected = [q for q in selected if q.get('id') in wanted]
    if limit:
        selected = selected[:limit]
    batches = list(chunked(selected, batch_size))
    results = []
    if workers <= 1:
        for batch in batches:
            for result in process_batch(batch):
                results.append(result)
                print(json.dumps({'id': result['id'], 'verdict': result['verdict'],
                                  'reasons': result['failureReasons'][:3]}, ensure_ascii=False), flush=True)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(process_batch, batch) for batch in batches]
            for future in concurrent.futures.as_completed(futures):
                try:
                    for result in future.result():
                        results.append(result)
                        print(json.dumps({'id': result['id'], 'verdict': result['verdict'],
                                          'reasons': result['failureReasons'][:3]}, ensure_ascii=False), flush=True)
                except Exception as error:
                    print(json.dumps({'batchError': type(error).__name__ + ':' + str(error)[:300]}, ensure_ascii=False), flush=True)
    report = {'auditVersion': AUDIT_VERSION, 'rulesVersion': RULES_VERSION, 'model': MODEL,
              'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'total': len(results), 'approved': sum(1 for r in results if r['verdict'] == 'approved'),
              'rejected': sum(1 for r in results if r['verdict'] != 'approved'), 'questions': results}
    if out:
        # Parallel content agents must not race on the shared latest report.
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
    else:
        target = OUT / ('audit-v2-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
        # Stable latest path for the single-audit workflow.
        (OUT / 'audit-v2-latest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(target), 'total': report['total'], 'approved': report['approved'],
                      'rejected': report['rejected']}, ensure_ascii=False))


def load_bank():
    return json.loads((DATA / 'exam408-generated.json').read_text(encoding='utf-8'))['questions']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='exam408', choices=['exam408', 'ai-exam', 'courses', 'custom'])
    parser.add_argument('--file', default='')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--batch-size', type=int, default=4)
    parser.add_argument('--ids', default='')
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--out', default='', help='explicit report path; skips the shared audit-v2-latest.json write')
    options = parser.parse_args(argv)
    if options.source == 'custom':
        payload = json.loads(Path(options.file).read_text(encoding='utf-8'))
        items = payload.get('questions') or []
    elif options.source == 'exam408':
        items = load_bank()
    elif options.source == 'ai-exam':
        files = sorted((DATA / 'ai-exams').glob('*.json'))
        payload = json.loads(files[-1].read_text(encoding='utf-8')) if files else {'questions': []}
        items = []
        for index, question in enumerate(payload.get('questions') or [], start=1):
            question = dict(question)
            question['id'] = payload.get('id', 'ai-exam') + ':' + str(index)
            question['version'] = 1
            question.setdefault('scene', 'exam408')
            items.append(question)
    else:
        items = []
        for path in sorted((DATA / 'courses').glob('*.json')):
            items.extend(json.loads(path.read_text(encoding='utf-8')).get('questions') or [])
    run(items, batch_size=options.batch_size, limit=options.limit,
        ids=[x.strip() for x in options.ids.split(',') if x.strip()],
        workers=options.workers, out=options.out or None)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
