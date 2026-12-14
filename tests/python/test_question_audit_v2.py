"""R1 v2 audit gate and known-error regression tests."""
import json
from pathlib import Path

import pytest

from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.common import AppError
from backend.xueya.database import Database
from backend.xueya.question_audit import (
    audit_payload, deterministic_check, structural_check,
)

ROOT = Path(__file__).resolve().parents[2]
LEGACY = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'legacy-v1' / 'original-exam408-generated.json'
CURRENT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
KNOWN = ('ai408-ds-s001', 'ai408-ds-s018', 'ai408-ds-s027')


def load(path):
    return {row['id']: row for row in json.loads(path.read_text(encoding='utf-8'))['questions']}


def passing_independent(question):
    if question['type'] == 'single':
        return {'status': 'ok', 'finalAnswer': question['answer'], 'unique': True, 'ambiguities': []}
    if question['type'] == 'short':
        return {'status': 'ok', 'parts': {part['id']: '步骤与答案' for part in question['parts']}, 'unique': True, 'ambiguities': []}
    return {'status': 'ok', 'finalAnswer': question['answer'], 'unique': True, 'ambiguities': []}


def test_known_errors_are_rejected_in_legacy_and_revised_versions_pass():
    old = load(LEGACY)
    current = load(CURRENT)
    for question_id in KNOWN:
        legacy = old[question_id]
        legacy_structural = structural_check(legacy)
        legacy_deterministic = deterministic_check(legacy)
        assert not legacy_structural.ok or legacy_deterministic.get('status') in ('fail', 'needs_manual')
        revised = current[question_id]
        assert structural_check(revised).ok, (question_id, structural_check(revised).errors)
        deterministic = deterministic_check(revised)
        assert deterministic.get('status') == 'pass', (question_id, deterministic)
        independent = passing_independent(revised)
        semantic = {'status': 'ok', 'result': {'semantic': 'consistent', 'teaching': 'pass', 'finalAnswerMatches': True}}
        assert audit_payload(revised, structural_check(revised), deterministic, independent, semantic, 'test')['verdict'] == 'approved'
        # The old body cannot be approved through the same gate.
        old_payload = audit_payload(legacy, legacy_structural, legacy_deterministic,
                                    passing_independent(legacy), semantic, 'test')
        assert old_payload['verdict'] == 'rejected'


def test_structural_gate_catches_embedded_options_and_unresolved_repairs():
    question = {
        'id': 'q1', 'type': 'single', 'prompt': '题干\nA. 1\nB. 2\nC. 3\nD. 4',
        'options': ['1', '2', '3', '4'], 'answer': 0,
        'explanation': '本题选项设置有误，最终按修正题意选 A。', 'licenseStatus': 'original',
    }
    result = structural_check(question)
    assert not result.ok
    assert any(item == 'embedded-options-in-prompt' for item in result.errors)
    assert any(item.startswith('explanation-unresolved:') for item in result.errors)


def _seed_question(repo):
    repo.add_question({'id': 'gate-q', 'type': 'single', 'prompt': '1+1 等于几？请选择。',
                       'options': ['1', '2', '3', '4'], 'answer': 1, 'explanation': '1+1=2，选择 B。',
                       'subject': '数据结构', 'topic': '测试', 'visibility': 'public_fixed',
                       'scene': 'course', 'sourceType': 'ai_original', 'reviewStatus': 'approved',
                       'licenseStatus': 'original'})


def test_publication_gate_hides_unpublished_and_rejects_hash_mismatch(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    try:
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        _seed_question(repo)
        row = repo.question_row('gate-q')
        assert repo._question_allowed('owner-a', row)  # legacy compatibility before gate activation
        repo.set_audit_gate('qa-v2.0')
        assert not repo._question_allowed('owner-a', repo.question_row('gate-q'))
        repo.publish_question('gate-q', row['version'], row['content_hash'], 'audit-test')
        assert repo._question_allowed('owner-a', repo.question_row('gate-q'))
        repo.quarantine_question('gate-q', row['version'], row['content_hash'], 'audit-test')
        assert not repo._question_allowed('owner-a', repo.question_row('gate-q'))
        # A publication for a different content hash cannot unlock the current version.
        repo.publish_question('gate-q', row['version'], 'wrong-hash', 'audit-test')
        assert not repo._question_allowed('owner-a', repo.question_row('gate-q'))
    finally:
        db.close()


def test_question_versions_are_kept_when_repair_is_applied(tmp_path):
    db = Database(tmp_path / 'data' / 'workspace.sqlite')
    try:
        apply_schema(db)
        repo = CatalogRepository(db).ensure_schema()
        _seed_question(repo)
        old = repo.question_row('gate-q')
        with pytest.raises(AppError, match='QUESTION_ID_CONFLICT'):
            repo.add_question({'id': 'gate-q', 'type': 'single', 'prompt': '修复后的题干', 'options': ['1', '2', '3', '4'],
                               'answer': 1, 'explanation': '修复解析。', 'subject': '数据结构', 'visibility': 'public_fixed',
                               'scene': 'course', 'reviewStatus': 'approved', 'licenseStatus': 'original'})
        repo.replace_question_version({'id': 'gate-q', 'version': 2, 'type': 'single', 'prompt': '修复后的题干',
                                       'options': ['1', '2', '3', '4'], 'answer': 1,
                                       'explanation': '修复解析。', 'subject': '数据结构', 'visibility': 'public_fixed',
                                       'scene': 'course', 'reviewStatus': 'approved', 'licenseStatus': 'original'})
        current = repo.question_row('gate-q')
        assert current['version'] == 2 and current['prompt'] == '修复后的题干'
        assert repo.question_row('gate-q', 1)['prompt'] == old['prompt']
    finally:
        db.close()
