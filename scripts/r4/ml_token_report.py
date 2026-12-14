# -*- coding: utf-8 -*-
"""统计 R4 机器学习任务的真实 API 调用/token/成本（从 .tmp/ai-content/calls.jsonl）。

按 purpose 归属：r4-ml:gen:<node>（生成）、qa2:solve|review:<question-id>（审核，
其 purpose 含本任务题 id）、r4-ml:*probe（探针）。同时汇总网关返回的
usage.opencode.list_cost / allowance（若存在）；供应商未返回价格时金额记 unknown。

用法：
  python -m scripts.r4.ml_token_report --baseline-bytes 291074 --out .tmp/r4-ml/token-usage.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-bytes', type=int, default=0)
    parser.add_argument('--ids-file', default='')
    parser.add_argument('--out', default='')
    options = parser.parse_args(argv)
    ours = set()
    if options.ids_file:
        payload = json.loads(Path(options.ids_file).read_text(encoding='utf-8'))
        data = payload.get('ids') if isinstance(payload, dict) else payload
        ours = set(data or [])
    raw = LOG.read_bytes() if LOG.exists() else b''
    baseline = min(options.baseline_bytes, len(raw))
    text = raw[baseline:].decode('utf-8', errors='replace')
    buckets = {'generation': [], 'audit': [], 'probe': [], 'other': []}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        purpose = str(row.get('purpose') or '')
        if purpose.startswith('r4-ml:gen:'):
            bucket = 'generation'
        elif purpose.startswith('r4-ml:') and 'probe' in purpose:
            bucket = 'probe'
        elif purpose.startswith('qa2:'):
            target = purpose.split(':', 2)[-1]
            if not ours or any(qid in purpose for qid in ours) or target in ours:
                bucket = 'audit'
            else:
                bucket = 'other'
        else:
            bucket = 'other'
        buckets[bucket].append(row)
    summary = {}
    for name, rows in buckets.items():
        prompt = completion = list_cost = allowance = 0.0
        calls = cached = 0
        by_stage = {}
        by_model = {}
        for row in rows:
            usage = row.get('usage') or {}
            stage = str(row.get('purpose') or '').split(':')[1] if ':' in str(row.get('purpose') or '') else 'unknown'
            by_stage[stage] = by_stage.get(stage, 0) + 1
            model = str(row.get('model') or '')
            by_model[model] = by_model.get(model, 0) + 1
            if row.get('cached'):
                cached += 1
                continue
            calls += 1
            prompt += int(usage.get('prompt_tokens') or 0)
            completion += int(usage.get('completion_tokens') or 0)
            opencode = usage.get('opencode') or {}
            list_cost += float(opencode.get('list_cost') or 0)
            allowance += float(opencode.get('allowance') or 0)
        summary[name] = {'calls': calls, 'cachedCalls': cached, 'promptTokens': int(prompt),
                         'completionTokens': int(completion), 'totalTokens': int(prompt + completion),
                         'gatewayListCost': round(list_cost, 8) if list_cost else None,
                         'gatewayAllowance': round(allowance, 8) if allowance else None,
                         'byStage': by_stage, 'byModel': by_model}
    result = {'baselineBytes': baseline, 'logBytesNow': len(raw), 'buckets': summary,
              'billing': 'gateway usage.opencode.list_cost（如存在）；实际应付金额以供应商账单为准，未返回价格时记 unknown',
              'note': 'audit 仅统计 purpose 含本任务题 id 或 --ids-file 指定 id 的 qa2: 调用'}
    if options.out:
        path = Path(options.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
