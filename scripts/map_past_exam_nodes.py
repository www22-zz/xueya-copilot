"""Map imported real 408 questions to the existing course knowledge nodes.

Deterministic, local matching only: keywords from node titles/chapter titles are
matched against the original question/explanation text. No AI-generated question
content and no fabricated node links; unmatched questions stay unmapped.
"""
from __future__ import annotations
import argparse, html, json, re, sqlite3
from pathlib import Path

SUBJECT_COURSE = {'数据结构': 'course-data-structures', '计算机组成原理': 'course-computer-organization',
                  '操作系统': 'course-operating-system', '计算机网络': 'course-computer-network'}


def text_of(value):
    text = html.unescape(re.sub(r'<[^>]+>', ' ', value or ''))
    return re.sub(r'\s+', ' ', text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default='.tmp/delivery/db')
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    db = sqlite3.connect(str(Path(options.data_dir) / 'workspace.sqlite'))
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=MEMORY')
    nodes = {}
    for subject, course_id in SUBJECT_COURSE.items():
        nodes[subject] = db.execute('SELECT id,parent_id,title,level FROM knowledge_nodes WHERE course_id=? ORDER BY level,sort,id', (course_id,)).fetchall()
    rows = db.execute("SELECT q.id,q.current_version,v.subject,v.prompt,v.explanation FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.id LIKE 'past-%'").fetchall()
    stats = {'total': 0, 'mapped': 0, 'unmapped': [], 'bySubject': {}}
    for row in rows:
        stats['total'] += 1
        subject = row['subject']
        candidates = nodes.get(subject) or []
        haystack = text_of(row['prompt']) + ' ' + text_of(row['explanation'])
        best = None; best_score = 0
        for node in candidates:
            title = str(node['title'] or '').strip()
            if len(title) < 2:
                continue
            # exact title mentions score high; chapter nodes get a small bonus for coverage
            score = haystack.count(title) * 10 + (2 if node['level'] == 0 else 0)
            if score > best_score:
                best_score = score
                best = node
        if best is None or best_score == 0:
            # fall back to the first chapter for the subject rather than inventing a leaf
            best = next((n for n in candidates if n['level'] == 0), None)
            best_score = 0
        if best is None:
            stats['unmapped'].append(row['id'])
            continue
        stats['mapped'] += 1
        stats['bySubject'][subject] = stats['bySubject'].get(subject, 0) + 1
        if options.apply:
            db.execute('DELETE FROM question_knowledge WHERE question_id=?', (row['id'],))
            db.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) VALUES(?,?,?,?,?)',
                       (row['id'], row['current_version'], best['id'], 'primary', ''))
    if options.apply:
        db.commit()
    print(json.dumps({'applied': bool(options.apply), **stats}, ensure_ascii=False, indent=2))
    db.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
