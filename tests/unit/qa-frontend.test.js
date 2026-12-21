const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const C=require('../../shared/contracts/index.js');
const L=require('../../shared/learning.js');
const {createChatService,applyStreamUpdate,mapCompanionReply}=require('../../frontend/js/services/chat-service.js');
const rich=require('../../frontend/js/ui/rich-content.js');
const {createViews}=require('../../frontend/js/ui/workspace-views.js');
const {createStore}=require('../../frontend/js/state/workspace-store.js');

const ROOT=path.resolve(__dirname,'../..');
const read=file=>fs.readFileSync(path.join(ROOT,file),'utf8');

function body(text,step=1){
  const bytes=new TextEncoder().encode(text);
  return new ReadableStream({start(controller){for(let i=0;i<bytes.length;i+=step)controller.enqueue(bytes.slice(i,i+step));controller.close();}});
}
const event=value=>'data: '+JSON.stringify(value)+'\n\n';
const serviceFor=stream=>createChatService({fetchImpl:async()=>new Response(body(stream),{headers:{'Content-Type':'text/event-stream'}})});
const doneEvent=payload=>serviceFor(event({type:'done',...payload})).stream({question:'解释队列。',sources:[]},{});

function storage(initial={}){const data=new Map(Object.entries(initial));return{getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value),removeItem:key=>data.delete(key),data};}
function stateFor(messages=[]){return{courses:[],courseId:'course-default',messages,sessions:[],sessionId:'session-1',pending:false,draft:'',followupIndex:null,sidebarAskOpen:false,sidebarAskText:'',sidebarAskDraft:'',webSearch:false,deepThink:false,strictSources:false,fastMode:false,mode:'ask',quizIndex:0,documents:[],selectedDocuments:[],suggestionOffset:0};}
function viewsFor(state){const ctx={state,L,e:rich.escape,icon:()=>'',store:{},service:{capabilities:{}},rich,getAttachments:()=>[],getQueue:()=>[],getVoiceState:()=>({phase:'idle'})};return createViews(ctx,{titles:{},renders:{overview:()=>'',practice:()=>'',review:()=>''},currentQuestions:()=>[]});}
function messageHtml(message,overrides={}){return viewsFor({...stateFor([message]),...overrides}).renders.chat();}

function workspaceFor(state,{toast=()=>{},render=()=>{},persist=()=>true}={}){
  const saved=[globalThis.XueyaWorkspaceService,globalThis.XueyaFileCache,globalThis.XueyaRich];
  globalThis.XueyaRich=rich;
  globalThis.XueyaWorkspaceService={createService:()=>({capabilities:{}})};
  globalThis.XueyaFileCache={createCache:()=>({})};
  const {createWorkspace}=require('../../frontend/js/workspace-controller.js');
  const workspace=createWorkspace({state,L,e:rich.escape,icon:()=>'',persist,toast,render,sourceById:()=>null,allSources:()=>[],libraryService:{}});
  return{workspace,restore(){globalThis.XueyaWorkspaceService=saved[0];globalThis.XueyaFileCache=saved[1];globalThis.XueyaRich=saved[2];}};
}

test('chat contracts validate sourcePolicy, scopeKind and page while dropping unvalidated values',()=>{
  const request=C.normalizeChatRequest({question:' 队列 ',sourcePolicy:'strict',scopeKind:'explicit',page:'#space/knowledge',webSearch:true,deepThink:true,fastMode:true});
  assert.equal(request.sourcePolicy,'strict');assert.equal(request.scopeKind,'explicit');assert.equal(request.page,'#space/knowledge');assert.equal(request.webSearch,true);assert.equal(request.deepThink,true);assert.equal(request.fastMode,true);
  assert.equal(C.normalizeChatRequest({question:'队列',sourcePolicy:'augmented'}).sourcePolicy,'augmented');
  assert.equal(C.normalizeChatRequest({question:'队列',page:'ask'}).page,'ask');
  const invalid=C.normalizeChatRequest({question:'队列',sourcePolicy:'full',scopeKind:'all',page:'javascript:alert(1)',webSearch:'yes',deepThink:1});
  for(const key of ['sourcePolicy','scopeKind','page','webSearch','deepThink'])assert.equal(key in invalid,false,key);
  assert.equal('page' in C.normalizeChatRequest({question:'队列',page:'#space/ask foo'}),false);
});

