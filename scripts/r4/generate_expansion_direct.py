"""Direct, resumable 408 expansion generator + qa-v2.0 audit.

This avoids long subagent contexts: one subject/domain at a time, small JSON batches,
save-before-audit, then only approved questions are retained. Every candidate still
goes through scripts/audit_questions_v2.py (real deepseek-v4.1-flash); nothing is
hand-approved and no bank/DB is touched.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.ai_content_client import STRONG_MODEL, call, parse_json

SYSTEM = ('你是严谨的 408 原创命题专家。不得复制历年真题或教材原文；题干必须自洽、条件完整、'
          '答案唯一（多选题除外），计算题给出具体数据与可复核步骤，解析必须包含推导/逐项判断。'
          '只输出 JSON，不要输出 markdown。')


def prompt_for(subject, domain, start, count, existing):
    seed = '、'.join(existing[-40:]) if existing else '无'
    return [
        {'role': 'system', 'content': SYSTEM},
        {'role': 'user', 'content': (
            f'科目：{subject}；知识域：{domain}。生成 {count} 道 408 原创题，id 从 {start} 到 {start+count-1}，'
            f'id 形如 r4d-{subject[:2]}-{start:03d}。题型须混合 single/multiple/fill/short，'
            '其中至少 2 道计算/推理题、至少 1 道简答或填空；单选题 4 个选项，多选题 4-6 个选项。'
            '每题字段：id,type,subject,topic,difficulty,prompt,options(仅 single/multiple),answer,explanation,'
            'parts(仅 short：id/label/points/reference)。answer 对 single 为 0-based 下标，multiple 为下标数组，'
            'fill 为字符串或可接受答案数组。题干不得出现选项字母列表、不得泄漏答案。'
            f'不要与这些已有主题重复：{seed}。只输出 {{"questions":[...]}}。'
        )},
    ]


def existing_topics():
    bank = json.loads((ROOT / 'backend/xueya/data/redesign/exam408-generated.json').read_text(encoding='utf-8'))
    return [q.get('topic') or q.get('prompt','')[:40] for q in bank.get('questions') or []]


def validate_questions(items):
    out = []
    for q in items:
        if not isinstance(q, dict):
            continue
        qtype = q.get('type')
        if qtype not in ('single', 'multiple', 'fill', 'short'):
            continue
        if not str(q.get('prompt') or '').strip() or not str(q.get('explanation') or '').strip():
            continue
        if qtype in ('single','multiple'):
            options = q.get('options')
            if not isinstance(options, list) or len(options) < 2:
                continue
            if qtype == 'single' and (not isinstance(q.get('answer'), int) or not (0 <= q['answer'] < len(options))):
                continue
            if qtype == 'multiple' and (not isinstance(q.get('answer'), list) or not q['answer']):
                continue
        if qtype == 'short':
            parts = q.get('parts')
            if not isinstance(parts, list) or len(parts) < 2:
                continue
        q['scene'] = 'exam408'
        q['sourceType'] = 'ai_original'
        q['licenseStatus'] = 'original'
        q['visibility'] = 'public_fixed'
        q['version'] = 1
        q['questionVersion'] = 1
        out.append(q)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--subject', required=True)
    parser.add_argument('--domain', required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--target-approved', type=int, default=40)
    parser.add_argument('--max-batches', type=int, default=10)
    parser.add_argument('--batch-size', type=int, default=10)
    options = parser.parse_args(argv)
    out_dir = ROOT / 'backend/xueya/data/redesign/r4-expansion' / options.prefix
    tmp_dir = ROOT / '.tmp/r4-expansion' / options.prefix
    out_dir.mkdir(parents=True, exist_ok=True); tmp_dir.mkdir(parents=True, exist_ok=True)
    approved_all = []
    rejected_all = []
    existing = existing_topics()
    for batch_index in range(options.max_batches):
        if len(approved_all) >= options.target_approved:
            break
        start = batch_index * options.batch_size + 1
        messages = prompt_for(options.subject, options.domain, start, options.batch_size, existing)
        try:
            record = call(f"r4direct:{options.prefix}:{start}", messages, model=STRONG_MODEL,
                          max_tokens=12000, temperature=0.2, thinking={'type':'disabled'}, timeout=180)
            value = parse_json(record['content'])
            items = validate_questions(value.get('questions') or [])
        except Exception as error:
            print(json.dumps({'batch': batch_index, 'error': type(error).__name__ + ':' + str(error)[:300]}, ensure_ascii=False), flush=True)
            continue
        if not items:
            print(json.dumps({'batch': batch_index, 'error': 'empty/invalid output'}, ensure_ascii=False), flush=True)
            continue
        for q in items:
            q['id'] = f"r4d-{options.prefix}-{batch_index+1:02d}-{items.index(q)+1:02d}"
            existing.append(q.get('topic') or q.get('prompt','')[:40])
        candidate_path = tmp_dir / f'candidates-{batch_index+1:02d}.json'
        candidate_path.write_text(json.dumps({'questions': items}, ensure_ascii=False, indent=2), encoding='utf-8')
        report_path = tmp_dir / f'audit-{batch_index+1:02d}.json'
        cmd = [sys.executable, '-X', 'utf8', '-m', 'scripts.audit_questions_v2', '--source', 'custom',
               '--file', str(candidate_path), '--batch-size', '3', '--workers', '2', '--out', str(report_path)]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1800)
        if proc.returncode != 0:
            print(json.dumps({'batch': batch_index, 'auditExit': proc.returncode, 'stderr': proc.stderr[-500:]}, ensure_ascii=False), flush=True)
            continue
        report = json.loads(report_path.read_text(encoding='utf-8'))
        for q, rec in zip(items, report.get('questions', [])):
            q['audit'] = rec
            if rec.get('verdict') == 'approved': approved_all.append(q)
            else: rejected_all.append({'id': q['id'], 'reasons': rec.get('failureReasons')})
        print(json.dumps({'batch': batch_index, 'generated': len(items), 'approvedTotal': len(approved_all),
                          'rejected': len(rejected_all)}, ensure_ascii=False), flush=True)
    (out_dir / 'candidates.json').write_text(json.dumps({'questions': approved_all}, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'rejected.json').write_text(json.dumps({'questions': rejected_all}, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'SUMMARY.json').write_text(json.dumps({'subject': options.subject, 'domain': options.domain,
                                                      'prefix': options.prefix, 'targetApproved': options.target_approved,
                                                      'approved': len(approved_all), 'rejected': len(rejected_all),
                                                      'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z')},
                                                     ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'prefix': options.prefix, 'approved': len(approved_all), 'rejected': len(rejected_all)}, ensure_ascii=False))


if __name__ == '__main__':
    raise SystemExit(main())
