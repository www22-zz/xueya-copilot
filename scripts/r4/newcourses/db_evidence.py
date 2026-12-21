# -*- coding: utf-8 -*-
"""汇总数据库课程建设证据（课程统计 / 审核统计 / token / 节点覆盖 / 副本 DB 校验）。

只读输入：
  backend/xueya/data/redesign/courses/database.json（或 .tmp/r4-db/course-final.json）
  backend/xueya/data/redesign/audit/audit-v2-db-r4-final.json
  .tmp/r4-db/build-stats.json、plan.json、generated-ids.json、repairs.json、baseline.json
  .tmp/r4-db/db/workspace.sqlite（隔离副本）
输出 docs/redesign/第二轮整改/R4_证据/db-course/*.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.r4.newcourses.db_common import (AUDIT_DIR, COURSE_FILE, DB_DIR, EVIDENCE, GENERATED,
                                             PLAN_FILE, WORK, load_json, write_json)

CALLS_LOG = Path(__file__).resolve().parents[3] / '.tmp' / 'ai-content' / 'calls.jsonl'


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
    return {
        'generatedAt': time.strftime('%Y-%m-%d'),
        'courseJson': str(COURSE_FILE.relative_to(Path(__file__).resolve().parents[3])),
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
        'quarantinedCount': len(course.get('quarantinedQuestions') or []),
        'auditSummary': course.get('auditSummary'),
    }


def audit_stats(report):
    questions = report.get('questions') or []
    by_type = {}
    for row in questions:
        key = (row.get('type') or '') + ':' + row['verdict']
        by_type[key] = by_type.get(key, 0) + 1
    rounds = {}
    for batch in report.get('sourceBatches') or []:
        rounds.setdefault(str(batch.get('generatedAt') or '')[:13], 0)
    return {
        'report': str(AUDIT_DIR / 'audit-v2-db-r4-final.json'),
        'model': report.get('model'),
        'auditVersion': report.get('auditVersion'),
        'rulesVersion': report.get('rulesVersion'),
        'total': report.get('total'),
        'approved': report.get('approved'),
        'rejected': report.get('rejected'),
        'byTypeVerdict': by_type,
        'batches': report.get('sourceBatches'),
        'failureReasonsTop': top_failures(questions),
    }


def top_failures(questions):
    counts = {}
    for row in questions:
        if row.get('verdict') == 'approved':
            continue
        for reason in row.get('failureReasons') or []:
            head = str(reason).split(':')[0] + ':' + str(reason)[:60]
            counts[head] = counts.get(head, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: -item[1])[:20])


def token_usage():
    baseline = load_json(WORK / 'baseline.json')
    legacy_start = int(baseline.get('callsLogBytes') or 0)
    phase_start = int(baseline.get('opencodeBaselineBytes') or legacy_start)
    qids = set()
    for store_path in (WORK / 'repairs.json', GENERATED):
        if store_path.exists():
            qids.update(load_json(store_path).keys())
    raw = CALLS_LOG.read_bytes() if CALLS_LOG.exists() else b''
    phase_start = min(phase_start, len(raw))

    def rows(segment):
        for line in segment.decode('utf-8', errors='replace').splitlines():
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue

    def empty():
        return {'calls': 0, 'cachedCalls': 0, 'promptTokens': 0, 'completionTokens': 0,
                'listCost': 0.0, 'allowance': 0.0, 'models': {}, 'billingSources': []}

    def add(bucket, row, with_cost):
        usage = row.get('usage') or {}
        bucket['calls'] += 1
        if row.get('cached'):
            bucket['cachedCalls'] += 1
            bucket['models'][row.get('model')] = bucket['models'].get(row.get('model'), 0) + 1
            return
        bucket['promptTokens'] += int(usage.get('prompt_tokens') or 0)
        bucket['completionTokens'] += int(usage.get('completion_tokens') or 0)
        bucket['models'][row.get('model')] = bucket['models'].get(row.get('model'), 0) + 1
        if with_cost:
            billing = row.get('billing') or {}
            bucket['listCost'] = round(bucket['listCost'] + float(billing.get('list_cost') or 0), 8)
            bucket['allowance'] = round(bucket['allowance'] + float(billing.get('allowance') or 0), 8)
            source = billing.get('billing_source') or 'unknown'
            if source not in bucket['billingSources']:
                bucket['billingSources'].append(source)

    legacy = {}
    for row in rows(raw[legacy_start:phase_start]):
        purpose = str(row.get('purpose') or '')
        if purpose.startswith('r4db:content:'):
            add(legacy.setdefault('content-generation', empty()), row, False)
        elif purpose.startswith('r4db:qgen:'):
            add(legacy.setdefault('question-generation', empty()), row, False)
    current = {}
    for row in rows(raw[phase_start:]):
        purpose = str(row.get('purpose') or '')
        if purpose.startswith('r4db:content:'):
            bucket = 'content-generation'
        elif purpose.startswith('r4db:qgen:'):
            bucket = 'question-generation'
        elif purpose.startswith('r4db:qrepair:'):
            bucket = 'question-repair'
        elif purpose.startswith('qa2:') and any(qid in purpose for qid in qids):
            bucket = 'v2-audit'
        else:
            continue
        add(current.setdefault(bucket, empty()), row, True)

    def totals(buckets):
        prompt = sum(item['promptTokens'] for item in buckets.values())
        completion = sum(item['completionTokens'] for item in buckets.values())
        return {'promptTokens': prompt, 'completionTokens': completion,
                'totalTokens': prompt + completion,
                'listCost': round(sum(item['listCost'] for item in buckets.values()), 8),
                'allowance': round(sum(item['allowance'] for item in buckets.values()), 8),
                'calls': sum(item['calls'] for item in buckets.values()),
                'cachedCalls': sum(item['cachedCalls'] for item in buckets.values())}

    legacy_totals = totals(legacy)
    current_totals = totals(current)
    grand_tokens = legacy_totals['totalTokens'] + current_totals['totalTokens']
    return {
        'legacyDeepSeekPhase': {'buckets': legacy, **legacy_totals,
                            'model': 'mimo-v2.6-flash',
                            'billing': 'Go 之前旧账号（余额不足前）真实调用；金额 unknown'},
        'opencodeGoPhase': {'buckets': current, **current_totals,
                            'model': 'deepseek-v4.1-flash',
                            'billing': 'OpenCode Go 订阅额度：list_cost 为标价，allowance 为额度消耗，cost=0（订阅覆盖）'},
        'grandTotalTokens': grand_tokens,
        'listCost': current_totals['listCost'],
        'allowanceConsumed': current_totals['allowance'],
        'costBilled': 0,
        'baselineBytes': legacy_start,
        'opencodeBaselineBytes': phase_start,
        'logBytesNow': len(raw),
        'note': '只统计本 Agent 相关 purpose（r4db:* 与 qa2:*本题 id*）；缓存命中不重复计费。2026-12-13 17:50 前后文本模型由 DeepSeek 切换到 OpenCode Go deepseek-v4.1-flash。',
    }


def db_checks():
    path = DB_DIR / 'workspace.sqlite'
    result = {'dbCopy': str(path)}
    if not path.exists():
        result['error'] = 'db copy missing'
        return result
    db = sqlite3.connect(path)
    try:
        def one(sql, args=()):
            row = db.execute(sql, args).fetchone()
            return row[0] if row else None

        def all_rows(sql, args=()):
            cur = db.execute(sql, args)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

        result['course'] = all_rows("SELECT id,kind,name,visibility,status FROM course_catalog WHERE id='course-database'")
        result['gate'] = all_rows("SELECT key,value FROM meta WHERE key='qa:gate-version'")
        result['nodes'] = {'total': one("SELECT COUNT(*) FROM knowledge_nodes WHERE course_id='course-database'"),
                           'chapters': one("SELECT COUNT(*) FROM knowledge_nodes WHERE course_id='course-database' AND parent_id IS NULL"),
                           'leaves': one("SELECT COUNT(*) FROM knowledge_nodes WHERE course_id='course-database' AND parent_id IS NOT NULL")}
        course_questions = ("SELECT DISTINCT qk.question_id FROM question_knowledge qk "
                            "JOIN knowledge_nodes k ON k.id=qk.node_id WHERE k.course_id='course-database'")
        result['questions'] = {'total': one("SELECT COUNT(*) FROM (" + course_questions + ")"),
                               'versions': one("SELECT COUNT(*) FROM (" + course_questions + ") cq "
                                               "JOIN question_versions v ON v.question_id=cq.question_id"),
                               'published': one("SELECT COUNT(*) FROM (" + course_questions + ") cq "
                                                "JOIN questions q ON q.id=cq.question_id AND q.status='active' "
                                                "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                                                "JOIN question_publications p ON p.question_id=q.id AND p.question_version=v.version "
                                                "AND p.content_hash=v.content_hash"),
                               'audits': one("SELECT COUNT(*) FROM question_audits a WHERE a.question_id IN (" + course_questions + ")"),
                               'auditApproved': one("SELECT COUNT(*) FROM question_audits a WHERE a.question_id IN (" + course_questions + ") AND a.verdict='approved'"),
                               'versionsPerQuestion': all_rows("SELECT cq.question_id, COUNT(*) AS versions FROM (" + course_questions + ") cq "
                                                               "JOIN question_versions v ON v.question_id=cq.question_id GROUP BY cq.question_id ORDER BY cq.question_id")}
        rows = all_rows("SELECT k.id AS node_id, COUNT(DISTINCT qk.question_id) AS published "
                        "FROM knowledge_nodes k "
                        "LEFT JOIN question_knowledge qk ON qk.node_id=k.id "
                        "LEFT JOIN questions q ON q.id=qk.question_id AND q.status='active' "
                        "LEFT JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                        "LEFT JOIN question_publications p ON p.question_id=q.id AND p.question_version=v.version "
                        "WHERE k.course_id='course-database' AND k.parent_id IS NOT NULL "
                        "GROUP BY k.id ORDER BY k.id")
        coverage = {}
        for row in rows:
            coverage[row['node_id']] = row['published']
        result['leafCoverage'] = coverage
        result['leafCoverageMin'] = min(coverage.values()) if coverage else 0
        result['leafCoverageUnder3'] = {node_id: count for node_id, count in coverage.items() if count < 3}
        result['publicationsByHash'] = one("SELECT COUNT(*) FROM question_publications p "
                                           "JOIN question_knowledge qk ON qk.question_id=p.question_id "
                                           "JOIN knowledge_nodes k ON k.id=qk.node_id WHERE k.course_id='course-database'")
        result['contentSources'] = all_rows("SELECT id,title,license_status FROM content_sources "
                                            "WHERE id IN ('src-cmu-15-445','src-db-book','src-postgresql','src-mit-6-830','src-sqlite')")
        result['resourceLinks'] = one("SELECT COUNT(*) FROM resource_links r JOIN knowledge_nodes k "
                                      "ON k.id=r.node_id WHERE k.course_id='course-database'")
    finally:
        db.close()
    return result


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    course_path = COURSE_FILE if COURSE_FILE.exists() else WORK / 'course-final.json'
    course = load_json(course_path)
    report_path = AUDIT_DIR / 'audit-v2-db-r4-final.json'
    report = load_json(report_path) if report_path.exists() else {'questions': []}
    stats = course_stats(course)
    audit = audit_stats(report)
    tokens = token_usage()
    db = db_checks()
    write_json(EVIDENCE / 'db_course_stats.json', stats)
    write_json(EVIDENCE / 'db_audit_summary.json', audit)
    write_json(EVIDENCE / 'db_token_usage.json', tokens)
    write_json(EVIDENCE / 'db_db_checks.json', db)
    summary = {
        'course': stats['course']['id'] if stats.get('course') else None,
        'chapters': stats['chapters'], 'leafNodes': stats['leafNodes'],
        'questionsTotal': stats['questionsTotal'], 'byType': stats['byType'],
        'auditApproved': audit['approved'], 'auditTotal': audit['total'],
        'tokenGrandTotal': tokens['grandTotalTokens'],
        'opencodeListCost': tokens['listCost'], 'opencodeAllowanceConsumed': tokens['allowanceConsumed'],
        'leafCoverageMin': db.get('leafCoverageMin'),
        'leafCoverageUnder3': db.get('leafCoverageUnder3'),
    }
    write_json(EVIDENCE / 'db_summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
