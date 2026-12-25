"""Run local checks with empty service credentials and fail-closed outbound control.

Usage:
    python -m scripts.check_isolated pytest -q [tests...]
    python -m scripts.check_isolated module scripts.check_learning_space_repair

This is for isolated acceptance/local checks only: it is NOT a production mode.
Before importing the application it clears every external-API credential in the
current process, disables shared/team embedding fallback and auto imports, then
blocks non-loopback HTTP(S), DNS and socket traffic.  Mocks/ASGI transports that
do not open sockets keep working; loopback HTTP for local test servers is allowed.
"""
from __future__ import annotations

import ipaddress
import os
import runpy
import socket
import sys
from urllib.parse import urlsplit

# Every external credential this repository currently knows how to read.  Set
# them to the empty string (not merely absent): load_config()/configured_service
# merge .env with os.environ and an explicit empty value wins over .env.
CREDENTIAL_ENV = (
    'DEEPSEEK_API_KEY', 'DEEPSEEK_SESSION_ID',
    'AUDIO_API_KEY', 'IMAGE_API_KEY', 'VIDEO_API_KEY',
    'RAG_EMBEDDING_API_KEY', 'RAG_OCR_API_KEY', 'RAG_RERANK_API_KEY',
    'TAVILY_API_KEY', 'OPENAI_API_KEY',
)

_INSTALLED = False


def _is_local_host(host) -> bool:
    """Allow loopback and unspecified local addresses, including localhost."""
    if host is None:
        return True
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode('ascii', 'ignore')
    text = str(host).strip().strip('[]')
    if not text:
        return True
    if text.lower() in ('localhost', 'localhost.localdomain', 'ip6-localhost'):
        return True
    try:
        address = ipaddress.ip_address(text.split('%', 1)[0])
    except ValueError:
        return False
    return bool(address.is_loopback or address.is_unspecified)


def _require_local_host(host, prefix='UNMOCKED_EXTERNAL_HTTP_BLOCKED'):
    if not _is_local_host(host):
        raise AssertionError(f'{prefix}: {host}')
    return True


def _block_external_http():
    import httpx
    sync = httpx.HTTPTransport.handle_request
    asynchronous = httpx.AsyncHTTPTransport.handle_async_request

    def guarded_sync(self, request):
        _require_local_host(request.url.host)
        return sync(self, request)

    async def guarded_async(self, request):
        _require_local_host(request.url.host)
        return await asynchronous(self, request)

    httpx.HTTPTransport.handle_request = guarded_sync
    httpx.AsyncHTTPTransport.handle_async_request = guarded_async

    # The web-search adapter uses urllib; blank keys must not be the only guard.
    import urllib.request

    original_open = urllib.request.urlopen

    def guarded_open(url, *args, **kwargs):
        address = url.full_url if isinstance(url, urllib.request.Request) else str(url)
        _require_local_host(urlsplit(address).hostname)
        return original_open(url, *args, **kwargs)

    urllib.request.urlopen = guarded_open


def _block_external_sockets():
    # Low-level last line of defence for http.client, asyncio, websockets, or any
    # future client that does not go through the patched httpx/urllib transports.
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo

    def address_allowed(address):
        if isinstance(address, tuple) and address:
            return _is_local_host(address[0])
        return True  # AF_UNIX/abstract paths are local

    def guarded_connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not address_allowed(address):
            raise AssertionError(f'UNMOCKED_EXTERNAL_SOCKET_BLOCKED: {address!r}')
        return original_connect(self, address)

    def guarded_connect_ex(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not address_allowed(address):
            raise AssertionError(f'UNMOCKED_EXTERNAL_SOCKET_BLOCKED: {address!r}')
        return original_connect_ex(self, address)

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host is not None and not _is_local_host(host):
            raise AssertionError(f'UNMOCKED_EXTERNAL_DNS_BLOCKED: {host!r}')
        return original_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    socket.getaddrinfo = guarded_getaddrinfo


def isolate():
    """Install the isolated-test guard in this process exactly once."""
    global _INSTALLED
    for key in CREDENTIAL_ENV:
        os.environ[key] = ''
    os.environ['IMAGE_BASE_URL'] = ''
    os.environ['AUDIO_BASE_URL'] = ''
    os.environ['VIDEO_API_KEY'] = ''
    os.environ['VIDEO_BASE_URL'] = ''
    # Never load separately provisioned team embedding credentials under guard.
    os.environ['XUEYA_SHARED_EMBEDDING'] = '0'
    os.environ['XUEYA_AUTO_IMPORT_DEMO'] = '0'
    os.environ['XUEYA_AUTO_IMPORT_STACK'] = '0'
    os.environ['XUEYA_AUTO_IMPORT_CORPUS'] = '0'
    os.environ['XUEYA_PRESERVE_LEGACY_DATA'] = '1'
    if not _INSTALLED:
        _block_external_http()
        _block_external_sockets()
        _INSTALLED = True


def main():
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python -m scripts.check_isolated pytest|module ...')
    isolate()
    mode, *args = sys.argv[1:]
    if mode == 'pytest':
        import pytest
        return pytest.main(args)
    if mode == 'module':
        module, *args = args
        sys.argv = [module, *args]
        runpy.run_module(module, run_name='__main__')
        return 0
    raise SystemExit('Expected pytest or module')


if __name__ == '__main__':
    raise SystemExit(main())
