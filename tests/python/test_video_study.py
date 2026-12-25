import base64
import json
import subprocess
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.config import Config
from backend.xueya.provider import DeepSeekProvider
from backend.xueya.video_study import GO_URL, MAX_VIDEO_BYTES, MODEL, media_tools


def wait(read, terminal):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        row = read()
        if row['status'] in terminal:
            return row
        time.sleep(.04)
    pytest.fail('video job did not reach a terminal state')


@pytest.fixture(scope='module')
def mp4(tmp_path_factory):
    ffmpeg, ffprobe = media_tools()
    if not (ffmpeg and ffprobe):
        pytest.skip('ffmpeg and ffprobe required for real media container coverage')
    target = tmp_path_factory.mktemp('video-study')/'course.mp4'
    subprocess.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x64:r=8:d=1',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:v', 'mpeg4',
                    '-c:a', 'aac', '-shortest', str(target)], check=True, timeout=15)
    return target.read_bytes()


def test_video_study_persists_audio_and_visual_evidence_and_indexes_result(tmp_path, mp4):
    config = Config(data_dir=tmp_path/'app', api_key='test-text', audio_api_key='test-audio',
                    audio_base_url='https://audio.invalid/v1', require_local_token=True)
    received = []
    video_status = 200
    truncate_synthesis = True

    def fake_provider(request):
        payload = json.loads(request.content)
        model = payload['model']
        if model == config.model and "visual_notes" not in payload['messages'][-1]['content']:
            return httpx.Response(503)
        received.append(model)
        if model == MODEL:
            assert str(request.url) == GO_URL+'/chat/completions'
            assert request.headers['Authorization'] == 'Bearer test-text'
            assert request.headers['x-opencode-session']
            part = payload['messages'][1]['content'][0]
            assert part['type'] == 'video_url'
            assert base64.b64decode(part['video_url']['url'].split(',', 1)[1]) == mp4
            if video_status != 200:
                return httpx.Response(video_status)
            answer = '板书数字是 13。'
        elif model == config.asr_model:
            assert request.url.host == 'audio.invalid'
            assert payload['max_completion_tokens'] == 2048
            audio = payload['messages'][0]['content'][-1]['input_audio']['data']
            assert base64.b64decode(audio.split(',', 1)[-1]).startswith(b'RIFF')
            answer = 'The spoken mnemonic is violet kangaroo. Multiply by seven.'
        else:
            assert model == config.model
            assert payload['thinking'] == {'type': 'disabled'}
            inputs = json.loads(payload['messages'][1]['content'])
            assert '13' in inputs['visual_notes'] and 'violet kangaroo' in inputs['transcript']
            if truncate_synthesis:
                return httpx.Response(200, json={'choices': [{'message': {'content': ''}, 'finish_reason': 'length'}]})
            answer = '# 课堂总结\n\n画面与口述结合得到 13 × 7 = 91。'
        return httpx.Response(200, json={'choices': [{'message': {'content': answer}, 'finish_reason': 'stop'}]})

    app = create_app(config, provider=DeepSeekProvider(config, transport=httpx.MockTransport(fake_provider)))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = {'X-Xueya-Token': client.get('/api/platform/bootstrap').json()['token']}
        assert client.post('/api/account/setup', headers=headers, json={
            'username': 'video-test', 'password': 'local-video-test-password'}).status_code == 200
        prefix = '/api/learning/media-workspace/'

        def post(path, payload, status=200):
            response = client.post(prefix+path, json=payload, headers=headers)
            assert response.status_code == status, response.text
            return response.json().get('result', response.json())

        def upload(raw, duration=1000):
            return client.post(prefix+f'video/upload?name=class.mp4&durationMs={duration}', content=raw,
                               headers={**headers, 'Content-Type': 'video/mp4'})

        assert upload(b'not video').json()['error'] == 'INVALID_VIDEO_FILE'
        assert upload(mp4, 500001).json()['error'] == 'INVALID_VIDEO_DURATION'
        assert upload(b'x' * (MAX_VIDEO_BYTES+1)).json()['error'] == 'VIDEO_TOO_LARGE_FOR_NATIVE'
        media = upload(mp4).json()['result']
        request = {'mediaId': media['content']['id'], 'mediaVersion': media['revision'], 'confirmed': True,
                   'allowApi': True, 'maxCalls': 3, 'operationId': 'summary-1'}
        assert post('video-summary', {**request, 'task': 'qa'}, status=400)['error'] == 'VIDEO_QUESTION_REQUIRED'
        assert not received
        run = post('video-summary', request)
        assert post('video-summary', request)['id'] == run['id']
        row = wait(lambda: client.get(prefix+'result?id='+run['id'], headers=headers).json()['result']['content'],
                   {'completed', 'failed', 'unknown'})
        assert row['status'] == 'failed' and row['error'] == 'AI_TRUNCATED', row
        assert received == [MODEL, config.asr_model, config.model]
        assert [stage.get('done', False) for stage in row['videoStages']] == [True, True, False]
        assert 'text' not in row['items'][0]
        truncate_synthesis = False
        run = post('video-summary', {'resumeId': run['id'], 'operationId': 'resume-synthesis', 'confirmed': True,
                                     'allowApi': True, 'reviewedUnknown': True, 'maxCalls': 1})
        row = wait(lambda: client.get(prefix+'result?id='+run['id'], headers=headers).json()['result']['content'],
                   {'completed', 'failed', 'unknown'})
        assert row['status'] == 'completed', row
        assert received == [MODEL, config.asr_model, config.model, config.model]
        assert '91' in row['items'][0]['text']
        artifact = client.get(prefix+'result?id='+run['id'], headers=headers).json()['result']
        value = {'id': run['id'], 'revision': artifact['revision'], 'operationId': 'import-1', 'confirmed': True}
        imported = post('transcript/import', value)
        assert post('transcript/import', value)['job']['id'] == imported['job']['id']
        job_id = imported['job']['id']
        job = wait(lambda: client.get('/api/platform/jobs/status?id='+job_id, headers=headers).json()['job'],
                   {'succeeded', 'failed', 'unknown'})
        assert job['status'] == 'succeeded', job
        assert post('transcript/link', {**value, 'documentId': imported['documentId']})['linkedSegments'] == 1
        result = client.post('/api/platform/rag/search', headers=headers,
                             json={'query': 'violet kangaroo', 'mode': 'lexical'})
        assert result.status_code == 200, result.text
        assert imported['documentId'] in result.text and 'violet kangaroo' in result.text.lower()

        received.clear()
        video_status = 402
        denied = post('video-summary', {**request, 'operationId': 'denied'})
        row = wait(lambda: client.get(prefix+'result?id='+denied['id'], headers=headers).json()['result']['content'],
                   {'completed', 'failed', 'unknown'})
        assert row['status'] == 'failed' and row['error'] == 'VIDEO_PROVIDER_PAYMENT_REQUIRED'
        assert 'text' not in row['items'][0]
        assert received == [MODEL]
