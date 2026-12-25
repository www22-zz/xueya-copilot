"""Catalog-based standard exam service (stage 06 core).

Standard papers are assembled only from approved, original, public catalog questions
whose rubric points equal the blueprint slot points. Answers/rubrics are stored
separately and are never returned before submission. Server time owns the deadline;
refresh/reconnect clients receive remaining seconds. Saving answers and submitting are
validated atomically against owner, status and deadline; a late submit settles the last
draft saved before the deadline and never accepts new answers or self-scores.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from .catalog import CatalogRepository
from .common import AppError, digest, dumps, identifier, require, utc_now
from .exam_state import catalog_active_question_ids
from .objective_questions import grade as grade_objective
from .objective_questions import validate as validate_objective

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT_FILE = Path(__file__).with_name('data') / 'redesign' / 'exam408-blueprint-standard-v1.json'

BLUEPRINT_VERSION = 2
STANDARD_GENERATION_SCENE = 'exam408-standard'
SINGLE_SCORE = 2
SUBJECT_ORDER = ('数据结构', '计算机组成原理', '操作系统', '计算机网络')
SUBJECT_SINGLES = {'数据结构': 11, '计算机组成原理': 11, '操作系统': 10, '计算机网络': 8}
COMPREHENSIVE_SLOTS = (
    (41, '数据结构', 13),
    (42, '数据结构', 10),
    (43, '计算机组成原理', 10),
    (44, '计算机组成原理', 13),
    (45, '操作系统', 8),
    (46, '操作系统', 7),
    (47, '计算机网络', 9),
)
SUBJECT_SCORES = {'数据结构': 45, '计算机组成原理': 45, '操作系统': 35, '计算机网络': 25}
SHORT_TYPES = ('short', 'comprehensive')
MAX_ANSWER_CHARS = 20000
REVIEW_INJECTION_LIMIT = 4
REVIEW_INJECTION_PER_SUBJECT = 2
REVIEW_CHAPTER_KEYWORDS = {
    '数据结构': (
        ('ds-c01', ('绪论', '复杂度', '渐进', '算法与程序')),
        ('ds-c02', ('线性表', '顺序表', '链表')),
        ('ds-c03', ('栈', '队列')),
        ('ds-c04', ('串', 'KMP', '数组', '矩阵', '广义表', '字符串')),
        ('ds-c05', ('树', '二叉树', '堆', '哈夫曼', '并查集')),
        ('ds-c06', ('图', '拓扑', '关键路径', '最短路径', '最小生成树', '连通')),
        ('ds-c07', ('查找', '折半', '二分', '哈希', '散列', 'B树', 'B+树')),
        ('ds-c08', ('排序', '归并', '希尔', '基数', '桶排序', '计数')),
    ),
    '计算机组成原理': (
        ('co-c02', ('数据表示', '运算', '校验', '浮点', '补码', '溢出', '海明', 'CRC', '奇偶',
                    '乘法', '除法', '移码', '原码', '反码', '字节序', '机器数', '定点', 'IEEE', 'ALU', '加法器')),
        ('co-c07', ('存储层次', '局部性', '平均访存', '多级Cache', 'AMAT', '写策略与一致性')),
        ('co-c05', ('CPU', '流水线', '控制器', '微程序', '微指令', '数据通路', '指令周期', '加速比',
                    '寄存器', '单周期', '多周期', '异常')),
        ('co-c04', ('指令格式', '指令编码', '寻址', '机器级', '机器码', '汇编', 'CISC', 'RISC', '指令系统', '操作码', 'x86')),
        ('co-c03', ('存储', 'Cache', '主存', 'DRAM', 'SRAM', 'TLB', '虚拟存储', '页式', '地址映射', '替换算法')),
        ('co-c06', ('总线', 'I/O', 'IO', '中断', 'DMA', '接口', '程序查询', '通道', '设备')),
        ('co-c01', ('概述', '性能', 'CPI', 'MIPS', 'Amdahl', '系统层次', '冯', '存储程序', '发展')),
    ),
    '操作系统': (
        ('os-c01', ('概述', '概念与功能', '内核态', '用户态', '系统调用', '中断异常', '引导', '分类', '发展', '结构与')),
        ('os-c03', ('调度', '处理机', '时间片', 'SJF', 'HRRN', '优先级', '饥饿', '多处理机')),
        ('os-c04', ('同步', '互斥', '信号量', 'PV', '管程', '临界区', '前趋', '条件变量')),
        ('os-c05', ('死锁', '银行家', '资源分配图')),
        ('os-c02', ('进程', '线程', 'PCB', '上下文', '通信', '管道', 'fork', 'exec', '僵尸', '孤儿', 'clone', 'IPC')),
        ('os-c07', ('虚拟内存', '页面置换', '缺页', '抖动', 'FIFO', 'LRU', 'Belady', '工作集', '写时复制', '请求分页')),
        ('os-c06', ('内存管理', '分页', '分段', '页表', '地址变换', '地址转换', '连续分配', '动态分区')),
        ('os-c08', ('文件', '目录', '索引', '链接', 'inode', '打开文件表', '位示图', '空闲空间', '虚拟文件系统')),
        ('os-c09', ('I/O', 'IO', '设备', '缓冲', 'SPOOLing', '磁盘', 'DMA', '通道', 'SSD', '输入输出')),
    ),
    '计算机网络': (
        ('cn-c10', ('网络安全', '安全应用层', 'TLS', 'HTTPS', 'SSL', '加密', '签名', '哈希', '防火墙',
                    '攻击', '密钥', 'Cookie', 'CSP', 'SSH', 'DNSSEC', '重放', '证书', '口令')),
        ('cn-c09', ('应用层', 'DNS', 'HTTP', 'FTP', 'SMTP', '电子邮件', 'Web', 'CDN', 'URL')),
        ('cn-c08', ('传输层', 'TCP', 'UDP')),
        ('cn-c07', ('路由协议', '路由算法', 'RIP', 'OSPF', 'BGP', '组播', 'IGMP', '移动IP', '距离向量', '链路状态')),
        ('cn-c06', ('网络层', 'IPv4', 'IPv6', 'IP地址', '子网', 'CIDR', 'ARP', 'DHCP', 'ICMP', 'NAT', 'NAPT',
                    '路由表', '分片', '转发', 'TTL', '最长前缀匹配', '路由聚合', '默认网关')),
        ('cn-c03', ('数据链路层', '链路层', '组帧', '帧定界', '差错', 'CRC', '海明', '检错', '纠错', '滑动窗口',
                    'GBN', 'SR', '停止-等待', '停止等待', '后退N帧', '透明传输', '字节填充')),
        ('cn-c04', ('局域网', 'CSMA', '以太网', 'VLAN', '交换机', '生成树', '802.11', '介质访问', 'MAC', '冲突域', '广播域')),
        ('cn-c05', ('广域网', 'PPP', 'HDLC', '网桥')),
        ('cn-c02', ('物理层', '奈奎斯特', '香农', '编码', '调制', '传输介质', '信道', '复用', '数据交换',
                    '电路交换', '报文交换', '分组交换', 'CDMA', '基带', '频带', '码元', '波特率', '传输速率', '曼彻斯特')),
        ('cn-c01', ('体系结构', '分层', '封装', 'PDU', '服务与协议', '协议、服务', '网络性能', '性能指标',
                    '时延', 'RTT', '带宽时延积', '拓扑', '网络概念', '网络组成')),
    ),
}


class ExamBlueprintError(AppError):
    """Blueprint file is missing, unreadable or does not match the fixed v2 layout."""

    def __init__(self, detail):
        super().__init__('EXAM_BLUEPRINT_INVALID')
        self.detail = detail


class ExamPoolShortage(AppError):
    """The published pool cannot fill every blueprint slot with a distinct question."""

    def __init__(self, gaps):
        super().__init__('EXAM_POOL_INSUFFICIENT')
        self.gaps = gaps
        self.detail = {'gaps': gaps}


def server_now() -> int:
    """Server-authoritative clock (tests replace this function, not client input)."""
    return int(time.time())


def expected_slots():
    """The single source of truth for blueprint v2 positions, subjects and points."""
    slots = []
    position = 1
    for subject in SUBJECT_ORDER:
        for _ in range(SUBJECT_SINGLES[subject]):
            slots.append({'position': position, 'subject': subject, 'type': 'single', 'points': SINGLE_SCORE})
            position += 1
    for comp_position, subject, points in COMPREHENSIVE_SLOTS:
        slots.append({'position': comp_position, 'subject': subject, 'type': 'comprehensive', 'points': points})
    return slots


def exam_generation_options(value):
    name = value.get('name', '')
    require(isinstance(name, str) and len(name.strip()) <= 80, 'INVALID_EXAM_NAME')
    focus = value.get('focusSubjects', list(SUBJECT_ORDER))
    require(isinstance(focus, list) and 1 <= len(focus) <= len(SUBJECT_ORDER)
            and all(isinstance(subject, str) and subject in SUBJECT_ORDER for subject in focus)
            and len(set(focus)) == len(focus), 'INVALID_EXAM_FOCUS')
    return name.strip(), [subject for subject in SUBJECT_ORDER if subject in focus]


def exam_default_name(db, owner_id, scene, prefix):
    row = db.one('SELECT COUNT(*) AS count FROM generation_requests WHERE owner_id=? AND scene=?',
                 (owner_id, scene))
    return prefix + str(row['count'] + 1)


def focused_slots(focus):
    slots = expected_slots()
    if not focus or len(focus) == len(SUBJECT_ORDER):
        return slots
    transfer = 3 if len(focus) == 3 else 2
    counts = {subject: count - (0 if subject in focus else transfer)
              for subject, count in SUBJECT_SINGLES.items()}
    for offset in range(transfer * (len(SUBJECT_ORDER) - len(focus))):
        counts[focus[offset % len(focus)]] += 1
    subjects = [subject for subject in SUBJECT_ORDER for _ in range(counts[subject])]
    for slot, subject in zip(slots, subjects):
        slot['subject'] = subject
    return slots


def exam_blueprint(focus):
    blueprint = load_blueprint()
    if not focus or len(focus) == len(SUBJECT_ORDER):
        return blueprint
    slots = focused_slots(focus)
    suffix = ''.join(str(i + 1) for i, subject in enumerate(SUBJECT_ORDER) if subject in focus)
    blueprint['id'] += '-focus-' + suffix
    blueprint['slots'] = slots
    for subject, entry in blueprint['subjects'].items():
        own_slots = [slot for slot in slots if slot['subject'] == subject]
        entry['single'] = sum(slot['type'] == 'single' for slot in own_slots)
        entry['score'] = blueprint['scores'][subject] = sum(slot['points'] for slot in own_slots)
    return blueprint


def _fail(reason):
    raise ExamBlueprintError({'reason': reason})


def validate_blueprint(blueprint):
    """Reject the legacy 13/12/9/6 blueprint or any drift from the fixed v2 layout."""
    if not isinstance(blueprint, dict):
        _fail('not-an-object')
    if blueprint.get('version') != BLUEPRINT_VERSION:
        _fail('version')
    if not isinstance(blueprint.get('id'), str) or not blueprint['id']:
        _fail('id')
    if blueprint.get('mode') != 'standard' or blueprint.get('examCode') != '408':
        _fail('mode')
    if blueprint.get('questionCount') != 47:
        _fail('questionCount')
    if blueprint.get('totalScore') != 150:
        _fail('totalScore')
    if blueprint.get('durationMinutes') != 180:
        _fail('durationMinutes')
    slots = blueprint.get('slots')
    if not isinstance(slots, list) or len(slots) != 47:
        _fail('slots-length')
    expected = expected_slots()
    for actual, wanted in zip(slots, expected):
        if not isinstance(actual, dict):
            _fail('slot-not-object')
        for key in ('position', 'subject', 'type', 'points'):
            if actual.get(key) != wanted[key]:
                _fail('slot-%s-%s' % (wanted['position'], key))
    if blueprint.get('scores') != SUBJECT_SCORES:
        _fail('scores')
    computed = {}
    for subject in SUBJECT_ORDER:
        subject_slots = [slot for slot in expected if slot['subject'] == subject]
        singles = [slot for slot in subject_slots if slot['type'] == 'single']
        comps = [slot for slot in subject_slots if slot['type'] == 'comprehensive']
        computed[subject] = {
            'single': len(singles),
            'comprehensive': len(comps),
            'singleScore': SINGLE_SCORE,
            'comprehensiveScore': sum(slot['points'] for slot in comps),
            'score': sum(slot['points'] for slot in subject_slots),
        }
        if computed[subject]['score'] != SUBJECT_SCORES[subject]:
            _fail('subject-score-' + subject)
    declared = blueprint.get('subjects')
    if declared is not None:
        if not isinstance(declared, dict) or set(declared) != set(SUBJECT_ORDER):
            _fail('subjects')
        for subject in SUBJECT_ORDER:
            value = declared.get(subject)
            if not isinstance(value, dict):
                _fail('subjects-' + subject)
            for key, wanted in computed[subject].items():
                if value.get(key) != wanted:
                    _fail('subjects-%s-%s' % (subject, key))
    return blueprint


def load_blueprint():
    try:
        blueprint = json.loads(BLUEPRINT_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError) as error:
        raise ExamBlueprintError({'reason': 'unreadable', 'error': str(error)[:200]}) from error
    return validate_blueprint(blueprint)


def public_body(body):
    """Question body as exposed before submission: never answer/rubric reference text.

    Older AI-template imports stored full part objects (including reference answers)
    inside body_snapshot; reading through this helper keeps every pre-submit answer
    path closed without rewriting the stored snapshot.
    """
    if not isinstance(body, dict):
        return {}
    value = {key: body[key] for key in ('id', 'type', 'prompt', 'subject', 'points', 'slot', 'blueprintVersion')
             if key in body}
    if body.get('options') is not None:
        value['options'] = body['options']
    if isinstance(body.get('parts'), list):
        value['parts'] = [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')}
                          for part in body['parts'] if isinstance(part, dict)]
    return value


def _number(value):
    value = round(float(value), 2)
    return int(value) if value.is_integer() else value


def _finite_score(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


class CatalogExamService:
    def __init__(self, db):
        self.db = db
        self.repo = CatalogRepository(db).ensure_schema()

    # ------------------------------------------------------------------ pool
    def _pool(self):
        rows = self.db.all(
            "SELECT q.id,v.subject,v.type,v.topic,v.prompt,v.options_json,v.parts_json,v.answer_json,v.explanation,"
            "q.current_version,v.content_hash FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "WHERE q.status='active' AND q.visibility='public_fixed' AND q.scene='exam408' "
            "AND v.subject IN ('数据结构','计算机组成原理','操作系统','计算机网络') "
            "AND v.review_status='approved' AND v.license_status IN ('original','authorized','public_domain','cc_by','cc_by_sa','local_reference') AND v.source_type!='past_exam'")
        # R1 v2 audit gate: assembly only sees questions published by the current
        # audit gate for exactly this version and content hash. A quarantined,
        # unpublished or stale-content question can never be assembled.
        return [row for row in rows
                if self.repo.publication_ok(row['id'], row['current_version'], row['content_hash'])]

    @staticmethod
    def _single_payload(row):
        try:
            options = json.loads(row['options_json']) if row['options_json'] else None
            answer = json.loads(row['answer_json'])
            validate_objective({'type': 'single', 'options': options, 'answer': answer})
        except (AppError, ValueError, TypeError):
            return None
        return {'options': options, 'answer': answer}

    @staticmethod
    def _short_payload(row, points):
        try:
            parts = json.loads(row['parts_json']) if row['parts_json'] else None
            answer = json.loads(row['answer_json'])
        except (ValueError, TypeError):
            return None
        if not isinstance(parts, list) or not parts:
            return None
        if isinstance(answer, str):
            if not answer.strip():
                return None
        elif isinstance(answer, (dict, list)):
            if not answer:
                return None
        else:
            return None
        seen = set()
        total = 0.0
        normalized = []
        for part in parts:
            if not isinstance(part, dict):
                return None
            part_id, label, value, reference = part.get('id'), part.get('label'), part.get('points'), part.get('reference')
            if not isinstance(part_id, str) or not part_id or part_id in seen:
                return None
            seen.add(part_id)
            if not isinstance(label, str) or not label.strip():
                return None
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) <= 0:
                return None
            if not isinstance(reference, str) or not reference.strip():
                return None
            total += float(value)
            normalized.append({'id': part_id, 'label': label, 'points': _number(value), 'reference': reference})
        if abs(total - float(points)) > 1e-9:
            return None
        return {'parts': normalized, 'answer': answer}

    # --------------------------------------------------------------- assembly
    @staticmethod
    def _infer_knowledge_node(subject, topic):
        """Map legacy questions without explicit links to their chapter node."""
        text = str(topic or '').strip().lower()
        if not text:
            return ''
        for node_id, keywords in REVIEW_CHAPTER_KEYWORDS.get(str(subject or '').strip(), ()):
            if any(keyword.lower() in text for keyword in keywords):
                return node_id
        return ''

    def _review_injection_plan(self, owner_id, ordered_rows, *, active_ids):
        """Pick recent missed knowledge points that can return as fresh questions.

        A point only qualifies when a different approved question in the same
        published pool tests it; the source wrong question itself is never
        enough, so a review injection always brings a new context.
        """
        candidates = self.repo.review_candidates(owner_id, limit=500)
        rows_by_id = {row['id']: row for row in ordered_rows}
        pool_ids = set(rows_by_id)
        links = self.db.all(
            "SELECT qk.question_id,qk.node_id,n.title AS node_title "
            "FROM question_knowledge qk JOIN questions q ON q.id=qk.question_id AND q.current_version=qk.question_version "
            "LEFT JOIN knowledge_nodes n ON n.id=qk.node_id")
        row_nodes = {}
        node_titles = {}
        for link in links:
            if link['question_id'] in pool_ids:
                row_nodes.setdefault(link['question_id'], []).append((link['node_id'], link['node_title'] or link['node_id']))
                node_titles.setdefault(link['node_id'], link['node_title'] or link['node_id'])
        for row in ordered_rows:
            if row['id'] in row_nodes:
                continue
            fallback = self._infer_knowledge_node(row.get('subject'), row.get('topic'))
            if fallback:
                if fallback not in node_titles:
                    node = self.db.one('SELECT title FROM knowledge_nodes WHERE id=?', (fallback,))
                    node_titles[fallback] = (node['title'] or fallback) if node else fallback
                row_nodes[row['id']] = [(fallback, node_titles[fallback])]
        plan = []
        seen_nodes = set()
        for candidate in candidates:
            source_id = candidate['questionId']
            node_id = candidate['nodeId'] or self._infer_knowledge_node(candidate.get('subject'), candidate.get('topic'))
            if not node_id or node_id in seen_nodes or source_id in active_ids:
                continue
            siblings = []
            node_title = node_titles.get(node_id, node_id)
            for row in ordered_rows:
                if row['id'] == source_id or row['id'] in active_ids:
                    continue
                for linked_node, title in row_nodes.get(row['id'], ()):
                    if linked_node == node_id:
                        siblings.append(row['id'])
                        node_title = title
                        break
            if not siblings:
                continue
            seen_nodes.add(node_id)
            plan.append({'nodeId': node_id, 'nodeTitle': node_title, 'sourceQuestionId': source_id,
                         'lastWrongAt': candidate['lastWrongAt'], 'subject': rows_by_id[siblings[0]]['subject'],
                         'siblings': set(siblings)})
        chosen, counts = [], {}
        for per_subject in range(1, REVIEW_INJECTION_PER_SUBJECT + 1):
            for item in plan:
                if len(chosen) >= REVIEW_INJECTION_LIMIT:
                    break
                if item in chosen:
                    continue
                subject = item['subject']
                if counts.get(subject, 0) >= per_subject:
                    continue
                chosen.append(item)
                counts[subject] = counts.get(subject, 0) + 1
        return chosen

    def create_standard(self, owner_id, *, seed=None, name='', focus=None):
        blueprint = exam_blueprint(focus)
        seed = str(seed) if seed is not None and str(seed) else utc_now()
        seed = seed[:200]
        slots = blueprint['slots']
        pool = self._pool()
        ordered = {'single': [], 'comprehensive': []}
        for row in pool:
            if row['type'] == 'short':
                ordered['comprehensive'].append(row)
            elif row['type'] == 'single':
                ordered['single'].append(row)
        for kind in ordered:
            ordered[kind].sort(key=lambda row: (digest([seed, row['id'], kind]), row['id']))
        active_ids = catalog_active_question_ids(self.db, owner_id)
        review_targets = self._review_injection_plan(
            owner_id, [row for kind in ('single', 'comprehensive') for row in ordered[kind]], active_ids=active_ids)
        payload_cache = {}
        selected = []
        used = set()
        gaps = []

        def payload_for(row, kind, points):
            key = (row['id'], kind, points)
            if key not in payload_cache:
                payload_cache[key] = self._single_payload(row) if kind == 'single' else self._short_payload(row, points)
            return payload_cache[key]

        def available(subject, kind, points):
            return sum(1 for row in ordered[kind]
                       if row['subject'] == subject and row['id'] not in used
                       and payload_for(row, kind, points) is not None)

        for slot in slots:
            subject, kind, points = slot['subject'], slot['type'], slot['points']
            chosen = None
            injection = None
            for target in review_targets:
                if target['subject'] != subject or target.get('used'):
                    continue
                for row in ordered[kind]:
                    if row['subject'] != subject or row['id'] in used or row['id'] not in target['siblings']:
                        continue
                    if row['id'] in active_ids:
                        continue
                    payload = payload_for(row, kind, points)
                    if payload is None:
                        continue
                    chosen = {'row': row, 'slot': slot, 'payload': payload, 'points': points,
                              'injection': target}
                    injection = target
                    break
                if chosen is not None:
                    break
            if chosen is not None:
                injection['used'] = True
                used.add(chosen['row']['id'])
                selected.append(chosen)
                continue
            for row in ordered[kind]:
                if row['subject'] != subject or row['id'] in used:
                    continue
                payload = payload_for(row, kind, points)
                if payload is None:
                    continue
                chosen = {'row': row, 'slot': slot, 'payload': payload, 'points': points}
                break
            if chosen is None:
                gaps.append({'position': slot['position'], 'subject': subject, 'type': kind,
                             'points': points, 'eligible': available(subject, kind, points),
                             'reason': 'no-eligible-question'})
                continue
            used.add(chosen['row']['id'])
            selected.append(chosen)
        if gaps:
            raise ExamPoolShortage(gaps)
        if len(selected) != blueprint['questionCount']:
            raise ExamPoolShortage([{'reason': 'question-count', 'selected': len(selected),
                                     'required': blueprint['questionCount']}])
        if len({item['row']['id'] for item in selected}) != len(selected):
            raise ExamPoolShortage([{'reason': 'duplicate-question'}])
        total = sum(item['points'] for item in selected)
        require(total == blueprint['totalScore'], 'INVALID_BLUEPRINT_TOTAL')
        paper_id = 'paper-' + digest([owner_id, seed, [item['row']['id'] for item in selected]])[:40]
        if self.db.one('SELECT id FROM papers WHERE id=?', (paper_id,)):
            raise AppError('EXAM_EXISTS')
        created = utc_now()
        snapshot_hash = digest([{'position': item['slot']['position'], 'id': item['row']['id'],
                                 'version': item['row']['current_version'], 'points': item['points']}
                                for item in selected])
        source = {
            'seed': seed,
            'blueprintId': blueprint['id'],
            'blueprintVersion': blueprint['version'],
            'blueprintHash': digest(blueprint, canonical=True),
            'auditGateVersion': self.repo.audit_gate_version(),
            'slots': [{'position': item['slot']['position'], 'questionId': item['row']['id'],
                       'questionVersion': item['row']['current_version'], 'type': item['slot']['type'],
                       'subject': item['slot']['subject'], 'points': item['points']} for item in selected],
        }
        if name:
            source.update(title=name, focusSubjects=focus)
        review_injections = [{'position': item['slot']['position'], 'questionId': item['row']['id'],
                              'questionVersion': item['row']['current_version'],
                              'nodeId': item['injection']['nodeId'], 'nodeTitle': item['injection']['nodeTitle'],
                              'sourceQuestionId': item['injection']['sourceQuestionId'],
                              'sourceLastWrongAt': item['injection']['lastWrongAt']}
                             for item in selected if item.get('injection')]
        if review_injections:
            source['reviewInjections'] = review_injections
        with self.db.transaction():
            self.db.execute('INSERT OR IGNORE INTO exam_blueprints(id,version,mode,exam_code,total_score,duration_minutes,'
                            'status,definition_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                            (blueprint['id'], blueprint['version'], blueprint['mode'], blueprint['examCode'],
                             blueprint['totalScore'], blueprint['durationMinutes'], 'active', dumps(blueprint), created))
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,'
                            'snapshot_hash,source_ref,created_at,updated_at,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, blueprint['id'], 'standard', None, owner_id, 'ready', total,
                             blueprint['durationMinutes'], snapshot_hash, dumps(source), created, created, 1))
            for item in selected:
                row, slot = item['row'], item['slot']
                body = {'id': row['id'], 'type': row['type'], 'prompt': row['prompt'],
                        'subject': row['subject'], 'points': item['points'],
                        'slot': slot['position'], 'blueprintVersion': blueprint['version']}
                if item['payload'].get('options') is not None:
                    body['options'] = item['payload']['options']
                if item['payload'].get('parts') is not None:
                    body['parts'] = [{'id': part['id'], 'label': part['label'], 'points': part['points']}
                                     for part in item['payload']['parts']]
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
                                'VALUES(?,?,?,?,?,?)',
                                (paper_id, slot['position'], row['id'], row['current_version'], item['points'], dumps(body)))
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, row['id'], row['answer_json'], row['parts_json']))
        return self.get(owner_id, paper_id)

    def generate_named_standard(self, owner_id, value):
        operation = identifier(value.get('operationId'))
        name, focus = exam_generation_options(value)
        request_id = 'standard-exam-request-' + digest([owner_id, operation])[:40]
        with self.db.transaction():
            existing = self.db.one('SELECT request_json FROM generation_requests WHERE id=? AND owner_id=?',
                                   (request_id, owner_id))
            if existing:
                task = json.loads(existing['request_json'])
                require(task['focusSubjects'] == focus and task['requestedName'] == name, 'IDEMPOTENCY_CONFLICT')
                return task
            created = utc_now()
            title = name or exam_default_name(self.db, owner_id, STANDARD_GENERATION_SCENE, '随机组卷')
            task = {'requestId': request_id, 'title': title, 'requestedName': name,
                    'focusSubjects': focus, 'createdAt': created, 'mode': 'standard'}
            try:
                paper = self.create_standard(owner_id, seed=request_id, name=title, focus=focus)
                task.update(status='succeeded', paperId=paper['id'],
                            progress={'approved': len(paper['questions']), 'total': 47, 'percent': 100})
            except ExamPoolShortage as error:
                task.update(status='failed', error={'code': error.code, 'reason': '审核题库的可用题目不足'},
                            gaps=error.gaps, progress={'approved': 0, 'total': 47, 'percent': 0})
            task['updatedAt'] = task['finishedAt'] = utc_now()
            self.db.execute(
                'INSERT INTO generation_requests(id,owner_id,scene,request_json,status,result_ref,created_at,updated_at)'
                ' VALUES(?,?,?,?,?,?,?,?)',
                (request_id, owner_id, STANDARD_GENERATION_SCENE, dumps(task), task['status'],
                 task.get('paperId'), created, task['updatedAt']))
            return task

    # --------------------------------------------------------------- read path
    def _paper(self, owner_id, paper_id):
        row = self.db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
        require(row is not None, 'PAPER_NOT_FOUND')
        require(row['owner_id'] == owner_id, 'PAPER_FORBIDDEN')
        return row

    def list(self, owner_id):
        rows = self.db.all('SELECT id,mode,status,total_score,duration_minutes,created_at,updated_at,submitted_at,result_json FROM papers WHERE owner_id=? ORDER BY created_at DESC', (owner_id,))
        output = []
        for row in rows:
            if row['status'] == 'discarded':
                continue
            result = json.loads(row['result_json']) if row['result_json'] else None
            output.append({key: row[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at', 'updated_at', 'submitted_at')} |
                          {'score': (result or {}).get('score')})
        return output

    @staticmethod
    def _reference(paper):
        try:
            value = json.loads(paper['source_ref']) if paper.get('source_ref') else {}
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) else {}

    def _mock_rows(self, owner_id):
        return self.db.all(
            "SELECT *, (SELECT COUNT(*) FROM paper_questions WHERE paper_id=papers.id) AS question_count "
            "FROM papers WHERE owner_id=? AND mode IN ('standard','ai_original') "
            "ORDER BY created_at, rowid", (owner_id,))

    @staticmethod
    def _mock_group(paper, reference):
        return reference.get('templateId') or reference.get('retryOf') or paper['id']

    def mock_library(self, owner_id):
        templates = {item['id']: item['source'] for item in self.ai_templates()}
        groups = {}
        for row in self._mock_rows(owner_id):
            reference = self._reference(row)
            if reference.get('removedFromLibrary'):
                continue
            template_id = reference.get('templateId')
            group_id = self._mock_group(row, reference)
            kind = 'featured' if template_id else ('ai' if row['mode'] == 'ai_original' else 'standard')
            title = (reference.get('title') or templates.get(template_id, {}).get('title')
                     or {'featured': '精选模拟卷', 'ai': 'AI 原创卷', 'standard': '标准随机组卷'}[kind])
            group = groups.setdefault(group_id, {
                'id': row['id'], 'title': title, 'kind': kind, 'focusSubjects': reference.get('focusSubjects'),
                'questionCount': row['question_count'], 'totalScore': row['total_score'],
                'durationMinutes': row['duration_minutes'], 'attempts': [], 'current': None,
                'updatedAt': row['updated_at'],
            })
            group['updatedAt'] = max(group['updatedAt'], row['updated_at'])
            if row['status'] == 'submitted':
                result = json.loads(row['result_json'] or '{}')
                group['attempts'].append({'id': row['id'], 'submittedAt': row['submitted_at'],
                                          'score': result.get('score'), 'pendingPoints': result.get('pendingPoints'),
                                          'maxScore': result.get('maxScore', row['total_score'])})
            elif row['status'] in ('ready', 'running'):
                group['current'] = {'id': row['id'], 'status': row['status']}
        for group in groups.values():
            group['attempts'].sort(key=lambda attempt: attempt['submittedAt'] or '')
        tasks = self.db.all('SELECT request_json FROM generation_requests WHERE owner_id=? AND scene=? ORDER BY created_at DESC',
                            (owner_id, STANDARD_GENERATION_SCENE))
        return {'mockPapers': sorted(groups.values(), key=lambda group: group['updatedAt'], reverse=True),
                'standardTasks': [json.loads(row['request_json']) for row in tasks],
                'nextStandardName': exam_default_name(self.db, owner_id, STANDARD_GENERATION_SCENE, '随机组卷')}

    def remove_mock_paper(self, owner_id, paper_id):
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            require(paper['mode'] in ('standard', 'ai_original'), 'INVALID_EXAM_MODE')
            group = self._mock_group(paper, self._reference(paper))
            for row in self._mock_rows(owner_id):
                reference = self._reference(row)
                if self._mock_group(row, reference) != group or reference.get('removedFromLibrary'):
                    continue
                reference['removedFromLibrary'] = True
                status = 'discarded' if row['status'] in ('ready', 'running') else row['status']
                self.db.execute('UPDATE papers SET source_ref=?,status=?,revision=revision+1 WHERE id=?',
                                (dumps(reference), status, row['id']))

    def retry_mock_paper(self, owner_id, paper_id):
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            reference = self._reference(paper)
            require(paper['mode'] in ('standard', 'ai_original') and paper['status'] == 'submitted'
                    and not reference.get('removedFromLibrary'), 'INVALID_EXAM_RETRY')
            group = self._mock_group(paper, reference)
            for row in reversed(self._mock_rows(owner_id)):
                metadata = self._reference(row)
                if (self._mock_group(row, metadata) == group and not metadata.get('removedFromLibrary')
                        and row['status'] in ('ready', 'running')):
                    return self.get(owner_id, row['id'])
            created = utc_now()
            retry_id = 'paper-retry-' + digest([owner_id, group, created])[:40]
            reference['retryOf'] = group
            self.db.execute(
                'INSERT INTO papers(id,blueprint_id,mode,owner_id,status,total_score,duration_minutes,'
                'snapshot_hash,source_ref,created_at,updated_at,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (retry_id, paper['blueprint_id'], paper['mode'], owner_id, 'ready', paper['total_score'],
                 paper['duration_minutes'], paper['snapshot_hash'], dumps(reference), created, created, 1))
            self.db.execute(
                'INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) '
                'SELECT ?,position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=?',
                (retry_id, paper_id))
            self.db.execute(
                'INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) '
                'SELECT ?,question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?',
                (retry_id, paper_id))
        return self.get(owner_id, retry_id)

    @staticmethod
    def _past_subject(year, position, original):
        # Imported v1 templates used the wrong subject boundaries for single-choice
        # questions. Keep the original snapshots and apply the year's paper order.
        if not year or not 2009 <= int(year) <= 2026 or not 1 <= position <= 47:
            return original
        year = int(year)
        if position <= 40:
            first_end = 10 if year == 2009 else 11
            return SUBJECT_ORDER[sum(position > end for end in (first_end, 22, 32))]
        # Primary subjects for the exceptional orders in scripts/classify_past_subjects.py.
        order = {2014: (0, 3, 3, 1, 1, 2, 2), 2016: (3, 0, 0, 1, 1, 2, 2),
                 2019: (0, 0, 2, 2, 1, 2, 3)}
        if year in order:
            return SUBJECT_ORDER[order[year][position - 41]]
        return COMPREHENSIVE_SLOTS[position - 41][1]

    def _questions(self, paper_id, past_year=None):
        rows = self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
        output = []
        for row in rows:
            body = public_body(json.loads(row['body_snapshot']))
            if past_year:
                body['subject'] = self._past_subject(past_year, row['position'], body.get('subject'))
            output.append({'position': row['position'], 'slot': body.get('slot'),
                           'blueprintVersion': body.get('blueprintVersion'),
                           'questionId': row['question_id'], 'questionVersion': row['question_version'],
                           'points': row['points'], 'body': body})
        return output

    def get(self, owner_id, paper_id):
        paper = self._paper(owner_id, paper_id)
        payload = {key: paper[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at', 'updated_at', 'submitted_at', 'revision')}
        reference = self._reference(paper)
        payload['title'] = reference.get('title')
        payload['focusSubjects'] = reference.get('focusSubjects')
        payload['blueprintId'] = paper['blueprint_id']
        payload['blueprintVersion'] = reference.get('blueprintVersion')
        payload['auditGateVersion'] = reference.get('auditGateVersion')
        payload['snapshotHash'] = paper['snapshot_hash']
        injections = reference.get('reviewInjections')
        payload['reviewInjections'] = [{'nodeId': item.get('nodeId', ''), 'nodeTitle': item.get('nodeTitle', '')}
                                       for item in injections if isinstance(item, dict)] if isinstance(injections, list) else []
        now = server_now()
        payload['remainingSeconds'] = None
        payload['expired'] = False
        if paper['status'] == 'running':
            payload['remainingSeconds'] = self._remaining_seconds(paper, now)
            payload['expired'] = payload['remainingSeconds'] == 0
        past_year = paper['exam_year'] if paper['mode'] == 'past_exam' else None
        if past_year:
            payload['exam_year'] = past_year
        payload['questions'] = self._questions(paper_id, past_year)
        payload['savedAnswers'] = {}
        if paper['status'] == 'running':
            for row in self.db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,)):
                payload['savedAnswers'][row['question_id']] = json.loads(row['answer_json'])
        payload['answers'] = {}
        if paper['status'] == 'submitted':
            for row in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (paper_id,)):
                payload['answers'][row['question_id']] = {'answer': json.loads(row['answer_json']),
                                                          'rubric': json.loads(row['rubric_json']) if row['rubric_json'] else None}
        payload['result'] = json.loads(paper['result_json']) if paper['result_json'] else None
        if past_year and (payload['result'] or {}).get('questions'):
            items = payload['result']['questions']
            for item in items:
                item['subject'] = self._past_subject(past_year, item['position'], item.get('subject'))
            payload['result']['subjectStats'] = self._subject_stats(items)
        return payload

    @staticmethod
    def _deadline(paper):
        deadline = paper.get('deadline')
        return int(deadline) if isinstance(deadline, (int, float)) and not isinstance(deadline, bool) else None

    def _remaining_seconds(self, paper, now):
        deadline = self._deadline(paper)
        if deadline is None:
            return None
        return max(0, deadline - now)

    def _expired(self, paper, now):
        deadline = self._deadline(paper)
        return deadline is not None and now >= deadline

    # ------------------------------------------------------------- lifecycle
    def start(self, owner_id, paper_id):
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            if paper['status'] == 'running':
                return self.get(owner_id, paper_id)  # refresh/reconnect never restarts the clock
            require(paper['status'] == 'ready', 'EXAM_ALREADY_STARTED')
            minutes = paper['duration_minutes']
            require(isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes > 0,
                    'INVALID_EXAM_DURATION')
            now = server_now()
            deadline = now + int(minutes) * 60
            self.db.execute('UPDATE papers SET status=?,started_at=?,deadline=?,revision=revision+1,updated_at=? WHERE id=? AND status=?',
                            ('running', now, deadline, utc_now(), paper_id, 'ready'))
        return self.get(owner_id, paper_id)

    @staticmethod
    def _validate_answer(body, answer):
        if answer is None:
            return None
        kind = body.get('type')
        if kind == 'single':
            options = body.get('options') or []
            require(type(answer) is int and 0 <= answer < len(options), 'INVALID_EXAM_ANSWER')
            return answer
        if kind in SHORT_TYPES:
            require(isinstance(answer, dict), 'INVALID_EXAM_ANSWER')
            part_ids = {str(part.get('id')) for part in body.get('parts') or [] if isinstance(part, dict)}
            require(bool(answer) and set(answer) <= part_ids, 'INVALID_EXAM_ANSWER')
            require(all(isinstance(value, str) and len(value) <= MAX_ANSWER_CHARS for value in answer.values()),
                    'INVALID_EXAM_ANSWER')
            return {str(key): value for key, value in answer.items()}
        require(False, 'INVALID_EXAM_ANSWER')

    def save_answers(self, owner_id, paper_id, answers):
        require(isinstance(answers, dict), 'INVALID_ANSWERS')
        now = server_now()
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            require(paper['status'] == 'running', 'EXAM_NOT_STARTED')
            require(not self._expired(paper, now), 'EXAM_TIME_EXPIRED')
            rows = self.db.all('SELECT question_id,body_snapshot FROM paper_questions WHERE paper_id=?', (paper_id,))
            bodies = {row['question_id']: json.loads(row['body_snapshot']) for row in rows}
            require(set(answers) <= set(bodies), 'QUESTION_NOT_IN_EXAM')
            normalized = {}
            for question_id, answer in answers.items():
                try:
                    normalized[question_id] = self._validate_answer(bodies[question_id], answer)
                except AppError as error:
                    error.questionId = question_id
                    raise
            stamp = utc_now()
            for question_id, answer in normalized.items():
                if answer is None:
                    self.db.execute('DELETE FROM paper_responses WHERE paper_id=? AND question_id=?', (paper_id, question_id))
                    continue
                self.db.execute('INSERT INTO paper_responses(paper_id,question_id,answer_json,updated_at) VALUES(?,?,?,?) '
                                'ON CONFLICT(paper_id,question_id) DO UPDATE SET answer_json=excluded.answer_json,updated_at=excluded.updated_at',
                                (paper_id, question_id, dumps(answer), stamp))
            self.db.execute('UPDATE papers SET revision=revision+1,updated_at=? WHERE id=?', (stamp, paper_id))
        return self.get(owner_id, paper_id)

    # -------------------------------------------------------------- grading
    def _attempt_id(self, paper_id, question_id):
        return 'attempt-' + digest([paper_id, question_id])[:40]

    def _write_attempt(self, owner_id, paper_id, item, *, method, status, evidence):
        self.db.execute(
            'INSERT INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,max_score,'
            'grading_method,grading_status,evidence_json,idempotency_key,created_at) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(id) DO UPDATE SET answer_json=excluded.answer_json,score=excluded.score,max_score=excluded.max_score,'
            'grading_method=excluded.grading_method,grading_status=excluded.grading_status,evidence_json=excluded.evidence_json',
            (self._attempt_id(paper_id, item['questionId']), owner_id, 'exam408', item['questionId'],
             item.get('questionVersion') or 1, paper_id, dumps(item.get('answer')), item.get('score'),
             item.get('points'), method, status, dumps(evidence),
             'exam-submit:' + paper_id + ':' + item['questionId'], evidence.get('recordedAt') or utc_now()))

    @staticmethod
    def _subject_stats(questions):
        stats = {}
        for item in questions:
            subject = item.get('subject') or ''
            entry = stats.setdefault(subject, {'score': 0.0, 'maxScore': 0.0, 'pending': 0,
                                               'pendingPoints': 0.0, 'questionCount': 0})
            score, points = float(item.get('score') or 0), float(item.get('points') or 0)
            entry['score'] += score
            entry['maxScore'] += points
            entry['questionCount'] += 1
            if item.get('status') == 'pending':
                entry['pending'] += 1
                entry['pendingPoints'] += points
        return {subject: {'score': _number(entry['score']), 'maxScore': _number(entry['maxScore']),
                          'pending': entry['pending'], 'pendingPoints': _number(entry['pendingPoints']),
                          'questionCount': entry['questionCount']}
                for subject, entry in stats.items()}

    @staticmethod
    def _conserved(questions):
        score = round(sum(float(item.get('score') or 0) for item in questions), 2)
        maximum = round(sum(float(item.get('points') or 0) for item in questions), 2)
        require(score <= maximum + 1e-6, 'SCORE_INCONSISTENT')
        for item in questions:
            require(float(item.get('score') or 0) <= float(item.get('points') or 0) + 1e-6, 'SCORE_INCONSISTENT')
        objective = round(sum(float(item.get('score') or 0) for item in questions if item.get('type') == 'single'), 2)
        subjective = round(sum(float(item.get('score') or 0) for item in questions if item.get('type') in SHORT_TYPES), 2)
        require(abs(objective + subjective - score) <= 1e-6, 'SCORE_INCONSISTENT')
        return score, maximum, objective, subjective

    def _validated_self_scores(self, rows, self_scores):
        if self_scores is None:
            return {}
        require(isinstance(self_scores, dict), 'INVALID_SELF_SCORE')
        points_by_id = {}
        for row in rows:
            body = json.loads(row['body_snapshot'])
            if body.get('type') in SHORT_TYPES:
                points_by_id[row['question_id']] = float(row['points'])
        output = {}
        for question_id, raw in self_scores.items():
            require(question_id in points_by_id, 'INVALID_SELF_SCORE')
            value = _finite_score(raw)
            require(value is not None and 0 <= value <= points_by_id[question_id], 'INVALID_SELF_SCORE')
            output[question_id] = value
        return output

    def submit(self, owner_id, paper_id, self_scores=None):
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            if paper['status'] == 'submitted':
                return self.get(owner_id, paper_id)  # idempotent repeat: stored result is authoritative
            require(paper['status'] == 'running', 'EXAM_NOT_STARTED')
            now = server_now()
            expired = self._expired(paper, now)
            rows = self.db.all('SELECT pq.question_id,pq.position,pq.question_version,pq.points,pq.body_snapshot,'
                               'pa.answer_json,pa.rubric_json FROM paper_questions pq '
                               'JOIN paper_answers pa ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                               'WHERE pq.paper_id=? ORDER BY pq.position', (paper_id,))
            responses = {row['question_id']: json.loads(row['answer_json'])
                         for row in self.db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,))}
            scores = {} if expired else self._validated_self_scores(rows, self_scores)
            injections = self._reference(paper).get('reviewInjections') or []
            injection_by_question = {item['questionId']: item for item in injections
                                     if isinstance(item, dict) and item.get('questionId') and item.get('sourceQuestionId')}
            results = []
            objective = 0.0
            pending_points = 0.0
            promoted_sources = set()
            stamp = utc_now()
            for row in rows:
                body = json.loads(row['body_snapshot'])
                question_id = row['question_id']
                points = float(row['points'])
                answer = responses.get(question_id)
                correct = None
                if body.get('type') == 'single':
                    score, status = 0.0, 'graded'
                    try:
                        graded = grade_objective({'type': 'single', 'options': body.get('options'),
                                                  'answer': json.loads(row['answer_json'])}, answer)
                        correct = graded.get('correct') is True
                        score = points if correct else 0.0
                    except AppError:
                        status, correct = 'invalid-answer', False
                    objective += score
                else:
                    raw = scores.get(question_id)
                    if raw is not None:
                        score, status = float(raw), 'self-assessed'
                    else:
                        score, status, pending_points = 0.0, 'pending', pending_points + points
                if paper['mode'] == 'past_exam':
                    body['subject'] = self._past_subject(paper['exam_year'], row['position'], body.get('subject'))
                results.append({'position': row['position'], 'questionId': question_id,
                                'questionVersion': row['question_version'], 'slot': body.get('slot'),
                                'type': body.get('type'), 'subject': body.get('subject') or '',
                                'points': row['points'], 'score': _number(score), 'status': status,
                                'correct': correct, 'answer': answer})
            maximum = round(sum(float(row['points']) for row in rows), 2)
            declared = round(float(paper['total_score'] or 0), 2)
            score, total_max, objective, subjective = self._conserved(results)
            subject_stats = self._subject_stats(results)
            report = {'score': _number(score), 'maxScore': _number(total_max),
                      'objectiveScore': _number(objective), 'subjectiveScore': _number(subjective),
                      'pendingPoints': _number(pending_points),
                      'submittedAt': stamp, 'subjectStats': subject_stats, 'questions': results,
                      'scoringMode': 'timeout-settlement' if expired else ('self-assessment' if scores else 'pending'),
                      'blueprintVersion': self._reference(paper).get('blueprintVersion'),
                      'settledAfterDeadline': expired,
                      'deadline': paper.get('deadline'),
                      'secondsUsed': max(0, now - int(paper['started_at'])) if paper.get('started_at') else None}
            if abs(declared - total_max) > 1e-6:
                report['scoreMismatch'] = {'declaredMaxScore': _number(declared), 'questionsMaxScore': _number(total_max)}
            for item in results:
                method = {'self-assessed': 'self-assessment-v1', 'pending': 'pending',
                          'invalid-answer': 'deterministic-v1'}.get(item['status'], 'deterministic-v1')
                evidence = {'exam': True, 'paperId': paper_id, 'position': item['position'],
                            'status': item['status'], 'settledAfterDeadline': expired, 'recordedAt': stamp}
                injection = injection_by_question.get(item['questionId'])
                if injection:
                    evidence['reviewParentQuestionId'] = injection['sourceQuestionId']
                    evidence['reviewInjection'] = True
                    full_score = item.get('score') is not None and float(item.get('score') or 0) >= float(item.get('points') or 0) - 1e-6
                    review_correct = item.get('correct') is True or (
                        item.get('status') in ('self-assessed', 'ai-assisted-reference') and full_score)
                    if review_correct:
                        promoted_sources.add(injection['sourceQuestionId'])
                    else:
                        evidence['reviewStage'] = 0
                        evidence['reviewStageAt'] = stamp
                self._write_attempt(owner_id, paper_id, item, method=method, status=item['status'], evidence=evidence)
            for source_id in sorted(promoted_sources):
                parent_attempt = self.db.one('SELECT id,evidence_json FROM attempts WHERE owner_id=? AND question_id=? '
                                             'ORDER BY created_at DESC, rowid DESC LIMIT 1', (owner_id, source_id))
                if parent_attempt is None:
                    continue
                parent_evidence = json.loads(parent_attempt['evidence_json'] or '{}')
                previous_stage = parent_evidence.get('reviewStage')
                previous_stage = previous_stage if type(previous_stage) is int else 0
                if previous_stage < 2:
                    parent_evidence['reviewStage'] = max(1, previous_stage)
                    parent_evidence['reviewStageAt'] = stamp
                    self.db.execute('UPDATE attempts SET evidence_json=? WHERE id=?',
                                    (dumps(parent_evidence), parent_attempt['id']))
            self.db.execute('UPDATE papers SET status=?,submitted_at=?,result_json=?,revision=revision+1,updated_at=? WHERE id=? AND status=?',
                            ('submitted', stamp, dumps(report), stamp, paper_id, 'running'))
        return self.get(owner_id, paper_id)

    def report(self, owner_id, paper_id):
        paper = self.get(owner_id, paper_id)
        require(paper['status'] == 'submitted', 'EXAM_NOT_SUBMITTED')
        return paper

    # ----------------------------------------------------- AI reference scoring
    def apply_ai_scores(self, owner_id, paper_id, scores, *, model_calls=0):
        """Atomically replace subjective scores with AI reference scores.

        scores is a list of objects with questionId, parts[{id,score,feedback}] and
        feedback. Per-part values are clamped to the rubric point cap; totals, subject
        stats, attempt evidence and part-level response evidence are rewritten together
        so a replay or a second run can never double-count mastery.
        """
        require(isinstance(scores, list) and scores, 'AI_SCORE_INVALID')
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            require(paper['status'] == 'submitted', 'EXAM_NOT_SUBMITTED')
            result = json.loads(paper['result_json']) if paper['result_json'] else None
            require(isinstance(result, dict) and isinstance(result.get('questions'), list) and result['questions'],
                    'EXAM_RESULT_MISSING')
            rows = self.db.all('SELECT pq.position,pq.question_id,pq.points,pq.body_snapshot,pa.rubric_json '
                               'FROM paper_questions pq JOIN paper_answers pa '
                               'ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                               'WHERE pq.paper_id=? ORDER BY pq.position', (paper_id,))
            short_rows = {}
            for row in rows:
                body = json.loads(row['body_snapshot'])
                if body.get('type') in SHORT_TYPES:
                    short_rows[row['question_id']] = row
            require(bool(short_rows), 'EXAM_NO_SUBJECTIVE_QUESTIONS')
            supplied = {}
            for item in scores:
                require(isinstance(item, dict), 'AI_SCORE_INVALID')
                question_id = item.get('questionId')
                require(isinstance(question_id, str) and question_id in short_rows, 'AI_SCORE_INVALID')
                require(question_id not in supplied, 'AI_SCORE_INVALID')
                require(isinstance(item.get('parts'), list), 'AI_SCORE_INVALID')
                supplied[question_id] = item
            require(set(supplied) == set(short_rows), 'AI_SCORE_INCOMPLETE')
            by_id = {}
            for item in result['questions']:
                question_id = item.get('questionId')
                require(isinstance(question_id, str) and question_id not in by_id, 'EXAM_RESULT_INCONSISTENT')
                by_id[question_id] = item
            require(set(by_id) == {row['question_id'] for row in rows}, 'EXAM_RESULT_INCONSISTENT')
            stamp = utc_now()
            for question_id, row in short_rows.items():
                rubric = json.loads(row['rubric_json']) if row['rubric_json'] else []
                require(isinstance(rubric, list) and rubric, 'RUBRIC_POINTS_MISMATCH')
                caps = {}
                for part in rubric:
                    require(isinstance(part, dict) and isinstance(part.get('id'), str) and part['id'], 'RUBRIC_POINTS_MISMATCH')
                    cap = _finite_score(part.get('points'))
                    require(cap is not None and cap >= 0 and part['id'] not in caps, 'RUBRIC_POINTS_MISMATCH')
                    caps[part['id']] = cap
                item_points = float(row['points'])
                require(abs(sum(caps.values()) - item_points) <= 1e-6, 'RUBRIC_POINTS_MISMATCH')
                raw_parts = {}
                for part in supplied[question_id]['parts']:
                    require(isinstance(part, dict) and isinstance(part.get('id'), str), 'AI_SCORE_INVALID')
                    raw_parts[part['id']] = part
                details = []
                total = 0.0
                for part_id, cap in caps.items():
                    got = raw_parts.get(part_id)
                    value = _finite_score(got.get('score')) if isinstance(got, dict) else None
                    value = 0.0 if value is None else max(0.0, min(cap, value))
                    total += value
                    details.append({'id': part_id, 'points': _number(cap), 'score': _number(value),
                                    'feedback': str(got.get('feedback') or '')[:500] if isinstance(got, dict) else ''})
                total = min(total, item_points)
                item = by_id[question_id]
                if item.get('status') == 'self-assessed':
                    item['selfAssessedScore'] = item.get('score')
                item.update({'score': _number(total), 'status': 'ai-assisted-reference', 'aiParts': details,
                             'aiFeedback': str(supplied[question_id].get('feedback') or '')[:800],
                             'aiScoredAt': stamp})
                evidence = {'exam': True, 'paperId': paper_id, 'position': item.get('position'),
                            'status': 'ai-assisted-reference', 'mode': 'ai-assisted-reference',
                            'selfAssessedScore': item.get('selfAssessedScore'), 'aiParts': details,
                            'aiScoredAt': stamp}
                self._write_attempt(owner_id, paper_id, item, method='ai-reference-v1',
                                    status='ai-assisted-reference', evidence=evidence)
                self.db.execute('DELETE FROM attempt_responses WHERE attempt_id=?',
                                (self._attempt_id(paper_id, question_id),))
                student = item.get('answer') if isinstance(item.get('answer'), dict) else {}
                for detail in details:
                    self.db.execute('INSERT OR REPLACE INTO attempt_responses(attempt_id,part_id,answer_json,score,feedback) '
                                    'VALUES(?,?,?,?,?)',
                                    (self._attempt_id(paper_id, question_id), detail['id'],
                                     dumps(student.get(detail['id'], '')), detail['score'], detail['feedback']))
            score, total_max, objective, subjective = self._conserved(result['questions'])
            result['score'] = _number(score)
            result['maxScore'] = _number(total_max)
            result['objectiveScore'] = _number(objective)
            result['subjectiveScore'] = _number(subjective)
            result['pendingPoints'] = _number(sum(float(item.get('points') or 0)
                                                 for item in result['questions'] if item.get('status') == 'pending'))
            result['subjectStats'] = self._subject_stats(result['questions'])
            result['scoringMode'] = 'ai-assisted-reference'
            result['aiScoredAt'] = stamp
            result['aiScoringRuns'] = int(result.get('aiScoringRuns') or 0) + 1
            result['aiModelCalls'] = int(result.get('aiModelCalls') or 0) + int(model_calls or 0)
            require(abs(float(result['score']) - (float(result['objectiveScore']) + float(result['subjectiveScore']))) <= 1e-6,
                    'SCORE_INCONSISTENT')
            self.db.execute('UPDATE papers SET result_json=?,revision=revision+1,updated_at=? WHERE id=? AND status=?',
                            (dumps(result), stamp, paper_id, 'submitted'))
        return self.report(owner_id, paper_id)

    # ------------------------------------------------------- past-exam papers
    def past_papers(self, owner_id):
        rows = self.db.all("SELECT id,source_ref,total_score,duration_minutes,created_at FROM papers WHERE owner_id='past-exam-template' AND mode='past_exam' AND status='ready' ORDER BY created_at DESC")
        output = []
        for row in rows:
            ref = self._reference(row)
            count = self.db.one('SELECT COUNT(*) n FROM paper_questions WHERE paper_id=?', (row['id'],))['n']
            attempts = self.db.one("SELECT COUNT(*) n FROM attempts a JOIN paper_questions pq ON pq.paper_id=? AND pq.question_id=a.question_id WHERE a.owner_id=?", (row['id'], owner_id))['n']
            output.append({'year': ref.get('year'), 'title': ref.get('title') or ('%s 年 408 真题' % ref.get('year')),
                           'templateId': row['id'], 'questionCount': count, 'totalScore': row['total_score'],
                           'durationMinutes': row['duration_minutes'], 'createdAt': row['created_at'],
                           'practiceAttempts': attempts})
        return output

    def past_paper_questions(self, owner_id, year):
        template = self.db.one("SELECT * FROM papers WHERE owner_id='past-exam-template' AND mode='past_exam' AND status='ready' AND json_extract(source_ref,'$.year')=? ORDER BY created_at DESC", (int(year),))
        require(template is not None, 'PAST_PAPER_NOT_FOUND')
        return {'paper': self._template_meta(template), 'questions': self._questions(template['id'], year)}

    def remove_past_record(self, owner_id, paper_id):
        with self.db.transaction():
            paper = self._paper(owner_id, paper_id)
            require(paper['mode'] == 'past_exam' and paper['exam_year'] is not None
                    and owner_id != 'past-exam-template', 'INVALID_EXAM_MODE')
            if paper['status'] == 'discarded':
                return
            require(paper['status'] in ('running', 'submitted'), 'INVALID_EXAM_STATUS')
            self.db.execute("UPDATE papers SET status='discarded',updated_at=?,revision=revision+1 "
                            "WHERE id=? AND owner_id=?", (utc_now(), paper_id, owner_id))

    def past_training_records(self, owner_id, year=None):
        # Keep personal history separate from cached templates and omit answer snapshots.
        year_filter = ' AND exam_year=?' if year is not None else ''
        params = (owner_id, str(year)) if year is not None else (owner_id,)
        rows = self.db.all(
            "SELECT id,exam_year,status,created_at,submitted_at,deadline,total_score,"
            "json_extract(result_json,'$.secondsUsed') AS seconds_used,"
            "json_extract(result_json,'$.score') AS score,json_extract(result_json,'$.pendingPoints') AS pending "
            "FROM papers WHERE owner_id=? AND mode='past_exam' AND exam_year IS NOT NULL "
            f"{year_filter} "
            "AND status IN ('running','submitted') ORDER BY COALESCE(submitted_at,created_at) DESC, rowid DESC",
            params)
        now = server_now()
        return [{'id': row['id'], 'year': row['exam_year'], 'status': row['status'],
                 'date': row['submitted_at'] or row['created_at'], 'secondsUsed': row['seconds_used'],
                 'expired': row['status'] == 'running' and self._expired(row, now),
                 'score': row['score'], 'totalScore': row['total_score'], 'pendingPoints': row['pending']}
                for row in rows]

    def past_records(self, owner_id, year):
        records = self.past_training_records(owner_id, year)
        practiced = self.db.all(
            "SELECT DISTINCT a.question_id FROM attempts a JOIN paper_questions pq ON pq.question_id=a.question_id "
            "AND pq.question_version=a.question_version JOIN papers p ON p.id=pq.paper_id "
            "WHERE a.owner_id=? AND a.paper_id IS NULL AND a.scene='exam408' "
            "AND p.owner_id='past-exam-template' AND p.mode='past_exam' AND p.exam_year=?",
            (owner_id, str(year)))
        return {'records': records, 'practicedIds': [row['question_id'] for row in practiced]}

    def _template_meta(self, paper):
        ref = self._reference(paper)
        return {'templateId': paper['id'], 'year': ref.get('year'), 'title': ref.get('title') or ('%s 年 408 真题' % ref.get('year')),
                'questionCount': self.db.one('SELECT COUNT(*) n FROM paper_questions WHERE paper_id=?', (paper['id'],))['n'],
                'totalScore': paper['total_score'], 'durationMinutes': paper['duration_minutes']}

    def clone_past_paper(self, owner_id, year):
        template = self.db.one("SELECT * FROM papers WHERE owner_id='past-exam-template' AND mode='past_exam' AND status='ready' AND json_extract(source_ref,'$.year')=? ORDER BY created_at DESC", (int(year),))
        require(template is not None, 'PAST_PAPER_NOT_FOUND')
        paper_id = 'paper-past-%s-%s' % (int(year), digest([owner_id, str(year), utc_now()])[:24])
        created = utc_now()
        ref = self._reference(template)
        source = {**ref, 'clonedFrom': template['id'], 'ownerSnapshot': True}
        with self.db.transaction():
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, template['blueprint_id'], 'past_exam', int(year), owner_id, 'ready',
                             template['total_score'], template['duration_minutes'], template['snapshot_hash'],
                             dumps(source), created, created, 1))
            for row in self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=? ORDER BY position', (template['id'],)):
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, row['position'], row['question_id'], row['question_version'], row['points'], row['body_snapshot']))
            for row in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (template['id'],)):
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, row['question_id'], row['answer_json'], row['rubric_json']))
        return self.start(owner_id, paper_id)

    # ---------------------------------------------------------------- AI mode
    def ai_templates(self):
        rows = self.db.all("SELECT id,mode,status,total_score,duration_minutes,created_at,source_ref FROM papers WHERE owner_id='ai-template' AND mode='ai_original' AND status='ready' ORDER BY created_at DESC")
        return [{key: row[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at')} |
                {'source': json.loads(row['source_ref']) if row['source_ref'] else {}} for row in rows]

    def clone_ai_template(self, owner_id, template_id):
        template = self.db.one("SELECT * FROM papers WHERE id=? AND owner_id='ai-template' AND mode='ai_original' AND status='ready'", (template_id,))
        require(template is not None, 'AI_TEMPLATE_NOT_FOUND')
        paper_id = 'paper-ai-' + digest([owner_id, template_id, utc_now()])[:36]
        created = utc_now()
        reference = {'templateId': template_id, 'clonedAt': created, 'mode': 'ai_original'}
        reference['title'] = self._reference(template).get('title')
        if template['blueprint_id']:
            reference['blueprintId'] = template['blueprint_id']
            reference['blueprintVersion'] = self._reference(template).get('blueprintVersion')
        with self.db.transaction():
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, template['blueprint_id'], 'ai_original', None, owner_id, 'ready',
                             template['total_score'], template['duration_minutes'], template['snapshot_hash'],
                             dumps(reference), created, created, 1))
            for row in self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=?', (template_id,)):
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, row['position'], row['question_id'], row['question_version'], row['points'], row['body_snapshot']))
            for row in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (template_id,)):
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, row['question_id'], row['answer_json'], row['rubric_json']))
        return self.get(owner_id, paper_id)
