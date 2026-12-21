"""Isolated Playwright acceptance (mock model, temp DB, local account cookie)."""
import asyncio, hashlib, json, os, shutil, socket, sqlite3, sys, tempfile, threading, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
for k in ('DEEPSEEK_API_KEY','RAG_EMBEDDING_API_KEY','RAG_RERANK_API_KEY','RAG_OCR_API_KEY','TAVILY_API_KEY'): os.environ[k]=''
os.environ['XUEYA_SHARED_EMBEDDING']='0'
import httpx, uvicorn
from playwright.sync_api import sync_playwright
from backend.xueya.app import create_app
from backend.xueya.config import Config
from benchmark_retrieval import seed

class Fake:
    def __init__(self,cfg): self.config=cfg; self.calls=[]; self.finished_at=None; self.first_at=None; self.cancelled=0; self.current=None
    async def stream(self,messages,**kw):
        raw=str(messages[-1].get('content')); self.calls.append(raw[:160]); self.current=raw; self.first_at=None; self.finished_at=None
        if '触发异常' in raw:
            self.finished_at=time.perf_counter(); raise RuntimeError('mock model failure')
        if '慢一点' in raw:
            yield {'type':'content','text':'根据课程资料，冒泡排序','model':'mock'}; self.first_at=time.perf_counter()
            try:
                await asyncio.sleep(30)
            finally:
                self.cancelled+=1; self.finished_at=time.perf_counter()
            return
        await asyncio.sleep(0.05)
        yield {'type':'content','text':'根据课程资料，冒泡排序','model':'mock'}; self.first_at=time.perf_counter()
        await asyncio.sleep(1.2)
        yield {'type':'content','text':'通过相邻元素比较与交换完成排序。[1] [9]','model':'mock'}
        self.finished_at=time.perf_counter()
    async def generate(self,messages,**kw): return {'content':'根据指南，入口在资料库。','model':'mock'}

