import sqlite3,json,pathlib,collections,statistics,datetime
p=pathlib.Path('.xueya-data/workspace.sqlite').resolve()
con=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=2); con.row_factory=sqlite3.Row
con.execute('PRAGMA query_only=ON')
print('sqlite_version',sqlite3.sqlite_version)
print('journal_mode',con.execute('PRAGMA journal_mode').fetchone()[0],'page_size',con.execute('PRAGMA page_size').fetchone()[0],'page_count',con.execute('PRAGMA page_count').fetchone()[0])
print('tables', [r[0] for r in con.execute("select name from sqlite_master where type='table'")])
print('indexes', [(r['name'],r['tbl_name']) for r in con.execute("select name,tbl_name from sqlite_master where type='index' and sql is not null")][:50])
# latest version per run
rows=con.execute("select id,max(version) mv from revisions where kind='run' group by id").fetchall()
print('run_ids',len(rows))
recs=[]
for r in rows:
 d=json.loads(con.execute("select data from revisions where kind='run' and id=? and version=?",(r['id'],r['mv'])).fetchone()[0])
 recs.append((r['id'],d))
print('status',collections.Counter(d.get('status') for _,d in recs))
print('date range',min((d.get('startedAt') or d.get('finishedAt') or '') for _,d in recs),max((d.get('finishedAt') or '') for _,d in recs))
# routes & timing availability
routes=collections.Counter(); timed=0; examples=[]
for rid,d in recs:
 res=d.get('result') or {}; t=res.get('timings') or d.get('timings') or {}
 route=t.get('route') or res.get('engine') or '(none)'
 routes[(d.get('status'),route)]+=1
 if t: timed+=1
 if len(examples)<20 and t:
  examples.append((rid[:16],d.get('status'),d.get('question','')[:26],route,{k:t.get(k) for k in ('totalMs','firstContentMs','firstDraftMs','firstModelTokenMs','modelMs','modelCalls','promptTokens','outputTokens','embeddingCalls','cacheHits','repairs','reviewCalls')},t.get('phasesMs')))
print('routes',routes)
print('timed',timed)
for e in examples[:15]: print(e)
print('--- invocation-context sample keys ---')
for r in con.execute("select key,value from meta where key like 'invocation-context:%' order by key desc limit 2"):
 try:
  d=json.loads(r['value']); print(r['key'][:50], {k:(('<masked>' if isinstance(v,str) and ('key' in k.lower() or 'token' in k.lower()) else v) if not isinstance(v,(dict,list)) else list(v)[:8]) for k,v in d.items()})
 except Exception as ex: print('parse err')
print('--- invocation provider/status ---')
for r in con.execute("select provider,status,count(*) n,min(at),max(at) from invocations group by provider,status order by provider,status"): print(dict(r))
