"""Stage 10 · R5 realtime AI original exam workflow (fake provider, no paid API).

Covers the real HTTP user path: authenticated owner -> idempotent request -> durable
segmented JobQueue pipeline -> 47 original questions through the four-layer v2 audit ->
owner-private ai_original paper. All model calls use a deterministic fake provider that
emits valid JSON per stage; the independent-solve payload is checked to contain no
answers, and no real network call is made.
"""
from __future__ import annotations

import asyncio
import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.catalog import CatalogRepository, apply_schema
from backend.xueya.catalog_ai_exam import (
    JOB_TYPE, RETRY_LIMIT, TOTAL_QUESTIONS, install_ai_exam,
)
from backend.xueya.catalog_exam import CatalogExamService, expected_slots
from backend.xueya.common import dumps
from backend.xueya.config import Config

SUBJECT_ORDER = ('数据结构', '计算机组成原理', '操作系统', '计算机网络')
SUBJECT_TOTALS = {'数据结构': 45, '计算机组成原理': 45, '操作系统': 35, '计算机网络': 25}


def slot_layout():
    return expected_slots()


def normalized(text):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', str(text or '')).lower()


class FakeExamProvider:
    """Deterministic external-model stand-in keyed by the stage system prompt."""

    def __init__(self):
        self.delay = 0.0
        self.fail_kind = None
        self.calls = []
        self.calls_by_kind = {'generate': 0, 'independent-solve': 0, 'semantic-review': 0}
        self.answers = {}
        self.invalid_first_positions = set()
        self.invalid_always_positions = set()
        self._invalid_done = set()
        self.lock = asyncio.Lock()

    async def generate(self, messages, **kwargs):
        system = str(messages[0].get('content') or '')
        payload = json.loads(messages[1]['content'])
        if '【原创命题】' in system:
            kind = 'generate'
        elif '【独立审校】' in system:
            kind = 'semantic-review'
        elif '【独立求解】' in system:
            kind = 'independent-solve'
        else:
            raise AssertionError('unexpected prompt: ' + system[:120])
        async with self.lock:
            self.calls.append({'kind': kind, 'payload': payload})
            self.calls_by_kind[kind] += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail_kind == kind:
            raise RuntimeError('fake provider unavailable')
        if kind == 'generate':
            content = {'questions': self._generate(payload)}
        elif kind == 'independent-solve':
            content = {'answers': self._solve(payload)}
        else:
            content = {'reviews': self._review(payload)}
        return {'content': json.dumps(content, ensure_ascii=False), 'model': 'fake-exam-model',
                'usage': {'prompt_tokens': 100, 'completion_tokens': 50, 'total_tokens': 150}}

    # ------------------------------------------------------------- generation
    def _generate(self, payload):
        output = []
        for slot in payload.get('slots') or []:
            position = int(slot['position'])
            subject = slot['subject']
            invalid = (position in self.invalid_always_positions
                       or (position in self.invalid_first_positions
                           and position not in self._invalid_done))
            if position in self.invalid_first_positions:
                self._invalid_done.add(position)
            for candidate_index in (0, 1):
                tag = '候选' + chr(65 + candidate_index)
                prompt = (subject + '第' + str(position) + '题（' + tag + '）：设某算法在题述输入上依次执行，'
                          '请根据所学原理判断下列说法或计算结果中正确的是（ ）。第'
                          + str(position) + '号原创槽位题，' + tag + '。')
                if invalid and slot['type'] == 'single':
                    output.append({'position': position, 'candidateIndex': candidate_index,
                                   'type': 'single', 'subject': subject,
                                   'topic': '测试考点', 'difficulty': '中等', 'prompt': prompt,
                                   'options': ['FAKE_OPTION_A', 'FAKE_OPTION_B',
                                               'FAKE_OPTION_C', 'FAKE_OPTION_D'],
                                   'answer': 9,
                                   'explanation': 'FAKE_EXPLANATION：首次生成故意越界，等待拒绝重生成。'})
                    continue
                if slot['type'] == 'single':
                    answer = (position + candidate_index) % 4
                    options = ['FAKE_OPTION_' + str(position) + '_' + str(candidate_index)
                               + '_' + str(index) + '：' + subject + '相关结论编号' + str(index)
                               for index in range(4)]
                    prompt = prompt + '下列选项中唯一正确的是（ ）。'
                    explanation = ('FAKE_EXPLANATION_' + str(position) + '_'
                                   + str(candidate_index) + '：逐项核对' + subject
                                   + '的定义与计算过程，只有' + chr(65 + answer)
                                   + '项满足全部条件，故选' + chr(65 + answer) + '。')
                    self.answers[prompt] = {'type': 'single', 'answer': answer}
                    output.append({'position': position, 'candidateIndex': candidate_index,
                                   'type': 'single', 'subject': subject, 'topic': '测试考点',
                                   'difficulty': '中等', 'prompt': prompt,
                                   'options': options, 'answer': answer,
                                   'explanation': explanation})
                    continue
                part_points = list(slot.get('partPoints') or [slot['points']])
                parts = []
                for index, points in enumerate(part_points):
                    parts.append({'id': 'p' + str(index + 1),
                                  'label': '第' + str(index + 1) + '小问：说明原理并完成计算。',
                                  'points': points,
                                  'reference': 'FAKE_REFERENCE_' + str(position) + '_'
                                               + str(candidate_index) + '_' + str(index + 1)
                                               + '：完整参考解答与推导。'})
                short_prompt = (subject + '第' + str(position) + '题（' + tag + '）：某系统按题述条件运行，'
                                '请分小问说明原理并计算（共' + str(slot['points']) + '分）。第'
                                + str(position) + '号原创综合题，' + tag + '。')
                self.answers[short_prompt] = {'type': 'short',
                                              'parts': [part['id'] for part in parts]}
                output.append({'position': position, 'candidateIndex': candidate_index,
                               'type': 'short', 'subject': subject, 'topic': '测试考点',
                               'difficulty': '中等', 'prompt': short_prompt, 'parts': parts,
                               'answer': 'FAKE_ANSWER_' + str(position) + '_'
                                         + str(candidate_index) + '：完整参考答案与推导。',
                               'explanation': 'FAKE_EXPLANATION_' + str(position) + '_'
                                              + str(candidate_index) + '：按小问给分，推导完整、结论明确。'})
        return output

    # ------------------------------------------------------------------ solve
    def _solve(self, payload):
        output = []
        for question in payload.get('questions') or []:
            position = int(question['position'])
            known = self.answers.get(question['prompt'])
            if known is None:
                output.append({'position': position, 'derivation': '未知题目',
                               'unique': False, 'ambiguities': ['unknown-question']})
                continue
            if question['type'] == 'single':
                output.append({'position': position,
                               'derivation': '独立推导后唯一正确项为'
                                             + str(known['answer']),
                               'optionChecks': ['A: 逐项核对', 'B: 逐项核对'],
                               'finalAnswer': known['answer'],
                               'unique': True, 'ambiguities': []})
                continue
            output.append({'position': position,
                           'derivation': '逐小问独立推导，条件充分且答案唯一',
                           'parts': {part_id: {'steps': '推导步骤',
                                               'answer': '独立求解结论-' + part_id}
                                     for part_id in known['parts']},
                           'unique': True, 'ambiguities': []})
        return output

    # ----------------------------------------------------------------- review
    def _review(self, payload):
        return [{'position': int(question['position']),
                 'semantic': 'consistent', 'teaching': 'pass',
                 'finalAnswerMatches': True, 'issues': [], 'correctedAnswer': None}
                for question in payload.get('questions') or []]

    # -------------------------------------------------------------- observers
    @property
    def model_calls(self):
        return sum(self.calls_by_kind.values())

    def solve_payloads(self):
        return [call['payload'] for call in self.calls if call['kind'] == 'independent-solve']


