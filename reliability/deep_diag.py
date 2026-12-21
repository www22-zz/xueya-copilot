import sqlite3,json,collections,datetime,sys,os
ROOT=os.getcwd(); sys.path.insert(0,ROOT)
from backend.xueya.rag_search import lexical, terms, rewrite_query, exact
from backend.xueya.common import Scope
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True,timeout=5); con.row_factory=sqlite3.Row; con.execute('PRAGMA query_only=ON')
def rows(sql,p=()): return con.execute(sql,p).fetchall()
# all runs latest
runs=[]; seen=set()
for r in rows("select id,max(version) mv from revisions where kind='run' group by id"):
 v=con.execute("select data,at,user_id,course_id from revisions where kind='run' and id=? and version=?",(r['id'],r['mv'])).fetchone()
 f=con.execute("select data,at from revisions where kind='run' and id=? and version=1",(r['id'],)).fetchone()
 d=json.loads(v['data']); first=json.loads(f['data']) if f else {}; res=d.get('result') or {}; tm=res.get('timings') or d.get('timings') or {}
 runs.append({'id':r['id'],'at':f['at'] if f else v['at'],'user':v['user_id'],'course':v['course_id'],'status':d.get('status'),'question':d.get('question') or first.get('question') or '', 'result':res,'timings':tm,'data':d})
runs.sort(key=lambda x:x['at'])
recent=[r for r in runs if r['at']>='2026-12-19T00:00:00Z']
print('=== run statuses since Dec19 ===',collections.Counter(r['status'] for r in recent),'total',len(recent))
for r in recent:
 res,tm=r['result'],r['timings']; q=r['question']; notices=[n.get('code') for n in (res.get('notices') or []) if isinstance(n,dict)]
 print(r['at'],r['id'][:20],r['status'],'ans',res.get('answerStatus'),'reason',res.get('reason') or r['data'].get('reason'),'engine',res.get('engine'),'q',q[:24].replace('\n',' '),'total',tm.get('totalMs'),'first',tm.get('firstContentMs'),'modelMs',tm.get('modelMs'),'calls',tm.get('modelCalls'),'notices',notices)
# failure classification last 48h
last24=[r for r in runs if r['at']>='2026-12-19T06:00:00Z']
bad=[r for r in last24 if r['status'] not in ('succeeded',)]
print('last24 total',len(last24),'succeeded',sum(r['status']=='succeeded' for r in last24),'non-success',len(bad),'rate',round(len(bad)/max(1,len(last24))*100,1))
print('non-success status',collections.Counter(r['status'] for r in bad),'answerStatus',collections.Counter((r['result'] or {}).get('answerStatus') for r in bad),'reason',collections.Counter((r['result'] or {}).get('reason') or r['data'].get('reason') for r in bad),'engines',collections.Counter((r['result'] or {}).get('engine') for r in bad))
# dijkstra run
dj=[r for r in runs if '迪杰斯特拉' in r['question'] or 'dijkstra' in r['question'].lower()]
print('=== dijkstra runs',len(dj))
for r in dj:
 print(json.dumps({k:r[k] for k in ('id','at','user','course','status','question')},ensure_ascii=False)); print('timings',json.dumps(r['timings'],ensure_ascii=False)); print('result',json.dumps(r['result'],ensure_ascii=False)[:1200])
 cps=rows("select version,data,at from revisions where kind='checkpoint' and id=? order by version",(r['id'],));
 for c in cps: print(' cp',c['version'],c['at'],c['data'][:260])
 for inv in rows("select id,status,provider,at,updated_at,usage_json,billing_status from invocations where at>=? and at<=? order by at",(r['at'],'2026-12-20T23:59:59Z')):
  m=con.execute('select value from meta where key=?',('invocation-context:'+inv['id'],)).fetchone(); print(' inv',inv['provider'],inv['status'],inv['at'],inv['updated_at'],inv['usage_json'],(json.loads(m['value']) if m else {}))
 w=rows('select * from workspaces where user_id=?',(r['user'],)); print(' workspace exists',bool(w),'courses',[(x['id'],x['name']) for x in rows('select id,name from courses where user_id=?',(r['user'],))])
# corpus search terms all scopes
print('=== corpus term docs/sources')
for kw in ['迪杰斯特拉','Dijkstra','dijkstra','最短路径','最小生成树','冒泡排序','红黑树','Dijkstra算法','单源最短路径']:
 docs=[]
 for d in rows("select user_id,course_id,id,data from entities where kind='document' and deleted=0"):
  val=json.loads(d['data']); blob=json.dumps(val,ensure_ascii=False)
  if kw.lower() in blob.lower(): docs.append((d['user_id'][:18],d['course_id'],d['id'],val.get('name'),val.get('status')))
 srcs=[]
 for s in rows("select user_id,course_id,id,data from entities where kind='source' and deleted=0"):
  val=json.loads(s['data']);
  if kw.lower() in (val.get('title','')+' '+val.get('quote','')).lower(): srcs.append((s['user_id'][:18],s['course_id'],s['id'],val.get('title')))
 print(kw,'docs',len(docs),docs[:12],'sources',len(srcs),'scopes',collections.Counter((x[0],x[1]) for x in srcs))
# Dijkstra run user/corpus active sources
if dj:
 r=dj[-1]; scope=(r['user'],r['course']); print('=== active docs for dijkstra run',scope)
 docs=rows("select id,data from entities where user_id=? and course_id=? and kind='document' and deleted=0",scope); print('doc count',len(docs),[(json.loads(d['data']).get('name'),json.loads(d['data']).get('embeddingIdentity',{}).get('model') if isinstance(json.loads(d['data']).get('embeddingIdentity'),dict) else None) for d in docs])
 sources=[]
 for s in rows("select id,version,data from entities where user_id=? and course_id=? and kind='source' and deleted=0",scope):
  v=json.loads(s['data']); v={'id':s['id'],'version':s['version'],**v}; 
  if v.get('documentRevision') is not None: sources.append(v)
 q='什么是迪杰斯特拉算法'; terms_q=terms(q); print('query terms',terms_q)
 hits=lexical(q,sources,limit=24); print('lexical hits',len(hits),[(round(sc,4),s['id'][:16],s.get('title'),(s.get('quote','')[:40]).replace('\n',' ')) for sc,s in hits[:12]])
 # keyword direct
 for kw in ['迪杰斯特拉','Dijkstra','最短路径']:
  direct=[s for s in sources if kw.lower() in (s.get('title','')+' '+s.get('quote','')).lower()]; print('direct',kw,len(direct),[(s['id'][:16],s.get('title'),s.get('documentId')) for s in direct[:5]])
