"""Emergency checkpoint for the R1 leftover repair batch (cross-device handoff).

No network calls. Collects what is already verified, merges the audit reports that were
actually produced, records token usage from the local call log and writes the evidence
files / unfixed list. The delivery DB and the course/bank JSON are only read.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'
AUDIT = DATA / 'audit'
WORK = ROOT / '.tmp' / 'r1-leftover'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-leftover'
EVIDENCE.mkdir(parents=True, exist_ok=True)
CALLS = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
DELIVERY_DB = ROOT / '.tmp' / 'delivery' / 'db' / 'workspace.sqlite'
DB_COPY = WORK / 'db' / 'workspace.sqlite'
CANDIDATES = DATA / 'r1-leftover-repairs.json'

CANDIDATE = json.loads(CANDIDATES.read_text(encoding='utf-8'))
SELECTED = [q['id'] for q in CANDIDATE['questions']]
BUILD_FAILURES = CANDIDATE.get('failures') or []


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def load_report(path):
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    return payload


# ---------------------------------------------------------------- merge audit reports
REPORTS = [AUDIT / 'audit-v2-leftover-pilot.json', AUDIT / 'audit-v2-leftover-408.json']
merged = {}
for path in REPORTS:
    payload = load_report(path)
    for record in payload.get('questions') or []:
        qid = record['id']
        prior = merged.get(qid)
        if prior is None or record.get('verdict') == 'approved' or prior.get('verdict') != 'approved':
            merged[qid] = record
questions = sorted(merged.values(), key=lambda r: r['id'])
merged_payload = {
    'auditVersion': 'qa-v2.0', 'rulesVersion': 'rules-2026-12-13',
    'model': 'deepseek-v4.1-flash',
    'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    'note': 'Partial merge: only the pilot and 408 reports existed when the cross-device handoff checkpoint was written. '
            'Course-scene candidates were built and pre-checked but not audited.',
    'total': len(questions),
    'approved': sum(1 for r in questions if r['verdict'] == 'approved'),
    'rejected': sum(1 for r in questions if r['verdict'] != 'approved'),
    'questions': questions,
}
(AUDIT / 'audit-v2-leftover-merged.json').write_text(
    json.dumps(merged_payload, ensure_ascii=False, indent=2), encoding='utf-8')

approved_ids = [r['id'] for r in questions if r['verdict'] == 'approved']
rejected_ids = [r['id'] for r in questions if r['verdict'] != 'approved']
approved_report = {**merged_payload, 'total': len(approved_ids), 'approved': len(approved_ids),
                   'rejected': 0, 'questions': [r for r in questions if r['verdict'] == 'approved']}
(WORK / 'approved-report.json').write_text(json.dumps(approved_report, ensure_ascii=False, indent=2), encoding='utf-8')

# ---------------------------------------------------------------- token usage (local log)
wanted = set(SELECTED)
usage = {'solve': {'calls': 0, 'prompt': 0, 'completion': 0},
         'review': {'calls': 0, 'prompt': 0, 'completion': 0}}
list_cost = allowance = 0.0
cost = 0.0
window = []
if CALLS.exists():
    for line in CALLS.read_text(encoding='utf-8').splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        purpose = str(record.get('purpose') or '')
        if not purpose.startswith('qa2:'):
            continue
        parts = purpose.split(':')
        if len(parts) < 3 or parts[2] not in wanted or record.get('cached'):
            continue
        stage = parts[1]
        if stage not in usage:
            continue
        data = record.get('usage') or {}
        usage[stage]['calls'] += 1
        usage[stage]['prompt'] += int(data.get('prompt_tokens') or 0)
        usage[stage]['completion'] += int(data.get('completion_tokens') or 0)
        billing = record.get('billing') or {}
        list_cost += float(billing.get('list_cost') or 0)
        allowance += float(billing.get('allowance') or 0)
        cost += float(record.get('cost') or 0)
        window.append(record.get('at'))
total = {'calls': usage['solve']['calls'] + usage['review']['calls'],
         'prompt': usage['solve']['prompt'] + usage['review']['prompt'],
         'completion': usage['solve']['completion'] + usage['review']['completion']}
token_usage = {'model': 'deepseek-v4.1-flash', 'provider': 'OpenCode Go',
               'usage': usage, 'total': total,
               'listCost': round(list_cost, 8), 'allowance': round(allowance, 8), 'cost': cost,
               'window': [window[0], window[-1]] if window else [],
               'questionIds': sorted(wanted),
               'note': 'Read from .tmp/ai-content/calls.jsonl; only non-cached qa2 solve/review calls for this batch are counted.'}
(EVIDENCE / 'token_usage.json').write_text(json.dumps(token_usage, ensure_ascii=False, indent=2), encoding='utf-8')

# ---------------------------------------------------------------- delivery DB snapshot (read only)
delivery_sha = sha256(DELIVERY_DB)
db = sqlite3.connect('file:' + str(DELIVERY_DB.resolve()) + '?mode=ro', uri=True)
db.row_factory = sqlite3.Row
counts = {}
for row in db.execute('SELECT scene,status,COUNT(*) AS n FROM questions GROUP BY scene,status'):
    counts[row['scene'] + ':' + row['status']] = row['n']
counts['versions'] = db.execute('SELECT COUNT(*) FROM question_versions').fetchone()[0]
for row in db.execute('SELECT status,COUNT(*) AS n FROM question_publications GROUP BY status'):
    counts['publications:' + row['status']] = row['n']
gate = db.execute("SELECT value FROM meta WHERE key='qa:gate-version'").fetchone()
counts['gate'] = json.loads(gate['value'])['version'] if gate else None
states = {row['id']: {'status': row['status'], 'version': row['current_version']}
          for row in db.execute('SELECT id,status,current_version FROM questions')}
db.close()
selected_db_state = {qid: states.get(qid) for qid in SELECTED}
sha_unchanged = delivery_sha == sha256(DELIVERY_DB)

# ---------------------------------------------------------------- unfixed list
inventory = json.loads((WORK / 'quarantine_inventory.json').read_text(encoding='utf-8'))
near = {row['id']: row for row in json.loads((WORK / 'near_dup_active.json').read_text(encoding='utf-8'))}
COURSE_NEAR = {row['id']: row for row in json.loads((WORK / 'near_dup_active_course.json').read_text(encoding='utf-8'))}
GROUPS = {
    '折半查找/二分查找同模板题组': ['ai408-ds-s005', 'ai408-ds-s015', 'ai408b-ds-s0093', 'ai408b-ds-s0108',
                              'ai408b-ds-s0164', 'ai408b-ds-s0170', 'ai408b-ds-s0175', 'ai408b-ds-s0203',
                              'ai408b-ds-s0260', 'ai408b-ds-s0123'],
    '快速排序一趟划分同模板题组': ['ai408-ds-s006', 'ai408-ds-s016', 'ai408b-ds-s0129', 'ai408b-ds-s0138',
                             'ai408b-ds-s0197', 'ai408b-ds-s0219', 'ai408b-ds-s0228'],
    '递归式 T(n)=2T(n/2)+n 同模板题组': ['ai408b-ds-s0160', 'ai408b-ds-s0165', 'ai408b-ds-s0205', 'ai408b-ds-s0229'],
    '完全二叉树结点计数同模板题组': ['ai408b-ds-s0168', 'ai408b-ds-s0237'],
    '二叉树遍历还原同模板题组': ['ai408b-ds-s0122', 'ai408b-ds-s0154', 'ai408b-ds-s0208'],
    '顺序表插入/移动同模板题组': ['ai408b-ds-s0156', 'ai408b-ds-s0173', 'ai408b-ds-s0230', 'ai408b-ds-s0245',
                           'ai408b-ds-s0257'],
    '二维数组行优先地址同模板题组': ['ai408b-ds-s0256'],
    'Cache 命中/字段近重复题组': ['ai408b-co-s0274', 'ai408b-co-s0256', 'ai408b-co-s0292'],
    '总线突发带宽近重复题组': ['ai408-co-s007', 'ai408b-co-s0271', 'ai408b-co-s0295'],
    'CRC 同模板题组': ['ai408b-cn-s0326'],
    'TCP 快恢复近重复题组': ['ai408-cn-s007'],
}
group_of = {}
for name, ids in GROUPS.items():
    for qid in ids:
        group_of.setdefault(qid, name)
unfixed = []
for row in inventory['questions']:
    qid = row['id']
    scene = row['scene']
    subject = row['body'].get('subject')
    qtype = row['body'].get('type')
    if qid in approved_ids:
        status = 'repaired-approved'
        note = '修复候选已通过真实 deepseek-v4.1-flash qa-v2.0 重审，等待 lead 集成'
    elif qid in rejected_ids:
        status = 'repaired-audit-rejected'
        note = '修复候选重审仍被拒，保持隔离；failureReasons 见 merged 报告，不得标记 approved'
    elif qid in SELECTED:
        status = 'candidate-built-not-audited'
        note = '跨设备交接中断：候选已生成且结构/确定性预检通过，尚未发起重审，不得视为 approved'
    elif scene == 'course' and subject in ('操作系统', '计算机网络'):
        status = 'unfixed-old-not-in-current-json'
        note = 'OS/CN 旧题已不在当前课程 JSON 的 questions 数组，无法按"替换现有题对象"回写；未删除隔离记录'
    elif qtype == 'short':
        status = 'unfixed-comprehensive'
        note = '旧 10 分制综合题，需按 v2 蓝图层级槽位重构后再审，不在单选修复范围'
    elif qid in near and near[qid].get('nearActive'):
        status = 'unfixed-near-duplicate-published'
        note = '与已发布题近重复（相似度 ≥0.85）： ' + str(near[qid]['nearActive'][0][1])
    elif qid in group_of:
        status = 'unfixed-near-duplicate-group'
        note = group_of[qid] + '：同模板隔离题组，本批至多保留一个代表题，其余留待整组去重/重出'
    else:
        status = 'unfixed-other'
        note = '题意矛盾/口径多解/仅独立求解多选格式失败等，本批未选，保持隔离'
    unfixed.append({'id': qid, 'scene': scene, 'subject': subject, 'type': qtype,
                    'dbVersion': row.get('version'), 'status': status, 'note': note,
                    'originalFailureReasons': (row.get('originalAudit') or {}).get('reasons')})
counts_by_status = {}
for item in unfixed:
    counts_by_status[item['status']] = counts_by_status.get(item['status'], 0) + 1
(WORK / 'unfixed_list.json').write_text(json.dumps({'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                                                    'counts': counts_by_status,
                                                    'total': len(unfixed),
                                                    'questions': unfixed}, ensure_ascii=False, indent=2),
                                        encoding='utf-8')

# ---------------------------------------------------------------- checkpoint / summary
db_state_changes_expected = {
    'note': 'apply was NOT run: the cross-device handoff interrupted before the isolated-DB simulation. '
            'New versions remain only in the candidate file; the delivery DB stays untouched.',
}
summary = {
    'batch': 'r1-leftover-20261213',
    'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    'checkpoint': True,
    'interruptedBy': 'cross-device handoff request from lead (no new paid API calls after 2026-12-13T21:39+08:00)',
    'quarantineSnapshot': {
        'total': len(inventory['questions']),
        'byScene': {'exam408': sum(1 for r in inventory['questions'] if r['scene'] == 'exam408'),
                    'course': sum(1 for r in inventory['questions'] if r['scene'] == 'course')},
        'counts': counts,
        'deliveryDbSha256': delivery_sha,
        'deliveryDbUntouchedByThisBatch': sha_unchanged,
    },
    'candidates': {
        'file': 'backend/xueya/data/redesign/r1-leftover-repairs.json',
        'total': len(SELECTED),
        'builtAndPrechecked': len(SELECTED),
        'buildFailures': BUILD_FAILURES,
        'byScene': {'exam408': sum(1 for q in CANDIDATE['questions'] if q['scene'] == 'exam408'),
                    'course': sum(1 for q in CANDIDATE['questions'] if q['scene'] == 'course')},
        'bySubject': {subject: sum(1 for q in CANDIDATE['questions'] if q.get('subject') == subject)
                      for subject in sorted({q.get('subject') for q in CANDIDATE['questions']})},
    },
    'audit': {
        'model': 'deepseek-v4.1-flash',
        'reports': [str(p.relative_to(ROOT)) for p in REPORTS],
        'audited': len(questions),
        'approved': len(approved_ids),
        'rejected': len(rejected_ids),
        'approvedIds': approved_ids,
        'rejectedIds': rejected_ids,
        'notAuditedSelectedCount': len(SELECTED) - len(questions),
        'mergedReport': 'backend/xueya/data/redesign/audit/audit-v2-leftover-merged.json',
        'approvedReport': '.tmp/r1-leftover/approved-report.json',
        'statement': 'approved only means the real qa-v2.0 chain returned approved for the new content hash; '
                     'nothing was published to any DB by this agent.',
    },
    'dbVerification': {
        'status': 'not-run',
        'dbCopy': str(DB_COPY),
        'reason': 'handoff interrupted before the isolated-DB apply simulation',
        'selectedDbState': selected_db_state,
        'dbStateChangesExpected': db_state_changes_expected,
    },
    'tokenUsage': token_usage,
    'unfixedCounts': counts_by_status,
    'deliverables': ['backend/xueya/data/redesign/r1-leftover-repairs.json',
                     'backend/xueya/data/redesign/audit/audit-v2-leftover-pilot.json',
                     'backend/xueya/data/redesign/audit/audit-v2-leftover-408.json',
                     'backend/xueya/data/redesign/audit/audit-v2-leftover-merged.json',
                     'scripts/r1/leftover_repairs.py', 'scripts/r1/leftover_build.py',
                     'scripts/r1/leftover_checkpoint.py',
                     'docs/redesign/第二轮整改/R1_隔离题修复记录.md（追加"剩余隔离题修复第二批"段）',
                     'docs/redesign/第二轮整改/R4_证据/r1-leftover/'],
}
(EVIDENCE / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
(WORK / 'checkpoint.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
(WORK / 'unfixed_list.json').write_text(json.dumps({'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                                                    'counts': counts_by_status, 'total': len(unfixed),
                                                    'questions': unfixed}, ensure_ascii=False, indent=2),
                                        encoding='utf-8')
# evidence copies (small, deterministic)
(EVIDENCE / 'unfixed_list.json').write_text(json.dumps({'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                                                        'counts': counts_by_status, 'total': len(unfixed),
                                                        'questions': unfixed}, ensure_ascii=False, indent=2),
                                            encoding='utf-8')
(EVIDENCE / 'token_usage.json').write_text(json.dumps(token_usage, ensure_ascii=False, indent=2), encoding='utf-8')
(EVIDENCE / 'quarantine_inventory.csv').write_text(
    'id,scene,subject,type,dbVersion,status\n' + '\n'.join(
        ','.join([str(row['id']), str(row['scene']), str(row['body'].get('subject')),
                  str(row['body'].get('type')), str(row.get('version')), str(states.get(row['id'], {}).get('status'))])
        for row in inventory['questions']), encoding='utf-8')
(WORK / 'delivery_db_checkpoint.json').write_text(json.dumps({
    'deliveryDb': str(DELIVERY_DB), 'sha256': delivery_sha, 'counts': counts,
    'selectedDbStateBeforeIntegration': selected_db_state, 'shaRecheckEqual': sha_unchanged,
    'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')}, ensure_ascii=False, indent=2), encoding='utf-8')
(EVIDENCE / 'delivery_db_checkpoint.json').write_text(json.dumps({
    'deliveryDb': '.tmp/delivery/db/workspace.sqlite', 'sha256': delivery_sha, 'counts': counts,
    'selectedDbStateBeforeIntegration': selected_db_state, 'shaRecheckEqual': sha_unchanged,
    'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')}, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'approved': len(approved_ids), 'rejected': len(rejected_ids),
                  'notAudited': len(SELECTED) - len(questions),
                  'token': total, 'listCost': token_usage['listCost'],
                  'deliverySha': delivery_sha[:16], 'deliveryUntouched': sha_unchanged,
                  'unfixedCounts': counts_by_status}, ensure_ascii=False, indent=1))
