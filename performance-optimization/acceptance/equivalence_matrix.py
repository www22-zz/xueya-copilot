"""Isolated multi-question/multi-scope retrieval equivalence matrix (mock embedding, no network)."""
import asyncio, json, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'performance-optimization/bench'))
import benchmark_retrieval as B
from backend.xueya.rag_service import RagService
from backend.xueya.rag_scope_adapter import ScopeAdapter
from backend.xueya.common import Scope

def digest_result(r):
    return [(s['id'], round(float(s['score']),9), s.get('quote',''), s.get('start'), s.get('end'), s.get('documentId')) for s in r.get('sources',[])]

async def main():
    with tempfile.TemporaryDirectory(prefix='xueya-eq-',ignore_cleanup_errors=True) as td:
        p,seeded=B.seed(Path(td)); emb=B.FakeEmbedding(B.rndvec(99)); rag=RagService(p,embedding=emb)
        # second course: clone a subset
        p.db.execute("INSERT OR REPLACE INTO courses(user_id,id,name,archived,version) VALUES(?,?,?,?,?)",('local-user','course-2','course-2',0,1))
        rows=p.db.all("SELECT * FROM entities WHERE user_id='local-user' AND course_id='course-default'")
        with p.db.transaction():
            for r in rows:
                p.db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?,?,?)",(r['user_id'],'course-2',r['kind'],r['id'],r['version'],r['data'],r['created_at'],r['updated_at'],r['deleted']))
        # public doc: mark one doc as platform in local-user
        doc=p.repo.read(Scope(user_id='local-user',course_id='course-default'),'document','bench-doc-0')['value']
        p.repo.put(Scope(user_id='local-user',course_id='course-default'),'document','bench-doc-0',{**doc,'isPlatform':True})
        # another user with empty private course
        p.repo.ensure_course('other-user',{'id':'course-default','name':'other'}); p.repo.ensure_course('other-user',{'id':'course-2','name':'other2'})
        scope1=Scope(user_id='local-user',course_id='course-default'); scope2=Scope(user_id='local-user',course_id='course-2'); scopeO=Scope(user_id='other-user',course_id='course-default')
        questions=[('冒泡排序如何交换相邻元素？',{}),('什么是最小生成树？',{}),('红黑树如何保持平衡？',{}),('快速排序的复杂度？',{}),('那它的最坏情况呢？',{'history':[{'role':'user','content':'快速排序的复杂度？'},{'role':'assistant','content':'平均 O(n log n)。'}]})]
        cases=[]
        for q,opt in questions:
            cases.append(('local-user','course-default',q,opt,'private'))
            cases.append(('local-user','course-2',q,opt,'second-course'))
        cases += [('local-user','course-default','冒泡排序如何交换相邻元素？',{'document_ids':['bench-doc-0']},'document-filter'),('local-user','course-default','冒泡排序如何交换相邻元素？',{'section':'第2节'},'section-filter'),('local-user','course-default','冒泡排序如何交换相邻元素？',{'document_ids':['bench-doc-6']},'no-vector-doc')]
        out={'cases':[],'quality_equal':True}
        async def pair(scope,q,opt,mode='hybrid',rag_obj=None):
            r=rag_obj or rag
            old=await r._search_uncached(scope,q,history=opt.get('history',()),document_ids=opt.get('document_ids'),section=opt.get('section'),mode=mode,budget=9000,limit=4)
            new=await r.search(scope,q,history=opt.get('history',()),document_ids=opt.get('document_ids'),section=opt.get('section'),mode=mode,budget=9000,limit=4)
            return old,new
        rag.configure_optimization(snapshot_cache=True,parallel_retrieval=True)
        for user,course,q,opt,label in cases:
            old,new=await pair(Scope(user_id=user,course_id=course),q,opt)
            same=digest_result(old)==digest_result(new) and old.get('warnings')==new.get('warnings') and old.get('status')==new.get('status')
            out['cases'].append({'label':label,'question':q[:27],'sources':[s['id'] for s in new['sources']],'same':same,'warnings':new.get('warnings'),'status':new.get('status')}); out['quality_equal'] &= same
        # update: delete one source; compare cached vs uncached after token invalidation
        src=rag.repo.all(scope1,'source')[0]; rag.repo.put(scope1,'source',src['id'],src,src.get('version'),deleted=True)
        old,new=await pair(scope1,'冒泡排序如何交换相邻元素？',{})
        same=digest_result(old)==digest_result(new); out['update_after_delete']={'same':same,'sources':[s['id'] for s in new['sources']]}; out['quality_equal'] &= same
        # strict-like mode is retrieval same hybrid; compare vector-only mode too
        old,new=await pair(scope1,'什么是最小生成树？',{},mode='vector'); same=digest_result(old)==digest_result(new); out['vector_mode']={'same':same,'sources':[s['id'] for s in new['sources']]}; out['quality_equal'] &= same
        # public library via ScopeAdapter: other user gets platform doc-0 public sources
        adapter_old=ScopeAdapter(p,'other-user'); r1=await adapter_old.search(rag,'course-default','冒泡排序如何交换相邻元素？',budget=9000,limit=4)
        adapter_new=ScopeAdapter(p,'other-user'); r2=await adapter_new.search(rag,'course-default','冒泡排序如何交换相邻元素？',budget=9000,limit=4)
        same=digest_result(r1)==digest_result(r2); out['public_library']={'same':same,'sources':[(s['id'][:18],round(float(s['score']),6)) for s in r2['sources']],'warnings':r2.get('warnings')}; out['quality_equal'] &= same
        out['cached_stats']=rag.snapshot_stats(); p.db.close()
        (ROOT/'performance-optimization/evidence/equivalence-matrix.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'cases':len(out['cases']),'quality_equal':out['quality_equal'],'public_same':out['public_library']['same'],'update_same':out['update_after_delete']['same'],'vector_same':out['vector_mode']['same'],'cached_stats':{k:out['cached_stats'].get(k) for k in ('entries','hits','misses','rebuilds','evictions','cached_bytes')}}))
asyncio.run(main())
