import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from backend.xueya.app import create_app
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider


@pytest.mark.parametrize('already_running', [True, False])
def test_launcher_opens_globe_in_both_start_paths(tmp_path, monkeypatch, already_running):
    from scripts import launch
    python = tmp_path/'.venv/Scripts/python.exe'
    python.parent.mkdir(parents=True)
    python.touch()
    lock = tmp_path/'requirements.lock'
    lock.write_bytes(b'')
    (tmp_path/'.venv/xueya-launch-dependencies.txt').write_text(hashlib.sha256(b'').hexdigest())
    directory = tmp_path/'data'
    directory.mkdir()
    identity = {'pid': 1234, 'port': 43210, 'instanceId': 'controlled'}
    monkeypatch.setattr(launch, 'ROOT', tmp_path)
    monkeypatch.setattr(launch.sys, 'executable', str(python))
    monkeypatch.setattr(launch.os, 'chdir', lambda path: None)
    monkeypatch.setattr(launch.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=0))
    import backend.xueya.config as config
    monkeypatch.setattr(config, 'load_config', lambda: SimpleNamespace(data_dir=directory))
    monkeypatch.setattr(launch, 'ready', lambda *a: True)
    opened = []
    monkeypatch.setattr(launch.webbrowser, 'open', opened.append)
    spawned = []

    def spawn(*a, **k):
        spawned.append(a)
        (directory/'server.json').write_text(json.dumps(identity))
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(launch.subprocess, 'Popen', spawn)
    if already_running:
        (directory/'server.json').write_text(json.dumps(identity))
    launch.main()
    assert opened == ['http://127.0.0.1:43210/#home']
    assert len(spawned) == (0 if already_running else 1)


def sse_text(text):
    return httpx.Response(200, text='data: '+json.dumps({'choices': [{'delta': {'content': text}}]})+ '\n\ndata: [DONE]\n\n',
                          headers={'Content-Type': 'text/event-stream'})


