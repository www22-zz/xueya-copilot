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
from fastapi.responses import JSONResponse

from .account_scope import account_owner
from .catalog import CATALOG_VERSION, CatalogRepository, schema_ready
from .catalog_exam import CatalogExamService, public_body
from .common import AppError, dumps, require, utc_now
from .exam_state import catalog_active_question_ids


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
        catalog = repo()
        rows = catalog.visible_courses(who)
        if request.query_params.get('summary') == '1':
            rows = [{**row, 'shelfSummary': catalog.shelf_summary(who, row['id'])} for row in rows]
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

    @router.get('/nodes')
    async def nodes(request: Request):
        authorize(request)
        who = owner(request)
        ids = request.query_params.getlist('id')
        require(0 < len(ids) <= 12 and all(0 < len(node_id) <= 200 for node_id in ids), 'INVALID_NODE_BATCH')
        catalog = repo()
        results = {}
        for node_id in dict.fromkeys(ids):
            try:
                results[node_id] = {'ok': True, **catalog.node(who, node_id)}
            except AppError as error:
                results[node_id] = {'ok': False, 'error': error.code}
        return success(results=results)

    @router.get('/nodes/{node_id}')
    async def node(request: Request, node_id: str):
        authorize(request)
        return success(**repo().node(owner(request), node_id))

    @router.get('/favorites')
    async def favorites(request: Request):
        authorize(request)
        return success(**repo().favorites(owner(request)))

    @router.post('/favorites')
    async def toggle_favorite(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        return success(**repo().toggle_favorite(owner(request),
                                                value.get('nodeId'), value.get('favorite')))

    @router.get('/review')
    async def review(request: Request):
        authorize(request)
        who = owner(request)
        payload = repo().review_questions(who, limit=int(request.query_params.get('limit', '100') or 100))
        # Another answer path must not reveal a question while a catalog paper using it is live.
        active = catalog_active_question_ids(app.state.platform.db, who)
        if active:
            for item in payload.get('questions') or []:
                if item.get('questionId') in active:
                    item['answerHidden'] = True
                    item.pop('answer', None)
                    item.pop('explanation', None)
            payload['catalogActiveQuestions'] = len(active)
        return success(**payload)

    @router.get('/mastery')
    async def mastery(request: Request):
        authorize(request)
        return success(**repo().mastery(owner(request)))

    @router.post('/review/diagnose')
    async def review_diagnose(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        attempt_id = str(value.get('attemptId') or '').strip()
        require(bool(attempt_id), 'ATTEMPT_NOT_FOUND')
        return success(attempt=repo().diagnose_attempt(owner(request), attempt_id, value))

    @router.get('/review/plan')
    async def review_plan(request: Request):
        authorize(request)
        who = owner(request)
        payload = repo().review_plan(who)
        active = catalog_active_question_ids(app.state.platform.db, who)
        if active:
            for item in payload.get('questions') or []:
                if item.get('questionId') in active:
                    item['answerHidden'] = True
                    item.pop('answer', None)
                    item.pop('explanation', None)
        return success(**payload)

    @router.get('/review/variants')
    async def review_variants(request: Request):
        authorize(request)
        question_id = str(request.query_params.get('questionId') or '').strip()
        require(bool(question_id), 'QUESTION_NOT_FOUND')
        payload = repo().review_variants(owner(request), question_id,
                                         exclude=str(request.query_params.get('exclude') or '').strip())
        return success(**payload)

    @router.get('/activity')
    async def activity_heatmap(request: Request):
        """Return real daily learning activity buckets for the unified heatmap."""
        from datetime import datetime, timedelta, timezone
        authorize(request)
        who = owner(request)
        scene_filter = str(request.query_params.get('scene') or 'all').strip().lower()
        if scene_filter not in ('all', 'exam408', 'course', 'algorithm'):
            scene_filter = 'all'
        try:
            days = int(request.query_params.get('days') or 98)
        except (TypeError, ValueError):
            days = 98
        days = max(7, min(365, days))
        try:
            # Match JS Date.getTimezoneOffset(): minutes to add to local time to get UTC (e.g. UTC+8 -> -480)
            tz_offset = int(request.query_params.get('tzOffsetMinutes') or 0)
        except (TypeError, ValueError):
            tz_offset = 0
        tz_offset = max(-840, min(840, tz_offset))
        client_tz = timezone(timedelta(minutes=-tz_offset))

        def bucket_scene(raw):
            val = str(raw or '').strip().lower()
            if val in ('exam408', 'exam', 'paper', 'past_paper', 'mock', 'mock_exam'):
                return 'exam408'
            if val in ('course', 'material', 'lesson', 'video'):
                return 'course'
            if val in ('algorithm', 'algo', 'code', 'hot100', 'practice'):
                return 'algorithm'
            return 'course'

        def to_local_day(ts):
            if not ts:
                return None
            text = str(ts).strip()
            try:
                if text.endswith('Z'):
                    text = text[:-1] + '+00:00'
                dt = datetime.fromisoformat(text)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(client_tz).date().isoformat()
            except ValueError:
                return text[:10] if len(text) >= 10 and text[4] == '-' and text[7] == '-' else None

        today = datetime.now(client_tz).date()
        start_date = today - timedelta(days=days - 1)
        start_key = start_date.isoformat()
        buckets = {}
        for i in range(days):
            key = (start_date + timedelta(days=i)).isoformat()
            buckets[key] = {'date': key, 'points': 0, 'attempts': 0, 'papers': 0, 'lessons': 0, 'retries': 0}

        db = app.state.platform.db
        if schema_ready(db):
            for row in db.all('SELECT scene, created_at FROM attempts WHERE owner_id=?', (who,)):
                sc = bucket_scene(row.get('scene'))
                if scene_filter != 'all' and sc != scene_filter:
                    continue
                key = to_local_day(row.get('created_at'))
                if key in buckets:
                    buckets[key]['attempts'] += 1
                    buckets[key]['points'] += 1

            if scene_filter in ('all', 'exam408'):
                for row in db.all("SELECT submitted_at FROM papers WHERE owner_id=? AND status='submitted' AND submitted_at IS NOT NULL", (who,)):
                    key = to_local_day(row.get('submitted_at'))
                    if key in buckets:
                        buckets[key]['papers'] += 1
                        buckets[key]['points'] += 5

            for row in db.all('SELECT scene, action, effective_at, created_at FROM learning_events WHERE owner_id=?', (who,)):
                sc = bucket_scene(row.get('scene'))
                if scene_filter != 'all' and sc != scene_filter:
                    continue
                key = to_local_day(row.get('effective_at') or row.get('created_at'))
                if key not in buckets:
                    continue
                action = str(row.get('action') or '').strip().lower()
                if 'lesson' in action or 'chapter' in action or 'complete' in action or 'read' in action:
                    buckets[key]['lessons'] += 1
                    buckets[key]['points'] += 2
                elif 'retry' in action or 'review' in action:
                    buckets[key]['retries'] += 1
                    buckets[key]['points'] += 1

        day_list = list(buckets.values())
        for item in day_list:
            pts = item['points']
            item['level'] = 0 if pts <= 0 else (1 if pts <= 3 else (2 if pts <= 7 else (3 if pts <= 13 else 4)))
        active_days = sum(1 for d in day_list if d['points'] > 0)
        total_points = sum(d['points'] for d in day_list)
        total_attempts = sum(d['attempts'] for d in day_list)
        total_papers = sum(d['papers'] for d in day_list)
        streak = 0
        for d in reversed(day_list):
            if d['points'] > 0:
                streak += 1
            else:
                break
        return success(
            scene=scene_filter,
            days=day_list,
            totalDays=days,
            activeDays=active_days,
            totalPoints=total_points,
            totalAttempts=total_attempts,
            totalPapers=total_papers,
            streak=streak,
            weights={'attempt': 1, 'retry': 1, 'lesson': 2, 'paper': 5},
        )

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

    @router.get('/exam-frequency')
    async def exam_frequency(request: Request):
        authorize(request)
        return success(**repo().exam_frequency())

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
        account = owner(request)
        service = exams()
        library = service.mock_library(account) if request.query_params.get('library') == '1' else {}
        return success(exams=service.list(account), **library)

    @router.post('/exams')
    async def create_exam(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        if 'operationId' in value:
            return success(task=exams().generate_named_standard(owner(request), value))
        try:
            paper = exams().create_standard(owner(request), seed=value.get('seed'))
        except AppError as error:
            gaps = getattr(error, 'gaps', None)
            if gaps is None:
                raise
            # Truthful shortage report: which blueprint slots cannot be filled from the
            # published pool. No partial paper is ever written when this happens.
            return JSONResponse({'ok': False, 'error': error.code, 'gaps': gaps}, status_code=409)
        return success(paper=paper)

    @router.get('/exams/ai/templates')
    async def ai_templates(request: Request):
        authorize(request)
        return success(templates=exams().ai_templates())

    @router.post('/exams/ai')
    async def create_ai_exam(request: Request):
        authorize(request)
        value = await json_body(request, 4096)
        return success(paper=exams().clone_ai_template(owner(request), str(value.get('templateId') or '')))

    @router.get('/past-papers')
    async def past_papers(request: Request):
        authorize(request)
        return success(papers=exams().past_papers(owner(request)))

    @router.get('/past-papers/records')
    async def past_training_records(request: Request):
        authorize(request)
        return success(records=exams().past_training_records(owner(request)))

    @router.delete('/past-papers/records/{paper_id}')
    async def remove_past_record(request: Request, paper_id: str):
        authorize(request)
        exams().remove_past_record(owner(request), paper_id)
        return success()

    @router.get('/past-papers/{year}')
    async def past_paper(request: Request, year: int):
        authorize(request)
        return success(**exams().past_paper_questions(owner(request), year))

    @router.get('/past-papers/{year}/records')
    async def past_records(request: Request, year: int):
        authorize(request)
        return success(**exams().past_records(owner(request), year))

    @router.post('/past-papers/{year}/start')
    async def start_past_paper(request: Request, year: int):
        authorize(request)
        return success(paper=exams().clone_past_paper(owner(request), year))

    @router.get('/exams/{paper_id}')
    async def get_exam(request: Request, paper_id: str):
        authorize(request)
        return success(paper=exams().get(owner(request), paper_id))

    @router.delete('/exams/{paper_id}')
    async def remove_exam(request: Request, paper_id: str):
        authorize(request)
        exams().remove_mock_paper(owner(request), paper_id)
        return success()

    @router.post('/exams/{paper_id}/retry')
    async def retry_exam(request: Request, paper_id: str):
        authorize(request)
        return success(paper=exams().retry_mock_paper(owner(request), paper_id))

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

    @router.post('/exams/{paper_id}/ai-score')
    async def ai_score_exam(request: Request, paper_id: str):
        authorize(request)
        who = owner(request)
        service = exams()
        paper = service.get(who, paper_id)
        require(paper['status'] == 'submitted', 'EXAM_NOT_SUBMITTED')
        from .agent import parse_model_json
        result = paper.get('result') or {}
        by_id = {}
        for item in result.get('questions') or []:
            question_id = item.get('questionId')
            require(isinstance(question_id, str) and question_id not in by_id, 'EXAM_RESULT_INCONSISTENT')
            by_id[question_id] = item
        rows = app.state.platform.db.all(
            'SELECT pq.position,pq.question_id,pq.body_snapshot,pa.rubric_json '
            'FROM paper_questions pq JOIN paper_answers pa ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
            'WHERE pq.paper_id=? ORDER BY pq.position', (paper_id,))
        provider = app.state.agent.model
        scope = app.state.platform.scope('course-default')
        scores = []
        calls = 0
        for row in rows:
            body = json.loads(row['body_snapshot'])
            if body.get('type') not in ('short', 'comprehensive'):
                continue
            rubric = json.loads(row['rubric_json']) if row['rubric_json'] else []
            require(isinstance(rubric, list) and rubric, 'RUBRIC_POINTS_MISMATCH')
            item = by_id.get(row['question_id'])
            require(item is not None, 'EXAM_RESULT_MISSING')
            parts = [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points'),
                      'reference': part.get('reference')} for part in rubric if isinstance(part, dict)]
            value = {'question': body.get('prompt'), 'parts': parts, 'studentAnswer': item.get('answer')}
            messages = [
                {'role': 'system', 'content': '你是严格的 408 阅卷人。依据参考评分点给每个小问打分，不得超出小问分值；只输出 JSON。'},
                {'role': 'user', 'content': '请按评分点评分，输出 {"parts":[{"id":"p1","score":0,"feedback":"..."}],"feedback":"..."}。评分点、参考答案与学生作答：' + json.dumps(value, ensure_ascii=False)}]
            response = await provider.generate(messages, scope=scope, temperature=0, timeout=120,
                                               max_output_tokens=4096, response_format={'type': 'json_object'},
                                               thinking={'type': 'disabled'})
            calls += 1
            parsed = parse_model_json(response['content'])
            require(isinstance(parsed, dict) and isinstance(parsed.get('parts'), list), 'AI_INVALID_RESPONSE')
            scores.append({'questionId': row['question_id'], 'parts': parsed['parts'],
                           'feedback': str(parsed.get('feedback') or '')[:800]})
        if not calls:
            return success(paper=paper, calls=0, note='no short questions to score')
        # One authoritative transaction writes per-part, per-question, subject and total
        # scores plus attempt/part evidence together; a failure leaves the old report intact.
        return success(paper=service.apply_ai_scores(who, paper_id, scores, model_calls=calls), calls=calls)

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
        who = owner(request)
        question_id = value.get('questionId')
        if isinstance(question_id, str) and question_id in catalog_active_question_ids(app.state.platform.db, who):
            raise AppError('EXAM_ANSWER_FORBIDDEN')
        return success(attempt=repo().submit_attempt(who, value))

    @router.get('/attempts/{attempt_id}')
    async def read_attempt(request: Request, attempt_id: str):
        authorize(request)
        return success(attempt=repo().get_attempt(owner(request), attempt_id))

    @router.get('/papers/{paper_id}')
    async def paper(request: Request, paper_id: str):
        authorize(request)
        payload = repo().paper(owner(request), paper_id)
        for item in payload.get('questions') or []:
            item['body'] = public_body(item.get('body'))
        return success(paper=payload)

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
