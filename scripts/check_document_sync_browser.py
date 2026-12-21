"""Focused mock-browser check for P0-A cold/warm document sync behavior.

Run with the project venv: python scripts/check_document_sync_browser.py
"""
import functools
import json
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = r'C:/Program Files/Google/Chrome/Application/chrome.exe'
DELAY_MS = 500


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def make_doc(version=1):
    quote = ('拓扑排序每轮选择入度为零的顶点并移除出边。' * 16)
    return {'id': 'doc-a', 'name': '课程资料.md', 'kind': 'md', 'version': version,
            'contentRevision': version, 'status': '已解析，可检索', 'remote': True, 'size': 400,
            'sourceCount': 1, 'reviewReady': True, 'archived': False,
            'chunks': [{'id': 'doc-a-s1', 'title': '课程资料', 'quote': quote, 'location': '片段1'}]}


def catalog(docs):
    return {'ok': True, 'documents': [{'id': d['id'], 'name': d['name'], 'version': d['version'],
            'contentRevision': d['contentRevision'], 'archived': d['archived'], 'status': d['status'],
            'sourceCount': d['sourceCount'], 'reviewReady': True} for d in docs],
            'summary': {'documents': len(docs)}, 'capabilities': {}}


def run_scenario(kind):
    docs = [make_doc(1)]
    fixture_docs = [] if kind != 'explicit' else docs
    fixture = {'version': 3, 'activeId': 'course-default', 'courses': [{'id': 'course-default', 'name': '数据结构', 'archived': False,
        'data': {'documents': fixture_docs, 'messages': [],
                 'sessions': [{'id': 'sess-1', 'title': '测试对话', 'messages': [],
                               'scopeDocumentIds': ['doc-a'] if kind == 'explicit' else []}],
                 'sessionId': 'sess-1'}}]}
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    state = {'catalogs': 0, 'documents': 0}
    stream_bodies = []
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=CHROME)
            context = browser.new_context(viewport={'width': 1440, 'height': 1000}, service_workers='block')
            context.add_init_script("if(!localStorage.getItem('xueya-copilot-workspace-v3'))localStorage.setItem('xueya-copilot-workspace-v3',%s);" % json.dumps(json.dumps(fixture, ensure_ascii=False)))
            context.add_init_script("""
              window.__perfLog=[];window.__clickAt=null;
              const origFetch=window.fetch.bind(window);
              window.fetch=function(input,init){
                const url=typeof input==='string'?input:(input&&input.url)||'';
                const started=performance.now();
                const delayed=/knowledge\\/catalog|platform\\/documents/.test(url);
                const call=function(){return origFetch(input,init);};
                const p=delayed?new Promise(function(resolve,reject){setTimeout(function(){call().then(resolve,reject);},%d);}):call();
                if(/knowledge\\/catalog|platform\\/documents|agent\\/stream/.test(url)){
                  const entry={url:url.replace(location.origin,''),start:started,end:null};
                  window.__perfLog.push(entry);
                  p.then(function(){entry.end=performance.now();},function(){entry.end=performance.now();});
                }
                return p;
              };
              document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('#chatForm button[type=submit]'))window.__clickAt=performance.now();},true);
            """ % DELAY_MS)

            def respond(route):
                path = urlparse(route.request.url).path
                if path.endswith('/account/status'):
                    return route.fulfill(json={'configured': False, 'authenticated': True, 'username': 'local'})
                if path.endswith('/platform/bootstrap'):
                    return route.fulfill(json={'ok': True, 'token': 'bench-token', 'schemaVersion': '1.0', 'workspace': None,
                        'courses': [{'id': 'course-default', 'name': '数据结构', 'archived': False}], 'jobs': [], 'resources': {}})
                if path.endswith('/health'):
                    return route.fulfill(json={'ok': True, 'engine': 'test'})
                if path.endswith('/knowledge/catalog'):
                    state['catalogs'] += 1
                    return route.fulfill(json=catalog(docs))
                if path.endswith('/platform/documents'):
                    state['documents'] += 1
                    return route.fulfill(json={'ok': True, 'documents': docs})
                if path.endswith('/learning/space/chat/plan') or path.endswith('/learning/space/chat/quiz'):
                    return route.fulfill(json={'ok': True, 'handled': False})
                if path.endswith('/agent/stream'):
                    body = route.request.post_data_json or {}
                    stream_bodies.append(body)
                    payload = {'type': 'done', 'ok': True, 'engine': 'augmented-rag', 'answerStatus': 'answered',
                               'answer': '受控回答。', 'sources': [], 'notices': [], 'skipSuggestions': True, 'online': False}
                    return route.fulfill(status=200, content_type='text/event-stream; charset=utf-8',
                                         body='data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n')
                if path.endswith('/knowledge/bases'):
                    return route.fulfill(json={'ok': True, 'bases': [{'id': 'course-default', 'name': '数据结构'}]})
                if path.endswith('/practice/bank'):
                    return route.fulfill(json={'ok': True, 'questions': []})
                if path.endswith('/practice/state'):
                    return route.fulfill(json={'ok': True, 'serverSeq': 0, 'statuses': {}, 'notes': {}})
                if path.endswith('/practice/analysis'):
                    return route.fulfill(json={'ok': True, 'available': False, 'reports': [], 'jobs': []})
                return route.fulfill(json={'ok': True})

            context.route('**/api/**', respond)
            page = context.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(base + '/frontend/index.html#space/ask')
            page.locator('#chatInput').wait_for(state='visible', timeout=15000)
            if kind == 'inline':
                page.wait_for_function('()=>typeof window.XueyaAskInline==="function"', timeout=15000)
                data = page.evaluate("""async()=>{
                  window.__perfLog=[];const started=performance.now();
                  await window.XueyaAskInline('什么是冒泡排序？',{courseId:'course-default'});
                  const stream=window.__perfLog.find(e=>e.url.includes('/api/agent/stream'));
                  return {clickToStream:stream?stream.start-started:null,log:window.__perfLog};
                }""")
            else:
                page.locator('#chatInput').fill('什么是冒泡排序？')
                page.locator('#chatForm button[type=submit]').click()
                page.wait_for_function("()=>window.__perfLog.some(e=>e.url.includes('/api/agent/stream'))", timeout=15000)
                page.wait_for_function("()=>document.querySelector('#chatForm button[type=submit]') && !document.querySelector('.ai-message .stream-cursor')", timeout=15000)
                data = page.evaluate("""()=>{const click=window.__clickAt,log=window.__perfLog;const stream=log.find(e=>e.url.includes('/api/agent/stream'));return {clickToStream:stream?stream.start-click:null,log:log};}""")
            # Background hydration must eventually fill the empty cold local state.
            if kind != 'explicit':
                page.wait_for_function("""()=>{
                  try{const ws=JSON.parse(localStorage.getItem('xueya-copilot-workspace-v3')||'null');
                    return ws&&ws.courses&&ws.courses[0].data.documents.some(d=>d.id==='doc-a');
                  }catch{return false;}
                }""", timeout=5000)
            result = {'kind': kind, 'clickToStreamMs': data['clickToStream'],
                      'catalogsDuringSend': sum(1 for e in data['log'] if e['url'].startswith('/api/platform/knowledge/catalog')),
                      'documentsDuringSend': sum(1 for e in data['log'] if e['url'].startswith('/api/platform/documents')),
                      'streamBodies': stream_bodies, 'totalCatalogs': state['catalogs'], 'totalDocuments': state['documents']}
            context.close()
            browser.close()
    finally:
        server.shutdown()
    return result, errors


def main():
    out = {}
    all_errors = []
    for kind in ('cold', 'inline', 'explicit'):
        result, errors = run_scenario(kind)
        out[kind] = result
        all_errors.extend(errors)
    assert not all_errors, all_errors
    for kind in ('cold', 'inline'):
        result = out[kind]
        assert result['clickToStreamMs'] < 200, result
        body = result['streamBodies'][-1]
        assert 'documentIds' not in body, body
        assert body.get('scopeKind') == 'default', body
        assert result['totalCatalogs'] >= 1 and result['totalDocuments'] >= 1, result
    explicit = out['explicit']
    body = explicit['streamBodies'][-1]
    assert body.get('scopeKind') == 'explicit' and body.get('documentIds') == ['doc-a'], body
    assert explicit['clickToStreamMs'] >= DELAY_MS - 50, explicit
    summary = {kind: {k: v for k, v in result.items() if k != 'streamBodies'} | {
        'request': {k: result['streamBodies'][-1].get(k) for k in ('scopeKind', 'documentIds')}
    } for kind, result in out.items()}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
