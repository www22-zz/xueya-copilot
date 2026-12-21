import json
d=json.load(open('performance-audit/data/performance-data.json',encoding='utf-8'))
for r in d['recent']:
 t=r['timings'] or {}
 print('###',r['id'][:28],r['status'],r['route'],r['startedAt'],'→',r['finishedAt'],'engine',r['engine'])
 print('  total',t.get('totalMs'),'phases',{k:round(v,1) for k,v in (t.get('phasesMs') or {}).items()},'firstContent',t.get('firstContentMs'),'firstTok',t.get('firstModelTokenMs'),'modelMs',t.get('modelMs'),'calls',t.get('modelCalls'),'prompt/out',(t.get('promptTokens'),t.get('outputTokens')),'embeddingCalls',t.get('embeddingCalls'),'repairs',t.get('repairs'),'review',t.get('reviewCalls'),'reason',t.get('reason') or r.get('reason'))
 print('  cps',[(c['stage'],c['status'],c['at'][11:23]) for c in r['checkpoints']])
 print('  inv',[(i['provider'],i['status'],i['capability'],i['model'],i['durationMs'],i['startedAt'][11:23]) for i in r['invocations']])
print('--- inv agg ---')
for k,v in d['invocation_duration_agg'].items():
 if 'embedding' in k or 'text' in k or 'deepseek' in k or 'mimo' in k: print(k,v)
print('--- recent embeddings ---')
for e in d['recent_embeddings'][:8]: print(e)
