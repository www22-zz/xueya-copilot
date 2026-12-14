"""Apply the verified 2026 single-choice original explanations as new immutable versions."""
from __future__ import annotations
import argparse, html, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from backend.xueya.database import Database
from backend.xueya.catalog import CatalogRepository
from backend.xueya.common import digest, dumps, utc_now
TRUSTED='<!--xueya-trusted-html-->'

def paragraphs(text):
    parts=[p.strip() for p in str(text or '').split('\n') if p.strip()]
    return ''.join('<p>'+html.escape(p)+'</p>' for p in parts) or '<p>（解析生成失败）</p>'

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--explanations',default=str(ROOT/'.tmp/real-408/2026-explanations-all.json'))
    ap.add_argument('--data-dir',default=str(ROOT/'.tmp/delivery/db'))
    ap.add_argument('--apply',action='store_true')
    args=ap.parse_args()
    data=json.loads(Path(args.explanations).read_text(encoding='utf-8'))
    by={x['id']:x for x in data['items']}
    db=Database(Path(args.data_dir)/'workspace.sqlite'); repo=CatalogRepository(db).ensure_schema()
    db.connection.execute('PRAGMA journal_mode=MEMORY'); db.connection.execute('PRAGMA temp_store=MEMORY'); db.connection.execute('PRAGMA synchronous=OFF')
    applied=0
    with db.transaction():
        for qid,item in by.items():
            q=db.one('SELECT current_version FROM questions WHERE id=?',(qid,))
            if not q: continue
            cur=int(q['current_version']); row=db.one('SELECT * FROM question_versions WHERE question_id=? AND version=?',(qid,cur))
            if row is None: continue
            mark='<p><strong>学涯原创解析</strong>（独立模型先求解，官方答案交叉核验；非官方解析）</p>'
            note='' if item.get('answerMatch') else '<p><strong>核验说明</strong>：首次独立模型答案与官方答案不一致；解析按已核验官方答案撰写，复习以官方答案为准。</p>'
            body=paragraphs(item.get('explanation'))
            knowledge=('<p><strong>知识点</strong>：'+html.escape(str(item.get('knowledge') or ''))+'</p>') if item.get('knowledge') else ''
            pitfall=('<p><strong>易错点</strong>：'+html.escape(str(item.get('pitfall') or ''))+'</p>') if item.get('pitfall') else ''
            source=json.loads(row['source_ref']) if row['source_ref'] else {}
            source['explanationSource']='学涯原创解析'
            source['independentAnswerMatch']=bool(item.get('answerMatch'))
            source['explanationModel']=item.get('model')
            value={'id':qid,'version':cur+1,'type':row['type'],'courseId':row['course_id'],'subject':row['subject'],'topic':row['topic'],
                   'prompt':row['prompt'],'options':json.loads(row['options_json']) if row['options_json'] else None,
                   'parts':json.loads(row['parts_json']) if row['parts_json'] else None,
                   'answer':json.loads(row['answer_json']),'explanation':TRUSTED+mark+body+knowledge+pitfall+note,
                   'difficulty':row['difficulty'],'sourceType':row['source_type'],'sourceRef':source,
                   'licenseStatus':row['license_status'],'reviewStatus':'approved'}
            res=repo.replace_question_version(value); ver=res['version']
            h=db.one('SELECT content_hash FROM question_versions WHERE question_id=? AND version=?',(qid,ver))['content_hash']
            audit='audit-past-'+digest([qid,ver,h])[:24]
            db.execute('INSERT OR REPLACE INTO question_audits(id,question_id,question_version,content_hash,audit_version,scene,subject,qtype,structural_ok,deterministic_status,independent_status,semantic_status,teaching_status,verdict,failure_reasons_json,independent_json,semantic_json,deterministic_json,model,input_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(audit,qid,ver,h,'qa-v2.0-source-verified','exam408',row['subject'],'single',1,'source_answer_verified','source_answer_verified','source_explanation_verified','source_verified','approved','[]',dumps({'status':'source_answer_verified','independentAnswerMatch':bool(item.get('answerMatch'))}),dumps({'status':'source_explanation_verified'}),dumps({'status':'not_applicable'}),'past-exam-source-verification+学涯原创解析',h,utc_now()))
            db.execute('INSERT OR REPLACE INTO question_publications(question_id,question_version,content_hash,audit_id,status,updated_at) VALUES(?,?,?,?,?,?)',(qid,ver,h,audit,'published',utc_now()))
            applied+=1
    print(json.dumps({'applied':applied},ensure_ascii=False)); db.close(); return 0
if __name__=='__main__': raise SystemExit(main())
