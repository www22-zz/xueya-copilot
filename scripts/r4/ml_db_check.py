# -*- coding: utf-8 -*-
"""R4 机器学习课程 DB 副本核验（自有副本 .tmp/r4-ml/db）。

用法：
  python -m scripts.r4.ml_db_check --data-dir .tmp/r4-ml/db --out docs/redesign/第二轮整改/R4_证据/ml/ml_db_checks.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

COURSE_ID = 'course-machine-learning'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', default=str(Path('.tmp') / 'r4-ml' / 'db'))
    parser.add_argument('--out', default='')
    options = parser.parse_args(argv)
    db = sqlite3.connect(str(Path(options.data_dir) / 'workspace.sqlite'))
    db.row_factory = sqlite3.Row

    def one(sql, args=()):
        row = db.execute(sql, args).fetchone()
        return dict(row) if row else {}

    def all_rows(sql, args=()):
        return [dict(row) for row in db.execute(sql, args)]

    published_rows = db.execute(
        "SELECT qk.node_id, COUNT(DISTINCT q.id) AS n FROM questions q "
        "JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
        "JOIN question_publications p ON p.question_id=q.id AND p.status='published' "
        " AND p.question_version=v.version AND p.content_hash=v.content_hash "
        "JOIN question_knowledge qk ON qk.question_id=q.id AND qk.question_version=q.current_version "
        "JOIN knowledge_nodes k ON k.id=qk.node_id "
        "WHERE k.course_id=? AND q.status='active' AND v.review_status='approved' "
        "GROUP BY qk.node_id", (COURSE_ID,)).fetchall()
    per_leaf = {row['node_id']: row['n'] for row in published_rows}
    leaves = [dict(row) for row in db.execute(
        "SELECT id,title FROM knowledge_nodes WHERE course_id=? AND parent_id IS NOT NULL ORDER BY id", (COURSE_ID,))]
    gaps = {leaf['id']: per_leaf.get(leaf['id'], 0) for leaf in leaves if per_leaf.get(leaf['id'], 0) < 3}
    out = {
        'courseId': COURSE_ID,
        'gate': one("SELECT value FROM meta WHERE key LIKE '%gate%'"),
        'course': one("SELECT id,name,kind,visibility,status,category FROM course_catalog WHERE id=?", (COURSE_ID,)),
        'courseCount': one("SELECT COUNT(*) AS n FROM course_catalog")['n'],
        'otherCourses': all_rows("SELECT id,name,status FROM course_catalog WHERE id<>? ORDER BY id", (COURSE_ID,)),
        'graphNodes': one("SELECT COUNT(*) AS n FROM knowledge_nodes WHERE course_id=?", (COURSE_ID,))['n'],
        'chapters': one("SELECT COUNT(*) AS n FROM knowledge_nodes WHERE course_id=? AND parent_id IS NULL", (COURSE_ID,))['n'],
        'leaves': len(leaves),
        'publishedQuestions': one(
            "SELECT COUNT(DISTINCT q.id) AS n FROM questions q JOIN question_versions v "
            "ON v.question_id=q.id AND v.version=q.current_version JOIN question_publications p "
            "ON p.question_id=q.id AND p.status='published' AND p.question_version=v.version "
            "AND p.content_hash=v.content_hash WHERE q.id LIKE 'ml-%' AND q.status='active'")['n'],
        'activeQuestions': one("SELECT COUNT(*) AS n FROM questions WHERE id LIKE 'ml-%' AND status='active'")['n'],
        'quarantinedQuestions': one("SELECT COUNT(*) AS n FROM questions WHERE id LIKE 'ml-%' AND status<>'active'")['n'],
        'questionVersionRows': one("SELECT COUNT(*) AS n FROM question_versions WHERE question_id LIKE 'ml-%'")['n'],
        'publicationRows': one("SELECT COUNT(*) AS n FROM question_publications WHERE question_id LIKE 'ml-%' AND status='published'")['n'],
        'auditRows': one("SELECT COUNT(*) AS n FROM question_audits WHERE question_id LIKE 'ml-%'")['n'],
        'auditVerdicts': all_rows("SELECT verdict,COUNT(*) AS n FROM question_audits WHERE question_id LIKE 'ml-%' GROUP BY verdict"),
        'currentVersionReviewStatus': all_rows(
            "SELECT v.review_status, COUNT(*) AS n FROM questions q JOIN question_versions v "
            "ON v.question_id=q.id AND v.version=q.current_version WHERE q.id LIKE 'ml-%' GROUP BY v.review_status"),
        'byType': all_rows("SELECT v.type, COUNT(*) AS n FROM questions q JOIN question_versions v "
                           "ON v.question_id=q.id AND v.version=q.current_version WHERE q.id LIKE 'ml-%' GROUP BY v.type"),
        'perLeafPublished': per_leaf,
        'minPerLeaf': min(per_leaf.values()) if per_leaf else 0,
        'maxPerLeaf': max(per_leaf.values()) if per_leaf else 0,
        'coverageGapsUnder3': gaps,
        'resources': one("SELECT COUNT(*) AS n FROM resource_links WHERE course_id=?", (COURSE_ID,))['n'],
        'sources': all_rows("SELECT id,title,license_status FROM content_sources WHERE id IN "
                            "('src-stanford-cs229','src-mit-6-036','src-sklearn','src-islr') ORDER BY id"),
        'orphanQuestionKnowledge': one("SELECT COUNT(*) AS n FROM question_knowledge qk LEFT JOIN knowledge_nodes k "
                                       "ON k.id=qk.node_id WHERE k.id IS NULL")['n'],
        'otherCourseQuestionsUnchanged': one("SELECT COUNT(*) AS n FROM questions WHERE id NOT LIKE 'ml-%'")['n'],
    }
    if options.out:
        path = Path(options.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({key: out[key] for key in ('course', 'graphNodes', 'chapters', 'leaves', 'publishedQuestions',
                                                'activeQuestions', 'questionVersionRows', 'publicationRows',
                                                'auditRows', 'auditVerdicts', 'minPerLeaf', 'maxPerLeaf',
                                                'coverageGapsUnder3', 'orphanQuestionKnowledge', 'courseCount')},
                     ensure_ascii=False, indent=1))
    return 0 if not gaps and out['publishedQuestions'] == 155 and out['activeQuestions'] == 155 else 1


if __name__ == '__main__':
    raise SystemExit(main())
