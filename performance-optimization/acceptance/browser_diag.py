import os,sys,time,json,socket,threading,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
for k in ('DEEPSEEK_API_KEY','RAG_EMBEDDING_API_KEY','RAG_RERANK_API_KEY','RAG_OCR_API_KEY','TAVILY_API_KEY'): os.environ[k]=''
os.environ['XUEYA_SHARED_EMBEDDING']='0'
import uvicorn
from playwright.sync_api import sync_playwright
from backend.xueya.app import create_app
from backend.xueya.config import Config
from benchmark_retrieval import seed
class Fake:
    def __init__(self,cfg): self.config=cfg
    async def stream(self,messages,**kw):
        yield {'type':'content','text':'测试回答','model':'mock'}
    async def generate(self,messages,**kw): return {'content':'测试回答','model':'mock'}
def main():
    td=tempfile.mkdtemp(prefix='xueya-diag-')
    try:
        p,seeded=seed(Path(td)); p.repo.save_workspace('local-user',{'version':3,'activeId':'course-default','courses':[{'id':'course-default','name':'数据结构','archived':False,'data':{'documents':[],'cards':[],'bank':[],'records':[],'messages':[],'sessions':[],'plan':[]}}]},0); p.db.close()
        cfg=Config(root=ROOT,data_dir=Path(td),api_key='mock',model='mock',retrieval_snapshot_cache=True,retrieval_parallel=True,require_local_token=False); app=create_app(cfg,provider=Fake(cfg),start_jobs=False)
        sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]; sock.close()
        srv=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='critical',access_log=False,timeout_graceful_shutdown=2)); th=threading.Thread(target=srv.run,daemon=True); th.start()
        for _ in range(200):
            if srv.started: break
            time.sleep(.03)
        base=f'http://127.0.0.1:{port}'
        with sync_playwright() as pw:
            b=pw.chromium.launch(headless=True,executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe'); page=b.new_page(viewport={'width':1280,'height':900})
            events=[]
            page.on('console',lambda m: events.append(('console',m.type,m.text[:300])))
            page.on('pageerror',lambda e: events.append(('pageerror',str(e)[:500])))
            page.on('requestfailed',lambda r: events.append(('failed',r.url[:200],str(r.failure)[:200])))
            page.on('response',lambda r: events.append(('resp',r.status,r.url[:200])) if r.status>=400 else None)
            page.goto(base+'/'); page.wait_for_timeout(4000)
            print('URL',page.url,'TITLE',page.title(),'BODY',repr(page.locator('body').inner_text()[:300]))
            print('HTML_LEN',len(page.content()),'SCRIPTS',page.locator('script').count())
            print('EVENTS',json.dumps(events[:40],ensure_ascii=False)[:4000])
            print('PLATFORM',page.evaluate("() => ({p:typeof window.XueyaPlatform, t:window.XueyaPlatform?.token||null, avail:window.XueyaPlatform?.available||false, app:typeof window.XueyaApp, ready:document.readyState, hash:location.hash})"))
            page.screenshot(path=str(ROOT/'performance-optimization/evidence/browser-diag.png'))
            b.close()
        srv.should_exit=True; th.join(5)
    finally: shutil.rmtree(td,ignore_errors=True)
main()
