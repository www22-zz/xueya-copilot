"""Double-click launcher: bootstrap Python, reuse the host, open the real HTTP page."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parents[1]


def run(command):
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode:
        raise RuntimeError('环境准备失败，请查看上方提示。')


def ready(base, instance=None, timeout=2.0):
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(base+'/api/health', timeout=timeout) as response:
            value = json.load(response)
        return value.get('ok') is True and (not instance or value.get('instanceId') == instance)
    except (OSError, ValueError):
        return False


def existing_host(metadata, timeout=30):
    """A slow live host must never cause a second process on its database."""
    try:
        identity = json.loads(metadata.read_text(encoding='utf-8'))
        base = 'http://127.0.0.1:' + str(int(identity['port']))
        instance = identity['instanceId']
        pid = identity['pid']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if ready(base, instance):
        return base
    from backend.xueya.server import pid_alive
    if not pid_alive(pid):
        return None
    print('已有本地服务正在运行，等待响应…', flush=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(.5)
        if ready(base, instance):
            return base
        if not pid_alive(pid):
            return None
    raise RuntimeError('已有本地服务仍在运行，但暂未响应；未重复启动，也未修改数据库。请稍后重试。')


def wait_ready(base, instance=None, timeout=5.0, interval=.25):
    """Give an existing or freshly starting service time to answer a slow health check."""
    deadline = time.monotonic() + max(0.1, timeout)
    while True:
        # Call with the original two positional arguments so existing launcher
        # callers/mocks that monkeypatch ready(base, instance) keep working.
        if ready(base, instance):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def process_alive(pid):
    """Return whether the published service PID is still alive (Windows-safe)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.GetExitCodeProcess.restype = wintypes.BOOL
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle.restype = wintypes.BOOL
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return ctypes.get_last_error() != 87  # access denied still means alive
            try:
                code = wintypes.DWORD()
                return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
            finally:
                kernel.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def port_open(port, timeout=.5):
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=timeout):
            return True
    except (OSError, TypeError, ValueError):
        return False


def existing_service_busy(identity):
    """The published service PID is alive and listening, even if health timed out."""
    try:
        return bool(identity.get('pid')) and process_alive(identity['pid']) and port_open(identity['port'])
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def open_existing_busy(base):
    print('本地服务已经运行（当前响应较慢），正在直接打开星球首页；如页面未加载请稍后刷新。', flush=True)
    webbrowser.open(base+'/#home')


def main():
    os.chdir(ROOT)
    if sys.version_info < (3, 11):
        raise RuntimeError('请先安装 Python 3.11 或更新版本，再双击启动文件。')
    python = ROOT/'.venv/Scripts/python.exe'
    if python.exists():
        probe = subprocess.run([str(python), '-c', 'import sys'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if probe.returncode:
            backup = ROOT/'.migration-backup'/('unusable-venv-'+str(time.time_ns()))
            backup.parent.mkdir(parents=True, exist_ok=True)
            source = (ROOT/'.venv').resolve()
            if not source.is_relative_to(ROOT.resolve()) or not backup.resolve().is_relative_to(ROOT.resolve()):
                raise RuntimeError('环境备份路径不正确。')
            source.rename(backup)
    if not python.exists():
        print('首次启动：正在创建 Python 环境…', flush=True)
        run([sys.executable, '-m', 'venv', str(ROOT/'.venv')])
    lockfile = ROOT/'requirements.lock'
    digest = hashlib.sha256(lockfile.read_bytes()).hexdigest()
    marker = ROOT/'.venv/xueya-launch-dependencies.txt'
    if not marker.exists() or marker.read_text(encoding='utf-8') != digest:
        probe = subprocess.run([str(python), '-X', 'utf8', '-c',
            "import importlib.metadata as m,pathlib,sys; from packaging.requirements import Requirement; rows=[Requirement(s.strip()) for s in pathlib.Path('requirements.lock').read_text().splitlines() if '==' in s and not s.lstrip().startswith('#')]; sys.exit(any(m.version(r.name) not in r.specifier for r in rows if r.marker is None or r.marker.evaluate()))"], cwd=ROOT,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # On first use the existing project environment can already be prepared.
        if marker.exists() or probe.returncode:
            print('首次启动或依赖有更新：正在安装项目依赖，请稍候…', flush=True)
            run([str(python), '-m', 'pip', 'install', '-r', str(lockfile)])
        marker.write_text(digest, encoding='utf-8')
    if Path(sys.executable).resolve() != python.resolve():
        run([str(python), '-X', 'utf8', str(Path(__file__).resolve())])
        return
    sys.path.insert(0, str(ROOT))
    from backend.xueya.config import load_config
    config = load_config()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    metadata = config.data_dir/'server.json'
    if metadata.exists():
        try:
            identity = json.loads(metadata.read_text(encoding='utf-8'))
            base = 'http://127.0.0.1:'+str(int(identity['port']))
            if wait_ready(base, identity['instanceId'], timeout=4.0):
                print('本地服务已经运行，正在打开星球首页。', flush=True)
                webbrowser.open(base+'/#home')
                return
            if existing_service_busy(identity):
                # A healthy service can be busy in a long synchronous read; a
                # second launcher must reuse it rather than spawn a duplicate
                # process that the single-instance lock immediately rejects.
                open_existing_busy(base)
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
    env = {**os.environ, 'PYTHONUTF8': '1'}
    stdout = (config.data_dir/'launcher.out.log').open('ab')
    stderr = (config.data_dir/'launcher.err.log').open('ab')
    print('正在启动本地服务…', flush=True)
    try:
        process = subprocess.Popen([str(python), '-X', 'utf8', '-m', 'backend.xueya.server'], cwd=ROOT,
            env=env, stdout=stdout, stderr=stderr,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    finally:
        stdout.close()
        stderr.close()
    for _ in range(150):
        if metadata.exists():
            try:
                identity = json.loads(metadata.read_text(encoding='utf-8'))
                base = 'http://127.0.0.1:'+str(int(identity['port']))
                if ready(base, identity['instanceId']):
                    print('启动完成，正在打开星球首页。关闭此窗口不会停止服务。', flush=True)
                    webbrowser.open(base+'/#home')
                    return
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if process.poll() is not None:
            # A second launcher can lose the single-instance race to a healthy
            # service that was briefly too busy for the first health probe.  Re-check
            # the published instance before treating the fast exit as a failure.
            try:
                identity = json.loads(metadata.read_text(encoding='utf-8'))
                base = 'http://127.0.0.1:'+str(int(identity['port']))
                if wait_ready(base, identity['instanceId'], timeout=3.0):
                    print('本地服务已经运行，正在打开星球首页。', flush=True)
                    webbrowser.open(base+'/#home')
                    return
                if existing_service_busy(identity):
                    open_existing_busy(base)
                    return
            except (OSError, ValueError, KeyError, TypeError):
                pass
            break
        time.sleep(.2)
    if metadata.exists():
        try:
            identity = json.loads(metadata.read_text(encoding='utf-8'))
            if existing_service_busy(identity):
                open_existing_busy('http://127.0.0.1:'+str(int(identity['port'])))
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
    raise RuntimeError('服务未能启动。请查看 '+str(config.data_dir/'launcher.err.log')+'；可能有其他程序占用了端口。')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('\n启动失败：'+str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
