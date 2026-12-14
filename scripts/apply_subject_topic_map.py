"""Apply deterministic subject/node corrections for the 126 real past-exam shorts."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from backend.xueya.database import Database
from backend.xueya.common import digest, dumps, utc_now

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--map', default=str(ROOT / '.tmp/real-408/subject-topic-map.json'))
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp/delivery/db'))
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    data = json.loads(Path(options.map).read_text(encoding='utf-8'))
    db = Database(Path(options.data_dir) / 'workspace.sqlite')
    db.row_factory = None
    db.connection.execute('PRAGMA journal_mode=MEMORY')
    db.connection.execute('PRAGMA temp_store=MEMORY')
    db.connection.execute('PRAGMA synchronous=OFF')
    changed = 0; linked = 0
    with db.transaction():
        for item in data.get('questions') or []:
            qid = item['id']
            q = db.one('SELECT current_version FROM questions WHERE id=?', (qid,))
            if not q: continue
            version = int(q['current_version'])
            row = db.one('SELECT * FROM question_versions WHERE question_id=? AND version=?', (qid, version))
            if row is None: continue
            subject = item.get('subject') or row['subject']
            body = {'type': row['type'], 'prompt': row['prompt'],
                    'options': json.loads(row['options_json']) if row['options_json'] else None,
                    'parts': json.loads(row['parts_json']) if row['parts_json'] else None,
                    'answer': json.loads(row['answer_json']),
                    'explanation': row['explanation'], 'difficulty': row['difficulty'],
                    'subject': subject, 'topic': row['topic'], 'courseId': row['course_id'],
                    'sourceType': row['source_type'],
                    'sourceRef': json.loads(row['source_ref']) if row['source_ref'] else None,
                    'licenseStatus': row['license_status']}
            h = digest(body)
            if subject != row['subject'] or h != row['content_hash'] or item.get('subjectChanged'):
                db.execute('UPDATE question_versions SET subject=?,content_hash=? WHERE question_id=? AND version=?', (subject, h, qid, version))
                db.execute('UPDATE question_audits SET subject=?,content_hash=? WHERE question_id=? AND question_version=?', (subject, h, qid, version))
                db.execute('UPDATE question_publications SET content_hash=? WHERE question_id=? AND question_version=?', (h, qid, version))
                changed += 1
            node = item.get('nodeId')
            if node:
                db.execute('DELETE FROM question_knowledge WHERE question_id=?', (qid,))
                db.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) VALUES(?,?,?,?,?)', (qid, version, node, 'primary', ''))
                linked += 1
    print(json.dumps({'changed': changed, 'linked': linked}, ensure_ascii=False))
    db.close(); return 0

if __name__ == '__main__': raise SystemExit(main())
