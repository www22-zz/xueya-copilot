"""Audit and rebuild incompatible RAG embedding vectors (dry-run by default).

Current course queries use the configured embedding identity (for the bundled
material this is Qwen3-VL-Embedding-8B, 4096 dimensions).  Older accounts can
still hold ``栈与队列知识库.md`` indexed with the former
Qwen3-VL-Embedding-2B / 2048-dimension identity.  ``RagService`` keys vector
rows by identity and only puts documents whose ``embeddingIdentity`` equals the
current provider into the vector candidate set, so those legacy rows never take
part in 8B retrieval.  This script inspects every selected course scope and, on
explicit ``--apply`` only, computes missing/invalid vectors for the current
identity and promotes those documents.  Valid current-identity vectors are
reused; schema, source quotes, review state and document revisions are not
changed.

Safety / production backup-copy migration (manual):
  1. Stop the local host and confirm there are no queued/running/cancelling
     jobs or pending invocations.
  2. Create a backup (never prints credentials):
       .venv\\Scripts\\python.exe -m backend.xueya.cli backup .xueya-backups/before-rag-vectors-<stamp>
  3. Rehearse on a restored copy (new directory required by restore):
       .venv\\Scripts\\python.exe -m backend.xueya.cli restore <backup-dir> .tmp/rag-vectors-copy
       .venv\\Scripts\\python.exe scripts/rebuild_rag_vectors.py --data-dir .tmp/rag-vectors-copy --json
       .venv\\Scripts\\python.exe scripts/rebuild_rag_vectors.py --data-dir .tmp/rag-vectors-copy --apply --json
  4. Production apply is only after reviewing the dry-run report and confirming
     the paid embedding budget.  ``--apply`` refuses a running host, active jobs
     and pending invocations; without ``--apply`` the command only reads and
     never calls an embedding API.  Keep the backup until retrieval is verified.
  5. Re-run without ``--apply`` and require every active document to be
     up_to_date with 100% current-identity vector coverage before restarting.

Usage:
    .venv\\Scripts\\python.exe scripts/rebuild_rag_vectors.py --data-dir <dir> [--user-id U] [--course-id C] [--json]
    .venv\\Scripts\\python.exe scripts/rebuild_rag_vectors.py --data-dir <dir> --apply [--batch-size 16] [--json]
    .venv\\Scripts\\python.exe scripts/rebuild_rag_vectors.py --self-test

Embedding batches are capped at 32 (default 16).  No automatic retry is
performed: a provider failure or an invalid vector response aborts the current
document and stops further writes, leaving that document on its previous
identity.  The self-test builds a throw-away Platform in a temporary directory,
simulates the bundled 2B stack/queue document, rebuilds with a deterministic
local controlled embedder and verifies 8B coverage without network or secrets.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.xueya.common import AppError, Scope, digest, identifier, require  # noqa: E402
from backend.xueya.rag_search import normalize  # noqa: E402
from backend.xueya.rag_service import RagService  # noqa: E402

SCHEMA = "rag-vector-consistency-v1"
MAX_BATCH = 32
DEFAULT_BATCH = 16
IDENTITY_FIELDS = ("provider", "model", "revision", "dimension", "adapter")


def validate_batch_size(value):
    require(type(value) is int and 1 <= value <= MAX_BATCH, "INVALID_BATCH_SIZE")
    return value


def _identity_dimension(identity):
    if isinstance(identity, dict):
        value = identity.get("dimension")
        if type(value) is int and value > 0:
            return value
    return None


def _identity_sort_key(identity):
    if not isinstance(identity, dict):
        return "null"
    return json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identity_checks(declared, current):
    declared = declared if isinstance(declared, dict) else {}
    return {field: declared.get(field) == current.get(field) for field in IDENTITY_FIELDS}


def _check_vector_value(value, identity, quote):
    """Return 'valid'/'invalid' for a vector entity value stored under a key."""
    if not isinstance(value, dict) or value.get("identity") != identity:
        return "invalid"
    if value.get("textHash") != digest(quote):
        return "invalid"
    try:
        normalize(value.get("values"), identity.get("dimension"))
    except (AppError, TypeError, ValueError, KeyError):
        return "invalid"
    return "valid"


def _cached_vector_status(platform, scope, identity, key, quote):
    row = platform.repo.read(scope, "vector", key, include_deleted=True)
    if row is None or row.get("deleted"):
        return "missing"
    return _check_vector_value(row.get("value"), identity, quote)


def _selected_courses(platform, user_id=None, course_id=None):
    sql = "SELECT user_id, id, name, archived FROM courses WHERE 1=1"
    params = []
    if user_id is not None:
        identifier(user_id)
        sql += " AND user_id=?"
        params.append(user_id)
    if course_id is not None:
        identifier(course_id)
        sql += " AND id=?"
        params.append(course_id)
    sql += " ORDER BY user_id, id"
    return platform.db.all(sql, tuple(params))


def _scan_scope_vectors(platform, scope, current_identity, required_texts):
    """Scan one scope's active vector rows once, returning coverage statuses/inventory.

    Values are validated transiently and never copied into the report.  Only
    rows in this exact user/course scope are considered, so no other account or
    course can influence coverage or be rewritten.
    """
    statuses = {}
    inventory = {}
    rows = platform.db.all(
        "SELECT id, data FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND deleted=0",
        (scope.user_id, scope.course_id))
    for row in rows:
        try:
            value = json.loads(row["data"])
        except (TypeError, ValueError):
            value = None
        ident = value.get("identity") if isinstance(value, dict) else None
        key = _identity_sort_key(ident)
        group = inventory.get(key)
        if group is None:
            group = {
                "identity": copy.deepcopy(ident),
                "model": ident.get("model") if isinstance(ident, dict) else None,
                "dimension": ident.get("dimension") if isinstance(ident, dict) else None,
                "revision": ident.get("revision") if isinstance(ident, dict) else None,
                "adapter": ident.get("adapter") if isinstance(ident, dict) else None,
                "provider": ident.get("provider") if isinstance(ident, dict) else None,
                "rows": 0,
                "validValues": 0,
                "invalidValues": 0,
                "compatible": ident == current_identity,
                "stale": ident != current_identity,
            }
            inventory[key] = group
        group["rows"] += 1
        ident_dimension = _identity_dimension(ident)
        values_valid = False
        if isinstance(value, dict) and ident_dimension is not None:
            try:
                normalize(value.get("values"), ident_dimension)
                values_valid = True
            except (AppError, TypeError, ValueError, KeyError):
                values_valid = False
        if values_valid:
            group["validValues"] += 1
        else:
            group["invalidValues"] += 1
        required_quote = required_texts.get(row["id"])
        if required_quote is not None:
            valid = (
                values_valid
                and isinstance(value, dict)
                and value.get("identity") == current_identity
                and value.get("textHash") == digest(required_quote)
            )
            statuses[row["id"]] = "valid" if valid else "invalid"
    items = sorted(inventory.values(), key=lambda group: (
        not group["compatible"], str(group.get("model") or ""), group.get("dimension") or 0,
        str(group.get("revision") or ""), _identity_sort_key(group.get("identity"))))
    return statuses, items


def _base_document_report(scope_row, doc, current_identity):
    declared = doc.get("embeddingIdentity")
    declared = copy.deepcopy(declared) if isinstance(declared, dict) else declared
    compatible = isinstance(declared, dict) and declared == current_identity
    checks = _identity_checks(declared, current_identity)
    return {
        "documentId": doc["id"],
        "name": doc.get("name"),
        "kind": doc.get("kind"),
        "contentRevision": doc.get("contentRevision"),
        "status": doc.get("status"),
        "indexStatus": doc.get("indexStatus"),
        "archived": bool(doc.get("archived")),
        "superseded": bool(doc.get("superseded")),
        "courseArchived": bool(scope_row.get("archived")),
        "reviewed": RagService.reviewed(doc),
        "declaredIdentity": declared,
        "declaredModel": declared.get("model") if isinstance(declared, dict) else None,
        "declaredDimension": declared.get("dimension") if isinstance(declared, dict) else None,
        "declaredRevision": declared.get("revision") if isinstance(declared, dict) else None,
        "identityCompatible": compatible,
        "identityChecks": checks,
        "sourceCount": 0,
        "requiredVectors": 0,
        "validVectors": 0,
        "missingVectors": 0,
        "invalidVectors": 0,
        "reusedVectors": 0,
        "estimatedEmbeddings": 0,
        "coverage": None,
        "action": "skip",
        "reasons": [],
    }


def _skipped_document(report, reason, *, active_blocked=False):
    report["action"] = "skip"
    report["status"] = "blocked" if active_blocked else "skipped"
    report["reasons"].append(reason)
    return report


def _analyze_scope(platform, rag, scope_row, current_identity):
    scope = Scope(user_id=scope_row["user_id"], course_id=scope_row["id"])
    documents = sorted(platform.repo.all(scope, "document"),
                       key=lambda doc: (doc.get("name") or "", doc["id"]))
    # One scoped, review-aware source read for this course; entity validation
    # happens inside RagService.sources unchanged.
    sources_by_document = {}
    try:
        all_sources = rag.sources(scope)
    except AppError as error:
        all_sources = []
        scope_error = error.code
    else:
        scope_error = None
    for source in all_sources:
        sources_by_document.setdefault(source.get("documentId"), []).append(source)

    documents_report = []
    required_texts = {}
    staged = []
    for doc in documents:
        report = _base_document_report(scope_row, doc, current_identity)
        documents_report.append(report)
        if doc.get("archived"):
            report["reasons"].append("ARCHIVED")
            continue
        if doc.get("superseded"):
            report["reasons"].append("SUPERSEDED")
            continue
        if scope_row.get("archived"):
            report["reasons"].append("COURSE_ARCHIVED")
            continue
        if not RagService.reviewed(doc):
            _skipped_document(report, "KNOWLEDGE_REVIEW_REQUIRED", active_blocked=True)
            continue
        if not doc.get("activeArtifact"):
            _skipped_document(report, "NO_ACTIVE_ARTIFACT", active_blocked=True)
            continue
        sources = sources_by_document.get(doc["id"], [])
        report["sourceCount"] = len(sources)
        if not sources:
            _skipped_document(report, "NO_VALID_SOURCES", active_blocked=True)
            continue
        unique = {}
        for source in sources:
            quote = source.get("quote")
            key = rag._cache_id(current_identity, quote)
            unique[key] = quote
        report["requiredVectors"] = len(unique)
        for key, quote in unique.items():
            required_texts.setdefault(key, quote)
        staged.append((report, unique))

    statuses, inventory = _scan_scope_vectors(platform, scope, current_identity, required_texts)
    for report, unique in staged:
        required = len(unique)
        valid = sum(1 for key in unique if statuses.get(key) == "valid")
        invalid = sum(1 for key in unique if statuses.get(key) == "invalid")
        missing = required - valid - invalid
        report["validVectors"] = valid
        report["missingVectors"] = missing
        report["invalidVectors"] = invalid
        report["reusedVectors"] = valid
        report["coverage"] = round(valid / required, 6) if required else 1.0
        report["estimatedEmbeddings"] = missing + invalid
        if not report["identityCompatible"]:
            report["reasons"].append("IDENTITY_MISMATCH")
            if isinstance(report["declaredIdentity"], dict):
                if report["declaredModel"] is None:
                    report["reasons"].append("MODEL_MISSING")
                if report["declaredDimension"] is None:
                    report["reasons"].append("DIMENSION_MISSING")
                if report["declaredRevision"] is None:
                    report["reasons"].append("REVISION_MISSING")
        if missing:
            report["reasons"].append("MISSING_VECTORS")
        if invalid:
            report["reasons"].append("INVALID_VECTORS")
        if report["indexStatus"] != "ready":
            report["reasons"].append("INDEX_STATUS_NOT_READY")
        if missing or invalid:
            report["action"] = "rebuild"
            report["status"] = "needs_rebuild"
        elif not report["identityCompatible"] or report["indexStatus"] != "ready":
            report["action"] = "promote"
            report["status"] = "needs_rebuild"
        else:
            report["action"] = "none"
            report["status"] = "up_to_date"

    active_reports = [doc for doc in documents_report
                      if not doc["archived"] and not doc["superseded"] and not doc["courseArchived"]]
    eligible = [doc for doc in active_reports if doc["action"] != "skip"]
    required_vectors = sum(doc["requiredVectors"] for doc in eligible)
    valid_vectors = sum(doc["validVectors"] for doc in eligible)
    missing_vectors = sum(doc["missingVectors"] for doc in eligible)
    invalid_vectors = sum(doc["invalidVectors"] for doc in eligible)
    summary = {
        "documents": len(documents_report),
        "activeDocuments": len(active_reports),
        "readyDocuments": sum(1 for doc in active_reports if doc["action"] == "none"),
        "documentsNeedingRebuild": sum(1 for doc in active_reports if doc["action"] in ("rebuild", "promote")),
        "blockedDocuments": sum(1 for doc in active_reports if doc["action"] == "skip"),
        "skippedInactiveDocuments": sum(1 for doc in documents_report if doc["archived"] or doc["superseded"] or doc["courseArchived"]),
        "requiredVectors": required_vectors,
        "validVectors": valid_vectors,
        "missingVectors": missing_vectors,
        "invalidVectors": invalid_vectors,
        "estimatedEmbeddings": sum(doc["estimatedEmbeddings"] for doc in active_reports),
        "coverage": round(valid_vectors / required_vectors, 6) if required_vectors else 1.0,
        "staleVectorRows": sum(group["rows"] for group in inventory if group["stale"]),
        "compatibleVectorRows": sum(group["rows"] for group in inventory if group["compatible"]),
        "invalidValueRows": sum(group["invalidValues"] for group in inventory),
    }
    scope_report = {
        "userId": scope.user_id,
        "courseId": scope.course_id,
        "courseName": scope_row.get("name"),
        "courseArchived": bool(scope_row.get("archived")),
        "embeddingIdentity": copy.deepcopy(current_identity),
        "documents": documents_report,
        "summary": summary,
        "vectorInventory": inventory,
    }
    if scope_error:
        scope_report["error"] = scope_error
    return scope_report


def analyze(platform, rag, *, user_id=None, course_id=None):
    """Read-only consistency report: identities, dimensions, vector coverage.

    Never calls an embedding API and never writes repository rows.  Scope is
    always an explicit (userId, courseId); optional filters only narrow which
    scopes are inspected.
    """
    require(rag.embedding is not None and getattr(rag.embedding, "identity", None) is not None,
            "EMBEDDING_UNAVAILABLE")
    current_identity = copy.deepcopy(rag.embedding.identity)
    require(isinstance(current_identity, dict), "EMBEDDING_UNAVAILABLE")
    require(_identity_dimension(current_identity) is not None, "INVALID_EMBEDDING_IDENTITY")
    courses = _selected_courses(platform, user_id=user_id, course_id=course_id)
    scope_reports = [_analyze_scope(platform, rag, row, current_identity) for row in courses]
    total = {
        "scopes": len(scope_reports),
        "documents": 0,
        "activeDocuments": 0,
        "readyDocuments": 0,
        "documentsNeedingRebuild": 0,
        "blockedDocuments": 0,
        "skippedInactiveDocuments": 0,
        "requiredVectors": 0,
        "validVectors": 0,
        "missingVectors": 0,
        "invalidVectors": 0,
        "estimatedEmbeddings": 0,
        "staleVectorRows": 0,
        "compatibleVectorRows": 0,
        "invalidValueRows": 0,
    }
    mismatched = []
    for scope in scope_reports:
        for field in total:
            if field == "scopes":
                continue
            total[field] += scope["summary"][field]
        for doc in scope["documents"]:
            if doc["archived"] or doc["superseded"] or doc["courseArchived"]:
                continue
            if not doc["identityCompatible"]:
                mismatched.append({
                    "userId": scope["userId"],
                    "courseId": scope["courseId"],
                    "documentId": doc["documentId"],
                    "name": doc["name"],
                    "declaredModel": doc["declaredModel"],
                    "declaredDimension": doc["declaredDimension"],
                    "declaredRevision": doc["declaredRevision"],
                    "validVectors": doc["validVectors"],
                    "requiredVectors": doc["requiredVectors"],
                    "coverage": doc["coverage"],
                    "action": doc["action"],
                })
    total["coverage"] = (round(total["validVectors"] / total["requiredVectors"], 6)
                         if total["requiredVectors"] else 1.0)
    return {
        "schema": SCHEMA,
        "currentIdentity": current_identity,
        "filters": {"userId": user_id, "courseId": course_id},
        "summary": total,
        "mismatchedDocuments": mismatched,
        "scopes": scope_reports,
    }


def _load_seed_vectors(data_dir, identity):
    """Load validated current-identity vectors from another data directory.

    Read-only: used only to avoid paying for identical document text already
    embedded for the same identity (for example a rehearsed production copy or
    an earlier isolated rebuild).
    """
    database = (Path(data_dir).resolve() / "workspace.sqlite")
    require(database.is_file(), "SEED_DATABASE_NOT_FOUND")
    probe = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    try:
        rows = probe.execute(
            "SELECT id,data FROM entities WHERE kind='vector' AND deleted=0").fetchall()
    finally:
        probe.close()
    seed = {}
    for key, raw in rows:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(value, dict) or value.get("identity") != identity:
            continue
        text_hash = value.get("textHash")
        if not isinstance(text_hash, str):
            continue
        try:
            normalized = normalize(value.get("values"), identity.get("dimension"))
        except (AppError, TypeError, ValueError, KeyError):
            continue
        seed[key] = {"identity": copy.deepcopy(identity), "textHash": text_hash,
                     "values": normalized}
    return seed


def _seed_vector_for(seed, key, quote, identity):
    row = (seed or {}).get(key)
    if not isinstance(row, dict) or row.get("identity") != identity:
        return None
    if row.get("textHash") != digest(quote):
        return None
    try:
        values = normalize(row.get("values"), identity.get("dimension"))
    except (AppError, TypeError, ValueError, KeyError):
        return None
    return {"identity": copy.deepcopy(identity), "textHash": digest(quote), "values": values}


async def _embed_missing(platform, rag, scope, identity, missing, batch_size, seed=None):
    """Compute and validate all missing vectors before any row is written.

    ``missing`` is a list of ``(key, quote)`` pairs.  Valid seed vectors for the
    exact same identity/textHash are reused first; only genuinely missing text
    is sent through the EmbeddingProvider (one acquired API permit per document
    and batches of at most 32).  Validation happens before returning staged rows,
    so a wrong dimension/NaN/zero vector never reaches the repository.
    """
    require(missing, "NOTHING_TO_EMBED")
    require(rag.embedding is not None and rag.embedding.identity == identity, "EMBEDDING_IDENTITY_CHANGED")
    from backend.xueya.rag_api import borrowed_api_permit
    staged, pending, seed_reused = {}, [], 0
    for key, quote in missing:
        row = _seed_vector_for(seed, key, quote, identity)
        if row is not None:
            staged[key] = row
            seed_reused += 1
        else:
            pending.append((key, quote))
    batches = 0
    if pending:
        release = platform.resources.acquire("api")
        require(release is not None, "API_BUSY")
        try:
            with borrowed_api_permit(platform):
                for offset in range(0, len(pending), batch_size):
                    batch = pending[offset:offset + batch_size]
                    texts = [quote for _, quote in batch]
                    vectors = await rag.embedding.embed(scope, texts)
                    require(isinstance(vectors, list) and len(vectors) == len(texts), "INVALID_EMBEDDING")
                    batches += 1
                    for (key, quote), vector in zip(batch, vectors):
                        normalized = normalize(vector, identity["dimension"])
                        staged[key] = {"identity": copy.deepcopy(identity), "textHash": digest(quote),
                                       "values": normalized}
        finally:
            release()
    require(rag.embedding.identity == identity, "EMBEDDING_IDENTITY_CHANGED")
    return staged, batches, seed_reused


async def _rebuild_document(platform, rag, scope, doc_report, identity, batch_size, seed=None):
    """Rebuild one document; returns action dict or raises AppError."""
    document_id = doc_report["documentId"]
    current = rag.document(scope, document_id, active=True)
    start_version = current["version"]
    sources = rag.sources(scope, document_ids=[document_id])
    require(bool(sources), "NO_SOURCES")
    unique = {}
    for source in sources:
        quote = source.get("quote")
        key = rag._cache_id(identity, quote)
        unique[key] = quote
    missing = []
    valid = 0
    for key in sorted(unique):
        quote = unique[key]
        status = _cached_vector_status(platform, scope, identity, key, quote)
        if status == "valid":
            valid += 1
        else:
            missing.append((key, quote))
    previous_identity = copy.deepcopy(current.get("embeddingIdentity"))
    computed, batches, seed_reused = 0, 0, 0
    staged = {}
    if missing:
        staged, batches, seed_reused = await _embed_missing(
            platform, rag, scope, identity, missing, batch_size, seed=seed)
        computed = len(staged) - seed_reused

    def save():
        latest = rag.document(scope, document_id, active=True)
        require(latest["version"] == start_version, "VERSION_CONFLICT")
        require(latest.get("contentRevision") == current.get("contentRevision"), "VERSION_CONFLICT")
        for key, row in staged.items():
            old = platform.repo.read(scope, "vector", key, include_deleted=True)
            platform.repo.put(scope, "vector", key, row, old["version"] if old else 0)
        updated = {**latest, "embeddingIdentity": copy.deepcopy(identity), "indexStatus": "ready"}
        saved = platform.repo.put(scope, "document", document_id, updated, latest["version"])
        rag._prune_vectors(scope)
        return saved["version"]

    with platform.db.transaction():
        saved_version = save()
    return {
        "userId": scope.user_id,
        "courseId": scope.course_id,
        "documentId": document_id,
        "name": current.get("name"),
        "status": "rebuilt" if missing else "promoted",
        "previousIdentity": previous_identity,
        "identity": copy.deepcopy(identity),
        "sourceCount": len(sources),
        "requiredVectors": len(unique),
        "computed": computed,
        "reused": valid,
        "reusedFromSeed": seed_reused,
        "batches": batches,
        "documentVersion": saved_version,
    }


async def _apply_rebuild(platform, rag, report, *, batch_size, seed=None):
    identity = report["currentIdentity"]
    require(rag.embedding is not None and rag.embedding.identity == identity, "EMBEDDING_IDENTITY_CHANGED")
    actions, failures = [], []
    stopped = False
    remaining = 0
    for scope_report in report["scopes"]:
        scope = Scope(user_id=scope_report["userId"], course_id=scope_report["courseId"])
        for doc_report in scope_report["documents"]:
            if doc_report["action"] not in ("rebuild", "promote"):
                continue
            if stopped:
                remaining += 1
                continue
            try:
                action = await _rebuild_document(platform, rag, scope, doc_report, identity, batch_size, seed=seed)
                actions.append(action)
            except AppError as error:
                failure = {
                    "userId": scope.user_id,
                    "courseId": scope.course_id,
                    "documentId": doc_report["documentId"],
                    "name": doc_report.get("name"),
                    "status": "failed",
                    "error": error.code,
                }
                actions.append(failure)
                failures.append(failure)
                stopped = True
            except Exception as error:  # never expose provider details or keys
                failure = {
                    "userId": scope.user_id,
                    "courseId": scope.course_id,
                    "documentId": doc_report["documentId"],
                    "name": doc_report.get("name"),
                    "status": "failed",
                    "error": "EMBEDDING_FAILED:" + type(error).__name__,
                }
                actions.append(failure)
                failures.append(failure)
                stopped = True
    return {"actions": actions, "failures": failures, "stopped": stopped, "remaining": remaining}


async def rebuild(platform, rag, *, apply=False, batch_size=DEFAULT_BATCH,
                  user_id=None, course_id=None, seed_vectors=None):
    """Inspect selected scopes and optionally repair incompatible vectors.

    Dry-run (default) is pure read/validation with zero embedding calls.  With
    ``apply=True`` only documents with a different/missing identity, missing or
    invalid vectors, or a non-ready index are touched; up-to-date documents and
    valid vector rows are left untouched.  Every batch is validated before the
    document transaction writes rows and promotes the document.
    """
    batch_size = validate_batch_size(batch_size)
    before = analyze(platform, rag, user_id=user_id, course_id=course_id)
    before["batchSize"] = batch_size
    if not apply:
        before["mode"] = "dry-run"
        before["applied"] = False
        return before

    outcome = await _apply_rebuild(platform, rag, before, batch_size=batch_size, seed=seed_vectors)
    after = analyze(platform, rag, user_id=user_id, course_id=course_id)
    failures = list(outcome["failures"])
    lookup = {(scope["userId"], scope["courseId"], doc["documentId"]): doc
              for scope in after["scopes"] for doc in scope["documents"]}
    for action in outcome["actions"]:
        if action.get("status") not in ("rebuilt", "promoted"):
            continue
        doc = lookup.get((action["userId"], action["courseId"], action["documentId"]))
        if (doc is None or not doc["identityCompatible"] or doc["indexStatus"] != "ready"
                or doc["missingVectors"] or doc["invalidVectors"] or doc["action"] != "none"):
            failure = {key: action.get(key) for key in ("userId", "courseId", "documentId", "name")}
            failure.update(status="failed", error="VERIFICATION_FAILED")
            failures.append(failure)
    if after["summary"]["documentsNeedingRebuild"] and not failures:
        failures.append({"status": "failed", "error": "VERIFICATION_FAILED",
                         "remainingDocuments": after["summary"]["documentsNeedingRebuild"]})
    return {
        "schema": SCHEMA,
        "mode": "apply",
        "applied": True,
        "batchSize": batch_size,
        **({"seedVectorsLoaded": len(seed_vectors)} if seed_vectors is not None else {}),
        "currentIdentity": before["currentIdentity"],
        "filters": before["filters"],
        "before": before,
        "actions": outcome["actions"],
        "failures": failures,
        "stopped": outcome["stopped"],
        "remaining": outcome["remaining"],
        "after": after,
        "ok": not failures,
    }


class _IsolatedEmbedding:
    """Deterministic local stand-in used only by the isolated self-test."""

    def __init__(self, identity):
        self.identity = identity
        self.calls = []

    async def embed(self, scope, texts, *, query=False):
        require(isinstance(texts, list) and 1 <= len(texts) <= MAX_BATCH, "INVALID_EMBEDDING_INPUT")
        self.calls.append({"count": len(texts), "query": bool(query)})
        dimension = self.identity["dimension"]
        vector = [1.0] + [0.0] * (dimension - 1)
        return [list(vector) for _ in texts]


async def _drive_job(platform, job, owner):
    platform.jobs.stopped = False
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        await platform.jobs.tick()
        state = platform.jobs.get(job["id"], owner)
        if state["status"] in ("succeeded", "failed", "cancelled", "unknown"):
            task = platform.jobs.active.get(job["id"])
            if task:
                await task
            return state
        await asyncio.sleep(0.02)
    raise RuntimeError("SELFTEST_JOB_TIMEOUT")


def _install_bundle_legacy(platform, rag, scope, content, manifest, cache, doc_id):
    identity = cache["identity"]
    require(identity == manifest["identity"], "SELFTEST_BUNDLE_IDENTITY_MISMATCH")
    doc = rag.document(scope, doc_id)
    sources = rag.sources(scope, document_ids=[doc_id])
    rows = {row["id"]: row for row in cache["rows"]}
    require(len(sources) == cache["sourceCount"] == len(rows), "SELFTEST_SOURCE_COUNT_MISMATCH")
    with platform.db.transaction():
        for source in sources:
            require(rag.validate(scope, source), "SELFTEST_INVALID_SOURCE")
            key = rag._cache_id(identity, source["quote"])
            row = rows.get(key)
            require(row and row.get("identity") == identity
                    and row.get("textHash") == digest(source["quote"]), "SELFTEST_BUNDLE_MISMATCH")
            normalized = normalize(row.get("values"), identity["dimension"])
            require(max(abs(a - b) for a, b in zip(normalized, row["values"])) < 1e-6,
                    "SELFTEST_BUNDLE_VECTOR_INVALID")
            existing = platform.repo.read(scope, "vector", key, include_deleted=True)
            platform.repo.put(scope, "vector", key,
                              {k: copy.deepcopy(row[k]) for k in ("identity", "textHash", "values")},
                              existing["version"] if existing else 0)
        platform.repo.put(scope, "document", doc_id,
                          {**doc, "embeddingIdentity": copy.deepcopy(identity), "indexStatus": "ready"},
                          doc["version"])
    return identity


def _make_isolated_temp_dir():
    """Create a writable temp dir usable by SQLite on this host (Windows safe)."""
    candidates = []
    if os.environ.get("XUEYA_REBUILD_TEMP"):
        candidates.append(Path(os.environ["XUEYA_REBUILD_TEMP"]))
    candidates.extend([Path(tempfile.gettempdir()), ROOT / ".tmp"])
    for parent in candidates:
        try:
            parent.mkdir(parents=True, exist_ok=True)
            return Path(tempfile.mkdtemp(prefix="xueya-rag-vector-selftest-", dir=parent))
        except OSError:
            continue
    raise AppError("TEMP_DIRECTORY_UNAVAILABLE")


async def run_self_test():
    """Simulate a legacy 2B stack/queue import in a temp dir; rebuild to 8B.

    Zero network/API calls: uses the real parser and in-memory synthetic legacy
    vectors, a deterministic local embedder for the 8B identity, and a
    throw-away Platform.
    """
    from backend.xueya.platform import Platform
    from backend.xueya.portable_knowledge import load_bundle

    before_calls = 0
    temp_root = _make_isolated_temp_dir()
    saved_env = {name: os.environ.get(name) for name in ("TMP", "TEMP", "TMPDIR", "SQLITE_TMPDIR")}
    saved_tempdir = tempfile.tempdir
    # SQLite on Windows resolves temp files through TMP/TEMP rather than Python's
    # fallback. Point them at this isolated directory so the simulation works
    # even when the machine's default temp directory is not writable.
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(temp_root)
    tempfile.tempdir = str(temp_root)
    platform = None
    try:
        data_dir = temp_root / "data"
        platform = Platform(data_dir, api_slots=4, recover=False)
        rag = RagService(platform)
        scope = Scope(user_id="local-user", course_id="course-default")
        platform.repo.require_course(scope)
        content, manifest, cache = load_bundle(ROOT)
        job = rag.upload(scope, content, "栈与队列知识库.md", "selftest-stack-queue")
        state = await _drive_job(platform, job, scope.user_id)
        require(state["status"] == "succeeded", "SELFTEST_PARSE_FAILED")
        doc_id = state["result"]["documentId"]
        current_identity = copy.deepcopy(cache["identity"])
        require(current_identity.get("model") == "Qwen3-VL-Embedding-8B"
                and current_identity.get("dimension") == 4096, "SELFTEST_BUNDLE_IDENTITY_MISMATCH")
        legacy_identity = {**copy.deepcopy(current_identity), "model": "Qwen3-VL-Embedding-2B",
                           "dimension": 2048}
        sources = rag.sources(scope, document_ids=[doc_id])
        require(len(sources) == cache["sourceCount"], "SELFTEST_SOURCE_COUNT_MISMATCH")
        legacy_cache = {
            "sourceCount": len(sources),
            "identity": legacy_identity,
            "rows": [{
                "id": rag._cache_id(legacy_identity, source["quote"]),
                "identity": legacy_identity,
                "textHash": digest(source["quote"]),
                "values": [1.0] + [0.0] * (legacy_identity["dimension"] - 1),
            } for source in sources],
        }
        _install_bundle_legacy(platform, rag, scope, content,
                               {**manifest, "identity": legacy_identity}, legacy_cache, doc_id)
        embedding = _IsolatedEmbedding(current_identity)
        rag.embedding = embedding

        dry = await rebuild(platform, rag, apply=False)
        stack_doc = next(doc for scope_report in dry["scopes"] for doc in scope_report["documents"]
                         if doc["documentId"] == doc_id)
        require(dry["applied"] is False and embedding.calls == [], "SELFTEST_DRY_RUN_CALLED_EMBEDDING")
        require(stack_doc["identityCompatible"] is False and stack_doc["action"] == "rebuild",
                "SELFTEST_LEGACY_NOT_DETECTED")
        require(stack_doc["coverage"] == 0.0 and stack_doc["missingVectors"] == cache["sourceCount"],
                "SELFTEST_LEGACY_COVERAGE_UNEXPECTED")
        dry_summary = {
            "currentModel": current_identity["model"],
            "currentDimension": current_identity["dimension"],
            "legacyModel": stack_doc["declaredModel"],
            "legacyDimension": stack_doc["declaredDimension"],
            "sources": stack_doc["requiredVectors"],
            "coverageBefore": stack_doc["coverage"],
            "missingBefore": stack_doc["missingVectors"],
            "embeddingCallsBefore": len(embedding.calls),
        }
        outcome = await rebuild(platform, rag, apply=True, batch_size=DEFAULT_BATCH)
        require(outcome["ok"] is True, "SELFTEST_REBUILD_FAILED")
        action = next(item for item in outcome["actions"] if item["documentId"] == doc_id)
        after_doc = next(doc for scope_report in outcome["after"]["scopes"]
                         for doc in scope_report["documents"] if doc["documentId"] == doc_id)
        require(action["computed"] == stack_doc["requiredVectors"] and action["reused"] == 0,
                "SELFTEST_COMPUTED_UNEXPECTED")
        require(action["batches"] == (stack_doc["requiredVectors"] + DEFAULT_BATCH - 1) // DEFAULT_BATCH,
                "SELFTEST_BATCH_COUNT_UNEXPECTED")
        require(all(call["count"] <= DEFAULT_BATCH <= MAX_BATCH for call in embedding.calls),
                "SELFTEST_BATCH_LIMIT_VIOLATED")
        require(after_doc["identityCompatible"] and after_doc["indexStatus"] == "ready"
                and after_doc["missingVectors"] == 0 and after_doc["invalidVectors"] == 0
                and after_doc["coverage"] == 1.0 and after_doc["action"] == "none",
                "SELFTEST_VERIFICATION_FAILED")
        require(outcome["after"]["summary"]["staleVectorRows"] == 0
                and outcome["after"]["summary"]["missingVectors"] == 0,
                "SELFTEST_STALE_VECTORS_REMAIN")
        # Prove the rebuilt document now participates in current-identity
        # vector retrieval instead of being excluded as an old 2B index.
        found = await rag.search(scope, "循环队列", mode="vector", limit=4)
        require(bool(found["sources"]), "SELFTEST_VECTOR_SEARCH_EMPTY")
        require("VECTOR_INDEX_UNAVAILABLE" not in found["warnings"],
                "SELFTEST_VECTOR_SEARCH_WARNED")
        calls_after_rebuild = len(embedding.calls)
        query_calls = [call for call in embedding.calls if call["query"]]
        require(len(query_calls) >= 1, "SELFTEST_NO_QUERY_EMBEDDING")
        active_vectors = platform.db.all(
            "SELECT data FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND deleted=0",
            (scope.user_id, scope.course_id))
        require(len(active_vectors) == stack_doc["requiredVectors"],
                "SELFTEST_ACTIVE_VECTOR_COUNT")
        require(all("Qwen3-VL-Embedding-8B" in json.loads(row["data"])["identity"].get("model", "")
                    for row in active_vectors), "SELFTEST_OLD_VECTOR_STILL_ACTIVE")
        return {
            "ok": True,
            "schema": SCHEMA,
            "isolated": True,
            "isolatedTempDir": True,
            "externalApiCalls": before_calls,
            **dry_summary,
            "computed": action["computed"],
            "batches": action["batches"],
            "embeddingCallsAfterRebuild": calls_after_rebuild,
            "coverageAfter": after_doc["coverage"],
            "staleVectorRowsAfter": outcome["after"]["summary"]["staleVectorRows"],
            "activeVectorsAfter": len(active_vectors),
            "vectorSearchSources": len(found["sources"]),
            "batchSize": DEFAULT_BATCH,
            "batchLimit": MAX_BATCH,
        }
    finally:
        if platform is not None:
            await platform.close()
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        tempfile.tempdir = saved_tempdir
        shutil.rmtree(temp_root, ignore_errors=True)


def _apply_safety_checks(data_dir):
    """Verify the host is stopped and no work can race an --apply migration."""
    from backend.xueya.server import pid_alive
    lock = data_dir / "server.json"
    if lock.exists():
        running = True
        try:
            info = json.loads(lock.read_text(encoding="utf-8"))
            running = pid_alive(info.get("pid"))
        except Exception:
            running = True
        require(not running, "STOP_HOST_BEFORE_REBUILD")
    database = data_dir / "workspace.sqlite"
    probe = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        jobs = probe.execute(
            "SELECT count(*) FROM jobs WHERE status IN ('queued','running','cancelling')").fetchone()[0]
        pending = probe.execute("SELECT count(*) FROM invocations WHERE status='pending'").fetchone()[0]
    finally:
        probe.close()
    require(jobs == 0, "ACTIVE_JOBS_BEFORE_REBUILD")
    require(pending == 0, "PENDING_INVOCATIONS_BEFORE_REBUILD")


def _human_summary(result):
    if result.get("mode") == "apply":
        lines = [
            f"mode=apply ok={result['ok']} batchSize={result['batchSize']}",
            f"identity={result['currentIdentity'].get('model')} dimension={result['currentIdentity'].get('dimension')}",
        ]
        for action in result["actions"]:
            lines.append(
                f"  action {action['status']} {action.get('userId')}/{action.get('courseId')}/"
                f"{action['documentId']} {action.get('name')} computed={action.get('computed')} "
                f"reused={action.get('reused')} reusedFromSeed={action.get('reusedFromSeed', 0)} "
                f"error={action.get('error')}")
        for failure in result["failures"]:
            lines.append(f"  failure {failure.get('error')} {failure.get('documentId', '')}")
        after = result["after"]
        lines.append(
            f"after: active={after['summary']['activeDocuments']} "
            f"needingRebuild={after['summary']['documentsNeedingRebuild']} "
            f"coverage={after['summary']['coverage']} staleVectorRows={after['summary']['staleVectorRows']}")
        return "\n".join(lines)
    lines = [
        "mode=dry-run applied=False",
        f"identity={result['currentIdentity'].get('model')} dimension={result['currentIdentity'].get('dimension')}",
    ]
    for scope in result["scopes"]:
        summary = scope["summary"]
        lines.append(
            f"scope {scope['userId']}/{scope['courseId']} docs={summary['activeDocuments']} "
            f"ready={summary['readyDocuments']} needingRebuild={summary['documentsNeedingRebuild']} "
            f"blocked={summary['blockedDocuments']} coverage={summary['coverage']} "
            f"staleVectorRows={summary['staleVectorRows']}")
        for doc in scope["documents"]:
            if doc["action"] in ("rebuild", "promote"):
                lines.append(
                    f"  {doc['action']} {doc['documentId']} {doc['name']} "
                    f"declared={doc['declaredModel']}/{doc['declaredDimension']} "
                    f"valid={doc['validVectors']}/{doc['requiredVectors']} "
                    f"missing={doc['missingVectors']} invalid={doc['invalidVectors']}")
    lines.append(
        f"total: active={result['summary']['activeDocuments']} "
        f"needingRebuild={result['summary']['documentsNeedingRebuild']} "
        f"coverage={result['summary']['coverage']} staleVectorRows={result['summary']['staleVectorRows']} "
        f"pass --json for full report")
    return "\n".join(lines)


async def _run_cli(args, data_dir):
    from backend.xueya.config import load_config
    from backend.xueya.platform import Platform
    from backend.xueya.rag_http import configured_service

    config = load_config()
    platform = Platform(data_dir, api_slots=max(1, int(getattr(config, "api_slots", 2))),
                        recover=False, preserve_legacy_data=True)
    try:
        rag = configured_service(platform, config.root)
        require(rag.embedding is not None and getattr(rag.embedding, "identity", None) is not None,
                "EMBEDDING_NOT_CONFIGURED")
        seed_vectors = None
        if getattr(args, "seed_vectors_from", None) is not None:
            seed_vectors = _load_seed_vectors(args.seed_vectors_from, rag.embedding.identity)
        return await rebuild(platform, rag, apply=bool(args.apply), batch_size=args.batch_size,
                             user_id=args.user_id, course_id=args.course_id,
                             seed_vectors=seed_vectors)
    finally:
        await platform.close()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit/rebuild RAG vectors for the configured embedding identity (dry-run default).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    parser.add_argument("--data-dir", type=Path, default=None,
                        help="Existing data directory to inspect/rebuild (required explicitly for --apply)")
    parser.add_argument("--user-id", default=None, help="Limit to one account scope (optional)")
    parser.add_argument("--course-id", default=None, help="Limit to one course scope (optional)")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH,
                        help=f"Embedding request batch size, 1..{MAX_BATCH} (default {DEFAULT_BATCH})")
    parser.add_argument("--apply", action="store_true",
                        help="Write rebuilt vectors/promotions (default is read-only dry-run)")
    parser.add_argument("--seed-vectors-from", type=Path, default=None,
                        help="Optional read-only data dir with valid same-identity vectors to reuse for identical text hashes")
    parser.add_argument("--json", action="store_true", help="Print the complete JSON report")
    parser.add_argument("--self-test", action="store_true",
                        help="Run an isolated temp-dir stack/queue simulation with a local controlled embedder")
    args = parser.parse_args(argv)
    try:
        validate_batch_size(args.batch_size)
        if args.self_test:
            result = asyncio.run(run_self_test())
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("ok") else 2
        from backend.xueya.config import load_config
        if args.apply and args.data_dir is None:
            raise AppError("EXPLICIT_DATA_DIR_REQUIRED_FOR_APPLY")
        data_dir = (args.data_dir if args.data_dir is not None else Path(load_config().data_dir)).resolve()
        database = data_dir / "workspace.sqlite"
        require(database.is_file(), "DATABASE_NOT_FOUND")
        if args.apply:
            _apply_safety_checks(data_dir)
        result = asyncio.run(_run_cli(args, data_dir))
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(_human_summary(result))
        if args.apply and not result.get("ok"):
            return 2
        return 0
    except AppError as error:
        payload = {"ok": False, "error": error.code}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(error.code, file=sys.stderr)
        return 2
    except Exception as error:  # keep secrets/details out of CLI diagnostics
        payload = {"ok": False, "error": "REBUILD_FAILED:" + type(error).__name__}
        print(json.dumps(payload, ensure_ascii=False) if args.json else payload["error"], file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
