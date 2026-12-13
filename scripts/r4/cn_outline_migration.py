"""Idempotent, tracked catalog migration: legacy 6-chapter CN nodes -> R4 52-node outline.

The R4 course restructures 计算机网络 from the R1 6-chapter/36-node build to the
outline's 10-chapter/52-node build (node ids cn-c01-n01 ...).  Legacy questions,
versions, publications and attempt references must survive untouched while all
knowledge links move to the new node ids.

What this migration does (and nothing else):
  * remaps question_knowledge.node_id for EVERY question_version (not only current);
  * remaps resource_links.node_id and knowledge_relations.from_node/to_node;
  * migrates metadata only (question_versions.topic / source_ref nodeIds) with direct SQL;
  * deletes a legacy leaf node only after proving no table still references it
    (and it has no child node);
  * never deletes or rewrites questions / question_versions / question_publications /
    attempts, and never re-audits or versions a legacy question.

Usage:
  python -m scripts.r4.cn_outline_migration --data-dir .tmp/r4-cn/db            # dry run
  python -m scripts.r4.cn_outline_migration --data-dir .tmp/r4-cn/db --apply    # migrate

The DB file is copied to .tmp/r4-cn/backup-pre-migration.sqlite before --apply.
The manifest (old->new mapping, reference counts, coverage before/after) is written to
.tmp/r4-cn/cn-node-migration-manifest.json and echoed to stdout.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import COURSE_ID, LEGACY_NODE_MAP, ROOT, WORK, load_json, write_json

DEFAULT_MANIFEST = WORK / 'cn-node-migration-manifest.json'
DEFAULT_BACKUP = WORK / 'backup-pre-migration.sqlite'
COVERAGE_TABLES = (
    ('question_knowledge', 'node_id'),
    ('resource_links', 'node_id'),
    ('knowledge_relations', 'from_node'),
    ('knowledge_relations', 'to_node'),
)


def connect(data_dir):
    connection = sqlite3.connect(str(Path(data_dir) / 'workspace.sqlite'))
    connection.row_factory = sqlite3.Row
    return connection


def count_refs(db, node_id, table, column):
    return db.execute('SELECT COUNT(*) c FROM ' + table + ' WHERE ' + column + '=?', (node_id,)).fetchone()['c']


def leaf_published_coverage(db):
    """Per-leaf published-question coverage (same rule as import_course_incremental)."""
    rows = db.execute(
        "SELECT v.content_hash,v.version,q.id,q.current_version,q.status,qk.node_id "
        "FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
        "LEFT JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
        "WHERE v.course_id=? AND q.status='active' AND v.review_status='approved'", (COURSE_ID,)).fetchall()
    published = set(row['id'] for row in db.execute("SELECT question_id id FROM question_publications WHERE status='published'"))
    coverage = {}
    for row in rows:
        if row['node_id'] is None or row['id'] not in published:
            continue
        coverage[row['node_id']] = coverage.get(row['node_id'], 0) + 1
    nodes = db.execute("SELECT id,title,parent_id FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL "
                       "ORDER BY sort,title", (COURSE_ID,)).fetchall()
    result = {node['id']: {'title': node['title'], 'published': coverage.get(node['id'], 0)} for node in nodes}
    return result


def pub_counts(db):
    return {
        'questions': db.execute('SELECT COUNT(*) c FROM questions').fetchone()['c'],
        'questionVersions': db.execute('SELECT COUNT(*) c FROM question_versions').fetchone()['c'],
        'published': db.execute("SELECT COUNT(*) c FROM question_publications WHERE status='published'").fetchone()['c'],
        'quarantined': db.execute("SELECT COUNT(*) c FROM question_publications WHERE status='quarantined'").fetchone()['c'],
        'attempts': db.execute('SELECT COUNT(*) c FROM attempts').fetchone()['c'],
    }


def node_types_per_leaf(db):
    rows = db.execute(
        "SELECT qk.node_id, v.type FROM questions q "
        "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
        "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
        "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
        "WHERE v.course_id=? AND q.status='active'", (COURSE_ID,)).fetchall()
    types = {}
    for row in rows:
        types.setdefault(row['node_id'], {}).setdefault(row['type'], 0)
        types[row['node_id']][row['type']] += 1
    return types


def metadata_backfill(db):
    """Repair version metadata (course_id/topic) without touching content or versions.

    R1 apply_question_audit appended versions with course_id empty (known flaw) and its
    field inheritance used camelCase keys that do not exist on the row, so authored
    questions that omit courseId got a null course on their republished version.  The
    catalog coverage queries are course-scoped, so migration repairs this metadata with
    direct SQL: no content hash, no version and no publication is modified.
    """
    import re as _re
    counts = {'courseId': 0, 'topic': 0, 'courseIdByNode': 0}
    legacy_question = _re.compile(r'cn-c[0-9]{2}-n[0-9]-q[0-9]+')
    legacy_question_ids = [row['id'] for row in db.execute('SELECT id FROM questions').fetchall()
                           if legacy_question.fullmatch(row['id'])]
    for question_id in legacy_question_ids:
        node = db.execute('SELECT node_id FROM question_knowledge WHERE question_id=? '
                          'ORDER BY question_version DESC LIMIT 1', (question_id,)).fetchone()
        counts['courseId'] += db.execute(
            'UPDATE question_versions SET course_id=? WHERE question_id=? AND course_id IS NULL',
            (COURSE_ID, question_id)).rowcount
        if node and node['node_id']:
            counts['topic'] += db.execute(
                'UPDATE question_versions SET topic=? WHERE question_id=? '
                "AND (topic IS NULL OR topic='' OR topic NOT LIKE 'cn-c%')",
                (node['node_id'], question_id)).rowcount
    counts['courseIdByNode'] = db.execute(
        'UPDATE question_versions SET course_id=? WHERE course_id IS NULL AND question_id IN ('
        'SELECT DISTINCT question_id FROM question_knowledge WHERE node_id IN ('
        'SELECT id FROM knowledge_nodes WHERE course_id=?))', (COURSE_ID, COURSE_ID)).rowcount
    return counts


def migrate(db, *, apply, allow_missing_targets=False):
    old_ids = sorted(LEGACY_NODE_MAP)
    targets = {}
    for old_id, new_id in LEGACY_NODE_MAP.items():
        targets.setdefault(new_id, []).append(old_id)
    present = {row['id'] for row in db.execute('SELECT id FROM knowledge_nodes').fetchall()}
    old_present = [node_id for node_id in old_ids if node_id in present]
    missing_targets = [new_id for new_id in targets if new_id not in present]
    manifest = {
        'courseId': COURSE_ID,
        'script': 'scripts/r4/cn_outline_migration.py',
        'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'mapping': {old_id: LEGACY_NODE_MAP[old_id] for old_id in old_ids},
        'unmappedOldLeaves': [node_id for node_id in old_ids if node_id not in LEGACY_NODE_MAP],
        'oldLeavesPresent': len(old_present),
        'missingNewTargets': missing_targets,
    }
    if not old_present:
        if apply:
            with db:
                manifest['metadataBackfill'] = metadata_backfill(db)
        manifest['status'] = 'already-migrated'
        manifest['deletedNodes'] = []
        previous_path = WORK / 'cn-node-migration-manifest.json'
        if previous_path.exists():
            previous = load_json(previous_path)
            for key in ('before', 'mapping', 'deletedNodes', 'unmappedOldLeaves'):
                if key in previous:
                    manifest[key] = previous[key]
            manifest['status'] = 'already-migrated-refreshed'
        coverage = leaf_published_coverage(db)
        manifest['coverageAfter'] = coverage
        manifest['publishedCounts'] = pub_counts(db)
        manifest['after'] = {
            'leafCount': len(coverage), 'coverage': coverage,
            'gaps': {node_id: value for node_id, value in coverage.items() if value['published'] < 3},
            'publishedCounts': pub_counts(db), 'nodeTypes': node_types_per_leaf(db)}
        return manifest
    if missing_targets and not allow_missing_targets:
        raise SystemExit('new outline nodes missing; run import_course_incremental first: ' + ','.join(missing_targets))
    before_refs = {tab + '.' + col: sum(count_refs(db, node_id, tab, col) for node_id in old_present)
                   for tab, col in COVERAGE_TABLES}
    before_children = [row['id'] for row in db.execute(
        'SELECT id FROM knowledge_nodes WHERE parent_id IN (' + ','.join('?' for _ in old_present) + ')', old_present).fetchall()]
    if before_children:
        raise SystemExit('legacy nodes still have children: ' + ','.join(before_children))
    legacy_versions = db.execute(
        "SELECT COUNT(*) c FROM question_versions v JOIN question_knowledge qk ON qk.question_id=v.question_id "
        "AND qk.question_version=v.version WHERE v.topic IN (" + ','.join('?' for _ in old_present) + ')',
        old_present).fetchone()['c']
    manifest['before'] = {
        'leafCount': len([row for row in db.execute(
            'SELECT id FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL', (COURSE_ID,))]),
        'coverage': leaf_published_coverage(db),
        'references': before_refs,
        'legacyTopicVersions': legacy_versions,
        'publishedCounts': pub_counts(db),
    }
    remapped = {'questionKnowledge': 0, 'resourceLinks': 0, 'relationsFrom': 0, 'relationsTo': 0,
                'versionTopics': 0, 'versionSourceRefs': 0}
    deduped = {'resourceLinks': 0, 'relations': 0}
    if apply:
        with db:
            # Remapping many legacy nodes onto fewer outline nodes can violate the
            # (question_id, question_version, node_id, role, part_id) and
            # (from_node, to_node, type) unique constraints. Delete the duplicate
            # link rows BEFORE updating so no question/version/publication is touched.
            qk_rows = db.execute('SELECT rowid AS _rowid, question_id, question_version, node_id, role, part_id '
                                 'FROM question_knowledge').fetchall()
            seen, stale = set(), []
            for row in qk_rows:
                key = (row['question_id'], row['question_version'],
                       LEGACY_NODE_MAP.get(row['node_id'], row['node_id']), row['role'], row['part_id'])
                if key in seen:
                    stale.append(row['_rowid'])
                else:
                    seen.add(key)
            for rowid_value in stale:
                db.execute('DELETE FROM question_knowledge WHERE rowid=?', (rowid_value,))
            remapped['questionKnowledgeDuplicatesRemoved'] = len(stale)
            relation_rows = db.execute('SELECT rowid AS _rowid, from_node, to_node, type FROM knowledge_relations').fetchall()
            seen, stale = set(), []
            for row in relation_rows:
                key = (LEGACY_NODE_MAP.get(row['from_node'], row['from_node']),
                       LEGACY_NODE_MAP.get(row['to_node'], row['to_node']), row['type'])
                if key in seen:
                    stale.append(row['_rowid'])
                else:
                    seen.add(key)
            for rowid_value in stale:
                db.execute('DELETE FROM knowledge_relations WHERE rowid=?', (rowid_value,))
            remapped['relationDuplicatesRemoved'] = len(stale)
            for old_id in old_present:
                new_id = LEGACY_NODE_MAP[old_id]
                remapped['questionKnowledge'] += db.execute(
                    'UPDATE question_knowledge SET node_id=? WHERE node_id=?', (new_id, old_id)).rowcount
                remapped['resourceLinks'] += db.execute(
                    'UPDATE resource_links SET node_id=? WHERE node_id=?', (new_id, old_id)).rowcount
                remapped['relationsFrom'] += db.execute(
                    'UPDATE knowledge_relations SET from_node=? WHERE from_node=?', (new_id, old_id)).rowcount
                remapped['relationsTo'] += db.execute(
                    'UPDATE knowledge_relations SET to_node=? WHERE to_node=?', (new_id, old_id)).rowcount
                remapped['versionTopics'] += db.execute(
                    "UPDATE question_versions SET topic=? WHERE topic=? AND course_id=?",
                    (new_id, old_id, COURSE_ID)).rowcount
                versions = db.execute("SELECT question_id,version,source_ref FROM question_versions WHERE course_id=?",
                                      (COURSE_ID,)).fetchall()
                for row in versions:
                    raw = row['source_ref'] or ''
                    if old_id not in raw:
                        continue
                    try:
                        value = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    node_ids = value.get('nodeIds') if isinstance(value, dict) else None
                    if not isinstance(node_ids, list):
                        continue
                    changed = [new_id if item == old_id else item for item in node_ids]
                    if changed != node_ids:
                        value['nodeIds'] = changed
                        db.execute('UPDATE question_versions SET source_ref=? WHERE question_id=? AND version=?',
                                   (json.dumps(value, ensure_ascii=False), row['question_id'], row['version']))
                        remapped['versionSourceRefs'] += 1
            remapped['metadataBackfill'] = metadata_backfill(db)
            deduped['resourceLinks'] = db.execute(
                "DELETE FROM resource_links WHERE rowid NOT IN (SELECT MIN(rowid) FROM resource_links "
                "GROUP BY course_id,node_id,source_id,kind,permission)").rowcount
            deduped['relations'] = db.execute(
                "DELETE FROM knowledge_relations WHERE rowid NOT IN (SELECT MIN(rowid) FROM knowledge_relations "
                "GROUP BY from_node,to_node,type,status)").rowcount
            # A legacy node may only be deleted when nothing references it any more.
            blockers = {}
            for old_id in old_present:
                refs = {tab + '.' + col: count_refs(db, old_id, tab, col) for tab, col in COVERAGE_TABLES}
                if any(refs.values()):
                    blockers[old_id] = {key: value for key, value in refs.items() if value}
            if blockers:
                raise SystemExit('refusing to delete legacy nodes with remaining references: ' +
                                 json.dumps(blockers, ensure_ascii=False))
            deleted = []
            for old_id in old_present:
                db.execute('DELETE FROM knowledge_nodes WHERE id=?', (old_id,))
                deleted.append(old_id)
            db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       ('content:migration:cn-outline-r4',
                        json.dumps({'at': manifest['at'], 'deletedNodes': deleted,
                                    'mapping': manifest['mapping']}, ensure_ascii=False)))
        manifest['status'] = 'applied'
        manifest['deletedNodes'] = deleted
    else:
        manifest['status'] = 'dry-run'
        manifest['deletedNodes'] = old_present
    coverage = leaf_published_coverage(db)
    manifest['after'] = {
        'leafCount': len(coverage),
        'coverage': coverage,
        'gaps': {node_id: value for node_id, value in coverage.items() if value['published'] < 3},
        'publishedCounts': pub_counts(db),
        'nodeTypes': node_types_per_leaf(db),
        'remapped': remapped,
        'deduped': deduped,
    }
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--manifest', default=str(DEFAULT_MANIFEST))
    parser.add_argument('--backup', default=str(DEFAULT_BACKUP))
    parser.add_argument('--allow-missing-targets', action='store_true',
                        help='pre-import phase: remap legacy references and delete legacy leaves before the '
                             'new outline nodes exist (the incremental import creates them afterwards)')
    options = parser.parse_args(argv)
    data_dir = Path(options.data_dir)
    database = data_dir / 'workspace.sqlite'
    if not database.exists():
        raise SystemExit('database not found: ' + str(database))
    if options.apply:
        backup = Path(options.backup)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(database, backup)
        print(json.dumps({'backup': str(backup)}, ensure_ascii=False))
    db = connect(data_dir)
    try:
        manifest = migrate(db, apply=options.apply, allow_missing_targets=options.allow_missing_targets)
    finally:
        db.close()
    write_json(options.manifest, manifest)
    print(json.dumps({'manifest': str(options.manifest), 'status': manifest['status'],
                      'mappingSize': len(manifest['mapping']),
                      'deletedNodes': len(manifest.get('deletedNodes') or []),
                      'leafCountBefore': (manifest.get('before') or {}).get('leafCount'),
                      'leafCountAfter': manifest['after']['leafCount'],
                      'gaps': manifest['after']['gaps'],
                      'remapped': manifest['after'].get('remapped'),
                      'deduped': manifest['after'].get('deduped')}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