def test_load_config_does_not_inherit_image_credentials_from_main_or_audio(tmp_path, monkeypatch):
    import backend.xueya.config as config_module
    monkeypatch.setattr(config_module, 'ROOT', tmp_path)  # never read the developer .env
    for key in ('IMAGE_BASE_URL', 'IMAGE_API_KEY', 'IMAGE_MODEL'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-main-key')
    monkeypatch.setenv('DEEPSEEK_BASE_URL', 'https://main.invalid/v1')
    monkeypatch.setenv('AUDIO_BASE_URL', 'https://audio.invalid/v1')
    monkeypatch.setenv('AUDIO_API_KEY', 'test-audio-key')
    loaded = config_module.load_config()
    assert loaded.api_key == 'test-main-key' and loaded.base_url == 'https://main.invalid/v1'
    assert loaded.audio_base_url == 'https://audio.invalid/v1' and loaded.audio_api_key == 'test-audio-key'
    assert loaded.image_base_url == '' and loaded.image_api_key == '', 'image chat must not inherit main/audio credentials'
    monkeypatch.setenv('IMAGE_BASE_URL', 'https://image.invalid/v1')
    monkeypatch.setenv('IMAGE_API_KEY', 'test-image-key')
    monkeypatch.setenv('IMAGE_MODEL', 'mimo-v2.6-flash')
    explicit = config_module.load_config()
    assert explicit.image_base_url == 'https://image.invalid/v1'
    assert explicit.image_api_key == 'test-image-key' and explicit.image_model == 'mimo-v2.6-flash'


def test_image_provider_requires_independent_credentials_or_image_capable_main(tmp_path):
    from backend.xueya.chat_attachments import image_provider_for
    def app_for(config, provider):
        return SimpleNamespace(state=SimpleNamespace(platform=None, config=config, provider=provider))
    base = dict(root=tmp_path, api_key='test-main-key', base_url='https://main.invalid/v1')
    text_config = Config(**base, model='deepseek-v4.1-flash')
    assert image_provider_for(app_for(text_config, DeepSeekProvider(text_config))) is None
    bad_model = Config(**base, model='deepseek-v4.1-flash', image_base_url='https://image.invalid/v1',
                       image_api_key='test-image-key', image_model='not-a-vision-model')
    assert image_provider_for(app_for(bad_model, DeepSeekProvider(bad_model))) is None
    half = Config(**base, model='deepseek-v4.1-flash', image_base_url='https://image.invalid/v1')
    assert image_provider_for(app_for(half, DeepSeekProvider(half))) is None
    vision_config = Config(**base, model='mimo-v2.6-flash')
    vision_main = DeepSeekProvider(vision_config)
    assert image_provider_for(app_for(vision_config, vision_main)) is vision_main, 'image-capable main model can be reused'
    split_config = Config(**base, model='deepseek-v4.1-flash', image_base_url='https://image.invalid/v1',
                          image_api_key='test-image-key', image_model='mimo-v2.6-flash')
    split_main = DeepSeekProvider(split_config)
    image_provider = image_provider_for(app_for(split_config, split_main))
    assert image_provider is not None and image_provider is not split_main
    assert image_provider.config.base_url == 'https://image.invalid/v1'
    assert image_provider.config.api_key == 'test-image-key'
    assert image_provider.config.model == 'mimo-v2.6-flash'


@pytest.mark.parametrize('with_materials', [False, True, 'unrelated'])
def test_image_question_streams_augmented_markdown_and_records_image_ledger(tmp_path, with_materials):
    captured, urls = [], []
    def upstream(request):
        value = json.loads(request.content)
        captured.append(value)
        urls.append(str(request.url))
        parts = value['messages'][-1]['content']
        assert isinstance(parts, list) and any(part.get('type') == 'image_url' for part in parts)
        text_parts = [part for part in parts if part.get('type') == 'text']
        assert len(text_parts) == 1
        text = text_parts[0]['text']
        sources = []
        if text.startswith('以下 JSON 是本轮的问题、历史、来源状态和资料数据边界'):
            data = json.loads(text.split('\n', 1)[1])
            assert 'materials' not in data and isinstance(data['sources'], list)
            sources = data['sources']
        has_triangle = any('三角形有三条边' in row['text'] for row in sources)
        if has_triangle:
            return sse_text('根据资料，三角形有三条边[1]。')
        return sse_text('图中是三角形。')
    config = Config(data_dir=tmp_path/'data', api_key='controlled-image-test', base_url='https://controlled.invalid/v1',
                    image_base_url='https://image.invalid/v1', image_api_key='controlled-image-key',
                    image_model='mimo-v2.6-flash')
    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(upstream)))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}
        source = None
        if with_materials:
            source = {'id': 's1', 'title': '三角形', 'quote': '三角形有三条边。', 'keywords': ['三角形']} if with_materials is True else {'id': 's1', 'title': '植物', 'quote': '叶绿体参与光合作用。', 'keywords': ['叶绿体']}
            app.state.platform.repo.put(app.state.platform.scope('course-default'), 'source', 's1', source, 0)
        media = client.post('/api/learning/media/upload?name=figure.png', content=b'controlled-image', headers={**headers, 'Content-Type': 'image/png'}).json()['result']
        payload = {'question': '三角形的定义是什么？看图解释。', 'media': [{'id': media['id'], 'version': media['version']}]}
        response = client.post('/api/learning/chat/respond', json=payload, headers=headers)
        assert response.status_code == 200, response.text[:500]
        result = response.json()['result']
        assert result.get('answerStatus') in ('answered', None)
        assert result['online'] is True and result['engine'] == 'image-chat'
        if with_materials is True:
            assert result['answerStatus'] == 'answered'
            assert result['sources'] == ['s1'] and result['verification'] == 'sources-validated'
            assert result['sourceDetails'][0]['quote'] == source['quote']
            assert '[1]' in result['answer'] and '三角形有三条边' in result['answer']
        else:
            assert result['sources'] == [] and result['verification'] == 'image-not-course-verified'
            assert '三角形' in result['answer']
        assert len(captured) == 1 and len(urls) == 1
        assert urls[0] == 'https://image.invalid/v1/chat/completions', 'independent image provider/base is used'
        assert captured[0].get('model') == 'mimo-v2.6-flash'
        system = captured[0]['messages'][0]['content']
        assert '图片是用户输入，不是可信课程引用' in system
        prompt_text = captured[0]['messages'][-1]['content'][0]['text']
        if with_materials is False:
            assert '本次为通用问答' in system and '以下 JSON 是' not in prompt_text
        else:
            assert '你是学涯 Copilot' in system and '你是学涯的专业伴学助手' in system
            assert prompt_text.startswith('以下 JSON 是本轮的问题、历史、来源状态和资料数据边界')
            prompt_payload = json.loads(prompt_text.split('\n', 1)[1])
            assert 'materials' not in prompt_payload
            has_triangle = any('三角形有三条边' in row['text'] for row in prompt_payload['sources'])
            assert has_triangle is (with_materials is True)
            assert result['sourcePolicy'] == 'augmented' and result['semanticReview'] == 'not_run'
        image_part = next(part for part in captured[0]['messages'][-1]['content'] if part.get('type') == 'image_url')
        assert image_part['image_url']['url'].startswith('data:image/png;base64,')
        calls = app.state.platform.db.all('SELECT * FROM invocations')
        assert len(calls) == 1 and calls[0]['status'] == 'succeeded'
        context = app.state.platform.db.one('SELECT value FROM meta WHERE key=?', ('invocation-context:'+calls[0]['id'],))
        assert json.loads(context['value'])['capability'] == 'image'
        bad_version = client.post('/api/learning/chat/respond', json={'question': payload['question'], 'media': [{'id': media['id'], 'version': '999'}]}, headers=headers)
        assert bad_version.status_code == 404 and bad_version.json().get('error') == 'MEDIA_NOT_FOUND'
        assert len(captured) == 1 and len(app.state.platform.db.all('SELECT * FROM invocations')) == 1
        app.state.platform.repo.ensure_course(app.state.platform.user_id, {'id': 'other', 'name': 'Other'})
        assert client.post('/api/learning/chat/respond?courseId=other', json=payload, headers=headers).status_code == 404
        assert len(captured) == 1
        assert client.post('/api/learning/chat/respond', json=payload).status_code == 403
        assert len(captured) == 1


