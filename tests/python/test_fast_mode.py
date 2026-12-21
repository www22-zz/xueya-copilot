"""Compatibility entry for fastMode after the augmented/strict QA refactor.

`fastMode` is accepted for old clients but no longer changes the default
augmented path: there is one Markdown generation, real content SSE and no
claims/prose review. Explicit strict requests still use structured claims plus
whole-prose review and fail closed on unsupported or forged evidence.
"""
import json

import httpx
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.common import dumps
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider

SOURCE = {'id': 'fast-mode-source', 'documentId': 'fast-mode-doc', 'title': '队列', 'location': '第1页',
          'version': '1', 'quote': '队列遵循先进先出。队尾入队，队首出队。', 'keywords': ['队列']}
PROSE = '队列是先进先出的结构：新元素从队尾进入，从队首离开。'
AUGMENTED = '队列遵循先进先出：队尾入队，队首出队[1]。'


def strict_answer(claims=None):
    return {'answer': PROSE, 'sources': [SOURCE['id']],
            'claims': claims or [{'text': '队列遵循先进先出。', 'kind': 'excerpt',
                                  'evidence': [{'sourceId': SOURCE['id'], 'quote': '队列遵循先进先出。'}]}]}


def _sse(content):
    frame = dumps({'choices': [{'delta': {'content': content}, 'finish_reason': 'stop'}]})
    return 'data: ' + frame + '\n\ndata: [DONE]\n\n'


def host(tmp_path, *, review_status='supported', claim=None, **options):
    calls = []

    def upstream(request):
        body = json.loads(request.content)
        calls.append(body)
        system = body['messages'][0]['content']
        if '证据核对员' in system:
            batch = json.loads(body['messages'][-1]['content'])['claims']
            verdicts = {'verdicts': [{'index': row['index'], 'status': review_status} for row in batch]}
            return httpx.Response(200, json={'choices': [{'message': {'content': dumps(verdicts)}, 'finish_reason': 'stop'}]})
        if '仅依据本轮有效资料回答' in system:
            content = dumps(strict_answer([claim] if claim else None))
            return httpx.Response(200, text=_sse(content), headers={'Content-Type': 'text/event-stream'})
        # Default augmented: plain Markdown, not the legacy JSON claims envelope.
        return httpx.Response(200, text=_sse(AUGMENTED), headers={'Content-Type': 'text/event-stream'})

    config = Config(data_dir=tmp_path / 'data', api_key='offline-only', **options)
    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(upstream)), start_jobs=False)
    return app, calls


def seed(app):
    platform = app.state.platform
    platform.repo.put(platform.scope(), 'source', SOURCE['id'], SOURCE, 0)


def events(response):
    return [json.loads(frame[6:]) for frame in response.text.split('\n\n') if frame.startswith('data: ')]


def post(client, *, fast_mode=False, strict=False, deep_think=False):
    payload = {'question': '队列是什么？', 'sources': [SOURCE], 'documentIds': [SOURCE['documentId']]}
    if fast_mode:
        payload['fastMode'] = True
    if strict:
        payload['sourcePolicy'] = 'strict'
    if deep_think:
        payload['deepThink'] = True
    response = client.post('/api/agent/stream', json=payload)
    assert response.status_code == 200
    return response, events(response)


def content_answer(events_):
    blocks = [event for event in events_ if event.get('type') == 'content']
    assert blocks and all(block.get('format') == 'markdown' for block in blocks)
    parsed = json.loads(''.join(block.get('text', '') for block in blocks))
    return parsed['answer']


def test_fast_mode_is_ignored_by_default_augmented_answers(tmp_path):
    app, calls = host(tmp_path)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        response, rows = post(client, fast_mode=True)
    done = rows[-1]
    assert done['answerStatus'] == 'answered' and done['sourcePolicy'] == 'augmented'
    assert done['engine'] == 'augmented-rag' and done['verification'] == 'sources-validated'
    assert done['semanticReview'] == 'not_run' and 'proseReview' not in done
    assert done['answer'] == AUGMENTED and content_answer(rows) == done['answer']
    assert len(calls) == 1 and calls[0].get('stream') is True
    assert all('证据核对员' not in body['messages'][0]['content'] for body in calls)
    assert not any(event.get('type') == 'draft' for event in rows)