def make_app(tmp_path, provider):
    return create_app(Config(data_dir=tmp_path / 'data', catalog_enabled=True,
                             auto_import_demo=False, auto_import_stack=False,
                             auto_import_corpus=False),
                      provider=provider, start_jobs=True)


@pytest.fixture
def harness(tmp_path):
    provider = FakeExamProvider()
    app = make_app(tmp_path, provider)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        db = app.state.platform.db
        apply_schema(db)
        install_ai_exam(app)
        headers = {'X-Xueya-Token': app.state.token}
        yield {'client': client, 'app': app, 'provider': provider,
               'headers': headers, 'db': db}
    app.state.platform and None


def submit_request(harness, operation_id, note=None, headers=None):
    body = {'operationId': operation_id}
    if note is not None:
        body['note'] = note
    response = harness['client'].post('/api/learning/space/catalog/exams/ai/requests',
                                      headers=headers or harness['headers'], json=body)
    assert response.status_code == 200, response.text
    return response.json()['request']


def request_url(request_id):
    return '/api/learning/space/catalog/exams/ai/requests/' + request_id


def get_request(harness, request_id, headers=None):
    response = harness['client'].get(request_url(request_id),
                                     headers=headers or harness['headers'])
    assert response.status_code == 200, response.text
    return response.json()['request']


