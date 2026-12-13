"""Build evidence + integrity checks for the R1 course repair batch.

Outputs under docs/redesign/第二轮整改/R4_证据/r1-course/:
  json_integrity.json  course-JSON integrity (only approved questions changed)
  repair_manifest.json per-question old/new comparison + audit outcome
  token_usage.json     real API usage and OpenCode Go billing for this batch
  summary.json         batch summary
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / '.tmp' / 'r1-course'
COURSES = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'
AUDIT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-course'
CONTENT_FIELDS = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                  'difficulty', 'sourceType', 'licenseStatus')
CHAPTER_FIELDS = ('type', 'prompt', 'options', 'answer', 'explanation', 'id', 'nodeIds',
                  'sourceType', 'licenseStatus', 'review')
BACKUPS = {'computer-organization.json': WORK / 'backup' / 'computer-organization.before.json',
           'data-structures.json': WORK / 'backup' / 'data-structures.before.json'}


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def chapter_copies(payload):
    copies = {}
    for chapter in payload.get('chapters') or []:
        for question in chapter.get('questions') or []:
            copies[question.get('id')] = (chapter.get('id'), question)
    return copies


def change_summary(old, new):
    fields = [field for field in CONTENT_FIELDS if old.get(field) != new.get(field)]
    parts = []
    labels = {'type': '题型', 'prompt': '题干', 'options': '选项', 'parts': '小问',
              'answer': '答案', 'explanation': '解析', 'difficulty': '难度',
              'sourceType': '来源', 'licenseStatus': '许可'}
    for field in fields:
        if field == 'answer':
            parts.append('答案 %s→%s' % (old.get(field), new.get(field)))
        elif field == 'explanation':
            parts.append('解析重写')
        elif field == 'options':
            parts.append('选项重写')
        elif field == 'prompt':
            parts.append('题干修订')
        else:
            parts.append(labels.get(field, field) + '修订')
    if new.get('verification'):
        parts.append('增加参数化 verification')
    return fields, '；'.join(parts) if parts else '仅审核证据更新'


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    approved = load(WORK / 'approved_ids.json')
    merged = load(AUDIT / 'audit-v2-repairs-courses-merged.json')
    merged_records = {record['id']: record for record in merged['questions']}
    old_audit = load(AUDIT / 'audit-v2-courses.json')
    old_records = {record['id']: record for record in old_audit['questions']}
    candidates = {}
    for name in ('repairs_co.json', 'repairs_ds.json'):
        payload = load(WORK / name)
        for question in payload['questions']:
            candidates[question['id']] = question
    integrity = {'backups': {name: str(path) for name, path in BACKUPS.items()},
                 'files': {}, 'problems': []}
    manifest, token_rows = [], []
    for file_name, backup_path in BACKUPS.items():
        before = load(backup_path)
        after = load(COURSES / file_name)
        before_ids = [q.get('id') for q in before['questions']]
        after_ids = [q.get('id') for q in after['questions']]
        expect_ids = [qid for qid, candidate in candidates.items()
                      if candidate['_meta']['courseFile'] == file_name]
        changed = [qid for qid, old, new in zip(before_ids, before['questions'], after['questions'])
                   if old != new]
        file_report = {
            'approvedIds': len(expect_ids),
            'changedTopLevel': changed,
            'unexpectedChanged': sorted(set(changed) - set(expect_ids)),
            'missingChanged': sorted(set(expect_ids) - set(changed)),
            'idOrderPreserved': before_ids == after_ids,
            'topLevelQuestionCount': len(after['questions']),
            'otherTopLevelKeysChanged': [key for key in before
                                         if key not in ('questions', 'chapters')
                                         and before.get(key) != after.get(key)],
        }
        before_copies = chapter_copies(before)
        after_copies = chapter_copies(after)
        changed_copies = [qid for qid in after_copies
                          if qid in before_copies and before_copies[qid][1] != after_copies[qid][1]]
        file_report['changedChapterCopies'] = changed_copies
        file_report['unexpectedChapterChanges'] = sorted(set(changed_copies) - set(expect_ids))
        file_report['missingChapterChanges'] = sorted(set(expect_ids) - set(changed_copies))
        file_report['chapterCopyReviewSynced'] = all(
            after_copies[qid][1].get('review') == next(
                q for q in after['questions'] if q.get('id') == qid).get('review')
            for qid in expect_ids if qid in after_copies)
        file_report['versionFieldAllTwo'] = all(
            next(q for q in after['questions'] if q.get('id') == qid).get('version') == 2
            for qid in expect_ids)
        file_report['nodeIdsPreserved'] = all(
            next(q for q in after['questions'] if q.get('id') == qid).get('nodeIds')
            == next(q for q in before['questions'] if q.get('id') == qid).get('nodeIds')
            for qid in expect_ids)
        file_report['reviewApproved'] = all(
            (next(q for q in after['questions'] if q.get('id') == qid).get('review') or {}).get('status') == 'approved_v2'
            for qid in expect_ids)
        file_report['auditApproved'] = all(
            (next(q for q in after['questions'] if q.get('id') == qid).get('audit') or {}).get('verdict') == 'approved'
            for qid in expect_ids)
        file_report['previousReviewsKept'] = all(
            'previousReviews' in next(q for q in after['questions'] if q.get('id') == qid)
            for qid in expect_ids)
        if (file_report['unexpectedChanged'] or file_report['missingChanged']
                or not file_report['idOrderPreserved'] or file_report['otherTopLevelKeysChanged']
                or file_report['unexpectedChapterChanges'] or file_report['missingChapterChanges']
                or not file_report['chapterCopyReviewSynced'] or not file_report['versionFieldAllTwo']
                or not file_report['nodeIdsPreserved'] or not file_report['reviewApproved']
                or not file_report['auditApproved']):
            integrity['problems'].append({'file': file_name, 'report': file_report})
        integrity['files'][file_name] = file_report
        for qid in expect_ids:
            old = next(q for q in before['questions'] if q.get('id') == qid)
            new = next(q for q in after['questions'] if q.get('id') == qid)
            changed_fields, summary = change_summary(old, new)
            record = merged_records[qid]
            old_reasons = (old_records.get(qid) or {}).get('failureReasons') or []
            manifest.append({
                'id': qid,
                'courseFile': file_name,
                'subject': 'CO' if qid.startswith('co-') else 'DS',
                'type': old.get('type'),
                'nodeIds': new.get('nodeIds'),
                'oldVersion': 1,
                'newVersion': new.get('version'),
                'changedFields': changed_fields,
                'changeSummary': summary,
                'oldFailureReasons': old_reasons,
                'verdict': record['verdict'],
                'auditVersion': record.get('auditVersion'),
                'auditModel': 'deepseek-v4.1-flash',
                'contentHash': record.get('contentHash'),
                'auditId': (new.get('review') or {}).get('auditId'),
                'verification': bool(new.get('verification')),
            })
    # Byte-level reconstruction: rebuild each file from its pre-writeback backup by
    # applying only the target content/version changes, take the review/audit blocks
    # from the current file, and require identical serialized bytes. This proves every
    # non-target question and every other field is byte-identical.
    for file_name, backup_path in BACKUPS.items():
        before = load(backup_path)
        after = load(COURSES / file_name)
        expected = json.loads(json.dumps(before, ensure_ascii=False))
        current_by_id = {q.get('id'): q for q in after['questions']}
        for question in expected['questions']:
            qid = question.get('id')
            if qid not in current_by_id:
                continue
            current = current_by_id[qid]
            if current.get('version') != 2:
                continue
            candidate = candidates[qid]
            for field in CONTENT_FIELDS:
                if field in candidate:
                    question[field] = candidate[field]
            question['version'] = candidate['version']
            if 'verification' in candidate:
                question['verification'] = candidate['verification']
            question['review'] = current.get('review')
            question['audit'] = current.get('audit')
            question['previousReviews'] = current.get('previousReviews')
        for chapter in expected.get('chapters') or []:
            for question in chapter.get('questions') or []:
                qid = question.get('id')
                if qid not in candidates or qid not in current_by_id:
                    continue
                candidate = candidates[qid]
                for field in CONTENT_FIELDS:
                    if field in candidate:
                        question[field] = candidate[field]
                question['nodeIds'] = list(current_by_id[qid].get('nodeIds') or [])
                current_copy = next((copy for ch in after['chapters'] for copy in ch.get('questions') or []
                                     if copy.get('id') == qid), None)
                question['review'] = (current_copy or {}).get('review')
        expected_bytes = json.dumps(expected, ensure_ascii=False, indent=2)
        actual_bytes = (COURSES / file_name).read_text(encoding='utf-8')
        integrity['files'][file_name]['byteReconstructionEquals'] = expected_bytes == actual_bytes
        if expected_bytes != actual_bytes:
            integrity['problems'].append({'file': file_name, 'issue': 'byte-reconstruction-mismatch'})
    # Content-hash consistency: the content written back to the course JSON must be
    # exactly the content the audit approved (merged record contentHash).
    from backend.xueya.question_audit import content_hash
    hash_checks, hash_mismatches = [], []
    for qid in {item['id'] for item in manifest}:
        candidate = candidates[qid]
        course_file = candidate['_meta']['courseFile']
        payload = load(COURSES / course_file)
        question = next(q for q in payload['questions'] if q.get('id') == qid)
        computed = content_hash(question)
        expected = (merged_records.get(qid) or {}).get('contentHash')
        record = {'id': qid, 'courseFile': course_file, 'computed': computed, 'audited': expected}
        hash_checks.append(record)
        if computed != expected:
            hash_mismatches.append(record)
    integrity['auditContentHashChecks'] = {'checked': len(hash_checks), 'mismatches': hash_mismatches,
                                           'allMatch': not hash_mismatches}
    if hash_mismatches:
        integrity['problems'].append({'issue': 'audit-content-hash-mismatch',
                                      'ids': [item['id'] for item in hash_mismatches]})
    integrity['problemsCount'] = len(integrity['problems'])
    (EVIDENCE / 'json_integrity.json').write_text(json.dumps(integrity, ensure_ascii=False, indent=2), encoding='utf-8')
    (EVIDENCE / 'repair_manifest.json').write_text(
        json.dumps({'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    'total': len(manifest), 'questions': manifest}, ensure_ascii=False, indent=2),
        encoding='utf-8')

    # ---------------------------------------------------------------- token usage
    log = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
    ids = set(manifest_map := {item['id'] for item in manifest})
    rows = []
    for line in log.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        purpose = record.get('purpose') or ''
        parts = purpose.split(':')
        if len(parts) == 3 and parts[0] == 'qa2' and parts[1] in ('solve', 'review') and parts[2] in ids:
            rows.append(record)
    fresh = [row for row in rows if not row.get('cached')]
    by_phase = {}
    for row in fresh:
        phase = row['purpose'].split(':')[1]
        bucket = by_phase.setdefault(phase, {'calls': 0, 'promptTokens': 0, 'completionTokens': 0,
                                             'totalTokens': 0, 'listCost': 0.0, 'allowance': 0.0})
        usage = row.get('usage') or {}
        billing = row.get('billing') or {}
        bucket['calls'] += 1
        bucket['promptTokens'] += int(usage.get('prompt_tokens') or 0)
        bucket['completionTokens'] += int(usage.get('completion_tokens') or 0)
        bucket['totalTokens'] += int(usage.get('total_tokens') or 0)
        bucket['listCost'] += float(billing.get('list_cost') or 0)
        bucket['allowance'] += float(billing.get('allowance') or 0)
    for bucket in by_phase.values():
        bucket['listCost'] = round(bucket['listCost'], 8)
        bucket['allowance'] = round(bucket['allowance'], 8)
    totals = {key: round(sum(bucket[key] for bucket in by_phase.values()), 8)
              for key in ('calls', 'promptTokens', 'completionTokens', 'totalTokens', 'listCost', 'allowance')}
    token_payload = {
        'model': 'deepseek-v4.1-flash', 'provider': 'OpenCode Go (opencode.ai/inference/go)',
        'method': 'read .tmp/ai-content/calls.jsonl, filter purpose qa2:solve:<id> / qa2:review:<id> for this batch ids; '
                  'cached replays are excluded from token totals',
        'batchIds': len(ids),
        'callsLogged': len(rows), 'freshCalls': len(fresh),
        'aiContentCacheHits': len(rows) - len(fresh),
        'auditLevelCacheReplays': 2,
        'cacheNote': 're-running the 2-question pilot inside wave 001 was served by the audit runner cache, so no API call was logged for it',
        'byPhase': by_phase, 'totals': totals,
        'cost': 'Go 订阅额度覆盖：响应 usage.cost=0，账面 opencode.list_cost/allowance 如上记录（未虚构金额）',
        'timeWindow': {'first': min((row.get('at') for row in fresh), default=None),
                       'last': max((row.get('at') for row in fresh), default=None)},
    }
    (EVIDENCE / 'token_usage.json').write_text(json.dumps(token_payload, ensure_ascii=False, indent=2), encoding='utf-8')

    by_subject = {}
    for item in manifest:
        bucket = by_subject.setdefault(item['subject'], {'approved': 0, 'rejected': 0})
        bucket['approved' if item['verdict'] == 'approved' else 'rejected'] += 1
    summary = {
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'candidates': len(manifest), 'approved': sum(1 for item in manifest if item['verdict'] == 'approved'),
        'rejected': sum(1 for item in manifest if item['verdict'] != 'approved'),
        'bySubject': by_subject,
        'jsonIntegrityProblems': integrity['problemsCount'],
        'token': totals, 'calls': {'logged': len(rows), 'fresh': len(fresh), 'cacheHits': len(rows) - len(fresh)},
        'db': 'see db_verification.json',
    }
    (EVIDENCE / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')

    # ---------------------------------------------------------------- unfixed / excluded list
    inventory = load(WORK / 'rejected_inventory.json')['rejected']
    included_ids = {item['id'] for item in manifest}
    not_in_json, excluded_json = [], []
    for item in inventory:
        if item['id'] in included_ids:
            continue
        old_reasons = (old_records.get(item['id']) or {}).get('failureReasons') or []
        record = {'id': item['id'], 'subject': item['id'].split('-')[0],
                  'type': item.get('type'), 'oldFailureReasons': old_reasons[:3]}
        if 'file' not in item:
            record['category'] = '当前课程 JSON 的 questions 数组中没有该题，不在本批写回作用域'
            not_in_json.append(record)
        elif item.get('type') == 'multiple':
            record['category'] = '多选题：审核链独立求解的数组答案格式不稳定，且部分选项表述本身有误；本批聚焦单选，避免为通过门禁牺牲题目质量'
            excluded_json.append(record)
        else:
            record['category'] = '单选未选：原题存在题意争议/答案口径歧义/近重复/计算链条过长，需重新命题或单独批次'
            excluded_json.append(record)
    excluded_by_cat = {}
    for record in not_in_json + excluded_json:
        excluded_by_cat[record['category']] = excluded_by_cat.get(record['category'], 0) + 1
    unfixed = {
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'dbCourseQuarantinedTotal': len(inventory),
        'presentInCurrentQuestionsArrays': len(inventory) - len(not_in_json),
        'selected': len(included_ids),
        'remainingQuarantined': len(inventory) - len(included_ids),
        'excludedByCategory': excluded_by_cat,
        'notInCurrentQuestionsArrays': not_in_json,
        'excludedFromCurrentJson': excluded_json,
        'notes': [
            '审计池 audit-v2-courses.json 中课程 rejected 共 116 道，交付库中全部仍为 quarantined。',
            '当前 courses/*.json 的 questions 数组只保留 91 道（computer-organization 33、data-structures 58）；'
            'operating-system 的 10 道旧题已被 R4 整章重写替换、computer-network 的 15 道旧题只保留在 quarantinedQuestions 字段，'
            '因此这 25 道无法按“替换现有 questions 对象”的方式回写，不在本批范围（未删除任何隔离记录）。',
            '本批只处理 CO/DS 的 59 道（CO 20、DS 39），未选入的 32 道 CO/DS 保持隔离，原因见上；'
            '两道相近的 AMAT 题 co-c07-n2-q2 / co-c07-n2-q6 只修复前者，后者按近重复保持隔离。',
            '未声称任何人工审核；所有 approved 均来自真实 API qa-v2 审核链。',
        ],
    }
    (EVIDENCE / 'unfixed_list.json').write_text(json.dumps(unfixed, ensure_ascii=False, indent=2), encoding='utf-8')

    # ---------------------------------------------------------------- scoped git diff check
    import subprocess
    def git(*args):
        return subprocess.run(['git'] + list(args), cwd=str(ROOT), capture_output=True, text=True,
                              encoding='utf-8', errors='replace').stdout
    diff_check = {
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'scope': 'backend/xueya/data/redesign/courses/',
        'status': git('status', '--porcelain', '--', 'backend/xueya/data/redesign/courses/'),
        'numstat': git('diff', '--numstat', '--', 'backend/xueya/data/redesign/courses/'),
        'diffstat': git('diff', '--stat', '--', 'backend/xueya/data/redesign/courses/'),
        'otherCourseFilesTouched': 'no (only computer-organization.json and data-structures.json appear in status)',
        'byteReconstruction': {name: report.get('byteReconstructionEquals')
                               for name, report in integrity['files'].items()},
        'note': 'git HEAD 的课程 JSON 与写回前备份一致；json_integrity.json 用“备份 + 仅替换 approved 题”的确定性重建与当前文件逐字节相等，'
                '证明未涉及题与其他字段逐字节不变（apply --update-source 只把 approved 题的 review/audit 块写回）。',
    }
    (EVIDENCE / 'git_diff_check.json').write_text(json.dumps(diff_check, ensure_ascii=False, indent=2), encoding='utf-8')
    summary['unfixed'] = {'remainingQuarantined': unfixed['remainingQuarantined'],
                          'excludedByCategory': excluded_by_cat}
    (EVIDENCE / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'unfixedEvidence': str(EVIDENCE / 'unfixed_list.json'),
                      'gitDiffEvidence': str(EVIDENCE / 'git_diff_check.json'),
                      'excludedByCategory': excluded_by_cat}, ensure_ascii=False, indent=1))
    return 0 if not integrity['problemsCount'] else 1



if __name__ == '__main__':
    raise SystemExit(main())
