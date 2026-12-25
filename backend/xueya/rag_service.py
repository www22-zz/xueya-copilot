"""B-owned RAG service over E's repository/files/jobs. No second database.

Host integration is explicit: RagService(platform, embedding=..., ocr=..., rerank=...).
Jobs publish an entire revision atomically; failed/cancelled builds leave active data intact.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import time
from uuid import uuid4

import httpx

from .common import AppError, digest, identifier, require, utc_now
from .parse_worker import parse_artifact
from .rag_api import borrowed_api_permit
from .document_limits import document_limit
from .rag_parse import KINDS, assemble, quality, structured_chunks, text_blocks
from .rag_search import compress, conflicts, exact, fuse, lexical, normalize, preserve_definitions, preserve_sections, relevant_lexical, rewrite_query
from .corpus_cache import SEARCH_EXECUTOR
from .qa_latency import current_timing


def _retrieval_elapsed(timing, phase, started):
    if timing is not None:
        timing.phases[phase] = timing.phases.get(phase, 0) + (time.perf_counter() - started) * 1000


async def _timed_search(timing, phase, func, *args, **kwargs):
    started = time.perf_counter()
    try:
        return await asyncio.wrap_future(SEARCH_EXECUTOR.submit(func, *args, **kwargs))
    finally:
        _retrieval_elapsed(timing, phase, started)


class RagService:
    def __init__(self, platform, *, embedding=None, ocr=None, rerank=None):
        self.p, self.repo = platform, platform.repo
        self.embedding, self.ocr, self.rerank = embedding, ocr, rerank
        self.on_publish = None
        self._snapshot_cache = None
        self._parallel_retrieval = False
        for name, handler in (("rag-parse", self.parse_job), ("rag-ocr", self.ocr_job), ("rag-index", self.index_job)):
            platform.jobs.register(name, handler)
        from .prepared_pdf import PreparedPdf
        self.prepared_pdf = PreparedPdf(self)

    def document(self, scope, document_id, *, active=False):
        identifier(document_id)
        self.repo.require_course(scope, archived=True)
        row = self.repo.read(scope, "document", document_id)
        require(row is not None and not row["value"].get("deleted"), "DOCUMENT_NOT_FOUND")
        value = {**row["value"], "id": document_id, "version": row["version"]}
        require(not active or not value.get("superseded"), "DOCUMENT_SUPERSEDED")
        require(not active or not value.get("archived"), "DOCUMENT_ARCHIVED")
        return value

    def artifact(self, scope, doc):
        row = self.repo.read(scope, "artifact", doc.get("activeArtifact", ""))
        require(row is not None and row["value"].get("documentId") == doc["id"] and row["value"].get("contentRevision") == doc.get("contentRevision"), "ARTIFACT_NOT_FOUND")
        return row["value"]

    @staticmethod
    def reviewed(doc):
        review = doc.get('knowledgeReview')
        return not review or review.get('confirmedRevision') == doc.get('contentRevision')

    @staticmethod
    def has_body(sources):
        return any(source.get('blockType') != 'heading'
                   and str(source.get('quote') or source.get('text') or '').strip()
                   for source in sources)

    def confirm_review(self, scope, document_id, version):
        with self.p.db.transaction():
            doc = self.document(scope, document_id, active=True)
            require(doc['version'] == version, 'VERSION_CONFLICT')
            require(bool(doc.get('chunks')) and (not doc.get('personalLibraryUpload')
                    or self.has_body(doc['chunks'])), 'NO_SOURCES')
            saved = self.repo.put(scope, 'document', document_id, {**doc, 'status': '已确认，可检索', 'knowledgeReview': {
                'confirmedRevision': doc['contentRevision'], 'confirmedAt': utc_now(), 'confirmedBy': scope.user_id}}, version)
            result={'documentId': document_id, 'version': saved['version'], 'contentRevision': doc['contentRevision']}
            if self.on_publish:self.on_publish(scope,result)
            return result

    def submit(self, scope, job_type, document_id, key, *, expected_version=None, pages=None):
        self.repo.require_course(scope)
        identifier(key)
        identifier(document_id)
        prior = self.p.db.one("SELECT id,input FROM jobs WHERE user_id=? AND course_id=? AND type=? AND idempotency_key=?", (scope.user_id, scope.course_id, job_type, key))
        if prior:
            import json
            original = json.loads(prior["input"])
            require(original.get("documentId") == document_id and (expected_version is None or expected_version == original.get("expectedVersion"))
                    and original.get('pages') == pages, "IDEMPOTENCY_CONFLICT")
            return self.p.jobs.get(prior["id"], scope.user_id)
        doc = self.document(scope, document_id, active=True)
        require(expected_version is None or doc["version"] == expected_version, "VERSION_CONFLICT")
        resource = "cpu" if job_type == "rag-parse" else "api"
        require(job_type in ("rag-parse", "rag-ocr", "rag-index"), "JOB_TYPE_UNAVAILABLE")
        if job_type == "rag-ocr":
            require(self.ocr is not None and self.ocr.settings.key, "OCR_UNAVAILABLE")
            require(doc['kind'] == 'pdf', 'OCR_PDF_REQUIRED')
        if pages is not None:
            require(job_type == 'rag-ocr' and isinstance(pages, list) and 0 < len(pages) <= 64
                    and all(type(page) is int for page in pages) and len(pages) == len(set(pages)), 'INVALID_OCR_PAGES')
            pending = {page['number'] for page in self.artifact(scope, doc)['pages'] if page['needsOcr']}
            require(set(pages) <= pending, 'INVALID_OCR_PAGES')
        if job_type == "rag-index":
            require(self.reviewed(doc), 'KNOWLEDGE_REVIEW_REQUIRED')
            require(self.embedding is not None and self.embedding.settings.key, "EMBEDDING_UNAVAILABLE")
        provider = self.embedding if job_type == "rag-index" else self.ocr if job_type == "rag-ocr" else None
        return self.p.jobs.submit(scope.user_id, {"type": job_type, "courseId": scope.course_id, "resource": resource,
                                                "maxAttempts": 1 if resource == "api" else 3, "idempotencyKey": identifier(key),
                                                "input": {"documentId": document_id, "expectedVersion": doc["version"], "jobKey": key,
                                                          **({'pages': pages} if pages is not None else {}),
                                                          **({"providerIdentity": provider.identity} if provider else {})}})

    def upload(self, scope, buffer, name, key, *, previous_document_id=None, tags=None):
        self.repo.require_course(scope)
        identifier(key)
        require(isinstance(name, str) and 0 < len(name.strip()) <= 200, "INVALID_FILE_NAME")
        kind = name.rsplit(".", 1)[-1].lower()
        require(kind in KINDS, "UNSUPPORTED_FILE_TYPE")
        require(isinstance(buffer, bytes) and 0 < len(buffer) <= document_limit(kind), 'FILE_TOO_LARGE')
        require(kind not in ("txt", "md") or len(buffer) <= 1_048_576, "FILE_TOO_LARGE")
        require(tags is None or isinstance(tags, list) and len(tags) <= 30 and all(isinstance(t, str) and 0 < len(t) <= 100 for t in tags), "INVALID_TAGS")
        request_hash = digest({"file": hashlib.sha256(buffer).hexdigest(), "name": name, "previous": previous_document_id, "tags": tags})
        prior = self.p.db.one("SELECT id,input FROM jobs WHERE user_id=? AND course_id=? AND type='rag-parse' AND idempotency_key=?", (scope.user_id, scope.course_id, key))
        if prior:
            import json
            doc = self.document(scope, json.loads(prior["input"])["documentId"])
            require(doc.get("uploadHash") == request_hash, "IDEMPOTENCY_CONFLICT")
            return self.p.jobs.get(prior["id"], scope.user_id)
        file = self.p.files.put(buffer)
        with self.p.db.transaction():
            previous = self.document(scope, previous_document_id, active=True) if previous_document_id else None
            document_id = "doc-"+str(uuid4())
            self.repo.put(scope, "document", document_id, {"id": document_id, "name": name, "kind": kind,
                          "fileHash": file["hash"], "size": file["size"], "originalAvailable": True, "remote": True,
                          "status": "等待解析", "tags": tags or [], "chunks": [], "contentRevision": 0, "uploadHash": request_hash,
                          "previousDocumentId": previous_document_id, "previousVersion": previous["version"] if previous else None}, 0)
            return self.submit(scope, "rag-parse", document_id, key)

    def _job_doc(self, scope, args, job_type, *, paid=False):
        allowed = {"documentId", "expectedVersion", "jobKey", "providerIdentity"} | ({'pages'} if job_type == 'rag-ocr' else set())
        require(isinstance(args, dict) and not set(args)-allowed, "INVALID_JOB")
        # Public generic queue cannot accidentally run paid work as a retryable CPU job.
        row = self.p.db.one("SELECT resource,max_attempts,status FROM jobs WHERE user_id=? AND course_id=? AND type=? AND idempotency_key=?", (scope.user_id, scope.course_id, job_type, args.get("jobKey")))
        require(row is not None and row["status"] == "running" and (not paid or row["resource"] == "api" and row["max_attempts"] == 1), "NOT_SENT")
        if paid:
            provider = self.embedding if job_type == "rag-index" else self.ocr
            require(provider is not None and args.get("providerIdentity") == provider.identity, "NOT_SENT")
        doc = self.document(scope, args.get("documentId"), active=True)
        require(doc["version"] == args.get("expectedVersion"), "VERSION_CONFLICT")
        return doc

    def _publish(self, scope, doc, parsed, *, correction=None):
        """Must be called synchronously within the leased commit or a transaction."""
        current = self.document(scope, doc["id"], active=True)
        require(current["version"] == doc["version"], "VERSION_CONFLICT")
        if doc.get('pageSelection') and not parsed.get('pageSelection'):
            old = self.artifact(scope, doc)
            if [p['number'] for p in parsed['pages']] == doc['pageSelection']['pages']:
                # Text corrections/OCR keep the chapter boundary and original page map.
                parsed = {**parsed, 'pageSelection': doc['pageSelection'], 'originalPages': old['originalPages']}
        revision = doc.get("contentRevision", 0)+1
        sources = structured_chunks(parsed, {**doc, "contentRevision": revision})
        artifact_id = "rag-"+digest({"document": doc["id"], "revision": revision, "text": parsed["textHash"]})[:40]
        artifact = {**parsed, "documentId": doc["id"], "contentRevision": revision, "createdAt": utc_now(), "correction": correction}
        self.repo.put(scope, "artifact", artifact_id, artifact, 0)
        for source in self.repo.all(scope, "source"):
            if source.get("documentId") == doc["id"]:
                self.repo.put(scope, "source", source["id"], source, source["version"], deleted=True)
        for source in sources:
            self.repo.put(scope, "source", source["id"], source, 0)
        # Supersede the old document only after the replacement has usable evidence.
        previous_id = doc.get("previousDocumentId")
        if previous_id and sources and not parsed["warnings"]:
            previous = self.document(scope, previous_id)
            if previous.get("replacementDocumentId") == doc["id"]:
                previous = None
        else:
            previous = None
        if previous:
            require(previous["version"] == doc.get("previousVersion"), "VERSION_CONFLICT")
            self.repo.put(scope, "document", previous_id, {**previous, "superseded": True, "replacementDocumentId": doc["id"]}, previous["version"])
            self._retire(scope, previous_id)
        updated = {**doc, "contentRevision": revision, "activeArtifact": artifact_id, "chunks": sources,
                   "embeddingIdentity": None, "indexStatus": "not_indexed", "parserVersion": parsed["parserVersion"],
                   "quality": {"warnings": parsed["warnings"], "pages": parsed["pages"], "empty": parsed["empty"]},
                   "status": "需要OCR或原图核对" if parsed["warnings"] or not sources else "已解析，可检索",
                   "meta": f"{len(sources)}个原文片段"}
        if parsed.get('preparation'):
            updated['ocrPreparation'] = parsed['preparation']
        if parsed.get('pageSelection'):
            updated['pageSelection'] = parsed['pageSelection']
        else:
            updated.pop('pageSelection', None)
        if doc.get('knowledgeReview'):
            clean_initial_import = (doc.get('personalAutoConfirm') is True and revision == 1
                                    and correction is None and self.has_body(sources) and not parsed['empty']
                                    and not parsed['warnings'] and not any(page.get('needsOcr') for page in parsed['pages']))
            if clean_initial_import:
                updated['status'] = '已确认，可检索'
                updated['knowledgeReview'] = {'confirmedRevision': revision, 'confirmedAt': utc_now(),
                                              'confirmedBy': scope.user_id}
            else:
                updated['status'] = '待人工校正与确认'
        saved = self.repo.put(scope, "document", doc["id"], updated, doc["version"])
        self._prune_vectors(scope)
        auto_index_enabled = __import__("os").environ.get("XUEYA_AUTO_INDEX_UPLOAD", "1").strip() != "0"
        if (auto_index_enabled and doc.get('knowledgeReview') and updated.get('status') == '已确认，可检索'
                and self.embedding is not None and getattr(self.embedding.settings, 'key', '')):
            try:
                self.submit(scope, "rag-index", doc["id"], f"auto-index-{doc['id']}-r{revision}",
                            expected_version=saved["version"])
            except Exception:
                pass
        result = {"documentId": doc["id"], "version": saved["version"], "contentRevision": revision, "sourceCount": len(sources), "warnings": parsed["warnings"]}
        if self.on_publish:
            self.on_publish(scope, result)
        return result

    async def parse_job(self, scope, args, *, progress, checkpoint, commit):
        doc = self._job_doc(scope, args, "rag-parse")
        progress({"percent": 10, "label": "提取结构与真实位置"})
        parsed = await parse_artifact(self.p.files.read(doc["fileHash"]), doc["kind"])
        checkpoint({"documentId": doc["id"], "stage": "parsed"})
        result = commit(lambda: self._publish(scope, doc, parsed))
        progress({"percent": 100, "label": "资料版本已保存"})
        return result

    async def ocr_job(self, scope, args, *, progress, checkpoint, commit):
        doc = self._job_doc(scope, args, "rag-ocr", paid=True)
        require(self.ocr is not None and doc["kind"] == "pdf", "NOT_SENT")
        old = self.artifact(scope, doc)
        pending = [page["number"] for page in old["pages"] if page["needsOcr"]]
        pages = args.get('pages', pending)
        require(isinstance(pages, list) and all(type(p) is int for p in pages) and len(pages) == len(set(pages))
                and set(pages) <= set(pending), 'INVALID_OCR_PAGES')
        require(0 < len(pages) <= 64, "OCR_PAGE_LIMIT")
        progress({"percent": 10, "label": "正在调用OCR API"})
        with borrowed_api_permit(self.p):
            recognized = await self.ocr.recognize(scope, self.p.files.read(doc["fileHash"]), pages)
        rebuilt = []
        for page in old["pages"]:
            number = page["number"]
            replacement = recognized.get(number)
            part = replacement["text"] if replacement else old["text"][page["start"]:page["end"]]
            blocks = (text_blocks(part, number, markdown=True, method=replacement['method']) if replacement else
                      [{**b, 'start': b['start']-page['start'], 'end': b['end']-page['start']} for b in old['blocks'] if b['page'] == number])
            rebuilt.append({**page, "text": part, "method": replacement["method"] if replacement else page["method"],
                            "needsOcr": not part.strip() or quality(part) < .85 if replacement else page["needsOcr"],
                            **({"images": replacement.get("images", []), "ocrDimensions": replacement.get("dimensions", {}), "rawResultHash": replacement.get("rawResultHash")} if replacement else {}),
                            "blocks": blocks})
        parsed = assemble(rebuilt, doc["kind"], doc["fileHash"])
        checkpoint({"documentId": doc["id"], "stage": "ocr-returned"})
        return commit(lambda: self._publish(scope, doc, parsed))

    def correct(self, scope, document_id, expected_version, block_id, replacement, reason):
        require(isinstance(replacement, str) and len(replacement) <= 100_000 and isinstance(reason, str) and 0 < len(reason) <= 1000, "INVALID_CORRECTION")
        with self.p.db.transaction():
            doc = self.document(scope, document_id, active=True)
            require(doc["version"] == expected_version, "VERSION_CONFLICT")
            old = self.artifact(scope, doc)
            block = next((b for b in old["blocks"] if b["id"] == block_id), None)
            require(block is not None, "BLOCK_NOT_FOUND")
            pages = []
            for page in old["pages"]:
                part = old["text"][page["start"]:page["end"]]
                if page["number"] == block["page"]:
                    start, end = block["start"]-page["start"], block["end"]-page["start"]
                    part = part[:start]+replacement+part[end:]
                pages.append({**page, "text": part, "method": "human-revision" if page["number"] == block["page"] else page["method"],
                              "blocks": text_blocks(part, page["number"], markdown=True, method="human-revision" if page["number"] == block["page"] else page["method"])})
            return self._publish(scope, doc, assemble(pages, doc["kind"], doc["fileHash"]), correction={"baseArtifactId": doc["activeArtifact"], "blockId": block_id, "before": block["text"], "after": replacement, "reason": reason})

    def sources(self, scope, *, document_ids=None, section=None):
        self.repo.require_course(scope, archived=True)
        require(document_ids is None or isinstance(document_ids, list) and len(document_ids) <= 100 and all(isinstance(d, str) for d in document_ids), "INVALID_FILTER")
        require(section is None or isinstance(section, str) and len(section) <= 200, "INVALID_FILTER")
        documents = {d["id"]: d for d in self.repo.all(scope, "document") if not d.get("deleted") and not d.get("superseded") and not d.get("archived") and self.reviewed(d)}
        result, artifacts = [], {}
        for source in self.repo.all(scope, "source"):
            doc = documents.get(source.get("documentId"))
            if doc is None or document_ids is not None and doc["id"] not in document_ids:
                continue
            if source.get("documentRevision") != doc.get("contentRevision") or not doc.get("activeArtifact"):
                continue
            if section is not None and section not in source.get("sectionPath", []):
                continue
            try:
                if doc["id"] not in artifacts:
                    artifacts[doc["id"]] = self.artifact(scope, doc)
                self._check_source(source, doc, artifacts[doc["id"]])
            except AppError:
                continue
            result.append(source)
        return result

    def read(self, scope, source_id):
        identifier(source_id)
        row = self.repo.read(scope, "source", source_id)
        require(row is not None, "SOURCE_NOT_FOUND")
        source = {**row["value"], "id": source_id, "version": row["version"]}
        doc = self.document(scope, source.get("documentId"), active=True)
        require(self.reviewed(doc), 'KNOWLEDGE_REVIEW_REQUIRED')
        require(source.get("documentRevision") == doc.get("contentRevision"), "SOURCE_VERSION_CONFLICT")
        artifact = self.artifact(scope, doc)
        self._check_source(source, doc, artifact)
        return source

    @staticmethod
    def _check_source(source, doc, artifact):
        require(type(source.get("start")) is int and type(source.get("end")) is int and isinstance(source.get("quote"), str), "SOURCE_CONTENT_MISMATCH")
        block = next((b for b in artifact["blocks"] if b["id"] == source.get("blockId")), None)
        require(block is not None and source.get("page") == block["page"] and block["start"] <= source.get("start", -1) < source.get("end", -1) <= block["end"], "SOURCE_CONTENT_MISMATCH")
        token = f"{doc['id']}:{doc['contentRevision']}:{artifact['textHash']}:{source['start']}:{source['end']}"
        require(source["id"] == "chunk-"+hashlib.sha256(token.encode()).hexdigest()[:40], "SOURCE_CONTENT_MISMATCH")
        require(artifact["text"][source["start"]:source["end"]] == source["quote"] and source.get("fileHash") == doc["fileHash"] and source.get("textHash") == artifact["textHash"], "SOURCE_CONTENT_MISMATCH")

    def validate(self, scope, citation):
        require(isinstance(citation, dict), "INVALID_CITATION")
        source = self.read(scope, citation.get("id"))
        for key in ("documentId", "documentRevision", "version"):
            require(key in citation and citation[key] == source.get(key), "INVALID_CITATION")
        # Legacy raw citations carry every integrity field; projected public
        # citations omit internal hashes/spans, so only supplied fields are
        # compared and the quote itself must match the stored source exactly.
        for key in ("fileHash", "textHash", "page", "blockId"):
            if key in citation:
                require(citation[key] == source.get(key), "INVALID_CITATION")
        start, end, quote = citation.get("start"), citation.get("end"), citation.get("quote")
        if start is None and end is None:
            require(isinstance(quote, str) and quote == source["quote"], "INVALID_CITATION")
        else:
            require(type(start) is int and type(end) is int and source["start"] <= start < end <= source["end"] and isinstance(quote, str) and len(quote) == end-start and source["quote"][start-source["start"]:end-source["start"]] == quote, "INVALID_CITATION")
        return True

    @staticmethod
    def _cache_id(identity, text):
        return "vec-"+digest({"identity": identity, "text": text})[:56]

    def index_plan(self, scope, document_id):
        doc = self.document(scope, document_id, active=True)
        require(self.embedding is not None, 'EMBEDDING_UNAVAILABLE')
        identity = self.embedding.identity
        sources = self.sources(scope, document_ids=[document_id])
        unique = {self._cache_id(identity, s['quote']): s['quote'] for s in sources}
        cached = 0
        for key, text in unique.items():
            row = self.repo.read(scope, 'vector', key)
            if not row or row['value'].get('identity') != identity or row['value'].get('textHash') != digest(text):
                continue
            try:
                normalize(row['value'].get('values'), identity['dimension'])
                cached += 1
            except AppError:
                pass
        return {'documentId': document_id, 'version': doc['version'], 'model': identity['model'],
                'sourceCount': len(sources), 'cachedVectors': cached, 'missingVectors': len(unique)-cached,
                'requiresExternal': cached < len(unique)}

    async def index_job(self, scope, args, *, progress, checkpoint, commit):
        doc = self._job_doc(scope, args, "rag-index", paid=True)
        require(self.embedding is not None, "NOT_SENT")
        identity = self.embedding.identity
        sources = self.sources(scope, document_ids=[doc["id"]])
        require(bool(sources), "NO_SOURCES")
        require(all(len(s["quote"].encode()) <= 24_000 for s in sources), "EMBEDDING_BLOCK_TOO_LARGE")
        unique = {self._cache_id(identity, s["quote"]): s["quote"] for s in sources}
        def cached(key, text):
            row = self.repo.read(scope, "vector", key)
            if not row or row["value"].get("identity") != identity or row["value"].get("textHash") != digest(text):
                return False
            try:
                normalize(row["value"].get("values"), identity["dimension"])
                return True
            except AppError:
                return False
        missing = [(key, text) for key, text in unique.items() if not cached(key, text)]
        for offset in range(0, len(missing), 16):
            batch = missing[offset:offset+16]
            with borrowed_api_permit(self.p):
                vectors = await self.embedding.embed(scope, [text for _, text in batch])
            def save_batch():
                current = self.document(scope, doc["id"], active=True)
                require(current["version"] == doc["version"], "VERSION_CONFLICT")
                for (key, text), vector in zip(batch, vectors):
                    old = self.repo.read(scope, "vector", key, include_deleted=True)
                    self.repo.put(scope, "vector", key, {"identity": identity, "textHash": digest(text), "values": vector}, old["version"] if old else 0)
            commit(save_batch)
            checkpoint({"documentId": doc["id"], "model": identity.get("model") if isinstance(identity, dict) else identity,
                        "revision": identity.get("revision") if isinstance(identity, dict) else None,
                        "dimension": identity.get("dimension") if isinstance(identity, dict) else None,
                        "completed": min(offset+16, len(missing))})
            progress({"percent": int(90*min(offset+16, len(missing))/max(1, len(missing))), "label": "向量批次已缓存"})
        def promote():
            current = self.document(scope, doc["id"], active=True)
            require(current["version"] == doc["version"], "VERSION_CONFLICT")
            saved = self.repo.put(scope, "document", doc["id"], {**current, "embeddingIdentity": identity, "indexStatus": "ready"}, doc["version"])
            self._prune_vectors(scope)
            return {"documentId": doc["id"], "version": saved["version"], "vectorCount": len(sources), "computed": len(missing), "cached": len(unique)-len(missing)}
        return commit(promote)

    def configure_optimization(self, *, snapshot_cache=False, parallel_retrieval=False):
        """Opt-in switches (default off). Additive so existing callers are unchanged."""
        if snapshot_cache and self._snapshot_cache is None:
            from .corpus_cache import CorpusSnapshotCache
            self._snapshot_cache = CorpusSnapshotCache(self)
        if not snapshot_cache:
            self._snapshot_cache = None
        self._parallel_retrieval = bool(parallel_retrieval)

    def snapshot_stats(self):
        cache = getattr(self, "_snapshot_cache", None)
        return cache.stats() if cache is not None else {"enabled": False}

    def schedule_warm(self, scope):
        cache = getattr(self, "_snapshot_cache", None)
        if cache is None:
            return None
        return cache.schedule_warm(scope, self.embedding)

    async def _query_vector(self, scope, rewritten, shared_vectors):
        """Reuse only an identical query in the current authorized search."""
        key = (digest(self.embedding.identity, canonical=True), rewritten)
        if shared_vectors is not None and key in shared_vectors:
            require(shared_vectors[key] is not None, "VECTOR_API_UNAVAILABLE")
            return shared_vectors[key]
        timing = current_timing.get()
        if timing is not None:
            timing.embedding_calls += 1
        started = time.perf_counter()
        try:
            vector = (await self.embedding.embed(scope, [rewritten], query=True))[0]
        except (AppError, httpx.HTTPError, TimeoutError, ValueError):
            if shared_vectors is not None:
                shared_vectors[key] = None  # no automatic billable retry for another scope
            raise
        finally:
            _retrieval_elapsed(timing, "ragEmbedding", started)
        if shared_vectors is not None:
            shared_vectors[key] = vector
        return vector

    async def _search_cached(self, scope, query, *, history=(), new_topic=False, document_ids=None, section=None, mode="hybrid", budget=2000, limit=6, _attempt=0, shared_vectors=None):
        require(mode in ("lexical", "vector", "hybrid", "rerank"), "INVALID_SEARCH_MODE")
        require(type(budget) is int and 32 <= budget <= 16000 and type(limit) is int and 1 <= limit <= 20, "INVALID_BUDGET")
        require(document_ids is None or isinstance(document_ids, list) and len(document_ids) <= 100 and all(isinstance(d, str) for d in document_ids), "INVALID_FILTER")
        require(section is None or isinstance(section, str) and len(section) <= 200, "INVALID_FILTER")
        started = time.perf_counter()
        rewritten = rewrite_query(query, history, new_topic=new_topic)
        timing = current_timing.get()
        snap = await self._snapshot_cache.get_or_build_async(scope, self.embedding if mode != "lexical" else None)
        _retrieval_elapsed(timing, "ragSnapshot", started)
        if snap is None:
            if _attempt < 1:
                return await self._search_cached(scope, query, history=history, new_topic=new_topic,
                                                 document_ids=document_ids, section=section, mode=mode,
                                                 budget=budget, limit=limit, _attempt=_attempt + 1,
                                                 shared_vectors=shared_vectors)
            return await self._search_uncached(scope, query, history=history, new_topic=new_topic,
                                                document_ids=document_ids, section=section, mode=mode,
                                                budget=budget, limit=limit, shared_vectors=shared_vectors)
        sources = snap.sources
        if document_ids is not None:
            selected = set(document_ids)
            sources = [s for s in sources if s.get("documentId") in selected]
        if section is not None:
            sources = [s for s in sources if section in s.get("sectionPath", [])]
        warnings, vector_rank = [], []
        lexical_rank = []
        term_df, query_terms = {}, set()
        lexical_done = False
        if mode != "lexical" and self.embedding:
            if snap.vector_error:
                warnings.append("VECTOR_API_UNAVAILABLE")
            else:
                allowed = {s["id"] for s in sources}
                eligible = [(v, s) for v, s in snap.eligible if s["id"] in allowed]
                if eligible:
                    async def run_embedding():
                        nonlocal vector_rank
                        try:
                            vector = await self._query_vector(scope, rewritten, shared_vectors)
                            vector_rank = await _timed_search(timing, "ragVector", exact, vector, eligible)
                        except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                            warnings.append("VECTOR_API_UNAVAILABLE")

                    if self._parallel_retrieval:
                        (lexical_rank, term_df, query_terms), _ = await asyncio.gather(
                            _timed_search(timing, "ragLexical", lexical, rewritten, sources,
                                          limit=24, return_meta=True),
                            run_embedding())
                        lexical_done = True
                    else:
                        lexical_rank, term_df, query_terms = await _timed_search(timing, "ragLexical", lexical, rewritten, sources, return_meta=True)
                        lexical_done = True
                        await run_embedding()
                else:
                    warnings.append("VECTOR_INDEX_UNAVAILABLE")
        elif mode != "lexical":
            warnings.append("EMBEDDING_UNAVAILABLE")
        if not lexical_done:
            lexical_rank, term_df, query_terms = await _timed_search(timing, "ragLexical", lexical, rewritten, sources, return_meta=True)
        ranked = lexical_rank if mode == "lexical" else vector_rank if mode == "vector" and vector_rank else fuse(lexical_rank, vector_rank)
        if mode == "hybrid":
            ranked = preserve_definitions(rewritten, ranked, lexical_rank)
        if mode == "rerank":
            if self.rerank and ranked:
                try:
                    candidates = [source for _, source in ranked[:24]]
                    if sum(len(s["quote"].encode()) for s in candidates) <= 96_000:
                        rerank_started = time.perf_counter()
                        try:
                            ranked = await self.rerank.rerank(scope, rewritten, candidates)
                        finally:
                            _retrieval_elapsed(timing, "ragRerank", rerank_started)
                    else:
                        warnings.append("RERANK_BUDGET_EXCEEDED")
                except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                    warnings.append("RERANK_API_UNAVAILABLE")
            else:
                warnings.append("RERANK_UNAVAILABLE")
        ranked = self._filter_relevant(ranked, vector_rank, sources, query_terms, term_df, warnings)
        ranked = preserve_sections(rewritten, ranked, sources)
        if not self._snapshot_cache.is_current(scope, snap):
            if _attempt < 1:
                return await self._search_cached(scope, query, history=history, new_topic=new_topic,
                                                 document_ids=document_ids, section=section, mode=mode,
                                                 budget=budget, limit=limit, _attempt=_attempt + 1,
                                                 shared_vectors=shared_vectors)
            return await self._search_uncached(scope, query, history=history, new_topic=new_topic,
                                                document_ids=document_ids, section=section, mode=mode,
                                                budget=budget, limit=limit, shared_vectors=shared_vectors)
        live = [(score, source) for score, source in ranked]
        evidence, used = compress(rewritten, live, budget=budget, limit=limit)
        opposing = conflicts(evidence)
        return {"schemaVersion": "rag-1", "scope": scope.wire(), "query": query, "rewrittenQuery": rewritten,
                "sources": evidence, "status": "conflict" if opposing else "evidence_found" if evidence else "insufficient",
                "conflicts": opposing, "warnings": warnings, "budget": {"unit": "utf8Bytes", "limit": budget, "used": used},
                "elapsedMs": round((time.perf_counter()-started)*1000, 3),
                "supportChecked": False, "note": "摘录与位置已核对；论断支持度由生成模块和人工验收核对。"}

    async def search(self, scope, query, *, history=(), new_topic=False, document_ids=None, section=None, mode="hybrid", budget=2000, limit=6, shared_vectors=None):
        if shared_vectors is None:
            shared_vectors = {}
        if getattr(self, "_snapshot_cache", None) is not None:
            return await self._search_cached(scope, query, history=history, new_topic=new_topic,
                                             document_ids=document_ids, section=section, mode=mode,
                                             budget=budget, limit=limit, shared_vectors=shared_vectors)
        return await self._search_uncached(scope, query, history=history, new_topic=new_topic,
                                           document_ids=document_ids, section=section, mode=mode,
                                           budget=budget, limit=limit, shared_vectors=shared_vectors)

    def _filter_relevant(self, ranked, vector_rank, sources, query_terms, term_df, warnings):
        if not ranked or not query_terms:
            return ranked
        vector_ids = {source["id"] for _, source in vector_rank}
        kept = [(score, source) for score, source in ranked
                if source["id"] in vector_ids or relevant_lexical(source, query_terms, term_df, len(sources))]
        if len(kept) < len(ranked) and "LOW_RELEVANCE_FILTERED" not in warnings:
            warnings.append("LOW_RELEVANCE_FILTERED")
        return kept

    async def _search_uncached(self, scope, query, *, history=(), new_topic=False, document_ids=None, section=None, mode="hybrid", budget=2000, limit=6, shared_vectors=None):
        require(mode in ("lexical", "vector", "hybrid", "rerank"), "INVALID_SEARCH_MODE")
        require(type(budget) is int and 32 <= budget <= 16000 and type(limit) is int and 1 <= limit <= 20, "INVALID_BUDGET")
        started = time.perf_counter()
        rewritten = rewrite_query(query, history, new_topic=new_topic)
        sources = self.sources(scope, document_ids=document_ids, section=section)
        warnings, vector_rank = [], []
        lexical_rank, term_df, query_terms = lexical(rewritten, sources, return_meta=True)
        if mode != "lexical" and self.embedding:
            try:
                identity = self.embedding.identity
                eligible = []
                docs = {d["id"]: d for d in self.repo.all(scope, "document")}
                for source in sources:
                    if docs[source["documentId"]].get("embeddingIdentity") != identity:
                        continue
                    row = self.repo.read(scope, "vector", self._cache_id(identity, source["quote"]))
                    if row and row["value"].get("identity") == identity and row["value"].get("textHash") == digest(source["quote"]):
                        eligible.append((normalize(row["value"].get("values"), identity["dimension"]), source))
                if eligible:
                    vector = await self._query_vector(scope, rewritten, shared_vectors)
                    vector_rank = exact(vector, eligible)
                else:
                    warnings.append("VECTOR_INDEX_UNAVAILABLE")
            except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                warnings.append("VECTOR_API_UNAVAILABLE")
        elif mode != "lexical":
            warnings.append("EMBEDDING_UNAVAILABLE")
        ranked = lexical_rank if mode == "lexical" else vector_rank if mode == "vector" and vector_rank else fuse(lexical_rank, vector_rank)
        if mode == 'hybrid':
            ranked = preserve_definitions(rewritten, ranked, lexical_rank)
        if mode == "rerank":
            if self.rerank and ranked:
                try:
                    candidates = [source for _, source in ranked[:24]]
                    if sum(len(s["quote"].encode()) for s in candidates) <= 96_000:
                        ranked = await self.rerank.rerank(scope, rewritten, candidates)
                    else:
                        warnings.append("RERANK_BUDGET_EXCEEDED")
                except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                    warnings.append("RERANK_API_UNAVAILABLE")
            else:
                warnings.append("RERANK_UNAVAILABLE")
        ranked = self._filter_relevant(ranked, vector_rank, sources, query_terms, term_df, warnings)
        # Re-read after awaits: deletion/revision changes during an API call cannot resurrect sources.
        ranked = preserve_sections(rewritten, ranked, sources)
        live = []
        for score, source in ranked:
            try:
                actual = self.read(scope, source["id"])
                if actual["version"] == source["version"]:
                    live.append((score, actual))
            except AppError:
                continue
        evidence, used = compress(rewritten, live, budget=budget, limit=limit)
        opposing = conflicts(evidence)
        return {"schemaVersion": "rag-1", "scope": scope.wire(), "query": query, "rewrittenQuery": rewritten,
                "sources": evidence, "status": "conflict" if opposing else "evidence_found" if evidence else "insufficient",
                "conflicts": opposing, "warnings": warnings, "budget": {"unit": "utf8Bytes", "limit": budget, "used": used},
                "elapsedMs": round((time.perf_counter()-started)*1000, 3),
                "supportChecked": False, "note": "摘录与位置已核对；论断支持度由生成模块和人工验收核对。"}

    def _retire(self, scope, document_id):
        for kind in ("source", "artifact"):
            for entity in self.repo.all(scope, kind):
                if entity.get("documentId") == document_id:
                    self.repo.put(scope, kind, entity["id"], entity, entity["version"], deleted=True)

    def _prune_vectors(self, scope):
        sources = self.sources(scope)
        # Keep partial batches reusable across explicit retries/model migration.
        allowed = {}
        identities = {digest(d["embeddingIdentity"]) for d in self.repo.all(scope, "document") if d.get("embeddingIdentity") and not d.get("superseded") and not d.get("deleted")}
        if self.embedding:
            identities.add(digest(self.embedding.identity))
        for vector in self.repo.all(scope, "vector"):
            if not vector["id"].startswith("vec-"):
                continue
            identity = vector.get("identity")
            model_key = digest(identity)
            if model_key not in allowed:
                allowed[model_key] = {self._cache_id(identity, s["quote"]) for s in sources}
            if model_key not in identities or vector["id"] not in allowed[model_key]:
                self.repo.put(scope, "vector", vector["id"], vector, vector["version"], deleted=True)

    def remove(self, scope, document_id, expected_version):
        with self.p.db.transaction():
            doc = self.document(scope, document_id)
            require(doc["version"] == expected_version, "VERSION_CONFLICT")
            self.repo.put(scope, "document", document_id, {**doc, "deleted": True, "indexStatus": "deleted", "embeddingIdentity": None, "chunks": []}, expected_version, deleted=True)
            self._retire(scope, document_id)
            self._prune_vectors(scope)
            import json
            for row in self.p.db.all("SELECT id,input FROM jobs WHERE user_id=? AND course_id=? AND status IN ('queued','running') AND type IN ('rag-parse','rag-index','rag-ocr','rag-visual-apply','rag-prepared-pdf')", (scope.user_id, scope.course_id)):
                if json.loads(row['input']).get('documentId') == document_id:
                    self.p.jobs.cancel(row['id'], scope.user_id)
        return {"removed": True, "retainedForRecovery": True}

    def export(self, scope, document_id):
        doc = self.document(scope, document_id, active=True)
        return {"documentId": doc["id"], "name": doc["name"], "contentRevision": doc["contentRevision"],
                "fileHash": doc["fileHash"], "document": doc, "artifact": copy.deepcopy(self.artifact(scope, doc))}

    def context(self, scope, source_id):
        source = self.read(scope, source_id)
        doc = self.document(scope, source["documentId"], active=True)
        artifact = self.artifact(scope, doc)
        block = next(b for b in artifact["blocks"] if b["id"] == source["blockId"])
        return {"source": source, "parent": block, "original": {"documentId": doc["id"], "fileHash": doc["fileHash"], "page": source["page"]}}
