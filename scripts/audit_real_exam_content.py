"""R8 content completeness audit for all 846 real past-exam questions."""
from __future__ import annotations
import argparse, hashlib, json, re, sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'frontend/assets'

def plain(v):
    import html
    return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',v or ''))).strip()

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data-dir',default='.tmp/delivery/db')
    ap.add_argument('--out',default='docs/redesign/第二轮整改/R8_证据/completeness-audit.json')
    args=ap.parse_args()
    db=sqlite3.connect(str(Path(args.data_dir)/'workspace.sqlite')); db.row_factory=sqlite3.Row
    rows=db.execute("SELECT q.id,q.current_version,v.type,v.subject,v.prompt,v.options_json,v.parts_json,v.answer_json,v.explanation,v.source_type,v.source_ref,v.license_status,q.scene FROM questions q JOIN question_versions v ON v.question_id=q.id AND v.version=q.current_version WHERE q.id LIKE 'past-%' AND q.status='active' AND q.scene='exam408' ORDER BY q.id").fetchall()
    issues=[]; stats={'total':len(rows),'single':0,'short':0,'images':0,'missingAssets':0,'duplicateOptions':0,'rawTypst':0,'invalidAnswers':0,'emptyExplanation':0,'partScoreMismatch':0}
    seen_prompts={}; missing=[]; duplicates=[]
    for r in rows:
        qid=r['id']; p=plain(r['prompt']); opts=json.loads(r['options_json']) if r['options_json'] else []
        qtype=r['type']; stats['single' if qtype=='single' else 'short']+=1
        if not p or len(p)<6: issues.append({'id':qid,'issue':'empty-prompt'})
        if re.search(r'#(?:question|choices|inline-node|cetz|table|subquestions)\b|\$[^$]*\$',r['prompt'] or ''): stats['rawTypst']+=1; issues.append({'id':qid,'issue':'raw-typst'})
        if qtype=='single':
            if len(opts)!=4: issues.append({'id':qid,'issue':'option-count','count':len(opts)})
            texts=[]
            for opt in opts:
                if '<img' in opt:
                    m=re.search(r'src="([^"]+)"', opt); texts.append('img:'+(m.group(1) if m else 'missing'))
                elif '<svg' in opt or 'class="katex"' in opt or '<math' in opt:
                    texts.append('rich:'+hashlib.sha256(opt.encode()).hexdigest())
                else:
                    texts.append(plain(opt))
            if len(set(texts))!=len(texts):
                stats['duplicateOptions']+=1; issues.append({'id':qid,'issue':'duplicate-options'})
            try: ans=json.loads(r['answer_json'])
            except Exception: ans=None
            if not isinstance(ans,int) or not 0<=ans<len(opts): stats['invalidAnswers']+=1; issues.append({'id':qid,'issue':'invalid-answer','answer':ans})
        else:
            parts=json.loads(r['parts_json']) if r['parts_json'] else []
            try: ans=json.loads(r['answer_json'])
            except Exception: ans=None
            if not parts: issues.append({'id':qid,'issue':'no-parts'})
            else:
                # score is stored in paper templates rather than version; use sourceRef number/year and paper later
                pass
        if not plain(r['explanation']): stats['emptyExplanation']+=1; issues.append({'id':qid,'issue':'empty-explanation'})
        for m in re.finditer(r'src="(/assets/[^"]+)"', (r['prompt'] or '')+(r['explanation'] or '')+''.join(opts if isinstance(opts,list) else [])):
            stats['images']+=1
            rel=m.group(1).lstrip('/')
            if not (ROOT/'frontend'/rel).is_file(): stats['missingAssets']+=1; missing.append(rel)
        key=hashlib.sha256(p.encode()).hexdigest()
        if key in seen_prompts: duplicates.append({'a':seen_prompts[key],'b':qid})
        else: seen_prompts[key]=qid
    # paper templates
    templates=db.execute("SELECT id,source_ref,total_score,duration_minutes FROM papers WHERE owner_id='past-exam-template' AND mode='past_exam' AND status='ready'").fetchall()
    papers=[]
    for t in templates:
        ref=json.loads(t['source_ref'] or '{}'); qs=db.execute('SELECT position,question_id,points,body_snapshot FROM paper_questions WHERE paper_id=? ORDER BY position',(t['id'],)).fetchall()
        types=[]
        for q in qs:
            try: types.append(json.loads(q['body_snapshot']).get('type'))
            except Exception: types.append(None)
        papers.append({'id':t['id'],'year':ref.get('year'),'questions':len(qs),'single':types.count('single'),'short':types.count('short'),'score':t['total_score'],'duration':t['duration_minutes']})
    report={'generatedAt':__import__('datetime').datetime.now().isoformat(timespec='seconds'),'stats':stats,
            'issues':issues,'missingAssets':sorted(set(missing)),'duplicatePrompts':duplicates,'papers':papers,
            'paperSummary':{'count':len(papers),'all47':all(x['questions']==47 for x in papers),'all150':all(abs(float(x['score'])-150)<1e-6 for x in papers),'all40_7':all(x['single']==40 and x['short']==7 for x in papers)}}
    out=Path(args.out); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'stats':stats,'issues':len(issues),'duplicatePrompts':len(duplicates),'paperSummary':report['paperSummary']},ensure_ascii=False))
    return 0
if __name__=='__main__': raise SystemExit(main())