test('chat stream forwards validated page/sourcePolicy/scopeKind/webSearch/deepThink and omits disabled flags',async()=>{
  const sent=[];
  const service=createChatService({fetchImpl:async(url,options)=>{
    sent.push({url,body:JSON.parse(options.body)});
    return new Response(event({type:'done',ok:true,answer:'答',sources:[],engine:'augmented-rag',answerStatus:'answered'})+'\n\n',{headers:{'Content-Type':'text/event-stream'}});
  }});
  await service.stream({question:'问题一',sources:[],webSearch:true,deepThink:true,page:'#space/knowledge',sourcePolicy:'strict',scopeKind:'explicit',documentIds:['doc-1']},{workflow:true});
  await service.stream({question:'问题二',sources:[],webSearch:false,deepThink:false,sourcePolicy:'bogus',scopeKind:'bogus',page:'javascript:alert(1)'},{workflow:true});
  assert.equal(sent[0].url,'/api/agent/stream');
  assert.equal(sent[0].body.page,'#space/knowledge');assert.equal(sent[0].body.sourcePolicy,'strict');assert.equal(sent[0].body.scopeKind,'explicit');assert.equal(sent[0].body.webSearch,true);assert.equal(sent[0].body.deepThink,true);assert.deepEqual(sent[0].body.documentIds,['doc-1']);
  assert.equal(sent[1].url,'/api/agent/stream');
  for(const key of ['page','sourcePolicy','scopeKind','webSearch','deepThink'])assert.equal(key in sent[1].body,false,key);
});

test('markdown content events stream incrementally and done.answer replaces the final text without a replay',async()=>{
  const updates=[];
  const message={role:'ai',text:'',reasoning:'',sources:[]};
  const stream=event({type:'workflow',stage:'generate',status:'running',label:'正在生成回答'})
    +event({type:'content',text:'{"answer":"第一段[1]',format:'markdown'})
    +event({type:'content',text:'。',format:'markdown'})
    +event({type:'content',text:'第二段[9]"}',format:'markdown'})
    +event({type:'done',ok:true,engine:'augmented-rag',answerStatus:'answered',answer:'第一段。第二段',sources:[],sourceDetails:[],notices:[],webStatus:{status:'ok'},retrieval:{status:'ok',warnings:[],conflicts:[]},sourcePolicy:'augmented',scopeKind:'default',deepThinkApplied:false,skipSuggestions:false,links:[{title:'打开资料库',hash:'#space/knowledge'},{title:'坏链接',hash:'javascript:alert(1)'}]});
  const result=await serviceFor(stream).stream({question:'解释队列。',sources:[]},{workflow:true,onUpdate(update){updates.push(update);applyStreamUpdate(message,update);}});
  const answerUpdates=updates.filter(update=>typeof update.answer==='string'&&update.answer!=='');
  assert.deepEqual(answerUpdates.map(update=>update.answer),['第一段[1]','第一段[1]。','第一段[1]。第二段[9]','第一段。第二段']);
  assert.equal(updates.some(update=>update.draft===true),false);
  const override=answerUpdates.at(-1);
  assert.equal(override.final,true);assert.equal(override.streamed,true);
  assert.equal(result.streamed,true);assert.equal(result.progressive,true);assert.equal(result.contentUpdates,3);
  assert.equal(result.answer,'第一段。第二段');assert.equal(message.text,'第一段。第二段');assert.ok(!message.draft);
  assert.equal(result.engine,'资料增强回答');assert.equal(result.online,true);assert.equal(result.deepThinkApplied,false);assert.equal(result.sourcePolicy,'augmented');assert.equal(result.scopeKind,'default');
  assert.deepEqual(result.links,[{title:'打开资料库',hash:'#space/knowledge'}]);
});

