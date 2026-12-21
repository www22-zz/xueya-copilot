"""Force opt-in performance switches for isolated acceptance regressions.

Usage: PYTHONPATH=performance-optimization/acceptance pytest -p flags_plugin ...
PERF_FLAGS=snapshot,parallel,embedding_cache,connection_reuse,evidence,reserved
"""
import os
from backend.xueya.config import Config

FLAGS = {
    "snapshot": ("retrieval_snapshot_cache", True),
    "parallel": ("retrieval_parallel", True),
    "embedding_cache": ("embedding_query_cache", True),
    "connection_reuse": ("embedding_connection_reuse", True),
    "evidence": ("evidence_version_fastpath", True),
    "reserved": ("text_reserved_slots", 1),
}
ENVS = {
    "snapshot": "XUEYA_RETRIEVAL_SNAPSHOT_CACHE",
    "parallel": "XUEYA_RETRIEVAL_PARALLEL",
    "embedding_cache": "XUEYA_EMBEDDING_QUERY_CACHE",
    "connection_reuse": "XUEYA_EMBEDDING_CONNECTION_REUSE",
    "evidence": "XUEYA_EVIDENCE_VERSION_FASTPATH",
}


def pytest_configure(config):
    selected = [x.strip() for x in os.environ.get("PERF_FLAGS", "").split(",") if x.strip()]
    fields = [FLAGS[x] for x in selected if x in FLAGS]
    for key in ("snapshot", "parallel", "embedding_cache", "connection_reuse", "evidence"):
        if key in selected:
            os.environ[ENVS[key]] = "1"
    if "reserved" in selected:
        os.environ["XUEYA_TEXT_RESERVED_SLOTS"] = "1"
    if not fields:
        return
    original = Config.__init__
    def wrapped(self, *args, **kwargs):
        for name, value in fields:
            kwargs.setdefault(name, value)
        original(self, *args, **kwargs)
    Config.__init__ = wrapped
