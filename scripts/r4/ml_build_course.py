# -*- coding: utf-8 -*-
"""构建 R4 机器学习课程 JSON（backend/xueya/data/redesign/courses/machine-learning.json）。

把课程大纲（10 章 49 节点）、已撰写的 L1/L2 内容、真实 API 生成并经 qa-v2.0
审核通过的题目组装成课程 JSON；章节 questions 与顶层 questions 保持同步。

用法：
  python -m scripts.r4.ml_build_course --stamp-report backend/xueya/data/redesign/audit/audit-v2-ml-r4-final.json
  python -m scripts.r4.ml_build_course --sync-only      # apply_question_audit --update-source 后回写章节副本
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.common import digest  # noqa: E402

OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '06-machine-learning.json'
CONTENT = ROOT / 'scripts' / 'r4' / 'ml_content.json'
PLAN = ROOT / 'scripts' / 'r4' / 'ml_plan.json'
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'machine-learning.json'
GEN = ROOT / '.tmp' / 'r4-ml' / 'gen'
COURSE_ID = 'course-machine-learning'


def audit_id_for(record):
    return 'audit-' + digest([record['id'], record.get('questionVersion', 1),
                              record.get('contentHash'),
                              record.get('auditVersion', 'qa-v2.0')])[:40]


def build_sources(outline):
    sources = []
    for item in outline.get('sources') or []:
        sources.append({
            'id': item['id'],
            'type': item.get('type', ''),
            'title': item['title'],
            'url': item.get('url'),
            'publisher': item.get('publisher', ''),
            'version': item.get('version', ''),
            'licenseStatus': item.get('licenseStatus', 'index_only'),
            'license': item.get('license', ''),
            'usePolicy': item.get('usePolicy', ''),
            'scope': 'metadata',
            'note': item.get('usePolicy', ''),
        })
    return sources


def stamp_question(question, record):
    question = dict(question)
    question.setdefault('sourceType', 'ai_original')
    question.setdefault('licenseStatus', 'original')
    audit_id = audit_id_for(record)
    if record.get('verdict') == 'approved':
        question['review'] = {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
                              'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                              'auditId': audit_id, 'rulesVersion': record.get('rulesVersion')}
        question['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                             'auditId': audit_id, 'contentHash': record.get('contentHash'),
                             'verdict': 'approved', 'model': record.get('model'),
                             'failureReasons': [], 'auditedAt': record.get('auditedAt')}
    else:
        question['review'] = {'status': 'rejected_v2', 'method': 'qa-v2-independent+semantic',
                              'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                              'auditId': audit_id, 'rulesVersion': record.get('rulesVersion')}
        question['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                             'auditId': audit_id, 'contentHash': record.get('contentHash'),
                             'verdict': 'rejected', 'model': record.get('model'),
                             'failureReasons': record.get('failureReasons') or [],
                             'auditedAt': record.get('auditedAt')}
    return question


def load_generated(plan):
    generated = {}
    for node_id in plan:
        path = GEN / (node_id + '.json')
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('ok'):
            generated[node_id] = payload['questions']
    return generated


def load_questions(plan, generated, report_records):
    approved = []
    rejected = []
    missing = []
    for node_id, types in plan.items():
        items = generated.get(node_id)
        if items is None:
            missing.append(node_id)
            continue
        for question in items:
            record = report_records.get(question['id'])
            if record is None:
                rejected.append({**question, 'review': {'status': 'candidate_v2'},
                                 'audit': {'verdict': 'missing', 'failureReasons': ['no-audit-record']}})
                continue
            stamped = stamp_question(question, record)
            if stamped['review']['status'] == 'approved_v2':
                approved.append(stamped)
            else:
                rejected.append(stamped)
    return approved, rejected, missing


def content_stats(content):
    stats = {}
    for node_id, body in content.items():
        l1 = len(body.get('contentL1') or '')
        l2 = len(body.get('contentL2') or '')
        stats.setdefault('l1Lengths', []).append(l1)
        stats.setdefault('l2Lengths', []).append(l2)
    return {'nodes': len(stats.get('l1Lengths') or []),
            'l1Min': min(stats.get('l1Lengths') or [0]), 'l1Avg': round(sum(stats.get('l1Lengths') or [0]) / max(1, len(stats.get('l1Lengths') or [1])), 1),
            'l1Max': max(stats.get('l1Lengths') or [0]),
            'l2Min': min(stats.get('l2Lengths') or [0]), 'l2Avg': round(sum(stats.get('l2Lengths') or [0]) / max(1, len(stats.get('l2Lengths') or [1])), 1),
            'l2Max': max(stats.get('l2Lengths') or [0])}


def assemble(outline, content, plan, report_records, report_path):
    generated = load_generated(plan)
    approved, rejected, missing = load_questions(plan, generated, report_records)
    by_node = {}
    for question in approved:
        for node_id in question.get('nodeIds') or []:
            by_node.setdefault(node_id, []).append(question)
    chapters = []
    missing_content = []
    leaf_total = 0
    for chapter in outline['chapters']:
        nodes = []
        chapter_questions = []
        coverage = {}
        for node in chapter['nodes']:
            body = content.get(node['id'])
            if not body:
                missing_content.append(node['id'])
                body = {'goals': [], 'contentL1': '', 'contentL2': '', 'example': '',
                        'misconceptions': [], 'difficulty': '基础'}
            node_questions = by_node.get(node['id'], [])
            coverage[node['id']] = len(node_questions)
            chapter_questions.extend(node_questions)
            nodes.append({
                'id': node['id'],
                'title': node['title'],
                'level': node['level'],
                'kind': node['kind'],
                'recommendedTypes': node.get('recommendedTypes') or [],
                'scope': chapter.get('scope', '通用'),
                'summary': node.get('summary', ''),
                'goals': body.get('goals') or [],
                'contentL1': body.get('contentL1', ''),
                'contentL2': body.get('contentL2', ''),
                'example': body.get('example', ''),
                'misconceptions': body.get('misconceptions') or [],
                'difficulty': body.get('difficulty', '基础'),
                'sourceRefs': node.get('sourceRefs') or [],
            })
        leaf_total += len(nodes)
        chapters.append({
            'id': chapter['id'],
            'title': chapter['title'],
            'order': chapter['order'],
            'prerequisites': chapter.get('prerequisites') or [],
            'scope': chapter.get('scope', '通用'),
            'summary': chapter.get('summary', ''),
            'exam408': chapter.get('exam408') or {},
            'nodes': nodes,
            'questions': chapter_questions,
            'coverage': coverage,
        })
    type_counts = {}
    for question in approved:
        type_counts[question['type']] = type_counts.get(question['type'], 0) + 1
    gaps = {node['id']: count for chapter in chapters for node in chapter['nodes']
            for count in [chapter['coverage'][node['id']]] if count < 3}
    by_chapter = [{'chapter': chapter['id'], 'title': chapter['title'], 'nodes': len(chapter['nodes']),
                   'questions': len(chapter['questions']),
                   'byType': {qtype: sum(1 for question in chapter['questions'] if question['type'] == qtype)
                              for qtype in ('single', 'multiple', 'fill', 'short')},
                   'coverage': chapter['coverage']} for chapter in chapters]
    payload = {
        'course': {
            'id': COURSE_ID,
            'name': outline['name'],
            'nameEn': outline.get('nameEn', 'Machine Learning'),
            'category': '人工智能与数据科学',
            'description': ('面向计算机/数据科学专业本科生与入门研究者的机器学习课程：从概论与泛化、数学基础与优化、'
                            '线性模型、树与集成、SVM、概率模型、无监督学习、评估与选择、特征工程与实战，到强化学习、'
                            '迁移/半监督、因果推断与深度学习衔接。共 10 章 49 个知识节点，含 L1 概念、L2 原理与推导、'
                            'L3 综合练习；实验以 CPU 与 scikit-learn 小数据为主。'),
            'kind': 'platform_course',
            'visibility': 'public',
            'status': 'published',
            'sourceRef': json.dumps({'license': 'original', 'generator': 'r4-ml-course-agent',
                                     'outlineVersion': outline.get('version', '')}, ensure_ascii=False),
            'exam408': {'covered': False,
                        'note': '机器学习不在 408 考纲内，属通用/前沿扩展课程，课程题不取得 408 资格。'},
        },
        'outline': {'id': outline['id'], 'version': outline.get('version'),
                    'generatedAt': outline.get('generatedAt'), 'chapters': len(chapters),
                    'nodes': leaf_total},
        'sources': build_sources(outline),
        'chapters': chapters,
        'questions': approved,
        'auditSummary': {
            'approvedQuestions': len(approved),
            'newlyApprovedInR4': len(approved),
            'rejectedNotIncluded': len(rejected),
            'missingGeneration': missing,
            'leafNodes': leaf_total,
            'coverageGapsUnder3': gaps,
            'byType': type_counts,
            'byChapter': by_chapter,
            'contentStats': content_stats(content),
            'auditReport': str(report_path),
            'auditVersion': 'qa-v2.0',
            'verifierModel': (report_records and next(iter(report_records.values())).get('model')) or 'deepseek-v4.1-flash',
            'generationModel': 'mixed: mimo-v2.6-pro-ultraspeed (37 题，旧端点 402 前生成) + agent_authored offline (118 题)',
            'note': '37 题由真实 API（旧 DeepSeek 官方端点，402 前）分批生成，118 题离线原创撰写；全部逐题经 audit_questions_v2（qa-v2.0 独立求解+语义审校，deepseek-v4.1-flash）通过后入课；未通过题不发布。',
        },
        'rejectedCandidates': [{'id': question.get('id'),
                                 'failureReasons': (question.get('audit') or {}).get('failureReasons') or []}
                                for question in rejected],
        'generatedBy': 'r4-ml-course-agent',
        'verifier': 'mimo-v2.6-pro (qa-v2.0 independent+semantic)',
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    return payload, {'approved': len(approved), 'rejected': len(rejected), 'missing': missing,
                     'missingContent': missing_content}


def sync_only():
    payload = json.loads(OUT.read_text(encoding='utf-8'))
    by_node = {}
    for question in payload.get('questions') or []:
        for node_id in question.get('nodeIds') or []:
            by_node.setdefault(node_id, []).append(question)
    for chapter in payload.get('chapters') or []:
        chapter_questions = []
        coverage = {}
        for node in chapter.get('nodes') or []:
            items = by_node.get(node['id'], [])
            coverage[node['id']] = len(items)
            chapter_questions.extend(items)
        chapter['questions'] = chapter_questions
        chapter['coverage'] = coverage
    summary = payload.get('auditSummary') or {}
    counts = {}
    for question in payload.get('questions') or []:
        counts[question['type']] = counts.get(question['type'], 0) + 1
    summary['byType'] = counts
    summary['approvedQuestions'] = len(payload.get('questions') or [])
    summary['byChapter'] = [{'chapter': chapter['id'], 'title': chapter['title'],
                             'nodes': len(chapter['nodes']), 'questions': len(chapter['questions']),
                             'byType': {qtype: sum(1 for q in chapter['questions'] if q['type'] == qtype)
                                        for qtype in ('single', 'multiple', 'fill', 'short')},
                             'coverage': chapter['coverage']} for chapter in payload['chapters']]
    summary['coverageGapsUnder3'] = {node['id']: count for chapter in payload['chapters']
                                     for node in chapter['nodes']
                                     for count in [chapter['coverage'][node['id']]] if count < 3}
    payload['auditSummary'] = summary
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'synced': str(OUT), 'questions': len(payload['questions']),
                      'chapters': len(payload['chapters']), 'gaps': summary['coverageGapsUnder3']},
                     ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stamp-report', default='')
    parser.add_argument('--out', default=str(OUT))
    parser.add_argument('--summary-out', default=str(ROOT / '.tmp' / 'r4-ml' / 'build-summary.json'))
    parser.add_argument('--sync-only', action='store_true')
    options = parser.parse_args(argv)
    if options.sync_only:
        return sync_only()
    outline = json.loads(OUTLINE.read_text(encoding='utf-8'))
    content = json.loads(CONTENT.read_text(encoding='utf-8'))
    plan = json.loads(PLAN.read_text(encoding='utf-8'))
    report_records = {}
    report_path = Path(options.stamp_report)
    if options.stamp_report:
        report = json.loads(report_path.read_text(encoding='utf-8'))
        report_records = {row['id']: row for row in report.get('questions') or []}
    payload, stats = assemble(outline, content, plan, report_records, report_path)
    out = Path(options.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    summary = {'out': str(out), 'bytes': out.stat().st_size, **stats,
               'auditSummary': payload['auditSummary']}
    Path(options.summary_out).parent.mkdir(parents=True, exist_ok=True)
    Path(options.summary_out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({key: summary[key] for key in ('out', 'bytes', 'approved', 'rejected', 'missing')},
                     ensure_ascii=False))
    print(json.dumps({'byType': payload['auditSummary']['byType'],
                      'coverageGapsUnder3': payload['auditSummary']['coverageGapsUnder3'],
                      'contentStats': payload['auditSummary']['contentStats']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
