"""Server-authoritative exam state helpers (stage 01 compatibility boundary).

The legacy exam sessions are stored as artifacts under space:<username>. Stage 01 adds
a conservative server-side boundary: an exam is active only while status=running and a
parseable future deadline exists, so stale running rows cannot lock companion AI forever.
"""
from __future__ import annotations

import json
import time


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def exams(db, account_id):
    if not isinstance(account_id, str) or not account_id:
        return []
    rows = db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='artifact' AND deleted=0", ('space:' + account_id,))
    output = []
    for row in rows:
        try:
            value = json.loads(row['data'])
        except (ValueError, TypeError):
            continue
        if value.get('kind') != 'exam-session':
            continue
        deadline = _number(value.get('deadline'))
        started = _number(value.get('startedAt'))
        minutes = _number(value.get('minutes'))
        if deadline is None and started is not None and minutes is not None:
            deadline = started + minutes * 60
        active = value.get('status') == 'running' and deadline is not None and deadline > time.time()
        output.append({'id': value.get('id') or row['id'], 'status': value.get('status'),
                       'deadline': deadline, 'active': active,
                       'questionIds': [q.get('id') for q in (value.get('questions') or []) if isinstance(q, dict)]})
    return output


def active_exams(db, account_id):
    return [item for item in exams(db, account_id) if item['active']]


def active_question_ids(db, account_id):
    ids = set()
    for item in active_exams(db, account_id):
        ids.update(q for q in item['questionIds'] if isinstance(q, str))
    return ids


def catalog_active_exam(db, owner_id):
    """Stage 06 catalog papers: active iff running and a future server deadline exists.

    The catalog schema is opt-in; on installations where it is absent this helper must
    behave as "no catalog exam" instead of breaking the legacy AI boundary.
    """
    if not owner_id:
        return []
    try:
        rows = db.all("SELECT id,deadline,status FROM papers WHERE owner_id=? AND status='running'", (owner_id,))
    except Exception:
        return []
    return [{'id': row['id'], 'deadline': row['deadline']} for row in rows
            if isinstance(row['deadline'], (int, float)) and row['deadline'] > time.time()]


def catalog_active_question_ids(db, owner_id):
    papers = catalog_active_exam(db, owner_id)
    ids = set()
    for paper in papers:
        for row in db.all('SELECT question_id FROM paper_questions WHERE paper_id=?', (paper['id'],)):
            ids.add(row['question_id'])
    return ids
