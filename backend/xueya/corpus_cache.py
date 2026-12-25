"""Versioned, process-local read snapshots for course RAG search.

SQLite is the source of truth. A snapshot is a discardable derived view of one
(user, course, embedding identity) scope; every use verifies a cheap scope
version token, and a mismatch rebuilds before use. Optional warmups run in a
read-only SQLite connection on a bounded worker and never call embedding.
"""
from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import sys
import threading
from array import array
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import httpx

from .common import AppError, Scope, digest, require
from .rag_search import normalize

SEARCH_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="xueya-search")
FLOAT_BYTES = sys.getsizeof(1.0)


def _deep_size(obj, seen=None):
    """Approximate Python heap bytes for nested containers; shared refs counted once."""
    if seen is None:
        seen = set()
    oid = id(obj)
    if oid in seen:
        return 0
    seen.add(oid)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        for key, value in obj.items():
            size += _deep_size(key, seen) + _deep_size(value, seen)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for value in obj:
            size += _deep_size(value, seen)
    return size


def snapshot_memory_bytes(sources, eligible):
    """Accurate Python-list accounting for normalized vectors and sources.

    A list includes one distinct Python float per element. A packed double
    array stores the doubles directly; its measured object size includes them.
    """
    vector_bytes = 0
    list_bytes = sys.getsizeof(eligible)
    for vector, _source in eligible:
        vector_bytes += sys.getsizeof(vector)
        if not isinstance(vector, array):
            vector_bytes += len(vector) * FLOAT_BYTES
    pair_bytes = sum(sys.getsizeof(pair) for pair in eligible)
    source_bytes = _deep_size(sources)
    return {"sources_bytes": source_bytes, "vector_bytes": vector_bytes,
            "vector_list_bytes": list_bytes + pair_bytes,
            "total_bytes": source_bytes + vector_bytes + list_bytes + pair_bytes}


class CorpusSnapshot:
    __slots__ = ("token", "sources", "eligible", "vector_error", "identity_key", "stats")

    def __init__(self, *, token, sources, eligible, vector_error, identity_key, stats):
        self.token = token
        self.sources = sources
        self.eligible = eligible
        self.vector_error = vector_error
        self.identity_key = identity_key
        self.stats = stats


