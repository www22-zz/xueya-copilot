"""R6 unified learning loop (additive module; wired in by the lead, never by editing app.py).

Owns no model calls. Every number and every queue item is derived from authoritative
server records:

* wrong questions and mastery come from catalog ``attempts`` (latest attempt per
  question is authoritative; per-scene latest attempts feed the scene counters),
* the legacy wrong-question book (``practice:<accountId>`` event log written by
  practice_api/PracticeState) is merged by question id, never invented,
* questions quarantined by the R1 v2 publication gate keep their historical attempts
  and an explicit correction/quarantine marker, but never expose answers again,
* personal extension links are stored per owner and only accept the request owner's
  own personal nodes.

Install pattern mirrors catalog_api so the lead integration is a single call::

    from .learning_loop import install_learning_loop
    install_learning_loop(app)
"""
from __future__ import annotations

import json
import re
import secrets

from fastapi import APIRouter, Request

from .account_scope import account_owner
from .catalog import CatalogRepository, schema_ready
from .common import AppError, digest, dumps, identifier, require, utc_now
from .exam_state import active_question_ids, catalog_active_question_ids
from .practice_rules import ACTIONS as PRACTICE_ACTIONS, apply as apply_practice_rule, entry as practice_entry

PREFIX = '/api/learning/space/catalog/learning-loop'
SCENES = ('course', 'exam408')
REVIEW_SCENES = ('all',) + SCENES
MAX_REVIEW_LIMIT = 500
MAX_RETRY_QUESTIONS = 100
MAX_OPERATION_ID = 150
CORRECTION_NOTE = '该历史题未通过 R1 质量门禁（v2 审核/发布门禁），已隔离且不再提供标准答案；历史作答与错题记录保留，不被静默删除。'

SCHEMA_STATEMENTS = (
    'CREATE TABLE IF NOT EXISTS learning_loop_retries ('
    ' owner_id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,'
    ' question_ids_json TEXT NOT NULL DEFAULT "[]", result_json TEXT NOT NULL,'
    ' created_at TEXT NOT NULL, PRIMARY KEY(owner_id, operation_id))',
    'CREATE TABLE IF NOT EXISTS learning_loop_link_ops ('
    ' owner_id TEXT NOT NULL, operation_id TEXT NOT NULL, action TEXT NOT NULL,'
    ' request_hash TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL,'
    ' PRIMARY KEY(owner_id, operation_id))',
    'CREATE TABLE IF NOT EXISTS learning_loop_personal_links ('
    ' owner_id TEXT NOT NULL, personal_node_id TEXT NOT NULL, public_node_id TEXT NOT NULL,'
    ' status TEXT NOT NULL DEFAULT "active", operation_id TEXT NOT NULL,'
    ' created_at TEXT NOT NULL, updated_at TEXT NOT NULL,'
    ' PRIMARY KEY(owner_id, personal_node_id, public_node_id))',
    'CREATE INDEX IF NOT EXISTS idx_learning_loop_links_owner '
    'ON learning_loop_personal_links(owner_id, status)',
)


def _operation_id(value):
    require(isinstance(value, str) and 1 <= len(value) <= MAX_OPERATION_ID, 'INVALID_OPERATION_ID')
    return value


