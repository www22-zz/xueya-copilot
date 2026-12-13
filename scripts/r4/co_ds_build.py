"""Build R4 course JSON for data-structures / computer-organization.

Adds four new outline nodes per course, deepens shallow node content, and appends
the authored questions whose v2 audit verdict is approved. Rejected questions are
recorded in chapter.rejectedQuestions (never published) and kept out of the
question pool. Old question bodies/versions are left untouched.

Usage:
  python -m scripts.r4.co_ds_build --course ds            # dry-run, prints summary
  python -m scripts.r4.co_ds_build --course ds --write
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4 import co_content, ds_content
from scripts.r4.co_ds_common import AUDIT, COURSE_INFO, WORK_CO, WORK_DS, load_json, write_json
from backend.xueya.question_audit import content_hash

CONTENT = {'ds': ds_content, 'co': co_content}
WORKS = {'ds': WORK_DS, 'co': WORK_CO}


def merged_report(key):
    return load_json(AUDIT / (COURSE_INFO[key]['report_prefix'] + '-merged.json'))


def approved_ids(key):
    """Split audit records into approved (content hash still current) and rejected.

    A record whose contentHash no longer matches the authored question body is stale
    (the question was rewritten after the audit) and must stay pending: it is neither
    published nor recorded as rejected.
    """
    report = merged_report(key)
    approved, rejected, stale = {}, {}, {}
    for item in report.get('questions') or []:
        question_id = item['id']
        if item.get('verdict') == 'approved':
            approved[question_id] = item
        else:
            rejected[question_id] = item
    return approved, rejected


def review_block(record):
    return {'status': 'approved_v2', 'method': 'qa-v2-independent+semantic',
            'auditVersion': record.get('auditVersion', 'qa-v2.0'),
            'auditId': 'audit-' + __import__('hashlib').sha256(
                json.dumps([record['id'], record.get('questionVersion'), record.get('contentHash'),
                            record.get('auditVersion', 'qa-v2.0')], ensure_ascii=False).encode()).hexdigest()[:40],
            'rulesVersion': record.get('rulesVersion')}


def audit_block(record, review):
    return {'auditVersion': record.get('auditVersion', 'qa-v2.0'), 'auditId': review['auditId'],
            'contentHash': record.get('contentHash'), 'verdict': 'approved',
            'model': record.get('model'), 'failureReasons': record.get('failureReasons') or [],
            'auditedAt': record.get('auditedAt') or ''}


def nonempty(value):
    return bool(str(value or '').strip())


def validate_question(item):
    problems = []
    if not nonempty(item.get('prompt')):
        problems.append('no-prompt')
    if item.get('type') in ('single', 'multiple') and not item.get('options'):
        problems.append('no-options')
    if item.get('type') in ('fill', 'single', 'multiple') and item.get('answer') in (None, '', []):
        problems.append('no-answer')
    if item.get('type') == 'short':
        parts = item.get('parts') or []
        if len(parts) < 2:
            problems.append('short-parts')
        for part in parts:
            if not nonempty(part.get('reference')):
                problems.append('part-reference')
    if not nonempty(item.get('explanation')):
        problems.append('no-explanation')
    return problems


def add_nodes(course, key):
    """Idempotent: add the new outline nodes, or refresh them when already present."""
    content_module = CONTENT[key]
    added = []
    for chapter in course['chapters']:
        for node in content_module.NEW_NODES.get(chapter['id'], []):
            existing = next((item for item in chapter['nodes'] if item['id'] == node['id']), None)
            if existing is not None:
                existing.update(node)
            else:
                chapter['nodes'].append(node)
            added.append(node['id'])
    return added


def deepen_nodes(course, key):
    content_module = CONTENT[key]
    touched = []
    for chapter in course['chapters']:
        for node in chapter['nodes']:
            patch = content_module.DEEPEN.get(node['id'])
            if not patch:
                continue
            note = patch.get('insertContent') or ''
            if note and note not in (node.get('contentL2') or ''):
                node['contentL2'] = (node.get('contentL2') or '') + '\n\n' + note
                touched.append(node['id'])
    return touched


def _drop_previous_r4(course):
    """Idempotent rebuild: drop questions this builder appended in an earlier pass."""
    def ours(item):
        return '-r4q' in str(item.get('id') or '')
    course['questions'] = [item for item in course.get('questions') or [] if not ours(item)]
    for chapter in course['chapters']:
        chapter['questions'] = [item for item in chapter.get('questions') or [] if not ours(item)]
        chapter['rejectedQuestions'] = [item for item in chapter.get('rejectedQuestions') or [] if not ours(item)]
        for node in chapter['nodes']:
            pass


def append_questions(course, key):
    _drop_previous_r4(course)
    questions = load_json(WORKS[key] / 'questions.json')['questions']
    approved, rejected = approved_ids(key)
    current = {item['id']: content_hash(item) for item in questions}
    approved = {question_id: record for question_id, record in approved.items()
                if record.get('contentHash') == current.get(question_id)}
    rejected = {question_id: record for question_id, record in rejected.items()
                if record.get('contentHash') == current.get(question_id)}
    pending = [item['id'] for item in questions
               if item['id'] not in approved and item['id'] not in rejected]
    chapters = {chapter['id']: chapter for chapter in course['chapters']}
    node_chapter = {}
    for chapter in course['chapters']:
        for node in chapter['nodes']:
            node_chapter[node['id']] = chapter['id']
    pool = course.setdefault('questions', [])
    existing = {item['id'] for item in pool}
    accepted, rejected_items, problems = [], [], []
    for item in questions:
        question_id = item['id']
        node = item['nodeIds'][0]
        chapter_id = node_chapter.get(node)
        if chapter_id is None:
            problems.append({'id': question_id, 'reason': 'node-not-in-course'})
            continue
        if question_id in existing:
            problems.append({'id': question_id, 'reason': 'duplicate-id'})
            continue
        local = validate_question(item)
        if local:
            problems.append({'id': question_id, 'reason': 'invalid', 'detail': local})
            continue
        record = approved.get(question_id)
        if record is None:
            if question_id in pending:
                continue
            reasons = (rejected.get(question_id) or {}).get('failureReasons') or ['no-approved-record']
            rejected_items.append({'id': question_id, 'reason': reasons})
            continue
        review = review_block(record)
        value = dict(item)
        value['review'] = review
        value['audit'] = audit_block(record, review)
        accepted.append((chapter_id, value))
        existing.add(question_id)
    for chapter_id, value in accepted:
        pool.append(value)
        chapters[chapter_id].setdefault('questions', []).append(value)
    for item in rejected_items:
        chapter_id = node_chapter.get(item['id'].rsplit('-r4q', 1)[0])
        # rejected ids keep their node via the questions file lookup
        source = next((q for q in questions if q['id'] == item['id']), None)
        if source is not None:
            chapter_id = node_chapter.get(source['nodeIds'][0])
        if chapter_id:
            chapters[chapter_id].setdefault('rejectedQuestions', []).append(item)
    # Recompute coverage per node as the number of questions mapped to it inside the chapter.
    for chapter in course['chapters']:
        coverage = {}
        for node in chapter['nodes']:
            coverage[node['id']] = sum(1 for q in chapter.get('questions') or []
                                       if node['id'] in (q.get('nodeIds') or []))
        chapter['coverage'] = coverage
    return {'accepted': len(accepted), 'rejected': len(rejected_items), 'problems': problems,
            'rejectedIds': [item['id'] for item in rejected_items],
            'pendingAuditIds': pending}


def build(key, write=False):
    info = COURSE_INFO[key]
    course = load_json(info['file'])
    added = add_nodes(course, key)
    deepened = deepen_nodes(course, key)
    appended = append_questions(course, key)
    summary = {'course': info['id'], 'newNodes': added, 'deepenedNodes': deepened,
               'questions': appended,
               'questionsBefore': len(course.get('questions') or []) - appended['accepted'],
               'questionsAfter': len(course.get('questions') or []),
               'leaves': sum(len(chapter['nodes']) for chapter in course['chapters']),
               'chapters': len(course['chapters'])}
    if write:
        if appended['problems']:
            raise SystemExit(json.dumps({'refusing-to-write': appended['problems']}, ensure_ascii=False))
        write_json(info['file'], course)
        summary['written'] = str(info['file'])
    write_json(WORKS[key] / 'build-summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', required=True, choices=['ds', 'co'])
    parser.add_argument('--write', action='store_true')
    options = parser.parse_args(argv)
    build(options.course, write=options.write)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
