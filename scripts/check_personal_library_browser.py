"""Browser acceptance for personal libraries using isolated data and a mock text API."""
import argparse
import json
from pathlib import Path
import tempfile

import httpx

from .check_learning_browser import Browser, server


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    calls = []

    def upstream(request):
        body = json.loads(request.content)
        calls.append(body.get('tool_choice'))
        answer = '队列遵循先进先出原则：先加入的元素先被取出。[1]'
        frames = [
            {'model': body['model'], 'choices': [{'delta': {'content': answer}}]},
            {'model': body['model'], 'choices': [{'delta': {}, 'finish_reason': 'stop'}]},
        ]
        if not body.get('stream'):
            return httpx.Response(200, json={'model': body['model'], 'choices': [
                {'message': {'content': answer}, 'finish_reason': 'stop'}]})
        stream = ''.join('data: '+json.dumps(frame, ensure_ascii=False)+'\n\n' for frame in frames)
        return httpx.Response(200, text=stream+'data: [DONE]\n\n',
                              headers={'Content-Type': 'text/event-stream'})

    scratch = Path('.tmp').resolve()
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix='personal-library-browser-') as temporary:
        directory = Path(temporary)
        notes = directory/'栈与队列.md'
        notes.write_text('# 栈与队列\n\n## 入队与出队\n\n队列遵循先进先出原则：先加入的元素先被取出。\n\n## 栈的特点\n\n栈遵循后进先出原则。', encoding='utf-8')
        with server(directory, upstream) as (url, app):
            browser = Browser(directory)
            try:
                browser.call('Emulation.setDeviceMetricsOverride', width=1440, height=940,
                             deviceScaleFactor=1, mobile=False)
                browser.call('Page.navigate', url=url+'/#space/knowledge')
                browser.wait('location.hash==="#space/knowledge/course-default" && !!document.querySelector("#kbDocuments") && !document.querySelector("[data-kb=create]").disabled')
                browser.click('[data-kb=create]')
                browser.fill('#kbCreate [name=name]', '数据结构笔记')
                browser.click('#kbCreate [type=submit]')
                browser.wait('location.hash.startsWith("#space/knowledge/pl-")')
                library = browser.evaluate('location.hash.split("/")[2]')
                browser.wait('!!document.querySelector("#kbUploadToggle")')
                browser.click('#kbUploadToggle')
                browser.file('#kbFiles', notes)
                browser.wait('!document.querySelector("#kbUploadStart").disabled')
                browser.screenshot(output/'03-upload.png')
                browser.click('#kbUploadStart')
                browser.wait('document.querySelector("#kbDocuments")?.innerText.includes("可问答")', timeout=30)
                browser.click('#kbUploadCancel')
                assert not calls, 'upload used the text model'
                assert not app.state.platform.db.one("SELECT 1 FROM jobs WHERE type='material-learning'")
                assert browser.evaluate('''(async()=>{
                  const host=window.XueyaPlatform;
                  const r=await fetch('/api/platform/knowledge/bases?independent=1',{headers:{'X-Xueya-Token':host.token}});
                  const d=await r.json(),id=location.hash.split('/')[2];
                  return d.bases.some(b=>b.id===id&&b.linkedCourseId===null)&&!d.courses.some(c=>c.id===id);
                })()''')
                browser.screenshot(output/'02-detail.png')
                browser.click('#kbDocuments [data-kb=drawer]')
                browser.wait('document.querySelector("#kbDialog")?.open && document.querySelector(".kbr-content")?.innerText.includes("先进先出")')
                browser.wait('!!document.querySelector("#kbDrawerInput:not([disabled])")')
                browser.fill('#kbDrawerInput', '队列为什么遵循先进先出？')
                browser.click('#kbDrawerSend')
                browser.wait('!!document.querySelector("#kbReadingDrawer [data-kb=source]")')
                assert calls == [None], 'explicit reader request should use one text call without tool choice'
                browser.screenshot(output/'04-reader.png')
                browser.click('#kbReadingDrawer [data-kb=source]')
                browser.wait('document.querySelector("#kbDialog")?.open && document.querySelector(".kbr-content")?.innerText.includes("先进先出")')
                browser.evaluate('location.hash="#space/knowledge"')
                browser.wait('document.querySelector("#kbDocuments")?.innerText.includes("栈与队列")')
                assert browser.evaluate('document.querySelector("#kbBase").value') == library
                browser.fill('#kbBase', 'course-default')
                browser.wait('location.hash==="#space/knowledge/course-default" && !!document.querySelector("#kbDocuments")')
                browser.fill('#kbBase', library)
                browser.wait('!!document.querySelector("#kbDocuments [data-kb=drawer]")')
                browser.call('Emulation.setDeviceMetricsOverride', width=390, height=844,
                             deviceScaleFactor=1, mobile=True)
                browser.click('#kbDocuments [data-kb=drawer]')
                browser.wait('document.querySelector("#kbDialog")?.open')
                assert browser.evaluate('document.querySelector("#kbrToc").hidden')
                assert browser.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                browser.screenshot(output/'05-reader-mobile.png')
                browser.click('#kbReadingDrawer [data-kb=continue-chat]')
                browser.wait('location.hash==="#space/ask" && !!document.querySelector("[data-library-chat-scope]")')
                assert browser.evaluate('document.querySelector("[data-library-chat-scope]").textContent.includes("1 份文件")')
                assert browser.evaluate('!document.querySelector("#chatThread")?.textContent.includes("队列为什么遵循先进先出")')
                browser.call('Emulation.setDeviceMetricsOverride', width=1440, height=940,
                             deviceScaleFactor=1, mobile=False)
                browser.click('[data-library-chat-scope]')
                browser.fill('#libraryChatScope [name=mode]', 'libraries')
                browser.click('#libraryChatScope [data-library="'+library+'"]')
                browser.screenshot(output/'06-scope.png')
                browser.click('#libraryChatScope [type=submit]')
                browser.wait('document.querySelector("[data-library-chat-scope]")?.textContent.includes("1 个资料库")')
                assert not browser.errors, browser.errors
            except BaseException:
                browser.screenshot(output/'failure.png')
                raise
            finally:
                browser.close()
    print('Personal library browser acceptance passed. External model calls: 0.')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('test-results/personal-library-refactor'))
    run(parser.parse_args().output)
