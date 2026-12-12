"""Stage 01 catalog HTTP surface (additive; existing contracts unchanged).

Mounted only when XUEYA_CATALOG_ENABLED=1 and the explicit catalog schema has been
applied. Personal resources are scoped by the server-authenticated account owner; a
client-supplied owner id is never accepted.
"""
from __future__ import annotations

import json
import re
import secrets

from fastapi import APIRouter, Request

from .account_scope import account_owner
from .catalog import CATALOG_VERSION, CatalogRepository, schema_ready
from .catalog_exam import CatalogExamService
from .common import require


def install_catalog(app):
    from .app import json_body, success
    router = APIRouter(prefix='/api/learning/space/catalog')

    def authorize(request: Request):
        require(bool(re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", request.headers.get("host", ""))),
                'ORIGIN_FORBIDDEN')
        supplied = request.headers.get('origin')
        require(not supplied or supplied == str(request.base_url).rstrip('/'), 'ORIGIN_FORBIDDEN')
        require(secrets.compare_digest(request.headers.get('x-xueya-token', ''), app.state.token), 'AUTH_REQUIRED')

    def owner(request: Request) -> str:
        account = getattr(app.state, 'account', None)
        if account is not None and account.record():
            require(account.authorized(request), 'AUTH_REQUIRED')
            record = account.current(request)
            require(record is not None, 'AUTH_REQUIRED')
            return account_owner(record)
        return 'local-user'

    def repo() -> CatalogRepository:
        return CatalogRepository(app.state.platform.db).ensure_schema()

    @router.get('/status')
    async def status(request: Request):
        authorize(request)
        catalog = repo()
        counts = {}
        for table in ('course_catalog', 'knowledge_nodes', 'questions', 'question_versions', 'papers',
                      'attempts', 'content_sources'):
            counts[table] = app.state.platform.db.one(f'SELECT COUNT(*) n FROM "{table}"')['n']
        return success(schemaVersion=CATALOG_VERSION, counts=counts)

    @router.get('/courses')
    async def courses(request: Request):
        authorize(request)
        who = owner(request)
        rows = repo().visible_courses(who)
        return success(courses=[{**row,
                                 'published': row['visibility'] == 'public' and row['status'] == 'published',
                                 'catalogOnly': row['kind'] == 'video_catalog'} for row in rows])

    @router.get('/courses/{course_id}')
    async def course(request: Request, course_id: str):
        authorize(request)
        return success(course=repo().course(owner(request), course_id))

    @router.get('/courses/{course_id}/graph')
    async def graph(request: Request, course_id: str):
        authorize(request)
        return success(**repo().graph(owner(request), course_id))

    @router.get('/nodes/{node_id}')
    async def node(request: Request, node_id: str):
        authorize(request)
        return success(**repo().node(owner(request), node_id))

    @router.get('/courses/{course_id}/programming')
    async def course_programming(request: Request, course_id: str):
        authorize(request)
        from pathlib import Path
        import json as _json
        path = Path(__file__).with_name('data') / 'redesign' / 'courses' / 'data-structures.json'
        require(path.is_file(), 'COURSE_CONTENT_NOT_BUILT')
        value = _json.loads(path.read_text(encoding='utf-8'))
        if value.get('course', {}).get('id') != course_id:
            return success(programming=[], note='该课程暂无编程实践内容')
        return success(programming=value.get('programming') or [], note=value.get('programmingNote'))

    @router.get('/courses/{course_id}/questions')
    async def course_questions(request: Request, course_id: str):
        authorize(request)
        return success(**repo().course_questions(owner(request), course_id))

    @router.get('/courses/{course_id}/progress')
    async def course_progress(request: Request, course_id: str):
        authorize(request)
        return success(**repo().course_progress(owner(request), course_id))

    @router.get('/exam-index')
    async def exam_index(request: Request):
        authorize(request)
        from pathlib import Path
        path = Path(__file__).with_name('data') / 'redesign' / 'exam408-index.json'
        require(path.is_file(), 'EXAM_INDEX_NOT_BUILT')
        import json as _json
        value = _json.loads(path.read_text(encoding='utf-8'))
        year = request.query_params.get('year') or ''
        entries = value.get('entries') or []
        if year:
            entries = [item for item in entries if item.get('year') == year]
        return success(version=value.get('version'), years=value.get('years'), sourcePolicy=value.get('sourcePolicy'),
                       entries=entries)

    @router.get('/exam/questions')
    async def exam_pool(request: Request):
        authorize(request)
        return success(**repo().exam_questions(owner(request), subject=request.query_params.get('subject', ''),
                                               qtype=request.query_params.get('type', ''),
                                               topic=request.query_params.get('topic', ''),
                                               limit=int(request.query_params.get('limit', '60') or 60)))

    def exams():
        return CatalogExamService(app.state.platform.db)

    @router.get('/exams')
    async def list_exams(request: Request):
        authorize(request)
        return success(exams=exams().list(owner(request)))

    @router.post('/exams')
    async def create_exam(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        return success(paper=exams().create_standard(owner(request), seed=value.get('seed')))

    @router.get('/exams/ai/templates')
    async def ai_templates(request: Request):
        authorize(request)
        return success(templates=exams().ai_templates())

    @router.post('/exams/ai')
    async def create_ai_exam(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        return success(paper=exams().clone_ai_template(owner(request), str(value.get('templateId') or '')))

    @router.get('/exams/{paper_id}')
    async def get_exam(request: Request, paper_id: str):
        authorize(request)
        return success(paper=exams().get(owner(request), paper_id))

    @router.post('/exams/{paper_id}/start')
    async def start_exam(request: Request, paper_id: str):
        authorize(request)
        return success(paper=exams().start(owner(request), paper_id))

    @router.post('/exams/{paper_id}/answers')
    async def save_exam_answers(request: Request, paper_id: str):
        authorize(request)
        value = await json_body(request, 524288)
        return success(paper=exams().save_answers(owner(request), paper_id, value.get('answers') or {}))

    @router.post('/exams/{paper_id}/submit')
    async def submit_exam(request: Request, paper_id: str):
        authorize(request)
        value = await json_body(request, 524288)
        return success(paper=exams().submit(owner(request), paper_id, value.get('selfScores')))

    @router.get('/exams/{paper_id}/report')
    async def exam_report(request: Request, paper_id: str):
        authorize(request)
        return success(paper=exams().report(owner(request), paper_id))

    @router.get('/questions/{question_id}')
    async def question(request: Request, question_id: str):
        authorize(request)
        return success(question=repo().visible_question(owner(request), question_id, include_answer=False))

    @router.post('/attempts')
    async def create_attempt(request: Request):
        authorize(request)
        value = await json_body(request, 65536)
        return success(attempt=repo().submit_attempt(owner(request), value))

    @router.get('/attempts/{attempt_id}')
    async def read_attempt(request: Request, attempt_id: str):
        authorize(request)
        return success(attempt=repo().get_attempt(owner(request), attempt_id))

    @router.get('/papers/{paper_id}')
    async def paper(request: Request, paper_id: str):
        authorize(request)
        return success(paper=repo().paper(owner(request), paper_id))

    @router.get('/sources/{source_id}')
    async def source(request: Request, source_id: str):
        authorize(request)
        who = owner(request)
        catalog = repo()
        row = catalog.db.one('SELECT * FROM content_sources WHERE id=?', (source_id,))
        require(row is not None, 'SOURCE_NOT_FOUND')
        require(row['owner_id'] is None or row['owner_id'] == who, 'SOURCE_FORBIDDEN')
        payload = {key: row[key] for key in ('id', 'owner_id', 'title', 'url', 'publisher', 'accessed_at',
                                             'version', 'license_status', 'scope', 'note', 'created_at')}
        if row['owner_id'] is None:
            payload.pop('owner_id', None)
        return success(source=payload)

    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
    return app
