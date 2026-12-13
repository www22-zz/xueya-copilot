# -*- coding: utf-8 -*-
"""OS 课程节点从 R1 旧结构（6 章 36 叶）迁移到 R4 大纲（10 章 55 叶）。

设计约束（lead 2026-12-13 要求）：
- 幂等，支持 --dry-run（默认）与 --apply；
- a) 用 import_course_incremental 建新章/新节点/新题（可 --skip-import 跳过）；
- b) 把旧节点在所有 question_versions 上的 question_knowledge 映射到新节点；
- c) 同步迁移 resource_links、knowledge_relations、mastery_evidence、syllabus_mappings
     以及 question_versions.topic / source_ref 中的旧节点引用；
- d) 只有"该旧节点所有题目绑定都已映射、且没有任何未映射引用"时才删除旧叶节点；
- e) 绝不删除 questions / question_versions / question_publications / attempts；
- f) 输出并写出旧→新节点映射 manifest（无法映射的旧节点保留并说明原因）；
- g) 输出迁移前后每个叶节点的已发布题覆盖；
- 不新增 question version、不改 content_hash（节点归属是元数据迁移）。

推荐执行顺序（在隔离 DB 副本上）：
  1) python -m scripts.r4.os_outline_migration --course-file <课程JSON> --data-dir .tmp\\r4-os\\db --apply
  2) python -m scripts.apply_question_audit --report <汇总审核报告> --source <课程JSON> --data-dir .tmp\\r4-os\\db --apply --update-source
  3) python -m scripts.import_course_incremental --course-file <课程JSON> --data-dir .tmp\\r4-os\\db --verify-only
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.catalog import CatalogRepository, apply_schema, schema_ready
from backend.xueya.common import dumps, utc_now
from backend.xueya.database import Database
from scripts.import_course_incremental import import_incremental, leaf_published_coverage

COURSE_ID = 'course-operating-system'

# 旧 6 章 36 叶节点 -> outline 10 章 55 叶节点（唯一映射）
OLD_TO_NEW = {
    'os-c01-n1': ('os-c01-n01', '概念与功能直接对应'),
    'os-c01-n2': ('os-c01-n02', '内核态/用户态直接对应'),
    'os-c01-n3': ('os-c01-n03', '系统调用与中断合并到同一节点'),
    'os-c01-n4': ('os-c01-n04', '结构与引导直接对应'),
    'os-c01-n5': ('os-c10-n04', '虚拟机与容器移入综合章虚拟化节点'),
    'os-c01-n6': ('os-c01-n05', '发展与分类直接对应'),
    'os-c02-n1': ('os-c02-n01', '进程概念与 PCB 合并；状态相关题按题面移入 os-c02-n02'),
    'os-c02-n2': ('os-c02-n01', 'PCB 并入进程概念与 PCB 节点'),
    'os-c02-n3': ('os-c02-n03', '进程控制与上下文切换节点'),
    'os-c02-n4': ('os-c02-n04', '线程与多线程模型直接对应'),
    'os-c02-n5': ('os-c02-n03', '上下文切换并入进程控制节点'),
    'os-c02-n6': ('os-c02-n05', '进程通信直接对应'),
    'os-c03-n1': ('os-c03-n01', '调度概念与指标；时间片/老化题按题面移入 os-c03-n03'),
    'os-c03-n2': ('os-c03-n02', '批处理调度算法；FCFS 带权周转题按题面移入 os-c03-n02'),
    'os-c03-n3': ('os-c03-n03', '优先级与时间片轮转并入交互式调度算法'),
    'os-c03-n4': ('os-c03-n03', '多级反馈队列并入交互式调度算法'),
    'os-c03-n5': ('os-c03-n04', '实时调度直接对应'),
    'os-c03-n6': ('os-c03-n06', '调度性能计算并入调度综合计算'),
    'os-c04-n1': ('os-c04-n01', '临界区与同步互斥直接对应'),
    'os-c04-n2': ('os-c04-n02', '软件实现方法直接对应'),
    'os-c04-n3': ('os-c04-n04', '信号量与 PV 操作'),
    'os-c04-n4': ('os-c04-n05', '管程与条件变量直接对应'),
    'os-c04-n5': ('os-c04-n06', '生产者-消费者并入经典同步问题'),
    'os-c04-n6': ('os-c04-n06', '读者-写者并入经典同步问题'),
    'os-c05-n1': ('os-c05-n01', '死锁概念与条件直接对应'),
    'os-c05-n2': ('os-c05-n04', '资源分配图并入死锁检测与解除'),
    'os-c05-n3': ('os-c05-n02', '死锁预防直接对应'),
    'os-c05-n4': ('os-c05-n03', '银行家算法并入死锁避免'),
    'os-c05-n5': ('os-c05-n04', '检测与解除直接对应'),
    'os-c05-n6': ('os-c05-n03', '综合判断题并入死锁避免；破坏条件/环路题按题面调整'),
    'os-c06-n1': ('os-c06-n01', '地址空间与重定位直接对应'),
    'os-c06-n2': ('os-c06-n02', '连续分配；分页概念题按题面移入 os-c06-n03'),
    'os-c06-n3': ('os-c06-n04', '多级页表与 TLB；单级页表计算题按题面移入 os-c06-n03'),
    'os-c06-n4': ('os-c06-n05', '分段与段页式直接对应'),
    'os-c06-n5': ('os-c06-n02', '内存分配算法并入连续分配管理方式'),
    'os-c06-n6': ('os-c06-n01', '内存保护与共享并入地址转换与保护'),
}

# 旧节点内混有多个新节点主题时，按题面逐题修正（questionId -> 新节点）
QUESTION_NODE_OVERRIDES = {
    'os-c02-n1-q2': ('os-c02-n02', '题面问进程等待 I/O 的状态，属于状态转换'),
    'os-c02-n1-q3': ('os-c02-n02', '题面问运行态转就绪态原因，属于状态转换'),
    'os-c03-n1-q3': ('os-c03-n03', '题面问时间片轮转与优先级的老化，属于交互式调度'),
    'os-c03-n6-q2': ('os-c03-n02', '题面为 FCFS 带权周转计算，属于批处理调度算法'),
    'os-c05-n6-q1': ('os-c05-n02', '题面问破坏哪个条件预防死锁，属于死锁预防'),
    'os-c05-n6-q2': ('os-c05-n04', '题面问资源分配图环路判断，属于死锁检测'),
    'os-c06-n2-q4': ('os-c06-n03', '题面问页大小固定目的，属于分页存储管理'),
    'os-c06-n2-q5': ('os-c06-n03', '题面比较连续分配与分页的碎片，属于分页存储管理'),
    'os-c06-n3-q2': ('os-c06-n03', '题面为单级页表大小计算，属于分页存储管理'),
}


def outline_scope(course):
    chapters = course.get('chapters') or []
    return {ch['id']: ch for ch in chapters}, {node['id']: node for ch in chapters for node in ch.get('nodes') or []}


def question_published_total(db):
    # 课程归属通过 question_knowledge -> knowledge_nodes 解析：R1 旧题 current version
    # 的 course_id 元数据可能缺失，不能依赖 v.course_id。
    row = db.one("SELECT COUNT(*) AS n FROM questions q "
                 "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                 "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
                 "JOIN knowledge_nodes k ON k.id=qk.node_id "
                 "JOIN question_publications qp ON qp.question_id=q.id AND qp.question_version=q.current_version "
                 "WHERE k.course_id=? AND q.status='active' AND qp.status='published'", (COURSE_ID,))
    return int((row or {}).get('n') or 0)


def coverage_snapshot(db, repo):
    coverage = leaf_published_coverage(db, repo, COURSE_ID)
    gaps = {node_id: value for node_id, value in coverage.items() if value['published'] < 3}
    return {'leaves': len(coverage), 'covered': len(coverage) - len(gaps),
            'gaps': gaps, 'coverage': coverage}


def node_ids_in_db(db, course_id):
    return [row['id'] for row in db.all('SELECT id FROM knowledge_nodes WHERE course_id=?', (course_id,))]


def collect_references(db, node_ids):
    """统计每个节点 id 在各类表/列中的引用数（用于删除前孤儿检查）。"""
    refs = {}
    ids = sorted(set(node_ids))
    if not ids:
        return refs
    marks = ','.join('?' for _ in ids)
    args = tuple(ids)

    def add(sql, key_field, key_label):
        for row in db.all(sql, args):
            node_id = row[key_field]
            if node_id in ids:
                refs.setdefault(node_id, {})[key_label] = int(row['n'])

    add('SELECT node_id, COUNT(*) AS n FROM question_knowledge WHERE node_id IN (%s) GROUP BY node_id' % marks,
        'node_id', 'question_knowledge')
    add('SELECT node_id, COUNT(*) AS n FROM resource_links WHERE node_id IN (%s) GROUP BY node_id' % marks,
        'node_id', 'resource_links')
    add('SELECT from_node AS node_id, COUNT(*) AS n FROM knowledge_relations WHERE from_node IN (%s) GROUP BY from_node' % marks,
        'node_id', 'knowledge_relations_from')
    add('SELECT to_node AS node_id, COUNT(*) AS n FROM knowledge_relations WHERE to_node IN (%s) GROUP BY to_node' % marks,
        'node_id', 'knowledge_relations_to')
    for table in ('mastery_evidence', 'syllabus_mappings'):
        add('SELECT node_id, COUNT(*) AS n FROM %s WHERE node_id IN (%s) GROUP BY node_id' % (table, marks),
            'node_id', table)
    add('SELECT topic AS node_id, COUNT(*) AS n FROM question_versions WHERE topic IN (%s) GROUP BY topic' % marks,
        'node_id', 'question_versions_topic')
    for node_id in ids:
        row = db.one('SELECT COUNT(*) AS n FROM question_versions WHERE source_ref LIKE ?',
                     ('%"' + node_id + '"%',))
        if row and row['n']:
            refs.setdefault(node_id, {})['question_versions_source_ref'] = int(row['n'])
    add('SELECT parent_id AS node_id, COUNT(*) AS n FROM knowledge_nodes WHERE parent_id IN (%s) GROUP BY parent_id' % marks,
        'node_id', 'knowledge_nodes_parent')
    return refs


def planned_question_targets(db, course, leaf_map):
    """返回 {question_id: {'nodes': [...], 'reason': ...}}，覆盖所有引用旧节点的题目。"""
    old_ids = set(leaf_map)
    if not old_ids:
        return {}
    rows = db.all('SELECT DISTINCT qk.question_id, qk.node_id FROM question_knowledge qk '
                  'WHERE qk.node_id IN (%s)' % ','.join('?' for _ in old_ids), tuple(old_ids))
    question_old = {}
    for row in rows:
        question_old.setdefault(row['question_id'], set()).add(row['node_id'])
    json_nodes = {q['id']: (q.get('nodeIds') or []) for q in course.get('questions') or []}
    planned = {}
    for question_id, old_nodes in question_old.items():
        override = QUESTION_NODE_OVERRIDES.get(question_id)
        if override:
            planned[question_id] = {'nodes': [override[0]], 'reason': override[1]}
        elif json_nodes.get(question_id):
            targets = sorted({leaf_map[node][0] for node in old_nodes if node in leaf_map})
            mapped_json = json_nodes[question_id]
            if sorted(mapped_json) == targets:
                planned[question_id] = {'nodes': list(mapped_json), 'reason': '按课程 JSON 节点归属同步（与节点映射一致）'}
            else:
                planned[question_id] = {'nodes': list(mapped_json),
                                        'reason': '按课程 JSON 节点归属同步'}
        else:
            targets = []
            for node in sorted(old_nodes):
                if node in leaf_map:
                    targets.append(leaf_map[node][0])
            if targets:
                planned[question_id] = {'nodes': list(dict.fromkeys(targets)), 'reason': '旧节点默认映射（该题未进入新课程 JSON）'}
    return planned


def apply_question_migration(db, planned):
    stats = {'knowledgeRowsRemapped': 0, 'questionsRemapped': 0, 'topicUpdated': 0, 'sourceRefUpdated': 0}
    for question_id, item in planned.items():
        targets = item['nodes']
        versions = [row['version'] for row in db.all(
            'SELECT version FROM question_versions WHERE question_id=? ORDER BY version', (question_id,))]
        changed = False
        for version in versions:
            current = {row['node_id'] for row in db.all(
                'SELECT node_id FROM question_knowledge WHERE question_id=? AND question_version=?',
                (question_id, version))}
            if not current:
                continue
            if current == set(targets):
                continue
            db.execute('DELETE FROM question_knowledge WHERE question_id=? AND question_version=?',
                       (question_id, version))
            for node_id in targets:
                db.execute('INSERT OR IGNORE INTO question_knowledge(question_id,question_version,node_id,role,part_id) '
                           'VALUES(?,?,?,?,?)', (question_id, version, node_id, 'primary', ''))
            stats['knowledgeRowsRemapped'] += len(current)
            changed = True
        if changed:
            stats['questionsRemapped'] += 1
        db.execute('UPDATE question_versions SET topic=? WHERE question_id=?', (targets[0], question_id))
        stats['topicUpdated'] += len(versions)
        for row in db.all('SELECT version, source_ref FROM question_versions WHERE question_id=?', (question_id,)):
            raw = row.get('source_ref')
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if isinstance(payload, dict) and isinstance(payload.get('nodeIds'), list):
                payload['nodeIds'] = list(targets)
                db.execute('UPDATE question_versions SET source_ref=? WHERE question_id=? AND version=?',
                           (dumps(payload), question_id, row['version']))
                stats['sourceRefUpdated'] += 1
    return stats


def apply_structural_migration(db, leaf_map):
    stats = {'resourceLinks': 0, 'relationsUpdated': 0, 'relationsDeleted': 0,
             'masteryEvidence': 0, 'syllabusMappings': 0}
    for old_node, (new_node, _reason) in leaf_map.items():
        rows = db.all('SELECT id FROM resource_links WHERE node_id=?', (old_node,))
        for row in rows:
            db.execute('UPDATE resource_links SET node_id=? WHERE id=?', (new_node, row['id']))
            stats['resourceLinks'] += 1
        for row in db.all('SELECT * FROM knowledge_relations WHERE from_node=? OR to_node=?', (old_node, old_node)):
            left = new_node if row['from_node'] == old_node else row['from_node']
            right = new_node if row['to_node'] == old_node else row['to_node']
            if left == right:
                db.execute('DELETE FROM knowledge_relations WHERE id=?', (row['id'],))
                stats['relationsDeleted'] += 1
                continue
            duplicate = db.one('SELECT id FROM knowledge_relations WHERE from_node=? AND to_node=? AND type=? AND id!=?',
                               (left, right, row['type'], row['id']))
            if duplicate:
                db.execute('DELETE FROM knowledge_relations WHERE id=?', (row['id'],))
                stats['relationsDeleted'] += 1
                continue
            db.execute('UPDATE knowledge_relations SET from_node=?,to_node=? WHERE id=?', (left, right, row['id']))
            stats['relationsUpdated'] += 1
        for table in ('mastery_evidence', 'syllabus_mappings'):
            rows = db.all('SELECT rowid AS rid FROM %s WHERE node_id=?' % table, (old_node,))
            for row in rows:
                db.execute('UPDATE %s SET node_id=? WHERE rowid=?' % table, (new_node, row['rid']))
                stats[{'mastery_evidence': 'masteryEvidence', 'syllabus_mappings': 'syllabusMappings'}[table]] += 1
    return stats


def rename_colliding_old_titles(db, course):
    """knowledge_nodes 有 UNIQUE(course_id,parent_id,title)，新节点会与旧节点重名。

    删除旧节点之前先给"与新节点同章节同标题"的旧叶节点标题加后缀，导入完成后再删除。
    """
    leaves = {node['id']: node for chapter in course.get('chapters') or [] for node in chapter.get('nodes') or []}
    new_titles = {(chapter['id'], node['title']) for chapter in course.get('chapters') or []
                  for node in chapter.get('nodes') or []}
    renamed = []
    for row in db.all('SELECT id,parent_id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL',
                      (COURSE_ID,)):
        if row['id'] in leaves:
            continue
        if (row['parent_id'], row['title']) in new_titles:
            new_title = row['title'] + '（R1 旧节点）'
            db.execute('UPDATE knowledge_nodes SET title=?, updated_at=? WHERE id=?',
                       (new_title, utc_now(), row['id']))
            renamed.append({'oldNode': row['id'], 'from': row['title'], 'to': new_title})
    return renamed


def execute_migration(db, db_path, course, options, *, write):
    """在给定 DB 上执行一次迁移（write=False 时只读分析）。返回 (manifest, pre, post)。"""
    chapters, leaves = outline_scope(course)
    repo = CatalogRepository(db).ensure_schema()
    pre = coverage_snapshot(db, repo)
    published_before = question_published_total(db)
    renamed = []
    import_report = {'skipped': True}
    if write and not options.skip_import:
        renamed = rename_colliding_old_titles(db, course)
    if not options.skip_import:
        import_report = import_incremental(db, course, dry_run=not write)
    all_node_ids = node_ids_in_db(db, COURSE_ID)
    old_leaf_ids = []
    for node_id in all_node_ids:
        if node_id in leaves:
            continue
        row = db.one('SELECT parent_id FROM knowledge_nodes WHERE id=?', (node_id,))
        if row and row.get('parent_id'):
            old_leaf_ids.append(node_id)
    leaf_map, unmapped_kept = {}, []
    for old_node in sorted(old_leaf_ids):
        mapping = OLD_TO_NEW.get(old_node)
        if mapping and mapping[0] in leaves:
            leaf_map[old_node] = mapping
        else:
            unmapped_kept.append({'oldNode': old_node,
                                  'reason': '没有登记到 outline 节点映射，保留旧节点（不删除）'})
    planned = planned_question_targets(db, course, leaf_map)
    structural_stats = {}
    question_stats = {}
    deleted_nodes, retained_nodes = [], []
    if write:
        with db.transaction():
            question_stats = apply_question_migration(db, planned)
            structural_stats = apply_structural_migration(db, leaf_map)
            remaining = collect_references(db, list(leaf_map))
            for old_node in list(leaf_map):
                if remaining.get(old_node):
                    retained_nodes.append({'oldNode': old_node, 'references': remaining[old_node],
                                           'reason': '仍有未映射引用，按规则保留旧节点'})
                    continue
                db.execute('DELETE FROM knowledge_nodes WHERE id=?', (old_node,))
                deleted_nodes.append(old_node)
        post = coverage_snapshot(db, repo)
        published_after = question_published_total(db)
    else:
        remaining = collect_references(db, list(leaf_map))
        question_stats = {'plannedQuestions': len(planned),
                          'plannedQuestionOverrides': len([q for q in planned if q in QUESTION_NODE_OVERRIDES])}
        structural_stats = {
            'plannedResourceLinks': sum(v.get('resource_links', 0) for v in remaining.values()),
            'plannedRelations': sum(v.get('knowledge_relations_from', 0) + v.get('knowledge_relations_to', 0)
                                    for v in remaining.values()),
            'plannedMasteryEvidence': sum(v.get('mastery_evidence', 0) for v in remaining.values()),
            'plannedSyllabusMappings': sum(v.get('syllabus_mappings', 0) for v in remaining.values()),
            'plannedNodeDeletions': len([node for node in leaf_map if not remaining.get(node)]),
            'plannedNodeRetentions': len([node for node in leaf_map if remaining.get(node)]),
        }
        post, published_after = pre, published_before
    manifest = {
        'courseId': COURSE_ID,
        'dryRun': not write,
        'outline': course.get('outline') or {},
        'renamedOldNodeTitles': renamed,
        'nodeMap': [{'oldNode': old, 'newNode': new, 'reason': reason}
                    for old, (new, reason) in sorted(leaf_map.items())],
        'questionOverrides': [{'questionId': qid, 'newNodes': item['nodes'], 'reason': item['reason']}
                              for qid, item in sorted(planned.items()) if qid in QUESTION_NODE_OVERRIDES],
        'unmappedKept': unmapped_kept,
        'deletedOldNodes': deleted_nodes,
        'retainedOldNodes': retained_nodes,
        'stats': {'import': import_report, 'questions': question_stats, 'structural': structural_stats,
                  'publishedBefore': published_before, 'publishedAfter': published_after},
        'coverageBefore': {'leaves': pre['leaves'], 'gaps': pre['gaps']},
        'coverageAfter': {'leaves': post['leaves'], 'gaps': post['gaps']},
        'note': '节点归属变化属于元数据迁移，不新增 question version、不改 content_hash；'
                'R1 已知 content_hash 含 metadata 的缺陷，本次仅用 SQL 迁移 topic/source_ref/knowledge 行。',
    }
    return manifest, pre, post


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course-file', default=str(ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses' / 'operating-system.json'))
    parser.add_argument('--data-dir', default=str(ROOT / '.tmp' / 'r4-os' / 'db'))
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--skip-import', action='store_true')
    parser.add_argument('--backup', default=str(ROOT / '.tmp' / 'r4-os' / 'backup-pre-migration.sqlite'))
    parser.add_argument('--manifest', default=str(ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'os' / 'os_outline_migration_manifest.json'))
    parser.add_argument('--coverage-out', default=str(ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'os' / 'os_migration_coverage.json'))
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args(argv)
    apply = options.apply and not options.dry_run
    course = json.loads(Path(options.course_file).read_text(encoding='utf-8'))
    db_path = Path(options.data_dir) / 'workspace.sqlite'
    if not db_path.exists():
        raise SystemExit('DB 副本不存在: %s' % db_path)
    if options.verify_only:
        db = Database(db_path)
        try:
            if not schema_ready(db):
                apply_schema(db)
            repo = CatalogRepository(db).ensure_schema()
            snapshot = coverage_snapshot(db, repo)
            node_count = len(node_ids_in_db(db, COURSE_ID))
            leaf_count = len(db.all('SELECT id FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL',
                                    (COURSE_ID,)))
            graph = db.one('SELECT COUNT(*) AS n FROM knowledge_nodes WHERE course_id=?', (COURSE_ID,))
            result = {'courseId': COURSE_ID, 'gate': repo.audit_gate_version(), 'nodes': graph['n'],
                      'leaves': leaf_count, 'publishedTotal': question_published_total(db),
                      'coverage': snapshot['coverage'], 'gaps': snapshot['gaps']}
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if not snapshot['gaps'] else 1
        finally:
            db.close()
    if not apply:
        # dry-run：在整库临时副本上真实执行一遍迁移，输出可复核的差异后删除副本
        temp_path = Path(options.data_dir) / '.dryrun-workspace.sqlite'
        shutil.copy2(db_path, temp_path)
        db = Database(temp_path)
        try:
            if not schema_ready(db):
                apply_schema(db)
            manifest, pre, post = execute_migration(db, temp_path, course, options, write=True)
        finally:
            db.close()
        manifest['dryRun'] = True
        manifest['dryRunMethod'] = '在数据库临时副本上真实执行后删除副本；正式库未被修改'
        manifest['generatedAt'] = utc_now()
        temp_path.unlink(missing_ok=True)
        post = manifest['coverageAfter']
        published_after = manifest['stats']['publishedAfter']
        published_before = manifest['stats']['publishedBefore']
    else:
        backup = Path(options.backup)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(db_path, backup)
        db = Database(db_path)
        try:
            if not schema_ready(db):
                apply_schema(db)
            manifest, pre, post = execute_migration(db, db_path, course, options, write=True)
        finally:
            db.close()
        manifest['backupPath'] = str(backup)
        manifest['generatedAt'] = utc_now()
        published_after = manifest['stats']['publishedAfter']
        published_before = manifest['stats']['publishedBefore']
    manifest_path = Path(options.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    coverage_path = Path(options.coverage_out)
    coverage_path.parent.mkdir(parents=True, exist_ok=True)
    coverage_path.write_text(json.dumps({'before': manifest['coverageBefore'], 'after': manifest['coverageAfter'],
                                         'dryRun': manifest['dryRun']}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'dryRun': manifest['dryRun'], 'manifest': str(manifest_path), 'coverage': str(coverage_path),
                      'renamedOldTitles': len(manifest['renamedOldNodeTitles']),
                      'oldLeavesMapped': len(manifest['nodeMap']),
                      'oldLeavesDeleted': len(manifest['deletedOldNodes']),
                      'oldLeavesRetained': len(manifest['retainedOldNodes']),
                      'coverageBefore': {'leaves': manifest['coverageBefore']['leaves'],
                                         'gaps': len(manifest['coverageBefore']['gaps'])},
                      'coverageAfter': {'leaves': manifest['coverageAfter']['leaves'],
                                        'gaps': len(manifest['coverageAfter']['gaps'])},
                      'publishedBefore': published_before, 'publishedAfter': published_after,
                      'stats': manifest['stats']}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(run())
