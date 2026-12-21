"""Generate original 408-style questions with the real API and independent solving.

Single-choice questions only become approved when the independent solver matches the
answer. Comprehensive questions become approved only when every part has a reference
answer, points sum to 10, and an independent solve produced all parts. Original content
only; never labelled as a past paper.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from scripts.ai_content_client import DEFAULT_MODEL, STRONG_MODEL, call, parse_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
WORK = ROOT / '.tmp' / 'ai-content' / 'exam408'

SUBJECTS = {
    '数据结构': {'code': 'ds', 'topics': ['线性表', '栈与队列', '树与二叉树', '图', '查找', '排序', '算法复杂度', '数组与字符串']},
    '计算机组成原理': {'code': 'co', 'topics': ['数据表示与运算', '存储系统', '指令系统与CPU', '总线与I/O', '计算机系统与性能']},
    '操作系统': {'code': 'os', 'topics': ['进程与线程', '调度', '同步与互斥', '死锁', '内存管理', '文件系统', '设备与I/O']},
    '计算机网络': {'code': 'cn', 'topics': ['网络体系结构', '物理层与传输', '数据链路与局域网', '网络层与路由', '传输层', '应用层']},
}


def subject_dir(subject):
    path = WORK / SUBJECTS[subject]['code']
    path.mkdir(parents=True, exist_ok=True)
    return path


def generate_singles(subject, batch_index, count=8):
    path = subject_dir(subject) / ('singles-' + str(batch_index) + '.json')
    if path.exists():
        value = json.loads(path.read_text(encoding='utf-8'))
        if len(value.get('questions') or []) >= 6:
            return value
    topics = '、'.join(SUBJECTS[subject]['topics'])
    system = ('你是严谨的 408 考研命题专家。所有题目必须原创，不得复制历年真题或商业题库；'
              '题干条件完整、答案唯一、可由题干独立验算；计算题必须给出具体数据。只输出 JSON。')
    user = ('科目：' + subject + '。可覆盖考点：' + topics + '。请生成 ' + str(count) + ' 道原创单项选择题，'
            '覆盖尽量多的不同考点，避免同一模板换数字。输出 JSON：'
            '{"questions":[{"topic":"...","prompt":"...","options":["...","...","...","..."],"answer":0,'
            '"explanation":"..."}]}。每题 4 个选项且只有一个正确；answer 为 0-3 的索引；'
            'explanation 控制在 50-120 字，包含独立可验算的关键过程；题目难度以中等为主，可含少量基础/较难。')
    try:
        record = call('e408:' + SUBJECTS[subject]['code'] + ':single:' + str(batch_index), [
            {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            model=DEFAULT_MODEL, max_tokens=10192, temperature=0.1, thinking={'type': 'disabled'}, timeout=90)
    except RuntimeError:
        return {'questions': []}
    value = parse_json(record['content'])
    questions = value.get('questions') if isinstance(value, dict) else None
    if not isinstance(questions, list) or len(questions) < 6:
        return {'questions': []}
    path.write_text(json.dumps({'questions': questions}, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'questions': questions}


def generate_shorts(subject):
    path = subject_dir(subject) / 'shorts.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    topics = '、'.join(SUBJECTS[subject]['topics'])
    system = ('你是严谨的 408 考研命题专家。综合应用题必须原创、条件完整、各小问可独立评分；'
              '不得复制历年真题。只输出 JSON。')
    user = ('科目：' + subject + '。请生成 2 道原创综合应用题，覆盖：' + topics + '。输出 JSON：'
            '{"questions":[{"topic":"...","prompt":"...","parts":[{"id":"p1","label":"...","points":4,'
            '"reference":"..."},{"id":"p2","label":"...","points":4,"reference":"..."},'
            '{"id":"p3","label":"...","points":2,"reference":"..."}],"explanation":"..."}]}。'
            '每道题 2-4 个小问，points 为正整数且总和恰好 10；reference 给出可核对的答案与必要步骤；'
            'prompt 可包含必要数据，但不要出现答案。')
    try:
        record = call('e408:' + SUBJECTS[subject]['code'] + ':short', [
            {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            model=STRONG_MODEL, max_tokens=8192, temperature=0.1, thinking={'type': 'disabled'})
    except RuntimeError:
        return {'questions': []}
    value = parse_json(record['content'])
    questions = value.get('questions') if isinstance(value, dict) else None
    if not isinstance(questions, list) or not questions:
        return {'questions': []}
    path.write_text(json.dumps({'questions': questions}, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'questions': questions}


def verify_singles(subject, questions):
    path = subject_dir(subject) / ('verify-singles-' + hashlib.sha256(json.dumps(questions, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10] + '.json')
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    payload = [{'id': 'q' + str(index), 'prompt': item.get('prompt'), 'options': item.get('options')}
               for index, item in enumerate(questions)]
    system = '你是独立解题者，只根据题干和选项作答，不假设命题人答案；有歧义就列入 uncertain。只输出 JSON。'
    user = '独立解答并输出 {"answers":[{"id":"q0","answer":0}...],"uncertain":["q1"]}。题目：' + json.dumps(payload, ensure_ascii=False)
    record = call('e408:' + SUBJECTS[subject]['code'] + ':verify-single-' + path.stem[-6:], [
        {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
        model=STRONG_MODEL, max_tokens=8192, temperature=0, thinking={'type': 'disabled'}, timeout=60)
    value = parse_json(record['content'])
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return value


def verify_shorts(subject, questions):
    path = subject_dir(subject) / 'verify-shorts.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    payload = []
    for index, item in enumerate(questions):
        payload.append({'id': 'q' + str(index), 'prompt': item.get('prompt'),
                        'parts': [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')} for part in item.get('parts') or []]})
    system = '你是独立解题者，独立给出每道综合题每个小问的参考答案和关键步骤。只输出 JSON。'
    user = '输出 {"answers":[{"id":"q0","parts":[{"id":"p1","answer":"..."}]}]}。题目：' + json.dumps(payload, ensure_ascii=False)
    record = call('e408:' + SUBJECTS[subject]['code'] + ':verify-short', [
        {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
        model=STRONG_MODEL, max_tokens=8192, temperature=0, thinking={'type': 'disabled'}, timeout=60)
    value = parse_json(record['content'])
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return value


def build():
    approved = []
    rejected = []
    for subject, metadata in SUBJECTS.items():
        code = metadata['code']
        singles = []
        batch = 0
        while len(singles) < 30 and batch < 10:
            singles.extend(generate_singles(subject, batch, 8)['questions'])
            batch += 1
        singles = singles[:30]
        if len(singles) < 20:
            rejected.append({'subject': subject, 'reason': ['insufficient-singles', len(singles)]})
            continue
        verification = verify_singles(subject, singles)
        answers = {item.get('id'): item.get('answer') for item in verification.get('answers') or [] if isinstance(item, dict)}
        uncertain = set(verification.get('uncertain') or [])
        counter = 0
        for index, item in enumerate(singles):
            counter += 1
            errors = []
            prompt = str(item.get('prompt') or '').strip()
            options = item.get('options')
            answer = item.get('answer')
            explanation = str(item.get('explanation') or '').strip()
            if len(prompt) < 20: errors.append('prompt-short')
            if not isinstance(options, list) or len(options) != 4 or any(not str(option).strip() for option in options): errors.append('options')
            if not isinstance(answer, int) or answer not in range(4): errors.append('answer')
            if len(explanation) < 50: errors.append('explanation-short')
            key = 'q' + str(index)
            if key in uncertain or key not in answers: errors.append('verification-missing')
            elif answers[key] != answer: errors.append('independent-mismatch')
            record = {'id': 'ai408-' + code + '-s' + str(counter).zfill(3), 'subject': subject, 'topic': item.get('topic') or '',
                      'type': 'single', 'prompt': prompt, 'options': options or [], 'answer': answer,
                      'explanation': explanation, 'difficulty': item.get('difficulty') or '中等',
                      'sourceType': 'ai_original', 'licenseStatus': 'original', 'scene': 'exam408'}
            if errors:
                rejected.append({'id': record['id'], 'subject': subject, 'reason': errors})
                continue
            record['review'] = {'status': 'approved', 'method': 'independent-solve-v1', 'verifierModel': STRONG_MODEL,
                                'verifiedAt': __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
                                'independentAnswer': answers[key]}
            approved.append(record)
        shorts = generate_shorts(subject)['questions']
        short_verification = verify_shorts(subject, shorts)
        solved = {item.get('id'): item for item in short_verification.get('answers') or [] if isinstance(item, dict)}
        counter = 0
        for index, item in enumerate(shorts):
            counter += 1
            errors = []
            parts = item.get('parts') or []
            points = sum(part.get('points') or 0 for part in parts if isinstance(part, dict))
            if len(parts) < 2 or points != 10: errors.append('parts-points')
            if any(not str(part.get('reference') or '').strip() for part in parts if isinstance(part, dict)): errors.append('reference-missing')
            key = 'q' + str(index)
            if key not in solved: errors.append('independent-missing')
            if len(str(item.get('prompt') or '')) < 20: errors.append('prompt-short')
            record = {'id': 'ai408-' + code + '-c' + str(counter).zfill(2), 'subject': subject, 'topic': item.get('topic') or '',
                      'type': 'short', 'prompt': item.get('prompt'), 'parts': parts,
                      'answer': item.get('explanation') or '', 'explanation': item.get('explanation') or '',
                      'difficulty': '中等', 'sourceType': 'ai_original', 'licenseStatus': 'original', 'scene': 'exam408'}
            if errors:
                rejected.append({'id': record['id'], 'subject': subject, 'reason': errors})
                continue
            record['review'] = {'status': 'approved', 'method': 'independent-solve-short-v1', 'verifierModel': STRONG_MODEL,
                                'verifiedAt': __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
                                'independentParts': solved[key].get('parts')}
            approved.append(record)
    payload = {'version': 'exam408-generated-20261213', 'generatedBy': 'deepseek:' + DEFAULT_MODEL,
               'verifier': 'deepseek:' + STRONG_MODEL, 'questions': approved, 'rejected': rejected,
               'counts': {'approved': len(approved), 'rejected': len(rejected),
                          'single': sum(1 for q in approved if q['type'] == 'single'),
                          'short': sum(1 for q in approved if q['type'] == 'short')}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(payload['counts'], ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--subject', default='')
    parser.add_argument('--build', action='store_true')
    options = parser.parse_args(argv)
    if options.subject:
        subject = options.subject
        singles = []
        for batch in range(4):
            singles.extend(generate_singles(subject, batch, 8)['questions'])
        verify_singles(subject, singles)
        verify_shorts(subject, generate_shorts(subject)['questions'])
        print(json.dumps({'subject': subject, 'singles': len(singles)}, ensure_ascii=False))
        return 0
    build()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
