"""Legacy draft previews are inert for augmented answers; only real Markdown streams.

`draft_streaming` used to preview speculative claim text before verification.  The
default augmented path is now a single Markdown generation with real content SSE, so
no draft events are emitted for either flag value.  The strict path publishes only
after review; the `start_early_review` helper is still exercised by its unit tests.
"""
import asyncio
import json
from types import SimpleNamespace

from backend.xueya.agent import Agent, start_early_review

SOURCE = {'id': 'queue-1', 'documentId': 'doc-1', 'title': '队列', 'location': '第1页',
          'version': '3', 'quote': '队列遵循先进先出。队尾入队，队首出队。', 'keywords': ['队列']}

RESPONSE = '队列是一种先进先出的结构。'


def chunks(text, size=7):
    return [text[index:index+size] for index in range(0, len(text), size)]


class Model:
    def __init__(self, chunks_, **options):
        self.chunks, self.config = chunks_, SimpleNamespace(
            model='controlled', draft_streaming=options.get('draft_streaming', True),
            answer_thinking_disabled=False, max_output_tokens=4096, answer_output_tokens=4096,
            answer_repair_enabled=False, early_review=False, early_review_failfast=False,
            answer_cache_ttl=0, retrieval_limit=6, api_key='offline-only',
            agent_planning_enabled=False)

    async def stream(self, messages, **options):
        for chunk in self.chunks:
            yield {'type': 'content', 'text': chunk, 'model': 'controlled'}

    async def generate(self, *args, **kwargs):
        raise RuntimeError('no review provider in this controlled test')


def run(draft_streaming=True):
    model = Model(chunks(RESPONSE), draft_streaming=draft_streaming)
    events = asyncio.run(_collect(Agent(model).workflow({'question': '队列是什么？',
                                                         'context': {'library': [SOURCE]}})))
    return events


async def _collect(stream):
    return [event async for event in stream]


def content_answer(events):
    blocks = [event for event in events if event.get('type') == 'content']
    assert blocks and all(block.get('format') == 'markdown' for block in blocks)
    return json.loads(''.join(block.get('text', '') for block in blocks))['answer']


def test_default_augmented_ignores_legacy_draft_streaming():
    events = run(draft_streaming=True)
    assert not any(event['type'] == 'draft' for event in events), \
        'draft previews are not part of the default augmented path'
    done = events[-1]
    assert done['type'] == 'done' and done['answer'] == RESPONSE
    assert content_answer(events) == RESPONSE
    assert done['sourcePolicy'] == 'augmented' and done['answerStatus'] == 'answered'
    assert done['semanticReview'] == 'not_run'
    assert 'claims' not in done and 'proseReview' not in done
    # The only validate step reports source cleanup; no claims/prose review stage runs.
    assert not any('核对 claims' in (event.get('label') or '') or '证据核对' in (event.get('label') or '')
                   for event in events)


def test_draft_streaming_disabled_emits_no_preview():
    events = run(draft_streaming=False)
    assert not any(event['type'] == 'draft' for event in events)
    assert content_answer(events) == RESPONSE and events[-1]['answer'] == RESPONSE


class Review:
    def __init__(self):
        self.prepared = []

    async def prepare(self, claims, signal=None):
        self.prepared.append(claims)


def test_early_review_starts_only_for_reviewable_claims():
    review = Review()

    async def scenario():
        task = start_early_review(review, [{'text': '队列是先进先出的。', 'kind': 'paraphrase',
                                            'evidence': [{'sourceId': SOURCE['id'],
                                                          'quote': '队列遵循先进先出。'}]}], [SOURCE])
        assert task is not None
        await task
        only_excerpt = start_early_review(review, [{'text': '队列遵循先进先出。', 'kind': 'excerpt',
                                                    'evidence': [{'sourceId': SOURCE['id'],
                                                                  'quote': '队列遵循先进先出。'}]}], [SOURCE])
        assert only_excerpt is None
        return start_early_review(review, [], [SOURCE])

    assert asyncio.run(scenario()) is None
    assert review.prepared and review.prepared[0][0]['kind'] == 'paraphrase'


def test_early_review_ignores_unparseable_claims():
    class Broken:
        async def prepare(self, claims, signal=None):
            raise AssertionError('must not be called')

    bad = [{'text': 'x', 'kind': 'paraphrase', 'evidence': [{'sourceId': 'forged', 'quote': '伪造'}]}]
    assert asyncio.run(_task_or_none(bad)) is None


async def _task_or_none(claims):
    from backend.xueya.agent import start_early_review
    return start_early_review(object(), claims, [SOURCE])