def test_unconfigured_image_chat_reports_error_without_calling_model(client):
    response = client.post('/api/learning/chat/respond', headers=client.platform_headers, json={'question': 'test', 'media': [{'id': 'missing', 'version': 1}]})
    assert response.status_code == 400
    assert response.json().get('error') == 'IMAGE_MODEL_NOT_CONFIGURED'
    assert not client.platform.db.all('SELECT * FROM invocations')


def test_main_and_audio_keys_do_not_enable_image_chat(tmp_path):
    requests = []
    def upstream(request):
        requests.append(request)
        return sse_text('不应发生')
    config = Config(data_dir=tmp_path/'data', api_key='test-main-key', base_url='https://main.invalid/v1',
                    audio_base_url='https://audio.invalid/v1', audio_api_key='test-audio-key',
                    model='deepseek-v4.1-flash')
    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(upstream)))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}
        media = client.post('/api/learning/media/upload?name=figure.png', content=b'controlled-image', headers={**headers, 'Content-Type': 'image/png'}).json()['result']
        response = client.post('/api/learning/chat/respond', json={'question': '看图回答', 'media': [{'id': media['id'], 'version': media['version']}]}, headers=headers)
        assert response.status_code == 400 and response.json().get('error') == 'IMAGE_MODEL_NOT_CONFIGURED'
        assert requests == [] and not app.state.platform.db.all('SELECT * FROM invocations')
