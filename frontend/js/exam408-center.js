(function(root){
  'use strict';
  var e = root.XueyaRich ? root.XueyaRich.escape : function(value){return String(value==null?'':value);};
  var target = null, mounted = false, token = 0;
  var state = {tab:'index', index:null, year:'', subjects:{}, pool:[], poolSubject:'', poolType:'', papers:[], paper:null, answers:{}, deadline:0, timer:null, report:null, loading:false, error:'', selfScores:{}};

  function api(path, options){
    if(!root.XueyaPlatform || !root.XueyaPlatform.available) return Promise.reject(new Error('请先登录本地服务'));
    return root.XueyaPlatform.spaceFetch(path, options || {}).then(function(response){ return response.json(); }).then(function(value){
      if(!value || value.ok !== true) throw new Error((value && value.error) || 'REQUEST_FAILED');
      return value;
    });
  }
  function post(path, body){ return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}); }
  function parts(){ return location.hash.replace(/^#/,'').split('/'); }
  function guard(t){ return mounted && t === token; }
  function esc(v){ return e(v); }
  function fmt(seconds){ seconds=Math.max(0,Math.floor(seconds)); var h=Math.floor(seconds/3600), m=Math.floor((seconds%3600)/60), s=seconds%60; return (h? h+':':'') + String(m).padStart(2,'0')+':'+String(s).padStart(2,'0'); }
  function loading(text){ if(target) target.innerHTML='<div class="cc-root"><div class="cc-empty">'+esc(text||'正在读取…')+'</div></div>'; }
  function failed(message){ if(target) target.innerHTML='<div class="cc-root"><div class="cc-empty" role="alert">408 中心暂时无法读取：'+esc(message)+'<br><br><a class="cc-tab" href="#space/exams">打开旧 408 题库</a> <a class="cc-tab" href="#space/practice/exam408">旧版 408 练习</a></div></div>'; }

  function mount(el, pieces){
    target = el; mounted = true; state.timer && clearInterval(state.timer); state.timer = null;
    pieces = pieces || parts();
    var tail = pieces.slice(2);
    if(tail[0] === 'paper' && tail[1]){ openPaper(decodeURIComponent(tail[1])); return; }
    if(tail[0] === 'report' && tail[1]){ openReport(decodeURIComponent(tail[1])); return; }
    state.tab = tail[0] || 'index'; renderLanding();
  }
  function unmount(){ mounted = false; if(state.timer){ clearInterval(state.timer); state.timer=null; } target = null; }

  function renderLanding(){
    if(state.tab === 'special') return loadPool();
    if(state.tab === 'papers') return loadPapers();
    if(state.tab === 'analysis') return loadAnalysis();
    return loadIndex();
  }

  function shell(inner){
    var tabs = [['index','历年真题'],['special','考点专项'],['papers','模拟考试'],['analysis','学情分析']];
    return '<div class="cc-root"><header class="cc-header"><div><p class="cc-eyebrow">408 EXAM CENTER</p><h1 class="cc-title">408 考研学习</h1>' +
      '<p class="cc-sub">历年真题索引、四科专项练习、标准模拟考试与学情分析。真题索引仅登记来源与外链，不复制题面；可作答题来自审核通过的原创题。</p></div>' +
      '<div class="cc-actions"><a class="cc-tab" href="#space/learn">课程学习</a><a class="cc-tab" href="#space/practice/exam408">旧 408 题库</a></div></header>' +
      '<nav class="cc-tabs">' + tabs.map(function(item){ return '<button type="button" class="cc-tab '+(state.tab===item[0]?'is-active':'')+'" data-e4-tab="'+item[0]+'">'+item[1]+'</button>'; }).join('') + '</nav>' + inner + '</div>';
  }
  function bind(){ if(!target) return; target.querySelectorAll('[data-e4-tab]').forEach(function(button){ button.onclick=function(){ state.tab=button.dataset.e4Tab; history.replaceState(null,'','#space/exam408/'+state.tab); renderLanding(); }; }); }

  function loadIndex(){
    var t=++token; loading('正在读取历年真题索引…');
    api('/api/learning/space/catalog/exam-index').then(function(value){
      if(!guard(t)) return; state.index=value;
      var years=(value.years||[]).map(function(year){ var entries=(value.entries||[]).filter(function(item){return item.year===year;}); return '<button type="button" class="cc-node" data-e4-year="'+esc(year)+'">'+esc(year)+' 年<small>'+entries.length+' 个题号 · 索引</small></button>'; }).join('');
      var selected=state.year? '<div class="cc-panel" style="margin-top:16px"><h3>'+esc(state.year)+' 年索引</h3>'+yearTable(state.year)+'</div>':'';
      target.innerHTML=shell('<div class="cc-layout"><section class="cc-panel"><h2>历年真题索引</h2><p>2009–2026 共 '+((value.years||[]).length)+' 年，846 个题号。索引只登记年份、题号、类型与来源链接；未核验题面/科目/分值的条目明确标记。</p><div class="cc-node-list">'+years+'</div>'+selected+'</section>' +
        '<aside class="cc-detail"><h3>来源与边界</h3><p>'+esc(value.sourcePolicy||'')+'</p><p>真题文本、答案与图片的授权状态需逐来源核验；未授权条目只保留索引和原站链接，不计入可作答题量。</p><p>可作答题请进入考点专项或模拟考试。</p></aside></div>');
      bind(); target.querySelectorAll('[data-e4-year]').forEach(function(button){ button.onclick=function(){ state.year=button.dataset.e4Year; loadIndex(); }; });
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }
  function yearTable(year){
    var rows=(state.index.entries||[]).filter(function(item){return item.year===year;});
    return '<div class="e4-table-wrap"><table class="e4-table"><thead><tr><th>题号</th><th>类型</th><th>科目/考点</th><th>状态</th><th>来源</th></tr></thead><tbody>'+rows.map(function(row){ return '<tr><td>'+esc(row.number)+'</td><td>'+esc(row.type)+'</td><td>'+esc(row.subject||'待核验')+' / '+esc(row.topic||'待核验')+'</td><td>'+esc(row.verification)+'</td><td>'+(row.sourceUrl?'<a href="'+esc(row.sourceUrl)+'" target="_blank" rel="noopener">原站</a>':'-')+'</td></tr>'; }).join('')+'</tbody></table></div>';
  }

  function loadPool(){
    var t=++token; loading('正在读取可作答题目…');
    var query='?limit=120'+(state.poolSubject?'&subject='+encodeURIComponent(state.poolSubject):'')+(state.poolType?'&type='+encodeURIComponent(state.poolType):'');
    api('/api/learning/space/catalog/exam/questions'+query).then(function(value){
      if(!guard(t)) return; state.pool=value.questions||[];
      var subjects=['','数据结构','计算机组成原理','操作系统','计算机网络'];
      var rows=state.pool.map(function(q){ return '<button type="button" class="cc-node" data-e4-question="'+esc(q.id)+'">'+esc(q.prompt).slice(0,80)+'<small>'+esc(q.subject)+' · '+esc(q.type)+' · '+esc(q.topic||'')+'</small></button>'; }).join('');
      target.innerHTML=shell('<div class="cc-practice"><section class="cc-panel"><h2>考点专项练习</h2><div class="cc-actions">' +
        subjects.map(function(subject){ return '<button type="button" class="cc-tab '+(state.poolSubject===subject?'is-active':'')+'" data-e4-subject="'+esc(subject)+'">'+(subject||'全部科目')+'</button>'; }).join('') +
        '<button type="button" class="cc-tab '+(state.poolType===''?'is-active':'')+'" data-e4-type="">全部题型</button><button type="button" class="cc-tab '+(state.poolType==='single'?'is-active':'')+'" data-e4-type="single">单选</button><button type="button" class="cc-tab '+(state.poolType==='short'?'is-active':'')+'" data-e4-type="short">综合</button></div>' +
        '<div class="cc-list" style="margin-top:16px">'+(rows||'<div class="cc-empty">暂无符合条件的可作答题。</div>')+'</div></section>' +
        '<aside class="cc-detail"><h3>已发布题池</h3><p>题目来自审核通过的原创题，答案与解析在提交后显示。综合题按小问保存，评分点总和为 10 分。</p></aside></div>');
      bind(); target.querySelectorAll('[data-e4-subject]').forEach(function(button){ button.onclick=function(){ state.poolSubject=button.dataset.e4Subject; loadPool(); }; });
      target.querySelectorAll('[data-e4-type]').forEach(function(button){ button.onclick=function(){ state.poolType=button.dataset.e4Type; loadPool(); }; });
      target.querySelectorAll('[data-e4-question]').forEach(function(button){ button.onclick=function(){ openQuestion(button.dataset.e4Question); }; });
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }

  function openQuestion(questionId){
    api('/api/learning/space/catalog/questions/'+encodeURIComponent(questionId)).then(function(value){
      var q=value.question; var options=(q.options||[]).map(function(option,index){ return '<label class="cc-option"><input type="radio" name="e4-answer" value="'+index+'"><span>'+esc(option)+'</span></label>'; }).join('');
      var panel='<section class="cc-question"><p class="cc-eyebrow">'+esc(q.type)+' · '+esc(q.topic||'')+'</p><h3>'+esc(q.prompt)+'</h3><div class="cc-options">'+options+'</div><div class="cc-actions"><button type="button" class="cc-tab is-active" data-e4-submit>提交</button><button type="button" class="cc-tab" data-e4-back>返回</button></div><div data-e4-feedback></div></section>';
      target.innerHTML=shell('<div class="cc-practice">'+panel+'<aside class="cc-detail"><h3>说明</h3><p>本题计入 408 场景作答记录，与课程练习分开统计。提交后显示判定与解析。</p></aside></div>');
      bind();
      var back=target.querySelector('[data-e4-back]'); if(back) back.onclick=loadPool;
      var submit=target.querySelector('[data-e4-submit]'); if(submit) submit.onclick=function(){
        var selected=Array.prototype.slice.call(target.querySelectorAll('input[name="e4-answer"]:checked')).map(function(input){return Number(input.value);});
        post('/api/learning/space/catalog/attempts',{questionId:q.id,questionVersion:q.version,scene:'course',answer:selected.length?selected[0]:null,operationId:'e4-'+(root.crypto&&root.crypto.randomUUID?root.crypto.randomUUID():Date.now())}).then(function(result){
          var feedback=result.attempt.evidence&&result.attempt.evidence.result||{}; var holder=target.querySelector('[data-e4-feedback]');
          holder.innerHTML='<div class="cc-feedback">'+esc(feedback.status||'已保存')+(feedback.correctAnswer!=null?'<br>参考答案：'+esc(JSON.stringify(feedback.correctAnswer)):'')+(feedback.explanation?'<br>'+esc(feedback.explanation):'')+'</div>';
        }).catch(function(error){ root.toast&&root.toast(error.message); });
      };
    }).catch(function(error){ root.toast&&root.toast(error.message); });
  }

  function loadPapers(){
    var t=++token; loading('正在读取模拟试卷…');
    Promise.all([api('/api/learning/space/catalog/exams'), api('/api/learning/space/catalog/exams/ai/templates').catch(function(){return {templates:[]};})]).then(function(values){
      if(!guard(t)) return; state.papers=values[0].exams||[]; state.aiTemplates=values[1].templates||[];
      var manual=state.papers.map(function(paper){ return '<button type="button" class="cc-node" data-e4-paper="'+esc(paper.id)+'">'+esc(paper.mode)+' · '+esc(paper.status)+'<small>'+esc(paper.total_score)+' 分 · '+esc(paper.duration_minutes)+' 分钟'+(paper.score!=null?' · 得分 '+esc(paper.score):'')+'</small></button>'; }).join('');
      var ai=state.aiTemplates.map(function(template){ return '<button type="button" class="cc-node" data-e4-ai-template="'+esc(template.id)+'">AI 原创卷 · 已审核<small>47 题 / 150 分 / 180 分钟 · 预生成并独立验证</small></button>'; }).join('');
      target.innerHTML=shell('<div class="cc-layout"><section class="cc-panel"><h2>模拟考试</h2><p>标准模拟卷：47 题、150 分、180 分钟，题目来自审核通过的原创题；服务器计时，交卷前不下发答案。</p><div class="cc-actions"><button type="button" class="cc-tab is-active" data-e4-create>生成标准模拟卷</button></div><div class="cc-list" style="margin-top:16px">'+(manual||'<div class="cc-empty">还没有标准试卷。</div>')+'</div><h3 style="margin-top:22px">AI 原创模拟卷</h3><p>以下为真实在线生成并经过独立解题验证的预生成试卷；创建个人副本后开考，不影响公共题池。</p><div class="cc-list">'+(ai||'<div class="cc-empty">暂无已审核 AI 原创卷。</div>')+'</div></section><aside class="cc-detail"><h3>考试规则</h3><p>整卷阅读与单题作答、答题卡、标记、倒计时、自动保存与交卷确认。客观题程序计分；综合题按评分点自评，未评显示待评。</p><p>考试期间服务端阻断 AI 解题与题库答案旁路。</p></aside></div>');
      bind(); target.querySelector('[data-e4-create]').onclick=createPaper;
      target.querySelectorAll('[data-e4-paper]').forEach(function(button){ button.onclick=function(){ location.hash='space/exam408/paper/'+encodeURIComponent(button.dataset.e4Paper); }; });
      target.querySelectorAll('[data-e4-ai-template]').forEach(function(button){ button.onclick=function(){ button.disabled=true; post('/api/learning/space/catalog/exams/ai',{templateId:button.dataset.e4AiTemplate}).then(function(result){ location.hash='space/exam408/paper/'+encodeURIComponent(result.paper.id); }).catch(function(error){ root.toast&&root.toast(error.message); button.disabled=false; }); }; });
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }
  function createPaper(){ var button=target.querySelector('[data-e4-create]'); if(button) button.disabled=true; post('/api/learning/space/catalog/exams',{seed:String(Date.now())}).then(function(result){ location.hash='space/exam408/paper/'+encodeURIComponent(result.paper.id); }).catch(function(error){ root.toast&&root.toast(error.message); if(button) button.disabled=false; }); }

  function openPaper(paperId){
    var t=++token; loading('正在读取试卷…');
    api('/api/learning/space/catalog/exams/'+encodeURIComponent(paperId)).then(function(value){
      if(!guard(t)) return; state.paper=value.paper; state.report=null; state.answers={};
      state.answers=state.paper.savedAnswers||{};
      state.deadline=state.paper.remainingSeconds!=null?Date.now()+state.paper.remainingSeconds*1000:0;
      if(state.paper.status==='ready'){ renderReady(); return; }
      if(state.paper.status==='submitted'){ openReport(paperId); return; }
      renderExam();
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }
  function renderReady(){
    var paper=state.paper;
    target.innerHTML=shell('<div class="cc-panel"><h2>'+esc(paper.mode==='standard'?'标准模拟卷':'模拟卷')+'</h2><p>47 题 · 150 分 · 180 分钟。开考后服务器计时，刷新或断网后剩余时间以服务端为准。</p><div class="cc-stat"><div><strong>'+esc(paper.questions.length)+'</strong><small>题数</small></div><div><strong>150</strong><small>总分</small></div><div><strong>180</strong><small>分钟</small></div></div><div class="cc-actions" style="margin-top:18px"><button type="button" class="cc-tab is-active" data-e4-start>开始考试</button><a class="cc-tab" href="#space/exam408/papers">返回列表</a></div></div>');
    bind(); target.querySelector('[data-e4-start]').onclick=function(){ buttonDisabled(this); post('/api/learning/space/catalog/exams/'+encodeURIComponent(paper.id)+'/start',{}).then(function(result){ state.paper=result.paper; renderExam(); }).catch(function(error){ root.toast&&root.toast(error.message); }); };
  }
  function buttonDisabled(button){ if(button) button.disabled=true; }

  function renderExam(){
    var paper=state.paper, qs=paper.questions||[];
    var index=state.indexQuestion||0; state.indexQuestion=Math.min(index, Math.max(0,qs.length-1)); index=state.indexQuestion;
    var current=qs[index];
    var nav=qs.map(function(item,i){ var answered=state.answers[item.questionId]!=null; return '<button type="button" class="e4-nav '+(answered?'is-answered':'')+' '+(i===index?'is-current':'')+'" data-e4-go="'+i+'">'+(i+1)+'</button>'; }).join('');
    var body=current? questionBody(current):'';
    target.innerHTML=shell('<div class="e4-exam"><div class="e4-top"><span class="cc-badge">计时中</span><strong data-e4-clock>'+fmt(paper.remainingSeconds||0)+'</strong><button type="button" class="cc-tab" data-e4-save>保存答案</button><button type="button" class="cc-tab is-active" data-e4-submit>交卷</button></div>' +
      '<div class="cc-practice"><section class="cc-question">'+body+'</section><aside class="cc-detail"><h3>答题卡</h3><div class="e4-nav-grid">'+nav+'</div><p class="cc-meta">已答 '+(Object.keys(state.answers).length)+' / '+qs.length+'</p></aside></div></div>');
    bind(); bindExam(qs, index);
    startClock(paper.remainingSeconds||0);
  }
  function questionBody(item){
    var body=item.body||{}; var options=(body.options||[]).map(function(option,index){ var checked=state.answers[item.questionId]===index?' checked':''; return '<label class="cc-option"><input type="radio" name="e4-exam-answer" value="'+index+'"'+checked+'><span>'+esc(option)+'</span></label>'; }).join('');
    var parts=(body.parts||[]).map(function(part){ var saved=(state.answers[item.questionId]||{})[part.id]||''; var self=(state.selfScores[item.questionId]||{})[part.id]||''; return '<div class="e4-part"><strong>'+esc(part.label)+'（'+esc(part.points)+'分）</strong><textarea class="cc-input" data-e4-part="'+esc(part.id)+'" rows="3">'+esc(saved)+'</textarea><label class="cc-meta">自评：<input class="cc-input" style="width:70px" type="number" min="0" max="'+esc(part.points)+'" data-e4-self="'+esc(part.id)+'" value="'+esc(self)+'"></label></div>'; }).join('');
    return '<p class="cc-eyebrow">第 '+item.position+' 题 / '+esc(item.points)+' 分 · '+esc(body.type)+'</p><h3>'+esc(body.prompt)+'</h3>'+(options?'<div class="cc-options">'+options+'</div>':'')+(parts?'<div class="e4-parts">'+parts+'</div>':'')+'<div class="cc-actions"><button type="button" class="cc-tab" data-e4-prev>上一题</button><button type="button" class="cc-tab" data-e4-next>下一题</button></div>';
  }
  function bindExam(qs,index){
    target.querySelectorAll('[data-e4-go]').forEach(function(button){ button.onclick=function(){ state.indexQuestion=Number(button.dataset.e4Go); saveDraft(qs); renderExam(); }; });
    var prev=target.querySelector('[data-e4-prev]'); if(prev) prev.onclick=function(){ saveDraft(qs); state.indexQuestion=Math.max(0,index-1); renderExam(); };
    var next=target.querySelector('[data-e4-next]'); if(next) next.onclick=function(){ saveDraft(qs); state.indexQuestion=Math.min(qs.length-1,index+1); renderExam(); };
    var save=target.querySelector('[data-e4-save]'); if(save) save.onclick=function(){ saveDraft(qs,true); };
    var submit=target.querySelector('[data-e4-submit]'); if(submit) submit.onclick=submitPaper;
    target.querySelectorAll('input[name="e4-exam-answer"]').forEach(function(input){ input.onchange=function(){ state.answers[currentId(qs,index)]=Number(input.value); }; });
    target.querySelectorAll('[data-e4-self]').forEach(function(input){ input.onchange=function(){ var qid=currentId(qs,index); state.selfScores[qid]=state.selfScores[qid]||{}; state.selfScores[qid][input.dataset.e4Self]=Number(input.value||0); }; });
  }
  function currentId(qs,index){ return qs[index]&&qs[index].questionId; }
  function collectCurrent(qs,index){ var item=qs[index]; if(!item) return; if(item.body.type==='single'){ var checked=target.querySelector('input[name="e4-exam-answer"]:checked'); if(checked) state.answers[item.questionId]=Number(checked.value); } else { var parts=target.querySelectorAll('[data-e4-part]'); parts.forEach(function(part){ state.answers[item.questionId]=state.answers[item.questionId]||{}; state.answers[item.questionId][part.dataset.e4Part]=part.value; }); } }
  function saveDraft(qs,notify){ collectCurrent(qs,state.indexQuestion||0); post('/api/learning/space/catalog/exams/'+encodeURIComponent(state.paper.id)+'/answers',{answers:state.answers}).then(function(){ if(notify) root.toast&&root.toast('已保存'); }).catch(function(error){ if(notify) root.toast&&root.toast(error.message); }); }
  function submitPaper(){
    var qs=state.paper.questions||[]; collectCurrent(qs,state.indexQuestion||0);
    var scores={}; qs.forEach(function(item){ if(item.body.type==='short'){ var parts=state.selfScores[item.questionId]||{}; var total=Object.keys(parts).reduce(function(sum,key){return sum+Number(parts[key]||0);},0); if(total>0) scores[item.questionId]=Math.min(Number(item.points),total); } });
    if(!root.confirm || root.confirm('确认交卷？交卷后不可修改。')) {
      post('/api/learning/space/catalog/exams/'+encodeURIComponent(state.paper.id)+'/submit',{selfScores:scores}).then(function(result){ state.paper=result.paper; openReport(state.paper.id); }).catch(function(error){ root.toast&&root.toast(error.message); });
    }
  }
  function startClock(remaining){
    if(state.timer) clearInterval(state.timer);
    if(!state.deadline) state.deadline=Date.now()+Math.max(0,remaining||0)*1000;
    state.timer=setInterval(function(){ var clock=target&&target.querySelector('[data-e4-clock]'); if(!clock){ clearInterval(state.timer); state.timer=null; return; } var left=Math.max(0,(state.deadline-Date.now())/1000); clock.textContent=fmt(left); if(left<=0){ clearInterval(state.timer); state.timer=null; root.toast&&root.toast('考试时间已到，请交卷'); } },1000);
  }
  function openReport(paperId){
    var t=++token; loading('正在读取考试报告…');
    api('/api/learning/space/catalog/exams/'+encodeURIComponent(paperId)+'/report').then(function(value){
      if(!guard(t)) return; var paper=value.paper; var result=paper.result||{};
      var subjectRows=Object.keys(result.subjectStats||{}).map(function(subject){ var s=result.subjectStats[subject]; return '<tr><td>'+esc(subject)+'</td><td>'+esc(s.score)+' / '+esc(s.maxScore)+'</td><td>'+esc(s.pending||0)+'</td></tr>'; }).join('');
      var detail=(result.questions||[]).map(function(item){ var q=(paper.questions||[]).find(function(row){return row.questionId===item.questionId;}); var answer=paper.answers[item.questionId]; return '<details class="cc-chapter"><summary>第 '+esc(item.position)+' 题 · '+esc(item.score)+' / '+esc(item.points)+' 分 · '+esc(item.status)+'</summary><p>'+esc(q&&q.body&&q.body.prompt)+'</p><p>作答：'+esc(JSON.stringify(item.answer))+'</p>'+(answer?'<p>参考答案：'+esc(JSON.stringify(answer.answer))+'</p>':'')+'</details>'; }).join('');
      var aiMode=result.scoringMode==='ai-assisted-reference';
      target.innerHTML=shell('<div class="cc-layout"><section class="cc-panel"><h2>考试报告</h2><div class="cc-stat"><div><strong>'+esc(result.score)+'</strong><small>得分</small></div><div><strong>'+esc(result.objectiveScore)+'</strong><small>客观题</small></div><div><strong>'+esc(result.pendingPoints||0)+'</strong><small>待评/未评</small></div></div><table class="e4-table"><thead><tr><th>科目</th><th>得分</th><th>待评</th></tr></thead><tbody>'+subjectRows+'</tbody></table><h3 style="margin-top:20px">逐题结果</h3><div class="cc-chapters">'+detail+'</div></section><aside class="cc-detail"><h3>下一步</h3><p>客观题已程序计分；综合题可自评或请求 AI 参考评分，结果明确标注 ai-assisted-reference，不冒充官方评分。</p><div class="cc-actions"><button type="button" class="cc-tab is-active" data-e4-ai-score>'+(aiMode?'重新 AI 参考评分':'AI 参考评分综合题')+'</button><a class="cc-tab" href="#space/exam408/special">专项练习</a><a class="cc-tab" href="#space/exam408/papers">再做一套</a></div></aside></div>');
      var aiButton=target.querySelector('[data-e4-ai-score]');
      if(aiButton) aiButton.onclick=function(){ aiButton.disabled=true; post('/api/learning/space/catalog/exams/'+encodeURIComponent(paperId)+'/ai-score',{}).then(function(){ openReport(paperId); }).catch(function(error){ root.toast&&root.toast(error.message); aiButton.disabled=false; }); };
      bind();
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }

  function loadAnalysis(){
    var t=++token; loading('正在读取学情分析…');
    Promise.all([api('/api/learning/space/catalog/exams'), api('/api/learning/space/catalog/exams')]).then(function(values){
      if(!guard(t)) return; var papers=values[0].exams||[];
      var submitted=papers.filter(function(paper){return paper.status==='submitted';});
      target.innerHTML=shell('<div class="cc-layout"><section class="cc-panel"><h2>408 学情分析</h2><p>基于服务端真实试卷与作答记录，不使用估算分数。</p><div class="cc-stat"><div><strong>'+papers.length+'</strong><small>试卷</small></div><div><strong>'+submitted.length+'</strong><small>已交卷</small></div><div><strong>'+(submitted.reduce(function(sum,paper){return sum+(paper.score||0);},0))+'</strong><small>累计得分</small></div></div><div class="cc-list" style="margin-top:18px">'+(submitted.map(function(paper){return '<a class="cc-node" href="#space/exam408/report/'+esc(paper.id)+'">'+esc(paper.id.slice(0,18))+'…<small>得分 '+esc(paper.score)+' · '+esc(paper.submitted_at||'')+'</small></a>';}).join('')||'<div class="cc-empty">还没有已交卷的试卷。</div>')+'</div></section><aside class="cc-detail"><h3>说明</h3><p>标准化统计与薄弱知识点归因在阶段 09 与课程/专项记录统一；当前只展示真实试卷结果。</p></aside></div>');
      bind();
    }).catch(function(error){ if(guard(t)) failed(error.message); });
  }

  root.XueyaExam408 = {mount: mount, unmount: unmount};
})(typeof globalThis !== 'undefined' ? globalThis : this);
