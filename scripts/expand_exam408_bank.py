"""Expand the approved 408 original bank toward the 800-1200 target.

Reuses the audited generation + independent-solve prompts. New questions get a
distinct id prefix and are merged with the existing approved file only after
dedup/verification. Rejected questions never enter the bank.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

import scripts.generate_exam408_bank as bank

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
SUBJECTS = list(bank.SUBJECTS)
SUBJECT_CODE = {'数据结构': 'ds', '计算机组成原理': 'co', '操作系统': 'os', '计算机网络': 'cn'}


def fingerprint(prompt):
    return hashlib.sha256(re.sub(r'\s+', '', str(prompt or ''))[:80].encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--per-subject', type=int, default=185)
    parser.add_argument('--out', default=str(OUT))
    options = parser.parse_args(argv)
    bank.WORK = ROOT / '.tmp' / 'ai-content' / 'exam408-expand'
    bank.DEFAULT_MODEL = 'deepseek-v4.1-flash'
    bank.WORK.mkdir(parents=True, exist_ok=True)
    partial = Path(str(options.out) + '.partial')
    source_path = partial if partial.exists() else Path(options.out)
    base = json.loads(source_path.read_text(encoding='utf-8')) if source_path.exists() else {'questions': [], 'rejected': []}
    existing = base.get('questions') or []
    seen = {fingerprint(item.get('prompt')) for item in existing}
    existing_ids = {item['id'] for item in existing}
    merged = list(existing)
    rejected = list(base.get('rejected') or [])
    started = time.time()
    for subject in SUBJECTS:
        code = SUBJECT_CODE[subject]
        current = sum(1 for item in merged if item.get('subject') == subject and item.get('type') == 'single')
        target = max(current, options.per_subject)
        batch = 0
        rounds_without_progress = 0
        while current < target and batch < 80:
            items = bank.generate_singles(subject, batch, 8)['questions']
            batch += 1
            if not items:
                rounds_without_progress += 1
                if rounds_without_progress >= 6:
                    break
                continue
            verification = bank.verify_singles(subject, items)
            answers = {item.get('id'): item.get('answer') for item in verification.get('answers') or [] if isinstance(item, dict)}
            uncertain = set(verification.get('uncertain') or [])
            added = 0
            for index, item in enumerate(items):
                key = 'q' + str(index)
                opts = item.get('options')
                answer = item.get('answer')
                prompt = str(item.get('prompt') or '').strip()
                explanation = str(item.get('explanation') or '').strip()
                if not isinstance(opts, list) or len(opts) != 4 or not isinstance(answer, int) or answer not in range(4):
                    rejected.append({'subject': subject, 'reason': 'invalid-shape', 'prompt': prompt[:100]})
                    continue
                if len(prompt) < 20 or len(explanation) < 50 or key in uncertain or answers.get(key) != answer:
                    rejected.append({'subject': subject, 'reason': 'verification', 'prompt': prompt[:120]})
                    continue
                fp = fingerprint(prompt)
                if fp in seen:
                    continue
                new_id = 'ai408b-' + code + '-s' + str(len(merged) + 1).zfill(4)
                if new_id in existing_ids:
                    continue
                seen.add(fp); existing_ids.add(new_id); added += 1
                merged.append({'id': new_id, 'subject': subject, 'topic': item.get('topic') or '',
                               'type': 'single', 'prompt': prompt, 'options': opts, 'answer': answer,
                               'explanation': explanation, 'difficulty': item.get('difficulty') or '中等',
                               'sourceType': 'ai_original', 'licenseStatus': 'original', 'scene': 'exam408',
                               'review': {'status': 'approved', 'method': 'independent-solve-v1',
                                          'verifierModel': bank.STRONG_MODEL,
                                          'verifiedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                                          'independentAnswer': answers.get(key)}})
                current += 1
                if current >= target:
                    break
            rounds_without_progress = 0 if added else rounds_without_progress + 1
            partial.write_text(json.dumps({**base, 'questions': merged, 'rejected': rejected}, ensure_ascii=False), encoding='utf-8')
            print(json.dumps({'subject': subject, 'batch': batch, 'added': added, 'current': current,
                              'target': target, 'elapsedSeconds': round(time.time() - started, 1)}, ensure_ascii=False), flush=True)
        print(json.dumps({'subjectDone': subject, 'current': current, 'target': target}, ensure_ascii=False), flush=True)
    counts = {'approved': len(merged), 'rejected': len(rejected),
              'single': sum(1 for item in merged if item.get('type') == 'single'),
              'short': sum(1 for item in merged if item.get('type') == 'short')}
    payload = {'version': base.get('version') or 'exam408-generated-20261213',
               'generatedBy': 'deepseek:' + bank.DEFAULT_MODEL, 'verifier': 'deepseek:' + bank.STRONG_MODEL,
               'questions': merged, 'rejected': rejected, 'counts': counts,
               'expansion': {'perSubjectTarget': options.per_subject, 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z')}}
    Path(options.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    if partial.exists():
        partial.unlink()
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == '__main__':
    main()
