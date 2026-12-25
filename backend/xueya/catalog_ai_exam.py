"""R5 live AI original exam workflow (owner-scoped, idempotent, cancellable).

A real user triggers POST /exams/ai/requests on the catalog API. The request row is
created under the server-authenticated account owner (a client supplied owner is never
trusted) and a durable JobQueue task is submitted with idempotencyKey derived from
owner + operationId, so a repeat submit returns the same request and never pays twice.

The job generates the fixed v2 blueprint (47 slots / 150 points: 40 singles at 2 points
plus comprehensive slots 41-47 at 13/10/10/13/8/7/9) in small batches (2-4 questions)
through the real runtime provider, and every generated question immediately goes through
the four-layer v2 audit from backend.xueya.question_audit:

1. structural check (local, no model call),
2. deterministic parameterised verification (local, when the template is recognisable),
3. independent solve through the provider WITHOUT the reference answer/explanation,
4. separate semantic/teaching review comparing answer, explanation and independent solve.

Only approved questions are kept. A rejected slot is regenerated at most twice; when a
slot is still rejected the request fails with a truthful reason and no partial paper is
written. Completed slots are never regenerated, so a retry (jobs.retry or a resumed
segment) never pays again for approved content.

The whole blueprint is validated again at assembly (positions/points/subjects/no duplicate
prompt/150 total) and then written in ONE transaction: the owner-private ai_original paper
(papers/paper_questions/paper_answers), personal/private questions + question_versions
rows (review_status approved, audit evidence in question_audits) and the request success
state. Questions never enter the public pool and no question_publications row is written.
Legacy pre-generated ai-exams templates are never read or reused by this module.

Every model call is recorded in the platform invocation ledger by the provider itself; the
request ledger additionally stores model/purpose/prompt+completion tokens/amount unknown/
jobId/requestId per call (amount is never invented). Long generations are split into
bounded segments (each JobQueue attempt has its own execution budget of model calls,
output tokens and wall time); each segment persists its durable draft in the request row
and a compact checkpoint in the job, then queues the next segment job. Cancelling stops
the job and the generation loop checks between batches; no model call happens after a
cancel is observed and no partial paper is produced.
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from datetime import datetime

from fastapi import APIRouter, Request

from .account_scope import account_owner
from .catalog import CatalogRepository
from .catalog_exam import exam_blueprint, exam_default_name, exam_generation_options, focused_slots
from .common import AppError, Scope, digest, dumps, identifier, require, utc_now
from .execution_budget import current_budget
from .invocation_context import active_job
from .jobs import TERMINAL
from .question_audit import (
    AUDIT_VERSION, RULES_VERSION, audit_payload, deterministic_check,
    independent_answer_matches, structural_check,
)
from .rag_api import borrowed_api_permit

JOB_TYPE = 'ai-exam-generate'
BLUEPRINT_ID = 'blueprint-408-standard-v2'
BLUEPRINT_VERSION = 2
TOTAL_QUESTIONS = 47
TOTAL_SCORE = 150
DURATION_MINUTES = 180
SCENE = 'exam408'
BATCH_SIZE = 2                      # blueprint slots per model batch (the card asks 2-4)
SEGMENT_CALL_LIMIT = 1              # one audit batch per bounded job attempt (real latency)
GEN_TOKENS = 4096
SOLVE_TOKENS = 2048
REVIEW_TOKENS = 2048
MAX_CALL_TIMEOUT = 150
MIN_BATCH_SECONDS = 120
RETRY_LIMIT = 4                     # per-slot regenerations after the first rejection
CHECKPOINT_DRAFT_BUDGET = 48000     # job checkpoint cap is 64KiB; keep a safety margin
EVENT_KEEP = 600
# Definite (billed, known-bad) model outcomes may regenerate the slot; transport/timeouts
# stay ambiguous and fail the request instead of silently paying again.
DEFINITE_MODEL_ERRORS = frozenset(('AI_TRUNCATED', 'AI_INVALID_RESPONSE',
                                   'AI_UNEXPECTED_TOOL_CALL', 'AI_INCOMPLETE'))
FENCE = chr(96) * 3

_STAGE_LABELS = {
    'queued': '排队中', 'generating': '正在生成题目', 'auditing': '正在独立审核',
    'assembling': '正在组装整卷', 'resuming': '恢复生成', 'succeeded': '已生成整卷',
    'failed': '生成失败', 'cancelling': '正在取消', 'cancelled': '已取消',
}

_GENERATE_SYSTEM = (
    '你是学涯 408 原创命题专家。这是 AI 原创命题，不是历年真题；禁止复制、改编任何既有试卷或模板题，'
    '不得虚构官方题源。\n'
    '【原创命题】严格按给定槽位批量原创命制题目，题干条件完整、无歧义、单一明确答案；只输出 JSON。\n'
    '硬性要求：\n'
    '1. 每道题只承担一个明确任务，不得出现“若/可能/取决于”等分支条件；只使用题干中已给的数据，'
    '不得要求外部图表、图片或未给出的数据；题干不得内嵌选项，不得泄露答案；不得使用“以上都对/以上都'
    '不对/无法判断”类选项。\n'
    '2. 题型要求：只命制“可计算、可判定、答案唯一”的题，并且必须给出具体数据/地址/参数或算法执行过程：\n'
    '   - 单选：题干必须包含具体数值、具体地址/参数或可一步到两步验算的过程，要求计算唯一结果或'
    '判定唯一结论；优先单步公式计算、单位换算、地址/时间计算、定义与边界辨析。'
    '严禁选择需要多步序列模拟才能确定答案的过程题（如页面置换/信号量P-V序列/流水线冒险序列/'
    '多趟排序执行），因为本题模型容易算错；禁止“下列关于X的说法正确/错误的是”这类纯概念罗列题。'
    '4 个选项互不相同，只有 1 个正确；answer 为 0-3 下标且必须与解析结论严格一致；'
    '写解析前必须在内心重新验算一遍，若无法确定就换更简单的题。'
    '   - 综合：给出具体系统场景（如页表/流水线/Cache/网络分组/排序执行），逐小问计算或逐步分析，'
    '每小问答案唯一可复核。解析 40-120 字，先给结论再给关键推导，不要长篇铺陈。\n'
    '3. 综合题 parts 必须与给定 partPoints 一一对应：每项含 id、label、points、reference（可复核的参考'
    '解答 80-200 字，必须写出该小问的明确结论/数值结果与评分依据，不得为空或只写“见解析”）；'
    'points 必须精确等于 partPoints 对应值与槽位分值，总分和必须等于槽位分值；answer 给出覆盖全部小问'
    '的完整参考答案（80-200 字），explanation 用 60-150 字逐小问说明评分点。\n'
    '4. 解析必须直接、确定地给出推导与结论；严禁出现质疑题目、修改题意或表示不确定的措辞（如“需重新'
    '审视”“无法确定”“说法不成立”“选项设置有误”“题目有误”“修正题意”“最终按”）。\n'
    '5. 出题后必须自行复核：把标准答案代回题干与解析，确认条件充分、答案唯一、解析与答案一致；若某题'
    '无法保证，就换成另一道你能确定的题，不能保留有疑问的题。\n'
    '6. 每个槽位必须按 candidatesPerSlot 给出互不相同的候选题（position 相同，candidateIndex 从 0 起；'
    '各题的题干、数据、设问与考点必须不同，优先覆盖不同知识点），供服务端审核择优；'
    '不得两道候选只是换数字。若本次是重新命制（retry=true），必须彻底更换考点与设问，'
    '不得与 avoidPrompts（含已拒绝题目）相似。\n'
    '7. 不得与 avoidPrompts 中任何题目重复或近似，不得使用固定模板凑题；题目须与给定科目、考点相关。\n'
    '8. 只输出 {"questions":[...]}。字段：position,candidateIndex,type,subject,topic,difficulty,prompt,'
    'options(单选),answer,explanation,parts(综合)。'
)

_SOLVE_SYSTEM = (
    '你是严格的 408/计算机课程独立解题专家，不知道也不得假设题目给出的答案正确。\n'
    '【独立求解】必须完整推导、计算或逐项论证，检查全部选项（单选）或全部小问（综合）；'
    '只有在题目条件确实不足、存在多个同样成立的答案或没有正确答案时才记录 ambiguities；'
    '不要因为解题犹豫、担心超纲或表述风格就把可确定作答的题标为 ambiguous；'
    '必须使用题干中给出的全部数据与限制，不得只给选项下标。\n'
    '综合题硬性要求：parts 必须使用输入题目 parts 的 id 原样作为键（例如 p1/p2/p3），'
    '每个输入 id 都必须出现且值为非空字符串（含推导步骤与明确结论）；不得改用 1/2/3 等键，'
    '也不得省略任何小问。\n'
    '只输出 JSON：{"answers":[{"position":1,"derivation":"完整推导","optionChecks":["A: ..."],'
    '"finalAnswer":0,"parts":{"p1":{"steps":"...","answer":"..."}},"unique":true,"ambiguities":[]}]}'
)

_REVIEW_SYSTEM = (
    '你是独立审校人。\n'
    '【独立审校】对照题目、全部选项/小问、标准答案、解析与独立求解结果，实质核对推导与数值，'
    '不能只看选项下标。semantic=consistent 表示独立求解结论与标准答案实质一致；'
    'teaching=fail 仅用于真实教学缺陷：答案错误、解析与答案矛盾、条件不足或多解、'
    '选项/小问不合理、评分点与分值不符；不要因题目难度高低或表述风格判 fail。'
    '综合题：只要每个小问的 reference 有明确结论/数值、answer 与 independent 各小问结论实质一致、'
    '评分点之和等于分值，即 teaching=pass、semantic=consistent、finalAnswerMatches=true；'
    '不要因为答案较长或小问较多而判 fail。'
    '只输出 JSON：{"reviews":[{"position":1,'
    '"semantic":"consistent|inconsistent|uncertain","teaching":"pass|fail",'
    '"finalAnswerMatches":true,"issues":[],"correctedAnswer":null}]}'
)


# --------------------------------------------------------------------------- helpers
class _InvalidCandidate(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class _InvalidModelResponse(Exception):
    pass


class AiExamFailure(AppError):
    """A truthful, content-free failure reason for the request row."""

    def __init__(self, code, reason='', positions=None):
        super().__init__(code)
        self.reason = reason
        self.positions = list(positions or [])


def _prompt_key(text):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', str(text or '')).lower()


def _parse_model_json(content):
    if not isinstance(content, str) or not content.strip():
        raise _InvalidModelResponse('empty-content')
    text = re.sub(r'\s*' + FENCE + r'\s*$', '',
                  re.sub(r'^\s*' + FENCE + r'(?:json)?\s*', '', content, flags=re.I))
    try:
        value = json.loads(text)
    except (ValueError, TypeError) as error:
        raise _InvalidModelResponse('invalid-json') from error
    if not isinstance(value, dict):
        raise _InvalidModelResponse('not-an-object')
    return value


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value != value or value in (float('inf'), float('-inf')):
        return None
    return int(value) if value.is_integer() else round(value, 2)


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value != value or value in (float('inf'), float('-inf')):
        return None
    return value


COMPREHENSIVE_FOCUS = {
    41: ('给出一个具体带权有向图（5-6 个顶点、明确邻接矩阵或边表），小问固定为：写出 Dijkstra/最短路径'
         '逐轮距离表、给出到指定顶点的最短距离与路径、说明时间复杂度；所有数据必须题干给出，答案唯一'),
    42: ('给出具体关键字序列与散列函数（除留余数法）、表长、冲突处理方式与装载因子，小问固定为：'
         '计算各关键字散列地址与冲突次数、画出最终散列表、计算查找成功 ASL；不得出现开放表述'),
    43: ('IEEE754 单精度浮点：给出具体十进制数或 32 位十六进制模式，小问固定为：符号/阶码/尾数字段'
         '拆分与偏移量计算、按规格化步骤转换并写出十六进制结果；必须给全约定与舍入规则'),
    44: ('给出具体 32 位指令格式（字段位宽、操作码、寄存器编号）与 2-3 条汇编指令及寄存器值，小问固定为：'
         '逐条写出机器码十六进制、计算总 CPI、给定主频与指令数算执行时间；不得出现未给出的数据'),
    45: ('内存管理计算：给出页大小、页表项大小、虚拟/物理地址位数与一个具体虚拟地址，小问固定为：'
         '页号/页内偏移计算、页表大小与页表级数计算、地址变换结果；所有参数题干给出'),
    46: ('进程与资源计算：给出具体资源矩阵或信号量初值与确定的 P/V 操作序列（步骤不超过 6 步），'
         '小问固定为：计算最终信号量/资源值、判断是否安全或是否死锁、说明依据；不得有开放分支'),
    47: ('网络计算：给出具体 IP 地址、子网掩码、MTU 与分组头长度，小问固定为：计算网络号/广播地址/'
         '可用主机数、分组分片数量与各片偏移；所有数据题干给出，答案数值唯一'),
}


def _part_points(points):
    """Explicit rubric split so the model sums parts to the exact slot value."""
    points = int(points)
    splits = {13: [5, 4, 4], 10: [4, 3, 3], 9: [3, 3, 3], 8: [3, 3, 2], 7: [3, 2, 2]}
    return list(splits.get(points) or [points])


def _slot_specs(focus=None):
    output = []
    for slot in focused_slots(focus):
        value = dict(slot)
        if slot['type'] == 'single':
            value['questionType'] = 'single'
            value['optionCount'] = 4
        else:
            value['questionType'] = 'short'
            value['partPoints'] = _part_points(slot['points'])
        output.append(value)
    return output


def _slot_map(focus=None):
    return {slot['position']: slot for slot in _slot_specs(focus)}


class CatalogAiExamService:
    """Owner-scoped live AI exam requests, durable segmented job and atomic assembly."""

    def __init__(self, app):
        self.app = app
        self._installed = False
        self._job_registered = False

    # -------------------------------------------------------------- lazy wiring
    @property
    def platform(self):
        return getattr(self.app.state, 'platform', None)

    @property
    def db(self):
        platform = self.platform
        require(platform is not None, 'PLATFORM_DISABLED')
        return platform.db

    @property
    def provider(self):
        return getattr(self.app.state, 'provider', None)

    @property
    def configured_model(self):
        config = getattr(self.app.state, 'config', None)
        return getattr(config, 'model', None) or 'unknown'

    def ensure_ready(self):
        """Check the explicit catalog schema and register the job type lazily.

        install_ai_exam may run while app.state.platform does not exist yet
        (create_app builds the platform inside the lifespan), so job registration is
        repeated idempotently on every API entry point after the platform exists.
        """
        CatalogRepository(self.db).ensure_schema()
        self._register_job()
        return self

    def _register_job(self):
        if self._job_registered:
            return
        platform = self.platform
        if platform is None:
            return
        platform.jobs.register(JOB_TYPE, self.execute, timeout=590)
        self._job_registered = True

    def install(self):
        """Mount the router (prepended, like the catalog router) and register the job."""
        if self._installed:
            return self.app
        install_router(self, self.app)
        self._installed = True
        if self.platform is not None:
            self._register_job()
        return self.app

    # ------------------------------------------------------------------ request
    @staticmethod
    def request_id(owner, operation_id):
        return 'ai-exam-request-' + digest([owner, operation_id])[:40]

    def _load_request(self, owner, request_id):
        row = self.db.one('SELECT * FROM generation_requests WHERE id=?', (request_id,))
        if row is None or row['owner_id'] != owner or row['scene'] != SCENE:
            return None
        return row

    def _load_state(self, owner, request_id):
        row = self._load_request(owner, request_id)
        require(row is not None, 'AI_EXAM_REQUEST_NOT_FOUND')
        return json.loads(row['request_json'])

    def _write_state(self, owner, request_id, state):
        self.db.execute(
            'UPDATE generation_requests SET request_json=?,status=?,job_id=?,result_ref=?,updated_at=? '
            'WHERE id=? AND owner_id=?',
            (dumps(state), state.get('status') or 'queued', state.get('jobId'), state.get('paperId'),
             state.get('updatedAt') or utc_now(), request_id, owner))

    @staticmethod
    def _append_event(state, event):
        state['eventSeq'] = int(state.get('eventSeq') or 0) + 1
        item = {'seq': state['eventSeq'], 'at': utc_now(), **event}
        events = state.setdefault('events', [])
        events.append(item)
        if len(events) > EVENT_KEEP:
            del events[:len(events) - EVENT_KEEP]
        return item

    def _mutate(self, owner, request_id, mutate, *, event=None):
        with self.db.transaction():
            row = self._load_request(owner, request_id)
            require(row is not None, 'AI_EXAM_REQUEST_NOT_FOUND')
            state = json.loads(row['request_json'])
            mutate(state)
            state['updatedAt'] = utc_now()
            if event:
                self._append_event(state, event)
            self._write_state(owner, request_id, state)
        return state

    def _new_state(self, owner, operation_id, note):
        now = utc_now()
        return {
            'requestId': self.request_id(owner, operation_id),
            'owner': owner, 'operationId': operation_id, 'note': note or '',
            'scene': SCENE, 'courseId': 'course-default',
            'status': 'queued', 'stage': 'queued',
            'blueprint': {'id': BLUEPRINT_ID, 'version': BLUEPRINT_VERSION,
                          'questionCount': TOTAL_QUESTIONS, 'totalScore': TOTAL_SCORE,
                          'durationMinutes': DURATION_MINUTES, 'realtime': True,
                          'generationMode': 'realtime-ai-original'},
            'createdAt': now, 'updatedAt': now, 'finishedAt': None,
            'drafts': {}, 'attempts': {}, 'rejections': {}, 'evaluated': [],
            'ledger': {'calls': [], 'totals': {}},
            'events': [], 'eventSeq': 0,
            'jobId': None, 'paperId': None, 'error': None,
            'activeRunner': False, 'runnerJobId': None, 'segments': 0,
        }

    def create_request(self, owner, value):
        require(isinstance(value, dict), 'INVALID_REQUEST')
        try:
            operation_id = identifier(value.get('operationId'))
        except AppError as error:
            if error.code == 'INVALID_ID':
                raise AppError('AI_EXAM_INVALID_OPERATION_ID') from error
            raise
        note = value.get('note')
        require(note is None or (isinstance(note, str) and len(note) <= 500), 'INVALID_REQUEST')
        name, focus = exam_generation_options(value)
        self.ensure_ready()
        request_id = self.request_id(owner, operation_id)
        created = False
        with self.db.transaction():
            existing = self._load_request(owner, request_id)
            if existing is not None:
                state = json.loads(existing['request_json'])
                require(state.get('operationId') == operation_id, 'IDEMPOTENCY_CONFLICT')
                require((state.get('requestedName') or '') == name
                        and (state.get('focusSubjects') or focus) == focus, 'IDEMPOTENCY_CONFLICT')
            else:
                state = self._new_state(owner, operation_id, note)
                state.update(title=name or exam_default_name(self.db, owner, SCENE, 'AI 原创卷'),
                             requestedName=name, focusSubjects=focus)
                state['blueprint']['id'] = exam_blueprint(focus)['id']
                now = state['createdAt']
                self._append_event(state, {'type': 'request-created', 'status': 'queued'})
                self.db.execute(
                    'INSERT INTO generation_requests(id,owner_id,scene,request_json,budget_json,status,'
                    'job_id,result_ref,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (request_id, owner, SCENE, dumps(state), dumps({'amountStatus': 'unknown'}),
                     'queued', None, None, now, now))
                created = True
        if created or not state.get('jobId'):
            job = self._submit_segment(owner, request_id, operation_id, 1)
            def link(current):
                current['jobId'] = job['id']
            state = self._mutate(owner, request_id, link,
                                 event={'type': 'job-queued', 'jobId': job['id'], 'status': 'queued'})
        return self.public_request(state)

    def _submit_segment(self, owner, request_id, operation_id, segment):
        platform = self.platform
        require(platform is not None, 'PLATFORM_DISABLED')
        self._register_job()
        require(JOB_TYPE in platform.jobs.handlers, 'AI_EXAM_JOB_UNAVAILABLE')
        # Internal/job-queue calls may happen outside a request scope (e.g. a
        # cross-device resume script). The owner is already authenticated by the
        # caller; never substitute the ambient default account for it.
        scope = Scope(user_id=owner, course_id='course-default')
        platform.repo.require_course(scope)
        key = 'ai-exam:%d:%s' % (int(segment), digest([owner, operation_id])[:40])
        return platform.jobs.submit(owner, {
            'type': JOB_TYPE, 'courseId': scope.course_id, 'resource': 'cpu',
            'maxAttempts': 1, 'idempotencyKey': key,
            'input': {'requestId': request_id, 'owner': owner, 'operationId': operation_id,
                      'courseId': scope.course_id, 'segment': int(segment)},
        })

    def list_requests(self, owner):
        rows = self.db.all('SELECT * FROM generation_requests WHERE owner_id=? AND scene=? '
                           'ORDER BY updated_at DESC LIMIT 50', (owner, SCENE))
        output = []
        for row in rows:
            state = json.loads(row['request_json'])
            output.append(self.public_request(state))
        return output

    def get_request(self, owner, request_id):
        return self.public_request(self._load_state(owner, request_id))

    def request_events(self, owner, request_id, after=0):
        require(type(after) is int and after >= 0, 'INVALID_CURSOR')
        state = self._load_state(owner, request_id)
        events = [event for event in state.get('events') or [] if int(event.get('seq') or 0) > after][:200]
        return {'events': events,
                'next': int(events[-1]['seq']) if events else after,
                'terminal': state.get('status') in ('succeeded', 'failed', 'cancelled')}

    def cancel_request(self, owner, request_id):
        row = self._load_request(owner, request_id)
        require(row is not None, 'AI_EXAM_REQUEST_NOT_FOUND')
        state = json.loads(row['request_json'])
        if state.get('status') in ('succeeded', 'failed', 'cancelled'):
            return self.public_request(state)
        job_id = state.get('jobId')
        platform = self.platform
        job = platform.jobs.get(job_id, owner) if (platform is not None and job_id) else None
        if job is not None and job.get('status') not in TERMINAL:
            state = self._mutate(owner, request_id,
                                 lambda current: current.update(status='cancelling', stage='cancelling'),
                                 event={'type': 'cancel-requested', 'status': 'cancelling', 'jobId': job_id})
            job = platform.jobs.cancel(job_id, owner)
            if job is not None and job.get('status') in TERMINAL:
                state = self._finish_cancelled(owner, request_id)
        else:
            state = self._finish_cancelled(owner, request_id)
        return self.public_request(state)

    def _finish_cancelled(self, owner, request_id):
        def mutate(current):
            if current.get('status') == 'succeeded':
                return
            current.update(status='cancelled', stage='cancelled', activeRunner=False,
                           runnerJobId=None, finishedAt=utc_now())
        return self._mutate(owner, request_id, mutate,
                            event={'type': 'cancelled', 'status': 'cancelled'})

    def public_request(self, state):
        slots = _slot_map(state.get('focusSubjects'))
        drafts = state.get('drafts') or {}
        attempts = state.get('attempts') or {}
        evaluated = set()
        for item in state.get('evaluated') or []:
            try:
                evaluated.add(int(item))
            except (TypeError, ValueError):
                continue
        status = state.get('status') or 'queued'
        approved = len(drafts)
        rows = []
        for position in range(1, TOTAL_QUESTIONS + 1):
            slot = slots.get(position)
            if slot is None:
                continue
            if str(position) in drafts:
                slot_status = 'approved'
            elif int(attempts.get(str(position)) or 0) > RETRY_LIMIT:
                slot_status = 'exhausted'
            elif position in evaluated:
                slot_status = 'rejected-retry-pending'
            else:
                slot_status = 'pending'
            rows.append({'position': position, 'subject': slot['subject'],
                         'type': slot['questionType'], 'points': slot['points'],
                         'status': slot_status,
                         'attempts': int(attempts.get(str(position)) or 0)})
        totals = (state.get('ledger') or {}).get('totals') or {}
        progress = {
            'approved': approved, 'total': TOTAL_QUESTIONS,
            'audited': len(evaluated),
            'evaluations': sum(int(attempts.get(str(p)) or 0)
                               for p in range(1, TOTAL_QUESTIONS + 1)) + approved,
            'percent': 100 if status == 'succeeded' else min(99, int(round(approved * 100 / TOTAL_QUESTIONS))),
        }
        remaining = None
        if status == 'running' and approved and state.get('startedAt'):
            seconds = time.time() - datetime.fromisoformat(state['startedAt']).timestamp()
            remaining = max(0, round(seconds / approved * (TOTAL_QUESTIONS - approved)))
        return {
            'requestId': state['requestId'], 'operationId': state.get('operationId'),
            'title': state.get('title'), 'focusSubjects': state.get('focusSubjects'),
            'estimatedRemainingSeconds': remaining,
            'status': status, 'stage': state.get('stage') or 'queued',
            'stageLabel': _STAGE_LABELS.get(state.get('stage') or 'queued', ''),
            'blueprint': state.get('blueprint'),
            'progress': progress,
            'slots': rows,
            'jobId': state.get('jobId'), 'paperId': state.get('paperId'),
            'error': state.get('error'),
            'usage': {'modelCalls': int(totals.get('modelCalls') or 0),
                      'completedCalls': int(totals.get('completedCalls') or 0),
                      'failedCalls': int(totals.get('failedCalls') or 0),
                      'promptTokens': totals.get('promptTokens'),
                      'completionTokens': totals.get('completionTokens'),
                      'totalTokens': totals.get('totalTokens'),
                      'amount': totals.get('amount'),
                      'amountStatus': totals.get('amountStatus') or 'unknown',
                      'listCost': totals.get('listCost'), 'cost': totals.get('cost'),
                      'allowance': totals.get('allowance'),
                      'billingSource': totals.get('billingSource'),
                      'completedQuestions': approved,
                      'purposeCounts': totals.get('purposeCounts') or {}},
            'createdAt': state.get('createdAt'), 'updatedAt': state.get('updatedAt'),
            'finishedAt': state.get('finishedAt'),
        }

    # -------------------------------------------------------------- job handler
    @staticmethod
    def _current_job_id():
        context = active_job.get()
        return context.get('id') if isinstance(context, dict) else None

    def _runner_alive(self, job_id, owner):
        if not job_id:
            return False
        platform = self.platform
        if platform is None:
            return False
        job = platform.jobs.get(job_id, owner)
        return bool(job) and job.get('status') not in TERMINAL

    def _cancel_requested(self, owner, request_id):
        row = self._load_request(owner, request_id)
        if row is None:
            return True
        state = json.loads(row['request_json'])
        if state.get('status') in ('cancelling', 'cancelled'):
            return True
        job_id = state.get('jobId')
        mine = self._current_job_id()
        if job_id and mine and job_id == mine:
            platform = self.platform
            job = platform.jobs.get(job_id, owner) if platform is not None else None
            if job is not None and job.get('status') in ('cancelling', 'cancelled'):
                return True
        return False

    def _merge_checkpoint_drafts(self, owner, request_id):
        """Recover drafts mirrored in the job checkpoint after a retry (best effort)."""
        job_id = self._current_job_id()
        platform = self.platform
        if not job_id or platform is None:
            return
        job = platform.jobs.get(job_id, owner)
        checkpoint = (job or {}).get('checkpoint') or {}
        if not isinstance(checkpoint, dict) or checkpoint.get('requestId') != request_id:
            return
        drafts = checkpoint.get('drafts')
        if not isinstance(drafts, dict) or not drafts:
            return
        state = self._load_state(owner, request_id)
        missing = {key: value for key, value in drafts.items()
                   if key not in (state.get('drafts') or {})}
        if not missing:
            return
        def merge(current):
            current.setdefault('drafts', {}).update(missing)
        self._mutate(owner, request_id, merge)

    def _begin_segment(self, owner, request_id, operation_id):
        with self.db.transaction():
            row = self._load_request(owner, request_id)
            require(row is not None, 'AI_EXAM_REQUEST_NOT_FOUND')
            state = json.loads(row['request_json'])
            require(state.get('operationId') == operation_id, 'IDEMPOTENCY_CONFLICT')
            status = state.get('status')
            if status == 'succeeded':
                return 'done'
            if status == 'cancelling':
                return 'cancelling'
            if state.get('activeRunner') and self._runner_alive(state.get('runnerJobId'), owner):
                return 'busy'
            current = self._current_job_id()
            resumed = status in ('cancelled', 'failed', 'resuming')
            state.update(status='running', stage='resuming' if resumed else 'generating',
                         activeRunner=True, runnerJobId=current, finishedAt=None)
            state.setdefault('startedAt', utc_now())
            if resumed:
                state['error'] = None
            state['segments'] = int(state.get('segments') or 0) + 1
            state['updatedAt'] = utc_now()
            self._append_event(state, {'type': 'segment-start', 'status': 'running',
                                       'segment': state['segments'], 'jobId': current,
                                       'resumed': resumed,
                                       'approved': len(state.get('drafts') or {})})
            self._write_state(owner, request_id, state)
            return 'run'

    async def execute(self, scope, args, *, progress, checkpoint, commit):
        owner = args.get('owner')
        request_id = args.get('requestId')
        operation_id = args.get('operationId')
        require(isinstance(owner, str) and isinstance(request_id, str) and isinstance(operation_id, str),
                'INVALID_JOB')
        require(scope.user_id == owner, 'AUTH_SCOPE_MISMATCH')
        try:
            self.ensure_ready()
            self._merge_checkpoint_drafts(owner, request_id)
            decision = self._begin_segment(owner, request_id, operation_id)
            if decision == 'done':
                return self._job_result(self._load_state(owner, request_id))
            if decision == 'busy':
                return {'requestId': request_id, 'status': 'busy'}
            if decision == 'cancelling':
                raise asyncio.CancelledError
            state = self._load_state(owner, request_id)
            self._emit(progress, checkpoint, state)
            with borrowed_api_permit(self.platform):
                await self._run(owner, request_id, progress, checkpoint)
            if self._cancel_requested(owner, request_id):
                raise asyncio.CancelledError
            state = self._load_state(owner, request_id)
            if not self._all_approved(state):
                segment = int(args.get('segment') or 1) + 1
                next_job = self._submit_segment(owner, request_id, operation_id, segment)
                def link(current):
                    current.update(jobId=next_job['id'], status='running',
                                   activeRunner=False, runnerJobId=None)
                state = self._mutate(owner, request_id, link,
                                     event={'type': 'segment-queued', 'jobId': next_job['id'],
                                            'approved': len(state.get('drafts') or {}),
                                            'total': TOTAL_QUESTIONS})
                self._emit(progress, checkpoint, state)
                return {'requestId': request_id, 'status': 'partial',
                        'stage': state.get('stage'), 'nextJobId': next_job['id'],
                        'approved': len(state.get('drafts') or {}), 'total': TOTAL_QUESTIONS}
            paper = commit(lambda: self._assemble_paper(owner, request_id))
            state = self._load_state(owner, request_id)
            self._emit(progress, checkpoint, state, final=True)
            return {'requestId': request_id, 'status': 'succeeded', 'stage': 'succeeded',
                    'paperId': paper['id'], 'approved': TOTAL_QUESTIONS, 'total': TOTAL_QUESTIONS}
        except asyncio.CancelledError:
            self._mark_cancelled(owner, request_id)
            raise
        except Exception as error:
            if isinstance(error, AppError) and error.code == 'JOB_CANCELLED':
                self._mark_cancelled(owner, request_id)
                raise
            self._mark_failed(owner, request_id, error)
            if isinstance(error, AppError):
                raise
            code = self._error_code(error)
            reason = getattr(error, 'reason', '') or 'provider-call-failed:' + type(error).__name__
            raise AiExamFailure(code, reason) from error

    def _job_result(self, state):
        return {'requestId': state.get('requestId'), 'status': state.get('status'),
                'stage': state.get('stage'), 'paperId': state.get('paperId')}

    def _mark_cancelled(self, owner, request_id):
        row = self._load_request(owner, request_id)
        if row is None:
            return
        state = json.loads(row['request_json'])
        if state.get('status') == 'succeeded':
            return
        def mutate(current):
            current.update(status='cancelled', stage='cancelled', activeRunner=False,
                           runnerJobId=None, finishedAt=utc_now())
        try:
            self._mutate(owner, request_id, mutate,
                         event={'type': 'cancelled', 'status': 'cancelled'})
        except AppError:
            pass

    @staticmethod
    def _error_code(error):
        code = getattr(error, 'code', None)
        if isinstance(code, str) and code:
            return code
        if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
            return 'AI_TIMEOUT'
        return 'AI_UNAVAILABLE'

    def _mark_failed(self, owner, request_id, error):
        row = self._load_request(owner, request_id)
        if row is None:
            return
        state = json.loads(row['request_json'])
        if state.get('status') == 'succeeded':
            return
        code = self._error_code(error)
        reason = getattr(error, 'reason', '') or ''
        positions = getattr(error, 'positions', None) or []
        if not reason:
            reason = code if isinstance(error, AppError) else 'provider-call-failed:' + type(error).__name__
        def mutate(current):
            current.update(status='failed', stage='failed', activeRunner=False, runnerJobId=None,
                           finishedAt=utc_now(),
                           error={'code': code, 'reason': str(reason)[:500],
                                  'positions': list(positions), 'at': utc_now(),
                                  'auditVersion': AUDIT_VERSION})
        try:
            self._mutate(owner, request_id, mutate,
                         event={'type': 'failed', 'status': 'failed', 'code': code})
        except AppError:
            pass

    # ------------------------------------------------------------- run loop
    def _has_batch_budget(self):
        budget = current_budget.get()
        if budget is None:
            return True
        try:
            remaining = budget.remaining()
        except AppError:
            return False
        if remaining < MIN_BATCH_SECONDS:
            return False
        try:
            models = int(getattr(budget, 'models', 0))
            model_limit = int(getattr(budget, 'model_limit', 0)) or models + 3
            output = int(getattr(budget, 'output', 0))
            output_limit = int(getattr(budget, 'output_limit', 0))
            if models + 3 > model_limit:
                return False
            # One batch = 1 generate + up to 4 candidate solves + up to 4 reviews.
            needed = (self._token_cap(GEN_TOKENS) + 6 * self._token_cap(SOLVE_TOKENS)
                      + 6 * self._token_cap(REVIEW_TOKENS))
            if output_limit and output + needed > output_limit:
                return False
        except (TypeError, ValueError):
            pass
        return True

    def _token_cap(self, desired):
        config = getattr(self.app.state, 'config', None)
        cap = getattr(config, 'max_output_tokens', 0) or 4096
        try:
            cap = int(cap)
        except (TypeError, ValueError):
            cap = 4096
        return max(256, min(int(desired), cap))

    @staticmethod
    def _batch_for(pending, slots):
        """2-4 questions per batch; one comprehensive slot per batch stays focused."""
        if not pending:
            return []
        limit = 1 if slots[pending[0]]['type'] == 'comprehensive' else BATCH_SIZE
        return list(pending[:limit])

    def _call_timeout(self, purpose='audit'):
        budget = current_budget.get()
        if budget is None:
            return MAX_CALL_TIMEOUT if purpose == 'generate' else 60
        try:
            remaining = budget.remaining()
        except AppError:
            return 20
        if purpose == 'generate':
            # Generation runs first in a batch and may legitimately take long.
            return max(30, min(MAX_CALL_TIMEOUT, remaining - 60))
        return max(15, min(60, (remaining - 20) / 3))

    @staticmethod
    def _all_approved(state):
        drafts = state.get('drafts') or {}
        return len(drafts) == TOTAL_QUESTIONS and all(
            str(position) in drafts for position in range(1, TOTAL_QUESTIONS + 1))

    @staticmethod
    def _pending_positions(state):
        drafts = state.get('drafts') or {}
        return [position for position in range(1, TOTAL_QUESTIONS + 1)
                if str(position) not in drafts]

    async def _run(self, owner, request_id, progress, checkpoint):
        calls = 0
        while calls < SEGMENT_CALL_LIMIT:
            if self._cancel_requested(owner, request_id):
                raise asyncio.CancelledError
            state = self._load_state(owner, request_id)
            pending = self._pending_positions(state)
            if not pending:
                return
            attempts = state.get('attempts') or {}
            exhausted = [position for position in pending
                         if int(attempts.get(str(position)) or 0) > RETRY_LIMIT]
            if exhausted:
                raise self._exhausted_failure(state, exhausted)
            if not self._has_batch_budget():
                return
            batch = self._batch_for(pending, _slot_map(state.get('focusSubjects')))
            calls += await self._generate_and_audit(owner, request_id, batch, progress, checkpoint)

    @staticmethod
    def _exhausted_failure(state, positions):
        attempts = state.get('attempts') or {}
        rejections = state.get('rejections') or {}
        codes = []
        for position in positions:
            reasons = rejections.get(str(position)) or []
            code = reasons[-1] if reasons else 'unknown'
            codes.append('%d:%s' % (position, str(code)[:80]))
        rounds = max((int(attempts.get(str(position)) or 0) for position in positions),
                     default=RETRY_LIMIT + 1)
        reason = ('槽位 ' + ','.join(str(position) for position in positions) +
                  ' 连续 %d 轮审核未通过（%s），整卷不发布' % (rounds, '; '.join(codes[:6])))
        return AiExamFailure('AI_EXAM_AUDIT_RETRY_EXHAUSTED', reason, positions)

    # ----------------------------------------------------- generation + audit
    def _generation_messages(self, state, batch):
        slots = _slot_map(state.get('focusSubjects'))
        payload_slots = []
        for position in batch:
            slot = slots[position]
            value = {'position': position, 'subject': slot['subject'],
                     'type': slot['questionType'], 'points': slot['points']}
            if slot['type'] == 'single':
                value['optionCount'] = 4
            else:
                value['partPoints'] = slot['partPoints']
                focus = COMPREHENSIVE_FOCUS.get(position)
                if focus:
                    value['focus'] = focus
            payload_slots.append(value)
        avoid = []
        for draft in (state.get('drafts') or {}).values():
            prompt = ((draft or {}).get('question') or {}).get('prompt')
            if isinstance(prompt, str) and prompt:
                avoid.append(prompt[:180])
        rejected = [str(item) for item in (state.get('rejectedPrompts') or []) if isinstance(item, str)]
        avoid = (avoid[-8:] + rejected[-24:])
        attempts = state.get('attempts') or {}
        retry = any(int(attempts.get(str(position)) or 0) > 0 for position in batch)
        # Retry rounds ask for a third candidate so a run can escape a mis-solved slot
        # without exceeding the 2 regeneration rounds per slot.
        candidates_per_slot = 3 if retry else 2
        payload = {
            'task': 'generate',
            'retry': retry,
            'candidatesPerSlot': candidates_per_slot,
            'retryPositions': [position for position in batch
                               if int(attempts.get(str(position)) or 0) > 0],
            'blueprint': {'id': (state.get('blueprint') or {}).get('id', BLUEPRINT_ID), 'version': BLUEPRINT_VERSION,
                          'questionCount': TOTAL_QUESTIONS, 'totalScore': TOTAL_SCORE},
            'slots': payload_slots,
            'avoidPrompts': avoid,
            'requirements': [
                '题干必须自包含、条件完整、只有一个明确正确答案',
                '每个槽位输出 2 道互不相同的候选题（candidateIndex 0/1，position 相同）',
                '不得与 avoidPrompts 重复或近似',
                '单选题 4 个互不相同的选项，answer 为 0-3 下标，解析说明推导和所选选项',
                '综合题 parts 与 partPoints 一一对应，points 之和精确等于槽位分值，reference 必须可复核',
                '两个候选题必须使用不同考点/数据/设问；retry=true 时必须完全更换题目背景',
                '综合题若给出 focus，必须严格按 focus 指定的小问结构与数据约定命题，不得改题型或增减小问',
            ],
        }
        return [{'role': 'system', 'content': _GENERATE_SYSTEM},
                {'role': 'user', 'content': dumps(payload)}]

    def _solve_messages(self, candidates):
        questions = []
        for position, question, _structural, _deterministic in candidates:
            value = {'position': position, 'type': question['type'], 'prompt': question['prompt']}
            if question['type'] == 'single':
                value['options'] = question['options']
            else:
                value['parts'] = [{'id': part['id'], 'label': part['label'], 'points': part['points']}
                                  for part in question['parts']]
            questions.append(value)
        return [{'role': 'system', 'content': _SOLVE_SYSTEM},
                {'role': 'user', 'content': dumps({'task': 'solve', 'questions': questions})}]

    async def _solve_question(self, owner, request_id, course_id, position, question,
                              structural, deterministic, *, recheck=False):
        """One independent solve through the provider (never receives the answer)."""
        messages = self._solve_messages([(position, question, structural, deterministic)])
        if recheck:
            data = json.loads(messages[1]['content'])
            data['instruction'] = ('这是复核轮：重新审题，逐项核对题干给出的全部数据与限制后再作答；'
                                   '只有确实条件不足或多解时才标注 ambiguities。')
            messages[1] = {'role': 'user', 'content': dumps(data)}
        response = await self._model_call(owner, request_id, course_id, 'independent-solve',
                                          messages, self._token_cap(SOLVE_TOKENS), [position])
        parsed = _parse_model_json(response.get('content'))
        answers = parsed.get('answers') if isinstance(parsed, dict) else None
        independent = None
        if isinstance(answers, list):
            for answer in answers:
                if isinstance(answer, dict) and answer.get('position') == position:
                    independent = answer
                    break
        if not isinstance(independent, dict):
            return None, 'independent:missing'
        if independent.get('unique') is False or independent.get('ambiguities'):
            return None, 'independent:ambiguous'
        if question.get('type') == 'short':
            independent = self._normalise_short_parts(question, independent)
        if not independent_answer_matches(question, independent):
            return None, 'independent:mismatch'
        return independent, ''

    @staticmethod
    def _normalise_short_parts(question, independent):
        """Map solver part keys onto the exact rubric ids before comparing.

        Only key formatting is normalised (p1/P1/1); every part must still carry a
        non-empty independent answer, so the semantic gate is unchanged.
        """
        expected = [str(part.get('id')) for part in question.get('parts') or []
                    if isinstance(part, dict) and part.get('id')]
        raw = independent.get('parts')
        if not expected or not isinstance(raw, dict):
            return independent
        lowered = {str(key).strip().lower(): value for key, value in raw.items()}
        normalized = {}
        for part_id in expected:
            value = raw.get(part_id)
            if value is None:
                value = lowered.get(part_id.strip().lower())
            if value is None:
                digits = re.sub(r'\D', '', part_id)
                if digits:
                    for key, candidate in lowered.items():
                        if re.sub(r'\D', '', key) == digits:
                            value = candidate
                            break
            if value is not None:
                normalized[part_id] = value
        return {**independent, 'parts': normalized}

    def _review_messages(self, prepared):
        questions = []
        for position, question, _structural, _deterministic, independent in prepared:
            value = {'position': position, 'type': question['type'], 'prompt': question['prompt'],
                     'answer': question.get('answer'), 'explanation': question.get('explanation'),
                     'independent': independent}
            if question['type'] == 'single':
                value['options'] = question['options']
            else:
                value['parts'] = question['parts']
            questions.append(value)
        return [{'role': 'system', 'content': _REVIEW_SYSTEM},
                {'role': 'user', 'content': dumps({'task': 'review', 'questions': questions})}]

    def _validate_generated(self, slot, item):
        if not isinstance(item, dict):
            raise _InvalidCandidate('question-not-object')
        position = item.get('position')
        if position != slot['position']:
            raise _InvalidCandidate('position-mismatch')
        prompt = item.get('prompt')
        if not isinstance(prompt, str) or len(prompt.strip()) < 20:
            raise _InvalidCandidate('prompt-too-short')
        prompt = prompt.strip()
        if len(prompt) > 4000:
            raise _InvalidCandidate('prompt-too-long')
        subject = item.get('subject')
        if subject not in (None, '', slot['subject']):
            raise _InvalidCandidate('subject-mismatch')
        explanation = item.get('explanation')
        if not isinstance(explanation, str) or len(explanation.strip()) < 20:
            raise _InvalidCandidate('explanation-too-short')
        topic = item.get('topic')
        topic = topic.strip()[:80] if isinstance(topic, str) and topic.strip() else slot['subject']
        difficulty = item.get('difficulty')
        if difficulty not in ('简单', '中等', '困难'):
            difficulty = '中等'
        question = {'scene': SCENE, 'subject': slot['subject'], 'topic': topic,
                    'difficulty': difficulty, 'prompt': prompt,
                    'explanation': explanation.strip()}
        if slot['type'] == 'single':
            return self._validate_single(question, item)
        return self._validate_short(question, item, slot)

    @staticmethod
    def _validate_single(question, item):
        options = item.get('options')
        if not isinstance(options, list) or len(options) != 4:
            raise _InvalidCandidate('single-requires-four-options')
        values = [str(option).strip() for option in options]
        if any(not value for value in values):
            raise _InvalidCandidate('empty-option')
        if len(set(values)) != 4:
            raise _InvalidCandidate('duplicate-options')
        answer = item.get('answer')
        if isinstance(answer, str) and answer.strip().upper() in ('A', 'B', 'C', 'D'):
            answer = ord(answer.strip().upper()) - ord('A')
        if isinstance(answer, bool) or not isinstance(answer, int) or not 0 <= answer < 4:
            raise _InvalidCandidate('invalid-single-answer')
        question.update({'type': 'single', 'options': values, 'answer': answer})
        return question

    @staticmethod
    def _validate_short(question, item, slot):
        parts = item.get('parts')
        if not isinstance(parts, list) or not 2 <= len(parts) <= 8:
            raise _InvalidCandidate('short-parts-missing')
        normalized, seen = [], set()
        total = 0.0
        for part in parts:
            if not isinstance(part, dict):
                raise _InvalidCandidate('invalid-part')
            part_id = str(part.get('id') or '').strip()
            label = str(part.get('label') or '').strip()
            reference = str(part.get('reference') or '').strip()
            points = _number(part.get('points'))
            if not part_id or part_id in seen:
                raise _InvalidCandidate('part-id-invalid')
            seen.add(part_id)
            if not label:
                raise _InvalidCandidate('part-label-missing')
            if points is None or points <= 0:
                raise _InvalidCandidate('part-points-invalid')
            if len(reference) < 5:
                raise _InvalidCandidate('part-reference-missing')
            total += float(points)
            normalized.append({'id': part_id, 'label': label[:200], 'points': points,
                              'reference': reference[:2000]})
        if abs(total - float(slot['points'])) > 1e-9:
            raise _InvalidCandidate('part-points-total-mismatch')
        answer = item.get('answer')
        if isinstance(answer, str):
            if not answer.strip():
                raise _InvalidCandidate('missing-answer')
            answer = answer.strip()[:6000]
        elif isinstance(answer, (dict, list)):
            if not answer:
                raise _InvalidCandidate('missing-answer')
        else:
            raise _InvalidCandidate('missing-answer')
        question.update({'type': 'short', 'parts': normalized, 'answer': answer})
        return question

    @staticmethod
    def _check_candidate(question):
        structural = structural_check(question)
        deterministic = deterministic_check(question)
        if not structural.ok:
            raise _InvalidCandidate('structural:' + ','.join(structural.errors[:4]))
        if deterministic.get('status') == 'fail':
            raise _InvalidCandidate('deterministic:' + str(deterministic.get('reason'))[:80])
        if deterministic.get('status') == 'needs_manual':
            raise _InvalidCandidate('deterministic-needs-manual')
        return structural, deterministic

    async def _generate_and_audit(self, owner, request_id, positions, progress, checkpoint):
        state = self._load_state(owner, request_id)
        slots = _slot_map(state.get('focusSubjects'))
        course_id = state.get('courseId') or 'course-default'
        self._mutate(owner, request_id,
                     lambda current: current.update(stage='generating'),
                     event={'type': 'generating', 'status': 'running',
                            'positions': list(positions), 'stage': 'generating'})
        calls = 0
        reasons = {}
        approved_drafts = {}
        rejected_prompts = []
        payload = {}
        attempts = state.get('attempts') or {}
        max_attempt = max((int(attempts.get(str(position)) or 0) for position in positions), default=0)
        temperature = 0.2 if max_attempt == 0 else (0.55 if max_attempt == 1 else 0.8)
        try:
            response = await self._model_call(owner, request_id, course_id, 'generate',
                                              self._generation_messages(state, positions),
                                              self._token_cap(GEN_TOKENS), positions,
                                              temperature=temperature)
            calls += 1
            payload = _parse_model_json(response.get('content'))
        except _InvalidModelResponse:
            reasons = {position: ['generation-invalid-response'] for position in positions}
        except AppError as error:
            if error.code not in DEFINITE_MODEL_ERRORS:
                raise
            reasons = {position: ['generation:' + error.code] for position in positions}
        if payload:
            items = payload.get('questions')
            if not isinstance(items, list):
                reasons = {position: ['generation-invalid-response'] for position in positions}
                items = []
            by_position = {}
            for item in items:
                if isinstance(item, dict) and item.get('position') in positions:
                    by_position.setdefault(item['position'], []).append(item)
            for bucket in by_position.values():
                bucket.sort(key=lambda entry: (entry.get('candidateIndex') is None,
                                               entry.get('candidateIndex') or 0))
            existing_keys = {_prompt_key(((draft or {}).get('question') or {}).get('prompt'))
                             for draft in (state.get('drafts') or {}).values()}
            batch_keys = set()
            for position in positions:
                candidates = by_position.get(position) or []
                reasons.setdefault(position, [])
                if not candidates:
                    reasons[position].append('missing-from-batch')
                    continue
                approved = None
                for item in candidates:
                    try:
                        question = self._validate_generated(slots[position], item)
                    except _InvalidCandidate as error:
                        reasons[position].append(error.reason)
                        continue
                    try:
                        structural, deterministic = self._check_candidate(question)
                    except _InvalidCandidate as error:
                        reasons[position].append(error.reason)
                        continue
                    key = _prompt_key(question['prompt'])
                    if key in existing_keys or key in batch_keys:
                        reasons[position].append('duplicate-prompt')
                        continue
                    batch_keys.add(key)
                    independent, solve_reason = None, ''
                    for attempt_index in (0, 1):
                        try:
                            calls += 1
                            independent, solve_reason = await self._solve_question(
                                owner, request_id, course_id, position, question,
                                structural, deterministic, recheck=attempt_index == 1)
                        except _InvalidModelResponse:
                            solve_reason = 'solve-invalid-response'
                            break
                        except AppError as error:
                            if error.code not in DEFINITE_MODEL_ERRORS:
                                raise
                            solve_reason = 'solve:' + error.code
                            break
                        if independent is not None:
                            break
                    if independent is None:
                        reasons[position].append(solve_reason or 'independent:missing')
                        rejected_prompts.append(question['prompt'][:160])
                        continue
                    review = None
                    try:
                        calls += 1
                        review_payload = await self._model_call(
                            owner, request_id, course_id, 'semantic-review',
                            self._review_messages([(position, question, structural,
                                                    deterministic, independent)]),
                            self._token_cap(REVIEW_TOKENS), [position])
                        reviews = _parse_model_json(review_payload.get('content'))
                    except _InvalidModelResponse:
                        reasons[position].append('review-invalid-response')
                        rejected_prompts.append(question['prompt'][:160])
                        continue
                    except AppError as error:
                        if error.code not in DEFINITE_MODEL_ERRORS:
                            raise
                        reasons[position].append('review:' + error.code)
                        rejected_prompts.append(question['prompt'][:160])
                        continue
                    review_items = reviews.get('reviews') if isinstance(reviews, dict) else None
                    if isinstance(review_items, list):
                        for entry in review_items:
                            if isinstance(entry, dict) and entry.get('position') == position:
                                review = entry
                                break
                    semantic_status, semantic_reason = 'fail', 'semantic-review-missing'
                    if isinstance(review, dict):
                        if (review.get('semantic') == 'consistent'
                                and review.get('teaching') == 'pass'
                                and review.get('finalAnswerMatches') is True):
                            semantic_status, semantic_reason = 'ok', ''
                        else:
                            semantic_reason = 'semantic-or-teaching-failed'
                    if semantic_status != 'ok':
                        reasons[position].append('semantic:' + semantic_reason)
                        rejected_prompts.append(question['prompt'][:160])
                        continue
                    independent_obj = {'status': 'ok', 'reason': '', 'result': independent}
                    semantic_obj = {'status': 'ok', 'reason': '', 'result': review}
                    record = audit_payload(question, structural, deterministic,
                                          independent_obj, semantic_obj, self.configured_model)
                    if record.get('verdict') != 'approved':
                        failure = ','.join(str(code) for code in (record.get('failureReasons') or [])[:3])
                        reasons[position].append('audit:' + (failure or 'rejected'))
                        rejected_prompts.append(question['prompt'][:160])
                        continue
                    approved = {
                        'position': position, 'slot': slots[position], 'question': question,
                        'audit': record, 'approvedAt': utc_now(),
                    }
                    break
                if approved is not None:
                    approved_drafts[position] = approved
                elif not reasons.get(position):
                    reasons[position].append('no-approved-candidate')
        new_drafts = dict(approved_drafts)
        rejected = [position for position in positions if position not in new_drafts]
        def save(current):
            current.setdefault('drafts', {}).update(
                {str(key): value for key, value in new_drafts.items()})
            current.setdefault('attempts', {})
            current.setdefault('rejections', {})
            current.setdefault('rejectedPrompts', [])
            if rejected_prompts:
                current['rejectedPrompts'].extend(rejected_prompts)
                del current['rejectedPrompts'][:-40]
            evaluated = set()
            for item in current.get('evaluated') or []:
                try:
                    evaluated.add(int(item))
                except (TypeError, ValueError):
                    continue
            evaluated.update(int(position) for position in positions)
            current['evaluated'] = sorted(evaluated)
            for position in rejected:
                key = str(position)
                current['attempts'][key] = int(current['attempts'].get(key) or 0) + 1
                current['rejections'].setdefault(key, [])
                current['rejections'][key].extend(reasons.get(position) or ['unknown'])
                del current['rejections'][key][:-4]
            current['stage'] = 'auditing'
        state = self._mutate(owner, request_id, save,
                             event={'type': 'batch-audited', 'approved': len(new_drafts),
                                    'rejected': len(rejected), 'positions': list(positions),
                                    'approvedPositions': sorted(new_drafts),
                                    'rejectedPositions': sorted(rejected)})
        self._emit(progress, checkpoint, state)
        attempts = state.get('attempts') or {}
        exhausted = [position for position in positions
                     if int(attempts.get(str(position)) or 0) > RETRY_LIMIT]
        if exhausted:
            raise self._exhausted_failure(state, exhausted)
        return max(1, calls)

    # ----------------------------------------------------------- model + ledger
    async def _model_call(self, owner, request_id, course_id, purpose, messages,
                          max_output_tokens, positions, temperature=0.2):
        started = time.perf_counter()
        request_hash = digest(messages)
        job_id = self._current_job_id()
        model = self.configured_model
        try:
            response = await self.provider.generate(
                messages, scope=Scope(user_id=owner, course_id=course_id),
                temperature=temperature, timeout=self._call_timeout(purpose),
                max_output_tokens=max_output_tokens,
                response_format={'type': 'json_object'}, thinking={'type': 'disabled'})
        except asyncio.CancelledError:
            self._record_call(owner, request_id, purpose, positions, job_id, model, None,
                              started, outcome='cancelled', error_code='JOB_CANCELLED')
            raise
        except Exception as error:
            self._record_call(owner, request_id, purpose, positions, job_id, model, None,
                              started, outcome='failed', error_code=self._error_code(error))
            raise
        usage = response.get('usage') if isinstance(response, dict) else None
        model = (response or {}).get('model') or model
        self._record_call(owner, request_id, purpose, positions, job_id, model, usage,
                          started, outcome='completed', error_code=None)
        self._enrich_invocation(owner, course_id, request_hash, purpose, positions,
                                job_id, request_id, usage)
        return response or {}

    def _record_call(self, owner, request_id, purpose, positions, job_id, model, usage,
                     started, *, outcome, error_code):
        prompt_tokens = completion_tokens = None
        if isinstance(usage, dict):
            if type(usage.get('prompt_tokens')) is int:
                prompt_tokens = usage['prompt_tokens']
            if type(usage.get('completion_tokens')) is int:
                completion_tokens = usage['completion_tokens']
        total = None
        if prompt_tokens is not None and completion_tokens is not None:
            total = prompt_tokens + completion_tokens
        # OpenCode Go reports a real list_cost and remaining allowance inside
        # usage.opencode; cost is 0 when the Go subscription covers the call.
        opencode = {}
        usage_cost = None
        if isinstance(usage, dict):
            usage_cost = _finite_number(usage.get('cost'))
            if isinstance(usage.get('opencode'), dict):
                opencode = usage['opencode']
        list_cost = _finite_number(opencode.get('list_cost'))
        allowance = _finite_number(opencode.get('allowance'))
        billing_source = (opencode.get('billing_source')
                          if isinstance(opencode.get('billing_source'), str) else None)
        if list_cost is None and usage_cost is not None:
            list_cost = usage_cost
        amount_status = 'reported' if list_cost is not None else 'unknown'
        call = {'id': 'call-' + digest([request_id, purpose, utc_now(), time.perf_counter()])[:20],
                'purpose': purpose, 'model': model or 'unknown',
                'promptTokens': prompt_tokens, 'completionTokens': completion_tokens,
                'totalTokens': total, 'amount': list_cost, 'amountStatus': amount_status,
                'billingStatus': amount_status, 'listCost': list_cost,
                'cost': usage_cost, 'allowance': allowance,
                'billingSource': billing_source,
                'jobId': job_id, 'requestId': request_id,
                'positions': [int(position) for position in positions],
                'outcome': outcome, 'errorCode': error_code,
                'latencyMs': int(round((time.perf_counter() - started) * 1000)),
                'at': utc_now()}

        def update(state):
            ledger = state.setdefault('ledger', {'calls': [], 'totals': {}})
            calls = ledger.setdefault('calls', [])
            calls.append(call)
            if len(calls) > 400:
                del calls[:len(calls) - 400]
            totals = ledger.setdefault('totals', {})
            totals['modelCalls'] = int(totals.get('modelCalls') or 0) + 1
            if outcome == 'completed':
                totals['completedCalls'] = int(totals.get('completedCalls') or 0) + 1
            else:
                totals['failedCalls'] = int(totals.get('failedCalls') or 0) + 1
            totals['promptTokens'] = int(totals.get('promptTokens') or 0) + int(prompt_tokens or 0)
            totals['completionTokens'] = int(totals.get('completionTokens') or 0) + int(completion_tokens or 0)
            totals['totalTokens'] = int(totals.get('totalTokens') or 0) + int(total or 0)
            if list_cost is not None:
                totals['listCost'] = round(float(totals.get('listCost') or 0) + float(list_cost), 10)
                totals['amount'] = totals['listCost']
                totals['amountStatus'] = 'reported'
            else:
                totals.setdefault('amount', None)
                totals.setdefault('amountStatus', 'unknown')
            if usage_cost is not None:
                totals['cost'] = round(float(totals.get('cost') or 0) + float(usage_cost), 10)
            if allowance is not None:
                totals['allowance'] = allowance
            if billing_source:
                totals['billingSource'] = billing_source
            purpose_counts = totals.setdefault('purposeCounts', {})
            purpose_counts[purpose] = int(purpose_counts.get(purpose) or 0) + 1
        try:
            self._mutate(owner, request_id, update)
        except AppError:
            # Ledger bookkeeping must not replace the real generation outcome.
            pass

    def _enrich_invocation(self, owner, course_id, request_hash, purpose, positions,
                           job_id, request_id, usage=None):
        """Attach purpose/requestId and reported billing to the invocation ledger."""
        try:
            row = self.db.one('SELECT id FROM invocations WHERE user_id=? AND course_id=? '
                              'AND request_hash=? ORDER BY at DESC LIMIT 1',
                              (owner, course_id, request_hash))
            if not row:
                return
            key = 'invocation-context:' + row['id']
            meta = self.db.one('SELECT value FROM meta WHERE key=?', (key,))
            context = json.loads(meta['value']) if meta else {}
            if not isinstance(context, dict):
                context = {}
            opencode = usage.get('opencode') if isinstance(usage, dict) and isinstance(usage.get('opencode'), dict) else {}
            list_cost = _finite_number(opencode.get('list_cost'))
            if list_cost is None and isinstance(usage, dict):
                list_cost = _finite_number(usage.get('cost'))
            reported = list_cost is not None
            context.update({'purpose': purpose, 'requestId': request_id,
                            'generationRequestId': request_id,
                            'jobId': job_id or context.get('jobId'),
                            'slotPositions': [int(position) for position in positions],
                            'listCost': list_cost,
                            'allowance': _finite_number(opencode.get('allowance')),
                            'billingSource': (opencode.get('billing_source')
                                              if isinstance(opencode.get('billing_source'), str) else None),
                            'amountStatus': 'reported' if reported else 'unknown',
                            'billingStatus': 'reported' if reported else 'unknown'})
            self.db.execute('INSERT INTO meta(key,value) VALUES(?,?) '
                            'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                            (key, dumps(context)))
        except Exception:
            return

    # -------------------------------------------------------------- checkpoint
    @staticmethod
    def _progress_snapshot(state, final=False):
        approved = len(state.get('drafts') or {})
        status = state.get('status')
        percent = 100 if final or status == 'succeeded' else min(
            99, int(round(approved * 100 / TOTAL_QUESTIONS)))
        return {'percent': percent,
                'label': _STAGE_LABELS.get(state.get('stage') or 'queued', '处理中'),
                'phase': state.get('stage') or 'queued',
                'approved': approved, 'total': TOTAL_QUESTIONS,
                'attempts': sum(int(value or 0) for value in (state.get('attempts') or {}).values()),
                'jobId': state.get('jobId'), 'paperId': state.get('paperId')}

    def _checkpoint_payload(self, state):
        payload = {'requestId': state.get('requestId'), 'stage': state.get('stage'),
                   'approved': len(state.get('drafts') or {}), 'total': TOTAL_QUESTIONS,
                   'attempts': {str(key): int(value or 0)
                                for key, value in (state.get('attempts') or {}).items()},
                   'status': state.get('status'), 'updatedAt': utc_now()}
        drafts = state.get('drafts') or {}
        if drafts:
            try:
                value = dumps(drafts)
                if len(value.encode('utf-8')) <= CHECKPOINT_DRAFT_BUDGET:
                    payload['drafts'] = drafts
            except (TypeError, ValueError):
                pass
        return payload

    def _emit(self, progress, checkpoint, state, *, final=False):
        if progress:
            progress(self._progress_snapshot(state, final=final))
        if checkpoint:
            checkpoint(self._checkpoint_payload(state))


    # ---------------------------------------------------------------- assembly
    def _validate_blueprint_drafts(self, owner, request_id, state):
        drafts = state.get('drafts') or {}
        require(len(drafts) == TOTAL_QUESTIONS, 'AI_EXAM_DRAFT_INCOMPLETE')
        blueprint = exam_blueprint(state.get('focusSubjects'))
        slot_map = {slot['position']: slot for slot in blueprint['slots']}
        questions, seen_prompts, seen_ids = [], set(), set()
        subject_scores, question_scores = {}, 0
        for position in range(1, TOTAL_QUESTIONS + 1):
            draft = drafts.get(str(position))
            require(isinstance(draft, dict), 'AI_EXAM_DRAFT_INCOMPLETE')
            question = draft.get('question')
            audit = draft.get('audit') or {}
            require(isinstance(question, dict), 'AI_EXAM_ASSEMBLY_INVALID')
            require(audit.get('verdict') == 'approved', 'AI_EXAM_ASSEMBLY_INVALID')
            slot = slot_map[position]
            expected_type = 'single' if slot['type'] == 'single' else 'short'
            require(question.get('type') == expected_type, 'AI_EXAM_ASSEMBLY_INVALID')
            require(question.get('subject') == slot['subject'], 'AI_EXAM_ASSEMBLY_INVALID')
            require(structural_check(question).ok, 'AI_EXAM_ASSEMBLY_INVALID')
            key = _prompt_key(question.get('prompt'))
            require(key and key not in seen_prompts, 'AI_EXAM_DUPLICATE_PROMPT')
            seen_prompts.add(key)
            question_id = 'aiq-' + digest([owner, request_id, position])[:32]
            require(question_id not in seen_ids, 'AI_EXAM_ASSEMBLY_INVALID')
            seen_ids.add(question_id)
            if expected_type == 'short':
                require(abs(sum(float(part['points']) for part in question['parts'])
                            - float(slot['points'])) <= 1e-9, 'AI_EXAM_ASSEMBLY_INVALID')
            subject_scores[slot['subject']] = subject_scores.get(slot['subject'], 0) + slot['points']
            question_scores += slot['points']
            questions.append({'position': position, 'slot': slot, 'question': question,
                              'audit': audit, 'questionId': question_id})
        require(question_scores == TOTAL_SCORE, 'AI_EXAM_ASSEMBLY_INVALID')
        require(subject_scores == blueprint['scores'],
                'AI_EXAM_ASSEMBLY_INVALID')
        return questions, blueprint

    def _assemble_paper(self, owner, request_id):
        state = self._load_state(owner, request_id)
        if state.get('status') in ('cancelling', 'cancelled'):
            raise asyncio.CancelledError
        questions, blueprint = self._validate_blueprint_drafts(owner, request_id, state)
        platform = self.platform
        scope = platform.scope('course-default')
        require(scope.user_id == owner, 'AUTH_SCOPE_MISMATCH')
        paper_id = 'paper-ai-realtime-' + digest([owner, request_id])[:36]
        prior = self.db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
        if prior is not None:
            require(prior['owner_id'] == owner and prior['mode'] == 'ai_original', 'PAPER_FORBIDDEN')
            def succeed_prior(current):
                current.update(status='succeeded', stage='succeeded', paperId=paper_id,
                               activeRunner=False, runnerJobId=None, finishedAt=utc_now())
            self._mutate(owner, request_id, succeed_prior,
                         event={'type': 'succeeded', 'status': 'succeeded', 'paperId': paper_id})
            return {'id': paper_id}
        repo = CatalogRepository(self.db).ensure_schema()
        created = utc_now()
        totals = (state.get('ledger') or {}).get('totals') or {}
        source = {
            'seed': request_id, 'blueprintId': blueprint['id'],
            'title': state.get('title'), 'focusSubjects': state.get('focusSubjects'),
            'blueprintVersion': blueprint['version'], 'realtime': True,
            'generationMode': 'realtime-ai-original', 'templateReused': False,
            'requestId': request_id, 'operationId': state.get('operationId'),
            'auditVersion': AUDIT_VERSION, 'rulesVersion': RULES_VERSION,
            'auditGateVersion': repo.audit_gate_version(),
            'model': self.configured_model,
            'usage': {'modelCalls': totals.get('modelCalls'),
                      'promptTokens': totals.get('promptTokens'),
                      'completionTokens': totals.get('completionTokens'),
                      'amount': totals.get('amount'),
                      'amountStatus': totals.get('amountStatus') or 'unknown',
                      'listCost': totals.get('listCost'), 'cost': totals.get('cost'),
                      'allowance': totals.get('allowance'),
                      'billingSource': totals.get('billingSource')},
            'slots': [{'position': item['position'], 'questionId': item['questionId'],
                       'type': 'single' if item['slot']['type'] == 'single' else 'short',
                       'subject': item['slot']['subject'],
                       'points': item['slot']['points']} for item in questions],
        }
        snapshot_hash = digest([{'position': item['position'], 'id': item['questionId'],
                                 'version': 1, 'points': item['slot']['points']}
                                for item in questions])
        with self.db.transaction():
            fresh = self._load_state(owner, request_id)
            if fresh.get('status') in ('cancelling', 'cancelled'):
                raise asyncio.CancelledError
            self.db.execute('INSERT OR IGNORE INTO exam_blueprints(id,version,mode,exam_code,'
                            'total_score,duration_minutes,status,definition_json,created_at) '
                            'VALUES(?,?,?,?,?,?,?,?,?)',
                            (blueprint['id'], blueprint['version'], blueprint['mode'],
                             blueprint['examCode'], blueprint['totalScore'],
                             blueprint['durationMinutes'], 'active', dumps(blueprint), created))
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,'
                            'total_score,duration_minutes,snapshot_hash,source_ref,created_at,'
                            'updated_at,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, blueprint['id'], 'ai_original', None, owner, 'ready',
                             TOTAL_SCORE, DURATION_MINUTES, snapshot_hash, dumps(source),
                             created, created, 1))
            for item in questions:
                question = item['question']
                position, slot = item['position'], item['slot']
                question_id = item['questionId']
                audit = item['audit']
                value = {
                    'id': question_id, 'type': question['type'], 'prompt': question['prompt'],
                    'options': question.get('options'), 'parts': question.get('parts'),
                    'answer': question.get('answer'), 'explanation': question.get('explanation'),
                    'difficulty': question.get('difficulty') or '中等',
                    'subject': slot['subject'], 'topic': question.get('topic') or slot['subject'],
                    'courseId': None, 'sourceType': 'ai_original',
                    'sourceRef': {'requestId': request_id, 'blueprintSlot': position,
                                  'blueprintVersion': blueprint['version'], 'realtime': True,
                                  'auditVersion': AUDIT_VERSION},
                    'licenseStatus': 'original', 'visibility': 'personal', 'ownerId': owner,
                    'scene': SCENE, 'reviewStatus': 'approved',
                }
                repo.add_question(value)
                version_row = self.db.one('SELECT content_hash FROM question_versions '
                                          'WHERE question_id=? AND version=?', (question_id, 1))
                require(version_row is not None, 'AI_EXAM_ASSEMBLY_INVALID')
                audit_id = 'ai-audit-' + digest([question_id, version_row['content_hash']])[:36]
                self.db.execute(
                    'INSERT OR REPLACE INTO question_audits(id,question_id,question_version,'
                    'content_hash,audit_version,scene,subject,qtype,structural_ok,'
                    'deterministic_status,independent_status,semantic_status,teaching_status,'
                    'verdict,failure_reasons_json,independent_json,semantic_json,'
                    'deterministic_json,model,input_hash,created_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (audit_id, question_id, 1, version_row['content_hash'],
                     str(audit.get('auditVersion') or AUDIT_VERSION), SCENE, slot['subject'],
                     question['type'], 1,
                     str((audit.get('deterministic') or {}).get('status') or 'not_applicable'),
                     str((audit.get('independent') or {}).get('status') or 'ok'),
                     str((audit.get('semantic') or {}).get('status') or 'ok'), 'ok',
                     'approved', dumps(audit.get('failureReasons') or []),
                     dumps(audit.get('independent') or {}), dumps(audit.get('semantic') or {}),
                     dumps(audit.get('deterministic') or {}), str(audit.get('model') or ''),
                     str(audit.get('inputHash') or ''), created))
                review_id = 'ai-review-' + digest([question_id, version_row['content_hash']])[:36]
                self.db.execute(
                    'INSERT OR REPLACE INTO question_reviews(id,question_id,question_version,'
                    'reviewer,method,result,independent_answer,evidence,created_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?)',
                    (review_id, question_id, 1, 'ai-v2-audit',
                     'structural+deterministic+independent-solve+semantic', 'approved-v2',
                     dumps({'status': 'independent', 'result': audit.get('independent')}),
                     dumps({'auditVersion': audit.get('auditVersion'),
                            'verdict': audit.get('verdict'),
                            'contentHash': audit.get('contentHash'),
                            'structural': audit.get('structural'),
                            'deterministic': audit.get('deterministic'),
                            'model': audit.get('model')}), created))
                body = {'id': question_id, 'type': question['type'], 'prompt': question['prompt'],
                        'subject': slot['subject'], 'points': slot['points'],
                        'slot': position, 'blueprintVersion': blueprint['version']}
                if question.get('options') is not None:
                    body['options'] = question['options']
                if question.get('parts') is not None:
                    body['parts'] = [{'id': part['id'], 'label': part['label'],
                                      'points': part['points']}
                                     for part in question['parts']]
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,'
                                'question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, position, question_id, 1, slot['points'], dumps(body)))
                rubric = question.get('parts') if question.get('type') == 'short' else None
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,'
                                'rubric_json) VALUES(?,?,?,?)',
                                (paper_id, question_id, dumps(question.get('answer')),
                                 dumps(rubric) if rubric is not None else None))
            def succeed(current):
                current.update(status='succeeded', stage='succeeded', paperId=paper_id,
                               activeRunner=False, runnerJobId=None, finishedAt=utc_now())
            self._mutate(owner, request_id, succeed,
                         event={'type': 'succeeded', 'status': 'succeeded', 'paperId': paper_id})
        return {'id': paper_id}


# ---------------------------------------------------------------------------- HTTP
def _authorize(app, request):
    require(bool(re.fullmatch(r'(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?',
                              request.headers.get('host', ''))), 'ORIGIN_FORBIDDEN')
    supplied = request.headers.get('origin')
    require(not supplied or supplied == str(request.base_url).rstrip('/'), 'ORIGIN_FORBIDDEN')
    require(secrets.compare_digest(request.headers.get('x-xueya-token', ''), app.state.token),
            'AUTH_REQUIRED')


def _owner(app, request):
    account = getattr(app.state, 'account', None)
    if account is not None and account.record():
        require(account.authorized(request), 'AUTH_REQUIRED')
        record = account.current(request)
        require(record is not None, 'AUTH_REQUIRED')
        return account_owner(record)
    return 'local-user'


def install_router(service, app):
    from .app import json_body, success
    router = APIRouter(prefix='/api/learning/space/catalog')

    def authorize(request):
        _authorize(app, request)

    def owner(request):
        return _owner(app, request)

    @router.post('/exams/ai/requests')
    async def create_ai_exam_request(request: Request):
        authorize(request)
        value = await json_body(request, 16384)
        account = owner(request)
        created = service.create_request(account, value)
        return success(request=created, nextAiName=exam_default_name(service.db, account, SCENE, 'AI 原创卷'))

    @router.get('/exams/ai/requests')
    async def list_ai_exam_requests(request: Request):
        authorize(request)
        service.ensure_ready()
        account = owner(request)
        return success(requests=service.list_requests(account),
                       nextAiName=exam_default_name(service.db, account, SCENE, 'AI 原创卷'))

    @router.get('/exams/ai/requests/{request_id}')
    async def get_ai_exam_request(request: Request, request_id: str):
        authorize(request)
        service.ensure_ready()
        return success(request=service.get_request(owner(request), identifier(request_id)))

    @router.post('/exams/ai/requests/{request_id}/cancel')
    async def cancel_ai_exam_request(request: Request, request_id: str):
        authorize(request)
        service.ensure_ready()
        return success(request=service.cancel_request(owner(request), identifier(request_id)))

    @router.get('/exams/ai/requests/{request_id}/events')
    async def ai_exam_request_events(request: Request, request_id: str):
        authorize(request)
        service.ensure_ready()
        try:
            after = int(request.query_params.get('after') or 0)
        except ValueError as error:
            raise AppError('INVALID_CURSOR') from error
        return success(**service.request_events(owner(request), identifier(request_id), after))

    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
    return app


def install_ai_exam(app):
    """Wire R5 live AI exam generation into an existing app (single call from create_app).

    Safe to call before the lifespan creates app.state.platform: the router is mounted
    immediately and the JobQueue handler is registered lazily on the first API request
    (and immediately when the platform already exists, as in tests).
    """
    existing = getattr(app.state, 'catalog_ai_exam', None)
    if existing is not None:
        return app
    service = CatalogAiExamService(app)
    app.state.catalog_ai_exam = service
    return service.install()
