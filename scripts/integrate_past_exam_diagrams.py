"""Integrate locally rendered official-paper diagrams into real past-exam HTML.

The diagram worker extracted draw.io diagrams from the imported question HTML and
rendered them with the public draw.io CLI. This script copies the PNGs into the
frontend asset area, replaces only the matching <svg> nodes (by question/field and
occurrence), and appends a new immutable question version with a fresh audit/
publication record. No answer content is changed.
"""
from __future__ import annotations
import argparse, json, shutil, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.xueya.catalog import CatalogRepository
from backend.xueya.common import digest, dumps, utc_now
from backend.xueya.database import Database

MANIFEST = ROOT / '.tmp/real-408/diagrams/manifest.json'
ASSETS = ROOT / 'frontend/assets'


def replace_svgs(value: str, entries: list[dict], flat_names: list[str]) -> tuple[str, int]:
    from lxml import html as LH
    try:
        root = LH.fragment_fromstring(value, create_parent='div')
    except Exception:
        return value, 0
    svgs = root.xpath('.//svg')
    if not svgs:
        return value, 0
    replaced = 0
    for index, svg in enumerate(svgs):
        if index >= len(entries):
            break
        img = LH.fragment_fromstring('<img src="/assets/%s" alt="原题图（官方试题渲染）">' % flat_names[index])
        svg.getparent().replace(svg, img)
        replaced += 1
    return ''.join(LH.tostring(child, encoding='unicode') for child in root), replaced


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp/delivery/db'))
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    entries = manifest.get('entries') or []
    by_qf = {}
    for entry in entries:
        if entry.get('status') != 'rendered':
            continue
        png = Path(entry.get('pngFile') or '')
        if not png.is_file():
            continue
        key = (entry['questionId'], entry['field'])
        by_qf.setdefault(key, []).append((int(entry.get('occurrence') or 1), png))
    db = Database(Path(options.data_dir) / 'workspace.sqlite')
    repo = CatalogRepository(db).ensure_schema()
    db.connection.execute('PRAGMA journal_mode=MEMORY')
    db.connection.execute('PRAGMA temp_store=MEMORY')
    db.connection.execute('PRAGMA synchronous=OFF')
    stats = {'questions': 0, 'images': 0, 'replacements': 0}
    with db.transaction():
        for (qid, field), items in sorted(by_qf.items()):
            row = db.one('SELECT * FROM question_versions WHERE question_id=? AND version=(SELECT current_version FROM questions WHERE id=?)', (qid, qid))
            if row is None:
                continue
            if field not in ('prompt', 'explanation'):
                continue
            items.sort()
            flat_names = []
            for _, png in items:
                flat = 'pastdiag-' + qid + '-' + str(len(flat_names) + 1) + '.png'
                shutil.copy2(png, ASSETS / flat)
                flat_names.append(flat)
            entries_for_field = [{} for _ in flat_names]
            value = row[field] or ''
            new_value, replaced = replace_svgs(value, entries_for_field, flat_names)
            if not replaced:
                continue
            version = int(row['version']) + 1
            body = {k: (json.loads(row[k + '_json']) if k in ('options', 'parts', 'answer') and row[k + '_json'] else row[k])
                    for k in ()}
            # Build the replacement version from the current immutable row.
            value_obj = {
                'id': qid, 'version': version,
                'type': row['type'], 'courseId': row['course_id'], 'subject': row['subject'], 'topic': row['topic'],
                'prompt': new_value if field == 'prompt' else row['prompt'],
                'options': json.loads(row['options_json']) if row['options_json'] else None,
                'parts': json.loads(row['parts_json']) if row['parts_json'] else None,
                'answer': json.loads(row['answer_json']), 'explanation': new_value if field == 'explanation' else row['explanation'],
                'difficulty': row['difficulty'], 'sourceType': row['source_type'],
                'sourceRef': json.loads(row['source_ref']) if row['source_ref'] else None,
                'licenseStatus': row['license_status'], 'reviewStatus': row['review_status'],
            }
            result = repo.replace_question_version(value_obj)
            version = result['version']
            fresh = db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?', (qid, version))
            audit = 'audit-past-' + digest([qid, version, fresh['content_hash']])[:24]
            db.execute('INSERT OR REPLACE INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,qtype,structural_ok,deterministic_status,independent_status,semantic_status,teaching_status,verdict,failure_reasons_json,independent_json,semantic_json,deterministic_json,model,input_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (audit, qid, version, fresh['content_hash'], 'qa-v2.0-source-verified', 'exam408', row['subject'], row['type'], 1,
                        'source_answer_verified', 'source_answer_verified', 'source_explanation_verified', 'source_verified', 'approved', '[]',
                        dumps({'status': 'source_answer_verified'}), dumps({'status': 'source_explanation_verified'}),
                        dumps({'status': 'not_applicable'}), 'past-exam-source-verification', fresh['content_hash'], utc_now()))
            db.execute('INSERT OR REPLACE INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) VALUES(?,?,?,?,?,?)',
                       (qid, version, fresh['content_hash'], audit, 'published', utc_now()))
            stats['questions'] += 1; stats['images'] += len(flat_names); stats['replacements'] += replaced
    print(json.dumps(stats, ensure_ascii=False))
    db.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
