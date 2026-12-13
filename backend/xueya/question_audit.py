"""R1 v2 question audit service.

The v1 generator only compared a second model's option index. This module makes the
gate substantive: structural checks, deterministic parameterised solvers where the
question can be parsed reliably, an independent solve that must show derivation and
all-option analysis, and a separate semantic/teaching review that compares the
original answer, explanation and independent solve.

Nothing in this module calls the network by itself; callers provide the model results.
The same checks are used by offline generation, course import and live generation.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from .exam_verifiers import verify_question as _verify_parameterised

AUDIT_VERSION = 'qa-v2.0'
RULES_VERSION = 'rules-2026-12-13'
PUBLIC_LICENSE_STATUSES = ('original', 'authorized', 'public_domain', 'cc_by', 'cc_by_sa')
BLOCKED_EXPLANATION_MARKERS = (
    '选项中没有正确答案', '无正确选项', '选项设置有误', '题目有误', '修正题意',
    '需重新审视', '最终按', '不能确定', '无法确定', '说法不成立',
)
EMBEDDED_OPTION = re.compile(r'(?m)^\s*[A-DＡ-Ｄ][.、．]\s*')

QUESTION_FIELDS = ('type', 'prompt', 'options', 'parts', 'answer', 'explanation',
                   'difficulty', 'subject', 'topic', 'courseId', 'sourceType', 'sourceRef',
                   'licenseStatus')


def body_of(question):
    return {key: question.get(key) for key in QUESTION_FIELDS}


def content_hash(question):
    return hashlib.sha256(json.dumps(body_of(question), ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def normalise_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def _coerce_single(value):
    if isinstance(value, str):
        stripped = value.strip().upper()
        if stripped in ('A', 'B', 'C', 'D'):
            return ord(stripped) - ord('A')
        if stripped.isdigit():
            return int(stripped)
    return value


def _answer_equal(qtype, expected, actual):
    if qtype == 'single':
        actual = _coerce_single(actual)
        return isinstance(actual, int) and not isinstance(actual, bool) and actual == expected
    if qtype == 'multiple':
        return isinstance(actual, list) and sorted(actual) == sorted(expected or [])
    if qtype == 'fill':
        accepted = expected if isinstance(expected, list) else [expected]
        def norm(v):
            return re.sub(r'\s+', '', str(v or '')).lower().strip('。.,，；;')
        return any(norm(actual) == norm(x) for x in accepted)
    return False


@dataclass
class StructuralResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self):
        return {'ok': self.ok, 'errors': list(self.errors), 'warnings': list(self.warnings)}


def structural_check(question):
    errors, warnings = [], []
    qtype = str(question.get('type') or '')
    prompt = str(question.get('prompt') or '').strip()
    explanation = str(question.get('explanation') or '').strip()
    options = question.get('options')
    parts = question.get('parts')
    answer = question.get('answer')
    if not prompt:
        errors.append('missing-prompt')
    elif len(prompt) < 15:
        errors.append('prompt-too-short')
    if qtype not in ('single', 'multiple', 'fill', 'short', 'code'):
        errors.append('invalid-type')
    if not explanation or len(explanation) < 20:
        errors.append('explanation-too-short')
    for marker in BLOCKED_EXPLANATION_MARKERS:
        if marker in explanation:
            errors.append('explanation-unresolved:' + marker)
    if qtype in ('single', 'multiple'):
        if not isinstance(options, list) or len(options) < 2:
            errors.append('missing-options')
        else:
            cleaned = [normalise_text(x) for x in options]
            if any(not x for x in cleaned):
                errors.append('empty-option')
            if len(set(cleaned)) != len(cleaned):
                errors.append('duplicate-options')
            if qtype == 'single' and len(options) != 4:
                errors.append('single-requires-four-options')
            if qtype == 'multiple' and not (4 <= len(options) <= 6):
                errors.append('multiple-option-count')
            if len(EMBEDDED_OPTION.findall(prompt)) >= 2:
                errors.append('embedded-options-in-prompt')
        if qtype == 'single':
            if not isinstance(answer, int) or isinstance(answer, bool) or not isinstance(options, list) or not (0 <= answer < len(options)):
                errors.append('invalid-single-answer')
        elif qtype == 'multiple':
            if not isinstance(answer, list) or not answer or len(set(answer)) != len(answer) or any(not isinstance(x, int) or not isinstance(options, list) or not (0 <= x < len(options)) for x in answer):
                errors.append('invalid-multiple-answer')
    elif qtype == 'fill':
        if not (isinstance(answer, str) and answer.strip()) and not (isinstance(answer, list) and answer):
            errors.append('invalid-fill-answer')
        if '____' not in prompt and '___' not in prompt:
            errors.append('fill-blank-missing')
    elif qtype == 'short':
        if not isinstance(parts, list) or len(parts) < 2:
            errors.append('short-parts-missing')
        else:
            total = 0
            for part in parts:
                if not isinstance(part, dict):
                    errors.append('invalid-part'); continue
                if not str(part.get('id') or '').strip() or not str(part.get('label') or '').strip():
                    errors.append('part-label-missing')
                points = part.get('points')
                if not isinstance(points, (int, float)) or points <= 0:
                    errors.append('part-points-invalid')
                else:
                    total += points
                if not str(part.get('reference') or '').strip():
                    errors.append('part-reference-missing')
            if total <= 0:
                errors.append('parts-points-total-invalid')
    if '正确答案是' in prompt or re.search(r'[（(]\s*[A-DＡ-Ｄ]\s*[）)]\s*$', prompt):
        errors.append('possible-answer-leak-in-prompt')
    if qtype in ('single', 'multiple') and isinstance(answer, int) and isinstance(options, list) and 0 <= answer < len(options):
        # Explanation must at least name the selected option or give a derivation value.
        marker = str(options[answer])
        if len(marker) >= 2 and marker not in explanation and not re.search(r'答案|故选|选\s*[A-D]', explanation):
            warnings.append('explanation-may-not-match-answer')
    return StructuralResult(not errors, errors, warnings)


# ---------------------------------------------------------------- deterministic
def _option_index(options, value):
    target = normalise_text(value)
    for index, option in enumerate(options or []):
        text = normalise_text(option)
        if text == target or text.endswith(target) or text.startswith(target):
            return index
    return None


def deterministic_insertion(question):
    prompt = question.get('prompt') or ''
    if '顺序表' not in prompt or '插入' not in prompt or '第 i 个元素' not in prompt and '第 i 个' not in prompt:
        return None
    if '长度为 n' not in prompt and '长度为n' not in prompt:
        return None
    before = '之前' in prompt or '前插入' in prompt or '前插' in prompt
    after = '之后' in prompt or '后插入' in prompt or '后插' in prompt
    if not (before or after):
        return None
    # The template uses n and i as variables; answer must be one of the option expressions.
    candidates = {'n-i+1' if before else 'n-i'}
    chosen = None
    for cand in candidates:
        idx = _option_index(question.get('options'), cand)
        if idx is not None:
            chosen = idx
    if chosen is None:
        return None
    return {'status': 'pass' if question.get('answer') == chosen else 'fail',
            'computedAnswer': chosen, 'computedIndex': chosen,
            'computedExpression': candidates.pop(),
            'reason': '按顺序表插入移动定义 n-i+1（在 i 前）或 n-i（在 i 后）'}


def deterministic_array_address(question):
    prompt = question.get('prompt') or ''
    m = re.search(r'A\[0\.\.(\d+)\]\[0\.\.(\d+)\]', prompt)
    if not m or '行优先' not in prompt:
        return None
    m2 = re.search(r'每个元素占\s*(\d+)\s*个?字节', prompt)
    m3 = re.search(r'(?:首地址|A\[0\]\[0\]\s*的地址)\s*(?:为|=)?\s*(\d+)', prompt)
    address_matches = re.findall(r'A\[(\d+)\]\[(\d+)\]\s*的地址', prompt)
    if not (m2 and m3 and address_matches):
        return None
    rows = int(m.group(1)) + 1
    cols = int(m.group(2)) + 1
    size = int(m2.group(1))
    base = int(m3.group(1))
    # The last A[x][y] address mention is the requested element; A[0][0] is the base.
    r, c = int(address_matches[-1][0]), int(address_matches[-1][1])
    computed = base + (r * cols + c) * size
    idx = _option_index(question.get('options'), str(computed))
    if idx is None:
        return {'status': 'fail', 'computedAnswer': computed, 'reason': '计算值不在选项中'}
    return {'status': 'pass' if question.get('answer') == idx else 'fail',
            'computedAnswer': computed, 'computedIndex': idx,
            'reason': f'行优先偏移 ({r}×{cols}+{c})×{size}+{base}={computed}'}


def deterministic_binary_search(question):
    prompt = question.get('prompt') or ''
    if '折半查找' not in prompt and '二分查找' not in prompt:
        return None
    # Reject ambiguous rounding conventions: require explicit lower-mid or upper-mid text.
    low_mid = '向下取整' in prompt or 'mid=floor' in prompt or 'mid = floor' in prompt or '低中位' in prompt
    high_mid = '向上取整' in prompt or 'mid=ceil' in prompt or 'mid = ceil' in prompt or '高中位' in prompt
    if not (low_mid or high_mid):
        return {'status': 'needs_manual', 'reason': '未明确 mid 取整约定，不能程序验证'}
    m = re.search(r'[（(]([^（）()]*\d[^（）()]*)[）)]\s*(?:进行)?折半查找', prompt)
    if not m:
        m = re.search(r'对有序表\s*[（(]([^）)]*)[）)]', prompt)
    target = re.search(r'查找(?:关键字)?\s*(\d+)', prompt)
    if not m or not target:
        return None
    try:
        values = [int(x) for x in re.findall(r'\d+', m.group(1))]
    except ValueError:
        return None
    target_value = int(target.group(1))
    low, high = 0, len(values) - 1
    sequence = []
    while low <= high and len(sequence) < 32:
        mid = (low + high) // 2 if low_mid else (low + high + 1) // 2
        sequence.append(values[mid])
        if values[mid] == target_value:
            break
        if values[mid] < target_value:
            low = mid + 1
        else:
            high = mid - 1
    expected = '、'.join(str(x) for x in sequence)
    # Options may use commas/spaces; compare compactly.
    def compact(v):
        return re.sub(r'[^0-9]', ',', str(v)).strip(',')
    idx = _option_index(question.get('options'), expected)
    if idx is None:
        for i, option in enumerate(question.get('options') or []):
            if compact(option) == compact(expected):
                idx = i; break
    return {'status': 'pass' if idx is not None and question.get('answer') == idx else 'fail',
            'computedAnswer': expected, 'computedIndex': idx,
            'reason': '按题目明确的中位取整约定计算出的比较序列为 ' + expected}


def deterministic_verification(question):
    """Run the question's own parameterised verification specification.

    Only questions carrying an explicit 'verification' block are affected; all
    other questions keep the previous template checkers unchanged.  A malformed
    or mismatching specification fails closed instead of being ignored.
    """
    spec = question.get('verification')
    if not isinstance(spec, dict) or not spec.get('checks'):
        return None
    result = _verify_parameterised(question)
    result['checker'] = 'deterministic_verification'
    return result


DETERMINISTIC_CHECKS = (deterministic_verification, deterministic_insertion,
                        deterministic_array_address, deterministic_binary_search)


def deterministic_check(question):
    for check in DETERMINISTIC_CHECKS:
        result = check(question)
        if result is not None:
            result['checker'] = check.__name__
            return result
    return {'status': 'not_applicable', 'reason': '没有匹配到可信参数化题模，需独立审校'}


# ---------------------------------------------------------------- audit record helpers
def verdict_from(question, structural, deterministic, independent, semantic):
    reasons = []
    if not structural.ok:
        reasons.extend('structural:' + item for item in structural.errors)
    if deterministic.get('status') == 'fail':
        reasons.append('deterministic:' + str(deterministic.get('reason'))[:300])
    if deterministic.get('status') == 'needs_manual':
        reasons.append('deterministic-needs-manual')
    if not independent or independent.get('status') != 'ok':
        reasons.append('independent:' + str((independent or {}).get('reason') or 'not-run')[:300])
    if not semantic or semantic.get('status') != 'ok':
        reasons.append('semantic:' + str((semantic or {}).get('reason') or 'not-run')[:300])
    return ('approved' if not reasons else 'rejected'), reasons


def independent_answer_matches(question, independent):
    if not isinstance(independent, dict):
        return False
    if independent.get('status') not in (None, 'ok'):
        return False
    if isinstance(independent.get('result'), dict):
        independent = independent['result']
    qtype = question.get('type')
    if qtype in ('single', 'fill'):
        if _answer_equal(qtype, question.get('answer'), independent.get('finalAnswer')):
            return True
        if qtype == 'fill':
            # Independent solvers often answer a fill-in with a list of accepted
            # phrasings, or append a short parenthetical explanation. Accept those
            # equivalent forms, but never a different term: a prefix only counts when
            # the next character is punctuation/space (not part of a longer word).
            def norm(value):
                return re.sub(r'\s+', '', str(value or '')).lower().strip('。.,，；;')

            accepted = question.get('answer')
            accepted = accepted if isinstance(accepted, list) else [accepted]
            values = []
            candidate = independent.get('finalAnswer')
            if isinstance(candidate, list):
                values.extend(candidate)
            elif candidate not in (None, ''):
                values.append(candidate)
            parts = independent.get('parts') or {}
            if isinstance(parts, dict):
                for part in parts.values():
                    if isinstance(part, dict):
                        for key in ('answer', 'finalAnswer', 'value'):
                            if part.get(key) not in (None, ''):
                                values.append(part[key])
                    elif part not in (None, ''):
                        values.append(part)
            for value in values:
                text = norm(value)
                for option in accepted:
                    target = norm(option)
                    if not target or not text:
                        continue
                    if text == target:
                        return True
                    if text.startswith(target):
                        boundary = text[len(target)]
                        if boundary in '（(：:，,。.;；、/ ':
                            return True
            return False
        return False
    if qtype == 'multiple':
        return _answer_equal('multiple', question.get('answer'), independent.get('finalAnswer'))
    if qtype == 'short':
        got = independent.get('parts') or {}
        expected = question.get('parts') or []
        if not isinstance(got, dict):
            return False
        return all(str(got.get(str(part.get('id'))) or '').strip() for part in expected)
    return False


def audit_payload(question, structural, deterministic, independent, semantic, model):
    verdict, reasons = verdict_from(question, structural, deterministic, independent, semantic)
    return {
        'auditVersion': AUDIT_VERSION, 'rulesVersion': RULES_VERSION,
        'questionId': question.get('id'), 'contentHash': content_hash(question),
        'scene': question.get('scene', ''), 'subject': question.get('subject', ''),
        'qtype': question.get('type', ''),
        'structural': structural.as_dict(),
        'deterministic': deterministic,
        'independent': independent,
        'semantic': semantic,
        'verdict': verdict, 'failureReasons': reasons,
        'model': model, 'inputHash': hashlib.sha256(json.dumps(question, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }
