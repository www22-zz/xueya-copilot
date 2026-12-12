"""Read-only inventory for stage-01 migration planning.

This script deliberately does not import backend.xueya.platform.Platform: opening
Platform used to run legacy cleanup implicitly. It opens SQLite with mode=ro and
only aggregates counts; it never prints document text, notes, chat messages, ids of
private records, credentials or keys.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _connect(filename: Path):
    connection = sqlite3.connect(filename.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _counts(connection, sql, params=()):
    return [{key: row[key] for key in row.keys()} for row in connection.execute(sql, params)]


def inventory(data_dir: Path, *, include_hash=False) -> dict:
    database = data_dir / 'workspace.sqlite'
    if not database.is_file():
        raise SystemExit('DATABASE_NOT_FOUND: ' + str(database))
    connection = _connect(database)
    try:
        tables = [row['name'] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        table_counts = {name: connection.execute(f'SELECT COUNT(*) c FROM "{name}"').fetchone()['c'] for name in tables}
        entities = _counts(connection, 'SELECT user_id, kind, deleted, COUNT(*) n FROM entities GROUP BY user_id, kind, deleted ORDER BY user_id, kind, deleted')
        courses = _counts(connection, 'SELECT user_id, id, name, archived FROM courses ORDER BY user_id, id')
        markers = {row['key']: True for row in connection.execute(
            "SELECT key FROM meta WHERE key LIKE 'cleanup:%' ORDER BY key")}
        jobs = _counts(connection, 'SELECT type, status, COUNT(*) n FROM jobs GROUP BY type, status ORDER BY type, status')
        users = [row['key'] for row in connection.execute(
            "SELECT key FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%'")]
        files = data_dir / 'files'
        file_rows = []
        if files.is_dir():
            for directory in sorted(files.iterdir()):
                if len(directory.name) == 2 and directory.is_dir():
                    for entry in sorted(directory.iterdir()):
                        if entry.is_file():
                            file_rows.append({'size': entry.stat().st_size})
        wal = database.with_name(database.name + '-wal')
        report = {
            'generatedAt': __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
            'dataDir': str(data_dir),
            'database': {
                'size': database.stat().st_size,
                'walSize': wal.stat().st_size if wal.exists() else 0,
                'userVersion': connection.execute('PRAGMA user_version').fetchone()[0],
                'integrityCheck': connection.execute('PRAGMA integrity_check').fetchone()[0],
                **( {'sha256': _sha256(database)} if include_hash else {}),
            },
            'tables': table_counts,
            'entities': entities,
            'courses': courses,
            'accountMetaKeys': len(users),
            'cleanupMarkers': markers,
            'jobs': jobs,
            'files': {'count': len(file_rows), 'bytes': sum(row['size'] for row in file_rows)},
        }
        return report
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default='.xueya-data')
    parser.add_argument('--json', default='', help='write JSON here instead of stdout')
    parser.add_argument('--hash', action='store_true', help='include SHA256 of the sqlite file')
    options = parser.parse_args(argv)
    report = inventory(Path(options.data_dir), include_hash=options.hash)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if options.json:
        Path(options.json).write_text(text, encoding='utf-8')
        print('inventory written:', options.json)
    else:
        print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
