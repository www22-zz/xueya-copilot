"""Read-only local measurement: replicate the synchronous local work in RagService.search/sources.
No network, no writes to DB/workspace; uses SQLite mode=ro + pure functions imported from backend.
Results are single-run indicative, not an instrumented production trace."""
import sqlite3,json,time,pathlib,sys,statistics,hashlib,math
ROOT=pathlib.Path('.').resolve(); sys.path.insert(0,str(ROOT))
from backend.xueya.rag_search import lexical, normalize, exact, compress
from backend.xueya.rag_service import RagService
from backend.xueya.common import digest
USER='account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3'; COURSE='course-default'
con=sqlite3.connect('file:'+str(ROOT/'.xueya-data/workspace.sqlite')+'?mode=ro',uri=True,timeout=5); con.execute('PRAGMA query_only=ON')
t={}; mark=time.perf_counter()
def lap(name):
 global mark
 now=time.perf_counter(); t[name]=round((now-mark)*1000,1); mark=now
def rows(kind):
 cur=con.execute('SELECT id,data FROM entities WHERE user_id=? AND course_id=? AND kind=? AND deleted=0',(USER,COURSE,kind))
 return [(r[0],json.loads(r[1])) for r in cur.fetchall()]
# 1. sources(): documents + sources + artifacts + validation
docs=rows('document'); lap('load_4_document_kinds_json_ms')
sources=[dict(v,id=k) for k,v in rows('source')]; lap('load_sources_json_ms')
artifacts=rows('artifact'); lap('load_artifacts_json_ms')
active_docs={d['id']:d for _,d in docs if not d.get('deleted') and not d.get('superseded') and not d.get('archived') and RagService.reviewed(d)}
art={k:v for k,v in artifacts}
kept=[]; valid=0; invalid=0
for s in sources:
 d=active_docs.get(s.get('documentId'))
 if d is None or s.get('documentRevision')!=d.get('contentRevision') or not d.get('activeArtifact'): continue
 try:
  RagService._check_source(s,d,art[d['activeArtifact']]); kept.append(s); valid+=1
 except Exception: invalid+=1
lap('filter_and_validate_sources_ms')
# 2. lexical(rewritten, sources)  (also called by agent before/after search in some branches)
q='什么是最小生成树'
lex=lexical(q,kept,limit=24); lap('lexical_rank_ms')
# 3. vector eligibility loop from RagService.search lines 366-383
identity=None
for d in active_docs.values():
 if d.get('embeddingIdentity'): identity=d['embeddingIdentity']; break
if identity is None: raise SystemExit('no identity')
eligible=[]; vector_selects=0; vector_bytes=0; vector_lookup_ms=0.0; normalize_ms=0.0; before=time.perf_counter()
for s in kept:
 d=active_docs[s['documentId']]
 if d.get('embeddingIdentity')!=identity: continue
 key='vec-'+digest({'identity':identity,'text':s['quote']})[:56]
 r0=time.perf_counter(); row=con.execute("SELECT data FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND id=? AND deleted=0",(USER,COURSE,key)).fetchone(); vector_selects+=1; vector_lookup_ms+=(time.perf_counter()-r0)*1000
 if not row: continue
 raw=row[0]; vector_bytes+=len(raw.encode()); v=json.loads(raw)
 if v.get('identity')==identity and v.get('textHash')==digest(s['quote']):
  t0=time.perf_counter(); vec=normalize(v.get('values'),identity['dimension']); normalize_ms+=(time.perf_counter()-t0)*1000
  eligible.append((vec,s))
total_vector_ms=(time.perf_counter()-before)*1000
t['vector_eligibility_total_ms']=round(total_vector_ms,1); t['vector_lookup_plus_json_ms']=round(total_vector_ms-normalize_ms,1); t['normalize_ms']=round(normalize_ms,1)
lap('vector_loop_after_attr')
print(json.dumps({'counts':{'active_docs':len(active_docs),'source_rows':len(sources),'kept_sources':len(kept),'invalid_sources':invalid,'artifacts':len(art),'eligible_vectors':len(eligible),'vector_selects':vector_selects,'vector_bytes_read':vector_bytes,'vector_mb':round(vector_bytes/1048576,2)},'timings_ms':t,'dict':{'scripts':0}},ensure_ascii=False,indent=2))
# exact cosine cost with deterministic synthetic query vector (does not call embedding)
query=[1.0/math.sqrt(4096)]*4096
start=time.perf_counter(); ranked=exact(query,eligible,limit=24); exact_ms=(time.perf_counter()-start)*1000
print(json.dumps({'synthetic_exact_cosine_ms':round(exact_ms,1),'eligible':len(eligible),'identity_model':identity.get('model'),'identity_dimension':identity.get('dimension')},ensure_ascii=False))
path=ROOT/'performance-audit/data/local-readonly-benchmark.json'
path.write_text(json.dumps({'method':'single read-only SQLite pass + pure functions; no external calls/no DB writes; synthetic query vector for exact() cost only','counts':{'active_docs':len(active_docs),'source_rows':len(sources),'kept_sources':len(kept),'invalid_sources':invalid,'artifacts':len(art),'eligible_vectors':len(eligible),'vector_selects':vector_selects,'vector_bytes_read':vector_bytes},'timings_ms':t,'synthetic_exact_cosine_ms':round(exact_ms,1)},ensure_ascii=False,indent=2),encoding='utf-8')
