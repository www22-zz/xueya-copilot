# -*- coding: utf-8 -*-
"""构建“候选版”课程 JSON 用于离线 DB 导入演练（不发布、不写正式课程文件）。

所有题目标记为 candidate_v2（未审核）；import_course_incremental 会按门禁跳过它们，
因此本演练只能验证课程/章节/节点/内容/来源/资源链接的导入行为，绝不解锁发布。
输出：--out（默认 .tmp/r4-dl/course-candidate.json）与 .tmp/r4-dl/candidate-preview-stats.json。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.dl_common import (CONTENT_PACK, COURSE_ID, COURSE_NAME, GENERATED, GENERATOR,
                                  OUTLINE_FILE_LABEL, PLAN_FILE, WORK, load_json,
                                  normalise_source, outline, write_json)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default=str(WORK / 'course-candidate.json'))
    options = parser.parse_args(argv)
    plan = load_json(PLAN_FILE)
    store = load_json(GENERATED) if GENERATED.exists() else {}
    pack = load_json(CONTENT_PACK)
    outline_payload = outline()
    by_node = {}
    for task in plan['tasks']:
        question = store.get(task['qid'])
        if not question:
            continue
        question = dict(question)
        question['nodeIds'] = [task['nodeId']]
        question['review'] = {'status': 'candidate_v2', 'method': 'offline-authored-awaiting-real-audit'}
        question.pop('audit', None)
        by_node.setdefault(task['nodeId'], []).append(question)
    chapters = []
    for chapter in outline_payload['chapters']:
        nodes, chapter_questions, coverage = [], [], {}
        for node in chapter['nodes']:
            content = pack.get(node['id']) or {}
            nodes.append({
                'id': node['id'], 'title': node['title'], 'level': node['level'], 'kind': node['kind'],
                'recommendedTypes': node.get('recommendedTypes') or [], 'scope': chapter.get('scope', '通用'),
                'summary': node.get('summary', ''), 'goals': content.get('goals') or [],
                'contentL1': content.get('contentL1') or '', 'contentL2': content.get('contentL2') or '',
                'example': content.get('example') or '', 'misconceptions': content.get('misconceptions') or [],
                'difficulty': content.get('difficulty') or '中等', 'sourceRefs': node.get('sourceRefs') or [],
            })
            items = sorted(by_node.get(node['id'], []), key=lambda q: q['id'])
            coverage[node['id']] = len(items)
            chapter_questions.extend(items)
        chapters.append({
            'id': chapter['id'], 'title': chapter['title'], 'order': chapter['order'],
            'prerequisites': chapter.get('prerequisites') or [], 'scope': chapter.get('scope', '通用'),
            'summary': chapter.get('summary', ''), 'exam408': chapter.get('exam408') or {},
            'nodes': nodes, 'questions': chapter_questions, 'coverage': coverage,
        })
    questions = [question for chapter in chapters for question in chapter['questions']]
    sources = [normalise_source(source) for source in outline_payload.get('sources') or []]
    payload = {
        'course': {
            'id': COURSE_ID, 'name': COURSE_NAME, 'category': '人工智能（拓展）',
            'description': 'R4 深度学习课程候选版（题目未经 v2 审核，仅用于离线导入演练，禁止发布）。',
            'kind': 'platform_course', 'visibility': 'public', 'status': 'published',
            'sourceRef': json.dumps({'outline': '07-deep-learning.json', 'license': 'original',
                                     'generator': GENERATOR}, ensure_ascii=False),
        },
        'outline': {'file': OUTLINE_FILE_LABEL, 'chapters': len(chapters),
                    'nodes': sum(len(c['nodes']) for c in chapters)},
        'sources': sources, 'chapters': chapters, 'questions': questions,
        'generatedBy': GENERATOR, 'preview': True,
        'buildTime': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    write_json(options.out, payload)
    stats = {'out': str(options.out), 'chapters': len(chapters),
             'leafNodes': sum(len(c['nodes']) for c in chapters), 'questions': len(questions),
             'byType': {t: sum(1 for q in questions if q['type'] == t)
                        for t in sorted({q['type'] for q in questions})},
             'candidateOnly': True}
    write_json(WORK / 'candidate-preview-stats.json', stats)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
