"""Request-local monotonic timings; logs contain no prompts, keys or source text."""
from contextvars import ContextVar
from time import perf_counter
import json
import logging
from uuid import uuid4

current_timing = ContextVar('qa_timing', default=None)

# Upstream usage keys differ between providers; keep one canonical counter per
# field so the summary is stable for the frontend and the QA log.
_USAGE_FIELDS = {
    'prompt_tokens': 'prompt_tokens',
    'promptTokens': 'prompt_tokens',
    'input_tokens': 'prompt_tokens',
    'inputTokens': 'prompt_tokens',
    'completion_tokens': 'output_tokens',
    'completionTokens': 'output_tokens',
    'output_tokens': 'output_tokens',
    'outputTokens': 'output_tokens',
    'repairs': 'repairs',
    'review_calls': 'review_calls',
    'reviewCalls': 'review_calls',
    'cache_hits': 'cache_hits',
    'cacheHits': 'cache_hits',
}


class ResponseTiming:
    def __init__(self):
        self.started = perf_counter()
        self.request_id = str(uuid4())
        self.http_path = None
        self.milestones = {}
        self.model_timeline = []
        self.route = 'workflow'
        self.phases = {}
        self.active = None
        self.last_stage = None
        self.first_content = None
        self.first_token = None
        self.first_draft = None
        self.model_ms = 0.0
        self.model_calls = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.repairs = 0
        self.review_calls = 0
        self.cache_hits = 0
        self.embedding_calls = 0
        self.query_cache_hits = 0
        self.rag_calls = 0
        self.tool_calls = 0
        self.retrieval_status = None
        self.source_count = 0
        self.decision_ms = None
        self.cancelled = False
        self.web_calls = 0
        self.classification_calls = 0
        self.planner = False
        self.failure = None

    def elapsed(self):
        return (perf_counter()-self.started)*1000

    def mark(self, name):
        self.milestones.setdefault(name, round(self.elapsed(), 2))

    def model_start(self):
        row = {'queueStartedMs': round(self.elapsed(), 2)}
        self.model_timeline.append(row)
        return row

    def model_mark(self, row, name):
        if row is not None:
            row.setdefault(name, round(self.elapsed(), 2))

    def note_usage(self, usage):
        """Accumulate integer counters from a provider usage dict; ignore the rest."""
        if not isinstance(usage, dict):
            return
        for key, value in usage.items():
            field = _USAGE_FIELDS.get(key)
            if field is not None and type(value) is int:
                setattr(self, field, getattr(self, field)+value)

    def phase(self, event):
        if event.get('type') != 'workflow':
            if event.get('type') == 'content' and self.first_content is None:
                self.first_content = self.elapsed()
            if event.get('type') == 'draft' and self.first_draft is None:
                self.first_draft = self.elapsed()
            return
        stage, now = event.get('stage'), perf_counter()
        if stage == 'tool':
            return
        self.last_stage = stage
        if self.active and self.active[0] != stage:
            name, start = self.active
            self.phases[name] = self.phases.get(name, 0)+(now-start)*1000
            self.active = None
        if event.get('status') == 'running' and self.active is None:
            self.active = (stage, now)
        elif event.get('status') != 'running' and self.active and self.active[0] == stage:
            self.phases[stage] = self.phases.get(stage, 0)+(now-self.active[1])*1000
            self.active = None

    def snapshot(self):
        phases = dict(self.phases)
        if self.active:
            name, start = self.active
            phases[name] = phases.get(name, 0)+(perf_counter()-start)*1000
        active_stage = self.active[0] if self.active else self.last_stage
        return {'route': self.route, 'totalMs': round(self.elapsed(), 2),
                'requestId': self.request_id, 'milestonesMs': dict(self.milestones),
                'modelTimeline': [dict(row) for row in self.model_timeline],
                'firstContentMs': round(self.first_content, 2) if self.first_content is not None else None,
                'firstDraftMs': round(self.first_draft, 2) if self.first_draft is not None else None,
                'firstModelTokenMs': round(self.first_token, 2) if self.first_token is not None else None,
                'modelMs': round(self.model_ms, 2), 'modelCalls': self.model_calls,
                'llmCalls': self.model_calls,
                'promptTokens': self.prompt_tokens, 'outputTokens': self.output_tokens,
                'repairs': self.repairs, 'reviewCalls': self.review_calls, 'cacheHits': self.cache_hits,
                'embeddingCalls': self.embedding_calls, 'queryCacheHits': self.query_cache_hits,
                'ragCalls': self.rag_calls, 'toolCalls': self.tool_calls,
                'retrievalStatus': self.retrieval_status, 'sourceCount': self.source_count,
                'decisionMs': round(self.decision_ms, 2) if self.decision_ms is not None else None,
                'cancelled': self.cancelled,
                'webCalls': self.web_calls,
                'classificationCalls': self.classification_calls, 'planner': self.planner,
                'failure': self.failure, 'activeStage': active_stage,
                'phasesMs': {k: round(v, 2) for k, v in phases.items()}}


class QATimingMiddleware:
    """Correlate request, upstream, SSE, and cleanup without logging user content."""

    paths = frozenset(('/api/agent/stream', '/api/agent', '/api/ai/stream', '/api/ai',
                       '/api/learning/space/companion/stream', '/api/learning/space/companion/chat'))

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope.get('method') != 'POST' or scope.get('path') not in self.paths:
            return await self.app(scope, receive, send)
        timing = ResponseTiming()
        timing.http_path = scope['path']
        timing.route = 'companion' if '/companion/' in timing.http_path else 'workflow'
        timing.mark('httpReceived')
        token = current_timing.set(timing)
        status = None

        async def timed_send(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
                message = {**message, 'headers': [*message.get('headers', []),
                           (b'x-request-id', timing.request_id.encode('ascii'))]}
                timing.mark('httpResponseStarted')
            elif message['type'] == 'http.response.body':
                body = message.get('body', b'')
                if body:
                    timing.mark('firstHttpBody')
                # Frames are serialized as one data line in the two chat routes.
                # Record when the actual projected body reaches the ASGI send boundary.
                if body.startswith(b'data: {"type":"content",'):
                    timing.mark('firstSseBodySent')
                if body.startswith(b'data: {"type":"done",'):
                    timing.mark('sseDoneSent')
                if not message.get('more_body', False):
                    timing.mark('httpResponseCompleted')
            await send(message)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            timing.mark('cleanupCompleted')
            # Production uvicorn is intentionally warning-only. Use a dedicated
            # record for each QA request even at that production log level.
            logging.getLogger('uvicorn.error').warning('qa_request %s', json.dumps(
                {'path': timing.http_path, 'httpStatus': status, **timing.snapshot()},
                ensure_ascii=False, separators=(',', ':')))
            current_timing.reset(token)
