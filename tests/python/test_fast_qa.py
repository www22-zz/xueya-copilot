"""Offline causal checks: one model call, early verified output, current evidence."""
import asyncio
from contextlib import aclosing
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.xueya.agent import Agent
from backend.xueya.app import create_app
from backend.xueya.common import dumps
from backend.xueya.config import Config
from backend.xueya.fast_qa import ClaimStream, ordinary_question
from backend.xueya.provider import DeepSeekProvider
from backend.xueya.qa_latency import current_timing

SOURCE = {'id': 'fast-source', 'documentId': 'fast-doc', 'title': '队列', 'location': '第1页',
          'quote': '队列遵循先进先出。队尾入队，队首出队。', 'keywords': ['队列']}
CLAIM = {'text': '队列遵循先进先出。', 'evidence': [{'sourceId': SOURCE['id'], 'quote': '队列遵循先进先出。'}]}


@pytest.mark.parametrize('question,mode,intent,expected', [
    ('队列是什么？', 'ask', 'ask', True), ('栈和队列有什么区别？', 'ask', 'ask', True),
    ('为什么呢？', 'ask', 'ask', True), ('对比所有章节并生成复习计划', 'ask', 'plan', False),
    ('帮我学习队列这一章', 'ask', 'ask', False), ('跨文档综合分析队列', 'ask', 'ask', False),
    ('证明算法的正确性', 'ask', 'ask', False), ('队列', 'summarize', 'summarize', False),
    ('请出题', 'quiz', 'quiz', False), ('先解释队列然后给出学习安排', 'ask', 'ask', False),
])
def test_conservative_routing(question, mode, intent, expected):
    assert ordinary_question({'question': question, 'mode': mode}, intent) is expected


async def test_claim_parser_ignores_strings_and_never_publishes_unchecked_text():
    parser = ClaimStream()
    forged = {'text': '编造结论', 'evidence': [{'sourceId': SOURCE['id'], 'quote': '队列遵循先进先出。'}]}
    content = dumps({'answer': '含有转义的假字段 "claims":[{}]', 'claims': [CLAIM, forged], 'sources': [SOURCE['id']]})
    texts = []
    for char in content:
        for claim in parser.feed(char):
            text = await parser.checked_text(claim, [SOURCE])
            if text:
                texts.append(text)
    assert texts == ['队列遵循先进先出。 [1]']


def _sse(payload):
    return ('data: '+dumps(payload)+'\n\n').encode()


class DelayedResponse(httpx.AsyncByteStream):
    def __init__(self, release, claim=CLAIM, before_tail=None):
        self.release, self.claim, self.before_tail = release, claim, before_tail
        self.started = asyncio.Event()
        self.finished = False
        self.closed = False

    async def __aiter__(self):
        prefix = '{"claims":['+dumps(self.claim)
        yield ('data: '+dumps({'choices': [{'delta': {'content': prefix}}]})+'\n\n').encode()
        self.started.set()
        await self.release.wait()
        if self.before_tail:
            self.before_tail()
        self.finished = True
        tail = '],"answer":"'+self.claim['text']+'","sources":["'+SOURCE['id']+'"]}'
        yield ('data: '+dumps({'choices': [{'delta': {'content': tail}, 'finish_reason': 'stop'}]})+'\n\ndata: [DONE]\n\n').encode()

    async def aclose(self):
        self.closed = True


