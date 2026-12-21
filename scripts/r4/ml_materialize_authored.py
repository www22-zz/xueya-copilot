# -*- coding: utf-8 -*-
"""把离线原创撰写的候选题物化到 .tmp/r4-ml/gen/<node>.json（与 API 生成同格式）。

背景：DeepSeek API 余额不足（HTTP 402）期间，按任务允许的“生成/撰写”中的撰写路径，
由本 Agent 依据已撰写 L1/L2 内容离线原创补写候选题；这些题的 provenance 标记为
origin=agent_authored，仍必须通过 scripts.audit_questions_v2（qa-v2.0）真实审核后
才允许进入课程 JSON 与发布。本脚本不写任何 approved 状态。

用法：
  python -m scripts.r4.ml_materialize_authored
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.r4.ml_generate import GEN, load, validate_batch  # noqa: E402

AUTHORED = ROOT / 'scripts' / 'r4' / 'ml_authored_questions.json'


def main():
    outline, content, plan, nodes, chapters = load()
    authored = json.loads(AUTHORED.read_text(encoding='utf-8'))
    written = []
    errors = []
    for node_id in plan:
        path = GEN / (node_id + '.json')
        if path.exists():
            payload = json.loads(path.read_text(encoding='utf-8'))
            if payload.get('ok'):
                continue  # 已有真实 API 生成结果，不覆盖
        raws = authored.get(node_id)
        if not raws:
            errors.append({'node': node_id, 'error': 'no-authored-questions'})
            continue
        body = content.get(node_id) or {}
        questions, item_errors = validate_batch(raws, plan[node_id], node_id, body.get('difficulty', '中等'))
        if item_errors:
            errors.append({'node': node_id, 'errors': item_errors})
            continue
        for question in questions:
            question['origin'] = 'agent_authored (offline, awaiting qa-v2 audit)'
        result = {'ok': True, 'nodeId': node_id, 'chapterId': nodes[node_id]['chapterId'],
                  'types': plan[node_id], 'questions': questions, 'origin': 'agent_authored',
                  'note': 'DeepSeek API 402 期间离线原创撰写，未经过任何 API 生成；仍待 qa-v2.0 真实 API 审核'}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
        written.append({'node': node_id, 'questions': len(questions), 'types': plan[node_id]})
    # 给已有 API 生成题补 provenance 标记
    for node_id in plan:
        path = GEN / (node_id + '.json')
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('origin') == 'agent_authored':
            continue
        changed = False
        for question in payload.get('questions') or []:
            if question.get('origin') != 'api_generated':
                question['origin'] = 'api_generated'
                changed = True
        if changed:
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'materialised': len(written), 'errors': errors, 'written': written},
                     ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