def wait_request(harness, request_id, *, timeout=180, headers=None, observe=None):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = get_request(harness, request_id, headers=headers)
        if observe is not None:
            observe(last)
        if last['status'] in ('succeeded', 'failed', 'cancelled'):
            return last
        time.sleep(0.02)
    raise AssertionError('request did not finish: ' + json.dumps(last, ensure_ascii=False)[:3000])


def wait_until(predicate, *, timeout=60, interval=0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError('condition was not reached in time')


def wait_reopened(harness, request_id, *, headers=None, timeout=180):
    """Wait until a retried job reopens the failed request, then wait for the outcome."""
    def reopened():
        snapshot = get_request(harness, request_id, headers=headers)
        return snapshot if snapshot['status'] in ('running', 'succeeded') else None
    snapshot = wait_until(reopened, timeout=timeout)
    if snapshot['status'] == 'succeeded':
        return snapshot
    return wait_request(harness, request_id, headers=headers, timeout=timeout)


def ledger_state(db, request_id):
    row = db.one('SELECT request_json FROM generation_requests WHERE id=?', (request_id,))
    assert row is not None
    return json.loads(row['request_json'])


def assert_no_answer_leak(text):
    assert 'FAKE_REFERENCE' not in text
    assert 'FAKE_ANSWER' not in text
    assert 'FAKE_EXPLANATION' not in text
    assert '"reference"' not in text


def test_realtime_ai_focus_from_request_to_paper(harness):
    client, headers = harness['client'], harness['headers']
    endpoint = '/api/learning/space/catalog/exams'
    value = {'operationId': 'op-focus', 'name': '网络强化', 'focusSubjects': ['计算机网络']}
    reply = client.post(endpoint + '/ai/requests', headers=headers, json=value)
    assert reply.status_code == 200, reply.text
    request = reply.json()['request']
    assert request['title'] == '网络强化' and request['focusSubjects'] == ['计算机网络']
    assert sum(slot['subject'] == '计算机网络' for slot in request['slots'][:40]) == 14
    final = wait_request(harness, request['requestId'])
    assert final['status'] == 'succeeded', final
    assert final['progress']['percent'] == 100
    paper = client.get(endpoint + '/' + final['paperId'], headers=headers).json()['paper']
    assert paper['title'] == '网络强化' and paper['total_score'] == 150
    assert sum(q['body']['subject'] == '计算机网络' for q in paper['questions'][:40]) == 14
    library = client.get(endpoint + '?library=1', headers=headers).json()
    assert library['mockPapers'][0]['title'] == '网络强化'


# --------------------------------------------------------------------- success
def test_realtime_ai_paper_full_success(harness):
    db, provider, client = harness['db'], harness['provider'], harness['client']
    headers = harness['headers']
    provider.delay = 0.02
    created = submit_request(harness, 'op-full-success', note='实时原创整卷')
    assert created['requestId'].startswith('ai-exam-request-')
    assert created['status'] in ('queued', 'running')
    assert created['blueprint']['version'] == 2
    assert created['blueprint']['questionCount'] == 47
    assert created['blueprint']['totalScore'] == 150
    request_id = created['requestId']

    observed = []

    def observe(snapshot):
        if len(observed) < 400:
            observed.append({'status': snapshot['status'], 'stage': snapshot['stage'],
                             'approved': snapshot['progress']['approved'],
                             'total': snapshot['progress']['total']})

    final = wait_request(harness, request_id, observe=observe)
    assert final['status'] == 'succeeded', final
    assert final['error'] is None
    assert final['progress']['approved'] == TOTAL_QUESTIONS
    assert final['progress']['total'] == TOTAL_QUESTIONS
    assert final['progress']['percent'] == 100
    assert final['blueprint']['id'] == 'blueprint-408-standard-v2'
    paper_id = final['paperId']
    assert paper_id

    # Real progress: at least one live running snapshot before completion.
    live = [item for item in observed if item['status'] == 'running']
    assert live, observed
    assert any(item['stage'] in ('generating', 'auditing', 'resuming') for item in live)
    assert any(0 < item['approved'] < TOTAL_QUESTIONS for item in live), observed
    assert all(item['total'] == TOTAL_QUESTIONS for item in observed)

    # ------------------------------------------------- blueprint + paper snapshot
    paper = db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
    assert paper is not None
    assert paper['mode'] == 'ai_original' and paper['status'] == 'ready'
    assert paper['owner_id'] == 'local-user'
    assert paper['total_score'] == 150 and paper['duration_minutes'] == 180
    source = json.loads(paper['source_ref'])
    assert source['blueprintVersion'] == 2 and source['realtime'] is True
    assert source['templateReused'] is False and source['requestId'] == request_id
    assert source['generationMode'] == 'realtime-ai-original'

    layout = slot_layout()
    rows = db.all('SELECT position,question_id,question_version,points,body_snapshot '
                  'FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
    assert len(rows) == 47
    assert [row['position'] for row in rows] == list(range(1, 48))
    assert [row['points'] for row in rows] == [slot['points'] for slot in layout]
    assert [row['question_version'] for row in rows] == [1] * 47
    question_ids = [row['question_id'] for row in rows]
    assert len(set(question_ids)) == 47
    prompts, subject_scores = [], {}
    for row, slot in zip(rows, layout):
        body = json.loads(row['body_snapshot'])
        assert body['slot'] == row['position']
        assert body['blueprintVersion'] == 2
        assert body['subject'] == slot['subject']
        assert body['points'] == slot['points']
        assert body['type'] == ('single' if slot['type'] == 'single' else 'short')
        assert 'answer' not in body and 'explanation' not in body
        if body['type'] == 'short':
            assert sum(part['points'] for part in body['parts']) == slot['points']
            assert all('reference' not in part for part in body['parts'])
        prompts.append(normalized(body['prompt']))
        subject_scores[slot['subject']] = subject_scores.get(slot['subject'], 0) + slot['points']
    assert len(set(prompts)) == 47
    assert subject_scores == SUBJECT_TOTALS
    assert sum(row['points'] for row in rows) == 150

    answer_rows = db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers '
                         'WHERE paper_id=?', (paper_id,))
    assert len(answer_rows) == 47
    for answer_row in answer_rows:
        answer = json.loads(answer_row['answer_json'])
        if answer_row['rubric_json']:
            rubric = json.loads(answer_row['rubric_json'])
            assert isinstance(rubric, list) and rubric
            assert all(part['reference'].startswith('FAKE_REFERENCE') for part in rubric)
        else:
            assert isinstance(answer, int) and 0 <= answer < 4

    # ------------------------------------------- questions are private + audited
    questions = db.all('SELECT id,owner_id,visibility,scene,status FROM questions '
                       'WHERE id IN (' + ','.join('?' for _ in question_ids) + ')',
                       tuple(question_ids))
    assert len(questions) == 47
    for question in questions:
        assert question['owner_id'] == 'local-user'
        assert question['visibility'] == 'personal'
        assert question['scene'] == 'exam408'
        assert question['status'] == 'active'
    versions = db.all('SELECT question_id,review_status,license_status,content_hash,source_type,subject '
                      'FROM question_versions WHERE question_id IN ('
                      + ','.join('?' for _ in question_ids) + ')', tuple(question_ids))
    assert len(versions) == 47
    for version in versions:
        assert version['review_status'] == 'approved'
        assert version['license_status'] == 'original'
        assert version['source_type'] == 'ai_original'
        assert version['subject'] in SUBJECT_TOTALS
        assert re.fullmatch(r'[0-9a-f]{64}', version['content_hash'])
    audits = db.all('SELECT question_id,verdict,audit_version,independent_json,semantic_json,structural_ok '
                    'FROM question_audits WHERE question_id IN ('
                    + ','.join('?' for _ in question_ids) + ')', tuple(question_ids))
    assert len(audits) == 47
    for audit in audits:
        assert audit['verdict'] == 'approved'
        assert audit['audit_version'] == 'qa-v2.0'
        assert audit['structural_ok'] == 1
        assert json.loads(audit['independent_json'])['status'] == 'ok'
        assert json.loads(audit['semantic_json'])['status'] == 'ok'
    publications = db.all('SELECT question_id FROM question_publications WHERE question_id IN ('
                          + ','.join('?' for _ in question_ids) + ')', tuple(question_ids))
    assert publications == []

    # ---------------------------------------------------------- public pool clean
    assert db.one("SELECT COUNT(*) n FROM questions WHERE visibility='public_fixed'")['n'] == 0
    assert CatalogExamService(db)._pool() == []

    # --------------------------------------------------------------- ledger/usage
    calls = provider.calls
    # 20 single batches (2 slots) + 7 comprehensive batches (1 slot) = 27 batches;
    # per-question solve/review for the 47 generated questions.
    assert provider.calls_by_kind == {'generate': 27, 'independent-solve': 47,
                                      'semantic-review': 47}
    assert provider.model_calls == 121
    assert final['usage']['modelCalls'] == 121
    assert final['usage']['completedCalls'] == 121
    assert final['usage']['promptTokens'] == 12100
    assert final['usage']['completionTokens'] == 6050
    assert final['usage']['amount'] is None
    assert final['usage']['amountStatus'] == 'unknown'
    stored = ledger_state(db, request_id)
    ledger_calls = stored['ledger']['calls']
    assert len(ledger_calls) == 121
    assert {call['purpose'] for call in ledger_calls} == {
        'generate', 'independent-solve', 'semantic-review'}
    for call in ledger_calls:
        assert call['model'] == 'fake-exam-model'
        assert call['amount'] is None and call['amountStatus'] == 'unknown'
        assert call['jobId'] and call['requestId'] == request_id
        assert call['promptTokens'] == 100 and call['completionTokens'] == 50
        assert call['outcome'] == 'completed'

    # Independent solve must never receive answers/references/explanations.
    for solve_payload in provider.solve_payloads():
        text = json.dumps(solve_payload, ensure_ascii=False)
        assert 'answer' not in text
        assert 'explanation' not in text
        assert 'reference' not in text
        assert 'FAKE_REFERENCE' not in text
        assert 'FAKE_ANSWER' not in text
        assert 'FAKE_EXPLANATION' not in text

    # ------------------------------------------------------------- answer hiding
    detail_text = client.get(request_url(request_id), headers=headers).text
    list_text = client.get('/api/learning/space/catalog/exams/ai/requests', headers=headers).text
    events_text = client.get(request_url(request_id) + '/events', headers=headers).text
    for text in (detail_text, list_text, events_text):
        assert_no_answer_leak(text)
    paper_response = client.get('/api/learning/space/catalog/exams/' + paper_id, headers=headers)
    assert paper_response.status_code == 200
    paper_json = paper_response.json()['paper']
    assert paper_json['answers'] == {}
    assert paper_json['blueprintVersion'] == 2
    assert len(paper_json['questions']) == 47
    assert_no_answer_leak(paper_response.text)

    # ------------------------------------------------------------------- events
    events = client.get(request_url(request_id) + '/events',
                        headers=headers, params={'after': 0}).json()
    assert events['terminal'] is True
    assert events['events'] and events['next'] == events['events'][-1]['seq']
    types = [event['type'] for event in events['events']]
    assert 'request-created' in types and 'succeeded' in types
    assert 'batch-audited' in types
    tail = client.get(request_url(request_id) + '/events',
                      headers=headers, params={'after': events['next']}).json()
    assert tail['events'] == []

    # ---------------------------------------- the paper opens / saves / submits
    started = client.post('/api/learning/space/catalog/exams/' + paper_id + '/start',
                          headers=headers)
    assert started.status_code == 200, started.text
    running = started.json()['paper']
    assert running['status'] == 'running'
    answers = {}
    self_scores = {}
    for item in running['questions']:
        body = item['body']
        if body['type'] == 'single':
            answers[item['questionId']] = 0
        else:
            answers[item['questionId']] = {part['id']: '学生作答-' + part['id']
                                           for part in body['parts']}
            self_scores[item['questionId']] = item['points']
    saved = client.post('/api/learning/space/catalog/exams/' + paper_id + '/answers',
                        headers=headers, json={'answers': answers})
    assert saved.status_code == 200, saved.text
    submitted = client.post('/api/learning/space/catalog/exams/' + paper_id + '/submit',
                            headers=headers, json={'selfScores': self_scores})
    assert submitted.status_code == 200, submitted.text
    result = submitted.json()['paper']['result']
    assert result['maxScore'] == 150 and result['pendingPoints'] == 0
    assert 0 <= result['score'] <= 150
    assert len(result['questions']) == 47

    # ---------------------------------------------- duplicate operationId is free
    calls_before = provider.model_calls
    replay = submit_request(harness, 'op-full-success')
    assert replay['requestId'] == request_id
    assert replay['status'] == 'succeeded' and replay['paperId'] == paper_id
    assert provider.model_calls == calls_before
    assert db.one("SELECT COUNT(*) n FROM generation_requests WHERE owner_id='local-user'")['n'] == 1
    assert db.one('SELECT COUNT(*) n FROM papers')['n'] == 1

    # ------------------------------------------------------------- bad auth paths
    denied = client.post('/api/learning/space/catalog/exams/ai/requests',
                         headers={'X-Xueya-Token': 'wrong'},
                         json={'operationId': 'op-denied'})
    assert denied.status_code == 403 and denied.json()['error'] == 'AUTH_REQUIRED'
    bad = client.post('/api/learning/space/catalog/exams/ai/requests',
                      headers=headers, json={'operationId': 'bad id with spaces'})
    assert bad.status_code == 400
    assert bad.json()['error'] == 'AI_EXAM_INVALID_OPERATION_ID'


def test_rejected_slot_is_regenerated_then_succeeds(harness):
    provider = harness['provider']
    provider.invalid_first_positions = {2}
    created = submit_request(harness, 'op-retry-slots')
    final = wait_request(harness, created['requestId'])
    assert final['status'] == 'succeeded', final
    assert final['progress']['approved'] == 47
    generate_payloads = [call['payload'] for call in provider.calls
                         if call['kind'] == 'generate']
    assert sum(1 for payload in generate_payloads
               if any(int(slot['position']) == 2 for slot in payload['slots'])) == 2
    state = ledger_state(harness['db'], created['requestId'])
    assert int(state['attempts']['2']) == 1
    assert len(state['drafts']) == 47
    rows = harness['db'].all('SELECT body_snapshot FROM paper_questions WHERE paper_id=?',
                             (final['paperId'],))
    assert len(rows) == 47
    assert '首次生成故意越界' not in json.dumps(
        [json.loads(row['body_snapshot']) for row in rows], ensure_ascii=False)


def test_retry_limit_exhaustion_fails_without_partial_paper(harness):
    db, provider = harness['db'], harness['provider']
    provider.invalid_always_positions = {2}
    created = submit_request(harness, 'op-retry-exhausted')
    final = wait_request(harness, created['requestId'])
    assert final['status'] == 'failed', final
    assert final['error']['code'] == 'AI_EXAM_AUDIT_RETRY_EXHAUSTED'
    assert 2 in final['error']['positions']
    assert '槽位 2' in final['error']['reason']
    assert db.one('SELECT COUNT(*) n FROM papers')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM paper_questions')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM question_audits')['n'] == 0
    # Bounded retries: initial attempt + RETRY_LIMIT regenerations for that slot.
    state = ledger_state(db, created['requestId'])
    assert int(state['attempts']['2']) == RETRY_LIMIT + 1
    assert provider.calls_by_kind['generate'] < 4 * 12


