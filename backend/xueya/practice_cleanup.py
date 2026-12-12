"""One-time cleanup of the pre-refactor learning data (PRD 14), explicit-only.

This module never runs from application startup. Destructive entry points require an
explicit authorization flag and an owner allow-list; production use must go through
backend.xueya.maintenance.apply(), which creates a backup and writes an audit row first.

Old browser storage is shrunk separately by frontend/js/state/workspace-store.js, which
drops the deleted fields on every load so nothing can write them back.
"""
from __future__ import annotations

import json
from .common import dumps, require, utc_now

MARKER = 'cleanup:practice-v1'
DELETED_ENTITY_KINDS = ('note', 'question', 'attempt', 'plan', 'concept')
DELETED_ARTIFACT_KINDS = ('learning-package', 'chapter-summary', 'plan', 'concept-graph', 'note')
DELETED_META_PREFIXES = ('learning:', 'practice-legacy:', 'practice:op:', 'practice:note-draft:')
KEEP_META_PREFIXES = ('local-account-v1', 'account-v2:', 'invocation-context', MARKER)
WORKSPACE_KEEP = frozenset(('documents', 'messages', 'sessions', 'sessionId', 'courseId', 'libraryTags', 'mediaResults', 'feedback'))


def _stripped(data: dict) -> dict:
    return {k: v for k, v in (data or {}).items() if k in WORKSPACE_KEEP}


def cleanup(db, repo, *, dry_run: bool = False, owners=None) -> dict:
    """Soft-delete retired learning entities; owners is required for maintenance."""
    owners_set = set(owners) if owners is not None else None
    counts = {'entities': 0, 'artifacts': 0, 'meta': 0, 'workspaces': 0, 'jobs': 0}

    for kind in DELETED_ENTITY_KINDS:
        rows = db.all('SELECT user_id,course_id,id FROM entities WHERE kind=? AND deleted=0', (kind,))
        for row in rows:
            if owners_set is not None and row['user_id'] not in owners_set:
                continue
            counts['entities'] += 1
            if not dry_run:
                db.execute('UPDATE entities SET deleted=1 WHERE user_id=? AND course_id=? AND kind=? AND id=?',
                           (row['user_id'], row['course_id'], kind, row['id']))

    for row in db.all("SELECT user_id,course_id,id,data FROM entities WHERE kind='artifact' AND deleted=0"):
        if owners_set is not None and row['user_id'] not in owners_set:
            continue
        try:
            value = json.loads(row['data'])
        except ValueError:
            continue
        if value.get('kind') in DELETED_ARTIFACT_KINDS:
            counts['artifacts'] += 1
            if not dry_run:
                db.execute("UPDATE entities SET deleted=1 WHERE user_id=? AND course_id=? AND kind='artifact' AND id=?",
                           (row['user_id'], row['course_id'], row['id']))

    # Legacy meta keys are global and cannot be reliably attributed to an owner;
    # owner-scoped maintenance leaves them to the separate residue step.
    if owners_set is None:
        for row in db.all('SELECT key FROM meta'):
            key = row['key']
            if any(key.startswith(prefix) for prefix in KEEP_META_PREFIXES):
                continue
            if any(key.startswith(prefix) for prefix in DELETED_META_PREFIXES):
                counts['meta'] += 1
                if not dry_run:
                    db.execute('DELETE FROM meta WHERE key=?', (key,))

    for row in db.all('SELECT user_id,data FROM workspaces'):
        if owners_set is not None and row['user_id'] not in owners_set:
            continue
        value = json.loads(row['data'])
        changed = False
        for course in value.get('courses', []):
            cleaned = _stripped(course.get('data'))
            if cleaned != course.get('data'):
                course['data'] = cleaned
                changed = True
        if changed:
            counts['workspaces'] += 1
            if not dry_run:
                db.execute('UPDATE workspaces SET data=? WHERE user_id=?',
                           (json.dumps(value, ensure_ascii=False), row['user_id']))

    rows = db.all("SELECT user_id,id FROM jobs WHERE type IN ('learning-chapter','study-session') "
                  "AND status NOT IN ('succeeded','failed','cancelled')")
    for row in rows:
        if owners_set is not None and row['user_id'] not in owners_set:
            continue
        counts['jobs'] += 1
        if not dry_run:
            db.execute("UPDATE jobs SET status='cancelled' WHERE id=?", (row['id'],))
    return counts


def already_done(db) -> bool:
    return db.one('SELECT value FROM meta WHERE key=?', (MARKER,)) is not None


def mark_done(db, counts, *, auto=False) -> None:
    db.execute('INSERT INTO meta(key,value) VALUES(?,?)',
               (MARKER, dumps({'doneAt': utc_now(), 'counts': counts, 'auto': bool(auto)})))


PURGE_MARKER = 'cleanup:retired-learning-v2'
RESIDUE_MARKER = 'cleanup:retired-learning-v3'


