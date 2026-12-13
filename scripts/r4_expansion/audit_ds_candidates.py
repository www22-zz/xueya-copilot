"""Thin path-redirecting wrapper around the existing qa-v2.0 audit runner.

The audit logic itself is untouched: this only points the existing script cache and
output into .tmp/r4-expansion/ds/ (and the shared AI client cache/ledger into the
same allowed directory), then calls scripts.audit_questions_v2.main with the exact
--source custom --file workflow.
"""
from __future__ import annotations

import argparse

from scripts.r4_expansion import ds_common


def main(argv=None):
    ds_common.patch_client()
    from scripts import audit_questions_v2 as audit
    audit.CACHE = ds_common.TMP / "qa-audit-cache"
    audit.OUT = ds_common.TMP / "qa-audit-out"
    parser = argparse.ArgumentParser(description="audit_questions_v2 --source custom wrapper")
    parser.add_argument("--file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    options = parser.parse_args(argv)
    audit_args = ["--source", "custom", "--file", options.file, "--out", options.out,
                  "--batch-size", str(options.batch_size), "--workers", str(options.workers)]
    if options.limit:
        audit_args.extend(["--limit", str(options.limit)])
    if options.ids:
        audit_args.extend(["--ids", options.ids])
    return audit.main(audit_args)


if __name__ == "__main__":
    raise SystemExit(main())