# ---------------------------------------------------------------------- cancel
def test_cancel_mid_generation_stops_model_calls_without_paper(harness):
    db, provider, client = harness['db'], harness['provider'], harness['client']
    headers = harness['headers']
    provider.delay = 0.12
    created = submit_request(harness, 'op-cancel-live')
    request_id = created['requestId']

    def enough_calls():
        return len(provider.calls) >= 2

    wait_until(enough_calls)
    # Idempotent replay while running keeps the same request and does not resubmit.
    replay = submit_request(harness, 'op-cancel-live')
    assert replay['requestId'] == request_id
    assert db.one("SELECT COUNT(*) n FROM generation_requests WHERE owner_id='local-user'")['n'] == 1

    cancelled = client.post(request_url(request_id) + '/cancel', headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()['request']['status'] in ('cancelling', 'cancelled')
    final = wait_request(harness, request_id, timeout=60)
    assert final['status'] == 'cancelled', final
    calls_at_cancel = len(provider.calls)
    time.sleep(1.0)
    assert len(provider.calls) == calls_at_cancel
    assert db.one('SELECT COUNT(*) n FROM papers')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM paper_questions')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM question_audits')['n'] == 0
    events = client.get(request_url(request_id) + '/events', headers=headers).json()
    assert events['terminal'] is True
    assert {event['type'] for event in events['events']} & {'cancel-requested', 'cancelled'}
    # A terminal cancelled request ignores a repeated cancel without side effects.
    again = client.post(request_url(request_id) + '/cancel', headers=headers)
    assert again.status_code == 200
    assert again.json()['request']['status'] == 'cancelled'


