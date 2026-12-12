"""Rehearse a consistent backup -> restore -> app-start read against a data copy.

Never writes to the source data directory. Source is only opened read-only by the
existing backup API (SQLite online backup + checksummed file copies). The restored
copy is started with auto imports disabled and no paid provider calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.backup import create_backup, restore_backup
from backend.xueya.config import Config


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _table_counts(filename: Path) -> dict:
    connection = sqlite3.connect(filename.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] for name in names}
    finally:
        connection.close()


def _entity_kinds(filename: Path) -> dict:
    connection = sqlite3.connect(filename.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        return {f'{user}|{kind}|{deleted}': count for user, kind, deleted, count in connection.execute(
            'SELECT user_id, kind, deleted, COUNT(*) FROM entities GROUP BY user_id, kind, deleted')}
    finally:
        connection.close()


def rehearse(source: Path, work: Path) -> dict:
    source = source.resolve()
    work = work.resolve()
    database = source / 'workspace.sqlite'
    if not database.is_file():
        raise SystemExit('SOURCE_DATABASE_NOT_FOUND')
    if work.exists():
        raise SystemExit('WORK_DIRECTORY_ALREADY_EXISTS')
    work.mkdir(parents=True)
    source_before = _sha256(database)
    backup = work / 'backup'
    restored = work / 'restored'
    created = create_backup(source, backup)
    restored_info = restore_backup(backup, restored)
    source_after = _sha256(database)
    if source_before != source_after:
        raise SystemExit('SOURCE_DATABASE_CHANGED_DURING_BACKUP')
    source_counts = _table_counts(database)
    restored_counts = _table_counts(restored / 'workspace.sqlite')
    if source_counts != restored_counts:
        raise SystemExit('TABLE_COUNT_MISMATCH')
    source_kinds = _entity_kinds(database)
    restored_kinds = _entity_kinds(restored / 'workspace.sqlite')
    if source_kinds != restored_kinds:
        raise SystemExit('ENTITY_KIND_COUNT_MISMATCH')
    config = Config(root=Path(__file__).resolve().parents[1], data_dir=restored,
                    api_key='', auto_import_demo=False, auto_import_stack=False,
                    auto_import_corpus=False, preserve_legacy_data=True,
                    catalog_enabled=False, require_local_token=False)
    with TestClient(create_app(config, start_jobs=False), base_url='http://127.0.0.1') as client:
        health = client.get('/api/health')
        if health.status_code != 200 or not health.json().get('ok'):
            raise SystemExit('RESTORED_APP_HEALTH_FAILED')
        platform = client.app.state.platform
        sample = {
            'courses': len(platform.repo.courses('local-user')),
            'documents': len(platform.repo.all(platform.scope('course-default'), 'document')),
            'maintenance': getattr(platform, 'maintenance', None),
        }
    report = {
        'source': str(source),
        'work': str(work),
        'sourceUnchanged': source_before == source_after,
        'sourceDatabaseSha256': source_before,
        'backup': created,
        'restored': restored_info,
        'tableCountsMatch': True,
        'entityKindsMatch': True,
        'tables': source_counts,
        'sample': sample,
        'appStarted': True,
    }
    (work / 'rehearsal-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='.xueya-data')
    parser.add_argument('--work', default='.tmp/phase01/backup-rehearsal')
    options = parser.parse_args(argv)
    report = rehearse(Path(options.source), Path(options.work))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
