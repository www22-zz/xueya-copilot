"""Authorized personal-library selection around the existing per-scope RAG service."""
from __future__ import annotations

import json
import time

from .common import AppError, Scope, identifier, require
from .personal_libraries import PersonalLibraries
from .rag_scope_adapter import ScopeAdapter
from .rag_search import TERMS, compress, conflicts, content_query_terms, rewrite_query, source_order, terms


def normalize_library_scope(value):
    require(isinstance(value, dict), "INVALID_LIBRARY_SCOPE")
    mode = value.get("mode")
    if mode == "auto":
        require(set(value) == {"mode"}, "INVALID_LIBRARY_SCOPE")
        return value
    if mode == "libraries":
        ids = value.get("libraryIds")
        require(set(value) == {"mode", "libraryIds"} and isinstance(ids, list) and 0 < len(ids) <= 12,
                "INVALID_LIBRARY_SCOPE")
        return {"mode": mode, "libraryIds": list(dict.fromkeys(identifier(key) for key in ids))}
    if mode == "files":
        files = value.get("files")
        require(set(value) == {"mode", "files"} and isinstance(files, list) and 0 < len(files) <= 100,
                "INVALID_LIBRARY_SCOPE")
        result = []
        for item in files:
            require(isinstance(item, dict) and set(item) == {"libraryId", "documentId"}, "INVALID_LIBRARY_SCOPE")
            result.append({"libraryId": identifier(item["libraryId"]), "documentId": identifier(item["documentId"])})
        require(len({item["libraryId"] for item in result}) <= 12, "INVALID_LIBRARY_SCOPE")
        return {"mode": mode, "files": result}
    raise AppError("INVALID_LIBRARY_SCOPE")


