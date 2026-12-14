"""R4 408 single-choice expansion (task-9).

Authorship data lives in .tmp/r4-408s/authored/{co,os,cn}.json; this tool checks it
locally (structural / deterministic / verification / near-duplicate), writes the
stable candidate file backend/xueya/data/redesign/r4-408-singles-candidates.json,
runs the real qa-v2 audit per subject (isolated report files), applies audit
verdicts to the candidates, and reports recorded API token usage.

Only the candidate file is written outside .tmp; bank / course JSON / delivery DB
are never touched here.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.question_audit import (  # noqa: E402
    content_hash, deterministic_check, structural_check,
)
from backend.xueya.exam_verifiers import verify_question  # noqa: E402
from backend.xueya.common import digest  # noqa: E402

DATA = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'
AUDIT_DIR = DATA / 'audit'
WORK = ROOT / '.tmp' / 'r4-408s'
AUTHORED = WORK / 'authored'
BATCHES = WORK / 'batches'
CANDIDATES = DATA / 'r4-408-singles-candidates.json'
BANK = DATA / 'exam408-generated.json'
PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')

SUBJECTS = {
    'co': {'subject': '计算机组成原理', 'prefix': 'r4s-co-s'},
    'os': {'subject': '操作系统', 'prefix': 'r4s-os-s'},
    'cn': {'subject': '计算机网络', 'prefix': 'r4s-cn-s'},
}
COMMON = {'type': 'single', 'scene': 'exam408', 'sourceType': 'ai_original',
          'licenseStatus': 'original', 'visibility': 'public_fixed', 'questionVersion': 1}
ALLOWED_DIFFICULTY = ('中等', '较难')


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def load_authored():
    records = []
    for code, meta in SUBJECTS.items():
        path = AUTHORED / (code + '.json')
        if not path.exists():
            continue
        payload = load_json(path)
        for question in payload.get('questions') or []:
            record = dict(COMMON)
            record.update({key: question.get(key) for key in
                           ('id', 'topic', 'prompt', 'options', 'answer', 'explanation', 'difficulty')})
            record['subject'] = meta['subject']
            if question.get('verification'):
                record['verification'] = question['verification']
            records.append(record)
    return records


def _normal(text):
    return re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]', '', str(text or ''))


def _grams(text, size=2):
    text = _normal(text)
    return {text[index:index + size] for index in range(max(0, len(text) - size + 1))}


def _jaccard(left, right):
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def near_duplicates(records):
    bank = load_json(BANK).get('questions') or []
    bank_grams = [(_grams(q.get('prompt')), q.get('id'), q.get('subject')) for q in bank]
    flagged = []
    for index, record in enumerate(records):
        grams = _grams(record.get('prompt'))
        worst = (0.0, '', '')
        for value, bank_id, subject in bank_grams:
            score = _jaccard(grams, value)
            if score > worst[0]:
                worst = (score, bank_id, subject)
        for other in records[index + 1:]:
            if other.get('subject') != record.get('subject'):
                continue
            score = _jaccard(grams, _grams(other.get('prompt')))
            if score > worst[0]:
                worst = (score, other.get('id'), 'new')
        if worst[0] >= 0.55:
            flagged.append({'id': record.get('id'), 'similarity': round(worst[0], 3),
                            'nearest': worst[1], 'kind': worst[2]})
    return flagged


def local_check(records):
    problems, warnings = [], []
    ids = [record['id'] for record in records]
    if len(set(ids)) != len(ids):
        problems.append('duplicate-ids')
    for record in records:
        qid = record.get('id')
        structural = structural_check(record)
        if not structural.ok:
            problems.append(qid + ' structural:' + ','.join(structural.errors))
        warnings.extend(qid + ' warn:' + item for item in structural.warnings)
        deterministic = deterministic_check(record)
        if deterministic.get('status') == 'fail':
            problems.append(qid + ' deterministic:' + str(deterministic.get('reason')))
        if record.get('verification'):
            verification = verify_question(record)
            if verification.get('status') != 'pass':
                problems.append(qid + ' verification:' + str(verification.get('reason')))
        if record.get('difficulty') not in ALLOWED_DIFFICULTY:
            problems.append(qid + ' difficulty:' + str(record.get('difficulty')))
        if not str(record.get('topic') or '').strip():
            problems.append(qid + ' missing-topic')
        options = record.get('options') or []
        if len(options) != 4 or len({_normal(option) for option in options}) != 4:
            problems.append(qid + ' options-not-four-unique')
        answer = record.get('answer')
        if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < 4:
            problems.append(qid + ' answer-invalid')
        if len(str(record.get('explanation') or '')) < 20:
            problems.append(qid + ' explanation-too-short')
    distribution = {}
    for record in records:
        distribution[record.get('subject')] = distribution.get(record.get('subject'), {})
        key = str(record.get('answer'))
        distribution[record.get('subject')][key] = distribution[record.get('subject')].get(key, 0) + 1
    return {'problems': problems, 'warnings': warnings,
            'answerDistribution': distribution, 'total': len(records)}


def build_candidates(records, previous=None):
    previous = previous or {}
    for record in records:
        qid = record['id']
        digest = content_hash(record)
        old = previous.get(qid)
        if old and old.get('audit') and old.get('audit', {}).get('contentHash') == digest:
            record['review'] = old.get('review')
            record['audit'] = old.get('audit')
        else:
            record['review'] = {'status': 'candidate_v2', 'method': 'authored-qa-v2',
                                'rulesVersion': 'qa-v2.0'}
    counts = {}
    for code, meta in SUBJECTS.items():
        subset = [record for record in records if record['subject'] == meta['subject']]
        counts[code] = {
            'subject': meta['subject'], 'total': len(subset),
            'approved': sum(1 for record in subset if (record.get('review') or {}).get('status') == 'approved_v2'),
            'rejected': sum(1 for record in subset if (record.get('review') or {}).get('status') == 'rejected_v2'),
            'pending': sum(1 for record in subset if (record.get('review') or {}).get('status') == 'candidate_v2'),
        }
    return {'version': 'r4-408-singles-20261213', 'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            'description': 'R4 408 单选扩容（CO/OS/CN 各约 30 道原创题，qa-v2 审核后仅 approved 可合并）',
            'counts': counts, 'questions': records}


def prepare():
    records = load_authored()
    check = local_check(records)
    duplicates = near_duplicates(records)
    previous = {}
    if CANDIDATES.exists():
        previous = {question['id']: question for question in load_json(CANDIDATES).get('questions') or []}
    payload = build_candidates(records, previous)
    payload['localCheck'] = check
    payload['nearDuplicates'] = duplicates
    write_json(CANDIDATES, payload)
    print(json.dumps({'candidates': str(CANDIDATES), 'total': len(records),
                      'problems': check['problems'], 'warnings': check['warnings'][:20],
                      'answerDistribution': check['answerDistribution'],
                      'nearDuplicates': duplicates,
                      'counts': payload['counts']}, ensure_ascii=False, indent=1))
    return payload


def audit(code, ids=None, suffix=None, batch_size=2, workers=2):
    meta = SUBJECTS[code]
    prepared = load_json(CANDIDATES) if CANDIDATES.exists() else prepare()
    wanted = None if ids is None else set(ids.split(','))
    selected = [question for question in prepared.get('questions') or []
                if question['subject'] == meta['subject'] and (wanted is None or question['id'] in wanted)]
    if not selected:
        raise SystemExit('no candidates selected for ' + code)
    stamp = time.strftime('%H%M%S')
    batch_path = BATCHES / (code + '-audit-' + stamp + '.json')
    write_json(batch_path, {'questions': selected})
    name = suffix or code
    report = AUDIT_DIR / ('audit-v2-r4s-' + name + '.json')
    command = [PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(batch_path),
               '--batch-size', str(batch_size), '--workers', str(workers), '--out', str(report)]
    print(json.dumps({'command': command, 'questions': len(selected)}, ensure_ascii=False))
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=7200)
    tail = [line for line in (result.stdout or '').strip().splitlines() if line.strip()]
    print(json.dumps({'returncode': result.returncode, 'summary': tail[-1] if tail else '',
                      'stderr': (result.stderr or '')[-1500:]}, ensure_ascii=False, indent=1))
    if result.returncode != 0:
        raise SystemExit('audit failed for ' + code)
    return report


def apply_reports(paths):
    payload = load_json(CANDIDATES)
    questions = {question['id']: question for question in payload.get('questions') or []}
    reports, stale = [], []
    for path in paths:
        report = load_json(path)
        reports.append({'report': Path(path).name, 'total': report.get('total'),
                        'approved': report.get('approved'), 'rejected': report.get('rejected')})
        for record in report.get('questions') or []:
            question = questions.get(record.get('id'))
            if question is None:
                continue
            question_hash = content_hash(question)
            if record.get('contentHash') != question_hash:
                stale.append({'id': record['id'], 'report': Path(path).name})
                question['review'] = {'status': 'candidate_v2', 'method': 'content-changed-since-audit',
                                      'rulesVersion': 'qa-v2.0'}
                question.pop('audit', None)
                continue
            approved = record.get('verdict') == 'approved'
            audit_version = record.get('auditVersion') or report.get('auditVersion') or 'qa-v2.0'
            audit_id = 'audit-' + digest([record['id'], record.get('questionVersion'),
                                          question_hash, audit_version])[:40]
            question['review'] = {'status': 'approved_v2' if approved else 'rejected_v2',
                                  'method': 'qa-v2-independent+semantic', 'auditVersion': audit_version,
                                  'auditId': audit_id, 'rulesVersion': 'rules-2026-12-13'}
            question['audit'] = {'auditVersion': audit_version, 'auditId': audit_id,
                                 'contentHash': question_hash,
                                 'verdict': record.get('verdict'), 'model': record.get('model') or report.get('model'),
                                 'failureReasons': record.get('failureReasons') or [],
                                 'auditedAt': report.get('generatedAt'), 'report': Path(path).name}
    counts = {}
    for code, meta in SUBJECTS.items():
        subset = [question for question in questions.values() if question['subject'] == meta['subject']]
        counts[code] = {'total': len(subset),
                        'approved': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'approved_v2'),
                        'rejected': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'rejected_v2'),
                        'pending': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'candidate_v2')}
    payload['auditReports'] = reports
    payload['counts'] = counts
    payload['generatedAt'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    write_json(CANDIDATES, payload)
    rejected = [{'id': question['id'], 'subject': question['subject'],
                 'reasons': (question.get('audit') or {}).get('failureReasons')}
                for question in questions.values() if (question.get('review') or {}).get('status') == 'rejected_v2']
    print(json.dumps({'counts': counts, 'stale': stale, 'rejected': rejected},
                     ensure_ascii=False, indent=1))


def status():
    payload = load_json(CANDIDATES)
    print(json.dumps({'counts': payload.get('counts'), 'auditReports': payload.get('auditReports'),
                      'localCheck': payload.get('localCheck'),
                      'nearDuplicates': payload.get('nearDuplicates')}, ensure_ascii=False, indent=1))


def tokens():
    log = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
    totals = {'calls': 0, 'cached': 0, 'promptTokens': 0, 'completionTokens': 0, 'totalTokens': 0}
    stages = {}
    if log.exists():
        for line in log.read_text(encoding='utf-8').splitlines():
            try:
                record = json.loads(line)
            except Exception:
                continue
            purpose = str(record.get('purpose') or '')
            if not purpose.startswith('qa2:') or 'r4s-' not in purpose:
                continue
            totals['calls'] += 1
            if record.get('cached'):
                totals['cached'] += 1
            usage = record.get('usage') or {}
            totals['promptTokens'] += int(usage.get('prompt_tokens') or 0)
            totals['completionTokens'] += int(usage.get('completion_tokens') or 0)
            totals['totalTokens'] += int(usage.get('total_tokens') or 0)
            stage = purpose.split(':')[1] if ':' in purpose else ''
            entry = stages.setdefault(stage, {'calls': 0, 'promptTokens': 0, 'completionTokens': 0})
            entry['calls'] += 1
            entry['promptTokens'] += int(usage.get('prompt_tokens') or 0)
            entry['completionTokens'] += int(usage.get('completion_tokens') or 0)
    print(json.dumps({'totals': totals, 'stages': stages, 'model': 'mimo-v2.6-pro',
                      'cost': 'unknown'}, ensure_ascii=False, indent=1))


def merge_reports(paths):
    records = {}
    sources = []
    for path in paths:
        report = load_json(path)
        sources.append({'report': Path(path).name, 'total': report.get('total'),
                        'approved': report.get('approved'), 'rejected': report.get('rejected')})
        for record in report.get('questions') or []:
            records[record['id']] = record
    payload = {'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
               'model': 'mimo-v2.6-pro', 'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'total': len(records),
               'approved': sum(1 for record in records.values() if record.get('verdict') == 'approved'),
               'rejected': sum(1 for record in records.values() if record.get('verdict') != 'approved'),
               'note': 'R4 408 singles: latest record per question id from the listed reports',
               'sources': sources, 'questions': list(records.values())}
    target = AUDIT_DIR / 'audit-v2-r4s-merged.json'
    write_json(target, payload)
    print(json.dumps({'merged': str(target), 'total': payload['total'],
                      'approved': payload['approved'], 'rejected': payload['rejected'],
                      'sources': sources}, ensure_ascii=False, indent=1))


def stats():
    payload = load_json(CANDIDATES)
    questions = payload.get('questions') or []
    summary = {'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'total': len(questions),
               'bySubject': {}, 'auditReports': payload.get('auditReports') or [],
               'localCheck': payload.get('localCheck') or {}, 'nearDuplicates': payload.get('nearDuplicates') or []}
    for code, meta in SUBJECTS.items():
        subset = [question for question in questions if question['subject'] == meta['subject']]
        topics, difficulty, answers = {}, {}, {}
        for question in subset:
            topics[question.get('topic') or ''] = topics.get(question.get('topic') or '', 0) + 1
            difficulty[question.get('difficulty') or ''] = difficulty.get(question.get('difficulty') or '', 0) + 1
            answers[str(question.get('answer'))] = answers.get(str(question.get('answer')), 0) + 1
        lengths = [len(str(question.get('explanation') or '')) for question in subset]
        summary['bySubject'][code] = {
            'subject': meta['subject'], 'total': len(subset),
            'approved': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'approved_v2'),
            'rejected': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'rejected_v2'),
            'pending': sum(1 for q in subset if (q.get('review') or {}).get('status') == 'candidate_v2'),
            'verification': [q['id'] for q in subset if q.get('verification')],
            'topics': topics, 'difficulty': difficulty, 'answers': answers,
            'explanationChars': {'min': min(lengths) if lengths else 0,
                                 'max': max(lengths) if lengths else 0,
                                 'avg': round(sum(lengths) / len(lengths), 1) if lengths else 0},
        }
    write_json(WORK / 'stats.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--audit', default='', help='co|os|cn')
    parser.add_argument('--ids', default='')
    parser.add_argument('--suffix', default='')
    parser.add_argument('--batch-size', type=int, default=2)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--apply', nargs='*', default=[])
    parser.add_argument('--merge', nargs='*', default=[])
    parser.add_argument('--stats', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--tokens', action='store_true')
    options = parser.parse_args(argv)
    if options.check:
        prepare()
    if options.audit:
        audit(options.audit, ids=options.ids or None, suffix=options.suffix or None,
              batch_size=options.batch_size, workers=options.workers)
    if options.apply:
        apply_reports(options.apply)
    if options.merge:
        merge_reports(options.merge)
    if options.stats:
        stats()
    if options.status:
        status()
    if options.tokens:
        tokens()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
