# -*- coding: utf-8 -*-
"""机器学习候选题本地预检（不调用任何付费 API）。

对 .tmp/r4-ml/gen/<node>.json 中的全部候选题执行与 qa-v2.0 一致的结构检查
（backend.xueya.question_audit.structural_check / deterministic_check /
content_hash），并做 id 唯一性、题干重复、近重复、逐叶题量与题型覆盖统计。
不写 approved、不发布；真正的审核仍必须由 scripts.audit_questions_v2 真实 API 执行。

用法：
  python -m scripts.r4.ml_precheck
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.question_audit import content_hash, deterministic_check, structural_check  # noqa: E402
from scripts.r4.ml_generate import GEN, load  # noqa: E402

OUT = ROOT / '.tmp' / 'r4-ml' / 'local-precheck.json'


def bigrams(text):
    text = re.sub(r'[\s，。、；：（）()0-9A-Za-z]', '', text)
    return {text[index:index + 2] for index in range(max(1, len(text) - 1))}


def main():
    outline, content, plan, nodes, chapters = load()
    questions = []
    node_stats = {}
    for node_id in plan:
        path = GEN / (node_id + '.json')
        payload = json.loads(path.read_text(encoding='utf-8'))
        if not payload.get('ok'):
            node_stats[node_id] = {'error': 'not-generated'}
            continue
        types = []
        for question in payload['questions']:
            structural = structural_check(question)
            deterministic = deterministic_check(question)
            item = {'id': question['id'], 'nodeId': node_id, 'type': question['type'],
                    'origin': question.get('origin', 'unspecified'),
                    'structural': structural.as_dict(), 'deterministicStatus': deterministic.get('status'),
                    'contentHash': content_hash(question)}
            questions.append(item)
            types.append(question['type'])
        node_stats[node_id] = {'chapter': nodes[node_id]['chapterId'], 'title': nodes[node_id]['title'],
                               'questions': len(types), 'types': types,
                               'distinctTypes': len(set(types))}
    failures = [item for item in questions if not item['structural']['ok']]
    ids = [item['id'] for item in questions]
    duplicate_ids = sorted({qid for qid in ids if ids.count(qid) > 1})
    patterns = {}
    for question in questions:
        patterns.setdefault(question['nodeId'], []).append(question['id'])
    # 题干近重复（同大语言场景下按字符 bigram Jaccard）
    raw_questions = {}
    for node_id in plan:
        path = GEN / (node_id + '.json')
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('ok'):
            for question in payload['questions']:
                raw_questions[question['id']] = question
    grams = [(qid, bigrams(question['prompt'])) for qid, question in raw_questions.items()]
    similar = []
    for i in range(len(grams)):
        for j in range(i + 1, len(grams)):
            left, right = grams[i][1], grams[j][1]
            if not left or not right:
                continue
            score = len(left & right) / len(left | right)
            if score >= 0.85:
                similar.append({'a': grams[i][0], 'b': grams[j][0], 'similarity': round(score, 3)})
    # ---- 答案/解析一致性（离线启发式，不替代 API 审核）----
    letter_index = lambda char: 'ABCDEF'.index(char)
    answer_issues = []
    raw_list = list(raw_questions.values())
    for question in raw_list:
        explanation = unicodedata.normalize('NFKC', str(question.get('explanation') or ''))
        if question.get('type') == 'single':
            final_claims = []
            for pattern in (r'故选\s*([A-D])', r'答案(?:是|为|：|:)\s*([A-D])',
                            r'正确选项(?:是|为|：|:)\s*([A-D])', r'应选\s*([A-D])'):
                final_claims.extend(letter_index(match.group(1)) for match in re.finditer(pattern, explanation))
            if final_claims and final_claims[-1] != question.get('answer'):
                answer_issues.append({'id': question['id'], 'kind': 'single-final-claim-mismatch',
                                      'answer': question.get('answer'), 'finalClaims': final_claims})
            for match in re.finditer(r'([A-D])\s*(?:项|选项)?\s*(?:是)?正确的?', explanation):
                if letter_index(match.group(1)) != question.get('answer'):
                    answer_issues.append({'id': question['id'], 'kind': 'single-distractor-claimed-correct',
                                          'answer': question.get('answer'), 'letter': match.group(1)})
        if question.get('type') == 'multiple':
            claims = []
            for match in re.finditer(r'(?:故选|答案(?:是|为|：|:)?|正确答案(?:是|为|：|:)?|应选)\s*([A-D](?:\s*[、,，和]?\s*[A-D])*)', explanation):
                letters = sorted({letter_index(char) for char in unicodedata.normalize('NFKC', match.group(1)) if char in 'ABCD'})
                if letters:
                    claims.append(letters)
            if claims and claims[-1] != sorted(question.get('answer') or []):
                answer_issues.append({'id': question['id'], 'kind': 'multiple-final-claim-mismatch',
                                      'answer': question.get('answer'), 'claims': claims[-1]})
            for match in re.finditer(r'([A-D])\s*(?:项|选项)?\s*(?:是)?正确的?', explanation):
                if letter_index(match.group(1)) not in (question.get('answer') or []):
                    answer_issues.append({'id': question['id'], 'kind': 'multiple-distractor-claimed-correct',
                                          'answer': question.get('answer'), 'letter': match.group(1)})
        if question.get('type') == 'fill':
            blanks = len(re.findall('____', question.get('prompt') or ''))
            if blanks != 1:
                answer_issues.append({'id': question['id'], 'kind': 'fill-blank-count', 'blanks': blanks})
    # ---- 结构与来源登记校验 ----
    outline_sources = {item['id'] for item in outline.get('sources') or []}
    structure_issues = []
    seen_titles = {}
    for chapter in outline['chapters']:
        for node in chapter['nodes']:
            key = (chapter['id'], node['title'])
            if key in seen_titles:
                structure_issues.append({'kind': 'duplicate-node-title', 'chapter': chapter['id'], 'title': node['title']})
            seen_titles[key] = node['id']
            missing_refs = [ref for ref in node.get('sourceRefs') or [] if ref not in outline_sources]
            if missing_refs:
                structure_issues.append({'kind': 'source-ref-not-registered', 'node': node['id'], 'refs': missing_refs})
        for prerequisite in chapter.get('prerequisites') or []:
            if prerequisite not in {item['id'] for item in outline['chapters']}:
                structure_issues.append({'kind': 'chapter-prerequisite-unknown', 'chapter': chapter['id'], 'ref': prerequisite})
    type_counts = {}
    origin_counts = {}
    for item in questions:
        type_counts[item['type']] = type_counts.get(item['type'], 0) + 1
        origin_counts[item['origin']] = origin_counts.get(item['origin'], 0) + 1
    under3 = {node_id: stat for node_id, stat in node_stats.items()
              if stat.get('questions', 0) < 3}
    single_type = {node_id: stat for node_id, stat in node_stats.items()
                   if stat.get('distinctTypes', 0) < 2}
    report = {
        'totalQuestions': len(questions),
        'byType': type_counts,
        'byOrigin': origin_counts,
        'leaves': len(node_stats),
        'leafQuestionCounts': {node_id: stat.get('questions') for node_id, stat in node_stats.items()},
        'nodesUnder3': under3,
        'nodesWithSingleType': single_type,
        'structuralFailures': failures,
        'duplicateIds': duplicate_ids,
        'similarPromptPairs': similar,
        'deterministicStatus': {item['id']: item['deterministicStatus'] for item in questions
                                if item['deterministicStatus'] != 'not_applicable'},
        'answerConsistencyIssues': answer_issues,
        'structureIssues': structure_issues,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'totalQuestions': report['totalQuestions'], 'byType': type_counts,
                      'byOrigin': origin_counts, 'leaves': report['leaves'],
                      'nodesUnder3': list(under3), 'nodesWithSingleType': list(single_type),
                      'structuralFailures': len(failures), 'duplicateIds': duplicate_ids,
                      'similarPromptPairs': len(similar),
                      'deterministicNotApplicable': len(questions) - len(report['deterministicStatus']),
                      'answerConsistencyIssues': len(answer_issues), 'structureIssues': len(structure_issues)},
                     ensure_ascii=False, indent=1))
    print('report:', OUT)
    return 0 if not failures and not duplicate_ids and not under3 and not answer_issues and not structure_issues else 1


if __name__ == '__main__':
    raise SystemExit(main())
