"""Collect R4 DS/CO evidence files for docs/redesign/第二轮整改/R4_证据/{ds,co}/."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.co_ds_common import AUDIT, COURSE_INFO, WORK_CO, WORK_DS, load_json, write_json

WORKS = {'ds': WORK_DS, 'co': WORK_CO}
ROOT = Path(__file__).resolve().parents[2]


def token_usage(key):
    """Sum real API usage for R4 DS/CO audit calls (purpose tags identify our questions).

    New model calls (OpenCode Go, deepseek-v4.1-flash) return billing.list_cost and
    billing.allowance with cost=0 (covered by the Go subscription). Older DeepSeek calls
    returned no price at all; both kinds are reported separately instead of inventing
    a cost.
    """
    log = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
    rows = []
    if not log.exists():
        return {'calls': 0, 'promptTokens': 0, 'completionTokens': 0, 'totalTokens': 0, 'amount': 'unknown'}
    for line in log.read_text(encoding='utf-8').splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        purpose = str(record.get('purpose') or '')
        if not purpose.startswith('qa2:'):
            continue
        parts = purpose.split(':')
        if len(parts) < 3:
            continue
        question_id = parts[2]
        if not question_id.startswith(key + '-'):
            continue
        usage = record.get('usage') or {}
        billing = record.get('billing') or usage.get('opencode') or {}
        rows.append({'at': record.get('at'), 'purpose': purpose, 'model': record.get('model'),
                     'prompt': usage.get('prompt_tokens') or 0,
                     'completion': usage.get('completion_tokens') or 0,
                     'total': usage.get('total_tokens') or 0,
                     'billingSource': billing.get('billing_source'),
                     'listCost': billing.get('list_cost'),
                     'allowance': billing.get('allowance'),
                     'cost': record.get('cost')})
    billed = [row for row in rows if row.get('listCost') is not None]
    by_model = {}
    for row in rows:
        bucket = by_model.setdefault(row['model'] or 'unknown',
                                     {'calls': 0, 'promptTokens': 0, 'completionTokens': 0,
                                      'totalTokens': 0, 'listCost': 0.0, 'allowance': 0.0})
        bucket['calls'] += 1
        bucket['promptTokens'] += row['prompt']
        bucket['completionTokens'] += row['completion']
        bucket['totalTokens'] += row['total']
        bucket['listCost'] += row.get('listCost') or 0.0
        bucket['allowance'] += row.get('allowance') or 0.0
    for bucket in by_model.values():
        bucket['listCost'] = round(bucket['listCost'], 8)
        bucket['allowance'] = round(bucket['allowance'], 8)
    if not rows:
        amount = 'no calls'
    elif len(billed) == len(rows):
        amount = ('OpenCode Go 订阅额度覆盖：每次响应 cost=0，账面 list_cost/allowance 已记录（见本文件）')
    elif billed:
        amount = '部分调用由 OpenCode Go 额度覆盖（cost=0, list_cost/allowance 已记录），早期 DeepSeek 直连调用金额 unknown'
    else:
        amount = 'unknown（供应商响应未返回费用）'
    return {'calls': len(rows),
            'promptTokens': sum(row['prompt'] for row in rows),
            'completionTokens': sum(row['completion'] for row in rows),
            'totalTokens': sum(row['total'] for row in rows),
            'models': sorted({row['model'] for row in rows if row['model']}),
            'byModel': by_model,
            'solveCalls': sum(1 for row in rows if row['purpose'].startswith('qa2:solve:')),
            'reviewCalls': sum(1 for row in rows if row['purpose'].startswith('qa2:review:')),
            'goCalls': sum(1 for row in rows if row.get('billingSource') == 'go'),
            'listCostTotal': round(sum(row.get('listCost') or 0.0 for row in rows), 8),
            'allowanceTotal': round(sum(row.get('allowance') or 0.0 for row in rows), 8),
            'firstAt': rows[0]['at'] if rows else None,
            'lastAt': rows[-1]['at'] if rows else None,
            'amount': amount}  


def audit_summary(key):
    report = load_json(AUDIT / (COURSE_INFO[key]['report_prefix'] + '-merged.json'))
    questions = report.get('questions') or []
    by_type, by_node = {}, {}
    for record in questions:
        qtype = record.get('type') or ''
        bucket = by_type.setdefault(qtype, {'approved': 0, 'rejected': 0})
        bucket['approved' if record['verdict'] == 'approved' else 'rejected'] += 1
        source = load_json(WORKS[key] / 'questions.json')['questions']
        node = next((item['nodeIds'][0] for item in source if item['id'] == record['id']), '?')
        node_bucket = by_node.setdefault(node, {'approved': 0, 'rejected': 0})
        node_bucket['approved' if record['verdict'] == 'approved' else 'rejected'] += 1
    return {'auditVersion': report.get('auditVersion'), 'rulesVersion': report.get('rulesVersion'),
            'model': report.get('model'), 'files': report.get('files'),
            'total': len(questions), 'approved': report.get('approved'),
            'rejected': report.get('rejected'), 'approvedEver': report.get('approvedEver'),
            'byType': by_type, 'byNode': by_node,
            'rejects': [{'id': record['id'], 'failureReasons': record.get('failureReasons')}
                        for record in questions if record['verdict'] != 'approved'],
            'questions': [{'id': record['id'], 'verdict': record['verdict'],
                           'contentHash': record.get('contentHash'),
                           'deterministic': (record.get('deterministic') or {}).get('status'),
                           'independent': (record.get('independent') or {}).get('status'),
                           'semantic': (record.get('semantic') or {}).get('status'),
                           'reasons': record.get('failureReasons')} for record in questions]}


def coverage_before_after(key):
    baseline = load_json(WORKS[key] / 'baseline.json')
    evidence = load_json(WORKS[key] / 'publish-evidence.json')
    after = evidence['coverage']
    rows = []
    for node in baseline['nodes']:
        node_id = node['nodeId']
        rows.append({'nodeId': node_id, 'title': node['title'],
                     'publishedBefore': node['published'],
                     'publishedAfter': (after.get(node_id) or {}).get('published', 0)})
    for node_id, value in after.items():
        if not any(row['nodeId'] == node_id for row in rows):
            rows.append({'nodeId': node_id, 'title': value['title'],
                         'publishedBefore': None, 'publishedAfter': value['published']})
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', required=True, choices=['ds', 'co'])
    options = parser.parse_args(argv)
    key = options.course
    info = COURSE_INFO[key]
    work = WORKS[key]
    evidence = info['evidence']
    evidence.mkdir(parents=True, exist_ok=True)
    summary = {
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'courseId': info['id'], 'courseName': info['name'],
        'tokenUsage': token_usage(key),
        'audit': audit_summary(key),
        'build': load_json(work / 'build-summary.json') if (work / 'build-summary.json').exists() else {},
        'publish': {k: v for k, v in load_json(work / 'publish-evidence.json').items()
                    if k in ('before', 'after', 'leaves', 'covered', 'gaps', 'plan', 'backup')},
        'coverage': coverage_before_after(key),
    }
    write_json(evidence / 'audit-summary.json', summary['audit'])
    write_json(evidence / 'coverage-before-after.json', summary['coverage'])
    write_json(evidence / 'token-usage.json', summary['tokenUsage'])
    write_json(evidence / 'r4-summary.json', summary)
    if (work / 'questions.json').exists():
        write_json(evidence / 'authored-questions.json', load_json(work / 'questions.json'))
    print(json.dumps({'course': info['id'], 'evidence': str(evidence),
                      'audit': {k: summary['audit'][k] for k in ('total', 'approved', 'rejected', 'approvedEver')},
                      'tokens': summary['tokenUsage'],
                      'coverageGapsAfter': sum(1 for row in summary['coverage'] if row['publishedAfter'] < 3),
                      'leaves': len(summary['coverage'])}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
