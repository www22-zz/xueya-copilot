"""Import authored course content JSON into the opt-in catalog (test/dev data dir).

Dry-run by default; --apply commits. Refuses to publish a course whose leaf node has
fewer than three approved questions. Never runs on the production data dir unless an
operator explicitly points --data-dir at an approved copy.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.xueya.catalog import CATALOG_VERSION, CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import AppError, digest, dumps, require, utc_now
from backend.xueya.database import Database


class _Rollback(Exception):
    pass


def _node_ref(node):
    return dumps({'sourceRefs': node.get('sourceRefs') or [], 'chapter': node.get('chapterId')})


def import_course(db, payload, *, dry_run=True, replace=False):
    course = payload['course']
    chapters = payload.get('chapters') or []
    sources = payload.get('sources') or []
    questions = payload.get('questions') or []
    repo = CatalogRepository(db).ensure_schema()
    report = {'course': course['id'], 'chapters': 0, 'nodes': 0, 'questions': 0, 'sources': 0,
              'relations': 0, 'reviews': 0, 'coverageGaps': [], 'dryRun': dry_run}
    leaf_nodes = {}
    try:
        with db.transaction():
            if replace and db.one('SELECT id FROM course_catalog WHERE id=?', (course['id'],)):
                old_questions = [row['id'] for row in db.all('SELECT q.id FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE v.course_id=?', (course['id'],))]
                if old_questions:
                    marks = ','.join('?' for _ in old_questions)
                    db.execute('DELETE FROM question_knowledge WHERE question_id IN (' + marks + ')', tuple(old_questions))
                    db.execute('DELETE FROM question_reviews WHERE question_id IN (' + marks + ')', tuple(old_questions))
                    db.execute('DELETE FROM attempts WHERE question_id IN (' + marks + ')', tuple(old_questions))
                    db.execute('DELETE FROM question_versions WHERE question_id IN (' + marks + ')', tuple(old_questions))
                    db.execute('DELETE FROM questions WHERE id IN (' + marks + ')', tuple(old_questions))
                db.execute('DELETE FROM knowledge_relations WHERE from_node IN (SELECT id FROM knowledge_nodes WHERE course_id=?) OR to_node IN (SELECT id FROM knowledge_nodes WHERE course_id=?)', (course['id'], course['id']))
                db.execute('DELETE FROM knowledge_nodes WHERE course_id=?', (course['id'],))
                db.execute('DELETE FROM course_catalog WHERE id=?', (course['id'],))
            result = repo.add_course({'id': course['id'], 'ownerId': None, 'kind': course.get('kind', 'platform_course'),
                                      'name': course['name'], 'category': course.get('category', ''),
                                      'description': course.get('description', ''), 'cover': course.get('cover'),
                                      'visibility': 'public', 'status': 'published',
                                      'sourceRef': dumps({'license': 'original', 'generator': payload.get('generatedBy')})})
            report['courseCreated'] = bool(result['created'])
            for source in sources:
                source_id = source['id']
                repo.add_source({'id': source_id, 'ownerId': None, 'title': source['title'], 'url': source.get('url'),
                                 'publisher': source.get('publisher', ''), 'version': source.get('version', ''),
                                 'licenseStatus': source.get('licenseStatus', 'index_only'),
                                 'scope': source.get('scope', 'metadata'), 'note': source.get('note', '')})
                report['sources'] += 1
            for chapter_index, chapter in enumerate(chapters):
                chapter_id = chapter['id']
                repo.add_node({'id': chapter_id, 'courseId': course['id'], 'parentId': None, 'ownerId': None,
                               'sort': chapter_index, 'title': chapter['title'], 'level': 0,
                               'summary': chapter.get('summary', '')[:800], 'status': 'published',
                               'visibility': 'public', 'sourceRef': _node_ref({'sourceRefs': [], 'chapterId': chapter_id})})
                report['chapters'] += 1
                previous = None
                for node_index, node in enumerate(chapter.get('nodes') or []):
                    node_id = node['id']
                    repo.add_node({'id': node_id, 'courseId': course['id'], 'parentId': chapter_id, 'ownerId': None,
                                   'sort': node_index, 'title': node['title'], 'level': 1,
                                   'summary': node.get('summary', ''), 'contentL1': node.get('contentL1', ''),
                                   'contentL2': node.get('contentL2', '') + chr(10) + chr(10) + '例子：' + node.get('example', ''),
                                   'goals': node.get('goals') or [], 'status': 'published', 'visibility': 'public',
                                   'sourceRef': _node_ref({**node, 'chapterId': chapter_id})})
                    report['nodes'] += 1
                    leaf_nodes[node_id] = 0
                    for source_id in node.get('sourceRefs') or []:
                        repo.add_resource({'id': 'res-' + digest([node_id, source_id])[:40], 'courseId': course['id'],
                                           'nodeId': node_id, 'sourceId': source_id, 'ownerId': None,
                                           'kind': 'reference', 'permission': 'public'})
                    if previous:
                        db.execute('INSERT OR IGNORE INTO knowledge_relations(id,from_node,to_node,type,source_id,status,created_at) VALUES(?,?,?,?,?,?,?)',
                                   ('rel-' + digest([previous, node_id])[:40], previous, node_id, 'prerequisite',
                                    'course-outline', 'confirmed', utc_now()))
                        report['relations'] += 1
                    previous = node_id
            for item in questions:
                node_ids = item.get('nodeIds') or []
                if not node_ids:
                    report['coverageGaps'].append({'id': item.get('id'), 'reason': 'no-node'})
                    continue
                if item.get('review', {}).get('status') != 'approved':
                    report['coverageGaps'].append({'id': item.get('id'), 'reason': 'not-approved'})
                    continue
                value = {'id': item['id'], 'type': item['type'], 'prompt': item['prompt'],
                         'options': item.get('options'), 'parts': item.get('parts'),
                         'answer': item.get('answer'), 'explanation': item.get('explanation', ''),
                         'difficulty': item.get('difficulty', ''), 'subject': course['name'],
                         'topic': node_ids[0], 'courseId': course['id'], 'sourceType': 'ai_original',
                         'sourceRef': dumps({'nodeIds': node_ids, 'review': item.get('review')}),
                         'visibility': 'public_fixed', 'ownerId': None, 'scene': 'course',
                         'reviewStatus': 'approved', 'licenseStatus': 'original',
                         'createdAt': utc_now(),
                         'knowledge': [{'nodeId': node_id, 'role': 'primary'} for node_id in node_ids]}
                try:
                    added = repo.add_question(value)
                except AppError as error:
                    if error.code == 'QUESTION_ID_CONFLICT':
                        report['coverageGaps'].append({'id': item['id'], 'reason': 'id-conflict'})
                        continue
                    raise
                if added['status'] == 'inserted':
                    report['questions'] += 1
                    for node_id in node_ids:
                        leaf_nodes[node_id] = leaf_nodes.get(node_id, 0) + 1
                db.execute('INSERT OR REPLACE INTO question_reviews(id,question_id,question_version,reviewer,method,result,independent_answer,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                           ('review-' + digest([item['id'], str(item.get('review', {}).get('verifiedAt'))])[:40],
                            item['id'], added['version'], str(item.get('review', {}).get('verifierModel', 'unknown')),
                            str(item.get('review', {}).get('method', 'independent-solve-v1')), 'approved',
                            dumps(item.get('review', {}).get('independentAnswer')), dumps(item.get('review')),
                            item.get('review', {}).get('verifiedAt') or utc_now()))
                report['reviews'] += 1
            for node_id, count in leaf_nodes.items():
                if count < 3:
                    report['coverageGaps'].append({'nodeId': node_id, 'approvedQuestions': count})
            require(not report['coverageGaps'], 'COURSE_COVERAGE_GAP')
            db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                       ('content:import:' + course['id'], dumps({'at': utc_now(), 'questions': report['questions'],
                                                                  'nodes': report['nodes'], 'version': CATALOG_VERSION})))
            if dry_run:
                raise _Rollback()
    except _Rollback:
        report['dryRun'] = True
        return report
    report['dryRun'] = False
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course-file', required=True)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--replace', action='store_true')
    parser.add_argument('--migrate', action='store_true')
    options = parser.parse_args(argv)
    data_dir = Path(options.data_dir)
    database = Database(data_dir / 'workspace.sqlite')
    try:
        if not schema_ready(database):
            require(options.migrate, 'CATALOG_SCHEMA_NOT_APPLIED')
            print(json.dumps(apply_schema(database)))
        payload = json.loads(Path(options.course_file).read_text(encoding='utf-8'))
        result = import_course(database, payload, dry_run=not options.apply, replace=options.replace)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
