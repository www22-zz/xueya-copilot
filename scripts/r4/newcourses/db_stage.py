# -*- coding: utf-8 -*-
"""合并「API 生成题 + 离线原创题 + 修复题」，本地预检后按章输出 v2 审核候选文件。

不调用任何 API；只写 .tmp/r4-db/ 下的候选文件。缺题/结构不合规会显式报错。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.r4.newcourses.db_common import (CANDIDATE_DIR, COURSE_ID, GENERATED, PLAN_FILE, WORK,
                                             load_json, write_json)
from scripts.r4.newcourses.db_gen_questions import local_problems


def load_offline():
    questions = {}
    for module_name in ('db_offline_questions_a', 'db_offline_questions_b', 'db_offline_questions_c'):
        module = __import__('scripts.r4.newcourses.' + module_name, fromlist=['QUESTIONS'])
        for question in getattr(module, 'QUESTIONS', []):
            questions[question['id']] = question
    return questions


def main():
    plan = load_json(PLAN_FILE)
    generated = load_json(GENERATED) if GENERATED.exists() else {}
    offline = load_offline()
    repairs = load_json(WORK / 'repairs.json') if (WORK / 'repairs.json').exists() else {}
    merged = {}
    merged.update(generated)
    merged.update(offline)
    merged.update(repairs)
    write_json(WORK / 'merged-questions.json', merged)

    plan_ids = [task['qid'] for task in plan['tasks']]
    missing = [qid for qid in plan_ids if qid not in merged]
    extra = [qid for qid in merged if qid not in set(plan_ids)]
    problems = {}
    for qid in plan_ids:
        if qid not in merged:
            continue
        found = local_problems(merged[qid])
        if found:
            problems[qid] = found

    chapters = {}
    for task in plan['tasks']:
        if task['qid'] in merged:
            chapters.setdefault(task['chapterId'], []).append(merged[task['qid']])
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    for path in CANDIDATE_DIR.glob('candidates-*.json'):
        path.unlink()
    written = []
    for chapter_id in sorted(chapters):
        items = sorted(chapters[chapter_id], key=lambda q: q['id'])
        path = CANDIDATE_DIR / ('candidates-' + chapter_id.replace('db-', '') + '.json')
        write_json(path, {'questions': items})
        written.append({'batch': chapter_id, 'questions': len(items), 'file': str(path)})
    write_json(WORK / 'merged-ids.json', sorted(merged.keys()))
    by_type = {}
    for qid in plan_ids:
        if qid in merged:
            by_type[merged[qid]['type']] = by_type.get(merged[qid]['type'], 0) + 1
    summary = {
        'plan': len(plan_ids), 'merged': len([q for q in plan_ids if q in merged]),
        'generated': len(generated), 'offline': len(offline), 'repairs': len(repairs),
        'missing': missing, 'extra': extra, 'localProblems': problems,
        'byType': by_type, 'batches': written,
    }
    write_json(WORK / 'stage-summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if not missing and not problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
