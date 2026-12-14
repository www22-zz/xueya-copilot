"""Stage 01 · explicit maintenance, backup-before-delete and owner scoping."""
import json

import pytest

from backend.xueya.common import AppError, Scope, dumps, utc_now
from backend.xueya.database import Database
from backend.xueya.maintenance import apply, plan, startup_status
from backend.xueya.platform import Platform
from backend.xueya.practice_cleanup import cleanup, purge_retired_learning, purge_retired_residue
from backend.xueya.repository import Repository


def seed_legacy(tmp_path, owner='space:alice'):
    data_dir = tmp_path / 'data'
    (data_dir / 'files').mkdir(parents=True, exist_ok=True)
    db = Database(data_dir / 'workspace.sqlite')
    repo = Repository(db)
    repo.ensure_course(owner, {'id': 'learning-space', 'name': 'AI学习空间'})
    scope = Scope(user_id=owner, course_id='learning-space')
    repo.put(scope, 'question', 'legacy-q', {'id': 'legacy-q', 'prompt': '旧题'})
    repo.put(scope, 'attempt', 'legacy-a', {'id': 'legacy-a', 'questionId': 'legacy-q', 'grade': {'correct': True}})
    repo.put(scope, 'concept', 'legacy-c', {'id': 'legacy-c', 'name': '旧图谱'})
    repo.put(scope, 'artifact', 'legacy-package', {'id': 'legacy-package', 'kind': 'learning-package'})
    db.execute('INSERT INTO workspaces VALUES(?,?,?,?)',
               (owner, 1, dumps({'version': 3, 'activeId': 'learning-space', 'courses': [{
                   'id': 'learning-space', 'name': 'AI学习空间', 'data': {
                       'documents': [], 'messages': [], 'sessions': [], 'sessionId': '', 'courseId': 'learning-space',
                       'libraryTags': [], 'mediaResults': [], 'cards': [{'text': '旧卡片'}]}}]}), utc_now()))
    db.execute('INSERT INTO meta(key,value) VALUES(?,?)', ('learning:preview:x', dumps({})))
    return data_dir, db


def test_startup_never_cleans_implicitly(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    db.close()
    platform = Platform(data_dir)
    try:
        assert platform.maintenance['cleanupPending'] is True
        assert platform.db.one("SELECT deleted FROM entities WHERE id='legacy-q'")['deleted'] == 0
        assert platform.db.one("SELECT id FROM revisions WHERE id='legacy-q'") is not None
        workspace = json.loads(platform.db.one("SELECT data FROM workspaces WHERE user_id='space:alice'")['data'])
        assert 'cards' in workspace['courses'][0]['data']
    finally:
        import asyncio
        asyncio.run(platform.close())


def test_destructive_cleanup_requires_authorization(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    try:
        with pytest.raises(AppError, match='DESTRUCTIVE_MAINTENANCE_NOT_AUTHORIZED'):
            purge_retired_learning(db)
        with pytest.raises(AppError, match='DESTRUCTIVE_MAINTENANCE_NOT_AUTHORIZED'):
            purge_retired_residue(db)
        assert db.one("SELECT id FROM entities WHERE id='legacy-q'") is not None
    finally:
        db.close()


def test_cleanup_owner_scoping_does_not_touch_other_owners(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    repo = Repository(db)
    repo.ensure_course('space:bob', {'id': 'learning-space', 'name': 'AI学习空间'})
    bob = Scope(user_id='space:bob', course_id='learning-space')
    repo.put(bob, 'question', 'bob-q', {'id': 'bob-q', 'prompt': '别人的题'})
    try:
        counts = cleanup(db, repo, owners=['space:alice'])
        assert counts['entities'] == 3  # question + attempt + concept
        assert db.one("SELECT deleted FROM entities WHERE id='legacy-q'")['deleted'] == 1
        assert db.one("SELECT deleted FROM entities WHERE id='bob-q'")['deleted'] == 0
        purge_retired_learning(db, authorized=True, owners=['space:alice'])
        assert db.one("SELECT id FROM entities WHERE id='legacy-q'") is None
        assert db.one("SELECT id FROM revisions WHERE id='legacy-q'") is None
        assert db.one("SELECT id FROM entities WHERE id='bob-q'") is not None
        # Partial purge must not mark the whole database as done.
        assert db.one('SELECT key FROM meta WHERE key=?', ('cleanup:retired-learning-v2',)) is None
    finally:
        db.close()


def test_plan_requires_exact_owner_set_and_confirmation(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    try:
        base = plan(db, data_dir)
        assert base['cleanupPending'] is True
        assert base['candidateOwners'] == ['space:alice']
        ready = plan(db, data_dir, owners=['space:alice'], residue=True)
        assert ready['residuePending'] is True
        with pytest.raises(AppError, match='CONFIRMATION_MISMATCH'):
            apply(db, data_dir, confirmation='bad', backup_root=tmp_path / 'backup', owners=['space:alice'], residue=True)
        empty_plan = plan(db, data_dir, owners=[], residue=True)
        with pytest.raises(AppError, match='OWNERS_REQUIRED'):
            apply(db, data_dir, confirmation=empty_plan['token'], backup_root=tmp_path / 'backup', owners=[], residue=True)
        assert db.one("SELECT id FROM entities WHERE id='legacy-q'") is not None
    finally:
        db.close()


def test_apply_backs_up_audits_and_is_not_repeatable(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    try:
        ready = plan(db, data_dir, owners=['space:alice'], residue=True)
        result = apply(db, data_dir, confirmation=ready['token'], backup_root=tmp_path / 'backup',
                       owners=['space:alice'], residue=True, actor='pytest')
        assert result['ok'] is True and result['backupFiles'] >= 1
        backup = result['backup']
        manifest = json.loads((__import__('pathlib').Path(backup) / 'manifest.json').read_text(encoding='utf-8'))
        assert manifest['version'] == 1 and len(manifest['entries']) >= 1
        assert any(entry['path'] == 'workspace.sqlite' for entry in manifest['entries'])
        audit = db.one("SELECT data FROM audits WHERE user_id='system'")
        assert audit is not None and json.loads(audit['data'])['owners'] == ['space:alice']
        assert db.one("SELECT id FROM entities WHERE id='legacy-q'") is None
        assert db.one("SELECT id FROM revisions WHERE id='legacy-q'") is None
        assert db.one('SELECT key FROM meta WHERE key=?', ('cleanup:retired-learning-v2',)) is not None
        assert db.one('SELECT key FROM meta WHERE key=?', ('cleanup:retired-learning-v3',)) is not None
        with pytest.raises(AppError, match='NOTHING_TO_DO'):
            apply(db, data_dir, confirmation=ready['token'], backup_root=tmp_path / 'backup2',
                  owners=['space:alice'], residue=True)
    finally:
        db.close()


def test_startup_status_reports_missing_markers_without_scanning_payloads(tmp_path):
    data_dir, db = seed_legacy(tmp_path)
    try:
        status = startup_status(db)
        assert status['cleanupPending'] is True
        assert set(status['markers']) == {'cleanup:practice-v1', 'cleanup:retired-learning-v2', 'cleanup:retired-learning-v3'}
        assert 'breakdown' not in status
    finally:
        db.close()