class MarkdownResponse(httpx.AsyncByteStream):
    """Plain Markdown delta stream: default augmented answers are not JSON claims."""
    def __init__(self, release, parts=('队列遵循先进先出。', '队尾入队，队首出队。[1]')):
        self.release, self.parts = release, tuple(parts)
        self.started, self.finished, self.closed = asyncio.Event(), False, False

    async def __aiter__(self):
        yield _sse({'choices': [{'delta': {'content': self.parts[0]}}]})
        self.started.set()
        await self.release.wait()
        self.finished = True
        for part in self.parts[1:]:
            yield _sse({'choices': [{'delta': {'content': part}}]})
        yield _sse({'choices': [{'delta': {}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 9, 'completion_tokens': 5}})
        yield b'data: [DONE]\n\n'

    async def aclose(self):
        self.closed = True


def model(platform, response, *, review_status='supported'):
    captured = []
    async def upstream(request):
        body = json.loads(request.content)
        captured.append(body)
        if '证据核对员' in body['messages'][0]['content']:
            batch = json.loads(body['messages'][-1]['content'])['claims']
            verdicts = {'verdicts': [{'index': row['index'], 'status': review_status} for row in batch]}
            return httpx.Response(200, json={'choices': [{'message': {'content': dumps(verdicts)}, 'finish_reason': 'stop'}]})
        assert body['stream'] is True, 'ordinary Q&A must not call the planner'
        return httpx.Response(200, stream=response, headers={'Content-Type': 'text/event-stream'})
    provider = DeepSeekProvider(Config(api_key='offline-only'), platform, transport=httpx.MockTransport(upstream))
    return Agent(provider, platform), captured


def seed(platform):
    platform.repo.put(platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
    return {'question': '队列是什么？', 'sources': [SOURCE], 'documentIds': [SOURCE['documentId']]}


def _content_events(events):
    return [event for event in events if event.get('type') == 'content']


def _markdown_answer(events, *, markdown=True):
    blocks = _content_events(events)
    assert blocks, 'expected at least one content event'
    if markdown:
        assert all(block.get('format') == 'markdown' for block in blocks), blocks
    parsed = json.loads(''.join(block.get('text', '') for block in blocks))
    assert isinstance(parsed, dict) and isinstance(parsed.get('answer'), str)
    return parsed['answer']


async def test_default_augmented_streams_markdown_progressively_with_one_call(platform):
    """Default ask path: one streaming generation, real Markdown content SSE, no claims/review."""
    request = seed(platform)
    release = asyncio.Event()
    response = MarkdownResponse(release)
    agent, captured = model(platform, response)
    events = []
    async def consume():
        async with aclosing(agent.workflow(request)) as stream:
            async for event in stream:
                events.append(event)
    async with asyncio.timeout(5):
        task = asyncio.create_task(consume())
        await response.started.wait()
        for _ in range(100):
            if _content_events(events):
                break
            await asyncio.sleep(.01)
        assert not response.finished
        # Real incremental content is visible before the provider stream ends.
        assert _content_events(events), 'augmented answers must stream content before done'
        release.set()
        await task
    result = events[-1]
    assert result['type'] == 'done' and result['sources'] == [SOURCE['id']]
    assert result['answer'] == '队列遵循先进先出。队尾入队，队首出队。[1]'
    assert _markdown_answer(events) == result['answer']
    assert result['answerStatus'] == 'answered' and result['sourcePolicy'] == 'augmented'
    assert result['semanticReview'] == 'not_run'
    assert 'claims' not in result and 'draft' not in {e['type'] for e in events}
    assert len(captured) == result['timings']['modelCalls'] == 1
    assert not any('证据核对员' in body['messages'][0]['content'] for body in captured)
    assert captured[0]['thinking'] == {'type': 'disabled'}  # default answer mode
    timing = result['timings']
    assert timing['route'] == 'augmented-rag'
    assert 0 <= timing['firstModelTokenMs'] <= timing['firstContentMs'] <= timing['totalMs']
    assert timing['phasesMs']['retrieve'] >= 0 and timing['phasesMs']['generate'] >= 0
    assert timing['modelMs'] > 0 and timing['firstContentMs'] is not None
    saved = platform.repo.all(platform.scope(), 'run')[0]['result']
    assert saved['timings']['route'] == 'augmented-rag'
    assert response.closed and current_timing.get() is None


async def test_strict_invalid_claim_never_streams_and_no_paid_retry(platform):
    request = seed(platform)
    request['sourcePolicy'] = 'strict'
    release = asyncio.Event()
    release.set()
    claim = {'text': '无来源的错误结论', 'evidence': [{'sourceId': 'forged', 'quote': '伪造原文'}]}
    response = DelayedResponse(release, claim)
    agent, captured = model(platform, response)
    events = [event async for event in agent.workflow(request)]
    assert '无来源的错误结论' not in dumps(events)
    assert '伪造原文' not in ''.join(e.get('text', '') for e in events)
    # A strict review failure may only stream the fixed failure envelope, never model prose.
    assert _markdown_answer(events, markdown=False) == events[-1]['answer']
    assert '未通过来源核对' in events[-1]['answer']
    assert len([body for body in captured if body.get('stream')]) == 1
    done = events[-1]
    assert done['answerStatus'] == 'unavailable' and done['sourcePolicy'] == 'strict'
    assert done['semanticReview'] == 'claims-and-prose'
    assert done['verification'] == 'not-generated'
    assert done['engine'] == 'local-workflow'
    assert done['reason'] == 'INVALID_CLAIM_EVIDENCE'


async def test_strict_source_revision_change_stops_final_publication(platform):
    request = seed(platform)
    request['sourcePolicy'] = 'strict'
    release = asyncio.Event()
    release.set()
    def change():
        platform.repo.put(platform.scope(), 'source', SOURCE['id'], {**SOURCE, 'location': '更正页码'}, 1)
    response = DelayedResponse(release, before_tail=change)
    agent, _ = model(platform, response)
    events = [event async for event in agent.workflow(request)]
    done = events[-1]
    assert not _content_events(events), 'strict mode must not stream the stale answer'
    assert done['sources'] == [] and done['answerStatus'] == 'stale'
    assert done['reason'] == 'STALE_EVIDENCE'
    assert done['sourcePolicy'] == 'strict' and done['semanticReview'] == 'claims-and-prose'
    assert done['verification'] == 'not-generated'
    assert '资料已更新' in done['answer']


async def test_cancel_before_strict_narrative_closes_transport_and_records_interruption(platform):
    request = seed(platform)
    request['sourcePolicy'] = 'strict'
    response = DelayedResponse(asyncio.Event())
    agent, _ = model(platform, response)
    async def consume():
        async with aclosing(agent.workflow(request)) as stream:
            async for event in stream:
                assert event['type'] != 'content'
    async with asyncio.timeout(5):
        task = asyncio.create_task(consume())
        await response.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert response.closed
    run = platform.repo.all(platform.scope(), 'run')[0]
    assert run['status'] == 'cancelled' and run['timings']['route'] == 'strict-rag'
    assert platform.db.one('SELECT status FROM invocations')['status'] == 'unknown'


def test_http_sse_keeps_contract_and_server_owns_the_evidence(tmp_path):
    async def upstream(request):
        body = json.loads(request.content)
        data = json.loads(body['messages'][-1]['content'].split('\n', 1)[1])
        source = data['sources'][0]
        assert source['text'] == SOURCE['quote']
        content = '队列遵循先进先出。队尾入队，队首出队。[1]'
        return httpx.Response(200, text='data: '+dumps({'choices': [{'delta': {'content': content}, 'finish_reason': 'stop'}]})+'\n\ndata: [DONE]\n\n')
    config = Config(data_dir=tmp_path, api_key='offline-only')
    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(upstream)), start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        app.state.platform.repo.put(app.state.platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        response = client.post('/api/agent/stream', json={'question': '队列是什么？', 'sources': [{**SOURCE, 'quote': '客户端伪造内容'}], 'documentIds': [SOURCE['documentId']]})
        events = [json.loads(frame[6:]) for frame in response.text.split('\n\n') if frame.startswith('data: ')]
        assert response.headers['content-type'].startswith('text/event-stream')
        done = events[-1]
        assert done['type'] == 'done' and done['timings']['modelCalls'] == 1
        assert done['answerStatus'] == 'answered' and done['sources'] == [SOURCE['id']]
        assert done['sourcePolicy'] == 'augmented' and done['semanticReview'] == 'not_run'
        assert _markdown_answer(events) == done['answer']
        assert '客户端伪造内容' not in response.text
