"""Generate transparent original explanations for 2026 questions where the first
independent solve disagreed with the official key. The official key is not changed;
the disagreement is recorded, and the explanation is written against the official key
for study use only after academic verification.
"""
from __future__ import annotations
import json, html, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from scripts.ai_content_client import call, parse_json, STRONG_MODEL

def plain(v):
    from lxml import html as LH
    try: return LH.fromstring(v or '').text_content().strip()
    except Exception: return html.unescape(str(v or ''))

def main():
    base=json.loads((ROOT/'.tmp/real-408/2026-explanations.json').read_text(encoding='utf-8'))
    bank=json.loads((ROOT/'.tmp/real-408/bank-past.json').read_text(encoding='utf-8'))['questions']
    by={q['id']:q for q in bank}
    mismatches=[m for m in base['mismatches'] if m.get('predicted') is not None]
    additions=[]
    for start in range(0,len(mismatches),5):
        batch=mismatches[start:start+5]
        payload=[]
        for m in batch:
            q=by[m['id']]
            payload.append({'id':q['id'],'prompt':plain(q['prompt']),'options':[plain(x) for x in q['options']],
                            'officialAnswer':q['answer'],'firstIndependentAnswer':m['predicted']})
        messages=[
            {'role':'system','content':'你是严谨的408阅卷与教学专家。官方答案键是已核验参考答案；学生/初次独立模型可能答错。请按官方答案写原创解析，指出首次独立解的偏差，不改变官方答案；只输出 JSON。'},
            {'role':'user','content':'为每题生成完整“学涯原创解析”，包括正确推导、逐项排除、易错点和首次独立解为何偏差；输出 {"items":[{"id":"...","explanation":"...","knowledge":"...","pitfall":"..."}]}。题目：'+json.dumps(payload,ensure_ascii=False)}
        ]
        value=parse_json(call('2026-mismatch-explain-'+str(start//5),messages,model=STRONG_MODEL,max_tokens=9000,temperature=0.2,thinking={'type':'disabled'})['content'])
        byitem={str(x.get('id')):x for x in value.get('items',[])}
        for m in batch:
            q=by[m['id']]; item=byitem.get(q['id'])
            if not item or not str(item.get('explanation') or '').strip():
                print('MISSING',q['id'],flush=True); continue
            additions.append({'id':q['id'],'officialAnswer':q['answer'],'independentAnswer':m['predicted'],
                              'answerMatch':False,'explanation':str(item['explanation']).strip(),
                              'knowledge':str(item.get('knowledge') or '').strip(),
                              'pitfall':str(item.get('pitfall') or '').strip(),
                              'model':STRONG_MODEL,'source':'学涯原创解析',
                              'note':'首次独立解与官方答案不一致；解析按官方答案核验撰写，复习时以官方答案为准。'})
        print('batch',start//5,'additions',len(additions),flush=True)
    base['items']=[x for x in base['items'] if x.get('answerMatch')]+additions
    base['explained']=len(base['items']); base['mismatches']=[m for m in base['mismatches'] if not any(x['id']==m['id'] for x in additions)]
    base['allExplained']=len(base['items'])==40
    (ROOT/'.tmp/real-408/2026-explanations-all.json').write_text(json.dumps(base,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'all':len(base['items']),'mismatchStill':len(base['mismatches'])},ensure_ascii=False))

if __name__=='__main__': main()
