import sqlite3,json,pathlib,statistics,datetime,collections,re
ROOT=pathlib.Path('.').resolve(); DB=(ROOT/'.xueya-data/workspace.sqlite')
con=sqlite3.connect('file:'+str(DB)+'?mode=ro',uri=True,timeout=5); con.row_factory=sqlite3.Row; con.execute('PRAGMA query_only=ON')
def jd(s): return datetime.datetime.fromisoformat(s.replace('Z','+00:00'))
def ms(a,b): return (jd(b)-jd(a)).total_seconds()*1000
def qhash(q): return hash(q)%100000
KNOWN={'什么是冒泡排序':'Q-冒泡排序','什么是最小生成树':'Q-最小生成树','你好':'Q-问候'}
def label(q):
 q=q or ''
 for k,v in KNOWN.items():
  if q.startswith(k): return v
 if 'cpp' in q.lower() and len(q)<40: return 'Q-C++追问'
 if '冒泡排序' in q and len(q)>12: return 'Q-冒泡追问'
 return 'Q-'+str(abs(hash(q))%10000).zfill(4)
runs={}
for r in con.execute("select id,user_id,course_id,version,data,at from revisions where kind='run' order by id,version"):
 rid=r['id']; runs.setdefault(rid,{'user':r['user_id'],'course':r['course_id'],'versions':[],'revAt':r['at']})['versions'].append(r['data'])
recs=[]
for rid,x in runs.items():
 d=json.loads(x['versions'][-1]); res=d.get('result') or {}; t=res.get('timings') or d.get('timings') or {}
 first=json.loads(x['versions'][0]); recs.append({'id':rid,'user':x['user'],'course':x['course'],'status':d.get('status'),'question_label':label(d.get('question')),'startedAt':d.get('startedAt') or first.get('startedAt') or x['revAt'],'finishedAt':d.get('finishedAt'),'route':t.get('route') or d.get('route'),'timings':t,'engine':res.get('engine'),'verification':res.get('verification'),'answerStatus':res.get('answerStatus'),'reason':res.get('reason')})
recs.sort(key=lambda x:x['startedAt'] or '')
def stats(vals):
 vals=[v for v in vals if isinstance(v,(int,float))]
 if not vals: return None
 s=sorted(vals); n=len(s)
 return {'n':n,'min':round(s[0],1),'median':round(statistics.median(s),1),'p90':round(s[min(n-1,int(n*0.9))],1),'max':round(s[-1],1),'mean':round(sum(s)/n,1)}
def phase(t,k): return (t.get('phasesMs') or {}).get(k)
allmesh=[r for r in recs if r['timings']]
groups=collections.defaultdict(list)
for r in allmesh: groups[(r['route'],r['status'])].append(r)
summ={}
for (route,status),rs in sorted(groups.items()):
 ts=[r['timings'] for r in rs]
 summ[f'{route}|{status}']={'n':len(rs),'totalMs':stats([t.get('totalMs') for t in ts]),'retrieveMs':stats([phase(t,'retrieve') for t in ts]),'generateMs':stats([phase(t,'generate') for t in ts]),'modelMs':stats([t.get('modelMs') for t in ts]),'firstContentMs':stats([t.get('firstContentMs') for t in ts]),'firstModelTokenMs':stats([t.get('firstModelTokenMs') for t in ts]),'promptTokens':stats([t.get('promptTokens') for t in ts]),'outputTokens':stats([t.get('outputTokens') for t in ts]),'modelCalls':stats([t.get('modelCalls') for t in ts]),'repairs':stats([t.get('repairs') for t in ts]),'reviewCalls':stats([t.get('reviewCalls') for t in ts]),'cacheHits':stats([t.get('cacheHits') for t in ts])}
