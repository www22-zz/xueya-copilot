"""Generate original explanations for 2026 single-choice questions with independent solve.

Two real model passes per batch: (1) solve without the official answer, (2) explain only
when the independent answer matches the official answer. Mismatches are recorded and do
not overwrite the official explanation. No question text is generated or changed.
"""
from __future__ import annotations
import argparse, html, json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from scripts.ai_content_client import call, parse_json, STRONG_MODEL

BATCH=5

def plain(v):
    from lxml import html as LH
    try:
        return LH.fromstring(v or '').text_content().strip()
    except Exception:
        return html.unescape(str(v or ''))

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--bank',default=str(ROOT/'.tmp/real-408/bank-past.json'))
    ap.add_argument('--out',default=str(ROOT/'.tmp/real-408/2026-explanations.json'))
    args=ap.parse_args()
    bank=json.loads(Path(args.bank).read_text(encoding='utf-8'))['questions']
    items=[q for q in bank if q['sourceRef']['year']==2026 and q['type']=='single']
    results=[]; mismatches=[]
    for start in range(0,len(items),BATCH):
        batch=items[start:start+BATCH]
        payload=[]
        for q in batch:
            payload.append({'id':q['id'],'prompt':plain(q['prompt']),'options':[plain(x) for x in q['options']]})
        solve_messages=[
            {'role':'system','content':'你是408计算机考研阅卷专家。独立解题，不参考任何答案；只输出 JSON。'},
            {'role':'user','content':'逐题独立作答，输出 {"answers":[{"id":"...","answer":0}]}；answer 为 0-based 选项下标。不要解释。题目：'+json.dumps(payload,ensure_ascii=False)}
        ]
        solved=parse_json(call('2026-solve-'+str(start//BATCH),solve_messages,model=STRONG_MODEL,max_tokens=3000,temperature=0,thinking={'type':'disabled'})['content'])
        by={str(x.get('id')):x.get('answer') for x in solved.get('answers',[])}
        eligible=[]
        for q in batch:
            predicted=by.get(q['id'])
            official=q['answer']
            match=isinstance(predicted,int) and not isinstance(predicted,bool) and predicted==official
            if not match:
                mismatches.append({'id':q['id'],'predicted':predicted,'official':official})
            else:
                eligible.append(q)
        if eligible:
            payload2=[]
            for q in eligible:
                payload2.append({'id':q['id'],'prompt':plain(q['prompt']),'options':[plain(x) for x in q['options']],
                                 'officialAnswer':q['answer']})
            explain_messages=[
                {'role':'system','content':'你是严谨的408阅卷与教学专家。基于题干、选项和已验证官方答案撰写原创解析。不得声称官方解析；只输出 JSON。'},
                {'role':'user','content':'为每题生成高质量学涯原创解析，输出 {"items":[{"id":"...","explanation":"...","knowledge":"...","pitfall":"..."}]}。解析必须包含：正确思路、逐项判断/计算、易错点；不要只重复答案。题目与官方答案：'+json.dumps(payload2,ensure_ascii=False)}
            ]
            explained=parse_json(call('2026-explain-'+str(start//BATCH),explain_messages,model=STRONG_MODEL,max_tokens=9000,temperature=0.2,thinking={'type':'disabled'})['content'])
            by2={str(x.get('id')):x for x in explained.get('items',[])}
            for q in eligible:
                item=by2.get(q['id'])
                if not item or not str(item.get('explanation') or '').strip():
                    mismatches.append({'id':q['id'],'predicted':q['answer'],'official':q['answer'],'reason':'explanation-missing'})
                    continue
                results.append({'id':q['id'],'officialAnswer':q['answer'],'independentAnswer':q['answer'],
                                'answerMatch':True,'explanation':str(item['explanation']).strip(),
                                'knowledge':str(item.get('knowledge') or '').strip(),
                                'pitfall':str(item.get('pitfall') or '').strip(),
                                'model':STRONG_MODEL,'source':'学涯原创解析'})
        print(json.dumps({'batch':start//BATCH,'results':len(results),'mismatches':len(mismatches)},ensure_ascii=False),flush=True)
    payload={'generatedAt':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'model':STRONG_MODEL,'total':len(items),
             'explained':len(results),'mismatches':mismatches,'items':results,
             'note':'独立求解与官方答案一致后才生成解析；解析为学涯原创，不是官方解析。'}
    Path(args.out).write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'explained':len(results),'mismatches':len(mismatches),'out':args.out},ensure_ascii=False))
    return 0
if __name__=='__main__': raise SystemExit(main())