# --------------------------------------------------------------------- failure
def test_provider_failure_then_jobs_retry_recovers(harness):
    db, provider, client = harness['db'], harness['provider'], harness['client']
    headers = harness['headers']
    provider.fail_kind = 'generate'
    created = submit_request(harness, 'op-provider-failure')
    request_id = created['requestId']
    final = wait_request(harness, request_id, timeout=60)
    assert final['status'] == 'failed', final
    assert final['error']['code'] in ('AI_UNAVAILABLE', 'AI_TIMEOUT')
    assert final['error']['reason']
    assert provider.calls_by_kind['generate'] == 1  # no unbounded retry
    assert db.one('SELECT COUNT(*) n FROM papers')['n'] == 0
    assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 0
    state = ledger_state(db, request_id)
    assert state['ledger']['totals']['failedCalls'] == 1
    assert state['ledger']['calls'][-1]['outcome'] == 'failed'
    job_id = final['jobId']
    job = db.one('SELECT status,error FROM jobs WHERE id=?', (job_id,))
    assert job['status'] == 'failed' and job['error'] == 'AI_UNAVAILABLE'
    assert provider.calls_by_kind['generate'] == 1

    # jobs.retry resumes from the durable draft without repaying approved slots.
    provider.fail_kind = None
    retried = client.post('/api/platform/jobs/retry', headers=headers, json={'id': job_id})
    assert retried.status_code == 200, retried.text
    assert retried.json()['job']['status'] == 'queued'
    recovered = wait_reopened(harness, request_id, timeout=180)
    assert recovered['status'] == 'succeeded', recovered
    assert recovered['error'] is None
    assert recovered['progress']['approved'] == 47
    assert db.one('SELECT COUNT(*) n FROM papers')['n'] == 1
    assert db.one('SELECT COUNT(*) n FROM questions')['n'] == 47
    assert provider.calls_by_kind['generate'] == 28  # 1 failed + 27 successful batches


