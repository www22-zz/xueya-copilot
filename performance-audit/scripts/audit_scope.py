import sqlite3,json,collections,pathlib
p=pathlib.Path('.xueya-data/workspace.sqlite').resolve(); con=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=3); con.row_factory=sqlite3.Row; con.execute('PRAGMA query_only=ON')
print('sqlite',sqlite3.sqlite_version,'journal',con.execute('pragma journal_mode').fetchone()[0],'page_count',con.execute('pragma page_count').fetchone()[0],'page_size',con.execute('pragma page_size').fetchone()[0])
rows=con.execute("select user_id,course_id,count(*) n from revisions where kind='run' group by user_id,course_id order by n desc limit 8").fetchall(); print('run_scope',[dict(r) for r in rows])
latest=con.execute("select user_id,course_id,kind,id,version,at from revisions where kind='run' order by rowid desc limit 5").fetchall(); print('latest_run_revs',[dict(r) for r in latest])
print('counts', {t:con.execute(f'select count(*) from {t}').fetchone()[0] for t in ['entities','revisions','invocations','workspaces','knowledge_nodes','courses']})
for scope in [('account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3','course-default'),('account-8d969eef6ecad3c29a3a629280e686cf0c3f5d5a','course-default')]:
 try:
  print('scope',scope[0][:16], {k:con.execute('select count(*),coalesce(sum(length(data)),0) from entities where user_id=? and course_id=? and kind=? and deleted=0',(*scope,k)).fetchone()[:] for k in ['document','source','vector','artifact','run','session','learning-event']})
 except Exception as e: print('err',e)
