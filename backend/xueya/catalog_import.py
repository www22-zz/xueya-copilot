"""Stage 01 catalog importer: dry-run by default, transactional, idempotent.

Sources: the three fixed question banks (750 ids), the historical 408 index (137),
the video catalog (11), live documents, the legacy personal material graph, and the
legacy question/attempt/paper records. Nothing is marked reviewed: imported question
versions are 'unreviewed' and license status stays unknown/index-only.
"""
from __future__ import annotations

import json
from pathlib import Path

from .catalog import CatalogRepository, schema_ready
from .common import AppError, Scope, digest, dumps, require, utc_now
from .markdown_outline import markdown_outline

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).with_name('data')
BANK_VERSION_PATHS = {
    'practice': DATA / 'practice_bank.json',
    'curated': DATA / 'data_structures_practice.json',
    'exam408': DATA / 'exam408_bank.json',
}
SELECTION_FILE = DATA / 'exam408_selection.json'
SOURCES_FILE = DATA / 'exam408_sources.json'
VIDEO_FILE = ROOT / 'frontend' / 'data' / 'video-courses.json'


class _Rollback(Exception):
    pass


def _read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _sha256_file(path):
    import hashlib
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _source_version(path):
    try:
        value = _read_json(path)
    except (OSError, ValueError):
        return ''
    return str(value.get('version') or '') if isinstance(value, dict) else ''


def _json(value):
    return dumps(value)


def _question_value(*, question_id, qtype, prompt, answer, explanation='', options=None, parts=None,
                    subject='', topic='', difficulty='', source_type='legacy', source_ref=None,
                    visibility='public_fixed', owner_id=None, scene='course', created_at=None,
                    knowledge=None):
    return {'id': question_id, 'type': qtype, 'prompt': prompt, 'answer': answer,
            'explanation': explanation, 'options': options, 'parts': parts, 'subject': subject,
            'topic': topic, 'difficulty': difficulty, 'sourceType': source_type,
            'sourceRef': _json(source_ref) if isinstance(source_ref, (dict, list)) else source_ref,
            'visibility': visibility, 'ownerId': owner_id, 'scene': scene,
            'createdAt': created_at, 'knowledge': knowledge or [],
            'licenseStatus': 'unknown', 'reviewStatus': 'unreviewed'}


