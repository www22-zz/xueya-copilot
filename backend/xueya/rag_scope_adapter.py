"""RAG Scope Adapter (AI Learning Space Specs 3.5 - 3.9).

Provides:
1. Account & resource policy: Public preset library + User private supplementary library.
2. Cross-account isolation: User A cannot search or read User B's documents.
3. Public DTO normalization: server-owned origin metadata and source identity for
   approved public platform knowledge. Public platform text is returned as-is;
   private document text remains scoped to its owner.
4. Dispatches read/validate to the correct origin scope.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from typing import Any, Dict, List, Optional, Tuple

from .common import AppError, Scope, require
from .rag_service import RagService


# Product scope narrowed to the selected Markdown by the user on 2026-11-10.
# Flags/filenames alone retain only their existing same-course permissions.
KNOWN_PLATFORM_HASHES = frozenset({
    "7a36da9a2a222b39d22c13a720f587f7f2d21073dbfbcccc9b2769c222d0652a",
})
# Retired presets remain recognized as platform identities in historical records;
# they are not added to the active cross-course allowlist.
PROTECTED_PLATFORM_HASHES = KNOWN_PLATFORM_HASHES | frozenset({
    "7fbd8a0444096282daf0b2d68904aa89c70144e1525134db0979be31ed9bfd29",
    "6da65496b85208708df00d7213ec3074cb535e36e9eefa03de220438ba946b42",
    "5702f159d19a3e88a17049ff691fdaf26ca8fdd6650269d24d39d2f5a89b6504",
    "92f525d8e8f31560451023cb32bcddf43272c2900e084736a103c86abc3f0bb9",
    "5e2521731f275e6668f2b6c3ef8cf5a8a511618ccf70922731860d6cf79f3c01",
})


def is_platform_scope(scope: Scope) -> bool:
    return scope.user_id in ("platform", "system", "public")


def is_platform_document(doc: Dict[str, Any], scope: Optional[Scope] = None) -> bool:
    if not isinstance(doc, dict):
        return False
    if doc.get("isPlatform") is True or doc.get("sample") is True:
        return True
    if doc.get("owner") in ("platform", "system", "public"):
        return True
    if scope and is_platform_scope(scope):
        return True
    file_hash = doc.get("fileHash") or doc.get("sourceFileHash")
    if file_hash and file_hash in PROTECTED_PLATFORM_HASHES:
        return True
    return False


def is_platform_source(source: Dict[str, Any], scope: Optional[Scope] = None, doc: Optional[Dict[str, Any]] = None) -> bool:
    if not isinstance(source, dict):
        return False
    if source.get("isPlatform") is True or source.get("sample") is True:
        return True
    if doc and is_platform_document(doc, scope):
        return True
    if scope and is_platform_scope(scope):
        return True
    file_hash = source.get("fileHash")
    if file_hash and file_hash in PROTECTED_PLATFORM_HASHES:
        return True
    return False


def public_source_projection(source: Dict[str, Any], is_platform: Optional[bool] = None) -> Dict[str, Any]:
    """Normalize an internal evidence source into a public DTO.

    Approved public platform knowledge is public: quote/excerpt text is retained.
    Internal-only metadata (scopeOrigin, hashes, spans) is still not included in
    this DTO; callers only use this normalization, never redaction.
    """
    if not isinstance(source, dict):
        return {}
    opaque_id = str(source.get("id") or source.get("sourceId") or "")
    title = str(source.get("title") or source.get("name") or opaque_id)
    location = str(source.get("location") or "")
    if not location and source.get("page") is not None:
        location = f"第{source['page']}页"

    platform_flag = is_platform if is_platform is not None else is_platform_source(source)

    res: Dict[str, Any] = {
        "id": opaque_id,
        "title": title,
        "location": location or "资料片段",
        "isPlatform": bool(platform_flag),
    }
    if source.get("documentId"):
        res["documentId"] = source["documentId"]
    for field in ("originLibraryId", "originLibraryName"):
        if isinstance(source.get(field), str):
            res[field] = source[field]
    if source.get("version") is not None:
        res["version"] = source["version"]
    if source.get("documentRevision") is not None:
        res["documentRevision"] = source["documentRevision"]
    for field in ('originCourseId', 'originCourseName'):
        if platform_flag and isinstance(source.get(field), str):
            res[field] = source[field]
    if source.get("url"):
        res["url"] = source["url"]
    if source.get("isWeb"):
        res["isWeb"] = True
    for field in ('sourceId', 'quoteId'):
        if isinstance(source.get(field), str) and source[field]:
            res[field] = source[field]
    if isinstance(source.get('blockType'), str):
        res['blockType'] = source['blockType']
    score = source.get('score')
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        res['score'] = score

    # Approved public knowledge and authorized private sources keep their text.
    for field in ('quote', 'excerpt'):
        if isinstance(source.get(field), str):
            res[field] = source[field]

    return res


def public_sources_projection(sources: Any) -> List[Dict[str, Any]]:
    if not isinstance(sources, list):
        return []
    return [public_source_projection(s) for s in sources if isinstance(s, dict)]


def public_api_projector(platform, course_id="course-default", *, strict_sources=False):
    """Normalize server-owned public source metadata; never redact or buffer text.

    Approved public platform knowledge is public. This projector only resolves
    canonical origin metadata for public source objects and keeps private rows in
    their authorized response unchanged. It performs no substring replacement,
    field dropping, or whole-answer rewriting.
    """
    if platform is None:
        def identity(value):
            return value
        identity.has_protected_sources = False
        return identity
    owner = platform.scope_user_id
    sources: Dict[str, Dict[str, Any]] = {}
    loaded = False

    def load_public_sources():
        nonlocal loaded
        if loaded:
            return
        loaded = True
        for user in dict.fromkeys((owner, platform.user_id)):
            for course in platform.repo.courses(user):
                scope = Scope(user_id=user, course_id=course['id'])
                public_docs = {d['id']: d for d in platform.repo.all(scope, 'document') if is_platform_document(d, scope)}
                if is_platform_scope(scope):
                    candidates = platform.repo.all(scope, 'source')
                else:
                    rows = platform.db.all(
                        "SELECT id,data,version FROM entities WHERE user_id=? AND course_id=? "
                        "AND kind='source' AND deleted=0 AND (json_type(data,'$.isPlatform')='true' "
                        "OR json_type(data,'$.sample')='true' "
                        "OR json_extract(data,'$.documentId') IN (SELECT value FROM json_each(?)) "
                        "OR json_extract(data,'$.fileHash') IN (SELECT value FROM json_each(?))) ORDER BY id",
                        (scope.user_id, scope.course_id, json.dumps(list(public_docs)), json.dumps(list(PROTECTED_PLATFORM_HASHES))))
                    candidates = [{'id': row['id'], **json.loads(row['data']), 'version': row['version']} for row in rows]
                for source in candidates:
                    if source.get('documentId') in public_docs or is_platform_source(source, scope):
                        stored = {**source, 'originCourseId': scope.course_id, 'originCourseName': course['name']}
                        sources[source['id']] = stored
                        sources[ScopeAdapter.public_id(scope, source['id'])] = stored

    def source_like(item):
        if item.get('isGuide') is True or item.get('kind') == 'guide' or item.get('type') == 'guide':
            return False
        return isinstance(item.get('id') or item.get('sourceId'), str) and (
            'quote' in item or 'excerpt' in item)

    def document_like(item):
        return (isinstance(item.get('id'), str) and isinstance(item.get('name'), str)
                and any(name in item for name in ('fileHash', 'uploadHash', 'chunks', 'activeArtifact', 'contentRevision')))

    def artifact_like(item):
        return isinstance(item.get('documentId'), str) and isinstance(item.get('blocks'), list)

    def review_projection(value):
        if not isinstance(value, dict):
            return None
        allowed = ('totalPages', 'reviewedImages', 'partialImages', 'unreadableImages',
                   'pendingPages', 'transcribedPages', 'blankPages', 'supplementedPages')
        return {key: value[key] for key in allowed if key in value}

    def block_projection(value):
        if not isinstance(value, dict):
            return {}
        return {key: value[key] for key in ('id', 'type', 'page', 'start', 'end', 'text') if key in value}

    def page_projection(value):
        if not isinstance(value, dict):
            return {}
        return {key: value[key] for key in ('number', 'originalPage', 'start', 'end', 'needsOcr', 'hasImages', 'width', 'height', 'text')
                if key in value}

    def project(item, field=None):
        if isinstance(item, list):
            return [project(child, field) for child in item]
        if isinstance(item, str) or not isinstance(item, dict):
            return item
        if document_like(item):
            result = {}
            for name, child in item.items():
                if name in ('fileHash', 'uploadHash', 'embeddingIdentity', 'parserVersion',
                            'knowledgeImportSignature', 'previousVersion', 'scopeOrigin'):
                    continue
                if name == 'review':
                    result[name] = review_projection(child)
                elif name == 'quality':
                    if isinstance(child, dict) and isinstance(child.get('warnings'), list):
                        result[name] = {'warnings': child['warnings'][:50]}
                elif name == 'chunks':
                    result[name] = project(child, name)
                else:
                    result[name] = project(child, name)
            return result
        if artifact_like(item):
            result = {key: item[key] for key in ('documentId', 'contentRevision', 'kind', 'ok', 'empty', 'createdAt')
                      if key in item}
            if isinstance(item.get('text'), str):
                result['text'] = item['text']
            if isinstance(item.get('warnings'), list):
                result['warnings'] = item['warnings'][:50]
            if isinstance(item.get('blocks'), list):
                result['blocks'] = [block_projection(block) for block in item['blocks']]
            if isinstance(item.get('pages'), list):
                result['pages'] = [page_projection(page) for page in item['pages']]
            return result
        key = item.get('id') or item.get('sourceId')
        if isinstance(key, str) and source_like(item):
            public_sources: Dict[str, Dict[str, Any]] = {}
            if key in sources:
                public_sources = sources
            elif is_platform_source(item):
                load_public_sources()
                public_sources = sources
            stored = public_sources.get(key, {})
            merged = {**stored, **item}
            if stored:
                merged.update({name: stored[name] for name in ('originCourseId', 'originCourseName') if name in stored})
            platform_flag = key in public_sources or is_platform_source(merged)
            return public_source_projection(merged, platform_flag)
        cleaned = {}
        for name, child in item.items():
            if name in ('fileHash', 'textHash', 'uploadHash', 'embeddingIdentity', 'parserVersion', 'scopeOrigin'):
                continue
            cleaned[name] = project(child, name)
        return cleaned

    project.has_protected_sources = False
    return project


def public_api_value(platform, value, course_id="course-default", *, strict_sources=False):
    return public_api_projector(platform, course_id, strict_sources=strict_sources)(value)



def public_job_projection(value):
    """Strip internal hashes/provider endpoints from job status/checkpoint payloads."""
    internal = frozenset({'fileHash', 'textHash', 'uploadHash', 'embeddingIdentity',
                          'base_url', 'baseUrl', 'provider', 'endpoint', 'settings'})
    if isinstance(value, list):
        return [public_job_projection(item) for item in value]
    if isinstance(value, dict):
        return {key: public_job_projection(child) for key, child in value.items()
                if key not in internal}
    return value

def sanitize_tool_call(tool_call: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize tool-call source metadata; approved public text is retained."""
    if not isinstance(tool_call, dict):
        return tool_call
    cleaned = copy.deepcopy(tool_call)
    data = cleaned.get("data")
    if isinstance(data, dict):
        if "sources" in data and isinstance(data["sources"], list):
            data["sources"] = [public_source_projection(s) for s in data["sources"] if isinstance(s, dict)]
        if "source" in data and isinstance(data["source"], dict):
            data["source"] = public_source_projection(data["source"])
    return cleaned