def test_strict_mode_still_reviews_the_narrative_prose(tmp_path):
    app, calls = host(tmp_path)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        _, rows = post(client, strict=True)
    done = rows[-1]
    assert done['sourcePolicy'] == 'strict' and done['answerStatus'] == 'answered'
    assert done['semanticReview'] == 'claims-and-prose'
    assert done['verification'] == 'reviewed-narrative' and 'proseReview' not in done
    assert PROSE in done['answer']
    generation = [body for body in calls if body.get('stream')]
    review = [body for body in calls if not body.get('stream')]
    assert len(generation) == 1 and len(review) == 1
    assert '仅依据本轮有效资料回答' in generation[0]['messages'][0]['content']
    assert '证据核对员' in review[0]['messages'][0]['content']
    assert review[0]['response_format'] == {'type': 'json_object'}


def test_fast_mode_never_publishes_prose_when_strict_claims_are_unsupported(tmp_path):
    claim = {'text': '队列是先进先出的结构。', 'kind': 'paraphrase',
             'evidence': [{'sourceId': SOURCE['id'], 'quote': SOURCE['quote']}]}
    app, calls = host(tmp_path, review_status='unsupported', claim=claim)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        response, rows = post(client, fast_mode=True, strict=True)
    done = rows[-1]
    assert done['answerStatus'] == 'unavailable' and done['reason'] == 'CLAIMS_NEED_REVIEW'
    assert done['sourcePolicy'] == 'strict' and done['semanticReview'] == 'claims-and-prose'
    assert done['verification'] == 'not-generated'
    assert PROSE not in done['answer'] and PROSE not in response.text
    assert len([body for body in calls if body.get('stream')]) == 1
    assert len([body for body in calls if not body.get('stream')]) == 1  # review only, no fallback generation


def test_deep_think_is_opt_in_and_default_answers_disable_reasoning(tmp_path):
    app, calls = host(tmp_path / 'deep')
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        _, normal = post(client)
        _, deep = post(client, deep_think=True)
    generation = [body for body in calls if body.get('stream')]
    assert generation[0]['thinking'] == {'type': 'disabled'}
    # Capability is unknown by default: deepThink is reported as unavailable, not faked on.
    assert generation[1]['thinking'] == {'type': 'disabled'}
    codes = {notice.get('code') for notice in (deep[-1].get('notices') or [])}
    assert 'DEEP_THINK_UNAVAILABLE' in codes
    assert normal[-1]['answerStatus'] == deep[-1]['answerStatus'] == 'answered'


def test_deep_think_enables_provider_reasoning_when_capability_confirmed(tmp_path):
    app, calls = host(tmp_path / 'deep-enabled', answer_thinking_capability='enabled')
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        post(client)
        _, deep = post(client, deep_think=True)
    generation = [body for body in calls if body.get('stream')]
    assert generation[0]['thinking'] == {'type': 'disabled'}
    assert generation[1]['thinking'] == {'type': 'enabled'}
    assert deep[-1]['answerStatus'] == 'answered'
    assert not {notice.get('code') for notice in (deep[-1].get('notices') or [])} & {'DEEP_THINK_UNAVAILABLE', 'DEEP_THINK_DISABLED'}


def test_strict_mode_rejects_forged_citations_without_prose_fallback(tmp_path):
    claim = {'text': '队列永远后进先出。', 'kind': 'paraphrase',
             'evidence': [{'sourceId': SOURCE['id'], 'quote': '伪造原文'}]}
    app, calls = host(tmp_path, claim=claim)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        seed(app)
        response, rows = post(client, fast_mode=True, strict=True)
    done = rows[-1]
    assert done['answerStatus'] == 'unavailable'
    assert done['reason'] == 'INVALID_CLAIM_EVIDENCE'
    assert done['sourcePolicy'] == 'strict' and done['verification'] == 'not-generated'
    assert PROSE not in response.text and '伪造原文' not in response.text
    assert len([body for body in calls if body.get('stream')]) == 1
    assert [body for body in calls if not body.get('stream')] == []  # forged evidence never reaches the reviewer
