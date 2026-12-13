"""R6 UI evidence setup: snapshot the delivery DB into an isolated .tmp/r6-ui/db copy.

Read-only on the source; all later writes (real attempts created by the browser flow)
land in the copy only. Prints a compact real-data inventory used by the UI evidence run.

Run: .venv\\Scripts\\python.exe -m scripts.r6.ui_setup
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
WORK = ROOT / '.tmp' / 'r6-ui'
DB_DIR = WORK / 'db'
TARGET = DB_DIR / 'workspace.sqlite'


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def main():
    DB_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in ('', '-wal', '-shm'):
        candidate = Path(str(TARGET) + suffix)
        if candidate.exists():
            candidate.unlink()
    source = sqlite3.connect('file:' + str(SOURCE) + '?mode=ro', uri=True)
    target = sqlite3.connect(str(TARGET))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    source_sha = sha256(SOURCE)
    conn = sqlite3.connect('file:' + str(TARGET) + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = [row['name'] for row in rows(conn, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        owners = rows(conn, 'SELECT owner_id, scene, COUNT(*) AS attempts, COUNT(DISTINCT question_id) AS questions FROM attempts GROUP BY owner_id, scene ORDER BY owner_id, scene')
        accounts = []
        for row in rows(conn, "SELECT key, value FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%' ORDER BY key"):
            try:
                value = json.loads(row['value'])
            except (ValueError, TypeError):
                value = {}
            accounts.append({'key': row['key'], 'keys': sorted(value.keys()) if isinstance(value, dict) else None,
                             'username': value.get('username') if isinstance(value, dict) else None,
                             'learningOwner': value.get('learningOwner') if isinstance(value, dict) else None,
                             'accountId': value.get('id') or value.get('accountId') if isinstance(value, dict) else None})
        app_users = rows(conn, 'SELECT owner_id, username FROM app_users')
        review = rows(conn, "SELECT grading_status, COUNT(*) AS n FROM attempts GROUP BY grading_status")
        papers = rows(conn, "SELECT status, COUNT(*) AS n FROM papers GROUP BY status")
        pubs = rows(conn, 'SELECT status, COUNT(*) AS n FROM question_publications GROUP BY status')
        question_scenes = rows(conn, 'SELECT scene, COUNT(*) AS n FROM questions GROUP BY scene')
        retryable = rows(conn, "SELECT COUNT(*) AS n FROM attempts a JOIN questions q ON q.id=a.question_id WHERE a.owner_id=(SELECT owner_id FROM attempts LIMIT 1)")
        info = {'source': str(SOURCE), 'sourceSha256': source_sha, 'target': str(TARGET),
                'targetSha256': sha256(TARGET), 'sourceBytes': SOURCE.stat().st_size,
                'userVersion': rows(conn, 'PRAGMA user_version')[0]['user_version'],
                'tables': tables, 'owners': owners, 'accounts': accounts, 'appUsers': app_users,
                'gradingStatus': review, 'papers': papers, 'publications': pubs,
                'questionScenes': question_scenes, 'attemptJoin': retryable}
        print(json.dumps(info, ensure_ascii=False, indent=2))
        (WORK / 'setup.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
