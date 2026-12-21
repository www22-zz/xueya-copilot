"""Launcher readiness must tolerate a transiently slow existing service."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import scripts.launch as launch


def test_wait_ready_retries_transient_probe_failures(monkeypatch):
    calls = []

    def fake_ready(base, instance=None, timeout=2.0):
        calls.append((base, instance))
        return len(calls) >= 3

    monkeypatch.setattr(launch, 'ready', fake_ready)
    assert launch.wait_ready('http://127.0.0.1:9999', 'instance-1', timeout=1, interval=.01) is True
    assert len(calls) == 3
    assert all(instance == 'instance-1' for _, instance in calls)


def test_wait_ready_returns_false_after_deadline(monkeypatch):
    monkeypatch.setattr(launch, 'ready', lambda *a, **k: False)
    started = time.monotonic()
    assert launch.wait_ready('http://127.0.0.1:9999', timeout=.08, interval=.01) is False
    assert time.monotonic() - started >= .06


def _slow_health_server(delay=.35, instance='slow-instance'):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(delay)
            data = json.dumps({'ok': True, 'instanceId': instance}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, 'http://127.0.0.1:' + str(server.server_address[1])


def test_ready_timeout_and_wait_ready_recovery_against_slow_health():
    server, base = _slow_health_server()
    try:
        assert launch.ready(base, 'slow-instance', timeout=.08) is False
        assert launch.wait_ready(base, 'slow-instance', timeout=3.0, interval=.05) is True
        assert launch.wait_ready(base, 'other-instance', timeout=.2, interval=.05) is False
    finally:
        server.shutdown()
        server.server_close()


def test_busy_existing_service_is_recognized_by_live_pid_and_listening_port():
    import os
    import socket
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(4)
    port = listener.getsockname()[1]
    try:
        assert launch.process_alive(os.getpid()) is True
        assert launch.port_open(port) is True
        assert launch.existing_service_busy({'pid': os.getpid(), 'port': port}) is True
        assert launch.existing_service_busy({'pid': 2147483647, 'port': port}) is False
        assert launch.existing_service_busy({'pid': os.getpid(), 'port': 1}) is False
        assert launch.existing_service_busy({}) is False
    finally:
        listener.close()


def test_launcher_reuses_busy_published_service_without_spawning_duplicate(tmp_path, monkeypatch):
    import hashlib
    import os
    import socket
    from types import SimpleNamespace
    from scripts import launch

    python = tmp_path / '.venv/Scripts/python.exe'
    python.parent.mkdir(parents=True)
    python.touch()
    (tmp_path / 'requirements.lock').write_bytes(b'')
    (tmp_path / '.venv/xueya-launch-dependencies.txt').write_text(hashlib.sha256(b'').hexdigest())
    directory = tmp_path / 'data'
    directory.mkdir()
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(4)
    port = listener.getsockname()[1]
    (directory / 'server.json').write_text(json.dumps({'port': port, 'instanceId': 'busy-service', 'pid': os.getpid()}))
    monkeypatch.setattr(launch, 'ROOT', tmp_path)
    monkeypatch.setattr(launch.sys, 'executable', str(python))
    monkeypatch.setattr(launch.os, 'chdir', lambda path: None)
    monkeypatch.setattr(launch.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=0))
    import backend.xueya.config as config_module
    monkeypatch.setattr(config_module, 'load_config', lambda: SimpleNamespace(data_dir=directory))
    monkeypatch.setattr(launch, 'ready', lambda *a, **k: False)
    def fail_spawn(*a, **k):
        raise AssertionError('launcher must not spawn a duplicate while the published service is alive')
    monkeypatch.setattr(launch.subprocess, 'Popen', fail_spawn)
    opened = []
    monkeypatch.setattr(launch.webbrowser, 'open', opened.append)
    try:
        launch.main()
    finally:
        listener.close()
    assert opened == [f'http://127.0.0.1:{port}/#home']
