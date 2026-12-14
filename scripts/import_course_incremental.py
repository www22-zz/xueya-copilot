"""Incrementally import expanded course content without deleting catalog history.

import_redesign_content.py --replace rebuilds a whole course, which drops existing
question versions and R1 publications.  R4 growth needs the opposite: keep every
historic version/paper/publication, update course and node content in place, and
append only genuinely new questions.  This script does that and then leaves
publication of the new question versions to apply_question_audit.py (the audit
gate stays authoritative).  --verify-only reports per-leaf published coverage.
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


def _question_value(course, item):
    node_ids = item.get('nodeIds') or []
    return {'id': item['id'], 'type': item['type'], 'prompt': item['prompt'],
            'options': item.get('options'), 'parts': item.get('parts'),
            'answer': item.get('answer'), 'explanation': item.get('explanation', ''),
            'difficulty': item.get('difficulty', ''), 'subject': course['name'],
            'topic': node_ids[0], 'courseId': course['id'], 'sourceType': 'ai_original',
            'sourceRef': dumps({'nodeIds': node_ids, 'review': item.get('review')}),
            'visibility': 'public_fixed', 'ownerId': None, 'scene': 'course',
            'reviewStatus': 'approved', 'licenseStatus': 'original', 'createdAt': utc_now(),
            'knowledge': [{'nodeId': node_id, 'role': 'primary'} for node_id in node_ids]}


def leaf_published_coverage(db, repo, course_id):
    # Course question versions may predate the courseId/topic metadata repair, so the
    # course is resolved through question_knowledge -> knowledge_nodes, not v.course_id.
    rows = db.all('SELECT DISTINCT q.id,q.current_version,v.content_hash,qk.node_id FROM questions q '
                  'JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version '
                  'JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version '
                  'JOIN knowledge_nodes k ON k.id=qk.node_id '
                  "WHERE k.course_id=? AND q.status='active' AND v.review_status='approved'", (course_id,))
    coverage = {}
    for row in rows:
        if not repo.publication_ok(row['id'], row['current_version'], row['content_hash']):
            continue
        coverage[row['node_id']] = coverage.get(row['node_id'], 0) + 1
    nodes = db.all("SELECT id,parent_id,title,level FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL ORDER BY sort,title",
                   (course_id,))
    return {node['id']: {'title': node['title'], 'published': coverage.get(node['id'], 0)} for node in nodes}


def import_incremental(db, payload, *, dry_run=True):
    course = payload['course']
    chapters = payload.get('chapters') or []
    questions = payload.get('questions') or []
    repo = CatalogRepository(db).ensure_schema()
    report = {'course': course['id'], 'dryRun': dry_run, 'courseCreated': False,
              'nodesCreated': 0, 'nodesUpdated': 0, 'questionsInserted': 0,
              'questionsSkippedExisting': 0, 'questionsSkippedNotApproved': 0,
              'questionConflicts': [], 'coverageGaps': [], 'sourcesAdded': 0}
    try:
        with db.transaction():
            existing = db.one('SELECT id,version FROM course_catalog WHERE id=?', (course['id'],))
            if existing is None:
                result = repo.add_course({'id': course['id'], 'ownerId': None,
                                          'kind': course.get('kind', 'platform_course'),
                                          'name': course['name'], 'category': course.get('category', ''),
                                          'description': course.get('description', ''),
                                          'cover': course.get('cover'), 'visibility': 'public',
                                          'status': 'published',
                                          'sourceRef': dumps({'license': 'original',
                                                              'generator': payload.get('generatedBy')})})
                report['courseCreated'] = bool(result.get('created'))
            else:
                db.execute('UPDATE course_catalog SET name=?,category=?,description=?,visibility=?,status=?,'
                           'source_ref=?,updated_at=?,version=version+1 WHERE id=?',
                           (course['name'], course.get('category', ''), course.get('description', ''),
                            'public', 'published',
                            dumps({'license': 'original', 'generator': payload.get('generatedBy')}),
                            utc_now(), course['id']))
            for source in payload.get('sources') or []:
                if db.one('SELECT id FROM content_sources WHERE id=?', (source['id'],)) is None:
                    repo.add_source({'id': source['id'], 'ownerId': None, 'title': source['title'],
                                     'url': source.get('url'), 'publisher': source.get('publisher', ''),
                                     'version': source.get('version', ''),
                                     'licenseStatus': source.get('licenseStatus', 'index_only'),
                                     'scope': source.get('scope', 'metadata'),
                                     'note': source.get('note', '')})
                    report['sourcesAdded'] += 1
            for chapter_index, chapter in enumerate(chapters):
                chapter_id = chapter['id']
                chapter_ref = _node_ref({'sourceRefs': [], 'chapterId': chapter_id})
                if db.one('SELECT id FROM knowledge_nodes WHERE id=?', (chapter_id,)) is None:
                    repo.add_node({'id': chapter_id, 'courseId': course['id'], 'parentId': None,
                                   'ownerId': None, 'sort': chapter_index, 'title': chapter['title'],
                                   'level': 0, 'summary': (chapter.get('summary') or '')[:800],
                                   'status': 'published', 'visibility': 'public', 'sourceRef': chapter_ref})
                    report['nodesCreated'] += 1
                else:
                    db.execute('UPDATE knowledge_nodes SET parent_id=NULL,sort=?,title=?,level=0,summary=?,'
                               'status=?,visibility=?,source_ref=?,updated_at=?,version=version+1 WHERE id=?',
                               (chapter_index, chapter['title'], (chapter.get('summary') or '')[:800],
                                'published', 'public', chapter_ref, utc_now(), chapter_id))
                    report['nodesUpdated'] += 1
                previous = None
                for node_index, node in enumerate(chapter.get('nodes') or []):
                    node_id = node['id']
                    content_l2 = (node.get('contentL2') or '') + chr(10) + chr(10) + '例子：' + (node.get('example') or '')
                    ref = _node_ref({**node, 'chapterId': chapter_id})
                    if db.one('SELECT id FROM knowledge_nodes WHERE id=?', (node_id,)) is None:
                        repo.add_node({'id': node_id, 'courseId': course['id'], 'parentId': chapter_id,
                                       'ownerId': None, 'sort': node_index, 'title': node['title'],
                                       'level': 1, 'summary': node.get('summary', ''),
                                       'contentL1': node.get('contentL1', ''), 'contentL2': content_l2,
                                       'goals': node.get('goals') or [], 'status': 'published',
                                       'visibility': 'public', 'sourceRef': ref})
                        report['nodesCreated'] += 1
                    else:
                        db.execute('UPDATE knowledge_nodes SET parent_id=?,sort=?,title=?,level=1,summary=?,'
                                   'content_l1=?,content_l2=?,goals_json=?,status=?,visibility=?,source_ref=?,'
                                   'updated_at=?,version=version+1 WHERE id=?',
                                   (chapter_id, node_index, node['title'], node.get('summary', ''),
                                    node.get('contentL1', ''), content_l2, dumps(node.get('goals') or []),
                                    'published', 'public', ref, utc_now(), node_id))
                        report['nodesUpdated'] += 1
                    for source_id in node.get('sourceRefs') or []:
                        repo.add_resource({'id': 'res-' + digest([node_id, source_id])[:40],
                                           'courseId': course['id'], 'nodeId': node_id,
                                           'sourceId': source_id, 'ownerId': None,
                                           'kind': 'reference', 'permission': 'public'})
                    if previous:
                        db.execute('INSERT OR IGNORE INTO knowledge_relations(id,from_node,to_node,type,source_id,status,created_at) '
                                   'VALUES(?,?,?,?,?,?,?)',
                                   ('rel-' + digest([previous, node_id])[:40],
                                    previous, node_id, 'prerequisite', 'course-outline', 'confirmed', utc_now()))
                    previous = node_id
            for item in questions:
                if item.get('review', {}).get('status') not in ('approved', 'approved_v2'):
                    report['questionsSkippedNotApproved'] += 1
                    continue
                if not item.get('nodeIds'):
                    report['coverageGaps'].append({'id': item.get('id'), 'reason': 'no-node'})
                    continue
                try:
                    added = repo.add_question(_question_value(course, item))
                except AppError as error:
                    if error.code == 'QUESTION_ID_CONFLICT':
                        report['questionConflicts'].append(item['id'])
                        report['questionsSkippedExisting'] += 1
                        continue
                    raise
                if added.get('status') == 'inserted':
                    report['questionsInserted'] += 1
                else:
                    report['questionsSkippedExisting'] += 1
            if dry_run:
                raise _Rollback()
    except _Rollback:
        report['dryRun'] = True
        return report
    db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
               ('content:incremental:' + course['id'],
                dumps({'at': utc_now(), 'nodesCreated': report['nodesCreated'],
                       'questionsInserted': report['questionsInserted'], 'version': CATALOG_VERSION})))
    report['dryRun'] = False
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course-file', required=True)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--migrate', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--min-per-leaf', type=int, default=3)
    options = parser.parse_args(argv)
    database = Database(Path(options.data_dir) / 'workspace.sqlite')
    try:
        if not schema_ready(database):
            require(options.migrate, 'CATALOG_SCHEMA_NOT_APPLIED')
            apply_schema(database)
        repo = CatalogRepository(database).ensure_schema()
        if options.verify_only:
            payload = json.loads(Path(options.course_file).read_text(encoding='utf-8'))
            course_id = payload['course']['id']
            coverage = leaf_published_coverage(database, repo, course_id)
            gaps = {node_id: value for node_id, value in coverage.items() if value['published'] < options.min_per_leaf}
            print(json.dumps({'courseId': course_id, 'gate': repo.audit_gate_version(),
                              'leaves': len(coverage), 'covered': len(coverage) - len(gaps),
                              'gaps': gaps}, ensure_ascii=False, indent=2))
            return 0 if not gaps else 1
        payload = json.loads(Path(options.course_file).read_text(encoding='utf-8'))
        result = import_incremental(database, payload, dry_run=not options.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
