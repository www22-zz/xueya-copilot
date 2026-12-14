"""One-time, idempotent import of the five verified AI papers as shared templates.

Reads the isolated pregen database read-only, validates each paper (47 questions, 150
points, 40 single + 7 short, ready), and writes sanitised ai-template rows to the
delivery database. Source owner accounts, answers of other users, results and request
logs are never copied into the template metadata. Clone-on-start keeps owner isolation.
"""
from __future__ import annotations
import argparse, json, sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / '.tmp/r5-pregenerated/db/workspace.sqlite'
TARGET = ROOT / '.tmp/delivery/db/workspace.sqlite'
TITLES = {
    '596acba': '408 AI 原创模拟卷 · 数据结构强化',
    '1ec461fa': '408 AI 原创模拟卷 · 组成原理强化',
    '28d4e071': '408 AI 原创模拟卷 · 操作系统强化',
    'cc8aa06b': '408 AI 原创模拟卷 · 计算机网络强化',
    'a34abbaa': '408 AI 原创模拟卷 · 综合冲刺',
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    src = sqlite3.connect('file:' + str(SOURCE) + '?mode=ro', uri=True)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(TARGET)
    dst.row_factory = sqlite3.Row
    rows = src.execute("SELECT * FROM papers WHERE mode='ai_original' AND status='ready' AND owner_id!=? ORDER BY created_at", ('ai-template',)).fetchall()
    selected = []
    for row in rows:
        for prefix, title in TITLES.items():
            if prefix in row['id']:
                selected.append((row, title, prefix))
                break
    if len(selected) != 5:
        raise SystemExit('expected 5 ready source papers, found %s: %s' % (len(selected), [x[0]['id'] for x in selected]))
    report = []
    with dst:
        for index, (paper, title, prefix) in enumerate(selected, 1):
            questions = src.execute('SELECT * FROM paper_questions WHERE paper_id=? ORDER BY position', (paper['id'],)).fetchall()
            answers = src.execute('SELECT * FROM paper_answers WHERE paper_id=?', (paper['id'],)).fetchall()
            types = []
            for q in questions:
                body = json.loads(q['body_snapshot'] or '{}')
                types.append(body.get('type'))
            if len(questions) != 47 or len(answers) != 47:
                raise SystemExit('paper %s has %d questions / %d answers' % (paper['id'], len(questions), len(answers)))
            if abs(float(paper['total_score']) - 150) > 1e-6 or types.count('single') != 40 or types.count('short') != 7:
                raise SystemExit('paper %s fails spec: %s' % (paper['id'], {t: types.count(t) for t in set(types)}))
            template_id = 'featured-408-ai-%02d' % index
            source_ref = json.loads(paper['source_ref'] or '{}')
            metadata = {
                'featured': True, 'title': title, 'sourcePaperId': paper['id'],
                'sourceRequestId': source_ref.get('requestId') or '', 'questionCount': 47,
                'totalScore': 150, 'durationMinutes': 180, 'blueprintVersion': 2,
                'blueprintId': paper['blueprint_id'], 'auditVersion': 'qa-v2.0',
                'sharing': 'platform-template', 'sourceAccount': None, 'sourceAnswer': None,
            }
            stamp = paper['created_at']
            if options.apply:
                dst.execute('INSERT OR REPLACE INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,started_at,deadline,submitted_at,revision,result_json) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (template_id, paper['blueprint_id'], 'ai_original', None, 'ai-template', 'ready',
                             float(paper['total_score']), int(paper['duration_minutes']), paper['snapshot_hash'],
                             json.dumps(metadata, ensure_ascii=False), stamp, stamp, None, None, None, 1, None))
                dst.execute('DELETE FROM paper_questions WHERE paper_id=?', (template_id,))
                dst.execute('DELETE FROM paper_answers WHERE paper_id=?', (template_id,))
                for q in questions:
                    dst.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (template_id, q['position'], q['question_id'], q['question_version'], q['points'], q['body_snapshot']))
                for a in answers:
                    dst.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (template_id, a['question_id'], a['answer_json'], a['rubric_json']))
            report.append({'templateId': template_id, 'sourcePaperId': paper['id'], 'title': title,
                           'questions': len(questions), 'answers': len(answers), 'types': {t: types.count(t) for t in set(types)}})
    if not options.apply:
        print(json.dumps({'dryRun': True, 'templates': report}, ensure_ascii=False, indent=2)); return 0
    dst.execute("UPDATE papers SET updated_at=? WHERE owner_id='ai-template' AND id LIKE 'featured-408-ai-%'", (__import__('datetime').datetime.now().isoformat(timespec='seconds'),))
    print(json.dumps({'applied': True, 'templates': report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
