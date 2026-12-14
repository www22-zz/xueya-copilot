# -*- coding: utf-8 -*-
"""生成深度学习课程 147 题命题计划（49 叶 × 3：single + fill + short/multiple）。

输出 .tmp/r4-dl/plan.json：
  tasks[]: {planIndex, qid, nodeId, type, chapterId, chapter, title, level, kind,
            summary, recommendedTypes, sourceRefs}
question id 规则：<nodeId>-q<k>（k 为节点内任务序号 1/2/3），与审核批次、修复文件、
课程 JSON、DB 中的 question id 完全一致。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.dl_common import (COURSE_ID, COURSE_NAME, PLAN_FILE, leaf_types,
                                  outline_nodes, write_json)


def main():
    types = leaf_types()
    tasks = []
    index = 0
    for chapter, node in outline_nodes():
        for position, qtype in enumerate(types[node['id']], start=1):
            index += 1
            tasks.append({
                'planIndex': index,
                'qid': node['id'] + '-q' + str(position),
                'nodeId': node['id'],
                'type': qtype,
                'chapterId': chapter['id'],
                'chapter': chapter['title'],
                'title': node['title'],
                'level': node['level'],
                'kind': node['kind'],
                'summary': node.get('summary', ''),
                'recommendedTypes': node.get('recommendedTypes') or [],
                'sourceRefs': node.get('sourceRefs') or [],
            })
    counts = {}
    for task in tasks:
        counts[task['type']] = counts.get(task['type'], 0) + 1
    per_node = {}
    for task in tasks:
        per_node[task['nodeId']] = per_node.get(task['nodeId'], 0) + 1
    payload = {
        'courseId': COURSE_ID, 'courseName': COURSE_NAME,
        'total': len(tasks), 'byType': counts,
        'chapters': len({task['chapterId'] for task in tasks}),
        'leafNodes': len(per_node),
        'perNode': dict(sorted(per_node.items())),
        'tasks': tasks,
    }
    write_json(PLAN_FILE, payload)
    print(json.dumps({'plan': str(PLAN_FILE), 'total': len(tasks), 'byType': counts,
                      'leafNodes': len(per_node)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
