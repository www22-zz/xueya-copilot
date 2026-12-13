"""Merge the offline chapter content modules (+ enrichments) into .tmp/r4-agent/content-pack.json.

No paid API is used: this writes the human-authored original content for all 48 leaves and runs
the same field/length validation as scripts/r4/agent_gen_content.py before writing the pack.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.agent_common import WORK, outline_nodes, write_json
from scripts.r4.agent_content_a import CONTENT as A
from scripts.r4.agent_content_b import CONTENT as B
from scripts.r4.agent_content_c import CONTENT as C
from scripts.r4.agent_content_d import CONTENT as D
from scripts.r4.agent_content_e import CONTENT as E
from scripts.r4.agent_content_extra import ENRICH
from scripts.r4.agent_content_extra2 import ENRICH2
from scripts.r4.agent_gen_content import validate

PACK = WORK / 'content-pack.json'
MIN_L2 = 420


def main():
    merged = {}
    for part in (A, B, C, D, E):
        for node_id, value in part.items():
            if node_id in merged:
                raise SystemExit('duplicate node content: ' + node_id)
            merged[node_id] = {**value, 'goals': list(value['goals']),
                               'misconceptions': list(value['misconceptions'])}
    missing = [node['id'] for _chapter, node in outline_nodes() if node['id'] not in merged]
    if missing:
        raise SystemExit('missing content: ' + ','.join(missing))
    for node_id, paragraph in list(ENRICH.items()) + list(ENRICH2.items()):
        if node_id not in merged:
            raise SystemExit('enrichment for unknown node: ' + node_id)
        merged[node_id]['contentL2'] = merged[node_id]['contentL2'].rstrip() + '\n\n' + paragraph.strip()
    unknown = sorted((set(ENRICH) | set(ENRICH2)) - set(merged))
    if unknown:
        raise SystemExit('unknown enrichments: ' + ','.join(unknown))
    problems = {}
    weak = {}
    for node_id, value in merged.items():
        errors = validate({'id': node_id, **value})
        if errors:
            problems[node_id] = errors
        if len(value['contentL2']) < MIN_L2:
            weak[node_id] = len(value['contentL2'])
    payload = {'source': 'offline-authoring (no paid API call)', 'nodes': merged}
    write_json(PACK, payload)
    lengths = {node_id: {'L1': len(value['contentL1']), 'L2': len(value['contentL2']),
                         'example': len(value['example'])} for node_id, value in merged.items()}
    report = {'nodes': len(merged),
              'issues': problems,
              'belowL2Target': weak,
              'avgL1': round(sum(item['L1'] for item in lengths.values()) / len(lengths), 1),
              'avgL2': round(sum(item['L2'] for item in lengths.values()) / len(lengths), 1),
              'minL2': min(item['L2'] for item in lengths.values()),
              'lengths': lengths}
    write_json(WORK / 'content-stats.json', report)
    print(json.dumps({key: report[key] for key in ('nodes', 'avgL1', 'avgL2', 'minL2', 'belowL2Target', 'issues')},
                     ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == '__main__':
    raise SystemExit(main())