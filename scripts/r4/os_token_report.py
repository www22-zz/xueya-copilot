# -*- coding: utf-8 -*-
"""统计 R4 OS 真实 API 调用与 token（从 .tmp/ai-content/calls.jsonl 按题目 id 归属）。

用法：python -m scripts.r4.os_token_report --ids-file <new_questions_ids.json> --baseline-bytes N --out <json>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ids-file', required=True)
    parser.add_argument('--baseline-bytes', type=int, default=0)
    parser.add_argument('--out', default='')
    options = parser.parse_args(argv)
    ids = set(json.loads(Path(options.ids_file).read_text(encoding='utf-8')))
    raw = LOG.read_bytes() if LOG.exists() else b''
    baseline = min(options.baseline_bytes, len(raw))
    text = raw[baseline:].decode('utf-8', errors='replace')
    calls = []
    prompt = completion = 0
    cached = 0
    purposes = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        purpose = str(row.get('purpose') or '')
        if not purpose.startswith('qa2:'):
            continue
        if not any(qid in purpose for qid in ids) and not any(qid in str(row.get('cacheKey') or '') for qid in ids):
            continue
        usage = row.get('usage') or {}
        p = int(usage.get('prompt_tokens') or 0)
        c = int(usage.get('completion_tokens') or 0)
        if row.get('cached'):
            cached += 1
        else:
            prompt += p
            completion += c
        stage = purpose.split(':')[1] if ':' in purpose else 'unknown'
        purposes[stage] = purposes.get(stage, 0) + 1
        calls.append({'purpose': purpose, 'model': row.get('model'), 'cached': row.get('cached'),
                      'prompt': p, 'completion': c})
    result = {'calls': len(calls), 'nonCachedCalls': len(calls) - cached, 'cachedCalls': cached,
              'promptTokens': prompt, 'completionTokens': completion, 'totalTokens': prompt + completion,
              'byStage': purposes, 'billing': 'unknown (provider did not return price)',
              'baselineBytes': baseline, 'logBytesNow': len(raw), 'excludedCaution': '仅统计新题 id 相关的 qa2: 调用'}
    if options.out:
        path = Path(options.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
