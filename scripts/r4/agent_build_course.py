"""Assemble the R4 AI Agent course JSON (9 chapters / 48 nodes / 150 v2-audited questions).

Stages:
  candidate  -> .tmp/r4-agent/course-candidate.json (questions marked candidate_v2, local checks only)
  final      -> backend/xueya/data/redesign/courses/ai-agent.json with approved/rejected questions
                resolved from the merged qa-v2 report (rejected ones go to quarantinedQuestions,
                never into the published questions list)
  sync       -> re-align chapter questions with the top-level list after apply_question_audit
                --update-source rewrote top-level review/audit evidence (same body/content hash)

Every question in the output came from offline original authoring and only real qa-v2 audit
verdicts are recorded; nothing is marked approved without a matching audit record.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import content_hash, structural_check
from scripts.r4.agent_common import (AUDIT_DIR, COURSE_CATEGORY, COURSE_FILE, COURSE_ID, COURSE_NAME,
                                     WORK, course_sources, load_json, outline, outline_chapters,
                                     outline_nodes, write_json)
from backend.xueya.common import digest

PACK = WORK / 'content-pack.json'
ALL = WORK / 'questions-all.json'
CANDIDATE = WORK / 'course-candidate.json'
STATS = WORK / 'build-stats.json'
FINAL_REPORT = AUDIT_DIR / 'audit-v2-agent-r4-final.json'
OUTLINE_FILE = 'docs/redesign/第二轮整改/课程大纲/courses/08-ai-agent.json'

COURSE_DESCRIPTION = (
    '面向高年级本科生与研究生的 AI Agent 前沿课程，共 9 章 48 个知识点：从 Agent 的定义、组成与能力边界，'
    '到大模型基础（token/上下文/解码/提示/结构化输出）、工具调用、推理与规划（含 ReAct 循环）、记忆与 RAG、'
    '架构与工作流、协议与生态（MCP 2025-06-18 版概念、A2A 类协议概念）、评估与可观测性、'
    '安全伦理与部署实践。每个知识点含 L1 直观定义与例子、L2 原理与常见误区，配套原创单选、多选、填空、'
    '简答/设计题；全部题目经 qa-v2 独立求解与语义审核后发布。课程明确区分通用原理与具体工具/协议实现，'
    '工具版本以官方文档为准。'
)


def question_ids_by_node():
    questions = load_json(ALL)['questions']
    by_node = {}
    for question in questions:
        by_node.setdefault(question['nodeIds'][0], []).append(question)
    for node_id, items in by_node.items():
        items.sort(key=lambda item: int(item['id'].rsplit('-q', 1)[1]))
    return by_node


def build_candidate():
    pack = load_json(PACK)['nodes']
    by_node = question_ids_by_node()
    missing_content = [node['id'] for _chapter, node in outline_nodes() if node['id'] not in pack]
    if missing_content:
        raise SystemExit('missing content for: ' + ','.join(missing_content))
    chapters = []
    all_questions = []
    for chapter in outline_chapters():
        nodes = []
        for node in chapter['nodes']:
            content = pack[node['id']]
            nodes.append({'id': node['id'], 'title': node['title'], 'level': node['level'],
                          'kind': node['kind'], 'summary': node['summary'],
                          'goals': content['goals'], 'contentL1': content['contentL1'],
                          'contentL2': content['contentL2'], 'example': content['example'],
                          'misconceptions': content['misconceptions'],
                          'difficulty': content['difficulty'],
                          'recommendedTypes': node.get('recommendedTypes') or [],
                          'sourceRefs': node.get('sourceRefs') or []})
        chapter_questions = []
        for node in chapter['nodes']:
            chapter_questions.extend(by_node.get(node['id'], []))
        chapter_questions.sort(key=lambda item: item['id'])
        all_questions.extend(chapter_questions)
        chapters.append({'id': chapter['id'], 'title': chapter['title'], 'order': chapter['order'],
                         'prerequisites': chapter.get('prerequisites') or [],
                         'scope': chapter.get('scope'), 'summary': chapter['summary'],
                         'exam408': chapter.get('exam408') or {}, 'nodes': nodes,
                         'questions': chapter_questions})
    payload = {'course': course_block(), 'outline': outline_block(chapters),
               'chapters': chapters, 'questions': all_questions,
               'sources': course_sources(),
               'generatedBy': 'r4-agent: offline original authoring (no paid generation API)',
               'verifier': 'deepseek-v4.1-flash (OpenCode Go; qa-v2 independent solve + semantic review)',
               'auditReport': None,
               'buildTime': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'quarantinedQuestions': []}
    return payload


def course_block():
    return {'id': COURSE_ID, 'name': COURSE_NAME, 'category': COURSE_CATEGORY,
            'description': COURSE_DESCRIPTION, 'kind': 'platform_course',
            'visibility': 'public', 'status': 'published',
            'sourceRef': json.dumps({'outline': OUTLINE_FILE, 'license': 'original',
                                     'generator': 'r4-agent-offline-authoring'}, ensure_ascii=False)}


def outline_block(chapters):
    payload = outline()
    return {'file': OUTLINE_FILE, 'version': payload.get('version'),
            'chapters': len(chapters), 'nodes': sum(len(chapter['nodes']) for chapter in chapters)}


def apply_report(payload, report_path):
    report = load_json(report_path)
    records = {record['id']: record for record in report.get('questions') or []}
    approved, rejected, missing = [], [], []
    for question in payload['questions']:
        record = records.get(question['id'])
        if record is None:
            missing.append(question['id'])
            continue
        question = dict(question)
        question['audit'] = {
            'auditVersion': record.get('auditVersion', 'qa-v2.0'),
            'contentHash': record.get('contentHash'),
            'verdict': record.get('verdict'),
            'model': report.get('model'),
            'failureReasons': record.get('failureReasons') or [],
            'auditedAt': record.get('auditedAt') or report.get('generatedAt'),
            'report': Path(report_path).name,
        }
        if record.get('verdict') == 'approved':
            question['review'] = {'status': 'approved_v2',
                                  'method': 'qa-v2-independent+semantic',
                                  'auditVersion': 'qa-v2.0',
                                  'auditId': 'audit-' + digest([question['id'],
                                                                record.get('questionVersion') or 1,
                                                                record.get('contentHash'),
                                                                'qa-v2.0'])[:40],
                                  'rulesVersion': report.get('rulesVersion')}
            approved.append(question)
        else:
            rejected.append(question)
    payload['questions'] = approved
    payload['quarantinedQuestions'] = [
        {**question, 'retention': 'qa-v2 rejected; not published, kept as audit evidence'}
        for question in rejected]
    payload['auditReport'] = ('backend/xueya/data/redesign/audit/' + Path(report_path).name)
    # Rebuild chapter questions from the approved top-level list so both views stay identical.
    approved_by_id = {question['id']: question for question in approved}
    for chapter in payload['chapters']:
        chapter_questions = []
        for node in chapter['nodes']:
            chapter_questions.extend([question for question in approved
                                      if question['nodeIds'][0] == node['id']])
        chapter_questions.sort(key=lambda item: item['id'])
        chapter['questions'] = chapter_questions
    return missing


def validate_payload(payload, *, require_approved=False):
    errors = []
    questions = payload['questions']
    if require_approved:
        for question in questions:
            if (question.get('review') or {}).get('status') != 'approved_v2':
                errors.append('not-approved:' + question['id'])
    chapter_ids = [question['id'] for chapter in payload['chapters']
                   for question in chapter['questions']]
    top_ids = [question['id'] for question in questions]
    if chapter_ids != top_ids:
        errors.append('chapter-top-level-mismatch')
    known_nodes = {node['id'] for _chapter, node in outline_nodes()}
    for question in questions:
        node_id = (question.get('nodeIds') or [''])[0]
        if node_id not in known_nodes:
            errors.append('unknown-node:' + question['id'])
        check = structural_check(question)
        if not check.ok:
            errors.append('structural:' + question['id'] + ':' + ','.join(check.errors))
    for chapter in payload['chapters']:
        for node in chapter['nodes']:
            if not node['contentL1'] or not node['contentL2'] or not node['goals']:
                errors.append('empty-content:' + node['id'])
            known_sources = {source['id'] for source in payload['sources']}
            for ref in node['sourceRefs']:
                if ref not in known_sources:
                    errors.append('unknown-source:' + node['id'] + ':' + ref)
    per_node = {}
    for question in questions:
        per_node[question['nodeIds'][0]] = per_node.get(question['nodeIds'][0], 0) + 1
    below = {node_id: count for node_id, count in per_node.items() if count < 3}
    if below:
        errors.append('node-below-3:' + json.dumps(below, ensure_ascii=False))
    if len(payload['chapters']) != 9:
        errors.append('chapter-count:' + str(len(payload['chapters'])))
    leaf_count = sum(len(chapter['nodes']) for chapter in payload['chapters'])
    if leaf_count != 48:
        errors.append('leaf-count:' + str(leaf_count))
    return errors, per_node


def stats_of(payload, per_node):
    by_type = {}
    for question in payload['questions']:
        by_type[question['type']] = by_type.get(question['type'], 0) + 1
    chapter_stats = []
    for chapter in payload['chapters']:
        types = {}
        for question in chapter['questions']:
            types[question['type']] = types.get(question['type'], 0) + 1
        chapter_stats.append({'id': chapter['id'], 'title': chapter['title'],
                              'nodes': len(chapter['nodes']), 'questions': len(chapter['questions']),
                              'types': types})
    return {'chapters': len(payload['chapters']),
            'nodes': sum(len(chapter['nodes']) for chapter in payload['chapters']),
            'questions': len(payload['questions']),
            'approved': sum(1 for question in payload['questions']
                            if (question.get('review') or {}).get('status') == 'approved_v2'),
            'quarantined': len(payload['quarantinedQuestions']),
            'byType': by_type, 'perNode': per_node, 'chapterStats': chapter_stats,
            'minPerNode': min(per_node.values()) if per_node else 0,
            'maxPerNode': max(per_node.values()) if per_node else 0,
            'nodesCovered': len(per_node)}


def sync_chapters(course_file):
    payload = load_json(course_file)
    by_id = {question['id']: question for question in payload['questions']}
    mismatches = 0
    for chapter in payload['chapters']:
        chapter_questions = []
        for node in chapter['nodes']:
            chapter_questions.extend([by_id[question['id']] for question in payload['questions']
                                      if question['nodeIds'][0] == node['id']])
        chapter_questions.sort(key=lambda item: item['id'])
        if json.dumps(chapter_questions, ensure_ascii=False, sort_keys=True) != json.dumps(
                chapter['questions'], ensure_ascii=False, sort_keys=True):
            mismatches += 1
        chapter['questions'] = chapter_questions
    write_json(course_file, payload)
    print(json.dumps({'synced': str(course_file), 'chaptersChanged': mismatches,
                      'questions': len(payload['questions'])}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['candidate', 'final', 'sync'], default='candidate')
    parser.add_argument('--report', default=str(FINAL_REPORT))
    parser.add_argument('--write-file', action='store_true',
                        help='write the deliverable course file (final stage)')
    options = parser.parse_args(argv)
    if options.stage == 'sync':
        return sync_chapters(COURSE_FILE)
    payload = build_candidate()
    if options.stage == 'candidate':
        for question in payload['questions']:
            question.pop('review', None)
            question.pop('audit', None)
            question['review'] = {'status': 'candidate_v2', 'method': 'r4-agent-offline-authored'}
        errors, per_node = validate_payload(payload)
        write_json(CANDIDATE, payload)
        stats = stats_of(payload, per_node)
        stats['stage'] = 'candidate'
        stats['errors'] = errors
        write_json(STATS, stats)
        print(json.dumps({key: stats[key] for key in
                          ('stage', 'chapters', 'nodes', 'questions', 'byType', 'minPerNode',
                           'maxPerNode', 'nodesCovered')}, ensure_ascii=False, indent=2))
        if errors:
            print('ERRORS:', json.dumps(errors[:20], ensure_ascii=False, indent=1))
            return 1
        return 0
    # final stage
    missing = apply_report(payload, options.report)
    errors, per_node = validate_payload(payload, require_approved=True)
    stats = stats_of(payload, per_node)
    stats.update({'stage': 'final', 'errors': errors, 'missingAuditRecords': missing})
    if errors:
        write_json(STATS, stats)
        print(json.dumps(stats, ensure_ascii=False, indent=2)[:4000])
        print('ERRORS:', json.dumps(errors[:20], ensure_ascii=False, indent=1))
        return 1
    if options.write_file:
        write_json(COURSE_FILE, payload)
        stats['written'] = str(COURSE_FILE)
    write_json(STATS, stats)
    print(json.dumps({key: stats[key] for key in
                      ('stage', 'chapters', 'nodes', 'approved', 'quarantined', 'byType',
                       'minPerNode', 'maxPerNode', 'nodesCovered', 'written') if key in stats},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())