/* Personal libraries use their own routes while the platform keeps document storage scoped. */
(() => {
'use strict';
window.XueyaKnowledgeBase={create({state,store,toast,render}){
 const e=window.XueyaRich.escape,$=s=>document.querySelector(s),uid=()=>crypto.randomUUID();
 const labels={queued:'等待处理',running:'正在处理',cancelling:'正在取消',succeeded:'处理完成',failed:'处理失败',cancelled:'已取消',unknown:'结果待核对'};
 const errors={AUTH_REQUIRED:'会话已变化，请刷新页面',EXTERNAL_CONFIRMATION_REQUIRED:'请先确认外部 API 调用',VERSION_CONFLICT:'资料已更新，请刷新后再操作',EMBEDDING_UNAVAILABLE:'向量服务未配置，仍可使用关键词检索',OCR_UNAVAILABLE:'文字识别服务未配置',KNOWLEDGE_REVIEW_REQUIRED:'请先校正并确认当前资料修订',OCR_SUBMISSION_UNKNOWN:'提交结果未知，请先核对平台任务，不能自动重新提交',OCR_REMOTE_FAILED:'远端解析失败，请核对平台任务',OCR_TASK_RECEIPT_MISSING:'缺少远端任务回执，请核对用量',PAID_RETRY_FORBIDDEN:'请先到任务与用量核对外部请求',TEMPORARY_FILE_FORBIDDEN:'已跳过 Office 临时文件',FILE_TOO_LARGE:'PDF 最大64MB，其他资料最大10MB，文本最大1MB',REPLACEMENT_NOT_READY:'新 PDF 仍有未识别页面，请先完成文字识别；旧 PPT 尚未移除',OCR_PAGE_LIMIT:'每次最多识别64页，请分批处理',OCR_BATCH_TOO_LARGE:'本批图片过大，请减少识别页数',INVALID_OCR_PAGES:'所选页面已处理或发生变化，请刷新',OCR_PDF_REQUIRED:'文字识别仅适用于PDF',JOB_NOT_RETRYABLE:'该任务当前不能重试',IDEMPOTENCY_CONFLICT:'同一次操作的内容已变化，请重新操作'};
 const KINDS={pdf:'PDF',md:'MD',txt:'TXT',docx:'DOCX',pptx:'PPTX'};
 const BLOCKS={paragraph:'正文',heading:'标题',table:'表格',code:'代码',formula:'公式',list:'列表',image:'图片'};
 const MODES=[['lexical','关键词（本地规则）'],['hybrid','关键词＋向量'],['vector','向量'],['rerank','向量＋重排']];
 const SEARCH_WARNINGS={EMBEDDING_UNAVAILABLE:'向量服务未配置，本次使用关键词检索',VECTOR_INDEX_UNAVAILABLE:'尚未为当前模型建立向量索引，本次使用关键词检索',RERANK_UNAVAILABLE:'重排服务未配置或不可用，已保留融合排序',VECTOR_API_UNAVAILABLE:'向量调用未完成，请到任务与用量核对',RERANK_API_UNAVAILABLE:'重排调用未完成，请到任务与用量核对',RERANK_BUDGET_EXCEEDED:'候选文字超过重排预算，已保留融合排序'};
 let listOpen=true,uploadDialog=null,pendingFiles=[],uploadMessage='',uploadError=false;
 let course='',epoch=0,data=null,bases=[],linkedCourses=[],independentApi=false,timer=null,loading=false,busy=false,reader=null,chapter='',kindFilter='',statusFilter='',sortBy='name',filter='',query='',results=null,notice='',token='',uploadChapter='',searchMode='lexical',externalConfirmed=false,paidConfirmed=false;
 let uploadState=null,searching=false,searchError=null,searchErrorCode='',lastSearchMode='lexical',syncedAt='',focusTarget='',loadError='';
 let visualPreview=null,visualPack=null,replacementPreview=null,reviewDoc=null,reviewArtifact=null;
 let selectedIds=new Set(),rowMenu=null,rowMenuDocId='';
 let dragDepth=0,inlineHits=null,inlineSearching=false,inlineSearchQuery='',inlineSearchTimer=null,inlineSearchSeq=0,readerScrollTimer=null,readerCurrentDocId='';
 let drawerOpen=false,drawerDocId='',drawerDrafts=new Map(),drawerThreads=new Map(),drawerPaintRaf=null;
 let readerLibraryId='',readerLoad=null,readerSequence=0,readerOpener=null,tocOpen=true,assistantWidth=350;
 let pendingCitation=null,taskFailures=0,readerSession=null;
 const libraryThread='*';
 const terminal=new Set(['succeeded','failed','cancelled','unknown']);
 const activeTask=task=>Boolean(task&&!terminal.has(task.status));
 const libraryHash=id=>'#space/knowledge/'+encodeURIComponent(id);
 function routeLibrary(){try{return decodeURIComponent(location.hash.split('/')[2]||'');}catch{return '';}}
 const catalogCache=new Map(),catalogPending=new Map(),catalogSeq=new Map(),basesPending={value:null},readMemo=new Map(),readInflight=new Map(),knownVersions=new Map();
 let basesCache=null,basesAt=0,cacheGeneration=0,pendingReload=null;
 const CATALOG_TTL=60000,READ_MEMO_MAX=12,CATALOG_CACHE_MAX=4;
 function invalidateKnowledgeCache(){cacheGeneration++;catalogCache.clear();catalogPending.clear();basesCache=null;basesAt=0;basePendingClear();readMemo.clear();knownVersions.clear();}
 function basePendingClear(){basesPending.value=null;}
 window.addEventListener('xueya:knowledge-changed', event => {
  invalidateKnowledgeCache();
  for (const id of event.detail?.deletedDocumentIds || []) removeDocumentFromScopes(id);
 });
 const n=value=>{const number=Number(value);return Number.isFinite(number)?number:0;};
 const button=(text,action,id='',extra='')=>`<button type="button" class="button button-outline button-small" data-kb="${action}" data-id="${e(id)}" ${extra}>${e(text)}</button>`;
 const ALL_BASES='__all__';
 const valid=g=>g===epoch&&state.view==='knowledge'&&(course===ALL_BASES?(!routeLibrary()||routeLibrary()===ALL_BASES):course===routeLibrary());
 function docCourse(docOrId,fallback=course){
  const doc=typeof docOrId==='object'&&docOrId?docOrId:(data?.documents||[]).find(item=>item.id===docOrId);
  if(doc?._baseId)return doc._baseId;
  if(fallback&&fallback!==ALL_BASES)return fallback;
  return bases.find(b=>b.id==='course-default')?.id||bases[0]?.id||'course-default';
 }
 function removeDocumentFromScopes(documentId){
  if(course!==state.courseId)return;
  state.selectedDocuments=(state.selectedDocuments||[]).filter(value=>value!==documentId);
  for(const session of state.sessions||[])if(Array.isArray(session.scopeDocumentIds))session.scopeDocumentIds=session.scopeDocumentIds.filter(value=>value!==documentId);
  try{
   const keyFor=sessionId=>(window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+state.courseId+':scope:'+sessionId);
   const sessionIds=new Set([state.sessionId,...(state.sessions||[]).map(session=>session.id)]);
   for(const sessionId of sessionIds){const key=keyFor(sessionId);const raw=localStorage.getItem(key);if(raw==null)continue;let value;try{value=JSON.parse(raw);}catch{continue;}if(Array.isArray(value)&&value.includes(documentId))localStorage.setItem(key,JSON.stringify(value.filter(item=>item!==documentId)));}
  }catch{}
 }
 function fmtSize(bytes){const size=n(bytes);if(!size)return '—';if(size<1024)return size+' B';if(size<1048576)return (size/1024).toFixed(1)+' KB';return (size/1048576).toFixed(2)+' MB';}
 function fmtDate(value){if(!value)return '—';const dt=new Date(value);if(Number.isNaN(dt.getTime()))return '—';const y=dt.getFullYear(),m=String(dt.getMonth()+1).padStart(2,'0'),d=String(dt.getDate()).padStart(2,'0');return y+'-'+m+'-'+d;}
 function displayName(name){const raw=String(name||'');const stripped=raw.replace(/\s*[(（]\d+[)）](?=\.[^./\\]+$|$)/,'').trim();return stripped||raw;}
 function fmtTime(date){try{return date.toLocaleTimeString('zh-CN',{hour12:false});}catch{return '';}}
 function fmtScore(value){const score=Number(value);if(!Number.isFinite(score))return '';return score>=1?score.toFixed(2):score.toFixed(4);}
 function modeLabel(value){return (MODES.find(mode=>mode[0]===value)||[value,value])[1];}
 function kindLabel(kind){return KINDS[String(kind||'').toLowerCase()]||'—';}
 function statusText(d){return !d.sourceCount&&d.kind==='pdf'&&d.review?.pendingPages.length?'待文字识别 · '+d.review.pendingPages.length+' 页':d.sourceCount&&d.review?.pendingPages.length?'已解析 · '+d.review.pendingPages.length+' 页待识图或空白核对':!d.sourceCount&&d.review?.blankPages.length?'已核对空白页 · 无可检索正文':d.status||'待解析';}
 function pageSelectionText(d){const p=d.pageSelection;if(!p)return '';const ranges=[];for(const page of p.pages){const last=ranges[ranges.length-1];if(last&&last[1]+1===page)last[1]=page;else ranges.push([page,page]);}return '仅收录原PDF第 '+ranges.map(([a,b])=>a===b?a:a+'—'+b).join('、')+' 页 · 原件共 '+p.originalPageCount+' 页';}
 function errorHint(){
  if(searchErrorCode==='EMBEDDING_UNAVAILABLE')return '<p class="lw-hint">向量服务未配置：请在本机 .env 配置 RAG_EMBEDDING_API_KEY 与 RAG_EMBEDDING_MODEL 后重启服务，再使用向量或混合检索。</p>';
  if(searchErrorCode==='EXTERNAL_CONFIRMATION_REQUIRED')return '<p class="lw-hint">向量、混合或重排检索会调用外部服务，请先勾选“确认将问题发送给外部向量或重排服务”。</p>';
  if(searchErrorCode==='AUTH_REQUIRED')return '<p class="lw-hint">登录会话已变化，请刷新页面后重新检索。</p>';
  if(searchErrorCode==='NETWORK')return '<p class="lw-hint">请确认本机服务正在运行，然后刷新页面重试。</p>';
  return '';
 }
 function docStatusInfo(d){
  if(d.archived)return {key:'archived',label:'已归档',tone:'muted'};
  if(activeTask(d.task))return {key:'processing',label:'处理中',tone:'processing',active:true};
  if(d.task&&['failed','unknown'].includes(d.task.status))return {key:'failed',label:'处理失败',tone:'error'};
  if(d.canAsk===false||d.originalAvailable===false||n(d.sourceCount)<=0||d.reviewReady===false||d.review?.pendingPages?.length)return {key:'review',label:'需要处理',tone:'warn'};
  return {key:'ready',label:'可问答',tone:'ready'};
 }
 async function api(path,value,options={}){
  if(!token)token=window.XueyaPlatform?.token||'';
  if(!token){const r=await fetch('/api/platform/bootstrap');if(!r.ok)throw Error('请启动本地服务并登录后使用知识库');token=(await r.json()).token;}
  let response;
  try{response=await fetch('/api/platform/'+path,{method:value!==undefined?'POST':'GET',headers:{'X-Xueya-Token':token,...(value!==undefined&&!(value instanceof File)?{'Content-Type':'application/json'}:{}),...options.headers},signal:options.signal,body:value===undefined?undefined:value instanceof File?value:JSON.stringify(value)});}
  catch(networkFailure){if(networkFailure?.name==='AbortError')throw networkFailure;const failure=Error('无法连接本机服务，请确认服务已启动并刷新页面。');failure.code='NETWORK';throw failure;}
  const result=await response.json().catch(()=>null);
  if(!response.ok||!result?.ok){const failure=Error(errors[result?.error]||result?.error||'操作未完成');failure.code=result?.error||'';throw failure;}
  if(value!==undefined&&!/^knowledge\/search(?:\?|$)/.test(path)){invalidateKnowledgeCache();if(course===state.courseId)window.dispatchEvent(new Event('xueya:materials-changed'));}
  return result;
 }
 let countCourse='',countAt=0,countLoading=false,basesRequest=null;
 function readBases(force=false){
  if(!force&&basesCache&&Date.now()-basesAt<CATALOG_TTL)return Promise.resolve(basesCache);
  if(basesPending.value)return basesPending.value;
  const generation=cacheGeneration;
  basesPending.value=api('knowledge/bases?independent=1').then(result=>{if(generation===cacheGeneration){basesCache=result;basesAt=Date.now();}return result;}).finally(()=>{if(generation===cacheGeneration)basesPending.value=null;});
  return basesPending.value;
 }
 async function readCatalog(id,force=false){
  const cached=catalogCache.get(id);
  if(!force&&cached&&Date.now()-cached.at<CATALOG_TTL)return cached.value;
  if(!force&&catalogPending.has(id))return catalogPending.get(id);
  const generation=cacheGeneration,seq=(catalogSeq.get(id)||0)+1;catalogSeq.set(id,seq);
  const pending=api('knowledge/catalog?'+new URLSearchParams({courseId:id})).then(result=>{
   if(generation===cacheGeneration&&seq===catalogSeq.get(id)){
    catalogCache.set(id,{value:result,at:Date.now()});
    while(catalogCache.size>CATALOG_CACHE_MAX)catalogCache.delete(catalogCache.keys().next().value);
    for(const doc of result.documents||[])knownVersions.set(id+':'+doc.id,String(doc.version??doc.contentRevision??''));
   }
   return result;
  }).finally(()=>{if(catalogPending.get(id)===pending)catalogPending.delete(id);});
  catalogPending.set(id,pending);return pending;
 }
 function readVersion(id,libraryId){const doc=libraryId===course&&(data?.documents||[]).find(item=>item.id===id);return String(doc?doc.version??doc.contentRevision??'':(knownVersions.get(libraryId+':'+id)||''));}
 function rememberRead(key,value){readMemo.delete(key);readMemo.set(key,value);while(readMemo.size>READ_MEMO_MAX)readMemo.delete(readMemo.keys().next().value);}
 async function cachedRead(action,id,libraryId=course,signal){
   if(action==='source')return api('rag/read?'+new URLSearchParams({sourceId:id,courseId:libraryId}),undefined,{signal});
   const version=readVersion(id,libraryId);
   const key=action+':'+libraryId+':'+id+':'+version;
   if(readMemo.has(key)){const hit=readMemo.get(key);readMemo.delete(key);readMemo.set(key,hit);return hit;}
   if(!signal&&readInflight.has(key))return readInflight.get(key);
   const browser=window.XueyaWorkspaceStorage;
   if(version&&browser&&typeof browser.getCache==='function'){try{
    const saved=await browser.getCache('read:'+key);
    if(saved?.value&&typeof saved.value==='object'){rememberRead(key,saved.value);return saved.value;}
   }catch{}}
   const pending=api('library/read?'+new URLSearchParams({documentId:id,courseId:libraryId}),undefined,{signal});
   if(!signal)readInflight.set(key,pending);
   try{const value=await pending;if(version){rememberRead(key,value);if(browser&&typeof browser.setCache==='function')try{await browser.setCache('read:'+key,value);void browser.pruneCache?.('read:',8)?.catch?.(()=>{});}catch{}}return value;}finally{if(!signal)readInflight.delete(key);}
 }
 async function refreshCount(){
  if(!window.XueyaPlatform?.available||state.view==='knowledge'||countLoading||countCourse===state.courseId&&Date.now()-countAt<15000)return;
  const id=state.courseId;countLoading=true;
  if(!bases.length)void readBases().then(value=>{bases=value.bases||[];}).catch(()=>{});
  try{const result=await readCatalog(id);if(state.courseId!==id)return;if(course===id&&state.view!=='knowledge'){data=result;syncedAt=fmtTime(new Date());}state.documentCount=result.summary.documents;countCourse=id;countAt=Date.now();if(!window.XueyaWorkspaceAppearance.isOriginal()&&$('#documentCount'))$('#documentCount').textContent=state.documentCount;document.querySelectorAll('[data-document-total]').forEach(el=>el.textContent=state.documentCount+' 份资料');store.persist();}catch{}finally{countLoading=false;if(state.courseId!==id)void refreshCount();}
 }
 function demoNotice(){const d=data?.demoImport;if(!d)return '';const active=['preparing','running'].includes(d.status),total=Number(d.total)||17,done=Number(d.completed)||0;
  if(active)return `<div class="kb-demo-import" data-demo-status="${e(d.status)}"><strong>${d.status==='preparing'?'首次启动，正在校验演示课件':'正在准备演示知识库'}</strong><p>已准备 ${done} / ${total} 份课件${d.currentFile?' · '+e(d.currentFile):''}。完成后可直接检索，无需模型密钥。可离开本页，后台会继续处理。</p><progress max="${total}" value="${done}" aria-label="演示课件导入进度"></progress></div>`;
  if(d.status==='completed')return `<div class="kb-demo-import" data-demo-status="completed">已完成首次课件准备。当前知识库有 ${Number(data?.summary.documents)||0} 份资料，可供问答参考，也可以查看资料原文。</div>`;
  if(['failed','interrupted'].includes(d.status)){const reason=d.error?.includes('HASH')?'文件校验未通过，请重新下载完整仓库。':d.error?.includes('UNAVAILABLE')?'课件文件缺失或无法读取，请重新下载完整仓库。':'请检查当前资料后重试；你已修改的内容不会被覆盖。';return `<div class="kb-demo-import" data-demo-status="${e(d.status)}"><strong>演示课件尚未准备完成</strong><p>已完成的资料会保留。${reason}</p>${button('重试准备演示课件','demo-retry')}</div>`;}
  return '';}
 function schedule(){
  clearTimeout(timer);
  if(course&&state.view==='knowledge'&&(data?.documents?.some(d=>activeTask(d.task))||['preparing','running'].includes(data?.demoImport?.status))){
   timer=setTimeout(()=>void pollTasks(),Math.min(10000,2200*(taskFailures+1)));
  }
 }
 async function pollTasks(){
  const g=epoch,idCourse=course;
  const pending=(data?.documents||[]).filter(d=>activeTask(d.task));
  if(!pending.length){await load(false,{force:true});return;}
  try{
   const byBase=new Map();
   for(const row of pending){const bid=docCourse(row,idCourse);if(!byBase.has(bid))byBase.set(bid,[]);byBase.get(bid).push(row);}
   const tasks=[];
   for(const [bid,group] of byBase){
    const query=new URLSearchParams({courseId:bid});
    for(let start=0;start<group.length;start+=100){
     const params=new URLSearchParams(query);
     for(const row of group.slice(start,start+100))params.append('jobId',row.task.id);
     const result=await api('knowledge/tasks?'+params);
     if(!valid(g))return;
     tasks.push(...result.tasks);
    }
   }
   taskFailures=0;
   const byId=new Map(tasks.map(task=>[task.id,task]));
   if(pending.some(d=>!activeTask(byId.get(d.task.id)))){await load(false,{force:true});return;}
   for(const d of pending)d.task=byId.get(d.task.id)||d.task;
   if(!reader?.open)rows();
  }catch(error){if(valid(g)){taskFailures++;if($('#kbNotice'))$('#kbNotice').textContent='暂时无法刷新处理进度，稍后自动重试。';}}
  finally{if(valid(g))schedule();}
 }
 function chapterOptions(){
  const chapters=[...new Set((data?.documents||[]).filter(d=>!d.archived).map(d=>d.chapter).filter(Boolean))];
  return '<option value="">章节：全部</option>'+chapters.map(name=>`<option value="${e(name)}" ${name===chapter?'selected':''}>${e(displayName(name))}</option>`).join('');
 }
 function kindOptions(){
  const present=[...new Set((data?.documents||[]).filter(d=>!d.archived).map(d=>String(d.kind||'').toLowerCase()).filter(k=>KINDS[k]))];
  const ordered=present.length?present:Object.keys(KINDS);
  return '<option value="">格式：全部</option>'+ordered.map(k=>`<option value="${e(k)}" ${k===kindFilter?'selected':''}>${e(KINDS[k])}</option>`).join('');
 }
 function highlightSnippet(text,q){
  const raw=String(text||'').replace(/<!--[\s\S]*?-->/g,'').replace(/\s+/g,' ').trim();
  const clipped=clipText(raw,180);
  const terms=[...new Set(String(q||'').trim().split(/\s+/).filter(Boolean))].sort((a,b)=>b.length-a.length);
  if(!terms.length)return e(clipped);
  const escaped=e(clipped);
  let out=escaped;
  for(const t of terms){
   const safe=e(t).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
   if(!safe)continue;
   try{out=out.replace(new RegExp('('+safe+')','ig'),'<mark>$1</mark>');}catch{}
  }
  return out;
 }
 function paintInlineHits(){
  const host=$('#kbInlineSearchHits');if(!host)return;
  const q=inlineSearchQuery.trim();
  if(!q&&!inlineHits&&!inlineSearching){host.innerHTML='';host.hidden=true;return;}
  if(inlineSearching){
   host.hidden=false;
   host.innerHTML=`<div class="lw-v2-hits-head"><strong>正在搜索正文…</strong><button type="button" class="lw-drawer-clear" data-kb="clear-inline-hits">收起</button></div>`;
   return;
  }
  if(!inlineHits){host.innerHTML='';host.hidden=true;return;}
   if(inlineHits.failed){host.hidden=false;host.textContent='正文搜索失败，请重试。';return;}
  const sources=Array.isArray(inlineHits.sources)?inlineHits.sources:[];
  const ms=Number.isFinite(Number(inlineHits.elapsedMs))?' · '+Number(inlineHits.elapsedMs)+' ms':'';
  host.hidden=false;
  host.innerHTML=`<div class="lw-v2-hits-head">
   <strong>正文命中 ${sources.length} 条</strong>
   <span class="lw-v2-hits-meta">关键词「${e(q)}」${e(ms)} · 本地检索</span>
   <button type="button" class="lw-drawer-clear" data-kb="clear-inline-hits">清空</button>
  </div>
  ${sources.length?`<ul class="lw-v2-hits-list">${sources.slice(0,8).map(s=>{
   const docMeta=(data?.documents||[]).find(d=>d.id===s.documentId);
   const kind=String(docMeta?.kind||'').toLowerCase();
   const loc=s.location||'正文片段';
   return `<li><button type="button" class="lw-v2-hit-item" data-kb="hit-open" data-doc-id="${e(s.documentId||'')}" data-source-id="${e(s.id||'')}" data-loc="${e(loc)}" data-quote="${e(clipText(String(s.quote||'').replace(/<!--[\s\S]*?-->/g,''),80))}">
    <div class="lw-v2-hit-top">
     ${kind?`<span class="lw-kind" data-kind="${e(kind)}">${e(kindLabel(kind))}</span>`:''}
     <strong>${e(displayName(s.title||docMeta?.name||'资料片段'))}</strong>
     <small>${e(loc)}</small>
    </div>
    <p>${highlightSnippet(s.quote||'',q)}</p>
   </button></li>`;
  }).join('')}</ul>`:`<p class="lw-v2-hits-empty">正文里也没有找到「${e(q)}」。可以换个关键词，或先确认资料已完成解析。</p>`}`;
 }
 async function runInlineBodySearch(rawQuery){
  const seq=++inlineSearchSeq;
  const q=String(rawQuery??filter??'').trim();
  clearTimeout(inlineSearchTimer);
  if(!q||q.length<2){inlineHits=null;inlineSearching=false;inlineSearchQuery='';paintInlineHits();return;}
  const g=epoch,idCourse=course;
  inlineSearchQuery=q;inlineSearching=true;paintInlineHits();
  try{
   const documentIds=(data?.documents||[]).filter(doc=>!doc.archived&&
    (!kindFilter||doc.kind===kindFilter)&&(!statusFilter||docStatusInfo(doc).key===statusFilter)).map(doc=>doc.id);
   if((kindFilter||statusFilter)&&!documentIds.length){inlineHits={sources:[]};inlineSearching=false;paintInlineHits();return;}
   if(idCourse===ALL_BASES){
    const parts=await Promise.all(bases.map(b=>api('knowledge/search',{courseId:b.courseId||b.id,query:q,chapter,mode:'lexical',confirmedExternal:false}).then(r=>r.evidence?.sources||[]).catch(()=>[])));
    if(!valid(g)||seq!==inlineSearchSeq)return;
    const merged=parts.flat().sort((a,b)=>(Number(b.score)||0)-(Number(a.score)||0)).slice(0,8);
    inlineHits={sources:merged};inlineSearching=false;paintInlineHits();
    return;
   }
   const range=kindFilter||statusFilter?{documentIds}:{};
   const r=await api('knowledge/search',{courseId:idCourse,query:q,chapter,mode:'lexical',confirmedExternal:false,...range});
   if(!valid(g)||seq!==inlineSearchSeq)return;
   inlineHits=r.evidence||{sources:[]};inlineSearching=false;paintInlineHits();
  }catch{
   if(!valid(g)||seq!==inlineSearchSeq)return;
   inlineHits={sources:[],failed:true};inlineSearching=false;paintInlineHits();
  }
 }
 function scheduleInlineBodySearchIfEmpty(){
  ++inlineSearchSeq;clearTimeout(inlineSearchTimer);
  inlineHits=null;inlineSearching=false;inlineSearchQuery='';paintInlineHits();
  const q=filter.trim();
  if(!q||q.length<2){inlineHits=null;inlineSearching=false;inlineSearchQuery='';paintInlineHits();return;}
  if(filteredDocs().length===0){
   inlineSearchTimer=setTimeout(()=>void runInlineBodySearch(q),280);
  }
 }
 function readerPosKey(docId,courseId=course){return (window.XueyaDataKey||((k)=>k))('kb-reader-pos:'+courseId+':'+docId);}
 function saveReaderPos(docId,scrollTop){
  if(!docId)return;
  try{
   if(scrollTop>40)localStorage.setItem(readerPosKey(docId,readerLibraryId||course),JSON.stringify({scrollTop:Math.round(scrollTop),at:Date.now()}));
   else localStorage.removeItem(readerPosKey(docId,readerLibraryId||course));
  }catch{}
 }
 function loadReaderPos(docId){
  if(!docId)return null;
  try{const raw=JSON.parse(localStorage.getItem(readerPosKey(docId,readerLibraryId||course))||'null');return raw&&Number.isFinite(Number(raw.scrollTop))&&raw.scrollTop>40?Number(raw.scrollTop):null;}catch{return null;}
 }
 function statusOptions(){
  const archivedCount=(data?.documents||[]).filter(d=>d.archived).length;
  const opts=[['ready','可问答'],['review','需要处理'],['processing','处理中'],['failed','处理失败'],['archived',archivedCount?`已归档 (${archivedCount})`:'已归档']];
  return '<option value="">状态：全部</option>'+opts.map(([k,l])=>`<option value="${k}" ${k===statusFilter?'selected':''}>${l}</option>`).join('');
 }
 function sortOptions(){
  const opts=[['name','排序：文件名'],['date','排序：日期'],['status','排序：状态']];
  return opts.map(([k,l])=>`<option value="${k}" ${k===sortBy?'selected':''}>${l}</option>`).join('');
 }
 function libraryPreferenceKey(){
  return (window.XueyaDataKey||((key)=>key))('xueya-personal-library-active');
 }
 function defaultLibrary(){
  let saved;
  try{saved=localStorage.getItem(libraryPreferenceKey());}catch{}
  if(saved===ALL_BASES&&bases.length>1)return {id:ALL_BASES,name:'全部资料'};
  const legacy=bases.find(base=>base.id==='course-default');
  return bases.find(base=>base.id===saved)||(legacy?.documentCount>0?legacy:null)
   ||bases.find(base=>base.documentCount>0)||legacy||bases[0];
 }
 function baseSelectHtml(){
  if(!bases.length)return '';
  const allOpt=bases.length>1?`<option value="${ALL_BASES}" ${course===ALL_BASES?'selected':''}>全部资料</option>`:'';
  return `<select id="kbBase" class="lw-v2-base-select" aria-label="切换资料库">${allOpt}${bases.map(base=>`<option value="${e(base.id)}" ${base.id===course?'selected':''}>${e(base.name)}</option>`).join('')}</select>`;
 }
 function editBase(base=null){
  const options=linkedCourses.map(item=>`<option value="${e(item.id)}"${item.id===base?.linkedCourseId?' selected':''}>${e(item.name)}</option>`).join('');
  dialog(base?'编辑资料库':'新建资料库',`<form id="${base?'kbEditBase':'kbCreate'}">
   ${base?`<input type="hidden" name="libraryId" value="${e(base.id)}"><input type="hidden" name="version" value="${n(base.version)}">`:''}
   <label class="form-field">资料库名称<input name="name" maxlength="60" required value="${e(base?.name||'')}" autofocus></label>
   <label class="form-field">关联课程<select name="linkedCourseId"><option value="">不关联课程</option>${options}</select></label>
   <div class="kb-delete-actions">${button('取消','close')}<button class="button button-blue button-small" type="submit">${base?'保存':'创建'}</button></div></form>`);
 }
 async function load(full=true,options={}){
  const force=options.force===true;
  if(loading){const prior=pendingReload;pendingReload={full:full||Boolean(prior?.full),force:force||Boolean(prior?.force)};return;}
  loading=true;const g=epoch;let id=course;
  try{
   if(full||!id||!bases.length){
    const result=await readBases(force);if(!valid(g))return;
    bases=result.bases||[];linkedCourses=result.courses||[];independentApi=Array.isArray(result.courses);
   }
   if(id===ALL_BASES&&bases.length<=1){
    id=defaultLibrary()?.id||'';
    course=id;
    history.replaceState(history.state,'',id?libraryHash(id):'#space/knowledge');
   }else if(id!==ALL_BASES&&(!id||!bases.some(base=>base.id===id))){
    id=defaultLibrary()?.id||'';
    course=id;
    history.replaceState(history.state,'',id&&id!==ALL_BASES?libraryHash(id):'#space/knowledge');
   }
   if(id===ALL_BASES){
    const parts=await Promise.all(bases.map(b=>readCatalog(b.courseId||b.id,force).then(cat=>({base:b,cat})).catch(()=>null)));
    if(!valid(g))return;
    const validParts=parts.filter(Boolean);
    const mergedDocs=[];
    for(const {base,cat} of validParts){
     for(const doc of (cat.documents||[])){
      mergedDocs.push({...doc,_baseId:base.id,_baseName:base.name});
     }
    }
    mergedDocs.sort((a,b)=>String(b.updatedAt||b.createdAt||'').localeCompare(String(a.updatedAt||a.createdAt||'')));
    const firstCat=validParts[0]?.cat||{};
    data={...firstCat,documents:mergedDocs,summary:{...(firstCat.summary||{}),documents:mergedDocs.filter(d=>!d.archived).length}};
    try{localStorage.setItem(libraryPreferenceKey(),ALL_BASES);}catch{}
    syncedAt=fmtTime(new Date());loadError='';
    if(notice==='上传完成，后台正在处理。'&&!mergedDocs.some(doc=>activeTask(doc.task)))notice='';
    if(!full&&$('#kbDocuments')){
     rows();updateDetailCount();
     if($('#kbNotice'))$('#kbNotice').innerHTML=e(notice)+demoNotice();
    }else draw();
    schedule();
   }else if(id){
    const base=bases.find(item=>item.id===id);
    const next=await readCatalog(base.courseId||id,force);if(!valid(g))return;
    try{localStorage.setItem(libraryPreferenceKey(),id);}catch{}
    if(data&&JSON.stringify(data.documents.map(d=>[d.id,d.version,d.archived]))!==JSON.stringify(next.documents.map(d=>[d.id,d.version,d.archived])))results=null;
    data=next;syncedAt=fmtTime(new Date());loadError='';
    if(notice==='上传完成，后台正在处理。'&&!next.documents.some(doc=>activeTask(doc.task)))notice='';
    if(!full&&$('#kbDocuments')){
     rows();updateDetailCount();
     if($('#kbNotice'))$('#kbNotice').innerHTML=e(notice)+demoNotice();
     const select=$('#kbChapter');if(select){select.innerHTML=chapterOptions();select.value=chapter;}
    }else draw();
    const citation=pendingCitation;
    if(citation?.libraryId===id){pendingCitation=null;void showCitation(citation.source,id);}
    schedule();
   }else{loadError='';notice='还没有资料库。';draw();}
  }catch(error){if(valid(g)){loadError=error.message;notice=error.message;draw();}}
  finally{if(g===epoch){loading=false;if(pendingReload){const again=pendingReload;pendingReload=null;void load(again.full,{force:again.force});}}}
 }
 function statsFacts(d){
  const pages=d.kind==='pdf'||d.kind==='pptx'?n(d.review?.totalPages):null;
  const vectorLabel=d.vectorReady?'就绪':d.indexStatus==='ready'?(data?.capabilities?.embedding?'已有缓存，当前模型不匹配':'已有缓存，服务未配置'):data?.capabilities?.embedding?'未建立':'未配置';
  return [['格式',kindLabel(d.kind)],['大小',fmtSize(d.size)],['章节',d.chapter||'—'],['切片',n(d.sourceCount)],['页数',pages?pages+(d.kind==='pptx'?' 页幻灯片':' 页'):'—'],['解析',d.task&&!['succeeded','failed','cancelled','unknown'].includes(d.task.status)?labels[d.task.status]:d.task&&['failed','cancelled','unknown'].includes(d.task.status)?labels[d.task.status]:statusText(d)],['向量索引',vectorLabel]];
 }
 function filteredDocs(){
  const q=filter.trim().toLowerCase();
  const docs=(data?.documents||[]).filter(d=>{
   if(statusFilter==='archived'){if(!d.archived)return false;}
   else if(d.archived)return false;
   if(chapter&&d.chapter!==chapter)return false;
   if(kindFilter&&String(d.kind||'').toLowerCase()!==kindFilter)return false;
   if(statusFilter&&statusFilter!=='archived'){
    const info=docStatusInfo(d);
    if(statusFilter==='error'){if(info.tone!=='error')return false;}
    else if(info.key!==statusFilter)return false;
   }
   if(q){
    const hay=(String(d.name||'')+' '+displayName(d.name)+' '+String(d.chapter||'')).toLowerCase();
    if(!hay.includes(q))return false;
   }
   return true;
  });
  const rank={review:0,error:1,processing:2,unparsed:3,ready:4};
  docs.sort((a,b)=>{
   if(sortBy==='date'){
    const ta=Date.parse(a.updatedAt||a.createdAt||'')||0;
    const tb=Date.parse(b.updatedAt||b.createdAt||'')||0;
    return tb-ta||displayName(a.name).localeCompare(displayName(b.name),'zh-CN');
   }
   if(sortBy==='status')return (rank[docStatusInfo(a).key]??9)-(rank[docStatusInfo(b).key]??9)||displayName(a.name).localeCompare(displayName(b.name),'zh-CN');
   return displayName(a.name).localeCompare(displayName(b.name),'zh-CN');
  });
  return docs;
 }
 function closeRowMenu(){if(rowMenu){rowMenu.remove();rowMenu=null;}rowMenuDocId='';}
 function openRowMenu(docId,anchor){
  const wasSame=rowMenuDocId===docId;closeRowMenu();if(wasSame)return;
  const d=(data?.documents||[]).find(item=>item.id===docId);if(!d)return;
  const task=d.task,active=task&&!['succeeded','failed','cancelled','unknown'].includes(task.status);
  const canChat=docStatusInfo(d).key==='ready';
  const canReview=Boolean(d.sourceCount);
  const canIndex=Boolean(data?.capabilities?.embedding&&d.reviewReady!==false);
  const menu=document.createElement('div');
  menu.className='lw-v2-menu';
  menu.setAttribute('role','menu');
  menu.innerHTML=d.archived?`
   <button type="button" role="menuitem" data-kb="read" data-id="${e(d.id)}">查看原文</button>
   <button type="button" role="menuitem" data-kb="restore" data-id="${e(d.id)}">恢复到资料列表</button>
   <hr>
   <button type="button" role="menuitem" class="is-danger" data-kb="delete" data-id="${e(d.id)}">删除</button>`
  :`
   <button type="button" role="menuitem" data-kb="drawer" data-id="${e(d.id)}">AI 研读助手</button>
   <button type="button" role="menuitem" data-kb="read" data-id="${e(d.id)}">查看原文</button>
   <button type="button" role="menuitem" data-kb="chat" data-id="${e(d.id)}" ${canChat?'':'disabled'}>用于问答</button>
   <button type="button" role="menuitem" data-kb="review" data-id="${e(d.id)}" ${canReview?'':'disabled'}>校正与确认</button>
   <hr>
   <button type="button" role="menuitem" data-kb="rename-document" data-id="${e(d.id)}">重命名</button>
   <button type="button" role="menuitem" data-kb="archive" data-id="${e(d.id)}">归档</button>
   ${!active&&task&&['failed','cancelled'].includes(task.status)&&['rag-parse','rag-visual-apply'].includes(task.type)?`<button type="button" role="menuitem" data-kb="retry" data-id="${e(task.id)}">重试本地处理</button>`:''}
   <hr>
   <button type="button" role="menuitem" class="is-danger" data-kb="delete" data-id="${e(d.id)}">删除</button>`;
  document.body.append(menu);
  const rect=anchor.getBoundingClientRect();
  const mw=menu.offsetWidth||168,mh=menu.offsetHeight||200;
  const left=Math.max(12,Math.min(window.innerWidth-mw-12,rect.right-mw));
  const top=(rect.bottom+6+mh>window.innerHeight-12)?Math.max(12,rect.top-mh-6):rect.bottom+6;
  menu.style.left=left+'px';menu.style.top=top+'px';
  rowMenu=menu;rowMenuDocId=docId;
 }
 function drawerKey(docId,courseId=course){return (window.XueyaDataKey||((k)=>k))('kb-drawer:'+courseId+':'+docId);}
 function getDrawerThread(docId,courseId=course){const key=drawerKey(docId,courseId);if(!drawerThreads.has(key))drawerThreads.set(key,{messages:[],pending:false,controller:null});return drawerThreads.get(key);}
 function abortDrawerStreams(courseFilter=''){
  for(const [key,thread] of drawerThreads){
   if(courseFilter&&!key.includes('kb-drawer:'+courseFilter+':'))continue;
   if(thread.controller){try{thread.controller.abort(new DOMException('已取消','AbortError'));}catch{}thread.controller=null;}
   thread.pending=false;
  }
 }
 function clipText(text,max=40){const chars=Array.from(String(text||'').replace(/\s+/g,' ').trim());return chars.length>max?chars.slice(0,max-1).join('')+'…':chars.join('');}
 function safeRich(text){
  const rich=window.XueyaRich;
  if(rich&&typeof rich.render==='function')try{return rich.render(String(text||''),{allowedUrls:[]});}catch{}
  return `<p class="lw-drawer-plain">${e(text||'')}</p>`;
 }
 function scopeFor(docId,libraryId=course){
  return docId===libraryThread?{mode:'libraries',libraryIds:[libraryId]}:{mode:'files',files:[{libraryId,documentId:docId}]};
 }
 function drawerIdCourse(){return readerLibraryId||course;}
 function stopDrawer(){
  if(!drawerDocId)return;
  getDrawerThread(drawerDocId,drawerIdCourse()).controller?.abort();
 }
 function closeDrawer(restoreFocus=false){
  stopDrawer();drawerOpen=false;
  const panel=$('#kbReadingDrawer');if(panel)panel.hidden=true;
  reader?.classList.remove('is-kb-assist');
  const toggle=reader?.querySelector('[data-kb="reader-ask"]');
  toggle?.setAttribute('aria-expanded','false');
  if(restoreFocus)toggle?.focus({preventScroll:true});
 }
 function paintDrawerBody(){
  const drawer=$('#kbReadingDrawer');if(!drawer||!drawerOpen||!drawerDocId)return;
  const idCourse=drawerIdCourse();
  const doc=(data?.documents||[]).find(d=>d.id===drawerDocId&&!d.archived);
  const thread=getDrawerThread(drawerDocId,idCourse);
  const draft=drawerDrafts.get(drawerKey(drawerDocId,idCourse))||'';
  const whole=drawerDocId===libraryThread;
  const canAsk=Boolean(independentApi&&(whole||readerSession?.canAsk||docStatusInfo(doc||{}).key==='ready')&&typeof window.XueyaAskInline==='function');
  const continueTitle='在 AI 伴学助手中开启新对话。仅带入所选资料范围。';
  drawer.hidden=false;
  drawer.innerHTML=`${whole?'':`<header class="kb-assist-header">
   <div class="kb-assist-head-info"><h2>AI 伴学</h2><span class="kb-assist-scope">仅检索当前文件</span></div>
   <button type="button" class="kb-assist-close" data-kb="drawer-close" title="收起助手" aria-label="收起助手">×</button>
  </header>`}
  ${whole?'':'<div class="kb-assist-edge-resize" role="separator" aria-orientation="vertical" aria-label="拖动调整助手宽度" title="拖动调整宽度"></div>'}
  <div class="lw-drawer-scroll" id="kbDrawerScroll"><div id="kbDrawerThread" class="lw-drawer-thread" aria-live="polite"></div></div>
  <form id="kbDrawerAskForm" class="lw-drawer-composer">
   <div class="kb-composer-box">
    <label class="visually-hidden" for="kbDrawerInput">输入问题</label>
    <textarea id="kbDrawerInput" name="question" rows="1" maxlength="2000" placeholder="${canAsk?(whole?'问问当前资料库里的任何问题…':'针对当前文件提问…'):!independentApi?'重启本地服务后可按文件提问':'文件尚不可问答'}" ${canAsk?'':'disabled'}>${e(draft)}</textarea>
    <div class="lw-drawer-composer-foot">
     <button type="button" class="kb-composer-link" data-kb="continue-chat" title="${e(continueTitle)}">转到伴学助手 →</button>
     ${thread.pending
      ?`<button type="button" class="lw-v2-btn is-stop" data-kb="drawer-stop">停止</button>`
      :`<button type="submit" class="kb-composer-send" id="kbDrawerSend" ${canAsk?'':'disabled'} aria-label="发送">发送</button>`}
    </div>
   </div>
  </form>`;
  const edgeResizer=drawer.querySelector('.kb-assist-edge-resize');
  if(edgeResizer){
   edgeResizer.addEventListener('pointerdown',event=>{
    if(event.button!==0&&event.pointerType==='mouse')return;
    event.preventDefault();
    const startX=event.clientX,startW=drawer.getBoundingClientRect().width||assistantWidth;
    let latest=startW;
    edgeResizer.classList.add('is-dragging');
    document.body.classList.add('kb-is-resizing');
    try{edgeResizer.setPointerCapture(event.pointerId);}catch(e){}
    const onMove=ev=>{
     latest=Math.max(280,Math.min(520,Math.round(startW+(startX-ev.clientX))));
     assistantWidth=latest;
     const dialogEl=$('#kbDialog');
     if(dialogEl)dialogEl.style.setProperty('--kb-assistant-width',latest+'px');
    };
    const onUp=()=>{
     edgeResizer.classList.remove('is-dragging');
     document.body.classList.remove('kb-is-resizing');
     edgeResizer.removeEventListener('pointermove',onMove);
     edgeResizer.removeEventListener('pointerup',onUp);
     edgeResizer.removeEventListener('pointercancel',onUp);
     try{localStorage.setItem('xueya.kb.assistWidth',String(latest));}catch(e){}
    };
    edgeResizer.addEventListener('pointermove',onMove);
    edgeResizer.addEventListener('pointerup',onUp);
    edgeResizer.addEventListener('pointercancel',onUp);
   });
   edgeResizer.addEventListener('dblclick',()=>{
    assistantWidth=340;
    const dialogEl=$('#kbDialog');
    if(dialogEl)dialogEl.style.setProperty('--kb-assistant-width','340px');
    try{localStorage.setItem('xueya.kb.assistWidth','340');}catch(e){}
   });
  }
  const quickInput=$('#kbDrawerInput');
  if(quickInput){
   const fit=()=>{quickInput.style.height='auto';quickInput.style.height=Math.min(120,Math.max(40,quickInput.scrollHeight))+'px';};
   quickInput.addEventListener('input',fit);
   fit();
  }
  paintDrawerThread();
 }
 function paintDrawerThread(){
  const host=$('#kbDrawerThread');if(!host||!drawerOpen||!drawerDocId)return;
  const thread=getDrawerThread(drawerDocId,drawerIdCourse());
  const whole=drawerDocId===libraryThread;
  if(!thread.messages.length){
   const prompts=whole
    ?['这份资料库主要涵盖哪些核心知识？','对比一下其中最容易混淆的概念','帮我列一份复习优先级清单']
    :['总结这份文件的核心要点','梳理知识框架与重难点','用通俗例子解释关键概念','出 2 道理解自测题'];
   host.innerHTML=`<div class="kb-assist-empty">
    <div class="kb-assist-empty-icon" aria-hidden="true">✦</div>
    <p class="kb-assist-empty-title">${whole?'基于当前资料库提问':'针对当前文件伴学'}</p>
    <p class="kb-assist-empty-sub">${whole?'回答严格引用你的资料原文，可直接核对出处':'边读边问，帮你理清概念与重点'}</p>
    <div class="kb-assist-prompts">${prompts.map(q=>`<button type="button" class="kb-assist-prompt" data-kb-quick-ask="${e(q)}">${e(q)}</button>`).join('')}</div>
   </div>`;
   host.querySelectorAll('[data-kb-quick-ask]').forEach(btn=>{
    btn.addEventListener('click',()=>{
     const q=btn.getAttribute('data-kb-quick-ask');
     if(q)void askInDrawer(q);
    });
   });
   return;
  }
  host.innerHTML=thread.messages.map(m=>{
   if(m.role==='user')return `<div class="lw-drawer-msg is-user"><div class="lw-drawer-bubble">${e(m.text)}</div></div>`;
   const status=m.pending?(m.progress||'正在结合资料思考…'):(m.cancelled?'已停止生成':m.failed?'回答未完成':'');
   const bodyHtml=m.text?safeRich(m.text):(m.pending?(m.draft?'<p class="lw-drawer-muted">正在核对原文引用…</p>':''):'');
   const cites=m.sources?.length?`<div class="lw-drawer-cites">${m.sources.map((source,idx)=>`<button type="button" class="lw-drawer-cite" data-kb="source" data-id="${e(source.id)}" title="${e([source.title,source.location].filter(Boolean).join(' '))}">[${idx+1}] ${e(clipText(source.location||source.title||'原文',24))}</button>`).join('')}</div>`:'';
   const note=m.notice?`<small class="${m.failed?'lw-drawer-err':'lw-drawer-muted'}">${e(m.notice)}</small>`:'';
   return `<div class="lw-drawer-msg is-ai${m.pending?' is-streaming':''}${m.failed?' is-failed':''}">
    ${status?`<div class="lw-drawer-msg-meta"><span class="kb-stream-dot" aria-hidden="true"></span>${e(status)}</div>`:''}
    <div class="lw-drawer-answer">${bodyHtml}</div>${note}${cites}
    ${m.text&&!m.pending?`<button type="button" class="lw-v2-link-btn kb-copy-answer" data-kb="drawer-copy" data-id="${e(m.id)}">复制回答</button>`:''}
   </div>`;
  }).join('');
  const scroller=$('#kbDrawerScroll');
  if(scroller&&thread.pending)scroller.scrollTop=scroller.scrollHeight;
 }
 function scheduleDrawerThreadPaint(){
  if(drawerPaintRaf!==null)return;
  drawerPaintRaf=requestAnimationFrame(()=>{drawerPaintRaf=null;paintDrawerThread();});
 }
 function openDrawer(docId,opener=null){
  if(docId===libraryThread){
   dialog('资料库问答','<aside id="kbReadingDrawer" class="kb-standalone-assist" aria-label="资料库问答"></aside>');
   readerLibraryId=course;drawerDocId=libraryThread;drawerOpen=true;paintDrawerBody();return;
  }
  void openDocument(docId,{assist:true,opener});
 }
 async function askInDrawer(question){
  const clean=String(question||'').trim();if(!clean)return;
  const g=epoch,idCourse=drawerIdCourse(),docId=drawerDocId;
  const doc=(data?.documents||[]).find(d=>d.id===docId&&!d.archived);
  if(docId!==libraryThread&&!readerSession?.canAsk&&docStatusInfo(doc||{}).key!=='ready'){toast('文件暂不可问答');return;}
  if(typeof window.XueyaAskInline!=='function'){toast('当前环境暂不支持问答');return;}
  const thread=getDrawerThread(docId,idCourse);
  if(thread.pending)return;
  const history=thread.messages.filter(m=>!m.pending&&m.text&&!m.failed&&!m.cancelled).slice(-8).map(m=>({role:m.role==='user'?'user':'assistant',content:m.text}));
  const previousSources=[...thread.messages].reverse().find(m=>m.role==='ai'&&m.sources?.length)?.sources||[];
  const userMsg={id:uid(),role:'user',text:clean};
  const aiMsg={id:uid(),role:'ai',text:'',pending:true,draft:false,progress:'正在思考…',sources:[],failed:false,cancelled:false,notice:''};
  thread.messages.push(userMsg,aiMsg);
  const controller=new AbortController();
  thread.pending=true;thread.controller=controller;
  drawerDrafts.delete(drawerKey(docId,idCourse));
  paintDrawerBody();
  const current=()=>valid(g)&&drawerOpen&&drawerDocId===docId&&drawerIdCourse()===idCourse;
  try{
   const result=await window.XueyaAskInline(clean,{
    libraryScope:scopeFor(docId,idCourse),scopeKind:'explicit',history,previousSources,signal:controller.signal,
    onUpdate(update){
     if(controller.signal.aborted||!update||typeof update!=='object')return;
     if(typeof update.draft==='boolean')aiMsg.draft=update.draft;
     if(typeof update.progress==='string'&&update.progress)aiMsg.progress=update.progress;
     if(update.draft!==true&&typeof update.answer==='string')aiMsg.text=update.answer;
     if(current())scheduleDrawerThreadPaint();
    }
   });
   if(controller.signal.aborted)throw new DOMException('已停止生成','AbortError');
   aiMsg.text=typeof result?.answer==='string'?result.answer:'';
   aiMsg.sources=Array.isArray(result?.sources)?result.sources:[];
   aiMsg.failed=Boolean(result?.failed)||['unavailable','partial','stale'].includes(result?.answerStatus);
   const evidenceNotice=result?.notices?.find(notice=>notice.code==='INSUFFICIENT_LIBRARY_EVIDENCE');
   aiMsg.notice=aiMsg.failed?(result?.notices?.[0]?.message||'本次问答未完成。'):(evidenceNotice?.message||'');
  }catch(error){
   aiMsg.cancelled=controller.signal.aborted||error?.name==='AbortError';
   aiMsg.failed=!aiMsg.cancelled;
   if(!aiMsg.text)aiMsg.text=aiMsg.cancelled?'已停止生成。':'回答未完成，请稍后重试。';
   if(aiMsg.failed)aiMsg.notice=error?.message||'';
  }finally{
   aiMsg.pending=false;aiMsg.draft=false;aiMsg.progress='';
   if(thread.controller===controller){thread.pending=false;thread.controller=null;}
   if(current())paintDrawerBody();
  }
 }
 function displayDocTitle(doc){
  const rawName=displayName(doc?.name||'');
  const stem=rawName.replace(/\.(?:md|markdown|pdf|pptx|ppt|docx|doc|txt)$/i,'').trim();
  const hasCjk=/[\u4e00-\u9fff]/.test(stem);
  const rawChapter=displayName(doc?.chapter||'').trim();
  const chapterHasCjk=/[\u4e00-\u9fff]/.test(rawChapter);
  if(!hasCjk&&chapterHasCjk){
   return rawChapter.replace(/[：:]\s*从基础到进阶\s*$/,'').trim()||rawChapter;
  }
  return stem||rawName;
 }
 function docRow(d){
  const info=docStatusInfo(d);
  const checked=selectedIds.has(d.id);
  const reading=drawerOpen&&drawerDocId===d.id;
  const kind=String(d.kind||'').toLowerCase();
  const label=displayDocTitle(d);
  const datePart=fmtDate(d.updatedAt||d.createdAt);
  const subHint=d.task?.error?`<small class="lw-v2-subwarn">代码：${e(d.task.error)}</small>`:d.ocrPreparation?`<small class="lw-v2-subwarn">待 OCR</small>`:'';
  const primaryAction=info.active
   ?`<button type="button" class="lw-v2-row-btn" data-kb="cancel" data-id="${e(d.task.id)}">取消</button>`
   :(info.key==='review'&&n(d.sourceCount)>0
     ?`<button type="button" class="lw-v2-row-btn is-review" data-kb="review" data-id="${e(d.id)}">校正</button>`
     :info.key==='failed'&&d.task?.type==='rag-parse'
      ?`<button type="button" class="lw-v2-row-btn" data-kb="retry" data-id="${e(d.task.id)}">重试</button>`
      :`<button type="button" class="lw-v2-row-btn is-study${reading?' is-active':''}" data-kb="drawer" data-id="${e(d.id)}" aria-pressed="${reading}">阅读</button>`);
  return `<div class="lw-v2-row${checked?' is-selected':''}${reading?' is-reading':''}" role="row" data-document-id="${e(d.id)}">
   <label class="lw-v2-check" role="cell" aria-label="选择 ${e(label)}"><input type="checkbox" data-kb-check="${e(d.id)}" ${checked?'checked':''}></label>
   <div class="lw-v2-col-name" role="cell">
    <span class="lw-kind" data-kind="${e(kind)}">${e(kindLabel(d.kind))}</span>
    <button type="button" class="lw-v2-filename" data-kb="read" data-id="${e(d.id)}" title="${e(d.name)}">${e(label)}</button>
    ${d._baseName&&course===ALL_BASES?`<span class="lw-v2-mini-tag">${e(d._baseName)}</span>`:''}
    ${d.isPlatform?'<span class="lw-v2-mini-tag">公开</span>':''}
    ${subHint}
   </div>
   <div class="lw-v2-col-date" role="cell">${e(datePart)}</div>
   <div class="lw-v2-col-status" role="cell">
    <span class="lw-v2-status is-${info.tone}"><i aria-hidden="true"></i>${e(info.label)}</span>
    ${info.active?`<progress max="100" value="${n(d.task?.progress?.percent)}" aria-label="${e(label)}处理进度"></progress>`:''}
   </div>
   <div class="lw-v2-col-actions" role="cell">
    ${primaryAction}
    <button type="button" class="lw-v2-more-btn" data-kb="row-menu" data-id="${e(d.id)}" aria-label="更多操作" aria-haspopup="menu">···</button>
   </div>
  </div>`;
 }
 function batchBarHtml(){
  const count=selectedIds.size;
  if(!count)return '';
  const viewingArchived=statusFilter==='archived';
  const validReady=(data?.documents||[]).filter(d=>selectedIds.has(d.id)&&docStatusInfo(d).key==='ready');
  return `<div class="lw-v2-batch" role="region" aria-label="批量操作">
   <span class="lw-v2-batch-count">已选 <strong>${count}</strong> 份</span>
   ${viewingArchived
    ?`<button type="button" class="lw-v2-batch-btn" data-kb="batch-restore">恢复</button>`
    :`<button type="button" class="lw-v2-batch-btn" data-kb="batch-chat" ${validReady.length===count?'':'disabled'}>用于问答</button>
      <button type="button" class="lw-v2-batch-btn" data-kb="batch-chapter">改章节</button>
      <button type="button" class="lw-v2-batch-btn" data-kb="batch-archive">归档</button>`}
   <button type="button" class="lw-v2-batch-btn is-danger" data-kb="batch-delete">删除</button>
   <button type="button" class="lw-v2-batch-clear" data-kb="batch-clear" aria-label="取消选择">×</button>
  </div>`;
 }
 function paintBatchBar(){
  const host=$('#lwBatchHost');if(host)host.innerHTML=batchBarHtml();
  const docs=filteredDocs();
  const allCb=$('#lwSelectAll');
  if(allCb){
   const visCount=docs.filter(d=>selectedIds.has(d.id)).length;
   allCb.checked=docs.length>0&&visCount===docs.length;
   allCb.indeterminate=visCount>0&&visCount<docs.length;
  }
 }
 function rows(){
  const target=$('#kbDocuments');if(!target)return;
  if(!data){target.innerHTML='<div class="lw-v2-empty">正在读取资料列表…</div>';paintBatchBar();return;}
  const liveIds=new Set((data.documents||[]).filter(d=>statusFilter==='archived'?d.archived:!d.archived).map(d=>d.id));
  for(const id of [...selectedIds])if(!liveIds.has(id))selectedIds.delete(id);
  const docs=filteredDocs();
  const emptyHtml=statusFilter==='archived'
   ?'<div class="lw-v2-empty"><strong>没有已归档资料</strong><span>暂时不用的资料可在行内菜单选择「归档」，随时可恢复。</span></div>'
   :(filter.trim()
     ?`<div class="lw-v2-empty"><strong>没有匹配的文件名</strong><span>已在上方搜索正文内容，或<button type="button" class="lw-v2-link-btn" data-kb="search-body">立即搜索正文</button>。</span></div>`
     :'<div class="lw-v2-empty"><strong>没有匹配的资料</strong><span>将文件拖到此处直接上传，或点击右上角“+ 资料上传”添加课程资料。</span></div>');
  target.innerHTML=docs.map(docRow).join('')||emptyHtml;
  const badge=$('#lwDocsCount');if(badge)badge.textContent=docs.length+' 份';
  paintBatchBar();
 }
 function resultWarnings(){
  return (results?.warnings||[]).map(warning=>`<p class="kb-warning lw-warning">${e(SEARCH_WARNINGS[warning]||('检索提示：'+warning))}</p>`).join('');
 }
 function searchHint(){
  if(!results||results.sources?.length)return '';
  if(!data?.capabilities?.embedding)return '<p class="lw-hint">当前知识库未配置向量检索。可在本机 .env 配置 RAG_EMBEDDING_API_KEY 与 RAG_EMBEDDING_MODEL 后重启服务；未配置时请使用关键词检索。</p>';
  return '';
 }
 function resultRow(source,index){
  const score=source.score;
  const location=source.location||'—';
  const block=BLOCKS[source.blockType]||'';
  const revision=Number.isFinite(Number(source.documentRevision))?' · 内容修订 '+n(source.documentRevision):'';
  return `<li class="kb-result lw-result">
   <div class="lw-result-head"><span class="lw-rank" aria-label="排名 ${index+1}">${index+1}</span><strong>${e(source.title||'资料片段')}</strong>${Number.isFinite(Number(score))?`<span class="lw-score" title="得分由当前检索方式计算，不同检索方式之间不可直接比较">得分 ${e(fmtScore(score))}</span>`:''}</div>
   <p class="lw-result-meta">${e(location)}${block?' · '+e(block):''}${e(revision)}</p>
   <blockquote class="lw-quote" tabindex="0">${e(source.quote||'')}</blockquote>
   <div class="lw-result-actions">${button('核对原文','source',source.id)}</div>
  </li>`;
 }
 function showResults(){
  const target=$('#kbResults');if(!target)return;
  if(searching){target.setAttribute('aria-busy','true');target.innerHTML='<div class="lw-empty"><strong>正在检索…</strong><p>正在核对原文范围与召回结果。</p></div>';return;}
  target.removeAttribute('aria-busy');
  if(searchError){target.innerHTML=`<div class="lw-empty lw-empty-error" role="alert"><strong>检索未完成</strong><p>${e(searchError.message)}</p>${searchErrorCode?`<p class="lw-hint">错误代码：${e(searchErrorCode)}</p>`:''}${errorHint()}</div>`;return;}
  if(!results){target.innerHTML='<div class="lw-empty"><strong>尚未执行检索</strong><p>输入问题并执行后，这里会按排名显示得分、来源资料、页码或章节与命中片段。</p></div>';return;}
  const sources=Array.isArray(results.sources)?results.sources:[];
  const status=results.status==='evidence_found'?'已召回原文依据':results.status==='conflict'?'原文之间存在冲突表述':results.status==='insufficient'?'没有足够的原文依据':'检索完成';
  const budget=results.budget||{};
  const meta=[sources.length+' 条命中'];
  if(Number.isFinite(Number(results.elapsedMs)))meta.push('用时 '+Number(results.elapsedMs)+' ms');
  if(Number.isFinite(Number(budget.limit)))meta.push('预算 '+n(budget.used)+' / '+n(budget.limit)+' 字节');
  if(results.rewrittenQuery&&results.rewrittenQuery!==results.query)meta.push('检索词：'+results.rewrittenQuery);
  target.innerHTML=`<div class="lw-result-summary"><div><strong>${e(status)}</strong><p class="lw-hint">${e(meta.join(' · '))}</p></div><span class="lw-chip">检索方式：${e(modeLabel(lastSearchMode))}</span></div>${resultWarnings()}${sources.length?`<ol class="lw-ranklist">${sources.map(resultRow).join('')}</ol>`:`<div class="lw-empty"><strong>没有召回到原文</strong><p>当前资料库中没有匹配“${e(String(results.query||query||''))}”的片段。可以换用关键词、缩小章节范围，或先上传资料并完成解析与确认。</p></div>`}${searchHint()}`;
 }
 function ensureReader(){
  if(!reader){
   reader=document.createElement('dialog');reader.className='source-dialog kb-dialog';reader.id='kbDialog';document.body.append(reader);
   reader.addEventListener('click',event=>{if(event.target===reader&&reader.classList.contains('is-reader'))reader.close();});
   reader.addEventListener('close',()=>{
    if(reader.open)return;
    readerLoad?.abort();readerSequence++;teardownReader();
    if(readerOpener?.isConnected)readerOpener.focus({preventScroll:true});
    readerOpener=null;
   });
  }
  return reader;
 }
 function dialog(title,content){
  ensureReader();teardownReader();reader.classList.remove('is-reader');reader.setAttribute('aria-label',title);
  reader.innerHTML=`<div class="dialog-head"><strong>${e(title)}</strong>${button('关闭','close')}</div><div class="c-dialog-body">${content}</div>`;
  if(!reader.open)reader.showModal();
 }
 function blockToMarkdown(b){
  const text=String(b?.text||'').replace(/<!--[\s\S]*?-->/g,'').trim();if(!text)return '';
  if(b?.type==='code'&&!/^\s*```/.test(text))return '```\n'+text+'\n```';
  return text;
 }
 function renderReaderContent(blocks,isSource){
  const list=(blocks||[]).filter(b=>String(b?.text||'').trim());
  if(!list.length)return '<div class="kbr-empty"><strong>暂无可阅读正文</strong><p>文档解析可能尚未完成，或内容为空白。</p></div>';
  const hasPages=list.some(b=>Number(b?.page)>0);
  if(isSource){
   const b=list[0];
   const badge=b.page?`<span class="kbr-page-tag">第 ${n(b.page)} 页</span>`:'<span class="kbr-page-tag">原文摘录</span>';
   return `<div class="kbr-source-card">${badge}<div class="kbr-article">${safeRich(blockToMarkdown(b))}</div></div>`;
  }
  if(hasPages){
   const groups=[];
   for(const b of list){
    const page=Number(b.page)||0;
    let g=groups[groups.length-1];
    if(!g||g.page!==page){g={page,parts:[]};groups.push(g);}
    g.parts.push(blockToMarkdown(b));
   }
   return groups.map(g=>`<section class="kbr-page">${g.page?`<div class="kbr-page-divider"><span>第 ${g.page} 页</span></div>`:''}<div class="kbr-article">${safeRich(g.parts.join('\n\n'))}</div></section>`).join('');
  }
  return `<article class="kbr-article">${safeRich(list.map(blockToMarkdown).join('\n\n'))}</article>`;
 }
 function teardownReader(){
  const sc=reader?.querySelector('#kbrScroll');
  if(readerCurrentDocId&&sc)saveReaderPos(readerCurrentDocId,sc.scrollTop);
  clearTimeout(readerScrollTimer);
  readerSession=null;readerCurrentDocId='';
  closeDrawer();
  readerLibraryId='';drawerDocId='';
  reader?.classList.remove('is-kb-assist');
 }
 function appendReaderBlocks(session){
  if(!session||session!==readerSession||session.next>=session.blocks.length)return;
  const start=session.next,end=Math.min(start+48,session.blocks.length);
  const content=document.createElement('div');content.className='kb-reader-section';
  content.dataset.blockStart=String(start);content.dataset.blockEnd=String(end);
  content.innerHTML=renderReaderContent(session.blocks.slice(start,end),false);
  session.content.append(content);session.next=end;
 }
 function jumpToReaderBlock(index,needle='',behavior='smooth'){
  const session=readerSession;if(!session)return false;
  while(session.next<=index&&session.next<session.blocks.length)appendReaderBlocks(session);
  const group=[...session.content.children].find(el=>Number(el.dataset.blockStart)<=index&&Number(el.dataset.blockEnd)>index);
  if(!group)return false;
  const text=needle.trim().toLocaleLowerCase();
  const marker=session.blocks[index]?.type==='heading';
  const selector=marker?'h1,h2,h3,h4,h5,h6':'.kbr-article > *,.kbr-article li,.kbr-article td';
  const target=text?[...group.querySelectorAll(selector)].find(el=>el.textContent.toLocaleLowerCase().includes(text)):null;
  session.content.querySelector('.is-hit-highlight')?.classList.remove('is-hit-highlight');
  if(target&&!marker)target.classList.add('is-hit-highlight');
  (target||group).scrollIntoView({behavior,block:marker?'start':'center'});return true;
 }
 function focusReaderQuote(quote){
  const session=readerSession;if(!session)return false;
   const needle=String(quote||'').replace(/<!--[\s\S]*?-->/g,'').trim().split(/\r?\n/).find(Boolean)?.slice(0,55)||'';
  if(!needle)return false;
  const probe=needle.toLocaleLowerCase();
  let index=session.blocks.findIndex(b=>String(b.text||'').toLocaleLowerCase().includes(probe));
  if(index<0&&probe.length>20)index=session.blocks.findIndex(b=>String(b.text||'').toLocaleLowerCase().includes(probe.slice(0,20)));
  return index>=0&&jumpToReaderBlock(index,index>=0?needle.slice(0,20):'');
 }
 function openReaderDialog({title,kind,docId,subtitle,blocks,isSource,jumpText='',jumpQuery='',libraryId=course,assist=false,opener=null,canAsk}){
  ensureReader();teardownReader();reader.classList.add('is-reader');
  reader.style.setProperty('--kb-assistant-width',assistantWidth+'px');
  readerCurrentDocId=isSource?'':docId;readerLibraryId=libraryId;
  drawerDocId=isSource?'':docId;drawerOpen=!isSource&&assist;
  reader.classList.toggle('is-kb-assist',drawerOpen);
  if(opener)readerOpener=opener;
  const shown=displayName(title),kindKey=String(kind||'').toLowerCase();
  reader.setAttribute('aria-label',shown);
  const metaDoc=(data?.documents||[]).find(d=>d.id===docId);
  const draftCanAsk=canAsk??Boolean(metaDoc&&docStatusInfo(metaDoc).key==='ready');
  const savedTop=(!isSource&&!jumpText&&!jumpQuery)?loadReaderPos(docId):null;
   const headings=isSource?[]:blocks.map((block,index)=>({block,index})).filter(({block})=>block?.type==='heading').slice(0,120);
   if(window.matchMedia('(max-width: 1000px)').matches)tocOpen=false;
  reader.innerHTML=`<header class="kbr-head">
   <div class="kbr-head-left">
    ${kindKey?`<span class="kbr-kind" data-kind="${e(kindKey)}">${e(kindLabel(kindKey))}</span>`:''}
    <div class="kbr-head-copy"><strong title="${e(title)}">${e(shown)}</strong><small>${e(subtitle)}</small></div>
   </div>
   <div class="kbr-head-actions">
    ${headings.length?`<button type="button" class="kbr-btn" data-kb="reader-toc" aria-controls="kbrToc" aria-expanded="${tocOpen}">目录</button>`:''}
    ${!isSource?`<button type="button" class="kbr-btn is-accent" data-kb="reader-ask" data-id="${e(docId)}" aria-controls="kbReadingDrawer" aria-expanded="${drawerOpen}">研读助手</button>`:''}
    ${docId?`<button type="button" class="kbr-btn" data-kb="original" data-id="${e(docId)}" data-library-id="${e(libraryId)}">下载原件</button>`:''}
    <button type="button" class="kbr-close" data-kb="close" aria-label="关闭阅读窗口" title="关闭">×</button>
   </div>
  </header>
  <div class="kbr-body${isSource?' is-source':''}${headings.length&&tocOpen?' has-toc':''}">
    ${headings.length?`<nav id="kbrToc" class="kbr-toc" aria-label="文档目录" ${tocOpen?'':'hidden'}><strong>目录</strong><div class="kbr-toc-list">${headings.map(({block,index})=>{const text=String(block.text||'').replace(/^#{1,6}\s*/, '').trim();return `<button type="button" class="kbr-toc-item" data-kb="reader-heading" data-id="${index}" title="${e(text)}">${e(text)}</button>`;}).join('')}</div></nav>`:''}
   <div class="kbr-scroll" id="kbrScroll" tabindex="0" aria-label="资料正文">
    ${savedTop?`<div class="kbr-resume-bar" id="kbrResumeBar"><span>已回到上次阅读位置</span><button type="button" data-kb="reader-top">回到顶部</button></div>`:''}
    <div class="kbr-content">${isSource?renderReaderContent(blocks,true):''}</div>
   </div>
   ${isSource?'':`<aside id="kbReadingDrawer" class="kb-reader-assist" aria-label="AI 研读助手" ${drawerOpen?'':'hidden'}></aside>`}
  </div>`;
  const scrollEl=reader.querySelector('#kbrScroll');
  if(!isSource){
   const content=reader.querySelector('.kbr-content');
   const session={blocks,content,next:0,canAsk:draftCanAsk};readerSession=session;
   appendReaderBlocks(session);
   if(!blocks.length)content.innerHTML=renderReaderContent([],false);
   scrollEl.addEventListener('scroll',()=>{
    if(session!==readerSession)return;
    if(scrollEl.scrollHeight-scrollEl.scrollTop-scrollEl.clientHeight<900)appendReaderBlocks(session);
    clearTimeout(readerScrollTimer);
    readerScrollTimer=setTimeout(()=>{if(session===readerSession)saveReaderPos(docId,scrollEl.scrollTop);},220);
   },{passive:true});
  }
  if(!reader.open)reader.showModal();
  if(drawerOpen)paintDrawerBody();
  const session=readerSession;
  if(!session)return;
  while(session.next<session.blocks.length&&scrollEl.scrollHeight<=scrollEl.clientHeight)appendReaderBlocks(session);
  if(jumpText||jumpQuery)focusReaderQuote(jumpText||jumpQuery);
  else if(savedTop){
   while(session.next<session.blocks.length&&scrollEl.scrollHeight-scrollEl.clientHeight<savedTop)appendReaderBlocks(session);
   scrollEl.scrollTop=savedTop;
  }
 }
 async function openDocument(id,{libraryId=course,assist=false,opener=null,jumpText='',jumpQuery=''}={}){
  if(libraryId===ALL_BASES){const found=(data?.documents||[]).find(d=>d.id===id);libraryId=found?._baseId||bases[0]?.id||course;}
  const g=epoch,seq=++readerSequence;readerLoad?.abort();
  const controller=new AbortController();readerLoad=controller;
  try{
   const r=await cachedRead('read',id,libraryId,controller.signal);
   if(!valid(g)||seq!==readerSequence||controller.signal.aborted)return;
   const doc=r.document,blocks=r.artifact?.blocks||[];
   const meta=libraryId===course?(data?.documents||[]).find(item=>item.id===id):null;
   const pages=new Set(blocks.map(block=>block.page).filter(page=>Number(page)>0)).size;
   const canAsk=meta?docStatusInfo(meta).key==='ready':Boolean(blocks.length&&!doc?.archived);
   openReaderDialog({title:doc?.name||meta?.name||'查看资料',kind:doc?.kind||meta?.kind||'',docId:id,
    subtitle:[meta?.chapter,pages?pages+' 页':'',meta?.size?fmtSize(meta.size):''].filter(Boolean).join(' · '),
    blocks,isSource:false,libraryId,assist,opener,canAsk,jumpText,jumpQuery});
  }catch(error){if(error.name!=='AbortError'&&valid(g)&&seq===readerSequence)toast(error.message);}
  finally{if(readerLoad===controller)readerLoad=null;}
 }
 async function showCitation(source,libraryId=course){
  const g=epoch,seq=++readerSequence;readerLoad?.abort();
  const controller=new AbortController();readerLoad=controller;
  try{
   const result=await cachedRead('source',source.id,libraryId,controller.signal);
   if(!valid(g)||seq!==readerSequence||controller.signal.aborted)return;
   const sourceRow=result.source||source;
   const origin=sourceRow.originLibraryId||source.originLibraryId||source.libraryId||libraryId;
   const id=result.document?.id||sourceRow.documentId||source.documentId;
   const quote=sourceRow.quote||result.parent?.text||'';
   if(id===readerCurrentDocId&&readerLibraryId===origin&&focusReaderQuote(quote))return;
   if(id){void openDocument(id,{libraryId:origin,jumpText:quote});return;}
   openReaderDialog({title:sourceRow.title||'原文依据',kind:'',docId:'',subtitle:sourceRow.location||'',blocks:result.parent?[result.parent]:[],isSource:true,libraryId:origin});
  }catch(error){if(error.name!=='AbortError'&&valid(g)&&seq===readerSequence)toast('引用暂不可用，资料可能已更新或移除。');}
  finally{if(readerLoad===controller)readerLoad=null;}
 }
 function openCitation(source){
  const libraryId=source?.originLibraryId||source?.libraryId;
  if(!libraryId||!source?.id)return false;
  if(course===libraryId&&state.view==='knowledge'&&data){void showCitation(source,libraryId);return true;}
  pendingCitation={source,libraryId};location.hash=libraryHash(libraryId);return true;
 }
 function rememberFocus(el){const key=el?.dataset?.kb||'';focusTarget=key?`[data-kb="${key}"]`+(el.dataset.id?`[data-id="${el.dataset.id}"]`:''):'';}
 function refocus(){if(!focusTarget)return;const target=document.querySelector(focusTarget);focusTarget='';if(target&&target.offsetParent!==null)target.focus({preventScroll:true});}
 async function action(action,id,el){const g=epoch,idCourse=course;let ownsBusy=false;
  try{
   if(action==='close'){reader?.close();return;}
   if(action==='reader-top'){const sc=$('#kbrScroll');if(sc)sc.scrollTo({top:0,behavior:'smooth'});$('#kbrResumeBar')?.remove();if(readerCurrentDocId)saveReaderPos(readerCurrentDocId,0);return;}
   if(action==='reader-toc'){
    tocOpen=!tocOpen;const toc=$('#kbrToc');if(toc)toc.hidden=!tocOpen;
    reader?.querySelector('.kbr-body')?.classList.toggle('has-toc',tocOpen);
    el?.setAttribute('aria-expanded',String(tocOpen));return;
   }
   if(action==='reader-heading'){
    const index=Number(id);
    jumpToReaderBlock(index,String(readerSession?.blocks[index]?.text||'').replace(/^#{1,6}\s*/, ''));
    reader?.querySelectorAll('[data-kb="reader-heading"]').forEach(button=>button.classList.toggle('is-active',button===el));
    if(window.matchMedia('(max-width: 1000px)').matches){
     tocOpen=false;$('#kbrToc').hidden=true;
     reader?.querySelector('.kbr-body')?.classList.remove('has-toc');
     reader?.querySelector('[data-kb="reader-toc"]')?.setAttribute('aria-expanded','false');
    }
    return;
   }
   if(action==='reader-ask'){
    if(drawerOpen){closeDrawer(true);return;}
    drawerDocId=id;drawerOpen=true;reader?.classList.add('is-kb-assist');el?.setAttribute('aria-expanded','true');paintDrawerBody();
    $('#kbDrawerInput')?.focus({preventScroll:true});return;
   }
   if(action==='continue-chat'){
    if(!drawerDocId)return;
    const scope=scopeFor(drawerDocId,drawerIdCourse());
    closeDrawer();reader?.close();
    window.XueyaOpenLibraryChat?.(scope);return;
   }
   if(action==='drawer-copy'){
    const message=getDrawerThread(drawerDocId,drawerIdCourse()).messages.find(item=>item.id===id&&item.role==='ai');
    if(message?.text){await navigator.clipboard.writeText(message.text);toast('已复制回答');}return;
   }
   if(action==='search-body'){void runInlineBodySearch(filter);return;}
   if(action==='clear-inline-hits'){++inlineSearchSeq;inlineHits=null;inlineSearching=false;inlineSearchQuery='';paintInlineHits();return;}
   if(action==='hit-open'){
    const docId=el?.dataset?.docId||'';
    if(docId)void openDocument(docId,{opener:el,jumpText:el.dataset.quote||'',jumpQuery:inlineSearchQuery});return;
   }
   if(action==='rename-document'){
    const doc=(data?.documents||[]).find(item=>item.id===id);if(!doc)return;
    dialog('重命名文件',`<form id="kbRenameDocument"><input type="hidden" name="documentId" value="${e(doc.id)}"><input type="hidden" name="version" value="${n(doc.version)}"><label class="form-field">文件名称<input name="name" required maxlength="255" value="${e(doc.name)}" autofocus></label><div class="kb-delete-actions">${button('取消','close')}<button class="button button-blue button-small" type="submit">保存</button></div></form>`);return;
   }
   if(action==='edit-chapter'){
    const d=(data?.documents||[]).find(item=>item.id===id);if(!d)throw Error('资料已更新，请刷新后再操作');
    const chapters=[...new Set((data?.documents||[]).filter(x=>!x.archived&&x.chapter).map(x=>x.chapter))];
    dialog('修改章节',`<p>为 <strong>${e(displayName(d.name))}</strong> 设置所属章节：</p><form id="kbChapterForm"><input type="hidden" name="documentId" value="${e(d.id)}"><input type="hidden" name="version" value="${n(d.version)}"><label class="form-field">章节名称<input name="chapter" list="kbChapterSuggest" maxlength="200" value="${e(d.chapter||'')}" placeholder="例如：线性表与链表"></label><datalist id="kbChapterSuggest">${chapters.map(c=>`<option value="${e(c)}"></option>`).join('')}</datalist><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="button button-blue button-small">保存</button></div></form>`);return;
   }
   if(action==='archive'||action==='restore'){
    const d=(data?.documents||[]).find(item=>item.id===id);if(!d)throw Error('资料已更新，请刷新后再操作');
    busy=true;ownsBusy=true;
    await api('library/organize',{courseId:docCourse(d,idCourse),documentId:d.id,version:Number(d.version),action,confirmed:true});
    if(!valid(g))return;
    selectedIds.delete(d.id);results=null;
    notice=action==='archive'?'已归档「'+displayName(d.name)+'」，可在「状态：已归档」中随时恢复。':'已恢复「'+displayName(d.name)+'」到资料列表。';
    await load(false,{force:true});return;
   }
   if(action==='batch-chapter'){
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(d=>d&&!d.archived);
    if(!docs.length)return;
    const chapters=[...new Set((data?.documents||[]).filter(x=>!x.archived&&x.chapter).map(x=>x.chapter))];
    dialog('批量修改章节',`<p>将选中的 <strong>${docs.length}</strong> 份资料归入同一章节：</p><form id="kbBatchChapterForm"><label class="form-field">章节名称<input name="chapter" list="kbChapterSuggest" maxlength="200" required placeholder="输入或选择章节"></label><datalist id="kbChapterSuggest">${chapters.map(c=>`<option value="${e(c)}"></option>`).join('')}</datalist><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="button button-blue button-small">批量保存</button></div></form>`);return;
   }
   if(action==='batch-archive'||action==='batch-restore'){
    const op=action==='batch-archive'?'archive':'restore';
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(Boolean);
    if(!docs.length)return;
    busy=true;ownsBusy=true;
    for(const d of docs){await api('library/organize',{courseId:docCourse(d,idCourse),documentId:d.id,version:Number(d.version),action:op,confirmed:true});selectedIds.delete(d.id);}
    if(!valid(g))return;
    results=null;notice=op==='archive'?`已归档 ${docs.length} 份资料，可在「状态：已归档」中随时恢复。`:`已恢复 ${docs.length} 份资料到资料列表。`;
    await load(false,{force:true});return;
   }
   if(action==='row-menu'){openRowMenu(id,el);return;}
   if(action==='drawer'){openDrawer(id,el);return;}
   if(action==='ask-library'){openDrawer(libraryThread,el);return;}
   if(action==='manage-base'){
    const base=bases.find(item=>item.id===course);if(!base)return;
    dialog('管理资料库',`<p>${e(base.name)}</p><div class="kb-delete-actions">${button('重命名或关联课程','edit-base',base.id)}${button('删除资料库','delete-base',base.id)}</div>`);
    return;
   }
   if(action==='drawer-close'){closeDrawer(true);return;}
   if(action==='drawer-stop'){stopDrawer();return;}
   if(action==='drawer-clear-chat'){const thread=getDrawerThread(drawerDocId);if(!thread.pending){thread.messages=[];paintDrawerThread();}return;}
   if(action==='open-search'){
    const caps=data?.capabilities||{};
    const modeOpts=MODES.map(([v,l])=>`<option value="${v}" ${v===searchMode?'selected':''} ${v!=='lexical'&&!(v==='rerank'?caps.embedding&&caps.rerank:caps.embedding)?'disabled':''}>${e(l)}</option>`).join('');
    dialog('召回测试',`<form id="kbSearch" class="lw-v2-search-form"><div class="lw-v2-search-row"><input id="kbQuery" name="query" required maxlength="500" value="${e(query)}" placeholder="输入问题测试资料片段召回…"><select id="kbMode" name="mode" aria-label="检索方式">${modeOpts}</select><button class="button button-blue button-small" type="submit">执行检索</button></div><label class="kb-api-confirm" ${searchMode==='lexical'?'hidden':''}><input type="checkbox" name="confirmedExternal" ${externalConfirmed?'checked':''}>确认将问题发送给外部向量或重排服务</label></form><div id="kbResults" class="lw-v2-results"></div>`);
    showResults();return;
   }
   if(action==='batch-clear'){selectedIds.clear();rows();return;}
   if(action==='batch-chat'){
    const docs=(data?.documents||[]).filter(item=>selectedIds.has(item.id));
    if(!docs.length||docs.some(item=>docStatusInfo(item).key!=='ready'))throw Error('所选资料中包含暂不可问答的文件');
    window.XueyaOpenLibraryChat?.({mode:'files',files:docs.map(doc=>({libraryId:docCourse(doc,idCourse),documentId:doc.id}))});return;
   }
   if(action==='batch-delete'){
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(Boolean);
    if(!docs.length)return;
    dialog('批量删除资料',`<p>确认删除选中的 <strong>${docs.length}</strong> 份资料及对应的向量索引？</p><ul class="lw-v2-del-list">${docs.slice(0,8).map(d=>`<li>${e(d.name)}</li>`).join('')}${docs.length>8?`<li>… 等共 ${docs.length} 份</li>`:''}</ul><form id="kbBatchDeleteConfirm"><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="kb-delete-button">确认删除</button></div></form>`);return;
   }
   if(action==='toggle-list'){listOpen=!listOpen;draw();return;}
   if(action==='toggle-upload'){openUploadDialog();return;}
   if(action==='upload-close'){uploadDialog?.close();return;}
   if(action==='upload-remove'){if(!busy){pendingFiles.splice(Number(id),1);uploadMessage='';renderUploadSelection();}return;}
   if(action==='refresh'){if(loading){toast('正在刷新，请稍候');return;}invalidateKnowledgeCache();if(el){el.disabled=true;el.textContent='刷新中…';}loadError='';await load();if(valid(g)){if(loadError){notice=loadError;}else{syncedAt=fmtTime(new Date());notice='资料目录已刷新 · '+syncedAt;}draw();}return;}
   if(action==='create'){editBase();return;}
   if(action==='edit-base'){
    const base=bases.find(item=>item.id===id);if(base)editBase(base);return;
   }
   if(action==='delete-base'){
    const base=bases.find(item=>item.id===id);if(!base)return;
    dialog('删除资料库',`<p>删除「${e(base.name)}」后，该库将退出列表和问答范围。历史数据保留以供本地恢复。</p><form id="kbDeleteBase"><input type="hidden" name="libraryId" value="${e(base.id)}"><input type="hidden" name="version" value="${n(base.version)}"><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="kb-delete-button">确认删除</button></div></form>`);return;
   }
   if(busy)throw Error('请等待当前操作完成');
   if(action==='delete'){
    const d=data.documents.find(d=>d.id===id);if(!d)throw Error('资料已更新，请刷新后再操作');
    dialog('删除资料',`<p>是否确认删除该资料？对应的向量索引将一同删除。</p><p><strong>${e(d.name)}</strong></p><form id="kbDeleteConfirm"><input type="hidden" name="documentId" value="${e(id)}"><input type="hidden" name="version" value="${n(d.version)}"><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="kb-delete-button">确认删除</button></div></form>`);return;
   }
   if(action==='index'){
    const r=await api('knowledge/index-plan?'+new URLSearchParams({courseId:docCourse(id,idCourse),documentId:id}));if(!valid(g))return;
    const p=r.plan;
    dialog('建立向量索引',`<p>将使用已配置的向量化服务：<strong>${e(p.model)}</strong>。</p><p>当前 ${n(p.sourceCount)} 个片段，可复用 ${n(p.cachedVectors)} 条已有向量，${n(p.missingVectors)} 条需要计算。</p><p>${p.requiresExternal?'缺失片段会发送给上述服务，可能产生费用。':'已有向量全部匹配，预计直接复用缓存，无需重新计算文档向量。'}</p><form id="kbIndexConfirm"><input type="hidden" name="documentId" value="${e(id)}"><input type="hidden" name="version" value="${n(p.version)}"><label><input type="checkbox" name="confirmedExternal" required>确认建立索引；如有缺失片段，允许使用上述已配置 API</label><button class="button button-blue" type="submit">确认建立索引</button></form>`);return;
   }
   if(action==='demo-retry'){busy=true;ownsBusy=true;await api('knowledge/demo-retry',{courseId:idCourse,confirmed:true});if(valid(g)){notice='正在重新准备演示资料。';await load(false);}return;}
   if(action==='visual-review'){
    const response=await api('knowledge/visual-pack?'+new URLSearchParams({courseId:docCourse(id,idCourse),documentId:id}));if(!valid(g))return;visualPack=response.pack;visualPreview=null;
    dialog('图片文字补录与空白核对',`<p>普通正文和历史补录保留。可追加已有正文页的图片内容；背景、装饰、无法辨认的图片只记核查状态，不作为知识证据。本工具导入已完成的视觉核查，不调用 OCR 或聊天模型 API。</p><p>待核对页：${visualPack.pages.filter(p=>p.needsOcr).map(p=>p.page).join('、')||'无'}。含图页面不等于已被完整理解。</p><form id="kbVisualForm"><label class="form-field">选择识图结果 JSON<input id="kbVisualFile" type="file" accept=".json,application/json"></label><label class="form-field">或粘贴转写内容<textarea name="reviewJson" rows="9" required placeholder="通过导出工具生成草稿，完成图片核对后导入"></textarea></label><small>保留 documentId/version/fileHash/page/imageHashes；reviewer 为 assistant-in-session 或 human。blank 仅用于无图片的空白页；supplement 用 imageReviews 逐图追加，已核查图片不可重复补入。</small><button class="button button-blue button-small">预览补录</button></form>`);return;
   }
   if(action==='visual-apply'){
    if(!visualPreview)throw Error('请重新预览');busy=true;ownsBusy=true;
    await api('knowledge/visual-apply',{courseId:docCourse(visualPack?.documentId,idCourse),previewId:visualPreview.previewId,confirmed:true});if(!valid(g))return;visualPreview=null;reader.close();notice='图片转写已提交；原资料和历史版本保留，任务完成后自动更新片段。';await load(false);return;
   }
   if(action==='replace-ppt'){
    const targetCourse=docCourse(id,idCourse);
    const oldDocumentIds=data.documents.filter(d=>d.kind==='pptx'&&!d.archived&&docCourse(d,idCourse)===targetCourse).map(d=>d.id);
    const response=await api('knowledge/replacement-preview',{courseId:targetCourse,targetDocumentId:id,oldDocumentIds});if(!valid(g))return;replacementPreview=response.preview;
    dialog('确认更换课程资料',`<p>新资料：${e(replacementPreview.target.name)}。将从当前检索移除以下 ${replacementPreview.previous.length} 份 PPT，原件与历史保留供恢复，其他学习记录保留。</p><ul>${replacementPreview.previous.map(d=>`<li>${e(d.name)}</li>`).join('')}</ul>${button('确认使用PDF并移除旧PPT','replace-apply')}`);return;
   }
   if(action==='replace-apply'){
    if(!replacementPreview)throw Error('请重新预览');busy=true;ownsBusy=true;
    await api('knowledge/replacement-apply',{courseId:docCourse(replacementPreview.target?.id,idCourse),previewId:replacementPreview.previewId,confirmed:true});if(!valid(g))return;replacementPreview=null;reader.close();notice='已更换为PDF资料，旧PPT已退出当前检索，历史保留。';results=null;await load(false);return;
   }
   if(action==='review'){
    const r=await api('rag/export?'+new URLSearchParams({courseId:docCourse(id,idCourse),documentId:id}));if(!valid(g))return;
    reviewDoc=r.document;reviewArtifact=r.artifact;
    dialog('校正与确认 · '+reviewDoc.name,`<p>请对照原件检查定义、条件、公式和代码。每次保存产生新修订，向量索引失效；确认只覆盖当前已提取文字，未识别页仍需继续处理。</p>${button('下载原件对照','original',id)}<form id="kbCorrection"><label class="form-field">选择正文块<select name="blockId" id="kbReviewBlock">${reviewArtifact.blocks.map(b=>`<option value="${e(b.id)}">${b.page?'第 '+b.page+' 页':'正文'} · ${e(b.type)} · ${e(b.text.slice(0,45))}</option>`).join('')}</select></label><label class="form-field">校正内容<textarea name="replacement" id="kbReviewText" rows="12" maxlength="100000" required></textarea></label><label class="form-field">修订原因<input name="reason" maxlength="1000" required value="对照原件校正"></label><button class="button button-blue">保存校正</button></form><form id="kbReviewConfirm"><label><input type="checkbox" required>我已核对当前提取文字及关键条件，确认此修订可用于检索</label><button class="button button-blue">确认当前修订</button></form>`);
    if($('#kbReviewText'))$('#kbReviewText').value=reviewArtifact.blocks[0]?.text||'';return;
   }
   if(action==='ocr-select'){
    const d=data.documents.find(d=>d.id===id);reviewDoc=d;
    dialog('选择本批 OCR 页面',`<p>仅处理所选原书页码，每批最多20页。MinerU按原页建立任务，已完成结果可复用。未知任务需先核对用量，再主动继续。</p><form id="kbOcrBatch"><label class="form-field">页码（例如 2,4-8）<input name="pages" required value="${e(d.review.pendingPages.slice(0,15).join(','))}"></label><label><input name="confirmedExternal" type="checkbox" required>确认这些页面将发送给 ${e(data.capabilities.ocrModel||'外部OCR服务')}，可能产生费用</label><button class="button button-blue">提交本批</button></form>`);return;
   }
   if(action==='chat'){
    const doc=(data?.documents||[]).find(item=>item.id===id);
    if(!doc||docStatusInfo(doc).key!=='ready')throw Error('文件暂不可问答');
    window.XueyaOpenLibraryChat?.(scopeFor(id,docCourse(doc,idCourse)));return;
   }
   if(action==='read'){void openDocument(id,{opener:el});return;}
   if(action==='source'){
    const source=getDrawerThread(drawerDocId,drawerIdCourse()).messages.flatMap(item=>item.sources||[]).find(item=>item.id===id);
    if(source)void showCitation(source,drawerIdCourse());return;
   }
   if(action==='original'){
    const origin=el?.dataset?.libraryId||docCourse(id,idCourse);
    const response=await fetch('/api/platform/rag/original?'+new URLSearchParams({courseId:origin,documentId:id}),{headers:{'X-Xueya-Token':token}});
    if(!response.ok)throw Error('原件暂不可用');
    const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');
    a.href=url;a.download=(data?.documents||[]).find(d=>d.id===id)?.name||reader?.getAttribute('aria-label')||'原件';
    a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);return;
   }
   let value={courseId:docCourse(id,idCourse)};busy=true;ownsBusy=true;
   if(action==='cancel'||action==='retry')await api('knowledge/task',{...value,id,action});
   else if(['parse','index','ocr'].includes(action)){const d=data.documents.find(d=>d.id===id),confirmed=!!$('#kbPaidConfirm')?.checked;paidConfirmed=false;if($('#kbPaidConfirm'))$('#kbPaidConfirm').checked=false;await api('knowledge/process',{...value,documentId:id,version:d.version,action,idempotencyKey:uid(),confirmedExternal:confirmed,...(action==='ocr'?{pages:d.review.pendingPages.slice(0,16)}:{})});}
   if(valid(g)){notice='操作已提交，任务状态将自动刷新。';results=null;await load(false);}
  }catch(error){if(g===epoch)toast(error.message);}finally{if(ownsBusy)busy=false;}
 }
 function openUploadDialog(){
  if(!uploadDialog){
   uploadDialog=document.createElement('dialog');uploadDialog.id='kbUploadDialog';uploadDialog.className='kb-upload-dialog';
   uploadDialog.setAttribute('aria-labelledby','kbUploadTitle');uploadDialog.setAttribute('aria-describedby','kbUploadIntro');
   uploadDialog.innerHTML=`<header class="kbu-header"><div><span class="kbu-eyebrow">个人资料库</span><h2 id="kbUploadTitle">上传学习资料</h2></div><button type="button" class="kbu-close" data-kb="upload-close" aria-label="关闭上传窗口">×</button></header>
    <form id="kbUploadForm"><p id="kbUploadIntro">选择或拖拽文件到下方虚线框，点击“开始上传”后加入个人资料库。</p>
     <label class="kbu-picker"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M4 16v4h16v-4"/></svg><strong>选择或拖拽文件</strong><span>支持多选或直接拖入，也可直接拖到主列表免弹窗上传</span><input id="kbFiles" type="file" multiple autofocus accept=".pdf,.pptx,.docx,.txt,.md" aria-label="选择要上传的学习资料" aria-describedby="kbUploadLimits"></label>
     <p id="kbUploadLimits" class="kbu-hint">PDF ≤ 64 MB · PPTX / DOCX ≤ 10 MB · TXT / Markdown ≤ 1 MB</p>
     <div id="kbUploadSelection" class="kbu-selection" aria-live="polite"></div>
     <div class="kbu-cat-group">
      <div class="kbu-cat-head"><label for="kbUploadCategory">所属分类</label><span>输入新名称可自动创建</span></div>
      <input id="kbUploadCategory" type="text" maxlength="60" autocomplete="off" placeholder="例如：操作系统、计算机网络（留空归入当前分类）">
      <div id="kbUploadCatChips" class="kbu-cat-chips" role="group" aria-label="已有分类"></div>
      <p id="kbUploadCatHint" class="kbu-cat-hint" aria-live="polite" hidden></p>
     </div>
     <p class="kbu-hint">文件上传后在后台处理。状态变为「可问答」后，即可打开研读助手。</p>
     <div id="kbUploadProgress" aria-live="polite"></div><p id="kbUploadMessage" role="status" aria-live="polite"></p>
     <footer class="kbu-footer"><button type="button" class="button button-outline" data-kb="upload-close" id="kbUploadCancel">取消</button><button type="submit" class="button button-blue" id="kbUploadStart" disabled>开始上传</button></footer></form>`;
   document.body.append(uploadDialog);
   uploadDialog.addEventListener('close',()=>$('#kbUploadToggle')?.focus({preventScroll:true}));
   const picker=uploadDialog.querySelector('.kbu-picker');
   if(picker){
    picker.addEventListener('dragover',event=>{if(!hasDraggedFiles(event))return;event.preventDefault();picker.classList.add('is-drag-over');if(event.dataTransfer)event.dataTransfer.dropEffect='copy';});
    picker.addEventListener('dragleave',()=>picker.classList.remove('is-drag-over'));
    picker.addEventListener('drop',event=>{if(!hasDraggedFiles(event))return;event.preventDefault();event.stopPropagation();picker.classList.remove('is-drag-over');chooseUploadFiles(Array.from(event.dataTransfer?.files||[]));});
   }
   const catInputEl=uploadDialog.querySelector('#kbUploadCategory');
   if(catInputEl)catInputEl.addEventListener('input',()=>syncUploadCategoryUI());
   const catChipsEl=uploadDialog.querySelector('#kbUploadCatChips');
   if(catChipsEl)catChipsEl.addEventListener('click',event=>{
    const chip=event.target.closest?.('[data-kb-cat]');if(!chip||busy)return;
    const input=$('#kbUploadCategory');if(input){input.value=chip.getAttribute('data-kb-cat')||'';syncUploadCategoryUI();input.focus();}
   });
  }
  const curBase=bases.find(b=>b.id===course);
  const catInput=$('#kbUploadCategory');
  if(catInput)catInput.value=curBase?.name||'';
  syncUploadCategoryUI();renderUploadSelection();renderUploadProgress();
  if(!uploadDialog.open)uploadDialog.showModal();
 }
 function uploadFileError(file){
  const extension=file.name.split('.').pop().toLowerCase();
  if(!['pdf','pptx','docx','txt','md'].includes(extension))return file.name+'：不支持此格式';
  if(file.name.startsWith('~$'))return file.name+'：请选择原文件，勿选择 Office 临时文件';
  const limit=extension==='pdf'?67108864:['txt','md'].includes(extension)?1048576:10485760;
  return file.size>limit?file.name+'：超过 '+fmtSize(limit)+' 大小限制':file.size===0?file.name+'：文件为空':'';
 }
 function chooseUploadFiles(files){
  if(busy)return;
  const invalid=files.map(uploadFileError).filter(Boolean);
  uploadMessage=invalid.join('；');uploadError=invalid.length>0;
  for(const file of files){if(!uploadFileError(file)&&!pendingFiles.some(f=>f.name===file.name&&f.size===file.size&&f.lastModified===file.lastModified))pendingFiles.push(file);}
  renderUploadSelection();
 }
 function syncUploadCategoryUI(){
  const input=$('#kbUploadCategory'),chips=$('#kbUploadCatChips'),hint=$('#kbUploadCatHint');
  const val=String(input?.value||'').trim();
  if(chips){
   chips.innerHTML=bases.map(b=>`<button type="button" class="kbu-cat-chip${String(b.name||'').trim()===val?' is-active':''}" data-kb-cat="${e(b.name)}"${busy?' disabled':''}>${e(b.name)}</button>`).join('');
   chips.hidden=!bases.length;
  }
  if(hint){
   const matched=val&&bases.some(b=>String(b.name||'').trim()===val);
   if(val&&!matched){hint.textContent='将自动创建新分类「'+val+'」并归入其中';hint.hidden=false;}
   else{hint.textContent='';hint.hidden=true;}
  }
 }
 function renderUploadSelection(){
  if(!uploadDialog)return;
  $('#kbUploadSelection').innerHTML=pendingFiles.length?`<strong>已选择 ${pendingFiles.length} 个文件</strong><ul>${pendingFiles.map((f,i)=>`<li><div><span>${e(f.name)}</span><small>${e(fmtSize(f.size))}</small></div><button type="button" data-kb="upload-remove" data-id="${i}" aria-label="移除 ${e(f.name)}" ${busy?'disabled':''}>移除</button></li>`).join('')}</ul>`:'';
  $('#kbFiles').disabled=busy;
  if($('#kbUploadCategory'))$('#kbUploadCategory').disabled=busy;
  syncUploadCategoryUI();
  $('#kbUploadStart').disabled=busy||!pendingFiles.length;$('#kbUploadStart').textContent=uploadState?'上传中…':'开始上传';
  $('#kbUploadCancel').textContent=uploadState?'关闭窗口':!pendingFiles.length&&uploadMessage&&!uploadError?'完成':'取消';
  $('#kbUploadMessage').textContent=uploadMessage;$('#kbUploadMessage').dataset.error=String(uploadError);
 }
 function renderUploadProgress(){
  const target=$('#kbUploadProgress');if(!target)return;
  if(!uploadState){target.innerHTML='';return;}
  target.innerHTML=`<div class="lw-upload-status" role="status" aria-live="polite"><strong>正在上传 ${Math.min(uploadState.done+1,uploadState.total)} / ${uploadState.total}</strong><span>${e(uploadState.current||'准备中…')}</span><progress max="${uploadState.total}" value="${uploadState.done}" aria-label="上传进度"></progress><small>可关闭窗口，上传会继续；请勿关闭页面。</small></div>`;
 }
 async function upload(files){
  if(!independentApi){toast('请重启本地服务后上传资料');return;}
  if(busy||!files?.length)return;const g=epoch,ch='',catName=String($('#kbUploadCategory')?.value||'').trim();let id=course===ALL_BASES?docCourse(null,course):course,createdBase=null;uploadChapter=ch;busy=true;
  uploadState={done:0,total:files.length,current:''};notice='正在上传资料…';uploadMessage='';uploadError=false;draw();renderUploadSelection();renderUploadProgress();
  try{
   if(catName){
    const matched=bases.find(b=>String(b.name||'').trim()===catName);
    if(matched){id=matched.id;}
    else{
     notice='正在创建分类「'+catName+'」…';renderUploadProgress();
     const created=await api('knowledge/create',{name:catName,linkedCourseId:null,independent:true,idempotencyKey:'kb-cat-'+uid()});
     if(!valid(g))return;
     createdBase=created.base;id=createdBase.id;
     invalidateKnowledgeCache();
     if(!bases.some(b=>b.id===createdBase.id))bases=[...bases,createdBase];
    }
   }
   for(const file of files){
    if(!valid(g))break;
    if(file.name.startsWith('~$')){uploadState.done++;renderUploadProgress();continue;}
    const key='kb-file-'+Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('')+'-'+Array.from(new TextEncoder().encode(file.name+'|'+ch)).reduce((h,b)=>(h*31+b)>>>0,0);
    if(file.size>(/\.pdf$/i.test(file.name)?67108864:10485760)||/\.(txt|md)$/i.test(file.name)&&file.size>1048576)throw Error(file.name+' 超过文件大小限制');
    uploadState.current=file.name;notice='正在上传 '+(uploadState.done+1)+' / '+uploadState.total+'：'+file.name;renderUploadProgress();
    await api('knowledge/upload?'+new URLSearchParams({courseId:id,name:file.name,chapter:ch,review:'1',personal:'1'}),file,{headers:{'Idempotency-Key':key}});
    uploadState.done++;
   }
   if(valid(g)){
    notice=createdBase?'已创建分类「'+catName+'」并完成上传，后台正在处理。':'上传完成，后台正在处理。';
    pendingFiles=[];uploadMessage='已上传 '+files.length+' 个文件。';
    if(id&&id!==course){course=id;location.hash=libraryHash(id);}
   }
  }catch(error){if(valid(g)){pendingFiles=files.slice(uploadState.done);uploadError=true;uploadMessage='上传未完成：'+error.message+'。已接收的文件保留，剩余文件可重试。';notice=uploadMessage;}}
  finally{uploadState=null;busy=false;if(valid(g)){renderUploadSelection();draw();await load(false);}}
 }
 document.addEventListener('click',event=>{
  const b=event.target.closest('[data-kb]');
  if(b){event.preventDefault();if(b.dataset.kb!=='row-menu')closeRowMenu();rememberFocus(b);void action(b.dataset.kb,b.dataset.id,b);return;}
  if(rowMenu&&!event.target.closest('.lw-v2-menu'))closeRowMenu();

 });
 document.addEventListener('keydown',event=>{
  if(event.key==='Escape'){
   if(rowMenu){closeRowMenu();return;}

  }
  if(event.key==='Enter'&&!event.isComposing&&event.target.id==='kbFilter'){
   event.preventDefault();
   void runInlineBodySearch(event.target.value);
   return;
  }
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&event.target.id==='kbDrawerInput'){
   event.preventDefault();
   const form=$('#kbDrawerAskForm');
   if(form)form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));
  }
 });
 function hasDraggedFiles(event){const types=event.dataTransfer?.types;return Boolean(types&&Array.from(types).includes('Files'));}
 function setDropActive(active){const card=document.querySelector('#knowledgeWorkspace .lw-v2-table-card');if(card)card.classList.toggle('is-drag-over',active);const ov=document.getElementById('lwDropOverlay');if(ov)ov.hidden=!active;}
 document.addEventListener('dragenter',event=>{
  if(state.view!=='knowledge'||!course||!data||!hasDraggedFiles(event))return;
  if(!event.target.closest?.('#knowledgeWorkspace'))return;
  event.preventDefault();dragDepth++;setDropActive(true);
 });
 document.addEventListener('dragover',event=>{
  if(state.view!=='knowledge'||!course||!data||!hasDraggedFiles(event))return;
  if(!event.target.closest?.('#knowledgeWorkspace'))return;
  event.preventDefault();if(event.dataTransfer)event.dataTransfer.dropEffect='copy';
 });
 document.addEventListener('dragleave',event=>{
  if(state.view!=='knowledge'||!course||!dragDepth)return;
  if(!event.target.closest?.('#knowledgeWorkspace'))return;
  dragDepth=Math.max(0,dragDepth-1);if(!dragDepth)setDropActive(false);
 });
 document.addEventListener('drop',event=>{
  if(state.view!=='knowledge'||!course||!data||!hasDraggedFiles(event))return;
  if(!event.target.closest?.('#knowledgeWorkspace'))return;
  event.preventDefault();dragDepth=0;setDropActive(false);
  if(busy){toast('当前正在上传或处理，请稍后再拖入文件');return;}
  const dropped=Array.from(event.dataTransfer?.files||[]);if(!dropped.length)return;
  const invalid=dropped.map(uploadFileError).filter(Boolean);
  const accepted=dropped.filter(f=>!uploadFileError(f));
  if(invalid.length)toast(invalid.join('；'));
  if(accepted.length)void upload(accepted);
 });
 document.addEventListener('change',event=>{
  const t=event.target;
  if(t.id==='kbBase'){
   if(t.value&&t.value!==course){
    if(t.value===ALL_BASES){course=ALL_BASES;history.replaceState(history.state,'','#space/knowledge');void load(true);}
    else location.hash=libraryHash(t.value);
   }
   return;
  }
  if(t.id==='lwSelectAll'){
   const docs=filteredDocs();
   if(t.checked)docs.forEach(d=>selectedIds.add(d.id));
   else docs.forEach(d=>selectedIds.delete(d.id));
   rows();return;
  }
  if(t.hasAttribute&&t.hasAttribute('data-kb-check')){
   const docId=t.getAttribute('data-kb-check');
   if(t.checked)selectedIds.add(docId);else selectedIds.delete(docId);
   const row=t.closest('.lw-v2-row');if(row)row.classList.toggle('is-selected',t.checked);
   paintBatchBar();return;
  }
  if(t.id==='kbFiles'){chooseUploadFiles([...t.files]);t.value='';}
  if(t.id==='kbChapter'){chapter=t.value;results=null;rows();showResults();scheduleInlineBodySearchIfEmpty();}
  if(t.id==='kbKind'){kindFilter=t.value;rows();scheduleInlineBodySearchIfEmpty();}
  if(t.id==='kbStatus'){statusFilter=t.value;rows();scheduleInlineBodySearchIfEmpty();}
  if(t.id==='kbSort'){sortBy=t.value;rows();}
  if(t.id==='kbPaidConfirm')paidConfirmed=t.checked;
  if(t.name==='confirmedExternal'&&t.closest('#kbSearch'))externalConfirmed=t.checked;
  if(t.id==='kbMode'){searchMode=t.value;const label=$('.kb-api-confirm');if(label){label.hidden=t.value==='lexical';const input=label.querySelector('input');if(input)input.required=t.value!=='lexical';}}
 });
 document.addEventListener('change',event=>{if(event.target.id==='kbReviewBlock'){const b=reviewArtifact?.blocks.find(block=>block.id===event.target.value);if(b)$('#kbReviewText').value=b.text;}});
 document.addEventListener('input',event=>{if(event.target.id==='kbFilter'){filter=event.target.value;rows();scheduleInlineBodySearchIfEmpty();}if(event.target.id==='kbUploadChapter')uploadChapter=event.target.value;if(event.target.id==='kbQuery')query=event.target.value;if(event.target.id==='kbDrawerInput'&&drawerDocId)drawerDrafts.set(drawerKey(drawerDocId,drawerIdCourse()),event.target.value);
 if(event.target.id==='kbAssistantWidth'){assistantWidth=Number(event.target.value);reader?.style.setProperty('--kb-assistant-width',assistantWidth+'px');}});
 document.addEventListener('submit',async event=>{
  if(event.target.id==='kbDrawerAskForm'){event.preventDefault();const q=($('#kbDrawerInput')?.value||'').trim();if(q)void askInDrawer(q);return;}
  if(event.target.id==='kbUploadForm'){event.preventDefault();if(!busy)void upload([...pendingFiles]);return;}
  const f=event.target;if(!['kbSearch','kbCreate','kbEditBase','kbDeleteBase','kbRenameDocument','kbVisualForm','kbCorrection','kbReviewConfirm','kbOcrBatch','kbIndexConfirm','kbDeleteConfirm','kbBatchDeleteConfirm','kbChapterForm','kbBatchChapterForm'].includes(f.id))return;event.preventDefault();if(busy)return;const g=epoch,id=course,v=Object.fromEntries(new FormData(f));busy=true;const submit=f.querySelector('button[type=submit]')||f.querySelector('button');submit.disabled=true;
  try{if(f.id==='kbCreate'){
    f.dataset.key||=uid();
    const r=await api('knowledge/create',{name:v.name.trim(),linkedCourseId:v.linkedCourseId||null,independent:true,idempotencyKey:f.dataset.key});
    if(!valid(g))return;reader.close();location.hash=libraryHash(r.base.id);
   }else if(f.id==='kbEditBase'||f.id==='kbDeleteBase'){
    const value={libraryId:v.libraryId,version:Number(v.version)};
    if(f.id==='kbEditBase')await api('knowledge/update-base',{...value,name:v.name.trim(),linkedCourseId:v.linkedCourseId||null});
    else await api('knowledge/delete-base',{...value,confirmed:true});
    if(!valid(g))return;reader.close();
    if(id===v.libraryId&&f.id==='kbDeleteBase')location.hash='#space/knowledge';else await load(true,{force:true});
   }else if(f.id==='kbRenameDocument'){
    await api('knowledge/rename-document',{courseId:docCourse(v.documentId,id),documentId:v.documentId,version:Number(v.version),name:v.name.trim()});
    if(!valid(g))return;reader.close();await load(false,{force:true});
   }else if(f.id==='kbChapterForm'){
    await api('library/organize',{courseId:docCourse(v.documentId,id),documentId:v.documentId,version:Number(v.version),action:'chapter',chapter:String(v.chapter||'').trim(),confirmed:true});if(!valid(g))return;
    reader.close();notice='章节已更新。';await load(false,{force:true});
   }else if(f.id==='kbBatchChapterForm'){
    const ch=String(v.chapter||'').trim();
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(d=>d&&!d.archived);
    for(const d of docs){await api('library/organize',{courseId:docCourse(d,id),documentId:d.id,version:Number(d.version),action:'chapter',chapter:ch,confirmed:true});selectedIds.delete(d.id);}
    if(!valid(g))return;reader.close();notice=`已将 ${docs.length} 份资料移入「${ch||'未分章'}」。`;await load(false,{force:true});
   }else if(f.id==='kbDeleteConfirm'){
    const targetCourse=docCourse(v.documentId,id);
    await api('knowledge/remove',{courseId:targetCourse,documentId:v.documentId,version:Number(v.version),confirmed:true});if(!valid(g))return;
    selectedIds.delete(v.documentId);if(targetCourse===state.courseId){state.documents=state.documents.filter(d=>d.id!==v.documentId);removeDocumentFromScopes(v.documentId);store.persist();}reader.close();notice='资料及对应的向量索引已删除。';results=null;await load(false);
   }else if(f.id==='kbBatchDeleteConfirm'){
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(Boolean);
    let touchedCurrent=false;
    for(const d of docs){
     const targetCourse=docCourse(d,id);
     await api('knowledge/remove',{courseId:targetCourse,documentId:d.id,version:Number(d.version),confirmed:true});
     if(targetCourse===state.courseId){touchedCurrent=true;state.documents=state.documents.filter(x=>x.id!==d.id);removeDocumentFromScopes(d.id);}if(valid(g))selectedIds.delete(d.id);
    }
    if(!valid(g))return;if(touchedCurrent)store.persist();reader.close();notice='已删除选中的 '+docs.length+' 份资料。';results=null;await load(false);
   }else if(f.id==='kbIndexConfirm'){
    await api('knowledge/process',{courseId:docCourse(v.documentId,id),documentId:v.documentId,version:Number(v.version),action:'index',idempotencyKey:uid(),confirmedExternal:v.confirmedExternal==='on'});if(!valid(g))return;reader.close();notice='已使用当前配置提交索引任务，优先复用已有向量缓存。';await load(false);
   }else if(f.id==='kbCorrection'){
    const r=await api('rag/correct',{courseId:docCourse(reviewDoc?.id,id),documentId:reviewDoc.id,version:reviewDoc.version,blockId:v.blockId,replacement:v.replacement,reason:v.reason});if(!valid(g))return;await load(false);busy=false;await action('review',reviewDoc.id);
   }else if(f.id==='kbReviewConfirm'){
    await api('knowledge/review-confirm',{courseId:docCourse(reviewDoc?.id,id),documentId:reviewDoc.id,version:reviewDoc.version,confirmed:true});if(!valid(g))return;reader.close();notice='当前修订已确认。可建立向量索引，或先使用关键词检索。';await load(false);
   }else if(f.id==='kbOcrBatch'){
    const pages=[];for(const part of v.pages.split(/[,，、\s]+/).filter(Boolean)){const m=part.match(/^(\d+)(?:-(\d+))?$/);if(!m)throw Error('页码格式不正确');const a=Number(m[1]),b=Number(m[2]||m[1]);if(a<1||b<a||b-a>20)throw Error('页码范围不正确');for(let page=a;page<=b;page++)pages.push(page);}
    if(!pages.length||pages.length>20||new Set(pages).size!==pages.length||pages.some(page=>!reviewDoc.review.pendingPages.includes(page)))throw Error('请选择1至20个尚待识别且不重复的页码');
    await api('knowledge/process',{courseId:docCourse(reviewDoc?.id,id),documentId:reviewDoc.id,version:reviewDoc.version,action:'ocr',pages,idempotencyKey:uid(),confirmedExternal:true});if(!valid(g))return;reader.close();notice='已提交所选页面，任务状态将自动刷新。';await load(false);
   }else if(f.id==='kbVisualForm'){
    const input=JSON.parse(v.reviewJson);if(!visualPack||input.documentId!==visualPack.documentId||input.fileHash!==visualPack.fileHash||input.version!==visualPack.version)throw Error('转写文件与当前资料不匹配，请重新导出');const r=await api('knowledge/visual-preview',{...input,courseId:docCourse(visualPack?.documentId,id)});if(!valid(g))return;visualPreview=r.preview;
    dialog('确认图片补录预览',`<p>${e(r.preview.warning)}</p><p>资料内容修订：${visualPack.contentRevision} → ${visualPack.contentRevision+1}；来源：${e(r.preview.reviewer)}</p>${r.preview.pages.map(p=>`<article class="kb-original"><strong>第 ${p.page} 页 · ${p.kind==='blank'?'核对为空白页':p.kind==='supplement'?'追加图片补充':'图片文字转写'}</strong><p>${e(p.text||(p.kind==='supplement'?'本页仅记录图片核查状态，不新增正文':'无正文，不补造内容'))}</p>${p.imageReviews?.map(review=>`<small>${e(review.imageHash.slice(0,12))} · ${e(review.kind)}${review.partial?' · 部分内容':''}：${e(review.text)}</small>`).join('')||''}</article>`).join('')}${button('确认采纳并重建片段','visual-apply','',r.preview.expired?'disabled':'')}`);
   }
   else{results=null;searchError=null;searchErrorCode='';searching=true;lastSearchMode=v.mode||'lexical';searchMode=lastSearchMode;query=v.query;showResults();if(submit)submit.textContent='检索中…';externalConfirmed=false;const confirmBox=$('.kb-api-confirm input');if(confirmBox)confirmBox.checked=false;const r=await api('knowledge/search',{courseId:id,query:v.query,chapter,mode:v.mode,confirmedExternal:v.confirmedExternal==='on'});if(valid(g)){results=r.evidence;searching=false;searchError=null;searchErrorCode='';showResults();}}}
  catch(error){if(g===epoch){if(f.id==='kbSearch'){searching=false;searchError=error;searchErrorCode=error.code||'';showResults();}toast(error.message);}}
  finally{busy=false;submit.disabled=false;if(f.id==='kbSearch')submit.textContent='执行检索';}
 });
 document.addEventListener('change',async event=>{if(event.target.id!=='kbVisualFile')return;const f=event.target.files[0];if(!f)return;try{if(f.size>200000)throw Error('转写文件过大');const text=await f.text();JSON.parse(text);const field=$('#kbVisualForm [name=reviewJson]');if(field)field.value=text;}catch(error){toast('无法读取转写文件：'+error.message);}});
 function draw(){
  const root=$('#knowledgeWorkspace');if(!root)return;
  const current=bases.find(base=>base.id===course);
  const caps=data?.capabilities||{};
  const modeReady=value=>value==='lexical'||(value==='rerank'?!!caps.embedding&&!!caps.rerank:!!caps.embedding);
  if(!MODES.some(mode=>mode[0]===searchMode&&modeReady(mode[0])))searchMode='lexical';
  root.innerHTML=`<div class="lw-page lw-v2-page">
   <h1 class="visually-hidden">个人资料库</h1>
   <section class="lw-v2-toolbar is-unified" aria-label="资料筛选、排序与操作">
    <div class="lw-v2-toolbar-left">
     ${baseSelectHtml()}
     <div class="lw-v2-search">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      <input id="kbFilter" type="search" value="${e(filter)}" placeholder="搜文件名或章节…" aria-label="搜索资料">
     </div>
     <div class="lw-v2-stats"><span id="kbDetailCount">${data?`${n(data.summary?.documents)} 份`:'—'}</span></div>
    </div>
    <div class="lw-v2-toolbar-right">
     <button type="button" class="lw-v2-icon-btn" data-kb="refresh" title="刷新状态" aria-label="刷新状态">
      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
     </button>
     <a href="#space/media" class="lw-v2-btn" title="课堂录音转写与课程视频研读">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>
      <span>音视频工坊</span>
     </a>
     <button type="button" class="lw-v2-btn" data-kb="ask-library" ${(!current&&course!==ALL_BASES)||!independentApi?'disabled':''}>问资料库</button>
     <button id="kbUploadToggle" type="button" class="lw-v2-btn is-primary" data-kb="toggle-upload" aria-haspopup="dialog" aria-controls="kbUploadDialog" ${(!current&&course!==ALL_BASES)||!independentApi?'disabled':''}>
      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      <span>上传资料</span>
     </button>
    </div>
   </section>
   <div id="kbNotice" class="lw-notice" role="status" aria-live="polite">${e(notice||(basesCache&&!independentApi?'服务仍在使用旧版资料库接口。已保留文件浏览，请重启本地服务启用资料库管理。':!data?'正在加载资料…':''))}${demoNotice()}</div>
   <div id="kbInlineSearchHits" class="lw-v2-hits" aria-live="polite" hidden></div>
   <div id="lwShell" class="lw-v2-shell">
    <div class="lw-v2-main">
     <section class="lw-v2-table-card" ${listOpen?'':'hidden'} aria-label="个人资料列表">
      <div id="lwDropOverlay" class="lw-v2-drop-overlay" hidden aria-hidden="true">
       <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4m-4 4 4-4 4 4M4 16v4h16v-4"/></svg>
       <strong>松开即可上传资料</strong>
       <span>支持 PDF、PPTX、DOCX、TXT 和 Markdown</span>
      </div>
      <div class="lw-v2-thead" role="row">
       <label class="lw-v2-check" role="columnheader" aria-label="全选"><input id="lwSelectAll" type="checkbox"></label>
       <span role="columnheader">名称</span>
       <span role="columnheader">日期</span>
       <span role="columnheader">状态</span>
       <span role="columnheader" class="is-right">操作</span>
      </div>
      <div id="kbDocuments" class="lw-v2-tbody" role="rowgroup"></div>
     </section>
    </div>
   </div>
   <div id="lwBatchHost"></div>
  </div>`;
  const setValue=(selector,value)=>{const field=$(selector);if(field)field.value=value;};
  setValue('#kbMode',searchMode);setValue('#kbUploadChapter',uploadChapter);setValue('#kbFilter',filter);setValue('#kbChapter',chapter);setValue('#kbKind',kindFilter);setValue('#kbStatus',statusFilter);setValue('#kbSort',sortBy);
  const chapterField=$('#kbChapter');if(chapterField&&chapter&&chapterField.value!==chapter){chapter='';chapterField.value='';}
  if($('#kbPaidConfirm'))$('#kbPaidConfirm').checked=paidConfirmed;
  rows();showResults();paintInlineHits();renderUploadProgress();refocus();
  updateDetailCount();
 }
 function updateDetailCount(){
  const count=$('#kbDetailCount');
  if(!data)return;
  const total=n(data.summary?.documents);
  if(count)count.textContent=total+' 份';
  const sidebar=$('#documentCount');
  if(sidebar)sidebar.textContent=total;
 }
 async function prefetch({waitForIdle=async()=>{}}={}){
  try{
   await waitForIdle();
   await readBases();
   return true;
  }catch{return false;}
 }
 return {refreshCount,prefetch,openCitation,readCatalog:(id,force)=>readCatalog(id||state.courseId,force),mount(){
  clearTimeout(timer);closeRowMenu();++epoch;loading=false;pendingReload=null;
  const inLibrary=state.view==='knowledge';
  const next=inLibrary?routeLibrary():'';
  if(!inLibrary||course!==next){
   abortDrawerStreams(course);readerLoad?.abort();++readerSequence;
   reader?.close();uploadDialog?.close();teardownReader();
   course=next;pendingFiles=[];uploadMessage='';uploadChapter='';data=null;results=null;chapter='';
   kindFilter='';statusFilter='';sortBy='name';selectedIds.clear();filter='';query='';notice='';
   syncedAt='';uploadState=null;searchError=null;searching=false;loadError='';taskFailures=0;
   ++inlineSearchSeq;inlineHits=null;inlineSearching=false;inlineSearchQuery='';
   if(pendingCitation?.libraryId!==next)pendingCitation=null;
  }
  if(!inLibrary)return;
  listOpen=true;
  if(location.protocol==='file:'){$('#spaceContent').innerHTML='<div class="panel"><h1>个人资料库</h1><p>请通过本机服务打开，离线预览不能读取资料库。</p></div>';return;}
  const root=document.createElement('div');root.id='knowledgeWorkspace';$('#spaceContent').append(root);draw();void load();
 }};
}};
})();
