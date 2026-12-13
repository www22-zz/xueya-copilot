# -*- coding: utf-8 -*-
"""R4 操作系统课程 JSON 构建脚本。

把课程大纲（10 章 55 节点）与 R4 撰写的 L1/L2 内容、新题、旧题节点重映射
组装成 backend/xueya/data/redesign/courses/operating-system.json，并把待审
新题按章导出为候选文件。审核通过后用 --stamp 把 approved_v2 审核记录写回。

用法：
  python -m scripts.r4.os_build_course --candidates-dir .tmp/r4-os/candidates
  python -m scripts.r4.os_build_course --stamp-report .tmp/r4-os/audit-merged.json
  python -m scripts.r4.os_build_course --sync-only
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTLINE = ROOT / 'docs' / 'redesign' / '第二轮整改' / '课程大纲' / 'courses' / '03-operating-system.json'
OLD_COURSE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'operating-system.json'
COURSE_ID = 'course-operating-system'

sys.path.insert(0, str(ROOT))
try:
    from scripts.r4.os_content_ch01_05 import NODE_CONTENT as CONTENT_A
except ImportError:  # pragma: no cover
    CONTENT_A = {}
try:
    from scripts.r4.os_content_ch07_10 import NODE_CONTENT as CONTENT_B
except ImportError:  # pragma: no cover
    CONTENT_B = {}

NODE_CONTENT = {**CONTENT_A, **CONTENT_B}


def load_new_questions():
    questions = []
    for name in ('os_questions_ch01_03', 'os_questions_ch04_06',
                 'os_questions_ch07_08', 'os_questions_ch09_10'):
        module = __import__('scripts.r4.' + name, fromlist=['QUESTIONS'])
        questions.extend(getattr(module, 'QUESTIONS', []))
    return questions


# 旧课程 6 章 36 节点 -> 新大纲 10 章 55 节点：默认映射
DEFAULT_OLD_NODE_MAP = {
    'os-c01-n1': 'os-c01-n01', 'os-c01-n2': 'os-c01-n02', 'os-c01-n3': 'os-c01-n03',
    'os-c01-n4': 'os-c01-n04', 'os-c01-n5': 'os-c10-n04', 'os-c01-n6': 'os-c01-n05',
    'os-c02-n1': 'os-c02-n01', 'os-c02-n2': 'os-c02-n01', 'os-c02-n3': 'os-c02-n03',
    'os-c02-n4': 'os-c02-n04', 'os-c02-n5': 'os-c02-n03', 'os-c02-n6': 'os-c02-n05',
    'os-c03-n1': 'os-c03-n01', 'os-c03-n2': 'os-c03-n02', 'os-c03-n3': 'os-c03-n03',
    'os-c03-n4': 'os-c03-n03', 'os-c03-n5': 'os-c03-n04', 'os-c03-n6': 'os-c03-n06',
    'os-c04-n1': 'os-c04-n01', 'os-c04-n2': 'os-c04-n02', 'os-c04-n3': 'os-c04-n04',
    'os-c04-n4': 'os-c04-n05', 'os-c04-n5': 'os-c04-n06', 'os-c04-n6': 'os-c04-n06',
    'os-c05-n1': 'os-c05-n01', 'os-c05-n2': 'os-c05-n04', 'os-c05-n3': 'os-c05-n02',
    'os-c05-n4': 'os-c05-n03', 'os-c05-n5': 'os-c05-n04', 'os-c05-n6': 'os-c05-n03',
    'os-c06-n1': 'os-c06-n01', 'os-c06-n2': 'os-c06-n02', 'os-c06-n3': 'os-c06-n04',
    'os-c06-n4': 'os-c06-n05', 'os-c06-n5': 'os-c06-n02', 'os-c06-n6': 'os-c06-n01',
}

# 逐题覆盖：旧节点内包含多个新节点主题时按题面重新归属
QUESTION_NODE_OVERRIDES = {
    'os-c02-n1-q2': 'os-c02-n02',
    'os-c02-n1-q3': 'os-c02-n02',
    'os-c03-n1-q3': 'os-c03-n03',
    'os-c03-n6-q2': 'os-c03-n02',
    'os-c05-n6-q1': 'os-c05-n02',
    'os-c05-n6-q2': 'os-c05-n04',
    'os-c06-n2-q4': 'os-c06-n03',
    'os-c06-n2-q5': 'os-c06-n03',
    'os-c06-n3-q2': 'os-c06-n03',
}


def audit_id_for(record):
    from backend.xueya.common import digest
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


def outline_leaf_ids(outline):
    return {node['id'] for chapter in outline['chapters'] for node in chapter['nodes']}


def old_questions_remapped(old, outline, new_ids):
    """把 R1 旧题按节点映射到 outline 节点 ID；对已是 outline ID 的题目保持幂等。"""
    valid = outline_leaf_ids(outline)
    kept = []
    rejected = []
    for question in old.get('questions') or []:
        if question.get('id') in new_ids:
            continue
        status = (question.get('review') or {}).get('status')
        if status != 'approved_v2':
            rejected.append({'id': question.get('id'), 'review': question.get('review')})
            continue
        question = dict(question)
        node = (question.get('nodeIds') or [None])[0]
        new_node = QUESTION_NODE_OVERRIDES.get(question.get('id')) or DEFAULT_OLD_NODE_MAP.get(node)
        if new_node is None and node in valid:
            new_node = node
        if not new_node or new_node not in valid:
            raise SystemExit('unmapped old question: %s (%s)' % (question.get('id'), node))
        question['nodeIds'] = [new_node]
        kept.append(question)
    return kept, rejected


def stamp_new_question(question, report_records, previous=None):
    record = report_records.get(question['id'])
    question = dict(question)
    question.setdefault('sourceType', 'ai_original')
    question.setdefault('licenseStatus', 'original')
    if record is None:
        prior_status = ((previous or {}).get('review') or {}).get('status')
        if prior_status in ('approved_v2', 'rejected_v2') and (previous or {}).get('audit'):
            for key in ('review', 'audit', 'previousReviews'):
                if key in previous:
                    question[key] = previous[key]
            return question
        question['review'] = {'status': 'candidate_v2', 'method': 'r4-generated-awaiting-audit'}
        return question
    previous_reviews = list((previous or {}).get('previousReviews') or [])
    if record.get('verdict') == 'approved':
        question['review'] = {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
                              'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                              'auditId': audit_id_for(record),
                              'rulesVersion': record.get('rulesVersion')}
        question['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                             'auditId': audit_id_for(record),
                             'contentHash': record.get('contentHash'),
                             'verdict': 'approved',
                             'model': record.get('model'),
                             'failureReasons': [],
                             'auditedAt': record.get('auditedAt')}
        if previous_reviews:
            question['previousReviews'] = previous_reviews
    else:
        question['review'] = {'status': 'rejected_v2', 'method': 'qa-v2-independent+semantic',
                              'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                              'auditId': audit_id_for(record),
                              'rulesVersion': record.get('rulesVersion')}
        question['audit'] = {'auditVersion': record.get('auditVersion', 'qa-v2.0'),
                             'auditId': audit_id_for(record),
                             'contentHash': record.get('contentHash'),
                             'verdict': 'rejected',
                             'model': record.get('model'),
                             'failureReasons': record.get('failureReasons') or [],
                             'auditedAt': record.get('auditedAt')}
    return question


def chapter_of(node_id):
    return node_id.rsplit('-n', 1)[0]


def assemble(outline, old, report_records=None, verbose=True):
    report_records = report_records or {}
    new_questions = load_new_questions()
    new_ids = {q['id'] for q in new_questions}
    old_questions, old_rejected = old_questions_remapped(old, outline, new_ids)
    # 若已有审核记录，保留 apply 写入的 previousReviews
    existing = {}
    if OLD_COURSE.exists():
        try:
            payload = json.loads(OLD_COURSE.read_text(encoding='utf-8'))
            existing = {q['id']: q for q in payload.get('questions') or []}
        except (ValueError, OSError):
            existing = {}
    stamped_new = []
    for question in new_questions:
        previous = existing.get(question['id']) or {}
        if 'previousReviews' in previous and question.get('review', {}).get('status') == 'approved_v2':
            pass
        stamped = stamp_new_question(question, report_records, previous)
        stamped_new.append(stamped)
    approved_new = [q for q in stamped_new if q['review']['status'] == 'approved_v2']
    rejected_new = [q for q in stamped_new if q['review']['status'] == 'rejected_v2']
    candidate_new = [q for q in stamped_new if q['review']['status'] == 'candidate_v2']

    all_questions = old_questions + approved_new
    by_node = {}
    for question in all_questions:
        for node_id in question.get('nodeIds') or []:
            by_node.setdefault(node_id, []).append(question)

    chapters = []
    missing_content = []
    for chapter in outline['chapters']:
        chapter_id = chapter['id']
        nodes = []
        for node in chapter['nodes']:
            content = NODE_CONTENT.get(node['id'])
            if not content:
                missing_content.append(node['id'])
                content = {'goals': [], 'contentL1': '', 'contentL2': '', 'example': '',
                           'misconceptions': [], 'difficulty': '基础'}
            nodes.append({
                'id': node['id'],
                'title': node['title'],
                'level': node['level'],
                'kind': node['kind'],
                'recommendedTypes': node.get('recommendedTypes') or [],
                'scope': chapter.get('scope', '408'),
                'summary': node.get('summary', ''),
                'goals': content.get('goals') or [],
                'contentL1': content.get('contentL1', ''),
                'contentL2': content.get('contentL2', ''),
                'example': content.get('example', ''),
                'misconceptions': content.get('misconceptions') or [],
                'difficulty': content.get('difficulty', '基础'),
                'sourceRefs': node.get('sourceRefs') or [],
            })
        chapter_questions = []
        coverage = {}
        for node in nodes:
            items = by_node.get(node['id'], [])
            coverage[node['id']] = len(items)
            chapter_questions.extend(items)
        chapters.append({
            'id': chapter_id,
            'title': chapter['title'],
            'order': chapter['order'],
            'prerequisites': chapter.get('prerequisites') or [],
            'scope': chapter.get('scope', '408'),
            'summary': chapter.get('summary', ''),
            'exam408': chapter.get('exam408') or {},
            'nodes': nodes,
            'questions': chapter_questions,
            'coverage': coverage,
        })

    type_counts = {}
    for question in all_questions:
        type_counts[question['type']] = type_counts.get(question['type'], 0) + 1
    leaf_total = sum(len(chapter['nodes']) for chapter in chapters)
    gaps = {node_id: count for node_id, count in
            ((node['id'], chapter['coverage'][node['id']]) for chapter in chapters for node in chapter['nodes']
             if chapter['coverage'][node['id']] < 3)}
    payload = {
        'course': {
            'id': COURSE_ID,
            'name': outline['name'],
            'category': '计算机基础',
            'description': '面向 408 与计算机专业本科的操作系统课程：概述与运行环境、进程线程、调度、同步互斥、死锁、内存管理、虚拟内存、文件管理、I/O 管理，并补充系统工程与虚拟化综合。共 10 章 55 个知识节点，含 L1 概念、L2 原理与计算、L3 综合练习。',
            'kind': 'platform_course',
            'visibility': 'public',
            'status': 'published',
            'sourceRef': json.dumps({'license': 'original',
                                     'generator': 'r4-os-content-agent',
                                     'outlineVersion': outline.get('version', '')},
                                    ensure_ascii=False),
            'exam408': {'covered': True, 'courseCode': '408',
                        'note': '课程题不自动获得 408 真题资格；408 范围以 outline 章节 exam408 标注为准。'},
        },
        'outline': {'id': outline['id'], 'version': outline.get('version'),
                    'generatedAt': outline.get('generatedAt'),
                    'chapters': len(chapters), 'nodes': leaf_total},
        'sources': build_sources(outline),
        'chapters': chapters,
        'questions': all_questions,
        'auditSummary': {
            'approvedQuestions': len(all_questions),
            'reusedApprovedFromR1': len(old_questions),
            'newlyApprovedInR4': len(approved_new),
            'newRejectedPendingRepair': len(rejected_new),
            'newCandidatesUnaudited': len(candidate_new),
            'leafNodes': leaf_total,
            'coverageGapsUnder3': gaps,
            'byType': type_counts,
        },
        'rejectedCandidates': [{'id': q['id'],
                                 'failureReasons': (q.get('audit') or {}).get('failureReasons') or []}
                                for q in rejected_new],
        'generatedBy': 'r4-os-content-agent',
        'verifier': 'mimo-v2.6-pro (qa-v2.0 independent+semantic)',
    }
    if verbose:
        print('assembled: chapters=%d leaves=%d questions=%d (reused=%d newApproved=%d newRejected=%d candidate=%d)'
              % (len(chapters), leaf_total, len(all_questions), len(old_questions),
                 len(approved_new), len(rejected_new), len(candidate_new)))
        if missing_content:
            print('missing content:', missing_content)
        if gaps:
            print('coverage gaps:', json.dumps(gaps, ensure_ascii=False))
    return payload, stamped_new, old_rejected


def write_candidates(candidates_dir, stamped_new):
    candidates_dir = Path(candidates_dir)
    candidates_dir.mkdir(parents=True, exist_ok=True)
    groups = {}
    for question in stamped_new:
        chapter = chapter_of((question.get('nodeIds') or ['os-c00'])[0])
        groups.setdefault(chapter, []).append(question)
    written = []
    for chapter, items in sorted(groups.items()):
        path = candidates_dir / ('%s.json' % chapter)
        path.write_text(json.dumps({'questions': [q for q in items if q['review']['status'] != 'approved_v2']},
                                   ensure_ascii=False, indent=2), encoding='utf-8')
        written.append({'group': chapter, 'candidates': sum(1 for q in items if q['review']['status'] != 'approved_v2'),
                        'approved': sum(1 for q in items if q['review']['status'] == 'approved_v2'),
                        'path': str(path)})
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default=str(OLD_COURSE))
    parser.add_argument('--stamp-report', default='')
    parser.add_argument('--candidates-dir', default='')
    parser.add_argument('--sync-only', action='store_true')
    options = parser.parse_args(argv)
    outline = json.loads(OUTLINE.read_text(encoding='utf-8'))
    old = json.loads(OLD_COURSE.read_text(encoding='utf-8')) if OLD_COURSE.exists() else {'questions': []}
    if options.sync_only:
        top = json.loads(OLD_COURSE.read_text(encoding='utf-8'))
        by_chapter = {}
        for question in top.get('questions') or []:
            for node_id in question.get('nodeIds') or []:
                by_chapter.setdefault(chapter_of(node_id), []).append(question)
        for chapter in top.get('chapters') or []:
            chapter['questions'] = by_chapter.get(chapter['id'], [])
            coverage = {}
            for node in chapter.get('nodes') or []:
                count = sum(1 for q in top.get('questions') or [] if node['id'] in (q.get('nodeIds') or []))
                coverage[node['id']] = count
            chapter['coverage'] = coverage
        OLD_COURSE.write_text(json.dumps(top, ensure_ascii=False, indent=2), encoding='utf-8')
        print('synced chapter question copies ->', OLD_COURSE)
        return 0
    report_records = {}
    if options.stamp_report:
        report = json.loads(Path(options.stamp_report).read_text(encoding='utf-8'))
        report_records = {row['id']: row for row in report.get('questions') or []}
    payload, stamped_new, old_rejected = assemble(outline, old, report_records)
    out_path = Path(options.out)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print('written:', out_path, out_path.stat().st_size, 'bytes')
    if options.candidates_dir:
        written = write_candidates(options.candidates_dir, stamped_new)
        print(json.dumps(written, ensure_ascii=False, indent=1))
    print(json.dumps(payload['auditSummary'], ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
