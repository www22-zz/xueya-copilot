"""Stage 01 unified catalog: explicit schema, owner mapping and permission-aware reads.

The catalog schema is NOT part of the automatic user_version 1..3 migrations. It is
applied explicitly by catalog migration/import tooling (or by test fixtures) so that
the production database is never altered without a reviewed plan, backup and approval.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .account_scope import account_owner
from .common import AppError, digest, dumps, identifier, require, utc_now
from .objective_questions import TYPES as OBJECTIVE_TYPES, grade as grade_objective

CATALOG_VERSION = 1
SCHEMA_FILE = Path(__file__).with_name('sql') / '004_catalog.sql'
SCHEMA_META_KEY = 'catalog:schema-version'
EVIDENCE_FIELDS = ('account', 'accountId', 'learningOwner', 'owner', 'user', 'createdBy', 'username')
SCAN_KINDS = ('artifact', 'question', 'attempt', 'plan', 'session', 'run', 'checkpoint', 'event', 'document', 'review')
OWNER_VISIBILITIES = ('public', 'personal')
QUESTION_VISIBILITIES = ('public_fixed', 'personal', 'candidate')


def schema_ready(db) -> bool:
    try:
        row = db.one('SELECT value FROM meta WHERE key=?', (SCHEMA_META_KEY,))
    except Exception:
        return False
    return bool(row) and json.loads(row['value']).get('version') == CATALOG_VERSION


def apply_schema(db) -> dict:
    """Create the catalog tables explicitly; idempotent and transactional."""
    require(db.one('PRAGMA user_version')['user_version'] == 3, 'UNEXPECTED_BASE_SCHEMA')
    statements = []
    for chunk in SCHEMA_FILE.read_text(encoding='utf-8').split(';'):
        statement = chr(10).join(line for line in chunk.splitlines() if not line.strip().startswith('--')).strip()
        if statement:
            statements.append(statement)
    with db.transaction():
        for statement in statements:
            db.execute(statement)
        db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   (SCHEMA_META_KEY, dumps({'version': CATALOG_VERSION, 'appliedAt': utc_now()})))
    return {'version': CATALOG_VERSION, 'statements': len(statements), 'ready': schema_ready(db)}


def _walk_evidence(value, target, field, depth=0):
    if depth > 3:
        return None
    if isinstance(value, dict):
        for key, child in value.items():
            if key in EVIDENCE_FIELDS and isinstance(child, str) and child == target:
                return key
            found = _walk_evidence(child, target, key, depth + 1)
            if found:
                return found
        return None
    if isinstance(value, list):
        for child in value[:64]:
            found = _walk_evidence(child, target, field, depth + 1)
            if found:
                return found
        return None
    if field in EVIDENCE_FIELDS and isinstance(value, str) and value == target:
        return field
    return None


class CatalogRepository:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------ schema
    def ensure_schema(self):
        require(schema_ready(self.db), 'CATALOG_SCHEMA_NOT_APPLIED')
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
        evidence = {'entities': {}, 'jobs': {}}
        for kind in SCAN_KINDS:
            rows = self.db.all("SELECT kind, data FROM entities WHERE user_id=? AND kind=?", (legacy_key, kind))
            for row in rows:
                try:
                    value = json.loads(row['data'])
                except (ValueError, TypeError):
                    continue
                field = _walk_evidence(value, username, '')
                if field:
                    evidence['entities'][kind] = evidence['entities'].get(kind, 0) + 1
        for row in self.db.all('SELECT type,input FROM jobs WHERE user_id=?', (legacy_key,)):
            try:
                value = json.loads(row['input'])
            except (ValueError, TypeError):
                continue
            field = _walk_evidence(value, username, '')
            if field:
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
                    if found['entities'] or found['jobs']:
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
            self.db.execute('INSERT INTO knowledge_nodes(id,course_id,parent_id,sort,title,level,summary,content_l1,content_l2,goals_json,source_ref,status,visibility,version,created_at,updated_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (node_id, value['courseId'], value.get('parentId'), value.get('sort', 0), value['title'],
                             value.get('level', 1), value.get('summary', ''), value.get('contentL1', ''),
                             value.get('contentL2', ''), dumps(value.get('goals', [])), value.get('sourceRef'),
                             value.get('status', 'draft'), value.get('visibility', 'private'), 1,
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
    def visible_courses(self, owner_id):
        rows = self.db.all("SELECT * FROM course_catalog WHERE visibility='public' OR (owner_id=? AND visibility='personal') ORDER BY kind, name", (owner_id,))
        return rows

    def course(self, owner_id, course_id):
        row = self.db.one('SELECT * FROM course_catalog WHERE id=?', (course_id,))
        require(row is not None, 'COURSE_NOT_FOUND')
        require(row['visibility'] == 'public' or (row['visibility'] == 'personal' and row['owner_id'] == owner_id), 'COURSE_FORBIDDEN')
        return row

    def graph(self, owner_id, course_id):
        course = self.course(owner_id, course_id)
        nodes = self.db.all("SELECT id,course_id,parent_id,sort,title,level,summary,status,visibility FROM knowledge_nodes WHERE course_id=? AND visibility IN ('public','personal') ORDER BY parent_id, sort, title",
                            (course_id,))
        edges = self.db.all('SELECT from_node,to_node,type,status FROM knowledge_relations WHERE status=?', ('confirmed',))
        return {'course': course, 'nodes': nodes, 'edges': edges}

    def node(self, owner_id, node_id):
        row = self.db.one('SELECT * FROM knowledge_nodes WHERE id=?', (node_id,))
        require(row is not None, 'NODE_NOT_FOUND')
        course = self.course(owner_id, row['course_id'])
        require(row['visibility'] in ('public', 'personal'), 'NODE_FORBIDDEN')
        relations = self.db.all('SELECT from_node,to_node,type,status FROM knowledge_relations WHERE from_node=? OR to_node=?', (node_id, node_id))
        questions = self.db.all("SELECT q.id,q.type,q.current_version,v.prompt,v.topic FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.status='active' AND (q.visibility='public_fixed' OR (q.visibility='personal' AND q.owner_id=?)) AND q.id IN (SELECT question_id FROM question_knowledge WHERE node_id=? AND question_version=q.current_version) ORDER BY q.id",
                                (owner_id, node_id))
        resources = self.db.all("SELECT id,kind,source_id,document_id,anchor,permission FROM resource_links WHERE node_id=? AND (permission='public' OR (permission='private' AND owner_id=?))",
                                (node_id, owner_id))
        return {'node': row, 'relations': relations, 'questions': questions, 'resources': resources}

    def visible_question(self, owner_id, question_id, *, include_answer=False):
        row = self.question_row(question_id)
        require(row is not None, 'QUESTION_NOT_FOUND')
        if row['visibility'] == 'personal':
            require(row['owner_id'] == owner_id, 'QUESTION_FORBIDDEN')
        elif row['visibility'] != 'public_fixed':
            raise AppError('QUESTION_FORBIDDEN')
        payload = {key: row[key] for key in ('question_id', 'version', 'type', 'course_id', 'subject', 'topic',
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
        version = int(value.get('questionVersion') or 0)
        row = self.question_row(question_id, version or None)
        require(row is not None, 'QUESTION_NOT_FOUND')
        if row['visibility'] == 'personal':
            require(row['owner_id'] == owner_id, 'QUESTION_FORBIDDEN')
        elif row['visibility'] != 'public_fixed':
            raise AppError('QUESTION_FORBIDDEN')
        scene = value.get('scene') or 'course'
        require(scene in ('course', 'algorithm'), 'STRICT_EXAM_NOT_ENABLED')
        operation = value.get('operationId')
        require(isinstance(operation, str) and 1 <= len(operation) <= 150, 'INVALID_OPERATION_ID')
        existing = self.db.one('SELECT id FROM attempts WHERE owner_id=? AND idempotency_key=?', (owner_id, operation))
        if existing:
            return self.get_attempt(owner_id, existing['id'])
        question = {'type': row['type'], 'prompt': row['prompt'], 'explanation': row['explanation'],
                    'answer': json.loads(row['answer_json']),
                    'options': json.loads(row['options_json']) if row['options_json'] else None}
        attempt_id = 'attempt-' + digest([owner_id, question_id, operation])[:40]
        created = utc_now()
        if row['type'] in OBJECTIVE_TYPES:
            result = grade_objective(question, value.get('answer'))
            score, max_score = result.get('score'), result.get('maxScore', 1)
            status = 'graded'
            evidence = {'result': result}
        else:
            score, max_score, status = None, None, 'pending'
            evidence = {'result': {'status': 'pending-review', 'method': 'not-implemented-stage01'}}
        with self.db.transaction():
            self.db.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,max_score,grading_method,grading_status,duration_ms,evidence_json,idempotency_key,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (attempt_id, owner_id, scene, question_id, row['version'], value.get('paperId'),
                             dumps(value.get('answer')), score, max_score,
                             'deterministic-v1' if status == 'graded' else 'pending', status,
                             value.get('durationMs'), dumps(evidence), operation, created))
            self.db.execute('INSERT INTO attempt_responses(attempt_id,part_id,answer_json,score,feedback) VALUES(?,?,?,?,?)',
                            (attempt_id, '', dumps(value.get('answer')), score, ''))
        return self.get_attempt(owner_id, attempt_id)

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
