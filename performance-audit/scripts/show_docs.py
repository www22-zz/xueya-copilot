import sqlite3,json
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.execute('PRAGMA query_only=ON')
for user in ['local-user','account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3']:
 print('USER',user[:20])
 for id,data in con.execute("select id,data from entities where user_id=? and course_id='course-default' and kind='document' and deleted=0",(user,)):
  d=json.loads(data); print(' ',id[:30],{k:d.get(k) for k in ('name','title','isPlatform','sample','owner','kind','status','embeddingIdentity','activeArtifact') if k not in ('embeddingIdentity',)},'identity', (d.get('embeddingIdentity') or {}).get('model'),'fileHash', (d.get('fileHash') or '')[:8])
