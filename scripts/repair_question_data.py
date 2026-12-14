"""R1 deterministic repair pass for existing question data.

Only deterministic/structural defects are rewritten automatically. Every rewritten
question keeps its previous v1 body in previousVersions and is marked pending for the
new independent audit; this script never marks anything approved.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from backend.xueya.question_audit import deterministic_check, structural_check

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
ARCHIVE = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'legacy-v1'


def clean_embedded_options(question):
    prompt = str(question.get('prompt') or '')
    lines = prompt.splitlines()
    parsed = []
    kept = []
    for line in lines:
        match = re.match(r'^\s*([A-DＡ-Ｄ])[.、．]\s*(.+?)\s*$', line)
        if match:
            parsed.append(match.group(2).strip())
        else:
            kept.append(line)
    if len(parsed) >= 2:
        options = question.get('options')
        if not isinstance(options, list) or len(options) != len(parsed):
            question['options'] = parsed
        question['prompt'] = '\n'.join(kept).strip()
    return question


def _rewrite(question, kind):
    if kind == 'array':
        prompt = question.get('prompt') or ''
        m = re.search(r'A\[0\.\.(\d+)\]\[0\.\.(\d+)\]', prompt)
        mm = re.search(r'每个元素占\s*(\d+)\s*个?字节', prompt)
        mb = re.search(r'(?:首地址|A\[0\]\[0\]\s*的地址)\s*(?:为|=)?\s*(\d+)', prompt)
        targets = re.findall(r'A\[(\d+)\]\[(\d+)\]\s*的地址', prompt)
        if m and mm and mb and targets:
            cols = int(m.group(2)) + 1; size = int(mm.group(1)); base = int(mb.group(1))
            r, c = int(targets[-1][0]), int(targets[-1][1])
            value = base + (r * cols + c) * size
            return f'按行优先存储，A[{r}][{c}] 前面共有 {r}×{cols}+{c}={r*cols+c} 个元素；地址 = {base} + {r*cols+c}×{size} = {value}。'
    if kind == 'insertion':
        before = '之前' in (question.get('prompt') or '') or '前插入' in (question.get('prompt') or '')
        return ('在第 i 个元素之前插入时，原第 i 到第 n 个元素共 n-i+1 个需要后移；'
                '若问的是之后插入，则为 n-i 个。本题按题干“之前插入”取 n-i+1。') if before else '在第 i 个元素之后插入时，原第 i+1 到第 n 个元素共 n-i 个需要后移。'
    return ''


def repair(question):
    original = json.loads(json.dumps(question, ensure_ascii=False))
    changes = []
    clean_embedded_options(question)
    if question.get('prompt') != original.get('prompt') or question.get('options') != original.get('options'):
        changes.append('cleaned-embedded-options')
    deterministic = deterministic_check(question)
    if deterministic.get('status') == 'needs_manual' and ('折半查找' in (question.get('prompt') or '') or '二分查找' in (question.get('prompt') or '')):
        if '向下取整' not in question['prompt'] and '向上取整' not in question['prompt']:
            question['prompt'] = question['prompt'].rstrip() + '\n约定：mid=⌊(low+high)/2⌋（向下取整）。'
            changes.append('added-mid-rounding-convention')
            deterministic = deterministic_check(question)
    if deterministic.get('status') == 'fail':
        checker = deterministic.get('checker') or ''
        computed = deterministic.get('computedExpression') if checker == 'deterministic_insertion' else deterministic.get('computedAnswer')
        computed_index = deterministic.get('computedIndex')
        options = question.get('options')
        if isinstance(options, list):
            if computed_index is None and computed is not None:
                for index, option in enumerate(options):
                    if str(option).strip() == str(computed).strip():
                        computed_index = index; break
            if computed_index is None and computed is not None:
                replace_at = question.get('answer') if isinstance(question.get('answer'), int) and 0 <= question.get('answer') < len(options) else 0
                options[replace_at] = str(computed)
                computed_index = replace_at
                changes.append('replaced-wrong-option')
            if computed_index is not None:
                question['answer'] = computed_index
                changes.append('fixed-answer')
        if checker == 'deterministic_array_address':
            text = _rewrite(question, 'array')
        elif checker == 'deterministic_insertion':
            text = _rewrite(question, 'insertion')
        elif checker == 'deterministic_binary_search':
            text = f"按题目明确的取整约定逐步折半，比较序列为 {computed}；因此选择对应选项。"
        else:
            text = ''
        if text:
            question['explanation'] = text
            changes.append('rewrote-explanation')
        deterministic = deterministic_check(question)
    # If the only remaining problem is an unresolved marker, clean the known marker sentences.
    structural = structural_check(question)
    if not structural.ok:
        markers = [e for e in structural.errors if e.startswith('explanation-unresolved:')]
        if markers:
            explanation = str(question.get('explanation') or '')
            for marker in markers:
                token = marker.split(':', 1)[1]
                # Remove the sentence carrying the unresolved marker; remaining explanation must stand alone.
                explanation = re.sub(r'[^。！？\n]*' + re.escape(token) + r'[^。！？\n]*[。！？]?', '', explanation)
            question['explanation'] = re.sub(r'\s+', ' ', explanation).strip()
            changes.append('removed-unresolved-marker-sentence')
    if changes:
        question['version'] = int(question.get('version') or 1) + 1
        previous = original.get('previousVersions') or []
        previous.append({'version': original.get('version') or 1, 'body': {k: original.get(k) for k in ('prompt','options','parts','answer','explanation')},
                         'review': original.get('review')})
        question['previousVersions'] = previous
        question['review'] = {'status': 'pending_v2', 'method': 'repair-then-reaudit', 'rulesVersion': 'qa-v2.0'}
        question['audit'] = None
    return question, changes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', default=str(BANK))
    options = parser.parse_args(argv)
    path = Path(options.file)
    payload = json.loads(path.read_text(encoding='utf-8'))
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    changed = []
    still_bad = []
    for question in payload.get('questions') or []:
        repaired, changes = repair(question)
        if changes:
            changed.append({'id': repaired['id'], 'changes': changes})
        structural = structural_check(repaired)
        deterministic = deterministic_check(repaired)
        if not structural.ok or deterministic.get('status') == 'fail':
            still_bad.append({'id': repaired['id'], 'structural': structural.errors,
                              'deterministic': deterministic})
    (ARCHIVE / (path.stem + '-before.json')).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    payload['counts'] = {
        'approved': sum(1 for q in payload['questions'] if q.get('review', {}).get('status') == 'approved'),
        'pending': sum(1 for q in payload['questions'] if q.get('review', {}).get('status') == 'pending_v2'),
        'single': sum(1 for q in payload['questions'] if q.get('type') == 'single'),
        'short': sum(1 for q in payload['questions'] if q.get('type') == 'short'),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'file': str(path), 'changed': len(changed), 'stillBad': len(still_bad),
                      'changedIds': changed[:40], 'stillBadSample': still_bad[:10]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
