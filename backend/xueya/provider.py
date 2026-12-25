"""DeepSeek transport over the host's limiter, execution budget and invocation ledger."""
from __future__ import annotations
import asyncio
import json
from time import monotonic, perf_counter
from .qa_latency import current_timing
from contextlib import asynccontextmanager
from uuid import uuid4
import httpx
from .common import AppError, digest, dumps, require, utc_now
from .rag_api import api_permit_held
from .execution_budget import budget_scope, current_budget


class DeepSeekProvider:
    # Native OpenAI-compatible tool calling is advertised only on the verified
    # text provider adapter; other providers/wrappers keep their old behavior.
    supports_native_tools = True

    def __init__(self, config, platform=None, transport=None):
        self.config, self.platform, self.transport = config, platform, transport
        self._shared_client = None

    @asynccontextmanager
    async def invocation(self, messages, scope, *, capability='text', model=None, max_output_tokens=None,
                         request_identity=None, provider_name='deepseek'):
        if capability == 'text' and any(isinstance(m.get('content'), list) and any(isinstance(p, dict) and p.get('type') == 'image_url' for p in m['content']) for m in messages):
            capability = 'image'
        require(bool(request_identity or self.config.api_key), 'AI_UNAVAILABLE')
        output_limit = max_output_tokens if max_output_tokens is not None else self.config.max_output_tokens
        require(type(output_limit) is int and 0 < output_limit <= self.config.max_output_tokens, 'AI_OUTPUT_BUDGET_EXCEEDED')
        with budget_scope(self.config) as budget:
            request_id, release = None, None
            timing, model_started = current_timing.get(), None
            timeline = timing.model_start() if timing else None
            state = {'usage': None, 'complete': False, 'usable': False, 'finishReason': None, 'outputLimit': output_limit}
            state['timeline'] = timeline
            if self.platform:
                try:
                    if api_permit_held(self.platform):
                        release = (lambda: None)
                    else:
                        # Queue instead of failing instantly; timeout <= 0 keeps the
                        # legacy fail-fast API_BUSY contract for existing callers.
                        release = await self.platform.resources.acquire_wait('api', getattr(self.config, 'api_queue_timeout', 0.0), purpose='text')
                    require(release is not None, 'API_BUSY')
                except BaseException as error:
                    if timing:
                        timing.model_mark(timeline, 'queueFailedMs')
                        timeline['errorType'] = type(error).__name__
                    raise
            if timing:
                timing.model_mark(timeline, 'queueAcquiredMs')
            try:
                state['reservedCost'] = budget.model(messages, output_limit, capability=capability, model=model or self.config.model)
                if self.platform:
                    request_id = str(uuid4())
                    self.platform.db.execute('INSERT INTO invocations(id,user_id,course_id,status,provider,request_hash,at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                        (request_id, scope.user_id, scope.course_id, 'pending', provider_name, digest(messages), utc_now(), utc_now()))
                    from .invocation_context import attach_invocation
                    attach_invocation(self.platform, scope, request_id, capability=capability, model=model or self.config.model,
                                      base_url=self.config.base_url, key=self.config.api_key, identity=request_identity)
                if timing:
                    model_started = perf_counter()
                    timing.model_calls += 1
                    if request_id:
                        timeline['invocationId'] = request_id
                yield state
            except Exception as error:
                # Class names only: exception messages can contain provider URLs,
                # headers or request data. Keep uncertain dispatches unknown.
                # A mapped transport error may already have recorded its
                # original class name; preserve it for diagnostics.
                state.setdefault('errorType', type(error).__name__)
                raise
            finally:
                if timing:
                    timing.model_mark(timeline, 'modelCompletedMs')
                    if model_started is not None:
                        timing.model_ms += (perf_counter()-model_started)*1000
                    # Exactly one usage accrual per dispatched call, including
                    # failures and budget-unknown outcomes (None is ignored).
                    timing.note_usage(state.get('usage'))
                try:
                    if request_id:
                        status = 'succeeded' if state['usable'] else 'failed' if state['complete'] else 'unknown'
                        usage = state['usage'] if isinstance(state['usage'], dict) else {}
                        reported = bool(usage.get('cost')) or bool(usage.get('opencode'))
                        self.platform.db.execute('UPDATE invocations SET status=?,updated_at=?,usage_json=?,billing_status=? WHERE id=?',
                            (status, utc_now(), dumps(state['usage']) if state['usage'] else None,
                             'reported' if reported else ('unknown' if status == 'unknown' else 'not_reported'), request_id))
                        key = 'invocation-context:'+request_id
                        row = self.platform.db.one('SELECT value FROM meta WHERE key=?', (key,))
                        if row:
                            context = json.loads(row['value'])
                            context.update(finishReason=state['finishReason'], usable=state['usable'], outputTokenLimit=output_limit,
                                budget={'modelCalls': budget.models, 'toolCalls': budget.tools, 'reservedOutputTokens': budget.output,
                                        'reservedCny': str(budget.money), 'monetaryLimitEnabled': bool(budget.money_limit)})
                            if state.get('errorType'):
                                context['errorType'] = state['errorType']
                            if 'upstreamStatus' in state:
                                context['upstreamStatus'] = state['upstreamStatus']
                            self.platform.db.execute('UPDATE meta SET value=? WHERE key=?', (dumps(context), key))
                finally:
                    if release:
                        release()
                    if timing:
                        timing.model_mark(timeline, 'resourcesReleasedMs')
                        timeline['finishReason'] = state['finishReason']
                        usage = state['usage'] or {}
                        for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                            if type(usage.get(key)) is int:
                                timeline[key] = usage[key]
                        if state.get('errorType'):
                            timeline['errorType'] = state['errorType']

    def routing_headers(self):
        """OpenCode Go requires a stable session header; other providers need none."""
        from urllib.parse import urlsplit
        host = (urlsplit(self.config.base_url).hostname or '').lower()
        if 'opencode.ai' not in host:
            return {}
        seed = getattr(self.config, 'session_id', '') or 'xueya-copilot'
        session = 'ses_' + __import__('hashlib').sha256(seed.encode('utf-8')).hexdigest()[:24]
        return {'x-opencode-session': session}

    def new_client(self, timeout):
        headers = {'Authorization': 'Bearer '+self.config.api_key, 'Content-Type': 'application/json'}
        headers.update(self.routing_headers())
        return httpx.AsyncClient(timeout=timeout, follow_redirects=False, transport=self.transport,
                                 limits=httpx.Limits(max_connections=self.config.api_slots,
                                                    max_keepalive_connections=self.config.api_slots, keepalive_expiry=60),
                                 headers=headers)

    async def probe_connectivity(self):
        """Non-inference origin GET with no credentials or user content.

        A 404 on the origin is normal; this only proves transport connectivity,
        not authentication, generation quality, billing or API availability.
        """
        from urllib.parse import urlsplit
        parsed = urlsplit(self.config.base_url)
        require(parsed.scheme in ('http', 'https') and parsed.netloc and not parsed.username
                and not parsed.password, 'AI_INVALID_BASE_URL')
        try:
            async with httpx.AsyncClient(timeout=5, follow_redirects=False, transport=self.transport) as client:
                response = await client.get(parsed.scheme+'://'+parsed.netloc+'/')
                return {'connected': True, 'httpStatus': response.status_code, 'inference': False}
        except httpx.HTTPError as error:
            raise AppError('AI_CONNECTION_FAILED') from error

    @asynccontextmanager
    async def connection_pool(self):
        """One pool per host lifetime/event loop; standalone calls still close themselves."""
        require(self._shared_client is None, 'AI_CLIENT_ALREADY_OPEN')
        async with self.new_client(60) as client:
            self._shared_client = client
            try:
                yield self
            finally:
                self._shared_client = None

    @asynccontextmanager
    async def client(self, timeout, *, fresh=False):
        if self._shared_client is not None and not fresh:
            yield self._shared_client
        else:
            async with self.new_client(timeout) as client:
                yield client

    @asynccontextmanager
    async def _mapped_transport(self, state):
        """Translate transport failures into stable diagnostic codes.

        Only the exception class name is kept for the ledger; messages may
        contain provider URLs, request bodies or credentials.
        """
        try:
            yield
        except asyncio.CancelledError:
            raise
        except AppError:
            raise
        except (TimeoutError, httpx.TimeoutException) as error:
            state['errorType'] = type(error).__name__
            raise AppError('AI_TIMEOUT') from error
        except httpx.TransportError as error:
            state['errorType'] = type(error).__name__
            raise AppError('AI_CONNECTION_FAILED') from error
        except (httpx.HTTPError, httpx.StreamError) as error:
            state['errorType'] = type(error).__name__
            raise AppError('AI_UNAVAILABLE') from error

    @staticmethod
    def check_finish(reason, *, allow_tool_calls=False):
        require(reason != 'length', 'AI_TRUNCATED')
        if reason in ('tool_calls', 'function_call'):
            require(allow_tool_calls and reason == 'tool_calls', 'AI_UNEXPECTED_TOOL_CALL')
            return
        require(reason is None or reason == 'stop', 'AI_INVALID_RESPONSE')

    @staticmethod
    def choice(payload):
        require(isinstance(payload, dict) and not payload.get('error'), 'AI_INVALID_RESPONSE')
        choices = payload.get('choices') or [{}]
        require(isinstance(choices, list) and isinstance(choices[0], dict), 'AI_INVALID_RESPONSE')
        return choices[0]

    async def generate(self, messages, *, scope=None, temperature=.2, timeout=25, max_output_tokens=None, response_format=None, thinking=None):
        require(response_format is None or response_format == {'type': 'json_object'}, 'AI_INVALID_RESPONSE_FORMAT')
        require(thinking is None or thinking in ({'type': 'enabled'}, {'type': 'disabled'}), 'AI_INVALID_THINKING_MODE')
        async with self.invocation(messages, scope, max_output_tokens=max_output_tokens) as state:
            timeout = min(timeout, current_budget.get().remaining())
            timing = current_timing.get()
            async with asyncio.timeout(timeout), self.client(timeout) as client:
                if timing:
                    timing.model_mark(state['timeline'], 'httpDispatchMs')
                async with client.stream('POST', self.config.base_url.rstrip('/')+'/chat/completions', timeout=timeout,
                    json={'model': self.config.model, 'temperature': temperature, 'messages': messages,
                          'max_completion_tokens': state['outputLimit'],
                          **({'response_format': response_format} if response_format else {}),
                          **({'thinking': thinking} if thinking else {})}) as response:
                    if timing:
                        timing.model_mark(state['timeline'], 'upstreamHeadersMs')
                        state['timeline']['httpStatus'] = response.status_code
                    require(response.is_success, 'AI_UNAVAILABLE')
                    buffer = bytearray()
                    async for part in response.aiter_bytes():
                        buffer.extend(part)
                        require(len(buffer) <= 2097152, 'AI_INVALID_RESPONSE')
                    state['complete'] = True
                    try:
                        data = json.loads(buffer)
                    except ValueError as error:
                        raise AppError('AI_INVALID_RESPONSE') from error
                    choice = self.choice(data)
                    state.update(usage=data.get('usage'), finishReason=choice.get('finish_reason'))
                    current_budget.get().observe(state['usage'], state['reservedCost'], state['outputLimit'])
                    self.check_finish(state['finishReason'])
                    message = choice.get('message')
                    require(isinstance(message, dict), 'AI_INVALID_RESPONSE')
                    require(not message.get('tool_calls') and not message.get('function_call'), 'AI_UNEXPECTED_TOOL_CALL')
                    content = message.get('content')
                    require(isinstance(content, str), 'AI_INVALID_RESPONSE')
                    current_budget.get().remaining()
                    state['usable'] = True
                    return {'content': content, 'model': self.config.model, 'usage': state['usage'], 'finishReason': state['finishReason']}

    async def stream(self, messages, *, scope=None, timeout=None, max_output_tokens=None, response_format=None, thinking=None, fresh_connection=False, tools=None, tool_choice=None):
        if timeout is None:
            timeout = getattr(self.config, 'stream_timeout_seconds', 60.0)
        require(response_format is None or response_format == {'type': 'json_object'}, 'AI_INVALID_RESPONSE_FORMAT')
        require(thinking is None or thinking in ({'type': 'enabled'}, {'type': 'disabled'}), 'AI_INVALID_THINKING_MODE')
        require(tools is None or isinstance(tools, list) and 1 <= len(tools) <= 16 and all(isinstance(tool, dict) for tool in tools), 'AI_INVALID_RESPONSE')
        require(tools is not None or tool_choice is None, 'AI_INVALID_RESPONSE')
        require(tool_choice is None or tool_choice in ('auto', 'none', 'required'), 'AI_INVALID_RESPONSE')
        allow_tool_calls = tools is not None and tool_choice != 'none'
        async with self.invocation(messages, scope, max_output_tokens=max_output_tokens) as state:
            timeout = min(timeout, current_budget.get().remaining())
            deadline = monotonic() + timeout
            timing = current_timing.get()
            # Do not wrap yields in asyncio.timeout(): when the timeout fires
            # while the consumer awaits downstream I/O, cancellation lands in
            # the caller's task (outside agent try/except), aborting the SSE
            # stream without a partial done. Enforce the total deadline at
            # stream reads/yields instead; httpx still handles read timeouts.
            async with self._mapped_transport(state), self.client(timeout, fresh=fresh_connection) as client:
                if timing:
                    timing.model_mark(state['timeline'], 'httpDispatchMs')
                async with client.stream('POST', self.config.base_url.rstrip('/')+'/chat/completions', timeout=timeout,
                    json={'model': self.config.model, 'temperature': .2, 'messages': messages, 'stream': True,
                          'max_completion_tokens': state['outputLimit'], 'stream_options': {'include_usage': True},
                          **({'response_format': response_format} if response_format else {}),
                          **({'thinking': thinking} if thinking else {}),
                          **({'tools': tools} if tools is not None else {}),
                          **({'tool_choice': tool_choice} if tool_choice is not None else {})}) as response:
                    if timing:
                        timing.model_mark(state['timeline'], 'upstreamHeadersMs')
                        state['timeline']['httpStatus'] = response.status_code
                    require(response.is_success, 'AI_UNAVAILABLE')
                    data_lines, size, ended, done_received = [], 0, False, False
                    tool_fragments = {}

                    def collect_tool_delta(fragments):
                        require(allow_tool_calls, 'AI_UNEXPECTED_TOOL_CALL')
                        require(isinstance(fragments, list), 'AI_INVALID_RESPONSE')
                        for fragment in fragments:
                            require(isinstance(fragment, dict), 'AI_INVALID_RESPONSE')
                            index = fragment.get('index', 0)
                            require(type(index) is int and 0 <= index < 32, 'AI_INVALID_RESPONSE')
                            row = tool_fragments.setdefault(index, {'id': '', 'type': '', 'name': '', 'arguments': ''})
                            call_id = fragment.get('id')
                            if call_id is not None:
                                require(isinstance(call_id, str), 'AI_INVALID_RESPONSE')
                                if call_id:
                                    if row['id'] and row['id'] != call_id:
                                        raise AppError('AI_INVALID_RESPONSE')
                                    row['id'] = call_id
                            kind = fragment.get('type')
                            if kind is not None:
                                require(isinstance(kind, str), 'AI_INVALID_RESPONSE')
                                if kind:
                                    if row['type'] and row['type'] != kind:
                                        raise AppError('AI_INVALID_RESPONSE')
                                    row['type'] = kind
                            function = fragment.get('function')
                            if function is None:
                                continue
                            require(isinstance(function, dict), 'AI_INVALID_RESPONSE')
                            name = function.get('name')
                            if name is not None:
                                require(isinstance(name, str), 'AI_INVALID_RESPONSE')
                                if name:
                                    current = row['name']
                                    if not current or name.startswith(current):
                                        row['name'] = name
                                    elif not current.startswith(name):
                                        row['name'] = current + name
                            arguments = function.get('arguments')
                            if arguments is not None:
                                require(isinstance(arguments, str), 'AI_INVALID_RESPONSE')
                                row['arguments'] += arguments

                    def events(frame):
                        nonlocal ended
                        if frame == '[DONE]':
                            if timing:
                                timing.model_mark(state['timeline'], 'upstreamDoneMs')
                            ended = state['complete'] = True
                            return []
                        try:
                            payload = json.loads(frame)
                        except ValueError as error:
                            raise AppError('AI_INVALID_RESPONSE') from error
                        choice = self.choice(payload)
                        if payload.get('usage'):
                            state['usage'] = payload['usage']
                        reason = choice.get('finish_reason')
                        if reason is not None:
                            if timing:
                                timing.model_mark(state['timeline'], 'upstreamFinishedMs')
                            state.update(finishReason=reason, complete=True)
                        if payload.get('usage'):
                            state['reservedCost'] = current_budget.get().observe(state['usage'], state['reservedCost'], state['outputLimit'])
                        if reason is not None:
                            self.check_finish(reason, allow_tool_calls=allow_tool_calls)
                            ended = True
                        delta = choice.get('delta') or {}
                        require(isinstance(delta, dict), 'AI_INVALID_RESPONSE')
                        if delta.get('function_call'):
                            raise AppError('AI_UNEXPECTED_TOOL_CALL')
                        fragments = delta.get('tool_calls')
                        if fragments is not None and (not isinstance(fragments, list) or fragments):
                            collect_tool_delta(fragments)
                        if timing and timing.first_token is None and (delta.get('content') or delta.get('reasoning_content')):
                            timing.first_token = timing.elapsed()
                        if timing:
                            if delta.get('reasoning_content'):
                                timing.model_mark(state['timeline'], 'firstReasoningMs')
                            if delta.get('content'):
                                timing.model_mark(state['timeline'], 'firstBodyTokenMs')
                            if fragments:
                                timing.model_mark(state['timeline'], 'firstToolDeltaMs')
                        return [{'type': kind, 'text': delta[key], 'model': self.config.model}
                                for key, kind in (('reasoning_content', 'reasoning'), ('content', 'content'))
                                if isinstance(delta.get(key), str) and delta[key]]

                    # httpx handles split UTF-8 and CR/LF boundaries; keep multiline data.
                    lines = response.aiter_lines()
                    while True:
                        remaining = deadline - monotonic()
                        require(remaining > 0, 'AI_TIMEOUT')
                        # Limit cancellation to awaiting the next line, never
                        # across a yield to the SSE consumer.
                        async with asyncio.timeout(remaining):
                            try:
                                line = await anext(lines)
                            except StopAsyncIteration:
                                break
                        size += len(line.encode('utf-8'))
                        require(size <= 2097152, 'AI_INVALID_RESPONSE')
                        if done_received:
                            continue
                        if line.startswith('data:'):
                            data_lines.append(line[5:].removeprefix(' '))
                        elif not line and data_lines:
                            frame = '\n'.join(data_lines)
                            data_lines.clear()
                            for event in events(frame):
                                require(monotonic() <= deadline, 'AI_TIMEOUT')
                                yield event
                            if frame == '[DONE]':
                                # Consume the HTTP body terminator so the pooled
                                # connection is reusable; ignore post-DONE frames.
                                done_received = True
                    if data_lines:
                        for event in events('\n'.join(data_lines)):
                            require(monotonic() <= deadline, 'AI_TIMEOUT')
                            yield event
                    require(ended, 'AI_INCOMPLETE')
                    if tool_fragments and state.get('finishReason') != 'tool_calls':
                        raise AppError('AI_INVALID_RESPONSE')
                    tool_calls = []
                    if state.get('finishReason') == 'tool_calls':
                        require(bool(tool_fragments), 'AI_INVALID_RESPONSE')
                        indexes = sorted(tool_fragments)
                        require(indexes == list(range(len(indexes))), 'AI_INVALID_RESPONSE')
                        for index in indexes:
                            row = tool_fragments[index]
                            require(bool(row['id']) and bool(row['name']) and row['type'] == 'function', 'AI_INVALID_RESPONSE')
                            tool_calls.append({'id': row['id'], 'type': 'function',
                                               'function': {'name': row['name'], 'arguments': row['arguments']}})
                    current_budget.get().observe(state['usage'], state['reservedCost'], state['outputLimit'])
                    current_budget.get().remaining()
                    state['usable'] = True
                    if tool_calls:
                        require(monotonic() <= deadline, 'AI_TIMEOUT')
                        yield {'type': 'tool_calls', 'toolCalls': tool_calls,
                               'finishReason': state.get('finishReason'), 'model': self.config.model}
