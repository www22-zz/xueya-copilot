"""Opt-in registration for E's existing FastAPI host, using its auth/lifespan/storage.

E can call install_rag(app) once after create_app; no schema migration is needed.
For isolated integration: uvicorn backend.xueya.rag_http:create_rag_app --factory.
"""
from contextlib import asynccontextmanager
import os
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import Response
from urllib.parse import quote

from .app import body, connected_work, create_app, json_body, success
from .common import require
from .document_limits import document_limit
from .rag_api import ApiSettings, EmbeddingProvider, OcrProvider, RerankProvider
from .rag_service import RagService
from .rag_moark import MinerUProvider, OpenAICompatEmbeddingProvider, QwenEmbeddingProvider


SHARED_EMBEDDING_FIELDS = (
    'RAG_EMBEDDING_API_KEY', 'RAG_EMBEDDING_PROVIDER', 'RAG_EMBEDDING_MODEL',
    'RAG_EMBEDDING_BASE_URL', 'RAG_EMBEDDING_DIMENSION', 'RAG_EMBEDDING_REVISION',
    'RAG_EMBEDDING_TIMEOUT_SECONDS',
)


def read_env_file(file):
    values = {}
    if file.exists():
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values.setdefault(key.strip(), value.strip().strip("\"'"))
    return values


def configured_service(platform, root, *, connection_reuse=False, query_cache=False,
                       query_cache_ttl=600.0, query_cache_max_entries=128):
    env = {**read_env_file(root / '.env'), **os.environ}
    # Optional team credentials are provisioned separately and stay outside Git.
    # Use the whole provider group, so a blank local template cannot mix providers.
    if not env.get('RAG_EMBEDDING_API_KEY') and env.get('XUEYA_SHARED_EMBEDDING', '1') != '0':
        shared = read_env_file(root / '.env.team-embedding')
        env.update({key: shared[key] for key in SHARED_EMBEDDING_FIELDS if key in shared})
    def settings(prefix, default_url, dimension=1024):
        key, model = env.get(prefix+"_API_KEY", ""), env.get(prefix+"_MODEL", "")
        if not key or not model:
            return None
        return ApiSettings(key=key, model=model, base_url=env.get(prefix+"_BASE_URL", default_url),
                           dimension=int(env.get(prefix+"_DIMENSION", str(dimension))), revision=env.get(prefix+"_REVISION", "1"),
                           timeout=float(env.get(prefix+"_TIMEOUT_SECONDS", "45")))
    embedding_kind, ocr_kind = env.get("RAG_EMBEDDING_PROVIDER", "jina"), env.get("RAG_OCR_PROVIDER", "mistral")
    require(embedding_kind in ("jina", "moark-qwen", "openai-compatible"), "INVALID_EMBEDDING_PROVIDER")
    require(ocr_kind in ("mistral", "moark-mineru"), "INVALID_OCR_PROVIDER")
    default_emb_url = (
        "https://api.moark.com/v1" if embedding_kind == "moark-qwen"
        else "https://opencode.ai/inference/go/openai/v1" if embedding_kind == "openai-compatible"
        else "https://api.jina.ai/v1"
    )
    default_emb_dim = (4096 if "8b" in env.get("RAG_EMBEDDING_MODEL", "").lower() else 2048) if embedding_kind in ("moark-qwen", "openai-compatible") else 1024
    embedding = settings("RAG_EMBEDDING", default_emb_url, default_emb_dim)
    rerank = settings("RAG_RERANK", "https://api.jina.ai/v1")
    ocr = settings("RAG_OCR", "https://api.moark.com/v1" if ocr_kind == "moark-mineru" else "https://api.mistral.ai/v1")
    emb_provider = None
    if embedding:
        if embedding_kind == "moark-qwen":
            emb_provider = QwenEmbeddingProvider(platform, embedding, name="moark-qwen-embedding")
        elif embedding_kind == "openai-compatible":
            emb_provider = OpenAICompatEmbeddingProvider(platform, embedding, name="openai-embedding")
        else:
            emb_provider = EmbeddingProvider(platform, embedding, name="jina-embedding")
    rag = RagService(platform, embedding=emb_provider,
                     rerank=RerankProvider(platform, rerank, name="jina-rerank") if rerank else None,
                     ocr=(MinerUProvider(platform, ocr, name="moark-mineru-ocr") if ocr_kind == "moark-mineru" else OcrProvider(platform, ocr, name="mistral-ocr")) if ocr else None)
    for provider in (rag.embedding, rag.rerank, rag.ocr):
        if provider is not None:
            provider.reuse_http = bool(connection_reuse)
    if query_cache and rag.embedding is not None:
        from .embedding_cache import EmbeddingQueryCache
        dimension = getattr(getattr(rag.embedding, "settings", None), "dimension", None)
        rag.embedding.query_cache = EmbeddingQueryCache(ttl=query_cache_ttl,
                                                       max_entries=query_cache_max_entries,
                                                       dimension=dimension)
    return rag