class CorpusSnapshotCache:
    """Bounded LRU keyed by scope + embedding identity."""

    def __init__(self, rag, *, max_entries=1, max_snapshot_bytes=128 * 1024 * 1024):
        self.rag = rag
        self.max_entries = max_entries
        self.max_snapshot_bytes = max_snapshot_bytes
        self._compact_vectors = False
        self.max_vector_bytes = max_snapshot_bytes  # backward-compatible name
        self._entries = OrderedDict()
        self._lock = threading.RLock()
        self._hit = 0
        self._miss = 0
        self._rebuild = 0
        self._evict = 0
        self._vector_bytes = 0
        self._total_bytes = 0
        self._warm_tasks = {}
        self._warm_sem = None
        self._warm_loop = None
        self._warm_stats = {"scheduled": 0, "deduped": 0, "completed": 0, "failed": 0,
                            "stale_discarded": 0, "builds": 0, "max_concurrent": 1}

    def stats(self):
        with self._lock:
            return {"entries": len(self._entries), "hits": self._hit, "misses": self._miss,
                    "rebuilds": self._rebuild, "evictions": self._evict,
                    "cached_bytes": self._total_bytes, "cached_vector_bytes": self._vector_bytes,
                    "max_entries": self.max_entries, "max_snapshot_bytes": self.max_snapshot_bytes,
                    "max_vector_bytes": self.max_snapshot_bytes, "warm": dict(self._warm_stats)}

    def retain_aggregated_scopes(self):
        """Keep the private/public pair of a combined search under one byte budget."""
        with self._lock:
            self.max_entries = max(self.max_entries, 2)
            self._compact_vectors = True

    def _normalize_vector(self, values, dimension):
        vector = normalize(values, dimension)
        # An aggregated search can retain multiple large vector scopes. Store
        # exact IEEE double values without the individual Python float objects.
        return array('d', vector) if self._compact_vectors else vector

    def invalidate(self, scope=None):
        with self._lock:
            if scope is None:
                self._entries.clear(); self._vector_bytes = 0; self._total_bytes = 0
            else:
                for key in [k for k in self._entries if k[0] == scope.user_id and k[1] == scope.course_id]:
                    _, entry = self._entries.pop(key)
                    self._total_bytes -= entry[2]; self._vector_bytes -= entry[3]

    def _token(self, scope):
        row = self.rag.repo.db.one(
            "SELECT COUNT(*) n, COALESCE(SUM(version),0) sv, COALESCE(MAX(updated_at),'') mu, COALESCE(SUM(deleted),0) sd "
            "FROM entities WHERE user_id=? AND course_id=? AND kind IN ('document','source','artifact','vector')",
            (scope.user_id, scope.course_id))
        course = self.rag.repo.db.one("SELECT version FROM courses WHERE user_id=? AND id=?",
                                      (scope.user_id, scope.course_id))
        return (row["n"] if row else 0, row["sv"] if row else 0, row["mu"] if row else "",
                row["sd"] if row else 0, course["version"] if course else None)

    def _identity_key(self, embedding):
        identity = getattr(embedding, "identity", None)
        if identity is None:
            return "", None
        try:
            key = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return None, None
        return key, identity

    def _publish(self, key, snap, token, total_bytes, vector_bytes):
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._total_bytes -= old[2]; self._vector_bytes -= old[3]
            self._entries[key] = (snap, token, total_bytes, vector_bytes)
            self._total_bytes += total_bytes; self._vector_bytes += vector_bytes
            while self._entries and (len(self._entries) > self.max_entries or self._total_bytes > self.max_snapshot_bytes):
                _, (_, _, evicted_total, evicted_vectors) = self._entries.popitem(last=False)
                self._total_bytes -= evicted_total; self._vector_bytes -= evicted_vectors; self._evict += 1

    def _build_local(self, scope, embedding, identity, identity_key, token):
        started = time.perf_counter() if False else __import__("time").perf_counter()
        rag = self.rag
        sources = rag.sources(scope)
        docs = {d["id"]: d for d in rag.repo.all(scope, "document")}
        eligible, vector_error = [], False
        if embedding is not None and identity is not None:
            try:
                for source in sources:
                    doc = docs.get(source.get("documentId"))
                    if not doc or doc.get("embeddingIdentity") != identity:
                        continue
                    key = rag._cache_id(identity, source["quote"])
                    row = rag.repo.read(scope, "vector", key)
                    if not row or row["value"].get("identity") != identity or row["value"].get("textHash") != digest(source["quote"]):
                        continue
                    eligible.append((self._normalize_vector(row["value"].get("values"), identity["dimension"]), source))
            except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                vector_error, eligible = True, []
        sizes = snapshot_memory_bytes(sources, eligible)
        return CorpusSnapshot(token=token, sources=sources, eligible=eligible,
                              vector_error=vector_error, identity_key=identity_key,
                              stats={"built_ms": round((__import__("time").perf_counter() - started) * 1000, 2),
                                     "source_count": len(sources), "eligible_count": len(eligible),
                                     **sizes}), sizes

    def _build_readonly(self, db_path, scope, identity, identity_key, token):
        """Build from a read-only SQLite connection (safe for a worker thread)."""
        started = __import__("time").perf_counter()
        from .rag_service import RagService
        uri = "file:" + str(db_path).replace("\\", "/") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA query_only=ON")
            con.execute("BEGIN")
            def rows(kind):
                out = []
                for r in con.execute("SELECT id,version,data FROM entities WHERE user_id=? AND course_id=? AND kind=? AND deleted=0 ORDER BY id",
                                     (scope.user_id, scope.course_id, kind)):
                    value = json.loads(r["data"])
                    value["id"] = r["id"]
                    value["version"] = r["version"]
                    out.append(value)
                return out
            docs = {d["id"]: d for d in rows("document")}
            active_docs = {d["id"]: d for d in docs.values()
                           if not d.get("deleted") and not d.get("superseded") and not d.get("archived")
                           and RagService.reviewed(d)}
            artifacts = {}
            sources = []
            for row in rows("source"):
                doc = active_docs.get(row.get("documentId"))
                if doc is None or row.get("documentRevision") != doc.get("contentRevision") or not doc.get("activeArtifact"):
                    continue
                art_id = doc["activeArtifact"]
                if art_id not in artifacts:
                    value = con.execute("SELECT version,data FROM entities WHERE user_id=? AND course_id=? AND kind='artifact' AND id=? AND deleted=0",
                                        (scope.user_id, scope.course_id, art_id)).fetchone()
                    if value:
                        parsed = json.loads(value["data"])
                        parsed["id"] = art_id
                        parsed["version"] = value["version"]
                        artifacts[art_id] = parsed
                    else:
                        artifacts[art_id] = None
                artifact = artifacts[art_id]
                if artifact is None or artifact.get("documentId") != doc["id"] or artifact.get("contentRevision") != doc.get("contentRevision"):
                    continue
                try:
                    RagService._check_source(row, doc, artifact)
                    sources.append(row)
                except AppError:
                    continue
            eligible, vector_error = [], False
            if identity is not None:
                try:
                    for source in sources:
                        doc = docs.get(source.get("documentId"))
                        if not doc or doc.get("embeddingIdentity") != identity:
                            continue
                        key = RagService._cache_id(identity, source["quote"])
                        value = con.execute("SELECT data FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND id=? AND deleted=0",
                                            (scope.user_id, scope.course_id, key)).fetchone()
                        if not value:
                            continue
                        vector_row = json.loads(value["data"])
                        if vector_row.get("identity") != identity or vector_row.get("textHash") != digest(source["quote"]):
                            continue
                        eligible.append((self._normalize_vector(vector_row.get("values"), identity["dimension"]), source))
                except (AppError, httpx.HTTPError, TimeoutError, ValueError):
                    vector_error, eligible = True, []
            sizes = snapshot_memory_bytes(sources, eligible)
            return CorpusSnapshot(token=token, sources=sources, eligible=eligible,
                                  vector_error=vector_error, identity_key=identity_key,
                                  stats={"built_ms": round((__import__("time").perf_counter() - started) * 1000, 2),
                                         "source_count": len(sources), "eligible_count": len(eligible),
                                         **sizes}), sizes
        finally:
            try:
                con.rollback()
            except Exception:
                pass
            con.close()

    def get_or_build(self, scope, embedding):
        identity_key, identity = self._identity_key(embedding)
        if identity_key is None:
            raise AppError("INVALID_EMBEDDING_IDENTITY")
        key = (scope.user_id, scope.course_id, identity_key)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                snap, token, _total, _vectors = entry
                if snap.token == self._token(scope):
                    self._entries.move_to_end(key); self._hit += 1
                    return snap
                self._entries.pop(key)
                self._total_bytes -= entry[2]; self._vector_bytes -= entry[3]; self._rebuild += 1
            else:
                self._miss += 1
        token = self._token(scope)
        snap, sizes = self._build_local(scope, embedding, identity, identity_key, token)
        after = self._token(scope)
        if after != token:
            token = after
            snap, sizes = self._build_local(scope, embedding, identity, identity_key, token)
        self._publish(key, snap, token, sizes["total_bytes"], sizes["vector_bytes"])
        return snap

    async def get_or_build_async(self, scope, embedding):
        """Share a cold read-only build with warmups and other searches.

        Cancelling one search must not cancel the shared SQLite read; no external
        API call is performed by the worker. A stale/failed build is discarded.
        """
        identity_key, _ = self._identity_key(embedding)
        if identity_key is None:
            raise AppError("INVALID_EMBEDDING_IDENTITY")
        key = (scope.user_id, scope.course_id, identity_key)
        token = self._token(scope)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                if entry[1] == token:
                    self._entries.move_to_end(key)
                    self._hit += 1
                    return entry[0]
                self._entries.pop(key)
                self._total_bytes -= entry[2]
                self._vector_bytes -= entry[3]
                self._rebuild += 1
            else:
                self._miss += 1
        task = self.schedule_warm(scope, embedding)
        if task is None:
            with self._lock:
                entry = self._entries.get(key)
                return entry[0] if entry is not None and entry[1] == token else None
        return await asyncio.shield(task)

    def schedule_warm(self, scope, embedding, db_path=None):
        """Schedule bounded, deduplicated background warmup; never calls embedding."""
        identity_key, identity = self._identity_key(embedding)
        if identity_key is None:
            return None
        key = (scope.user_id, scope.course_id, identity_key)
        loop = asyncio.get_running_loop()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0].token == self._token(scope):
                return None
            existing = self._warm_tasks.get(key)
            if existing is not None and not existing.done():
                self._warm_stats["deduped"] += 1
                return existing
            if self._warm_sem is None or self._warm_loop is not loop:
                self._warm_sem = asyncio.Semaphore(self._warm_stats["max_concurrent"])
                self._warm_loop = loop
            self._warm_stats["scheduled"] += 1
            task = loop.create_task(self._warm(key, scope, identity, identity_key, db_path))
            self._warm_tasks[key] = task
            return task

    async def _warm(self, key, scope, identity, identity_key, db_path):
        try:
            async with self._warm_sem:
                token = self._token(scope)
                with self._lock:
                    entry = self._entries.get(key)
                    if entry is not None and entry[0].token == token:
                        return entry[0]
                if db_path is None:
                    data_dir = getattr(getattr(self.rag, "p", None), "data_dir", None)
                    if data_dir is None:
                        return None
                    db_path = str(__import__("pathlib").Path(data_dir) / "workspace.sqlite")
                loop = asyncio.get_running_loop()
                future = SEARCH_EXECUTOR.submit(self._build_readonly, db_path, scope, identity, identity_key, token)
                snap, sizes = await asyncio.wrap_future(future)
                if self._token(scope) != token:
                    self._warm_stats["stale_discarded"] += 1
                    return None
                self._publish(key, snap, token, sizes["total_bytes"], sizes["vector_bytes"])
                self._warm_stats["completed"] += 1
                return snap
        except asyncio.CancelledError:
            raise
        except Exception:
            with self._lock:
                self._warm_stats["failed"] += 1
            return None
        finally:
            with self._lock:
                current = self._warm_tasks.get(key)
                if current is asyncio.current_task():
                    self._warm_tasks.pop(key, None)
                    self._warm_stats["builds"] += 1

    def is_current(self, scope, snapshot):
        try:
            return snapshot.token == self._token(scope)
        except Exception:
            return False


