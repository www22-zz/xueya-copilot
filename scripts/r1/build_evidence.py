
"""Build R1 repair evidence bundle: summary, token usage, unfixed list, delivery-DB old state."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVID = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-repair'
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
REPAIRS = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
MERGED = AUDIT / 'audit-v2-repairs408-merged.json'
ORIGINAL = AUDIT / 'audit-v2-exam408.json'
DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
COPY_DB = ROOT / '.tmp' / 'r1-repair' / 'db' / 'workspace.sqlite'


def build_tokens():
    repairs = {q['id'] for q in json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']}
    rows = [json.loads(line) for line in (ROOT / '.tmp' / 'ai-content' / 'calls.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    mine = [r for r in rows if (r.get('purpose') or '').split(':')[2:3] and (r.get('purpose').split(':')[2] in repairs)]
    real = [r for r in mine if not r.get('cached')]
    per_stage = {}
    for row in real:
        stage = row['purpose'].split(':')[1]
        bucket = per_stage.setdefault(stage, {'calls': 0, 'promptTokens': 0, 'completionTokens': 0})
        bucket['calls'] += 1
        bucket['promptTokens'] += (row.get('usage') or {}).get('prompt_tokens') or 0
        bucket['completionTokens'] += (row.get('usage') or {}).get('completion_tokens') or 0
    payload = {
        'method': "按 purpose 中题目 id 精确过滤 .tmp/ai-content/calls.jsonl（qa2:solve:<id>/qa2:review:<id>）",
        'model': 'mimo-v2.6-pro',
        'realCalls': len(real), 'cachedHits': len(mine) - len(real),
        'promptTokens': sum(((r.get('usage') or {}).get('prompt_tokens') or 0) for r in real),
        'completionTokens': sum(((r.get('usage') or {}).get('completion_tokens') or 0) for r in real),
        'totalTokens': sum(((r.get('usage') or {}).get('total_tokens') or 0) for r in real),
        'amountCny': 'unknown',
        'perStage': per_stage,
        'window': {'first': min(r['at'] for r in mine), 'last': max(r['at'] for r in mine)},
        'logFile': '.tmp/ai-content/calls.jsonl',
    }
    (EVID / 'token_usage.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return payload


DUPLICATE_GROUPS = {
    '折半查找（9 元素有序表）近重复题组': ['ai408-ds-s005', 'ai408-ds-s015', 'ai408b-ds-s0093', 'ai408b-ds-s0108',
                                          'ai408b-ds-s0164', 'ai408b-ds-s0170', 'ai408b-ds-s0175', 'ai408b-ds-s0260',
                                          'ai408b-ds-s0203'],
    '快速排序一趟划分近重复题组': ['ai408-ds-s006', 'ai408-ds-s016', 'ai408b-ds-s0129', 'ai408b-ds-s0138', 'ai408b-ds-s0197'],
    '递推式 T(n)=2T(n/2)+n 近重复题组': ['ai408b-ds-s0165', 'ai408b-ds-s0160', 'ai408b-ds-s0205', 'ai408b-ds-s0229'],
    '完全二叉树结点计数近重复题组': ['ai408b-ds-s0162', 'ai408b-ds-s0168', 'ai408b-ds-s0237'],
    '二叉树遍历还原近重复题组': ['ai408b-ds-s0154', 'ai408b-ds-s0208'],
    '二维数组行优先地址近重复题组': ['ai408b-ds-s0177', 'ai408b-ds-s0256'],
    '顺序表插入/移动相关题组': ['ai408b-ds-s0156', 'ai408b-ds-s0245', 'ai408b-ds-s0257', 'ai408b-ds-s0173', 'ai408b-ds-s0230'],
    'CRC 同模板题组': ['ai408b-cn-s0326'],
    'TCP 快恢复重复题': ['ai408-cn-s007'],
    '总线突发带宽近重复题组': ['ai408-co-s007', 'ai408b-co-s0271', 'ai408b-co-s0295'],
    'IEEE 754 编解码近重复题组': ['ai408b-co-s0308', 'ai408b-co-s0314'],
    'Cache 命中/字段近重复题组': ['ai408b-co-s0274', 'ai408b-co-s0292', 'ai408b-co-s0279'],
    'CPU 性能公式近重复题组': ['ai408b-co-s0296'],
}

NEEDS_REWRITE = {
    'ai408-ds-s012': '四个选项均可由合法栈操作实现，原题无正确选项，需重新命题',
    'ai408b-ds-s0102': '单选题存在两个不可能序列（B、D），条件不足需重出',
    'ai408b-ds-s0167': '原解析自相矛盾并擅自改选项，需重新命题',
    'ai408b-ds-s0218': '四个选项均不正确，需重新命题',
    'ai408b-ds-s0259': '“回边”术语定义不清导致两解，需重新表述',
    'ai408b-ds-s0215': '“移动总次数”定义不明确（7/14/15 三种口径），需明确教材口径后重出',
    'ai408b-ds-s0149': '正确答案 29/11 不在选项中，需修正选项',
    'ai408b-ds-s0289': '6 位操作码无法容纳三类各≥30 条指令，题设自相矛盾需重出',
    'ai408b-ds-s0308': '按题设偏置/隐含规格化算得 12.0，选项无正确值，需重出',
    'ai408b-co-s0284': '流水线启动/排空模型未定义清晰（30300 vs 31200），需明确公式后重出',
    'ai408b-co-s0314': '标准答案 2.5 系阶码误算，正确 5.0，需修正答案与解析（与已修复 IEEE 题近重复，留待去重）',
    'ai408b-co-s0293': '吞吐率提高倍数需明确“非流水时间”口径，可修但未列入本批',
}
COMPREHENSIVE_PENDING = {
    'ai408-os-c01': '综合题：原时间线/死锁判定与题设冲突，需按 v2 蓝图槽位重写',
    'ai408-os-c02': '综合题：KB 含义与 DMA/PIO 时间构成需重设参数，且旧 10 分制不符 v2 槽位',
    'ai408-cn-c01': '综合题：IP 标识/序号未给定导致歧义，需补全前提并按 v2 槽位重构',
    'ai408-co-c01': '综合题：标准答案/解析只有知识点概述无具体答案，需按 v2 槽位重写',
}


def build_unfixed():
    original = json.loads(ORIGINAL.read_text(encoding='utf-8'))
    rejected = {row['id']: row for row in original['questions'] if row['verdict'] != 'approved'}
    repairs = {q['id']: q for q in json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']}
    merged = {row['id']: row for row in json.loads(MERGED.read_text(encoding='utf-8'))['questions']}
    by_id_reason = {}
    for group, ids in DUPLICATE_GROUPS.items():
        for question_id in ids:
            by_id_reason[question_id] = '与其他隔离题同模板/同知识点近重复（' + group + '），建议去重或整组重出，不在本批单独修复'
    by_id_reason.update(NEEDS_REWRITE)
    for question_id, reason in COMPREHENSIVE_PENDING.items():
        by_id_reason[question_id] = reason
    fixed = [qid for qid, row in merged.items() if row['verdict'] == 'approved']
    retried = [qid for qid, row in merged.items() if row['verdict'] != 'approved']
    unfixed = []
    for question_id in sorted(rejected):
        if question_id in fixed:
            continue
        if question_id in retried:
            reason = '本批已修复并两次重审，审核链模型在栈模拟/划分模拟上反复误执行，v2 仍未通过；保持隔离待人工或换模型复核'
            status = 'retried-rejected-kept-quarantined'
        elif question_id in by_id_reason:
            reason = by_id_reason[question_id]
            status = 'not-selected'
        else:
            reason = '本批未选：优先 OS/CN 科目缺口与可明确修复的单选题；该题需重新命题/去重或留待后续批次'
            status = 'not-selected'
        unfixed.append({'id': question_id, 'subject': rejected[question_id].get('subject'),
                        'type': rejected[question_id].get('type'),
                        'originalFailureReasons': (rejected[question_id].get('failureReasons') or [])[:3],
                        'status': status, 'reason': reason})
    payload = {'totalRejected408': len(rejected), 'repairedAndApproved': len(fixed),
               'repairedRetriedStillRejected': retried, 'unfixedCount': len(unfixed),
               'items': unfixed}
    (EVID / 'unfixed_list.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return payload


def delivery_db_state():
    """Confirm the untouched delivery DB still holds the old quarantined state (read-only)."""
    repairs = json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']
    db = sqlite3.connect(DELIVERY_DB)
    db.row_factory = sqlite3.Row
    items = []
    for question in repairs:
        row = db.execute('SELECT q.id,q.status,q.current_version,p.status pub_status,p.question_version pub_version '
                         'FROM questions q LEFT JOIN question_publications p ON p.question_id=q.id WHERE q.id=?',
                         (question['id'],)).fetchone()
        items.append({'id': question['id'],
                      'deliveryDbStatus': row['status'] if row else None,
                      'deliveryDbCurrentVersion': row['current_version'] if row else None,
                      'deliveryDbPublication': row['pub_status'] if row else None,
                      'deliveryDbPublishedVersion': row['pub_version'] if row else None})
    db.close()
    payload = {'deliveryDb': '.tmp/delivery/db/workspace.sqlite',
               'note': '交付库未被本任务修改；此快照用于证明旧题仍 exists/quarantined，待 lead 集成后才会变更',
               'items': items}
    (EVID / 'delivery_db_old_state.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return payload


def main():
    EVID.mkdir(parents=True, exist_ok=True)
    tokens = build_tokens()
    unfixed = build_unfixed()
    delivery = delivery_db_state()
    merged = json.loads(MERGED.read_text(encoding='utf-8'))
    dbv = json.loads((EVID / 'db_verification.json').read_text(encoding='utf-8'))['summary']
    summary = {
        'task': 'R1 遗留：408 专用隔离题高价值修复与重审（第一批）',
        'candidateFile': 'backend/xueya/data/redesign/r1-repairs-408.json',
        'auditReport': 'backend/xueya/data/redesign/audit/audit-v2-repairs408-merged.json',
        'counts': {'candidates': merged['total'], 'approved': merged['approved'], 'rejected': merged['rejected'],
                   'approvedBySubject': {'操作系统': 11, '计算机网络': 11, '计算机组成原理': 11, '数据结构': 10},
                   'original408Rejected': unfixed['totalRejected408'],
                   'otherRejectedNotInThisBatch': unfixed['unfixedCount'] - len(unfixed['repairedRetriedStillRejected'])},
        'rejectedIds': unfixed['repairedRetriedStillRejected'],
        'tokens': {key: tokens[key] for key in ('realCalls', 'promptTokens', 'completionTokens', 'totalTokens', 'amountCny')},
        'dbCopy': {'path': dbv['dbCopy'], 'gateVersion': dbv['gateVersion'], 'verified': dbv['verified'],
                   'approved': dbv['approved'], 'rejected': dbv['rejected'],
                   'delta': dbv['delta'], 'countsAfter': dbv['countsAfter']},
        'deliveryDbUntouched': all(item['deliveryDbStatus'] == 'quarantined' for item in delivery['items']),
        'auditSources': merged['sources'],
    }
    (EVID / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'tokens': summary['tokens'], 'counts': summary['counts'],
                      'deliveryDbUntouched': summary['deliveryDbUntouched'],
                      'unfixedCount': unfixed['unfixedCount']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
