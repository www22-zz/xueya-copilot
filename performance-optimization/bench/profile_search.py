import asyncio,sys,time,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
import benchmark_retrieval as B
import backend.xueya.rag_service as RS
from backend.xueya.common import Scope
async def main():
  with tempfile.TemporaryDirectory(prefix='xueya-prof-',ignore_cleanup_errors=True) as td:
    p,seeded=B.seed(Path(td)); emb=B.FakeEmbedding(B.rndvec(99)); rag=RS.RagService(p,embedding=emb); rag.configure_optimization(snapshot_cache=True,parallel_retrieval=True)
    scope=Scope(user_id='local-user',course_id='course-default')
    await rag.search(scope,'什么是最小生成树',budget=9000,limit=4)
    def wrap(obj,name,store):
      orig=getattr(obj,name)
      def w(*a,**k):
        t=time.perf_counter(); v=orig(*a,**k); store[name]=store.get(name,0)+(time.perf_counter()-t)*1000; return v
      setattr(obj,name,w); return orig
      setattr(obj,name,w)
    store={}
    for fn in ['lexical','exact','fuse','preserve_definitions','preserve_sections','compress','conflicts']:
      setattr(RS,fn,wrap(RS,fn,store))
    cache=rag._snapshot_cache; cache.get_or_build=wrap(cache,'get_or_build',store); cache.is_current=wrap(cache,'is_current',store)
    rag.read=wrap(rag,'read',store)
    t=time.perf_counter(); await rag.search(scope,'什么是最小生成树',budget=9000,limit=4); total=(time.perf_counter()-t)*1000
    print('total',round(total,1),'parts',{k:round(v,1) for k,v in store.items()},'stats',cache.stats())
    p.db.close()
asyncio.run(main())