# recent scope rows: last 14 runs from production account
scope=[r for r in recs if r['user'].startswith('account-4654')]
recent=scope[-16:]
out={'generatedAt':datetime.datetime.now().isoformat(),'db':str(DB),'db_bytes':DB.stat().st_size,'run_count':len(recs),'timed_count':len(allmesh),'groups':summ,'recent':[], 'all_runs_count':len(recs)}
for r in recent:
 rid=r['id']; d=json.loads(runs[rid]['versions'][-1]); res=d.get('result') or {}; t=r['timings']
 cps=[]
 seen=set()
 for c in con.execute("select version,data,at from revisions where kind='checkpoint' and id=? order by version",(rid,)):
  cd=json.loads(c['data']); key=(cd.get('stage'),cd.get('status'))
  # keep latest checkpoint per stage with running+completed (all), limit duplicates
  if key in seen: continue
  seen.add(key); cps.append({'stage':cd.get('stage'),'status':cd.get('status'),'at':cd.get('at')})
 inv=[]
 if r['startedAt']:
  end=r['finishedAt'] or datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00','Z')
  for row in con.execute("select id,provider,status,at,updated_at,usage_json from invocations where user_id=? and course_id=? and at>=? and at<=? order by at",(r['user'],r['course'],r['startedAt'],end)):
   m=con.execute("select value from meta where key=?",('invocation-context:'+row['id'],)).fetchone(); ctx=json.loads(m['value']) if m else {}
   inv.append({'provider':row['provider'],'status':row['status'],'capability':ctx.get('capability'),'model':ctx.get('model'),'startedAt':row['at'],'endAt':row['updated_at'],'durationMs':round(ms(row['at'],row['updated_at']),1) if row['updated_at'] else None,'usage':json.loads(row['usage_json']) if row['usage_json'] else None})
 rowout={k:r[k] for k in ('id','status','route','answerStatus','reason','startedAt','finishedAt','engine','verification','question_label')}
 rowout.update({'timings':t,'checkpoints':cps,'invocations':inv})
 out['recent'].append(rowout)
# aggregate invocation durations by provider/capability/model
invagg=collections.defaultdict(list); invusage=collections.defaultdict(list)
for row in con.execute("select id,provider,status,at,updated_at,usage_json from invocations"):
 m=con.execute("select value from meta where key=?",('invocation-context:'+row['id'],)).fetchone(); ctx=json.loads(m['value']) if m else {}
 key=(row['provider'],row['status'],ctx.get('capability') or '?',ctx.get('model') or '?')
 if row['updated_at']: invagg[key].append(ms(row['at'],row['updated_at']))
 if row['usage_json']:
  try: invusage[key].append(json.loads(row['usage_json']))
  except: pass
out['invocation_duration_agg']={str(k):stats(v) for k,v in invagg.items()}
out['invocation_usage_counts']={str(k):len(v) for k,v in invusage.items()}
# embedding monthly daily recent
emb=[]
for row in con.execute("select id,at,updated_at,usage_json,status,provider from invocations where provider='moark-qwen-embedding' order by at desc limit 12"):
 m=con.execute("select value from meta where key=?",('invocation-context:'+row['id'],)).fetchone(); ctx=json.loads(m['value']) if m else {}
 emb.append({'at':row['at'],'status':row['status'],'ms':round(ms(row['at'],row['updated_at']),1) if row['updated_at'] else None,'usage':json.loads(row['usage_json']) if row['usage_json'] else None,'capability':ctx.get('capability'),'model':ctx.get('model')})
out['recent_embeddings']=emb
path=ROOT/'performance-audit/data'; path.mkdir(parents=True,exist_ok=True)
(path/'performance-data.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
print('runs',len(recs),'timed',len(allmesh),'groups',len(summ))
for k,v in summ.items(): print(k,'n',v['n'],'total',v['totalMs'],'retrieve',v['retrieveMs'],'generate',v['generateMs'],'firstContent',v['firstContentMs'],'modelMs',v['modelMs'],'tokens',v['promptTokens'],v['outputTokens'])
print('--- recent 12 ---')
for r in out['recent'][-16:]:
 print(r['id'][:24],r['status'],r['route'],r['startedAt'],'total',r['timings'].get('totalMs'),'phases',{k:round(v,1) for k,v in (r['timings'].get('phasesMs') or {}).items()},'firstContent',r['timings'].get('firstContentMs'),'firstTok',r['timings'].get('firstModelTokenMs'),'modelMs',r['timings'].get('modelMs'),'calls',r['timings'].get('modelCalls'),'prompt/out',r['timings'].get('promptTokens'),r['timings'].get('outputTokens'))
 print('  cps',[(c['stage'],c['status'],c['at'][11:]) for c in r['checkpoints']], 'inv',[(i['provider'],i['status'],i['capability'],i['model'],i['durationMs'],i['startedAt'][11:19]) for i in r['invocations']])
print('--- inv agg key providers ---')
for k,v in out['invocation_duration_agg'].items(): print(k,v)
print('--- recent embeddings ---')
for e in emb[:8]: print(e)