# --------------------------------------------------------------- cross account
def _accounts(db):
    records = []
    for row in db.all("SELECT value FROM meta WHERE key='local-account-v1' "
                      "OR key LIKE 'account-v2:%'"):
        value = json.loads(row['value'])
        if isinstance(value.get('username'), str):
            records.append(value)
    from backend.xueya.account_scope import account_owner
    return {value['username']: account_owner(value) for value in records}


def _login(client, username, password='Password123'):
    response = client.post('/api/account/login',
                           json={'username': username, 'password': password})
    assert response.status_code == 200, response.text
    return {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}


def test_cross_account_isolation_and_no_client_owner_trust(tmp_path):
    provider = FakeExamProvider()
    app = make_app(tmp_path, provider)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        db = app.state.platform.db
        bootstrap = client.get('/api/platform/bootstrap').json()['token']
        apply_schema(db)
        install_ai_exam(app)
        setup = client.post('/api/account/setup',
                            json={'username': 'alice', 'password': 'Password123'},
                            headers={'X-Xueya-Token': bootstrap})
        assert setup.status_code == 200, setup.text
        register = client.post('/api/account/register',
                               json={'username': 'bob', 'password': 'Password123',
                                     'confirmPassword': 'Password123'})
        assert register.status_code == 200, register.text
        owners = _accounts(db)
        assert set(owners) == {'alice', 'bob'}

        alice = _login(client, 'alice')
        created = submit_request({'client': client, 'headers': alice}, 'op-alice-live',
                                 note='alice', headers=alice)
        request_id = created['requestId']
        final = wait_request({'client': client, 'headers': alice, 'db': db},
                             request_id, headers=alice)
        assert final['status'] == 'succeeded', final
        paper_id = final['paperId']
        row = db.one('SELECT owner_id,request_json FROM generation_requests WHERE id=?',
                     (request_id,))
        assert row['owner_id'] == owners['alice']
        assert db.one('SELECT owner_id FROM papers WHERE id=?', (paper_id,))['owner_id'] == owners['alice']

        # A spoofed owner in the body is ignored; the authenticated owner wins.
        spoof = client.post('/api/learning/space/catalog/exams/ai/requests', headers=alice,
                            json={'operationId': 'op-alice-spoof', 'owner': owners['bob']})
        assert spoof.status_code == 200
        spoof_id = spoof.json()['request']['requestId']
        spoof_row = db.one('SELECT owner_id FROM generation_requests WHERE id=?', (spoof_id,))
        assert spoof_row['owner_id'] == owners['alice']
        wait_request({'client': client, 'headers': alice, 'db': db}, spoof_id, headers=alice)

        bob = _login(client, 'bob')
        other = client.get(request_url(request_id), headers=bob)
        assert other.status_code == 404 and other.json()['error'] == 'AI_EXAM_REQUEST_NOT_FOUND'
        assert client.get(request_url(request_id) + '/events', headers=bob).status_code == 404
        assert client.post(request_url(request_id) + '/cancel', headers=bob).status_code == 404
        listed = client.get('/api/learning/space/catalog/exams/ai/requests', headers=bob).json()
        assert listed['requests'] == []
        assert client.get('/api/learning/space/catalog/exams/' + paper_id,
                          headers=bob).status_code == 403

        # Owner-scoped operationId: the same id from bob creates a different request.
        bob_request = submit_request({'client': client, 'headers': bob}, 'op-alice-live',
                                     headers=bob)
        assert bob_request['requestId'] != request_id
        bob_final = wait_request({'client': client, 'headers': bob, 'db': db},
                                 bob_request['requestId'], headers=bob)
        assert bob_final['status'] == 'succeeded'
        bob_paper = db.one('SELECT owner_id FROM papers WHERE id=?', (bob_final['paperId'],))
        assert bob_paper['owner_id'] == owners['bob']
        alice = _login(client, 'alice')
        assert client.get('/api/learning/space/catalog/exams/' + bob_final['paperId'],
                          headers=alice).status_code == 403

        # Anonymous access is rejected when an account is configured.
        client.cookies.clear()
        anonymous = client.get(request_url(request_id), headers=alice)
        assert anonymous.status_code == 401


# ------------------------------------------------------------------ unit guard
def test_slot_layout_matches_v2_blueprint():
    layout = slot_layout()
    assert len(layout) == 47
    assert [slot['points'] for slot in layout[:40]] == [2] * 40
    assert [slot['points'] for slot in layout[40:]] == [13, 10, 10, 13, 8, 7, 9]
    assert sum(slot['points'] for slot in layout) == 150
    assert layout[0]['subject'] == '数据结构'
    assert layout[-1]['subject'] == '计算机网络'
    assert JOB_TYPE == 'ai-exam-generate'
    assert RETRY_LIMIT == 4