class PersonalLibrarySearch:
    def __init__(self, platform, owner):
        self.platform = platform
        self.owner = owner
        self.catalog = PersonalLibraries(platform)
        self.adapter = ScopeAdapter(platform, owner)

    def _eligible(self, document):
        return not any(document.get(flag) for flag in ("archived", "deleted", "superseded"))

    def resolve(self, selection):
        """Validate every explicit library and requested file before searching any."""
        if selection["mode"] == "auto":
            return {}
        wanted = {key: None for key in selection.get("libraryIds", ())}
        for item in selection.get("files", ()):
            wanted.setdefault(item["libraryId"], set()).add(item["documentId"])
        groups = {}
        for library_id, selected in wanted.items():
            library = self.catalog.resolve(self.owner, library_id, count=False)
            scope = Scope(user_id=self.owner, course_id=library["courseId"])
            self.platform.repo.require_course(scope)
            if selected is None:
                groups[library_id] = (library, None)
                continue
            for document_id in selected:
                record = self.platform.repo.read(scope, "document", document_id)
                require(record is not None and self._eligible(record["value"]), "DOCUMENT_NOT_FOUND")
            groups[library_id] = (library, sorted(selected))
        return groups

    def _auto_candidates(self, current, query):
        libraries = [item for item in self.catalog.list(self.owner, count=False)
                     if item["courseId"] != current]
        if not libraries:
            return {}
        qterms = content_query_terms(query)
        keys = []
        for key in sorted(qterms, key=lambda value: (-len(value), value)):
            if key.startswith("term:"):
                label = key.removeprefix("term:")
                keys.extend((label, *TERMS.get(label, ())))
            elif key not in {"资料", "文件", "上传", "课程", "内容", "解释", "根据", "学习", "个人", "讲解"}:
                keys.append(key)
        keys = list(dict.fromkeys(keys))[:8]
        if not keys:
            return {}
        # SQLite scouts for lexical matches; complete scoped retrieval and external
        # vector calls are limited to the three best candidate libraries.
        placeholders = ",".join("?" for _ in keys)
        matches = self.platform.db.all(
            "WITH vocabulary(value) AS (SELECT value FROM json_each(json_array(" + placeholders + "))) "
            "SELECT s.course_id, COUNT(DISTINCT v.value) AS coverage, "
            "MAX(instr(lower(COALESCE(json_extract(d.data,'$.name'),'')),v.value)>0) AS name_hit "
            "FROM entities s JOIN entities d ON d.user_id=s.user_id AND d.course_id=s.course_id "
            "AND d.kind='document' AND d.id=json_extract(s.data,'$.documentId') AND d.deleted=0 "
            "JOIN vocabulary v ON instr(lower(COALESCE(json_extract(s.data,'$.quote'),'')),v.value)>0 "
            "OR instr(lower(COALESCE(json_extract(d.data,'$.name'),'')),v.value)>0 "
            "WHERE s.user_id=? AND s.kind='source' AND s.deleted=0 "
            "AND s.course_id IN (SELECT value FROM json_each(?)) "
            "AND COALESCE(json_extract(d.data,'$.archived'),0)=0 "
            "AND COALESCE(json_extract(d.data,'$.superseded'),0)=0 "
            "AND (json_extract(d.data,'$.knowledgeReview') IS NULL OR "
            "json_extract(d.data,'$.knowledgeReview.confirmedRevision')=json_extract(d.data,'$.contentRevision')) "
            "GROUP BY s.course_id ORDER BY coverage DESC, name_hit DESC, s.course_id LIMIT 3",
            (*keys, self.owner, json.dumps([item["courseId"] for item in libraries])))
        by_course = {item["courseId"]: item for item in libraries}
        return {by_course[row["course_id"]]["id"]: (by_course[row["course_id"]], None) for row in matches}

    async def search(self, rag, current, query, *, selection, groups=None, history=(), new_topic=False,
                     section=None, mode="hybrid", budget=2000, limit=6):
        require(type(budget) is int and 32 <= budget <= 16000 and type(limit) is int and 1 <= limit <= 20,
                "INVALID_BUDGET")
        started = time.perf_counter()
        rewritten = rewrite_query(query, history, new_topic=new_topic)
        automatic = selection["mode"] == "auto"
        groups = self._auto_candidates(current, rewritten) if automatic else (
            groups if groups is not None else self.resolve(selection))
        shared_vectors = {}
        results = []
        if automatic:
            # Same course/public boundary and original IDs as the established chat.
            results.append(await self.adapter.search(
                rag, current, query, history=history, new_topic=new_topic, section=section, mode=mode,
                budget=budget, limit=limit, shared_vectors=shared_vectors))
        for library_id, (library, selected) in groups.items():
            # The authorization can change during earlier origins' API awaits.
            if self.catalog.is_deleted(self.owner, library_id):
                continue
            scope = self.adapter.private_scope(library["courseId"])
            found = await rag.search(
                scope, query, history=history, new_topic=new_topic, document_ids=selected, section=section,
                mode=mode, budget=budget, limit=limit, shared_vectors=shared_vectors)
            results.append({**found, "sources": [self.adapter.personal_tagged(source, scope, library)
                                                for source in found["sources"]]})

        query_terms = content_query_terms(rewritten)
        candidates, originals = [], {}
        for result in results:
            for rank, source in enumerate(result["sources"]):
                if source["id"] in originals:
                    continue
                try:
                    self.adapter.validate_citation(rag, source, current)
                except AppError:
                    continue
                # Cross-library ranking shares one scale. Query coverage breaks
                # ties between independent per-origin rankings and lets strong
                # lexical matches beat weak first hits from another library.
                coverage = len(query_terms.intersection(terms(
                    source.get("title", "") + " " + source.get("quote", "")))) / max(1, len(query_terms))
                score = 2 * coverage + 1 / (rank + 1)
                originals[source["id"]] = source
                origin = source.get("scopeOrigin", {})
                document_key = (origin.get("user_id"), origin.get("course_id", current), source["documentId"])
                candidates.append((score, {**source, "documentId": document_key}))
        ranked = sorted(candidates, key=lambda item: (-item[0], source_order(originals[item[1]["id"]])))
        evidence, used = compress(rewritten, ranked, budget=budget, limit=limit)
        for source in evidence:
            source["documentId"] = originals[source["id"]]["documentId"]
        opposing = conflicts(evidence)
        return {"schemaVersion": "rag-1", "query": query, "rewrittenQuery": rewritten,
                "scope": Scope(user_id=self.owner, course_id=current).wire(),
                "sources": evidence, "conflicts": opposing,
                "warnings": list(dict.fromkeys(w for result in results for w in result.get("warnings", []))),
                "status": "conflict" if opposing else "evidence_found" if evidence else "insufficient",
                "budget": {"unit": "utf8Bytes", "limit": budget, "used": used},
                "elapsedMs": round((time.perf_counter() - started) * 1000, 3), "supportChecked": False}
