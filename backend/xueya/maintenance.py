"""Explicit, backup-first maintenance for legacy cleanup. Never runs implicitly.

Startup, CLI init/export and read-only inspection must not delete entities or revisions.
Destructive cleanup is only allowed through apply(), which requires:
  * an operator plan token bound to the current database file hash and chosen owners,
  * a consistent backup created before any mutation,
  * an explicit owner allow-list (no hard-coded namespace exceptions), and
  * an audit row written in the same transaction as the cleanup.

This module deliberately does not import backend.xueya.platform.Platform.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from .backup import create_backup
from .common import dumps, digest, require, utc_now
from .practice_cleanup import (
    MARKER, PURGE_MARKER, RESIDUE_MARKER,
    DELETED_ARTIFACT_KINDS, DELETED_ENTITY_KINDS,
    cleanup, mark_done, purge_retired_learning, purge_retired_residue,
)
from .repository import Repository

RETIRED_ENTITY_KINDS = tuple(sorted(set(DELETED_ENTITY_KINDS) | {'review'}))
RETIRED_ARTIFACT_KINDS = tuple(sorted(set(DELETED_ARTIFACT_KINDS) | {'quiz', 'attempt', 'question', 'memory-card', 'card'}))
RETIRED_JOB_TYPES = ('learning-chapter', 'study-session')
MARKERS = (MARKER, PURGE_MARKER, RESIDUE_MARKER)


def _file_sha256(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class ReadOnlyDatabase:
    """Minimal read-only view used by planning; never opens a write transaction."""

    def __init__(self, filename):
        self.connection = sqlite3.connect(Path(filename).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
        self.connection.row_factory = sqlite3.Row

    def all(self, sql, params=()):
        return [dict(row) for row in self.connection.execute(sql, params).fetchall()]

    def one(self, sql, params=()):
        row = self.connection.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def close(self):
        self.connection.close()


def _marker_state(db) -> dict:
    return {name: bool(db.one('SELECT key FROM meta WHERE key=?', (name,))) for name in MARKERS}


def _entity_counts(db, owners=None):
    placeholders = ''
    params = list(RETIRED_ENTITY_KINDS)
    if owners is not None:
        placeholders = ' AND user_id IN (' + ','.join('?' for _ in owners) + ')'
        params.extend(owners)
    rows = db.all('SELECT user_id, kind, COUNT(*) n FROM entities WHERE deleted=0 AND kind IN ('
                  + ','.join('?' for _ in RETIRED_ENTITY_KINDS) + ')' + placeholders
                  + ' GROUP BY user_id, kind ORDER BY user_id, kind', tuple(params))
    return rows


def _artifact_counts(db, owners=None):
    rows = db.all("SELECT user_id, id, data FROM entities WHERE deleted=0 AND kind='artifact'")
    allowed = set(owners) if owners is not None else None
    counts = {}
    for row in rows:
        if allowed is not None and row['user_id'] not in allowed:
            continue
        try:
            value = json.loads(row['data'])
        except (ValueError, TypeError):
            continue
        kind = value.get('kind') if isinstance(value, dict) else None
        if kind in RETIRED_ARTIFACT_KINDS or str(row['id']).startswith(('learning-artifact-', 'learning-run-', 'learning-checkpoint-')):
            counts[row['user_id']] = counts.get(row['user_id'], 0) + 1
    return [{'user_id': user, 'n': n} for user, n in sorted(counts.items())]


def _workspace_counts(db, owners=None):
    rows = db.all('SELECT user_id, data FROM workspaces')
    allowed = set(owners) if owners is not None else None
    counts = {}
    for row in rows:
        if allowed is not None and row['user_id'] not in allowed:
            continue
        try:
            value = json.loads(row['data'])
        except (ValueError, TypeError):
            continue
        changed = False
        for course in value.get('courses', []) or []:
            data = course.get('data') if isinstance(course, dict) else None
            if not isinstance(data, dict):
                continue
            if any(key in data for key in ('cards', 'bank', 'records', 'notes', 'plan', 'plans', 'planHistory',
                                           'graph', 'chapters', 'reviewLog', 'quizDraft', 'corrections', 'examRun')):
                changed = True
                break
        if changed:
            counts[row['user_id']] = 1
    return [{'user_id': user, 'n': n} for user, n in sorted(counts.items())]


def _job_counts(db, owners=None):
    placeholders = ''
    params = list(RETIRED_JOB_TYPES)
    if owners is not None:
        placeholders = ' AND user_id IN (' + ','.join('?' for _ in owners) + ')'
        params.extend(owners)
    rows = db.all('SELECT user_id, COUNT(*) n FROM jobs WHERE type IN (' + ','.join('?' for _ in RETIRED_JOB_TYPES) + ')'
                  + placeholders + ' GROUP BY user_id ORDER BY user_id', tuple(params))
    return rows


def _meta_counts(db):
    rows = db.all('SELECT key FROM meta')
    keep = ('local-account-v1', 'account-v2:', 'invocation-context', MARKER, PURGE_MARKER, RESIDUE_MARKER)
    prefixes = ('learning:', 'practice-legacy:', 'practice:op:', 'practice:note-draft:')
    count = 0
    for row in rows:
        key = row['key']
        if any(key.startswith(prefix) for prefix in keep):
            continue
        if any(key.startswith(prefix) for prefix in prefixes):
            count += 1
    return count


def _owner_breakdown(entity_rows, artifact_rows, workspace_rows, job_rows):
    owners = {}
    for row in entity_rows:
        item = owners.setdefault(row['user_id'], {'entities': {}, 'artifacts': 0, 'workspaces': 0, 'jobs': 0})
        item['entities'][row['kind']] = row['n']
    for row in artifact_rows:
        owners.setdefault(row['user_id'], {'entities': {}, 'artifacts': 0, 'workspaces': 0, 'jobs': 0})['artifacts'] += row['n']
    for row in workspace_rows:
        owners.setdefault(row['user_id'], {'entities': {}, 'artifacts': 0, 'workspaces': 0, 'jobs': 0})['workspaces'] += row['n']
    for row in job_rows:
        owners.setdefault(row['user_id'], {'entities': {}, 'artifacts': 0, 'workspaces': 0, 'jobs': 0})['jobs'] += row['n']
    return owners


def startup_status(db) -> dict:
    """Cheap check used at startup: report pending maintenance, never mutate."""
    markers = _marker_state(db)
    pending = not all(markers.values())
    if pending:
        return {'cleanupPending': True, 'markers': markers, 'reason': 'legacy-cleanup-markers-missing'}
    return {'cleanupPending': False, 'markers': markers}


def plan(db, data_dir, *, owners=None, residue=False) -> dict:
    """Build a read-only cleanup plan. db may be a ReadOnlyDatabase."""
    data_dir = Path(data_dir)
    database = data_dir / 'workspace.sqlite'
    require(database.is_file(), 'DATABASE_NOT_FOUND')
    markers = _marker_state(db)
    cleanup_pending = not all(markers.values())
    requested_owners = sorted(set(owners)) if owners is not None else None
    if cleanup_pending:
        entity_rows = _entity_counts(db, requested_owners)
        artifact_rows = _artifact_counts(db, requested_owners)
        workspace_rows = _workspace_counts(db, requested_owners)
        job_rows = _job_counts(db, requested_owners)
        meta_pending = _meta_counts(db) if requested_owners is None else 0
        breakdown = _owner_breakdown(entity_rows, artifact_rows, workspace_rows, job_rows)
        candidate_owners = sorted(breakdown)
    else:
        entity_rows, artifact_rows, workspace_rows, job_rows = [], [], [], []
        meta_pending = 0
        breakdown = {}
        candidate_owners = []
    residue_pending = bool(residue) and not markers[RESIDUE_MARKER]
    payload = {
        'schemaVersion': db.one('PRAGMA user_version')['user_version'],
        'database': {'path': str(database), 'size': database.stat().st_size, 'sha256': _file_sha256(database)},
        'markers': markers,
        'cleanupPending': cleanup_pending,
        'candidateOwners': candidate_owners,
        'selectedOwners': requested_owners,
        'breakdown': breakdown,
        'metaKeys': meta_pending,
        'residueRequested': bool(residue),
        'residuePending': bool(residue_pending),
        'generatedAt': utc_now(),
    }
    # The token binds the database snapshot and the chosen operation, not the
    # wall-clock display field, so an operator can review then confirm.
    payload['token'] = digest({key: value for key, value in payload.items() if key != 'generatedAt'})
    return payload


def apply(db, data_dir, *, confirmation, backup_root, owners, residue=False, actor='local-maintenance') -> dict:
    """Apply a previously reviewed plan. Backs up first, then mutates transactionally."""
    data_dir = Path(data_dir)
    current = plan(db, data_dir, owners=owners, residue=residue)
    require(current['cleanupPending'] or current['residuePending'], 'NOTHING_TO_DO')
    require(isinstance(confirmation, str) and confirmation == current['token'], 'CONFIRMATION_MISMATCH')
    selected = sorted(set(owners or []))
    candidate = current['candidateOwners']
    if current['cleanupPending']:
        require(selected == candidate, 'OWNER_SET_MISMATCH')
        require(len(selected) > 0, 'OWNERS_REQUIRED')
    else:
        require(not selected, 'OWNER_SET_MISMATCH')
    backup_root = Path(backup_root)
    backup = backup_root / ('maintenance-' + utc_now().replace(':', '').replace('.', '').replace('Z', '') + '-' + uuid4().hex[:8])
    require(not backup.exists(), 'BACKUP_DESTINATION_EXISTS')
    created = create_backup(data_dir, backup)
    audit_id = 'maintenance-' + digest({'token': confirmation, 'owners': selected, 'residue': residue})[:40]
    counts = {'entities': sum(sum(item['entities'].values()) for item in current['breakdown'].values()),
              'artifacts': sum(item['artifacts'] for item in current['breakdown'].values()),
              'workspaces': sum(item['workspaces'] for item in current['breakdown'].values()),
              'jobs': sum(item['jobs'] for item in current['breakdown'].values()),
              'meta': current['metaKeys']}
    repo = Repository(db)
    with db.transaction():
        db.execute('INSERT INTO audits(id,user_id,course_id,action_id,data,at) VALUES(?,?,?,?,?,?)',
                   (audit_id, 'system', 'maintenance', 'cleanup-' + confirmation[:32],
                    dumps({'kind': 'legacy-cleanup', 'owners': selected, 'residue': bool(residue),
                           'backup': str(backup), 'plannedCounts': counts, 'actor': str(actor)[:120],
                           'databaseSha256': current['database']['sha256']}), utc_now()))
        # Residue runs first: its legacy contract clears the v2 marker before
        # re-scanning workspaces, so the owner purge must run afterwards to record
        # a truthful completion marker.
        if residue:
            purge_retired_residue(db, authorized=True)
        if current['cleanupPending']:
            cleanup(db, repo, owners=selected)
            purge_retired_learning(db, authorized=True, owners=selected)
            mark_done(db, counts, auto=False)
    after = {}
    try:
        probe = ReadOnlyDatabase(data_dir / 'workspace.sqlite')
        try:
            result = plan(probe, data_dir, owners=None, residue=False)
        finally:
            probe.close()
        after = {k: result.get(k) for k in ('cleanupPending', 'candidateOwners', 'markers', 'token')}
    except Exception:
        after = {}
    return {'ok': True, 'backup': str(backup), 'backupFiles': created['files'], 'auditId': audit_id,
            'counts': counts, 'owners': selected, 'residue': bool(residue), 'after': after}
