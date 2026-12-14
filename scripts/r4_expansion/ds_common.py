"""R4 408-DS expansion shared helpers.

Only redirects the existing AI client cache/ledger and provides local
validation/dedup helpers. Existing audit logic is NOT modified.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = ROOT / ".tmp" / "r4-expansion" / "ds"
DELIVER = ROOT / "backend" / "xueya" / "data" / "redesign" / "r4-expansion" / "ds"
TMP.mkdir(parents=True, exist_ok=True)
DELIVER.mkdir(parents=True, exist_ok=True)

API_CACHE = TMP / "api-cache"
CALLS = TMP / "calls.jsonl"
BANK = ROOT / "backend" / "xueya" / "data" / "redesign" / "exam408-generated.json"


def patch_client():
    """Point the shared AI client cache/ledger into this task allowed dir."""
    from scripts import ai_content_client as client
    client.CACHE = API_CACHE
    client.LOG = CALLS
    return client


def load_existing_ds():
    payload = json.loads(BANK.read_text(encoding="utf-8"))
    return [q for q in payload.get("questions") or [] if q.get("subject") == "\u6570\u636e\u7ed3\u6784"]


def norm(text):
    text = str(text or "").lower()
    text = re.sub(r"[\s\u3000]+", "", text)
    text = re.sub(r"[\u3002\uff0c\u3001\uff1b\uff1a\uff08\uff09()\[\]\u3010\u3011\u201c\u201d]", "", text)
    return text


def similarity(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def digit_skeleton(text):
    return re.sub(r"\d+", "#", norm(text))


def dedupe_report(questions, existing, *,
                  existing_raw=0.72, existing_skeleton=0.86,
                  internal_raw=0.78, internal_skeleton=0.90):
    """Return per-question max similarities and a flagged bit."""
    rows = []
    for i, q in enumerate(questions):
        prompt = q.get("prompt") or ""
        best_e = (0.0, "")
        best_es = (0.0, "")
        for old in existing:
            r = similarity(prompt, old.get("prompt") or "")
            if r > best_e[0]:
                best_e = (r, old.get("id") or "")
            rs = similarity(digit_skeleton(prompt), digit_skeleton(old.get("prompt") or ""))
            if rs > best_es[0]:
                best_es = (rs, old.get("id") or "")
        best_i = (0.0, "")
        best_is = (0.0, "")
        for j, other in enumerate(questions):
            if j == i:
                continue
            r = similarity(prompt, other.get("prompt") or "")
            if r > best_i[0]:
                best_i = (r, other.get("id") or "")
            rs = similarity(digit_skeleton(prompt), digit_skeleton(other.get("prompt") or ""))
            if rs > best_is[0]:
                best_is = (rs, other.get("id") or "")
        flagged = (best_e[0] >= existing_raw or best_es[0] >= existing_skeleton
                   or best_i[0] >= internal_raw or best_is[0] >= internal_skeleton)
        rows.append({"id": q.get("id"), "maxExisting": round(best_e[0], 3), "maxExistingId": best_e[1],
                     "maxExistingSkeleton": round(best_es[0], 3), "maxExistingSkeletonId": best_es[1],
                     "maxInternal": round(best_i[0], 3), "maxInternalId": best_i[1],
                     "maxInternalSkeleton": round(best_is[0], 3), "maxInternalSkeletonId": best_is[1],
                     "flagged": flagged})
    return rows


REQUIRED_FIELDS = ("id", "type", "topic", "prompt", "answer", "explanation", "difficulty",
                   "subject", "sourceType", "licenseStatus", "scene", "version")
VALID_TYPES = ("single", "multiple", "fill", "short")
BLOCKED = ("\u9009\u9879\u4e2d\u6ca1\u6709\u6b63\u786e\u7b54\u6848", "\u65e0\u6b63\u786e\u9009\u9879",
           "\u9009\u9879\u8bbe\u7f6e\u6709\u8bef", "\u9898\u76ee\u6709\u8bef", "\u4fee\u6b63\u9898\u610f",
           "\u9700\u91cd\u65b0\u5ba1\u89c6", "\u6700\u7ec8\u6309", "\u4e0d\u80fd\u786e\u5b9a",
           "\u65e0\u6cd5\u786e\u5b9a", "\u8bf4\u6cd5\u4e0d\u6210\u7acb")


def local_validate(q):
    """Local structural/basic checks before spending audit calls."""
    issues = []
    for field in REQUIRED_FIELDS:
        if q.get(field) in (None, "", []):
            issues.append("missing-" + field)
    qtype = q.get("type")
    if qtype not in VALID_TYPES:
        issues.append("bad-type")
    prompt = str(q.get("prompt") or "")
    explanation = str(q.get("explanation") or "")
    if len(prompt.strip()) < 20:
        issues.append("prompt-too-short")
    if len(explanation.strip()) < 60:
        issues.append("explanation-too-short")
    for marker in BLOCKED:
        if marker in explanation:
            issues.append("blocked-marker:" + marker)
    if "\u6b63\u786e\u7b54\u6848\u662f" in prompt or re.search(r"[\uff08(]\s*[A-D]\s*[\uff09)]\s*$", prompt):
        issues.append("answer-leak-in-prompt")
    options = q.get("options")
    if qtype in ("single", "multiple"):
        if not isinstance(options, list):
            issues.append("options-not-list")
        else:
            cleaned = [str(x).strip() for x in options]
            if any(not x for x in cleaned):
                issues.append("empty-option")
            if len(set(cleaned)) != len(cleaned):
                issues.append("duplicate-options")
            if qtype == "single" and len(options) != 4:
                issues.append("single-options!=4")
            if qtype == "multiple" and not (4 <= len(options) <= 6):
                issues.append("multiple-options-not-4..6")
    if qtype == "single":
        answer = q.get("answer")
        if not (isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer < 4):
            issues.append("single-answer-not-index")
    elif qtype == "multiple":
        answer = q.get("answer")
        if not (isinstance(answer, list) and answer and len(set(answer)) == len(answer)
                and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x < len(options or []) for x in answer)):
            issues.append("multiple-answer-not-index-list")
        elif answer != sorted(answer):
            issues.append("multiple-answer-not-sorted")
    elif qtype == "fill":
        answer = q.get("answer")
        if not (isinstance(answer, str) and answer.strip()) and not (isinstance(answer, list) and answer):
            issues.append("fill-answer-empty")
        if "____" not in prompt and "___" not in prompt:
            issues.append("fill-no-blank")
    elif qtype == "short":
        parts = q.get("parts")
        if not isinstance(parts, list) or len(parts) < 2:
            issues.append("short-parts-missing")
        else:
            for part in parts:
                if not isinstance(part, dict) or not part.get("id") or not part.get("label"):
                    issues.append("short-part-bad")
                    continue
                if not isinstance(part.get("points"), (int, float)) or part.get("points") <= 0:
                    issues.append("short-part-points")
                if not str(part.get("reference") or "").strip():
                    issues.append("short-part-reference")
            if not isinstance(q.get("answer"), str) or not q.get("answer").strip():
                issues.append("short-answer-missing")
    return issues
