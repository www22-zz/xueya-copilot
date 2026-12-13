# -*- coding: utf-8 -*-
"""深度学习课程在隔离数据库副本上的真实导入/发布/验证（不触碰交付库）。

命令顺序（每一步都是真实命令，数据不伪造）：
  0. Copy-Item .tmp/delivery/db/workspace.sqlite .tmp/r4-dl/db/workspace.sqlite（--fresh）
     并记录基线：published/questions/versions/attempts。
  1. scripts.import_course_incremental --course-file deep-learning.json --data-dir .tmp/r4-dl/db --apply
     （新建课程 course-deep-learning、10 章、49 叶、147 题，review_status=approved 但未发布）
  2. scripts.apply_question_audit --report audit-v2-dl-r4-final.json --source deep-learning.json
     --data-dir .tmp/r4-dl/db --apply --update-source
     （只按 v2 审核报告发布本批新题；内容哈希差异时生成 version 2 并发布）
  3. scripts.r4.dl_build_course --stamp-only（同步章节内 questions 副本，保证顶层与章节一致）
  4. scripts.import_course_incremental --verify-only（49 叶、gaps 空）
  5. 自定义 SQL 校验：gate、课程可见性、章节/叶数、每叶发布数 >=3、每叶题型 >=2、
     发布增量与报告 approved 一致、无孤儿引用、L1/L2 内容非空、来源登记。
证据写入 docs/redesign/第二轮整改/R4_证据/dl/。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.dl_common import (AUDIT_DIR, COURSE_FILE, COURSE_ID, DB_DIR, EVIDENCE, ROOT,
                                  WORK, load_json, write_json)

PY = sys.executable
NEW_QUESTION_ID = re.compile(r'^dl-c\d{2}-n\d{2}-q\d+$')


def run(command, description, allow_failure=False):
    print('$', ' '.join(str(x) for x in command), flush=True)
    result = subprocess.run([str(x) for x in command], cwd=str(ROOT), capture_output=True, text=True,
                            encoding='utf-8', timeout=3600)
    print(description, 'exit', result.returncode, flush=True)
    if result.returncode != 0 and not allow_failure:
        print(result.stdout[-4000:])
        print(result.stderr[-4000:])
        raise SystemExit('step failed: ' + description)
    return result


def parse_json_stdout(text):
    start = text.find('{')
    if start < 0:
        return {'raw': text[-3000:]}
    try:
        return json.loads(text[start:])
    except ValueError:
        return {'raw': text[-3000:]}


def connect():
    connection = sqlite3.connect(str(DB_DIR / 'workspace.sqlite'))
    connection.row_factory = sqlite3.Row
    return connection


def baseline_counts():
    db = connect()
    try:
        return {
            'published': db.execute("SELECT COUNT(*) c FROM question_publications WHERE status='published'").fetchone()['c'],
            'questions': db.execute('SELECT COUNT(*) c FROM questions').fetchone()['c'],
            'questionVersions': db.execute('SELECT COUNT(*) c FROM question_versions').fetchone()['c'],
            'attempts': db.execute('SELECT COUNT(*) c FROM attempts').fetchone()['c'],
            'courses': db.execute('SELECT COUNT(*) c FROM course_catalog').fetchone()['c'],
        }
    finally:
        db.close()


def custom_checks(course_payload, report_payload, baseline):
    db = connect()
    try:
        meta = {row['key']: row['value'] for row in db.execute('SELECT key,value FROM meta').fetchall()}
        gate = json.loads(meta.get('qa:gate-version') or '{}')
        course = db.execute('SELECT * FROM course_catalog WHERE id=?', (COURSE_ID,)).fetchone()
        chapters = db.execute("SELECT id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NULL ORDER BY sort",
                              (COURSE_ID,)).fetchall()
        leaves = db.execute("SELECT id,title,content_l1,content_l2,goals_json,source_ref FROM knowledge_nodes "
                            "WHERE course_id=? AND parent_id IS NOT NULL ORDER BY id", (COURSE_ID,)).fetchall()
        published_rows = db.execute(
            "SELECT q.id,v.type,v.content_hash,v.version,q.current_version,v.review_status,v.license_status,qk.node_id "
            "FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
            "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
            "AND p.question_version=v.version AND p.content_hash=v.content_hash "
            "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
            "WHERE q.status='active' AND qk.node_id LIKE 'dl-%' ORDER BY q.id").fetchall()
        per_node, per_node_types = {}, {}
        for row in published_rows:
            per_node[row['node_id']] = per_node.get(row['node_id'], 0) + 1
            per_node_types.setdefault(row['node_id'], {}).setdefault(row['type'], 0)
            per_node_types[row['node_id']][row['type']] += 1
        leaf_ids = [row['id'] for row in leaves]
        gaps = {node_id: per_node.get(node_id, 0) for node_id in leaf_ids if per_node.get(node_id, 0) < 3}
        single_type = {node_id: types for node_id, types in per_node_types.items() if len(types) < 2}
        content_gaps = [row['id'] for row in leaves
                        if len(row['content_l1'] or '') < 120 or len(row['content_l2'] or '') < 300
                        or not json.loads(row['goals_json'] or '[]')]
        report_approved = {record['id'] for record in report_payload.get('questions') or []
                           if record.get('verdict') == 'approved'}
        published_ids = {row['id'] for row in published_rows}
        missing_report = sorted(report_approved - published_ids)
        unexpected = sorted(published_ids - {q['id'] for q in course_payload.get('questions') or []})
        total_published = db.execute("SELECT COUNT(*) c FROM question_publications WHERE status='published'").fetchone()['c']
        audits_approved = db.execute("SELECT COUNT(*) c FROM question_audits WHERE verdict='approved' AND question_id LIKE 'dl-%'").fetchone()['c']
        orphans = {
            'questionKnowledge': db.execute("SELECT COUNT(*) c FROM question_knowledge qk LEFT JOIN knowledge_nodes k "
                                            "ON k.id=qk.node_id WHERE k.id IS NULL").fetchone()['c'],
            'knowledgeRelations': db.execute("SELECT COUNT(*) c FROM knowledge_relations r LEFT JOIN knowledge_nodes k "
                                             "ON k.id=r.from_node WHERE k.id IS NULL").fetchone()['c'],
            'resourceLinks': db.execute("SELECT COUNT(*) c FROM resource_links r LEFT JOIN knowledge_nodes k "
                                        "ON k.id=r.node_id WHERE k.id IS NULL").fetchone()['c'],
        }
        resource_links = db.execute("SELECT COUNT(*) c FROM resource_links r JOIN knowledge_nodes k ON k.id=r.node_id "
                                    "WHERE k.course_id=?", (COURSE_ID,)).fetchone()['c']
        sources = [dict(row) for row in db.execute(
            "SELECT id,title,license_status FROM content_sources WHERE id IN "
            "('src-d2l','src-mit-6-s191','src-pytorch','src-cs231n') ORDER BY id").fetchall()]
        type_counts = {}
        for row in published_rows:
            type_counts[row['type']] = type_counts.get(row['type'], 0) + 1
        result = {
            'gate': gate.get('version'),
            'course': dict(course) if course else None,
            'courseVisible': bool(course and course['visibility'] == 'public' and course['status'] == 'published'
                                  and course['kind'] == 'platform_course'),
            'chapters': [dict(row) for row in chapters],
            'chapterCount': len(chapters),
            'leafCount': len(leaves),
            'leafIds': leaf_ids,
            'unexpectedLeafIds': [node_id for node_id in leaf_ids if not re.match(r'^dl-c\d{2}-n\d{2}$', node_id)],
            'publishedByNode': per_node,
            'typesByNode': per_node_types,
            'publishedTypeCounts': type_counts,
            'gaps': gaps,
            'singleTypeNodes': single_type,
            'contentGaps': content_gaps,
            'publishedTotals': {
                'published': total_published,
                'questions': db.execute('SELECT COUNT(*) c FROM questions').fetchone()['c'],
                'questionVersions': db.execute('SELECT COUNT(*) c FROM question_versions').fetchone()['c'],
                'attempts': db.execute('SELECT COUNT(*) c FROM attempts').fetchone()['c'],
            },
            'reportApproved': len(report_approved),
            'reportApprovedPublished': len(report_approved & published_ids),
            'reportApprovedMissing': missing_report,
            'publishedNotInCourseJson': unexpected,
            'auditsApproved': audits_approved,
            'courseQuestionIds': len([q for q in course_payload.get('questions') or [] if NEW_QUESTION_ID.match(q['id'])]),
            'orphans': orphans,
            'resourceLinks': resource_links,
            'sources': sources,
        }
        expected = baseline['published'] + len(report_approved & published_ids)
        result['publishedDelta'] = {'baseline': baseline['published'], 'expected': expected,
                                    'actual': total_published, 'newlyPublished': total_published - baseline['published']}
        result['ok'] = (result['gate'] == 'qa-v2.0' and result['chapterCount'] == 10
                        and result['leafCount'] == 49 and not gaps and not single_type
                        and not content_gaps and not missing_report and not unexpected
                        and result['courseVisible'] and not result['unexpectedLeafIds']
                        and not any(orphans.values()) and total_published == expected
                        and result['courseQuestionIds'] == 147)
        return result
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fresh', action='store_true', help='先从交付库复制副本并记录基线')
    parser.add_argument('--skip-import', action='store_true')
    parser.add_argument('--skip-apply', action='store_true')
    parser.add_argument('--skip-stamp', action='store_true')
    options = parser.parse_args(argv)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    steps = {}
    if options.fresh:
        source = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
        shutil.copy2(source, DB_DIR / 'workspace.sqlite')
        baseline = baseline_counts()
        write_json(WORK / 'baseline-db.json', baseline)
        steps['databaseCopy'] = {'from': str(source.relative_to(ROOT)), 'to': str((DB_DIR / 'workspace.sqlite').relative_to(ROOT)),
                                 'baseline': baseline}
        print('baseline:', baseline, flush=True)
    else:
        baseline = load_json(WORK / 'baseline-db.json')
        steps['databaseCopy'] = {'reused': True, 'baseline': baseline}
    course_payload = load_json(COURSE_FILE)
    approved = [q for q in course_payload.get('questions') or []
                if (q.get('review') or {}).get('status') == 'approved_v2']
    if len(approved) != len(course_payload.get('questions') or []):
        raise SystemExit('course JSON contains non-approved questions; refusing to import')
    if not options.skip_import:
        result = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', str(COURSE_FILE),
                      '--data-dir', str(DB_DIR), '--apply'], 'incremental import')
        steps['incrementalImport'] = parse_json_stdout(result.stdout)
    if not options.skip_apply:
        report_path = AUDIT_DIR / 'audit-v2-dl-r4-final.json'
        result = run([PY, '-m', 'scripts.apply_question_audit', '--report', str(report_path),
                      '--source', str(COURSE_FILE), '--data-dir', str(DB_DIR), '--apply', '--update-source'],
                     'apply v2 audit')
        steps['applyAudit'] = parse_json_stdout(result.stdout)
    if not options.skip_stamp:
        result = run([PY, '-m', 'scripts.r4.dl_build_course', '--stamp-only'], 'stamp chapter questions')
        steps['stamp'] = parse_json_stdout(result.stdout)
    verify = run([PY, '-m', 'scripts.import_course_incremental', '--course-file', str(COURSE_FILE),
                  '--data-dir', str(DB_DIR), '--verify-only'], 'verify-only', allow_failure=True)
    steps['verifyOnly'] = parse_json_stdout(verify.stdout)
    course_payload = load_json(COURSE_FILE)
    report_payload = load_json(AUDIT_DIR / 'audit-v2-dl-r4-final.json')
    checks = custom_checks(course_payload, report_payload, baseline)
    steps['customChecks'] = checks
    steps['baseline'] = baseline
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    write_json(EVIDENCE / 'dl_verify_final.json', steps)
    lines = [
        'course=' + COURSE_ID,
        'gate=' + str(checks['gate']),
        'chapters=' + str(checks['chapterCount']),
        'leaves=' + str(checks['leafCount']),
        'gaps=' + json.dumps(checks['gaps'], ensure_ascii=False),
        'singleTypeNodes=' + json.dumps(checks['singleTypeNodes'], ensure_ascii=False),
        'contentGaps=' + json.dumps(checks['contentGaps'], ensure_ascii=False),
        'publishedTotals=' + json.dumps(checks['publishedTotals'], ensure_ascii=False),
        'publishedDelta=' + json.dumps(checks['publishedDelta'], ensure_ascii=False),
        'reportApproved=' + str(checks['reportApproved']),
        'reportApprovedPublished=' + str(checks['reportApprovedPublished']),
        'verifyOnly=' + json.dumps(steps['verifyOnly'], ensure_ascii=False),
        'ok=' + str(checks['ok']),
    ]
    (EVIDENCE / 'dl_verify_final.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    write_json(WORK / 'verify-final.json', steps)
    summary = {key: checks[key] for key in ('ok', 'gate', 'chapterCount', 'leafCount', 'gaps',
                                            'singleTypeNodes', 'contentGaps', 'reportApproved',
                                            'reportApprovedPublished', 'publishedTypeCounts',
                                            'publishedDelta')}
    summary['verifyOnly'] = steps['verifyOnly']
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if checks['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
