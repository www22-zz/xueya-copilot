"""Prepare the pre-audit candidate file: local gate + originality/dedup report.

Consumes .tmp/r4-expansion/ds/generated-raw.json, writes candidates-preaudit.json
and preaudit-report.json under the same allowed directory.
"""
from __future__ import annotations

import json
from collections import Counter

from scripts.r4_expansion import ds_common
from backend.xueya.question_audit import structural_check

RAW = ds_common.TMP / "generated-raw.json"
OUT = ds_common.TMP / "candidates-preaudit.json"
REPORT = ds_common.TMP / "preaudit-report.json"


def main():
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    questions = raw["questions"]
    existing = ds_common.load_existing_ds()
    rows = []
    clean = []
    for q in questions:
        structural = structural_check(q)
        local = ds_common.local_validate(q)
        issues = sorted(set(local) | set("structural:" + error for error in structural.errors))
        record = {"id": q.get("id"), "type": q.get("type"), "topic": q.get("topic"),
                  "structuralOk": structural.ok, "structuralErrors": structural.errors,
                  "structuralWarnings": structural.warnings, "localIssues": local, "issues": issues}
        rows.append(record)
        if not issues:
            clean.append(q)
    dedupe = ds_common.dedupe_report(clean, existing)
    flagged = [row for row in dedupe if row["flagged"]]
    flagged_ids = {row["id"] for row in flagged}
    if flagged_ids:
        clean = [q for q in clean if q.get("id") not in flagged_ids]
    OUT.write_text(json.dumps({"questions": clean}, ensure_ascii=False, indent=1), encoding="utf-8")
    report = {
        "generated": len(questions),
        "clean": len(clean),
        "failedLocalGate": [row for row in rows if row["issues"]],
        "dedupeFlagged": flagged,
        "types": dict(Counter(q.get("type") for q in clean)),
        "topics": dict(Counter(q.get("topic") for q in clean)),
        "difficulty": dict(Counter(q.get("difficulty") for q in clean)),
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("generated", "clean", "types", "topics", "difficulty")}, ensure_ascii=False, indent=1))
    if report["failedLocalGate"]:
        print("LOCAL-GATE-FAIL", json.dumps(report["failedLocalGate"], ensure_ascii=False, indent=1))
    if flagged:
        print("DEDUPE-FLAGGED", json.dumps(flagged, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
