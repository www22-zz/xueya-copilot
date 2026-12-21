"""Request/job ownership without mutating the shared platform's legacy identity."""
from contextvars import ContextVar
from contextlib import contextmanager
import hashlib

from fastapi import Request

owner_context = ContextVar('xueya_scope_owner', default=None)


def account_owner(record):
    # Persisted on rename; existing shared local-user data is never auto-assigned.
    return record.get('dataOwner') or 'account-' + hashlib.sha256(record['username'].encode()).hexdigest()[:40]


@contextmanager
def bind_owner(owner):
    token = owner_context.set(owner)
    try:
        yield
    finally:
        owner_context.reset(token)


class AccountBoundaryMiddleware:
    """Bind trusted account identity for the complete HTTP request lifetime.

    Access isolation lives in repository/scope checks. Approved public platform
    knowledge and authorized private responses pass through without output
    redaction or global SSE buffering; every JSON/SSE event keeps its native
    shape and timing.
    """
    def __init__(self, app, host):
        self.app, self.host = app, host

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope['path'].startswith('/api/'):
            return await self.app(scope, receive, send)
        request = Request(scope)
        account = getattr(self.host.state, 'account', None)
        record = account.current(request) if account and account.authorized(request) else None
        owner = account_owner(record) if record else None
        expected = request.headers.get('x-xueya-owner')
        if expected and owner != expected:
            from fastapi.responses import JSONResponse
            return await JSONResponse({'ok': False, 'error': 'ACCOUNT_CHANGED'}, status_code=409)(scope, receive, send)
        platform = getattr(self.host.state, 'platform', None)
        if owner and platform.db.one('SELECT 1 AS x FROM courses WHERE user_id=? LIMIT 1', (owner,)) is None:
            platform.repo.ensure_course(owner, {'id': 'course-default', 'name': '个人参考资料'})
        with bind_owner(owner):
            await self.app(scope, receive, send)