def main():
    td=tempfile.mkdtemp(prefix='xueya-browser-'); out={'checks':{}}
    try:
        p,seeded=seed(Path(td))
        ws={'version':3,'activeId':'course-default','courses':[{'id':'course-default','name':'数据结构','archived':False,'data':{'documents':[],'cards':[],'bank':[],'records':[],'messages':[],'sessions':[],'plan':[]}},{'id':'course-2','name':'算法专题','archived':False,'data':{'documents':[],'cards':[],'bank':[],'records':[],'messages':[],'sessions':[],'plan':[]}}]}
        p.repo.save_workspace('local-user',ws,0); p.db.close()
        cfg=Config(root=ROOT,data_dir=Path(td),api_key='mock',model='mock',retrieval_snapshot_cache=True,retrieval_parallel=True,embedding_query_cache=False,embedding_connection_reuse=False,evidence_version_fastpath=False,require_local_token=False)
        fake=Fake(cfg); app=create_app(cfg,provider=fake,start_jobs=False)
        sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]; sock.close()
        srv=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='critical',access_log=False,timeout_graceful_shutdown=2)); th=threading.Thread(target=srv.run,daemon=True); th.start()
        for _ in range(200):
            if srv.started: break
            time.sleep(.03)
        assert srv.started
        base=f'http://127.0.0.1:{port}'
        token=httpx.get(base+'/api/platform/bootstrap').json()['token']
        user='perfuser'; setup=httpx.post(base+'/api/account/setup',headers={'X-Xueya-Token':token},json={'username':user,'password':'PerfTest123'},timeout=20)
        assert setup.status_code==200, setup.text
        cookie=setup.cookies.get('xueya_session'); owner='account-'+hashlib.sha256(user.encode()).hexdigest()[:40]
        con=sqlite3.connect(str(Path(td)/'workspace.sqlite'),timeout=5)
        con.execute('UPDATE entities SET user_id=? WHERE user_id=?',(owner,'local-user')); con.execute('UPDATE courses SET user_id=? WHERE user_id=?',(owner,'local-user')); con.execute('UPDATE workspaces SET user_id=? WHERE user_id=?',(owner,'local-user')); con.execute("INSERT OR REPLACE INTO courses(user_id,id,name,archived,version) VALUES(?,?,?,?,?)",(owner,'course-2','算法专题',0,1)); con.execute("INSERT OR REPLACE INTO entities SELECT user_id,'course-2',kind,id,version,data,created_at,updated_at,deleted FROM entities WHERE user_id=? AND course_id='course-default'",(owner,)); con.commit(); con.close()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get('CHROME_PATH') or r'C:\Program Files\Google\Chrome\Application\chrome.exe')
            def new_page(viewport):
                ctx=browser.new_context(viewport=viewport); ctx.add_cookies([{'name':'xueya_session','value':cookie,'url':base}]); return ctx, ctx.new_page()
            ctx,page=new_page({'width':1280,'height':900}); errors=[]; page.on('pageerror',lambda e: errors.append(str(e)))
            page.goto(base+'/'); page.wait_for_function('() => window.XueyaPlatform && window.XueyaPlatform.available === true',timeout=15000)
            page.evaluate("location.hash='#space/ask'"); page.wait_for_selector('#chatInput',timeout=12000)
            out['checks']['authenticated_ui']=page.evaluate("() => ({avail:window.XueyaPlatform.available, account:window.XueyaAccountId, ready:document.readyState})")
            # main visible before completion
            page.locator('#chatInput').fill('冒泡排序如何交换相邻元素？'); t0=time.perf_counter(); page.get_by_role('button',name='发送问题',exact=True).evaluate('(el)=>el.click()')
            main_vis=None
            for _ in range(160):
                msg=page.locator('.ai-message').last.inner_text() if page.locator('.ai-message').count() else ''
                if '冒泡排序' in msg and fake.finished_at is None:
                    main_vis={'elapsed_ms':round((time.perf_counter()-t0)*1000,1),'text':msg[:120]}; break
                time.sleep(.025)
            out['checks']['main_first_visible']=main_vis
            page.wait_for_function('() => document.querySelectorAll(".ai-message").length>0',timeout=5000); page.wait_for_timeout(1700)
            body=page.locator('.ai-message').last.inner_text(); out['checks']['main_done']={'text':body[:220],'invalid_9_leaked':'[9]' in body,'citation_chip':page.locator('.ai-message').last.locator('.citation-chip').count(),'calls':sum('冒泡排序如何交换' in c for c in fake.calls)}
            # error fallback
            page.locator('#chatInput').fill('触发异常测试'); page.get_by_role('button',name='发送问题',exact=True).evaluate('(el)=>el.click()'); page.wait_for_timeout(1200)
            out['checks']['error_fallback']={'text':page.locator('.ai-message').last.inner_text()[:160]}
            # cancellation
            fake.cancelled=0
            page.locator('#chatInput').fill('慢一点解释冒泡排序'); page.get_by_role('button',name='发送问题',exact=True).evaluate('(el)=>el.click()')
            page.wait_for_timeout(400); stop=page.get_by_role('button',name='停止生成',exact=True); out['checks']['cancel_button']=stop.count()
            if stop.count():
                stop.first.evaluate('(el)=>el.click()'); page.wait_for_timeout(2500); out['checks']['cancel']={'ui':page.locator('.ai-message').last.inner_text()[-80:],'provider_cancelled':fake.cancelled}
            # Xiaoya
            page.locator('[data-companion-open]').evaluate('(el)=>el.click()'); page.wait_for_selector('[data-companion-input]',timeout=5000)
            page.locator('[data-companion-input]').fill('请用一句话说明冒泡排序'); t1=time.perf_counter(); page.locator('[data-companion-send]').evaluate('(el)=>el.click()')
            xvis=None
            for _ in range(160):
                el=page.locator('.companion-message.is-assistant'); msg=el.last.inner_text() if el.count() else ''
                if '冒泡排序' in msg and fake.finished_at is None:
                    xvis={'elapsed_ms':round((time.perf_counter()-t1)*1000,1),'text':msg[:120]}; break
                time.sleep(.025)
            out['checks']['xiaoya_first_visible']=xvis; page.wait_for_timeout(1700)
            xbody=page.locator('.companion-message.is-assistant').last.inner_text(); out['checks']['xiaoya_done']={'text':xbody[:220],'invalid_9_leaked':'[9]' in xbody,'calls':sum('请用一句话说明冒泡排序' in c for c in fake.calls)}
            legacy=page.evaluate("""async()=>{const t=window.XueyaPlatform.token;const r=await fetch('/api/learning/space/companion/chat',{method:'POST',headers:{'Content-Type':'application/json','X-Xueya-Token':t},body:JSON.stringify({question:'冒泡排序是什么'})});return {status:r.status,body:await r.json()};}""")
            out['checks']['legacy_json']={'status':legacy.get('status'),'ok':legacy.get('body',{}).get('ok'),'answer_len':len(str((legacy.get('body') or {}).get('reply',{}).get('answer','')))}
            # course switching through the existing course picker (also triggers prewarm)
            try:
                before=time.perf_counter(); page.locator('[data-manage-courses]').evaluate('(el)=>el.click()'); page.wait_for_selector('[data-select-course="course-2"]',timeout=5000)
                page.locator('[data-select-course="course-2"]').evaluate('(el)=>el.click()'); page.wait_for_timeout(600)
                switched=page.locator('[data-select-course="course-2"]').count()==0
                active=page.locator('.course-pill, [data-active-course], #coursePicker [data-course-name]').first.inner_text() if page.locator('.course-pill, [data-active-course], #coursePicker [data-course-name]').count() else ''
                out['checks']['course_switch']={'switched':switched,'active_label':active[:60],'elapsed_ms':round((time.perf_counter()-before)*1000,1),'chat_visible':page.locator('#chatInput').is_visible()}
                page.locator('[data-manage-courses]').evaluate('(el)=>el.click()'); page.wait_for_selector('[data-select-course="course-default"]',timeout=5000); page.locator('[data-select-course="course-default"]').evaluate('(el)=>el.click()'); page.wait_for_timeout(300)
            except Exception as e:
                out['checks']['course_switch']={'error':str(e)[:200]}
            out['checks']['page_errors']=errors
            # mobile
            mctx,m=new_page({'width':390,'height':844}); merr=[]; m.on('pageerror',lambda e: merr.append(str(e)))
            m.goto(base+'/'); m.wait_for_function('() => window.XueyaPlatform && window.XueyaPlatform.available === true',timeout=15000); m.evaluate("location.hash='#space/ask'"); m.wait_for_selector('#chatInput',timeout=12000)
            m.locator('[data-companion-open]').evaluate('(el)=>el.click()'); m.wait_for_selector('[data-companion-input]',timeout=5000)
            out['checks']['mobile']={'chat_input_visible':m.locator('#chatInput').is_visible(),'companion_input_visible':m.locator('[data-companion-input]').is_visible(),'errors':merr}
            browser.close()
        out['ok']=all([bool(main_vis),bool(xvis),not out['checks']['main_done']['invalid_9_leaked'],not out['checks']['xiaoya_done']['invalid_9_leaked'],out['checks']['main_done']['calls']==1,out['checks']['xiaoya_done']['calls']==1,out['checks']['cancel'].get('provider_cancelled',0)>=1 if out['checks'].get('cancel') else False])
        srv.should_exit=True; th.join(5)
        (ROOT/'performance-optimization/evidence/browser-acceptance.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(out,ensure_ascii=False))
    finally:
        try: shutil.rmtree(td,ignore_errors=True)
        except Exception: pass
if __name__=='__main__': main()
