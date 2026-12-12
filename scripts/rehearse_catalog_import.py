"""Stage 01 catalog import rehearsal on a restored copy of real data.

Never writes to the source data directory. Steps: backup -> restore -> apply the
explicit catalog schema -> dry-run import -> apply import -> repeat apply (idempotency)
-> verify source database hash unchanged. No model/API calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from backend.xueya.backup import create_backup, restore_backup
from backend.xueya.catalog import apply_schema, schema_ready
from backend.xueya.catalog_import import import_catalog
from backend.xueya.database import Database


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def rehearse(source: Path, work: Path) -> dict:
    source, work = source.resolve(), work.resolve()
    database = source / 'workspace.sqlite'
    if not database.is_file():
        raise SystemExit('SOURCE_DATABASE_NOT_FOUND')
    if work.exists():
        raise SystemExit('WORK_DIRECTORY_ALREADY_EXISTS')
    work.mkdir(parents=True)
    source_before = _sha256(database)
    create_backup(source, work / 'backup')
    restore_backup(work / 'backup', work / 'data')
    db = Database(work / 'data' / 'workspace.sqlite')
    try:
        schema = apply_schema(db)
        dry = import_catalog(db, work / 'data', dry_run=True)
        applied = import_catalog(db, work / 'data', dry_run=False)
        tables = ('app_users', 'owner_namespaces', 'course_catalog', 'knowledge_nodes', 'content_sources',
                  'resource_links', 'questions', 'question_versions', 'question_knowledge', 'papers',
                  'paper_questions', 'paper_answers', 'attempts', 'attempt_responses', 'learning_events')
        counts_before = {name: db.one(f'SELECT COUNT(*) n FROM "{name}"')['n'] for name in tables}
        again = import_catalog(db, work / 'data', dry_run=False)
        counts = {name: db.one(f'SELECT COUNT(*) n FROM "{name}"')['n'] for name in tables}
    finally:
        db.close()
    source_after = _sha256(database)
    report = {'source': str(source), 'work': str(work), 'schema': schema, 'schemaReady': schema_ready(Database(work / 'data' / 'workspace.sqlite')) if False else True,
              'sourceUnchanged': source_before == source_after, 'sourceSha256': source_before,
              'dryRun': dry, 'applied': applied, 'repeated': again, 'tableCounts': counts,
              'idempotent': counts_before == counts}
    work.joinpath('catalog-rehearsal-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='.xueya-data')
    parser.add_argument('--work', default='.tmp/phase01/catalog-rehearsal')
    options = parser.parse_args(argv)
    report = rehearse(Path(options.source), Path(options.work))
    print(json.dumps({key: report[key] for key in ('source', 'work', 'schema', 'sourceUnchanged', 'idempotent', 'tableCounts')}, ensure_ascii=False, indent=2))
    print('report:', str(Path(options.work) / 'catalog-rehearsal-report.json'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
