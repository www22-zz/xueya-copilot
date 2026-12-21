"""System-guide knowledge retrieval for the companion (桌宠小涯), isolated from course RAG.

The companion must answer "这个功能在哪里 / 怎么用" from the shipped guide in
docs/guide (vectors in materials/system-guide, optional account override in
.xueya-data/system-guide). It never reads the user's course documents, never
writes to their vector tables and never touches .xueya-data unless an override
index exists there.

Loading is lazy and cached. Retrieval is hybrid: cosine similarity over the
guide index plus a keyword/heading pass reusing the course RAG lexical code.
When the query embedding is unavailable the search degrades to keywords and
reports a warning instead of failing. No hit means "not found" - the companion
must not invent features.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .rag_search import exact, lexical, terms
from .qa_policy import KNOWN_PAGE_HASHES, normalize_page, planner_context_query

log = logging.getLogger(__name__)

SCHEMA = "system-guide-vectors-v1"
VECTOR_FILE = "vectors.json"
MANIFEST_FILE = "manifest.json"
DEFAULT_LIMIT = 5
MAX_LIMIT = 6
VECTOR_THRESHOLD = .18
HYBRID_THRESHOLD = .30
LEXICAL_TITLE_BOOST = .10
MAX_PER_DOCUMENT = 2
# Local high-confidence lexical gate: exact/clear guide questions are answerable
# from the shipped index without a remote query-embedding round trip.  Thresholds
# are deliberately conservative; anything ambiguous still uses vectors.  The raw
# keyword score is BM25-style and index-scale dependent, so a high raw score can
# approve a single-topic match even when the normalized blend is modest.
LEXICAL_GATE_MIN_SCORE = .55
LEXICAL_GATE_MIN_KEYWORD = 2.0
LEXICAL_GATE_STRONG_KEYWORD = 6.0
# Index/FAQ/overview documents summarize many features; only approve a local
# lexical short-circuit when a feature-specific guide chunk ranks first.
_INDEX_DOC_PREFIXES = ("01-", "02-", "14-", "15-", "16-")
ZH_PAIR = re.compile(r"[\u4e00-\u9fff]{2}")


def _pairs(text: str) -> set[str]:
    """Chinese bigrams plus ascii tokens, used for heading/title overlap scoring."""
    value = str(text or "").casefold()
    pairs = set(ZH_PAIR.findall(re.sub(r"[^\u4e00-\u9fff]", "", value)))
    pairs.update(token for token in re.findall(r"[a-z0-9_]{2,}", value))
    return pairs

# Only real, reachable front-end routes may become clickable links (AGENT_PLAN §2.3).
# Keep one canonical whitelist with the shared QA policy so the companion cannot
# drift back to a stale/private route set.
KNOWN_ROUTES = frozenset(route for route in KNOWN_PAGE_HASHES if route.startswith("#space/"))
ROUTE_RE = re.compile(r"^#space/[a-z0-9][a-z0-9/_-]*$")



_FOLLOWUP_RE = re.compile(
    r"^(?:那|这|它|这个|那个|这里|那里|上面|前面|刚才|然后|还有|再|顺便).{0,28}$|"
    r"^(?:那|它|这个|那里|这里)?(?:怎么用|怎么打开|在哪里|在哪|在哪里打开|还能做什么|呢|可以吗|"
    r"怎么操作|如何操作|怎么查看|如何查看|怎么设置|如何设置|怎么进入|如何进入|入口在哪|入口在哪里|在哪打开|"
    r"如何使用|怎么使用)[？?。!！\s]*$")
_TECH_TERM_RE = re.compile(
    r"java|python|c\+\+|javascript|tcp|算法|数据结构|线程|指针|二叉树|链表|排序|队列|栈|编译|复杂度", re.I)


def _last_user(history) -> str:
    if not isinstance(history, list):
        return ""
    for item in reversed(history):
        if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str):
            return item["content"].strip()[:500]
    return ""


def is_system_question(question, history=None, page=None) -> bool:
    """Route system-guide questions while contextually resolving short follow-ups.

    A standalone technical/study question never becomes a system question just
    because a previous unrelated page exists.  Short follow-ups inherit the
    previous user turn's system nature (or the validated current page context).
    """
    from .qa_policy import main_is_system_question
    current = str(question or "").strip()
    if not current:
        return False
    normalized_page = normalize_page(page)
    if main_is_system_question(current, normalized_page):
        return True
    previous = _last_user(history)
    compact_current = re.sub(r"\s+", "", current)
    if (normalized_page and len(compact_current) <= 24 and not _TECH_TERM_RE.search(current)
            and re.search(r"^(?:那|这个|这里|它|那个)|哪里|在哪|怎么用|怎么打开|打开|入口", current)):
        return True
    # An independent technical/study question is never a system follow-up, even
    # when it is short and the previous turn or current page was about a feature.
    # (e.g. "Java 怎么设置线程优先级？" after asking where 学习计划 is).
    if _TECH_TERM_RE.search(current):
        return False
    if not previous:
        return False
    followup = bool(_FOLLOWUP_RE.match(current))
    if not followup:
        return False
    if main_is_system_question(previous + " " + current, normalized_page):
        return True
    if normalized_page and main_is_system_question(previous, normalized_page) and re.search(
            r"那|它|这个|那里|这里|在哪|哪里|怎么用|怎么打开|入口|打开|操作", current):
        return True
    return False




def _is_guide_followup(current: str) -> bool:
    """A short standalone system question is not a follow-up.

    Do not prepend the previous unrelated user turn (or the current page) just
    because a standalone question is short like「算法练习在哪里」.  Only clear
    pronouns/continuations (e.g.「那在哪里打开」) inherit prior context.
    """
    return bool(_FOLLOWUP_RE.match(str(current or "").strip()))


def gate_query(question, history=None) -> str:
    """Gate coverage on the actual feature request, including follow-up context."""
    current = str(question or "").strip()
    previous = _last_user(history)
    if previous and _is_guide_followup(current):
        return (previous + " " + current).strip()[:500]
    return current[:500]


def guide_query(question, history=None, page=None) -> str:
    """Keep independent questions clean; use prior/page hints only for follow-ups."""
    current = str(question or "").strip()
    normalized_page = normalize_page(page)
    previous = _last_user(history)
    followup = bool(previous) and _is_guide_followup(current)
    page_reference = bool(normalized_page) and bool(re.search(r"这里|当前页|本页|这个页面|当前页面|页面上", current))
    if followup or page_reference:
        return planner_context_query(current, history, normalized_page)[:500]
    return current[:500]




@dataclass
class GuideSearchResult:
    status: str = "not_found"  # ok | not_found | unavailable
    mode: str = "lexical"  # hybrid | lexical
    matches: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    query: str = ""
    index_at: str = ""
    model: str = ""
    dimension: int = 0

    def top(self) -> dict | None:
        return self.matches[0] if self.matches else None


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_index(directory: Path) -> dict:
    """Load and validate one guide index directory. Raises ValueError with a stable code."""
    directory = Path(directory)
    manifest_path, vector_path = directory / MANIFEST_FILE, directory / VECTOR_FILE
    if not manifest_path.is_file() or not vector_path.is_file():
        raise ValueError("SYSTEM_GUIDE_INDEX_MISSING")
    try:
        manifest = _read_json(manifest_path)
        vectors = _read_json(vector_path)
    except (OSError, ValueError) as error:
        raise ValueError("SYSTEM_GUIDE_INDEX_UNREADABLE") from error
    if manifest.get("schema") != SCHEMA or vectors.get("schema") != SCHEMA:
        raise ValueError("SYSTEM_GUIDE_SCHEMA_MISMATCH")
    if vectors.get("identity") != manifest.get("identity"):
        raise ValueError("SYSTEM_GUIDE_IDENTITY_MISMATCH")
    dimension = manifest.get("dimension")
    if type(dimension) is not int or dimension <= 0:
        raise ValueError("SYSTEM_GUIDE_DIMENSION_INVALID")
    chunks = vectors.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("SYSTEM_GUIDE_CHUNKS_MISSING")
    rows: list[dict] = []
    matrix: list[list[float]] = []
    for row in chunks:
        embedding = row.get("embedding")
        if not isinstance(embedding, list) or len(embedding) != dimension:
            raise ValueError("SYSTEM_GUIDE_DIMENSION_INVALID")
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("SYSTEM_GUIDE_CHUNK_INVALID")
        matrix.append([float(value) for value in embedding])
        rows.append({
            "id": row.get("id") or "guide-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:20],
            "title": str(row.get("title") or "").strip(),
            "feature": str(row.get("feature") or row.get("title") or "").strip(),
            "module": str(row.get("module") or "").strip(),
            "docPath": str(row.get("docPath") or ""),
            "sectionPath": [str(value) for value in (row.get("sectionPath") or []) if str(value).strip()],
            "route": str(row.get("route") or ""),
            "routes": [str(value) for value in (row.get("routes") or []) if str(value).strip()],
            "steps": [str(value) for value in (row.get("steps") or []) if str(value).strip()][:12],
            "text": text,
            "contentHash": str(row.get("contentHash") or ""),
            "quote": text,
        })
    corpus = " ".join(row.get("feature", "") + " " + row.get("title", "") + " " +
                      " ".join(row.get("sectionPath") or []) + " " + row.get("text", "")
                      for row in rows).casefold()
    return {"manifest": manifest, "rows": rows, "matrix": matrix, "dimension": dimension,
            "directory": str(directory), "corpus": corpus}


def _route_ok(route: str) -> bool:
    return bool(route) and bool(ROUTE_RE.fullmatch(route)) and route in KNOWN_ROUTES


ROUTE_HINTS = (
    ("错题", "#space/review"),
    ("算法", "#space/practice/hot100"),
    ("模拟考试", "#space/exams"),
    ("模拟", "#space/exams"),
    ("408", "#space/exams"),
    ("个性化学习", "#space/materials/plan"),
    ("学习计划", "#space/analysis/plans"),
    ("计划", "#space/analysis/plans"),
    ("上传", "#space/knowledge"),
    ("资料库", "#space/knowledge"),
    ("资料", "#space/knowledge"),
    ("知识框架", "#space/frameworks"),
    ("框架", "#space/frameworks"),
    ("视频", "#space/courses"),
    ("课程", "#space/courses"),
    ("分析", "#space/analysis"),
    ("签到", "#space/materials"),
    ("图谱", "#space/materials/corpus"),
)


def _pick_route(row: dict, question: str, doc_routes: dict[str, list[str]]) -> str:
    """Choose the route that best matches the question topic, keeping only real ones."""
    candidates = [route for route in (row.get("routes") or []) if _route_ok(route)]
    if not candidates and _route_ok(row.get("route") or ""):
        candidates = [row["route"]]
    document = row.get("docPath", "")
    for route in doc_routes.get(document) or []:
        if route not in candidates:
            candidates.append(route)
    if not candidates:
        return ""
    for keyword, route in ROUTE_HINTS:
        if keyword in question and route in candidates:
            return route
    return candidates[0]


def _link_title(row: dict) -> str:
    title = row.get("feature") or row.get("title") or "打开页面"
    title = re.sub(r"\s+", " ", title).strip()
    return title[:40]


class GuideKnowledge:
    """Lazy, injectable retrieval over the system-guide vectors."""

    def __init__(self, root: Path, *, data_dir: Path | None = None, identity: dict | None = None,
                 embed_query=None, limit: int = DEFAULT_LIMIT, lexical_gate: bool = True,
                 lexical_gate_min_score: float = LEXICAL_GATE_MIN_SCORE,
                 lexical_gate_min_keyword: float = LEXICAL_GATE_MIN_KEYWORD):
        self.root = Path(root)
        self.bundled = self.root / "materials" / "system-guide"
        self.override = (Path(data_dir) / "system-guide") if data_dir else None
        self.identity = identity or None
        self.embed_query = embed_query
        self.limit = max(1, min(MAX_LIMIT, int(limit)))
        self.lexical_gate = bool(lexical_gate)
        self.lexical_gate_min_score = float(lexical_gate_min_score)
        self.lexical_gate_min_keyword = float(lexical_gate_min_keyword)
        self._loaded: dict | None = None
        self._error: str | None = None
        self._lock = asyncio.Lock()
        self._warned_identity = False

    # --- loading -------------------------------------------------------
    def _active_directory(self) -> Path:
        if self.override and (self.override / MANIFEST_FILE).is_file():
            return self.override
        return self.bundled

    async def ensure_loaded(self) -> bool:
        if self._loaded is not None:
            return True
        if self._error:
            return False
        async with self._lock:
            if self._loaded is not None:
                return True
            if self._error:
                return False
            directory = self._active_directory()
            try:
                self._loaded = await asyncio.to_thread(load_index, directory)
            except ValueError as error:
                self._error = str(error)
                log.warning("system-guide index unavailable: %s", self._error)
                return False
            except Exception as error:  # noqa: BLE001 - never break the companion on a bad file
                self._error = type(error).__name__
                log.warning("system-guide index failed to load: %s", self._error)
                return False
            return True

    @property
    def loaded(self) -> bool:
        return self._loaded is not None

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def manifest(self) -> dict:
        return (self._loaded or {}).get("manifest") or {}

    def known_areas(self, limit: int = 8) -> list[dict]:
        """Distinct guide areas for a "not found" answer; index/FAQ docs are skipped."""
        rows = (self._loaded or {}).get("rows") or []
        skip = _INDEX_DOC_PREFIXES
        doc_routes: dict[str, list[str]] = {}
        for row in rows:
            bucket = doc_routes.setdefault(row.get("docPath", ""), [])
            for route in [row.get("route") or ""] + list(row.get("routes") or []):
                if _route_ok(route) and route not in bucket:
                    bucket.append(route)
        areas: dict[str, dict] = {}
        for row in rows:
            document = row.get("docPath", "")
            if document.startswith(skip):
                continue
            title = (row.get("title") or "").strip()
            if not title or title in areas:
                continue
            route = _pick_route(row, title, doc_routes)
            if not _route_ok(route):
                continue
            areas[title] = {"title": title[:40], "hash": route}
            if len(areas) >= limit:
                break
        return list(areas.values())

    # --- retrieval -----------------------------------------------------
    def _embedding_usable(self) -> bool:
        """Compare the configured embedding identity with the index identity."""
        index_identity = (self._loaded or {}).get("manifest", {}).get("identity")
        configured = self.identity or {}
        if not index_identity or not configured:
            return False
        for key in ("model", "dimension", "adapter"):
            if configured.get(key) != index_identity.get(key):
                if not self._warned_identity:
                    self._warned_identity = True
                    log.info("system-guide vector identity mismatch on %s; using lexical retrieval", key)
                return False
        return True

    def _vector_ready(self, warnings: list[str]) -> bool:
        """Cheap local checks before any remote embedding call; preserves warnings."""
        if not self.identity:
            warnings.append("SYSTEM_GUIDE_EMBEDDING_UNAVAILABLE")
            return False
        if not self._embedding_usable():
            warnings.append("SYSTEM_GUIDE_VECTOR_IDENTITY_MISMATCH")
            return False
        if not callable(self.embed_query):
            warnings.append("SYSTEM_GUIDE_EMBEDDING_UNAVAILABLE")
            return False
        return True

    async def _vector(self, query: str, warnings: list[str], *, ready: bool = False) -> list[float] | None:
        index = self._loaded or {}
        if not ready and not self._vector_ready(warnings):
            return None
        try:
            vector = await self.embed_query(query)
        except Exception as error:  # noqa: BLE001 - degrade to keywords instead of failing the chat
            code = getattr(error, "code", None) or type(error).__name__
            warnings.append("SYSTEM_GUIDE_EMBEDDING_UNAVAILABLE:" + str(code)[:60])
            return None
        if not isinstance(vector, list) or len(vector) != index.get("dimension"):
            warnings.append("SYSTEM_GUIDE_EMBEDDING_MISMATCH")
            return None
        values = [float(value) for value in vector]
        norm = math.sqrt(sum(value * value for value in values))
        if not math.isfinite(norm) or norm <= 0:
            warnings.append("SYSTEM_GUIDE_EMBEDDING_INVALID")
            return None
        return [value / norm for value in values]

    def _local_score(self, entry: dict, heading_pairs: dict[str, set[str]], query_pairs: set[str],
                     *, with_vector: bool) -> float:
        row = entry["row"]
        heading_ratio = min(1.0, len((heading_pairs.get(row["id"]) or set())) / max(1, len(query_pairs)))
        meta_ratio = float(entry.get("meta") or 0.0)
        if with_vector:
            combined = .58 * entry["vector"] + .22 * entry["keyword"] + .12 * meta_ratio + .08 * heading_ratio + entry["title"]
        else:
            combined = .42 * entry["keyword"] + .32 * meta_ratio + .16 * heading_ratio + entry["title"]
        # Prefer chunks that carry a real page route: they are the actionable ones.
        if _route_ok(row.get("route") or ""):
            combined += .03
        return combined

    def _local_gate_hit(self, top_score: float, max_keyword: float, top_row: dict, text: str, phrases: list[str],
                        doc_routes: dict[str, list[str]]) -> bool:
        """Only short-circuit vectors for unambiguous, feature-specific local hits."""
        if not self.lexical_gate:
            return False
        if top_score < self.lexical_gate_min_score and max_keyword < LEXICAL_GATE_STRONG_KEYWORD:
            return False
        if str(top_row.get("docPath") or "").startswith(_INDEX_DOC_PREFIXES):
            return False
        if not _route_ok(_pick_route(top_row, text, doc_routes)):
            return False
        substantive = [phrase for phrase in phrases
                       if str(phrase).strip().casefold() not in _GENERIC_PHRASES]
        if not substantive:
            return False
        row_text = " ".join([top_row.get("feature", ""), top_row.get("title", ""),
                             " ".join(top_row.get("sectionPath") or []), top_row.get("text", "")]).casefold()
        return all(_phrase_covered(phrase, row_text) for phrase in substantive)

    async def search(self, query: str, *, limit: int | None = None, gate_text: str | None = None) -> GuideSearchResult:
        text = str(query or "").strip()
        limit = max(1, min(MAX_LIMIT, int(limit or self.limit)))
        if not text:
            return GuideSearchResult(status="not_found", query="")
        loaded = await self.ensure_loaded()
        if not loaded:
            return GuideSearchResult(status="not_found", mode="lexical",
                                     warnings=[self._error or "SYSTEM_GUIDE_INDEX_MISSING"], query=text)
        index = self._loaded or {}
        rows, matrix = index["rows"], index["matrix"]
        manifest = index.get("manifest") or {}
        warnings: list[str] = []
        ready = self._vector_ready(warnings)
        phrases = _content_phrases(gate_text if gate_text is not None else text)
        corpus = index.get("corpus")
        if not isinstance(corpus, str):
            corpus = " ".join(row.get("feature", "") + " " + row.get("title", "") + " " +
                              " ".join(row.get("sectionPath") or []) + " " + row.get("text", "")
                              for row in rows).casefold()
        # A system question whose substantive phrases never appear in the guide is
        # treated as "not found": semantic similarity alone must not invent an
        # entry point for a feature the system does not have (e.g. 直播课).
        # It also never needs a remote query embedding.
        if phrases and not _substantive_phrases_allowed(phrases, corpus):
            warnings.append("SYSTEM_GUIDE_NO_SUBSTANTIVE_COVERAGE")
            warnings.append("SYSTEM_GUIDE_NO_MATCH")
            return GuideSearchResult(status="not_found", mode="lexical", warnings=warnings, query=text,
                                     index_at=str(manifest.get("builtAt") or ""), model=str(manifest.get("model") or ""),
                                     dimension=int(manifest.get("dimension") or 0))

        keyword_rows = lexical(text, rows, limit=16)
        max_keyword = max((score for score, _ in keyword_rows), default=0.0)
        query_pairs = _pairs(text)
        query_terms = set(terms(text))
        scores: dict[str, dict] = {}

        def bucket(row: dict) -> dict:
            return scores.setdefault(row["id"], {"row": row, "vector": 0.0, "keyword": 0.0, "title": 0.0})

        heading_pairs: dict[str, set[str]] = {}
        meta_terms: dict[str, set[str]] = {}
        for row in rows:
            heading = " ".join([row.get("feature", ""), row.get("title", ""), row.get("module", ""),
                                " ".join(row.get("sectionPath") or [])])
            heading_pairs[row["id"]] = _pairs(heading) & query_pairs
            meta_terms[row["id"]] = set(terms(heading))
        for score, row in keyword_rows:
            entry = bucket(row)
            entry["keyword"] = float(score) / max_keyword if max_keyword > 0 else 0.0
            overlap = heading_pairs.get(row["id"]) or set()
            if overlap and query_pairs:
                entry["title"] = LEXICAL_TITLE_BOOST * min(1.0, len(overlap) / len(query_pairs))
            if query_terms:
                entry["meta"] = len(query_terms & (meta_terms.get(row["id"]) or set())) / len(query_terms)

        doc_routes: dict[str, list[str]] = {}
        for row in rows:
            bucket_routes = doc_routes.setdefault(row.get("docPath", ""), [])
            for route in [row.get("route") or ""] + list(row.get("routes") or []):
                if _route_ok(route) and route not in bucket_routes:
                    bucket_routes.append(route)

        local_ranked = sorted(
            ((self._local_score(entry, heading_pairs, query_pairs, with_vector=False), entry["row"])
             for entry in scores.values()),
            key=lambda item: (-item[0], item[1].get("docPath", ""), item[1].get("id", "")))
        gate_skip = False
        if ready and self.lexical_gate and phrases and max_keyword >= self.lexical_gate_min_keyword and local_ranked:
            top_score, top_row = local_ranked[0]
            gate_skip = self._local_gate_hit(top_score, max_keyword, top_row, text, phrases, doc_routes)

        vector = None
        if ready and not gate_skip:
            vector = await self._vector(text, warnings, ready=True)
        ranked: list[tuple[float, dict]] = []
        if vector is None:
            ranked = local_ranked
        else:
            for score, row in exact(vector, list(zip(matrix, rows)), limit=16, threshold=VECTOR_THRESHOLD):
                bucket(row)["vector"] = float(score)
            for entry in scores.values():
                combined = self._local_score(entry, heading_pairs, query_pairs, with_vector=True)
                if combined <= 0:
                    continue
                ranked.append((combined, entry["row"]))
            ranked.sort(key=lambda item: (-item[0], item[1].get("docPath", ""), item[1].get("id", "")))

        mode = "hybrid" if vector is not None else "lexical"
        threshold = HYBRID_THRESHOLD if vector is not None else .02
        matches: list[dict] = []
        per_document: dict[str, int] = {}
        for score, row in ranked:
            if score < threshold:
                continue
            document = row.get("docPath", "")
            if per_document.get(document, 0) >= MAX_PER_DOCUMENT:
                continue
            per_document[document] = per_document.get(document, 0) + 1
            steps = list(row.get("steps") or [])
            excerpt = row.get("text", "")
            matches.append({
                "title": row.get("feature") or row.get("title") or "系统功能",
                "docTitle": row.get("title", ""),
                "path": row.get("docPath", ""),
                "section": " › ".join(row.get("sectionPath") or []),
                "route": _pick_route(row, text, doc_routes),
                "steps": steps,
                "excerpt": excerpt[:900],
                "score": round(float(score), 4),
                "module": row.get("module", ""),
            })
            if len(matches) >= limit:
                break
        if max_keyword <= 0:
            matches = []
            warnings.append("SYSTEM_GUIDE_LOW_KEYWORD_MATCH")
        if not matches:
            warnings.append("SYSTEM_GUIDE_NO_MATCH")
            return GuideSearchResult(status="not_found", mode=mode, warnings=warnings, query=text,
                                     index_at=str(manifest.get("builtAt") or ""), model=str(manifest.get("model") or ""),
                                     dimension=int(manifest.get("dimension") or 0))
        return GuideSearchResult(status="ok", mode=mode, matches=matches, warnings=warnings, query=text,
                                 index_at=str(manifest.get("builtAt") or ""), model=str(manifest.get("model") or ""),
                                 dimension=int(manifest.get("dimension") or 0))


PHRASE_STOP = ("有没有", "能不能", "哪些", "什么", "怎么", "如何", "哪里", "在哪", "支持",
               "提供", "实现", "可以", "使用", "打开", "找到", "查找", "查看", "设置", "建立",
               "制定", "开始", "完成", "保存", "删除", "修改", "管理", "生成", "功能", "入口",
               "页面", "位置", "步骤", "方法", "教程", "介绍", "系统", "学涯", "这个", "那个",
               "一下", "多少", "几个", "几种", "几道", "这里", "那里", "当前页", "本页",
               "能", "做", "用", "我", "你", "它", "想", "要", "请",
               "问", "里", "中", "上", "下", "的", "了", "是", "有", "和", "与", "或", "在",
               "吗", "呢", "吧",
               # Sentence glue: dropping it keeps the content words of a natural
               # request (把笔记导出成 -> 笔记导出) without loosening the gate.
               "把", "被", "让", "给", "从", "向", "对", "到", "成", "着", "过", "也",
               "都", "还", "就", "才", "又", "并", "及", "以", "为", "会", "该")


def _content_phrases(question: str) -> list[str]:
    """Substantive topic phrases left after generic verbs/interrogatives are removed."""
    text = str(question or "")
    for stop in sorted(PHRASE_STOP, key=len, reverse=True):
        text = text.replace(stop, " ")
    phrases = [part.strip() for part in re.split(r"[^\u4e00-\u9fffA-Za-z0-9]+", text) if part.strip()]
    return [phrase for phrase in phrases if len(phrase) >= 2][:6]


_ALLOWED_MODIFIERS = {
    "pdf", "word", "doc", "docx", "markdown", "md", "txt", "csv", "xlsx", "excel", "ppt",
    "pptx", "jpg", "jpeg", "png", "webp", "zip", "json", "html", "mp3", "wav", "mp4",
}
_UNKNOWN_FEATURE_SUFFIX_RE = re.compile(
    r"(?:功能|模式|系统|平台|工具|助手|中心|商城|直播|投影|班级|社区|会员|学院|课堂|课程|老师|ai|会员)$", re.I)


# Generic/action words alone are not substantive guide coverage.  A request
# such as 全息投影学习模式怎么开启 must not pass merely because 开启 appears.
_GENERIC_PHRASES = {
    "小涯", "学涯", "ai", "功能", "页面", "入口", "系统", "学习", "课程", "打开",
    "关闭", "开启", "导出", "导入", "上传", "下载", "删除", "保存", "修改", "设置",
    "查看", "搜索", "练习", "复习", "计划", "笔记", "错题", "资料", "知识", "模式",
    "方法", "怎么", "如何", "可以", "支持", "操作", "步骤", "流程", "教程", "应用",
    "平台", "中心", "任务", "内容", "记录", "管理", "创建", "开始", "完成", "使用",
    "获取", "查找", "生成", "进入", "返回", "切换", "选择", "添加", "移除", "编辑",
    "确认", "取消", "更多", "相关", "主要", "正常", "需要", "问题", "答案", "选项",
    "按钮", "菜单", "历史", "个人", "账户", "账号", "登录", "注册", "用", "做", "看",
    "查", "找", "弄", "搞", "改", "换", "写", "读", "点", "按", "开", "关",
}


def _substantive_phrases_allowed(phrases: list[str], corpus: str) -> bool:
    covered = [_phrase_covered(phrase, corpus) for phrase in phrases]
    substantive = [str(phrase).strip().casefold() for phrase, ok in zip(phrases, covered)
                   if ok and str(phrase).strip().casefold() not in _GENERIC_PHRASES]
    if not substantive:
        return False
    for phrase, ok in zip(phrases, covered):
        if ok:
            continue
        value = str(phrase).strip().casefold()
        if value in _ALLOWED_MODIFIERS:
            continue
        if re.fullmatch(r"[a-z0-9_.-]{1,12}", value):
            # Short ascii tokens are usually formats/qualifiers (PDF, CSV...).
            continue
        if len(value) >= 4 or _UNKNOWN_FEATURE_SUFFIX_RE.search(value):
            return False
    return True


def _phrase_covered(phrase: str, corpus: str) -> bool:
    """A topic phrase counts as covered only when most of it really exists in the guide.

    CJK runs are matched by their character bigrams: at least three fifths of
    the bigrams (and never fewer than two of them) must appear in the guide.
    Requiring one shared bigram is not enough, because a made-up feature name
    can glue onto generic words - 全息投影学习模式 shares 学习/模式 with real
    guides while the feature itself does not exist. Ascii tokens must appear as
    tokens, and a mixed phrase such as AI 画图 is only covered when both AI and
    画图 appear.
    """
    groups = re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_]{2,}", str(phrase).casefold())
    if not groups:
        return False
    for group in groups:
        if re.fullmatch(r"[a-z0-9_]{2,}", group):
            if group not in corpus:
                return False
            continue
        grams = ([group[index:index + 2] for index in range(len(group) - 1)]
                 if len(group) >= 2 else [group])
        matched = sum(1 for gram in grams if gram in corpus)
        # Integer ceil(3/5) keeps 开启深色模式 (3 of 5 grams) covered without a
        # float rounding trap, while rejecting 2-of-5 style guesses.
        needed = min(len(grams), max(2, (len(grams) * 3 + 4) // 5))
        if matched < needed:
            return False
    return True


def make_links(matches: list[dict], limit: int = 4) -> list[dict]:
    """Turn matched guide routes into clickable links; only real hashes survive."""
    links: list[dict] = []
    seen: set[str] = set()
    for match in matches:
        route = str(match.get("route") or "")
        if not _route_ok(route) or route in seen:
            continue
        seen.add(route)
        links.append({"title": _link_title(match), "hash": route})
        if len(links) >= limit:
            break
    return links
