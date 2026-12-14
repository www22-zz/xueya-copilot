"""Attach 15 curated code-reading exercises to the data-structures course.

These exercises reuse the already-curated Hot100 code bank but are exposed as
reference/offline-verification material in the new course center. The new catalog
page does not execute untrusted code; the report records this as a known gap rather
than claiming automatic judging.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / 'backend' / 'xueya' / 'data' / 'data_structures_practice.json'
COURSE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'data-structures.json'
TAG_CHAPTER = {'算法基础与复杂度': 'ds-c01', '线性表与链表': 'ds-c02', '栈与队列': 'ds-c03',
               '串与数组': 'ds-c04', '树与二叉树': 'ds-c05', '堆与哈夫曼树': 'ds-c08',
               '图': 'ds-c06', '查找与散列表': 'ds-c07', '排序': 'ds-c08', '综合应用与算法设计': 'ds-c10'}


def main():
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    course = json.loads(COURSE.read_text(encoding='utf-8'))
    tags = {chapter['id']: chapter for chapter in course['chapters']}
    code_questions = [item for item in bank['questions'] if item.get('type') == 'code']
    selected = code_questions[:15]
    programming = []
    for index, item in enumerate(selected, start=1):
        unit = item.get('tags') or []
        chapter = next((TAG_CHAPTER[tag] for tag in unit if tag in TAG_CHAPTER), 'ds-c10')
        nodes = tags.get(chapter, {}).get('nodes', [])
        node = nodes[(index - 1) % len(nodes)]['id'] if nodes else chapter + '-n1'
        programming.append({
            'id': 'prog-' + item['id'], 'title': item.get('title') or '编程练习',
            'prompt': item.get('prompt', ''), 'chapterId': chapter, 'nodeIds': [node],
            'samples': item.get('samples') or [], 'hints': item.get('hints') or [],
            'solutions': item.get('solutions') or {}, 'complexity': item.get('complexity') or {},
            'pitfalls': item.get('pitfalls') or '', 'sourceQuestionId': item['id'],
            'sourceStatus': 'platform_curated', 'judgeStatus': 'reference_only_offline',
            'verificationNote': '未在新课程判题器中执行；仅提供参考实现、样例与离线验证材料。',
        })
    course['programming'] = programming
    course['programmingNote'] = '15 道代码阅读/离线验证练习；复用既有 curated code bank，未接入新课程自动判题。'
    COURSE.write_text(json.dumps(course, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'programming': len(programming), 'file': str(COURSE),
                      'judgeStatus': 'reference_only_offline'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
