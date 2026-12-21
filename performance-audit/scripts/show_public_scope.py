import sqlite3,json
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.execute('PRAGMA query_only=ON')
for user in ['local-user','account-8d969eef6ecad3c29a3a629280e686cf0c3f5d5a','account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3']:
 print('user',user[:22],{k:con.execute('select count(*),coalesce(sum(length(data)),0) from entities where user_id=? and course_id=? and kind=? and deleted=0',(user,'course-default',k)).fetchone()[:] for k in ['document','source','vector','artifact']})
 print(' courses',[r[0] for r in con.execute('select id from courses where user_id=?',(user,))])
