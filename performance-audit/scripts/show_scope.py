import sqlite3,json
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.execute('PRAGMA query_only=ON')
print('workspaces',[(r[0][:28],len(r[1])) for r in con.execute('select user_id,data from workspaces')])
print('courses',[(r[0][:28],r[1],r[2]) for r in con.execute('select user_id,id,name from courses')])
print('meta nonsecret summary',[(r[0][:35],len(r[1])) for r in con.execute("select key,value from meta where key not like 'invocation-context:%' and key not like '%secret%' and key not like '%token%' and key not like '%salt%' and key not like '%hash%' limit 40")])
