"""Faster fallback builder for the remaining core courses.

Content is still generated per chapter; questions are requested in two grouped
batches (3 nodes each) instead of six per-node calls, then independently solved and
approved with the same gate. Already-completed chapters are skipped, so this can
resume the slower generator's work without discarding its approved questions.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import scripts.generate_course_content as gen
import scripts.generate_core_courses as core

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'


def grouped_questions(chapter_id, title, nodes):
    system = ('你是严谨的 408 ' + gen.COURSE_SUBJECT + ' 命题专家。只围绕给定知识点出原创题，'
              '不得改用其他章节内容；每题条件完整、答案唯一、可独立验算；只输出 JSON。')
    basis = '；'.join(node['id'] + ' ' + node['title'] + '：' + node.get('summary', '') for node in nodes)
    user = ('章节：' + title + '。知识点：' + basis + '。请为每个知识点生成 4 道原创题（3 道 single、1 道 multiple）。'
            '输出 JSON：{"groups":[{"nodeId":"' + nodes[0]['id'] + '","questions":[{"type":"single",'
            '"prompt":"...","options":["...","...","...","..."],"answer":0,"explanation":"..."}, ...]}]}。'
            'single 的 options 恰好 4 项且 answer 为 0-3 索引；multiple 的 options 4-6 项、answer 为 2-3 个升序索引；'
            '不同知识点不要重复题干；不要输出 id。')
    record = gen.call('fast:' + chapter_id + ':' + nodes[0]['id'], [
        {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
        model=gen.DEFAULT_MODEL, max_tokens=8192, temperature=0.15, thinking={'type': 'disabled'}, timeout=120)
    value = gen.parse_json(record['content'])
    groups = value.get('groups') if isinstance(value, dict) else None
    if not isinstance(groups, list):
        return []
    allowed = {node['id'] for node in nodes}
    output = []
    for group in groups:
        if not isinstance(group, dict) or group.get('nodeId') not in allowed:
            continue
        node_id = group['nodeId']
        for item in (group.get('questions') or [])[:4]:
            if isinstance(item, dict):
                item = dict(item)
                item['nodeIds'] = [node_id]
                output.append((node_id, item))
    return output


def build_fast(chapter_id, title, node_titles):
    nodes_data = gen.generate_chapter_nodes(chapter_id, title, node_titles)
    nodes = nodes_data['nodes']
    per_node = {node['id']: [] for node in nodes}
    rejected = []
    drafts = []
    counter = {node['id']: 1 for node in nodes}
    for start in (0, 3):
        subset = nodes[start:start + 3]
        if not subset:
            continue
        for node_id, item in grouped_questions(chapter_id, title, subset):
            item['id'] = node_id + '-q' + str(counter[node_id])
            counter[node_id] += 1
            drafts.append(item)
    if drafts:
        primary = gen.verify_batch(chapter_id, drafts, 'fast0')
        answers = gen._answer_map(primary)
        uncertain = set(primary.get('uncertain') or [])
        approved, bad, pending = gen.evaluate_answers(drafts, answers, uncertain)
        if pending:
            tie = gen.verify_tie(chapter_id, pending, 'fast0')
            approved2, bad2, still = gen.evaluate_answers(pending, gen._answer_map(tie), set(tie.get('uncertain') or []))
            approved.extend(approved2); bad.extend(bad2); pending = still
        for item in approved:
            node_id = item['nodeIds'][0]
            if len(per_node[node_id]) < 3:
                per_node[node_id].append({**item, 'sourceType': 'ai_original', 'licenseStatus': 'original',
                                          'review': {'status': 'approved', 'method': 'independent-solve-v1',
                                                     'verifierModel': gen.STRONG_MODEL}})
        rejected.extend(bad)
        rejected.extend({'id': item.get('id'), 'reason': ['unresolved']} for item in pending)
    # Fill remaining coverage with the audited per-node path.
    for round_index in range(3, 6):
        todo = [node for node in nodes if len(per_node[node['id']]) < 3]
        if not todo:
            break
        extras = []
        for node in todo:
            raw = gen.generate_node_questions(chapter_id, node, round_index)['questions']
            raw = [item for item in raw if isinstance(item, dict)]
            assigned = gen.assign_ids(raw, node, counter[node['id']])
            counter[node['id']] += len(assigned)
            extras.extend(assigned)
        if not extras:
            continue
        primary = gen.verify_batch(chapter_id, extras, 'fast-fill' + str(round_index))
        approved, bad, pending = gen.evaluate_answers(extras, gen._answer_map(primary), set(primary.get('uncertain') or []))
        if pending:
            tie = gen.verify_tie(chapter_id, pending, 'fast-fill' + str(round_index))
            approved2, bad2, still = gen.evaluate_answers(pending, gen._answer_map(tie), set(tie.get('uncertain') or []))
            approved.extend(approved2); bad.extend(bad2); pending = still
        for item in approved:
            node_id = item['nodeIds'][0]
            if len(per_node[node_id]) < 3:
                per_node[node_id].append({**item, 'sourceType': 'ai_original', 'licenseStatus': 'original',
                                          'review': {'status': 'approved', 'method': 'independent-solve-v1',
                                                     'verifierModel': gen.STRONG_MODEL}})
        rejected.extend(bad)
    questions = [item for node in nodes for item in per_node[node['id']][:3]]
    chapter = {'id': chapter_id, 'title': title, 'summary': nodes_data.get('chapterSummary', ''),
               'nodes': nodes, 'questions': questions, 'rejectedQuestions': rejected,
               'coverage': {node['id']: len(per_node[node['id']]) for node in nodes}}
    (gen.chapter_dir(chapter_id) / 'chapter.result.json').write_text(json.dumps(chapter, ensure_ascii=False, indent=2), encoding='utf-8')
    return chapter


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', default='', choices=['', 'co', 'os', 'cn'])
    parser.add_argument('--chapters', type=int, default=0)
    options = parser.parse_args(argv)
    codes = [options.course] if options.course else ['co', 'os', 'cn']
    for code in codes:
        core.configure(code)
        chapters = gen.CHAPTERS[:options.chapters] if options.chapters else gen.CHAPTERS
        for chapter_id, title, nodes in chapters:
            result_path = gen.chapter_dir(chapter_id) / 'chapter.result.json'
            if result_path.exists():
                existing = json.loads(result_path.read_text(encoding='utf-8'))
                if all(count >= 3 for count in (existing.get('coverage') or {}).values()):
                    print(json.dumps({'chapter': chapter_id, 'skipped': True}, ensure_ascii=False), flush=True)
                    continue
            chapter = build_fast(chapter_id, title, nodes)
            print(json.dumps({'chapter': chapter['id'], 'approved': len(chapter['questions']),
                              'coverage': chapter.get('coverage')}, ensure_ascii=False), flush=True)
        output = OUT / (core.COURSES[code]['id'].replace('course-', '') + '.json')
        payload = gen.merge(output)
        print(json.dumps({'course': payload['course']['id'], 'chapters': len(payload['chapters']),
                          'questions': len(payload['questions']), 'file': str(output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
