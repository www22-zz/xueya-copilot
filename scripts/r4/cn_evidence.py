"""Collect real evidence for the R4 CN build record: token usage and audit statistics.

Reads .tmp/ai-content/calls.jsonl (real API ledger) and the merged audit report, writes
  .tmp/r4-cn/usage.json
  docs/redesign/第二轮整改/R4_证据/cn/usage.json
  docs/redesign/第二轮整改/R4_证据/cn/audit-summary.json
Cost is unknown (provider returns no amount) and is recorded as "unknown".
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import AUDIT_DIR, COURSE_FILE, EVIDENCE, ROOT, WORK, load_json, write_json

LOG = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
NEW_ID = re.compile(r'cn-c\d{2}-n\d{2}-q\d+')
LEGACY_ID = re.compile(r'cn-c\d{2}-n\d-q\d+')


def ledger():
    records = []
    if not LOG.exists():
        return records
    for line in LOG.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def usage_summary(records):
    groups = {'content': [], 'qgen': [], 'qrepair': [], 'audit': []}
    for record in records:
        purpose = str(record.get('purpose') or '')
        if purpose.startswith('r4cn:content:'):
            groups['content'].append(record)
        elif purpose.startswith('r4cn:qgen:'):
            groups['qgen'].append(record)
        elif purpose.startswith('r4cn:qrepair:'):
            groups['qrepair'].append(record)
        elif purpose.startswith('qa2:') and NEW_ID.search(purpose):
            groups['audit'].append(record)
    summary = {}
    for name, items in groups.items():
        fresh = [item for item in items if not item.get('cached')]
        cached = [item for item in items if item.get('cached')]
        prompt = sum(int(((item.get('usage') or {}).get('prompt_tokens') or 0)) for item in fresh)
        completion = sum(int(((item.get('usage') or {}).get('completion_tokens') or 0)) for item in fresh)
        summary[name] = {'calls': len(fresh), 'cachedReuse': len(cached),
                         'promptTokens': prompt, 'completionTokens': completion,
                         'totalTokens': prompt + completion}
    summary['total'] = {
        'calls': sum(item['calls'] for item in summary.values()),
        'cachedReuse': sum(item['cachedReuse'] for item in summary.values()),
        'promptTokens': sum(item['promptTokens'] for item in summary.values()),
        'completionTokens': sum(item['completionTokens'] for item in summary.values()),
        'totalTokens': sum(item['totalTokens'] for item in summary.values()),
    }
    summary['cost'] = 'unknown (provider did not return billing amount)'
    models = sorted({record.get('model') for record in records
                     if str(record.get('purpose') or '').startswith(('r4cn:', 'qa2:')) and not record.get('cached')})
    summary['models'] = models
    return summary


def audit_summary():
    path = AUDIT_DIR / 'audit-v2-cn-r4-final.json'
    if not path.exists():
        return {'missing': str(path)}
    payload = load_json(path)
    by_type = {}
    by_verdict = {}
    for record in payload.get('questions') or []:
        by_type.setdefault(record.get('type'), {}).setdefault(record.get('verdict'), 0)
        by_type[record.get('type')][record.get('verdict')] += 1
        by_verdict[record.get('verdict')] = by_verdict.get(record.get('verdict'), 0) + 1
    rejected = [record for record in payload.get('questions') or [] if record.get('verdict') != 'approved']
    return {'report': str(path.relative_to(ROOT)), 'total': payload.get('total'),
            'approved': payload.get('approved'), 'rejected': payload.get('rejected'),
            'byType': by_type, 'byVerdict': by_verdict,
            'reports': payload.get('reports'),
            'rejectedIds': [record['id'] for record in rejected],
            'failureReasons': {record['id']: record.get('failureReasons') for record in rejected}}


def main():
    summary = usage_summary(ledger())
    write_json(WORK / 'usage.json', summary)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    write_json(EVIDENCE / 'usage.json', summary)
    audit = audit_summary()
    write_json(EVIDENCE / 'audit-summary.json', audit)
    print(json.dumps({'usage': summary['total'], 'models': summary['models'],
                      'audit': {key: audit.get(key) for key in ('total', 'approved', 'rejected', 'rejectedIds')}},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