def strip_retired_payload(value):
    """Scrub workspace envelopes, including JSON raw mirrors; leave document/chat bodies intact."""
    if not isinstance(value, dict):
        return value
    retired = {'cards', 'bank', 'records', 'notes', 'plan', 'plans', 'planHistory', 'graph',
               'chapters', 'reviewLog', 'quizDraft', 'corrections', 'examRun', 'quizFilter', 'quizPool', 'quizIndex'}
    result = {k: v for k, v in value.items() if k not in retired}
    if isinstance(result.get('courses'), list):
        result['courses'] = [{**c, 'data': strip_retired_payload(c.get('data', {}))} for c in result['courses']]
    for key in ('workspace', 'previous', 'data'):
        if isinstance(result.get(key), dict):
            result[key] = strip_retired_payload(result[key])
    if isinstance(result.get('raw'), dict):
        raw = {}
        for key, item in result['raw'].items():
            if isinstance(item, str):
                try:
                    item = dumps(strip_retired_payload(json.loads(item)))
                except ValueError:
                    pass
            elif isinstance(item, dict):
                item = strip_retired_payload(item)
            raw[key] = item
        result['raw'] = raw
    return result


def purge_retired_residue(db, *, authorized: bool = False):
    require(authorized, 'DESTRUCTIVE_MAINTENANCE_NOT_AUTHORIZED')
    if db.one('SELECT value FROM meta WHERE key=?', (RESIDUE_MARKER,)):
        return
    with db.transaction():
        db.execute('DELETE FROM meta WHERE key=?', (PURGE_MARKER,))
        for row in db.all("SELECT key FROM meta WHERE key LIKE 'learning:%'"):
            db.execute('DELETE FROM meta WHERE key=?', (row['key'],))
        for row in db.all('SELECT user_id,data FROM workspaces'):
            cleaned = strip_retired_payload(json.loads(row['data']))
            db.execute('UPDATE workspaces SET data=? WHERE user_id=?', (dumps(cleaned), row['user_id']))
        for row in db.all("SELECT id FROM jobs WHERE type IN ('learning-chapter','study-session')"):
            db.execute('DELETE FROM job_events WHERE job_id=?', (row['id'],))
            db.execute('DELETE FROM jobs WHERE id=?', (row['id'],))
        for row in db.all('SELECT user_id,hash,backup FROM imports'):
            cleaned = strip_retired_payload(json.loads(row['backup']))
            db.execute('UPDATE imports SET backup=? WHERE user_id=? AND hash=?',
                       (dumps(cleaned), row['user_id'], row['hash']))
        db.execute('INSERT INTO meta(key,value) VALUES(?,?)', (RESIDUE_MARKER, dumps({'doneAt': utc_now()})))


def purge_retired_learning(db, *, authorized: bool = False, owners=None):
    """Hard-delete retired entities/revisions for explicitly selected owners only."""
    require(authorized, 'DESTRUCTIVE_MAINTENANCE_NOT_AUTHORIZED')
    if db.one('SELECT value FROM meta WHERE key=?', (PURGE_MARKER,)):
        return
    owners_set = set(owners) if owners is not None else None
    retired = set(DELETED_ENTITY_KINDS) | {'review'}
    artifact_kinds = set(DELETED_ARTIFACT_KINDS) | {'quiz', 'attempt', 'question', 'memory-card', 'card'}
    with db.transaction():
        for row in db.all('SELECT user_id,course_id,kind,id,data FROM entities'):
            if owners_set is not None and row['user_id'] not in owners_set:
                continue
            remove = row['kind'] in retired
            if row['kind'] == 'artifact':
                try:
                    value = json.loads(row['data'])
                except (ValueError, TypeError):
                    value = {}
                remove = row['id'].startswith(('learning-artifact-', 'learning-run-', 'learning-checkpoint-')) or value.get('kind') in artifact_kinds
            if remove:
                key = (row['user_id'], row['course_id'], row['kind'], row['id'])
                db.execute('DELETE FROM revisions WHERE user_id=? AND course_id=? AND kind=? AND id=?', key)
                db.execute('DELETE FROM entities WHERE user_id=? AND course_id=? AND kind=? AND id=?', key)
        remaining = 0
        for row in db.all('SELECT user_id,kind,id,data FROM entities'):
            if row['kind'] in retired:
                remaining += 1
            elif row['kind'] == 'artifact':
                try:
                    value = json.loads(row['data'])
                except (ValueError, TypeError):
                    value = {}
                if row['id'].startswith(('learning-artifact-', 'learning-run-', 'learning-checkpoint-')) or value.get('kind') in artifact_kinds:
                    remaining += 1
        if remaining == 0:
            db.execute('INSERT INTO meta(key,value) VALUES(?,?)', (PURGE_MARKER, dumps({'doneAt': utc_now(), 'owners': sorted(owners_set) if owners_set is not None else 'all'})))