test('plain markdown deltas are accepted and a single legacy content event commits text directly',async()=>{
  const updates=[];
  const plain=await serviceFor(event({type:'content',text:'## 第一段',format:'markdown'})+event({type:'content',text:'\n\n第二段正文',format:'markdown'})+event({type:'done',ok:true,engine:'augmented-rag',answer:'## 第一段\n\n第二段正文',sources:[]})).stream({question:'问题',sources:[]},{onUpdate:update=>updates.push(update)});
  assert.deepEqual(updates.filter(update=>typeof update.answer==='string').map(update=>update.answer),['## 第一段','## 第一段\n\n第二段正文']);
  assert.equal(plain.streamed,true);assert.equal(plain.progressive,true);

  const legacyUpdates=[];
  const legacy=await serviceFor(event({type:'content',text:'{"answer":"旧规划单条完整回答。"}'})+event({type:'done',ok:true,engine:'deepseek',answer:'旧规划单条完整回答。',sources:[]})).stream({question:'问题',sources:[]},{onUpdate:update=>legacyUpdates.push(update)});
  assert.equal(legacy.streamed,true);assert.equal(legacy.progressive,false);assert.equal(legacy.contentUpdates,1);
  assert.deepEqual(legacyUpdates.filter(update=>typeof update.answer==='string').map(update=>update.answer),['旧规划单条完整回答。']);
  const legacyMessage={role:'ai',text:'',reasoning:'',sources:[]};
  for(const update of legacyUpdates)applyStreamUpdate(legacyMessage,update);
  assert.equal(legacyMessage.text,'旧规划单条完整回答。');
  assert.equal(legacyUpdates.some(update=>update.answer===''),false,'single content never clears the authoritative answer');
});

test('done partial keeps the answer and notices, marks it incomplete and never suggests follow-ups',async()=>{
  const result=await doneEvent({ok:true,engine:'augmented-rag',answerStatus:'partial',answer:'已生成的部分正文。',sources:[],notices:[{code:'OUTPUT_TRUNCATED',message:'输出达到上限，回答未完成。'}],skipSuggestions:false,webStatus:{status:'skipped',reason:'STRICT'}});
  assert.equal(result.answerStatus,'partial');assert.equal(result.answer,'已生成的部分正文。');assert.equal(result.engine,'回答未完成');assert.equal(result.online,false);assert.equal(result.skipSuggestions,true);
  assert.ok(result.notices.some(notice=>notice.code==='OUTPUT_TRUNCATED'&&notice.message.includes('达到上限')));
  assert.equal(result.webStatus.status,'skipped');
  for(const status of ['stale','unavailable','cancelled']){
    const failure=await doneEvent({ok:true,engine:'augmented-rag',answerStatus:status,answer:'本次未能完成。',sources:[],reason:'TEST_REASON'});
    assert.equal(failure.answerStatus,status);assert.equal(failure.engine,'回答未完成');assert.equal(failure.online,false);assert.equal(failure.skipSuggestions,true);
  }
  const emptyStale=await doneEvent({ok:true,engine:'augmented-rag',answerStatus:'stale',answer:'',sources:[]});
  assert.equal(emptyStale.answerStatus,'stale');assert.ok(emptyStale.answer.length>0);assert.ok(Array.isArray(emptyStale.notices));
});

test('a network break after content or reasoning returns a partial result and never a generic success fallback',async()=>{
  const partial=await serviceFor(event({type:'content',text:'{"answer":"已经收到的正文',format:'markdown'})).stream({question:'二叉搜索树',sources:L.sources});
  assert.equal(partial.answerStatus,'partial');assert.equal(partial.answer,'已经收到的正文');assert.equal(partial.engine,'回答未完成');assert.equal(partial.online,false);assert.equal(partial.skipSuggestions,true);assert.equal(partial.streamed,true);
  assert.equal(partial.sources.length,0);assert.ok(partial.notices.some(notice=>notice.code==='STREAM_INTERRUPTED'));

  const reasoningOnly=await serviceFor(event({type:'reasoning',text:'先分析定义，再比较复杂度。'})).stream({question:'二叉搜索树',sources:L.sources});
  assert.equal(reasoningOnly.answerStatus,'partial');assert.equal(reasoningOnly.engine,'回答未完成');assert.equal(reasoningOnly.reasoning,'先分析定义，再比较复杂度。');assert.equal(reasoningOnly.streamed,false);assert.equal(reasoningOnly.skipSuggestions,true);

  const malformed=await serviceFor(event({type:'content',text:'{"answer":"第一段'})+'data: broken JSON\n\n').stream({question:'二叉搜索树',sources:[]});
  assert.equal(malformed.answerStatus,'partial');assert.equal(malformed.answer,'第一段');
});

