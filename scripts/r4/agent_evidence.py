"""Collect token/audit/coverage evidence for the R4 AI Agent course build.

Token usage comes from .tmp/ai-content/calls.jsonl and is filtered to this task's purposes
('r4agent:' calls and 'qa2:' audit calls whose question id starts with 'ag-'), so other agents'
concurrent calls are excluded. After the OpenCode Go switch the response carries
billing.list_cost / billing.allowance / billing.tokens with cost=0 (Go subscription covers it);
those real numbers are recorded instead of an invented amount.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.agent_common import (AUDIT_DIR, EVIDENCE, ROOT, WORK, load_json, write_json)

CALLS = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
FINAL_REPORT = AUDIT_DIR / 'audit-v2-agent-r4-final.json'


def usage():
    totals = {}
    models = set()
    calls = 0
    cached = 0
    if CALLS.exists():
        for line in CALLS.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            purpose = str(record.get('purpose') or '')
            mine = purpose.startswith('r4agent:') or (purpose.startswith('qa2:') and 'ag-c' in purpose)
            if not mine:
                continue
            models.add(record.get('model'))
            bucket = 'audit' if purpose.startswith('qa2:') else 'content'
            item = totals.setdefault(bucket, {'calls': 0, 'cachedReuse': 0, 'promptTokens': 0,
                                              'completionTokens': 0, 'totalTokens': 0,
                                              'listCost': 0.0, 'allowance': 0.0})
            if record.get('cached'):
                item['cachedReuse'] += 1
                cached += 1
                continue
            calls += 1
            item['calls'] += 1
            tokens = record.get('usage') or {}
            item['promptTokens'] += int(tokens.get('prompt_tokens') or 0)
            item['completionTokens'] += int(tokens.get('completion_tokens') or 0)
            item['totalTokens'] += int(tokens.get('total_tokens') or 0)
            billing = record.get('billing') or (tokens.get('opencode') or {})
            item['listCost'] += float(billing.get('list_cost') or 0)
            item['allowance'] += float(billing.get('allowance') or 0)
    merged = {'calls': calls, 'cachedReuse': cached,
              'promptTokens': sum(item['promptTokens'] for item in totals.values()),
              'completionTokens': sum(item['completionTokens'] for item in totals.values()),
              'totalTokens': sum(item['totalTokens'] for item in totals.values()),
              'listCost': round(sum(item['listCost'] for item in totals.values()), 8),
              'allowance': round(sum(item['allowance'] for item in totals.values()), 8)}
    payload = {**totals, 'total': merged,
               'cost': '0 (OpenCode Go subscription covers usage; billing.list_cost/allowance recorded)',
               'billing': {'source': 'opencode Go', 'listCost': merged['listCost'],
                           'allowanceConsumed': merged['allowance']},
               'models': sorted(model for model in models if model)}
    write_json(EVIDENCE / 'usage.json', payload)
    return payload


def audit_summary():
    if not FINAL_REPORT.exists():
        return None
    report = load_json(FINAL_REPORT)
    by_type = {}
    reasons = {}
    for record in report.get('questions') or []:
        key = record.get('type') or '?'
        item = by_type.setdefault(key, {'total': 0, 'approved': 0, 'rejected': 0})
        item['total'] += 1
        if record.get('verdict') == 'approved':
            item['approved'] += 1
        else:
            item['rejected'] += 1
            for reason in record.get('failureReasons') or []:
                head = str(reason).split(':')[0]
                reasons[head] = reasons.get(head, 0) + 1
    payload = {'auditVersion': report.get('auditVersion'), 'rulesVersion': report.get('rulesVersion'),
               'model': report.get('model'), 'generatedAt': report.get('generatedAt'),
               'total': report.get('total'), 'approved': report.get('approved'),
               'rejected': report.get('rejected'), 'byType': by_type,
               'failureHeads': reasons, 'partyReports': report.get('partyReports')}
    write_json(EVIDENCE / 'audit-summary.json', payload)
    return payload


def coverage():
    stats = load_json(WORK / 'build-stats.json') if (WORK / 'build-stats.json').exists() else {}
    content = load_json(WORK / 'content-stats.json') if (WORK / 'content-stats.json').exists() else {}
    precheck = load_json(WORK / 'precheck.json') if (WORK / 'precheck.json').exists() else {}
    verify_file = EVIDENCE / 'verify-final.json'
    verify = load_json(verify_file) if verify_file.exists() else {}
    payload = {'content': {key: content.get(key) for key in
                           ('nodes', 'avgL1', 'avgL2', 'minL2', 'belowL2Target')},
               'questions': {key: stats.get(key) for key in
                             ('chapters', 'nodes', 'questions', 'approved', 'quarantined', 'byType',
                              'minPerNode', 'maxPerNode', 'nodesCovered', 'stage')},
               'precheck': (precheck.get('summary') if precheck else None),
               'database': (verify.get('customChecks') if verify else None),
               'baseline': (verify.get('baseline') if verify else None),
               'verifyOk': verify.get('ok')}
    write_json(EVIDENCE / 'coverage.json', payload)
    return payload


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    result = {'usage': usage(), 'audit': audit_summary(), 'coverage': coverage(),
              'generatedAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z')}
    write_json(EVIDENCE / 'evidence-summary.json', result)
    print(json.dumps({'usage': result['usage'],
                      'audit': {key: (result['audit'] or {}).get(key) for key in
                                ('total', 'approved', 'rejected', 'byType')} if result['audit'] else None,
                      'verifyOk': result['coverage']['verifyOk']}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())