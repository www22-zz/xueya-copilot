"""Stage 01 · local access protection for billable AI/parse endpoints."""
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.config import Config


def _client(tmp_path, **kwargs):
    app = create_app(Config(data_dir=tmp_path / 'data', **kwargs), start_jobs=False)
    return TestClient(app, base_url='http://127.0.0.1')


def _token(client):
    return client.get('/api/platform/bootstrap').json()['token']


def test_opt_in_local_token_rejects_missing_and_wrong_credentials(tmp_path):
    with _client(tmp_path, require_local_token=True) as client:
        token = _token(client)
        assert client.post('/api/parse?type=txt', content=b'hello').status_code == 401
        assert client.post('/api/parse?type=txt', content=b'hello', headers={'X-Xueya-Token': 'wrong'}).status_code == 401
        assert client.post('/api/ai', json={}).status_code == 401
        assert client.post('/api/ai', json={}, headers={'X-Xueya-Token': 'wrong'}).status_code == 401
        # Correct token reaches the handler: invalid request is 400, not 401.
        assert client.post('/api/parse?type=txt', content=b'hello', headers={'X-Xueya-Token': token}).status_code == 400
        assert client.post('/api/ai', json={}, headers={'X-Xueya-Token': token}).status_code == 400
        assert client.get('/api/health').status_code == 200


def test_billable_endpoints_reject_non_loopback_host(tmp_path):
    with _client(tmp_path, require_local_token=True) as client:
        token = _token(client)
        response = client.post('/api/ai', json={}, headers={'Host': 'evil.invalid', 'X-Xueya-Token': token})
        assert response.status_code == 403
        assert response.json()['error'] == 'ORIGIN_FORBIDDEN'
        # Cross-site Origin is rejected before the handler even with a valid token.
        response = client.post('/api/ai', json={}, headers={'Origin': 'https://evil.invalid', 'X-Xueya-Token': token})
        assert response.status_code == 403


def test_default_config_keeps_legacy_local_behavior(tmp_path):
    with _client(tmp_path) as client:
        # Legacy no-account local mode keeps working without an app token.
        assert client.post('/api/parse?type=txt', content=b'hello').status_code == 400
        assert client.post('/api/ai', json={}).status_code == 400


def test_configured_account_requires_session_for_billable_endpoints(tmp_path):
    with _client(tmp_path) as client:
        token = _token(client)
        setup = client.post('/api/account/setup', json={'username': 'stage01-user', 'password': 'controlled-password'},
                            headers={'X-Xueya-Token': token})
        assert setup.status_code == 200
        client.cookies.clear()
        assert client.post('/api/ai', json={}).status_code == 401
        assert client.post('/api/parse?type=txt', content=b'hello').status_code == 401
        # Login restores access (the request itself is still rejected by validation, not auth).
        assert client.post('/api/account/login', json={'username': 'stage01-user', 'password': 'controlled-password'}).status_code == 200
        assert client.post('/api/ai', json={}).status_code == 400
