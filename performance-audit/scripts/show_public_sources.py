import sqlite3,json
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.execute('PRAGMA query_only=ON')
pub='doc-4814a54d-0ecb-43e5-a472-f9c4cc2a5d69'
rows=[(r[0],r[1]) for r in con.execute("select id,data from entities where user_id='local-user' and course_id='course-default' and kind='source' and deleted=0")]
from collections import Counter
c=Counter(json.loads(d).get('documentId') for _,d in rows); print('sources by doc', {k[:20]:v for k,v in c.items()})
# exact public doc id from earlier output truncated: find doc names
for id,d in con.execute("select id,data from entities where user_id='local-user' and kind='document' and deleted=0"):
 dd=json.loads(d); print(id, dd.get('name'), Counter(json.loads(x[1]).get('documentId') for x in rows)[id])
