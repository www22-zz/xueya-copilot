"""Isolated acceptance guard must clear credentials and fail closed on egress."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run_guarded_probe():
    script = r'''
import json, os, socket
from scripts.check_isolated import isolate, CREDENTIAL_ENV
isolate()
out = {}
out["blank"] = all(os.environ.get(key) == "" for key in CREDENTIAL_ENV)
out["shared"] = os.environ.get("XUEYA_SHARED_EMBEDDING")
out["autoimport"] = [os.environ.get(k) for k in ("XUEYA_AUTO_IMPORT_DEMO", "XUEYA_AUTO_IMPORT_STACK", "XUEYA_AUTO_IMPORT_CORPUS")]
from backend.xueya.config import load_config
c = load_config()
out["config"] = {"api_key_empty": not bool(c.api_key), "tavily_empty": not bool(c.tavily_api_key),
                 "image_empty": not bool(c.image_api_key), "image_base_empty": c.image_base_url == "",
                 "audio_empty": not bool(c.audio_api_key)}
try:
    socket.getaddrinfo("example.com", 443)
    out["dns"] = "NOT_BLOCKED"
except AssertionError as error:
    out["dns"] = str(error)
try:
    socket.create_connection(("example.com", 443), timeout=1)
    out["connect"] = "NOT_BLOCKED"
except AssertionError as error:
    out["connect"] = str(error)
import httpx
try:
    httpx.get("https://api.moark.com/v1/embeddings", timeout=1)
    out["httpx"] = "NOT_BLOCKED"
except AssertionError as error:
    out["httpx"] = str(error)
import urllib.request
try:
    urllib.request.urlopen("https://api.tavily.com/search", timeout=1)
    out["urllib"] = "NOT_BLOCKED"
except AssertionError as error:
    out["urllib"] = str(error)
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(1)
port = srv.getsockname()[1]
client = socket.create_connection(("127.0.0.1", port), timeout=2)
srv.accept()
client.close()
srv.close()
out["loopback"] = "OK"
print(json.dumps(out))
'''
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONPATH'] = str(ROOT)
    return subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding='utf-8', timeout=30)


def test_isolated_guard_clears_credentials_blocks_external_and_allows_loopback():
    result = _run_guarded_probe()
    assert result.returncode == 0, result.stderr[-2000:]
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload['blank'] is True
    assert payload['shared'] == '0'
    assert payload['autoimport'] == ['0', '0', '0']
    assert payload['config'] == {'api_key_empty': True, 'tavily_empty': True, 'image_empty': True,
                                  'image_base_empty': True, 'audio_empty': True}
    for key, prefix in (('dns', 'UNMOCKED_EXTERNAL_DNS_BLOCKED'),
                        ('connect', 'UNMOCKED_EXTERNAL_DNS_BLOCKED'),
                        ('httpx', 'UNMOCKED_EXTERNAL_HTTP_BLOCKED'),
                        ('urllib', 'UNMOCKED_EXTERNAL_HTTP_BLOCKED')):
        assert payload[key].startswith(prefix), (key, payload[key])
    assert payload['loopback'] == 'OK'
