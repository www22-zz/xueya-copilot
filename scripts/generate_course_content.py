"""Generate authored course content and questions with the real configured API.

Each chapter is generated as: node explanations -> questions -> independent solve
(answers hidden from verifier) -> deterministic comparison. Only matching questions
become approved; mismatches are recorded as rejected and never published. Outputs are
cached and can be resumed. Nothing here is copied from a textbook or past paper.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from scripts.ai_content_client import DEFAULT_MODEL, STRONG_MODEL, call, parse_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'
WORK = ROOT / '.tmp' / 'ai-content' / 'course' / 'data-structures'
SOURCE_IDS = ['src-408-syllabus-review', 'src-ds-public-outline']
COURSE_CODE = 'ds'
COURSE_NAME = '数据结构'
COURSE_SUBJECT = '数据结构'
COURSE_SOURCES = [
    {'id': SOURCE_IDS[0], 'title': '2027 计算机学科专业基础考试大纲公开核对索引',
     'url': 'https://eze-root.github.io/408/resources/syllabus-review-2027/',
     'publisher': '第三方核对页（非官方原件）', 'licenseStatus': 'index_only', 'scope': 'metadata'},
    {'id': SOURCE_IDS[1], 'title': '数据结构公开课程大纲参考（原创讲解来源说明）',
     'url': 'https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/',
     'publisher': 'MIT OpenCourseWare', 'licenseStatus': 'reference_only', 'scope': 'metadata'},
]

CHAPTERS = [
    ('ds-c01', '绪论与算法复杂度', ['数据结构基本概念', '逻辑结构与存储结构', '抽象数据类型', '算法与程序', '时间复杂度分析', '空间复杂度与渐进分析']),
    ('ds-c02', '线性表', ['线性表定义与操作', '顺序表的存储与实现', '顺序表基本操作与复杂度', '单链表的存储与实现', '单链表插入删除与边界', '循环链表、双向链表与选型']),
    ('ds-c03', '栈与队列', ['栈的定义与顺序栈', '链栈与栈的实现', '栈的应用：括号与表达式', '队列的定义与循环队列', '链队列与双端队列', '栈队列综合应用与易错点']),
    ('ds-c04', '串、数组与广义表', ['串的定义与存储', '模式匹配与 KMP 思想', '数组的存储与地址计算', '特殊矩阵的压缩存储', '稀疏矩阵与三元组', '广义表与递归结构']),
    ('ds-c05', '树与二叉树', ['树的基本概念与性质', '二叉树的定义与性质', '二叉树的存储结构', '二叉树遍历与递归', '线索二叉树与树森林转换', '哈夫曼树与编码']),
    ('ds-c06', '图', ['图的基本概念与术语', '图的邻接矩阵与邻接表', '图的遍历：BFS 与 DFS', '最小生成树', '最短路径算法', '拓扑排序与关键路径']),
    ('ds-c07', '查找', ['查找基本概念与顺序查找', '折半查找与判定树', '分块查找', 'B 树与 B+ 树', '哈希表与哈希函数', '哈希冲突处理与查找效率']),
    ('ds-c08', '排序', ['排序基本概念与稳定性', '插入排序与希尔排序', '交换排序：冒泡与快速排序', '选择排序与堆排序', '归并排序与基数排序', '排序算法比较与外部排序']),
    ('ds-c09', '算法设计与综合应用', ['递归与分治', '动态规划', '贪心算法', '回溯与搜索', '复杂度与正确性分析', '408 算法设计题答题结构']),
    ('ds-c10', '408 综合与易错点', ['线性表综合题', '树与图综合题', '查找排序综合题', '算法设计综合题', '真题考点映射', '高频误区与检查清单']),
]

COURSE = {
    'id': 'course-data-structures',
    'name': '数据结构',
    'category': '计算机核心课程',
    'description': '面向 408 与计算机专业本科的数据结构课程：从复杂度到线性表、树、图、查找、排序与算法设计，配套原创练习与编程实践。',
    'kind': 'platform_course',
    'visibility': 'public',
    'status': 'published',
    'sourceRef': json.dumps({'syllabus': SOURCE_IDS[0], 'outline': SOURCE_IDS[1], 'license': 'original'},
                            ensure_ascii=False),
}

NODE_SCHEMA = ('输出 JSON 对象：{"chapterSummary":"...","nodes":[{"id":"ds-cXX-nY","title":"...",'
               '"summary":"...","goals":["..."],"contentL1":"...","contentL2":"...",'
               '"example":"...","misconceptions":["..."],"difficulty":"基础|中等|较难"}]}。')

QUESTION_SCHEMA = ('输出 JSON 对象：{"questions":[{"id":"ds-cXX-nY-qK","type":"single|multiple|fill",'
                   '"prompt":"...","options":["..."],"answer":0,"explanation":"...","difficulty":"基础|中等|较难"}]}。')


def chapter_dir(chapter_id):
    path = WORK / chapter_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _clean_text(value, limit):
    return re.sub(r'\s+', ' ', str(value or '')).strip()[:limit]


def generate_chapter_nodes(chapter_id, title, node_titles):
    directory = chapter_dir(chapter_id)
    legacy = directory / 'nodes.json'
    if legacy.exists():
        try:
            return json.loads(legacy.read_text(encoding='utf-8'))
        except ValueError:
            pass
    system = ('你是严谨的 408 ' + COURSE_SUBJECT + ' 课程作者。你必须原创讲解，不复制教材、论文或真题原文；'
              '内容要面向考研学生，术语准确，例子可验证，公式和代码使用 Markdown/LaTeX 文本。只输出 JSON。')
    for attempt in range(3):
        target = directory / ('nodes-a' + str(attempt) + '.json')
        if target.exists():
            try:
                value = json.loads(target.read_text(encoding='utf-8'))
                return normalise_nodes(value, chapter_id, node_titles)
            except (ValueError, RuntimeError):
                pass
        user = (f'课程：{COURSE_NAME}。章节：{title}。请为以下 {len(node_titles)} 个知识点编写 L1/L2 内容：'
                + '、'.join(node_titles) + '。' + NODE_SCHEMA +
                '要求：必须输出恰好 ' + str(len(node_titles)) + ' 个 nodes；每个知识点 id 依次为 '
                + ', '.join(f'{chapter_id}-n{i+1}' for i in range(len(node_titles))) +
                '；title 使用给定名称；summary 不超过 80 字；goals 2-3 条；contentL1 120-220 字，快速理解；'
                'contentL2 350-650 字，包含原理、一个具体例子或公式、一个代码/伪代码或推导、常见误区；'
                'example 40-120 字；misconceptions 2 条；difficulty 只能是 基础/中等/较难。不要输出任何答案题。')
        try:
            value = parse_json(call('ds:' + chapter_id + ':nodes:a' + str(attempt), [
                {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                model=DEFAULT_MODEL, max_tokens=10192, thinking={'type': 'disabled'}, timeout=120)['content'])
            value = normalise_nodes(value, chapter_id, node_titles)
        except Exception:
            continue
        target.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        return value
    raise RuntimeError('INVALID_NODE_COUNT:' + chapter_id)


def normalise_nodes(value, chapter_id, node_titles):
    nodes = value.get('nodes') if isinstance(value, dict) else None
    if not isinstance(nodes, list) or len(nodes) != len(node_titles):
        raise RuntimeError('INVALID_NODE_COUNT:' + chapter_id)
    output = []
    for index, (node, title) in enumerate(zip(nodes, node_titles), start=1):
        output.append({
            'id': f'{chapter_id}-n{index}',
            'title': title,
            'summary': _clean_text(node.get('summary'), 140),
            'goals': [str(item)[:80] for item in (node.get('goals') or [])][:3],
            'contentL1': str(node.get('contentL1') or '')[:800],
            'contentL2': str(node.get('contentL2') or '')[:2400],
            'example': str(node.get('example') or '')[:600],
            'misconceptions': [str(item)[:160] for item in (node.get('misconceptions') or [])][:3],
            'difficulty': node.get('difficulty') if node.get('difficulty') in ('基础', '中等', '较难') else '中等',
            'sourceRefs': SOURCE_IDS,
        })
    return {'chapterSummary': str(value.get('chapterSummary') or '')[:500], 'nodes': output}


def generate_node_questions(chapter_id, node, round_index=0):
    directory = chapter_dir(chapter_id)
    for attempt in range(3):
        target = directory / ('node-' + node['id'] + '-r' + str(round_index) + '-a' + str(attempt) + '.json')
        if target.exists():
            value = json.loads(target.read_text(encoding='utf-8'))
            if len(value.get('questions') or []) >= 3:
                return value
            continue
        system = ('你是严谨的 408 ' + COURSE_SUBJECT + ' 命题专家。只围绕给定知识点出原创题，不得改用其他章节内容。'
                  '每题条件完整、答案唯一、可由题干独立复算；禁止歧义和“至少/无法确定”这类题。'
                  '出题后逐题自检条件、计算、选项与答案是否一致。只输出 JSON。')
        user = ('知识点：' + node['id'] + ' ' + node['title'] + '。讲解：' + node.get('contentL1', '') + ' '
                + node.get('contentL2', '') + ' 例子：' + node.get('example', '') + chr(10)
                + '请围绕该知识点出 4 道原创题：3 道 single（4 个选项），1 道 multiple（4 个选项，2-3 个正确项）。'
                + '这 4 道题必须从不同角度考查：概念/术语辨析、性质或公式计算、结构/边界应用、综合判断；'
                + '不要用同一道题只换数字凑数，也不要三题都考同一公式。'
                + '输出格式：{"questions":[{"type":"single","prompt":"...","options":["...","...","...","..."],'
                + '"answer":0,"explanation":"..."},{"type":"single",...},{"type":"single",...},'
                + '{"type":"multiple","options":["...","...","...","..."],"answer":[0,2],"explanation":"..."}]}。'
                + '所有计算题必须给出具体数值并能直接验算；不要出“以下哪项无意义/无法确定”这类题；不要输出 id。'
                + '必须输出至少 3 道题，不足会被拒绝。')
        try:
            record = call('ds:' + chapter_id + ':' + node['id'] + ':q' + str(round_index) + ':a' + str(attempt), [
                {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                model=DEFAULT_MODEL, max_tokens=8192, temperature=0.1, thinking={'type': 'disabled'}, timeout=60)
            value = parse_json(record['content'])
        except Exception:
            continue
        questions = value.get('questions') if isinstance(value, dict) else None
        if not isinstance(questions, list) or len(questions) < 3:
            continue
        target.write_text(json.dumps({'questions': questions}, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'questions': questions}
    return {'questions': []}


def assign_ids(questions, node, start_index):
    output = []
    for offset, item in enumerate(questions):
        if not isinstance(item, dict):
            continue
        item = dict(item)
        item['id'] = node['id'] + '-q' + str(start_index + offset)
        item['nodeIds'] = [node['id']]
        output.append(item)
    return output


def validate_question(item, node_ids):
    errors = []
    question_id = str(item.get('id') or '')
    if not re.fullmatch(r'[a-z]{2,3}-c\d{2}-n\d+-q\d+', question_id):
        errors.append('bad-id')
        return errors
    node_id = re.sub(r'-q\d+$', '', question_id)
    if node_id not in node_ids:
        errors.append('bad-node')
    qtype = item.get('type')
    prompt = str(item.get('prompt') or '').strip()
    explanation = str(item.get('explanation') or '').strip()
    if len(prompt) < 18:
        errors.append('prompt-short')
    if len(explanation) < 50:
        errors.append('explanation-short')
    if '无法确定' in prompt or '至少' in prompt or '至多' in prompt:
        errors.append('ambiguous-prompt')
    if qtype == 'single':
        options = item.get('options')
        answer = item.get('answer')
        if not isinstance(options, list) or len(options) != 4 or any(not str(option).strip() for option in options):
            errors.append('bad-options')
        if not isinstance(answer, int) or answer not in range(4):
            errors.append('bad-answer')
    elif qtype == 'multiple':
        options = item.get('options')
        answer = item.get('answer')
        if not isinstance(options, list) or len(options) != 4:
            errors.append('bad-options')
        if not isinstance(answer, list) or not (2 <= len(answer) <= 3) or answer != sorted(set(answer)) or any(not isinstance(x, int) or x not in range(4) for x in answer):
            errors.append('bad-answer')
    elif qtype == 'fill':
        answer = item.get('answer')
        if not (isinstance(answer, str) and answer.strip()) and not (isinstance(answer, list) and any(str(x).strip() for x in answer)):
            errors.append('bad-answer')
        if '____' not in prompt:
            errors.append('fill-blank-missing')
    else:
        errors.append('bad-type')
    return errors


def answer_equal(qtype, expected, actual):
    if qtype == 'single':
        return isinstance(actual, int) and actual == expected
    if qtype == 'multiple':
        return isinstance(actual, list) and sorted(actual) == sorted(expected or [])
    if qtype == 'fill':
        accepted = expected if isinstance(expected, list) else [expected]
        def norm(value):
            return re.sub(r'\s+', '', str(value or '')).lower().strip('。.,，；;')
        return any(norm(actual) == norm(item) for item in accepted)
    return False


def verify_batch(chapter_id, questions, tag):
    directory = chapter_dir(chapter_id)
    payload = []
    for item in questions:
        entry = {'id': item.get('id'), 'type': item.get('type'), 'prompt': item.get('prompt')}
        if item.get('options') is not None:
            entry['options'] = item['options']
        payload.append(entry)
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:12]
    target = directory / ('verify-' + tag + '-' + digest + '.json')
    if target.exists():
        return json.loads(target.read_text(encoding='utf-8'))
    system = ('你是独立解题者。只根据题干和选项作答，不假设命题人给的答案；题目有歧义时在 uncertain 中列出。只输出 JSON。')
    user = ('请独立解答下列题目，输出 JSON：{"answers":[{"id":"...","answer":<single整数/multiple升序数组/fill字符串>}],'
            '"uncertain":["id"...]}。不要输出解析。题目：' + json.dumps(payload, ensure_ascii=False))
    try:
        value = parse_json(call('ds:' + chapter_id + ':verify:' + tag, [
            {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            model=STRONG_MODEL, max_tokens=8192, temperature=0.05, thinking={'type': 'disabled'}, timeout=45)['content'])
    except Exception:
        return {'answers': [], 'uncertain': []}
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return value


def verify_tie(chapter_id, questions, tag):
    directory = chapter_dir(chapter_id)
    target = directory / ('tie-' + tag + '.json')
    if target.exists():
        return json.loads(target.read_text(encoding='utf-8'))
    payload = [{'id': item.get('id'), 'type': item.get('type'), 'prompt': item.get('prompt'),
                **({'options': item['options']} if item.get('options') is not None else {})} for item in questions]
    system = ('你是资深考研阅卷人，独立解题并核对答案。只根据题干和选项作答，不假设原答案正确。只输出 JSON。')
    user = ('逐题独立求解并检查数值/逻辑一致性，输出 JSON：{"answers":[{"id":"...","answer":...}],"uncertain":["id"]}。'
            'single 输出 0-3 的整数；multiple 输出升序索引数组；fill 输出字符串。题目：' + json.dumps(payload, ensure_ascii=False))
    try:
        value = parse_json(call('ds:' + chapter_id + ':tie:' + tag, [
            {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            model=DEFAULT_MODEL, max_tokens=8192, temperature=0, thinking={'type': 'disabled'}, timeout=45)['content'])
    except Exception:
        return {'answers': [], 'uncertain': []}
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return value


def _answer_map(value):
    return {item.get('id'): item.get('answer') for item in (value.get('answers') if isinstance(value, dict) else []) or [] if isinstance(item, dict)}


def evaluate_answers(questions, answers, uncertain):
    approved, rejected, pending = [], [], []
    for item in questions:
        errors = validate_question(item, {re.sub(r'-q\d+$', '', item['id'])})
        if errors:
            rejected.append({'id': item.get('id'), 'reason': errors})
            continue
        if item['id'] in uncertain or item['id'] not in answers:
            pending.append(item)
            continue
        if not answer_equal(item['type'], item.get('answer'), answers[item['id']]):
            pending.append(item)
            continue
        approved.append(item)
    return approved, rejected, pending


def build_chapter(chapter_id, title, node_titles):
    nodes_data = generate_chapter_nodes(chapter_id, title, node_titles)
    nodes = nodes_data['nodes']
    node_ids = {node['id'] for node in nodes}
    per_node = {node['id']: [] for node in nodes}
    rejected = []
    counter = {node['id']: 1 for node in nodes}
    for round_index in range(5):
        todo = [node for node in nodes if len(per_node[node['id']]) < 3]
        if not todo:
            break
        drafts = []
        for node in todo:
            if round_index == 0:
                raw = generate_node_questions(chapter_id, node, 0)['questions']
            else:
                raw = generate_node_questions(chapter_id, node, round_index)['questions']
            assigned = assign_ids(raw, node, counter[node['id']])
            counter[node['id']] += len(assigned)
            drafts.extend(assigned)
        if not drafts:
            continue
        primary = verify_batch(chapter_id, drafts, 'r' + str(round_index))
        answers = _answer_map(primary)
        uncertain = set(primary.get('uncertain') or [])
        approved, bad, pending = evaluate_answers(drafts, answers, uncertain)
        if pending:
            tie = verify_tie(chapter_id, pending, 'r' + str(round_index))
            tie_answers = _answer_map(tie)
            tie_uncertain = set(tie.get('uncertain') or [])
            approved2, bad2, still = evaluate_answers(pending, tie_answers, tie_uncertain)
            approved.extend(approved2)
            bad.extend(bad2)
            pending = still
        for item in approved:
            node = re.sub(r'-q\d+$', '', item['id'])
            if node in per_node and len(per_node[node]) < 3:
                per_node[node].append({**item,
                    'sourceType': 'ai_original', 'licenseStatus': 'original',
                    'review': {'status': 'approved', 'method': 'independent-solve-v1',
                               'verifierModel': STRONG_MODEL,
                               'verifiedAt': __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()}})
        for item in bad:
            rejected.append(item)
        for item in pending:
            rejected.append({'id': item.get('id'), 'reason': ['unresolved-independent-solve']})
    questions = [item for node in nodes for item in per_node[node['id']][:3]]
    chapter = {'id': chapter_id, 'title': title, 'summary': nodes_data.get('chapterSummary', ''),
               'nodes': nodes, 'questions': questions, 'rejectedQuestions': rejected,
               'coverage': {node['id']: len(per_node[node['id']]) for node in nodes}}
    (chapter_dir(chapter_id) / 'chapter.result.json').write_text(json.dumps(chapter, ensure_ascii=False, indent=2), encoding='utf-8')
    return chapter


def merge(course_file):
    chapters = []
    for chapter_id, title, _ in CHAPTERS:
        path = chapter_dir(chapter_id) / 'chapter.result.json'
        if path.exists():
            chapters.append(json.loads(path.read_text(encoding='utf-8')))
    questions = [item for chapter in chapters for item in chapter['questions']]
    payload = {'course': COURSE, 'chapters': chapters, 'questions': questions,
               'sources': COURSE_SOURCES,
               'generatedBy': 'deepseek:' + DEFAULT_MODEL, 'verifier': 'deepseek:' + STRONG_MODEL}
    course_file.parent.mkdir(parents=True, exist_ok=True)
    course_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['chapter', 'all', 'merge'])
    parser.add_argument('--chapter', default='')
    parser.add_argument('--out', default=str(OUT / 'data-structures.json'))
    options = parser.parse_args(argv)
    if options.command == 'chapter':
        selected = [item for item in CHAPTERS if item[0] == options.chapter]
        if not selected:
            raise SystemExit('UNKNOWN_CHAPTER')
        chapter = build_chapter(*selected[0])
        print(json.dumps({'chapter': chapter['id'], 'nodes': len(chapter['nodes']),
                          'approved': len(chapter['questions']), 'rejected': len(chapter['rejectedQuestions'])}))
        return 0
    if options.command == 'all':
        for chapter_id, title, nodes in CHAPTERS:
            chapter = build_chapter(chapter_id, title, nodes)
            print(json.dumps({'chapter': chapter['id'], 'nodes': len(chapter['nodes']),
                              'approved': len(chapter['questions']), 'rejected': len(chapter['rejectedQuestions'])}, ensure_ascii=False))
        payload = merge(Path(options.out))
        print(json.dumps({'course': payload['course']['id'], 'chapters': len(payload['chapters']),
                          'approved': len(payload['questions'])}, ensure_ascii=False))
        return 0
    payload = merge(Path(options.out))
    print(json.dumps({'course': payload['course']['id'], 'chapters': len(payload['chapters']),
                      'approved': len(payload['questions'])}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
