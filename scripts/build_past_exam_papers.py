"""Build shared past-exam paper templates from the imported real question bank."""
from __future__ import annotations
import argparse, json, sys, sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bank', default=str(ROOT / '.tmp/real-408/bank-past.json'))
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp/delivery/db'))
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    bank = json.loads(Path(options.bank).read_text(encoding='utf-8'))['questions']
    by_year = {}
    for q in bank:
        by_year.setdefault(int(q['sourceRef']['year']), []).append(q)
    db = sqlite3.connect(str(Path(options.data_dir) / 'workspace.sqlite'))
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=MEMORY')
    db.execute('PRAGMA temp_store=MEMORY')
    summary = []
    with db:
        for year, questions in sorted(by_year.items()):
            questions = sorted(questions, key=lambda q: int(q['sourceRef']['number']))
            if len(questions) != 47:
                summary.append({'year': year, 'skipped': 'question-count-%d' % len(questions)})
                continue
            score = round(sum(float(q['score']) for q in questions), 1)
            if abs(score - 150.0) > 1e-6:
                summary.append({'year': year, 'skipped': 'score-%s' % score})
                continue
            template_id = 'past-paper-%d' % year
            rows = []
            for position, q in enumerate(questions, 1):
                r = db.execute('SELECT current_version,type,prompt,options_json,parts_json,answer_json,subject FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.id=?', (q['id'],)).fetchone()
                if r is None:
                    raise SystemExit('missing imported question %s' % q['id'])
                rows.append((position, q, r))
            ref = {'pastExam': True, 'year': year, 'title': '%d 年 408 计算机学科专业基础真题' % year,
                   'questionCount': 47, 'totalScore': score, 'durationMinutes': 180,
                   'license': 'local_reference', 'source': 'DzmingLi/408-official-resources + gtqbhksl/22408',
                   'officialCrossCheck': 'DzmingLi/408-official-resources', 'localOnly': True}
            created = __import__('datetime').datetime.now().isoformat(timespec='seconds') + 'Z'
            if options.apply:
                db.execute('DELETE FROM paper_questions WHERE paper_id=?', (template_id,))
                db.execute('DELETE FROM paper_answers WHERE paper_id=?', (template_id,))
              # rebuild parent row in place
                import hashlib
                snapshot = hashlib.sha256(json.dumps([[q['id'], r['current_version']] for _, q, r in rows], ensure_ascii=False).encode()).hexdigest()
                db.execute('INSERT OR REPLACE INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                           'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (template_id, 'past-408', 'past_exam', year, 'past-exam-template', 'ready', float(score), 180, snapshot,
                            json.dumps(ref, ensure_ascii=False), created, created, 1))
                for position, q, r in rows:
                    body = {'id': q['id'], 'type': r['type'], 'prompt': r['prompt'], 'subject': r['subject'],
                            'points': float(q['score']), 'slot': position, 'blueprintVersion': 1}
                    if r['options_json']:
                        body['options'] = json.loads(r['options_json'])
                    if r['parts_json']:
                        body['parts'] = json.loads(r['parts_json'])
                    db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                               (template_id, position, q['id'], r['current_version'], float(q['score']), json.dumps(body, ensure_ascii=False)))
                    db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                               (template_id, q['id'], r['answer_json'], r['parts_json']))
            summary.append({'year': year, 'templateId': template_id, 'questions': len(rows), 'score': score})
    print(json.dumps({'applied': bool(options.apply), 'papers': summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
