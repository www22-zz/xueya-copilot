"""Import approved AI-original 408 questions into the opt-in catalog."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import AppError, dumps, require, utc_now
from backend.xueya.database import Database


class _Rollback(Exception):
    pass


def import_file(db, path, *, dry_run=True):
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    questions = payload.get('questions') or []
    repo = CatalogRepository(db).ensure_schema()
    counts = {'inserted': 0, 'unchanged': 0, 'conflicts': 0, 'bySubject': {}}
    try:
        with db.transaction():
            for item in questions:
                subject = item.get('subject')
                counts['bySubject'].setdefault(subject, {})
                value = {'id': item['id'], 'type': item['type'], 'prompt': item['prompt'],
                         'options': item.get('options'), 'parts': item.get('parts'),
                         'answer': item.get('answer'), 'explanation': item.get('explanation', ''),
                         'difficulty': item.get('difficulty', '中等'), 'subject': subject,
                         'topic': item.get('topic', ''), 'sourceType': 'ai_original',
                         'sourceRef': dumps({'generated': True, 'review': item.get('review')}),
                         'visibility': 'public_fixed', 'scene': 'exam408', 'reviewStatus': 'approved',
                         'licenseStatus': 'original', 'createdAt': utc_now(), 'knowledge': []}
                try:
                    result = repo.add_question(value)
                except AppError as error:
                    if error.code == 'QUESTION_ID_CONFLICT':
                        counts['conflicts'] += 1
                        continue
                    raise
                if result['status'] == 'inserted':
                    counts['inserted'] += 1
                    bucket = counts['bySubject'][subject]
                    bucket[item['type']] = int(bucket.get(item['type']) or 0) + 1
                    review = item.get('review') or {}
                    db.execute('INSERT OR REPLACE INTO question_reviews(id,question_id,question_version,reviewer,method,result,independent_answer,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                               ('review-' + item['id'], item['id'], result['version'],
                                str(review.get('verifierModel', 'unknown')),
                                str(review.get('method', 'independent-solve-v1')), 'approved',
                                dumps(review.get('independentAnswer')), dumps(review),
                                review.get('verifiedAt') or utc_now()))
                else:
                    counts['unchanged'] += 1
            if dry_run:
                raise _Rollback()
    except _Rollback:
        counts['dryRun'] = True
        return counts
    counts['dryRun'] = False
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', default='backend/xueya/data/redesign/exam408-generated.json')
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--migrate', action='store_true')
    options = parser.parse_args(argv)
    database = Database(Path(options.data_dir) / 'workspace.sqlite')
    try:
        if not schema_ready(database):
            require(options.migrate, 'CATALOG_SCHEMA_NOT_APPLIED')
            apply_schema(database)
        result = import_file(database, options.file, dry_run=not options.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
