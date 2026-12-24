"""Stage 01 unified catalog: explicit schema, owner mapping and permission-aware reads.

The catalog schema is NOT part of the automatic user_version 1..3 migrations. It is
applied explicitly by catalog migration/import tooling (or by test fixtures) so that
the production database is never altered without a reviewed plan, backup and approval.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .account_scope import account_owner
from .common import AppError, digest, dumps, identifier, require, utc_now
from .objective_questions import TYPES as OBJECTIVE_TYPES, grade as grade_objective

CATALOG_VERSION = 5
FAVORITES_SCHEMA_VERSION = 5
SCHEMA_FILE = Path(__file__).with_name('sql') / '004_catalog.sql'
SCHEMA_UPGRADE_FILE = Path(__file__).with_name('sql') / '005_catalog_ownership.sql'
SCHEMA_EXAM_FILE = Path(__file__).with_name('sql') / '006_catalog_exam.sql'
SCHEMA_AUDIT_FILE = Path(__file__).with_name('sql') / '007_question_audit.sql'
SCHEMA_FAVORITES_FILE = Path(__file__).with_name('sql') / '008_catalog_favorites.sql'
EXAM_INDEX_FILE = Path(__file__).with_name('data') / 'redesign' / 'exam408-index.json'
# 408 published verified-index subject names -> catalog course ids.
EXAM_408_COURSES = (
    ('数据结构', 'course-data-structures'),
    ('计算机组成原理', 'course-computer-organization'),
    ('操作系统', 'course-operating-system'),
    ('计算机网络', 'course-computer-network'),
)
EXAM_INDEX_NOTE = ('仅索引级核验：题号/题型/分值/科目/topic 来自 exam408-index 的 verified_index '
                   '元数据，不含真题题面与答案，也不等同于官方大纲或官方考频。')
AUDIT_GATE_KEY = 'qa:gate-version'
SCHEMA_META_KEY = 'catalog:schema-version'
# Only server-written fields from server-owned records may confirm a legacy owner.
TRUSTED_ARTIFACT_KINDS = ('exam-session',)
TRUSTED_PLAN_FIELD = 'accountId'
TRUSTED_JOB_TYPES = ('exam-assemble', 'space-plan-generate', 'space-framework', 'space-quiz-generate', 'space-quiz-evaluate')
OWNER_VISIBILITIES = ('public', 'personal')
QUESTION_VISIBILITIES = ('public_fixed', 'personal', 'candidate', 'legacy_compat')
# Standalone practice attempts are accepted for these question scenes. A question's
# scene must match its own row, so an exam408 question is only ever attempted as
# exam408 (it can never be smuggled in as course/algorithm history). Paper attempts
# remain disabled here: exam papers are written by CatalogExamService.
ATTEMPT_SCENES = ('course', 'algorithm', 'exam408')
REVIEW_CAUSES = ('concept', 'careless', 'method', 'calculation', 'other')
REVIEW_DUE_DAYS = (2, 3)


def _review_time(value):
    text = str(value or '').strip()
    if not text:
        return datetime.now(timezone.utc)
    try:
        if text.endswith('Z'):
            text = text[:-1] + '+00:00'
        parsed = datetime.fromisoformat(text)
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _review_iso(value):
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
PUBLIC_REVIEW_STATUSES = ('approved',)
_QUERY_UNSET = object()
PUBLIC_LICENSE_STATUSES = ('original', 'authorized', 'public_domain', 'cc_by', 'cc_by_sa', 'local_reference')


def _statements(path):
    text = re.sub(r'--[^\n]*', '', Path(path).read_text(encoding='utf-8'))
    return [statement.strip() for statement in text.split(';') if statement.strip()]


def _catalog_version(db):
    row = db.one('SELECT value FROM meta WHERE key=?', (SCHEMA_META_KEY,))
    if not row:
        return 0
    try:
        return int(json.loads(row['value']).get('version') or 0)
    except (ValueError, TypeError):
        return 0


def schema_ready(db) -> bool:
    try:
        return _catalog_version(db) == CATALOG_VERSION
    except Exception:
        return False


def apply_schema(db) -> dict:
    """Apply catalog schema v1 then incremental v2; never rewrites applied DDL."""
    require(db.one('PRAGMA user_version')['user_version'] == 3, 'UNEXPECTED_BASE_SCHEMA')
    version = _catalog_version(db)
    require(version <= CATALOG_VERSION, 'CATALOG_SCHEMA_NEWER_THAN_APP')
    applied = []
    with db.transaction():
        if version == 0:
            for statement in _statements(SCHEMA_FILE):
                db.execute(statement)
                applied.append(statement)
        if version < 2:
            for statement in _statements(SCHEMA_UPGRADE_FILE):
                db.execute(statement)
                applied.append(statement)
        if version < 3:
            for statement in _statements(SCHEMA_EXAM_FILE):
                db.execute(statement)
                applied.append(statement)
        if version < 4:
            for statement in _statements(SCHEMA_AUDIT_FILE):
                db.execute(statement)
                applied.append(statement)
        if version < FAVORITES_SCHEMA_VERSION:
            for statement in _statements(SCHEMA_FAVORITES_FILE):
                db.execute(statement)
                applied.append(statement)
        db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   (SCHEMA_META_KEY, dumps({'version': CATALOG_VERSION, 'appliedAt': utc_now()})))
    return {'version': CATALOG_VERSION, 'statements': len(applied), 'ready': schema_ready(db)}


_MATCH_PUNCTUATION = frozenset('()[]{}（）【】「」《》〈〉,，、。.．:：;；!！?？·•・-—_/\\\'"“”‘’+＋=＝')
_MATCH_PARTICLES = '的'


def _normalize_match_text(value):
    """Normalize a syllabus/verified-index topic or a node title for name matching."""
    text = unicodedata.normalize('NFKC', str(value or '')).lower()
    text = ''.join(char for char in text if not char.isspace() and char not in _MATCH_PUNCTUATION)
    return text.replace(_MATCH_PARTICLES, '')


def _match_tokens(value):
    parts = re.split(r'[与和]', str(value or ''))
    return sorted(token for token in (_normalize_match_text(part) for part in parts) if token)


def _topic_node_candidates(query, tokens, nodes):
    scored = []
    for node in nodes:
        title = _normalize_match_text(node.get('title'))
        if not title:
            continue
        score = 0
        if query == title:
            score = 3
        elif len(tokens) >= 2 and tokens == _match_tokens(node.get('title')):
            score = 2
        elif len(query) >= 2 and query in title:
            score = 1
        elif len(title) >= 3 and title in query and len(title) * 2 >= len(query):
            score = 1
        if score:
            scored.append((score, title, node))
    if not scored:
        return []
    best = max(item[0] for item in scored)
    top = [item for item in scored if item[0] == best]
    if len(top) == 1:
        return [top[0][2]]
    # Ambiguous containment: only accept the one candidate whose title starts with the topic.
    starts = [item for item in top if item[1].startswith(query)]
    if len(starts) == 1:
        return [starts[0][2]]
    return []


def _match_topic_node(topic, nodes):
    """Map one verified-index topic to at most one course node by normalized name.

    Matching is deliberately conservative (exact, connector-order-insensitive, or a
    whole-name containment). Ambiguous topics stay unmapped instead of being guessed.
    Leaves are preferred; a unique chapter match is only used when no leaf matches.
    """
    query = _normalize_match_text(topic)
    if not query:
        return None
    leaves = [node for node in nodes if int(node.get('level') or 0) >= 1]
    hits = _topic_node_candidates(query, _match_tokens(topic), leaves)
    if hits:
        return hits[0]
    chapters = [node for node in nodes if int(node.get('level') or 0) == 0]
    hits = _topic_node_candidates(query, _match_tokens(topic), chapters)
    return hits[0] if hits else None


class CatalogRepository:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------ schema
    def ensure_schema(self):
        # A v4 delivery snapshot keeps every pre-favorites feature working; only the new
        # owner-scoped favorites stay unavailable until the explicit v5 migration is run
        # (favorites methods return available=False / CATALOG_FAVORITES_NOT_MIGRATED).
        version = _catalog_version(self.db)
        require(version in (FAVORITES_SCHEMA_VERSION - 1, CATALOG_VERSION), 'CATALOG_SCHEMA_NOT_APPLIED')
        return self

    # -------------------------------------------------------------- identities
    def _accounts(self):
        rows = self.db.all("SELECT key,value FROM meta WHERE key='local-account-v1' OR key LIKE 'account-v2:%' ORDER BY key")
        records = []
        for row in rows:
            try:
                value = json.loads(row['value'])
            except (ValueError, TypeError):
                continue
            username = value.get('username')
            if isinstance(username, str) and username:
                records.append({'key': row['key'], 'username': username, 'ownerId': account_owner(value), 'record': value})
        return records

    def _namespace_keys(self):
        keys = set()
        keys.update(row['user_id'] for row in self.db.all('SELECT DISTINCT user_id FROM courses'))
        keys.update(row['user_id'] for row in self.db.all('SELECT DISTINCT user_id FROM entities'))
        keys.update(row['user_id'] for row in self.db.all('SELECT DISTINCT user_id FROM workspaces'))
        keys.update(row['user_id'] for row in self.db.all('SELECT DISTINCT user_id FROM jobs'))
        keys.add('local-user')
        return sorted(keys)

    def _namespace_evidence(self, legacy_key, username):
        """Only server-written fields from server-owned records count as ownership proof.

        User-authored prompts/notes/documents are deliberately excluded: a user can put
        any text into them, so equal usernames or arbitrary payload matches are not proof.
        """
        evidence = {'artifacts': {}, 'plans': {}, 'jobs': {}}
        for row in self.db.all("SELECT data FROM entities WHERE user_id=? AND kind='artifact' AND deleted=0", (legacy_key,)):
            try:
                value = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            if value.get('kind') in TRUSTED_ARTIFACT_KINDS and value.get('account') == username:
                evidence['artifacts'][value['kind']] = evidence['artifacts'].get(value['kind'], 0) + 1
        for row in self.db.all("SELECT data FROM entities WHERE user_id=? AND kind='plan' AND deleted=0", (legacy_key,)):
            try:
                value = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            if value.get(TRUSTED_PLAN_FIELD) == username:
                evidence['plans']['accountId'] = evidence['plans'].get('accountId', 0) + 1
        for row in self.db.all('SELECT type,input FROM jobs WHERE user_id=?', (legacy_key,)):
            if row['type'] not in TRUSTED_JOB_TYPES:
                continue
            try:
                value = json.loads(row['input'])
            except (ValueError, TypeError):
                continue
            if value.get('account') == username:
                evidence['jobs'][row['type']] = evidence['jobs'].get(row['type'], 0) + 1
        return evidence

    def discover_owner_namespaces(self, *, decided_by='auto-discovery-v1') -> dict:
        """Derive stable owners from authoritative account records.

        account-<hash> keys are confirmed by the same derivation the application uses.
        space:/practice: keys are only confirmed when payload-level evidence names the
        account; equal usernames alone are insufficient. local-user is never claimed.
        """
        accounts = self._accounts()
        by_username = {item['username']: item for item in accounts}
        by_owner = {item['ownerId']: item for item in accounts}
        for item in accounts:
            self.upsert_app_user(item['ownerId'], item['username'], {'source': 'account-record'})
        results = []
        for key in self._namespace_keys():
            owner_id, status, evidence = None, 'legacy_unclaimed', {}
            if key in by_owner:
                owner_id, status = key, 'confirmed'
                evidence = {'accountRecord': True}
            else:
                match = re.fullmatch(r'(?:space|practice):(.+)', key)
                if match and match.group(1) in by_username:
                    account = by_username[match.group(1)]
                    found = self._namespace_evidence(key, match.group(1))
                    if any(found[k] for k in ('artifacts', 'plans', 'jobs')):
                        owner_id, status, evidence = account['ownerId'], 'confirmed', found
                    else:
                        status, evidence = 'pending_claim', {'reason': 'username-match-without-payload-evidence'}
                elif key == 'local-user':
                    status, evidence = 'legacy_unclaimed', {'reason': 'shared-legacy-owner'}
                elif key.endswith(':local') or key == 'local':
                    status, evidence = 'legacy_unclaimed', {'reason': 'unauthenticated-local-owner'}
                else:
                    status, evidence = 'pending_claim', {'reason': 'unknown-owner'}
            prior = self.db.one('SELECT owner_id,status,decided_by FROM owner_namespaces WHERE legacy_key=?', (key,))
            manual = prior and prior.get('decided_by') and prior['decided_by'] != 'auto-discovery-v1'
            if manual:
                results.append({'legacyKey': key, 'ownerId': prior['owner_id'], 'status': prior['status'], 'preserved': True})
                continue
            self.db.execute('INSERT INTO owner_namespaces(legacy_key,owner_id,status,evidence_json,decided_by,decided_at) '
                            'VALUES(?,?,?,?,?,?) ON CONFLICT(legacy_key) DO UPDATE SET owner_id=excluded.owner_id,'
                            'status=excluded.status,evidence_json=excluded.evidence_json,decided_by=excluded.decided_by,'
                            'decided_at=excluded.decided_at',
                            (key, owner_id, status, dumps(evidence), decided_by, utc_now()))
            results.append({'legacyKey': key, 'ownerId': owner_id, 'status': status, 'evidence': evidence})
        return {'accounts': len(accounts), 'namespaces': results,
                'confirmed': [r for r in results if r['status'] == 'confirmed'],
                'pending': [r for r in results if r['status'] == 'pending_claim'],
                'unclaimed': [r for r in results if r['status'] == 'legacy_unclaimed']}

    def upsert_app_user(self, owner_id, username, evidence=None):
        identifier(owner_id)
        self.db.execute('INSERT INTO app_users(owner_id,username,display_name,status,evidence_json,created_at) '
                        'VALUES(?,?,?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET username=excluded.username,'
                        'evidence_json=excluded.evidence_json',
                        (owner_id, username, username, 'active', dumps(evidence or {}), utc_now()))

    def owner_of(self, legacy_key):
        row = self.db.one('SELECT owner_id,status FROM owner_namespaces WHERE legacy_key=?', (legacy_key,))
        return (row['owner_id'], row['status']) if row else (None, 'unknown')

    # ---------------------------------------------------------------- audit gate
    def audit_gate_version(self):
        row = self.db.one('SELECT value FROM meta WHERE key=?', (AUDIT_GATE_KEY,))
        if not row:
            return None
        try:
            value = json.loads(row['value'])
            return str(value.get('version') or '') if isinstance(value, dict) else None
        except (ValueError, TypeError):
            return None

    def publication_ok(self, question_id, version=None, content_hash=None, *, gate=_QUERY_UNSET, publication=_QUERY_UNSET):
        if gate is _QUERY_UNSET:
            gate = self.audit_gate_version()
        if not gate:
            return True
        row = self.db.one('SELECT * FROM question_publications WHERE question_id=?', (question_id,)) if publication is _QUERY_UNSET else publication
        if not row or row.get('status') != 'published':
            return False
        if version is not None and int(row.get('question_version') or -1) != int(version):
            return False
        if content_hash is not None and row.get('content_hash') != content_hash:
            return False
        return True

    def _publication_map(self, question_ids, gate):
        if not gate:
            return {}
        ids = list(dict.fromkeys(str(value) for value in question_ids if value))
        publications = {}
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ','.join('?' for _ in chunk)
            rows = self.db.all('SELECT question_id,question_version,content_hash,status FROM question_publications '
                               'WHERE question_id IN (' + marks + ')', tuple(chunk))
            for row in rows:
                publications[row['question_id']] = row
        return publications

    def set_audit_gate(self, version='qa-v2.0'):
        require(bool(version), 'INVALID_AUDIT_GATE_VERSION')
        self.db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                        (AUDIT_GATE_KEY, dumps({'version': version, 'enabledAt': utc_now()})))

    def publish_question(self, question_id, version, content_hash_value, audit_id):
        self.db.execute('INSERT INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) '
                        'VALUES(?,?,?,?,?,?) ON CONFLICT(question_id) DO UPDATE SET question_version=excluded.question_version,'
                        'content_hash=excluded.content_hash,audit_id=excluded.audit_id,status=excluded.status,updated_at=excluded.updated_at',
                        (question_id, int(version), content_hash_value, audit_id, 'published', utc_now()))

    def quarantine_question(self, question_id, version, content_hash_value, audit_id):
        self.db.execute('INSERT INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) '
                        'VALUES(?,?,?,?,?,?) ON CONFLICT(question_id) DO UPDATE SET question_version=excluded.question_version,'
                        'content_hash=excluded.content_hash,audit_id=excluded.audit_id,status=excluded.status,updated_at=excluded.updated_at',
                        (question_id, int(version), content_hash_value, audit_id, 'quarantined', utc_now()))

    # ---------------------------------------------------------------- content
    def add_course(self, value):
        course_id = identifier(value['id'])
        with self.db.transaction():
            prior = self.db.one('SELECT version FROM course_catalog WHERE id=?', (course_id,))
            if prior:
                return {'id': course_id, 'created': False}
            self.db.execute('INSERT INTO course_catalog(id,owner_id,kind,name,category,description,cover,visibility,status,version,source_ref,created_at,updated_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (course_id, value.get('ownerId'), value.get('kind', 'platform_course'), value['name'],
                             value.get('category', ''), value.get('description', ''), value.get('cover'),
                             value.get('visibility', 'private'), value.get('status', 'draft'), 1,
                             value.get('sourceRef'), value.get('createdAt') or utc_now(), utc_now()))
        return {'id': course_id, 'created': True}

    def add_node(self, value):
        node_id = identifier(value['id'])
        with self.db.transaction():
            prior = self.db.one('SELECT version FROM knowledge_nodes WHERE id=?', (node_id,))
            if prior:
                return {'id': node_id, 'created': False}
            self.db.execute('INSERT INTO knowledge_nodes(id,course_id,parent_id,owner_id,sort,title,level,summary,content_l1,content_l2,goals_json,source_ref,status,visibility,version,created_at,updated_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (node_id, value['courseId'], value.get('parentId'), value.get('ownerId'),
                             value.get('sort', 0), value['title'], value.get('level', 1), value.get('summary', ''),
                             value.get('contentL1', ''), value.get('contentL2', ''), dumps(value.get('goals', [])),
                             value.get('sourceRef'), value.get('status', 'draft'), value.get('visibility', 'private'), 1,
                             value.get('createdAt') or utc_now(), utc_now()))
        return {'id': node_id, 'created': True}

    def add_source(self, value):
        source_id = identifier(value['id'])
        with self.db.transaction():
            if self.db.one('SELECT id FROM content_sources WHERE id=?', (source_id,)):
                return {'id': source_id, 'created': False}
            self.db.execute('INSERT INTO content_sources(id,owner_id,title,url,internal_path,publisher,accessed_at,version,license_status,scope,note,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                            (source_id, value.get('ownerId'), value['title'], value.get('url'), value.get('internalPath'),
                             value.get('publisher', ''), value.get('accessedAt'), value.get('version', ''),
                             value.get('licenseStatus', 'unknown'), value.get('scope', 'metadata'),
                             value.get('note', ''), value.get('createdAt') or utc_now()))
        return {'id': source_id, 'created': True}

    def add_resource(self, value):
        link_id = identifier(value['id'])
        with self.db.transaction():
            if self.db.one('SELECT id FROM resource_links WHERE id=?', (link_id,)):
                return {'id': link_id, 'created': False}
            self.db.execute('INSERT INTO resource_links(id,course_id,node_id,source_id,document_id,owner_id,kind,anchor,permission,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?)',
                            (link_id, value.get('courseId'), value.get('nodeId'), value.get('sourceId'),
                             value.get('documentId'), value.get('ownerId'), value['kind'], value.get('anchor'),
                             value.get('permission', 'private'), value.get('createdAt') or utc_now()))
        return {'id': link_id, 'created': True}

    # --------------------------------------------------------------- questions
    def add_question(self, value):
        """Insert an immutable question version. Identical content is a no-op;
        a different body under an existing id requires explicit mapping/force."""
        question_id = identifier(value['id'])
        version = int(value.get('version', 1))
        body = {key: value.get(key) for key in ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                                                'difficulty', 'subject', 'topic', 'courseId', 'sourceType',
                                                'sourceRef', 'licenseStatus')}
        content_hash = digest(body)
        with self.db.transaction():
            head = self.db.one('SELECT current_version,visibility,owner_id FROM questions WHERE id=?', (question_id,))
            if head is None:
                self.db.execute('INSERT INTO questions(id,owner_id,current_version,visibility,scene,status,created_at,updated_at) '
                                'VALUES(?,?,?,?,?,?,?,?)',
                                (question_id, value.get('ownerId'), version, value.get('visibility', 'public_fixed'),
                                 value.get('scene', 'course'), 'active', value.get('createdAt') or utc_now(), utc_now()))
            else:
                existing = self.db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?',
                                       (question_id, head['current_version']))
                if existing and existing['content_hash'] == content_hash:
                    return {'id': question_id, 'version': head['current_version'], 'status': 'unchanged'}
                if existing and existing['content_hash'] != content_hash:
                    raise AppError('QUESTION_ID_CONFLICT')
                if head['visibility'] != value.get('visibility', head['visibility']) or (head['owner_id'] or None) != (value.get('ownerId') or None):
                    raise AppError('QUESTION_VISIBILITY_CONFLICT')
                self.db.execute('UPDATE questions SET current_version=?,updated_at=? WHERE id=?',
                                (version, utc_now(), question_id))
            self.db.execute('INSERT INTO question_versions(question_id,version,type,course_id,subject,topic,prompt,options_json,parts_json,answer_json,explanation,difficulty,source_type,source_ref,license_status,content_hash,review_status,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (question_id, version, value['type'], value.get('courseId'), value.get('subject', ''),
                             value.get('topic', ''), value['prompt'],
                             dumps(value['options']) if value.get('options') is not None else None,
                             dumps(value['parts']) if value.get('parts') is not None else None,
                             dumps(value['answer']), value.get('explanation', ''), value.get('difficulty', ''),
                             value.get('sourceType', 'legacy'),
                             dumps(value['sourceRef']) if isinstance(value.get('sourceRef'), (dict, list)) else value.get('sourceRef'),
                             value.get('licenseStatus', 'unknown'), content_hash,
                             value.get('reviewStatus', 'unreviewed'), value.get('createdAt') or utc_now()))
            for link in value.get('knowledge') or []:
                self.db.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) VALUES(?,?,?,?,?)',
                                (question_id, version, link['nodeId'], link.get('role', 'primary'), link.get('partId', '')))
        return {'id': question_id, 'version': version, 'status': 'inserted'}

    def replace_question_version(self, value):
        """Append a new immutable version for an existing question (R1 repairs)."""
        question_id = identifier(value['id'])
        body = {key: value.get(key) for key in ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                                                'difficulty', 'subject', 'topic', 'courseId', 'sourceType',
                                                'sourceRef', 'licenseStatus')}
        content_hash = digest(body)
        with self.db.transaction():
            head = self.db.one('SELECT current_version,visibility,owner_id FROM questions WHERE id=?', (question_id,))
            require(head is not None, 'QUESTION_NOT_FOUND')
            current = int(head['current_version'])
            same = self.db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND content_hash=?', (question_id, content_hash))
            if same:
                return {'id': question_id, 'version': same.get('version', current), 'status': 'unchanged'}
            version = int(value.get('version') or (current + 1))
            require(version > current, 'QUESTION_VERSION_NOT_INCREASING')
            require(self.db.one('SELECT 1 AS x FROM question_versions WHERE question_id=? AND version=?', (question_id, version)) is None,
                    'QUESTION_VERSION_EXISTS')
            self.db.execute('UPDATE questions SET current_version=?,updated_at=? WHERE id=?', (version, utc_now(), question_id))
            self.db.execute('INSERT INTO question_versions(question_id,version,type,course_id,subject,topic,prompt,options_json,parts_json,answer_json,explanation,difficulty,source_type,source_ref,license_status,content_hash,review_status,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (question_id, version, value['type'], value.get('courseId'), value.get('subject', ''),
                             value.get('topic', ''), value['prompt'],
                             dumps(value['options']) if value.get('options') is not None else None,
                             dumps(value['parts']) if value.get('parts') is not None else None,
                             dumps(value['answer']), value.get('explanation', ''), value.get('difficulty', ''),
                             value.get('sourceType', 'legacy'),
                             dumps(value['sourceRef']) if isinstance(value.get('sourceRef'), (dict, list)) else value.get('sourceRef'),
                             value.get('licenseStatus', 'unknown'), content_hash,
                             value.get('reviewStatus', 'unreviewed'), value.get('createdAt') or utc_now()))
            for link in value.get('knowledge') or []:
                self.db.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) VALUES(?,?,?,?,?)',
                                (question_id, version, link['nodeId'], link.get('role', 'primary'), link.get('partId', '')))
        return {'id': question_id, 'version': version, 'status': 'inserted'}

    def question_row(self, question_id, version=None):
        head = self.db.one('SELECT * FROM questions WHERE id=? AND status=?', (question_id, 'active'))
        if head is None:
            return None
        version = version or head['current_version']
        body = self.db.one('SELECT * FROM question_versions WHERE question_id=? AND version=?', (question_id, version))
        if body is None:
            return None
        return {**head, **body}

    # --------------------------------------------------------------- visibility
    def _course_visible(self, owner_id, row):
        if row['kind'] == 'video_catalog':
            return False
        if row['visibility'] == 'public':
            return row['status'] == 'published'
        return row['visibility'] == 'personal' and row['owner_id'] == owner_id

    def _course(self, course_id):
        row = self.db.one('SELECT * FROM course_catalog WHERE id=?', (course_id,))
        require(row is not None, 'COURSE_NOT_FOUND')
        return row

    def _node_visible(self, owner_id, node, cache=None):
        if cache is not None and node['id'] in cache:
            return cache[node['id']]
        course = self._course(node['course_id'])
        if not self._course_visible(owner_id, course):
            visible = False
        elif course['visibility'] == 'public':
            if node.get('visibility') == 'public':
                visible = node.get('status') == 'published'
            elif node.get('visibility') == 'personal':
                visible = node.get('owner_id') == owner_id
            else:
                visible = False
        else:
            visible = node.get('owner_id') == owner_id and node.get('visibility') in ('personal', 'public')
        if cache is not None:
            cache[node['id']] = visible
        return visible

    def _question_allowed(self, owner_id, row, *, gate=_QUERY_UNSET, publications=None):
        if row.get('visibility') == 'personal':
            return row.get('owner_id') == owner_id
        if row.get('visibility') == 'public_fixed':
            question_id = row.get('id') or row.get('question_id')
            if not (row.get('review_status') in PUBLIC_REVIEW_STATUSES
                    and row.get('license_status') in PUBLIC_LICENSE_STATUSES):
                return False
            if gate is _QUERY_UNSET:
                gate = self.audit_gate_version()
            publication = publications.get(question_id) if publications is not None else _QUERY_UNSET
            return self.publication_ok(question_id, row.get('version'), row.get('content_hash'),
                                       gate=gate, publication=publication)
        return False

    def _exam_username(self, owner_id):
        row = self.db.one('SELECT username FROM app_users WHERE owner_id=?', (owner_id,))
        if row:
            return row['username']
        for item in self._accounts():
            if item['ownerId'] == owner_id:
                return item['username']
        return None

    def visible_courses(self, owner_id):
        rows = self.db.all("SELECT * FROM course_catalog WHERE (visibility='public' AND status='published' AND kind!='video_catalog') OR (visibility='personal' AND owner_id=?) ORDER BY kind, name", (owner_id,))
        return rows

    def course(self, owner_id, course_id):
        row = self._course(course_id)
        require(self._course_visible(owner_id, row), 'COURSE_FORBIDDEN')
        return row

    def shelf_summary(self, owner_id, course_id):
        """Aggregate the same visible course content and real progress for a book card."""
        self.course(owner_id, course_id)
        cache = {}
        nodes = [row for row in self.db.all('SELECT * FROM knowledge_nodes WHERE course_id=?', (course_id,))
                 if self._node_visible(owner_id, row, cache)]
        progress = self.course_progress(owner_id, course_id)
        return {'chapters': sum(node['level'] == 0 for node in nodes),
                'nodes': sum(node['level'] > 0 for node in nodes),
                'attempted': progress['attempted'], 'questions': progress['questionCount']}

    def graph(self, owner_id, course_id):
        course = self.course(owner_id, course_id)
        raw_nodes = self.db.all("SELECT * FROM knowledge_nodes WHERE course_id=? ORDER BY parent_id, sort, title", (course_id,))
        cache = {}
        nodes = [{key: row[key] for key in ('id', 'course_id', 'parent_id', 'sort', 'title', 'level', 'summary', 'status', 'visibility')}
                 for row in raw_nodes if self._node_visible(owner_id, row, cache)]
        visible_ids = {node['id'] for node in nodes}
        edges = []
        for edge in self.db.all("SELECT from_node,to_node,type,status FROM knowledge_relations WHERE status='confirmed'"):
            if edge['from_node'] not in visible_ids and edge['to_node'] not in visible_ids:
                continue
            left = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (edge['from_node'],))
            right = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (edge['to_node'],))
            if left is None or right is None:
                continue
            if not self._node_visible(owner_id, left, cache) or not self._node_visible(owner_id, right, cache):
                continue
            edges.append(edge)
        favorites = []
        favorite_available = self.favorites_supported()
        if favorite_available and nodes:
            rows = self.db.all('SELECT node_id FROM catalog_favorites WHERE owner_id=? ORDER BY node_id', (owner_id,))
            favorites = [row['node_id'] for row in rows if row['node_id'] in visible_ids]
        return {'course': course, 'nodes': nodes, 'edges': edges,
                'favorites': favorites, 'favoriteAvailable': favorite_available}

    def node(self, owner_id, node_id):
        row = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (node_id,))
        require(row is not None, 'NODE_NOT_FOUND')
        require(self._node_visible(owner_id, row), 'NODE_FORBIDDEN')
        self.course(owner_id, row['course_id'])
        cache = {}
        relations = []
        for edge in self.db.all('SELECT from_node,to_node,type,status FROM knowledge_relations WHERE (from_node=? OR to_node=?) AND status=?', (node_id, node_id, 'confirmed')):
            left = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (edge['from_node'],))
            right = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (edge['to_node'],))
            if left and right and self._node_visible(owner_id, left, cache) and self._node_visible(owner_id, right, cache):
                relations.append(edge)
        # The visibility/owner/version/content_hash columns are required by _question_allowed
        # and publication_ok; omitting them made every node question look forbidden.
        # Select the node's distinct question/version links once. The previous
        # correlated IN query scanned the entire link table for every active
        # question, monopolizing the event loop during batched node preloads.
        linked = self.db.all("SELECT q.id,q.current_version,v.version AS version,v.type,v.prompt,v.topic,v.difficulty,"
                             "v.review_status,v.license_status,v.content_hash,q.visibility,q.owner_id "
                             "FROM (SELECT DISTINCT question_id,question_version FROM question_knowledge WHERE node_id=?) qk "
                             "JOIN questions q ON q.id=qk.question_id AND q.current_version=qk.question_version "
                             "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                             "WHERE q.status='active' ORDER BY q.id",
                             (node_id,))
        gate = self.audit_gate_version()
        publications = self._publication_map([item['id'] for item in linked], gate)
        questions = [{key: item[key] for key in ('id', 'type', 'current_version', 'prompt', 'topic', 'difficulty')}
                     for item in linked if self._question_allowed(owner_id, item, gate=gate, publications=publications)]
        resources = []
        for item in self.db.all("SELECT id,kind,source_id,document_id,anchor,permission FROM resource_links WHERE node_id=? ORDER BY id", (node_id,)):
            if item['permission'] == 'public':
                if item['source_id']:
                    source = self.db.one('SELECT owner_id FROM content_sources WHERE id=?', (item['source_id'],))
                    if source is not None and source['owner_id'] not in (None, owner_id):
                        continue
                resources.append(item)
            elif item['permission'] == 'private' and item['owner_id'] == owner_id:
                if item['source_id']:
                    source = self.db.one('SELECT owner_id FROM content_sources WHERE id=?', (item['source_id'],))
                    if source is not None and source['owner_id'] not in (None, owner_id):
                        continue
                resources.append(item)
        return {'node': row, 'relations': relations, 'questions': questions, 'resources': resources,
                'favorited': self.is_favorite(owner_id, node_id),
                'favoriteAvailable': self.favorites_supported()}

    # --------------------------------------------------------------- favorites
    def favorites_supported(self):
        return _catalog_version(self.db) >= FAVORITES_SCHEMA_VERSION

    def is_favorite(self, owner_id, node_id):
        if not self.favorites_supported():
            return False
        return self.db.one('SELECT 1 AS x FROM catalog_favorites WHERE owner_id=? AND node_id=?',
                           (owner_id, node_id)) is not None

    def favorites(self, owner_id):
        """Owner-scoped catalog node favorites; never crosses accounts."""
        if not self.favorites_supported():
            return {'favorites': [], 'available': False, 'reason': 'CATALOG_FAVORITES_NOT_MIGRATED'}
        rows = self.db.all('SELECT node_id,course_id,created_at FROM catalog_favorites WHERE owner_id=? '
                           'ORDER BY created_at DESC, node_id', (owner_id,))
        output = []
        cache = {}
        for row in rows:
            node = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (row['node_id'],))
            if node is None:
                continue
            course = self.db.one('SELECT * FROM course_catalog WHERE id=?', (node['course_id'],))
            if course is None or not self._course_visible(owner_id, course):
                continue
            if not self._node_visible(owner_id, node, cache):
                continue
            output.append({'nodeId': node['id'], 'courseId': node['course_id'], 'courseName': course['name'],
                           'title': node['title'], 'level': node['level'], 'summary': node['summary'],
                           'favoritedAt': row['created_at']})
        return {'favorites': output, 'available': True}

    def toggle_favorite(self, owner_id, node_id, favorite):
        """Idempotently add/remove one owner's favorite after a live visibility check."""
        require(self.favorites_supported(), 'CATALOG_FAVORITES_NOT_MIGRATED')
        node_id = identifier(node_id)
        require(type(favorite) is bool, 'INVALID_FAVORITE')
        node = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (node_id,))
        require(node is not None, 'NODE_NOT_FOUND')
        require(self._node_visible(owner_id, node), 'NODE_FORBIDDEN')
        self.course(owner_id, node['course_id'])
        with self.db.transaction():
            if favorite:
                self.db.execute('INSERT INTO catalog_favorites(owner_id,node_id,course_id,created_at) VALUES(?,?,?,?) '
                                'ON CONFLICT(owner_id,node_id) DO NOTHING',
                                (owner_id, node_id, node['course_id'], utc_now()))
            else:
                self.db.execute('DELETE FROM catalog_favorites WHERE owner_id=? AND node_id=?', (owner_id, node_id))
        return {'nodeId': node_id, 'favorited': bool(favorite), 'favoriteAvailable': True}

    # ------------------------------------------------------- verified exam index
    def exam_frequency(self):
        """Aggregate the real verified_index metadata by 408 subject/topic.

        Only metadata is used (no question text, no fabricated syllabus or frequency);
        topics that cannot be name-mapped to a course node stay explicitly unmapped.
        """
        require(EXAM_INDEX_FILE.is_file(), 'EXAM_INDEX_NOT_BUILT')
        value = json.loads(EXAM_INDEX_FILE.read_text(encoding='utf-8'))
        entries = value.get('entries') or []
        verified = [item for item in entries
                    if item.get('verification') == 'verified_index' and item.get('subject') and item.get('topic')]
        year_list = sorted({str(item.get('year')) for item in verified if item.get('year')})
        subjects = []
        nodes = {}
        topic_total = mapped_topics = 0
        for subject, course_id in EXAM_408_COURSES:
            subject_entries = [item for item in verified if item.get('subject') == subject]
            node_rows = self.db.all('SELECT id,parent_id,title,level FROM knowledge_nodes WHERE course_id=? '
                                    'ORDER BY level, id', (course_id,))
            topics = {}
            for item in subject_entries:
                topics.setdefault(item['topic'], []).append(str(item.get('year')))
            topic_rows = []
            subject_mapped = 0
            for topic, topic_years in topics.items():
                topic_total += 1
                match = _match_topic_node(topic, node_rows)
                row = {'topic': topic, 'count': len(topic_years), 'years': sorted(set(topic_years)),
                       'nodeId': match['id'] if match else None, 'nodeTitle': match['title'] if match else None}
                if match:
                    mapped_topics += 1
                    subject_mapped += 1
                    bucket = nodes.setdefault(match['id'], {'nodeId': match['id'], 'courseId': course_id,
                                                            'subject': subject, 'count': 0, 'years': [],
                                                            'topics': []})
                    bucket['count'] += len(topic_years)
                    bucket['years'].extend(topic_years)
                    bucket['topics'].append({'topic': topic, 'count': len(topic_years),
                                             'years': sorted(set(topic_years))})
                topic_rows.append(row)
            topic_rows.sort(key=lambda item: (-item['count'], item['topic']))
            subjects.append({'subject': subject, 'courseId': course_id,
                             'verifiedEntries': len(subject_entries), 'topicCount': len(topics),
                             'mappedTopicCount': subject_mapped,
                             'years': sorted({str(item.get('year')) for item in subject_entries if item.get('year')}),
                             'topics': topic_rows})
        # Real past-paper questions are now the primary frequency evidence. Index
        # metadata stays as a secondary, explicitly labelled source.
        real_rows = self.db.all(
            "SELECT v.subject, qk.node_id, COUNT(*) n, GROUP_CONCAT(json_extract(v.source_ref,'$.year')) years "
            "FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=v.version "
            "WHERE q.id LIKE 'past-%' AND q.status='active' GROUP BY v.subject, qk.node_id")
        real_subject = {}
        for row in real_rows:
            subject = row['subject']
            node_id = row['node_id']
            years = sorted({str(x) for x in str(row['years'] or '').split(',') if x})
            node = self.db.one('SELECT id,title FROM knowledge_nodes WHERE id=?', (node_id,))
            title = node['title'] if node else node_id
            real_subject.setdefault(subject, []).append({'nodeId': node_id, 'nodeTitle': title,
                                                         'count': row['n'], 'years': years})
            bucket = nodes.setdefault(node_id, {'nodeId': node_id, 'courseId': '', 'subject': subject,
                                                'count': 0, 'years': [], 'topics': []})
            bucket['courseId'] = next((cid for name, cid in EXAM_408_COURSES if name == subject), bucket.get('courseId') or '')
            bucket['count'] = row['n']
            bucket['years'] = years
            bucket['topics'] = [{'topic': title, 'count': row['n'], 'years': years}]
        real_total = sum(row['n'] for row in real_rows)
        for subject in subjects:
            rows = real_subject.get(subject['subject'])
            if rows:
                index_count = subject.get('verifiedEntries', 0)
                subject['topics'] = sorted(rows, key=lambda item: (-item['count'], item['nodeTitle']))
                subject['verifiedEntries'] = sum(item['count'] for item in rows)
                subject['realQuestions'] = subject['verifiedEntries']
                subject['indexEntries'] = index_count
                subject['topicCount'] = len(rows)
        for bucket in nodes.values():
            bucket['years'] = sorted(set(bucket['years']))
            bucket['topics'].sort(key=lambda item: (-item['count'], item['topic']))
        syllabus = None
        syllabus_path = Path(__file__).resolve().parent / 'data' / 'exam408-syllabus.json'
        if syllabus_path.is_file():
            try:
                syllabus = json.loads(syllabus_path.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                syllabus = None
        return {'generatedAt': utc_now(),
                'source': {'file': 'backend/xueya/data/redesign/exam408-index.json',
                           'version': value.get('version'), 'policy': value.get('sourcePolicy'),
                           'verification': 'verified_index'},
                'verifiedEntries': real_total if real_total else len(verified), 'realQuestionCount': real_total, 'indexVerifiedEntries': len(verified), 'totalEntries': len(entries), 'years': year_list, 'realQuestionYears': sorted({str(r['year']) for r in self.db.all("SELECT DISTINCT json_extract(source_ref,'$.year') year FROM question_versions WHERE source_type='past_exam' AND json_extract(source_ref,'$.year') IS NOT NULL") if r['year']}),
                'note': EXAM_INDEX_NOTE,
                'mappingNote': '按 topic 与课程章节/知识点标题做规范化名称匹配（精确、连接词顺序无关或完整包含）；'
                               '匹配不唯一或无法匹配时不映射，不推断考频。',
                'coverage': {'topics': topic_total, 'mappedTopics': mapped_topics,
                             'unmappedTopics': topic_total - mapped_topics, 'mappedNodes': len(nodes)},
                'syllabus': syllabus,
                'subjects': subjects, 'nodes': nodes}

    def course_questions(self, owner_id, course_id, *, include_content=True):
        course = self.course(owner_id, course_id)
        node_rows = self.db.all('SELECT id FROM knowledge_nodes WHERE course_id=?', (course_id,))
        node_ids = [row['id'] for row in node_rows]
        if not node_ids:
            return {'course': course, 'questions': []}
        placeholders = ','.join('?' for _ in node_ids)
        fields = 'q.id,q.current_version,v.review_status,v.license_status,q.visibility,q.owner_id'
        if include_content:
            fields += ',v.type,v.prompt,v.topic,v.difficulty,qk.node_id'
        rows = self.db.all("SELECT " + fields + " FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                           "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
                           "WHERE q.status='active' AND v.source_type!='past_exam' AND qk.node_id IN (" + placeholders + ") ORDER BY q.id", tuple(node_ids))
        output = []
        seen = set()
        gate = self.audit_gate_version()
        publications = self._publication_map([row['id'] for row in rows], gate)
        for row in rows:
            if row['id'] in seen or not self._question_allowed(owner_id, row, gate=gate, publications=publications):
                continue
            seen.add(row['id'])
            item = {'id': row['id'], 'version': row['current_version']}
            if include_content:
                item.update(type=row['type'], prompt=row['prompt'], topic=row['topic'], difficulty=row['difficulty'], nodeId=row['node_id'])
            output.append(item)
        return {'course': course, 'questions': output}

    def exam_questions(self, owner_id, *, subject='', qtype='', topic='', limit=60):
        clauses = ["q.status='active'", "q.visibility='public_fixed'", "q.scene IN ('exam408','course')",
                   "v.subject IN ('数据结构','计算机组成原理','操作系统','计算机网络')",
                   "v.review_status='approved'", "v.license_status IN ('original','authorized','public_domain','cc_by','cc_by_sa','local_reference')"]
        params = []
        if subject:
            clauses.append('v.subject=?')
            params.append(subject)
        if qtype:
            clauses.append('v.type=?')
            params.append(qtype)
        if topic:
            clauses.append('v.topic=?')
            params.append(topic)
        params.append(int(max(1, min(200, limit))))
        rows = self.db.all('SELECT q.id,q.current_version,v.type,v.subject,v.topic,v.prompt,v.difficulty FROM questions q '
                           'JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE '
                           + ' AND '.join(clauses) + ' ORDER BY q.id LIMIT ?', tuple(params))
        base = ["q.status='active'", "q.visibility='public_fixed'", "q.scene IN ('exam408','course')",
                "v.subject IN ('数据结构','计算机组成原理','操作系统','计算机网络')",
                "v.review_status='approved'", "v.license_status IN ('original','authorized','public_domain','cc_by','cc_by_sa','local_reference')"]
        counts = self.db.all('SELECT v.subject, v.type, COUNT(*) n FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE '
                             + ' AND '.join(base) + ' GROUP BY v.subject, v.type')
        return {'questions': rows, 'counts': counts}

    def course_progress(self, owner_id, course_id):
        questions = self.course_questions(owner_id, course_id, include_content=False)['questions']
        by_id = {item['id']: item for item in questions}
        attempts = []
        if by_id:
            placeholders = ','.join('?' for _ in by_id)
            attempts = self.db.all("SELECT id,question_id,question_version,score,max_score,grading_status,created_at "
                                   "FROM attempts WHERE owner_id=? AND question_id IN (" + placeholders + ") "
                                   "ORDER BY created_at", (owner_id, *by_id.keys()))
        latest = {}
        for item in attempts:
            latest[item['question_id']] = item
        mastered = sum(1 for item in latest.values() if item.get('grading_status') == 'graded' and item.get('score') == item.get('max_score'))
        return {'courseId': course_id, 'questionCount': len(questions), 'attempted': len(latest),
                'mastered': mastered, 'latest': list(latest.values())}

    def review_questions(self, owner_id, *, limit=100):
        # Latest attempt per question with a stable tie-break: two attempts can share
        # the same millisecond timestamp, so the highest rowid must win deterministically.
        rows = self.db.all("SELECT a.* FROM attempts a JOIN questions q ON q.id=a.question_id "
                           "WHERE a.owner_id=? AND a.rowid IN ("
                           "  SELECT rowid FROM (SELECT rowid, ROW_NUMBER() OVER ("
                           "    PARTITION BY question_id ORDER BY created_at DESC, rowid DESC) rn "
                           "    FROM attempts WHERE owner_id=?) WHERE rn=1)"
                           " ORDER BY a.created_at DESC, a.rowid DESC LIMIT ?",
                           (owner_id, owner_id, int(max(1, min(500, limit)))))
        active = set()
        username = self._exam_username(owner_id)
        if username:
            from .exam_state import active_question_ids
            active = active_question_ids(self.db, username)
        output = []
        gate = self.audit_gate_version()
        publications = self._publication_map([row['question_id'] for row in rows], gate)
        for row in rows:
            question = self.question_row(row['question_id'])
            if question is None or not self._question_allowed(owner_id, question, gate=gate, publications=publications):
                continue
            wrong = row['grading_status'] == 'pending' or row['score'] is None or row['score'] < (row['max_score'] or 0)
            if not wrong:
                continue
            link = self.db.one('SELECT node_id FROM question_knowledge WHERE question_id=? LIMIT 1', (row['question_id'],))
            node = self.db.one('SELECT id,title,course_id FROM knowledge_nodes WHERE id=?', (link['node_id'],)) if link else None
            history = self.db.all('SELECT score,max_score,grading_status,created_at FROM attempts WHERE owner_id=? AND question_id=? ORDER BY created_at', (owner_id, row['question_id']))
            item = {'questionId': row['question_id'], 'version': row['question_version'], 'type': question['type'],
                    'prompt': question['prompt'], 'options': json.loads(question['options_json']) if question['options_json'] else None,
                    'parts': json.loads(question['parts_json']) if question['parts_json'] else None,
                    'topic': question['topic'], 'difficulty': question['difficulty'],
                    'courseId': node['course_id'] if node else question['course_id'],
                    'nodeId': node['id'] if node else None, 'nodeTitle': node['title'] if node else '',
                    'lastAttempt': {'score': row['score'], 'maxScore': row['max_score'], 'gradingStatus': row['grading_status'],
                                    'createdAt': row['created_at']},
                    'attemptCount': len(history), 'wrongCount': sum(1 for h in history if h['grading_status'] == 'pending' or h['score'] is None or h['score'] < (h['max_score'] or 0)),
                    'answerHidden': row['question_id'] in active}
            if row['question_id'] not in active:
                item['answer'] = json.loads(question['answer_json'])
                item['explanation'] = question['explanation']
            output.append(item)
        return {'questions': output, 'count': len(output), 'activeExamQuestions': len(active)}

    def mastery(self, owner_id, *, question_ids_by_course=None):
        courses = self.visible_courses(owner_id)
        output = []
        for course in courses:
            ids = question_ids_by_course.get(course['id'], set()) if question_ids_by_course is not None else {
                item['id'] for item in self.course_questions(owner_id, course['id'], include_content=False)['questions']}
            if not ids:
                continue
            placeholders = ','.join('?' for _ in ids)
            attempts = self.db.all("SELECT question_id,score,max_score,grading_status,created_at FROM attempts WHERE owner_id=? AND question_id IN (" + placeholders + ") ORDER BY created_at", (owner_id, *ids))
            latest = {}
            for row in attempts:
                latest[row['question_id']] = row
            attempted = len(latest)
            mastered = sum(1 for row in latest.values() if row['grading_status'] == 'graded' and row['score'] is not None and row['score'] >= (row['max_score'] or 0))
            nodes = self.db.all('SELECT id,title,parent_id FROM knowledge_nodes WHERE course_id=? AND level>=1 ORDER BY parent_id,sort,title', (course['id'],))
            node_questions = {}
            for row in self.db.all('SELECT qk.node_id,qk.question_id FROM question_knowledge qk '
                                   'JOIN knowledge_nodes n ON n.id=qk.node_id WHERE n.course_id=?', (course['id'],)):
                node_questions.setdefault(row['node_id'], set()).add(row['question_id'])
            node_stats = []
            for node in nodes:
                node_ids = node_questions.get(node['id'], set()) & ids
                if not node_ids:
                    continue
                node_latest = {qid: latest[qid] for qid in node_ids if qid in latest}
                node_stats.append({'nodeId': node['id'], 'title': node['title'], 'questionCount': len(node_ids),
                                   'attempted': len(node_latest),
                                   'mastered': sum(1 for row in node_latest.values() if row['grading_status'] == 'graded' and row['score'] is not None and row['score'] >= (row['max_score'] or 0))})
            output.append({'courseId': course['id'], 'name': course['name'], 'questionCount': len(ids),
                           'attempted': attempted, 'mastered': mastered,
                           'accuracy': round(float(sum(1 for row in latest.values() if row['grading_status'] == 'graded' and row['score'] and row['score'] >= (row['max_score'] or 0))) / attempted, 4) if attempted else None,
                           'nodes': node_stats})
        return {'courses': output}

    def visible_question(self, owner_id, question_id, *, include_answer=False):
        row = self.question_row(question_id)
        require(row is not None, 'QUESTION_NOT_FOUND')
        require(self._question_allowed(owner_id, row), 'QUESTION_FORBIDDEN')
        payload = {key: row[key] for key in ('question_id', 'version', 'type', 'scene', 'course_id', 'subject', 'topic',
                                             'prompt', 'difficulty', 'source_type', 'review_status')}
        payload['id'] = payload.pop('question_id')
        payload['options'] = json.loads(row['options_json']) if row['options_json'] else None
        payload['parts'] = [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')}
                            for part in (json.loads(row['parts_json']) if row['parts_json'] else [])]
        if include_answer:
            payload['answer'] = json.loads(row['answer_json'])
            payload['explanation'] = row['explanation']
        return payload

    def submit_attempt(self, owner_id, value):
        question_id = identifier(value['questionId'])
        row = self.question_row(question_id)
        require(row is not None, 'QUESTION_NOT_FOUND')
        require(self._question_allowed(owner_id, row), 'QUESTION_FORBIDDEN')
        supplied_version = value.get('questionVersion')
        if supplied_version is not None:
            require(type(supplied_version) is int and supplied_version == row['version'], 'STALE_QUESTION_VERSION')
        scene = value.get('scene') or row['scene']
        require(scene == row['scene'] and scene in ATTEMPT_SCENES, 'INVALID_ATTEMPT_SCENE')
        require(not value.get('paperId'), 'PAPER_ATTEMPT_NOT_ENABLED')
        username = self._exam_username(owner_id)
        if username:
            from .exam_state import active_question_ids
            require(question_id not in active_question_ids(self.db, username), 'EXAM_ANSWER_FORBIDDEN')
        operation = value.get('operationId')
        require(isinstance(operation, str) and 1 <= len(operation) <= 150, 'INVALID_OPERATION_ID')
        request_hash = digest({'questionId': question_id, 'version': row['version'], 'scene': scene,
                               'answer': value.get('answer'), 'durationMs': value.get('durationMs')})
        existing = self.db.one('SELECT id,request_hash FROM attempts WHERE owner_id=? AND idempotency_key=?', (owner_id, operation))
        if existing:
            require(existing.get('request_hash') == request_hash, 'IDEMPOTENCY_CONFLICT')
            return self.get_attempt(owner_id, existing['id'])
        question = {'type': row['type'], 'prompt': row['prompt'], 'explanation': row['explanation'],
                    'answer': json.loads(row['answer_json']),
                    'options': json.loads(row['options_json']) if row['options_json'] else None}
        attempt_id = 'attempt-' + digest([owner_id, question_id, operation])[:40]
        created = utc_now()
        if row['type'] in OBJECTIVE_TYPES:
            # The original 408 bank stores alternatives in blank order as a flat list.
            if row['type'] == 'fill' and row.get('course_id') in (
                    'course-data-structures', 'course-computer-organization',
                    'course-operating-system', 'course-computer-network'):
                choices = question['answer']
                blanks = question['prompt'].count('____')
                if (isinstance(choices, list) and choices and all(isinstance(x, str) for x in choices)
                        and blanks and len(choices) % blanks == 0):
                    width = len(choices) // blanks
                    groups = [choices[i:i + width] for i in range(0, len(choices), width)]
                    # The prompt already supplies the minus sign before the second blank.
                    if question_id == 'cn-c02-n05-q1' and '-____' in question['prompt'] and blanks == 2:
                        groups[1] += [x[1:] for x in groups[1] if x.startswith('-')]
                    question['answer'] = groups
            result = grade_objective(question, value.get('answer'))
            result.setdefault('explanation', row['explanation'])
            score, max_score = result.get('score'), result.get('maxScore', 1)
            status = 'graded'
            evidence = {'result': result}
        else:
            score, max_score, status = None, None, 'pending'
            evidence = {'result': {'status': 'pending-review', 'method': 'not-implemented-stage01'}}
        stage = value.get('reviewStage')
        if stage is not None:
            require(type(stage) is int and 0 <= stage <= 2, 'INVALID_REVIEW_STAGE')
            evidence['reviewStage'] = stage
        parent_id = value.get('reviewParentQuestionId')
        if parent_id is not None:
            require(isinstance(parent_id, str) and 0 < len(parent_id) <= 120, 'INVALID_REVIEW_PARENT')
            parent = self.question_row(parent_id)
            require(parent is not None and (parent_id == question_id or self._question_allowed(owner_id, parent)),
                    'QUESTION_FORBIDDEN')
            evidence['reviewParentQuestionId'] = parent_id
        correct = status == 'graded' and (evidence.get('result') or {}).get('correct') is True
        if status == 'graded':
            if stage is not None:
                evidence['reviewStage'] = stage if correct else 0
            elif not correct:
                evidence['reviewStage'] = 0
            if 'reviewStage' in evidence:
                evidence['reviewStageAt'] = created
        with self.db.transaction():
            self.db.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,max_score,grading_method,grading_status,duration_ms,evidence_json,idempotency_key,request_hash,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (attempt_id, owner_id, scene, question_id, row['version'], None,
                             dumps(value.get('answer')), score, max_score,
                             'deterministic-v1' if status == 'graded' else 'pending', status,
                             value.get('durationMs'), dumps(evidence), operation, request_hash, created))
            self.db.execute('INSERT INTO attempt_responses(attempt_id,part_id,answer_json,score,feedback) VALUES(?,?,?,?,?)',
                            (attempt_id, '', dumps(value.get('answer')), score, ''))
            if parent_id and parent_id != question_id and correct:
                parent_attempt = self.db.one('SELECT id,evidence_json FROM attempts WHERE owner_id=? AND question_id=? '
                                             'ORDER BY created_at DESC, rowid DESC LIMIT 1', (owner_id, parent_id))
                if parent_attempt:
                    parent_evidence = json.loads(parent_attempt['evidence_json'] or '{}')
                    previous_stage = parent_evidence.get('reviewStage')
                    previous_stage = previous_stage if type(previous_stage) is int else 0
                    if previous_stage < 2:
                        parent_evidence['reviewStage'] = max(1, previous_stage)
                        parent_evidence['reviewStageAt'] = created
                        self.db.execute('UPDATE attempts SET evidence_json=? WHERE id=?',
                                        (dumps(parent_evidence), parent_attempt['id']))
        return self.get_attempt(owner_id, attempt_id)

    def _review_cause(self, attempt):
        diagnosis = (attempt.get('evidence') or {}).get('diagnosis') or {}
        cause = diagnosis.get('cause') if diagnosis.get('cause') in REVIEW_CAUSES else None
        note = str(diagnosis.get('note') or '')[:300]
        return cause, note, bool(cause)

    def diagnose_attempt(self, owner_id, attempt_id, value):
        attempt = self.get_attempt(owner_id, attempt_id)
        cause = str(value.get('cause') or '').strip()
        require(cause in REVIEW_CAUSES, 'INVALID_REVIEW_CAUSE')
        note = str(value.get('note') or '').strip()[:300]
        wrong = attempt['grading_status'] == 'pending' or attempt['score'] is None or \
            attempt['score'] < (attempt['max_score'] or 0)
        require(wrong, 'ATTEMPT_NOT_WRONG')
        evidence = attempt['evidence'] or {}
        evidence['diagnosis'] = {'cause': cause, 'note': note, 'confirmedAt': utc_now()}
        self.db.execute('UPDATE attempts SET evidence_json=? WHERE id=? AND owner_id=?',
                        (dumps(evidence), attempt_id, owner_id))
        return self.get_attempt(owner_id, attempt_id)

    def review_variants(self, owner_id, question_id, *, exclude=''):
        row = self.question_row(question_id)
        require(row is not None, 'QUESTION_NOT_FOUND')
        require(self._question_allowed(owner_id, row), 'QUESTION_FORBIDDEN')
        link = self.db.one('SELECT node_id FROM question_knowledge WHERE question_id=? '
                           'ORDER BY node_id LIMIT 1', (question_id,))
        node_id = link['node_id'] if link else None
        if not node_id:
            return {'questionId': question_id, 'nodeId': None, 'variants': []}
        candidates = self.db.all('SELECT q.id,q.current_version,q.owner_id,q.visibility,q.status '
                                 'FROM questions q JOIN question_knowledge qk ON qk.question_id=q.id '
                                 'WHERE qk.node_id=? AND q.id!=? ORDER BY q.id LIMIT 24',
                                 (node_id, question_id))
        active = set()
        username = self._exam_username(owner_id)
        if username:
            from .exam_state import active_question_ids
            active = active_question_ids(self.db, username)
        gate = self.audit_gate_version()
        publications = self._publication_map([item['id'] for item in candidates], gate)
        variants = []
        for candidate in candidates:
            qid = candidate['id']
            if qid == exclude or qid in active:
                continue
            item = self.question_row(qid, candidate['current_version'])
            if item is None or item.get('scene') != row.get('scene'):
                continue
            if not self._question_allowed(owner_id, item, gate=gate, publications=publications):
                continue
            variants.append({'questionId': qid, 'version': item['version'], 'type': item['type'],
                             'prompt': item['prompt'], 'topic': item['topic'],
                             'difficulty': item['difficulty'], 'nodeId': node_id})
            if len(variants) >= 6:
                break
        return {'questionId': question_id, 'nodeId': node_id, 'variants': variants}

    def _review_attempt_map(self, owner_id):
        latest = {}
        stage_base = {}
        attempt_counts = {}
        for row in self.db.all('SELECT * FROM attempts WHERE owner_id=? ORDER BY created_at, rowid', (owner_id,)):
            qid = row['question_id']
            attempt_counts[qid] = attempt_counts.get(qid, 0) + 1
            latest[qid] = row
            evidence = json.loads(row['evidence_json'] or '{}')
            if evidence.get('reviewStage') == 0:
                stage_base[qid] = row['created_at']
        return latest, stage_base, attempt_counts

    def review_plan(self, owner_id):
        payload = self.review_questions(owner_id, limit=500)
        latest, stage_base, attempt_counts = self._review_attempt_map(owner_id)
        now = datetime.now(timezone.utc)
        items = []
        counts = {'due': 0, 'scheduled': 0, 'pending': 0, 'mastered': 0}
        next_due = None
        for item in payload.get('questions') or []:
            qid = item['questionId']
            attempt = latest.get(qid)
            if attempt is None:
                continue
            evidence = json.loads(attempt['evidence_json'] or '{}')
            stage = evidence.get('reviewStage')
            if type(stage) is not int:
                stage = 0
            stage = max(0, min(2, stage))
            base = _review_time(evidence.get('reviewStageAt') or stage_base.get(qid) or attempt['created_at'])
            due_at = base + timedelta(days=REVIEW_DUE_DAYS[stage]) if stage < 2 else None
            cause, note, diagnosed = self._review_cause({'evidence': evidence})
            row = dict(item)
            row.update({'stage': stage, 'reviewStage': stage, 'cause': cause, 'causeNote': note,
                        'diagnosed': diagnosed, 'dueAt': _review_iso(due_at) if due_at else None,
                        'dueDays': REVIEW_DUE_DAYS[stage] if stage < 2 else 0,
                        'overdue': bool(due_at and due_at <= now), 'attemptCount': attempt_counts.get(qid, 0)})
            if stage >= 2:
                row['status'] = 'mastered'
            elif row['lastAttempt']['gradingStatus'] != 'graded':
                row['status'] = 'pending'
            elif due_at <= now:
                row['status'] = 'due'
            else:
                row['status'] = 'scheduled'
            counts[row['status']] += 1
            if row['status'] in ('due', 'scheduled') and due_at is not None:
                if next_due is None or due_at < next_due:
                    next_due = due_at
            items.append(row)
        items.sort(key=lambda row: ({'due': 0, 'scheduled': 1, 'pending': 2, 'mastered': 3}[row['status']],
                                    row['dueAt'] or '9999'))
        return {'questions': items, **counts, 'count': len(items),
                'nextDueAt': _review_iso(next_due) if next_due else None,
                'causes': list(REVIEW_CAUSES)}

    def review_candidates(self, owner_id, *, node_id='', exclude='', limit=2):
        rows = self.db.all('SELECT a.* FROM attempts a JOIN questions q ON q.id=a.question_id '
                           'WHERE a.owner_id=? AND a.rowid IN ('
                           '  SELECT rowid FROM (SELECT rowid, ROW_NUMBER() OVER ('
                           '    PARTITION BY question_id ORDER BY created_at DESC, rowid DESC) rn '
                           '    FROM attempts WHERE owner_id=?) WHERE rn=1)'
                           ' ORDER BY a.created_at DESC, a.rowid DESC', (owner_id, owner_id))
        active = set()
        username = self._exam_username(owner_id)
        if username:
            from .exam_state import active_question_ids
            active = active_question_ids(self.db, username)
        out = []
        for attempt in rows:
            qid = attempt['question_id']
            if qid == exclude or qid in active:
                continue
            wrong = attempt['grading_status'] == 'pending' or attempt['score'] is None or \
                attempt['score'] < (attempt['max_score'] or 0)
            if not wrong:
                continue
            link = self.db.one('SELECT node_id FROM question_knowledge WHERE question_id=? '
                               'ORDER BY node_id LIMIT 1', (qid,))
            if node_id and (not link or link['node_id'] != node_id):
                continue
            source = self.db.one('SELECT scene,type,prompt,topic,subject,difficulty,visibility,owner_id,review_status,license_status '
                                 'FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version '
                                 'WHERE q.id=? AND q.status=?', (qid, 'active'))
            if source is None or source['scene'] != 'exam408':
                continue
            out.append({'questionId': qid, 'version': attempt['question_version'], 'type': source['type'],
                        'prompt': source['prompt'], 'topic': source['topic'], 'subject': source['subject'],
                        'difficulty': source['difficulty'], 'nodeId': link['node_id'] if link else '',
                        'lastWrongAt': attempt['created_at']})
            if len(out) >= int(limit):
                break
        return out

    def review_node_for(self, question_id):
        link = self.db.one('SELECT node_id FROM question_knowledge WHERE question_id=? ORDER BY node_id LIMIT 1', (question_id,))
        return link['node_id'] if link else ''

    def get_attempt(self, owner_id, attempt_id):
        row = self.db.one('SELECT * FROM attempts WHERE id=?', (attempt_id,))
        require(row is not None, 'ATTEMPT_NOT_FOUND')
        require(row['owner_id'] == owner_id, 'ATTEMPT_FORBIDDEN')
        responses = self.db.all('SELECT part_id,answer_json,score,feedback FROM attempt_responses WHERE attempt_id=? ORDER BY part_id', (attempt_id,))
        return {**row, 'answer': json.loads(row['answer_json']), 'evidence': json.loads(row['evidence_json'] or '{}'),
                'responses': [{**item, 'answer': json.loads(item['answer_json'])} for item in responses]}

    def paper(self, owner_id, paper_id):
        row = self.db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
        require(row is not None, 'PAPER_NOT_FOUND')
        require(row['owner_id'] == owner_id, 'PAPER_FORBIDDEN')
        questions = self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
        items = [{'position': item['position'], 'questionId': item['question_id'],
                  'questionVersion': item['question_version'], 'points': item['points'],
                  'body': json.loads(item['body_snapshot'])} for item in questions]
        answer_map = {}
        if row['status'] == 'submitted':
            for item in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (paper_id,)):
                answer_map[item['question_id']] = {'answer': json.loads(item['answer_json']),
                                                   'rubric': json.loads(item['rubric_json']) if item['rubric_json'] else None}
        return {**row, 'questions': items, 'answers': answer_map}
