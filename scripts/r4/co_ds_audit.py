"""Run the real-API v2 audit for R4 DS/CO authored questions and merge reports.

Usage:
  python -m scripts.r4.co_ds_audit --course ds --mode pilot --limit 4
  python -m scripts.r4.co_ds_audit --course ds --mode full
  python -m scripts.r4.co_ds_audit --course co --mode full
  python -m scripts.r4.co_ds_audit --course ds --mode merge
Cache: scripts.audit_questions_v2 caches solve/review calls by content hash under
.tmp/qa-audit/cache, so reruns only pay for new content.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.audit_questions_v2 import run
from scripts.r4.co_ds_common import AUDIT, COURSE_INFO, WORK_CO, WORK_DS, load_json, write_json
from backend.xueya.question_audit import content_hash

WORKS = {'ds': WORK_DS, 'co': WORK_CO}


def candidates(key):
    questions = load_json(WORKS[key] / 'questions.json')['questions']
    return questions


def report_name(key, tag):
    return COURSE_INFO[key]['report_prefix'] + '-' + tag + '.json'


def out_path(key, tag):
    return AUDIT / report_name(key, tag)


def run_audit(key, *, limit=0, ids=None, tag=None, batch_size=2, workers=2):
    items = candidates(key)
    if ids:
        wanted = set(ids)
        items = [item for item in items if item['id'] in wanted]
    elif limit:
        items = items[:limit]
    tag = tag or ('batch-' + time.strftime('%H%M%S'))
    target = out_path(key, tag)
    print(json.dumps({'course': key, 'questions': len(items), 'out': str(target),
                      'batchSize': batch_size, 'workers': workers}, ensure_ascii=False), flush=True)
    run(items, batch_size=batch_size, workers=workers, out=str(target))
    return target


def merge(key, *tags):
    """Merge audit reports by question id, keeping the most recent verdict.

    Rejected-then-approved retries must end approved; this function reports conflicts
    explicitly instead of silently preferring one side.
    """
    files = sorted(path for path in AUDIT.glob(COURSE_INFO[key]['report_prefix'] + '-*.json')
                   if '-merged' not in path.name)
    if tags:
        files = [path for path in files if any(tag in path.name for tag in tags)]
    current = {item['id']: content_hash(item)
               for item in load_json(WORKS[key] / 'questions.json')['questions']}
    records = {}
    order = []
    for path in files:
        payload = load_json(path)
        for record in payload.get('questions') or []:
            question_id = record.get('id')
            if not question_id:
                continue
            previous = records.get(question_id)
            if previous is None:
                order.append(question_id)
            # A record only describes the current content when its hash still matches;
            # keep the newest matching record (otherwise the newest record at all).
            records[question_id] = {
                'record': record, 'report': path.name,
                'hashMatch': bool(record.get('contentHash') == current.get(question_id)),
                'chosen': previous.get('chosen') if previous else None,
                'approvedEver': (previous or {}).get('approvedEver', False) or record.get('verdict') == 'approved'}
            item = records[question_id]
            if item['hashMatch']:
                item['chosen'] = record
    merged = []
    for question_id in order:
        item = records[question_id]
        record = dict(item['chosen'] or item['record'])
        record['mergedFrom'] = item['report']
        record['approvedEver'] = item['approvedEver']
        record['contentHashCurrent'] = bool(record.get('contentHash') == current.get(question_id))
        merged.append(record)
    totals = {'total': len(merged),
              'approved': sum(1 for item in merged if item['verdict'] == 'approved'),
              'rejected': sum(1 for item in merged if item['verdict'] != 'approved'),
              'approvedEver': sum(1 for item in merged if item['approvedEver'])}
    report = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
              'model': 'mimo-v2.6-pro', 'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'files': [path.name for path in files], **totals, 'questions': merged}
    target = out_path(key, 'merged')
    write_json(target, report)
    rejects = [{'id': item['id'], 'reasons': item.get('failureReasons')} for item in merged if item['verdict'] != 'approved']
    print(json.dumps({'merged': str(target), **totals, 'rejects': rejects}, ensure_ascii=False, indent=1))
    return report


def retry_loop(key, ids, *, attempts=5, tag='retry-loop', batch_size=2, workers=2, sleep=15):
    """Audit the given ids, retrying batches that fail with transient API errors (e.g. 402).

    Each pass covers the whole id list (successful batches are served from the audit cache,
    so retries only pay for batches that never completed).
    """
    target = out_path(key, tag)
    for attempt in range(1, attempts + 1):
        print(json.dumps({'attempt': attempt, 'tag': tag, 'ids': len(ids)}, ensure_ascii=False), flush=True)
        items = [item for item in candidates(key) if item['id'] in set(ids)]
        run(items, batch_size=batch_size, workers=workers, out=str(target))
        if target.exists():
            report = load_json(target)
            got = {record['id'] for record in report.get('questions') or []}
            missing = [question_id for question_id in ids if question_id not in got]
            print(json.dumps({'attempt': attempt, 'audited': len(got), 'missing': missing}, ensure_ascii=False), flush=True)
            if not missing:
                return report
        time.sleep(sleep)
    return load_json(target) if target.exists() else {'questions': []}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', required=True, choices=['ds', 'co'])
    parser.add_argument('--mode', required=True, choices=['pilot', 'full', 'retry', 'merge', 'retryloop'])
    parser.add_argument('--attempts', type=int, default=5)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--ids', default='')
    parser.add_argument('--tag', default='')
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    options = parser.parse_args(argv)
    if options.mode == 'merge':
        merge(options.course)
        return 0
    ids = [x.strip() for x in options.ids.split(',') if x.strip()]
    if options.mode == 'retryloop':
        retry_loop(options.course, ids, attempts=options.attempts,
                   tag=options.tag or 'retry-loop', batch_size=options.batch_size,
                   workers=options.workers)
        return 0
    run_audit(options.course, limit=options.limit if options.mode == 'pilot' else 0,
              ids=ids or None, tag=options.tag or None,
              batch_size=options.batch_size, workers=options.workers)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
