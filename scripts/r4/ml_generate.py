# -*- coding: utf-8 -*-
"""R4 机器学习课程题目生成脚本（真实 DeepSeek API，分批 3–4 题/次）。

依据课程大纲（10 章 49 节点）、已撰写的 L1/L2 内容与题型计划，逐节点调用
scripts/ai_content_client.py 生成候选题，做结构预校验（与 qa-v2.0 结构检查
对齐）与有限重试（每节点最多 2 次生成），写入 .tmp/r4-ml/gen/<node>.json，
再按章组装 .tmp/r4-ml/candidates-ml-<chapter>.json 供 audit_questions_v2 审核。
不打印、不落盘任何 API 密钥。

用法：
  python -m scripts.r4.ml_generate --chapters c01 --workers 4
  python -m scripts.r4.ml_generate --only ml-c01-n01 --force
  python -m scripts.r4.ml_generate --assemble-only
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.ai_content_client import call, parse_json  # noqa: E402

OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '06-machine-learning.json'
CONTENT = ROOT / 'scripts' / 'r4' / 'ml_content.json'
PLAN = ROOT / 'scripts' / 'r4' / 'ml_plan.json'
WORK = ROOT / '.tmp' / 'r4-ml'
GEN = WORK / 'gen'
FAILED = WORK / 'failed-gen'
GEN_MODEL = 'deepseek-v4.1-flash'

TYPE_LABEL = {'single': '单选题', 'multiple': '多选题', 'fill': '填空题', 'short': '简答/综合题'}
BLOCKED = ('选项中没有正确答案', '无正确选项', '选项设置有误', '题目有误', '修正题意',
           '需重新审视', '最终按', '不能确定', '无法确定', '说法不成立')

TYPE_SPEC = {
    'single': (
        '单选题：恰好 4 个选项，有且仅有一个正确，其余 3 个是常见误解构成的似是而非干扰项；'
        'question 字段为 {"type":"single","prompt":"...","options":["A内容","B内容","C内容","D内容"],"answer":0,"explanation":"...","difficulty":"基础|中等|进阶"}；'
        'answer 为正确选项的 0 基下标（int）。explanation 必须写出推导/判断依据，并明确点出正确选项内容与其它选项错在哪里。'
        '禁止使用“以上都对/以上都不对/以上部分正确”类选项。'),
    'multiple': (
        '多选题：4–5 个选项，恰有 2–3 个正确（不能全对）；'
        'question 字段为 {"type":"multiple","prompt":"...","options":["...","...","...","..."],"answer":[0,2],"explanation":"...","difficulty":"..."}；'
        'answer 为升序正确下标数组。explanation 必须逐项说明每个选项对/错的原因。禁止“以上都对/以上都不对”类选项。'),
    'fill': (
        '填空题：题干中只能有 1 处空格，写成连续的 4 个下划线“____”；答案必须唯一、简短（≤12 个汉字或一个术语/数字），'
        'question 字段为 {"type":"fill","prompt":"...____...","answer":["标准答案","可接受的同义写法"],"explanation":"...","difficulty":"..."}；'
        'answer 为 1–3 个可接受答案组成的数组（无歧义、同义写法），不得包含标点差异以外的不同概念。空格附近必须提供足以唯一确定答案的条件。'),
    'short': (
        '简答/综合题：题干给出 2 个递进小问，写成“（1）...（2）...”；'
        'question 字段为 {"type":"short","prompt":"...（1）...（2）...","answer":"见各小问参考答案。","explanation":"...","difficulty":"...","parts":[{"id":"p1","label":"（1）...","points":3,"reference":"完整参考答案，包含关键步骤/公式/结论"},{"id":"p2","label":"（2）...","points":3,"reference":"..."}]}；'
        '每小问必须有 points（正数）与 reference（≥60 字的完整参考答案，可复核），总分自定。'),
}


def load():
    outline = json.loads(OUTLINE.read_text(encoding='utf-8'))
    content = json.loads(CONTENT.read_text(encoding='utf-8'))
    plan = json.loads(PLAN.read_text(encoding='utf-8'))
    nodes = {}
    chapters = {}
    for chapter in outline['chapters']:
        chapters[chapter['id']] = chapter
        for node in chapter['nodes']:
            nodes[node['id']] = {**node, 'chapterId': chapter['id'], 'chapterTitle': chapter['title'],
                                 'chapterScope': chapter.get('scope', '通用')}
    return outline, content, plan, nodes, chapters


def build_messages(node, body, types, attempt, feedback=None):
    type_lines = '\n'.join('  %d) %s' % (index + 1, TYPE_SPEC[t]) for index, t in enumerate(types))
    example = {'questions': []}
    for index, t in enumerate(types):
        if t == 'single':
            example['questions'].append({'type': 'single', 'prompt': '示例题干', 'options': ['甲', '乙', '丙', '丁'],
                                         'answer': 0, 'explanation': '示例解析', 'difficulty': '基础'})
        elif t == 'multiple':
            example['questions'].append({'type': 'multiple', 'prompt': '示例题干', 'options': ['甲', '乙', '丙', '丁'],
                                         'answer': [0, 2], 'explanation': '示例解析', 'difficulty': '中等'})
        elif t == 'fill':
            example['questions'].append({'type': 'fill', 'prompt': '示例题干____。', 'answer': ['示例答案'],
                                         'explanation': '示例解析', 'difficulty': '基础'})
        else:
            example['questions'].append({'type': 'short', 'prompt': '示例题干（1）...（2）...', 'answer': '见各小问参考答案。',
                                         'explanation': '示例解析', 'difficulty': '中等',
                                         'parts': [{'id': 'p1', 'label': '（1）示例', 'points': 3, 'reference': '示例参考答案'},
                                                   {'id': 'p2', 'label': '（2）示例', 'points': 3, 'reference': '示例参考答案'}]})
    schema = json.dumps(example, ensure_ascii=False)
    system = ('你是学涯平台机器学习课程的资深命题与教学审校专家。你只输出一个 JSON 对象，'
              '不输出任何 JSON 之外的文字、解释或 Markdown 代码围栏。所有题目必须原创，'
              '不得复制或改写任何教材、讲义、课件、习题集的原文；只依据给定的节点教学内容命题。'
              '课程面向计算机/数据科学本科生，范围是通用机器学习与前沿概念，不是 408 考研课程；'
              '不得出现“408”“考研真题”等表述，不得虚构 SOTA 指标、GPU 训练或大规模实验数据，'
              '涉及工具时只写 scikit-learn 在 CPU 小数据上的常规用法。')
    user = ('请为下面这一个知识节点原创 %d 道题（题型顺序与要求见后），题干必须自洽、条件充分、答案唯一可复核。\n\n'
            '【章节】%s %s（scope=%s）\n【节点】%s %s（level=%s，kind=%s）\n【节点摘要】%s\n'
            '【节点教学目标】%s\n【教学内容 L1】%s\n【教学内容 L2】%s\n\n'
            '【本题型要求（严格按顺序生成）】\n%s\n\n'
            '【通用质量要求】\n'
            '1) 每题只有一个明确考点，题干不包含答案提示；不要把选项内容写进题干。\n'
            '2) 解析必须与答案一致，单/多选题解析要点出正确选项并说明干扰项错因；填空题解析说明推理；简答题解析点出关键评分点。\n'
            '3) 数值/公式题必须给出全部必要约定（单位、取整、假设），不得出现“可能/取决于/若…则…”的多分支歧义。\n'
            '4) 题型、选项数量、答案下标必须完全符合要求；选项文本互不重复且各自独立可判。\n'
            '5) 三道题考查不同侧面（概念辨析、原理推导/计算、应用或误区），不要同一模板换数字。\n'
            '6) difficulty 取“基础/中等/进阶”之一，与节点 level 大致匹配。\n\n'
            '【输出 JSON 结构（questions 数组长度必须为 %d，顺序与题型要求一致）】\n%s\n' % (
                len(types), node['chapterTitle'], node['chapterId'], node['chapterScope'], node['title'], node['id'],
                node['level'], node['kind'], node.get('summary', ''), '；'.join(body.get('goals') or []),
                body.get('contentL1', ''), body.get('contentL2', ''), type_lines, len(types), schema))
    if feedback:
        user += '\n【上一次生成未通过结构预校验，必须修正以下问题后重新生成】\n- ' + '\n- '.join(feedback) + '\n'
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def _clean(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def _coerce_index(value, options):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    text = str(value).strip().upper()
    if text in ('A', 'B', 'C', 'D', 'E', 'F'):
        return ord(text) - ord('A')
    options = options or []
    for index, option in enumerate(options):
        if _clean(option) == _clean(value):
            return index
    return value


def normalise_question(raw, expected_type, qid, node_id, default_difficulty):
    """把模型输出归一化为课程题目结构；返回 (question|None, errors)。"""
    errors = []
    if not isinstance(raw, dict):
        return None, ['question-not-object']
    qtype = str(raw.get('type') or '').strip()
    if qtype != expected_type:
        return None, ['type:%s-expected-%s' % (qtype, expected_type)]
    prompt = str(raw.get('prompt') or '').strip()
    explanation = str(raw.get('explanation') or '').strip()
    difficulty = str(raw.get('difficulty') or '').strip() or default_difficulty
    if difficulty not in ('基础', '中等', '进阶'):
        difficulty = default_difficulty
    if len(prompt) < 20:
        errors.append('prompt-too-short(%d)' % len(prompt))
    if len(explanation) < 40:
        errors.append('explanation-too-short(%d)' % len(explanation))
    for marker in BLOCKED:
        if marker in explanation:
            errors.append('explanation-marker:' + marker)
    for banned in ('408', '考研', 'SOTA', 'state-of-the-art', 'GPU 训练', 'GPU训练'):
        if banned in prompt or banned in explanation:
            errors.append('banned-text:' + banned)
    question = {'id': qid, 'type': qtype, 'prompt': prompt, 'explanation': explanation,
                'difficulty': difficulty, 'nodeIds': [node_id],
                'sourceType': 'ai_original', 'licenseStatus': 'original'}
    if qtype in ('single', 'multiple'):
        options = raw.get('options')
        if not isinstance(options, list) or not (2 <= len(options) <= 6):
            return None, errors + ['options-missing']
        options = [_clean(option) for option in options]
        if any(not option for option in options):
            errors.append('empty-option')
        if len(set(options)) != len(options):
            errors.append('duplicate-options')
        if any('以上' in option for option in options):
            errors.append('above-all-option')
        if len(re.findall(r'(?m)^\s*[A-D][.、．]\s*', prompt)) >= 2:
            errors.append('embedded-options-in-prompt')
        if qtype == 'single':
            if len(options) != 4:
                errors.append('single-needs-4-options(%d)' % len(options))
            answer = _coerce_index(raw.get('answer'), options)
            if not isinstance(answer, int) or isinstance(answer, bool) or not (0 <= answer < len(options)):
                errors.append('invalid-single-answer')
                answer = None
            if answer is not None:
                if not re.search(r'答案|故选|正确|应选|[A-DＡ-Ｄ]', explanation):
                    errors.append('explanation-no-answer-marker')
                if len(options[answer]) >= 2 and options[answer] not in explanation and not re.search(r'[A-DＡ-Ｄ]', explanation):
                    errors.append('explanation-missing-correct-option-text')
        else:
            if not (4 <= len(options) <= 6):
                errors.append('multiple-option-count(%d)' % len(options))
            answer = raw.get('answer')
            if isinstance(answer, str):
                parts = [part.strip() for part in re.split(r'[,，、\s]+', answer) if part.strip()]
                answer = [_coerce_index(part, options) for part in parts]
            if isinstance(answer, list):
                answer = sorted({_coerce_index(item, options) for item in answer})
            if not isinstance(answer, list) or not answer:
                errors.append('invalid-multiple-answer')
                answer = None
            elif any(not isinstance(item, int) or isinstance(item, bool) or not (0 <= item < len(options)) for item in answer):
                errors.append('multiple-answer-range')
                answer = None
            elif len(answer) < 2:
                errors.append('multiple-needs-at-least-2-correct')
            elif len(answer) == len(options):
                errors.append('multiple-all-correct')
            if answer is not None and not re.search(r'答案|故选|正确|应选|[A-DＡ-Ｄ]', explanation):
                errors.append('explanation-no-answer-marker')
        question['options'] = options
        question['answer'] = answer
    elif qtype == 'fill':
        blanks = prompt.count('____')
        if blanks != 1:
            errors.append('fill-blank-count(%d)' % blanks)
        if '___' in prompt.replace('____', ''):
            errors.append('fill-blank-malformed')
        answer = raw.get('answer')
        accepted = []
        if isinstance(answer, str):
            accepted = [answer]
        elif isinstance(answer, list):
            accepted = [str(item) for item in answer if str(item).strip()]
        accepted = [re.sub(r'\s+', ' ', item).strip(' 。.,，；;') for item in accepted if item.strip()]
        accepted = list(dict.fromkeys(accepted))
        if not accepted:
            errors.append('invalid-fill-answer')
        if any(len(item) > 20 for item in accepted):
            errors.append('fill-answer-too-long')
        core = accepted[0] if accepted else ''
        if core and core in prompt.replace('____', ''):
            errors.append('fill-answer-leaks-in-prompt')
        question['answer'] = accepted
    elif qtype == 'short':
        parts = raw.get('parts')
        if not isinstance(parts, list) or not (2 <= len(parts) <= 3):
            return None, errors + ['short-parts-count']
        cleaned = []
        total = 0
        for index, part in enumerate(parts):
            if not isinstance(part, dict):
                errors.append('invalid-part')
                continue
            label = str(part.get('label') or '').strip()
            reference = str(part.get('reference') or '').strip()
            points = part.get('points')
            if not label:
                errors.append('part-label-missing')
            if not reference or len(reference) < 40:
                errors.append('part-reference-too-short(%d)' % len(reference))
            if not isinstance(points, (int, float)) or isinstance(points, bool) or points <= 0:
                errors.append('part-points-invalid')
                points = None
            if isinstance(points, (int, float)) and points is not None:
                total += points
            cleaned.append({'id': 'p%d' % (index + 1), 'label': label or ('（%d）' % (index + 1)),
                            'points': points if isinstance(points, (int, float)) and not isinstance(points, bool) else 0,
                            'reference': reference})
        if total <= 0:
            errors.append('parts-points-total-invalid')
        if not re.search(r'[（(]1[）)]', prompt):
            errors.append('short-prompt-numbered-parts')
        if not re.search(r'[（(]2[）)]', prompt):
            errors.append('short-prompt-needs-two-parts')
        question['parts'] = cleaned
        question['answer'] = str(raw.get('answer') or '见各小问参考答案。').strip() or '见各小问参考答案。'
    return (question if not errors else None), errors


def validate_batch(raw_questions, types, node_id, default_difficulty):
    if not isinstance(raw_questions, list) or len(raw_questions) != len(types):
        return None, ['question-count:%s-expected-%d' % (len(raw_questions) if isinstance(raw_questions, list) else 'invalid', len(types))]
    questions = []
    errors = []
    for index, (raw, qtype) in enumerate(zip(raw_questions, types)):
        qid = '%s-q%d' % (node_id, index + 1)
        question, item_errors = normalise_question(raw, qtype, qid, node_id, default_difficulty)
        if item_errors:
            errors.extend(('q%d:%s' % (index + 1, error)) for error in item_errors)
        if question:
            questions.append(question)
    if errors:
        return None, errors
    return questions, []


def generate_node(node, body, types, model, force=False, max_attempts=2):
    path = GEN / (node['id'] + '.json')
    if path.exists() and not force:
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('ok'):
            return payload
    feedback = None
    attempts = []
    for attempt in range(1, max_attempts + 1):
        messages = build_messages(node, body, types, attempt, feedback)
        record = call('r4-ml:gen:' + node['id'], messages, model=model, max_tokens=4096,
                      temperature=0.3, response_format=True, thinking={'type': 'disabled'},
                      timeout=240, attempts=3)
        attempts.append({'attempt': attempt, 'usage': record.get('usage'), 'cached': record.get('cached', False)})
        try:
            payload = parse_json(record['content'])
            raw_questions = payload.get('questions') if isinstance(payload, dict) else payload
        except Exception as error:  # noqa: BLE001
            feedback = ['JSON 解析失败：%s；必须只输出一个 JSON 对象 {"questions":[...]}' % str(error)[:120]]
            continue
        questions, errors = validate_batch(raw_questions, types, node['id'], body.get('difficulty', '中等'))
        if questions:
            result = {'ok': True, 'nodeId': node['id'], 'chapterId': node['chapterId'], 'types': types,
                      'questions': questions, 'attempts': attempts, 'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
            return result
        feedback = errors[:12]
    FAILED.mkdir(parents=True, exist_ok=True)
    failure = {'ok': False, 'nodeId': node['id'], 'types': types, 'errors': feedback, 'attempts': attempts}
    (FAILED / (node['id'] + '.json')).write_text(json.dumps(failure, ensure_ascii=False, indent=1), encoding='utf-8')
    return failure


def assemble(plan, nodes, content, out_dir):
    """按章组装候选文件；返回统计。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    by_chapter = {}
    for node_id, types in plan.items():
        path = GEN / (node_id + '.json')
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        if not payload.get('ok'):
            continue
        by_chapter.setdefault(nodes[node_id]['chapterId'], []).extend(payload['questions'])
    written = []
    for chapter_id in sorted(by_chapter):
        questions = by_chapter[chapter_id]
        path = out_dir / ('candidates-' + chapter_id + '.json')
        path.write_text(json.dumps({'questions': questions, 'generatedBy': 'r4-ml-course-agent',
                                    'model': GEN_MODEL}, ensure_ascii=False, indent=1), encoding='utf-8')
        type_counts = {}
        for question in questions:
            type_counts[question['type']] = type_counts.get(question['type'], 0) + 1
        written.append({'chapter': chapter_id, 'questions': len(questions), 'byType': type_counts, 'path': str(path)})
    # 全课程近似重复检查（按题干字符 bigram Jaccard）
    all_questions = [question for items in by_chapter.values() for question in items]

    def bigrams(text):
        text = re.sub(r'[\s，。、；：（）()0-9A-Za-z]', '', text)
        return {text[index:index + 2] for index in range(max(1, len(text) - 1))}

    grams = [(question['id'], bigrams(question['prompt']), question['prompt'][:60]) for question in all_questions]
    similar = []
    for i in range(len(grams)):
        for j in range(i + 1, len(grams)):
            left, right = grams[i][1], grams[j][1]
            if not left or not right:
                continue
            score = len(left & right) / len(left | right)
            if score >= 0.85:
                similar.append({'a': grams[i][0], 'b': grams[j][0], 'similarity': round(score, 3)})
    return {'chapters': written, 'total': len(all_questions), 'similarPairs': similar[:50],
            'similarPairCount': len(similar)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chapters', default='')
    parser.add_argument('--only', default='')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--model', default=GEN_MODEL)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--assemble-only', action='store_true')
    parser.add_argument('--out-dir', default=str(WORK))
    options = parser.parse_args(argv)
    outline, content, plan, nodes, chapters = load()
    out_dir = Path(options.out_dir)
    if not options.assemble_only:
        wanted = []
        if options.only:
            wanted = [item.strip() for item in options.only.split(',') if item.strip()]
        elif options.chapters:
            chapter_ids = {('ml-' + item.strip()) for item in options.chapters.split(',') if item.strip()}
            wanted = [node_id for node_id in plan if nodes[node_id]['chapterId'] in chapter_ids]
        else:
            wanted = list(plan)
        missing_content = [node_id for node_id in wanted if node_id not in content]
        if missing_content:
            raise SystemExit('missing content: %s' % missing_content)
        started = time.time()
        results = []
        if options.workers <= 1:
            for node_id in wanted:
                results.append(generate_node(nodes[node_id], content[node_id], plan[node_id],
                                             options.model, options.force))
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=options.workers) as executor:
                futures = {executor.submit(generate_node, nodes[node_id], content[node_id], plan[node_id],
                                           options.model, options.force): node_id for node_id in wanted}
                for future in concurrent.futures.as_completed(futures):
                    node_id = futures[future]
                    try:
                        result = future.result()
                    except Exception as error:  # noqa: BLE001
                        result = {'ok': False, 'nodeId': node_id, 'errors': [type(error).__name__ + ':' + str(error)[:300]]}
                    results.append(result)
                    print(json.dumps({'node': node_id, 'ok': result.get('ok'),
                                      'errors': (result.get('errors') or [])[:4]}, ensure_ascii=False), flush=True)
        ok = [result for result in results if result.get('ok')]
        failed = [result for result in results if not result.get('ok')]
        usage = {'prompt': 0, 'completion': 0, 'calls': 0}
        for result in ok:
            for attempt in result.get('attempts') or []:
                if attempt.get('cached'):
                    continue
                usage['calls'] += 1
                token_usage = attempt.get('usage') or {}
                usage['prompt'] += int(token_usage.get('prompt_tokens') or 0)
                usage['completion'] += int(token_usage.get('completion_tokens') or 0)
        print(json.dumps({'generatedNodes': len(ok), 'failedNodes': len(failed),
                          'failed': [result.get('nodeId') for result in failed],
                          'elapsedSeconds': round(time.time() - started, 1), 'usageNewCalls': usage},
                         ensure_ascii=False))
        # 重新读取已存在文件，保证汇总包含此前已生成的节点
    stats = assemble(plan, nodes, content, out_dir)
    stats['genModel'] = options.model
    (out_dir / 'gen-summary.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
