"""Isolated N=1/2/4 retrieval+embedding concurrency benchmark; mock embedding, no model/network."""
import asyncio, json, statistics, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
import benchmark_retrieval as B
from backend.xueya.rag_service import RagService
from backend.xueya.common import Scope
from backend.xueya.resources import Resources
async def main():
    with tempfile.TemporaryDirectory(prefix='xueya-conc-',ignore_cleanup_errors=True) as td:
        p,seeded=B.seed(Path(td)); emb=B.FakeEmbedding(B.rndvec(99),delay=0.05); rag=RagService(p,embedding=emb); rag.configure_optimization(snapshot_cache=True,parallel_retrieval=True)
        scope=Scope(user_id='local-user',course_id='course-default'); await rag.search(scope,'什么是最小生成树',budget=9000,limit=4)  # warm snapshot
        out={'embedding_delay_s':0.05,'snapshot':'warm','results':{}}
        for n in (1,2,4):
            lat=[]; lags=[]; errors=0; stop=False
            async def heartbeat():
                while not stop:
                    t=time.perf_counter(); await asyncio.sleep(0.01); lags.append(max(0,(time.perf_counter()-t-0.01)*1000))
            hb=asyncio.create_task(heartbeat()); t0=time.perf_counter()
            rounds=4
            for _ in range(rounds):
                async def one(i): return await rag.search(scope,'什么是最小生成树' if i%2==0 else '冒泡排序如何交换相邻元素',budget=9000,limit=4)
                res=await asyncio.gather(*[one(i) for i in range(n)],return_exceptions=True)
                errors+=sum(isinstance(x,Exception) for x in res)
                # measure per-request wall independently would need wrapper; report batch throughput and heartbeat
            wall=(time.perf_counter()-t0); stop=True; hb.cancel()
            try: await hb
            except BaseException: pass
            lags_s=sorted(lags); p95=lags_s[min(len(lags_s)-1,int(len(lags_s)*.95))] if lags_s else None
            out['results'][str(n)]={'concurrent':n,'requests':n*rounds,'wall_s':round(wall,3),'throughput_req_s':round(n*rounds/wall,2),'errors':errors,'event_loop_lag_p50_ms':round(statistics.median(lags),2) if lags else None,'event_loop_lag_p95_ms':round(p95,2) if p95 else None,'lag_samples':len(lags),'embedding_calls':emb.calls}
        # reserved slots stress: 4 nontext + text under reservation=1 (no deadlock, release)
        r=Resources(api_slots=4,reserved_text_slots=1); holds=[]; texts=[]
        async def nontext():
            while True:
                try:
                    h=await r.acquire_wait('api',timeout=0.05,purpose='other'); holds.append(h); await asyncio.sleep(0.02); h(); return True
                except Exception as e:
                    if getattr(e,'code',None)=='API_BUSY': return False
                    raise
        res=await asyncio.gather(*[nontext() for _ in range(7)])
        out['reserved_slots']={'nontext_acquired':sum(bool(x) for x in res),'nontext_busy':sum(x is False for x in res),'active_after':r.active['api'],'active_nontext_after':r._active_nontext}
        out['note']='Retrieval+embedding pipeline only; model/mock full Agent concurrency not measured in this script.'
        p.db.close(); (ROOT/'performance-optimization/evidence/concurrency.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(out))
asyncio.run(main())
