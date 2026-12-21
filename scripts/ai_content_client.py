"""Small, cached client for the project's configured DeepSeek API.

Used by night content generation only. It never prints the API key and records
model, tokens and call purpose in .tmp/ai-content/calls.jsonl. No pricing is known
from the provider response, so cost is recorded as unknown rather than invented.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.tmp' / 'ai-content' / 'cache'
LOG = ROOT / '.tmp' / 'ai-content' / 'calls.jsonl'
DEFAULT_MODEL = 'deepseek-v4.1-flash'
STRONG_MODEL = 'deepseek-v4.1-flash'
SESSION_ID_ENV = 'DEEPSEEK_SESSION_ID'
DEFAULT_SESSION_SEED = 'xueya-copilot'


def _opencode_session(base, purpose):
    """Go-plan requests require a stable x-opencode-session header for routing."""
    from urllib.parse import urlsplit
    host = (urlsplit(base).hostname or '').lower()
    if 'opencode.ai' not in host:
        return None
    values = load_env_values()
    seed = values.get(SESSION_ID_ENV) or os.environ.get(SESSION_ID_ENV) or DEFAULT_SESSION_SEED
    digest = hashlib.sha256((seed + '|' + str(purpose)).encode('utf-8')).hexdigest()[:24]
    return 'ses_' + digest


def load_env_values():
    values = {}
    env_file = ROOT / '.env'
    if env_file.exists():
        for line in env_file.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('"\'')
    return values


def load_env():
    values = {}
    env_file = ROOT / '.env'
    if env_file.exists():
        for line in env_file.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('"\'')
    base = values.get('DEEPSEEK_BASE_URL') or os.environ.get('DEEPSEEK_BASE_URL')
    key = values.get('DEEPSEEK_API_KEY') or os.environ.get('DEEPSEEK_API_KEY')
    model = values.get('DEEPSEEK_MODEL') or os.environ.get('DEEPSEEK_MODEL') or 'deepseek-v4.1-flash'
    if not base or not key:
        raise RuntimeError('DEEPSEEK_API_NOT_CONFIGURED')
    return base.rstrip('/'), key, model


def _key(model, messages, max_tokens, temperature, purpose, thinking):
    payload = json.dumps({'model': model, 'messages': messages, 'max_tokens': max_tokens,
                          'temperature': temperature, 'purpose': purpose, 'thinking': thinking},
                         ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _log(record):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + chr(10))


def parse_json(text: str):
    text = (text or '').strip()
    if text.startswith('\ufeff'):
        text = text[1:]
    if text.startswith('[') or text.startswith('{'):
        pass
    else:
        start = min([index for index in (text.find('{'), text.find('[')) if index >= 0] or [-1])
        if start >= 0:
            text = text[start:]
    if text.endswith(']') or text.endswith('}'):
        pass
    else:
        end = max(text.rfind('}'), text.rfind(']'))
        if end >= 0:
            text = text[:end + 1]
    return json.loads(text)


def call(purpose: str, messages, *, model=DEFAULT_MODEL, max_tokens=10192, temperature=0.2,
         response_format=True, timeout=180, attempts=4, thinking=None) -> dict:
    base, key, configured_model = load_env()
    model = model or configured_model
    cache_key = _key(model, messages, max_tokens, temperature, purpose, thinking)
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / (cache_key + '.json')
    if cached.exists():
        value = json.loads(cached.read_text(encoding='utf-8'))
        value['cached'] = True
        _log({'at': value.get('at'), 'purpose': purpose, 'model': model, 'cached': True,
              'usage': value.get('usage'), 'cacheKey': cache_key})
        return value
    payload = {'model': model, 'messages': messages, 'temperature': temperature,
               'max_completion_tokens': max_tokens}
    if response_format:
        payload['response_format'] = {'type': 'json_object'}
    if thinking:
        payload['thinking'] = thinking
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
    session = _opencode_session(base, purpose)
    if session:
        headers['x-opencode-session'] = session
    last_error = None
    for attempt in range(1, attempts + 1):
        started = time.time()
        try:
            response = httpx.post(base + '/chat/completions', headers=headers, json=payload, timeout=timeout)
            duration = round(time.time() - started, 2)
            if response.status_code in (429, 500, 502, 503, 504):
                last_error = 'HTTP_' + str(response.status_code)
                time.sleep(min(20, 2 ** attempt))
                continue
            data = response.json()
            if response.status_code != 200:
                raise RuntimeError('AI_HTTP_' + str(response.status_code) + ':' + str(data)[:300])
            choice = (data.get('choices') or [{}])[0]
            content = (choice.get('message') or {}).get('content')
            if not isinstance(content, str) or not content.strip() or choice.get('finish_reason') == 'length':
                raise RuntimeError('AI_EMPTY_OR_TRUNCATED:' + str(choice.get('finish_reason')))
            usage = data.get('usage') or {}
            record = {'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'purpose': purpose, 'model': model,
                      'usage': usage, 'cost': usage.get('cost'),
                      'billing': usage.get('opencode'), 'finishReason': choice.get('finish_reason'),
                      'durationSeconds': duration, 'content': content, 'attempt': attempt}
            cached.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
            _log({k: record[k] for k in ('at', 'purpose', 'model', 'usage', 'cost', 'billing', 'finishReason', 'durationSeconds')} | {'cacheKey': cache_key})
            return record
        except Exception as error:  # retry only transport/5xx; JSON errors are caller's concern
            last_error = type(error).__name__ + ':' + str(error)[:300]
            if attempt < attempts:
                time.sleep(min(20, 2 ** attempt))
    raise RuntimeError('AI_CALL_FAILED:' + str(last_error))
