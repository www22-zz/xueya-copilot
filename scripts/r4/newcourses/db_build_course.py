# -*- coding: utf-8 -*-
"""组装 database.json：50 叶节点 L1/L2 内容 + 150 道 v2 审核通过题。

输入：outline 05-database.json、.tmp/r4-db/content-pack.json、generated-questions.json
      （可用 repairs.json 覆盖重写后的题）、合并审核报告 audit-v2-db-r4-final.json
输出：
  --out 指定路径（默认 .tmp/r4-db/course-final.json）
  --stats .tmp/r4-db/build-stats.json
只有审核报告 verdict=approved 的题才写入 approved 题池；rejected 题进入 quarantinedQuestions
（带 failureReasons，可追溯，不发布）。最终课程 JSON 的 review/audit 块由真实审核报告生成，
不手写 approved。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from backend.xueya.common import digest
from backend.xueya.question_audit import content_hash, structural_check
from scripts.r4.newcourses.db_common import (COURSE_FILE, COURSE_ID, COURSE_NAME, GENERATED,
                                             GENERATOR, PLAN_FILE, VERIFIER, WORK, load_json,
                                             outline, write_json)

COURSE_DESCRIPTION = (
    '面向计算机专业本科与工程实践的数据库系统课程：数据库系统概论、关系模型与关系代数、SQL、'
    '数据库设计与规范化、存储与索引、查询处理与优化、事务与并发控制、恢复技术、数据库体系结构与新形态、'
    '数据库工程实践。共 10 章 50 个知识节点，每个节点含 L1 直观定义与 L2 原理推导，'
    '练习覆盖单选、多选、填空、简答计算四类题型；数据库不在 408 考纲内，属通用扩展课程。'
)


def audit_id_for(question, record):
    return 'audit-' + digest([question['id'], record.get('questionVersion') or 1,
                              record.get('contentHash'), 'qa-v2.0'])[:40]


def load_questions():
    questions = load_json(GENERATED) if GENERATED.exists() else {}
    offline_path = WORK / 'offline-questions.json'
    if offline_path.exists():
        questions.update(load_json(offline_path))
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
        # 生产脚本 repo.replace_question_version 要求字段齐全；短答题/填空题可能缺省，
        # 统一补 None，保证内容哈希与审核记录一致。
        for field in ('options', 'parts', 'answer', 'explanation', 'difficulty', 'type', 'prompt'):
            question.setdefault(field, None)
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
                question['contentHashNote'] = ('audit 与课程 JSON 内容哈希不一致：'
                                               '审核时 body 字段与组装后不一致，需复核')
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
    pack = load_json(WORK / 'content-pack.json')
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
            if len(content.get('contentL1') or '') < 180:
                problems.append('contentL1-short')
            if len(content.get('contentL2') or '') < 480:
                problems.append('contentL2-short')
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
    sources = []
    for source in outline_payload.get('sources') or []:
        sources.append({
            'id': source.get('id'), 'type': source.get('type', ''),
            'title': source.get('title', ''), 'publisher': source.get('publisher', ''),
            'version': source.get('version', ''), 'url': source.get('url'),
            'accessedAt': source.get('accessedAt'),
            'licenseStatus': source.get('licenseStatus', 'index_only'),
            'license': source.get('license', ''),
            'usePolicy': source.get('usePolicy', ''),
            # content_sources.scope 必须是字符串；来源作用域统一记为 metadata，
            # 节点级 sourceRefs 仍精确指向具体来源。
            'scope': 'metadata',
            'note': source.get('usePolicy', ''),
        })
    gaps = {node_id: count for chapter in chapters for node_id, count in chapter['coverage'].items() if count < 3}
    type_counts = {}
    for question in all_questions:
        type_counts[question['type']] = type_counts.get(question['type'], 0) + 1
    payload = {
        'course': {
            'id': COURSE_ID, 'name': COURSE_NAME, 'category': '计算机核心课程',
            'description': COURSE_DESCRIPTION, 'kind': 'platform_course',
            'visibility': 'public', 'status': 'published',
            'sourceRef': json.dumps({'outline': '05-database.json',
                                     'outlineVersion': outline_payload.get('version'),
                                     'license': 'original', 'generator': GENERATOR},
                                    ensure_ascii=False),
            'exam408': {'covered': False,
                        'note': '数据库不在 408 考纲内，属扩展课程；不占用 408 题量目标。'},
        },
        'outline': {'file': 'docs/redesign/第二轮整改/课程大纲/courses/05-database.json',
                    'id': outline_payload.get('id'), 'version': outline_payload.get('version'),
                    'generatedAt': outline_payload.get('generatedAt'),
                    'chapters': len(chapters), 'nodes': sum(len(c['nodes']) for c in chapters)},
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
    }
    write_json(WORK / 'build-stats.json', stats)
    return payload, stats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', default=str(Path(__file__).resolve().parents[3] / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-db-r4-final.json'))
    parser.add_argument('--out', default=str(WORK / 'course-final.json'))
    parser.add_argument('--publish-to-course-file', action='store_true')
    options = parser.parse_args(argv)
    payload, stats = build(options.report, options.out)
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    if options.publish_to_course_file and not stats['coverageGapsUnder3'] and not stats['structuralFailures']:
        write_json(COURSE_FILE, payload)
        print('published course file:', COURSE_FILE)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