def install_rag(app, *, service_factory=None):
    if getattr(app.state, "rag_installed", False):
        if service_factory:
            app.state.rag_service_factory = service_factory
        return app
    app.state.rag_installed = True
    app.state.rag_service_factory = service_factory
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(host):
        async with previous(host):
            require(host.state.platform is not None, "RAG_REQUIRES_PLATFORM")
            factory = host.state.rag_service_factory
            config = host.state.config
            host.state.rag = (factory(host.state.platform) if factory else configured_service(
                host.state.platform, config.root,
                connection_reuse=getattr(config, "embedding_connection_reuse", False),
                query_cache=getattr(config, "embedding_query_cache", False),
                query_cache_ttl=getattr(config, "embedding_query_cache_ttl", 600.0),
                query_cache_max_entries=getattr(config, "embedding_query_cache_max_entries", 128)))
            if hasattr(host.state.rag, "configure_optimization"):
                host.state.rag.configure_optimization(
                    snapshot_cache=getattr(config, "retrieval_snapshot_cache", False),
                    parallel_retrieval=getattr(config, "retrieval_parallel", False))
            try:
                yield
            finally:
                for provider in (getattr(host.state.rag, "embedding", None), getattr(host.state.rag, "rerank", None), getattr(host.state.rag, "ocr", None)):
                    closer = getattr(provider, "aclose", None)
                    if callable(closer):
                        try:
                            await closer()
                        except Exception:
                            pass
    app.router.lifespan_context = lifespan
    router = APIRouter(prefix="/api/platform/rag")

    def service(request):
        require(secrets.compare_digest(request.headers.get("x-xueya-token", ""), app.state.token), "AUTH_REQUIRED")
        return app.state.rag

    @router.api_route("/{operation}", methods=["GET", "POST"])
    async def route(operation: str, request: Request):
        rag = service(request)
        binary = operation == "upload"
        value = ({"buffer": await body(request, document_limit(request.query_params.get('name')))} if binary else await json_body(request, 524288)) if request.method == "POST" else {}
        q = request.query_params
        scope = rag.p.scope((q.get("courseId") or "course-default") if binary or request.method == "GET" else value.get("courseId", "course-default"))
        post = request.method == "POST"
        if operation == "capabilities" and not post:
            return success(capabilities={"formats": ["txt", "md", "pdf", "docx", "pptx"], "embedding": bool(rag.embedding), "ocr": bool(rag.ocr), "rerank": bool(rag.rerank), "index": "exact-cosine", "storage": "sqlite-entities", "inference": "external-api-only"})
        if operation == "upload" and post:
            return success(job=rag.upload(scope, value["buffer"], q.get("name"), request.headers.get("idempotency-key"), previous_document_id=q.get("previousDocumentId")))
        if operation in ("parse", "ocr", "index") and post:
            require(type(value.get("version")) is int and value["version"] > 0, "INVALID_VERSION")
            return success(job=rag.submit(scope, "rag-"+operation, value.get("documentId"), value.get("idempotencyKey"), expected_version=value["version"], pages=value.get('pages')))
        if operation == "search" and post:
            allowed = {"courseId", "query", "history", "newTopic", "documentIds", "section", "mode", "budget", "limit", "libraryScope"}
            require(not set(value)-allowed and isinstance(value.get("history", []), list) and len(value.get("history", [])) <= 12 and type(value.get("newTopic", False)) is bool, "INVALID_SEARCH")
            from .rag_scope_adapter import ScopeAdapter
            adapter = ScopeAdapter(rag.p, scope.user_id)
            options = {"history": value.get("history", []), "new_topic": value.get("newTopic", False),
                       "section": value.get("section"), "mode": value.get("mode", "hybrid"),
                       "budget": value.get("budget", 2000), "limit": value.get("limit", 6)}
            if "libraryScope" in value:
                from .personal_library_search import PersonalLibrarySearch, normalize_library_scope
                require(value.get("documentIds") is None, "INVALID_LIBRARY_SCOPE")
                selection = normalize_library_scope(value["libraryScope"])
                search = PersonalLibrarySearch(rag.p, scope.user_id)
                work = search.search(rag, scope.course_id, value.get("query"), selection=selection, **options)
            else:
                work = adapter.search(rag, scope.course_id, value.get("query"),
                                      document_ids=value.get("documentIds"), **options)
            evidence = await connected_work(request, work)
            from .rag_scope_adapter import public_api_value
            return success(evidence=public_api_value(rag.p,evidence,scope.course_id))
        if operation == "read" and not post:
            from .rag_scope_adapter import ScopeAdapter, is_platform_source, public_source_projection
            source_id = q.get("sourceId")
            adapter = ScopeAdapter(rag.p, scope.user_id)
            origin, original = adapter.resolve_source(source_id, scope.course_id)
            source = adapter.read(rag, source_id, scope.course_id)
            doc = rag.document(origin, source.get('documentId'), active=True) if source.get('documentId') else None
            context = rag.context(origin, original)
            public_platform = is_platform_source(source, origin, doc)
            safe_source = public_source_projection(source, public_platform)
            if not public_platform:
                for field in ('start', 'end', 'blockId'):
                    if field in source:
                        safe_source[field] = source[field]
            parent = context.get('parent') or {}
            safe_parent = {key: parent[key] for key in ('id', 'type', 'text', 'start', 'end', 'page') if key in parent}
            original_info = context.get('original') or {}
            safe_original = {key: original_info[key] for key in ('documentId', 'page') if key in original_info}
            return success(source=safe_source, parent=safe_parent, original=safe_original)
        if operation == "validate" and post:
            from .rag_scope_adapter import ScopeAdapter
            adapter = ScopeAdapter(rag.p, scope.user_id)
            citation = value.get("citation")
            try:
                valid = adapter.validate_citation(rag, citation, scope.course_id)
            except Exception:
                valid = False
            return success(valid=valid)
        if operation == "export" and not post:
            from .rag_scope_adapter import public_api_value
            return success(**public_api_value(rag.p, rag.export(scope, q.get("documentId")), scope.course_id))
        if operation == "original" and not post:
            doc = rag.document(scope, q.get("documentId"), active=True)
            return Response(rag.p.files.read(doc["fileHash"]), media_type="application/octet-stream", headers={"Content-Disposition": "attachment; filename*=UTF-8''"+quote(doc["name"], safe="")})
        if operation == "correct" and post:
            require(type(value.get("version")) is int and value["version"] > 0, "INVALID_VERSION")
            return success(**rag.correct(scope, value.get("documentId"), value["version"], value.get("blockId"), value.get("replacement"), value.get("reason")))
        if operation == "remove" and post:
            require(type(value.get("version")) is int and value["version"] > 0, "INVALID_VERSION")
            return success(**rag.remove(scope, value.get("documentId"), value["version"]))
        require(False, "NOT_FOUND")

    # Existing host has catch-all API/static routes. Registration must precede those.
    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
    return app


def create_rag_app():
    return install_rag(create_app())