class CatalogImporter:
    def __init__(self, db, data_dir):
        self.db = db
        self.data_dir = Path(data_dir)
        self.repo = CatalogRepository(db).ensure_schema()
        self.report = {
            'dryRun': True,
            'schemaVersion': schema_ready(db),
            'owners': {},
            'sources': {},
            'imported': {},
            'unchanged': {},
            'conflicts': [],
            'failed': [],
            'skipped': {},
            'unresolved': [],
            'reconcile': {},
            'sourceHashes': {},
        }

    # -------------------------------------------------------------- static banks
    def _import_banks(self):
        for path in BANK_VERSION_PATHS.values():
            self.report['sourceHashes'][str(path.relative_to(ROOT))] = _sha256_file(path)
        seen = set()
        inserted = unchanged = 0
        for bank_name, path in BANK_VERSION_PATHS.items():
            value = _read_json(path)
            version = str(value.get('version') or '')
            questions = value.get('questions') or []
            self.report['sources'][bank_name] = {'file': str(path.relative_to(ROOT)), 'version': version, 'questions': len(questions)}
            for q in questions:
                require(q['id'] not in seen, 'DUPLICATE_BANK_ID')
                seen.add(q['id'])
                mapped = self._map_bank_question(bank_name, q, version)
                if mapped is None:
                    self.report['conflicts'].append({'id': q['id'], 'reason': 'unsupported-type'})
                    continue
                try:
                    result = self.repo.add_question(mapped)
                except AppError as error:
                    if error.code == 'QUESTION_ID_CONFLICT':
                        self.report['conflicts'].append({'id': q['id'], 'reason': error.code})
                        continue
                    raise
                if result['status'] == 'inserted':
                    inserted += 1
                else:
                    unchanged += 1
        self.report['imported']['bankQuestions'] = inserted
        self.report['unchanged']['bankQuestions'] = unchanged
        self.report['sources']['bankQuestionTotal'] = len(seen)

    def _map_bank_question(self, bank, q, version):
        qtype = q.get('type')
        if qtype not in ('single', 'multiple', 'fill', 'code', 'short'):
            return None
        scene = 'algorithm' if bank == 'practice' and q.get('category') == 'hot100' else 'exam408' if bank == 'exam408' else 'course'
        source_ref = {'bank': bank, 'bankVersion': version, 'number': q.get('number'),
                      'tags': q.get('tags'), 'references': q.get('references'), 'origin': q.get('origin'),
                      'leetcodeUrl': q.get('leetcodeUrl'), 'leetcodeNumber': q.get('leetcodeNumber'),
                      'acceptedAnswers': q.get('acceptedAnswers'), 'rubric': q.get('rubric'),
                      'keyPoints': q.get('keyPoints'), 'followUps': q.get('followUps')}
        if qtype == 'code':
            answer = {'solutions': q.get('solutions'), 'samples': q.get('samples'),
                      'complexity': q.get('complexity'), 'hints': q.get('hints')}
        elif qtype == 'fill':
            accepted = q.get('acceptedAnswers') or ([q['answer']] if isinstance(q.get('answer'), str) else [])
            answer = {'raw': q.get('answer'), 'accepted': accepted}
        elif qtype == 'short':
            answer = {'raw': q.get('answer'), 'rubric': q.get('rubric'), 'keyPoints': q.get('keyPoints')}
        else:
            answer = q.get('answer')
        source_type = 'legacy_fixed'
        origin = q.get('origin') if isinstance(q.get('origin'), dict) else {}
        if origin.get('kind') in ('authored', 'selected', 'adapted'):
            source_type = origin['kind']
        options = q.get('options')
        if bank == 'practice' and qtype in ('single', 'fill', 'short') and q.get('category') == 'interview':
            scene = 'course'
        return _question_value(
            question_id=q['id'], qtype=qtype, prompt=q['prompt'], answer=answer,
            explanation=q.get('explanation', ''), options=options, parts=q.get('parts'),
            subject=q.get('subject', ''), topic=q.get('topic') or q.get('subtopic', ''),
            difficulty=q.get('difficulty', ''), source_type=source_type, source_ref=source_ref,
            scene=scene, visibility='legacy_compat')

    # ------------------------------------------------------------ 408 index/sources
    def _import_index(self):
        for path in (SELECTION_FILE, SOURCES_FILE):
            self.report['sourceHashes'][str(path.relative_to(ROOT))] = _sha256_file(path)
        selection = _read_json(SELECTION_FILE)
        rows = selection.get('selected') or []
        inserted = 0
        for item in rows:
            source_id = 'legacy-index-' + str(item.get('id'))
            value = {'id': source_id, 'ownerId': None, 'title': item.get('title') or (str(item.get('year')) + ' 年 ' + str(item.get('originalNumber')) + ' 题'),
                     'url': (item.get('references') or [{}])[0].get('url') if isinstance(item.get('references'), list) and item.get('references') else None,
                     'publisher': 'legacy-index', 'version': '', 'licenseStatus': 'index_only', 'scope': 'metadata',
                     'note': _json({'subject': item.get('subject'), 'year': item.get('year'), 'number': item.get('originalNumber'), 'references': item.get('references')})}
            inserted += int(self.repo.add_source(value)['created'])
        years = _read_json(SOURCES_FILE)
        for year, links in years.items():
            value = {'id': 'legacy-408-source-' + str(year), 'ownerId': None, 'title': str(year) + ' 年 408 原卷与整理解析（外部索引）',
                     'url': links.get('paper'), 'publisher': 'legacy-index', 'version': '', 'licenseStatus': 'index_only',
                     'scope': 'metadata', 'note': _json(links)}
            inserted += int(self.repo.add_source(value)['created'])
        self.report['sources']['examIndex'] = {'selection': len(rows), 'years': len(years)}
        self.report['imported']['legacyIndexSources'] = inserted

    def _import_videos(self):
        self.report['sourceHashes'][str(VIDEO_FILE.relative_to(ROOT))] = _sha256_file(VIDEO_FILE)
        courses = _read_json(VIDEO_FILE)
        inserted = 0
        for course in courses:
            course_id = 'video-' + str(course['id'])
            value = {'id': course_id, 'ownerId': None, 'kind': 'video_catalog', 'name': course.get('title') or course_id,
                     'category': course.get('categoryName') or course.get('category') or '',
                     'description': course.get('description') or '',
                     'visibility': 'public', 'status': 'catalog_only',
                     'sourceRef': _json({'legacyId': course.get('id'), 'verification': course.get('verification'),
                                         'platform': course.get('platform'), 'sourceType': course.get('sourceType'),
                                         'bvid': course.get('bvid'), 'episodes': len(course.get('episodes') or []),
                                         'tags': course.get('tags')})}
            inserted += int(self.repo.add_course(value)['created'])
        self.report['sources']['videoCourses'] = len(courses)
        self.report['imported']['videoCatalogCourses'] = inserted

    # ------------------------------------------------------------------ documents
    def _legacy_document_rows(self, user_id):
        rows = []
        for row in self.db.all("SELECT id,data,deleted FROM entities WHERE user_id=? AND kind='document'", (user_id,)):
            if row['deleted']:
                continue
            try:
                value = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            if value.get('deleted') or value.get('superseded') or value.get('archived'):
                continue
            rows.append((row['id'], value))
        return rows

    def _import_documents(self, owner_id, legacy_key, course_id):
        documents = self._legacy_document_rows(legacy_key)
        ready = []
        demo = 0
        inserted = 0
        for document_id, value in documents:
            if not value.get('fileHash') or not value.get('contentRevision'):
                demo += 1
                continue
            ready.append((document_id, value))
            source_id = 'legacy-doc-' + document_id
            inserted += int(self.repo.add_source({'id': source_id, 'ownerId': owner_id if legacy_key != 'local-user' else 'local-user',
                                                  'title': value.get('name') or document_id,
                                                  'internalPath': 'files/' + str(value.get('fileHash'))[:2] + '/' + str(value.get('fileHash')),
                                                  'publisher': 'user-upload', 'version': str(value.get('contentRevision')),
                                                  'licenseStatus': 'unknown', 'scope': 'private',
                                                  'note': _json({'documentId': document_id, 'kind': value.get('kind'), 'legacyOwner': legacy_key})})['created'])
        self.report['sources']['documents.' + legacy_key] = {'total': len(documents), 'ready': len(ready), 'demoSkipped': demo}
        self.report['imported']['documentSources'] = self.report['imported'].get('documentSources', 0) + inserted
        return ready, demo

    # ------------------------------------------------------------- personal graph
    def _personal_course_id(self, owner_id):
        return 'personal-import-' + digest(owner_id)[:20]

    def _ensure_personal_course(self, owner_id):
        course_id = self._personal_course_id(owner_id)
        created = self.repo.add_course({'id': course_id, 'ownerId': owner_id, 'kind': 'personal_material',
                                        'name': '我的资料知识图谱（导入）', 'category': 'personal',
                                        'description': '阶段 01 从现有个人资料图谱导入；节点保留待关联状态，不视为已发布课程。',
                                        'visibility': 'personal', 'status': 'draft', 'sourceRef': 'stage01-import'})['created']
        return course_id, created

    def _import_personal_graph(self, owner_id, account_key, space_key):
        course_id, course_created = self._ensure_personal_course(owner_id)
        nodes_added = 0
        doc_nodes = {}
        ready_docs = []
        if account_key:
            ready_docs, _ = self._import_documents(owner_id, account_key, None)
        for index, (document_id, value) in enumerate(ready_docs):
            node_id = 'legacy-docnode-' + document_id
            result = self.repo.add_node({'id': node_id, 'courseId': course_id, 'parentId': None, 'ownerId': owner_id, 'sort': index,
                                         'title': value.get('name') or document_id, 'level': 0,
                                         'summary': '资料：' + str(value.get('name') or document_id),
                                         'status': 'imported_pending_link', 'visibility': 'personal',
                                         'createdAt': value.get('createdAt')})
            nodes_added += int(result['created'])
            doc_nodes[document_id] = node_id
            source_id = 'legacy-doc-' + document_id
            self.repo.add_resource({'id': 'legacy-resource-' + document_id, 'courseId': course_id, 'nodeId': node_id,
                                    'sourceId': source_id, 'documentId': document_id, 'ownerId': owner_id,
                                    'kind': 'document', 'permission': 'private'})
            # Markdown outlines are imported as provisional personal nodes, never as
            # standard published course nodes. No keyword-based links are invented.
            rows = self.db.all("SELECT data FROM entities WHERE user_id=? AND kind='source'", (account_key,))
            sources = []
            for row in rows:
                try:
                    item = json.loads(row['data'])
                except (ValueError, TypeError):
                    continue
                if item.get('documentId') == document_id:
                    sources.append(item)
            for outline in markdown_outline(node_id, sources):
                result = self.repo.add_node({'id': outline['id'], 'courseId': course_id, 'parentId': node_id, 'ownerId': owner_id,
                                             'sort': len(outline['label']), 'title': outline['label'], 'level': 1,
                                             'summary': (outline.get('descriptions') or [''])[0][:800],
                                             'status': 'imported_pending_link', 'visibility': 'personal',
                                             'sourceRef': document_id})
                nodes_added += int(result['created'])
        concept_nodes = {}
        if space_key:
            for row in self.db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='artifact'", (space_key,)):
                try:
                    artifact = json.loads(row['data'])
                except (ValueError, TypeError):
                    continue
                if artifact.get('kind') != 'material-learning':
                    continue
                for concept in artifact.get('concepts') or []:
                    concept_id = concept.get('id')
                    if not isinstance(concept_id, str):
                        continue
                    parent = doc_nodes.get(concept.get('sourceDocumentId')) or None
                    result = self.repo.add_node({'id': concept_id, 'courseId': course_id, 'parentId': parent, 'ownerId': owner_id,
                                                 'sort': 0, 'title': concept.get('label') or concept_id, 'level': 2,
                                                 'summary': str(concept.get('description') or '')[:800],
                                                 'status': 'imported_pending_link', 'visibility': 'personal',
                                                 'sourceRef': _json({'materialId': artifact.get('materialId'), 'sourceIds': concept.get('sourceIds')})})
                    nodes_added += int(result['created'])
                    concept_nodes[concept_id] = result
        self.report['imported']['personalNodes'] = nodes_added
        self.report['imported']['personalCourses'] = self.report['imported'].get('personalCourses', 0) + int(course_created)
        return course_id, doc_nodes, concept_nodes

    # ------------------------------------------------------------- legacy records
    def _legacy_questions(self, owner_id, space_key, concept_nodes):
        inserted = unchanged = 0
        links = 0
        for row in self.db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='question'", (space_key,)):
            try:
                q = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            if not isinstance(q.get('prompt'), str) or not q.get('prompt'):
                continue
            knowledge = []
            concept_id = q.get('conceptId')
            if concept_id in concept_nodes:
                knowledge.append({'nodeId': concept_id, 'role': 'primary'})
            mapped = _question_value(
                question_id=q['id'], qtype=q.get('type') or 'short', prompt=q['prompt'],
                answer=q.get('answer') if q.get('answer') is not None else {'raw': '', 'keyPoints': q.get('keyPoints'), 'rubric': q.get('rubric')},
                explanation=q.get('explanation', ''), options=q.get('options'), parts=q.get('parts'),
                subject=q.get('subject', ''), topic=q.get('topic') or q.get('subtopic', ''),
                difficulty=q.get('difficulty', ''), source_type=q.get('sourceType') or 'legacy',
                source_ref={'legacyQuestion': True, 'originalQuestionId': q.get('originalQuestionId'),
                            'sourceRevision': q.get('sourceRevision'), 'bankSource': q.get('bankSource')},
                visibility='personal', owner_id=owner_id, scene='course',
                created_at=q.get('createdAt'), knowledge=knowledge)
            try:
                result = self.repo.add_question(mapped)
            except AppError as error:
                self.report['conflicts'].append({'id': q['id'], 'reason': error.code})
                continue
            if result['status'] == 'inserted':
                inserted += 1
                links += len(knowledge)
            else:
                unchanged += 1
        self.report['imported']['legacyQuestions'] = inserted
        self.report['unchanged']['legacyQuestions'] = unchanged
        self.report['imported']['questionKnowledgeLinks'] = links

    def _import_papers(self, owner_id, space_key):
        inserted = 0
        skipped = 0
        for row in self.db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='artifact' AND deleted=0", (space_key,)):
            try:
                artifact = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            if artifact.get('kind') != 'exam-session':
                continue
            paper_id = artifact.get('id') or row['id']
            questions = artifact.get('questions') or []
            if not questions:
                skipped += 1
                continue
            if self.db.one('SELECT id FROM papers WHERE id=?', (paper_id,)):
                continue
            status = artifact.get('status') or 'ready'
            result = artifact.get('result') or {}
            total = result.get('maxScore') if isinstance(result.get('maxScore'), (int, float)) else len(questions)
            label = str(artifact.get('label') or '')
            mode = 'legacy_ai' if 'AI' in label else 'legacy_program'
            created_at = artifact.get('createdAt') or utc_now()
            snapshot_hash = digest(questions)
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, None, mode, None, owner_id, status, total, artifact.get('minutes'),
                             snapshot_hash, _json({'label': label, 'assembly': artifact.get('assembly'),
                                                   'bankVersion': artifact.get('bankVersion')}), created_at, created_at))
            for position, question in enumerate(questions):
                question_id = question.get('id')
                if not isinstance(question_id, str):
                    continue
                head = self.db.one('SELECT current_version FROM questions WHERE id=?', (question_id,))
                if head is None:
                    self.report['conflicts'].append({'id': question_id, 'reason': 'paper-question-missing'})
                    continue
                body = {key: question.get(key) for key in ('id', 'type', 'prompt', 'options', 'parts', 'title', 'subject', 'topic')}
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, position, question_id, head['current_version'],
                                 question.get('points') if isinstance(question.get('points'), (int, float)) else 1,
                                 _json({key: value for key, value in body.items() if value is not None})))
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, question_id, _json(question.get('answer')),
                                 _json(question.get('parts')) if question.get('parts') else None))
            inserted += 1
        self.report['imported']['papers'] = inserted
        self.report['skipped']['papersWithoutQuestions'] = skipped

    def _import_attempts(self, owner_id, space_key):
        inserted = skipped = 0
        for row in self.db.all("SELECT id,data FROM entities WHERE user_id=? AND kind='attempt'", (space_key,)):
            try:
                attempt = json.loads(row['data'])
            except (ValueError, TypeError):
                continue
            attempt_id = attempt.get('id') or row['id']
            if self.db.one('SELECT id FROM attempts WHERE id=?', (attempt_id,)):
                continue
            question_id = attempt.get('questionId')
            snapshot = attempt.get('questionSnapshot') or {}
            head = self.db.one('SELECT current_version FROM questions WHERE id=?', (question_id,))
            if head is None and isinstance(snapshot.get('prompt'), str):
                try:
                    self.repo.add_question(_question_value(
                        question_id=question_id, qtype=snapshot.get('type') or 'short',
                        prompt=snapshot['prompt'], answer={'raw': snapshot.get('answer', '')},
                        explanation=snapshot.get('explanation', ''), options=snapshot.get('options'),
                        subject=snapshot.get('subject', ''), topic=snapshot.get('topic', ''),
                        difficulty=snapshot.get('difficulty', ''), source_type='legacy',
                        source_ref={'legacyQuestion': True}, visibility='personal', owner_id=owner_id,
                        scene='course', created_at=attempt.get('createdAt')))
                except AppError as error:
                    self.report['conflicts'].append({'id': question_id, 'reason': error.code})
                    skipped += 1
                    continue
                head = self.db.one('SELECT current_version FROM questions WHERE id=?', (question_id,))
            if head is None:
                skipped += 1
                continue
            evaluation = attempt.get('effectiveEvaluation') or {}
            evaluated = evaluation.get('result') or {}
            score = evaluated.get('score') if isinstance(evaluated.get('score'), (int, float)) else None
            max_score = evaluated.get('maxScore') if isinstance(evaluated.get('maxScore'), (int, float)) else None
            grading_status = 'graded' if evaluation.get('status') == 'graded' else 'pending'
            created_at = attempt.get('createdAt') or utc_now()
            self.db.execute('INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,max_score,grading_method,grading_status,duration_ms,evidence_json,idempotency_key,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (attempt_id, owner_id, 'course', question_id, head['current_version'], None,
                             _json(attempt.get('answer')), score, max_score, 'legacy-ai-reference',
                             grading_status, None, _json({'legacyAttempt': True, 'evaluation': evaluation}),
                             attempt_id, created_at))
            self.db.execute('INSERT OR IGNORE INTO attempt_responses(attempt_id,part_id,answer_json,score,feedback) VALUES(?,?,?,?,?)',
                            (attempt_id, '', _json(attempt.get('answer')), score,
                             str(evaluated.get('feedback') or '')[:4000]))
            inserted += 1
        self.report['imported']['attempts'] = inserted
        self.report['skipped']['attemptsWithoutQuestion'] = skipped

    # ------------------------------------------------------------------- contract
    def _skipped_inventory(self, space_key, practice_key):
        def count(user_id, kind):
            return self.db.one('SELECT COUNT(*) n FROM entities WHERE user_id=? AND kind=? AND deleted=0', (user_id, kind))['n']
               
        self.report['skipped'].update({
            'practiceEventsPendingClaim': count(practice_key, 'event') if practice_key else 0,
            'plansOutOfScope': count(space_key, 'plan') if space_key else 0,
            'chatSessionsPrivacy': count(space_key, 'session') if space_key else 0,
            'videoProgressOutOfScope': sum(1 for row in self.db.all("SELECT data FROM entities WHERE user_id=? AND kind='artifact' AND deleted=0", (space_key,))
                                           if json.loads(row['data']).get('kind') == 'video-progress') if space_key else 0,
            'attendanceOutOfScope': sum(1 for row in self.db.all("SELECT data FROM entities WHERE user_id=? AND kind='artifact' AND deleted=0", (space_key,))
                                        if json.loads(row['data']).get('kind') == 'attendance') if space_key else 0,
        })

    def _unresolved(self, discovery):
        rows = []
        for item in discovery.get('pending', []) + discovery.get('unclaimed', []):
            key = item['legacyKey']
            counts = {}
            for kind in ('question', 'attempt', 'event', 'plan', 'session', 'artifact', 'document'):
                count = self.db.one('SELECT COUNT(*) n FROM entities WHERE user_id=? AND kind=? AND deleted=0', (key, kind))
                if count and count['n']:
                    counts[kind] = count['n']
            rows.append({'legacyKey': key, 'status': item['status'], 'counts': counts,
                         'reason': (item.get('evidence') or {}).get('reason', '')})
        return rows

    def run(self):
        discovery = self.repo.discover_owner_namespaces()
        self.report['owners'] = {key: discovery[key] for key in ('accounts', 'confirmed', 'pending', 'unclaimed')}
        self._import_banks()
        self._import_index()
        self._import_videos()
        accounts = {item['legacyKey']: item for item in discovery['confirmed'] if item['legacyKey'].startswith('account-')}
        spaces = {item['legacyKey']: item for item in discovery['confirmed'] if item['legacyKey'].startswith('space:')}
        practice_pending = [item['legacyKey'] for item in discovery['pending'] if item['legacyKey'].startswith('practice:')]
        for legacy_key, item in accounts.items():
            owner_id = item['ownerId']
            username = next((row['username'] for row in self.db.all('SELECT username FROM app_users WHERE owner_id=?', (owner_id,))), None)
            space_key = 'space:' + username if username and ('space:' + username) in spaces else None
            course_id, doc_nodes, concept_nodes = self._import_personal_graph(owner_id, legacy_key, space_key)
            if space_key:
                self._legacy_questions(owner_id, space_key, concept_nodes)
                self._import_papers(owner_id, space_key)
                self._import_attempts(owner_id, space_key)
            for practice_key in practice_pending:
                self._skipped_inventory(space_key, practice_key)
        self.report['unresolved'] = self._unresolved(discovery)
        self.report['reconcile'] = {
            'bankQuestions': {'source': self.report['sources'].get('bankQuestionTotal', 0),
                              'importedOrPresent': self.report['imported'].get('bankQuestions', 0) + self.report['unchanged'].get('bankQuestions', 0)},
            'legacyQuestions': {'source': sum(1 for row in self.db.all("SELECT id FROM entities WHERE kind='question'")),
                                'importedOrPresent': self.report['imported'].get('legacyQuestions', 0) + self.report['unchanged'].get('legacyQuestions', 0)},
            'papers': {'source': sum(1 for row in self.db.all("SELECT data FROM entities WHERE kind='artifact' AND deleted=0")
                                     if json.loads(row['data']).get('kind') == 'exam-session'),
                       'imported': self.report['imported'].get('papers', 0)},
            'attempts': {'source': sum(1 for row in self.db.all("SELECT id FROM entities WHERE kind='attempt'")),
                         'imported': self.report['imported'].get('attempts', 0)},
        }
        return self.report


def import_catalog(db, data_dir, *, dry_run=True):
    """Run the importer in a single transaction; dry-run rolls everything back."""
    require(schema_ready(db), 'CATALOG_SCHEMA_NOT_APPLIED')
    importer = CatalogImporter(db, data_dir)
    report = None
    try:
        with db.transaction():
            report = importer.run()
            if dry_run:
                raise _Rollback()
    except _Rollback:
        report['dryRun'] = True
        return report
    report['dryRun'] = False
    db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
               ('catalog:last-import', dumps(report)))
    return report
