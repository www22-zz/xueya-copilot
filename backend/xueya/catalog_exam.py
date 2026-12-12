"""Catalog-based standard exam service (stage 06 core).

Standard papers are assembled only from approved, original, public catalog questions.
Answers/rubrics are stored separately and are never returned before submission. Server
time owns the deadline; refresh/reconnect clients receive remaining seconds.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .catalog import CatalogRepository
from .common import AppError, digest, dumps, identifier, require, utc_now
from .objective_questions import grade as grade_objective

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT_FILE = Path(__file__).with_name('data') / 'redesign' / 'exam408-blueprint-standard-v1.json'


def load_blueprint():
    return json.loads(BLUEPRINT_FILE.read_text(encoding='utf-8'))


class CatalogExamService:
    def __init__(self, db):
        self.db = db
        self.repo = CatalogRepository(db).ensure_schema()

    def _pool(self):
        rows = self.db.all("SELECT q.id,v.subject,v.type,v.prompt,v.options_json,v.parts_json,v.answer_json,v.explanation,"
                           "q.current_version FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version "
                           "WHERE q.status='active' AND q.visibility='public_fixed' AND q.scene IN ('exam408','course') "
                           "AND v.subject IN ('数据结构','计算机组成原理','操作系统','计算机网络') "
                           "AND v.review_status='approved' AND v.license_status IN ('original','authorized','public_domain','cc_by','cc_by_sa')")
        return rows

    def create_standard(self, owner_id, *, seed=None):
        blueprint = load_blueprint()
        seed = str(seed or utc_now())
        pool = self._pool()
        if not pool:
            raise AppError('EXAM_POOL_INSUFFICIENT')
        selected = []
        used = set()
        for subject, quota in blueprint['subjects'].items():
            singles = [row for row in pool if row['subject'] == subject and row['type'] == 'single']
            comps = [row for row in pool if row['subject'] == subject and row['type'] == 'short'
                     and row['parts_json'] and sum(part.get('points') or 0 for part in json.loads(row['parts_json'])) == quota['comprehensiveScore']]
            singles.sort(key=lambda row: digest([seed, row['id']]))
            comps.sort(key=lambda row: digest([seed, row['id'], 'c']))
            need_single, need_comp = quota['single'], quota['comprehensive']
            if len(singles) < need_single or len(comps) < need_comp:
                raise AppError('EXAM_POOL_INSUFFICIENT')
            for row in singles:
                if len([x for x in selected if x['subject'] == subject and x['type'] == 'single']) >= need_single:
                    break
                if row['id'] in used:
                    continue
                used.add(row['id'])
                selected.append({**row, 'points': quota['singleScore']})
            for row in comps:
                if len([x for x in selected if x['subject'] == subject and x['type'] == 'short']) >= need_comp:
                    break
                if row['id'] in used:
                    continue
                used.add(row['id'])
                selected.append({**row, 'points': quota['comprehensiveScore']})
        if len(selected) != blueprint['questionCount']:
            raise AppError('EXAM_POOL_INSUFFICIENT')
        paper_id = 'paper-' + digest([owner_id, seed, [row['id'] for row in selected]])[:40]
        if self.db.one('SELECT id FROM papers WHERE id=?', (paper_id,)):
            raise AppError('EXAM_EXISTS')
        total = sum(row['points'] for row in selected)
        require(total == blueprint['totalScore'], 'INVALID_BLUEPRINT_TOTAL')
        snapshot_hash = digest([{'id': row['id'], 'version': row['current_version']} for row in selected])
        created = utc_now()
        with self.db.transaction():
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, blueprint['id'], 'standard', None, owner_id, 'ready', total,
                             blueprint['durationMinutes'], snapshot_hash, dumps({'seed': seed, 'blueprintVersion': blueprint['version']}),
                             created, created, 1))
            for position, row in enumerate(selected, start=1):
                parts = json.loads(row['parts_json']) if row['parts_json'] else None
                body = {'id': row['id'], 'type': row['type'], 'prompt': row['prompt'],
                        'subject': row['subject'], 'options': json.loads(row['options_json']) if row['options_json'] else None,
                        'parts': [{'id': part.get('id'), 'label': part.get('label'), 'points': part.get('points')} for part in parts] if parts else None}
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, position, row['id'], row['current_version'], row['points'], dumps(body)))
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, row['id'], row['answer_json'], row['parts_json']))
        return self.get(owner_id, paper_id)

    def _paper(self, owner_id, paper_id):
        row = self.db.one('SELECT * FROM papers WHERE id=?', (paper_id,))
        require(row is not None, 'PAPER_NOT_FOUND')
        require(row['owner_id'] == owner_id, 'PAPER_FORBIDDEN')
        return row

    def list(self, owner_id):
        rows = self.db.all('SELECT id,mode,status,total_score,duration_minutes,created_at,updated_at,submitted_at,result_json FROM papers WHERE owner_id=? ORDER BY created_at DESC', (owner_id,))
        output = []
        for row in rows:
            result = json.loads(row['result_json']) if row['result_json'] else None
            output.append({key: row[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at', 'updated_at', 'submitted_at')} |
                          {'score': (result or {}).get('score')})
        return output

    def _questions(self, paper_id):
        rows = self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=? ORDER BY position', (paper_id,))
        return [{'position': row['position'], 'questionId': row['question_id'], 'questionVersion': row['question_version'],
                 'points': row['points'], 'body': json.loads(row['body_snapshot'])} for row in rows]

    def get(self, owner_id, paper_id):
        paper = self._paper(owner_id, paper_id)
        payload = {key: paper[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at', 'updated_at', 'submitted_at', 'revision')}
        now = time.time()
        payload['remainingSeconds'] = max(0, int(paper['deadline'] - now)) if paper['status'] == 'running' and paper['deadline'] else None
        payload['questions'] = self._questions(paper_id)
        payload['savedAnswers'] = {}
        if paper['status'] == 'running':
            for row in self.db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,)):
                payload['savedAnswers'][row['question_id']] = json.loads(row['answer_json'])
        payload['answers'] = {}
        if paper['status'] == 'submitted':
            for row in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (paper_id,)):
                payload['answers'][row['question_id']] = {'answer': json.loads(row['answer_json']),
                                                          'rubric': json.loads(row['rubric_json']) if row['rubric_json'] else None}
        payload['result'] = json.loads(paper['result_json']) if paper['result_json'] else None
        return payload

    def start(self, owner_id, paper_id):
        paper = self._paper(owner_id, paper_id)
        require(paper['status'] == 'ready', 'EXAM_ALREADY_STARTED')
        now = int(time.time())
        deadline = now + int(paper['duration_minutes']) * 60
        with self.db.transaction():
            self.db.execute('UPDATE papers SET status=?,started_at=?,deadline=?,revision=revision+1,updated_at=? WHERE id=?',
                            ('running', now, deadline, utc_now(), paper_id))
        return self.get(owner_id, paper_id)

    def save_answers(self, owner_id, paper_id, answers):
        paper = self._paper(owner_id, paper_id)
        require(paper['status'] == 'running', 'EXAM_NOT_STARTED')
        require(isinstance(answers, dict), 'INVALID_ANSWERS')
        valid = {row['question_id'] for row in self.db.all('SELECT question_id FROM paper_questions WHERE paper_id=?', (paper_id,))}
        require(set(answers) <= valid, 'QUESTION_NOT_IN_EXAM')
        now = utc_now()
        with self.db.transaction():
            for question_id, answer in answers.items():
                self.db.execute('INSERT INTO paper_responses(paper_id,question_id,answer_json,updated_at) VALUES(?,?,?,?) '
                                'ON CONFLICT(paper_id,question_id) DO UPDATE SET answer_json=excluded.answer_json,updated_at=excluded.updated_at',
                                (paper_id, question_id, dumps(answer), now))
            self.db.execute('UPDATE papers SET revision=revision+1,updated_at=? WHERE id=?', (now, paper_id))
        return self.get(owner_id, paper_id)

    def submit(self, owner_id, paper_id, self_scores=None):
        paper = self._paper(owner_id, paper_id)
        require(paper['status'] == 'running', 'EXAM_NOT_STARTED')
        rows = self.db.all('SELECT pq.question_id,pq.position,pq.points,pq.body_snapshot,pa.answer_json,pa.rubric_json '
                           'FROM paper_questions pq JOIN paper_answers pa ON pa.paper_id=pq.paper_id AND pa.question_id=pq.question_id '
                           'WHERE pq.paper_id=? ORDER BY pq.position', (paper_id,))
        responses = {row['question_id']: json.loads(row['answer_json']) for row in self.db.all('SELECT question_id,answer_json FROM paper_responses WHERE paper_id=?', (paper_id,))}
        self_scores = self_scores if isinstance(self_scores, dict) else {}
        results = []
        objective = 0.0
        pending = 0.0
        subject_stats = {}
        for row in rows:
            body = json.loads(row['body_snapshot'])
            answer = responses.get(row['question_id'])
            if body.get('type') == 'single':
                correct = None
                score = 0.0
                status = 'graded'
                try:
                    graded = grade_objective({'type': 'single', 'options': body.get('options'), 'answer': json.loads(row['answer_json'])}, answer)
                    correct = graded.get('correct') is True
                    score = float(row['points']) if correct else 0.0
                except AppError:
                    status = 'pending'
                objective += score
            else:
                raw = self_scores.get(row['question_id'])
                if isinstance(raw, (int, float)) and 0 <= float(raw) <= row['points']:
                    score, status = float(raw), 'self-assessed'
                else:
                    score, status = 0.0, 'pending'
                    pending += float(row['points'])
            subject = body.get('subject') or ''
            stats = subject_stats.setdefault(subject, {'score': 0.0, 'maxScore': 0.0, 'pending': 0})
            stats['score'] += score
            stats['maxScore'] += float(row['points'])
            if status == 'pending':
                stats['pending'] += 1
            results.append({'position': row['position'], 'questionId': row['question_id'], 'type': body.get('type'),
                            'points': row['points'], 'score': score, 'status': status,
                            'correct': correct if body.get('type') == 'single' else None,
                            'answer': answer})
        total = round(objective + sum(item['score'] for item in results if item['status'] == 'self-assessed'), 2)
        report = {'score': total, 'maxScore': paper['total_score'], 'objectiveScore': objective,
                  'pendingPoints': pending, 'submittedAt': utc_now(), 'subjectStats': subject_stats,
                  'questions': results}
        with self.db.transaction():
            for item in results:
                attempt_id = 'attempt-' + digest([paper_id, item['questionId']])[:40]
                self.db.execute('INSERT OR REPLACE INTO attempts(id,owner_id,scene,question_id,question_version,paper_id,answer_json,score,max_score,grading_method,grading_status,evidence_json,idempotency_key,created_at) '
                                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (attempt_id, owner_id, 'exam408', item['questionId'], 1, paper_id,
                                 dumps(item.get('answer')), item['score'], item['points'],
                                 'deterministic+self' if item['status'] != 'pending' else 'pending',
                                 item['status'], dumps({'exam': True, 'status': item['status']}), 'exam-submit:' + paper_id + ':' + item['questionId'], utc_now()))
            self.db.execute('UPDATE papers SET status=?,submitted_at=?,result_json=?,revision=revision+1,updated_at=? WHERE id=?',
                            ('submitted', utc_now(), dumps(report), utc_now(), paper_id))
        return self.get(owner_id, paper_id)

    def ai_templates(self):
        rows = self.db.all("SELECT id,mode,status,total_score,duration_minutes,created_at,source_ref FROM papers WHERE owner_id='ai-template' AND mode='ai_original' ORDER BY created_at DESC")
        return [{key: row[key] for key in ('id', 'mode', 'status', 'total_score', 'duration_minutes', 'created_at')} |
                {'source': json.loads(row['source_ref']) if row['source_ref'] else {}} for row in rows]

    def clone_ai_template(self, owner_id, template_id):
        template = self.db.one("SELECT * FROM papers WHERE id=? AND owner_id='ai-template' AND mode='ai_original'", (template_id,))
        require(template is not None, 'AI_TEMPLATE_NOT_FOUND')
        paper_id = 'paper-ai-' + digest([owner_id, template_id, utc_now()])[:36]
        created = utc_now()
        with self.db.transaction():
            self.db.execute('INSERT INTO papers(id,blueprint_id,mode,exam_year,owner_id,status,total_score,duration_minutes,snapshot_hash,source_ref,created_at,updated_at,revision) '
                            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (paper_id, template['blueprint_id'], 'ai_original', None, owner_id, 'ready',
                             template['total_score'], template['duration_minutes'], template['snapshot_hash'],
                             dumps({'templateId': template_id, 'clonedAt': created}), created, created, 1))
            for row in self.db.all('SELECT position,question_id,question_version,points,body_snapshot FROM paper_questions WHERE paper_id=?', (template_id,)):
                self.db.execute('INSERT INTO paper_questions(paper_id,position,question_id,question_version,points,body_snapshot) VALUES(?,?,?,?,?,?)',
                                (paper_id, row['position'], row['question_id'], row['question_version'], row['points'], row['body_snapshot']))
            for row in self.db.all('SELECT question_id,answer_json,rubric_json FROM paper_answers WHERE paper_id=?', (template_id,)):
                self.db.execute('INSERT INTO paper_answers(paper_id,question_id,answer_json,rubric_json) VALUES(?,?,?,?)',
                                (paper_id, row['question_id'], row['answer_json'], row['rubric_json']))
        return self.get(owner_id, paper_id)

    def report(self, owner_id, paper_id):
        paper = self.get(owner_id, paper_id)
        require(paper['status'] == 'submitted', 'EXAM_NOT_SUBMITTED')
        return paper
