# -*- coding: utf-8 -*-
"""生成数据库课程 150 题命题计划（50 叶 × 3：single/fill + multiple/short）。

输出 .tmp/r4-db/plan.json：
  tasks[]: {planIndex, qid, nodeId, type, chapter, chapterId, title, level, kind,
            summary, levelNote, recommendedTypes}
question id 规则：<nodeId>-q<k>（k 为该节点任务序号，1/2/3），与审核批次、修复文件、
课程 JSON 完全一致。全局题型：single 50 / fill 50 / multiple 25 / short 25。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.r4.newcourses.db_common import (COURSE_ID, COURSE_NAME, PLAN_FILE, outline_nodes,
                                             leaf_types, write_json)


def main():
    types = leaf_types()
    tasks = []
    index = 0
    for chapter, node in outline_nodes():
        node_types = types[node['id']]
        for position, qtype in enumerate(node_types, start=1):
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
    payload = {
        'courseId': COURSE_ID,
        'courseName': COURSE_NAME,
        'total': len(tasks),
        'byType': counts,
        'perNode': {node_id: value for node_id, value in sorted(types.items())},
        'tasks': tasks,
    }
    write_json(PLAN_FILE, payload)
    print(json.dumps({'plan': str(PLAN_FILE), 'total': len(tasks), 'byType': counts}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
