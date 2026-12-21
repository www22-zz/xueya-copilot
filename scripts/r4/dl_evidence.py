# -*- coding: utf-8 -*-
"""汇总深度学习课程建设证据（课程统计 / 审核统计 / token / 节点覆盖 / 副本 DB 校验）。

只读输入：
  backend/xueya/data/redesign/courses/deep-learning.json（或 .tmp/r4-dl/course-final.json）
  backend/xueya/data/redesign/audit/audit-v2-dl-r4-final.json
  .tmp/r4-dl/build-stats.json、plan.json、generated-ids.json、repairs.json、baseline.json、baseline-db.json
  .tmp/r4-dl/db/workspace.sqlite（隔离副本）
输出 docs/redesign/第二轮整改/R4_证据/dl/*.json
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.dl_common import (AUDIT_DIR, BASELINE, COURSE_FILE, COURSE_ID, DB_DIR, EVIDENCE,
                                  GENERATED, PLAN_FILE, ROOT, WORK, load_json, write_json)

CALLS_LOG = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
NEW_ID = re.compile(r'dl-c\d{2}-n\d{2}-q\d+')


def course_stats(course):
    questions = course.get('questions') or []
    types = {}
    for question in questions:
        types[question['type']] = types.get(question['type'], 0) + 1
    leaves = [node for chapter in course['chapters'] for node in chapter['nodes']]
    per_node = {}
    types_per_node = {}
    for question in questions:
        for node_id in question.get('nodeIds') or []:
            per_node[node_id] = per_node.get(node_id, 0) + 1
            types_per_node.setdefault(node_id, set()).add(question['type'])
    mixes = {node_id: sorted(value) for node_id, value in types_per_node.items()}
    content_lengths = {'L1': [], 'L2': []}
    for node in leaves:
        content_lengths['L1'].append(len(node.get('contentL1') or ''))
        content_lengths['L2'].append(len(node.get('contentL2') or ''))
    return {
        'generatedAt': time.strftime('%Y-%m-%d'),
        'courseJson': str(COURSE_FILE.relative_to(ROOT)),
        'course': course.get('course'),
        'outline': course.get('outline'),
        'chapters': len(course['chapters']),
        'leafNodes': len(leaves),
        'questionsTotal': len(questions),
        'byType': types,
        'reviewStatus': {status: sum(1 for q in questions if (q.get('review') or {}).get('status') == status)
                         for status in {((q.get('review') or {}).get('status') or 'none') for q in questions}},
        'leafMinQuestions': min(per_node.values()) if per_node else 0,
        'leafMaxQuestions': max(per_node.values()) if per_node else 0,
        'leavesUnder3': {node['id']: per_node.get(node['id'], 0) for node in leaves
                         if per_node.get(node['id'], 0) < 3},
        'leavesWithTypeMix': sum(1 for node in leaves if len(mixes.get(node['id'], [])) >= 2),
        'typeMixPerLeaf': mixes,
        'contentLength': {
            'L1min': min(content_lengths['L1']) if content_lengths['L1'] else 0,
            'L1avg': round(sum(content_lengths['L1']) / len(content_lengths['L1']), 1) if content_lengths['L1'] else 0,
            'L2min': min(content_lengths['L2']) if content_lengths['L2'] else 0,
            'L2avg': round(sum(content_lengths['L2']) / len(content_lengths['L2']), 1) if content_lengths['L2'] else 0,
        },
        'quarantinedCount': len(course.get('quarantinedQuestions') or []),
        'auditSummary': course.get('auditSummary'),
    }


def audit_stats(report):
    questions = report.get('questions') or []
    by_type = {}
    for row in questions:
        key = (row.get('type') or '') + ':' + row['verdict']
        by_type[key] = by_type.get(key, 0) + 1
    rejected = [row for row in questions if row.get('verdict') != 'approved']
    return {
        'report': str((AUDIT_DIR / 'audit-v2-dl-r4-final.json').relative_to(ROOT)),
        'model': report.get('model'),
        'auditVersion': report.get('auditVersion'),
        'rulesVersion': report.get('rulesVersion'),
        'total': report.get('total'),
        'approved': report.get('approved'),
        'rejected': report.get('rejected'),
        'byTypeVerdict': by_type,
        'batches': report.get('sourceBatches'),
        'rejectedIds': [row['id'] for row in rejected],
        'failureReasons': {row['id']: row.get('failureReasons') for row in rejected},
        'failureReasonsTop': top_failures(questions),
    }


def top_failures(questions):
    counts = {}
    for row in questions:
        if row.get('verdict') == 'approved':
            continue
        for reason in row.get('failureReasons') or []:
            head = str(reason).split(':')[0] + ':' + str(reason)[:70]
            counts[head] = counts.get(head, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: -item[1])[:20])


def _add_bucket(buckets, name):
    return buckets.setdefault(name, {'calls': 0, 'cachedCalls': 0, 'promptTokens': 0,
                                     'completionTokens': 0, 'listCost': 0.0, 'allowance': 0.0,
                                     'models': {}, 'billingSources': {}})


def token_usage():
    """统计 baseline 之后本 Agent 相关调用。

    2026-12-13 lead 统一切换到 OpenCode Go（deepseek-v4.1-flash）后，usage 带
    opencode.list_cost（挂牌价）与 opencode.allowance（Go 订阅实际扣减额度），cost=0 表示由 Go 额度覆盖。
    本函数分别累计 deepseek 旧端点阶段（无 billing）与 OpenCode 阶段，不虚构金额。
    """
    baseline = load_json(BASELINE) if BASELINE.exists() else {'callsLogBytes': 0}
    baseline_bytes = int(baseline.get('callsLogBytes') or 0)
    qids = set()
    for store_path in (WORK / 'repairs.json', GENERATED):
        if store_path.exists():
            qids.update(load_json(store_path).keys())
    raw = CALLS_LOG.read_bytes() if CALLS_LOG.exists() else b''
    text = raw[baseline_bytes:].decode('utf-8', errors='replace')
    buckets = {}
    unbilled = {'calls': 0, 'cachedCalls': 0, 'promptTokens': 0, 'completionTokens': 0,
                'models': {}, 'note': '端点切换前的 deepseek 调用，供应商未返回 billing（金额 unknown）'}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        purpose = str(row.get('purpose') or '')
        usage = row.get('usage') or {}
        prompt = int(usage.get('prompt_tokens') or 0)
        completion = int(usage.get('completion_tokens') or 0)
        cached = bool(row.get('cached'))
        if purpose.startswith('r4dl:content:'):
            bucket = 'content-generation'
        elif purpose.startswith('r4dl:qgen:'):
            bucket = 'question-generation'
        elif purpose.startswith('r4dl:qrepair:'):
            bucket = 'question-repair'
        elif purpose.startswith('qa2:') and any(qid in purpose for qid in qids):
            bucket = 'v2-audit'
        elif purpose.startswith('r4dl:'):
            bucket = 'availability-probe'
        else:
            continue
        item = _add_bucket(buckets, bucket)
        item['calls'] += 1
        item['cachedCalls'] += 1 if cached else 0
        billing = row.get('billing') if isinstance(row.get('billing'), dict) else None
        if billing:
            item['listCost'] += float(billing.get('list_cost') or 0)
            item['allowance'] += float(billing.get('allowance') or 0)
            source = str(billing.get('billing_source') or 'unknown')
            item['billingSources'][source] = item['billingSources'].get(source, 0) + 1
        else:
            unbilled['calls'] += 1
            unbilled['cachedCalls'] += 1 if cached else 0
            unbilled['models'][row.get('model')] = unbilled['models'].get(row.get('model'), 0) + 1
            if not cached:
                unbilled['promptTokens'] += prompt
                unbilled['completionTokens'] += completion
        if not cached:
            item['promptTokens'] += prompt
            item['completionTokens'] += completion
        item['models'][row.get('model')] = item['models'].get(row.get('model'), 0) + 1
    total_prompt = sum(item['promptTokens'] for item in buckets.values())
    total_completion = sum(item['completionTokens'] for item in buckets.values())
    total_list_cost = sum(item['listCost'] for item in buckets.values())
    total_allowance = sum(item['allowance'] for item in buckets.values())
    return {
        'baselineBytes': baseline_bytes,
        'logBytesNow': len(raw),
        'buckets': buckets,
        'unbilledLegacy': unbilled if unbilled['calls'] else None,
        'promptTokens': total_prompt,
        'completionTokens': total_completion,
        'totalTokens': total_prompt + total_completion,
        'cost': 0,
        'listCost': round(total_list_cost, 8),
        'allowanceUsed': round(total_allowance, 8),
        'billing': ('OpenCode Go 订阅额度覆盖（usage.cost=0，list_cost 为挂牌价，allowance 为 Go 额度扣减）；'
                    '早期 3 次 mimo-v2.6-flash content 调用发生在端点切换前，无 billing 字段，金额 unknown'),
        'note': ('只统计 baseline 之后本 Agent 相关 purpose（r4dl:* 与 qa2:*本题 id*）的调用；'
                 '缓存命中不重复计费。2026-12-13 lead 统一切换文本模型为 deepseek-v4.1-flash。'),
        'modelSwitch': {'at': '2026-12-13T17:5x+0800', 'from': ['mimo-v2.6-flash', 'mimo-v2.6-pro'],
                        'to': 'deepseek-v4.1-flash', 'reason': 'DeepSeek 账号余额 402；用户要求统一切换 OpenCode Go',
                        'scope': '文本生成与审核；TTS/ASR 仍为独立 DeepSeek 音频账号'},
    }


def db_checks():
    path = DB_DIR / 'workspace.sqlite'
    result = {'dbCopy': str(path.relative_to(ROOT))}
    if not path.exists():
        result['error'] = 'db copy missing'
        return result
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        def one(sql, args=()):
            row = db.execute(sql, args).fetchone()
            return row[0] if row else None

        def rows(sql, args=()):
            return [dict(row) for row in db.execute(sql, args).fetchall()]

        result['course'] = rows("SELECT id,kind,name,visibility,status FROM course_catalog WHERE id=?", (COURSE_ID,))
        result['gate'] = rows("SELECT key,value FROM meta WHERE key='qa:gate-version'")
        result['nodes'] = {'total': one('SELECT COUNT(*) FROM knowledge_nodes WHERE course_id=?', (COURSE_ID,)),
                           'chapters': one('SELECT COUNT(*) FROM knowledge_nodes WHERE course_id=? AND parent_id IS NULL', (COURSE_ID,)),
                           'leaves': one('SELECT COUNT(*) FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL', (COURSE_ID,))}
        result['questions'] = {
            'total': one("SELECT COUNT(DISTINCT qk.question_id) FROM question_knowledge qk "
                         "JOIN knowledge_nodes k ON k.id=qk.node_id WHERE k.course_id=?", (COURSE_ID,)),
            'published': one("SELECT COUNT(*) FROM question_publications p "
                             "JOIN question_knowledge qk ON qk.question_id=p.question_id "
                             "AND qk.question_version=p.question_version "
                             "JOIN knowledge_nodes k ON k.id=qk.node_id "
                             "WHERE k.course_id=? AND p.status='published'", (COURSE_ID,)),
            'auditsApproved': one("SELECT COUNT(*) FROM question_audits a "
                                  "JOIN question_knowledge qk ON qk.question_id=a.question_id "
                                  "AND qk.question_version=a.question_version "
                                  "JOIN knowledge_nodes k ON k.id=qk.node_id "
                                  "WHERE k.course_id=? AND a.verdict='approved'", (COURSE_ID,)),
        }
        coverage_rows = rows("SELECT k.id AS node_id, COUNT(DISTINCT qk.question_id) AS published "
                             "FROM knowledge_nodes k "
                             "LEFT JOIN question_knowledge qk ON qk.node_id=k.id "
                             "LEFT JOIN questions q ON q.id=qk.question_id AND q.status='active' "
                             "LEFT JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                             "LEFT JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
                             "AND p.question_version=v.version "
                             "WHERE k.course_id=? AND k.parent_id IS NOT NULL GROUP BY k.id ORDER BY k.id", (COURSE_ID,))
        coverage = {row['node_id']: row['published'] for row in coverage_rows}
        result['leafCoverage'] = coverage
        result['leafCoverageMin'] = min(coverage.values()) if coverage else 0
        result['leafCoverageUnder3'] = {node_id: count for node_id, count in coverage.items() if count < 3}
        result['contentSources'] = rows("SELECT id,title,license_status FROM content_sources WHERE id IN "
                                        "('src-d2l','src-mit-6-s191','src-pytorch','src-cs231n') ORDER BY id")
        result['resourceLinks'] = one("SELECT COUNT(*) FROM resource_links r JOIN knowledge_nodes k "
                                      "ON k.id=r.node_id WHERE k.course_id=?", (COURSE_ID,))
    finally:
        db.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', default='')
    options = parser.parse_args(argv)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    course_path = Path(options.course) if options.course else (COURSE_FILE if COURSE_FILE.exists() else WORK / 'course-final.json')
    course = load_json(course_path)
    report_path = AUDIT_DIR / 'audit-v2-dl-r4-final.json'
    report = load_json(report_path) if report_path.exists() else {'questions': [], 'total': 0, 'approved': 0, 'rejected': 0}
    stats = course_stats(course)
    audit = audit_stats(report)
    tokens = token_usage()
    db = db_checks()
    write_json(EVIDENCE / 'dl_course_stats.json', stats)
    write_json(EVIDENCE / 'dl_audit_summary.json', audit)
    write_json(EVIDENCE / 'dl_token_usage.json', tokens)
    write_json(EVIDENCE / 'dl_db_checks.json', db)
    summary = {
        'course': (stats.get('course') or {}).get('id'),
        'chapters': stats['chapters'], 'leafNodes': stats['leafNodes'],
        'questionsTotal': stats['questionsTotal'], 'byType': stats['byType'],
        'auditApproved': audit.get('approved'), 'auditTotal': audit.get('total'),
        'tokenTotal': tokens['totalTokens'],
        'tokenCalls': sum(item['calls'] for item in tokens['buckets'].values()),
        'leafCoverageMin': db.get('leafCoverageMin'),
        'leafCoverageUnder3': db.get('leafCoverageUnder3'),
    }
    write_json(EVIDENCE / 'dl_summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
