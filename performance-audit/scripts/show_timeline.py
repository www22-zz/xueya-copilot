import json,datetime
d=json.load(open('performance-audit/data/performance-data.json',encoding='utf-8'))
def ts(s): return datetime.datetime.fromisoformat(s.replace('Z','+00:00'))
for r in d['recent']:
 if not r['startedAt'] or not r.get('timings'): continue
 if r['status'] not in ('succeeded','interrupted'): continue
 t=r['timings']; start=ts(r['startedAt']); cp={c['stage']:c['at'] for c in r['checkpoints'] if c['status']=='running'}
 inv=r['invocations']
 if not inv: continue
 emb=[i for i in inv if i['capability']=='embedding']; mdl=[i for i in inv if i['capability']=='text']
 off=lambda a,b: round((ts(a)-ts(b)).total_seconds()*1000,0)
 print(r['id'][:20],r['status'],r['question_label'],'total',t.get('totalMs'))
 if emb:
  e=emb[0]; print('  embed_start',off(e['startedAt'],r['startedAt']),'embed_dur',e['durationMs'],'retrieve',t.get('phasesMs',{}).get('retrieve'),'retrieve_done',off(cp.get('retrieve'),r['startedAt']) if cp.get('retrieve') else None)
 if mdl:
  m=mdl[0]; ms=off(m['startedAt'],r['startedAt']); print('  model_start',ms,'model_dur',m['durationMs'],'modelMs',t.get('modelMs'),'firstTok',t.get('firstModelTokenMs'),'TTFT',round(t.get('firstModelTokenMs')-ms,0) if t.get('firstModelTokenMs') else None,'firstContent',t.get('firstContentMs'),'out',t.get('outputTokens'),'prompt',t.get('promptTokens'),'gen',t.get('phasesMs',{}).get('generate'),'validate?',t.get('phasesMs',{}).get('validate'))
  if t.get('outputTokens') and t.get('firstModelTokenMs'): print('  stream_after_first_s',round((m['durationMs']-(t.get('firstModelTokenMs')-ms))/1000,2),'tok_s',round(t.get('outputTokens')/max(0.001,(m['durationMs']-(t.get('firstModelTokenMs')-ms))/1000),1))