def _amount(value, fallback=0.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    return float(value)


class LearningLoopService:
    """Read models and idempotent writes for the unified learning loop."""

    def __init__(self, db, *, platform=None):
        self.db = db
        self.platform = platform
        self.repo = CatalogRepository(db)
        self._schema_ready = False
        self._bank_index = None

    # ------------------------------------------------------------------ schema
    def ensure_schema(self):
        require(schema_ready(self.db), 'CATALOG_SCHEMA_NOT_APPLIED')
        if self._schema_ready:
            return self
        with self.db.transaction():
            for statement in SCHEMA_STATEMENTS:
                self.db.execute(statement)
        self._schema_ready = True
        return self

    # --------------------------------------------------------------- identities
    def _account_record(self, owner_id):
        rows = self.db.all("SELECT key,value FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%' ORDER BY key")
        for row in rows:
            try:
                value = json.loads(row['value'])
            except (ValueError, TypeError):
                continue
            if isinstance(value, dict) and account_owner(value) == owner_id:
                return value
        return None

    def exam_username(self, owner_id):
        """Username used by the legacy prefixed owners (space:/practice:)."""
        row = self.db.one('SELECT username FROM app_users WHERE owner_id=?', (owner_id,))
        if row and row.get('username'):
            return row['username']
        record = self._account_record(owner_id)
        return record.get('username') if record else None

    def _legacy_account_ids(self, owner_id):
        """Account ids the old practice book used, most specific first (mirrors practice_api)."""
        output = []
        record = self._account_record(owner_id)
        if record:
            for key in ('learningOwner', 'username'):
                value = record.get(key)
                if isinstance(value, str) and value and value not in output:
                    output.append(value)
        username = self.exam_username(owner_id)
        if username and username not in output:
            output.append(username)
        if owner_id == 'local-user' and 'local' not in output:
            output.append('local')
        return output

    # ------------------------------------------------------------ attempts view
    def _attempt_rows(self, owner_id):
        return self.db.all('SELECT rowid AS seq,* FROM attempts WHERE owner_id=? ORDER BY created_at, rowid', (owner_id,))

    @staticmethod
    def _outcome(row):
        """Evidence-based attempt outcome: wrong / mastered / unresolved.

        ``pending`` means the server has not judged the answer yet; it is not proof
        the student was wrong, so it is reported as unresolved instead of inflating
        the wrong-question count. ``invalid-answer`` is a real judged mismatch.
        """
        status = row.get('grading_status')
        if status == 'invalid-answer':
            return 'wrong'
        if status in ('pending', None):
            return 'unresolved'
        score, maximum = row.get('score'), row.get('max_score')
        if score is None or maximum is None:
            return 'unresolved'
        return 'mastered' if _amount(score) >= _amount(maximum) else 'wrong'

    def _latest(self, rows):
        latest, scene_latest, history = {}, {}, {}
        for row in rows:
            question_id = row['question_id']
            latest[question_id] = row
            scene_latest[(question_id, row['scene'])] = row
            history.setdefault(question_id, []).append(row)
        return latest, scene_latest, history

    def _active_question_ids(self, owner_id):
        ids = set(catalog_active_question_ids(self.db, owner_id))
        username = self.exam_username(owner_id)
        if username:
            ids.update(active_question_ids(self.db, username))
        return ids

    def _question_meta(self, owner_id, question_id, version=None):
        """Question row + gate/publication state; never raises for historical ids."""
        question = self.repo.question_row(question_id, version)
        publication = self.db.one('SELECT status,updated_at FROM question_publications WHERE question_id=?', (question_id,))
        payload = {'question': question, 'publication': publication,
                   'quarantined': bool(publication and publication.get('status') == 'quarantined'),
                   'allowed': False}
        if question is not None:
            payload['allowed'] = bool(self.repo._question_allowed(owner_id, question))
        return payload

    def _audit_reasons(self, question_id, version):
        row = self.db.one('SELECT verdict,failure_reasons_json,created_at FROM question_audits '
                          'WHERE question_id=? AND question_version=? ORDER BY created_at DESC LIMIT 1',
                          (question_id, int(version or 1)))
        if not row:
            return {'verdict': None, 'reasons': [], 'auditedAt': None}
        reasons = []
        try:
            value = json.loads(row.get('failure_reasons_json') or '[]')
            if isinstance(value, list):
                reasons = [str(item)[:300] for item in value if item][:8]
            elif isinstance(value, dict):
                reasons = [str(item)[:300] for item in value.values() if item][:8]
        except (ValueError, TypeError):
            reasons = []
        return {'verdict': row.get('verdict'), 'reasons': reasons, 'auditedAt': row.get('created_at')}

    def _node_for_question(self, question_id, version):
        row = self.db.one('SELECT qk.node_id,qk.role,n.title,n.course_id,n.level FROM question_knowledge qk '
                          'LEFT JOIN knowledge_nodes n ON n.id=qk.node_id '
                          'WHERE qk.question_id=? AND qk.question_version=? ORDER BY qk.role,qk.node_id LIMIT 1',
                          (question_id, int(version or 1)))
        if row is None:
            row = self.db.one('SELECT qk.node_id,qk.role,n.title,n.course_id,n.level FROM question_knowledge qk '
                              'LEFT JOIN knowledge_nodes n ON n.id=qk.node_id '
                              'WHERE qk.question_id=? ORDER BY qk.question_version DESC LIMIT 1', (question_id,))
        return row

    @staticmethod
    def _public_body(question):
        if not question:
            return {'prompt': None, 'options': None, 'parts': None}
        parts = None
        if question.get('parts_json'):
            try:
                raw = json.loads(question['parts_json'])
                if isinstance(raw, list):
                    parts = [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')}
                             for part in raw if isinstance(part, dict)]
            except (ValueError, TypeError):
                parts = None
        options = None
        if question.get('options_json'):
            try:
                options = json.loads(question['options_json'])
            except (ValueError, TypeError):
                options = None
        return {'prompt': question.get('prompt'), 'options': options, 'parts': parts}

    def _legacy_practice_wrong(self, owner_id):
        """Derive the old practice wrong book from its authoritative event log.

        The event rows are the same records PracticeState derives from; replaying them
        with practice_rules keeps one status model. Read-only: no state is created.
        """
        for account_id in self._legacy_account_ids(owner_id):
            user_id = 'practice:' + account_id
            rows = self.db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='event' AND deleted=0", (user_id,))
            if not rows:
                continue
            events = []
            for row in rows:
                try:
                    value = json.loads(row['data'])
                except (ValueError, TypeError):
                    continue
                if not isinstance(value, dict) or not isinstance(value.get('questionId'), str):
                    continue
                if value.get('action') not in PRACTICE_ACTIONS:
                    continue
                events.append(value)
            ordered = sorted(events, key=lambda event: (event.get('effectiveAt') or event.get('at') or '',
                                                        event.get('serverSeq', 0), event.get('id') or ''))
            progress = {}
            for event in ordered:
                question = {'id': event['questionId'], 'type': event.get('questionType')}
                action = event['action']
                # PracticeState.derive gives offline concurrent state choices a lawful
                # deterministic status before the normal rule runs; mirror it exactly.
                if event.get('clientTs') and action in ('master', 'conquer', 'fuzzy', 'reset'):
                    cell = practice_entry(progress, question['id'])
                    cell['status'] = ('wrong' if action == 'conquer'
                                      else 'mastered' if action == 'reset' else 'pending')
                try:
                    apply_practice_rule(progress, question, action,
                                        {**(event.get('payload') or {}),
                                         'at': event.get('effectiveAt') or event.get('at')})
                except (ValueError, KeyError, TypeError):
                    continue
            wrong = {}
            for question_id, row in progress.items():
                if row.get('status') == 'wrong':
                    wrong[question_id] = {
                        'questionId': question_id,
                        'legacySource': 'practice-book',
                        'legacyAccount': account_id,
                        'legacyEventKey': 'practice:' + account_id,
                        'wrongCount': int(row.get('wrongCount') or 0),
                        'lastWrongAt': row.get('lastWrongAt') or row.get('wrongEnteredAt'),
                        'wrongEnteredAt': row.get('wrongEnteredAt'),
                        'revision': row.get('revision', 0),
                    }
            return {'records': wrong, 'eventCount': len(ordered), 'accountId': account_id}
        return {'records': {}, 'eventCount': 0, 'accountId': None}

    def _legacy_bank_question(self, question_id):
        if self._bank_index is None:
            try:
                from .practice_bank import bank
                self._bank_index = {item['id']: item for item in bank().get('questions') or []}
            except Exception:
                self._bank_index = {}
        return self._bank_index.get(question_id)

    def _review_entry(self, owner_id, question_id, latest, scene_latest, history, active_ids, legacy):
        # Visibility, answer and retry follow the CURRENT published version (same as
        # catalog_api/repository reads). The attempt version is kept as history and
        # flagged when the question was revised after the attempt.
        meta = self._question_meta(owner_id, question_id)
        question = meta['question']
        retrieval_version = (question or {}).get('version') or latest.get('question_version')
        node = self._node_for_question(question_id, retrieval_version)
        body = self._public_body(question)
        wrong_scenes = []
        scene_stats = {}
        for scene in SCENES:
            row = scene_latest.get((question_id, scene))
            if row is None:
                continue
            outcome = self._outcome(row)
            scene_stats[scene] = {'attempts': sum(1 for item in history if item['scene'] == scene),
                                  'wrong': outcome == 'wrong', 'outcome': outcome,
                                  'lastAttemptAt': row.get('created_at'), 'score': row.get('score'),
                                  'maxScore': row.get('max_score'), 'gradingStatus': row.get('grading_status')}
            if outcome == 'wrong':
                wrong_scenes.append(scene)
        earlier_wrong = [item['created_at'] for item in history if self._outcome(item) == 'wrong']
        wrong_count = len(earlier_wrong)
        last_wrong_at = max(earlier_wrong) if earlier_wrong else None
        quarantined = meta['quarantined']
        hidden = question_id in active_ids
        reveal = bool(meta['allowed']) and not quarantined and not hidden
        payload = {
            'questionId': question_id,
            'version': (question or {}).get('version') or latest.get('question_version'),
            'type': (question or {}).get('type'),
            'subject': (question or {}).get('subject') or '',
            'topic': (question or {}).get('topic') or '',
            'difficulty': (question or {}).get('difficulty') or '',
            'prompt': body['prompt'],
            'options': body['options'],
            'parts': body['parts'],
            'courseId': (node or {}).get('course_id') or (question or {}).get('course_id'),
            'nodeId': (node or {}).get('node_id'),
            'nodeTitle': (node or {}).get('title') or '',
            'nodeLevel': (node or {}).get('level'),
            'sourceType': (question or {}).get('source_type'),
            'reviewStatus': (question or {}).get('review_status'),
            'scenes': wrong_scenes,
            'sceneStats': scene_stats,
            'lastAttempt': {'score': latest.get('score'), 'maxScore': latest.get('max_score'),
                            'gradingStatus': latest.get('grading_status'), 'scene': latest.get('scene'),
                            'paperId': latest.get('paper_id'), 'createdAt': latest.get('created_at'),
                            'outcome': self._outcome(latest)},
            'attemptCount': len(history),
            'wrongCount': wrong_count,
            'lastWrongAt': last_wrong_at,
            'answerHidden': hidden,
            'quarantined': quarantined,
            'questionAvailable': question is not None,
            'publicationStatus': (meta['publication'] or {}).get('status'),
            'retryable': bool(meta['allowed']) and not quarantined and not hidden,
            'attemptedVersion': latest.get('question_version'),
            'currentVersion': (question or {}).get('version'),
            'contentChanged': bool(question and latest.get('question_version') not in (None, question.get('version'))),
            'sources': ['catalog-attempts'],
        }
        if payload['contentChanged']:
            payload['revisionNote'] = ('作答版本已被修订；当前按最新发布版本展示答案/复练内容，历史作答保留。')
        if question is None:
            payload['recoveryNote'] = '该题在 catalog 中已无版本快照，仅保留真实历史作答记录（未静默删除）。'
        if quarantined:
            audit = self._audit_reasons(question_id, retrieval_version)
            payload['correctionNote'] = CORRECTION_NOTE
            payload['quarantine'] = {'status': 'quarantined', 'verdict': audit.get('verdict'),
                                     'failureReasons': audit.get('reasons'), 'auditedAt': audit.get('auditedAt'),
                                     'note': CORRECTION_NOTE}
        if reveal:
            payload['answer'] = json.loads(question['answer_json'])
            payload['explanation'] = question.get('explanation')
        if legacy:
            payload['sources'].append('legacy-practice-book')
            payload['legacy'] = legacy
            if legacy.get('wrongCount') and not wrong_count:
                payload['wrongCount'] = int(legacy['wrongCount'])
            if legacy.get('lastWrongAt') and (not payload['lastWrongAt'] or legacy['lastWrongAt'] > payload['lastWrongAt']):
                payload['lastWrongAt'] = legacy['lastWrongAt']
        return payload

    def _legacy_only_entry(self, legacy):
        question_id = legacy['questionId']
        bank_question = self._legacy_bank_question(question_id)
        prompt = bank_question.get('prompt') if bank_question else None
        return {
            'questionId': question_id,
            'version': None,
            'type': (bank_question or {}).get('type'),
            'subject': (bank_question or {}).get('subject') or '',
            'topic': (bank_question or {}).get('topic') or '',
            'difficulty': (bank_question or {}).get('difficulty') or '',
            'prompt': prompt,
            'options': (bank_question or {}).get('options'),
            'parts': None,
            'courseId': None,
            'nodeId': None,
            'nodeTitle': '',
            'scenes': ['legacy'],
            'sceneStats': {},
            'lastAttempt': None,
            'attemptCount': 0,
            'wrongCount': int(legacy.get('wrongCount') or 0),
            'lastWrongAt': legacy.get('lastWrongAt'),
            'answerHidden': False,
            'quarantined': False,
            'questionAvailable': False,
            'publicationStatus': None,
            'retryable': False,
            'sources': ['legacy-practice-book'],
            'legacy': legacy,
            'legacyOnly': True,
            'recoveryNote': ('旧错题本历史记录：该题不属于当前 catalog 发布题池，保留原 ID 与来源，'
                             '不进入新题库复练，也不计入 catalog 掌握度。'),
        }

    def review_data(self, owner_id):
        self.ensure_schema()
        rows = self._attempt_rows(owner_id)
        latest, scene_latest, history = self._latest(rows)
        active_ids = self._active_question_ids(owner_id)
        legacy_book = self._legacy_practice_wrong(owner_id)
        legacy_records = legacy_book['records']
        entries = {}
        unresolved = 0
        for question_id, row in latest.items():
            outcome = self._outcome(row)
            if outcome == 'unresolved':
                unresolved += 1
            if outcome != 'wrong':
                continue
            entries[question_id] = self._review_entry(owner_id, question_id, row, scene_latest,
                                                      history[question_id], active_ids,
                                                      legacy_records.get(question_id))
        for legacy in legacy_records.values():
            question_id = legacy['questionId']
            if question_id in entries or question_id in latest:
                continue
            entries[question_id] = self._legacy_only_entry(legacy)
        items = list(entries.values())
        items.sort(key=lambda item: ((item.get('lastWrongAt') or ''), item['questionId']), reverse=True)
        scene_counts = {'all': len(items), 'legacy': sum(1 for item in items if item.get('legacyOnly'))}
        for scene in SCENES:
            scene_counts[scene] = sum(1 for item in items if scene in (item.get('scenes') or []))
        quarantined = sum(1 for item in items if item.get('quarantined'))
        answer_hidden = sum(1 for item in items if item.get('answerHidden'))
        return {
            'items': items,
            'sceneCounts': scene_counts,
            'counts': {'all': len(items), **scene_counts, 'quarantined': quarantined,
                       'answerHidden': answer_hidden,
                       'retryable': sum(1 for item in items if item.get('retryable')),
                       'legacyMerged': sum(1 for item in items if item.get('legacy') and not item.get('legacyOnly')),
                       'legacyOnly': scene_counts['legacy']},
            'attempts': {'total': len(rows), 'distinctQuestions': len(latest),
                         'wrongQuestions': len(items) - scene_counts['legacy'],
                         'unresolvedLatest': unresolved,
                         'byScene': self._scene_attempt_counts(rows)},
            'legacy': {'records': len(legacy_records), 'events': legacy_book['eventCount'],
                       'accountId': legacy_book['accountId'], 'source': 'practice-book event log'},
            'activeExamQuestions': len(active_ids),
            'policy': {
                'authority': 'catalog attempts · latest attempt per question decides wrong/mastered',
                'unresolved': 'grading_status=pending is reported separately, never counted as a wrong answer',
                'legacy': 'old practice-book event log merged by questionId; missing old ids preserved as legacy-only',
                'quarantine': 'R1-quarantined questions keep historical attempts + correction note; answers stay closed',
                'answerBoundary': 'answers hidden while the owner has a running catalog/legacy exam containing the question',
            },
        }

    @staticmethod
    def _scene_attempt_counts(rows):
        counts = {}
        for row in rows:
            entry = counts.setdefault(row['scene'], {'attempts': 0, 'questions': set()})
            entry['attempts'] += 1
            entry['questions'].add(row['question_id'])
        return {scene: {'attempts': value['attempts'], 'questions': len(value['questions'])}
                for scene, value in counts.items()}

    # ---------------------------------------------------------------- summary
    def summary(self, owner_id, *, review_data=None, mastery_data=None):
        data = review_data if review_data is not None else self.review_data(owner_id)
        mastery = mastery_data if mastery_data is not None else self.mastery(owner_id)
        nodes = [node for course in mastery['courses'] for node in course['nodes']]
        learned = sum(1 for node in nodes if node['status'] in ('mastered', 'weak', 'pending'))
        return {
            'summary': {
                'attempts': data['attempts'],
                'wrongQuestions': data['attempts']['wrongQuestions'],
                'reviewPending': data['counts']['retryable'],
                'masteredNodes': sum(1 for node in nodes if node['status'] == 'mastered'),
                'learnedNodes': learned,
                'unlearnedNodes': sum(1 for node in nodes if node['status'] == 'unlearned'),
                'sceneCounts': {'all': data['counts']['all'], 'course': data['counts']['course'],
                                'exam408': data['counts']['exam408'], 'legacy': data['counts']['legacy']},
                'quarantinedHistorical': data['counts']['quarantined'],
                'legacyMerged': data['counts']['legacyMerged'],
                'unresolvedAttempts': data['attempts']['unresolvedLatest'],
                'latestAttempts': data['attempts']['distinctQuestions'],
                'coursesWithEvidence': sum(1 for course in mastery['courses'] if course['attempted'] > 0),
                'subjectsWithEvidence': sum(1 for subject in mastery['subjects'] if subject['attempted'] > 0),
                'activeExamQuestions': data['activeExamQuestions'],
                'evidence': {
                    'attempts': 'catalog attempts table (scene: ' + ', '.join(sorted(data['attempts']['byScene'])) + ')',
                    'wrong': 'latest attempt per question is graded/self-assessed below max score',
                    'legacy': 'practice:<account> event log merged by questionId when present',
                    'mastery': 'only visible, publication-gated questions with a real graded attempt',
                    'unlearned': 'node has questions but no real attempt -> reported as unlearned, no percentage',
                },
            },
            'scenes': data['attempts']['byScene'],
            'legacy': data['legacy'],
        }

    # ----------------------------------------------------------------- review
    def review(self, owner_id, *, scene='all', limit=100, review_data=None):
        require(scene in REVIEW_SCENES, 'INVALID_SCENE')
        limit = max(1, min(MAX_REVIEW_LIMIT, int(limit)))
        data = review_data if review_data is not None else self.review_data(owner_id)
        if scene == 'all':
            items = data['items']
        else:
            items = [item for item in data['items'] if scene in (item.get('scenes') or [])]
        return {
            'scene': scene,
            'count': len(items),
            'limited': len(items[:limit]),
            'questions': items[:limit],
            'counts': data['counts'],
            'sceneCounts': data['sceneCounts'],
            'attempts': data['attempts'],
            'legacy': data['legacy'],
            'activeExamQuestions': data['activeExamQuestions'],
            'policy': data['policy'],
        }

    # ------------------------------------------------------------ weak points
    def weak_points(self, owner_id, *, mastery_data=None):
        mastery = mastery_data if mastery_data is not None else self.mastery(owner_id)
        courses = []
        for course in mastery['courses']:
            nodes = course['nodes']
            courses.append({
                'courseId': course['courseId'],
                'name': course['name'],
                'nodeCount': len(nodes),
                'attemptedNodes': sum(1 for node in nodes if node['attempted'] > 0),
                'masteredNodes': sum(1 for node in nodes if node['status'] == 'mastered'),
                'weakNodes': sum(1 for node in nodes if node['status'] == 'weak'),
                'pendingNodes': sum(1 for node in nodes if node['status'] == 'pending'),
                'unlearnedNodes': sum(1 for node in nodes if node['status'] == 'unlearned'),
                'nodes': nodes,
            })
        courses.sort(key=lambda item: (-item['weakNodes'], item['courseId']))
        return {
            'courses': courses,
            'totals': {
                'weakNodes': sum(course['weakNodes'] for course in courses),
                'unlearnedNodes': sum(course['unlearnedNodes'] for course in courses),
                'masteredNodes': sum(course['masteredNodes'] for course in courses),
            },
            'policy': {
                'evidence': 'only real catalog attempts on visible, publication-gated questions are aggregated',
                'unlearned': 'nodes with questions but zero attempts are marked unlearned; no percentage is invented',
                'quarantined': 'attempts on R1-quarantined questions are kept in review history but excluded from mastery aggregation',
            },
        }

    def review_overview(self, owner_id, *, scene='all', limit=100):
        """Calculate the review and mastery evidence once for the full review page."""
        data = self.review_data(owner_id)
        mastery = self.mastery(owner_id)
        return {**self.review(owner_id, scene=scene, limit=limit, review_data=data),
                'overview': {'summary': self.summary(owner_id, review_data=data, mastery_data=mastery),
                             'weak': self.weak_points(owner_id, mastery_data=mastery),
                             'mastery': mastery}}

    # ---------------------------------------------------------------- mastery
    def _visible_question_map(self, owner_id):
        """Visible question rows for an owner, keyed by id (publication gate applied)."""
        rows = self.db.all(
            "SELECT q.id, q.current_version AS version, q.visibility, q.owner_id, v.type, v.subject, v.topic,"
            " v.review_status, v.license_status, v.content_hash, q.scene"
            " FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version"
            " WHERE q.status='active'")
        output = {}
        gate = self.repo.audit_gate_version()
        publications = self.repo._publication_map([row['id'] for row in rows], gate)
        for row in rows:
            if self.repo._question_allowed(owner_id, row, gate=gate, publications=publications):
                output[row['id']] = row
        return output

    def _attempt_history(self, owner_id, question_ids):
        if not question_ids:
            return {}
        ids = list(question_ids)
        placeholders = ','.join('?' for _ in ids)
        rows = self.db.all('SELECT * FROM attempts WHERE owner_id=? AND question_id IN (' + placeholders + ') '
                           'ORDER BY created_at, rowid', (owner_id, *ids))
        output = {}
        for row in rows:
            output.setdefault(row['question_id'], []).append(row)
        return output

    def _course_node_stats(self, owner_id, course_id, question_ids, latest):
        node_rows = self.db.all('SELECT id,parent_id,title,level,sort FROM knowledge_nodes WHERE course_id=? ORDER BY parent_id,sort,title',
                                (course_id,))
        if not node_rows:
            return []
        ids = [node['id'] for node in node_rows]
        placeholders = ','.join('?' for _ in ids)
        link_rows = self.db.all(
            'SELECT qk.node_id,qk.question_id FROM question_knowledge qk '
            "JOIN questions q ON q.id=qk.question_id AND q.status='active' "
            'JOIN question_versions v ON v.question_id=q.id AND v.version=qk.question_version '
            'WHERE qk.node_id IN (' + placeholders + ')', tuple(ids))
        node_questions = {}
        for row in link_rows:
            if row['question_id'] in question_ids:
                node_questions.setdefault(row['node_id'], set()).add(row['question_id'])
        history = self._attempt_history(owner_id, question_ids)
        output = []
        for node in node_rows:
            linked = node_questions.get(node['id'], set())
            if not linked:
                continue
            attempted = [qid for qid in linked if qid in latest]
            mastered = [qid for qid in attempted if self._outcome(latest[qid]) == 'mastered']
            if not attempted:
                status = 'unlearned'
            elif len(mastered) >= len(linked):
                status = 'mastered'
            elif any(self._outcome(latest[qid]) == 'wrong' for qid in attempted):
                status = 'weak'
            elif any(self._outcome(latest[qid]) == 'pending' for qid in attempted):
                status = 'pending'
            else:
                status = 'learning'
            wrong_count = 0
            last_wrong = None
            for qid in linked:
                for row in history.get(qid, ()):
                    if self._outcome(row) == 'wrong':
                        wrong_count += 1
                        stamp = row.get('created_at') or ''
                        if last_wrong is None or stamp > last_wrong:
                            last_wrong = stamp
            output.append({
                'nodeId': node['id'],
                'title': node['title'],
                'level': node['level'],
                'parentId': node['parent_id'],
                'questionCount': len(linked),
                'attempted': len(attempted),
                'mastered': len(mastered),
                'wrongCount': wrong_count,
                'lastWrongAt': last_wrong,
                'status': status,
                'accuracy': round(len(mastered) / len(attempted), 4) if attempted else None,
            })
        return output

    def mastery(self, owner_id):
        """Course/subject mastery. Course numbers mirror CatalogRepository.mastery exactly.

        Additions are strictly derived from the same real attempts: per-node status,
        explicit unlearned nodes and 408 subject aggregation. No attempt means no
        percentage anywhere.
        """
        self.ensure_schema()
        question_ids_by_course = {
            course['id']: {question['id'] for question in self.repo.course_questions(owner_id, course['id'], include_content=False)['questions']}
            for course in self.repo.visible_courses(owner_id)
        }
        base = self.repo.mastery(owner_id, question_ids_by_course=question_ids_by_course)
        visible = self._visible_question_map(owner_id)
        attempts = self.db.all('SELECT * FROM attempts WHERE owner_id=? ORDER BY created_at, rowid', (owner_id,))
        latest = {}
        for row in attempts:
            latest[row['question_id']] = row
        courses = []
        node_status = {}
        for course in base['courses']:
            question_ids = question_ids_by_course[course['courseId']]
            nodes = self._course_node_stats(owner_id, course['courseId'], question_ids, latest)
            for node in nodes:
                node_status[node['nodeId']] = node['status']
            courses.append({
                **course,
                'nodes': nodes,
                'unlearnedNodes': sum(1 for node in nodes if node['status'] == 'unlearned'),
                'weakNodes': sum(1 for node in nodes if node['status'] == 'weak'),
                'masteredNodes': sum(1 for node in nodes if node['status'] == 'mastered'),
                'pendingNodes': sum(1 for node in nodes if node['status'] == 'pending'),
            })
        subjects = self._subject_mastery(owner_id, visible, latest, node_status)
        return {'courses': courses, 'subjects': subjects,
                'policy': {'courseNumbers': 'identical to CatalogRepository.mastery (visible publication-gated questions only)',
                           'unlearned': 'a node with questions but zero attempts is unlearned; accuracy stays null',
                           'quarantined': 'quarantined questions are not visible therefore never counted as learned'}}

    def _subject_mastery(self, owner_id, visible, latest, node_status):
        subject_questions = {}
        for qid, row in visible.items():
            subject = row.get('subject') or ''
            if not subject:
                continue
            subject_questions.setdefault(subject, set()).add(qid)
        output = []
        all_qids = sorted({qid for qids in subject_questions.values() for qid in qids})
        first_nodes = {}
        for start in range(0, len(all_qids), 400):
            chunk = all_qids[start:start + 400]
            marks = ','.join('?' for _ in chunk)
            for row in self.db.all('SELECT question_id,node_id FROM question_knowledge WHERE question_id IN (' + marks + ') '
                                   'ORDER BY question_id,question_version,node_id,role,part_id', tuple(chunk)):
                first_nodes.setdefault(row['question_id'], row['node_id'])
        for subject in sorted(subject_questions):
            qids = subject_questions[subject]
            attempted = [qid for qid in qids if qid in latest]
            mastered = [qid for qid in attempted if self._outcome(latest[qid]) == 'mastered']
            node_ids = {first_nodes[qid] for qid in qids if qid in first_nodes}
            statuses = [node_status[node_id] for node_id in node_ids if node_id in node_status]
            output.append({
                'subject': subject,
                'questionCount': len(qids),
                'attempted': len(attempted),
                'mastered': len(mastered),
                'accuracy': round(len(mastered) / len(attempted), 4) if attempted else None,
                'unlearnedNodes': sum(1 for status in statuses if status == 'unlearned'),
                'masteredNodes': sum(1 for status in statuses if status == 'mastered'),
                'weakNodes': sum(1 for status in statuses if status == 'weak'),
            })
        return output

    # ------------------------------------------------------------------ retry
    def _retry_items(self, owner_id, question_ids):
        active_ids = self._active_question_ids(owner_id)
        items, skipped = [], []
        for question_id in question_ids:
            meta = self._question_meta(owner_id, question_id)
            question = meta['question']
            if question is None:
                skipped.append({'questionId': question_id, 'reason': 'QUESTION_NOT_FOUND'})
                continue
            if meta['quarantined']:
                skipped.append({'questionId': question_id, 'reason': 'QUESTION_QUARANTINED'})
                continue
            if not meta['allowed']:
                skipped.append({'questionId': question_id, 'reason': 'QUESTION_UNAVAILABLE'})
                continue
            if question_id in active_ids:
                skipped.append({'questionId': question_id, 'reason': 'ACTIVE_EXAM_QUESTION'})
                continue
            body = self._public_body(question)
            node = self._node_for_question(question_id, question.get('version'))
            items.append({
                'questionId': question_id,
                'version': question.get('version'),
                'type': question.get('type'),
                'subject': question.get('subject') or '',
                'topic': question.get('topic') or '',
                'difficulty': question.get('difficulty') or '',
                'scene': question.get('scene'),
                'courseId': (node or {}).get('course_id') or question.get('course_id'),
                'nodeId': (node or {}).get('node_id'),
                'nodeTitle': (node or {}).get('title') or '',
                'prompt': body['prompt'],
                'options': body['options'],
                'parts': body['parts'],
                'answerIncluded': False,
            })
        return items, skipped

    def retry(self, owner_id, value):
        """Build a retry queue with public bodies only; idempotent per operationId."""
        self.ensure_schema()
        question_ids = value.get('questionIds')
        require(isinstance(question_ids, list) and 1 <= len(question_ids) <= MAX_RETRY_QUESTIONS, 'INVALID_QUESTION_IDS')
        cleaned = []
        for question_id in question_ids:
            identifier(question_id)
            if question_id not in cleaned:
                cleaned.append(question_id)
        operation = _operation_id(value.get('operationId'))
        request_hash = digest({'kind': 'retry', 'questionIds': cleaned})
        with self.db.transaction():
            existing = self.db.one('SELECT request_hash,result_json FROM learning_loop_retries WHERE owner_id=? AND operation_id=?',
                                   (owner_id, operation))
            if existing:
                require(existing.get('request_hash') == request_hash, 'IDEMPOTENCY_CONFLICT')
                result = json.loads(existing['result_json'])
                result['replayed'] = True
                return result
            items, skipped = self._retry_items(owner_id, cleaned)
            stamp = utc_now()
            result = {'operationId': operation, 'replayed': False, 'count': len(items),
                      'skippedCount': len(skipped), 'questions': items, 'skipped': skipped,
                      'answerIncluded': False, 'createdAt': stamp,
                      'policy': {'answer': 'retry payload never contains answers/explanations or rubric references',
                                 'visibility': 'only questions visible to the request owner and published by the R1 gate',
                                 'quarantine': 'R1-quarantined questions are skipped, not revived',
                                 'activeExam': 'questions inside a running exam are skipped'}}
            self.db.execute('INSERT INTO learning_loop_retries(owner_id,operation_id,request_hash,question_ids_json,result_json,created_at) '
                            'VALUES(?,?,?,?,?,?)',
                            (owner_id, operation, request_hash, dumps(cleaned), dumps(result), stamp))
            self._record_event(owner_id, 'retry-prepared', None, operation,
                               {'questionIds': cleaned, 'items': [item['questionId'] for item in items],
                                'skipped': skipped, 'count': len(items)})
            return result

    def retry_record(self, owner_id, operation_id):
        self.ensure_schema()
        operation = _operation_id(operation_id)
        row = self.db.one('SELECT operation_id,question_ids_json,result_json,created_at FROM learning_loop_retries '
                          'WHERE owner_id=? AND operation_id=?', (owner_id, operation))
        require(row is not None, 'RETRY_NOT_FOUND')
        return {'operationId': row['operation_id'], 'questionIds': json.loads(row['question_ids_json']),
                'result': json.loads(row['result_json']), 'createdAt': row['created_at']}

    # ---------------------------------------------------------------- evidence
    def _record_event(self, owner_id, action, question_id, operation_id, payload):
        stamp = utc_now()
        event_id = 'll-' + digest([owner_id, action, operation_id, stamp])[:40]
        self.db.execute('INSERT OR IGNORE INTO learning_events'
                        '(id,owner_id,scene,action,question_id,question_version,payload_json,effective_at,source,created_at) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (event_id, owner_id, 'learning-loop', action, question_id, None,
                         dumps({**payload, 'operationId': operation_id}), stamp, 'learning-loop', stamp))
        return event_id

    def evidence(self, owner_id, *, limit=50):
        self.ensure_schema()
        limit = max(1, min(200, int(limit)))
        rows = self.db.all('SELECT id,action,question_id,payload_json,created_at FROM learning_events '
                           'WHERE owner_id=? AND scene=? ORDER BY created_at DESC LIMIT ?',
                           (owner_id, 'learning-loop', limit))
        items = []
        for row in rows:
            try:
                payload = json.loads(row['payload_json'] or '{}')
            except (ValueError, TypeError):
                payload = {}
            items.append({**{key: row[key] for key in ('id', 'action', 'question_id', 'created_at')},
                          'payload': payload})
        return {'count': len(items), 'events': items}

    # ---------------------------------------------------------- personal links
    def _personal_node(self, owner_id, node_id):
        node = self.repo.node(owner_id, node_id)['node']
        require(node.get('visibility') == 'personal' and node.get('owner_id') == owner_id, 'NODE_FORBIDDEN')
        return node

    def _public_link_target(self, owner_id, node_id):
        detail = self.repo.node(owner_id, node_id)
        node = detail['node']
        require(node.get('visibility') == 'public', 'PUBLIC_NODE_REQUIRED')
        course = self.repo.course(owner_id, node['course_id'])
        require(course.get('visibility') == 'public' and course.get('status') == 'published', 'PUBLIC_NODE_REQUIRED')
        return node

    def _link_payload(self, owner_id, personal_id, public_id, operation, created):
        personal = self.db.one('SELECT id,title,course_id FROM knowledge_nodes WHERE id=?', (personal_id,))
        public = self.db.one('SELECT id,title,course_id FROM knowledge_nodes WHERE id=?', (public_id,))
        course = self.db.one('SELECT id,name FROM course_catalog WHERE id=?', (public['course_id'],)) if public else None
        personal_course = self.db.one('SELECT id,name FROM course_catalog WHERE id=?', (personal['course_id'],)) if personal else None
        return {'ownerIsolation': 'server-authenticated owner only',
                'link': {'personalNodeId': personal_id, 'personalNodeTitle': (personal or {}).get('title'),
                         'personalCourseId': (personal or {}).get('course_id'),
                         'personalCourseName': (personal_course or {}).get('name'),
                         'publicNodeId': public_id, 'publicNodeTitle': (public or {}).get('title'),
                         'publicCourseId': (public or {}).get('course_id'),
                         'publicCourseName': (course or {}).get('name'),
                         'operationId': operation, 'createdAt': utc_now()},
                'created': created}

    def _link_operation(self, owner_id, value, *, action):
        self.ensure_schema()
        personal_id = identifier(value.get('personalNodeId'))
        public_id = value.get('publicNodeId')
        if public_id is not None:
            public_id = identifier(public_id)
        require(public_id is not None or action == 'unlink', 'PUBLIC_NODE_REQUIRED')
        if action == 'link':
            require(personal_id != public_id, 'INVALID_LINK_TARGET')
        operation = _operation_id(value.get('operationId'))
        request_hash = digest({'kind': 'personal-link', 'action': action,
                               'personalNodeId': personal_id, 'publicNodeId': public_id})
        self._personal_node(owner_id, personal_id)
        if public_id is not None:
            if action == 'link':
                self._public_link_target(owner_id, public_id)
            else:
                exists = self.db.one('SELECT 1 AS x FROM knowledge_nodes WHERE id=?', (public_id,))
                require(exists is not None, 'NODE_NOT_FOUND')
        with self.db.transaction():
            existing = self.db.one('SELECT request_hash,result_json FROM learning_loop_link_ops WHERE owner_id=? AND operation_id=?',
                                   (owner_id, operation))
            if existing:
                require(existing.get('request_hash') == request_hash, 'IDEMPOTENCY_CONFLICT')
                result = json.loads(existing['result_json'])
                result['replayed'] = True
                return result
            stamp = utc_now()
            if action == 'link':
                row = self.db.one('SELECT status FROM learning_loop_personal_links '
                                  'WHERE owner_id=? AND personal_node_id=? AND public_node_id=?',
                                  (owner_id, personal_id, public_id))
                created = row is None or row.get('status') != 'active'
                self.db.execute('INSERT INTO learning_loop_personal_links'
                                '(owner_id,personal_node_id,public_node_id,status,operation_id,created_at,updated_at) '
                                'VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner_id,personal_node_id,public_node_id) '
                                'DO UPDATE SET status=excluded.status,operation_id=excluded.operation_id,'
                                'updated_at=excluded.updated_at',
                                (owner_id, personal_id, public_id, 'active', operation, stamp, stamp))
                result = {**self._link_payload(owner_id, personal_id, public_id, operation, created),
                          'operationId': operation, 'replayed': False, 'action': 'link', 'updatedAt': stamp}
                result['link']['created'] = created
                self._record_event(owner_id, 'personal-link', public_id, operation,
                                   {'personalNodeId': personal_id, 'publicNodeId': public_id, 'created': created})
            else:
                if public_id is None:
                    rows = self.db.all('SELECT public_node_id FROM learning_loop_personal_links '
                                       'WHERE owner_id=? AND personal_node_id=? AND status=?',
                                       (owner_id, personal_id, 'active'))
                else:
                    rows = self.db.all('SELECT public_node_id FROM learning_loop_personal_links '
                                       'WHERE owner_id=? AND personal_node_id=? AND public_node_id=? AND status=?',
                                       (owner_id, personal_id, public_id, 'active'))
                unlinked = [row['public_node_id'] for row in rows]
                for target in unlinked:
                    self.db.execute('UPDATE learning_loop_personal_links SET status=?,operation_id=?,updated_at=? '
                                    'WHERE owner_id=? AND personal_node_id=? AND public_node_id=?',
                                    ('unlinked', operation, stamp, owner_id, personal_id, target))
                    self._record_event(owner_id, 'personal-unlink', target, operation,
                                       {'personalNodeId': personal_id, 'publicNodeId': target})
                result = {'action': 'unlink', 'operationId': operation, 'replayed': False,
                          'personalNodeId': personal_id, 'publicNodeId': public_id,
                          'unlinked': unlinked, 'unlinkedCount': len(unlinked), 'updatedAt': stamp}
            self.db.execute('INSERT INTO learning_loop_link_ops(owner_id,operation_id,action,request_hash,result_json,created_at) '
                            'VALUES(?,?,?,?,?,?)',
                            (owner_id, operation, action, request_hash, dumps(result), stamp))
            return result

    def link_personal(self, owner_id, value):
        return self._link_operation(owner_id, value, action='link')

    def unlink_personal(self, owner_id, value):
        return self._link_operation(owner_id, value, action='unlink')

    def personal_links(self, owner_id, *, limit=100):
        self.ensure_schema()
        limit = max(1, min(200, int(limit)))
        rows = self.db.all(
            "SELECT l.personal_node_id,l.public_node_id,l.operation_id,l.created_at,l.updated_at,"
            " p.title AS personal_title, p.course_id AS personal_course_id,"
            " b.title AS public_title, b.course_id AS public_course_id"
            " FROM learning_loop_personal_links l"
            " LEFT JOIN knowledge_nodes p ON p.id=l.personal_node_id"
            " LEFT JOIN knowledge_nodes b ON b.id=l.public_node_id"
            " WHERE l.owner_id=? AND l.status='active' ORDER BY l.created_at DESC LIMIT ?", (owner_id, limit))
        links = []
        for row in rows:
            public_visible = False
            if row['public_node_id']:
                node = self.db.one('SELECT 1 AS x FROM knowledge_nodes WHERE id=?', (row['public_node_id'],))
                if node is not None:
                    try:
                        public_visible = bool(self._public_link_target(owner_id, row['public_node_id']))
                    except AppError:
                        public_visible = False
            links.append({'personalNodeId': row['personal_node_id'], 'personalNodeTitle': row['personal_title'],
                          'personalCourseId': row['personal_course_id'],
                          'publicNodeId': row['public_node_id'], 'publicNodeTitle': row['public_title'],
                          'publicCourseId': row['public_course_id'], 'publicAvailable': public_visible,
                          'operationId': row['operation_id'], 'createdAt': row['created_at'],
                          'updatedAt': row['updated_at']})
        events = self.evidence(owner_id, limit=limit)['events']
        return {'links': links, 'count': len(links), 'events': events,
                'history': [event for event in events if event['action'] in ('personal-link', 'personal-unlink')],
                'policy': {'owner': 'only the authenticated owner personal nodes can be linked/unlinked',
                           'target': 'link target must be a public published node of a public course',
                           'unlink': 'unlinking never deletes the personal node or the public content',
                           'audit': 'every link/unlink writes an append-only learning_events evidence row'}}


