"""New ask-policy regressions: augmented direct answers, strict fail-closed, no legacy fallback chain."""
import asyncio
import json

import httpx
import pytest

from backend.xueya.agent import Agent
from backend.xueya.common import AppError
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider


STACK = {
    'id': 'stack-1', 'documentId': 'doc-1', 'title': '栈', 'location': '第1页',
    'quote': '栈是只在栈顶插入和删除的线性表，遵循后进先出。',
    'keywords': ['栈', '后进先出'],
}


def seed_stack(platform):
    scope = platform.scope()
    platform.repo.put(scope, 'source', STACK['id'], STACK, 0)
    return STACK


def content_answer(events):
    raw = ''.join(event.get('text', '') for event in events if event.get('type') == 'content')
    return json.loads(raw)['answer']


def notices(done):
    return {item.get('code') for item in (done.get('notices') or []) if isinstance(item, dict)}


class RecordingModel:
    def __init__(self, *chunks, error=None):
        self.config = Config(api_key='fixture-only')
        self.chunks = list(chunks)
        self.error = error
        self.calls = []

    async def stream(self, messages, **options):
        self.calls.append((messages, options))
        for chunk in self.chunks:
            yield {'type': 'content', 'text': chunk, 'model': 'fixture'}
        if self.error is not None:
            raise self.error


@pytest.mark.asyncio
async def test_missing_knowledge_answers_once_without_course_evidence_or_fallback(platform):
    seed_stack(platform)
    model = RecordingModel('哈希冲突是不同键映射到同一位置。')
    events = [event async for event in Agent(model, platform).workflow({
        'question': '哈希冲突是什么？', 'documentIds': ['doc-1'],
    })]
    final = events[-1]
    assert final['engine'] == 'general-chat' and final['answerStatus'] == 'answered'
    assert '哈希冲突是不同键映射到同一位置' in final['answer']
    assert final['verification'] == 'general-knowledge'
    assert final['sources'] == final['sourceObjects'] == final['sourceDetails'] == []
    assert 'fallback' not in final
    assert len(model.calls) == 1
    messages, options = model.calls[0]
    system, user = messages[0]['content'], messages[-1]['content']
    assert '你是星途（Xingtu），一个面向学生的智能学习助手。' in system
    assert '你是星途的专业伴学助手。' in system
    assert '【资料增强作答规则】' in system and '仅依据本轮有效资料回答' not in system
    guidance, raw = user.split('\n', 1)
    assert guidance.startswith('以下 JSON 是本轮的问题、历史、来源状态和资料数据边界')
    payload = json.loads(raw)
    assert payload['question'] == '哈希冲突是什么？' and payload['sources'] == []
    assert 'materials' not in payload
    assert options['thinking'] == {'type': 'disabled'}
    assert '栈只在栈顶' not in json.dumps(messages, ensure_ascii=False)
    assert not platform.db.all('SELECT id FROM invocations')  # Controlled model, not a paid call.


@pytest.mark.asyncio
async def test_web_and_course_sources_share_one_augmented_generation(platform, monkeypatch):
    seed_stack(platform)
    web = {'id': 'web-stack-1', 'title': '公开网页：栈的实现', 'url': 'https://example.invalid/stack',
           'location': 'https://example.invalid/stack', 'quote': '公开网页摘要：栈可用数组或链表实现。',
           'isWeb': True, 'sample': False}
    searched = []

    async def fake_search(query, limit=5, api_key=None):
        searched.append(query)
        return {'sources': [dict(web)], 'warnings': []}

    monkeypatch.setattr('backend.xueya.web_search.search_tavily', fake_search)
    model = RecordingModel('栈遵循后进先出[1]；网页还介绍了栈的实现方式[2]。')
    events = [event async for event in Agent(model, platform).workflow({
        'question': '请联网解释栈的出入规则。', 'documentIds': ['doc-1'], 'webSearch': True,
    })]
    final = events[-1]
    assert len(model.calls) == 1 and len(searched) == 1
    assert '先进先出' not in searched[0] and '栈是只在栈顶' not in searched[0]
    payload = json.loads(model.calls[0][0][-1]['content'].split('\n', 1)[1])
    assert [row['kind'] for row in payload['sources']] == ['course', 'web']
    assert [row['citation'] for row in payload['sources']] == ['[1]', '[2]']
    assert payload['webSearch']['status'] == 'ok'
    assert final['answerStatus'] == 'answered' and final['engine'] == 'augmented-web'
    assert final['sources'] == [STACK['id'], web['id']]
    assert final['webStatus']['status'] == 'ok'
    assert final['verification'] == 'sources-validated'
    assert content_answer(events) == final['answer']


