"""Import a reviewed AI-original paper as a private template into the catalog."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import digest, dumps, require, utc_now
from backend.xueya.database import Database

TEMPLATE_OWNER = 'ai-template'


def import_file(db, file_path):
    payload = json.loads(Path(file_path).read_text(encoding='utf-8'))
    require(payload.get('review', {}).get('status') == 'reviewed', 'AI_PAPER_NOT_REVIEWED')
    questions = payload.get('questions') or []
    require(len(questions) == 47 and sum(item.get('points', 0) for item in questions) == 150, 'AI_PAPER_BLUEPRINT_INVALID')
    existing = db.one('SELECT id FROM papers WHERE id=?', (payload['id'],))
    if existing:
        return {'status': 'exists', 'paper': payload['id']}
    created = utc_now()
    snapshot = digest([{'id': 'ai:' + payload['id'] + ':' + str(index), 'version': 1,
                        'prompt': item.get('prompt')} for index, item in enumerate(questions, start=1)])
    with db.transaction():
        db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (payload['id'], payload.get('blueprintId'), 'ai_original', None, TEMPLATE_OWNER, 'ready', 150, 180,
                    snapshot, dumps({'generatedBy': payload.get('generatedBy'), 'verifier': payload.get('verifier'),
                                     'generatedAt': payload.get('generatedAt'), 'review': payload.get('review'),
                                     'sourcePolicy': payload.get('sourcePolicy')}), created, created, 1))
        for position, item in enumerate(questions, start=1):
            question_id = 'ai:' + payload['id'] + ':' + str(position)
            body = {'id': question_id, 'type': item['type'], 'prompt': item['prompt'], 'subject': item['subject'],
                    'options': item.get('options'), 'parts': item.get('parts')}
            db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                       (payload['id'], position, question_id, 1, item['points'], dumps(body)))
            db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                       (payload['id'], question_id, dumps(item.get('answer')),
                        dumps(item.get('parts')) if item.get('parts') else None))
    return {'status': 'inserted', 'paper': payload['id'], 'questions': len(questions),
            'owner': TEMPLATE_OWNER, 'snapshot': snapshot}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', default='')
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--migrate', action='store_true')
    options = parser.parse_args(argv)
    files = sorted((Path('backend/xueya/data/redesign/ai-exams')).glob('*.json')) if not options.file else [Path(options.file)]
    require(files, 'NO_AI_EXAM_FILE')
    database = Database(Path(options.data_dir) / 'workspace.sqlite')
    try:
        if not schema_ready(database):
            require(options.migrate, 'CATALOG_SCHEMA_NOT_APPLIED')
            apply_schema(database)
        CatalogRepository(database).ensure_schema()
        results = [import_file(database, path) for path in files]
        print(json.dumps(results, ensure_ascii=False, indent=2))
    finally:
        database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