test('done merges course, web and guide sources, keeps notices/status fields and maps new engine labels',async()=>{
  const course={id:'c1',title:'教材',location:'第1章',quote:'课程原文'};
  const web={id:'web-1',title:'网页',location:'https://example.com/a',url:'https://example.com/a',isWeb:true,quote:'网页摘要'};
  const guide={id:'g1',title:'系统指南',location:'#space/knowledge',route:'system',kind:'guide',quote:'指南原文'};
  const result=await doneEvent({ok:true,engine:'augmented-rag',answerStatus:'answered',answer:'综合回答。',sources:['c1','web-1','g1','missing'],sourceDetails:[course,web],sourceObjects:[guide],notices:[{code:'WEB_SEARCH_FAILED',message:'联网检索未成功，已使用课程资料回答。'}],webStatus:{status:'failed',reason:'TIMEOUT'},retrieval:{status:'degraded',warnings:['VECTOR_UNAVAILABLE'],conflicts:[{a:1}]},links:[{title:'资料库',hash:'#space/knowledge'}],semanticReview:{status:'not-run'}});
  assert.deepEqual(result.sources.map(source=>source.id),['c1','web-1','g1']);
  assert.equal(result.sources[1].isWeb,true);assert.equal(result.sources[2].isGuide,true);
  assert.equal(result.engine,'资料增强回答');assert.equal(result.online,true);
  assert.equal(result.notices[0].code,'WEB_SEARCH_FAILED');assert.equal(result.webStatus.status,'failed');assert.equal(result.webStatus.reason,'TIMEOUT');
  assert.equal(result.retrieval.status,'degraded');assert.deepEqual(result.retrieval.warnings,['VECTOR_UNAVAILABLE']);
  assert.deepEqual(result.links,[{title:'资料库',hash:'#space/knowledge'}]);assert.deepEqual(result.semanticReview,{status:'not-run'});

  const labels=[['augmented-rag','资料增强回答'],['augmented-web','联网增强回答'],['general-chat','通用回答'],['system-guide','系统指南'],['guide-not-found','系统指南未收录'],['learning-data','学习数据'],['deepseek','资料问答'],['local-workflow','本地学习流程'],['assistant-info','应用信息'],['general-chat-unavailable','通用问答暂不可用']];
  for(const [engine,label] of labels){const value=await doneEvent({ok:true,engine,answerStatus:'answered',answer:'回答。',sources:[]});assert.equal(value.engine,label,engine);}
  for(const engine of ['system-guide','guide-not-found','learning-data']){const value=await doneEvent({ok:true,engine,answerStatus:'answered',answer:'回答。',sources:[]});assert.equal(value.skipSuggestions,true,engine);}
});

