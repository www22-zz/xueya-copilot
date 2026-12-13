
"""Prepare merged bank source (temp copy) for isolated-DB apply of R1 repairs."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
REPAIRS = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
MERGED = ROOT / '.tmp' / 'r1-repair' / 'merged-bank.json'
BODY = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty', 'subject',
        'topic', 'courseId', 'sourceType', 'sourceRef', 'licenseStatus', 'verification')


def main():
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    repairs = {q['id']: q for q in json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']}
    replaced = 0
    questions = []
    for question in bank['questions']:
        repair = repairs.get(question['id'])
        if repair is None:
            questions.append(question)
            continue
        merged = dict(question)
        for field in BODY:
            merged[field] = repair.get(field)
        merged['version'] = repair['version']
        merged['questionVersion'] = repair.get('questionVersion')
        questions.append(merged)
        replaced += 1
    payload = dict(bank)
    payload['questions'] = questions
    payload['repairBatch'] = 'r1-repairs-408'
    MERGED.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'mergedBank': str(MERGED), 'total': len(questions), 'replaced': replaced,
                      'repairs': len(repairs)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