@pytest.mark.asyncio
async def test_strict_invented_quote_id_fails_closed_without_retry(platform):
    seed_stack(platform)
    calls = []

    class Model:
        config = Config(api_key='fixture-only')

        async def stream(self, messages, **options):
            calls.append('stream')
            value = {'answer': '伪造解释', 'sources': [STACK['id']],
                     'claims': [{'text': '不受引文支持的解释。',
                                 'evidence': [{'sourceId': STACK['id'], 'quoteId': 'invented'}]}]}
            yield {'type': 'content', 'text': json.dumps(value, ensure_ascii=False)}

        async def generate(self, *args, **kwargs):
            calls.append('generate')
            return {'content': '{"verdicts":[]}'}

    events = [event async for event in Agent(Model(), platform).workflow({
        'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'], 'sourcePolicy': 'strict',
    })]
    final = events[-1]
    assert calls == ['stream'] and 'generate' not in calls
    assert final['sourcePolicy'] == 'strict' and final['answerStatus'] == 'unavailable'
    assert final['reason'] == 'INVALID_CLAIM_EVIDENCE' and final['verification'] == 'not-generated'
    assert final['semanticReview'] == 'claims-and-prose' and final['engine'] == 'local-workflow'
    assert final['sources'] == [STACK['id']]  # the real reference stays visible; no forged citation
    assert 'fallback' not in final
    assert '伪造解释' not in json.dumps(events, ensure_ascii=False)


@pytest.mark.asyncio
async def test_strict_rejected_claims_never_publish_prose_and_do_not_fall_back(platform):
    seed_stack(platform)
    calls = []
    marker = 'UNVERIFIED-PROSE-MARKER'

    class Model:
        config = Config(api_key='fixture-only')

        async def stream(self, messages, **options):
            calls.append('stream')
            value = {'answerable': True, 'answer': '栈按先进先出处理。' + marker,
                     'sources': [STACK['id']], 'claims': [
                         {'text': '栈是后进先出的线性表。', 'kind': 'paraphrase',
                          'evidence': [{'sourceId': STACK['id'], 'quoteId': 'q0'}]}]}
            yield {'type': 'content', 'text': json.dumps(value, ensure_ascii=False)}

        async def generate(self, messages, **kwargs):
            calls.append('generate')
            body = json.loads(messages[-1]['content'])
            count = len(body.get('claims') or [])
            return {'content': json.dumps({'verdicts': [
                {'index': index, 'status': 'unsupported'} for index in range(count)]})}

    events = [event async for event in Agent(Model(), platform).workflow({
        'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'], 'sourcePolicy': 'strict',
    })]
    final = events[-1]
    assert calls == ['stream', 'generate']
    assert final['sourcePolicy'] == 'strict' and final['answerStatus'] == 'unavailable'
    assert final['reason'] == 'CLAIMS_NEED_REVIEW' and final['verification'] == 'not-generated'
    assert final['semanticReview'] == 'claims-and-prose' and 'fallback' not in final
    assert final['sources'] == [STACK['id']]
    assert marker not in json.dumps(events, ensure_ascii=False) and marker not in final['answer']
    assert not any(event.get('resetAnswer') for event in events), 'strict publishes only after review'
    assert content_answer(events) == final['answer']


