"""Isolated retrieval benchmark (no network, temp DB, deterministic synthetic corpus).
Usage: python performance-optimization/bench/benchmark_retrieval.py --label before|after [--optimize]
Measures RagService.search cold/hot with fake embedding; records query counts and frozen results.
"""
import argparse, asyncio, hashlib, json, math, random, statistics, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT))
from backend.xueya.platform import Platform
from backend.xueya.rag_service import RagService
from backend.xueya.rag_search import normalize
from backend.xueya.common import Scope, digest
D=4096
IDENTITY={"provider":"https://api.moark.com/v1","model":"Qwen3-VL-Embedding-8B","revision":"1","dimension":D,"normalized":True,"documentTask":"text","queryTask":"text","adapter":"moark-qwen-text-v2"}
class FakeEmbedding:
    def __init__(self,query_vector,delay=0.0):
        self.identity=IDENTITY; self.query_vector=query_vector; self.delay=delay; self.calls=0
    async def embed(self,scope,texts,*,query=False):
        self.calls+=1
        if self.delay: await asyncio.sleep(self.delay)
        return [list(self.query_vector) for _ in texts]
def rndvec(seed):
    r=random.Random(seed); v=[r.uniform(-1,1) for _ in range(D)]; n=math.sqrt(sum(x*x for x in v)); return [x/n for x in v]
def seed(dbdir):
    p=Platform(dbdir,api_slots=2,recover=False); rng=random.Random(42); rows=[]
    at='2026-12-20T00:00:00Z'
    def put(kind,id,val): rows.append(('local-user','course-default',kind,id,1,json.dumps(val),at,at,0))
    for di in range(8):
        docid=f'bench-doc-{di}'; rev=1; fh=hashlib.sha256(f'{docid}:file'.encode()).hexdigest(); artid=f'bench-art-{di}'
        pieces=[('关于'+['冒泡排序','最小生成树','快速排序','栈与队列','二叉树','散列表','图遍历','查找算法'][di]+'的课程讲义。')+''.join(rng.choice('数据结构算法课程复习要点复杂度分析示例说明') for _ in range(30)) for _ in range(87)]
        text='\n\n'.join(pieces); artsha=hashlib.sha256(text.encode()).hexdigest(); blocks=[]; pos=0
        for si,part in enumerate(pieces):
            blocks.append({'id':f'b-{di}-{si}','page':si+1,'start':pos,'end':pos+len(part)}); pos+=len(part)+2
        put('artifact',artid,{"text":text,"textHash":artsha,"documentId":docid,"contentRevision":rev,"blocks":blocks,"pages":[]})
        put('document',docid,{"id":docid,"name":f"bench-{di}.md","fileHash":fh,"contentRevision":rev,"activeArtifact":artid,"embeddingIdentity":IDENTITY if di<6 else None,"kind":"md","status":"已解析，可检索"})
        for si,(part,b) in enumerate(zip(pieces,blocks)):
            token=f"{docid}:{rev}:{artsha}:{b['start']}:{b['end']}"; sid='chunk-'+hashlib.sha256(token.encode()).hexdigest()[:40]
            put('source',sid,{"id":sid,"documentId":docid,"documentRevision":rev,"fileHash":fh,"textHash":artsha,"page":b['page'],"blockId":b['id'],"start":b['start'],"end":b['end'],"quote":part,"title":f"bench-{di}","sectionPath":[f"第{b['page']}节"],"location":f"第{b['page']}页"})
    # vectors: deterministic normalized vectors for 6 docs (522 sources, first 518 used)
    rngv=random.Random(7); seeded=0
    for r in rows:
        if r[2]!='source': continue
        val=json.loads(r[5]); docid=val['documentId']
        if int(docid.split('-')[-1])>=6: continue
        key='vec-'+digest({'identity':IDENTITY,'text':val['quote']})[:56]; seeded+=1
        if seeded>518: break
        vec=rndvec(1000+seeded); put('vector',key,{"identity":IDENTITY,"textHash":digest(val['quote']),"values":vec})
    with p.db.transaction():
        for r in rows: p.db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?,?,?)",r)
    return p,seeded
def count_db(p):
    c={'calls':0}
    orig=[p.db.one,p.db.all,p.db.execute]
    def wrap(fn):
        def w(*a,**k):
            c['calls']+=1; return fn(*a,**k)
        return w
    p.db.one=wrap(p.db.one); p.db.all=wrap(p.db.all); p.db.execute=wrap(p.db.execute)
    return c
def pct(vals,q):
    s=sorted(vals); return round(s[min(len(s)-1,int(len(s)*q))],2) if s else None
async def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--label',required=True); ap.add_argument('--optimize',action='store_true'); ap.add_argument('--samples',type=int,default=20); ap.add_argument('--embedding-delay',type=float,default=0.0); ap.add_argument('--out',default=None); a=ap.parse_args()
    q="什么是最小生成树"; qvec=rndvec(99)
    with tempfile.TemporaryDirectory(prefix='xueya-bench-',ignore_cleanup_errors=True) as td:
        print('seed_start',flush=True); t0=time.perf_counter(); p,seeded=seed(Path(td)); print('seed_done',round((time.perf_counter()-t0)*1000,1),flush=True); seed_ms=round((time.perf_counter()-t0)*1000,1)
        counts=count_db(p); print('seeded',seeded,flush=True); emb=FakeEmbedding(qvec,delay=a.embedding_delay); rag=RagService(p,embedding=emb)
        if a.optimize:
            fn=getattr(rag,'configure_optimization',None)
            if fn: fn(snapshot_cache=True,parallel_retrieval=True)
        scope=Scope(user_id='local-user', course_id='course-default')
        t=time.perf_counter(); first=await rag.search(scope,q,history=(),budget=9000,limit=4); cold_ms=round((time.perf_counter()-t)*1000,2); cold_db=counts['calls']
        hot=[]; hdb=[]; ecalls=[]
        for i in range(a.samples):
            counts['calls']=0; ecalls.append(emb.calls); t=time.perf_counter(); r=await rag.search(scope,q,history=(),budget=9000,limit=4); hot.append((time.perf_counter()-t)*1000); hdb.append(counts['calls']); ecalls[-1]=emb.calls-ecalls[-1]
        frozen=[[s['id'],round(float(s['score']),6)] for s in first['sources']]; hot_frozen=[[s['id'],round(float(s['score']),6)] for s in r['sources']]
        stats={'cold_ms':cold_ms,'hot_p50_ms':pct(hot,.5),'hot_p95_ms':pct(hot,.95),'hot_min_ms':round(min(hot),2),'hot_max_ms':round(max(hot),2),'cold_db_calls':cold_db,'hot_db_calls_median':pct(hdb,.5),'hot_db_calls_max':max(hdb),'hot_embedding_calls_max':max(ecalls),'seeded_vectors':seeded,'seed_ms':seed_ms,'frozen_ids_scores':frozen,'frozen_stable':frozen==hot_frozen,'result_count':len(frozen),'warnings':first.get('warnings'),'optimize':a.optimize,'embedding_delay':a.embedding_delay}
        p.db.close()
        out=ROOT/'performance-optimization/evidence'/f'benchmark-{a.label}-delay{a.embedding_delay}.json'; out.write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(stats,ensure_ascii=False))
if __name__ == "__main__":
    asyncio.run(main())
