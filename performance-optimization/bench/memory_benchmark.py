"""Isolated actual RSS + cache accounting benchmark for multiple course snapshots."""
import asyncio, ctypes, gc, sys, tempfile, tracemalloc, time
from ctypes import wintypes
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
import benchmark_retrieval as B
from backend.xueya.rag_service import RagService
from backend.xueya.common import Scope
class PMC(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD),('PeakWorkingSetSize',ctypes.c_size_t),('WorkingSetSize',ctypes.c_size_t),('QuotaPeakPagedPoolUsage',ctypes.c_size_t),('QuotaPagedPoolUsage',ctypes.c_size_t),('QuotaPeakNonPagedPoolUsage',ctypes.c_size_t),('QuotaNonPagedPoolUsage',ctypes.c_size_t),('PagefileUsage',ctypes.c_size_t),('PeakPagefileUsage',ctypes.c_size_t)]
def rss_mb():
    import os, subprocess
    try:
        out=subprocess.check_output(['powershell','-NoProfile','-Command',f'(Get-Process -Id {os.getpid()}).WorkingSet64'],text=True,timeout=15).strip()
        return round(int(out)/1048576,2)
    except Exception:
        return None
async def main():
    with tempfile.TemporaryDirectory(prefix='xueya-mem-',ignore_cleanup_errors=True) as td:
        p,seeded=B.seed(Path(td)); scope1=Scope(user_id='local-user',course_id='course-default'); scope2=Scope(user_id='local-user',course_id='course-2')
        p.db.execute("INSERT OR REPLACE INTO courses(user_id,id,name,archived,version) VALUES(?,?,?,?,?)",('local-user','course-2','course-2',0,1))
        cols='user_id,course_id,kind,id,version,data,created_at,updated_at,deleted'
        clone = p.db.all("SELECT * FROM entities WHERE user_id=? AND course_id=?", ("local-user", "course-default"))
        with p.db.transaction():
            for r in clone:
                p.db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?,?,?)", (r["user_id"], "course-2", r["kind"], r["id"], r["version"], r["data"], r["created_at"], r["updated_at"], r["deleted"]))
        emb=B.FakeEmbedding(B.rndvec(99)); rag=RagService(p,embedding=emb); rag.configure_optimization(snapshot_cache=True)
        cache=rag._snapshot_cache; cache.max_entries=8; cache.max_snapshot_bytes=256*1024*1024; cache.max_vector_bytes=256*1024*1024; gc.collect(); tracemalloc.start(); base_rss=rss_mb(); base_cur=tracemalloc.get_traced_memory()[0]; out={'rss_before_mb':base_rss,'tracemalloc_before_mb':round(base_cur/1048576,2),'steps':[]}
        for label,scope in [('course-default',scope1),('course-2',scope2)]:
            t=time.perf_counter(); snap=cache.get_or_build(scope,emb); ms=round((time.perf_counter()-t)*1000,1); gc.collect(); cur,peak=tracemalloc.get_traced_memory(); st=cache.stats()
            out['steps'].append({'scope':label,'build_ms':ms,'rss_mb':rss_mb(),'tracemalloc_current_mb':round(cur/1048576,2),'tracemalloc_peak_mb':round(peak/1048576,2),'stats':st,'snapshot_stats':snap.stats})
        before=cache.stats(); cache.max_entries=1
        scope3=Scope(user_id='local-user',course_id='course-3'); p.repo.ensure_course('local-user',{'id':'course-3','name':'course-3'})
        cache.get_or_build(scope3,emb); after=cache.stats(); gc.collect(); cur,peak=tracemalloc.get_traced_memory()
        out['lru_after_evict']={'before_entries':before['entries'],'after_entries':after['entries'],'evictions':after['evictions'],'cached_bytes':after['cached_bytes'],'rss_mb':rss_mb(),'tracemalloc_current_mb':round(cur/1048576,2),'tracemalloc_peak_mb':round(peak/1048576,2)}
        out['difference']={'rss_delta_2_courses_mb':round(rss_mb()-base_rss,2),'tracemalloc_delta_mb':round(cur/1048576-base_cur/1048576,2)}
        tracemalloc.stop(); p.db.close()
        import json; (ROOT/'performance-optimization/evidence/memory-rss.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(out,ensure_ascii=False))
asyncio.run(main())