@pytest.mark.asyncio
async def test_timeout_does_not_retry_and_preserves_unknown_ledger(platform):
    seed_stack(platform)
    requests = []

    def upstream(request):
        requests.append(json.loads(request.content))
        raise httpx.ReadTimeout('controlled upstream timeout')

    provider = DeepSeekProvider(Config(api_key='fixture-only'), platform, httpx.MockTransport(upstream))
    events = [event async for event in Agent(provider, platform).workflow({
        'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'],
    })]
    final = events[-1]
    assert len(requests) == 1, 'a model failure is answered once and never retried or switched to general'
    payload = json.loads(requests[0]['messages'][-1]['content'].split('\n', 1)[1])
    assert [row['kind'] for row in payload['sources']] == ['course']
    assert final['answerStatus'] == 'unavailable' and final['reason'] == 'AI_TIMEOUT'
    assert final['engine'] == 'general-chat-unavailable' and final['verification'] == 'not-generated'
    assert final['sources'] == [STACK['id']] and final['sourceDetails'][0]['quote'] == STACK['quote']
    assert STACK['quote'] not in final['answer'] and 'ANSWER_UNAVAILABLE' in notices(final)
    assert final.get('skipSuggestions') is True and 'fallback' not in final
    ledger = platform.db.all('SELECT status,request_hash FROM invocations ORDER BY rowid')
    assert len(ledger) == 1 and ledger[0]['status'] == 'unknown' and ledger[0]['request_hash']
    assert platform.resources.stats()['active']['api'] == 0


@pytest.mark.asyncio
async def test_model_failure_never_gets_an_extra_call_or_budget(platform):
    seed_stack(platform)
    calls = []

    def upstream(request):
        calls.append(request)
        raise httpx.ReadTimeout('controlled timeout')

    provider = DeepSeekProvider(Config(api_key='fixture-only', run_model_calls=1), platform, httpx.MockTransport(upstream))
    final = [event async for event in Agent(provider, platform).workflow({
        'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'],
    })][-1]
    assert len(calls) == 1 and len(platform.db.all('SELECT id FROM invocations')) == 1
    assert final['answerStatus'] == 'unavailable' and final['reason'] == 'AI_TIMEOUT'
    assert final['sources'] == [STACK['id']] and final['sourceDetails'][0]['quote'] == STACK['quote']
    assert 'fallback' not in final


@pytest.mark.asyncio
async def test_cancellation_never_starts_another_answer(platform):
    seed_stack(platform)
    calls = []

    class Model:
        config = Config(api_key='fixture-only')

        async def stream(self, *args, **kwargs):
            calls.append(1)
            raise asyncio.CancelledError()
            yield

    with pytest.raises(asyncio.CancelledError):
        _ = [event async for event in Agent(Model(), platform).workflow({
            'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'],
        })]
    assert calls == [1]


@pytest.mark.asyncio
@pytest.mark.parametrize('reason', ['AUTH_REQUIRED', 'COURSE_NOT_FOUND', 'VERSION_CONFLICT', 'STALE_EVIDENCE',
                                    'AI_COST_BUDGET_EXCEEDED', 'AI_RUN_TIMEOUT', 'AI_MODEL_BUDGET_EXCEEDED', 'AI_REFUSAL'])
async def test_permission_budget_and_staleness_errors_never_trigger_general_fallback(platform, reason):
    seed_stack(platform)
    calls = []

    class Model:
        config = Config(api_key='fixture-only')

        async def stream(self, *args, **kwargs):
            calls.append(1)
            raise AppError(reason)
            yield

    final = [event async for event in Agent(Model(), platform).workflow({
        'question': '解释栈的操作顺序。', 'documentIds': ['doc-1'],
    })][-1]
    assert calls == [1], 'no retry or fallback on deterministic failure codes'
    assert final['answerStatus'] == 'unavailable' and final['reason'] == reason
    assert final['engine'] == 'general-chat-unavailable' and 'fallback' not in final
    assert final['sources'] == [STACK['id']] and STACK['quote'] not in final['answer']


@pytest.mark.asyncio
async def test_detailed_request_answers_once_in_augmented_mode_without_planner(platform, monkeypatch):
    seed_stack(platform)
    planned = []

    async def planner(*args, **kwargs):
        planned.append(True)
        yield {'type': 'done', 'ok': True, 'answer': 'unused', 'sources': [], 'engine': 'local-workflow'}

    monkeypatch.setattr('backend.xueya.learning_integration.stream_readonly_agent', planner)
    model = RecordingModel('栈可以用数组实现：连续空间保存元素，并从栈顶插入删除[1]。')
    final = [event async for event in Agent(model, platform).workflow({
        'question': '请根据资料详细分析栈的实现代码。', 'documentIds': ['doc-1'],
    })][-1]
    assert planned == [] and len(model.calls) == 1
    assert final['answerStatus'] == 'answered' and final['sources'] == [STACK['id']]
    assert final['engine'] == 'augmented-rag' and 'fallback' not in final and 'agent' not in final
    payload = json.loads(model.calls[0][0][-1]['content'].split('\n', 1)[1])
    assert [row['kind'] for row in payload['sources']] == ['course']
    assert '栈是只在栈顶插入和删除' in payload['sources'][0]['text']


