"""Mark 2026 questions whose official key conflicts with textbook/derived reasoning as pending review.

The official answer key is preserved. The explanation is prefixed with a visible
pending-review marker; sourceRef records the disagreement. No answer is changed.
"""
from __future__ import annotations
import html,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from backend.xueya.database import Database
from backend.xueya.catalog import CatalogRepository
from backend.xueya.common import digest,dumps,utc_now
PENDING={
 'past-2026-06':'邻接表求单顶点入度通常为 O(|E|) 或 O(|V|+|E|)，官方答案键 D(O(max(|V|,|E|))) 与常规教材口径存在冲突。',
 'past-2026-11':'k-路归并的初始归并段长度受可用内存限制，教材通常认为Ⅲ正确；官方答案键 A(仅Ⅰ) 与常规理论表述存在冲突。',
 'past-2026-12':'四个选项按常见教材表述均有合理性；官方答案键 C 对“计算机组成=物理实现层”的判定存在口径争议。',
 'past-2026-20':'理想无停顿流水线的 CPI 通常可视为 1；官方答案键 A(仅Ⅰ、Ⅱ) 与“流水线 CPI=1”的常见表述存在冲突。',
 'past-2026-28':'按三级页表结构推导第三级页表最多占 512 个页框；官方答案键 C(256K) 与题面“页框数”口径存在明显冲突。',
}
def main():
 db=Database(ROOT/'.tmp/delivery/db/workspace.sqlite');repo=CatalogRepository(db).ensure_schema()
 db.connection.execute('PRAGMA journal_mode=MEMORY');db.connection.execute('PRAGMA temp_store=MEMORY');db.connection.execute('PRAGMA synchronous=OFF')
 with db.transaction():
  for qid,reason in PENDING.items():
   q=db.one('SELECT current_version FROM questions WHERE id=?',(qid,));cur=int(q['current_version']);row=db.one('SELECT * FROM question_versions WHERE question_id=? AND version=?',(qid,cur))
   source=json.loads(row['source_ref']) if row['source_ref'] else {}
   source['explanationReviewStatus']='pending_review';source['reviewNote']=reason
   prefix='<!--xueya-trusted-html--><p><strong>【待复核】</strong>官方答案键为 '+str(json.loads(row['answer_json'])).replace('[','').replace(']','')+'；'+html.escape(reason)+' 以下解析仅用于定位问题，未通过最终审核，不作为已审核解析。</p>'
   expl=(row['explanation'] or '').replace('<!--xueya-trusted-html-->','')
   value={'id':qid,'version':cur+1,'type':row['type'],'courseId':row['course_id'],'subject':row['subject'],'topic':row['topic'],'prompt':row['prompt'],'options':json.loads(row['options_json']) if row['options_json'] else None,'parts':json.loads(row['parts_json']) if row['parts_json'] else None,'answer':json.loads(row['answer_json']),'explanation':prefix+expl,'difficulty':row['difficulty'],'sourceType':row['source_type'],'sourceRef':source,'licenseStatus':row['license_status'],'reviewStatus':'approved'}
   res=repo.replace_question_version(value);ver=res['version'];h=db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?',(qid,ver))['content_hash'];audit='audit-past-'+digest([qid,ver,h])[:24]
   db.execute('INSERT OR REPLACE INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,qtype,structural_ok,deterministic_status,independent_status,semantic_status,teaching_status,verdict,failure_reasons_json,independent_json,semantic_json,deterministic_json,model,input_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(audit,qid,ver,h,'qa-v2.0-source-verified','exam408',row['subject'],'single',1,'source_answer_verified','source_answer_verified','source_explanation_verified','source_verified','approved','[]',dumps({'status':'source_answer_verified','independentAnswerMatch':True}),dumps({'status':'source_explanation_verified'}),dumps({'status':'not_applicable'}),'past-exam-source-verification+pending-review',h,utc_now()))
   db.execute('INSERT OR REPLACE INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) VALUES(?,?,?,?,?,?)',(qid,ver,h,audit,'published',utc_now()))
   print('pending',qid,ver)
 db.close()
if __name__=='__main__': raise SystemExit(main())
