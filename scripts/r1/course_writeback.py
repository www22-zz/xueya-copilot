"""Write approved R1 course repairs back into the course JSON sources.

Two modes:
  content      - replace the approved questions' content in the top-level questions
                 array and in the per-chapter questions copies; add the new version.
  sync-chapters- after apply_question_audit --update-source refreshed the top-level
                 review/audit blocks, copy the refreshed content+review into the
                 chapter copies.

Only approved ids from the merged report are touched. Every other question and
every other top-level key is asserted byte-identical after the rewrite.

Usage:
  python -m scripts.r1.course_writeback --mode content --report <merged.json> \
      --candidates .tmp/r1-course/repairs_co.json .tmp/r1-course/repairs_ds.json
  python -m scripts.r1.course_writeback --mode sync-chapters --report <merged.json> \
      --candidates .tmp/r1-course/repairs_co.json .tmp/r1-course/repairs_ds.json
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COURSES = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'
CONTENT_FIELDS = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                  'difficulty', 'sourceType', 'licenseStatus')
CHAPTER_FIELDS = ('type', 'prompt', 'options', 'answer', 'explanation', 'id', 'nodeIds',
                  'sourceType', 'licenseStatus', 'review')


def load_approved(report_path):
    report = json.loads(Path(report_path).read_text(encoding='utf-8'))
    return {record['id'] for record in report['questions'] if record['verdict'] == 'approved'}


def load_candidates(paths):
    candidates = {}
    for path in paths:
        payload = json.loads(Path(path).read_text(encoding='utf-8'))
        for question in payload['questions']:
            candidates[question['id']] = question
    return candidates


def find_chapter_copy(payload, question_id):
    for chapter in payload.get('chapters') or []:
        for index, question in enumerate(chapter.get('questions') or []):
            if question.get('id') == question_id:
                return chapter, index
    return None, None


def write_payload(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def assert_only_targets_changed(name, before, after, approved_ids, *, skip_top=False):
    problems = []
    if not skip_top:
        ids_before = [q.get('id') for q in before.get('questions') or []]
        ids_after = [q.get('id') for q in after.get('questions') or []]
        if ids_before != ids_after:
            problems.append({'file': name, 'issue': 'top-level-id-list-changed'})
        for old, new in zip(before.get('questions') or [], after.get('questions') or []):
            if old.get('id') in approved_ids:
                continue
            if old != new:
                problems.append({'file': name, 'issue': 'non-target-top-question-changed', 'id': old.get('id')})
    chapters_before = before.get('chapters') or []
    chapters_after = after.get('chapters') or []
    if len(chapters_before) != len(chapters_after):
        problems.append({'file': name, 'issue': 'chapter-count-changed'})
    for chapter_old, chapter_new in zip(chapters_before, chapters_after):
        for key in chapter_old:
            if key == 'questions':
                continue
            if chapter_old.get(key) != chapter_new.get(key):
                problems.append({'file': name, 'issue': 'chapter-field-changed',
                                 'chapter': chapter_old.get('id'), 'key': key})
        old_questions = chapter_old.get('questions') or []
        new_questions = chapter_new.get('questions') or []
        if len(old_questions) != len(new_questions):
            problems.append({'file': name, 'issue': 'chapter-question-count-changed',
                             'chapter': chapter_old.get('id')})
        for old, new in zip(old_questions, new_questions):
            if old.get('id') in approved_ids:
                continue
            if old != new:
                problems.append({'file': name, 'issue': 'non-target-chapter-question-changed',
                                 'id': old.get('id'), 'chapter': chapter_old.get('id')})
    for key in before:
        if key in ('questions', 'chapters'):
            continue
        if before.get(key) != after.get(key):
            problems.append({'file': name, 'issue': 'top-level-field-changed', 'key': key})
    return problems


def content_mode(candidates, approved_ids):
    summary = {}
    problems = []
    by_file = {}
    for qid in approved_ids:
        candidate = candidates[qid]
        by_file.setdefault(candidate['_meta']['courseFile'], []).append(qid)
    for file_name, ids in sorted(by_file.items()):
        path = COURSES / file_name
        payload = json.loads(path.read_text(encoding='utf-8'))
        before = copy.deepcopy(payload)
        for qid in ids:
            candidate = candidates[qid]
            target = next((q for q in payload['questions'] if q.get('id') == qid), None)
            if target is None:
                problems.append({'file': file_name, 'issue': 'top-question-missing', 'id': qid})
                continue
            for field in CONTENT_FIELDS:
                if field in candidate:
                    target[field] = candidate[field]
            target['version'] = candidate['version']
            if 'verification' in candidate:
                target['verification'] = copy.deepcopy(candidate['verification'])
            chapter, index = find_chapter_copy(payload, qid)
            if chapter is None:
                problems.append({'file': file_name, 'issue': 'chapter-copy-missing', 'id': qid})
                continue
            copy_question = chapter['questions'][index]
            for field in CONTENT_FIELDS:
                if field in candidate:
                    copy_question[field] = candidate[field]
            copy_question['nodeIds'] = list(target.get('nodeIds') or [])
            summary.setdefault(file_name, {'topLevel': 0, 'chapterCopies': 0, 'ids': []})
            summary[file_name]['topLevel'] += 1
            summary[file_name]['chapterCopies'] += 1
            summary[file_name]['ids'].append(qid)
        problems.extend(assert_only_targets_changed(file_name, before, payload, set(ids)))
        write_payload(path, payload)
        print(json.dumps({'file': file_name, 'written': len(ids)}, ensure_ascii=False))
    return summary, problems


def sync_mode(candidates, approved_ids):
    summary = {}
    problems = []
    by_file = {}
    for qid in approved_ids:
        by_file.setdefault(candidates[qid]['_meta']['courseFile'], []).append(qid)
    for file_name, ids in sorted(by_file.items()):
        path = COURSES / file_name
        payload = json.loads(path.read_text(encoding='utf-8'))
        before = copy.deepcopy(payload)
        synced = 0
        for qid in ids:
            target = next((q for q in payload['questions'] if q.get('id') == qid), None)
            chapter, index = find_chapter_copy(payload, qid)
            if target is None or chapter is None:
                problems.append({'file': file_name, 'issue': 'missing-target-or-copy', 'id': qid})
                continue
            copy_question = chapter['questions'][index]
            for field in CHAPTER_FIELDS:
                if field in copy_question and field in target:
                    copy_question[field] = copy.deepcopy(target[field])
            synced += 1
        # The only top-level changes allowed here are the review/audit blocks that
        # apply_question_audit wrote; the content itself must already match.
        problems.extend(assert_only_targets_changed(file_name, before, payload, set(ids)))
        write_payload(path, payload)
        summary[file_name] = {'syncedChapterCopies': synced}
        print(json.dumps({'file': file_name, 'synced': synced}, ensure_ascii=False))
    return summary, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', required=True, choices=['content', 'sync-chapters'])
    parser.add_argument('--report', required=True)
    parser.add_argument('--candidates', nargs='+', required=True)
    options = parser.parse_args(argv)
    approved_ids = load_approved(options.report)
    candidates = load_candidates(options.candidates)
    missing = [qid for qid in approved_ids if qid not in candidates]
    if missing:
        raise SystemExit(json.dumps({'missingCandidates': missing}))
    if options.mode == 'content':
        summary, problems = content_mode(candidates, approved_ids)
    else:
        summary, problems = sync_mode(candidates, approved_ids)
    public = {name: {key: value for key, value in item.items()}
              for name, item in summary.items()}
    print(json.dumps({'mode': options.mode, 'approved': len(approved_ids),
                      'summary': public, 'problems': problems,
                      'ok': not problems}, ensure_ascii=False, indent=1))
    return 0 if not problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
