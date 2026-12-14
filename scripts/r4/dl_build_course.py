# -*- coding: utf-8 -*-
"""组装 deep-learning.json：10 章 49 叶节点 L1/L2 内容 + 147 道 v2 审核通过题。

输入：outline 07-deep-learning.json、.tmp/r4-dl/content-pack.json、plan.json、
      generated-questions.json（可用 repairs.json 覆盖修题后的题）、
      合并审核报告 audit-v2-dl-r4-final.json
输出：
  --out 指定路径（默认 .tmp/r4-dl/course-final.json）；--publish 且无缺口时写入
  backend/xueya/data/redesign/courses/deep-learning.json
  --stats .tmp/r4-dl/build-stats.json
只有审核报告 verdict=approved 的题才写入 approved 题池；rejected 题进入
quarantinedQuestions（带 failureReasons，可追溯，不发布）。review/audit 块由真实审核报告生成。
--stamp-only：apply_question_audit --update-source 之后，用顶层 questions 重新同步
章节内 questions 副本（保证“顶层与章节 questions 一致”）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.common import digest
from backend.xueya.question_audit import content_hash, structural_check
from scripts.r4.dl_common import (AUDIT_DIR, CONTENT_PACK, COURSE_FILE, COURSE_ID, COURSE_NAME,
                                  GENERATED, GENERATOR, OUTLINE_FILE_LABEL, PLAN_FILE, VERIFIER,
                                  WORK, load_json, normalise_source, outline, write_json)

COURSE_DESCRIPTION = (
    '面向计算机/人工智能专业本科与入门研究者的深度学习课程：表示学习与深度模型、张量与自动微分、'
    '神经网络基础、训练与优化、卷积神经网络、序列模型、Transformer 与大模型、生成模型、'
    '计算机视觉与多模态、工程实践。共 10 章 49 个知识节点，每个节点含 L1 直观定义与 L2 原理/推导/'
    '代码要点/常见误区，练习覆盖单选、填空、多选与简答计算题。全部实践限定 CPU、小数据集与分钟级，'
    '不声称 GPU 训练与 SOTA 结果；深度学习不在 408 考纲内，属通用/前沿扩展课程。'
)


def audit_id_for(question, record):
    return 'audit-' + digest([question['id'], record.get('questionVersion') or 1,
                              record.get('contentHash'), 'qa-v2.0'])[:40]


def load_questions():
    questions = load_json(GENERATED) if GENERATED.exists() else {}
    repairs_path = WORK / 'repairs.json'
    if repairs_path.exists():
        questions.update(load_json(repairs_path))
    return questions


def collect_questions(report_path):
    plan = load_json(PLAN_FILE)
    store = load_questions()
    report = load_json(report_path)
    records = {row['id']: row for row in report.get('questions') or []}
    approved, rejected, missing = [], [], []
    for task in plan['tasks']:
        qid = task['qid']
        question = store.get(qid)
        if not question:
            missing.append(qid)
            continue
        record = records.get(qid)
        if record is None:
            missing.append(qid)
            continue
        question = dict(question)
        question['nodeIds'] = [task['nodeId']]
        if record.get('verdict') == 'approved':
            question['review'] = {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
                                  'auditVersion': 'qa-v2.0',
                                  'auditId': audit_id_for(question, record),
                                  'rulesVersion': report.get('rulesVersion')}
            question['audit'] = {'auditVersion': 'qa-v2.0',
                                 'auditId': audit_id_for(question, record),
                                 'contentHash': record.get('contentHash'),
                                 'verdict': 'approved',
                                 'model': report.get('model'),
                                 'failureReasons': [],
                                 'auditedAt': record.get('auditedAt') or report.get('generatedAt'),
                                 'report': Path(report_path).name}
            current = content_hash(question)
            if current != record.get('contentHash'):
                question['contentHashNote'] = 'audit 与课程 JSON 内容哈希不一致：需复核'
            approved.append(question)
        else:
            rejected.append({'id': qid, 'type': question.get('type'),
                             'prompt': question.get('prompt'), 'options': question.get('options'),
                             'parts': question.get('parts'), 'answer': question.get('answer'),
                             'explanation': question.get('explanation'),
                             'nodeIds': [task['nodeId']],
                             'review': {'status': 'rejected_v2',
                                        'method': 'qa-v2-independent+semantic',
                                        'auditId': audit_id_for(question, record)},
                             'audit': {'verdict': 'rejected',
                                       'failureReasons': record.get('failureReasons') or [],
                                       'report': Path(report_path).name},
                             'retention': 'R4 v2 审核未通过；修复重审通过后再发布，本记录仅留档'})
    return plan, approved, rejected, missing


def build(report_path, out_path):
    plan, approved, rejected, missing = collect_questions(report_path)
    outline_payload = outline()
    pack = load_json(CONTENT_PACK)
    by_node = {}
    for question in approved:
        for node_id in question.get('nodeIds') or []:
            by_node.setdefault(node_id, []).append(question)
    chapters = []
    for chapter in outline_payload['chapters']:
        nodes = []
        chapter_questions = []
        coverage = {}
        for node in chapter['nodes']:
            content = pack.get(node['id']) or {}
            problems = []
            # 下限与 OS 课程记录口径一致（R4 先例：L1 最短 87 字、L2 最短 220 字），本课程要求更高。
            if len(content.get('contentL1') or '') < 120:
                problems.append('contentL1-short')
            if len(content.get('contentL2') or '') < 300:
                problems.append('contentL2-short')
            if len(content.get('goals') or []) < 2:
                problems.append('goals-short')
            if len(content.get('misconceptions') or []) < 2:
                problems.append('misconceptions-short')
            nodes.append({
                'id': node['id'], 'title': node['title'], 'level': node['level'],
                'kind': node['kind'], 'recommendedTypes': node.get('recommendedTypes') or [],
                'scope': chapter.get('scope', '通用'), 'summary': node.get('summary', ''),
                'goals': content.get('goals') or [],
                'contentL1': content.get('contentL1') or '',
                'contentL2': content.get('contentL2') or '',
                'example': content.get('example') or '',
                'misconceptions': content.get('misconceptions') or [],
                'difficulty': content.get('difficulty') or '中等',
                'sourceRefs': node.get('sourceRefs') or [],
                'contentProblems': problems,
            })
            items = by_node.get(node['id'], [])
            coverage[node['id']] = len(items)
            chapter_questions.extend(items)
        chapter_questions.sort(key=lambda q: q['id'])
        chapters.append({
            'id': chapter['id'], 'title': chapter['title'], 'order': chapter['order'],
            'prerequisites': chapter.get('prerequisites') or [],
            'scope': chapter.get('scope', '通用'), 'summary': chapter.get('summary', ''),
            'exam408': chapter.get('exam408') or {},
            'nodes': nodes, 'questions': chapter_questions, 'coverage': coverage,
        })
    all_questions = [question for chapter in chapters for question in chapter['questions']]
    sources = [normalise_source(source) for source in outline_payload.get('sources') or []]
    gaps = {node_id: count for chapter in chapters for node_id, count in chapter['coverage'].items() if count < 3}
    type_counts = {}
    for question in all_questions:
        type_counts[question['type']] = type_counts.get(question['type'], 0) + 1
    payload = {
        'course': {
            'id': COURSE_ID, 'name': COURSE_NAME, 'category': '人工智能（拓展）',
            'description': COURSE_DESCRIPTION, 'kind': 'platform_course',
            'visibility': 'public', 'status': 'published',
            'sourceRef': json.dumps({'outline': '07-deep-learning.json',
                                     'outlineVersion': outline_payload.get('version'),
                                     'license': 'original', 'generator': GENERATOR},
                                    ensure_ascii=False),
            'exam408': {'covered': False,
                        'note': '深度学习不在 408 考纲内，属扩展课程；不占用 408 题量目标。'},
        },
        'outline': {'file': OUTLINE_FILE_LABEL, 'id': outline_payload.get('id'),
                    'version': outline_payload.get('version'),
                    'generatedAt': outline_payload.get('generatedAt'),
                    'chapters': len(chapters), 'nodes': sum(len(c['nodes']) for c in chapters)},
        'implementationBoundary': outline_payload.get('implementationBoundary'),
        'sources': sources,
        'chapters': chapters,
        'questions': all_questions,
        'auditSummary': {
            'approvedQuestions': len(all_questions),
            'plannedQuestions': len(plan['tasks']),
            'rejectedNotPublished': len(rejected),
            'missingReport': missing,
            'leafNodes': sum(len(c['nodes']) for c in chapters),
            'coverageGapsUnder3': gaps,
            'byType': type_counts,
            'verifier': VERIFIER,
            'auditReport': 'backend/xueya/data/redesign/audit/' + Path(report_path).name,
        },
        'quarantinedQuestions': rejected,
        'generatedBy': GENERATOR,
        'verifier': VERIFIER,
        'buildTime': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    structural_bad = [question['id'] for question in all_questions if not structural_check(question).ok]
    payload['auditSummary']['structuralFailures'] = structural_bad
    write_json(out_path, payload)
    stats = {
        'stage': 'final', 'chapters': len(chapters),
        'nodes': sum(len(c['nodes']) for c in chapters),
        'questions': len(all_questions),
        'byType': type_counts,
        'perNode': {node_id: chapter['coverage'][node_id] for chapter in chapters for node_id in chapter['coverage']},
        'coverageGapsUnder3': gaps,
        'quarantined': len(rejected),
        'missingReport': missing,
        'structuralFailures': structural_bad,
        'contentProblems': {node['id']: node['contentProblems'] for chapter in chapters for node in chapter['nodes']
                            if node['contentProblems']},
        'hashNotes': [question['id'] for question in all_questions if question.get('contentHashNote')],
    }
    write_json(WORK / 'build-stats.json', stats)
    return payload, stats


def stamp_only():
    payload = load_json(COURSE_FILE)
    top = {question['id']: question for question in payload.get('questions') or []}
    changed = 0
    for chapter in payload.get('chapters') or []:
        questions = []
        for question in chapter.get('questions') or []:
            refreshed = top.get(question['id'])
            if refreshed is not None and refreshed is not question:
                if refreshed != question:
                    changed += 1
                questions.append(refreshed)
            else:
                questions.append(question)
        chapter['questions'] = questions
    write_json(COURSE_FILE, payload)
    print(json.dumps({'stamped': str(COURSE_FILE), 'chapters': len(payload.get('chapters') or []),
                      'questions': len(payload.get('questions') or []),
                      'refreshedCopies': changed}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', default=str(AUDIT_DIR / 'audit-v2-dl-r4-final.json'))
    parser.add_argument('--out', default=str(WORK / 'course-final.json'))
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--stamp-only', action='store_true')
    options = parser.parse_args(argv)
    if options.stamp_only:
        return stamp_only()
    payload, stats = build(options.report, options.out)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    if options.publish:
        if stats['coverageGapsUnder3'] or stats['structuralFailures'] or stats['missingReport']:
            raise SystemExit('not publishing: gaps=%s structural=%s missing=%s' %
                             (stats['coverageGapsUnder3'], stats['structuralFailures'], stats['missingReport']))
        write_json(COURSE_FILE, payload)
        print('published course file:', COURSE_FILE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
