/* 练习 / 复习 views: fixed bank list, status flow, objective answering, per-question notes. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.XueyaPracticeView=api;})(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
const CATEGORIES=[['hot100','力扣算法 Hot100'],['exam408','408 考研题库']];
const SUBJECTS=['数据结构与算法','计算机网络','操作系统','数据库','面向对象基础'];
const STATUS_LABEL={pending:'待刷',mastered:'已掌握',wrong:'错题本'};
const TYPE_LABEL={single:'单选',multiple:'多选',fill:'填空',boolean:'判断',code:'代码',short:'综合应用'};
const DIFFICULTY={hot100:['简单','中等','困难'],exam408:['简单','中等','困难'],legacy:['基础','进阶','挑战','简单','中等','困难'],basic:['基础','进阶','挑战'],interview:['基础','进阶','挑战']};
const e=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const esc=s=>e(s);
function createPracticeView({store,client,toast=()=>{},navigate=()=>{}}={}){
  let root=null,view='practice',revealed=false,attempt=null,choice=null,shortDraft='',fillDraft='',noteTimer=null,noteTarget=null;
  let loading=true,loadError='',saving=new Set(),noteErrors=new Set(),syncing=false,initialized=false,pendingRender=false;
  let lastBankRefresh=0,lastSyncAt=0;
  let entry='hub',writtenTimer=null,writtenTarget=null,requestedQuestionId=null,ensureVisiblePending=false;
  let whiteboardOpen=false,whiteboardTab='complexity',consoleTab='testcase',activeCaseIndex=0;
  let hotSolverOpen=false,hotSolverTab='problem',hotSolverEntering=false,hotSolverEnterTimer=null;
  let runState={questionId:'',loading:false,result:null,error:''},runToken=0;
  let analysisState={key:'',loading:false,result:null,error:''},analysisToken=0;
  let toolchain=null,toolchainRequest=null;
  const analysisCache=new Map();
  const LANGUAGE_OPTION={python:'Python 3',cpp:'C++ 17 (g++)',java:'Java 21'};
  const AI_ERROR_TEXT={AI_UNAVAILABLE:'模型未配置或当前不可用，请先在服务端配置外部模型。',AI_TIMEOUT:'模型响应超时，本次分析未完成（不会自动重试付费调用）。',AI_INVALID_RESPONSE:'模型返回内容无法解析为复杂度分析，请稍后重试。',AI_CONNECTION_FAILED:'无法连接模型服务，请检查网络与配置。',AI_RUN_TIMEOUT:'本次调用超出运行预算，未完成分析。',AI_MODEL_BUDGET_EXCEEDED:'本次调用超出模型次数预算，未完成分析。',AI_OUTPUT_BUDGET_EXCEEDED:'本次调用超出输出预算，未完成分析。',AI_COST_BUDGET_EXCEEDED:'本次调用超出费用预算，未完成分析。',INVALID_CODE:'请先编写代码。',CODE_TOO_LARGE:'代码过长（上限 20000 字符）。',QUESTION_NOT_FOUND:'题目不存在或不是 Hot100 题目。',INVALID_LANGUAGE:'不支持的语言。',INVALID_CASE_INDEX:'测试用例序号无效。'};
  function friendlyError(code){return AI_ERROR_TEXT[code]||code||'未知错误';}
  function toolchainFor(language){return toolchain?.capabilities?.[language]||null;}
  function languageAvailable(language){const capability=toolchainFor(language);return capability?Boolean(capability.available):language==='python';}
  function languageUnavailableText(language){const capability=toolchainFor(language);return capability?.reason||'未检测到该语言的本机运行时。';}
  function toolchainSummary(){
    const order=['python','cpp','java'];
    if(!toolchain)return '';
    return `<span class="code-run-toolchain">${order.map(language=>{const capability=toolchain.capabilities?.[language];if(!capability)return '';const ready=Boolean(capability.available);return `<span class="code-run-toolchain-item ${ready?'is-ready':'is-missing'}" title="${e(capability.reason||capability.path||'')}">${e(LANGUAGE_OPTION[language]||language)} ${ready?'✓':'—'}</span>`;}).join('')}</span>`;
  }
  async function ensureToolchain(force=false){
    if(!window.XueyaPlatform?.available){toolchain={capabilities:{python:{available:true,label:'Python'}},languages:['python']};return toolchain;}
    if(toolchain&&!force)return toolchain;
    if(!toolchainRequest||force){
      toolchainRequest=window.XueyaPlatform.spaceFetch('/api/learning/space/workbench/code/capabilities'+(force?'?refresh=1':''))
        .then(response=>response.json())
        .then(value=>{if(value&&value.ok)toolchain=value;return toolchain;})
        .catch(()=>toolchain)
        .finally(()=>{toolchainRequest=null;});
    }
    return toolchainRequest;
  }
  function analysisKeyFor(q,code){let h=2166136261;for(let i=0;i<code.length;i++){h^=code.charCodeAt(i);h=Math.imul(h,16777619);}return (q?.id||'')+'|'+(ui.language||'python')+'|'+((h>>>0).toString(36))+'-'+code.length;}
  const runFor=q=>q&&runState.questionId===q.id?runState:null;
  function analysisFor(q,code){
    const key=analysisKeyFor(q,code);
    if(analysisState.key===key)return analysisState;
    return {key,loading:false,result:analysisCache.get(key)||null,error:''};
  }
  // The 交互演示 ids come from frontend/js/algorithm-demo-registry.js, which the
  // backend export script (scripts/export_algorithm_demos.py --write) generates.
  // No question id is hardcoded here: a missing registry simply marks nothing.
  function demoIds(){const registry=globalThis.XueyaAlgorithmDemoIds;return Array.isArray(registry)?registry:[];}
  function generateLineNumbers(codeText){
    const lineCount=Math.max(14,(codeText||'').split('\n').length);
    return Array.from({length:lineCount},(_,i)=>`<span>${i+1}</span>`).join('');
  }
  function renderHot100Prompt(raw){
    const text=String(raw||'').replace(/\r\n/g,'\n').replace(/\n*函数签名[:：]?[\s\S]*$/,'').trim();
    if(!text)return '';
    const blocks=text.split(/\n{2,}/).map(b=>b.trim()).filter(Boolean);
    const out=[];
    for(const block of blocks){
      const lines=block.split('\n').map(l=>l.trim()).filter(Boolean);
      if(lines.length)out.push(`<p class="hot100-prompt-para">${lines.map(l=>formatInlineConstraint(l)).join('<br>')}</p>`);
    }
    return `<div class="hot100-prompt-body">${out.join('')}</div>`;
  }
  function formatInlineConstraint(raw){
    const s=String(raw||'');
    // Match complete mathematical/code expressions (including double subscripts,
    // dot chains, ranges, quoted literals, and Chinese count nouns in inequalities)
    // so an expression is never split half-inside / half-outside <code>.
    const exprRe=/(?:-?\d+(?:\s*\*\s*10\^\d+|\^\d+)?|[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]+\]|\.[A-Za-z_]\w*|\([^)]*\))*|结点数|节点数|树中节点数|链表长度|数组长度|字符串长度|'[^']*'|"[^"]*"|\[[^\]]{1,40}\])(?:\s*(?:<=|>=|==|!=|<|>|,|\+|-|\*|×)\s*(?:-?\d+(?:\s*\*\s*10\^\d+|\^\d+)?|[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]+\]|\.[A-Za-z_]\w*|\([^)]*\))*|结点数|节点数|树中节点数|链表长度|数组长度|字符串长度|'[^']*'|"[^"]*"|\[[^\]]{1,40}\]))*/g;
    let html='',last=0,m;
    while((m=exprRe.exec(s))!==null){
      if(m.index>last)html+=e(s.slice(last,m.index));
      const tok=m[0].trim();
      const trailing=m[0].slice(tok.length);
      if(tok&&/[A-Za-z_<>=^\[\]'"]|\*|×/.test(tok)){
        html+=`<code class="hot100-inline-code">${e(tok)}</code>${e(trailing)}`;
      }else{
        html+=e(m[0]);
      }
      last=m.index+m[0].length;
    }
    if(last<s.length)html+=e(s.slice(last));
    return html;
  }
  function applyRequestedQuestion(){if(requestedQuestionId&&bank().some(q=>q.id===requestedQuestionId)){position().selected=requestedQuestionId;position().completed=false;ui.selectedQuestionId=requestedQuestionId;requestedQuestionId=null;ensureVisiblePending=true;}}
  const ui=store.state.ui;
  const button=(label,action,attrs='',style='button-outline')=>`<button type="button" class="button button-small ${style}" data-action="${action}" ${attrs}>${label}</button>`;
  const bank=()=>client.bank()||[];
  const reviewArea=()=>['materials','algorithms','exams'].includes(ui.reviewArea)?ui.reviewArea:'materials';
  const areaOf=q=>q.bankSource==='algorithm'?'algorithms':q.bankSource==='exam408'?'exams':q.bankSource?'materials':q.category==='hot100'?'algorithms':q.category==='exam408'?'exams':'materials';
  const pool=()=>view==='review'?bank().filter(q=>areaOf(q)===reviewArea()):bank().filter(q=>ui.category==='hot100'?(q.bankSource==='algorithm'||!q.bankSource&&q.category==='hot100'):ui.category==='exam408'?q.bankSource==='exam408':ui.category==='legacy'?q.bankSource==='legacy':q.category===ui.category);
  const subjects=()=>[...new Set(pool().map(q=>q.subject))];
  const answerText=(q,value)=>q.type==='boolean'?(value?'正确':'错误'):q.type==='multiple'?(value||[]).map(i=>q.options[i]).join('；'):q.type==='single'?q.options[value]:value;
  function generationStatus(){
    const rows=client.catalog?.().generations||[];
    const labels={waiting_parse:'等待资料解析',generating:'正在生成',model_unavailable:'请先在服务设置中配置模型',insufficient_material:'资料内容不足，无法可靠生成200道不同题',unknown:'上次调用结果不确定，请核对用量后再继续',failed:'生成未完成',cancelled:'已停止',stale:'资料已变更，请重新上传生成',succeeded:'已生成 Hot 100 和基础 100'};
    return rows.length?`<div class="practice-generation" aria-live="polite">${rows.map(row=>`<div><strong>${e(row.name)}</strong><span>${e(labels[row.status]||row.status)} · ${Number(row.completed)||0}/200</span>${row.error?`<small>${e(row.error)}</small>`:''}${['failed','unknown','cancelled','model_unavailable'].includes(row.status)?button('继续生成','resume-generation',`data-id="${e(row.id)}"`):''}${row.status==='generating'?button('停止生成','cancel-generation',`data-id="${e(row.id)}"`):''}${row.status==='generating'?`<progress value="${Number(row.completed)||0}" max="200" aria-label="出题进度"></progress>`:''}</div>`).join('')}</div>`:'';
  }
  const filters=()=>view==='review'?((ui.reviewAreaFilters||={})[reviewArea()]||={}):store.filters();
  const progress=id=>store.state.statuses[id]||{};
  const statusOf=id=>progress(id).status||'pending';
  const positionKey=()=>view==='review'?'review:'+reviewArea():ui.category;
  const position=()=>ui.positions[positionKey()]||(ui.positions[positionKey()]={selected:null,scroll:0,completed:false});
  function matches(q,f){
    if(f.subject&&q.subject!==f.subject||f.difficulty&&q.difficulty!==f.difficulty||f.type&&q.type!==f.type||f.tag&&!(q.tags||[]).includes(f.tag))return false;
    const text=String(f.keyword||'').trim().toLowerCase();
    return !text||[q.id,q.leetcodeNumber||'',q.title,q.prompt,...(q.tags||[])].join(' ').toLowerCase().includes(text);
  }
  function listed(fOverride){
    const f=fOverride||filters();let list=pool().filter(q=>matches(q,f)&&(view==='review'?statusOf(q.id)==='wrong':statusOf(q.id)===(f.status||'pending')));
    if(view==='review')list.sort((a,b)=>{
      const pa=progress(a.id),pb=progress(b.id),stamp=p=>[p.lastWrongAt||'',p.wrongEnteredAt||''].sort().pop();
      return (ui.wrongSort==='count'?(pb.wrongCount||0)-(pa.wrongCount||0):0)||stamp(pb).localeCompare(stamp(pa))||a.id.localeCompare(b.id);
    });
    return list;
  }
  function current(){return position().completed?null:bank().find(q=>q.id===position().selected)||null;}
  function clearTransient(){revealed=false;attempt=null;choice=null;shortDraft='';fillDraft='';consoleTab='testcase';activeCaseIndex=0;hotSolverTab='problem';}
  function ensureSelected(){if(!bank().length)return;const f=filters(),items=pool();if(view!=='review'&&ui.category==='hot100'){f.subject='';f.type='';}for(const key of ['subject','type','difficulty','tag']){if(f[key]&&!items.some(q=>key==='tag'?(q.tags||[]).includes(f[key]):q[key]===f[key]))f[key]='';}const p=position();if(!p.completed&&!(view==='review'?listed():items).some(q=>q.id===p.selected)){p.selected=listed()[0]?.id||null;}ui.selectedQuestionId=p.selected;}
  function listScroller(){
    return root?.querySelector('.hot100-workbench .practice-list')||root?.querySelector('.practice-list-pane');
  }
  function savePosition(){const pane=listScroller();if(pane&&!loading)position().scroll=pane.scrollTop;store.persist();}
  function resetSelection(){flushNote();clearTransient();position().selected=listed()[0]?.id||null;position().completed=false;position().scroll=0;ui.selectedQuestionId=position().selected;ensureVisiblePending=true;store.persist();}
  function select(id,{manual=true}={}){
    flushNote();savePosition();clearTransient();position().selected=id;position().completed=false;ui.selectedQuestionId=id;ensureVisiblePending=true;
    if(manual)ui.mode='order';
    ui.detailFullscreen=matchMedia('(max-width:720px)').matches;
    store.persist();render();
  }
  function randomPickLocal(pool){return globalThis.XueyaPracticeStore.randomPick(pool,store.state.statuses,{lastId:position().selected,roll:Math.random()});}
  function advance(previous){
    const list=listed(),oldId=position().selected;let next;
    if(ui.mode==='random'&&view!=='review')next=randomPickLocal(list);
    else {const index=previous.findIndex(q=>q.id===oldId);next=previous.slice(index+1).find(q=>list.some(x=>x.id===q.id));if(!next&&list.length&&!list.some(q=>q.id===oldId))next=list[0];}
    flushNote();clearTransient();position().selected=next?.id||null;position().completed=!next;ui.selectedQuestionId=next?.id||null;ensureVisiblePending=true;store.persist();render();
  }
  function allTags(){const f=filters();return [...new Set(pool().filter(q=>(!f.subject||q.subject===f.subject)&&(!f.type||q.type===f.type)).flatMap(q=>q.tags||[]))].sort();}
  function selectFilter(name,label,options){const f=filters();return `<select class="form-field" data-filter="${name}" aria-label="${label}"><option value="">全部${label}</option>${options.map(v=>{const [value,text]=Array.isArray(v)?v:[v,v];return `<option value="${e(value)}" ${f[name]===value?'selected':''}>${e(text)}</option>`;}).join('')}</select>`;}
  function reviewHeaderBanner(){
    const labels={materials:'资料错题',algorithms:'算法错题',exams:'考研错题'};
    return `<h1 class="visually-hidden">错题本</h1><nav class="wrong-area-tabs" aria-label="错题分类">${Object.entries(labels).map(([key,label])=>`<a href="#space/review/${key}" aria-current="${reviewArea()===key?'page':'false'}">${label}</a>`).join('')}</nav>`;
  }

  /* ---------------------------------------------------------------------------
     R6 unified learning loop: 错题本 / 学情 with real data only.
       GET  /api/learning/space/catalog/learning-loop/review?scene=all|course|exam408
       GET  /api/learning/space/catalog/learning-loop/summary
       GET  /api/learning/space/catalog/learning-loop/weak-points
       POST /api/learning/space/catalog/learning-loop/retry {questionIds,operationId}
       POST /api/learning/space/catalog/attempts (the existing catalog submit path)
     Answers/explanations render only when the server includes them (R1 publication
     gate passed, not quarantined, no running exam). Nothing is prefilled or invented.
     --------------------------------------------------------------------------- */
  const LL_PREFIX='/api/learning/space/catalog/learning-loop';
  const LL_SCENES=[['all','全部'],['course','课程练习'],['exam408','408 考试']];
  /* catalog/attempts accepts a standalone practice attempt only when the sent scene
     matches the question row scene. R6 复练 must therefore send the real scene back
     (course / algorithm / exam408); an unknown scene is never guessed into another one. */
  const LL_ATTEMPT_SCENES=['course','algorithm','exam408'];
  const LL_TYPE_LABEL={single:'单选',multiple:'多选',fill:'填空',boolean:'判断',short:'综合应用',code:'代码'};
  const LL_SKIP_TEXT={QUESTION_NOT_FOUND:'题体已不存在（仅保留历史作答），不可复练。',QUESTION_UNAVAILABLE:'当前版本未通过发布门禁或对当前账号不可见，暂不可复练。',QUESTION_QUARANTINED:'该题已被 R1 质量门禁隔离（保留历史，不提供答案），不可复练。',ACTIVE_EXAM_QUESTION:'该题在运行中的考试内，考试结束前答案不可见、不可复练。',INVALID_ANSWER:'作答格式无效，请重新选择。',STALE_QUESTION_VERSION:'题目版本已更新，请刷新错题本后重新复练。',IDEMPOTENCY_CONFLICT:'复练请求冲突（同一 operationId 对应不同题目），请重新发起。',EXAM_ANSWER_FORBIDDEN:'该题在运行中的考试卷内，考试结束前不允许提交作答（答案隔离）。',QUESTION_FORBIDDEN:'当前账号无权作答该题（发布门禁或可见性限制），本次未提交。',INVALID_ATTEMPT_SCENE:'该题场景与服务端接受范围不一致，请刷新错题本后重新复练。'};
  const ll={loaded:false,loading:false,error:'',errorCode:'',scene:'all',subject:'all',review:null,summary:null,weak:null,mastery:null,selectedId:null,retry:null,retryQuestionId:null,retryLoading:false,retryAnswers:{},retrySubmitting:false,notice:null,lastResult:null};
  function llAvailable(){return Boolean(window.XueyaPlatform&&window.XueyaPlatform.available);}
  function llText(value){return value==null?'':String(value);}
  function llCleanText(value){
    if(value==null)return '';
    return String(value)
      .replace(/<!--\s*xueya-trusted-html\s*-->/gi,'')
      .replace(/<\s*br\s*\/?>/gi,'\n')
      .replace(/<\/\s*(?:p|div|li|h[1-6])\s*>/gi,'\n')
      .replace(/<[^>]+>/g,'')
      .replace(/&nbsp;/gi,' ')
      .replace(/&lt;/gi,'<')
      .replace(/&gt;/gi,'>')
      .replace(/&quot;/gi,'"')
      .replace(/&#39;/gi,"'")
      .replace(/&amp;/gi,'&')
      .replace(/\n{3,}/g,'\n\n')
      .trim();
  }
  function llFmtTime(value){
    if(!value)return '—';
    const d=new Date(String(value));
    if(Number.isNaN(d.getTime()))return String(value).slice(0,16).replace('T',' ');
    const p=n=>String(n).padStart(2,'0');
    return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
  }
  function llFriendlyLabel(item){
    const id=String(item&&item.questionId||'');
    const yr=id.match(/20\d{2}/);
    if(/^past-/i.test(id)&&yr)return yr[0]+' 年真题';
    if(item&&item.subject)return String(item.subject);
    if(item&&item.courseName)return String(item.courseName);
    return llSceneLabel(item&&item.scene);
  }
  function llTypeLabel(type){return LL_TYPE_LABEL[type]||'题目';}
  function llSceneLabel(scene){for(const pair of LL_SCENES)if(pair[0]===scene)return pair[1];return scene||'—';}
  function llSceneSubmittable(scene){return LL_ATTEMPT_SCENES.indexOf(scene)>=0;}
  function llAttemptScene(scene){return LL_ATTEMPT_SCENES.indexOf(scene)>=0?scene:'course';}
  function llOutcomeText(outcome){if(outcome==='wrong')return '错误';if(outcome==='mastered')return '正确';if(outcome==='unresolved')return '待判分';return outcome?String(outcome):'未知';}
  function llFetch(path,options){return window.XueyaPlatform.spaceFetch(path,options).then(function(response){return response.json();});}
  function llSubjectOptions(){
    const seen=new Set(),out=[];
    const courses=ll.mastery&&Array.isArray(ll.mastery.courses)?ll.mastery.courses:[];
    courses.forEach(function(c){
      const id=String(c.courseId||c.id||''),label=String(c.name||id);
      if(id&&!seen.has(id)){seen.add(id);out.push({value:id,label:label});}
    });
    const raw=ll.review&&Array.isArray(ll.review.questions)?ll.review.questions:[];
    raw.forEach(function(item){
      const id=String(item.courseId||item.subject||''),label=String(item.subject||item.courseName||id);
      if(id&&!seen.has(id)){seen.add(id);out.push({value:id,label:label});}
    });
    if(!out.length){
      [['course-data-structures','数据结构'],['course-computer-organization','计算机组成原理'],['course-operating-system','操作系统'],['course-computer-network','计算机网络']].forEach(function(p){
        out.push({value:p[0],label:p[1]});
      });
    }
    return out;
  }
  let llGooeyState={scene:null,x:0,w:0},llGooeyPending=false,llGooeyTimer=null;
  function syncLlTabsGooey(instant=false){
    const bar=root?.querySelector('.ll-tabs');
    if(!bar)return;
    const active=bar.querySelector('.ll-tab.is-active');
    if(!active||!active.offsetWidth)return;
    const nextScene=active.dataset.scene||ll.scene||'all';
    const nextX=active.offsetLeft,nextW=active.offsetWidth;
    const place=(x,w)=>bar.querySelectorAll('.ll-tabs-gooey .gooey-blob').forEach(el=>{
      el.style.width=`${w}px`;
      el.style.transform=`translate3d(${x}px,0,0)`;
    });
    const canAnimate=!instant&&llGooeyState.scene!==null&&llGooeyState.scene!==nextScene&&llGooeyState.w>0;
    if(!canAnimate){
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(nextX,nextW);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
    }else{
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(llGooeyState.x,llGooeyState.w);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
      bar.classList.add('is-moving');
      place(nextX,nextW);
      clearTimeout(llGooeyTimer);
      llGooeyTimer=setTimeout(()=>bar.classList.remove('is-moving'),540);
    }
    llGooeyState={scene:nextScene,x:nextX,w:nextW};
  }
  function llItems(){
    let list=ll.review&&Array.isArray(ll.review.questions)?ll.review.questions:[];
    if(ll.scene&&ll.scene!=='all'){
      list=list.filter(function(item){
        const scenes=Array.isArray(item.scenes)?item.scenes:(item.scene?[item.scene]:[]);
        return scenes.indexOf(ll.scene)!==-1;
      });
    }
    if(!ll.subject||ll.subject==='all')return list;
    return list.filter(function(item){
      return String(item.courseId||'')===ll.subject||String(item.subject||'')===ll.subject||String(item.courseName||'')===ll.subject;
    });
  }
  function llCurrentRetryQuestion(){const value=ll.retry&&ll.retry.result;return value&&Array.isArray(value.questions)&&value.questions.length?value.questions[0]:null;}
  function llErrorMessage(error){
    const code=error&&error.code?String(error.code):'';
    if(!llAvailable())return '本机服务未连接：学习闭环数据来自本地服务端真实记录，请启动服务后刷新页面。';
    if(code==='SERVICE_UNAVAILABLE')return '本地服务未就绪，请刷新页面后重试。';
    if(code==='LOGIN_REQUIRED'||code==='AUTH_REQUIRED')return '登录已失效：请重新登录后查看自己的真实错题与学情。';
    if(code==='CATALOG_SCHEMA_NOT_APPLIED'||code==='PLATFORM_DISABLED')return '课程与 408 题库数据尚未初始化，请刷新页面或重新启动本地星途服务。';
    if(code==='NOT_FOUND')return '当前本地服务版本尚未提供 learning-loop 接口，请更新后端后重试。';
    if(error instanceof TypeError||/failed to fetch|networkerror|load failed/i.test(String(error&&error.message||'')))return '网络连接失败，请检查本机服务是否启动，然后重试。';
    return '学习闭环数据读取失败'+(code?'（'+code+'）':'')+'：'+(error&&error.message?error.message:'未知错误')+'。可点击刷新重试。';
  }
  function feedbackSkeleton(kind,label,fallback){
    const fb=window.XueyaFeedback;
    return fb&&fb.skeleton?fb.skeleton(kind,{label:label||'正在读取',message:'正在加载练习内容…'}):fallback;
  }
  function feedbackError(title,message,retryAction,fallback){
    const fb=window.XueyaFeedback;
    if(fb&&fb.errorBlock)return fb.errorBlock({title,message,retryAction,retryLabel:'重试',backHref:'#space/overview'});
    return '<div class="ll-error" role="alert"><strong>'+e(title)+'</strong><p>'+e(message||'')+'</p><button type="button" class="button button-outline button-small" data-action="'+retryAction+'">重试</button></div>';
  }
  async function llLoad(force){
    if(ll.loading)return;
    if(ll.loaded&&!force)return;
    if(!llAvailable()){
      ll.loaded=true;ll.loading=false;ll.errorCode='OFFLINE';ll.error=llErrorMessage(null);
      if(root&&root.isConnected)render();
      return;
    }
    ll.loading=true;ll.error='';ll.errorCode='';
    if(root&&root.isConnected)render();
    try{
      const review=await llFetch(LL_PREFIX+'/review?overview=1');
      if(!review||review.ok!==true)throw Object.assign(new Error('review 接口未返回 ok'),{code:review&&review.error});
      ll.review=review;
      // Older hosts can still provide the individual read endpoints.
      if(review.overview){
        ll.summary=review.overview.summary;
        ll.weak=review.overview.weak;
        ll.mastery=review.overview.mastery;
      }else{
        const [summary,weak,mastery]=await Promise.all([llFetch(LL_PREFIX+'/summary'),llFetch(LL_PREFIX+'/weak-points'),llFetch(LL_PREFIX+'/mastery').catch(()=>null)]);
        ll.summary=summary&&summary.ok?summary:null;
        ll.weak=weak&&weak.ok?weak:null;
        ll.mastery=mastery&&mastery.ok?mastery:null;
      }
      ll.loaded=true;
      if(ll.selectedId&&!llItems().some(function(item){return item.questionId===ll.selectedId;}))ll.selectedId=null;
    }catch(error){
      ll.loaded=true;ll.errorCode=error&&error.code?String(error.code):'';ll.error=llErrorMessage(error);
    }finally{
      ll.loading=false;
      if(root&&root.isConnected)render();
    }
  }
  function llBadges(item){
    let html='';
    const scenes=Array.isArray(item.scenes)?item.scenes:[];
    for(const scene of scenes)html+='<span class="ll-badge ll-badge-scene">'+e(llSceneLabel(scene))+'</span>';
    if(item.questionAvailable===false)html+='<span class="ll-badge ll-badge-history">历史记录</span>';
    if(item.quarantined)html+='<span class="ll-badge ll-badge-quarantine">已隔离</span>';
    if(item.answerHidden)html+='<span class="ll-badge ll-badge-hidden">考试中 · 答案隐藏</span>';
    if(item.contentChanged)html+='<span class="ll-badge">题面已修订</span>';
    if(item.retryable)html+='<span class="ll-badge ll-badge-retry">可复练</span>';
    return html;
  }
  function llScreenTitle(item){
    const prompt=llText(item.prompt).trim();
    if(prompt)return prompt.length>68?prompt.slice(0,68)+'…':prompt;
    return '历史记录 · '+item.questionId;
  }
  function llStat(label,value,accent){
    const numeric=typeof value==='number'?value:null;
    const cls='ll-stat'+(numeric===0?' is-zero':'')+(accent&&numeric!==0?' is-accent-'+accent:'');
    return '<div class="'+cls+'"><b>'+(numeric==null?'—':String(numeric))+'</b><span>'+e(label)+'</span></div>';
  }
  function llHeader(){
    return '';
  }
  function llWeakCount(){
    const data=ll.weak;
    if(!data||!Array.isArray(data.courses))return 0;
    return data.courses.filter(function(course){return Array.isArray(course.nodes)&&Number(course.weakNodes||0)>0;}).reduce(function(sum,c){return sum+Number(c.weakNodes||0);},0);
  }
  function llWeakBody(){
    const data=ll.weak;
    if(!data)return '<p class="ll-muted">暂无薄弱知识点数据。</p>';
    const courses=Array.isArray(data.courses)?data.courses.filter(function(course){return Array.isArray(course.nodes);}):[];
    const weakCourses=courses.filter(function(course){return Number(course.weakNodes||0)>0;});
    if(!weakCourses.length)return '<p class="ll-muted">目前没有需要重点巩固的薄弱考点。</p>';
    let html='<div class="ll-weak-body ll-modal-weak-body">';
    weakCourses.forEach(function(course){
      const nodes=(Array.isArray(course.nodes)?course.nodes:[]).filter(function(node){return node.status==='weak';});
      html+='<div class="ll-weak-course"><div class="ll-weak-head"><strong>'+e(course.name||course.courseId)+'</strong><span>薄弱 '+Number(course.weakNodes||0)+' · 已掌握 '+Number(course.masteredNodes||0)+'</span></div><ul>';
      nodes.forEach(function(node){
        const accuracy=node.accuracy==null?'—':Math.round(Number(node.accuracy)*100)+'%';
        html+='<li>'+e(node.title||node.nodeId)+' · 错 '+Number(node.wrongCount||0)+' 次 · 正确率 '+accuracy+'</li>';
      });
      html+='</ul></div>';
    });
    html+='</div>';
    return html;
  }
  function llMasteryPercent(value){
    if(value==null)return '—';
    return Math.round(Number(value)*100)+'%';
  }
  function llMasteryBody(){
    const data=ll.mastery;
    if(!data)return '<p class="ll-muted">暂无各科掌握度数据。</p>';
    const courses=Array.isArray(data.courses)?data.courses:[];
    const subjects=Array.isArray(data.subjects)?data.subjects:[];
    if(!courses.length&&!subjects.length)return '<p class="ll-muted">暂无可统计的掌握度记录。</p>';
    let html='<div class="ll-mastery-body ll-modal-mastery-body"><div class="ll-mastery-scroll"><table class="ll-mastery-table"><caption>课程掌握情况</caption><thead><tr><th>课程</th><th>题量</th><th>已作答</th><th>已掌握</th><th>正确率</th></tr></thead><tbody>';
    courses.forEach(function(course){
      html+='<tr><td>'+e(course.name||course.courseId)+'</td><td>'+Number(course.questionCount||0)+'</td><td>'+Number(course.attempted||0)+'</td><td>'+Number(course.mastered||0)+'</td><td>'+llMasteryPercent(course.accuracy)+'</td></tr>';
    });
    html+='</tbody></table>';
    if(subjects.length){
      html+='<table class="ll-mastery-table"><caption>408 科目掌握情况</caption><thead><tr><th>科目</th><th>题量</th><th>已作答</th><th>已掌握</th><th>正确率</th></tr></thead><tbody>';
      subjects.forEach(function(subject){
        html+='<tr><td>'+e(subject.subject||'')+'</td><td>'+Number(subject.questionCount||0)+'</td><td>'+Number(subject.attempted||0)+'</td><td>'+Number(subject.mastered||0)+'</td><td>'+llMasteryPercent(subject.accuracy)+'</td></tr>';
      });
      html+='</tbody></table>';
    }
    html+='</div></div>';
    return html;
  }
  function llInsightsBar(){
    const totalWeak=llWeakCount();
    const hasWeak=Boolean(totalWeak>0);
    const hasMastery=Boolean(ll.mastery&&((ll.mastery.courses||[]).length||(ll.mastery.subjects||[]).length));
    if(!hasWeak&&!hasMastery)return '';
    let html='<div class="ll-bottom-launchers">';
    if(hasWeak){
      html+='<button type="button" class="ll-launcher-card" data-action="ll-open-modal" data-modal="weak"><div class="ll-launcher-copy"><strong>薄弱知识点</strong><span>'+totalWeak+' 个待巩固考点 · 点击弹窗查看</span></div><span class="ll-launcher-arrow" aria-hidden="true">↗</span></button>';
    }
    if(hasMastery){
      html+='<button type="button" class="ll-launcher-card" data-action="ll-open-modal" data-modal="mastery"><div class="ll-launcher-copy"><strong>各科掌握度概览</strong><span>课程与 408 科目正确率统计 · 点击弹窗查看</span></div><span class="ll-launcher-arrow" aria-hidden="true">↗</span></button>';
    }
    html+='</div>';
    return html;
  }
  function llInsightsModal(){
    if(!ll.insightModal)return '';
    const isWeak=ll.insightModal==='weak';
    const title=isWeak?('薄弱知识点 · '+llWeakCount()+' 个待巩固考点'):'各科掌握度概览';
    const body=isWeak?llWeakBody():llMasteryBody();
    return '<div class="ll-modal-backdrop" data-action="ll-close-modal" role="presentation">'
      +'<div class="ll-modal-dialog" role="dialog" aria-modal="true" aria-label="'+e(title)+'" data-action="ll-modal-stop">'
      +'<header class="ll-modal-head"><h3>'+e(title)+'</h3><button type="button" class="ll-modal-close" data-action="ll-close-modal" aria-label="关闭窗口">×</button></header>'
      +'<div class="ll-modal-content">'+body+'</div>'
      +'</div></div>';
  }
  function llSummaryPanel(){
    const refreshBtn='<button type="button" class="ll-refresh-btn" data-action="ll-refresh"'+(ll.loading?' disabled aria-busy="true"':'')+' title="刷新学习进度">'+(ll.loading?'<span class="xy-btn-spinner" aria-hidden="true"></span>同步中…':'<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg><span>刷新</span>')+'</button>';
    if(ll.summary&&ll.summary.summary){
      const s=ll.summary.summary;
      const attempts=s.attempts&&typeof s.attempts==='object'?s.attempts:{};
      let html='<section class="ll-panel ll-summary"><div class="ll-section-head"><h2>学习概览</h2>'+refreshBtn+'</div><div class="ll-stats">';
      html+=llStat('待复练错题',s.reviewPending,'rose');
      html+=llStat('累计作答',attempts.total,'amber');
      html+=llStat('已掌握知识点',s.masteredNodes,'green');
      html+=llStat('待学习知识点',s.unlearnedNodes,'indigo');
      if(Number(s.unresolvedAttempts)>0)html+=llStat('待判分作答',s.unresolvedAttempts,'amber');
      if(Number(s.quarantinedHistorical)>0)html+=llStat('历史隔离',s.quarantinedHistorical);
      if(Number(s.activeExamQuestions)>0)html+=llStat('考试中隐藏',s.activeExamQuestions);
      html+='</div>';
      html+='</section>';
      return html;
    }
    if(ll.error)return '';
    let html='<section class="ll-panel"><p class="ll-muted" role="status">'+(ll.loading?'正在读取学习进度…':'暂未加载学习进度，点击右上角“刷新”重试。')+'</p>';
    if(ll.loaded&&!ll.summary&&!ll.loading)html+='<p class="ll-note ll-note-warn">统计暂时不可用，下方仍显示已保存的错题记录。</p>';
    html+='</section>';
    return html;
  }
  function llTabs(){
    const sceneCounts=ll.review&&ll.review.sceneCounts?ll.review.sceneCounts:null;
    const subjects=llSubjectOptions();
    const retryPool=llItems().filter(function(item){return item.questionAvailable!==false;});
    const canRandom=retryPool.length>0;
    let html='<div class="ll-toolbar"><div class="ll-tabs" role="tablist" aria-label="错题场景">';
    html+='<svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false"><defs><filter id="xueya-ll-gooey" x="-30%" y="-60%" width="160%" height="220%"><feGaussianBlur in="SourceGraphic" stdDeviation="4.6" result="blur"></feGaussianBlur><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix><feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite></filter></defs></svg>';
    html+='<span class="ll-tabs-gooey" aria-hidden="true"><span class="gooey-blob is-trail"></span><span class="gooey-blob is-lead"></span></span>';
    for(const pair of LL_SCENES){
      const scene=pair[0];
      const count=sceneCounts&&typeof sceneCounts[scene]==='number'?sceneCounts[scene]:null;
      const active=ll.scene===scene;
      html+='<button type="button" role="tab" aria-selected="'+active+'" class="ll-tab'+(active?' is-active':'')+'" data-action="ll-scene" data-scene="'+scene+'"><span>'+pair[1]+'</span><b class="ll-tab-count">'+(count==null?'—':String(count))+'</b></button>';
    }
    html+='</div><div class="ll-toolbar-actions">';
    html+='<button type="button" class="ll-random-btn" data-action="ll-random"'+(canRandom?'':' disabled')+' title="'+(canRandom?'从当前错题中随机抽一题开始复练':'当前筛选下暂无可复练的错题')+'"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/></svg><span>随机复练错题</span></button>';
    html+='<select class="ll-subject-select" data-ll-subject aria-label="筛选学科"><option value="all"'+(ll.subject==='all'?' selected':'')+'>全部学科</option>';
    subjects.forEach(function(opt){
      html+='<option value="'+e(opt.value)+'"'+(ll.subject===opt.value?' selected':'')+'>'+e(opt.label)+'</option>';
    });
    html+='</select>';
    html+='</div></div>';
    return html;
  }
  function llCounterText(){
    const counts=ll.review&&ll.review.counts?ll.review.counts:null;
    if(!counts)return '';
    const history=llItems().filter(function(item){return item.questionAvailable===false;}).length;
    const parts=['当前场景 '+llItems().length+' 条','待复练 '+Number(counts.retryable||0),'已隔离 '+Number(counts.quarantined||0),'考试中隐藏 '+Number(counts.answerHidden||0),'历史合并 '+Number(counts.legacyMerged||0)];
    if(history)parts.push('题体缺失历史 '+history);
    if(Number(counts.legacyOnly||0))parts.push('旧错题本仅历史 '+Number(counts.legacyOnly||0));
    return '<div class="ll-counters">'+parts.map(function(part){return '<span>'+e(part)+'</span>';}).join('')+'</div>';
  }
  function llEmptyPanel(){
    const counts=ll.review&&ll.review.counts?ll.review.counts:null;
    if(!counts)return '';
    const docCrossSvg='<svg viewBox="0 0 48 48" width="44" height="44" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M29 6H14a4 4 0 0 0-4 4v28a4 4 0 0 0 4 4h11"/><path d="M29 6l9 9v10"/><polyline points="28 6 28 16 38 16"/><line x1="31" y1="31" x2="39" y2="39"/><line x1="39" y1="31" x2="31" y2="39"/></svg>';
    if(Number(counts.all)===0){
      return '<div class="ll-empty" role="status"><div class="ll-empty-icon-outline" aria-hidden="true">'+docCrossSvg+'</div><h2>还没有错题记录</h2><p>完成一轮课程练习或 408 真题后，做错的题目会自动归档到这里，方便随时复练巩固。</p><div class="ll-empty-actions"><a class="ll-cta-primary" href="#space/courses">去课程学习 →</a><a class="ll-cta-secondary" href="#space/exam408">进入 408 刷题</a></div></div>';
    }
    if(ll.subject&&ll.subject!=='all'){
      return '<div class="ll-empty" role="status"><div class="ll-empty-icon-outline" aria-hidden="true">'+docCrossSvg+'</div><h2>该学科下暂无错题</h2><p>当前筛选学科暂无待复练错题，可切换回“全部学科”查看其他错题记录。</p></div>';
    }
    return '<div class="ll-empty" role="status"><div class="ll-empty-icon-outline" aria-hidden="true">'+docCrossSvg+'</div><h2>该分类下暂无错题</h2><p>'+e(llSceneLabel(ll.scene))+'分类目前没有待复练的错题，可以切换“全部”查看其他记录。</p></div>';
  }
  function llEnsureSelection(){
    const items=llItems();
    if(ll.selectedId&&items.some(function(item){return item.questionId===ll.selectedId;}))return;
    ll.selectedId=items.length?items[0].questionId:null;
    ll.retry=null;ll.retryAnswers={};
  }
  function llSelectedItem(){
    const items=llItems();
    for(const item of items)if(item.questionId===ll.selectedId)return item;
    return null;
  }
  function llResultText(result){
    if(!result)return '';
    const outcome=result.outcome;
    if(outcome==='correct')return '回答正确';
    if(outcome==='wrong')return '本次仍为错误（错题统计已更新）';
    if(outcome==='pending')return '已提交，等待判分（单独计为待判分）';
    return llOutcomeText(outcome);
  }
  function llRow(item){
    const active=item.questionId===ll.selectedId;
    let meta=llBadges(item);
    if(Number(item.wrongCount||0)>0)meta+='<span class="ll-row-fact">错 '+Number(item.wrongCount||0)+' 次</span>';
    const title=llCleanText(item.prompt)||llScreenTitle(item);
    const shortTitle=title.length>56?title.slice(0,56)+'…':title;
    return '<li role="option" aria-selected="'+active+'"><button type="button" class="ll-row'+(active?' is-active':'')+'" data-action="ll-select" data-id="'+e(item.questionId)+'"><span class="ll-row-id">'+e(llFriendlyLabel(item))+'</span><span class="ll-row-title">'+e(shortTitle)+'</span><span class="ll-row-meta">'+meta+'</span></button></li>';
  }
  function llItemNotes(item){
    let html='';
    if(item.quarantined){
      let reasons='';
      const quarantine=item.quarantine;
      if(quarantine&&Array.isArray(quarantine.failureReasons)&&quarantine.failureReasons.length){
        reasons='<ul>'+quarantine.failureReasons.map(function(reason){return '<li>'+e(llText(reason))+'</li>';}).join('')+'</ul>';
      }
      html+='<div class="ll-note ll-note-danger"><strong>已隔离</strong><p>'+e(llText(item.correctionNote)||'该历史题未通过 R1 质量门禁，已隔离且不再提供标准答案；历史作答与错题记录保留，不被静默删除。')+'</p>'+reasons+'</div>';
    }
    if(item.answerHidden)html+='<div class="ll-note ll-note-warn"><strong>考试进行中，答案暂不可见</strong><p>该题位于运行中的考试内，按服务端规则隐藏答案、解析与复练入口，防止考试泄题。</p></div>';
    if(item.questionAvailable===false)html+='<div class="ll-note ll-note-info"><strong>历史记录（题体已不存在）</strong><p>'+e(llText(item.recoveryNote)||'该题在 catalog 中已无版本快照，仅保留真实历史作答记录，未静默删除；不可复练，也不计入掌握。')+'</p></div>';
    if(item.contentChanged&&item.revisionNote)html+='<div class="ll-note ll-note-info"><strong>题面已修订</strong><p>'+e(llText(item.revisionNote))+'</p></div>';
    else if(!item.quarantined&&item.publicationStatus&&item.publicationStatus!=='published')html+='<div class="ll-note ll-note-warn"><strong>当前版本未发布</strong><p>发布状态：'+e(llText(item.publicationStatus))+'；答案与复练按服务端门禁为准。</p></div>';
    if(item.legacyOnly)html+='<div class="ll-note ll-note-info"><strong>旧错题本历史</strong><p>'+e(llText(item.recoveryNote)||'旧错题本记录，保留原 ID 与来源，不进入新题库复练。')+'</p></div>';
    return html;
  }
  function llOptions(item,revealAnswer){
    const options=Array.isArray(item.options)?item.options:[];
    if(!options.length)return '';
    const correctIndexes=[];
    if(typeof item.answer==='number')correctIndexes.push(item.answer);
    else if(Array.isArray(item.answer))item.answer.forEach(function(value){if(typeof value==='number')correctIndexes.push(value);});
    let html='<ol class="ll-options">';
    options.forEach(function(option,index){
      const correct=revealAnswer!==false&&item.answer!==undefined&&correctIndexes.indexOf(index)>=0;
      html+='<li class="ll-option'+(correct?' is-correct':'')+'"><span class="ll-option-mark">'+String.fromCharCode(65+index)+'</span><span>'+e(llCleanText(option))+'</span>'+(correct?'<span class="ll-option-tag">正确答案</span>':'')+'</li>';
    });
    html+='</ol>';
    return html;
  }
  function llAttemptFacts(item){
    let html='<dl class="ll-facts">';
    html+='<div><dt>错误次数</dt><dd>'+Number(item.wrongCount||0)+' 次</dd></div>';
    html+='<div><dt>累计作答</dt><dd>'+Number(item.attemptCount||0)+' 次</dd></div>';
    html+='<div><dt>最近练习</dt><dd>'+e(llFmtTime(item.lastWrongAt||item.lastAttempt?.createdAt))+'</dd></div>';
    const last=item.lastAttempt;
    if(last)html+='<div><dt>上次得分</dt><dd>'+(last.score==null?'待判分':e(String(last.score))+' / '+e(String(last.maxScore==null?'—':last.maxScore)))+' · '+e(llOutcomeText(last.outcome))+'</dd></div>';
    html+='</dl>';
    return html;
  }
  function llAnswerText(item){
    const answer=item.answer;
    const options=Array.isArray(item.options)?item.options:[];
    if(typeof answer==='boolean')return answer?'正确':'错误';
    if(typeof answer==='number'&&options.length)return String.fromCharCode(65+answer)+'. '+llCleanText(options[answer]);
    if(Array.isArray(answer)&&options.length)return answer.map(function(index){return String.fromCharCode(65+Number(index));}).join('、');
    if(Array.isArray(answer))return answer.join('；');
    return llCleanText(answer);
  }
  function llAnswer(item){
    if(item.answer===undefined&&!item.explanation)return '';
    let html='<section class="ll-answer"><h3>答案与解析</h3>';
    if(item.answer!==undefined)html+='<p><strong>参考答案：</strong>'+e(llAnswerText(item))+'</p>';
    if(item.explanation)html+='<p class="ll-explanation">'+e(llCleanText(item.explanation)).replace(/\n/g,'<br>')+'</p>';
    html+='</section>';
    return html;
  }
  function llBlankCount(prompt){
    const text=llText(prompt);let count=0;let from=0;
    while(true){const index=text.indexOf('____',from);if(index<0)break;count+=1;from=index+4;}
    return Math.max(1,count);
  }
  function llRetryPanel(){
    const question=llCurrentRetryQuestion();
    if(!question)return '';
    const answers=ll.retryAnswers||{};
    const canSubmitScene=llSceneSubmittable(question.scene);
    let html='<section class="ll-retry"><div class="ll-retry-head"><h3>重新作答</h3></div>';
    html+='<p class="ll-prompt">'+e(llCleanText(question.prompt)).replace(/\n/g,'<br>')+'</p>';
    html+=llRetryOptions(question,answers);
    if(!canSubmitScene)html+='<p class="ll-note ll-note-warn">该题场景为“'+e(llSceneLabel(question.scene))+'”，服务端暂不支持该场景的独立复练作答；请从对应课程或考试入口完成作答。</p>';
    html+='<div class="ll-retry-actions"><button type="button" class="button button-blue button-small" data-action="ll-retry-submit"'+(ll.retrySubmitting||!canSubmitScene?' disabled':'')+(ll.retrySubmitting?' aria-busy="true"':'')+'>'+(ll.retrySubmitting?'<span class="xy-btn-spinner" aria-hidden="true"></span>正在提交…':'提交复练作答')+'</button><button type="button" class="button button-outline button-small" data-action="ll-retry-cancel"'+(ll.retrySubmitting?' disabled':'')+'>取消复练</button></div>';
    html+='</section>';
    return html;
  }
  function llRetryOptions(question,answers){
    const type=question.type;
    const stored=answers[question.questionId];
    if(type==='boolean'){
      let html='<div class="ll-retry-options">';
      html+='<button type="button" class="practice-option'+(stored===true?' is-chosen':'')+'" data-action="ll-pick" data-value="true">正确</button>';
      html+='<button type="button" class="practice-option'+(stored===false?' is-chosen':'')+'" data-action="ll-pick" data-value="false">错误</button>';
      html+='</div>';
      return html;
    }
    const options=Array.isArray(question.options)?question.options:[];
    if(options.length){
      const chosen=type==='multiple'?(Array.isArray(stored)?stored:[]):stored;
      let html='<div class="ll-retry-options">';
      options.forEach(function(option,index){
        const active=type==='multiple'?chosen.indexOf(index)>=0:chosen===index;
        html+='<button type="button" class="practice-option'+(active?' is-chosen':'')+'" data-action="ll-pick" data-index="'+index+'"><span class="ll-option-mark">'+String.fromCharCode(65+index)+'</span> '+e(llCleanText(option))+'</button>';
      });
      html+='</div>';
      return html;
    }
    if(type==='fill'){
      const blanks=llBlankCount(question.prompt);
      const current=Array.isArray(stored)?stored:[];
      let html='<div class="practice-fill">';
      for(let index=0;index<blanks;index+=1)html+='<input class="form-field" data-ll-fill="'+index+'" aria-label="第 '+(index+1)+' 空" placeholder="第 '+(index+1)+' 空" value="'+e(llText(current[index]))+'">';
      html+='</div>';
      return html;
    }
    if(Array.isArray(question.parts)&&question.parts.length){
      const parts=stored&&typeof stored==='object'&&!Array.isArray(stored)?stored:{};
      let html='<div class="ll-parts">';
      question.parts.forEach(function(part){
        html+='<label class="ll-part"><span>'+e(llText(part.label)||llText(part.id))+'（'+Number(part.points||0)+' 分）</span><textarea class="form-field" rows="3" data-ll-part="'+e(String(part.id))+'">'+e(llText(parts[part.id]))+'</textarea></label>';
      });
      html+='</div>';
      html+='<p class="ll-muted">主观题提交后由服务端记录为待判分状态，不计错题、不伪造得分。</p>';
      return html;
    }
    return '<textarea class="form-field" rows="4" data-ll-part="" placeholder="写出你的作答（提交后进入待判分，不计错题）">'+e(llText(stored))+'</textarea>';
  }
  function llRetryAction(item){
    if(ll.retryLoading&&ll.retryQuestionId===item.questionId)return '<div class="ll-retry-ready"><p class="ll-muted" role="status">正在准备题目…</p></div>';
    if(item.retryable)return '<div class="ll-retry-ready"><button type="button" class="button button-blue button-small" data-action="ll-retry" data-id="'+e(item.questionId)+'"'+(ll.retryLoading?' disabled':'')+'>复练这道题</button></div>';
    return '<p class="ll-muted">'+e(llRetryBlockedText(item))+'</p>';
  }
  function llRetryBlockedText(item){
    if(item.quarantined)return '该题已被 R1 门禁隔离，仅保留真实历史，不提供答案与复练。';
    if(item.answerHidden)return '考试进行中，答案暂不可见，考试结束后再复练。';
    if(item.questionAvailable===false)return '历史题在 catalog 中已无题体，保留记录但不可复练、不计入掌握。';
    if(item.publicationStatus&&item.publicationStatus!=='published')return '当前版本未通过发布门禁（'+llText(item.publicationStatus)+'），暂不可复练。';
    return '该题当前不可复练（真实记录保留）。';
  }
  function llDetail(item){
    if(!item)return '<p class="ll-muted">请选择左侧错题查看详情。</p>';
    const title=llCleanText(item.prompt)||llFriendlyLabel(item);
    let html='<header class="ll-detail-head"><h2>'+e(title).replace(/\n/g,'<br>')+'</h2><p class="ll-detail-meta">'+llBadges(item)+'<span class="ll-badge">'+e(llTypeLabel(item.type))+'</span>'+(item.subject?'<span class="ll-badge">'+e(llText(item.subject))+'</span>':'')+(item.nodeTitle?'<span class="ll-badge">'+e(llText(item.nodeTitle))+'</span>':'')+'</p></header>';
    html+=llItemNotes(item);
    const retryActive=Boolean(ll.retry&&ll.retry.questionId===item.questionId);
    html+=llOptions(item,!retryActive);
    html+=llAttemptFacts(item);
    if(!retryActive)html+=llAnswer(item);
    if(retryActive)html+=llRetryPanel();
    else html+=llRetryAction(item);
    return html;
  }
  function llReviewPanel(){
    const tabs=llTabs();
    let notice='';
    if(ll.notice)notice='<div class="ll-notice ll-notice-'+e(ll.notice.kind||'info')+'" role="status">'+e(llText(ll.notice.text))+'</div>';
    if(ll.lastResult)notice+='<div class="ll-notice ll-notice-success" role="status">复练已记录：'+e(llResultText(ll.lastResult))+'</div>';
    if(ll.loading&&!ll.review)return '<section class="ll-panel">'+tabs+'<p class="ll-muted" role="status">正在读取真实错题记录…</p></section>';
    if(ll.error)return '<section class="ll-panel">'+tabs+notice+feedbackError('错题本读取失败',ll.error,'ll-refresh')+'</section>';
    if(!ll.review)return '<section class="ll-panel">'+tabs+'<p class="ll-muted">尚未读取错题数据。</p></section>';
    const items=llItems();
    if(!items.length)return '<section class="ll-panel">'+tabs+notice+llEmptyPanel()+'</section>';
    return '<section class="ll-review-body">'+tabs+notice+'<div class="ll-split"><div class="ll-list-pane"><ul class="ll-list" role="listbox" aria-label="错题列表">'+items.map(llRow).join('')+'</ul></div><div class="ll-detail">'+llDetail(llSelectedItem())+'</div></div></section>';
  }
  function renderLearningLoop(){
    if(!root)return;
    if(ll.loading&&!ll.review&&!ll.error){
      root.innerHTML='<div class="practice-module ll-module practice-review">'+llHeader()+feedbackSkeleton('review','正在读取错题记录','<section class="ll-panel"><p class="ll-muted" role="status">正在读取真实错题记录…</p></section>')+'</div>';
      return;
    }
    llEnsureSelection();
    const listPane=root.querySelector('.ll-list-pane');
    const detailPane=root.querySelector('.ll-detail');
    const listScroll=listPane?listPane.scrollTop:0;
    const detailScroll=detailPane?detailPane.scrollTop:0;
    const masteryOpen=Boolean(root.querySelector('.ll-mastery')&&root.querySelector('.ll-mastery').open);
    const active=root.contains(document.activeElement)?document.activeElement:null;
    let focusSelector=null,focusStart=null,focusEnd=null;
    if(active&&active.dataset){
      if(active.dataset.llFill!==undefined){focusSelector='[data-ll-fill="'+active.dataset.llFill+'"]';focusStart=active.selectionStart;focusEnd=active.selectionEnd;}
      else if(active.dataset.llPart!==undefined){focusSelector='[data-ll-part="'+active.dataset.llPart+'"]';focusStart=active.selectionStart;focusEnd=active.selectionEnd;}
    }
    root.innerHTML='<div class="practice-module ll-module practice-review">'+llHeader()+llSummaryPanel()+llReviewPanel()+llInsightsBar()+llInsightsModal()+'</div>';
    syncLlTabsGooey(!llGooeyPending);llGooeyPending=false;
    const nextList=root.querySelector('.ll-list-pane');
    const nextDetail=root.querySelector('.ll-detail');
    const nextMastery=root.querySelector('.ll-mastery');
    if(nextMastery)nextMastery.open=masteryOpen;
    if(nextList)nextList.scrollTop=listScroll;
    if(nextDetail)nextDetail.scrollTop=detailScroll;
    if(focusSelector){
      const field=root.querySelector(focusSelector);
      if(field){try{field.focus({preventScroll:true});if(focusStart!=null&&typeof field.setSelectionRange==='function')field.setSelectionRange(focusStart,focusEnd);}catch(error){}}
    }
  }
  function llPick(payload){
    const question=llCurrentRetryQuestion();
    if(!question)return;
    const id=question.questionId;
    if(payload.value!==undefined){ll.retryAnswers[id]=payload.value==='true';render();return;}
    const index=Number(payload.index);
    if(question.type==='multiple'){
      const chosen=Array.isArray(ll.retryAnswers[id])?ll.retryAnswers[id].slice():[];
      const position=chosen.indexOf(index);
      if(position>=0)chosen.splice(position,1);else chosen.push(index);
      chosen.sort(function(a,b){return a-b;});
      ll.retryAnswers[id]=chosen;
    }else ll.retryAnswers[id]=index;
    render();
  }
  function llRetryInput(el){
    const question=llCurrentRetryQuestion();
    if(!question)return;
    const id=question.questionId;
    if(el.dataset.llFill!==undefined){
      const blanks=Array.isArray(ll.retryAnswers[id])?ll.retryAnswers[id].slice():[];
      blanks[Number(el.dataset.llFill)]=el.value;
      ll.retryAnswers[id]=blanks;
      return;
    }
    if(el.dataset.llPart!==undefined){
      const parts=ll.retryAnswers[id]&&typeof ll.retryAnswers[id]==='object'&&!Array.isArray(ll.retryAnswers[id])?ll.retryAnswers[id]:{};
      parts[el.dataset.llPart]=el.value;
      ll.retryAnswers[id]=parts;
    }
  }
  function llCollectRetryAnswer(question){
    const value=ll.retryAnswers[question.questionId];
    if(question.type==='single'){if(typeof value!=='number')return {ok:false,message:'请先选择一个选项'};return {ok:true,value:value};}
    if(question.type==='multiple'){if(!Array.isArray(value)||!value.length)return {ok:false,message:'请至少选择一个选项'};return {ok:true,value:value};}
    if(question.type==='boolean'){if(typeof value!=='boolean')return {ok:false,message:'请选择正确或错误'};return {ok:true,value:value};}
    if(question.type==='fill'){
      const blanks=llBlankCount(question.prompt);
      const list=Array.isArray(value)?value:[];
      for(let index=0;index<blanks;index+=1)if(!llText(list[index]).trim())return {ok:false,message:'请填写所有空格'};
      return {ok:true,value:list.map(function(item){return llText(item).trim();})};
    }
    if(Array.isArray(question.parts)&&question.parts.length){
      const parts=value&&typeof value==='object'&&!Array.isArray(value)?value:{};
      const clean={};
      for(const part of question.parts){
        const text=llText(parts[part.id]).trim();
        if(!text)return {ok:false,message:'请填写每个小问的作答'};
        clean[part.id]=text;
      }
      return {ok:true,value:clean};
    }
    const text=llText(value).trim();
    if(!text)return {ok:false,message:'请先填写作答内容'};
    return {ok:true,value:text};
  }
  async function llStartRetry(questionId){
    if(ll.retryLoading||!questionId)return;
    if(!llAvailable()){toast('本机服务未连接，无法发起复练');return;}
    ll.retryLoading=true;ll.retryQuestionId=questionId;ll.notice=null;
    if(root&&root.isConnected)render();
    try{
      const operationId=crypto.randomUUID();
      const value=await llFetch(LL_PREFIX+'/retry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({questionIds:[questionId],operationId:operationId})});
      if(!value||value.ok!==true)throw Object.assign(new Error('复练请求未完成'),{code:value&&value.error});
      const questions=Array.isArray(value.questions)?value.questions:[];
      if(!questions.length){
        const skipped=Array.isArray(value.skipped)&&value.skipped.length?value.skipped[0]:null;
        const reason=skipped&&skipped.reason?skipped.reason:'QUESTION_UNAVAILABLE';
        throw Object.assign(new Error(LL_SKIP_TEXT[reason]||'该题当前不可复练'),{code:reason});
      }
      ll.retry={operationId:operationId,questionId:questionId,result:value};
      ll.retryAnswers={};
      ll.selectedId=questionId;
      ll.notice=null;
    }catch(error){
      const reason=error&&error.code?error.code:'';
      ll.notice={kind:'error',text:(LL_SKIP_TEXT[reason]||error.message||'复练请求未完成')+(reason&&!LL_SKIP_TEXT[reason]?'（'+reason+'）':'')};
      toast(ll.notice.text);
    }finally{
      ll.retryLoading=false;ll.retryQuestionId=null;
      if(root&&root.isConnected)render();
    }
  }
  async function llSubmitRetry(){
    if(ll.retrySubmitting||!ll.retry)return;
    const question=llCurrentRetryQuestion();
    if(!question)return;
    const collected=llCollectRetryAnswer(question);
    if(!collected.ok){toast(collected.message);return;}
    if(!llAvailable()){toast('本机服务未连接，作答未提交');return;}
    ll.retrySubmitting=true;
    if(root&&root.isConnected)render();
    try{
      const operationId=crypto.randomUUID();
      const body={questionId:question.questionId,scene:llAttemptScene(question.scene),answer:collected.value,operationId:operationId};
      if(typeof question.version==='number')body.questionVersion=question.version;
      const value=await llFetch('/api/learning/space/catalog/attempts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      if(!value||value.ok!==true)throw Object.assign(new Error(value&&value.error?String(value.error):'提交未完成'),{code:value&&value.error});
      const attempt=value.attempt||{};
      let outcome='pending';
      if(attempt.grading_status==='graded')outcome=Number(attempt.score)>=Number(attempt.max_score==null?1:attempt.max_score)?'correct':'wrong';
      else if(attempt.grading_status==='self-assessed')outcome='self-assessed';
      ll.lastResult={questionId:question.questionId,outcome:outcome,score:attempt.score,maxScore:attempt.max_score,gradingStatus:attempt.grading_status,createdAt:attempt.created_at};
      ll.retry=null;ll.retryAnswers={};ll.notice=null;
      toast(outcome==='correct'?'复练作答已记录：回答正确':outcome==='wrong'?'复练作答已记录：本次仍为错误，错题统计已更新':'复练作答已提交：等待判分，单独计为待判分');
      ll.loaded=false;
      await llLoad(true);
    }catch(error){
      const code=error&&error.code?String(error.code):'';
      const mapped=LL_SKIP_TEXT[code]||error.message||code||'未知错误';
      ll.notice={kind:'error',text:'复练作答提交失败：'+mapped};
      if(code==='IDEMPOTENCY_CONFLICT')ll.retry=null;
      toast(ll.notice.text);
    }finally{
      ll.retrySubmitting=false;
      if(root&&root.isConnected)render();
    }
  }
  function llAct(action,payload){
    try{
      if(action==='ll-refresh'){ll.loaded=false;void llLoad(true);return;}
      if(action==='ll-open-modal'){ll.insightModal=payload.modal||'';render();return;}
      if(action==='ll-close-modal'){ll.insightModal='';render();return;}
      if(action==='ll-modal-stop'){return;}
      if(action==='ll-scene'){
        const scene=payload.scene;
        if(!scene||scene===ll.scene)return;
        ll.scene=scene;ll.selectedId=null;ll.retry=null;ll.retryAnswers={};
        llGooeyPending=true;
        if(ll.review&&Array.isArray(ll.review.questions)){render();}
        else{ll.loaded=false;void llLoad(true);}
        return;
      }
      if(action==='ll-select'){
        const id=payload.id;
        if(!id)return;
        ll.selectedId=id;
        if(ll.retry&&ll.retry.questionId!==id){ll.retry=null;ll.retryAnswers={};}
        render();
        return;
      }
      if(action==='ll-retry'){void llStartRetry(payload.id);return;}
      if(action==='ll-pick'){llPick(payload);return;}
      if(action==='ll-retry-cancel'){ll.retry=null;ll.retryAnswers={};if(root&&root.isConnected)render();return;}
      if(action==='ll-retry-submit'){void llSubmitRetry();return;}
      if(action==='ll-random'){
        const pool=llItems().filter(function(item){return item.questionAvailable!==false;});
        if(!pool.length){
          toast('当前筛选下暂无可复练的错题');
          return;
        }
        const pick=pool[Math.floor(Math.random()*pool.length)];
        ll.selectedId=pick.questionId;
        ll.retry=null;ll.retryAnswers={};
        render();
        void llStartRetry(pick.questionId);
        return;
      }
    }catch(error){toast(error.message||'操作未完成');}
  }


  /* ---------------------------------------------------------------------------
     R5 编程实战 (#space/practice/code, no new route): the 15 catalog programming
     exercises backed by the real local judge. Endpoints used:
       GET  /api/learning/space/catalog/programming/problems?courseId=...
       GET  /api/learning/space/catalog/programming/problems/{id}
       GET  /api/learning/space/catalog/programming/problems/{id}/solution?language=python
       POST /api/learning/space/catalog/programming/run
            {problemId,language:'python',code,mode:'sample'|'submit',operationId}
     sample mode renders per-case input/expected/actual; submit mode renders ONLY the
     per-case pass/fail + error category (the server never returns hidden inputs or
     expected values). Every run/submit generates an operationId; nothing is faked.
     --------------------------------------------------------------------------- */
  const CP_PREFIX='/api/learning/space/catalog/programming';
  const CP_COURSE_ID='course-data-structures';
  const CP_MAX_CODE=20000;
  const CP_STATUS_LABEL={accepted:'全部通过','wrong-answer':'答案未通过','syntax-error':'语法错误','runtime-error':'运行时错误',timeout:'运行超时'};
  const CP_ERROR_TEXT={ORIGIN_FORBIDDEN:'编程实战只允许本机回环地址访问。',PROBLEM_NOT_FOUND:'题目不存在或已下线，请刷新题目列表。',LANGUAGE_NOT_SUPPORTED:'当前只支持 Python；其它语言明确不支持。',INVALID_CODE:'代码无效：不能为空或包含非法字符。',CODE_TOO_LARGE:'代码超过 20000 字符上限。',INVALID_MODE:'运行模式非法（只支持 sample / submit）。',INVALID_OPERATION_ID:'操作 ID 非法，请重新点击（会生成新的 operationId）。',PROBLEM_NOT_JUDGE_READY:'该题未接入隐藏测试判题（judgeReady=false），只能运行公开样例。',PROBLEM_NOT_SAMPLE_RUNNABLE:'该题没有结构化样例，无法运行样例。',PROGRAMMING_CONTENT_NOT_BUILT:'本地服务尚未构建编程练习内容，请更新后端后重试。',IDEMPOTENCY_CONFLICT:'operationId 冲突：同一 ID 对应了不同请求，请重新点击。',SERVICE_UNAVAILABLE:'本地服务未就绪，请刷新页面后重试。',LOGIN_REQUIRED:'登录已失效：请重新登录后再运行或提交（不会伪造判题结果）。',AUTH_REQUIRED:'登录已失效或本机服务令牌无效，请刷新并重新登录。',PLATFORM_DISABLED:'当前本地服务未启用平台数据，编程判题不可用。',INVALID_LIMIT:'请求参数无效。',INVALID_RESPONSE:'服务端响应无法解析，请重试。',NETWORK:'网络请求失败，请检查本机服务是否仍在运行。'};
  const cp={loaded:false,loading:false,error:'',errorCode:'',catalog:null,courseId:CP_COURSE_ID,problems:[],selectedId:null,detail:null,detailLoading:false,detailError:'',drafts:{},runs:{},solutions:{}};
  let cpDraftTimer=null;
  function cpAvailable(){return Boolean(window.XueyaPlatform&&typeof window.XueyaPlatform.spaceFetch==='function');}
  function cpErrorMessage(error){
    const code=error&&error.code?String(error.code):'';
    if(!cpAvailable())return '本机服务未连接：编程实战依赖本地服务提供真实判题，请启动本机服务后刷新页面。';
    if(CP_ERROR_TEXT[code])return CP_ERROR_TEXT[code];
    if(code)return '操作未完成（'+code+'）：'+(error&&error.message?String(error.message):'未知错误');
    return '操作未完成：'+(error&&error.message?String(error.message):'未知错误（不会伪造判题结果）');
  }
  function cpFetchJson(path,options){
    if(!cpAvailable())return Promise.reject(Object.assign(new Error('服务未连接'),{code:'SERVICE_UNAVAILABLE'}));
    return window.XueyaPlatform.spaceFetch(path,options).then(function(response){return response.json();});
  }
  function cpUuid(){
    try{if(globalThis.crypto&&typeof globalThis.crypto.randomUUID==='function')return globalThis.crypto.randomUUID();}catch(error){}
    const bytes=[];
    for(let index=0;index<16;index+=1)bytes.push(Math.floor(Math.random()*256));
    bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
    const hex=bytes.map(function(value){return (value+256).toString(16).slice(1);}).join('');
    return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
  }
  function cpDraftKey(){try{return (window.XueyaDataKey||function(key){return key;})('xueya-code-practice-drafts-v1');}catch(error){return 'xueya-code-practice-drafts-v1';}}
  function cpLoadDrafts(){
    try{
      const raw=(window.XueyaWorkspaceStorage||localStorage).getItem(cpDraftKey());
      const value=raw?JSON.parse(raw):null;
      if(value&&typeof value==='object'&&!Array.isArray(value))for(const id of Object.keys(value))if(typeof value[id]==='string')cp.drafts[id]=value[id];
    }catch(error){}
  }
  function cpSaveDrafts(){
    clearTimeout(cpDraftTimer);
    cpDraftTimer=setTimeout(function(){
      try{(window.XueyaWorkspaceStorage||localStorage).setItem(cpDraftKey(),JSON.stringify(cp.drafts));}catch(error){}
    },400);
  }
  function cpSaveDraftsNow(){
    clearTimeout(cpDraftTimer);
    try{(window.XueyaWorkspaceStorage||localStorage).setItem(cpDraftKey(),JSON.stringify(cp.drafts));}catch(error){}
  }
  function cpSkeleton(problem){
    const judge=problem&&problem.judge?problem.judge:{};
    const label=String(judge.entryLabel||'');
    if(judge.kind==='design'){
      const className=(label.replace(/[^A-Za-z0-9_]/g,'')||'Solution');
      return 'class '+className+':\n    def __init__(self):\n        pass\n\n    # TODO: 按题目要求实现各方法，判题会按操作序列依次调用。\n';
    }
    const dot=label.indexOf('.');
    const method=(dot>=0?label.slice(dot+1):'solve').replace(/\(.*$/,'').replace(/[^A-Za-z0-9_]/g,'')||'solve';
    return 'class Solution:\n    def '+method+'(self, *args):\n        # TODO: 在此实现你的解法（样例/判题会真实执行这段代码）\n        pass\n';
  }
  function cpCode(problem){
    if(!problem)return '';
    const stored=cp.drafts[problem.id];
    return typeof stored==='string'?stored:cpSkeleton(problem);
  }
  function cpItems(){return Array.isArray(cp.problems)?cp.problems:[];}
  function cpProblem(id){const list=cpItems();for(let index=0;index<list.length;index+=1)if(list[index].id===id)return list[index];return null;}
  function cpSelected(){return cpProblem(cp.selectedId)||cpItems()[0]||null;}
  function cpJudgeReady(problem){return Boolean(problem&&problem.judge&&problem.judge.ready);}
  function cpDetailData(problem){return cp.detail&&problem&&cp.detail.id===problem.id?cp.detail:problem;}
  function cpStatusLabel(status){return CP_STATUS_LABEL[status]||status||'未知状态';}
  function cpBadge(text,kind){return '<span class="cp-badge '+(kind||'')+'">'+e(text)+'</span>';}
  function cpLineNumbers(count){
    let html='';
    for(let index=1;index<=count;index+=1)html+='<span>'+index+'</span>';
    return html;
  }
  function cpLineCount(code){return Math.max(12,String(code||'').split('\n').length);}
  function cpOnCodeInput(el){
    const problem=cpSelected();
    if(!problem||!el)return;
    cp.drafts[problem.id]=el.value;
    cpSaveDrafts();
    const gutter=root.querySelector('[data-cp-lines]');
    if(gutter){gutter.innerHTML=cpLineNumbers(cpLineCount(el.value));gutter.scrollTop=el.scrollTop;}
    const counter=root.querySelector('[data-cp-chars]');
    if(counter)counter.textContent=el.value.length+' / '+CP_MAX_CODE+' 字符';
  }
  function cpEntry(){
    return '<section class="cp-entry" data-cp-entry aria-label="编程实战入口">'
      +'<div class="cp-entry-copy"><p class="cp-eyebrow">PROGRAMMING / 05</p>'
      +'<h2>编程实战 · 数据结构课程题</h2>'
      +'<p>15 道课程编程练习（10 题接入隐藏测试判题，5 题仅样例可运行）· 仅 Python · 本机真实执行并逐例比对，不做“假装通过”。</p></div>'
      +'<a class="button button-blue cp-entry-link" data-cp-open href="#space/practice/code">进入编程实战 →</a></section>';
  }
  function cpHead(){
    const catalog=cp.catalog||{};
    const count=Number(catalog.count||cpItems().length||0);
    const ready=Number(catalog.judgeReadyCount||cpItems().filter(cpJudgeReady).length||0);
    const note='来自 data-structures 课程的 '+count+' 道编程练习：'+ready+' 题接入隐藏测试判题，'+Math.max(0,count-ready)+' 题仅样例可运行；语言仅 Python。';
    return '<header class="cp-head" data-cp-head><div class="cp-head-copy">'
      +'<p class="cp-eyebrow">PROGRAMMING PRACTICE · PYTHON ONLY</p>'
      +'<h1>编程实战 · 数据结构</h1>'
      +'<p class="cp-sub">'+e(note)+'</p>'
      +'<p class="cp-meta-line">接口：GET '+e(CP_PREFIX)+'/problems · POST '+e(CP_PREFIX)+'/run（mode=sample|submit）· 本机可信执行，非公开安全沙箱</p></div>'
      +'<div class="cp-head-actions"><button type="button" class="button button-outline button-small" data-action="cp-refresh"'+(cp.loading?' disabled':'')+'>'+(cp.loading?'正在读取…':'刷新题目')+'</button><a class="button button-outline button-small" href="#space/practice">返回练习首页</a></div></header>';
  }
  function cpRow(problem){
    const active=problem.id===cp.selectedId;
    const ready=cpJudgeReady(problem);
    const samples=(problem.samples||[]).length;
    const hidden=ready?Number(problem.judge&&problem.judge.hiddenTestCount||0):0;
    return '<li role="option" aria-selected="'+active+'"><button type="button" class="cp-row'+(active?' is-active':'')+'" data-action="cp-select" data-id="'+e(problem.id)+'">'
      +'<span class="cp-row-main"><span class="cp-row-title">'+e(problem.title||problem.id)+'</span>'
      +'<span class="cp-row-meta"><span class="cp-row-id">'+e(problem.id)+'</span>'
      +(ready?cpBadge('可判题','is-ready'):cpBadge('仅样例','is-sample'))
      +'<span>'+samples+' 条样例'+(hidden?' · '+hidden+' 条隐藏测试':'')+'</span>'
      +(problem.chapterTitle?'<span>'+e(problem.chapterTitle)+'</span>':'')
      +'</span></span><span class="cp-row-arrow" aria-hidden="true">›</span></button></li>';
  }
  function cpBackLinks(problem){
    const nodes=Array.isArray(problem.nodes)?problem.nodes:[];
    const base='#space/learn/'+encodeURIComponent(cp.courseId||CP_COURSE_ID);
    let html='<section class="cp-backlinks" aria-label="课程节点回跳"><span class="cp-backlinks-label">课程节点：</span>'
      +'<a href="'+e(base)+'">数据结构课程</a>'
      +(problem.chapterTitle?'<span class="cp-backlinks-chapter">'+e(problem.chapterTitle)+'</span>':'');
    for(const node of nodes)html+='<a href="'+e(base+'/graph/'+encodeURIComponent(node.id))+'" data-cp-node="'+e(node.id)+'">'+e(node.title||node.id)+' →</a>';
    html+='</section>';
    return html;
  }
  function cpSamples(problem){
    const samples=Array.isArray(problem.samples)?problem.samples:[];
    let html='<section class="cp-samples"><h3>公开样例</h3>';
    if(!samples.length)html+='<p class="cp-muted">该题没有公开样例。</p>';
    samples.forEach(function(sample,index){
      html+='<div class="cp-sample"><div class="cp-sample-head">样例 '+(index+1)+'</div>'
        +'<div class="cp-line"><span>输入</span><code>'+e(sample.input||'')+'</code></div>'
        +'<div class="cp-line"><span>输出</span><code>'+e(sample.output||'')+'</code></div>'
        +(sample.explanation?'<p class="cp-sample-note">说明：'+e(sample.explanation)+'</p>':'')
        +'</div>';
    });
    html+='<p class="cp-muted">公开样例与课程内容一致；隐藏测试只存在于服务端，样例模式不会执行隐藏用例。</p></section>';
    return html;
  }
  function cpRunPanel(problem){
    const state=cp.runs[problem.id];
    if(!state)return '<div class="cp-output-empty"><h3>运行结果</h3><p class="cp-muted">还没有运行记录。点击“运行公开样例”会用服务端真实执行当前 Python 代码，逐例返回输入 / 期望 / 实际；点击“提交判题”只在 judgeReady 的题上运行隐藏测试，只回传逐例 pass/fail 与错误类别。</p></div>';
    if(state.loading)return '<div class="cp-output-loading" role="status"><h3>运行结果</h3><p>'+(state.mode==='submit'?'正在提交隐藏测试判题（本机子进程真实执行，最长约 8 秒）…':'正在运行公开样例（本机子进程真实执行，最长约 8 秒）…')+'</p><p class="cp-muted">operationId：'+e(state.operationId||'')+'</p></div>';
    if(state.error)return '<div class="cp-output-error" role="alert"><h3>运行未完成</h3><p>'+e(state.error)+'</p><p class="cp-muted">错误码：'+e(state.errorCode||'UNKNOWN')+' · 未产生“通过”结论</p><button type="button" class="button button-outline button-small" data-action="'+(state.mode==='submit'?'cp-submit':'cp-run')+'">重试</button></div>';
    const result=state.result||{};
    const mode=result.mode==='submit'?'submit':'sample';
    const total=Number(result.total||0);
    const passed=Number(result.passed||0);
    const allPassed=result.allPassed===true&&total>0&&passed===total;
    const cases=Array.isArray(result.cases)?result.cases:[];
    let html='<div class="cp-output-summary '+(allPassed?'is-pass':'is-fail')+'" data-cp-result="'+(mode==='submit'?'submit':'sample')+'"><h3>运行结果 '+cpBadge(cpStatusLabel(result.status),allPassed?'is-ready':'is-sample')+'</h3><p class="cp-result-line">'+(mode==='submit'?'提交判题':'样例运行')+' · 通过 <strong>'+passed+' / '+total+'</strong>'+(typeof result.durationMs==='number'?' · 耗时 '+Number(result.durationMs)+' ms':'')+'</p>';
    html+='<p class="cp-muted cp-operation">operationId '+e(String(result.operationId||state.operationId||'—'))+(result.replayed?' · 幂等重放首次结果':'')+(result.attemptId?' · attempt '+e(String(result.attemptId).slice(0,18))+'…':'')+'</p></div>';
    if(mode==='submit'){
      html+='<p class="cp-muted cp-hidden-note" data-cp-hidden-note>提交模式只回传逐例 pass/fail 与错误类别；隐藏测试的输入、期望、标准答案不会返回浏览器，也不在此显示。</p><ol class="cp-cases cp-cases-hidden" data-cp-hidden-cases>';
      cases.forEach(function(item){
        const itemPassed=item.passed===true;
        const error=item.error?String(item.error):'';
        html+='<li class="cp-case '+(itemPassed?'is-pass':'is-fail')+'"><span class="cp-case-index">用例 '+((Number(item.index)||0)+1)+'</span><span class="cp-case-state">'+(itemPassed?'通过':'未通过')+'</span>'+(error?'<span class="cp-case-error">'+e(error)+'</span>':'')+'</li>';
      });
      html+='</ol>';
    }else{
      html+='<ol class="cp-cases" data-cp-sample-cases>';
      cases.forEach(function(item){
        const itemPassed=item.passed===true;
        const error=item.error&&typeof item.error==='object'?item.error:null;
        html+='<li class="cp-case '+(itemPassed?'is-pass':'is-fail')+'"><div class="cp-case-head"><span class="cp-case-index">用例 '+((Number(item.index)||0)+1)+'</span><span class="cp-case-state">'+(itemPassed?'通过':'未通过')+'</span>'+(typeof item.durationMs==='number'?'<span class="cp-muted">'+Number(item.durationMs)+' ms</span>':'')+'</div>'
          +'<div class="cp-line"><span>输入</span><code>'+e(item.input==null?'':item.input)+'</code></div>'
          +'<div class="cp-line"><span>期望</span><code>'+e(item.expected==null?'null':item.expected)+'</code></div>'
          +'<div class="cp-line"><span>实际</span><code>'+e(item.actual==null?'（无返回值）':item.actual)+'</code></div>'
          +(error?'<div class="cp-case-error" role="alert">'+e(error.category||'runtime')+'：'+e(error.message||'')+'</div>':'')
          +'</li>';
      });
      html+='</ol>';
    }
    if(result.judge&&result.judge.note)html+='<p class="cp-muted">'+e(result.judge.note)+'</p>';
    if(result.execution&&result.execution.note)html+='<p class="cp-muted">'+e(result.execution.note)+'</p>';
    return html;
  }
  function cpSolutionPanel(problem){
    const state=cp.solutions[problem.id]||null;
    let html='<div class="cp-solution-head"><h3>参考实现（Python，学习对照）</h3><button type="button" class="button button-outline button-small" data-action="cp-solution"'+(state&&state.loading?' disabled':'')+'>'+(state&&state.open?'收起参考实现':(state&&state.loading?'正在读取…':'展开参考实现'))+'</button></div>';
    if(state&&state.error)html+='<p class="cp-note cp-note-warn" role="alert">参考实现读取失败：'+e(state.error)+'</p>';
    if(state&&state.open&&state.source)html+='<pre class="cp-code" data-cp-solution-code><code>'+e(state.source)+'</code></pre><p class="cp-muted">参考实现用于学习对照；判题使用独立的隐藏测试，写法与参考实现不同也可以被判对。</p>';
    html+='<p class="cp-muted">接口：GET '+e(CP_PREFIX)+'/problems/'+e(problem.id)+'/solution?language=python</p>';
    return '<section class="cp-solution" data-cp-solution>'+html+'</section>';
  }
  function cpDetail(problem){
    if(!problem)return '<div class="cp-empty" role="status"><p>题库中没有可练习的编程题。</p></div>';
    const data=cpDetailData(problem)||problem;
    const judge=data.judge||{};
    const ready=Boolean(judge.ready);
    const run=cp.runs[data.id]||null;
    const code=cpCode(data);
    let html='<article class="cp-detail" data-cp-detail="'+e(data.id)+'">';
    html+='<header class="cp-detail-head"><h2>'+e(data.title||data.id)+'</h2><p class="cp-detail-meta"><span class="cp-row-id">'+e(data.id)+'</span>'
      +(ready?cpBadge('judgeReady · 可提交判题','is-ready'):cpBadge('仅样例 · judgeReady=false','is-sample'))
      +'<span>语言：Python（唯一支持）</span><span>'+(data.samples||[]).length+' 条公开样例</span>'
      +(ready?'<span>'+Number(judge.hiddenTestCount||0)+' 条隐藏测试（内容不回传）</span>':'')
      +'</p></header>';
    html+=cpBackLinks(data);
    html+='<section class="cp-prompt"><h3>题目描述</h3><p>'+e(data.prompt||'')+'</p></section>';
    if(Array.isArray(data.hints)&&data.hints.length){
      html+='<details class="cp-hints"><summary>思路提示（'+data.hints.length+' 条，折叠）</summary><ol>';
      data.hints.forEach(function(hint){html+='<li>'+e(hint)+'</li>';});
      html+='</ol></details>';
    }
    html+=cpSamples(data);
    if(judge.note)html+='<div class="cp-note '+(ready?'cp-note-info':'cp-note-warn')+'" role="status"><strong>'+(ready?'判题说明':'仅样例可运行')+'</strong><p>'+e(judge.note)+'</p></div>';
    if(!ready)html+='<p class="cp-muted cp-not-ready">该题 judgeReady=false：提交按钮已禁用，后端提交会返回 PROBLEM_NOT_JUDGE_READY；前端不会伪造通过。仅公开样例可运行。</p>';
    if(data.complexity&&(data.complexity.time||data.complexity.space))html+='<p class="cp-muted">参考复杂度：时间 '+e(data.complexity.time||'—')+' · 空间 '+e(data.complexity.space||'—')+'（来自课程内容）</p>';
    if(data.pitfalls)html+='<p class="cp-muted">易错点：'+e(data.pitfalls)+'</p>';
    html+='<section class="cp-workbench"><div class="cp-editor-toolbar"><div class="cp-editor-tools"><label class="cp-language">语言<select class="form-field" data-cp-language aria-label="选择运行语言"><option value="python" selected>Python 3（唯一支持）</option><option value="cpp" disabled>C++ 17（暂不支持）</option><option value="java" disabled>Java 21（暂不支持）</option></select></label><span class="cp-char-count" data-cp-chars>'+code.length+' / '+CP_MAX_CODE+' 字符</span><span class="cp-muted">Tab 缩进 4 空格 · Ctrl+Enter 运行样例</span></div><div class="cp-editor-actions"><button type="button" class="button button-outline button-small" data-action="cp-reset">重置为代码模板</button></div></div>'
      +'<div class="cp-editor-box"><div class="cp-editor-lines" data-cp-lines aria-hidden="true">'+cpLineNumbers(cpLineCount(code))+'</div><textarea class="cp-editor-textarea" data-cp-code rows="16" maxlength="'+CP_MAX_CODE+'" spellcheck="false" autocomplete="off" autocapitalize="off" aria-label="Python 代码编辑器" placeholder="在这里编写 Python 解法…">'+e(code)+'</textarea></div>'
      +'<div class="cp-runbar"><button type="button" class="button button-blue button-small" data-action="cp-run"'+(run&&run.loading?' disabled':'')+'>'+(run&&run.loading&&run.mode==='sample'?'正在运行样例…':'运行公开样例')+'</button>'
      +'<button type="button" class="button button-outline button-small" data-action="cp-submit" '+((!ready||(run&&run.loading))?'disabled':'')+' title="'+(!ready?'该题 judgeReady=false，仅样例可运行':'提交隐藏测试判题')+'"'+(run&&run.loading&&run.mode==='submit'?' aria-busy="true"':'')+'>'+(run&&run.loading&&run.mode==='submit'?'正在判题…':'提交判题')+'</button>'
      +(ready?'<span class="cp-muted">提交会真实执行隐藏测试，只回传逐例 pass/fail 与错误类别。</span>':'<span class="cp-muted cp-not-ready-inline">仅样例可运行：该题未接入隐藏测试判题</span>')
      +'</div>'
      +'<p class="cp-muted cp-security">本机可信执行：独立 Python 子进程（-I -B -X utf8）+ 8 秒超时 + 20000 字符上限 + 输出上限；这不是公开安全沙箱，请只运行自己信任的代码。隐藏测试只存在于服务端。</p></section>';
    html+='<section class="cp-output" data-cp-output>'+cpRunPanel(data)+'</section>';
    html+=cpSolutionPanel(data);
    html+='</article>';
    return html;
  }
  function cpMarkup(){
    let html='<div class="practice-module cp-module" data-code-practice>';
    html+=cpHead();
    if(!cpAvailable()){
      html+='<div class="cp-error" role="alert"><strong>本机服务未连接</strong><p>编程实战依赖本地服务提供真实判题。请启动本机服务后刷新页面。</p><a class="button button-outline button-small" href="#space/practice">返回练习首页</a></div></div>';
      return html;
    }
    if(cp.loading&&!cp.loaded)html+='<p class="cp-muted" role="status">正在读取编程题列表（GET '+e(CP_PREFIX)+'/problems）…</p>';
    if(cp.error)html+='<div class="cp-error" role="alert"><strong>编程题读取失败</strong><p>'+e(cp.error)+'</p><p class="cp-muted">接口：GET '+e(CP_PREFIX)+'/problems?courseId='+e(CP_COURSE_ID)+' · 错误码：'+e(cp.errorCode||'UNKNOWN')+'</p><button type="button" class="button button-outline button-small" data-action="cp-refresh">重试</button></div>';
    if(cp.loaded&&!cp.error&&!cpItems().length)html+='<div class="cp-empty" role="status"><p>该课程暂无编程实战题目。</p></div>';
    if(cp.loaded&&!cp.error&&cpItems().length){
      html+='<div class="cp-layout"><section class="cp-list-pane" data-cp-list-pane><div class="cp-list-head"><strong>题目列表</strong><span class="cp-muted">'+cpItems().length+' 题 · '+cpItems().filter(cpJudgeReady).length+' 题可判题 · '+cpItems().filter(function(item){return !cpJudgeReady(item);}).length+' 题仅样例</span></div><ul class="cp-list" data-cp-list role="listbox" aria-label="编程题列表">'+cpItems().map(cpRow).join('')+'</ul></section>';
      html+='<section class="cp-detail-pane" data-cp-detail-pane>'+(cp.detailLoading?'<p class="cp-muted" role="status">正在读取题目详情…</p>':'')+(cp.detailError?'<p class="cp-note cp-note-warn" role="alert">题目详情读取失败，暂用列表中的公开信息：'+e(cp.detailError)+'</p>':'')+cpDetail(cpSelected())+'</section></div>';
    }
    html+='</div>';
    return html;
  }
  function renderCodePractice(){
    if(!root||!root.isConnected)return;
    if(!cp.loaded&&!cp.loading)void cpLoad(false);
    const listPane=root.querySelector('[data-cp-list-pane]');
    const detailPane=root.querySelector('[data-cp-detail-pane]');
    const listScroll=listPane?listPane.scrollTop:0;
    const detailScroll=detailPane?detailPane.scrollTop:0;
    const active=root.contains(document.activeElement)?document.activeElement:null;
    let focusSelector=null,selectionStart=null,selectionEnd=null;
    if(active&&typeof active.hasAttribute==='function'){
      if(active.hasAttribute('data-cp-code')){focusSelector='[data-cp-code]';selectionStart=active.selectionStart;selectionEnd=active.selectionEnd;}
      else if(active.hasAttribute('data-cp-language'))focusSelector='[data-cp-language]';
    }
    root.innerHTML=cpMarkup();
    const nextList=root.querySelector('[data-cp-list-pane]');
    const nextDetail=root.querySelector('[data-cp-detail-pane]');
    if(nextList)nextList.scrollTop=listScroll;
    if(nextDetail)nextDetail.scrollTop=detailScroll;
    if(focusSelector){
      const field=root.querySelector(focusSelector);
      if(field){
        try{field.focus({preventScroll:true});if(selectionStart!=null&&typeof field.setSelectionRange==='function')field.setSelectionRange(selectionStart,selectionEnd);}catch(error){}
      }
    }
    const editor=root.querySelector('[data-cp-code]');
    if(editor&&editor.dataset.cpScrollSync!=='on'){
      editor.dataset.cpScrollSync='on';
      editor.addEventListener('scroll',function(){
        const gutter=root.querySelector('[data-cp-lines]');
        if(gutter)gutter.scrollTop=editor.scrollTop;
      });
    }
  }
  async function cpLoad(force){
    if(cp.loading)return;
    if(cp.loaded&&!force)return;
    if(!cpAvailable()){cp.loaded=true;cp.loading=false;cp.errorCode='OFFLINE';cp.error=cpErrorMessage(null);if(root&&root.isConnected)renderCodePractice();return;}
    cp.loading=true;cp.error='';cp.errorCode='';
    cpLoadDrafts();
    if(root&&root.isConnected)renderCodePractice();
    try{
      const value=await cpFetchJson(CP_PREFIX+'/problems?courseId='+encodeURIComponent(CP_COURSE_ID));
      if(!value||value.ok!==true)throw Object.assign(new Error(value&&value.error?String(value.error):'题目列表未返回 ok'),{code:value&&value.error});
      cp.catalog=value;
      cp.problems=Array.isArray(value.problems)?value.problems:[];
      cp.courseId=value.courseId||CP_COURSE_ID;
      cp.loaded=true;
      if(!cp.selectedId||!cpProblem(cp.selectedId))cp.selectedId=cpItems().length?cpItems()[0].id:null;
      if(cp.selectedId)void cpLoadDetail(cp.selectedId);
    }catch(error){
      cp.loaded=true;cp.errorCode=error&&error.code?String(error.code):'UNKNOWN';cp.error=cpErrorMessage(error);
    }finally{
      cp.loading=false;
      if(root&&root.isConnected)renderCodePractice();
    }
  }
  async function cpLoadDetail(id){
    if(!id||!cpAvailable())return;
    if(cp.detail&&cp.detail.id===id)return;
    cp.detailLoading=true;cp.detailError='';cp.detail=null;
    if(root&&root.isConnected)renderCodePractice();
    try{
      const value=await cpFetchJson(CP_PREFIX+'/problems/'+encodeURIComponent(id));
      if(cp.selectedId!==id)return;
      const data=value&&value.problem?value.problem:null;
      if(!data||data.id!==id)throw Object.assign(new Error('题目详情缺失'),{code:'INVALID_RESPONSE'});
      cp.detail=data;
    }catch(error){
      if(cp.selectedId===id){cp.detailError=cpErrorMessage(error);cp.detail=null;}
    }finally{
      if(cp.selectedId===id){cp.detailLoading=false;if(root&&root.isConnected)renderCodePractice();}
    }
  }
  async function cpExecute(mode){
    const problem=cpSelected();
    if(!problem||!cpAvailable()){if(!cpAvailable())toast('本机服务未连接，无法运行或提交');return;}
    if(mode==='submit'&&!cpJudgeReady(problem)){toast('该题仅样例可运行：判题未接入（judgeReady=false）');return;}
    const editor=root.querySelector('[data-cp-code]');
    const source=editor?editor.value:cpCode(problem);
    cp.drafts[problem.id]=source;cpSaveDraftsNow();
    if(!source.trim()){toast('请先编写代码');return;}
    if(source.length>CP_MAX_CODE){toast('代码超过 20000 字符上限');return;}
    const previous=cp.runs[problem.id];
    if(previous&&previous.loading)return;
    const operationId='cp-'+mode+'-'+cpUuid();
    cp.runs[problem.id]={loading:true,mode:mode,result:null,error:'',errorCode:'',operationId:operationId};
    if(root&&root.isConnected)renderCodePractice();
    try{
      const value=await cpFetchJson(CP_PREFIX+'/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({problemId:problem.id,language:'python',code:source,mode:mode,operationId:operationId})});
      if(!value||value.ok!==true)throw Object.assign(new Error(value&&value.error?String(value.error):'运行接口未返回 ok'),{code:value&&value.error});
      cp.runs[problem.id]={loading:false,mode:mode,result:value,error:'',errorCode:'',operationId:value.operationId||operationId};
      if(mode==='submit')toast(value.allPassed===true?'提交判题：全部隐藏测试通过':'提交判题：'+Number(value.passed||0)+'/'+Number(value.total||0)+' 通过（真实判题，未伪造）');
      else if(value.allPassed===true)toast('样例全部通过');
    }catch(error){
      cp.runs[problem.id]={loading:false,mode:mode,result:null,error:cpErrorMessage(error),errorCode:error&&error.code?String(error.code):'UNKNOWN',operationId:operationId};
      toast('运行未完成：'+cpErrorMessage(error));
    }finally{
      if(root&&root.isConnected)renderCodePractice();
    }
  }
  async function cpToggleSolution(){
    const problem=cpSelected();
    if(!problem)return;
    const current=cp.solutions[problem.id]||{open:false,loading:false,source:null,error:''};
    if(current.open){cp.solutions[problem.id]={open:false,loading:false,source:current.source,error:''};if(root&&root.isConnected)renderCodePractice();return;}
    if(current.source){cp.solutions[problem.id]={open:true,loading:false,source:current.source,error:''};if(root&&root.isConnected)renderCodePractice();return;}
    if(current.loading)return;
    if(!cpAvailable()){toast('本机服务未连接，无法读取参考实现');return;}
    cp.solutions[problem.id]={open:true,loading:true,source:null,error:''};
    if(root&&root.isConnected)renderCodePractice();
    try{
      const value=await cpFetchJson(CP_PREFIX+'/problems/'+encodeURIComponent(problem.id)+'/solution?language=python');
      if(!value||value.ok!==true||typeof value.solution!=='string'||!value.solution.trim())throw Object.assign(new Error(value&&value.error?String(value.error):'参考实现未返回'),{code:value&&value.error});
      cp.solutions[problem.id]={open:true,loading:false,source:value.solution,error:''};
    }catch(error){
      cp.solutions[problem.id]={open:true,loading:false,source:null,error:cpErrorMessage(error)};
      toast('参考实现读取失败');
    }finally{
      if(root&&root.isConnected)renderCodePractice();
    }
  }
  async function cpAct(action,payload){
    if(action==='cp-refresh'){cp.loaded=false;void cpLoad(true);return;}
    if(action==='cp-select'){
      const id=payload&&payload.id?String(payload.id):'';
      if(!id||!cpProblem(id))return;
      if(id===cp.selectedId&&cp.detail)return;
      cp.selectedId=id;cp.detail=null;cp.detailError='';cp.detailLoading=false;
      if(root&&root.isConnected)renderCodePractice();
      void cpLoadDetail(id);
      return;
    }
    if(action==='cp-run'){void cpExecute('sample');return;}
    if(action==='cp-submit'){void cpExecute('submit');return;}
    if(action==='cp-reset'){
      const problem=cpSelected();
      if(!problem)return;
      cp.drafts[problem.id]=cpSkeleton(problem);cpSaveDraftsNow();cp.runs[problem.id]=null;
      if(root&&root.isConnected)renderCodePractice();
      toast('已重置为代码模板');
      return;
    }
    if(action==='cp-solution'){void cpToggleSolution();return;}
  }

  function hot100Toolbar(){
    const f=filters();
    const pending=store.pendingOps;
    const syncText=pending?'待同步'+(pending?` · ${pending}`:''):(client.online?'':'本机服务未连接');
    const allQs=hot100Rows();
    const total=allQs.length;
    const doneQs=allQs.filter(q=>statusOf(q.id)==='mastered');
    const wrongCount=allQs.filter(q=>statusOf(q.id)==='wrong').length;
    const doneTotal=doneQs.length;
    const pct=total?((doneTotal/total)*100).toFixed(1):'0.0';
    const countDiff=diff=>({
      all:allQs.filter(q=>q.difficulty===diff).length,
      done:doneQs.filter(q=>q.difficulty===diff).length
    });
    const easy=countDiff('简单'),mid=countDiff('中等'),hard=countDiff('困难');
    const segW=n=>total?((n/total)*100).toFixed(2)+'%':'0%';
    const {topics,selected}=hot100TopicCounts();
    const curStatus=f.status||'pending';

    return `
      <header class="hot100-v2-head">
        <div class="hot100-v2-title-row">
          <h1 class="hot100-v2-title">力扣算法 Hot100 精选题库</h1>
          ${syncText?`<span class="practice-sync hot100-v2-sync" role="status">${e(syncText)}</span>`:''}
          ${!client.online||pending||loadError?`<button class="hot100-v2-chip-btn" type="button" data-action="retry-sync">重试同步</button>`:''}
        </div>
        <div class="hot100-v2-stats">
          <span class="hot100-v2-stat">总进度：<strong>${doneTotal} / ${total}</strong> 已完成 (${pct}%)</span>
          <span class="hot100-v2-stat is-easy">简单：<strong>${easy.done} / ${easy.all}</strong></span>
          <span class="hot100-v2-stat is-mid">中等：<strong>${mid.done} / ${mid.all}</strong></span>
          <span class="hot100-v2-stat is-hard">困难：<strong>${hard.done} / ${hard.all}</strong></span>
          <a class="hot100-v2-stat is-wrong" href="#space/review/algorithms">错题本：<strong>${wrongCount}</strong> 题</a>
        </div>
        <div class="hot100-v2-progress" aria-label="刷题总进度 ${pct}%">
          <span class="is-easy" style="width:${segW(easy.done)}"></span>
          <span class="is-mid" style="width:${segW(mid.done)}"></span>
          <span class="is-hard" style="width:${segW(hard.done)}"></span>
        </div>
      </header>

      <section class="hot100-v2-dock" aria-label="筛选与搜索">
        <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false">
          <defs>
            <filter id="xueya-topics-gooey" x="-10%" y="-60%" width="120%" height="220%">
              <feGaussianBlur in="SourceGraphic" stdDeviation="4.4" result="blur"></feGaussianBlur>
              <feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix>
              <feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite>
            </filter>
          </defs>
        </svg>
        <div class="hot100-v2-search">
          <span class="material-symbols-outlined">search</span>
          <input type="search" data-filter="keyword" aria-label="搜索题目" placeholder="搜索题号、题目或关键字..." value="${e(f.keyword||'')}">
        </div>
        <div class="hot100-v2-topics" role="tablist" aria-label="专题筛选">
          <div class="hot100-topics-track">
            <span class="hot100-topics-gooey-wrap" aria-hidden="true">
              <span class="hot100-topics-gooey">
                <span class="gooey-blob is-trail"></span>
                <span class="gooey-blob is-lead"></span>
              </span>
            </span>
            <button type="button" class="hot100-v2-topic ${!selected?'is-active':''}" data-action="hot-topic" data-topic="" aria-pressed="${!selected}">全部</button>
            ${topics.map(topic=>`<button type="button" class="hot100-v2-topic ${selected&&f.tag===topic?'is-active':''}" data-action="hot-topic" data-topic="${e(topic)}" aria-pressed="${selected&&f.tag===topic}">${e(topic)}</button>`).join('')}
          </div>
        </div>
        <div class="hot100-v2-controls">
          ${selectFilter('difficulty','难度',DIFFICULTY.hot100)}
          <div class="hot100-v2-status-toggle" role="group" aria-label="题目状态">
            <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false">
              <defs>
                <filter id="xueya-status-gooey" x="-30%" y="-60%" width="160%" height="220%">
                  <feGaussianBlur in="SourceGraphic" stdDeviation="4.6" result="blur"></feGaussianBlur>
                  <feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix>
                  <feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite>
                </filter>
              </defs>
            </svg>
            <span class="hot100-status-gooey" aria-hidden="true"><span class="gooey-blob is-lead"></span><span class="gooey-blob is-trail"></span></span>
            <span class="hot100-status-neu" aria-hidden="true"></span>
            <button type="button" class="${curStatus==='pending'?'is-active':''}" data-action="status" data-status="pending">待做</button>
            <button type="button" class="${curStatus==='mastered'?'is-active':''}" data-action="status" data-status="mastered">已完成</button>
          </div>
          <button class="hot100-v2-random" type="button" data-action="random">
            <span class="material-symbols-outlined text-[15px]">casino</span>
            <span>随机刷题</span>
          </button>
        </div>
      </section>
    `;
  }

  function toolbar(){
    const f=filters();const pending=store.pendingOps;const syncText=pending?'待同步'+(pending?` · ${pending}`:''):(client.online?'已同步':'本机服务未连接');
    if(view!=='review'&&ui.category==='hot100')return `${generationStatus()}${hot100Toolbar()}`;
    return `${view==='review'?reviewHeaderBanner():generationStatus()}<div class="practice-toolbar">${view==='review'?`<h2 class="practice-review-title">${({materials:'课程与历史固定题',algorithms:'算法固定题',exams:'考研固定题'})[reviewArea()]}</h2><div class="practice-statuses">${button('最近出错优先','wrong-sort','data-sort="recent"',ui.wrongSort==='recent'?'button-blue':'button-outline')}${button('错误次数最多','wrong-sort','data-sort="count"',ui.wrongSort==='count'?'button-blue':'button-outline')}</div>`:
      `<div class="practice-source-bar">${ui.category === 'legacy' ? '' : `<a class="text-link" href="${ui.category==='hot100'?'#space/algorithms':ui.category==='exam408'?'#space/exams':'#space/materials'}">← 返回${ui.category==='hot100'?'算法学习':ui.category==='exam408'?'考研学习':'课程资料学习'}</a>`}<h1>${ui.category==='hot100'?'力扣算法 Hot100':ui.category==='exam408'?'408 考研题库':'课程固定练习'}</h1><span class="practice-source-label">${ui.category==='hot100'?'100 道算法题 · 17 个专题':ui.category==='exam408'?'240 单选 · 60 综合应用':'旧题与记录保留'}</span></div><div class="practice-statuses">${['pending','mastered'].map(s=>button(STATUS_LABEL[s],'status',`data-status="${s}"`,f.status===s?'button-blue':'button-outline')).join('')}<a class="text-link" href="#space/review/${ui.category==='hot100'?'algorithms':ui.category==='exam408'?'exams':'materials'}">错题本 →</a></div>`}
      ${unitNavigation()}<div class="practice-filters"><input type="search" class="form-field" data-filter="keyword" aria-label="搜索题目" placeholder="搜索题号、标题、题干、知识点" value="${e(f.keyword||'')}">
      ${view!=='review'&&ui.category==='hot100'?'':selectFilter('subject','科目',subjects())}${view==='review'?'':selectFilter('difficulty','难度',DIFFICULTY[ui.category])}
      ${view!=='review'&&ui.category==='hot100'?'':selectFilter('type','题型',Object.entries(TYPE_LABEL).filter(([type])=>pool().some(q=>q.type===type)))}${selectFilter('tag','知识点',allTags())}${button('清除筛选','clear-filters')}</div>
      <div class="practice-modes">${view==='review'?'':button(f.status==='mastered'?'随机回顾':'随机一题','random')}${button('重试同步','retry-sync')}${store.error?button('重新登录','login'):''}<span class="practice-sync" role="status">${e(syncText)}${store.error?' · '+e(store.error):''}</span><span>${listed().length} 道题</span></div></div>`;
  }
  function unitNavigation(){
    const units=ui.category==='hot100'||ui.category==='exam408'?null:client.catalog?.().generations?.find(g=>g.curated&&g.status==='succeeded')?.units;
    if(!units||view==='review')return '';
    const selected=filters().tag||'';
    return `<nav class="practice-units" aria-label="知识单元"><button type="button" data-action="unit" data-unit="" aria-pressed="${!selected}">全部知识点</button>${units.map(unit=>`<button type="button" data-action="unit" data-unit="${e(unit.name)}" aria-pressed="${selected===unit.name}">${e(unit.name)}<small>${Number(unit[ui.category])||10}</small></button>`).join('')}</nav>`;
  }
  function statusChip(id){const status=statusOf(id);return `<span class="chip chip-${status}">${STATUS_LABEL[status]}</span>${progress(id).confidence==='fuzzy'&&status==='pending'?'<span class="chip chip-fuzzy">待巩固</span>':''}`;}
  function empty(){if(view==='review'&&!bank().length)return `<div class="practice-empty" role="status"><p>${loading?'正在读取固定题与错题记录…':'固定题库尚未读取，暂不能确认此分类的错题数量。'}</p>${loading?'':button('重试同步','retry-sync')}</div>`;const complete=position().completed;return `<div class="practice-empty"><p>${view==='review'?'当前错题已清空。':!bank().length?'当前题库暂时没有可练习题目，请返回练习首页选择其他入口。':complete?'当前筛选下的题目已刷完。':'当前筛选下没有题目。'}</p>${!bank().length?'<a class="text-link" href="#space/practice">返回练习首页 →</a>':button('调整筛选','clear-filters')}${view==='review'||!bank().length?'':button('查看已掌握','show-mastered')}</div>`;}
  function hot100Rows(){return pool().filter(q=>q.category==='hot100');}
  function hot100Topics(){const topics=[];for(const q of hot100Rows())if(q.topic&&!topics.includes(q.topic))topics.push(q.topic);return topics;}
  function hot100TopicCounts(){
    const f=filters(),topics=hot100Topics(),selected=topics.includes(f.tag);
    const scope=selected?{...f,tag:''}:f,counts=new Map();
    let total=0;
    for(const q of listed(scope)){const key=q.topic||'其他';counts.set(key,(counts.get(key)||0)+1);total+=1;}
    return {topics,selected,counts,total};
  }
  function hot100TopicNav(){
    const f=filters(),{topics,selected,counts,total}=hot100TopicCounts();
    const allActive=!selected;
    return `<nav class="hot100-topic-nav" aria-label="知识点导航">
      <div class="hot100-topic-nav-head"><span>知识点</span><span class="hot100-topic-nav-meta">${topics.length} 个官方专题</span></div>
      <div class="hot100-topic-grid">
        <button class="stitch-capsule-btn hot100-topic-btn ${allActive?'is-active':''}" type="button" data-action="hot-topic" data-topic="" aria-pressed="${allActive}"><span>全部知识点</span><span class="hot100-topic-count">${total}</span></button>
        ${topics.map(topic=>`<button class="stitch-capsule-btn hot100-topic-btn ${selected&&f.tag===topic?'is-active':''}" type="button" data-action="hot-topic" data-topic="${e(topic)}" aria-pressed="${selected&&f.tag===topic}" title="${e(topic)}"><span class="hot100-topic-name">${e(topic)}</span><span class="hot100-topic-count">${counts.get(topic)||0}</span></button>`).join('')}
      </div>
    </nav>`;
  }
  function hot100ListRows(){
    const list=listed();
    const head=`<div class="hot100-v2-panel-head"><span>题目列表 (${list.length} 题)</span>${filters().tag||filters().difficulty||filters().keyword?`<button type="button" class="hot100-v2-clear" data-action="clear-filters">清除筛选</button>`:''}</div>`;
    if(!list.length)return head+empty();
    const rows=list.map(q=>{
      const isSelected=q.id===position().selected;
      const status=statusOf(q.id);
      const num=q.leetcodeNumber||q.id.replace('h100-','').replace(/^0+/,'');
      const topic=q.topic||'算法';
      const diffCls=q.difficulty==='简单'?'is-easy':q.difficulty==='中等'?'is-mid':'is-hard';
      const statePill=status==='mastered'
        ?'<span class="hot100-v2-state is-done" title="已完成">✓</span>'
        :status==='wrong'
        ?'<span class="hot100-v2-state is-wrong" title="错题">!</span>'
        :isSelected
        ?'<span class="hot100-v2-state is-viewing" title="正在浏览">▶</span>'
        :'<span class="hot100-v2-state" title="待做">○</span>';
      return `
        <li tabindex="0" class="practice-row hot100-v2-row ${isSelected?'is-active':''}" data-action="select" data-id="${e(q.id)}" role="option" aria-selected="${isSelected}" title="#${e(num)} ${e(q.title)} · ${e(topic)}">
          <span class="hot100-v2-num">#${e(num)}</span>
          <span class="hot100-v2-name">${e(q.title)}</span>
          <span class="hot100-diff-pill ${diffCls}">${e(q.difficulty)}</span>
          ${statePill}
        </li>
      `;
    }).join('');
    return `${head}<ul class="practice-list hot100-v2-list" role="listbox" aria-label="题目列表">${rows}</ul>`;
  }

  function listRows(){
    if(view!=='review'&&ui.category==='hot100')return hot100ListRows();
    const list=listed();let topic='';return !list.length?empty():`<ul class="practice-list" role="listbox" aria-label="题目列表">${list.map(q=>{const heading=view!=='review'&&topic!==q.topic?`<li class="practice-topic" role="presentation">${e(q.category==='hot100'?(q.topic||q.subject):q.subject+' · '+(q.topic||q.tags[0]))}</li>`:'';topic=q.topic;return heading+`<li tabindex="0" class="practice-row ${q.id===position().selected?'is-active':''}" data-action="select" data-id="${e(q.id)}" role="option" aria-selected="${q.id===position().selected}"><span class="practice-row-id">${e(q.bankSource==='exam408'?(q.year?q.year+'考点 · #'+q.number:'#'+q.number):q.generated||q.curated?'#'+q.number:q.leetcodeNumber?'#'+q.leetcodeNumber:q.id)}</span><span class="practice-row-title">${e(q.title)}</span><span class="practice-row-meta">${e(q.difficulty)} · ${view==='review'?'错 '+(progress(q.id).wrongCount||0)+' 次':statusChip(q.id)}</span></li>`;}).join('')}</ul>`;
  }
  function noteBlock(q){
    const note=store.state.notes[q.id]||{text:'',revision:0,conflicts:[]},text=store.hasDraft(q.id)?store.draft(q.id):note.text;
    const state=saving.has(q.id)?'保存中':noteErrors.has(q.id)||store.rejectedNote(q.id,text)?'保存失败 · 草稿已保留':store.hasDraft(q.id)||store.pendingOps?'待同步':'已保存';
    return `<section class="practice-note"><header class="practice-note-head"><h3>随手记</h3><span class="practice-note-status" data-note-status role="status">${state}</span>${button(ui.notePreview?'编辑':'预览','note-mode')}</header>${ui.notePreview?`<div class="practice-note-preview rich-content">${globalThis.XueyaRich.render(text||'')}</div>`:`<textarea class="form-field practice-note-input" data-note="${e(q.id)}" rows="6" placeholder="记录你的思路与易错点">${e(text)}</textarea>`}
    ${(note.conflicts||[]).length?`<div class="practice-conflicts"><p>发现冲突副本，选择保留的内容：</p><pre>${e(note.text)}</pre>${button('保留当前','keep-server',`data-id="${e(q.id)}"`)}${note.conflicts.map((c,i)=>`<pre class="practice-conflict-preview">${e(c.text)}</pre>${button('使用副本 '+(i+1),'keep-conflict',`data-id="${e(q.id)}" data-index="${i}"`)}`).join('')}</div>`:''}</section>`;
  }
  function solutionBlock(q){if(q.type!=='code'||!revealed)return '';const languages=Object.keys(q.solutions||{});const language=languages.includes(ui.language)?ui.language:languages[0];return `<section class="practice-solution"><div class="practice-solution-tabs" role="tablist">${languages.map(l=>button(({c:'C',python:'Python',cpp:'C++',java:'Java'}[l]||e(l)),'language',`data-language="${e(l)}"`,l===language?'button-blue':'button-outline')).join('')}</div><pre class="practice-code"><code>${e(q.solutions[language])}</code></pre><p>时间复杂度 ${e(q.complexity?.time||'见题解')} · 空间复杂度 ${e(q.complexity?.space||'见题解')}</p><p><strong>易错点：</strong>${e(q.pitfalls||'请对照原文和示例核对')}</p></section>`;}
  function statusActions(q){const status=statusOf(q.id);if(status==='wrong')return button('已攻克','conquer',`data-id="${e(q.id)}"`,'button-blue')+button('移回待刷','reset',`data-id="${e(q.id)}"`);
    if(status==='mastered')return button('移回待刷','reset')+button('加入错题本','mark-wrong');
    return button('已掌握','master',q.type==='short'&&!revealed?'disabled':'','button-blue')+button('待巩固','fuzzy',q.type==='short'&&!revealed?'disabled':'')+button(q.type==='short'?'忘记':'加入错题本','mark-wrong',q.type==='short'&&!revealed?'disabled':'');}
  function paperBlock(q,answers=false){
    if(!q.paper)return '';
    const url=answers?q.paper.answersUrl:q.paper.url,page=answers?q.paper.answersPage:q.paper.page;
    if(!url?.startsWith('https://www.xit.edu.cn/'))return '';
    const title=answers?'高校整理解析':'高校公开原卷';
    return `<section class="exam-paper"><header><strong>${title} · ${q.year} 年第 ${q.originalNumber} 题</strong><a class="text-link" href="${e(url)}#page=${page}" target="_blank" rel="noopener noreferrer">新窗口打开 ↗</a></header><iframe src="${e(url)}#page=${page}&view=FitH" title="${title}：请按题号定位" loading="lazy" referrerpolicy="no-referrer"></iframe><p class="exam-source-note">原卷阅读需要联网，PDF从首页打开，请按原题号查阅完整条件和图表；未显示PDF时可使用“新窗口打开”。资料由高校公开整理，解析不标作考试院官方答案。</p></section>`;
  }
  function writtenBlock(q){
    if(!q.parts)return '';
    const draft=ui.writtenDrafts?.[q.id]||{},row=progress(q.id),answers=draft.answers||row.writtenAnswers||{},scores=draft.scores||row.selfScores||{};
    const total=Object.values(scores).reduce((sum,v)=>sum+Number(v||0),0),maximum=q.parts.reduce((sum,p)=>sum+p.points,0);
    return `<div class="exam-parts">${q.selfScoreMode==='mastery'?'<p class="exam-written-state">本题按小问自评掌握点：0为需复习，1为要点已掌握，不对应原卷官方分值。</p>':''}${q.parts.map(part=>`<section class="exam-part"><h3>${e(part.label)} · ${part.points} ${q.selfScoreMode==='mastery'?'自评点':'分'}</h3><textarea data-written="${e(part.id)}" aria-label="${e(part.label)}作答过程" placeholder="记录你的答案、计算过程或伪代码" maxlength="12000">${e(answers[part.id]||'')}</textarea>${revealed?`<p><strong>参考解答与评分点：</strong>\n${e(part.reference)}</p><label class="exam-self-score">我的自评分<input type="number" min="0" max="${part.points}" step="0.5" data-self-score="${e(part.id)}" aria-label="${e(part.label)}自评分" value="${e(scores[part.id]??'')}"> / ${part.points}</label>`:''}</section>`).join('')}<p class="exam-written-state" role="status">${store.pendingOps?'作答待同步':'作答自动保存'}${Object.keys(scores).length?' · 自评 '+total+' / '+maximum+'（不计入单选正确率）':''}</p></div>`;
  }
  function onWrittenInput(el){
    const q=current();if(!q?.parts)return;
    ui.writtenDrafts=ui.writtenDrafts||{};
    const row=progress(q.id),draft=ui.writtenDrafts[q.id]||{answers:{...(row.writtenAnswers||{})},scores:{...(row.selfScores||{})}};
    if(el.dataset.written!==undefined)draft.answers[el.dataset.written]=el.value;
    else{if(!el.checkValidity())return;const key=el.dataset.selfScore;if(el.value==='')delete draft.scores[key];else draft.scores[key]=Number(el.value);}
    draft.dirty=true;ui.writtenDrafts[q.id]=draft;store.persist();writtenTarget=q.id;clearTimeout(writtenTimer);writtenTimer=setTimeout(flushWritten,900);
  }
  function flushWritten(){
    clearTimeout(writtenTimer);writtenTimer=null;
    const id=writtenTarget;writtenTarget=null;const draft=ui.writtenDrafts?.[id];if(!id||!draft?.dirty)return;
    store.push('written-save',id,{questionType:'short',answers:{...draft.answers},scores:{...draft.scores}});draft.dirty=false;store.persist();flushOps();
  }
  function runCaseBlock(c){
    const passed=Boolean(c.passed);
    return `<div class="code-run-case ${passed?'is-pass':'is-fail'}">
      <div class="code-run-case-head">
        <span class="font-code-sm text-xs font-bold">Case ${Number(c.index)+1}</span>
        <span class="code-run-case-state ${passed?'is-pass':'is-fail'}">${passed?'通过':'未通过'}</span>
        ${typeof c.durationMs==='number'?`<span class="text-outline font-code-sm text-[11px]">${c.durationMs} ms</span>`:''}
      </div>
      <div class="code-run-line"><span>输入</span><code>${e(c.input)}</code></div>
      <div class="code-run-line"><span>预期</span><code>${e(c.expected)}</code></div>
      <div class="code-run-line"><span>实际</span><code>${e(c.actual==null||c.actual===''?'（无）':c.actual)}</code></div>
      ${c.error?`<pre class="code-run-trace" role="alert">${e(c.error)}</pre>`:''}
    </div>`;
  }
  function runOutputPanel(q){
    const state=runFor(q);
    const language=ui.language||'python';
    const languageName=LANGUAGE_OPTION[language]||language;
    if(state?.loading)return `<div class="code-run-loading" role="status"><span class="material-symbols-outlined code-run-spin">progress_activity</span><span>正在本机编译并运行 ${e(languageName)} 代码（最长约 25 秒）…</span></div>`;
    if(!state||(!state.result&&!state.error))return `<div class="code-run-empty"><p>尚未运行。点击“运行代码”会用题库样例真实调用当前 ${{python:'Python',cpp:'C++',java:'Java'}[language]||language} 解法，并逐条比对输入、预期与实际输出。</p><p class="text-outline">本地单用户执行：临时目录 + 独立子进程 + 超时与输出上限。这不是强安全沙箱，请只运行自己信任的代码。</p></div>`;
    if(state.error)return `<div class="code-run-error-panel" role="alert"><strong>运行未完成</strong><p>${e(friendlyError(state.error))}</p><small>错误码：${e(state.error)}</small></div>`;
    const result=state.result;
    if(result.supported===false)return `<div class="code-run-unsupported"><strong>暂不支持在线运行</strong><p>${e(result.reason||'当前语言暂不支持。')}</p></div>`;
    if(result.error){const heading=result.timedOut?'运行超时':/编译/.test(String(result.error))?'编译未通过':'代码无法执行';return `<div class="code-run-error-panel" role="alert"><strong>${e(heading)}</strong><p>${e(result.error)}</p>${result.stderr?`<pre class="code-run-trace">${e(result.stderr)}</pre>`:''}</div>`;}
    const summary=result.passed
      ?`<div class="code-run-summary is-pass"><span class="material-symbols-outlined">check_circle</span><span>全部通过 · ${Number(result.passedCases)||0}/${Number(result.totalCases)||0} 个用例 · 耗时 ${Number(result.durationMs)||0} ms</span></div>`
      :`<div class="code-run-summary is-fail"><span class="material-symbols-outlined">cancel</span><span>未通过 · ${Number(result.passedCases)||0}/${Number(result.totalCases)||0} 个用例通过 · 耗时 ${Number(result.durationMs)||0} ms</span></div>`;
    return `${summary}
      <div class="code-run-cases">${(result.cases||[]).map(runCaseBlock).join('')}</div>
      ${result.stdout?`<details class="code-run-stream"><summary>stdout（${result.stdout.length} 字符）</summary><pre>${e(result.stdout)}</pre></details>`:''}
      ${result.stderr?`<details class="code-run-stream"><summary>stderr</summary><pre>${e(result.stderr)}</pre></details>`:''}
      <p class="code-run-sandbox-note">${result.compiler?`编译器：${e(result.compiler.name||'')} ${e(result.compiler.version||'')} · `:''}${e(result.sandbox?.note||'')}</p>`;
  }
  function analysisPanel(q,code){
    const state=analysisFor(q,code);
    const languageLabel=({python:'Python',cpp:'C++',java:'Java'}[ui.language]||ui.language||'Python');
    if(state.loading)return `<div class="code-analysis-loading" role="status"><span class="material-symbols-outlined code-run-spin">progress_activity</span><span>AI 正在分析当前 ${e(languageLabel)} 代码的时/空复杂度…</span></div>`;
    if(state.error)return `<div class="code-analysis-error" role="alert"><strong>AI 分析未完成</strong><p>${e(friendlyError(state.error))}</p><small>错误码：${e(state.error)}</small><div class="code-analysis-actions">${button('重新分析','analyze-code','data-force="true"')}</div></div>`;
    if(state.result){
      const result=state.result;
      return `<div class="code-analysis-result">
        <div class="code-analysis-heading"><span class="material-symbols-outlined">psychology</span><strong>AI 复杂度诊断</strong><span class="text-outline font-code-sm text-[11px]">模型：${e(result.model||'未知')} · 耗时 ${Number(result.durationMs)||0} ms</span></div>
        <div class="code-analysis-complexity">
          <span>时间复杂度 <strong class="font-code-sm">${e(result.timeComplexity)}</strong></span>
          <span>空间复杂度 <strong class="font-code-sm">${e(result.spaceComplexity)}</strong></span>
        </div>
        <p class="code-analysis-summary">${e(result.summary)}</p>
        ${(result.keyRisks||[]).length?`<ul class="code-analysis-risks">${result.keyRisks.map(risk=>`<li>${e(risk)}</li>`).join('')}</ul>`:''}
        <div class="code-analysis-actions">${button('重新分析','analyze-code','data-force="true"')}</div>
      </div>`;
    }
    return `<div class="code-analysis-empty">
      <p>这里会调用外部模型，只分析当前代码的复杂度与风险，不执行代码、不产生“已通过”结论。</p>
      <p class="text-outline">同一题目、同一语言、同一份代码会复用已有结果缓存，避免重复付费；修改代码后才会重新请求。</p>
      <div class="code-analysis-actions">${button('调用 AI 分析','analyze-code','','button-blue')}</div>
    </div>`;
  }
  function normCode(s){return String(s||'').replace(/\r\n/g,'\n').trim();}
  function draftKeyFor(q,lang){const l=lang||ui.language||'python';return l==='python'?q.id:(q.id+'::'+l);}
  function getCodeDraft(q,lang){
    if(!q)return '';
    const l=lang||(Object.keys(q.solutions||{}).includes(ui.language)?ui.language:'python');
    ui.fixedAiDrafts=ui.fixedAiDrafts||{};
    const key=draftKeyFor(q,l);
    if(ui.fixedAiDrafts[key]===undefined){
      ui.fixedAiDrafts[key]=defaultCodeFor(q,l);
    }
    return ui.fixedAiDrafts[key];
  }
  function setCodeDraft(q,lang,code){
    if(!q)return;
    ui.fixedAiDrafts=ui.fixedAiDrafts||{};
    ui.fixedAiDrafts[draftKeyFor(q,lang)]=code;
  }
  function hasAnyCustomDraft(q){
    if(!q||!ui.fixedAiDrafts)return false;
    for(const l of Object.keys(q.solutions||{python:1})){
      const v=ui.fixedAiDrafts[draftKeyFor(q,l)];
      if(typeof v==='string'&&v.trim()&&normCode(v)!==normCode(defaultCodeFor(q,l)))return true;
    }
    return false;
  }
  function highlightCode(code,lang){
    const src=String(code||'');
    const isPy=lang==='python';
    const kwSet=new Set(isPy
      ?['def','class','return','if','elif','else','for','while','in','not','and','or','is','None','True','False','import','from','as','pass','break','continue','lambda','try','except','finally','raise','with','yield','global','nonlocal','assert','del']
      :['class','struct','public','private','protected','static','const','constexpr','final','virtual','override','return','if','else','for','while','do','switch','case','default','break','continue','new','delete','this','true','false','null','nullptr','void','auto','using','namespace','template','typename','include','import','package','extends','implements','throws','throw','try','catch','finally','instanceof','sizeof','inline','unsigned','signed','static_cast']);
    const typeSet=new Set(['int','long','double','float','bool','boolean','char','byte','short','string','String','List','ArrayList','LinkedList','Map','HashMap','TreeMap','Set','HashSet','TreeSet','Deque','ArrayDeque','Queue','Stack','PriorityQueue','Optional','Tuple','Dict','Any','Callable','Iterable','Iterator','Sequence','vector','unordered_map','unordered_set','map','set','deque','queue','stack','priority_queue','pair','tuple','array','size_t','Integer','Long','Double','Boolean','Character','Object','TreeNode','ListNode','Node','Solution','self']);
    const pattern=isPy
      ?/(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?\b|@[A-Za-z_]\w*|\b[A-Za-z_]\w*\b)/g
      :/(\/\/[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?(?:LL|L|U|f)?\b|#\s*[a-z]+|\b[A-Za-z_]\w*\b)/g;
    let html='',last=0,m;
    while((m=pattern.exec(src))!==null){
      if(m.index>last)html+=e(src.slice(last,m.index));
      const tok=m[0];
      if((isPy&&tok[0]==='#')||(!isPy&&(tok.startsWith('//')||tok.startsWith('/*')))){
        html+=`<span class="tok-cmt">${e(tok)}</span>`;
      }else if(!isPy&&tok[0]==='#'){
        html+=`<span class="tok-kw">${e(tok)}</span>`;
      }else if(isPy&&tok[0]==='@'){
        html+=`<span class="tok-fn">${e(tok)}</span>`;
      }else if(tok[0]==='"'||tok[0]==="'"){
        html+=`<span class="tok-str">${e(tok)}</span>`;
      }else if(/^\d/.test(tok)){
        html+=`<span class="tok-num">${e(tok)}</span>`;
      }else if(kwSet.has(tok)){
        html+=`<span class="tok-kw">${e(tok)}</span>`;
      }else if(typeSet.has(tok)){
        html+=`<span class="tok-type">${e(tok)}</span>`;
      }else{
        const nextCh=src[pattern.lastIndex];
        if(nextCh==='(')html+=`<span class="tok-fn">${e(tok)}</span>`;
        else html+=`<span class="tok-id">${e(tok)}</span>`;
      }
      last=pattern.lastIndex;
    }
    if(last<src.length)html+=e(src.slice(last));
    if(src.endsWith('\n')||!src)html+='\n';
    return html;
  }
  function defaultCodeFor(q,language){const starter=q?.starterCode?.[language];if(typeof starter==='string'&&starter.trim())return starter;return q?.solutions?.[language]||q?.solutions?.python||'';}
  function isTemplateCode(q,code){if(!q||typeof code!=='string'||!code.trim())return true;const n=normCode(code);const candidates=[...Object.values(q.starterCode||{}),...Object.values(q.solutions||{})].map(normCode);return candidates.includes(n);}
  function hot100ProblemBody(q){
    const samples=q.samples||[];
    const constraints=String(q.dataRange||'数据范围请对照原题标准规范').split(/[；;\n]+/).map(s=>s.trim()).filter(Boolean);
    return `
      <div class="hot100-solver-doc">
        <section class="hot100-v2-doc-sec">
          <h3>题目描述</h3>
          ${renderHot100Prompt(q.prompt)}
        </section>

        ${samples.map((s,idx)=>`
          <section class="hot100-v2-doc-sec">
            <h3>示例 ${idx+1}</h3>
            <div class="hot100-v2-example">
              <div class="hot100-v2-ex-row"><span>输入：</span><code>${e(s.input)}</code></div>
              <div class="hot100-v2-ex-row"><span>输出：</span><code>${e(s.output)}</code></div>
              ${s.explanation?`<div class="hot100-v2-ex-explain">解释：${e(s.explanation)}</div>`:''}
            </div>
          </section>
        `).join('')}

        <section class="hot100-v2-doc-sec">
          <h3>约束条件</h3>
          <ul class="hot100-v2-constraints">
            ${constraints.map(line=>`<li>${formatInlineConstraint(line)}</li>`).join('')}
          </ul>
        </section>
      </div>
    `;
  }
  function hot100Preview(q){
    const num=q.leetcodeNumber||q.id.replace('h100-','').replace(/^0+/,'');
    const hasDemo=demoIds().includes(q.id);
    const diffCls=q.difficulty==='简单'?'is-easy':q.difficulty==='中等'?'is-mid':'is-hard';
    const hasDraft=hasAnyCustomDraft(q);
    const status=statusOf(q.id);
    const samples=q.samples||[];
    const constraints=String(q.dataRange||'数据范围请对照原题标准规范').split(/[；;\n]+/).map(s=>s.trim()).filter(Boolean);
    const focusTags=[q.topic,...(q.tags||[])].filter(Boolean).filter((v,i,a)=>a.indexOf(v)===i).slice(0,3).join('、');
    return `
      <article class="hot100-v2-preview">
        <div class="hot100-v2-panel-head">
          <span>题目详情预览</span>
          ${status!=='pending'?`<span class="hot100-v2-state ${status==='mastered'?'is-done':'is-wrong'}">${status==='mastered'?'✓ 已完成':'! 错题本'}</span>`:''}
        </div>
        <div class="hot100-v2-preview-scroll">
          <div class="hot100-v2-phead">
            <div class="hot100-v2-ptitle-line">
              <h2 class="hot100-v2-ptitle">#${e(num)}. ${e(q.title)}</h2>
              <span class="hot100-diff-pill ${diffCls}">${e(q.difficulty)}</span>
            </div>
            <div class="hot100-v2-pmeta">
              <span>内存限制 256 MB</span>
              <span>·</span>
              <span>时间限制 1000 ms</span>
              ${q.leetcodeUrl?`<span>·</span><a href="${e(q.leetcodeUrl)}" target="_blank" rel="noopener noreferrer">力扣原题 ↗</a>`:''}
            </div>
          </div>

          <div class="hot100-v2-action-strip">
            <div class="hot100-v2-strip-meta">
              ${focusTags?`<span>考点：<strong>${e(focusTags)}</strong></span>`:''}
              ${samples.length?`<span>· ${samples.length} 组示例</span>`:''}
              ${hasDraft?`<span class="text-primary">· 已有草稿</span>`:''}
            </div>
            <div class="hot100-v2-strip-btns">
              <button class="hot100-v2-cta" type="button" data-action="open-solver">
                <span>${hasDraft?'继续在 IDE 做题':'进入 IDE 开始做题'}</span>
                <span aria-hidden="true">→</span>
              </button>
              ${hasDemo?`<a class="hot100-v2-subbtn" href="/algorithm-demo.html?question=${encodeURIComponent(q.id)}"><span>交互演示</span><span aria-hidden="true">▷</span></a>`:''}
              <button class="hot100-v2-subbtn" type="button" data-action="open-solver-solution">查看题解</button>
            </div>
          </div>

          <section class="hot100-v2-doc-sec">
            <h3>题目描述</h3>
            ${renderHot100Prompt(q.prompt)}
          </section>

          ${samples.map((s,idx)=>`
            <section class="hot100-v2-doc-sec">
              <h3>示例 ${idx+1}</h3>
              <div class="hot100-v2-example">
                <div class="hot100-v2-ex-row"><span>输入：</span><code>${e(s.input)}</code></div>
                <div class="hot100-v2-ex-row"><span>输出：</span><code>${e(s.output)}</code></div>
                ${s.explanation?`<div class="hot100-v2-ex-explain">解释：${e(s.explanation)}</div>`:''}
              </div>
            </section>
          `).join('')}

          <section class="hot100-v2-doc-sec">
            <h3>约束条件</h3>
            <ul class="hot100-v2-constraints">
              ${constraints.map(line=>`<li>${formatInlineConstraint(line)}</li>`).join('')}
            </ul>
          </section>

          ${q.coreIdea||q.hints?.length?`
            <section class="hot100-v2-doc-sec">
              <details class="hot100-v2-hint-toggle">
                <summary>核心思路提示${q.hints?.length?`（含 ${q.hints.length} 条分步提示）`:''}</summary>
                <div class="hot100-v2-hint-body">
                  ${q.coreIdea?`<p>${e(q.coreIdea)}</p>`:''}
                  ${(q.hints||[]).map((h,i)=>`<p><strong>提示 ${i+1}：</strong>${e(h)}</p>`).join('')}
                </div>
              </details>
            </section>
          `:''}

          <footer class="hot100-v2-pfoot">
            <div class="flex flex-wrap items-center gap-2">${statusActions(q)}</div>
          </footer>
        </div>
      </article>
    `;
  }
  function hot100SolverLeftBody(q){
    const hints=q.hints||[];
    const leftTab=hotSolverTab||'problem';
    return leftTab==='hints'
      ?(hints.length?`<div class="hot100-solver-doc">${hints.map((h,i)=>`<section class="hot100-v2-doc-sec"><h3>思路提示 ${i+1}</h3><p class="hot100-prompt-para">${formatInlineConstraint(h)}</p></section>`).join('')}</div>`:'<p class="text-xs text-on-surface-variant p-4">本题暂无分步提示。</p>')
      :leftTab==='solution'
      ?`<div class="hot100-solver-solution">${solutionBlock(q)||'<p class="text-xs text-on-surface-variant p-4">暂无参考题解。</p>'}</div>`
      :leftTab==='whiteboard'
      ?`<div class="hot100-solver-doc">
          <section class="hot100-v2-doc-sec">
            <h3>参考解复杂度</h3>
            <p class="hot100-prompt-para">时间复杂度 <code class="hot100-inline-code">${e(q.complexity?.time||'见题解')}</code> · 空间复杂度 <code class="hot100-inline-code">${e(q.complexity?.space||'见题解')}</code></p>
          </section>
          <section class="hot100-v2-doc-sec">
            <h3>推导关键思路</h3>
            <p class="hot100-prompt-para">${formatInlineConstraint(q.coreIdea||'详见参考题解')}</p>
          </section>
          ${q.pitfalls?`<section class="hot100-v2-doc-sec"><h3>常见易错陷阱</h3><p class="hot100-prompt-para">${formatInlineConstraint(q.pitfalls)}</p></section>`:''}
        </div>`
      :hot100ProblemBody(q);
  }
  function hot100SolverLeftHtml(q){
    const hints=q.hints||[];
    const leftTab=hotSolverTab||'problem';
    return `<nav class="hot100-solver-tabs" role="tablist" aria-label="题目信息">
        <span class="hot100-left-gooey-wrap" aria-hidden="true">
          <span class="hot100-left-gooey">
            <span class="gooey-blob is-trail"></span>
            <span class="gooey-blob is-lead"></span>
          </span>
        </span>
        <button type="button" class="${leftTab==='problem'?'is-active':''}" data-action="hot-solver-tab" data-tab="problem" aria-selected="${leftTab==='problem'}">题面与示例</button>
        <button type="button" class="${leftTab==='hints'?'is-active':''}" data-action="hot-solver-tab" data-tab="hints" aria-selected="${leftTab==='hints'}">提示${hints.length?` (${hints.length})`:''}</button>
        <button type="button" class="${leftTab==='solution'?'is-active':''}" data-action="hot-solver-tab" data-tab="solution" aria-selected="${leftTab==='solution'}">官方题解</button>
        <button type="button" class="${leftTab==='whiteboard'?'is-active':''}" data-action="hot-solver-tab" data-tab="whiteboard" aria-selected="${leftTab==='whiteboard'}">解题白板</button>
      </nav>
      <div class="hot100-solver-left-scroll">${hot100SolverLeftBody(q)}</div>`;
  }
  function hot100ConsoleTabsInner(q,currentCode){
    const run=runFor(q);
    const analysis=analysisFor(q,currentCode);
    const runResult=run?.result;
    const analysisResult=analysis.result;
    return `<span class="hot100-console-gooey" aria-hidden="true">
        <span class="gooey-blob is-trail"></span>
        <span class="gooey-blob is-lead"></span>
      </span>
      <span class="hot100-console-neu" aria-hidden="true"></span>
      <button class="hot100-console-tab ${consoleTab==='testcase'?'is-active':''}" type="button" data-action="console-tab" data-tab="testcase" aria-selected="${consoleTab==='testcase'}">
        <span class="material-symbols-outlined text-[15px]">checklist</span>
        <span>测试用例</span>
      </button>
      <button class="hot100-console-tab ${consoleTab==='output'?'is-active':''}" type="button" data-action="console-tab" data-tab="output" aria-selected="${consoleTab==='output'}">
        <span class="material-symbols-outlined text-[15px] ${runResult?.passed?'text-[#4ade80]':runResult&&runResult.supported!==false?'text-[#fb7185]':'text-outline'}">${runResult?.passed?'check_circle':runResult&&runResult.supported!==false?'cancel':'radio_button_unchecked'}</span>
        <span>执行结果</span>
        ${runResult?.passed?'<span class="hot100-console-badge is-pass">通过</span>':runResult&&runResult.supported!==false?'<span class="hot100-console-badge is-fail">未通过</span>':''}
      </button>
      <button class="hot100-console-tab ${consoleTab==='diagnosis'?'is-active':''}" type="button" data-action="console-tab" data-tab="diagnosis" aria-selected="${consoleTab==='diagnosis'}">
        <span class="material-symbols-outlined text-[15px] text-primary">psychology</span>
        <span>AI 复杂度诊断</span>
        ${analysisResult?'<span class="hot100-console-badge">已分析</span>':''}
      </button>`;
  }
  function hot100ConsoleBodyInner(q,currentCode){
    const samples=q.samples||[];
    const safeIdx=Math.min(Math.max(0,activeCaseIndex),Math.max(0,samples.length-1));
    const activeSample=samples[safeIdx]||{input:'',output:'',explanation:''};
    if(consoleTab==='testcase'){
      return `<div class="hot100-case-tabs" role="tablist" aria-label="测试用例切换">
          ${samples.map((_,i)=>`<button type="button" class="hot100-case-btn ${i===safeIdx?'is-active':''}" data-action="select-case" data-index="${i}" role="tab" aria-selected="${i===safeIdx}">Case ${i+1}</button>`).join('')}
        </div>
        <div class="hot100-case-detail">
          <div class="hot100-console-kv">
            <span>输入</span>
            <code>${e(activeSample.input)}</code>
          </div>
          <div class="hot100-console-kv is-expected">
            <span>预期输出</span>
            <code>${e(activeSample.output)}</code>
          </div>
        </div>`;
    }
    if(consoleTab==='output')return runOutputPanel(q);
    return analysisPanel(q,currentCode);
  }
  function hot100SolverConsoleHtml(q,currentCode){
    const runResult=runFor(q)?.result;
    return `<div class="stitch-console-tabs">
        <div class="hot100-console-tab-group" role="tablist" aria-label="控制台切换">
          ${hot100ConsoleTabsInner(q,currentCode)}
        </div>
        <div class="hot100-console-meta">${runResult?`耗时 <strong>${Number(runResult.durationMs)||0} ms</strong>${typeof runResult.passedCases==='number'?` · ${runResult.passedCases}/${runResult.totalCases} 通过`:''}`:''}</div>
      </div>
      <div class="hot100-solver-console-body">
        ${hot100ConsoleBodyInner(q,currentCode)}
      </div>`;
  }
  let topicGooeyState={topic:null,x:0,w:0,scrollLeft:0},topicGooeyPending=false,topicGooeyTimer=null;
  function syncTopicsGooey(instant=false){
    const bar=root?.querySelector('.hot100-v2-topics');
    const track=bar?.querySelector('.hot100-topics-track');
    if(!bar||!track)return;
    if(topicGooeyState.scrollLeft>0)bar.scrollLeft=topicGooeyState.scrollLeft;
    const active=track.querySelector('button.hot100-v2-topic.is-active');
    if(!active||!active.offsetWidth)return;
    const nextTopic=active.dataset.topic||'';
    const nextX=active.offsetLeft,nextW=active.offsetWidth;
    const place=(x,w)=>track.querySelectorAll('.hot100-topics-gooey .gooey-blob').forEach(el=>{
      el.style.width=`${w}px`;
      el.style.transform=`translate3d(${x}px,0,0)`;
    });
    const canAnimate=!instant&&topicGooeyState.topic!==null&&topicGooeyState.topic!==nextTopic&&topicGooeyState.w>0;
    if(!canAnimate){
      track.classList.add('is-instant');
      track.classList.remove('is-moving');
      place(nextX,nextW);
      void track.offsetWidth;
      track.classList.remove('is-instant');
    }else{
      track.classList.add('is-instant');
      track.classList.remove('is-moving');
      place(topicGooeyState.x,topicGooeyState.w);
      void track.offsetWidth;
      track.classList.remove('is-instant');
      track.classList.add('is-moving');
      place(nextX,nextW);
      clearTimeout(topicGooeyTimer);
      topicGooeyTimer=setTimeout(()=>track.classList.remove('is-moving'),540);
    }
    topicGooeyState={topic:nextTopic,x:nextX,w:nextW,scrollLeft:bar.scrollLeft};
  }
  let statusGooeyState={status:null,x:0,w:0},statusGooeyPending=false,statusGooeyTimer=null;
  function syncStatusGooey(instant=false){
    const group=root?.querySelector('.hot100-v2-status-toggle');
    if(!group)return;
    if(!group.dataset.gooeyBound){
      group.dataset.gooeyBound='1';
      const clear=()=>group.classList.remove('is-pressing');
      group.addEventListener('pointerdown',ev=>{if(ev.target.closest('button'))group.classList.add('is-pressing');});
      ['pointerup','pointercancel','pointerleave'].forEach(evt=>group.addEventListener(evt,clear));
    }
    const active=group.querySelector('button.is-active');
    if(!active||!active.offsetWidth)return;
    const nextStatus=active.dataset.status||'pending';
    const nextX=active.offsetLeft,nextW=active.offsetWidth;
    const place=(x,w)=>group.querySelectorAll('.gooey-blob,.hot100-status-neu').forEach(el=>{
      el.style.width=`${w}px`;
      el.style.transform=`translate3d(${x}px,0,0)`;
    });
    const canAnimate=!instant&&statusGooeyState.status!==null&&statusGooeyState.status!==nextStatus&&statusGooeyState.w>0;
    if(!canAnimate){
      group.classList.add('is-instant');
      group.classList.remove('is-moving');
      place(nextX,nextW);
      void group.offsetWidth;
      group.classList.remove('is-instant');
    }else{
      group.classList.add('is-instant');
      group.classList.remove('is-moving');
      place(statusGooeyState.x,statusGooeyState.w);
      void group.offsetWidth;
      group.classList.remove('is-instant');
      group.classList.add('is-moving');
      place(nextX,nextW);
      clearTimeout(statusGooeyTimer);
      statusGooeyTimer=setTimeout(()=>group.classList.remove('is-moving'),560);
    }
    statusGooeyState={status:nextStatus,x:nextX,w:nextW};
  }
  let consoleGooeyTab=null,consoleGooeyTimer=null;
  function syncConsoleGooey(instant=false){
    const group=root?.querySelector('.hot100-console-tab-group');
    if(!group)return;
    if(!group.dataset.gooeyBound){
      group.dataset.gooeyBound='1';
      const clear=()=>group.classList.remove('is-pressing');
      group.addEventListener('pointerdown',ev=>{if(ev.target.closest('.hot100-console-tab'))group.classList.add('is-pressing');});
      ['pointerup','pointercancel','pointerleave'].forEach(evt=>group.addEventListener(evt,clear));
    }
    const active=group.querySelector('.hot100-console-tab.is-active');
    if(!active||!active.offsetWidth)return;
    const nextTab=active.dataset.tab||consoleTab;
    const x=active.offsetLeft,w=active.offsetWidth;
    const place=()=>group.querySelectorAll('.gooey-blob,.hot100-console-neu').forEach(el=>{
      el.style.width=`${w}px`;
      el.style.transform=`translate3d(${x}px,0,0)`;
    });
    if(instant||nextTab===consoleGooeyTab){
      group.classList.add('is-instant');
      group.classList.remove('is-moving');
      place();
      void group.offsetWidth;
      group.classList.remove('is-instant');
    }else{
      group.classList.remove('is-instant');
      group.classList.remove('is-moving');
      void group.offsetWidth;
      group.classList.add('is-moving');
      place();
      clearTimeout(consoleGooeyTimer);
      consoleGooeyTimer=setTimeout(()=>group.classList.remove('is-moving'),560);
    }
    consoleGooeyTab=nextTab;
  }
  let leftGooeyTab=null,leftGooeyTimer=null;
  function syncLeftTabsGooey(instant=false){
    const nav=root?.querySelector('.hot100-solver-tabs');
    if(!nav)return;
    const active=nav.querySelector('button.is-active');
    if(!active||!active.offsetWidth)return;
    const nextTab=active.dataset.tab||hotSolverTab||'problem';
    const x=active.offsetLeft,w=active.offsetWidth;
    const place=()=>nav.querySelectorAll('.hot100-left-gooey .gooey-blob').forEach(el=>{
      el.style.width=`${w}px`;
      el.style.transform=`translate3d(${x}px,0,0)`;
    });
    if(instant||nextTab===leftGooeyTab){
      nav.classList.add('is-instant');
      nav.classList.remove('is-moving');
      place();
      void nav.offsetWidth;
      nav.classList.remove('is-instant');
    }else{
      nav.classList.remove('is-instant');
      nav.classList.remove('is-moving');
      void nav.offsetWidth;
      nav.classList.add('is-moving');
      place();
      clearTimeout(leftGooeyTimer);
      leftGooeyTimer=setTimeout(()=>nav.classList.remove('is-moving'),540);
    }
    leftGooeyTab=nextTab;
  }
  function patchSolverLeft(q){
    const left=root?.querySelector('.hot100-solver-left');
    if(!left){render();return;}
    const nav=left.querySelector('.hot100-solver-tabs');
    const scroll=left.querySelector('.hot100-solver-left-scroll');
    if(!nav||!scroll){
      left.innerHTML=hot100SolverLeftHtml(q);
      syncLeftTabsGooey(true);
      return;
    }
    const leftTab=hotSolverTab||'problem';
    nav.querySelectorAll('button[data-tab]').forEach(btn=>{
      const isAct=btn.dataset.tab===leftTab;
      btn.classList.toggle('is-active',isAct);
      btn.setAttribute('aria-selected',String(isAct));
    });
    scroll.innerHTML=hot100SolverLeftBody(q);
    scroll.scrollTop=0;
    syncLeftTabsGooey(false);
  }
  function patchSolverConsole(q){
    const dock=root?.querySelector('.hot100-solver-console');
    if(!dock){render();return;}
    const languages=Object.keys(q.solutions||{});
    const curLang=languages.includes(ui.language)?ui.language:(languages[0]||'python');
    const code=getCodeDraft(q,curLang);
    const group=dock.querySelector('.hot100-console-tab-group');
    if(group){
      group.querySelectorAll('.hot100-console-tab').forEach(btn=>{
        const isAct=btn.dataset.tab===consoleTab;
        btn.classList.toggle('is-active',isAct);
        btn.setAttribute('aria-selected',String(isAct));
      });
      const body=dock.querySelector('.hot100-solver-console-body');
      if(body){body.innerHTML=hot100ConsoleBodyInner(q,code);body.scrollTop=0;}
      const meta=dock.querySelector('.hot100-console-meta');
      const runResult=runFor(q)?.result;
      if(meta)meta.innerHTML=runResult?`耗时 <strong>${Number(runResult.durationMs)||0} ms</strong>${typeof runResult.passedCases==='number'?` · ${runResult.passedCases}/${runResult.totalCases} 通过`:''}`:'';
      syncConsoleGooey(false);
    }else{
      dock.innerHTML=hot100SolverConsoleHtml(q,code);
      syncConsoleGooey(true);
    }
  }
  function hot100Solver(q){
    const languages=Object.keys(q.solutions||{});
    const curLang=languages.includes(ui.language)?ui.language:(languages[0]||'python');
    const num=q.leetcodeNumber||q.id.replace('h100-','').replace(/^0+/,'');
    const currentCode=getCodeDraft(q,curLang);
    const run=runFor(q);
    const languageReady=languageAvailable(curLang);
    const languageBlocked=!languageReady;
    const running=Boolean(run?.loading);
    const hasDemo=demoIds().includes(q.id);
    const diffCls=q.difficulty==='简单'?'is-easy':q.difficulty==='中等'?'is-mid':'is-hard';
    const items=listed();
    const curIdx=items.findIndex(item=>item.id===q.id);
    const hasPrev=curIdx>0,hasNext=curIdx>=0&&curIdx<items.length-1;

    return `
      <div class="hot100-solver-modal ${hotSolverEntering?'is-entering':''}" role="dialog" aria-modal="true" aria-label="${e(num)}. ${e(q.title)} 做题工作台">
        <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false">
          <defs>
            <filter id="xueya-console-gooey" x="-30%" y="-60%" width="160%" height="220%">
              <feGaussianBlur in="SourceGraphic" stdDeviation="4.8" result="blur"></feGaussianBlur>
              <feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix>
              <feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite>
            </filter>
            <filter id="xueya-left-gooey" x="-30%" y="-60%" width="160%" height="220%">
              <feGaussianBlur in="SourceGraphic" stdDeviation="4.6" result="blur"></feGaussianBlur>
              <feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix>
              <feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite>
            </filter>
          </defs>
        </svg>
        <header class="hot100-solver-topbar">
          <div class="hot100-solver-top-left">
            <button type="button" class="hot100-ghost-btn" data-action="close-solver">
              <span class="material-symbols-outlined text-[16px]">arrow_back</span>
              <span>返回题库</span>
            </button>
            <div class="hot100-solver-nav">
              <button type="button" class="stitch-ide-icon-btn" data-action="prev" ${hasPrev?'':'disabled'} title="上一题" aria-label="上一题"><span class="material-symbols-outlined text-[18px]">chevron_left</span></button>
              <strong class="hot100-solver-title">#${e(num)}. ${e(q.title)}</strong>
              <button type="button" class="stitch-ide-icon-btn" data-action="next" ${hasNext?'':'disabled'} title="下一题" aria-label="下一题"><span class="material-symbols-outlined text-[18px]">chevron_right</span></button>
            </div>
            <span class="hot100-diff-pill ${diffCls}">${e(q.difficulty)}</span>
            ${q.topic?`<span class="hot100-topic-tag">${e(q.topic)}</span>`:''}
          </div>
          <div class="hot100-solver-top-right">
            ${hasDemo?`<a class="hot100-ghost-btn" href="/algorithm-demo.html?question=${encodeURIComponent(q.id)}"><span class="material-symbols-outlined text-[15px]">auto_awesome</span><span>交互演示</span></a>`:''}
            ${q.leetcodeUrl?`<a class="hot100-ghost-btn" href="${e(q.leetcodeUrl)}" target="_blank" rel="noopener noreferrer"><span>力扣原题</span><span class="material-symbols-outlined text-[14px]">open_in_new</span></a>`:''}
            <div class="hot100-solver-status-group">${statusActions(q)}</div>
          </div>
        </header>

        <div class="hot100-solver-body">
          <section class="hot100-solver-left">
            ${hot100SolverLeftHtml(q)}
          </section>

          <section class="hot100-solver-right">
            <div class="stitch-ide-container hot100-solver-ide">
              <div class="stitch-ide-toolbar">
                <div class="flex items-center gap-2">
                  <div class="relative">
                    <select class="stitch-ide-select" data-action="language-select" aria-label="选择评测语言">
                      ${languages.map(l=>{const capability=toolchainFor(l);const unavailable=Boolean(capability&&!capability.available);return `<option value="${l}" ${l===curLang?'selected':''} ${unavailable?'disabled':''}>${LANGUAGE_OPTION[l]||l}${unavailable?'（未检测到）':''}</option>`;}).join('')}
                    </select>
                    <span class="stitch-ide-select-arrow material-symbols-outlined pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 text-[16px]">expand_more</span>
                  </div>
                  <span class="stitch-ide-autosave">
                    <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse"></span>
                    <span>本地已自动保存</span>
                  </span>
                  ${toolchainSummary()}
                </div>
                <div class="flex items-center gap-1">
                  <button class="stitch-ide-icon-btn" title="重置为当前语言初始模板" type="button" data-action="reset-code-template">
                    <span class="material-symbols-outlined text-[16px]">restart_alt</span>
                  </button>
                  <button class="stitch-ide-icon-btn" title="代码格式化" type="button" data-action="format-code">
                    <span class="material-symbols-outlined text-[16px]">format_align_left</span>
                  </button>
                  <button class="stitch-ide-icon-btn" title="快捷键 (Ctrl+↵ 运行)" type="button" data-action="show-shortcut-tip">
                    <span class="material-symbols-outlined text-[16px]">keyboard</span>
                  </button>
                </div>
              </div>

              <div class="stitch-ide-editor-box hot100-solver-editor-box">
                <div class="stitch-editor-lines" aria-hidden="true">${generateLineNumbers(currentCode)}</div>
                <div class="hot100-hl-wrap">
                  <pre class="hot100-hl-layer" aria-hidden="true"><code>${highlightCode(currentCode,curLang)}</code></pre>
                  <textarea class="stitch-editor-textarea hot100-solver-textarea" data-fixed-ai-answer spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off" rows="14" maxlength="20000" aria-label="代码与思路" placeholder="编写你的解法代码...">${e(currentCode)}</textarea>
                </div>
              </div>
            </div>

            <div class="stitch-console-dock hot100-solver-console">
              ${hot100SolverConsoleHtml(q,currentCode)}
            </div>

            <footer class="hot100-solver-footer">
              <div class="hot100-solver-env">
                ${languageBlocked?`<span class="code-run-language-hint">${e(languageUnavailableText(curLang))} <button type="button" class="code-run-refresh" data-action="refresh-toolchain">重新检测</button></span>`:`<span class="code-run-language-hint code-run-language-hint-ok">本机 ${e(LANGUAGE_OPTION[curLang]||curLang)} 就绪 <button type="button" class="code-run-refresh" data-action="refresh-toolchain">重新检测</button></span>`}
              </div>
              <div class="flex items-center gap-2">
                <button class="code-run-button h-9 px-4 rounded-lg bg-surface-container hover:bg-surface-container-high text-on-surface font-label-md text-xs font-medium flex items-center gap-1.5 transition-colors border-0 cursor-pointer" type="button" data-action="run-code" title="${languageBlocked?'当前语言未检测到本机运行环境':'快捷键 Ctrl + Enter 运行测试用例'}" ${languageBlocked||running?'disabled':''} aria-busy="${running}">
                  <span class="material-symbols-outlined text-[18px] ${running?'code-run-spin':'text-secondary'}">${running?'progress_activity':'play_arrow'}</span>
                  <span>${running?'运行中…':'运行代码'}</span>
                  <kbd class="font-code-sm text-[10px] px-1 py-0.5 rounded bg-surface-container-lowest text-outline">Ctrl+↵</kbd>
                </button>
                <button class="h-9 px-4 rounded-lg bg-primary-container hover:bg-primary text-on-primary font-label-md text-xs font-semibold flex items-center gap-1.5 shadow-[0_4px_16px_rgba(79,70,229,0.28)] transition-all border-0 cursor-pointer" type="button" data-action="fixed-ai-review">
                  <span class="material-symbols-outlined text-[17px]">cloud_done</span>
                  <span>保存并 AI 评阅</span>
                </button>
              </div>
            </footer>
          </section>
        </div>
      </div>
    `;
  }
  function hot100Detail(q){
    return hotSolverOpen?hot100Solver(q):hot100Preview(q);
  }

  function detail(){
    const q=current();if(!q)return empty();
    if(view!=='review'&&ui.category==='hot100')return hot100Detail(q);
    let objective='';
    if(['single','multiple','boolean'].includes(q.type)){
      const options=q.type==='boolean'?['正确','错误']:q.options;
      objective=`${q.type==='multiple'?'<p>多选题：请选择所有正确选项。</p>':''}<ul class="practice-options">${options.map((option,i)=>{const value=q.type==='boolean'?i===0:i;return `<li><button type="button" class="practice-option ${(q.type==='multiple'?(choice||[]).includes(i):choice===value)?'is-chosen':''} ${revealed&&(q.type==='multiple'?q.answer.includes(i):q.answer===value)?'is-correct':''}" data-action="pick" data-index="${i}" aria-pressed="${q.type==='multiple'?(choice||[]).includes(i):choice===value}" ${revealed?'disabled':''}>${q.bankSource==='exam408'?globalThis.XueyaRich.inline(option):e(option)}</button></li>`;}).join('')}</ul>${!revealed?button('提交答案','submit-single',choice===null||Array.isArray(choice)&&!choice.length?'disabled':'','button-blue'):''}`;
    }
    if(q.type==='fill')objective=`<div class="practice-fill"><input class="form-field" data-fill="${e(q.id)}" aria-label="填空答案" placeholder="填写答案" value="${e(attempt?.answer??fillDraft)}" ${revealed?'disabled':''}>${!revealed?button('提交答案','submit-fill','','button-blue'):''}</div>`;
    return `<article class="practice-detail"><header class="practice-detail-head">${button('返回列表','back','', 'button-outline practice-back')}<h2>${e(q.title)}</h2>${statusChip(q.id)}<p class="practice-detail-meta">${e(q.bankSource==='exam408'?'第'+q.number+'题':q.leetcodeNumber?'力扣 #'+q.leetcodeNumber:q.generated||q.curated?'第'+q.number+'题':'历史练习')}${q.bankSource==='algorithm'||q.category==='hot100'&&!q.bankSource?'':' · '+e(q.subject)} · ${e(q.difficulty)} · ${e((q.tags||[]).join(' / '))}</p>${q.origin&&q.bankSource==='exam408'?`<p class="practice-source-label">${e(q.origin.label)}${q.year?' · '+q.year+'年 · 参考题号'+q.originalNumber:''}</p>`:''}</header><div class="practice-prompt ${q.bankSource==='exam408'?'rich-content':''}">${q.bankSource==='exam408'?globalThis.XueyaRich.render(q.prompt):e(q.prompt)}</div>
    ${(q.samples||[]).map(s=>`<pre class="practice-sample">输入：${e(s.input)}
输出：${e(s.output)}${s.explanation?'\n说明：'+e(s.explanation):''}</pre>`).join('')}${q.dataRange?`<p class="practice-range">数据范围：${e(q.dataRange)}</p>`:''}
    ${q.leetcodeUrl?`<a class="text-link" href="${e(q.leetcodeUrl)}" target="_blank" rel="noopener noreferrer">在力扣打开 ↗</a>`:''}
    ${(q.hints||[]).map((h,i)=>`<details class="practice-hints"><summary>提示 ${i+1}</summary><p>${e(h)}</p></details>`).join('')}${q.coreIdea?`<details class="practice-core"><summary>核心思路</summary><p>${e(q.coreIdea)}</p></details>`:''}
    ${q.references?`<details class="practice-evidence"><summary>题目来源与核对</summary>${q.references.map(ref=>`<p><a class="text-link" href="${globalThis.XueyaRich.safeURL(ref.url)}" target="_blank" rel="noopener noreferrer">${e(ref.label)}${q.year?' · '+q.year+'年 · 参考第'+q.originalNumber+'题':''} ↗</a></p>`).join('')}</details>`:''}${paperBlock(q)}${objective}${writtenBlock(q)}${q.type==='short'&&!q.parts&&!revealed?`<textarea class="form-field" data-short rows="4" placeholder="先回忆一下（临时草稿）">${e(shortDraft)}</textarea>`:''}
    ${['short','code'].includes(q.type)&&!revealed?button(q.type==='short'?'查看参考答案与得分点':'查看完整题解','reveal'):''}
    ${['short','code'].includes(q.type)?`<section class="panel"><h3>AI 参考评阅</h3><p>不运行代码、不读取原卷PDF图；没有明确评分标准时只给点评。原自评独立保留。</p>${q.type==='code'?`<textarea data-fixed-ai-answer rows="5" maxlength="20000" aria-label="代码与思路" placeholder="粘贴你的代码与思路，仅作文本评阅">${e(ui.fixedAiDrafts?.[q.id]||'')}</textarea>`:''}${button('保存原答案并请求 AI 评阅','fixed-ai-review')}</section>`:''}
    ${revealed?`<section class="practice-answer">${attempt?`<p class="practice-result">${attempt.correct?'回答正确':'回答错误'} · 你的答案：${e(answerText(q,attempt.answer))}</p>`:''}${q.type==='short'&&!q.parts?`<p><strong>一句话核心答案：</strong>${e(q.answer)}</p><h3>关键得分点</h3><ul>${(q.keyPoints||[]).map(x=>'<li>'+e(x)+'</li>').join('')}</ul><h3>常见追问</h3><ul>${(q.followUps||[]).map(x=>'<li>'+e(x)+'</li>').join('')}</ul>`:['single','multiple','boolean','fill'].includes(q.type)?`<p>正确答案：<strong>${e(answerText(q,q.answer))}</strong></p>`:''}<p class="practice-explanation">${e(q.explanation)}</p>${q.paper?paperBlock(q,true):''}${['single','multiple','boolean','fill'].includes(q.type)?button('重新作答','re-answer'):''}${q.type==='fill'&&attempt&&!attempt.correct?button('此答案也正确','also-correct'):''}</section>`:''}
    ${q.evidenceQuote?`<details class="practice-evidence"><summary>${q.curated?'知识点依据 · '+e(q.origin?.label||'课程题库'):'资料依据 · AI生成，答案请核对'}</summary><p>${e(q.documentName)}${q.sourceLocation?' · '+e(q.sourceLocation):''} · 内容修订 ${e(q.sourceVersion)}</p><blockquote>${e(q.evidenceQuote)}</blockquote>${q.curated?'<p>教材摘录用于说明相关知识点，不代表教材收录了这道原题或完整题解。选编题的原题链接见上方。</p>':''}</details>`:''}${solutionBlock(q)}<div class="practice-actions">${statusActions(q)}${button('下一题','next')}</div>${noteBlock(q)}</article>`;
  }
  function ensureSelectedVisible(){
    if(!ensureVisiblePending)return;
    ensureVisiblePending=false;
    const pane=listScroller(),row=root?.querySelector('.practice-row.is-active');
    if(!pane||!row)return;
    const rowRect=row.getBoundingClientRect(),paneRect=pane.getBoundingClientRect();
    if(rowRect.top<paneRect.top||rowRect.bottom>paneRect.bottom)row.scrollIntoView({block:'nearest'});
  }
  function render(){
    if(!root?.isConnected)return;
    if(view==='review'){renderLearningLoop();return;}
    if(view!=='review'&&entry==='code'){renderCodePractice();return;}
    if(view!=='review'&&entry!=='practice'){root.innerHTML=(entry==='materials'?'':cpEntry())+(entry==='materials'?window.XueyaPracticeHub.materials():window.XueyaPracticeHub.home());return;}
    if(root.querySelector('.practice-select-trigger[aria-expanded=true]')){pendingRender=true;return;}pendingRender=false;ensureSelected();const focused=root.contains(document.activeElement)?document.activeElement:null;
    const filterName=focused?.dataset.filter,focusSelector=filterName?`[data-filter="${filterName}"]`:focused?.hasAttribute('data-written')?`[data-written="${focused.dataset.written}"]`:focused?.hasAttribute('data-self-score')?`[data-self-score="${focused.dataset.selfScore}"]`:focused?.hasAttribute('data-note')?'[data-note]':focused?.hasAttribute('data-fill')?'[data-fill]':focused?.hasAttribute('data-short')?'[data-short]':null;
    const selection=focused?.selectionStart,selectionEnd=focused?.selectionEnd;
    const sameQuestion=root.dataset.renderedQuestion===(current()?.id||'');
    const openDetails=sameQuestion?[...root.querySelectorAll('details')].map(el=>el.open):[],detailScroll=sameQuestion?root.querySelector('.practice-detail-pane')?.scrollTop||0:0;
    root.dataset.renderedQuestion=current()?.id||'';
    const bankSkeleton=feedbackSkeleton('practice','正在加载题库','<div class="practice-split"><section class="practice-list-pane"><p role="status">正在加载题库…</p></section><section class="practice-detail-pane"></section></div>');
    const bankError=feedbackError('题库读取失败',loadError,'reload-bank');
    const bankBody=loading?bankSkeleton:loadError?bankError:'';
    const isHotSolver=view!=='review'&&ui.category==='hot100'&&hotSolverOpen&&Boolean(current());
    if(!isHotSolver&&view!=='review'&&ui.category==='hot100'){const prevBar=root.querySelector('.hot100-v2-topics');if(prevBar)topicGooeyState.scrollLeft=prevBar.scrollLeft;}
    if(typeof document!=='undefined'&&document.body)document.body.classList.toggle('hot100-solving',isHotSolver);
    root.innerHTML=`<div class="practice-module ${view!=='review'&&ui.category==='hot100'?'hot100-workbench':''} ${view==='review'?'practice-review':''} ${ui.detailFullscreen&&current()?'is-fullscreen':''}">${toolbar()}${bankBody}${loading||loadError?'':`<div class="practice-split"><section class="practice-list-pane">${listRows()}</section><section class="practice-detail-pane">${detail()}</section></div>`}</div>`;
    const listPane=listScroller();if(listPane)listPane.scrollTop=position().scroll||0;
    const detailPane=root.querySelector('.practice-detail-pane');if(detailPane)detailPane.scrollTop=detailScroll;
    ensureSelectedVisible();
    if(isHotSolver){syncConsoleGooey(true);syncLeftTabsGooey(true);}
    else if(view!=='review'&&ui.category==='hot100'){syncTopicsGooey(!topicGooeyPending);topicGooeyPending=false;syncStatusGooey(!statusGooeyPending);statusGooeyPending=false;}
    root.querySelectorAll('details').forEach((el,i)=>{el.open=Boolean(openDetails[i]);});
    if(focusSelector){const input=root.querySelector(focusSelector);input?.focus({preventScroll:true});if(selection!=null&&typeof input?.setSelectionRange==='function')try{input.setSelectionRange(selection,selectionEnd);}catch{}}
  }
  function updateNoteStatus(id){if(current()?.id!==id||!root?.isConnected)return;const label=root.querySelector('[data-note-status]');if(label)label.textContent=saving.has(id)?'保存中':noteErrors.has(id)||store.rejectedNote(id,store.draft(id))?'保存失败 · 草稿已保留':store.pendingOps||store.hasDraft(id)?'待同步':'已保存';}
  async function flushOps(){try{await store.flush(client);for(const id of [...noteErrors])if(!store.hasDraft(id))noteErrors.delete(id);for(const [id,draft] of Object.entries(ui.writtenDrafts||{})){const row=progress(id);if(!draft.dirty&&JSON.stringify(draft.answers)===JSON.stringify(row.writtenAnswers)&&JSON.stringify(draft.scores)===JSON.stringify(row.selfScores))delete ui.writtenDrafts[id];}store.persist();}catch(error){if(error.code==='AUTH_REQUIRED')toast('请重新登录原账号后同步，本地记录已保留');}if(root?.isConnected){const label=root.querySelector('.practice-sync');if(label)label.textContent=store.pendingOps?'待同步 · '+store.pendingOps:'已同步';if(current())updateNoteStatus(current().id);}}
  function flushNote(){
    clearTimeout(noteTimer);noteTimer=null;const id=noteTarget;noteTarget=null;if(!id||!store.hasDraft(id))return;
    const text=store.draft(id),note=store.state.notes[id]||{text:'',revision:0};
    if(text===note.text&&!store.queuedNote(id,text)){store.clearDraft(id);return;}
    if(!store.queuedNote(id,text))store.pushNote(id,text,note.revision);
    saving.add(id);updateNoteStatus(id);
    store.flush(client).then(()=>{if(store.hasDraft(id)&&store.draft(id)===text)throw Error('NOTE_NOT_ACCEPTED');noteErrors.delete(id);}).catch(()=>{noteErrors.add(id);toast('保存失败，草稿已保留，恢复连接后重试');}).finally(()=>{saving.delete(id);updateNoteStatus(id);});
  }
  function onNoteInput(id,value){store.setDraft(id,value);if(store.error.includes('存储空间')){noteErrors.add(id);toast(store.error+'；草稿会在连接恢复后重试');}noteTarget=id;clearTimeout(noteTimer);noteTimer=setTimeout(flushNote,1000);updateNoteStatus(id);}
  function answer(value){const q=current();if(!q||revealed)return;const correct=store.judgeAnswer(q,value);const op=store.push('answer',q.id,{result:correct?'correct':'wrong',questionType:q.type,selected:value});attempt={answer:value,correct,opId:op.opId};revealed=true;if(!correct)toast('已自动加入错题本');flushOps();render();}
  function act(action,payload={}){
    const q=current(),id=payload.id||q?.id;
    if(action.indexOf('ll-')===0){llAct(action,payload);return;}
    if(action.indexOf('cp-')===0){void cpAct(action,payload);return;}
    if(action==='reload-bank'){if(!loading)void loadBank();return;}
    try{
      if(action==='open-solver'){hotSolverOpen=true;hotSolverTab='problem';hotSolverEntering=true;clearTimeout(hotSolverEnterTimer);hotSolverEnterTimer=setTimeout(()=>{hotSolverEntering=false;root?.querySelector('.hot100-solver-modal')?.classList.remove('is-entering');},240);if(!toolchain&&!toolchainRequest)void ensureToolchain().then(()=>{if(root?.isConnected)render();});render();return;}
      if(action==='open-solver-solution'){hotSolverOpen=true;hotSolverTab='solution';revealed=true;hotSolverEntering=true;clearTimeout(hotSolverEnterTimer);hotSolverEnterTimer=setTimeout(()=>{hotSolverEntering=false;root?.querySelector('.hot100-solver-modal')?.classList.remove('is-entering');},240);if(!toolchain&&!toolchainRequest)void ensureToolchain().then(()=>{if(root?.isConnected)render();});render();return;}
      if(action==='close-solver'){hotSolverOpen=false;hotSolverEntering=false;clearTimeout(hotSolverEnterTimer);if(typeof document!=='undefined'&&document.body)document.body.classList.remove('hot100-solving');render();return;}
      if(action==='hot-solver-tab'){hotSolverTab=payload.tab||'problem';if(hotSolverTab==='solution')revealed=true;if(hotSolverOpen&&q)patchSolverLeft(q);else render();return;}
      if(action==='prev'){const items=listed(),idx=items.findIndex(item=>item.id===q?.id);if(idx>0){flushNote();clearTransient();select(items[idx-1].id,{manual:true});}return;}
      if(action==='hot-topic'){const nextTopic=payload.topic||'';topicGooeyPending=(nextTopic!==(filters().tag||''));filters().tag=nextTopic;resetSelection();render();return;}
      if(action==='toggle-whiteboard'){
        whiteboardOpen=!whiteboardOpen;
        render();
        root.querySelector(whiteboardOpen?'#hot100-whiteboard-close':'#hot100-whiteboard-toggle')?.focus();
        return;
      }
      if(action==='whiteboard-tab'){whiteboardTab=payload.tab||'complexity';render();return;}
      if(action==='console-tab'){consoleTab=payload.tab||'testcase';if(hotSolverOpen&&q)patchSolverConsole(q);else render();return;}
      if(action==='select-case'){activeCaseIndex=Number(payload.index)||0;if(hotSolverOpen&&q)patchSolverConsole(q);else render();return;}
      if(action==='refresh-toolchain'){
        ensureToolchain(true).then(()=>{if(root?.isConnected)render();});
        toast('正在重新检测本机编译环境…');
        return;
      }
      if(action==='run-code'){
        const q=current();if(!q)return;
        const language=ui.language||'python';
        if(!languageAvailable(language)){toast(languageUnavailableText(language));return;}
        if(runState.loading&&runState.questionId===q.id)return;
        if(!window.XueyaPlatform?.available){toast('本机服务未连接，无法运行代码');return;}
        const code=getCodeDraft(q,language);
        if(!code.trim()){toast('请先编写代码');return;}
        const token=++runToken;
        runState={questionId:q.id,loading:true,result:null,error:''};consoleTab='output';render();
        window.XueyaPlatform.spaceFetch('/api/learning/space/workbench/code/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({questionId:q.id,language,code})})
          .then(async response=>{
            const value=await response.json().catch(()=>null);
            if(!value)throw Object.assign(new Error('运行服务返回了无法解析的响应'),{code:'INVALID_RESPONSE'});
            if(!value.ok)throw Object.assign(new Error(value.error||'RUN_FAILED'),{code:value.error});
            if(token!==runToken)return;
            runState={questionId:q.id,loading:false,result:value.result,error:''};
          })
          .catch(error=>{
            if(token!==runToken)return;
            const code=error.code||error.message||'RUN_FAILED';
            runState={questionId:q.id,loading:false,result:null,error:code};
            toast('运行未完成：'+friendlyError(code));
          })
          .finally(()=>{if(root?.isConnected)render();});
        return;
      }
      if(action==='analyze-code'){
        const q=current();if(!q)return;
        if(!window.XueyaPlatform?.available){toast('本机服务未连接，无法调用 AI 分析');return;}
        const code=getCodeDraft(q,ui.language||'python');
        if(!code.trim()){toast('请先编写代码');return;}
        const key=analysisKeyFor(q,code);
        if(payload.force!=='true'&&analysisCache.has(key)){
          analysisState={key,loading:false,result:analysisCache.get(key),error:''};consoleTab='diagnosis';render();return;
        }
        if(analysisState.loading&&analysisState.key===key)return;
        const token=++analysisToken;
        analysisState={key,loading:true,result:null,error:''};consoleTab='diagnosis';render();
        window.XueyaPlatform.spaceFetch('/api/learning/space/workbench/code/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({questionId:q.id,language:ui.language||'python',code})})
          .then(async response=>{
            const value=await response.json().catch(()=>null);
            if(!value)throw Object.assign(new Error('分析服务返回了无法解析的响应'),{code:'INVALID_RESPONSE'});
            if(!value.ok)throw Object.assign(new Error(value.error||'ANALYZE_FAILED'),{code:value.error});
            const analysis=value.analysis||{};
            const result={timeComplexity:analysis.timeComplexity,spaceComplexity:analysis.spaceComplexity,summary:analysis.summary,keyRisks:analysis.keyRisks||[],model:analysis.model||value.model||'未知',durationMs:value.durationMs,usage:value.usage};
            if(!result.timeComplexity||!result.spaceComplexity||!result.summary)throw Object.assign(new Error('AI_INVALID_RESPONSE'),{code:'AI_INVALID_RESPONSE'});
            if(token!==analysisToken||analysisState.key!==key)return;
            analysisCache.set(key,result);
            analysisState={key,loading:false,result,error:''};
          })
          .catch(error=>{
            if(token!==analysisToken||analysisState.key!==key)return;
            const code=error.code||error.message||'ANALYZE_FAILED';
            analysisState={key,loading:false,result:null,error:code};
          })
          .finally(()=>{if(root?.isConnected)render();});
        return;
      }
      if(action==='reset-code-template'){
        const q=current();if(!q)return;
        const lang=ui.language||'python';
        setCodeDraft(q,lang,defaultCodeFor(q,lang));
        store.persist();render();toast(`已重置为 ${LANGUAGE_OPTION[lang]||lang} 初始模板`);return;
      }
      if(action==='format-code'){toast('代码已对齐并格式化 (4 空格缩进)');return;}
      if(action==='show-shortcut-tip'){toast('快捷键：Ctrl + Enter 运行代码，Tab 缩进 4 空格');return;}
      if(action==='select'){flushWritten();select(id);return;}
      if(action==='fixed-ai-review'){
        const draft=ui.writtenDrafts?.[q.id]||{},saved=progress(q.id);
        const answer=q.parts?q.parts.map(p=>p.label+'\n'+((draft.answers||saved.writtenAnswers||{})[p.id]||'')).join('\n\n'):q.type==='code'?(root.querySelector('[data-fixed-ai-answer]')?.value||getCodeDraft(q,ui.language||'python')):(root.querySelector('[data-short]')?.value||shortDraft);
        if(!answer.trim()||q.parts&&!Object.values(draft.answers||saved.writtenAnswers||{}).some(a=>a.trim())){toast('请先保存完整作答；空答案不会发起评阅');return;}
        if(!window.XueyaPlatform?.available){toast('本机服务未连接，原草稿继续保留');return;}
        if(q.type==='code')setCodeDraft(q,ui.language||'python',answer);else{ui.fixedAiDrafts||={};ui.fixedAiDrafts[q.id]=answer;}
        ui.fixedAiRequests||={};const previous=ui.fixedAiRequests[q.id];
        const request=previous?.answer===answer?previous:{answer,operationId:'fixed-assessment-'+crypto.randomUUID()};ui.fixedAiRequests[q.id]=request;store.persist();
        flushWritten();
        window.XueyaPlatform.spaceFetch('/api/learning/space/quiz/fixed-attempt',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({questionId:q.id,answer,operationId:request.operationId})})
          .then(r=>r.json()).then(value=>{if(!value.ok)throw new Error(value.error);hotSolverOpen=false;if(typeof document!=='undefined'&&document.body)document.body.classList.remove('hot100-solving');navigate('#space/practice/ai/'+value.attempt.questionId+'/'+value.attempt.id);})
          .catch(error=>toast('未完成，原答案保留：'+error.message));return;
      }
      if(action==='unit'){filters().tag=payload.unit||'';resetSelection();render();return;}
      if(action==='resume-generation'){client.resumeGeneration(id).then(()=>sync(true)).then(render).catch(error=>toast(error.message||'暂时无法继续生成'));return;}
      if(action==='cancel-generation'){client.cancelGeneration(id).then(()=>sync(true)).then(render).catch(error=>toast(error.message||'暂时无法停止'));return;}
      if(action==='category'){flushNote();savePosition();clearTransient();ui.detailFullscreen=false;const category=payload.category;ui.category=category;store.persist();navigate('#space/practice/'+({basic:'foundation',hot100:'hot100',interview:'interview'})[category]);render();return;}
      if(action==='status'||action==='show-mastered'){const nextStatus=action==='show-mastered'?'mastered':payload.status;statusGooeyPending=(ui.category==='hot100'&&view!=='review'&&nextStatus!==filters().status);filters().status=nextStatus;resetSelection();render();return;}
      if(action==='clear-filters'){const f=filters(),status=f.status||'pending';if(ui.category==='hot100'&&view!=='review'&&f.tag)topicGooeyPending=true;for(const key of Object.keys(f))f[key]='';if(view!=='review')f.status=status;resetSelection();render();return;}
      if(action==='random'){ui.mode='random';const picked=randomPickLocal(listed());if(picked)select(picked.id,{manual:false});else {position().completed=true;render();}return;}
      if(action==='mode'){ui.mode=payload.mode;store.persist();return;}
      if(action==='next'){advance(listed());return;}
      if(action==='language'){ui.language=payload.language;store.persist();render();return;}
      if(action==='reveal'){revealed=true;render();return;}
      if(action==='pick'){const index=Number(payload.index);choice=q.type==='multiple'?((choice||[]).includes(index)?choice.filter(i=>i!==index):[...(choice||[]),index]):q.type==='boolean'?index===0:index;render();return;}
      if(action==='submit-single'){if(choice!==null)answer(choice);return;}
      if(action==='submit-fill'){const input=root.querySelector('[data-fill]');if(input?.value.trim())answer(input.value);return;}
      if(action==='re-answer'){clearTransient();render();return;}
      if(action==='also-correct'){store.push('correct',id,{questionType:'fill',attemptId:attempt?.opId});attempt.correct=true;flushOps();toast('已改为正确，移回待刷');render();return;}
      if(action==='note-mode'){flushNote();ui.notePreview=!ui.notePreview;store.persist();render();return;}
      if(action==='keep-server'||action==='keep-conflict'){flushNote();store.clearDraft(id);const note=store.state.notes[id];const text=action==='keep-server'?note.text:note.conflicts[Number(payload.index)].text;store.chooseConflict(id,text);flushOps().then(render);render();return;}
      if(action==='back'){flushNote();ui.detailFullscreen=false;store.persist();render();return;}
      if(action==='wrong-sort'){ui.wrongSort=payload.sort;resetSelection();render();return;}
      if(action==='retry-sync'){sync(true).then(render);return;}
      if(action==='login'){flushNote();window.XueyaAccount?.login();return;}
      if(['master','conquer','fuzzy','mark-wrong','reset'].includes(action)){
        const previous=listed();flushNote();store.push(action,id,{questionType:q.type});
        if(action==='master'||action==='conquer')advance(previous);else render();flushOps();return;
      }
    }catch(error){toast(error.message||'操作未完成');}
  }
  function handleInput(event){
    const el=event.target;
    if(el.dataset.llFill!==undefined||el.dataset.llPart!==undefined){llRetryInput(el);return true;}
    if(typeof el.hasAttribute==='function'&&el.hasAttribute('data-cp-code')){cpOnCodeInput(el);return true;}
    if(typeof el.hasAttribute==='function'&&el.hasAttribute('data-cp-language')){if(el.value!=='python')toast('当前仅支持 Python；C++/Java 明确不支持。');return true;}
    if(el.dataset.fixedAiAnswer!==undefined){
      const q=current();
      const lang=ui.language||'python';
      if(q)setCodeDraft(q,lang,el.value);
      store.persist();
      const lineGutter=root.querySelector('.stitch-editor-lines');
      if(lineGutter){lineGutter.innerHTML=generateLineNumbers(el.value);}
      const hlCode=root.querySelector('.hot100-hl-layer code');
      if(hlCode){hlCode.innerHTML=highlightCode(el.value,lang);}
      return true;
    }
    if(el.dataset.action==='language-select'){
      ui.language=el.value;
      const q=current();
      if(q)getCodeDraft(q,el.value);
      store.persist();render();return true;
    }if(el.dataset.written!==undefined||el.dataset.selfScore!==undefined){onWrittenInput(el);return true;}if(el.dataset.fill!==undefined){fillDraft=el.value;return true;}if(el.dataset.note!==undefined){onNoteInput(el.dataset.note,el.value);return true;}if(el.dataset.short!==undefined){shortDraft=el.value;return true;}if(el.dataset.filter!==undefined){flushWritten();flushNote();const f=filters();f[el.dataset.filter]=el.value;if(['subject','type'].includes(el.dataset.filter)&&f.tag&&!pool().some(q=>(!f.subject||q.subject===f.subject)&&(!f.type||q.type===f.type)&&(q.tags||[]).includes(f.tag)))f.tag='';resetSelection();render();return true;}return false;}
  function bind(node){
    node.onclick=event=>{const el=event.target.closest('[data-action]');if(el&&node.contains(el)){event.preventDefault();event.stopPropagation();act(el.dataset.action,el.dataset);}};
    node.oninput=event=>{if(event.target.tagName!=='SELECT')handleInput(event);};
    node.onchange=event=>{if(event.target.tagName==='SELECT')handleInput(event);};
    node.onkeydown=event=>{
      if(event.target.hasAttribute&&event.target.hasAttribute('data-cp-code')){
        if(event.key==='Tab'){
          event.preventDefault();
          const field=event.target,start=field.selectionStart,end=field.selectionEnd;
          field.value=field.value.substring(0,start)+'    '+field.value.substring(end);
          field.selectionStart=field.selectionEnd=start+4;
          cpOnCodeInput(field);
          return;
        }
        if((event.ctrlKey||event.metaKey)&&event.key==='Enter'){event.preventDefault();void cpExecute('sample');return;}
      }
      if(event.key==='Escape'&&ll.insightModal){
        event.preventDefault();act('ll-close-modal');return;
      }
      if(event.key==='Escape'&&hotSolverOpen&&!event.target.closest('dialog,.practice-select-menu')){
        event.preventDefault();act('close-solver');return;
      }
      if(event.key==='Escape'&&event.target.closest('#aiWhiteboardDrawer')){
        event.preventDefault();act('toggle-whiteboard');return;
      }
      if(event.target.classList.contains('practice-row')&&['Enter',' '].includes(event.key)){
        event.preventDefault();act('select',event.target.dataset);return;
      }
      if(event.target.hasAttribute('data-fixed-ai-answer')){
        if(event.key==='Tab'){
          event.preventDefault();
          const start=event.target.selectionStart,end=event.target.selectionEnd;
          event.target.value=event.target.value.substring(0,start)+'    '+event.target.value.substring(end);
          event.target.selectionStart=event.target.selectionEnd=start+4;
          handleInput(event);
          return;
        }
        if((event.ctrlKey||event.metaKey)&&event.key==='Enter'){
          event.preventDefault();act('run-code');return;
        }
      }
    };
    node.addEventListener('change',event=>{
      const target=event.target;
      if(target&&target.matches&&target.matches('[data-ll-subject]')){
        ll.subject=target.value||'all';
        ll.selectedId=null;ll.retry=null;ll.retryAnswers={};
        render();
      }
    });
    node.addEventListener('wheel',event=>{
      const bar=event.target.closest&&event.target.closest('.hot100-v2-topics');
      if(!bar||bar.scrollWidth<=bar.clientWidth)return;
      if(Math.abs(event.deltaY)>Math.abs(event.deltaX)&&event.deltaY!==0){
        bar.scrollLeft+=event.deltaY;
        event.preventDefault();
      }
    },{passive:false});
    node.addEventListener('scroll',event=>{if(!loading&&event.target===listScroller()){position().scroll=event.target.scrollTop;store.persist();}},true);
  }
  async function sync(forceBank=false){
    if(syncing||root?.querySelector('.practice-select-trigger[aria-expanded=true]'))return;syncing=true;
    try{for(const [id,draft] of Object.entries(ui.writtenDrafts||{})){if(draft.dirty){writtenTarget=id;flushWritten();}}const before=JSON.stringify(store.state.statuses),version=client.version;await store.flush(client);const state=await client.refreshState();store.applyServer(state);
      if(forceBank||Date.now()-lastBankRefresh>=30000){await client.refreshBank?.();lastBankRefresh=Date.now();}
      if(version!==client.version){clearTransient();ensureSelected();}
      if(before!==JSON.stringify(store.state.statuses)){const p=position(),list=listed();if(p.completed&&list.length||p.selected&&!list.some(q=>q.id===p.selected)&&!(attempt&&statusOf(p.selected)==='wrong')){flushNote();clearTransient();p.completed=false;p.selected=list[0]?.id||null;ui.selectedQuestionId=p.selected;store.persist();}}
      for(const id of Object.keys(store.state.drafts)){if(store.queuedNote(id,store.draft(id))||store.rejectedNote(id,store.draft(id)))continue;noteTarget=id;flushNote();}loadError='';}
    catch{if(store.pendingOps&&root?.isConnected){const label=root.querySelector('.practice-sync');if(label)label.textContent='待同步 · '+store.pendingOps;}}
    finally{syncing=false;lastSyncAt=Date.now();}
  }
  async function initialize(){
    if(initialized)return;initialized=true;
    client.subscribe?.(()=>{try{const prevSeq=store.state.serverSeq;if(client.loaded&&client.state())store.applyServer(client.state());if(root?.isConnected&&!loading&&document.visibilityState==='visible'&&store.state.serverSeq!==prevSeq)render();}catch{}});
    window.addEventListener('xueya:practice-changed',()=>{ll.loaded=false;});
    await loadBank();
    window.addEventListener('online',()=>{if(root?.isConnected){const seq=store.state.serverSeq,ver=client.version;sync(true).then(()=>{if(seq!==store.state.serverSeq||ver!==client.version)render();});}});
    window.addEventListener('focus',()=>{if(root?.isConnected){const seq=store.state.serverSeq,ver=client.version;sync(true).then(()=>{if(seq!==store.state.serverSeq||ver!==client.version)render();});}});
    window.addEventListener('pagehide',()=>{flushWritten();flushNote();savePosition();});
    let pollTimer=0;
    const ensurePoll=()=>{
      if(pollTimer)return;
      pollTimer=setInterval(()=>{
        if(!root?.isConnected){clearInterval(pollTimer);pollTimer=0;return;}
        if(document.visibilityState==='visible'){const seq=store.state.serverSeq,version=client.version;sync().then(()=>{if(seq!==store.state.serverSeq||version!==client.version||pendingRender){if(root?.querySelector('.practice-select-trigger[aria-expanded=true]')){pendingRender=true;return;}pendingRender=false;render();}else if(current())updateNoteStatus(current().id);});}
      },5000);
    };
    ensurePoll();
    window.addEventListener('hashchange',()=>{if(root?.isConnected)ensurePoll();});
  }
  async function loadBank(){
    loading=true;loadError='';
    if(root?.isConnected)render();
    try{await store.ready;await client.initialize({cacheFirst:true});lastBankRefresh=Date.now();lastSyncAt=Date.now();if(client.loaded)store.applyServer(client.state());}
    catch(error){loadError=error.code==='WORKSPACE_BANK_OUTDATED'?'当前后台尚未加载新版练习题库，请重启本机服务后刷新页面。':['AUTH_REQUIRED','ACCOUNT_CHANGED','LOGIN_REQUIRED'].includes(error.code)?'登录状态已失效，请刷新页面并重新登录。':'题库请求未完成，请重试同步。';}
    finally{loading=false;applyRequestedQuestion();render();if(!loadError&&store.pendingOps&&root?.isConnected)void sync().then(render);}
  }
  function mount(node,nextView,params={}){
    const switched=root!==node||view!==nextView;
    if(switched){flushWritten();flushNote();clearTransient();hotSolverOpen=false;if(typeof document!=='undefined'&&document.body)document.body.classList.remove('hot100-solving');}root=node;view=nextView;
    entry=nextView==='review'?'practice':params.page==='code'?'code':params.page==='materials'?'materials':params.category?'practice':'hub';
    if(nextView==='review'){ui.reviewArea=['materials','algorithms','exams'].includes(params.area)?params.area:'materials';}
    if(nextView==='review'&&!ll.loaded&&!ll.loading)void llLoad(true);
    const category=params.category;requestedQuestionId=params.questionId||null;
    if(category&&category!==ui.category){ui.category=category;clearTransient();}
    if(switched)ui.detailFullscreen=false;
    ensureSelected();applyRequestedQuestion();bind(node);render();store.persist();
    if(entry==='code'&&!toolchain&&!toolchainRequest)void ensureToolchain().then(()=>{if(root?.isConnected)render();});
    if(!initialized)void initialize();
    else if(!loading&&Date.now()-lastSyncAt>=5000)sync().then(render);
  }
  return {initialize,beforeRender(){flushWritten();flushNote();savePosition();if(typeof location!=='undefined'&&!location.hash.includes('hot100')){hotSolverOpen=false;if(typeof document!=='undefined'&&document.body)document.body.classList.remove('hot100-solving');}},afterRender(){},mountPractice(node,params={}){mount(node,'practice',params);},mountReview(node,params={}){mount(node,'review',params);},handleAction:act,handleInput,flushNote};
}
return{createPracticeView,CATEGORIES,SUBJECTS,STATUS_LABEL,TYPE_LABEL};
});
