"""Strict answers are evidence-versioned cached; augmented answers are never cached."""
import json

import httpx
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.common import dumps
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider

SOURCE = {'id': 'cache-source', 'documentId': 'cache-doc', 'title': '队列', 'location': '第1页',
          'version': '1', 'quote': '队列遵循先进先出。队尾入队，队首出队。', 'keywords': ['队列']}
ANSWER = {'claims': [{'text': '队列遵循先进先出。', 'kind': 'excerpt',
                      'evidence': [{'sourceId': SOURCE['id'], 'quote': '队列遵循先进先出。'}]}],
          'answer': '队列遵循先进先出。', 'sources': [SOURCE['id']]}
AUGMENTED = '队列遵循先进先出：队尾入队，队首出队[1]。'


def _sse(content):
    frame = dumps({'choices': [{'delta': {'content': content}, 'finish_reason': 'stop'}]})
    return 'data: ' + frame + '\n\ndata: [DONE]\n\n'


def upstream(captured):
    async def respond(request):
        body = json.loads(request.content)
        captured.append(body)
        system = body['messages'][0]['content']
        if '证据核对员' in system:
            batch = json.loads(body['messages'][-1]['content'])['claims']
            verdicts = {'verdicts': [{'index': row['index'], 'status': 'supported'} for row in batch]}
            return httpx.Response(200, json={'choices': [{'message': {'content': dumps(verdicts)}, 'finish_reason': 'stop'}]})
        content = dumps(ANSWER) if '仅依据本轮有效资料回答' in system else AUGMENTED
        return httpx.Response(200, text=_sse(content), headers={'Content-Type': 'text/event-stream'})
    return respond


def events(response):
    return [json.loads(frame[6:]) for frame in response.text.split('\n\n') if frame.startswith('data: ')]


def ask(client, *, history=None, source_policy='strict', deep_think=False):
    payload = {'question': '队列是什么？', 'sources': [{**SOURCE, 'quote': '队列遵循先进先出。队尾入队，队首出队。'}],
               'documentIds': [SOURCE['documentId']], 'sourcePolicy': source_policy}
    if history:
        payload['history'] = history
    if deep_think:
        payload['deepThink'] = True
    response = client.post('/api/agent/stream', json=payload)
    assert response.status_code == 200
    return events(response)[-1]


def host(tmp_path, **options):
    captured = []
    config = Config(data_dir=tmp_path / 'data', api_key='offline-only', **options)
    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(upstream(captured))), start_jobs=False)
    return app, captured


def seed(app):
    platform = app.state.platform
    platform.repo.put(platform.scope(), 'source', SOURCE['id'], SOURCE, 0)


def generations(captured):
    return len([body for body in captured if body.get('stream')])


def test_repeated_strict_question_is_served_from_the_evidence_versioned_cache(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=3600)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        first = ask(client)
        assert first.get('answerStatus') == 'answered' and first['sources'] == [SOURCE['id']]
        assert first['sourcePolicy'] == 'strict' and not first.get('cacheHit')
        assert generations(captured) == 1
        second = ask(client)
        assert second.get('cacheHit') is True
        assert second['answer'] == first['answer'] and second['sources'] == first['sources']
        assert second['sourcePolicy'] == 'strict' and second['semanticReview'] == 'claims-and-prose'
        assert generations(captured) == 1  # no new generation request


def test_source_revision_change_invalidates_the_cache(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=3600)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        platform = app.state.platform
        platform.repo.put(platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        ask(client)
        assert ask(client).get('cacheHit') is True
        platform.repo.put(platform.scope(), 'source', SOURCE['id'],
                          {**SOURCE, 'quote': '队列遵循先进先出。队尾入队，队首出队。修订版'}, 1)
        assert not ask(client).get('cacheHit')
        assert generations(captured) == 2


def test_conversation_history_participates_in_the_cache_key(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=3600)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        app.state.platform.repo.put(app.state.platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        history = [{'role': 'user', 'content': '之前问过队列'}]
        assert not ask(client, history=history).get('cacheHit')
        # The same history replays the cached turn; a different history must not.
        assert ask(client, history=history).get('cacheHit') is True
        assert not ask(client, history=[{'role': 'user', 'content': '别的话题'}]).get('cacheHit')


def test_cache_ttl_zero_disables_storage(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=0)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        app.state.platform.repo.put(app.state.platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        ask(client)
        assert not ask(client).get('cacheHit')


def test_augmented_answers_are_never_cached(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=3600)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        app.state.platform.repo.put(app.state.platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        first = ask(client, source_policy='augmented')
        second = ask(client, source_policy='augmented')
        assert first['answerStatus'] == second['answerStatus'] == 'answered'
        assert first['sourcePolicy'] == second['sourcePolicy'] == 'augmented'
        assert first['answer'] == second['answer'] == AUGMENTED
        assert not first.get('cacheHit') and not second.get('cacheHit')
        assert generations(captured) == 2, 'augmented answers must be generated on every request'
        assert app.state.platform.db.all("SELECT key FROM meta WHERE key LIKE 'answer-cache:%'") == []


def test_strict_cache_key_separates_deep_think_variant(tmp_path):
    app, captured = host(tmp_path, answer_cache_ttl=3600, answer_thinking_capability='enabled')
    with TestClient(app, base_url='http://127.0.0.1') as client:
        app.state.platform.repo.put(app.state.platform.scope(), 'source', SOURCE['id'], SOURCE, 0)
        normal = ask(client)
        assert not normal.get('cacheHit')
        assert ask(client).get('cacheHit') is True
        deep = ask(client, deep_think=True)
        assert not deep.get('cacheHit'), 'deepThink must not share the normal strict cache entry'
        assert deep.get('answerStatus') == 'answered' and deep.get('deepThinkApplied') == 'enabled'
        assert ask(client, deep_think=True).get('cacheHit') is True
        assert generations(captured) == 2
