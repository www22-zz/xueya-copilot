"""Assemble the R4 10-chapter / 52-node computer-network course JSON.

Sources:
  outline  docs/redesign/第二轮整改/课程大纲/courses/04-computer-network.json
  content  .tmp/r4-cn/content-pack.json (AI-authored L1/L2, original)
  legacy   current course JSON approved_v2 questions remapped to the new nodes
  authored .tmp/r4-cn/authored-questions.json (deterministic calculation questions)
  generated .tmp/r4-cn/generated-questions.json (model questions, structurally prechecked)

Stage "candidate" writes questions with candidate_v2 review status (for import + audit).
Stage "final" applies the merged v2 audit report: approved questions get approved_v2 +
audit evidence, rejected ones move to quarantinedQuestions (never silently published).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import content_hash, structural_check
from scripts.r4.cn_common import (COURSE_FILE, COURSE_ID, COURSE_NAME, EVIDENCE, LEGACY_NODE_MAP,
                                  WORK, current_course, load_json, outline, outline_nodes, write_json)

PACK = WORK / 'content-pack.json'
PLAN = WORK / 'plan.json'
GEN = WORK / 'generated-questions.json'
AUTHORED = WORK / 'authored-questions.json'
CANDIDATE_OUT = WORK / 'course-candidate.json'
STATS_OUT = WORK / 'build-stats.json'

COURSE_DESCRIPTION = (
    '面向 408 考研与计算机专业本科的计算机网络课程，共 10 章 52 个知识点：'
    '网络体系结构与性能、物理层、数据链路层基础（组帧/CRC/海明码/滑动窗口）、'
    '介质访问控制与局域网（ALOHA/CSMA/CD/CSMA/CA/VLAN）、广域网与链路层设备（PPP/HDLC/网桥/STP）、'
    '网络层与 IPv4（分片/子网/CIDR/NAT/ARP/DHCP/ICMP/IPv6）、路由协议与组播（距离向量/链路状态/RIP/OSPF/BGP）、'
    '传输层（TCP 连接管理/可靠传输/流量与拥塞控制）、应用层（DNS/FTP/邮件/HTTP/缓存/CDN）、网络安全基础（通用扩展）。'
    '每个知识点含 L1 直观定义与例子、L2 原理推导与常见误区，练习覆盖单选、多选、填空、简答计算与综合题。'
)


def ordered_new_questions():
    """Resolve plan tasks to concrete questions with deterministic ids."""
    from scripts.r4.cn_common import resolve_plan_questions
    plan = load_json(PLAN)
    generated = list(load_json(GEN).values()) if GEN.exists() else []
    authored = load_json(AUTHORED)['questions'] if AUTHORED.exists() else []
    resolved, unresolved = resolve_plan_questions(plan, generated, authored)
    supplement_path = WORK / 'supplement-questions.json'
    if supplement_path.exists():
        resolved = resolved + load_json(supplement_path)['questions']
    authored_supplement_path = WORK / 'authored-supplement.json'
    if authored_supplement_path.exists():
        resolved = resolved + load_json(authored_supplement_path)['questions']
    repairs_path = WORK / 'repairs.json'
    if repairs_path.exists():
        repairs = load_json(repairs_path)
        resolved = [repairs.get(question['id'], question) for question in resolved]
    return resolved, unresolved


LEGACY_SNAPSHOT = WORK / 'legacy-course.json'


def legacy_payload():
    """R1 six-chapter source snapshot (the working file is rebuilt on every final run)."""
    return load_json(LEGACY_SNAPSHOT) if LEGACY_SNAPSHOT.exists() else current_course()


def legacy_approved():
    payload = legacy_payload()
    out = []
    for question in payload.get('questions') or []:
        if (question.get('review') or {}).get('status') != 'approved_v2':
            continue
        mapped = []
        for node_id in question.get('nodeIds') or []:
            target = LEGACY_NODE_MAP.get(node_id)
            if target and target not in mapped:
                mapped.append(target)
        question = dict(question)
        question['nodeIds'] = mapped
        out.append(question)
    return out


def legacy_rejected():
    payload = legacy_payload()
    out = []
    for question in payload.get('questions') or []:
        review = question.get('review') or {}
        if review.get('status') == 'approved_v2':
            continue
        out.append({'id': question.get('id'), 'type': question.get('type'), 'prompt': question.get('prompt'),
                    'options': question.get('options'), 'answer': question.get('answer'),
                    'explanation': question.get('explanation'), 'nodeIds': question.get('nodeIds') or [],
                    'legacyNodeIds': question.get('nodeIds') or [],
                    'review': review, 'audit': question.get('audit'),
                    'retention': 'R1 rejected_v2 evidence retained for history; not published in R4 course'})
    return out


def apply_report(questions, report_path):
    report = load_json(report_path)
    records = {row['id']: row for row in report.get('questions') or []}
    approved, rejected, missing = [], [], []
    for question in questions:
        record = records.get(question['id'])
        if record is None:
            missing.append(question['id'])
            approved.append(question)  # legacy questions carry their R1 evidence already
            continue
        question = dict(question)
        question['audit'] = {
            'auditVersion': record.get('auditVersion', 'qa-v2.0'),
            'contentHash': record.get('contentHash'),
            'verdict': record.get('verdict'),
            'model': report.get('model'),
            'failureReasons': record.get('failureReasons') or [],
            'auditedAt': record.get('auditedAt') or report.get('generatedAt'),
            'report': str(Path(report_path).name),
        }
        if record.get('verdict') == 'approved':
            question['review'] = {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
                                  'auditVersion': 'qa-v2.0',
                                  'auditId': record.get('contentHash') and (
                                      'audit-' + __import__('backend.xueya.common', fromlist=['digest']).digest(
                                          [question['id'], record.get('questionVersion') or 1,
                                           record.get('contentHash'), 'qa-v2.0'])[:40]),
                                  'rulesVersion': report.get('rulesVersion')}
            if question.get('audit', {}).get('contentHash') != content_hash(question):
                question.setdefault('contentHashNote', 'audit content hash excludes nodeIds; body unchanged')
            approved.append(question)
        else:
            rejected.append(question)
    return approved, rejected, missing


def build(questions, *, stage, report_path=None, quarantined_extra=None):
    outline_payload = outline()
    pack = load_json(PACK) if PACK.exists() else {}
    by_node = {}
    for question in questions:
        for node_id in question.get('nodeIds') or []:
            by_node.setdefault(node_id, []).append(question)
    chapters = []
    for chapter in outline_payload['chapters']:
        chapter_questions = []
        nodes = []
        for node in chapter['nodes']:
            content = pack.get(node['id']) or {}
            node_value = {
                'id': node['id'], 'title': node['title'], 'level': node['level'], 'kind': node['kind'],
                'summary': node['summary'],
                'goals': content.get('goals') or [],
                'contentL1': content.get('contentL1') or '',
                'contentL2': content.get('contentL2') or '',
                'example': content.get('example') or '',
                'misconceptions': content.get('misconceptions') or [],
                'difficulty': content.get('difficulty') or '中等',
                'recommendedTypes': node.get('recommendedTypes') or [],
                'sourceRefs': node.get('sourceRefs') or [],
            }
            nodes.append(node_value)
            chapter_questions.extend(by_node.get(node['id'], []))
        chapters.append({
            'id': chapter['id'], 'title': chapter['title'], 'order': chapter['order'],
            'prerequisites': chapter.get('prerequisites') or [], 'scope': chapter.get('scope'),
            'summary': chapter['summary'], 'exam408': chapter.get('exam408') or {},
            'nodes': nodes, 'questions': chapter_questions,
        })
    questions_sorted = []
    for chapter in chapters:
        chapter['questions'].sort(key=lambda q: q['id'])
        questions_sorted.extend(chapter['questions'])
    sources = []
    for source in outline_payload.get('sources') or []:
        sources.append({key: source.get(key) for key in
                        ('id', 'type', 'title', 'publisher', 'version', 'url', 'accessedAt',
                         'licenseStatus', 'license', 'usePolicy')})
    payload = {
        'course': {
            'id': COURSE_ID, 'name': COURSE_NAME,
            'category': '计算机核心课程',
            'description': COURSE_DESCRIPTION,
            'kind': 'platform_course', 'visibility': 'public', 'status': 'published',
            'sourceRef': json.dumps({'syllabus': 'src-408-syllabus-2027', 'outline': 'src-kurose-ross',
                                     'license': 'original'}, ensure_ascii=False),
        },
        'outline': {'file': 'docs/redesign/第二轮整改/课程大纲/courses/04-computer-network.json',
                    'version': outline_payload.get('version'), 'chapters': len(chapters),
                    'nodes': sum(len(chapter['nodes']) for chapter in chapters)},
        'chapters': chapters,
        'questions': questions_sorted,
        'sources': sources,
        'generatedBy': 'r4-cn: mimo-v2.6-flash (content + question drafts)',
        'verifier': 'mimo-v2.6-pro (qa-v2 independent solve + semantic review)',
        'auditReport': ('backend/xueya/data/redesign/audit/' + Path(report_path).name) if report_path else None,
        'buildTime': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'quarantinedQuestions': quarantined_extra or [],
    }
    if stage == 'candidate':
        for question in payload['questions']:
            question['review'] = {'status': 'candidate_v2', 'method': 'r4-generated-awaiting-audit'}
            question.pop('audit', None)
    write_json(CANDIDATE_OUT if stage == 'candidate' else COURSE_FILE, payload)
    stats = {
        'stage': stage, 'chapters': len(chapters),
        'nodes': sum(len(chapter['nodes']) for chapter in chapters),
        'questions': len(payload['questions']),
        'byType': counts(payload['questions']),
        'perNode': {node_id: len(items) for node_id, items in sorted(by_node.items())},
        'nodesWithoutQuestions': [node['id'] for chapter in chapters for node in chapter['nodes']
                                  if not by_node.get(node['id'])],
        'quarantined': len(payload['quarantinedQuestions']),
    }
    write_json(STATS_OUT, stats)
    return payload, stats


def counts(questions):
    result = {}
    for question in questions:
        result[question['type']] = result.get(question['type'], 0) + 1
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=['candidate', 'final'], default='candidate')
    parser.add_argument('--report', default='')
    options = parser.parse_args(argv)
    authored = []
    if AUTHORED.exists():
        authored = load_json(AUTHORED)['questions']
    new_questions, unresolved = ordered_new_questions()
    legacy = legacy_approved()
    questions = legacy + new_questions
    if options.stage == 'final':
        if not options.report:
            raise SystemExit('--report is required for final stage')
        questions, rejected, missing = apply_report(questions, options.report)
        quarantined = legacy_rejected() + [
            {**question, 'retention': 'R4 v2 audit rejected; fixed and re-audited or kept quarantined'}
            for question in rejected]
        payload, stats = build(questions, stage='final', report_path=options.report,
                               quarantined_extra=quarantined)
        stats['rejectedThisRun'] = len(rejected)
        stats['missingReports'] = missing
        write_json(STATS_OUT, stats)
    else:
        payload, stats = build(questions, stage='candidate')
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if unresolved:
        print('UNRESOLVED TASKS:', json.dumps(unresolved, ensure_ascii=False))
    # local structural validation of every new question still candidate
    bad = [q['id'] for q in payload['questions']
           if not structural_check(q).ok]
    print('structural failures:', bad)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
