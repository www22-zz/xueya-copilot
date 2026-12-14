"""AI-assisted reference scoring for a submitted catalog comprehensive paper.

This is an offline/real-API scoring proof: it grades submitted short-answer parts
against the paper's stored rubric, clamps scores to part points, updates the paper
report and records the model/token evidence. It never invents official scores; the
report labels the result ai-assisted-reference.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from scripts.ai_content_client import STRONG_MODEL, call, parse_json
from backend.xueya.catalog import CatalogRepository
from backend.xueya.common import dumps, utc_now
from backend.xueya.database import Database

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp' / 'delivery' / 'db'))
    parser.add_argument('--paper-id', default='')
    parser.add_argument('--out', default=str(ROOT / 'docs' / 'redesign' / '03_验收与记录' / '阶段02_09_证据' / 'AI主观题评分验收.json'))
    options = parser.parse_args(argv)
    db = Database(Path(options.data_dir) / 'workspace.sqlite')
    try:
        CatalogRepository(db).ensure_schema()
        if options.paper_id:
            paper = db.one('SELECT * FROM papers WHERE id=?', (options.paper_id,))
        else:
            paper = db.one("SELECT * FROM papers WHERE status='submitted' AND mode='ai_original' ORDER BY submitted_at DESC LIMIT 1")
        if not paper:
            raise SystemExit('NO_SUBMITTED_AI_PAPER')
        rows = db.all('SELECT pq.position,pq.question_id,pq.points,pq.body_snapshot,pa.answer_json,pa.rubric_json '
                      'FROM paper_questions pq JOIN paper_answers pa ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                      'WHERE pq.paper_id=? ORDER BY pq.position', (paper['id'],))
        responses = {row['question_id']: json.loads(row['answer_json']) for row in db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper['id'],))}
        result = json.loads(paper['result_json']) if paper['result_json'] else {'questions': []}
        score_by_id = {item['questionId']: item for item in result.get('questions') or []}
        calls = []
        for row in rows:
            body = json.loads(row['body_snapshot'])
            if body.get('type') != 'short':
                continue
            rubric = json.loads(row['rubric_json']) if row['rubric_json'] else []
            answer = responses.get(row['question_id'])
            if answer is None:
                answer = {}
            payload = {'question': body.get('prompt'), 'parts': rubric, 'studentAnswer': answer}
            messages = [
                {'role': 'system', 'content': '你是严格的 408 阅卷人。依据参考评分点给每个小问打分，不得超出小问分值；只输出 JSON。'},
                {'role': 'user', 'content': '请按评分点评分，输出 {"parts":[{"id":"p1","score":0,"feedback":"..."}],"total":0,"feedback":"..."}。评分点、参考答案与学生作答：' + json.dumps(payload, ensure_ascii=False)}]
            record = call('score:' + paper['id'] + ':' + row['question_id'], messages,
                          model=STRONG_MODEL, max_tokens=4096, temperature=0, thinking={'type': 'disabled'}, timeout=120)
            calls.append(record.get('usage') or {})
            try:
                value = parse_json(record['content'])
            except Exception:
                continue
            part_scores = {str(part.get('id')): part for part in value.get('parts') or [] if isinstance(part, dict)}
            total = 0.0
            details = []
            for part in rubric:
                got = part_scores.get(str(part.get('id')), {})
                raw = got.get('score')
                try:
                    raw = float(raw)
                except (TypeError, ValueError):
                    raw = 0.0
                raw = max(0.0, min(float(part.get('points') or 0), raw))
                total += raw
                details.append({'id': part.get('id'), 'score': raw, 'points': part.get('points'), 'feedback': str(got.get('feedback') or '')[:500]})
            item = score_by_id.get(row['question_id'], {})
            item.update({'score': round(total, 2), 'status': 'ai-assisted-reference', 'aiParts': details,
                         'aiFeedback': str(value.get('feedback') or '')[:800]})
            score_by_id[row['question_id']] = item
        # Recompute total from all question results (objective + AI-assisted short).
        objective = 0.0
        for item in result.get('questions') or []:
            if item.get('type') == 'single' and item.get('score') is not None:
                objective += float(item.get('score') or 0)
        short_total = sum(float(item.get('score') or 0) for item in score_by_id.values() if item.get('type') == 'short')
        result['questions'] = list(score_by_id.values())
        result['score'] = round(objective + short_total, 2)
        result['objectiveScore'] = round(objective, 2)
        result['subjectiveScore'] = round(short_total, 2)
        result['pendingPoints'] = 0.0
        result['scoringMode'] = 'ai-assisted-reference'
        result['aiScoredAt'] = utc_now()
        with db.transaction():
            db.execute('UPDATE papers SET result_json=?,updated_at=? WHERE id=?', (dumps(result), utc_now(), paper['id']))
        evidence = {'paperId': paper['id'], 'model': STRONG_MODEL, 'scoringMode': 'ai-assisted-reference',
                    'totalScore': result['score'], 'objectiveScore': result['objectiveScore'],
                    'subjectiveScore': result['subjectiveScore'], 'calls': calls,
                    'questions': [item for item in result['questions'] if item.get('type') == 'short']}
        Path(options.out).parent.mkdir(parents=True, exist_ok=True)
        Path(options.out).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'paperId': paper['id'], 'score': result['score'], 'subjective': result['subjectiveScore'],
                          'calls': len(calls), 'evidence': str(options.out)}, ensure_ascii=False))
    finally:
        db.close()


if __name__ == '__main__':
    raise SystemExit(main())