@pytest.mark.asyncio
async def test_augmented_answer_keeps_its_cited_source_and_verification(platform):
    seed_stack(platform)
    model = RecordingModel('栈是后进先出的线性表，只在栈顶插入和删除[1]。')
    events = [event async for event in Agent(model, platform).workflow({
        'question': '栈是什么？', 'documentIds': ['doc-1'],
    })]
    final = events[-1]
    assert len(model.calls) == 1
    assert final['sources'] == [STACK['id']] and final['sourceDetails'][0]['id'] == STACK['id']
    assert final['sourceDetails'][0]['quote'] == STACK['quote']
    assert final['verification'] == 'sources-validated' and final['engine'] == 'augmented-rag'
    assert final['answerStatus'] == 'answered' and not final.get('fallback') and 'claims' not in final
    assert content_answer(events) == final['answer']
    assert platform.repo.read(platform.scope(), 'source', STACK['id'])


@pytest.mark.parametrize('path', ['/api/agent', '/api/agent/stream'])
def test_model_failure_http_and_sse_contracts_do_not_fallback(client, path):
    scope = client.platform.scope()
    client.platform.repo.put(scope, 'source', STACK['id'], STACK, 0)
    sent = []

    def upstream(request):
        sent.append(json.loads(request.content))
        raise httpx.ReadTimeout('controlled primary timeout')

    provider = DeepSeekProvider(Config(api_key='fixture-only'), client.platform, httpx.MockTransport(upstream))
    client.app.state.agent = Agent(provider, client.platform)
    response = client.post(path, json={'question': '解释栈的操作顺序。', 'documentIds': ['doc-1']})
    assert response.status_code == 200
    if path.endswith('/stream'):
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        assert not any(event.get('resetAnswer') for event in events)
        result = events[-1]
        assert not any(event.get('type') == 'content' for event in events)
    else:
        result = response.json()
    assert len(sent) == 1, 'no second general request after a timeout'
    assert result['answerStatus'] == 'unavailable' and result['reason'] == 'AI_TIMEOUT'
    assert result['engine'] == 'general-chat-unavailable' and result['verification'] == 'not-generated'
    assert result['sources'] == [STACK['id']] and result['sourceDetails'][0]['id'] == STACK['id']
    assert STACK['quote'] not in result['answer'] and 'fallback' not in result
    assert 'ANSWER_UNAVAILABLE' in notices(result)


@pytest.mark.asyncio
@pytest.mark.parametrize('transport_failure', [False, True])
async def test_interrupted_augmented_preserves_received_prose(platform, transport_failure):
    from backend.core import DomainError
    error = httpx.RemoteProtocolError('controlled interruption') if transport_failure else DomainError('AI_INCOMPLETE')
    model = RecordingModel('A stack is last in, first out.', error=error)
    events = [event async for event in Agent(model, platform).workflow({
        'question': 'Explain a stack', 'sources': [],
    })]
    final = events[-1]
    assert final['answerStatus'] == 'partial' and final['verification'] == 'partial-answer'
    assert 'last in, first out' in final['answer'] and content_answer(events) == final['answer']
    assert final['sources'] == final['sourceObjects'] == final['sourceDetails'] == []
    assert final['engine'] == 'general-chat' and final.get('skipSuggestions') is True
    assert 'ANSWER_PARTIAL' in notices(final) and final['reason'] in ('AI_GENERATION_FAILED', 'AI_INCOMPLETE')
    assert not any(event.get('resetAnswer') for event in events)
    assert not any(event.get('status') == 'done' and event.get('answerStatus') == 'answered' for event in events)
