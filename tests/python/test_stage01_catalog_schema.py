"""Stage 01 · explicit catalog schema, question versions and owner mapping."""
import json

import pytest

from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import AppError, Scope, dumps
from backend.xueya.database import Database
from backend.xueya.repository import Repository


def fresh_db(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    apply_schema(db)
    return db


def test_schema_is_explicit_idempotent_and_versioned(tmp_path):
    db = Database(tmp_path / 'workspace.sqlite')
    try:
        assert schema_ready(db) is False
        first = apply_schema(db)
        assert first['ready'] is True and first['statements'] >= 10
        assert schema_ready(db) is True
        second = apply_schema(db)
        assert second['ready'] is True
        db.execute("INSERT INTO meta(key,value) VALUES(?,?)", ('catalog:probe', 'ok'))
        assert db.one("SELECT value FROM meta WHERE key='catalog:probe'")['value'] == 'ok'
    finally:
        db.close()


def test_question_versions_are_immutable_and_conflicts_are_rejected(tmp_path):
    db = fresh_db(tmp_path)
    try:
        repo = CatalogRepository(db).ensure_schema()
        value = {'id': 'q-1', 'type': 'single', 'prompt': '题目', 'options': ['A', 'B'], 'answer': 0,
                 'explanation': '解析', 'subject': '数据结构', 'topic': '线性表', 'difficulty': '中等',
                 'sourceType': 'authored', 'sourceRef': {'year': 2009}, 'visibility': 'public_fixed',
                 'scene': 'course', 'reviewStatus': 'unreviewed'}
        assert repo.add_question(value)['status'] == 'inserted'
        assert repo.add_question(value)['status'] == 'unchanged'
        changed = {**value, 'prompt': '题目（修改）'}
        with pytest.raises(AppError, match='QUESTION_ID_CONFLICT'):
            repo.add_question(changed)
        version = db.one("SELECT * FROM question_versions WHERE question_id='q-1'")
        assert version['review_status'] == 'unreviewed'
        assert version['version'] == 1
        row = repo.question_row('q-1')
        assert row['prompt'] == '题目'
    finally:
        db.close()


def test_owner_mapping_requires_payload_evidence_and_never_claims_local_user(tmp_path):
    db = fresh_db(tmp_path)
    try:
        repo = CatalogRepository(db).ensure_schema()
        db.execute("INSERT INTO meta(key,value) VALUES(?,?)",
                   ('local-account-v1', dumps({'username': 'alice', 'salt': '00' * 16, 'hash': 'x', 'iterations': 1})))
        repository = Repository(db)
        from backend.xueya.common import Scope
        for user in ('space:alice', 'practice:alice', 'local-user'):
            repository.ensure_course(user, {'id': 'learning-space', 'name': '空间'})
        space = Scope(user_id='space:alice', course_id='learning-space')
        repository.put(space, 'artifact', 'exam-1', {'kind': 'exam-session', 'account': 'alice', 'status': 'submitted'})
        practice = Scope(user_id='practice:alice', course_id='learning-space')
        repository.put(practice, 'event', 'op-1', {'action': 'mark-wrong', 'questionId': 'lc-22'})
        result = repo.discover_owner_namespaces()
        by_key = {item['legacyKey']: item for item in result['confirmed'] + result['pending'] + result['unclaimed']}
        assert by_key['space:alice']['status'] == 'confirmed'
        assert by_key['space:alice']['ownerId'].startswith('account-')
        assert by_key['practice:alice']['status'] == 'pending_claim'
        assert by_key['local-user']['status'] == 'legacy_unclaimed'
        assert by_key['local-user']['ownerId'] is None
        assert repo.owner_of('local-user') == (None, 'legacy_unclaimed')
    finally:
        db.close()


def test_catalog_permission_helpers_keep_public_and_personal_apart(tmp_path):
    db = fresh_db(tmp_path)
    try:
        repo = CatalogRepository(db).ensure_schema()
        repo.add_course({'id': 'pub', 'ownerId': None, 'kind': 'platform_course', 'name': '公开课',
                         'visibility': 'public', 'status': 'published'})
        repo.add_course({'id': 'mine', 'ownerId': 'owner-a', 'kind': 'personal_material', 'name': '我的资料',
                         'visibility': 'personal', 'status': 'draft'})
        repo.add_question({'id': 'pub-q', 'type': 'single', 'prompt': '题', 'options': ['A', 'B'], 'answer': 0,
                           'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'authored',
                           'reviewStatus': 'approved', 'licenseStatus': 'original'})
        repo.add_question({'id': 'unreviewed-q', 'type': 'single', 'prompt': '未审核', 'options': ['A', 'B'], 'answer': 0,
                           'visibility': 'public_fixed', 'scene': 'course', 'sourceType': 'authored'})
        repo.add_question({'id': 'legacy-q', 'type': 'single', 'prompt': '遗留', 'options': ['A', 'B'], 'answer': 0,
                           'visibility': 'legacy_compat', 'scene': 'course', 'sourceType': 'legacy',
                           'reviewStatus': 'approved', 'licenseStatus': 'original'})
        repo.add_question({'id': 'cand-q', 'type': 'single', 'prompt': '候选', 'options': ['A', 'B'], 'answer': 0,
                           'visibility': 'candidate', 'scene': 'course', 'sourceType': 'authored'})
        assert [row['id'] for row in repo.visible_courses('owner-a')] == ['mine', 'pub']
        assert [row['id'] for row in repo.visible_courses('owner-b')] == ['pub']
        with pytest.raises(AppError, match='COURSE_FORBIDDEN'):
            repo.course('owner-b', 'mine')
        assert repo.visible_question('owner-a', 'pub-q')['prompt'] == '题'
        with pytest.raises(AppError, match='QUESTION_FORBIDDEN'):
            repo.visible_question('owner-a', 'cand-q')
        with pytest.raises(AppError, match='QUESTION_FORBIDDEN'):
            repo.visible_question('owner-a', 'unreviewed-q')
        with pytest.raises(AppError, match='QUESTION_FORBIDDEN'):
            repo.visible_question('owner-a', 'legacy-q')
        # Personal nodes need an explicit owner; a public course cannot expose them.
        repo.add_node({'id': 'personal-node', 'courseId': 'pub', 'ownerId': 'owner-a', 'title': '私有节点',
                       'visibility': 'personal', 'status': 'published'})
        repo.add_node({'id': 'public-node', 'courseId': 'pub', 'title': '公共节点',
                       'visibility': 'public', 'status': 'published'})
        graph_a = repo.graph('owner-a', 'pub')
        graph_b = repo.graph('owner-b', 'pub')
        assert {n['id'] for n in graph_a['nodes']} == {'public-node', 'personal-node'}
        assert {n['id'] for n in graph_b['nodes']} == {'public-node'}
        assert repo.node('owner-a', 'personal-node')['node']['id'] == 'personal-node'
        with pytest.raises(AppError, match='NODE_FORBIDDEN'):
            repo.node('owner-b', 'personal-node')
    finally:
        db.close()