def install_learning_loop(app):
    """Mount the R6 learning-loop router (single-line integration by the lead)."""
    from .app import json_body, success

    router = APIRouter(prefix=PREFIX)

    def authorize(request: Request):
        require(bool(re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", request.headers.get('host', ''))),
                'ORIGIN_FORBIDDEN')
        supplied = request.headers.get('origin')
        require(not supplied or supplied == str(request.base_url).rstrip('/'), 'ORIGIN_FORBIDDEN')
        require(secrets.compare_digest(request.headers.get('x-xueya-token', ''), app.state.token), 'AUTH_REQUIRED')

    def owner(request: Request) -> str:
        account = getattr(app.state, 'account', None)
        if account is not None and account.record():
            require(account.authorized(request), 'AUTH_REQUIRED')
            record = account.current(request)
            require(record is not None, 'AUTH_REQUIRED')
            return account_owner(record)
        return 'local-user'

    def service() -> LearningLoopService:
        platform = getattr(app.state, 'platform', None)
        require(platform is not None, 'PLATFORM_DISABLED')
        current = getattr(app.state, 'learning_loop', None)
        if current is None or current.db is not platform.db:
            current = LearningLoopService(platform.db, platform=platform)
            app.state.learning_loop = current
        return current

    @router.get('/summary')
    async def summary(request: Request):
        authorize(request)
        return success(**service().summary(owner(request)))

    @router.get('/review')
    async def review(request: Request):
        authorize(request)
        scene = request.query_params.get('scene') or 'all'
        try:
            limit = int(request.query_params.get('limit', '100') or 100)
        except ValueError as error:
            raise AppError('INVALID_LIMIT') from error
        who = owner(request)
        if request.query_params.get('overview') == '1':
            return success(**service().review_overview(who, scene=scene, limit=limit))
        return success(**service().review(who, scene=scene, limit=limit))

    @router.get('/weak-points')
    async def weak_points(request: Request):
        authorize(request)
        return success(**service().weak_points(owner(request)))

    @router.get('/mastery')
    async def mastery(request: Request):
        authorize(request)
        return success(**service().mastery(owner(request)))

    @router.post('/retry')
    async def retry(request: Request):
        authorize(request)
        value = await json_body(request, 65536)
        return success(**service().retry(owner(request), value))

    @router.get('/retry/{operation_id}')
    async def retry_record(request: Request, operation_id: str):
        authorize(request)
        return success(**service().retry_record(owner(request), operation_id))

    @router.get('/evidence')
    async def evidence(request: Request):
        authorize(request)
        try:
            limit = int(request.query_params.get('limit', '50') or 50)
        except ValueError as error:
            raise AppError('INVALID_LIMIT') from error
        return success(**service().evidence(owner(request), limit=limit))

    @router.get('/personal/links')
    async def personal_links(request: Request):
        authorize(request)
        try:
            limit = int(request.query_params.get('limit', '100') or 100)
        except ValueError as error:
            raise AppError('INVALID_LIMIT') from error
        return success(**service().personal_links(owner(request), limit=limit))

    @router.post('/personal/links')
    async def link_personal(request: Request):
        authorize(request)
        value = await json_body(request, 65536)
        return success(**service().link_personal(owner(request), value))

    @router.post('/personal/links/unlink')
    async def unlink_personal(request: Request):
        authorize(request)
        value = await json_body(request, 65536)
        return success(**service().unlink_personal(owner(request), value))

    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
    return app
