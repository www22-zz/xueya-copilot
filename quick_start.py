"""Prepare the local host; Windows opens the user's default browser."""
from datetime import datetime
from contextlib import redirect_stdout, redirect_stderr
import json
import os
import socket
from pathlib import Path
import sys
from urllib.request import ProxyHandler, build_opener
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
import launch


def configure_local_delivery():
    """Use this checkout's restored delivery without rewriting the private .env."""
    # When the primary workspace DB exists, keep it and full .env credentials
    # (including RAG embedding) unless delivery snapshot mode is explicitly requested.
    if (ROOT / '.xueya-data/workspace.sqlite').is_file() and os.environ.get('XUEYA_USE_DELIVERY_DB') != '1':
        return
    data = ROOT / '.tmp/delivery/db'
    if not (data / 'workspace.sqlite').is_file():
        return
    temporary = ROOT / '.tmp/temp'
    temporary.mkdir(parents=True, exist_ok=True)
    os.environ.update({
        'XUEYA_DATA_DIR': str(data.resolve()),
        'TEMP': str(temporary.resolve()), 'TMP': str(temporary.resolve()),
        'XUEYA_CATALOG_ENABLED': '1',
        'XUEYA_AUTO_IMPORT_STACK': '0', 'XUEYA_AUTO_IMPORT_CORPUS': '0',
        'XUEYA_AUTO_IMPORT_DEMO': '0', 'XUEYA_SHARED_EMBEDDING': '0',
    })
    # Allow chat to load MIMO_API_KEY from .env. Keep auxiliary credentials disabled.
    for key in ('MIMO_AUDIO_API_KEY', 'MIMO_IMAGE_API_KEY',
                'TAVILY_API_KEY', 'RAG_EMBEDDING_API_KEY', 'RAG_RERANK_API_KEY',
                'RAG_OCR_API_KEY'):
        os.environ[key] = ''
    metadata = data / 'server.json'
    if metadata.exists():
        try:
            identity = json.loads(metadata.read_text(encoding='utf-8'))
            port = int(identity['port'])
            if launch.ready('http://127.0.0.1:' + str(port), identity['instanceId']):
                os.environ['PORT'] = str(port)
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for port in (4198, 4199):
        with socket.socket() as probe:
            if os.name == 'nt':
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                continue
        os.environ['PORT'] = str(port)
        return
    raise RuntimeError('4198 和 4199 均已占用；已有服务保持运行。')


def save_target(url, *args, **kwargs):
    parts = urlsplit(url)
    if parts.scheme != 'http' or parts.hostname != '127.0.0.1':
        raise RuntimeError('启动地址必须是本机 HTTP 服务')
    query = dict(parse_qsl(parts.query))
    query['theme'] = 'dark'
    state = ROOT / '.xueya-data'
    state.mkdir(parents=True, exist_ok=True)
    (state / 'launch-url.txt').write_text(urlunsplit(parts._replace(query=urlencode(query))), encoding='ascii')
    return True


def main():
    os.chdir(ROOT)
    configure_local_delivery()
    print('学涯启动器：默认浏览器 / 深色界面', flush=True)
    mode = sys.argv[1] if len(sys.argv) > 1 else '--prepare'
    if mode == '--prepare':
        original = launch.webbrowser.open
        try:
            launch.webbrowser.open = save_target
            launch.main()
        finally:
            launch.webbrowser.open = original
        return
    if mode != '--verify':
        raise RuntimeError('未知启动参数')
    from backend.xueya.config import load_config
    config = load_config()
    identity = json.loads((config.data_dir / 'server.json').read_text(encoding='utf-8'))
    base = 'http://127.0.0.1:' + str(int(identity['port']))
    if not launch.wait_ready(base, identity['instanceId'], timeout=8.0):
        if launch.existing_service_busy(identity):
            print('本地服务仍在运行但当前响应较慢，页面已请求打开；如尚未加载请稍后刷新。', flush=True)
            return
        raise RuntimeError('本地服务健康检查失败')
    with build_opener(ProxyHandler({})).open(base + '/', timeout=5) as response:
        if response.status != 200:
            raise RuntimeError('首页无法访问')
    print('本地服务与首页检查通过，已请求 Windows 默认浏览器打开。', flush=True)


class Tee:
    def __init__(self, console, log):
        self.console, self.log = console, log

    def write(self, text):
        self.console.write(text)
        self.log.write(text)
        self.log.flush()

    def flush(self):
        self.console.flush()
        self.log.flush()


def run():
    try:
        main()
        return 0
    except Exception as error:
        message = '启动失败：' + str(error)
        print(message, file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    directory = ROOT / '.xueya-data'
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'quick-start.log').open('a', encoding='utf-8') as log:
        log.write('\n=== ' + datetime.now().isoformat() + ' ===\n')
        with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
            raise SystemExit(run())
