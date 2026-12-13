"""One-off real-API smoke test; writes only under .tmp/r4-expansion/ds."""
import json

from scripts.r4_expansion import ds_common

client = ds_common.patch_client()
record = client.call(
    "ds-batch1:ping",
    [{"role": "system", "content": "\u53ea\u8f93\u51fa JSON\u3002"},
     {"role": "user", "content": "\u8bf7\u8f93\u51fa {\"ok\":true,\"ds_topic\":\"\u6570\u636e\u7ed3\u6784\u4e2d KMP next \u6570\u7ec4\u7684\u4f5c\u7528\"}\u3002"}],
    model="deepseek-v4.1-flash", max_tokens=200, temperature=0,
    thinking={"type": "disabled"}, timeout=120,
)
print(json.dumps({"content": record.get("content"), "model": record.get("model"), "usage": record.get("usage")}, ensure_ascii=False))
print("calls-log-exists", ds_common.CALLS.exists(), "api-cache-files", len(list(ds_common.API_CACHE.glob("*.json"))) if ds_common.API_CACHE.exists() else 0)