test('rich content renders Markdown links only when their URL is in allowedUrls',()=>{
  const markdown='[允许](https://example.com/a) [拒绝](https://evil.example/x) [脚本](javascript:alert(1))';
  const filtered=rich.render(markdown,{allowedUrls:['https://example.com/a']});
  assert.match(filtered,/<a href="https:\/\/example\.com\/a"[^>]*>允许<\/a>/);
  assert.doesNotMatch(filtered,/href="https:\/\/evil\.example/);
  assert.match(filtered,/\[拒绝\]\(https:\/\/evil\.example\/x\)/);
  assert.doesNotMatch(filtered,/<a [^>]*href="javascript:/);
  assert.doesNotMatch(rich.render(markdown,{allowedUrls:[]}),/<a /);
  assert.match(rich.render(markdown),/<a href="https:\/\/evil\.example\/x"/,'non-chat calls keep compatibility');
  assert.match(rich.inline('[来源](https://example.com/a)',{allowedUrls:[{url:'https://example.com/a'}]}),/<a /);
  assert.match(rich.inline('[来源](https://example.com/a)',{allowedUrls:[{location:'https://example.com/a'}]}),/<a /);
  assert.doesNotMatch(rich.inline('[来源](https://evil.example/x)',{allowedUrls:[{url:'https://example.com/a'}]}),/<a /);
});

test('chat messages enforce allowed links, show notices/links and suppress suggestions for incomplete or guide answers',()=>{
  const off=viewsFor(stateFor()).renders.chat();
  assert.match(off,/data-toggle-strict/);assert.match(off,/仅资料/);assert.match(off,/仅依据课程\/指南/);assert.match(off,/不联网/);assert.match(off,/不补充外部知识/);
  assert.match(off,/data-toggle-strict[^>]*aria-pressed="false"/);
  const on=viewsFor({...stateFor(),strictSources:true}).renders.chat();
  assert.match(on,/data-toggle-strict[^>]*aria-pressed="true"/);assert.match(on,/仅资料已开启/);

  const linkHtml=messageHtml({id:'m1',role:'ai',engine:'资料增强回答',answerStatus:'answered',text:'[允许](https://example.com/a) [拒绝](https://evil.example/x)',sources:[{id:'web-1',title:'网页',location:'https://example.com/a',url:'https://example.com/a',isWeb:true}]});
  assert.match(linkHtml,/<a href="https:\/\/example\.com\/a"/);assert.doesNotMatch(linkHtml,/href="https:\/\/evil\.example/);
  const streamHtml=messageHtml({id:'m2',role:'ai',engine:'正在回答',text:'[模型链接](https://example.com/a)',sources:[]});
  assert.doesNotMatch(streamHtml,/<a href="https:\/\/example\.com\/a"/);
  assert.match(streamHtml,/\[模型链接\]\(https:\/\/example\.com\/a\)/);

  const partial=messageHtml({id:'m3',role:'ai',engine:'资料增强回答',answerStatus:'partial',text:'这是已生成的部分正文。',sources:[],notices:[{code:'MODEL_TRUNCATED',message:'模型输出被截断。'}],webStatus:{status:'failed',reason:'TIMEOUT'},retrieval:{status:'degraded',warnings:['VECTOR_UNAVAILABLE'],conflicts:[]}});
  assert.match(partial,/回答未完成/);assert.match(partial,/这是已生成的部分正文。/);assert.match(partial,/模型输出被截断/);assert.match(partial,/capability-note/);assert.match(partial,/联网检索未能完成/);assert.match(partial,/检索降级/);
  assert.doesNotMatch(partial,/suggested-followup-box/);
  const stale=messageHtml({id:'m4',role:'ai',engine:'资料增强回答',answerStatus:'stale',text:'旧内容',sources:[]});
  assert.match(stale,/回答未完成/);assert.doesNotMatch(stale,/suggested-followup-box/);

  const guideHtml=messageHtml({id:'m5',role:'ai',engine:'资料增强回答',answerStatus:'answered',text:'入口在资料库。',sources:[{id:'g1',title:'系统指南',location:'#space/knowledge',quote:'指南原文',kind:'guide'}],links:[{title:'打开资料库',hash:'#space/knowledge'},{title:'坏链接',hash:'javascript:alert(1)'}]});
  assert.match(guideHtml,/citation-guide/);assert.match(guideHtml,/点击查看系统指南依据与原文/);assert.match(guideHtml,/data-open-hash="#space\/knowledge"/);assert.match(guideHtml,/打开资料库/);assert.doesNotMatch(guideHtml,/javascript:alert/);assert.doesNotMatch(guideHtml,/坏链接/);
  for(const engine of ['系统指南','系统指南未收录','学习数据']){
    const html=messageHtml({id:'m6',role:'ai',engine,answerStatus:'answered',text:'说明。',sources:[]});
    assert.doesNotMatch(html,/suggested-followup-box/,engine);
  }
  const normal=messageHtml({id:'m7',role:'ai',engine:'资料增强回答',answerStatus:'answered',text:'正常回答。',sources:[]});
  assert.match(normal,/suggested-followup-box/);
});

test('workspace persists webSearch/deepThink/strictSources with false defaults and per-course state',()=>{
  const disk=storage();let counter=0;const create=()=>createStore({storage:disk,learning:L,id:()=>String(++counter)});
  const store=create();
  assert.equal(store.state.webSearch,false);assert.equal(store.state.deepThink,false);assert.equal(store.state.strictSources,false);
  store.state.webSearch=true;store.state.deepThink=true;store.state.strictSources=true;assert.equal(store.persist(),true);
  const reopened=create();
  assert.equal(reopened.state.webSearch,true);assert.equal(reopened.state.deepThink,true);assert.equal(reopened.state.strictSources,true);
  reopened.state.strictSources=false;reopened.persist();
  const other=reopened.addCourse('第二课程');
  assert.equal(other.data.strictSources,false);assert.equal(reopened.state.strictSources,false);assert.equal(reopened.state.webSearch,false);
  reopened.state.strictSources=true;reopened.persist();
  reopened.switchCourse('course-default');assert.equal(reopened.state.strictSources,false);assert.equal(reopened.state.webSearch,true);
  reopened.switchCourse(other.id);assert.equal(reopened.state.strictSources,true);
});

test('controller toggles strict sources and clears removed document ids from state and localStorage scopes',()=>{
  const state={...stateFor(),selectedDocuments:['doc-1','doc-2'],sessions:[{id:'session-1',scopeDocumentIds:['doc-1','doc-2']},{id:'session-2',scopeDocumentIds:['doc-1']}],sessionId:'session-1',courseId:'course-default'};
  const storageMap=new Map([['xueya-c-learning:course-default:scope:session-1',JSON.stringify(['doc-1','doc-2'])],['xueya-c-learning:course-default:scope:session-2',JSON.stringify(['doc-1'])]]);
  const previousStorage=globalThis.localStorage;
  globalThis.localStorage={getItem:key=>storageMap.has(key)?storageMap.get(key):null,setItem:(key,value)=>storageMap.set(key,value),removeItem:key=>storageMap.delete(key),key:index=>[...storageMap.keys()][index]??null,get length(){return storageMap.size;}};
  const toasts=[],saved=[];let renders=0;
  const {workspace,restore}=workspaceFor(state,{toast:text=>toasts.push(text),persist:()=>{saved.push(1);return true;},render:()=>{renders+=1;}});
  try{
    workspace.handleClick({dataset:{toggleStrict:''}});
    assert.equal(state.strictSources,true);assert.match(toasts.at(-1),/仅资料已开启/);assert.match(toasts.at(-1),/不联网/);assert.match(toasts.at(-1),/不补充外部知识/);
    workspace.handleClick({dataset:{toggleStrictSources:''}});
    assert.equal(state.strictSources,false);assert.match(toasts.at(-1),/仅资料已关闭/);
    workspace.removeDocumentFromScopes('doc-1');
    assert.deepEqual(state.selectedDocuments,['doc-2']);
    assert.deepEqual(state.sessions[0].scopeDocumentIds,['doc-2']);
    assert.deepEqual(state.sessions[1].scopeDocumentIds,[]);
    assert.deepEqual(JSON.parse(storageMap.get('xueya-c-learning:course-default:scope:session-1')),['doc-2']);
    assert.deepEqual(JSON.parse(storageMap.get('xueya-c-learning:course-default:scope:session-2')),[]);
  }finally{restore();globalThis.localStorage=previousStorage;}
});

test('followupIndex is read before history construction and only cleared after the request is built',()=>{
  const state={...stateFor(),messages:[{role:'user',text:'第一问'},{role:'ai',engine:'资料增强回答',text:'第一答',sources:[{id:'s1',title:'教材',quote:'q1'}]},{role:'user',text:'第二问'},{role:'ai',engine:'资料增强回答',text:'第二答',sources:[{id:'s2',title:'教材',quote:'q2'}]}],followupIndex:1};
  const {workspace,restore}=workspaceFor(state);
  try{
    const input=workspace.historyFor('针对第一答继续');
    assert.deepEqual(input.history,[{role:'user',content:'第一问'},{role:'assistant',content:'第一答'}]);
    assert.deepEqual(input.previousSources.map(source=>source.id),['s1']);
  }finally{restore();}
  const app=read('frontend/js/app.js');
  const askStart=app.indexOf('function ask(question)'),askNowStart=app.indexOf('async function askNow(clean'),uploadStart=app.indexOf('function upload(files)');
  const askBody=app.slice(askStart,askNowStart),askNowBody=app.slice(askNowStart,uploadStart);
  const callPos=askBody.indexOf('startAsk(clean')>=0?askBody.indexOf('startAsk(clean'):askBody.indexOf('askNow(clean)');
  assert.ok(callPos>0);assert.doesNotMatch(askBody.slice(0,callPos),/state\.followupIndex\s*=\s*null/);
  const historyPos=askNowBody.indexOf('workspace.historyFor(clean)'),clearPos=askNowBody.indexOf('state.followupIndex=null');
  assert.ok(historyPos===askNowBody.indexOf('workspace.historyFor(clean)')&&historyPos>=0&&clearPos>historyPos);
  assert.match(askNowBody,/page:location\.hash/);
  assert.match(askNowBody,/sourcePolicy:state\.strictSources\?'strict':'augmented'/);
  assert.match(askNowBody,/scopeKind/);assert.match(askNowBody,/'explicit'/);assert.match(askNowBody,/'default'/);assert.match(askNowBody,/'none'/);
  assert.match(askNowBody,/localStorage\.getItem/);
  const inlineEnd=app.indexOf('window.XueyaAskInline');const inlineBody=app.slice(app.indexOf('async function askInline'),inlineEnd);
  assert.match(inlineBody,/page:location\.hash/);assert.match(inlineBody,/sourcePolicy:state\.strictSources\?'strict':'augmented'/);
  const companionStart=app.indexOf('async function askCompanion'),companionEnd=app.indexOf('window.XueyaAskCompanion');
  assert.match(app.slice(companionStart,companionEnd),/page:location\.hash/);
  // streamReveal/typewriter playback removal in askNow is owned by the app.js change.
  // Verify the authoritative helper contract here rather than pinning app.js internals
  // while that separate edit is in flight.
  const direct={role:'ai',text:''};
  applyStreamUpdate(direct,{answer:'最终回答。',final:true});
  assert.equal(direct.text,'最终回答。');
});

test('companion replies map unavailable/not_found, source excerpts and hash whitelist',()=>{
  const notFound=mapCompanionReply({status:'not_found',route:'system',engine:'guide-not-found',answer:'系统使用指南暂未收录这个问题。',sources:[],links:[{title:'资料库',hash:'#space/knowledge'},{title:'脚本',hash:'javascript:alert(1)'},{title:'越界',hash:'#space/../admin'},{title:'首页',hash:'#home'}]});
  assert.equal(notFound.status,'not_found');assert.equal(notFound.answerStatus,'not_found');assert.equal(notFound.engine,'系统指南未收录');assert.equal(notFound.online,false);
  assert.deepEqual(notFound.links,[{title:'资料库',hash:'#space/knowledge'}]);
  const unavailable=mapCompanionReply({status:'unavailable',route:'general',engine:'general-unavailable',answer:'通用问答服务暂时不可用。',sources:[],links:[]});
  assert.equal(unavailable.status,'unavailable');assert.equal(unavailable.answerStatus,'unavailable');assert.equal(unavailable.engine,'通用问答暂不可用');assert.equal(unavailable.online,false);assert.notEqual(unavailable.answerStatus,'answered');
  const guide=mapCompanionReply({status:'ok',route:'system',engine:'system-guide',answer:'入口在资料库。',sources:[{title:'资料库',path:'#space/knowledge',location:'#space/knowledge',excerpt:'在资料库中查看课程资料。'}],links:[{title:'资料库',hash:'#space/knowledge'}]});
  assert.equal(guide.engine,'系统指南');assert.equal(guide.answerStatus,'answered');assert.equal(guide.sources[0].quote,'在资料库中查看课程资料。');assert.equal(guide.sources[0].isGuide,true);assert.match(guide.sources[0].location,/#space\/knowledge/);
  const general=mapCompanionReply({status:'ok',route:'general',engine:'general-chat',answer:'通用回答。',sources:[],links:[]});
  assert.equal(general.engine,'通用回答');assert.equal(general.answerStatus,'answered');assert.equal(general.online,true);
  const emptyUnavailable=mapCompanionReply({status:'unavailable',route:'general',engine:'general-unavailable',answer:''});
  assert.equal(emptyUnavailable.answerStatus,'unavailable');assert.ok(emptyUnavailable.answer.trim().length>0);
  const companion=read('frontend/js/study-companion.js');
  assert.match(companion,/answerStatus === 'unavailable'/);assert.match(companion,/answer\.failed = true/);assert.match(companion,/resultStatus === 'not_found'/);
  assert.match(companion,/companionSource\(/);assert.match(companion,/copy\.quote = typeof copy\.excerpt/);
});
