from urllib.parse import urlsplit, parse_qs
import json
import os
import pytest
import quick_start


def test_launcher_requests_dark_theme_without_changing_route(tmp_path, monkeypatch):
    monkeypatch.setattr(quick_start, 'ROOT', tmp_path)
    quick_start.save_target('http://127.0.0.1:43210/?existing=1#home')
    target = urlsplit((tmp_path / '.xueya-data/launch-url.txt').read_text())
    assert target.netloc == '127.0.0.1:43210'
    assert target.fragment == 'home'
    assert parse_qs(target.query) == {'existing': ['1'], 'theme': ['dark']}


def test_launcher_rejects_nonlocal_browser_target(tmp_path, monkeypatch):
    monkeypatch.setattr(quick_start, 'ROOT', tmp_path)
    with pytest.raises(RuntimeError, match='本机'):
        quick_start.save_target('https://example.com/')


def test_prepare_restores_browser_handler_after_host_failure(monkeypatch):
    original = quick_start.launch.webbrowser.open
    monkeypatch.setattr(quick_start.sys, 'argv', ['quick_start.py', '--prepare'])
    monkeypatch.setattr(quick_start.os, 'chdir', lambda _: None)
    monkeypatch.setattr(quick_start, 'configure_local_delivery', lambda: None)
    def fail():
        raise RuntimeError('host failed')
    monkeypatch.setattr(quick_start.launch, 'main', fail)
    with pytest.raises(RuntimeError, match='host failed'):
        quick_start.main()
    assert quick_start.launch.webbrowser.open is original


def test_delivery_launcher_reuses_restored_service_and_preserves_env(tmp_path, monkeypatch):
    monkeypatch.setattr(quick_start, 'ROOT', tmp_path)
    data = tmp_path / '.tmp/delivery/db'
    data.mkdir(parents=True)
    (data / 'workspace.sqlite').touch()
    (data / 'server.json').write_text(json.dumps({'port': 4199, 'instanceId': 'local'}))
    original = b'XUEYA_DATA_DIR=C:\\Users\\previous\\data\n'
    (tmp_path / '.env').write_bytes(original)
    monkeypatch.setattr(quick_start.launch, 'ready', lambda base, instance: base.endswith(':4199') and instance == 'local')
    # Keep the helper's environment changes inside this test.
    monkeypatch.setattr(quick_start.os, 'environ', dict(os.environ))
    quick_start.configure_local_delivery()
    assert quick_start.os.environ['XUEYA_DATA_DIR'] == str(data.resolve())
    assert quick_start.os.environ['PORT'] == '4199'
    assert (tmp_path / '.env').read_bytes() == original
    assert (tmp_path / '.tmp/temp').is_dir()
    assert quick_start.os.environ['RAG_EMBEDDING_API_KEY'] == ''


def test_delivery_launcher_leaves_occupied_port_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(quick_start, 'ROOT', tmp_path)
    data = tmp_path / '.tmp/delivery/db'
    data.mkdir(parents=True)
    (data / 'workspace.sqlite').touch()
    monkeypatch.setattr(quick_start.os, 'environ', dict(os.environ))
    bound = []
    class Probe:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def setsockopt(self, *args): pass
        def bind(self, address):
            bound.append(address[1])
            if address[1] == 4198:
                raise OSError('already in use')
    monkeypatch.setattr(quick_start.socket, 'socket', Probe)
    quick_start.configure_local_delivery()
    assert bound == [4198, 4199]
    assert quick_start.os.environ['PORT'] == '4199'


def test_launcher_prefers_primary_workspace_and_preserves_embedding_key(tmp_path, monkeypatch):
    monkeypatch.setattr(quick_start, 'ROOT', tmp_path)
    delivery = tmp_path / '.tmp/delivery/db'
    delivery.mkdir(parents=True)
    (delivery / 'workspace.sqlite').touch()
    primary = tmp_path / '.xueya-data'
    primary.mkdir(parents=True)
    (primary / 'workspace.sqlite').touch()
    env = dict(os.environ)
    env['RAG_EMBEDDING_API_KEY'] = 'configured-secret'
    env.pop('XUEYA_DATA_DIR', None)
    env.pop('XUEYA_USE_DELIVERY_DB', None)
    monkeypatch.setattr(quick_start.os, 'environ', env)
    quick_start.configure_local_delivery()
    assert 'XUEYA_DATA_DIR' not in quick_start.os.environ
    assert quick_start.os.environ['RAG_EMBEDDING_API_KEY'] == 'configured-secret'


def test_slow_existing_host_is_reused(tmp_path, monkeypatch):
    from backend.xueya import server
    metadata = tmp_path / 'server.json'
    metadata.write_text(json.dumps({'pid': 123, 'port': 4198, 'instanceId': 'same'}))
    responses = iter([False, True])
    monkeypatch.setattr(quick_start.launch, 'ready', lambda *args: next(responses))
    monkeypatch.setattr(server, 'pid_alive', lambda pid: True)
    monkeypatch.setattr(quick_start.launch.time, 'sleep', lambda _: None)
    assert quick_start.launch.existing_host(metadata) == 'http://127.0.0.1:4198'


def test_unresponsive_live_host_blocks_duplicate_start(tmp_path, monkeypatch):
    from backend.xueya import server
    metadata = tmp_path / 'server.json'
    original = json.dumps({'pid': 123, 'port': 4198, 'instanceId': 'same'})
    metadata.write_text(original)
    monkeypatch.setattr(quick_start.launch, 'ready', lambda *args: False)
    monkeypatch.setattr(server, 'pid_alive', lambda pid: True)
    with pytest.raises(RuntimeError, match='未重复启动'):
        quick_start.launch.existing_host(metadata, timeout=0)
    assert metadata.read_text() == original
