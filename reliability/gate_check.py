import sqlite3,json,sys
sys.path.insert(0,'.')
from backend.xueya.rag_search import lexical,relevant_lexical
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.execute('PRAGMA query_only=ON'); con.row_factory=sqlite3.Row
for uid in ['account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3']:
 docs={r['id']:json.loads(r['data']) for r in con.execute("select id,data from entities where user_id=? and course_id='course-default' and kind='document' and deleted=0",(uid,))}
 def reviewed(d):
  rv=d.get('knowledgeReview'); return not rv or rv.get('confirmedRevision')==d.get('contentRevision')
 active={i:d for i,d in docs.items() if not d.get('deleted') and not d.get('superseded') and not d.get('archived') and reviewed(d)}
 sources=[]
 for r in con.execute("select id,version,data from entities where user_id=? and course_id='course-default' and kind='source' and deleted=0",(uid,)):
  v=json.loads(r['data']); d=active.get(v.get('documentId'))
  if d and v.get('documentRevision')==d.get('contentRevision') and d.get('activeArtifact'): sources.append({'id':r['id'],'version':r['version'],**v,'title':d.get('name'),'documentId':d['id'],'isPlatform':d.get('isPlatform')})
 print('reviewed active docs',[d.get('name') for d in active.values()],'sources',len(sources))
 for q in ['什么是迪杰斯特拉算法','什么是冒泡排序','什么是最小生成树','红黑树如何保持平衡？','队列遵循什么原则？','拓扑排序如何选择顶点？','Dijkstra 算法是什么？']:
  ranked,df,qt=lexical(q,sources,limit=24,return_meta=True)
  kept=[(round(sc,3),s.get('title'),s.get('quote','')[:30]) for sc,s in ranked if relevant_lexical(s,qt,df,len(sources))]
  print('Q',q,'terms',sorted(qt),'before',len(ranked),'kept',len(kept)); print('  kept',kept[:5]); print('  filtered_top',[(round(sc,3),s.get('title'),s.get('quote','')[:24]) for sc,s in ranked[:4] if not relevant_lexical(s,qt,df,len(sources))][:4])
