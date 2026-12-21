"""Evidence token audit and per-chunk cost measurement on isolated synthetic corpus."""
import asyncio, json, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
import benchmark_retrieval as B
from backend.xueya.rag_service import RagService
from backend.xueya.agent import Agent
from backend.xueya.corpus_cache import EvidenceVersionGuard, evidence_scope_token
from backend.xueya.common import Scope
async def main():
    with tempfile.TemporaryDirectory(prefix='xueya-ev-',ignore_cleanup_errors=True) as td:
        p,seeded=B.seed(Path(td)); scope=Scope(user_id='local-user',course_id='course-default'); rag=RagService(p,embedding=B.FakeEmbedding(B.rndvec(99))); srcs=rag.sources(scope)[:4]
        tok0=evidence_scope_token(p,scope); out=[]
        def step(label):
            nonlocal tok0
            t=evidence_scope_token(p,scope); out.append({'case':label,'changed':t!=tok0,'token':list(t)}); tok0=t
        # replacement (put new version)
        row=p.repo.read(scope,'source',srcs[0]['id']); p.repo.put(scope,'source',srcs[0]['id'],{**row['value'],'title':'replaced'},row['version']); step('replace_source')
        # simultaneous delete + insert
        row=p.repo.read(scope,'source',srcs[1]['id']); p.repo.put(scope,'source',srcs[1]['id'],row['value'],row['version'],deleted=True); p.repo.put(scope,'source','audit-new-source',{'id':'audit-new-source','quote':'new'}); step('simultaneous_delete_insert')
        # batch modify
        for i in range(3):
            row=p.repo.read(scope,'source',srcs[2]['id']); p.repo.put(scope,'source',srcs[2]['id'],{**row['value'],'title':'batch%d'%i},row['version'])
        step('batch_modify')
        # public doc update in same scope (platform owner scope token)
        doc=p.repo.read(scope,'document','bench-doc-0'); p.repo.put(scope,'document','bench-doc-0',{**doc['value'],'name':'public-updated'},doc['version']); step('public_doc_update')
        # permission meta change is outside evidence token
        p.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('audit:permission-revocation-flag','changed')")
        step('permission_meta_change')
        # guard cost vs full evidence_current (per source) on current sources
        cur=rag.sources(scope)[:4]; ag=Agent(None,p); guard=EvidenceVersionGuard(p,scope,cur)
        c={'q':0}
        orig_one,orig_all=p.db.one,p.db.all
        def w(fn): 
            def x(*a,**k): c['q']+=1; return fn(*a,**k)
            return x
        p.db.one=w(orig_one); p.db.all=w(orig_all)
        gtime=[]; etime=[]; gq=[]; eq=[]
        for _ in range(20):
            c['q']=0; t=time.perf_counter(); ok=guard.current(); gtime.append((time.perf_counter()-t)*1000); gq.append(c['q'])
            c['q']=0; t=time.perf_counter(); ok2=ag.evidence_current(scope,cur); etime.append((time.perf_counter()-t)*1000); eq.append(c['q'])
        p.db.one=orig_one; p.db.all=orig_all
        stats={'guard_p50_ms':round(sorted(gtime)[10],3),'guard_db_queries':gq[0],'full_p50_ms':round(sorted(etime)[10],3),'full_db_queries':eq[0],'sources':len(cur),'token_cases':out}
        p.db.close(); (ROOT/'performance-optimization/evidence/evidence-audit.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8'); print(json.dumps(stats,ensure_ascii=False))
asyncio.run(main())
