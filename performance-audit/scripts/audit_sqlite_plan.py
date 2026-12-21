import sqlite3,json,sys
con=sqlite3.connect('file:.xueya-data/workspace.sqlite?mode=ro',uri=True); con.row_factory=sqlite3.Row; con.execute('PRAGMA query_only=ON')
print('entities_sql',con.execute("select sql from sqlite_master where name='entities'").fetchone()[0][:350])
print('entities_indexes',[r[0] for r in con.execute("select name from sqlite_master where type='index' and tbl_name='entities'")])
print('revisions_sql',con.execute("select sql from sqlite_master where name='revisions'").fetchone()[0][:300])
for label,sql,params in [
 ('all_docs',"SELECT * FROM entities WHERE user_id=? AND course_id=? AND kind=? AND deleted=0 ORDER BY id",('account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3','course-default','document')),
 ('all_sources',"SELECT * FROM entities WHERE user_id=? AND course_id=? AND kind=? AND deleted=0 ORDER BY id",('account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3','course-default','source')),
 ('vector_pk',"SELECT data FROM entities WHERE user_id=? AND course_id=? AND kind='vector' AND id=?",('account-4654d793972c3b6a1d48fb0ab58d9cb0de46c3d3','course-default','vec-x')),
 ('meta_pk',"SELECT value FROM meta WHERE key=?",('answer-cache:x',))]:
 print(label,[dict(r) for r in con.execute('EXPLAIN QUERY PLAN '+sql,params)])
print('meta_cache_counts',{'answer_cache':con.execute("select count(*) from meta where key like 'answer-cache:%'").fetchone()[0],'invocation_context':con.execute("select count(*) from meta where key like 'invocation-context:%'").fetchone()[0]})
print('config_defaults')
sys.path.insert(0,'.')
from backend.xueya.config import load_config
c=load_config(); print({'answer_cache_ttl':c.answer_cache_ttl,'api_queue_timeout':c.api_queue_timeout,'api_slots':c.api_slots,'run_timeout':c.run_timeout,'answer_output_tokens':c.answer_output_tokens,'answer_thinking_capability':getattr(c,'answer_thinking_capability',None),'answer_thinking_disabled':getattr(c,'answer_thinking_disabled',None),'agent_planning_enabled':getattr(c,'agent_planning_enabled',None)})
print('invocations recent total',con.execute('select count(*) from invocations').fetchone()[0], 'meta size',con.execute('select length(value) from meta limit 1').fetchone()[0])
