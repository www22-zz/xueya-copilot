(async() => {
  'use strict';
  if(location.protocol!=='file:'&&navigator.serviceWorker)navigator.serviceWorker.register('/sw.js').catch(()=>{});
  await window.XueyaAccountReady;
  await window.XueyaPlatform?.initialize();
  const L=window.XueyaLearning,$=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
  const icons=()=>window.XueyaIcons?.();
  const e=window.XueyaRich.escape;
  const icon=name=>`<span data-icon="${name}"></span>`;
  let storage;try{storage=window.localStorage;}catch{storage={getItem(){return null;},setItem(){throw new Error('STORAGE_UNAVAILABLE');}};}
  const store=window.XueyaWorkspaceStore.createStore({storage,learning:L}),state=store.state;
  window.addEventListener('xueya:quiz-attempt',event=>{
    const {messageId,questionId,attemptId}=event.detail;
    for(const message of [...state.messages,...state.sessions.flatMap(session=>session.messages)]){
      if(message.id===messageId&&message.artifacts?.quiz){message.artifacts.quiz.attemptIds||={};message.artifacts.quiz.attemptIds[questionId]=attemptId;}
    }
    persist();
  });
  let agentRuns;
  // Declare before attach(): a failed portable import may call toast() synchronously
  // during attach, and a later let declaration would hit the temporal dead zone.
  let toastTimer;
  window.XueyaPlatform?.attach({store,state,toast,render});
  const viewLearning=Object.create(L);
  for(const key of ['documents','sources','questions'])Object.defineProperty(viewLearning,key,{get:()=>state.courseId==='course-default'?L[key]:[]});
  const courseQuestions=()=>viewLearning.questions;
  const allSources=()=>[...viewLearning.sources,...state.documents.filter(d=>!d.superseded&&!d.archived).flatMap(d=>Array.isArray(d.chunks)?d.chunks:[])];
  function persist(){const saved=store.persist();$('#storageNotice')?.toggleAttribute('hidden',saved);if(!saved)toast(store.error);return saved;}
  function toast(text,options){
    if(window.XueyaFeedback?.toast)return window.XueyaFeedback.toast(text,options);
    $('#toast').textContent=text;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),3500);
  }
  window.toast=toast;
  const sidebarHub=window.XueyaSidebarHub?.create({state,store,toast,platform:window.XueyaPlatform});
  window.XueyaAsk=ask;
  window.addEventListener('xueya:course-completed',async event=>{
    try{await window.XueyaPlatform.spaceFetch('/api/learning/space/plan/sync-course',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(event.detail)});}
    catch(error){toast('课程记录已保存，计划同步未完成：'+error.message);}
  });
  const workspace=window.XueyaWorkspace.createWorkspace({state,L:viewLearning,store,e,icon,persist,toast,render,sourceById,allSources,libraryService:window.XueyaLibrary});
  const {titles,renders,documentRows,currentQuestions}=workspace.enhance(window.XueyaViews.createViews({state,L:viewLearning,e,icon,sourceById}));
  titles.ask='AI 助手';titles.overview='工作台概览';titles.knowledge='个人资料库';renders.knowledge=()=>'';
  renders.overview=()=>window.XueyaOverview?window.XueyaOverview.render({state,store}):'';
  renders.practice=()=>'<div id="practiceModule"></div>';
  titles.review='错题本';renders.review=()=>'<div id="practiceModule"></div>';
  titles.materials='课程资料学习';renders.materials=()=>'<div id="materialLearning"></div>';
  titles.algorithms='算法学习';renders.algorithms=()=>'<div id="algorithmLearning"></div>';
  titles.exams='408考研学习';renders.exams=()=>'<div id="examLearning"></div>';
  const chatService=window.XueyaChat.createChatService();
  const chatHelpers=window.XueyaChat;
  const typewriter=typeof chatHelpers?.createTypewriter==='function'?chatHelpers.createTypewriter({reducedMotion:typeof chatHelpers.prefersReducedMotion==='function'?chatHelpers.prefersReducedMotion(window):false}):null;
  /* Page-scoped answer stream for surfaces that render answers themselves (video
     courses). It never touches the global chat state or the route. */
  async function askInline(question,{courseId,history=[],previousSources=[],onUpdate=()=>{},signal}={}){
    const clean=String(question||'').trim();
    if(!clean)throw new Error('EMPTY_QUESTION');
    const request={courseId:typeof courseId==='string'&&courseId?courseId:state.courseId,question:clean,mode:'ask',sources:allSources(),history:Array.isArray(history)?history:[],previousSources:Array.isArray(previousSources)?previousSources:[],learning:{questions:[],records:[]},webSearch:false,deepThink:false};
    const documents=state.documents.filter(document=>document.remote&&!document.superseded&&!document.archived).map(document=>document.id);
    if(documents.length)request.documentIds=documents;
    return chatService.stream(request,{workflow:true,signal,onUpdate});
  }
  window.XueyaAskInline=askInline;
  /* Companion (小涯) chat: system-guide knowledge first, ordinary chat fallback.
     The backend decides the route; when the endpoint is missing or the reply is
     unusable we keep the old course-RAG/general stream so the pet never breaks. */
  async function askCompanion(question,{courseId,history=[],previousSources=[],onUpdate=()=>{},signal}={}){
    const clean=String(question||'').trim();
    if(!clean)throw new Error('EMPTY_QUESTION');
    const platform=window.XueyaPlatform;
    if(platform?.available){
      try{
        const response=await platform.spaceFetch('/api/learning/space/companion/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:clean,history:Array.isArray(history)?history:[],courseId:typeof courseId==='string'&&courseId?courseId:state.courseId}),signal});
        const value=await response.json().catch(()=>null);
        if(response.ok&&value?.ok){
          const reply=value.reply||value;
          if(typeof reply?.answer==='string'&&reply.answer.trim()){
            const answer={answer:reply.answer,sources:Array.isArray(reply.sources)?reply.sources:[],engine:reply.engine||'系统百科',online:reply.route!=='system',links:Array.isArray(reply.links)?reply.links:[],route:reply.route||'general',status:reply.status||'ok',...(reply.answerStatus?{answerStatus:reply.answerStatus}:{})};
            if(typeof onUpdate==='function')onUpdate({answer:answer.answer});
            return answer;
          }
        }
      }catch(error){
        if(signal?.aborted||error.name==='AbortError')throw error;
      }
    }
    return askInline(clean,{courseId,history,previousSources,onUpdate,signal});
  }
  window.XueyaAskCompanion=askCompanion;
  const experience=window.XueyaExperience?.create({state});
  let activeChat;
  const historyLayout=window.XueyaHistoryLayout?.create();
  const searchUI=window.XueyaPlatform?.available?window.XueyaSearchWorkspace?.create({state,store,toast}):null;
  const practiceClient=window.XueyaPracticeClient?.createPracticeClient({accountId:window.XueyaAccountId||'local',getCourseId:()=>state.courseId,workspaceMode:true});
  const practiceStore=window.XueyaPracticeStore?.createStore({storage,accountId:window.XueyaAccountId||'local'});
  const practiceUI=window.XueyaPracticeView?.createPracticeView({store:practiceStore,client:practiceClient,toast,navigate:hash=>{location.hash=hash;}});
  const analysisUI=window.XueyaAnalysis?.create({client:practiceClient,store:practiceStore,navigate:hash=>{location.hash=hash;},accountId:window.XueyaAccountId||'local'});
  titles.analysis='AI 学习分析';
  titles.courses='课程学习';
  titles.learn='课程学习';
  renders.learn=()=>'<div id="learnHub"></div>';
  titles.exam408='408考研学习';
  renders.exam408=()=>'<div id="exam408Center"></div>';
  const coursesUI=window.XueyaCourses?.create({state,store,toast,ask,render,navigate:hash=>{location.hash=hash;}});
  renders.courses=()=>coursesUI?coursesUI.render():'<div class="courses-empty">课程模块加载中…</div>';
  renders.analysis=()=>'<div class="view-heading"><div><h1>从练习，看见下一步。</h1><p>AI 学习分析 · 基于你的真实记录</p></div></div><div id="analysisModule"></div>';
  // analysis link is in static HTML

  const workbench=window.XueyaPlatform?.available?window.XueyaWorkbench?.create({state,store,toast}):null;
  const libraryUI=window.XueyaPlatform?.available?window.XueyaLibraryWorkspace?.create({state,store,toast}):null;
  const knowledgeUI=window.XueyaKnowledgeBase?.create({state,store,toast,render});
  const materialLink=document.querySelector('[data-view="library"]');if(materialLink){materialLink.href='#space/knowledge';materialLink.dataset.view='knowledge';}
  const mediaUI=window.XueyaPlatform?.available?window.XueyaMediaWorkspace?.create({state,store,toast}):null;
  let frameworkUI; titles.frameworks='知识框架历史';renders.frameworks=()=>'<div id="frameworkHistory"></div>';
  let planSnapshot=null,planSnapshotAt=0,planRequest=null;
  async function mountLearningShortcuts(){
    if(state.view!=='review'||!window.XueyaPlatform?.available)return;
    const view=state.view,node=document.createElement('aside');node.className='learning-shortcuts';
    node.innerHTML='<a href="#space/analysis/plans" data-open-my-plan>我的计划</a><a href="#space/learn">继续学习课程</a><a href="#space/review">复习错题</a>';
    $('#spaceContent').prepend(node);
    try{
      if(view==='ask'){
        const summary=await window.XueyaPlatform.spaceFetch('/api/learning/space/today').then(r=>r.json());
        if(!node.isConnected||state.view!==view)return;
        if(summary.lastCourse){const link=node.querySelector('a[href="#space/learn"]');link.href=summary.lastCourse.url;link.textContent='继续：'+summary.lastCourse.title;}
      }
      if(Date.now()-planSnapshotAt>5000){
        planRequest ||= window.XueyaPlatform.spaceFetch('/api/learning/space/plan/active').then(r=>r.json()).then(data=>{planSnapshot=data.plan;planSnapshotAt=Date.now();}).finally(()=>{planRequest=null;});
        await planRequest;
      }
      if(!node.isConnected||state.view!==view)return;
      const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date());
      const days=planSnapshot?.days||[];
      const tasks=days.flatMap(day=>(day.tasks||[]).filter(t=>view==='ask'?day.date===today:day.date<=today&&t.kind==='review'&&!t.completed).map(t=>({...t,date:day.date})));
      node.insertAdjacentHTML('afterbegin',`<strong>${view==='ask'?'今日任务':'到期与逾期的计划复习任务'}</strong><span>${planSnapshot?e(planSnapshot.title):'暂无执行计划'}</span>`);
      if(tasks.length){
        const list=document.createElement('div');list.className='shortcut-task-list';
        list.innerHTML=tasks.map(t=>`<label><input type="checkbox" data-shortcut-task="${e(t.id)}" ${t.completed?'checked':''}>${e(t.title)} <small>${e(t.minutes)}分钟${t.date<today?' · 已逾期':''}</small></label>`).join('');
        node.append(list);
        list.onchange=async event=>{const input=event.target.closest('[data-shortcut-task]');if(!input)return;input.disabled=true;try{const response=await window.XueyaPlatform.spaceFetch('/api/learning/space/plan/task/toggle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({planId:planSnapshot.id,taskId:input.dataset.shortcutTask,completed:input.checked,expectedRevision:planSnapshot.revision,operationId:'shortcut-'+input.dataset.shortcutTask+'-'+planSnapshot.revision+'-'+input.checked})});const value=await response.json();planSnapshot=value.plan;planSnapshotAt=Date.now();toast('已同步到我的计划');}catch(error){input.checked=!input.checked;toast(error.message);}finally{input.disabled=false;}};
      }else if(view!=='ask'){node.insertAdjacentHTML('beforeend',`<small>没有到期的计划复习任务</small>`);}
    }catch(error){if(node.isConnected)node.insertAdjacentHTML('beforeend',`<small>计划暂未读取：${e(error.message)}</small>`);}
  }
  function render(){
    window.XueyaMaterialLearning?.unmount();window.XueyaLearnHub?.unmount();window.XueyaCourseCenter?.unmount();window.XueyaExam408?.unmount();analysisUI?.unmount();frameworkUI?.unmount?.();
    const inCenter=['exams','exam408','algorithms','materials','courses','learn','practice','review','analysis','knowledge','frameworks'].includes(state.view);
    const sidebarOverview=state.view==='overview';
    document.body.classList.toggle('learning-center',inCenter);
    document.querySelector('[data-ai-session-section]').hidden=!(state.view==='ask'||sidebarOverview);
    document.querySelector('.learning-center-nav').hidden=!inCenter;
    const navSection=document.querySelector('#stitchNavSection');if(navSection)navSection.hidden=!inCenter;
    const courseSection = $('#sidebarCourseTitle');
    const inCourses = state.view === 'learn';
    courseSection.classList.toggle('is-current-section', inCourses);
    courseSection.classList.remove('active');
    courseSection.removeAttribute('aria-current');
    const coursePage = location.hash.split('/')[2];
    const currentSubpage = ['videos', 'bank'].includes(coursePage) ? coursePage : 'shelf';
    $$('[data-course-nav]').forEach(link => {
      if (inCourses && link.dataset.courseNav === currentSubpage) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-area]').forEach(a=>a.setAttribute('aria-current',(a.dataset.area==='center')===inCenter?'page':'false'));
    sidebarHub?.sync(state.view);
    window.XueyaStudyCompanion?.sync();
    practiceUI?.beforeRender();
    const prior=$('#chatThread'),sameSession=prior?.dataset.sessionId===state.sessionId,scrollTop=prior?.scrollTop||0,nearBottom=!prior||prior.scrollHeight-prior.scrollTop-prior.clientHeight<90;
    const pool=currentQuestions();if(state.quizIndex>=pool.length)state.quizIndex=0;
    workspace.beforeRender();$('#spaceContent').innerHTML=renders[state.view]();$('#documentCount').textContent=window.XueyaWorkspaceAppearance.isOriginal()?state.documents.filter(d=>!d.superseded).length:Number.isInteger(state.documentCount)?state.documentCount:window.XueyaPlatform?.available?'…':state.documents.filter(d=>!d.superseded&&!d.archived).length;icons();if(state.view==='exams')window.XueyaExamWorkspace.mount($('#examLearning'),location.hash.split('/')[2]);if(state.view==='algorithms')window.XueyaAlgorithmDemo.mount($('#algorithmLearning'),location.hash.split('/')[2]);if(state.view==='materials')window.XueyaMaterialLearning.mount($('#materialLearning'),state.courseId);if(state.view==='learn')window.XueyaLearnHub?.mount($('#learnHub'),location.hash.split('/'));if(state.view==='exam408')window.XueyaExam408?.mount($('#exam408Center'),location.hash.split('/'));workspace.afterRender();workbench?.prepare();libraryUI?.mount();workbench?.mount();experience?.mount();mediaUI?.mount();historyLayout?.mount();knowledgeUI?.mount();if(!window.XueyaWorkspaceAppearance.isOriginal())knowledgeUI?.refreshCount();const practiceModule=$('#practiceModule');if(practiceModule){if(state.view==='practice'&&location.hash.split('/')[2]==='ai')window.XueyaStudyQuiz?.directory(practiceModule,location.hash.split('/')[3],location.hash.split('/')[4]);else if(state.view==='review')practiceUI?.mountReview(practiceModule,{area:location.hash.split('/')[2]});else practiceUI?.mountPractice(practiceModule,{page:location.hash.split('/')[2],questionId:decodeURIComponent(location.hash.split('/')[3]||''),category:({foundation:'basic',interview:'interview',legacy:'legacy',hot100:'hot100',exam408:'exam408'})[location.hash.split('/')[2]]});}
    if(['knowledge','courses','analysis','frameworks','practice'].includes(state.view)){
      const isMyPlans=state.view==='analysis'&&location.hash.split('/')[2]==='plans';
      let context=null;try{context=JSON.parse(sessionStorage.getItem((window.XueyaDataKey||((key)=>key))('xueya-material-return'))||'null');}catch{}
      const hasMaterialContext=context&&/^#space\/materials\//.test(context.hash);
      if(hasMaterialContext||isMyPlans)$('#spaceContent').insertAdjacentHTML('afterbegin',`<nav class="material-return" aria-label="学习位置"><a href="${e(hasMaterialContext?context.hash:'#space/materials/plan')}">← ${hasMaterialContext?'返回资料与知识点':'返回个性化学习'}</a>${state.view==='knowledge'||isMyPlans?'':`<span>${e(context.name)}</span>`}<span>当前位置：${e(isMyPlans?'我的学习计划':titles[state.view])}</span></nav>`);
      if(state.view==='practice'&&(location.hash.split('/')[2]==='legacy'||(location.hash.split('/')[2]==='ai'&&hasMaterialContext))){
        const content=$('#spaceContent'),workflow=document.createElement('div'),panel=document.createElement('section'),navigation=document.createElement('div');
        workflow.id='materialLearning';panel.className='panel material-learning';panel.append(navigation);workflow.append(panel);
        content.querySelector('.material-return')?.remove();
        while(content.firstChild)panel.append(content.firstChild);
        content.append(workflow);window.XueyaMaterialLearning?.mountWorkflow(navigation);
      }
    }
    const thread=$('#chatThread');if(thread)thread.scrollTop=!state.messages.length?0:!sameSession||nearBottom?thread.scrollHeight:scrollTop;
    agentRuns?.refresh();
    if(state.view==='analysis')analysisUI?.mount($('#analysisModule'));
    if(state.view==='courses')coursesUI?.mount();
    if(state.view==='overview')window.XueyaOverview?.mountListeners($('#spaceContent'),{ask,navigate:hash=>{location.hash=hash;}});
    document.body.classList.toggle('in-ask', state.view === 'ask');
    const stitchRecent=$('#stitchRecentSessions');
    if(stitchRecent&&state.sessions){
      if(typeof globalThis.XueyaWorkspaceSessionList==='function'){
        stitchRecent.innerHTML=globalThis.XueyaWorkspaceSessionList(state.view==='overview'?4:undefined);
      }
    }
    const searchBox=$('#stitchSessionSearchBox');
    if(searchBox){
      searchBox.hidden=!Boolean(state.sessionSearchOpen||state.sessionQuery);
    }
    if(state.view==='frameworks'){frameworkUI ||= window.XueyaFramework.create({toast,navigate:hash=>{location.hash=hash;}});frameworkUI.mount($('#frameworkHistory'),location.hash.split('/')[2]);}
    // Review navigation stays focused on the three learning areas.

    window.XueyaStudyChat?.recover(state,persist,render);
    window.XueyaStudyQuiz?.mount($('#chatThread'));window.XueyaStudyQuiz?.recover(state,persist,render);
  }
  let initialRoute=true;function route(){const parts=location.hash.replace(/^#/,'').split('/');
    // Legacy learning entry points now forward to the confirmed three-tab shell.
    if(parts[0]==='space'&&parts[1]==='materials'){try{history.replaceState(null,'','#space/learn');}catch{}parts[1]='learn';}
    if(parts[0]==='space'&&parts[1]==='courses'){try{history.replaceState(null,'','#space/learn/videos');}catch{}parts[1]='learn';parts[2]='videos';parts.length=3;}if(parts[0]==='space'&&parts[1]==='algorithms'){parts[1]='practice';parts[2]='hot100';if(location.hash!=='#space/practice/hot100'){try{history.replaceState(null,'','#space/practice/hot100');}catch{}}}
    if(parts[0]==='space'&&parts[1]==='library'&&parts[2]!=='manage'&&window.XueyaPlatform?.available)parts[1]='knowledge';const space=parts[0]==='space';$('#homePage').hidden=space;$('#spacePage').hidden=!space;document.body.classList.toggle('in-space',space);document.body.classList.toggle('in-ask',space&&state.view==='ask');if(space){state.view=titles[parts[1]]?parts[1]:'ask';const activeView=state.view==='practice'?({hot100:'algorithms',exam408:'exams',legacy:'materials',foundation:'materials',interview:'materials',ai:'materials'})[parts[2]]||'materials':state.view==='courses'?'materials':state.view;$$('[data-view]').forEach(a=>{a.classList.toggle('active',a.dataset.view===activeView);a.dataset.view===activeView?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current');});render();void window.XueyaPlatform?.preloadLearningPages?.();document.title=`${titles[state.view]} · 星途`;if(!initialRoute){scrollTo({top:0,behavior:'instant'});$('#spaceContent').focus({preventScroll:true});}}else{document.title='星途 — 让知识，真正连起来';if(['possibilities','evidence','rhythm','learning-path'].includes(parts[0]))requestAnimationFrame(()=>document.getElementById(parts[0]).scrollIntoView());else if(!initialRoute)scrollTo({top:0,behavior:'instant'});}initialRoute=false;}
  function sourceById(id){return [...viewLearning.sources,...state.documents.flatMap(d=>d.chunks||[])].find(s=>s.id===id)||state.messages.flatMap(m=>m.sources||[]).find(s=>s.id===id)||(id?.startsWith('web-')?{id,title:'全网搜索网页',location:'互联网搜索',isWeb:true}:null);}
  function openSource(source){
    if(!source)return;
    const url=source.url||(typeof source.location==='string'&&source.location.startsWith('http')?source.location:'');
    if(source.isWeb||url){
      if(url){window.open(url,'_blank','noopener,noreferrer');return;}
    }
    return workspace.openSource(source);
  }
  /* One pending question slot: a second entry is queued instead of silently dropped. */
  let queuedAsk=null;
  function ask(question){
    window.XueyaAsk=ask;
    const clean=String(question==null?'':question).trim()||(workspace.attachments.length?'请根据附件内容帮我解答。':'');
    if(!clean){toast('请先输入问题');if(state.view==='ask')$('#chatInput')?.focus();return false;}
    if(!workspace.canAsk())return false;
    if(state.pending){
      queuedAsk=clean;state.draft=clean;persist();
      if(state.view!=='ask')location.hash='space/ask';else render();
      toast('上一条回答仍在生成，问题已保留并排队，结束后自动发送');
      return true;
    }
    state.draft='';state.followupIndex=null;
    askNow(clean);return true;
  }
  /* Every UI entry that jumps to the ask surface goes through this helper so the
     question survives the route render and is never lost on a busy assistant. */
  function openAsk(question){
    const clean=String(question==null?'':question).trim();
    if(!clean){toast('请先输入问题');return false;}
    if(!workspace.canAsk())return false;
    state.draft=clean;persist();
    if(location.hash!=='#space/ask')location.hash='space/ask';
    let tries=0;
    const send=()=>{
      if(state.view==='ask'){ask(clean);return;}
      if(++tries<60)requestAnimationFrame(send);else ask(clean);
    };
    requestAnimationFrame(send);
    return true;
  }
  window.XueyaOpenAsk=openAsk;
  async function askNow(clean){
    const {history,previousSources,previousAnswerKind}=workspace.historyFor(clean);
    const sources=state.selectedDocuments.length?allSources().filter(s=>state.selectedDocuments.includes(s.documentId)):allSources();
    const request={courseId:state.courseId,question:clean,mode:state.mode,sources,history,previousSources,previousAnswerKind,learning:{questions:[],records:[]},webSearch:Boolean(state.webSearch),deepThink:Boolean(state.deepThink)};
    const courseDocuments=state.documents.filter(d=>d.remote&&!d.superseded&&!d.archived).map(d=>d.id);
    if(courseDocuments.length)request.documentIds=state.selectedDocuments.length?[...state.selectedDocuments]:courseDocuments;
    try{const scope=JSON.parse(localStorage.getItem((window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+state.courseId+':scope:'+state.sessionId)));if(Array.isArray(scope))request.documentIds=scope;else if(state.selectedDocuments.length)request.documentIds=[...state.selectedDocuments];}catch{}
    const ai={id:crypto.randomUUID(),role:'ai',text:'',reasoning:'',sources:[],engine:'正在回答',title:clean,createdAt:new Date().toISOString()};
    const controller=new AbortController();activeChat=controller;
    state.draft='';state.followupIndex=null;state.pending=true;const userMessage={id:crypto.randomUUID(),role:'user',text:clean,createdAt:new Date().toISOString()};const batch=workspace.takeAttachments(userMessage);state.messages.push(userMessage,ai);persist();
    if(state.view!=='ask')location.hash='space/ask';else render();
    const thinkStart=Date.now();
    let thinkingDuration=null,userScrolledUp=false,isProgrammaticScroll=false,scrollRafId=null,typing=false,thinkingCollapsed=false;
    const thread=$('#chatThread');
    function updateScrollState(){
      if(isProgrammaticScroll){isProgrammaticScroll=false;return;}
      const t=$('#chatThread');if(!t)return;
      const dist=t.scrollHeight-t.scrollTop-t.clientHeight;
      if(dist>80){userScrolledUp=true;showScrollBottomButton();}
      else if(dist<=30){userScrolledUp=false;hideScrollBottomButton();}
    }
    function onWheel(e){
      if(e.deltaY<0){userScrolledUp=true;showScrollBottomButton();}
      else if(e.deltaY>0){const t=$('#chatThread');if(t&&(t.scrollHeight-t.scrollTop-t.clientHeight<=40)){userScrolledUp=false;hideScrollBottomButton();}}
    }
    function onTouch(){
      const t=$('#chatThread');if(!t)return;
      if(t.scrollHeight-t.scrollTop-t.clientHeight>80){userScrolledUp=true;showScrollBottomButton();}
    }
    function showScrollBottomButton(){
      const t=$('#chatThread');if(!t||$('#chatScrollBottom')||!state.pending)return;
      const btn=document.createElement('button');btn.type='button';btn.id='chatScrollBottom';btn.className='chat-scroll-bottom';btn.setAttribute('aria-label','回到底部');btn.innerHTML='↓ 回到最新';
      btn.onclick=()=>{userScrolledUp=false;isProgrammaticScroll=true;t.scrollTop=t.scrollHeight;btn.remove();};
      t.append(btn);
    }
    function hideScrollBottomButton(){$('#chatScrollBottom')?.remove();}
    if(thread){
      thread.addEventListener('scroll',updateScrollState,{passive:true});
      thread.addEventListener('wheel',onWheel,{passive:true});
      thread.addEventListener('touchmove',onTouch,{passive:true});
    }
    /* Single paint path for the in-flight assistant message: streaming updates, the
       final-answer typewriter and the done transition all go through here. */
    function paintAi(){
      if(state.view!=='ask')return;
      const body=$$('#chatThread .ai-message .message-body').at(-1);
      if(body){
        const generating=ai.engine==='正在回答';
        const thinkingText=ai.reasoning||ai.progress||'';
        const showThinking=Boolean(generating||thinkingText);
        let thinkingBox=body.querySelector('.thinking-box');
        if(showThinking){
          const durationSec=Number.isFinite(ai.thinkingSeconds)?ai.thinkingSeconds:Number.isFinite(ai.timings?.totalMs)?Math.max(1,Math.round(ai.timings.totalMs/1000)):null;
          const label=generating?'思考中…':('已思考'+(durationSec?'（用时 '+durationSec+' 秒）':''));
          const content=thinkingText||'正在思考并核查课程依据…';
          if(!thinkingBox){
            const meta=body.querySelector('.message-meta');
            const boxEl=document.createElement('details');boxEl.className='thinking-box';boxEl.open=generating;
            boxEl.innerHTML='<summary class="thinking-summary"><span class="thinking-spark">✳</span><span class="thinking-label"></span><span class="thinking-arrow">▾</span></summary><div class="thinking-content"></div>';
            if(meta&&meta.nextSibling)meta.parentNode.insertBefore(boxEl,meta.nextSibling);else body.prepend(boxEl);
            thinkingBox=boxEl;
          }
          const lbl=thinkingBox.querySelector('.thinking-label');if(lbl)lbl.textContent=label;
          const cnt=thinkingBox.querySelector('.thinking-content');if(cnt)cnt.textContent=content;
          if(generating)thinkingBox.open=true;
          else if(!thinkingCollapsed){thinkingBox.open=false;thinkingCollapsed=true;}
        }else if(thinkingBox)thinkingBox.remove();
        let richEl=body.querySelector('.rich-content');
        if(richEl){
          richEl.hidden=false;
          if(ai.text)richEl.innerHTML=window.XueyaRich.render(ai.text)+((generating||typing)?'<span class="stream-cursor" aria-hidden="true"></span>':'');
          else richEl.innerHTML='';
        }
        let draftBadge=body.querySelector('.draft-badge');
        if(ai.draft){
          if(!draftBadge){draftBadge=document.createElement('span');draftBadge.className='draft-badge';draftBadge.setAttribute('role','status');draftBadge.textContent='正在组织答案…';if(richEl)richEl.before(draftBadge);else body.append(draftBadge);}
        }else if(draftBadge)draftBadge.remove();
        const streamP=body.querySelector('.stream-text');if(streamP)streamP.hidden=true;
      }
      const t=$('#chatThread');
      if(t&&!userScrolledUp&&!scrollRafId){
        scrollRafId=requestAnimationFrame(()=>{
          scrollRafId=null;
          if(!userScrolledUp&&t){
            isProgrammaticScroll=true;
            t.scrollTop=t.scrollHeight;
            const activeMsg=body?.closest('.ai-message');
            if(activeMsg){
              const rect=activeMsg.getBoundingClientRect();
              if(rect.bottom>window.innerHeight-24)window.scrollBy({top:rect.bottom-(window.innerHeight-24),behavior:'instant'});
            }
          }
        });
      }
    }
    try{
      const stream=batch.length?((input,options)=>workspace.imageChat(input,options,batch)):chatService.stream.bind(chatService);
      const planning=!batch.length&&window.XueyaPlatform?.available?await window.XueyaStudyChat?.handle({question:clean,history:request.history,sessionId:state.sessionId,operationId:userMessage.id},{signal:controller.signal,onReference(reference){ai.artifacts={studyPlanning:reference};persist();}}):null;
      const quiz=!planning&&!batch.length&&window.XueyaPlatform?.available?await window.XueyaStudyQuiz?.tryChat({question:clean,sessionId:state.sessionId,operationId:userMessage.id},{signal:controller.signal,onReference(reference){ai.artifacts={quiz:reference};persist();}}):null;
      const result=planning||quiz||await stream(request,{workflow:true,signal:controller.signal,onUpdate(update){
        if(!update||typeof update!=='object')return;
        if(typeof window.XueyaChat.applyStreamUpdate==='function')window.XueyaChat.applyStreamUpdate(ai,update);
        else{if(typeof update.answer==='string')ai.text=update.answer;if(typeof update.draft==='boolean')ai.draft=update.draft;if(update.progress)ai.progress=update.progress;if(typeof update.reasoning==='string')ai.reasoning=update.reasoning;}
        if(update.agent){ai.agent=update.agent;ai.toolCalls=window.XueyaMCPTrace.collect(ai.toolCalls,update.agent);}
        if(update.toolCalls)ai.toolCalls=update.toolCalls;
        if(update.runId)ai.runId=update.runId;
        if(update.agent||update.toolCalls)persist();
        if(ai.text&&!thinkingDuration){
          thinkingDuration=Math.max(1,Math.round((Date.now()-thinkStart)/1000));
          ai.thinkingSeconds=thinkingDuration;
        }
        paintAi();
      }});
      controller.signal.throwIfAborted();
      if(result.transcript)userMessage.transcript=result.transcript;
      const finalAnswer=typeof result.answer==='string'?result.answer:'';
      const suggested=Array.isArray(result.suggestedQuestions)?result.suggestedQuestions.filter(item=>typeof item==='string'&&item.trim()).slice(0,3):[];
      Object.assign(ai,{reasoning:result.reasoning||'',sources:result.sources,engine:result.engine,failed:result.answerStatus==='unavailable',...(result.answerStatus?{answerStatus:result.answerStatus}:{}),...(result.reason?{reason:result.reason}:{}),...(result.verification?{verification:result.verification}:{}),...(result.fallback?{fallback:result.fallback}:{}),...(result.timings?{timings:result.timings}:{}),...(result.agent?{agent:result.agent}:{}),...(result.workflow?{workflow:result.workflow}:{}),...(result.artifacts?{artifacts:result.artifacts}:{})});
      ai.draft=false;
      if(suggested.length)ai.suggestedQuestions=suggested;
      if(result.agent)ai.toolCalls=window.XueyaMCPTrace.collect(ai.toolCalls,result.agent);
      if(result.toolCalls)ai.toolCalls=result.toolCalls;
      if(result.runId)ai.runId=result.runId;
      if(!ai.thinkingSeconds&&!Number.isFinite(ai.timings?.totalMs))ai.thinkingSeconds=Math.max(1,Math.round((Date.now()-thinkStart)/1000));
      $('#engineStatus').textContent=result.answerStatus==='unavailable'?'回答未完成':result.engine==='应用信息'?'应用信息':result.online?'在线':result.workflow?'本地模式':'本地检索模式';
      $('#engineStatus').classList.toggle('online',result.online);
      if(!suggested.length&&result.online&&!result.artifacts?.studyPlanning&&!result.artifacts?.quiz){
        const suggestionsPromise=window.XueyaChat.requestSuggestions?.({courseId:state.courseId,question:clean,answer:finalAnswer,history:request.history});
        suggestionsPromise?.then(questions=>{
          if(!Array.isArray(questions)||!questions.length)return;
          ai.suggestedQuestions=questions;
          if(state.pending)return;
          persist();
          if(state.view==='ask'&&!$('#spacePage').hidden)render();
        });
      }
      paintAi();
      // Always replay the verified final answer from the beginning unless the
      // same prose was already painted progressively by streamed content
      // events (general/联网 answers). Re-typing an already typed answer would
      // visibly duplicate it.
      const alreadyTyped=result.streamed===true&&typeof ai.text==='string'&&ai.text.trim()!==''&&
        (ai.text===finalAnswer||finalAnswer.startsWith(ai.text));
      typing=true;
      if(typewriter&&!ai.failed&&!ai.cancelled&&!alreadyTyped){
        ai.text='';
        paintAi();
        await typewriter.start(finalAnswer,partial=>{ai.text=partial;paintAi();},{signal:controller.signal});
      }else ai.text=finalAnswer;
      typing=false;
      ai.text=finalAnswer;
      paintAi();
    }catch(error){
      const cancelled=controller.signal.aborted||error.name==='AbortError';
      Object.assign(ai,{text:cancelled?'已停止生成。你可以修改问题或重新发送。':({IMAGE_MODEL_NOT_CONFIGURED:'图片服务未配置，请在更多中的服务设置查看。',ASR_NOT_CONFIGURED:'语音识别服务未配置，请在更多中的服务设置查看。',AI_UNAVAILABLE:'服务暂不可用，请在更多中的服务设置查看。'}[error.code]||'这次回答未能完成，请检查服务设置后重试。'),reasoning:'',sources:[],engine:cancelled?'已停止':'回答未完成',cancelled,failed:!cancelled});
      if(!state.draft)state.draft=clean;
    }finally{
      if(scrollRafId){cancelAnimationFrame(scrollRafId);scrollRafId=null;}
      hideScrollBottomButton();
      const t=$('#chatThread');
      if(t){
        t.removeEventListener('scroll',updateScrollState);
        t.removeEventListener('wheel',onWheel);
        t.removeEventListener('touchmove',onTouch);
      }
      if(activeChat===controller)activeChat=undefined;
      if(ai.reasoning)delete ai.progress;
      delete ai.draft;delete ai.organizing;
      if(thinkingDuration&&!ai.thinkingSeconds)ai.thinkingSeconds=thinkingDuration;
      state.pending=false;persist();
      if(queuedAsk){const next=queuedAsk;queuedAsk=null;if(state.view==='ask'&&!$('#spacePage').hidden)setTimeout(()=>{if(!state.pending)ask(next);},80);else{state.draft=next;persist();toast('排队的问题已保留在输入框');}}
      if(state.view==='ask'&&!$('#spacePage').hidden){
        render();
        if(!userScrolledUp){
          const currThread=$('#chatThread');
          if(currThread)currThread.scrollTop=currThread.scrollHeight;
        }
      }else toast(ai.cancelled?'已停止生成。':ai.failed?'回答未完成，请在资料问答中重试。':'回答已准备好，可在资料问答中查看。');
    }
  }

  function upload(files){return libraryUI&&state.view==='knowledge'&&!workspace.versionUploadPending?libraryUI.uploadFiles(files):workspace.upload(files);}
  function searchResults(query){const q=query.trim().toLowerCase();const items=Object.entries(titles).map(([view,title])=>({title,type:'页面',view}));state.documents.forEach(d=>items.push({title:d.name,type:'资料',document:d.id}));
    coursesUI?.getAllCourses?.().forEach(course=>items.push({title:course.title,type:'课程',view:'courses',query:course.title}));state.messages.forEach(m=>{if(m.role==='ai'&&m.text)items.push({title:(m.title||m.text).slice(0,40),type:'回答',view:'ask',query:m.title||''});});const found=items.filter(item=>!q||item.title.toLowerCase().includes(q)).slice(0,12);$('#searchResults').innerHTML=found.length?found.map(item=>`<button type="button" class="search-result" ${item.document?`data-search-document="${e(item.document)}"`:`data-search-view="${item.view}"`} data-query="${e(item.query||'')}">${icon(item.type==='资料'?'file':item.type==='卡片'?'spark':'arrow')} ${e(item.title)}<span>${item.type}</span></button>`).join(''):'<div class="empty-state"><p>没有找到结果。试试文件名、知识点或页面名称。</p></div>';icons();}
  function showDocument(id){const doc=state.documents.find(d=>d.id===id);if(!doc)return;const source=doc.chunks?.[0]||viewLearning.sources.find(s=>s.documentId===id);openSource(source||{id:doc.id,documentId:doc.id,title:doc.name,location:doc.status,quote:'',sample:false});}
  agentRuns=window.XueyaAgentRuns?.create({state,persist,render,toast});
  function mount(){
    window.XueyaEntering?.hide();
    agentRuns?.mount();
    workspace.mount();practiceUI?.initialize?.();
    try{route();}finally{window.XueyaFeedback?.finishBoot?.();}
    window.addEventListener('hashchange',route);
    window.XueyaStudyCompanion?.mount({ask:askCompanion,getCourseId:()=>state.courseId,getBusy:()=>state.pending,openSource,navigate:hash=>{if(location.hash===hash)window.dispatchEvent(new HashChangeEvent('hashchange'));else location.hash=hash;}});
    if(location.protocol==='file:')$('#engineStatus').textContent='本地模式';
    else fetch('/api/health',{signal:AbortSignal.timeout(5000)}).then(r=>r.json()).then(p=>{$('#engineStatus').textContent=p.engine==='xiaomi-mimo'?'已就绪':'本地模式';
      if(p.uiBuild&&window.XUEYA_UI_BUILD&&p.uiBuild!==window.XUEYA_UI_BUILD){try{const key='xueya-ui-build-reload';if(sessionStorage.getItem(key)!==p.uiBuild){sessionStorage.setItem(key,p.uiBuild);location.reload();}}catch{}}}).catch(()=>{$('#engineStatus').textContent='本地模式';});
    $('#spaceContent').addEventListener('submit',event=>{event.preventDefault();if(workspace.handleSubmit(event))return;if(event.target.id==='chatForm')ask($('#chatInput').value);});
    $('#spaceContent').addEventListener('input',event=>{if(workspace.handleInput(event))return;if(event.target.id==='chatInput')state.draft=event.target.value;if(event.target.id==='librarySearch'){state.libraryQuery=event.target.value;$('#documentList').innerHTML=documentRows(state.libraryQuery);icons();}if(event.target.id==='cardSearch'){state.cardQuery=event.target.value;$('#cardList').innerHTML=cardRows(state.cardQuery);icons();}});
    $('#spaceContent').addEventListener('keydown',event=>{if(event.target.id==='chatInput'&&event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();event.target.form.requestSubmit();}});
    $('#spaceContent').addEventListener('change',event=>{if(workspace.handleChange(event))return;if(event.target.id==='fileInput')upload([...event.target.files]);});
    $('#spaceContent').addEventListener('dragover',event=>{if(event.target.closest('#uploadZone')){event.preventDefault();$('#uploadZone').classList.add('drag-over');}});
    $('#spaceContent').addEventListener('dragleave',event=>{if(event.target.closest('#uploadZone'))$('#uploadZone').classList.remove('drag-over');});
    $('#spaceContent').addEventListener('drop',event=>{if(event.target.closest('#uploadZone')){event.preventDefault();$('#uploadZone').classList.remove('drag-over');upload([...event.dataTransfer.files]);}});
    document.addEventListener('click',event=>{const b=event.target.closest('button, summary[data-toggle-archived]');if(!b)return;if(b.matches('summary'))event.preventDefault();if(workspace.handleClick(b))return;const d=b.dataset;
      if('closeDialog'in d)b.closest('dialog').close();if(d.citation)openSource(sourceById(d.citation));if(d.document)showDocument(d.document);if('upload'in d)$('#fileInput').click();if(d.prompt)ask(d.prompt);
      if('stopChat'in d)activeChat?.abort();
      if(d.mode){state.mode=d.mode;render();$('#chatInput').focus();}


      if(d.searchView){state.cardQuery=d.query||'';$('#searchDialog').close();if(location.hash===`#space/${d.searchView}`)render();else location.hash=`space/${d.searchView}`;}if(d.searchDocument){$('#searchDialog').close();showDocument(d.searchDocument);}
    });
    $$('dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}}));
    function openSearch(){if($('#searchDialog').open)return;searchResults('');$('#searchInput').value='';$('#searchDialog').showModal();$('#searchInput').focus();}$('#searchTrigger').addEventListener('click',openSearch);$('#searchInput').addEventListener('input',event=>searchResults(event.target.value));
    document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();openSearch();}});
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount,{once:true});else mount();
})();