class EvidenceVersionGuard:
    """Cheap per-chunk currency check backed by scope version tokens.

    Scanning the scope's entities on every streamed chunk is expensive on a
    production-sized database (tens of milliseconds per origin). Use SQLite's
    O(1) write markers as a gate instead: while no write has happened, the
    scope token cannot have changed. A same-connection ``total_changes`` bump
    covers repo.put/raw SQL; ``PRAGMA data_version`` covers other connections.
    Only when a marker moves do we recompute and compare the exact scope token,
    preserving the original invalidation semantics without per-chunk scans.
    """
    def __init__(self, platform, scope, sources):
        self.platform = platform
        self.snapshot = None
        origins = {(scope.user_id, scope.course_id)}
        for source in sources or []:
            if not isinstance(source, dict) or source.get("isWeb") or str(source.get("id", "")).startswith("web-"):
                continue
            origin = source.get("scopeOrigin") or {}
            if isinstance(origin, dict) and origin.get("user_id") and origin.get("course_id"):
                origins.add((origin["user_id"], origin["course_id"]))
            elif source.get("isPlatform") and getattr(platform, "user_id", None):
                origins.add((platform.user_id, source.get("originCourseId") or scope.course_id))
        self.origins = [Scope(user_id=u, course_id=c) for u, c in sorted(origins)]
        self.token, self._version = self._snapshot()

    def _read(self):
        return tuple(evidence_scope_token(self.platform, origin) for origin in self.origins)

    def _db_version(self):
        db = self.platform.db
        connection = getattr(db, "connection", None)
        changes = getattr(connection, "total_changes", None) if connection is not None else None
        row = db.one("PRAGMA data_version")
        return (changes, row.get("data_version") if row else None)

    def _snapshot(self):
        for _ in range(3):
            before = self._db_version()
            token = self._read()
            after = self._db_version()
            if before == after:
                return token, after
        return token, after

    def current(self):
        try:
            version = self._db_version()
            if version == self._version:
                return True
            token, after = self._snapshot()
            if token == self.token:
                self._version = after
                return True
            return False
        except Exception:
            return False

    def refresh(self):
        self.token, self._version = self._snapshot()


def evidence_scope_token(platform, scope):
    # Include SUM(deleted) so a raw soft-delete that bypasses repo.put version
    # bumps (e.g. practice cleanup) still invalidates a streamed evidence guard.
    row = platform.db.one(
        "SELECT COUNT(*) n, COALESCE(SUM(version),0) sv, COALESCE(MAX(updated_at),'') mu, "
        "COALESCE(SUM(deleted),0) sd "
        "FROM entities WHERE user_id=? AND course_id=? AND kind IN ('document','source','artifact','vector')",
        (scope.user_id, scope.course_id))
    course = platform.db.one("SELECT version FROM courses WHERE user_id=? AND id=?",
                             (scope.user_id, scope.course_id))
    library = platform.db.one("SELECT deleted FROM personal_libraries WHERE user_id=? AND id=?",
                              (scope.user_id, scope.course_id))
    return (row["n"] if row else 0, row["sv"] if row else 0, row["mu"] if row else "",
            row["sd"] if row else 0, course["version"] if course else None,
            library["deleted"] if library else 0)
