import sqlite3,json,time,pathlib,sys
ROOT=pathlib.Path('.').resolve(); sys.path.insert(0,str(ROOT))
from backend.xueya.rag_search import lexical, preserve_definitions, preserve_sections, compress, fuse
from backend.xueya.rag_service import RagService
from backend.xueya.common import digest
USER='account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3'; COURSE='course-default'
con=sqlite3.connect('file:'+str(ROOT/'.xueya-data/workspace.sqlite')+'?mode=ro',uri=True,timeout=5); con.execute('PRAGMA query_only=ON')
def get(kind): return [dict(json.loads(r[1]),id=r[0]) for r in con.execute('select id,data from entities where user_id=? and course_id=? and kind=? and deleted=0',(USER,COURSE,kind))]
def read_row(kind,id):
 con.execute('select 1 from courses where user_id=? and id=?',(USER,COURSE)).fetchone()
 r=con.execute('select data from entities where user_id=? and course_id=? and kind=? and id=?',(USER,COURSE,kind,id)).fetchone()
 return json.loads(r[0]) if r else None
docs={d['id']:d for d in get('document')}; srcs=get('source'); arts={r['id']:r for r in get('artifact')}
active={id:d for id,d in docs.items() if not d.get('deleted') and not d.get('superseded') and not d.get('archived') and RagService.reviewed(d)}
kept=[]; keeparts={}
for s in srcs:
 d=active.get(s.get('documentId'))
 if d is None or s.get('documentRevision')!=d.get('contentRevision') or not d.get('activeArtifact'): continue
 a=keeparts.setdefault(d['activeArtifact'],arts.get(d['activeArtifact']))
 if a is None: continue
 try: RagService._check_source(s,d,a); kept.append(s)
 except Exception: pass
q='什么是最小生成树'
t0=time.perf_counter(); lex=lexical(q,kept); t1=time.perf_counter()
rew=preserve_definitions(q,lex,lex); rew=preserve_sections(q,rew,kept); t2=time.perf_counter()
# full-source fallback lex (agent.workflow pre-context) + lexical_rank inside RagService.search = 2 extra
t3=time.perf_counter(); lexical(q,kept); t4=time.perf_counter()
# simulate 24 self.read calls as RagService.search lines 407-415 (lexical top-24 candidate set, isolated work)
ranked=rew[:24]; live=[]; readok=0
for score,source in ranked:
 con.execute('select 1 from courses where user_id=? and id=?',(USER,COURSE)).fetchone()
 row=read_row('source',source['id'])
 if not row: continue
 doc=active.get(row.get('documentId'))
 if not doc: continue
 art=keeparts.get(doc.get('activeArtifact'))
 if not art: continue
 try: RagService._check_source(row,doc,art); readok+=1; live.append((score,dict(row)))
 except Exception: pass
t5=time.perf_counter()
ev,used=compress(q,live,budget=9000,limit=4); t6=time.perf_counter()
# validate top4 again + evidence_snapshot/current one call approximation (3 read rows each)
for src in ev:
 row=read_row('source',src['id']); d=active.get(row.get('documentId')); art=keeparts.get(d.get('activeArtifact')); RagService._check_source(row,d,art)
t7=time.perf_counter()
# context prep counts (no content output)
ws=con.execute('select length(data) from workspaces where user_id=?',(USER,)).fetchall()
counts={k:con.execute('select count(*),coalesce(sum(length(data)),0) from entities where user_id=? and course_id=? and kind=? and deleted=0',(USER,COURSE,k)).fetchone() for k in ['question','attempt','artifact','source','document','vector','session']}
out={'counts':{k:(v[0],v[1]) for k,v in counts.items()},'workspace_lengths':[r[0] for r in ws],'kept':len(kept),'ranked':len(ranked),'read_ok':readok,'evidence_chunks':len(ev),
 'timings_ms':{'lexical_initial':round((t1-t0)*1000,1),'preserve_defs_sections':round((t2-t1)*1000,1),'lexical_again':round((t4-t3)*1000,1),'read_top24':round((t5-t4)*1000,1),'compress':round((t6-t5)*1000,1),'validate_top4':round((t7-t6)*1000,1)},
 'top4_read_avg_ms':round((t7-t6)*1000/max(1,len(ev)),2),'sum_measured_local_ms':round(((t1-t0)+(t2-t1)+(t3-t2)+(t4-t3)+(t5-t4)+(t6-t5)+(t7-t6))*1000,1)}
print(json.dumps(out,ensure_ascii=False,indent=2))
(ROOT/'performance-audit/data/local-readonly-followon.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