def sanitize_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize source metadata in stream/final events without stripping text."""
    if not isinstance(event, dict):
        return event
    cleaned = copy.deepcopy(event)

    # 1. sourceObjects
    if "sourceObjects" in cleaned and isinstance(cleaned["sourceObjects"], list):
        cleaned["sourceObjects"] = public_sources_projection(cleaned["sourceObjects"])

    # 2. sourceDetails: normalize source metadata, retaining authorized text
    if "sourceDetails" in cleaned and isinstance(cleaned["sourceDetails"], list):
        cleaned["sourceDetails"] = [
            public_source_projection(s) if is_platform_source(s) else s
            for s in cleaned["sourceDetails"] if isinstance(s, dict)
        ]

    # 3. toolCalls
    if "toolCalls" in cleaned and isinstance(cleaned["toolCalls"], list):
        cleaned["toolCalls"] = [sanitize_tool_call(tc) for tc in cleaned["toolCalls"]]

    # 4. tool-result event
    if cleaned.get("type") == "tool-result" and isinstance(cleaned.get("data"), dict):
        cleaned["data"] = sanitize_tool_call({"data": cleaned["data"]})["data"]

    # 5. claims are retained as evidence notes; public/private text is not stripped here.
    return cleaned


class ScopeAdapter:
    """Authorized aggregation around B's unchanged read/search/validate ports."""
    def __init__(self, platform, current_user_id=None):
        self.p = platform
        self.current_user_id = current_user_id or platform.scope_user_id
        self.public_scope = Scope(user_id=platform.user_id, course_id="course-default")

    def private_scope(self, course_id="course-default"):
        scope = Scope(user_id=self.current_user_id, course_id=course_id)
        self.p.repo.require_course(scope)
        return scope

    @staticmethod
    def public_id(scope, source_id):
        return 'pub-' + hashlib.sha256(json.dumps([scope.user_id, scope.course_id, source_id]).encode()).hexdigest()[:48]

    @staticmethod
    def personal_id(scope, source_id):
        origin = hashlib.sha256(json.dumps([scope.user_id, scope.course_id, source_id]).encode()).hexdigest()[:24]
        return f"lib:{origin}:{source_id}"

    def personal_catalog(self):
        from .personal_libraries import PersonalLibraries
        return PersonalLibraries(self.p)

    def personal_tagged(self, source, scope, library):
        return {**source, "id": self.personal_id(scope, source["id"]),
                "scopeOrigin": {"user_id": scope.user_id, "course_id": scope.course_id},
                "originLibraryId": library["id"], "originLibraryName": library["name"]}

    def _resolve_personal(self, alias):
        parts = alias.split(":", 2)
        require(len(parts) == 3 and 0 < len(parts[2]) <= 150, "SOURCE_NOT_FOUND")
        source_id = parts[2]
        rows = self.p.db.all(
            "SELECT course_id,data FROM entities WHERE user_id=? AND kind='source' AND id=? AND deleted=0",
            (self.current_user_id, source_id))
        for row in rows:
            origin = Scope(user_id=self.current_user_id, course_id=row["course_id"])
            if self.personal_id(origin, source_id) != alias:
                continue
            try:
                library = self.personal_catalog().resolve(self.current_user_id, origin.course_id, count=False)
                self.p.repo.require_course(origin)
            except AppError:
                break
            source = json.loads(row["data"])
            document = self.p.repo.read(origin, "document", source.get("documentId"))
            if document:
                return origin, source_id, library
        raise AppError("SOURCE_NOT_FOUND")

    def public_documents(self, course_id):
        scope = Scope(user_id=self.p.user_id, course_id=course_id)
        if not any(c['id'] == course_id and not c['archived'] for c in self.p.repo.courses(scope.user_id)):
            return scope, []
        return scope, [d for d in self.p.repo.all(scope, 'document') if is_platform_document(d, scope)
                       and not any(d.get(k) for k in ('archived', 'deleted', 'superseded'))]

    def public_libraries(self, course_id):
        """Same-course compatibility plus the single approved cross-course file.

        Only the trusted legacy public owner is enumerated. Account uploads,
        sourceFileHash claims, isPlatform flags and filenames cannot expand the
        cross-course set. Never rewrite the original document/source scope.
        """
        courses=sorted(self.p.repo.courses(self.p.user_id),key=lambda c:(c['id']!=course_id,c['id']))
        libraries=[]
        for course in courses:
            if course['archived']:
                continue
            scope,documents=self.public_documents(course['id'])
            if course['id']!=course_id:
                documents=[d for d in documents if d.get('fileHash') in KNOWN_PLATFORM_HASHES]
            if documents:
                libraries.append((scope,documents))
        return libraries

    @staticmethod
    def evidence_key(source):
        # Identical confirmed content imported into two legacy courses counts as
        # one hit; different revisions/text hashes remain independently checked.
        if source.get('isPlatform') and source.get('fileHash') in KNOWN_PLATFORM_HASHES:
            return ('preset',source['fileHash'],source.get('textHash'),source.get('page'),
                    source.get('start'),source.get('end'),source.get('quote'))
        return ('source',source['id'])

    def tagged(self, source, scope, public=False):
        result={**source, 'id': self.public_id(scope, source['id']) if public else source['id'],
                'isPlatform': public or is_platform_source(source, scope),
                'scopeOrigin': {'user_id': scope.user_id, 'course_id': scope.course_id}}
        if public:
            course=next(c for c in self.p.repo.courses(scope.user_id) if c['id']==scope.course_id)
            result.update(originCourseId=scope.course_id,originCourseName=course['name'])
        return result

    def sources(self, rag, course_id, document_ids=None, section=None):
        private = self.private_scope(course_id)
        result = [] if self.personal_catalog().is_deleted(private.user_id, course_id) else list(
            rag.sources(private, document_ids=document_ids, section=section))
        if private.user_id == self.p.user_id:
            return result
        for public,documents in self.public_libraries(course_id):
            ids = [d['id'] for d in documents if document_ids is None or d['id'] in document_ids]
            if ids:
                result += [self.tagged(s, public, True) for s in rag.sources(public, document_ids=ids, section=section)]
        seen=set()
        unique=[]
        for source in result:
            key=self.evidence_key(source)
            if key not in seen:
                seen.add(key);unique.append(source)
        return unique

    def resolve_source(self, source_id, course_id):
        private = self.private_scope(course_id)
        if isinstance(source_id, str) and source_id.startswith("lib:"):
            origin, original, _library = self._resolve_personal(source_id)
            return origin, original
        row = (None if self.personal_catalog().is_deleted(private.user_id, course_id)
               else self.p.repo.read(private, 'source', source_id))
        if row:
            return private, source_id
        for public,documents in self.public_libraries(course_id):
            allowed = {d['id'] for d in documents}
            if allowed:
                for source in self.p.repo.all(public, 'source'):
                    if source.get('documentId') in allowed and self.public_id(public, source['id']) == source_id:
                        return public, source['id']
        require(False, 'SOURCE_NOT_FOUND')

    def read(self, rag, source_id, course_id):
        if isinstance(source_id, str) and source_id.startswith("lib:"):
            self.private_scope(course_id)
            origin, original, library = self._resolve_personal(source_id)
            source = rag.read(origin, original)
            return self.personal_tagged(source, origin, library)
        scope, original = self.resolve_source(source_id, course_id)
        source = rag.read(scope, original)
        return self.tagged(source, scope, original != source_id)

    async def search(self, rag, course_id, query, *, history=(), new_topic=False,
                     document_ids=None, section=None, mode="hybrid", budget=2000, limit=6,
                     shared_vectors=None):
        require(type(budget) is int and 32 <= budget <= 16000 and type(limit) is int and 1 <= limit <= 20, 'INVALID_BUDGET')
        started=time.perf_counter()
        private = self.private_scope(course_id)
        if private.user_id == self.p.user_id:
            if self.personal_catalog().is_deleted(private.user_id, course_id):
                document_ids = []
            return await rag.search(private, query, history=history, new_topic=new_topic,
                document_ids=document_ids, section=section, mode=mode, budget=budget, limit=limit,
                shared_vectors=shared_vectors)
        results = []
        scopes = [] if self.personal_catalog().is_deleted(private.user_id, course_id) else [(private, document_ids, False)]
        if private.user_id != self.p.user_id:
            for public,documents in self.public_libraries(course_id):
                ids = [d['id'] for d in documents if document_ids is None or d['id'] in document_ids]
                if ids:
                    scopes.append((public, ids, True))
        if len(scopes) > 1 and getattr(rag, '_snapshot_cache', None) is not None:
            rag._snapshot_cache.retain_aggregated_scopes()
        # Both searches are authorized for this request; only the identical
        # model query vector is shared. Source retrieval and validation remain
        # independently bound to each scope.
        if shared_vectors is None:
            shared_vectors = {}
        for scope, ids, public in scopes:
            result = await rag.search(scope, query, history=history, new_topic=new_topic,
                document_ids=ids, section=section, mode=mode, budget=budget, limit=limit,
                shared_vectors=shared_vectors)
            results.append({**result, 'sources': [self.tagged(s, scope, public) for s in result['sources']]})
        sources, seen, used = [], set(), 0
        for result in results:
            for source in result['sources']:
                size = len(source.get('quote', '').encode('utf-8'))
                key=self.evidence_key(source)
                if key in seen or used + size > budget or len(sources) >= limit:
                    continue
                # Re-read after all external awaits, including private hits.
                try:
                    self.validate_citation(rag, source, course_id)
                except AppError:
                    continue
                sources.append(source); seen.add(key); used += size
        from .rag_search import conflicts
        opposing=conflicts(sources)
        return {'schemaVersion':'rag-1','scope':private.wire(),'query':query,'rewrittenQuery':results[0].get('rewrittenQuery',query) if results else query,
                'sources': sources, 'warnings': list(dict.fromkeys(w for r in results for w in r.get('warnings', []))),
                'status': 'conflict' if opposing or any(r.get('status') == 'conflict' for r in results) else 'evidence_found' if sources else 'insufficient',
                'conflicts':opposing,'budget':{'unit':'utf8Bytes','limit':budget,'used':used},
                'elapsedMs':round((time.perf_counter()-started)*1000,3),'supportChecked': False}

    def validate_citation(self, rag, citation, course_id=None):
        require(isinstance(citation, dict), 'INVALID_CITATION')
        origin = citation.get('scopeOrigin') or {}
        require(origin.get('user_id', self.current_user_id) in (self.current_user_id, self.p.user_id), 'SOURCE_SCOPE_FORBIDDEN')
        course = course_id or citation.get('courseId') or origin.get('course_id') or 'course-default'
        supplied_id = citation.get('id') or citation.get('sourceId')
        scope, source_id = self.resolve_source(supplied_id, course)
        # The opaque public alias may resolve to an approved original course.
        # Private citations retain the strict requested-course boundary.
        personal = isinstance(supplied_id, str) and supplied_id.startswith("lib:")
        require(personal or scope.user_id==self.p.user_id or not origin.get('course_id') or origin['course_id']==course,'SOURCE_SCOPE_FORBIDDEN')
        if personal and "originLibraryId" in citation:
            require(citation["originLibraryId"] == scope.course_id, "SOURCE_SCOPE_FORBIDDEN")
        if origin:
            require(origin == {'user_id': scope.user_id, 'course_id': scope.course_id}, 'SOURCE_SCOPE_FORBIDDEN')
        restored = {**citation, 'id': source_id}
        if 'sourceId' in restored:
            restored['sourceId'] = source_id
        return rag.validate(scope, restored)
