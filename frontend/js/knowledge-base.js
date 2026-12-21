/* Knowledge bases are existing courses. Never keep a second copy of their sources. */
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
 let course='',epoch=0,data=null,bases=[],timer=null,loading=false,busy=false,reader=null,chapter='',kindFilter='',statusFilter='',sortBy='name',filter='',query='',results=null,notice='',token='',uploadChapter='',searchMode='lexical',externalConfirmed=false,paidConfirmed=false;
 let uploadState=null,searching=false,searchError=null,searchErrorCode='',lastSearchMode='lexical',syncedAt='',focusTarget='',loadError='';
 let visualPreview=null,visualPack=null,replacementPreview=null,reviewDoc=null,reviewArtifact=null;
 let selectedIds=new Set(),rowMenu=null,rowMenuDocId='';
 const catalogCache=new Map(),catalogPending=new Map(),catalogSeq=new Map(),basesPending={value:null},readMemo=new Map(),readInflight=new Map(),knownVersions=new Map();
 let basesCache=null,basesAt=0,cacheGeneration=0,pendingReload=null;
 const CATALOG_TTL=60000,READ_MEMO_MAX=12,CATALOG_CACHE_MAX=4;
 function invalidateKnowledgeCache(){cacheGeneration++;catalogCache.clear();catalogPending.clear();basesCache=null;basesAt=0;basePendingClear();readMemo.clear();knownVersions.clear();}
 function basePendingClear(){basesPending.value=null;}
 const n=value=>{const number=Number(value);return Number.isFinite(number)?number:0;};
 const button=(text,action,id='',extra='')=>`<button type="button" class="button button-outline button-small" data-kb="${action}" data-id="${e(id)}" ${extra}>${e(text)}</button>`;
 const valid=g=>g===epoch&&state.view==='knowledge'&&course===state.courseId;
 function removeDocumentFromScopes(documentId){
  state.selectedDocuments=(state.selectedDocuments||[]).filter(value=>value!==documentId);
  for(const session of state.sessions||[])if(Array.isArray(session.scopeDocumentIds))session.scopeDocumentIds=session.scopeDocumentIds.filter(value=>value!==documentId);
  try{
   const keyFor=sessionId=>(window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+state.courseId+':scope:'+sessionId);
   const sessionIds=new Set([state.sessionId,...(state.sessions||[]).map(session=>session.id)]);
   for(const sessionId of sessionIds){const key=keyFor(sessionId);const raw=localStorage.getItem(key);if(raw==null)continue;let value;try{value=JSON.parse(raw);}catch{continue;}if(Array.isArray(value)&&value.includes(documentId))localStorage.setItem(key,JSON.stringify(value.filter(item=>item!==documentId)));}
  }catch{}
 }
 function fmtSize(bytes){const size=n(bytes);if(!size)return '—';if(size<1024)return size+' B';if(size<1048576)return (size/1024).toFixed(1)+' KB';return (size/1048576).toFixed(2)+' MB';}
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
 function syncState(){
  if(!data)return {tone:'idle',text:'正在读取资料目录…'};
  const s=data.summary||{},caps=data.capabilities||{};
  const docs=(data.documents||[]).filter(d=>!d.archived);
  const pendingPages=docs.reduce((total,d)=>total+n(d.review?.pendingPages?.length),0);
  const embeddable=docs.filter(d=>n(d.sourceCount)>0),embedded=embeddable.filter(d=>d.vectorReady);
  const unparsed=docs.filter(d=>!n(d.sourceCount)&&d.originalAvailable!==false&&!d.contentRevision&&!d.review?.pendingPages?.length).length;
  const parts=[];
  if(['preparing','running'].includes(data.demoImport?.status))parts.push('演示课件准备中');
  if(n(s.processing))parts.push(n(s.processing)+' 个任务处理中');
  if(unparsed)parts.push(unparsed+' 份待解析');
  if(n(s.missingOriginals))parts.push(n(s.missingOriginals)+' 份记录缺少原件');
  if(!docs.length)parts.push('暂无资料');
  if(pendingPages)parts.push(pendingPages+' 页待文字识别');
  if(n(s.needsReview))parts.push(n(s.needsReview)+' 份待复核');
  if(caps.embedding&&embeddable.length&&embedded.length===embeddable.length)parts.push('全量嵌入完成');
  else if(!caps.embedding)parts.push('向量未配置');
  if(!parts.length)parts.push('资料目录已同步');
  const busyState=['preparing','running'].includes(data.demoImport?.status)||n(s.processing)>0;
  const warn=parts.some(part=>/待解析|待文字识别|待复核|未配置|缺少原件/.test(part));
  return {tone:busyState?'busy':warn?'warn':'ok',text:parts.join(' · ')};
 }
 function overviewStats(){
  const s=data?.summary||{};
  const docs=(data?.documents||[]).filter(d=>!d.archived);
  const searchable=docs.filter(d=>n(d.sourceCount)>0&&d.originalAvailable!==false&&d.reviewReady!==false).length;
  return `<li><strong>${n(s.documents)}</strong><span>资料份数</span></li><li><strong>${n(s.sources)}</strong><span>原文切片</span></li><li><strong>${searchable}</strong><span>可检索</span></li><li><strong>${n(s.needsReview)}</strong><span>待复核</span></li>`;
 }
 function scaleBody(){
  const s=data?.summary||{},caps=data?.capabilities||{};
  const docs=(data?.documents||[]).filter(d=>!d.archived);
  const totalSize=docs.reduce((total,d)=>total+n(d.size),0);
  const embeddable=docs.filter(d=>n(d.sourceCount)>0),embedded=embeddable.filter(d=>d.vectorReady);
  const formats=Object.entries(docs.reduce((counts,d)=>{const kind=String(d.kind||'').toLowerCase();if(KINDS[kind])counts[kind]=(counts[kind]||0)+1;return counts;},{}));
  return `<dl class="lw-metrics">
   <div><dt>资料份数</dt><dd>${n(s.documents)}</dd></div>
   <div><dt>原文切片</dt><dd>${n(s.sources)}</dd></div>
   <div><dt>资料体积</dt><dd>${totalSize?fmtSize(totalSize):'—'}</dd></div>
   <div><dt>待复核</dt><dd>${n(s.needsReview)}</dd></div>
   <div><dt>处理中</dt><dd>${n(s.processing)}</dd></div>
   <div><dt>向量索引</dt><dd>${caps.embedding?embedded.length+' / '+embeddable.length:'未配置'}</dd></div>
  </dl>${formats.length?`<p class="lw-formats" aria-label="资料格式构成">${formats.map(([kind,count])=>`<span class="lw-chip">${KINDS[kind]} ${count}</span>`).join('')}</p>`:''}<p class="lw-hint">切片数是当前可用于检索的原文片段数。接口未返回字符数或 token 数，因此这里不展示这两项。</p>`;
 }
 function docStatusInfo(d){
  const task=d.task,active=task&&!['succeeded','failed','cancelled','unknown'].includes(task.status);
  if(active)return {key:'processing',label:labels[task.status]||'处理中',tone:'processing',active:true};
  if(d.originalAvailable===false)return {key:'missing',label:'缺原件',tone:'error',active:false};
  if(task&&task.status==='failed')return {key:'failed',label:'处理失败',tone:'error',active:false};
  if(!n(d.sourceCount)&&d.kind==='pdf'&&d.review?.pendingPages?.length)return {key:'review',label:'待识别',tone:'warn',active:false};
  if(!n(d.sourceCount)&&d.review?.blankPages?.length)return {key:'ready',label:'空白页',tone:'muted',active:false};
  if(!n(d.sourceCount))return {key:'unparsed',label:'待解析',tone:'muted',active:false};
  if(d.reviewReady===false||(d.review?.pendingPages?.length))return {key:'review',label:'待校正',tone:'warn',active:false};
  return {key:'ready',label:'已就绪',tone:'ready',active:false};
 }
 function statsStripHtml(){
  if(!data)return '<span class="lw-v2-stat-muted">正在读取资料目录…</span>';
  const s=data.summary||{},caps=data.capabilities||{};
  const docs=(data.documents||[]).filter(d=>!d.archived);
  const totalSize=docs.reduce((sum,d)=>sum+n(d.size),0);
  const embeddable=docs.filter(d=>n(d.sourceCount)>0),embedded=embeddable.filter(d=>d.vectorReady);
  const reviewCount=docs.filter(d=>docStatusInfo(d).key==='review').length;
  const procCount=n(s.processing)||docs.filter(d=>docStatusInfo(d).active).length;
  const items=[
   `<span><strong>${docs.length}</strong> 份文档</span>`,
   `<span><strong>${n(s.sources)}</strong> 切片</span>`,
   `<span>${totalSize?e(fmtSize(totalSize)):'0 B'}</span>`,
   caps.embedding?`<span>索引 <strong>${embedded.length} / ${embeddable.length}</strong> 就绪</span>`:`<span>向量未配置</span>`
  ];
  let badges='';
  if(procCount>0)badges+=`<span class="lw-v2-pill is-processing">${procCount} 份处理中</span>`;
  if(reviewCount>0)badges+=`<span class="lw-v2-pill is-warn">${reviewCount} 份待校正</span>`;
  return items.join('<span class="lw-v2-dot" aria-hidden="true">·</span>')+badges;
 }
 function paintPanels(){
  const strip=$('#lwStatsStrip');if(strip)strip.innerHTML=statsStripHtml();
  const sync=syncState();
  const wrap=$('#lwSync');if(wrap)wrap.dataset.tone=sync.tone;
  const text=$('#lwSyncText');if(text)text.textContent=sync.text;
  const at=$('#lwSyncAt');if(at)at.textContent=syncedAt?'更新于 '+syncedAt:'';
  const overview=$('#lwOverviewStats');if(overview)overview.innerHTML=overviewStats();
  const scale=$('#lwScaleBody');if(scale)scale.innerHTML=scaleBody();
 }
 async function api(path,value,options={}){
  if(!token)token=window.XueyaPlatform?.token||'';
  if(!token){const r=await fetch('/api/platform/bootstrap');if(!r.ok)throw Error('请启动本地服务并登录后使用知识库');token=(await r.json()).token;}
  let response;
  try{response=await fetch('/api/platform/'+path,{method:value!==undefined?'POST':'GET',headers:{'X-Xueya-Token':token,...(value!==undefined&&!(value instanceof File)?{'Content-Type':'application/json'}:{}),...options.headers},body:value===undefined?undefined:value instanceof File?value:JSON.stringify(value)});}
  catch(networkFailure){const failure=Error('无法连接本机服务，请确认服务已启动并刷新页面。');failure.code='NETWORK';throw failure;}
  const result=await response.json().catch(()=>null);
  if(!response.ok||!result?.ok){const failure=Error(errors[result?.error]||result?.error||'操作未完成');failure.code=result?.error||'';throw failure;}
  if(value!==undefined&&!/^knowledge\/search(?:\?|$)/.test(path)){invalidateKnowledgeCache();window.dispatchEvent(new Event('xueya:materials-changed'));}
  return result;
 }
 let countCourse='',countAt=0,countLoading=false,basesRequest=null;
 function readBases(force=false){
  if(!force&&basesCache&&Date.now()-basesAt<CATALOG_TTL)return Promise.resolve(basesCache);
  if(basesPending.value)return basesPending.value;
  const generation=cacheGeneration;
  basesPending.value=api('knowledge/bases').then(result=>{if(generation===cacheGeneration){basesCache=result;basesAt=Date.now();}return result;}).finally(()=>{if(generation===cacheGeneration)basesPending.value=null;});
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
    for(const doc of result.documents||[])knownVersions.set(doc.id,String(doc.contentRevision??doc.version??''));
   }
   return result;
  }).finally(()=>{if(catalogPending.get(id)===pending)catalogPending.delete(id);});
  catalogPending.set(id,pending);return pending;
 }
 function readVersion(id){const doc=(data?.documents||[]).find(item=>item.id===id);return String(doc?doc.contentRevision??doc.version??'':(knownVersions.get(id)||''));}
 function rememberRead(key,value){readMemo.delete(key);readMemo.set(key,value);while(readMemo.size>READ_MEMO_MAX)readMemo.delete(readMemo.keys().next().value);}
 async function cachedRead(action,id){
  const key=action+':'+state.courseId+':'+id+':'+readVersion(id);
  if(readMemo.has(key)){const hit=readMemo.get(key);readMemo.delete(key);readMemo.set(key,hit);return hit;}
  if(readInflight.has(key))return readInflight.get(key);
  const browser=window.XueyaWorkspaceStorage;
  if(browser&&typeof browser.getCache==='function'){try{const saved=await browser.getCache('read:'+key);if(saved&&saved.value&&typeof saved.value==='object'){rememberRead(key,saved.value);return saved.value;}}catch{}}
  const pending=(async()=>{
   const path=action==='read'?'library/read?'+new URLSearchParams({documentId:id,courseId:state.courseId}):'rag/read?'+new URLSearchParams({sourceId:id,courseId:state.courseId});
   return await api(path);
  })();
  readInflight.set(key,pending);
  try{const value=await pending;rememberRead(key,value);if(browser&&typeof browser.setCache==='function')try{await browser.setCache('read:'+key,value);void browser.pruneCache?.('read:',8)?.catch?.(()=>{});}catch{}return value;}finally{readInflight.delete(key);}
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
 function schedule(){clearTimeout(timer);if((data?.summary.processing||data?.practiceGenerations?.some(g=>['waiting_parse','generating'].includes(g.status))||['preparing','running'].includes(data?.demoImport?.status))&&state.view==='knowledge')timer=setTimeout(()=>void load(false,{force:true}),1500);}
 function generationRows(){
  const target=$('#kbPracticeGeneration');if(!target)return;
  const list=data?.practiceGenerations||[];
  const labelsFor={waiting_parse:'等待解析后自动出题',generating:'正在生成题库',succeeded:'Hot 100 和基础 100 已就绪',model_unavailable:'请先配置模型，再到练习页继续生成',insufficient_material:'资料内容不足，无法可靠生成200道不同题',unknown:'调用结果待核对，可到练习页查看并继续',failed:'出题未完成，可到练习页继续',cancelled:'出题已停止',stale:'原文已更新，旧题库已停用'};
  target.innerHTML=list.length?`<h3 class="lw-subtitle">自动出题状态</h3>`+list.map(g=>`<p><strong>${e(g.name)}</strong> · ${e(labelsFor[g.status]||g.status)} · ${Number(g.completed)||0}/200 <a class="text-link" href="#space/practice">查看练习 →</a></p>`).join(''):'';
 }
 function chapterOptions(){
  const chapters=[...new Set((data?.documents||[]).filter(d=>!d.archived).map(d=>d.chapter).filter(Boolean))];
  return '<option value="">章节：全部</option>'+chapters.map(name=>`<option value="${e(name)}" ${name===chapter?'selected':''}>${e(name)}</option>`).join('');
 }
 function kindOptions(){
  const present=[...new Set((data?.documents||[]).filter(d=>!d.archived).map(d=>String(d.kind||'').toLowerCase()).filter(k=>KINDS[k]))];
  const ordered=present.length?present:Object.keys(KINDS);
  return '<option value="">格式：全部</option>'+ordered.map(k=>`<option value="${e(k)}" ${k===kindFilter?'selected':''}>${e(KINDS[k])}</option>`).join('');
 }
 function statusOptions(){
  const opts=[['ready','已就绪'],['review','待校正'],['processing','处理中'],['unparsed','待解析'],['error','需处理']];
  return '<option value="">状态：全部</option>'+opts.map(([k,l])=>`<option value="${k}" ${k===statusFilter?'selected':''}>${l}</option>`).join('');
 }
 function sortOptions(){
  const opts=[['name','排序：文件名'],['size','排序：体积'],['sources','排序：切片数'],['status','排序：状态']];
  return opts.map(([k,l])=>`<option value="${k}" ${k===sortBy?'selected':''}>${l}</option>`).join('');
 }
 function baseSelectHtml(){
  const curName=(bases.find(b=>b.id===course)||store.courses.find(c=>c.id===course))?.name||'';
  if(bases.length>1){
   return `<select id="kbBase" class="lw-v2-base-select" aria-label="切换资料库">${bases.map(b=>`<option value="${e(b.id)}" ${b.id===course?'selected':''}>${e(b.name)}</option>`).join('')}</select>`;
  }
  return curName?`<span class="lw-v2-course-chip">${e(curName)}</span>`:'';
 }
 async function load(full=true,options={}){
  const force=options.force===true;
  if(loading){const prior=pendingReload;pendingReload={full:(full&&(!prior||!prior.full)),force:force||Boolean(prior?.force)};return;}
  loading=true;const g=epoch,id=course;
  try{
   if(full){bases=(await readBases(force)).bases;if(!valid(g))return;const local=store.courses.find(c=>c.id===id);if(!bases.some(c=>c.id===id)&&local){await api('courses',{id,name:local.name});bases=(await readBases(true)).bases;}for(const base of bases)store.adoptCourse(base);}
   const next=await readCatalog(id,force);if(!valid(g))return;
   if(data&&JSON.stringify(data.documents.map(d=>[d.id,d.version,d.archived]))!==JSON.stringify(next.documents.map(d=>[d.id,d.version,d.archived])))results=null;
   data=next;const nextCount=n(next.summary?.documents),changed=state.documentCount!==nextCount;state.documentCount=nextCount;countCourse=id;countAt=Date.now();syncedAt=fmtTime(new Date());loadError='';if(changed)store.persist();
   if($('#documentCount'))$('#documentCount').textContent=state.documentCount;
   if(!full&&$('#kbDocuments')){
    rows();showResults();generationRows();paintPanels();
    if($('#kbNotice'))$('#kbNotice').innerHTML=e(notice)+demoNotice();
    const select=$('#kbChapter');if(select){select.innerHTML=chapterOptions();select.value=chapter;}
   }else draw();schedule();
  }catch(error){loadError=error.message;if(valid(g)){notice=error.message;draw();}}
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
   if(d.archived)return false;
   if(chapter&&d.chapter!==chapter)return false;
   if(kindFilter&&String(d.kind||'').toLowerCase()!==kindFilter)return false;
   if(statusFilter){
    const info=docStatusInfo(d);
    if(statusFilter==='error'){if(info.tone!=='error')return false;}
    else if(info.key!==statusFilter)return false;
   }
   if(q){
    const hay=(String(d.name||'')+' '+String(d.chapter||'')).toLowerCase();
    if(!hay.includes(q))return false;
   }
   return true;
  });
  const rank={review:0,error:1,processing:2,unparsed:3,ready:4};
  docs.sort((a,b)=>{
   if(sortBy==='size')return n(b.size)-n(a.size);
   if(sortBy==='sources')return n(b.sourceCount)-n(a.sourceCount);
   if(sortBy==='status')return (rank[docStatusInfo(a).key]??9)-(rank[docStatusInfo(b).key]??9)||String(a.name||'').localeCompare(String(b.name||''),'zh-CN');
   return String(a.name||'').localeCompare(String(b.name||''),'zh-CN');
  });
  return docs;
 }
 function closeRowMenu(){if(rowMenu){rowMenu.remove();rowMenu=null;}rowMenuDocId='';}
 function openRowMenu(docId,anchor){
  const wasSame=rowMenuDocId===docId;closeRowMenu();if(wasSame)return;
  const d=(data?.documents||[]).find(item=>item.id===docId);if(!d)return;
  const task=d.task,active=task&&!['succeeded','failed','cancelled','unknown'].includes(task.status);
  const canChat=Boolean(d.sourceCount&&d.reviewReady!==false);
  const canReview=Boolean(d.sourceCount);
  const canIndex=Boolean(data?.capabilities?.embedding&&d.reviewReady!==false);
  const menu=document.createElement('div');
  menu.className='lw-v2-menu';
  menu.setAttribute('role','menu');
  menu.innerHTML=`
   <button type="button" role="menuitem" data-kb="read" data-id="${e(d.id)}">查看原文</button>
   <button type="button" role="menuitem" data-kb="chat" data-id="${e(d.id)}" ${canChat?'':'disabled'}>用于问答</button>
   <button type="button" role="menuitem" data-kb="review" data-id="${e(d.id)}" ${canReview?'':'disabled'}>校正与确认</button>
   <hr>
   ${!active&&task&&['failed','cancelled'].includes(task.status)&&['rag-parse','rag-visual-apply'].includes(task.type)?`<button type="button" role="menuitem" data-kb="retry" data-id="${e(task.id)}">重试本地处理</button>`:''}
   ${!active&&d.kind==='pptx'?`<button type="button" role="menuitem" data-kb="visual-review" data-id="${e(d.id)}">图片文字补录</button>`:''}
   ${!active?`<button type="button" role="menuitem" data-kb="parse" data-id="${e(d.id)}">重新解析</button>`:''}
   ${!active?`<button type="button" role="menuitem" data-kb="index" data-id="${e(d.id)}" ${canIndex?'':'disabled'}>建立向量索引</button>`:''}
   ${!active&&data?.capabilities?.ocr&&d.kind==='pdf'&&d.review?.pendingPages?.length?`<button type="button" role="menuitem" data-kb="ocr-select" data-id="${e(d.id)}">选择识别页（最多20页）</button>`:''}
   ${!active&&d.kind==='pdf'&&data?.documents?.some(old=>old.kind==='pptx'&&!old.archived)?`<button type="button" role="menuitem" data-kb="replace-ppt" data-id="${e(d.id)}" ${d.sourceCount&&!d.review?.pendingPages?.length?'':'disabled'}>用此PDF替换旧PPT</button>`:''}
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
 function docRow(d){
  const info=docStatusInfo(d);
  const checked=selectedIds.has(d.id);
  const kind=String(d.kind||'').toLowerCase();
  const sizePart=fmtSize(d.size);
  const chunkPart=n(d.sourceCount)+' 片';
  const subHint=d.task?.error?`<small class="lw-v2-subwarn">代码：${e(d.task.error)}</small>`:d.ocrPreparation?`<small class="lw-v2-subwarn">待 OCR</small>`:'';
  const primaryAction=info.active
   ?`<button type="button" class="lw-v2-row-btn" data-kb="cancel" data-id="${e(d.task.id)}">取消</button>`
   :(info.key==='review'&&n(d.sourceCount)>0
     ?`<button type="button" class="lw-v2-row-btn is-review" data-kb="review" data-id="${e(d.id)}">校正</button>`
     :`<button type="button" class="lw-v2-row-btn" data-kb="chat" data-id="${e(d.id)}" ${d.sourceCount&&d.reviewReady!==false?'':'disabled'}>问答</button>`);
  return `<div class="lw-v2-row${checked?' is-selected':''}" role="row" data-document-id="${e(d.id)}">
   <label class="lw-v2-check" role="cell" aria-label="选择 ${e(d.name)}"><input type="checkbox" data-kb-check="${e(d.id)}" ${checked?'checked':''}></label>
   <div class="lw-v2-col-name" role="cell">
    <span class="lw-kind" data-kind="${e(kind)}">${e(kindLabel(d.kind))}</span>
    <button type="button" class="lw-v2-filename" data-kb="read" data-id="${e(d.id)}" title="${e(d.name)}">${e(d.name)}</button>
    ${d.isPlatform?'<span class="lw-v2-mini-tag">公开</span>':''}
    ${subHint}
   </div>
   <div class="lw-v2-col-chapter" role="cell" title="${e(d.chapter||'—')}">${e(d.chapter||'—')}</div>
   <div class="lw-v2-col-size" role="cell">${e(sizePart)} <span class="lw-v2-dot" aria-hidden="true">·</span> ${e(chunkPart)}</div>
   <div class="lw-v2-col-status" role="cell">
    <span class="lw-v2-status is-${info.tone}"><i aria-hidden="true"></i>${e(info.label)}</span>
    ${info.active?`<progress max="100" value="${n(d.task?.progress?.percent)}" aria-label="${e(d.name)}处理进度"></progress>`:''}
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
  const validReady=[...selectedIds].filter(id=>{const d=(data?.documents||[]).find(x=>x.id===id);return d&&!d.archived&&d.sourceCount&&d.reviewReady!==false;});
  return `<div class="lw-v2-batch" role="region" aria-label="批量操作">
   <span class="lw-v2-batch-count">已选 <strong>${count}</strong> 份</span>
   <button type="button" class="lw-v2-batch-btn" data-kb="batch-chat" ${validReady.length?'':'disabled'}>用于问答</button>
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
  const liveIds=new Set((data.documents||[]).filter(d=>!d.archived).map(d=>d.id));
  for(const id of [...selectedIds])if(!liveIds.has(id))selectedIds.delete(id);
  const docs=filteredDocs();
  target.innerHTML=docs.map(docRow).join('')||'<div class="lw-v2-empty"><strong>没有匹配的资料</strong><span>调整筛选条件，或点击右上角“+ 资料上传”添加课程资料。</span></div>';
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
 function dialog(title,content){if(!reader){reader=document.createElement('dialog');reader.className='source-dialog kb-dialog';reader.id='kbDialog';document.body.append(reader);}reader.setAttribute('aria-label',title);reader.innerHTML=`<div class="dialog-head"><strong>${e(title)}</strong>${button('关闭','close')}</div><div class="c-dialog-body">${content}</div>`;if(!reader.open)reader.showModal();}
 async function select(id){if(busy||state.pending||state.working){toast('请先等待当前操作完成');return;}const c=bases.find(b=>b.id===id)||store.courses.find(c=>c.id===id);if(!c||!store.adoptCourse(c)||!store.switchCourse(id))return;render();}
 function rememberFocus(el){const key=el?.dataset?.kb||'';focusTarget=key?`[data-kb="${key}"]`+(el.dataset.id?`[data-id="${el.dataset.id}"]`:''):'';}
 function refocus(){if(!focusTarget)return;const target=document.querySelector(focusTarget);focusTarget='';if(target&&target.offsetParent!==null)target.focus({preventScroll:true});}
 async function action(action,id,el){const g=epoch,idCourse=course;let ownsBusy=false;
  try{
   if(action==='close'){reader.close();return;}
   if(action==='row-menu'){openRowMenu(id,el);return;}
   if(action==='open-search'){
    const caps=data?.capabilities||{};
    const modeOpts=MODES.map(([v,l])=>`<option value="${v}" ${v===searchMode?'selected':''} ${v!=='lexical'&&!(v==='rerank'?caps.embedding&&caps.rerank:caps.embedding)?'disabled':''}>${e(l)}</option>`).join('');
    dialog('召回测试',`<form id="kbSearch" class="lw-v2-search-form"><div class="lw-v2-search-row"><input id="kbQuery" name="query" required maxlength="500" value="${e(query)}" placeholder="输入问题测试资料片段召回…"><select id="kbMode" name="mode" aria-label="检索方式">${modeOpts}</select><button class="button button-blue button-small" type="submit">执行检索</button></div><label class="kb-api-confirm" ${searchMode==='lexical'?'hidden':''}><input type="checkbox" name="confirmedExternal" ${externalConfirmed?'checked':''}>确认将问题发送给外部向量或重排服务</label></form><div id="kbResults" class="lw-v2-results"></div>`);
    showResults();return;
   }
   if(action==='batch-clear'){selectedIds.clear();rows();return;}
   if(action==='batch-chat'){
    const readyIds=[...selectedIds].filter(docId=>{const d=(data?.documents||[]).find(x=>x.id===docId);return d&&!d.archived&&d.sourceCount&&d.reviewReady!==false;});
    if(!readyIds.length)throw Error('所选资料暂无可用于问答的已就绪文档');
    const current=await api('documents?'+new URLSearchParams({courseId:idCourse}));if(!valid(g))return;
    state.documents=[...state.documents.filter(d=>!d.remote),...current.documents];
    state.selectedDocuments=readyIds;store.persist();
    try{localStorage.setItem((window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+course+':scope:'+state.sessionId),JSON.stringify(readyIds));}catch{}
    location.hash='space/ask';window.dispatchEvent(new Event('xueya:scope-change'));return;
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
   if(action==='create'){dialog('新建知识库','<form id="kbCreate"><label class="form-field">知识库名称<input name="name" maxlength="60" required placeholder="例如：数据结构与算法"></label><label class="form-field">说明<textarea name="description" maxlength="4000" rows="3"></textarea></label><p>创建独立课程范围，已有资料与私人记录会保留。</p><button class="button button-blue button-small">确认创建</button></form>');return;}
   if(busy)throw Error('请等待当前操作完成');
   if(action==='delete'){
    const d=data.documents.find(d=>d.id===id);if(!d)throw Error('资料已更新，请刷新后再操作');
    dialog('删除资料',`<p>是否确认删除该资料？对应的向量索引将一同删除。</p><p><strong>${e(d.name)}</strong></p><form id="kbDeleteConfirm"><input type="hidden" name="documentId" value="${e(id)}"><input type="hidden" name="version" value="${n(d.version)}"><div class="kb-delete-actions">${button('取消','close')}<button type="submit" class="kb-delete-button">确认删除</button></div></form>`);return;
   }
   if(action==='index'){
    const r=await api('knowledge/index-plan?'+new URLSearchParams({courseId:idCourse,documentId:id}));if(!valid(g))return;
    const p=r.plan;
    dialog('建立向量索引',`<p>将使用已配置的向量化服务：<strong>${e(p.model)}</strong>。</p><p>当前 ${n(p.sourceCount)} 个片段，可复用 ${n(p.cachedVectors)} 条已有向量，${n(p.missingVectors)} 条需要计算。</p><p>${p.requiresExternal?'缺失片段会发送给上述服务，可能产生费用。':'已有向量全部匹配，预计直接复用缓存，无需重新计算文档向量。'}</p><form id="kbIndexConfirm"><input type="hidden" name="documentId" value="${e(id)}"><input type="hidden" name="version" value="${n(p.version)}"><label><input type="checkbox" name="confirmedExternal" required>确认建立索引；如有缺失片段，允许使用上述已配置 API</label><button class="button button-blue" type="submit">确认建立索引</button></form>`);return;
   }
   if(action==='demo-retry'){busy=true;ownsBusy=true;await api('knowledge/demo-retry',{courseId:idCourse,confirmed:true});if(valid(g)){notice='正在重新准备演示资料。';await load(false);}return;}
   if(action==='visual-review'){
    const response=await api('knowledge/visual-pack?'+new URLSearchParams({courseId:idCourse,documentId:id}));if(!valid(g))return;visualPack=response.pack;visualPreview=null;
    dialog('图片文字补录与空白核对',`<p>普通正文和历史补录保留。可追加已有正文页的图片内容；背景、装饰、无法辨认的图片只记核查状态，不作为知识证据。本工具导入已完成的视觉核查，不调用 OCR 或聊天模型 API。</p><p>待核对页：${visualPack.pages.filter(p=>p.needsOcr).map(p=>p.page).join('、')||'无'}。含图页面不等于已被完整理解。</p><form id="kbVisualForm"><label class="form-field">选择识图结果 JSON<input id="kbVisualFile" type="file" accept=".json,application/json"></label><label class="form-field">或粘贴转写内容<textarea name="reviewJson" rows="9" required placeholder="通过导出工具生成草稿，完成图片核对后导入"></textarea></label><small>保留 documentId/version/fileHash/page/imageHashes；reviewer 为 assistant-in-session 或 human。blank 仅用于无图片的空白页；supplement 用 imageReviews 逐图追加，已核查图片不可重复补入。</small><button class="button button-blue button-small">预览补录</button></form>`);return;
   }
   if(action==='visual-apply'){
    if(!visualPreview)throw Error('请重新预览');busy=true;ownsBusy=true;
    await api('knowledge/visual-apply',{courseId:idCourse,previewId:visualPreview.previewId,confirmed:true});if(!valid(g))return;visualPreview=null;reader.close();notice='图片转写已提交；原资料和历史版本保留，任务完成后自动更新片段。';await load(false);return;
   }
   if(action==='replace-ppt'){
    const oldDocumentIds=data.documents.filter(d=>d.kind==='pptx'&&!d.archived).map(d=>d.id);
    const response=await api('knowledge/replacement-preview',{courseId:idCourse,targetDocumentId:id,oldDocumentIds});if(!valid(g))return;replacementPreview=response.preview;
    dialog('确认更换课程资料',`<p>新资料：${e(replacementPreview.target.name)}。将从当前检索移除以下 ${replacementPreview.previous.length} 份 PPT，原件与历史保留供恢复，其他学习记录保留。</p><ul>${replacementPreview.previous.map(d=>`<li>${e(d.name)}</li>`).join('')}</ul>${button('确认使用PDF并移除旧PPT','replace-apply')}`);return;
   }
   if(action==='replace-apply'){
    if(!replacementPreview)throw Error('请重新预览');busy=true;ownsBusy=true;
    await api('knowledge/replacement-apply',{courseId:idCourse,previewId:replacementPreview.previewId,confirmed:true});if(!valid(g))return;replacementPreview=null;reader.close();notice='已更换为PDF资料，旧PPT已退出当前检索，历史保留。';results=null;await load(false);return;
   }
   if(action==='review'){
    const r=await api('rag/export?'+new URLSearchParams({courseId:idCourse,documentId:id}));if(!valid(g))return;
    reviewDoc=r.document;reviewArtifact=r.artifact;
    dialog('校正与确认 · '+reviewDoc.name,`<p>请对照原件检查定义、条件、公式和代码。每次保存产生新修订，向量索引失效；确认只覆盖当前已提取文字，未识别页仍需继续处理。</p>${button('下载原件对照','original',id)}<form id="kbCorrection"><label class="form-field">选择正文块<select name="blockId" id="kbReviewBlock">${reviewArtifact.blocks.map(b=>`<option value="${e(b.id)}">${b.page?'第 '+b.page+' 页':'正文'} · ${e(b.type)} · ${e(b.text.slice(0,45))}</option>`).join('')}</select></label><label class="form-field">校正内容<textarea name="replacement" id="kbReviewText" rows="12" maxlength="100000" required></textarea></label><label class="form-field">修订原因<input name="reason" maxlength="1000" required value="对照原件校正"></label><button class="button button-blue">保存校正</button></form><form id="kbReviewConfirm"><label><input type="checkbox" required>我已核对当前提取文字及关键条件，确认此修订可用于检索</label><button class="button button-blue">确认当前修订</button></form>`);
    if($('#kbReviewText'))$('#kbReviewText').value=reviewArtifact.blocks[0]?.text||'';return;
   }
   if(action==='ocr-select'){
    const d=data.documents.find(d=>d.id===id);reviewDoc=d;
    dialog('选择本批 OCR 页面',`<p>仅处理所选原书页码，每批最多20页。MinerU按原页建立任务，已完成结果可复用。未知任务需先核对用量，再主动继续。</p><form id="kbOcrBatch"><label class="form-field">页码（例如 2,4-8）<input name="pages" required value="${e(d.review.pendingPages.slice(0,15).join(','))}"></label><label><input name="confirmedExternal" type="checkbox" required>确认这些页面将发送给 ${e(data.capabilities.ocrModel||'外部OCR服务')}，可能产生费用</label><button class="button button-blue">提交本批</button></form>`);return;
   }
   if(action==='chat'){const doc=data.documents.find(d=>d.id===id);if(!doc?.sourceCount||doc.reviewReady===false)throw Error('请等待解析完成后再使用');const current=await api('documents?'+new URLSearchParams({courseId:idCourse}));if(!valid(g))return;state.documents=[...state.documents.filter(d=>!d.remote),...current.documents];state.selectedDocuments=[id];store.persist();try{localStorage.setItem((window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+course+':scope:'+state.sessionId),JSON.stringify([id]));}catch{}location.hash='space/ask';window.dispatchEvent(new Event('xueya:scope-change'));return;}
   if(action==='read'||action==='source'){
    const r=await cachedRead(action,id);if(!valid(g))return;
    const doc=r.document,blocks=action==='read'?r.artifact?.blocks||[]:[r.parent];dialog(doc?.name||r.source?.title||'原文依据',`<p>正文来自原课件；图示请下载原件核对。</p>${button('下载原件','original',doc?.id||r.source.documentId)}${blocks.map(b=>`<article class="kb-original"><small>${b.page?'实际第 '+b.page+' 页':'字符 '+b.start+'–'+b.end}</small><p>${e(b.text)}</p></article>`).join('')||'<p>暂无可阅读正文，解析可能尚未完成。</p>'}`);return;
   }
   if(action==='original'){const response=await fetch('/api/platform/rag/original?'+new URLSearchParams({courseId:idCourse,documentId:id}),{headers:{'X-Xueya-Token':token}});if(!response.ok)throw Error('原件暂不可用');const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download=data.documents.find(d=>d.id===id)?.name||'原件';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);return;}
   let value={courseId:idCourse};busy=true;ownsBusy=true;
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
    <form id="kbUploadForm"><p id="kbUploadIntro">选择文件并核对，点击“开始上传”后加入个人资料库。</p>
     <label class="kbu-picker"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M4 16v4h16v-4"/></svg><strong>选择文件</strong><span>支持多选，选择后可先核对文件</span><input id="kbFiles" type="file" multiple autofocus accept=".pdf,.pptx,.docx,.txt,.md" aria-label="选择要上传的学习资料" aria-describedby="kbUploadLimits"></label>
     <p id="kbUploadLimits" class="kbu-hint">PDF ≤ 64 MB · PPTX / DOCX ≤ 10 MB · TXT / Markdown ≤ 1 MB</p>
     <div id="kbUploadSelection" class="kbu-selection" aria-live="polite"></div>
     <label class="kbu-field">所属章节 <span>选填</span><input id="kbUploadChapter" maxlength="200" placeholder="留空时，使用文件名作为章节（不含扩展名）"></label>
     <p class="kbu-hint">上传后先解析，校正并确认后可用于问答。文字识别与向量索引需另行操作。</p>
     <div id="kbUploadProgress" aria-live="polite"></div><p id="kbUploadMessage" role="status" aria-live="polite"></p>
     <footer class="kbu-footer"><button type="button" class="button button-outline" data-kb="upload-close" id="kbUploadCancel">取消</button><button type="submit" class="button button-blue" id="kbUploadStart" disabled>开始上传</button></footer></form>`;
   document.body.append(uploadDialog);
   uploadDialog.addEventListener('close',()=>$('#kbUploadToggle')?.focus({preventScroll:true}));
  }
  $('#kbUploadChapter').value=uploadChapter;renderUploadSelection();renderUploadProgress();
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
 function renderUploadSelection(){
  if(!uploadDialog)return;
  $('#kbUploadSelection').innerHTML=pendingFiles.length?`<strong>已选择 ${pendingFiles.length} 个文件</strong><ul>${pendingFiles.map((f,i)=>`<li><div><span>${e(f.name)}</span><small>${e(fmtSize(f.size))}</small></div><button type="button" data-kb="upload-remove" data-id="${i}" aria-label="移除 ${e(f.name)}" ${busy?'disabled':''}>移除</button></li>`).join('')}</ul>`:'';
  $('#kbFiles').disabled=busy;$('#kbUploadChapter').disabled=busy;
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
  if(busy||!files?.length)return;const g=epoch,id=course,ch=$('#kbUploadChapter')?.value??uploadChapter;uploadChapter=ch;busy=true;
  uploadState={done:0,total:files.length,current:''};notice='正在上传资料…';uploadMessage='';uploadError=false;draw();renderUploadSelection();renderUploadProgress();
  try{
   for(const file of files){
    if(!valid(g))break;
    if(file.name.startsWith('~$')){uploadState.done++;renderUploadProgress();continue;}
    const key='kb-file-'+Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('')+'-'+Array.from(new TextEncoder().encode(file.name+'|'+ch)).reduce((h,b)=>(h*31+b)>>>0,0);
    if(file.size>(/\.pdf$/i.test(file.name)?67108864:10485760)||/\.(txt|md)$/i.test(file.name)&&file.size>1048576)throw Error(file.name+' 超过文件大小限制');
    uploadState.current=file.name;notice='正在上传 '+(uploadState.done+1)+' / '+uploadState.total+'：'+file.name;renderUploadProgress();
    await api('knowledge/upload?'+new URLSearchParams({courseId:id,name:file.name,chapter:ch,review:'1'}),file,{headers:{'Idempotency-Key':key}});
    uploadState.done++;
   }
   notice='上传完成。解析后，请在个人资料列表中校正并确认资料。';
   if(valid(g)){pendingFiles=[];uploadMessage='已上传 '+files.length+' 个文件。可关闭窗口，在个人资料列表中查看解析状态。';}
  }catch(error){if(valid(g)){pendingFiles=files.slice(uploadState.done);uploadError=true;uploadMessage='上传未完成：'+error.message+'。已接收的文件保留，剩余文件可重试。';notice=uploadMessage;}}
  finally{uploadState=null;busy=false;if(valid(g)){renderUploadSelection();draw();await load(false);}}
 }
 document.addEventListener('click',event=>{
  const b=event.target.closest('[data-kb]');
  if(b){event.preventDefault();if(b.dataset.kb!=='row-menu')closeRowMenu();rememberFocus(b);void action(b.dataset.kb,b.dataset.id,b);}
  else if(rowMenu&&!event.target.closest('.lw-v2-menu'))closeRowMenu();
 });
 document.addEventListener('keydown',event=>{if(event.key==='Escape'&&rowMenu)closeRowMenu();});
 document.addEventListener('change',event=>{
  const t=event.target;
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
  if(t.id==='kbBase')void select(t.value);
  if(t.id==='kbChapter'){chapter=t.value;results=null;rows();showResults();}
  if(t.id==='kbKind'){kindFilter=t.value;rows();}
  if(t.id==='kbStatus'){statusFilter=t.value;rows();}
  if(t.id==='kbSort'){sortBy=t.value;rows();}
  if(t.id==='kbPaidConfirm')paidConfirmed=t.checked;
  if(t.name==='confirmedExternal'&&t.closest('#kbSearch'))externalConfirmed=t.checked;
  if(t.id==='kbMode'){searchMode=t.value;const label=$('.kb-api-confirm');if(label){label.hidden=t.value==='lexical';const input=label.querySelector('input');if(input)input.required=t.value!=='lexical';}}
 });
 document.addEventListener('change',event=>{if(event.target.id==='kbReviewBlock'){const b=reviewArtifact?.blocks.find(block=>block.id===event.target.value);if(b)$('#kbReviewText').value=b.text;}});
 document.addEventListener('input',event=>{if(event.target.id==='kbFilter'){filter=event.target.value;rows();}if(event.target.id==='kbUploadChapter')uploadChapter=event.target.value;if(event.target.id==='kbQuery')query=event.target.value;});
 document.addEventListener('submit',async event=>{
  if(event.target.id==='kbUploadForm'){event.preventDefault();if(!busy)void upload([...pendingFiles]);return;}
  const f=event.target;if(!['kbSearch','kbCreate','kbVisualForm','kbCorrection','kbReviewConfirm','kbOcrBatch','kbIndexConfirm','kbDeleteConfirm','kbBatchDeleteConfirm'].includes(f.id))return;event.preventDefault();if(busy)return;const g=epoch,id=course,v=Object.fromEntries(new FormData(f));busy=true;const submit=f.querySelector('button[type=submit]')||f.querySelector('button');submit.disabled=true;
  try{if(f.id==='kbDeleteConfirm'){
    await api('knowledge/remove',{courseId:id,documentId:v.documentId,version:Number(v.version),confirmed:true});if(!valid(g))return;
    selectedIds.delete(v.documentId);state.documents=state.documents.filter(d=>d.id!==v.documentId);removeDocumentFromScopes(v.documentId);store.persist();reader.close();notice='资料及对应的向量索引已删除。';results=null;await load(false);
   }else if(f.id==='kbBatchDeleteConfirm'){
    const docs=[...selectedIds].map(docId=>(data?.documents||[]).find(x=>x.id===docId)).filter(Boolean);
    for(const d of docs){
     await api('knowledge/remove',{courseId:id,documentId:d.id,version:Number(d.version),confirmed:true});
     state.documents=state.documents.filter(x=>x.id!==d.id);removeDocumentFromScopes(d.id);selectedIds.delete(d.id);
    }
    if(!valid(g))return;store.persist();reader.close();notice='已删除选中的 '+docs.length+' 份资料。';results=null;await load(false);
   }else if(f.id==='kbIndexConfirm'){
    await api('knowledge/process',{courseId:id,documentId:v.documentId,version:Number(v.version),action:'index',idempotencyKey:uid(),confirmedExternal:v.confirmedExternal==='on'});if(!valid(g))return;reader.close();notice='已使用当前配置提交索引任务，优先复用已有向量缓存。';await load(false);
   }else if(f.id==='kbCorrection'){
    const r=await api('rag/correct',{courseId:id,documentId:reviewDoc.id,version:reviewDoc.version,blockId:v.blockId,replacement:v.replacement,reason:v.reason});if(!valid(g))return;await load(false);busy=false;await action('review',reviewDoc.id);
   }else if(f.id==='kbReviewConfirm'){
    await api('knowledge/review-confirm',{courseId:id,documentId:reviewDoc.id,version:reviewDoc.version,confirmed:true});if(!valid(g))return;reader.close();notice='当前修订已确认。可建立向量索引，或先使用关键词检索。';await load(false);
   }else if(f.id==='kbOcrBatch'){
    const pages=[];for(const part of v.pages.split(/[,，、\s]+/).filter(Boolean)){const m=part.match(/^(\d+)(?:-(\d+))?$/);if(!m)throw Error('页码格式不正确');const a=Number(m[1]),b=Number(m[2]||m[1]);if(a<1||b<a||b-a>20)throw Error('页码范围不正确');for(let page=a;page<=b;page++)pages.push(page);}
    if(!pages.length||pages.length>20||new Set(pages).size!==pages.length||pages.some(page=>!reviewDoc.review.pendingPages.includes(page)))throw Error('请选择1至20个尚待识别且不重复的页码');
    await api('knowledge/process',{courseId:id,documentId:reviewDoc.id,version:reviewDoc.version,action:'ocr',pages,idempotencyKey:uid(),confirmedExternal:true});if(!valid(g))return;reader.close();notice='已提交所选页面，任务状态将自动刷新。';await load(false);
   }else if(f.id==='kbVisualForm'){
    const input=JSON.parse(v.reviewJson);if(!visualPack||input.documentId!==visualPack.documentId||input.fileHash!==visualPack.fileHash||input.version!==visualPack.version)throw Error('转写文件与当前资料不匹配，请重新导出');const r=await api('knowledge/visual-preview',{...input,courseId:id});if(!valid(g))return;visualPreview=r.preview;
    dialog('确认图片补录预览',`<p>${e(r.preview.warning)}</p><p>资料内容修订：${visualPack.contentRevision} → ${visualPack.contentRevision+1}；来源：${e(r.preview.reviewer)}</p>${r.preview.pages.map(p=>`<article class="kb-original"><strong>第 ${p.page} 页 · ${p.kind==='blank'?'核对为空白页':p.kind==='supplement'?'追加图片补充':'图片文字转写'}</strong><p>${e(p.text||(p.kind==='supplement'?'本页仅记录图片核查状态，不新增正文':'无正文，不补造内容'))}</p>${p.imageReviews?.map(review=>`<small>${e(review.imageHash.slice(0,12))} · ${e(review.kind)}${review.partial?' · 部分内容':''}：${e(review.text)}</small>`).join('')||''}</article>`).join('')}${button('确认采纳并重建片段','visual-apply','',r.preview.expired?'disabled':'')}`);
   }else if(f.id==='kbCreate'){f.dataset.key||=uid();const r=await api('knowledge/create',{...v,idempotencyKey:f.dataset.key});if(!valid(g))return;const fresh=await api('knowledge/bases');bases=fresh.bases;basesCache=fresh;basesAt=Date.now();if(!valid(g))return;reader.close();busy=false;await select(r.base.id);}
   else{results=null;searchError=null;searchErrorCode='';searching=true;lastSearchMode=v.mode||'lexical';searchMode=lastSearchMode;query=v.query;showResults();if(submit)submit.textContent='检索中…';externalConfirmed=false;const confirmBox=$('.kb-api-confirm input');if(confirmBox)confirmBox.checked=false;const r=await api('knowledge/search',{courseId:id,query:v.query,chapter,mode:v.mode,confirmedExternal:v.confirmedExternal==='on'});if(valid(g)){results=r.evidence;searching=false;searchError=null;searchErrorCode='';showResults();}}}
  catch(error){if(g===epoch){if(f.id==='kbSearch'){searching=false;searchError=error;searchErrorCode=error.code||'';showResults();}toast(error.message);}}
  finally{busy=false;submit.disabled=false;if(f.id==='kbSearch')submit.textContent='执行检索';}
 });
 document.addEventListener('change',async event=>{if(event.target.id!=='kbVisualFile')return;const f=event.target.files[0];if(!f)return;try{if(f.size>200000)throw Error('转写文件过大');const text=await f.text();JSON.parse(text);const field=$('#kbVisualForm [name=reviewJson]');if(field)field.value=text;}catch(error){toast('无法读取转写文件：'+error.message);}});
 function draw(){
  const root=$('#knowledgeWorkspace');if(!root)return;
  const s=data?.summary||{documents:0,sources:0,processing:0,needsReview:0},caps=data?.capabilities||{};
  const modeReady=value=>value==='lexical'||(value==='rerank'?!!caps.embedding&&!!caps.rerank:!!caps.embedding);
  if(!MODES.some(mode=>mode[0]===searchMode&&modeReady(mode[0])))searchMode='lexical';
  root.innerHTML=`<div class="lw-page lw-v2-page">
   <header class="lw-v2-head">
    <div class="lw-v2-head-left">
     <div class="lw-v2-title-row">
      <h1>个人资料库</h1>
      ${baseSelectHtml()}
     </div>
     <div id="lwStatsStrip" class="lw-v2-stats">${statsStripHtml()}</div>
    </div>
    <div class="lw-v2-head-actions">
     <button type="button" class="lw-v2-icon-btn" data-kb="refresh" title="刷新状态" aria-label="刷新状态">
      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
     </button>
     <button type="button" class="lw-v2-btn" data-kb="open-search">召回测试</button>
     <button type="button" class="lw-v2-btn" data-kb="create">新建资料库</button>
     <button id="kbUploadToggle" type="button" class="lw-v2-btn is-primary" data-kb="toggle-upload" aria-haspopup="dialog" aria-controls="kbUploadDialog">
      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      <span>资料上传</span>
     </button>
    </div>
   </header>
   <div id="kbNotice" class="lw-notice" role="status" aria-live="polite">${e(notice||(!data?'正在加载知识库…':''))}${demoNotice()}</div>
   <div id="kbPracticeGeneration" class="practice-generation lw-generation" role="status" aria-live="polite"></div>
   <section class="lw-v2-toolbar" aria-label="资料筛选与排序">
    <div class="lw-v2-toolbar-left">
     <div class="lw-v2-search">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      <input id="kbFilter" type="search" value="${e(filter)}" placeholder="搜文件名或章节…" aria-label="搜索资料">
     </div>
     <select id="kbChapter" aria-label="筛选章节">${chapterOptions()}</select>
     <select id="kbKind" aria-label="筛选格式">${kindOptions()}</select>
     <select id="kbStatus" aria-label="筛选状态">${statusOptions()}</select>
    </div>
    <div class="lw-v2-toolbar-right">
     <select id="kbSort" aria-label="排序方式">${sortOptions()}</select>
    </div>
   </section>
   <section class="lw-v2-table-card" ${listOpen?'':'hidden'} aria-label="个人资料列表">
    <div class="lw-v2-thead" role="row">
     <label class="lw-v2-check" role="columnheader" aria-label="全选"><input id="lwSelectAll" type="checkbox"></label>
     <span role="columnheader">名称</span>
     <span role="columnheader">章节</span>
     <span role="columnheader">体积 / 切片</span>
     <span role="columnheader">状态</span>
     <span role="columnheader" class="is-right">操作</span>
    </div>
    <div id="kbDocuments" class="lw-v2-tbody" role="rowgroup"></div>
    <details class="kb-advanced lw-v2-advanced"><summary>高级处理设置</summary><label><input id="kbPaidConfirm" type="checkbox">确认下一次文字识别调用外部 API，可能产生费用</label></details>
   </section>
   <div id="lwBatchHost"></div>
  </div>`;
  const setValue=(selector,value)=>{const field=$(selector);if(field)field.value=value;};
  setValue('#kbMode',searchMode);setValue('#kbUploadChapter',uploadChapter);setValue('#kbFilter',filter);setValue('#kbChapter',chapter);setValue('#kbKind',kindFilter);setValue('#kbStatus',statusFilter);setValue('#kbSort',sortBy);
  const chapterField=$('#kbChapter');if(chapterField&&chapter&&chapterField.value!==chapter){chapter='';chapterField.value='';}
  if($('#kbPaidConfirm'))$('#kbPaidConfirm').checked=paidConfirmed;
  rows();showResults();generationRows();renderUploadProgress();refocus();
 }
 async function prefetch({waitForIdle=async()=>{}}={}){
  const prefetchCourse=state.courseId;
  try{
   await waitForIdle();
   if(prefetchCourse!==state.courseId)return false;
   const cat=await readCatalog(prefetchCourse);
   if(!basesCache)try{await waitForIdle();if(prefetchCourse!==state.courseId)return false;await readBases();}catch{}
   const docs=(cat.documents||[]).filter(doc=>!doc.archived&&n(doc.sourceCount)>0).slice(0,2);
   for(const doc of docs)try{await waitForIdle();if(prefetchCourse!==state.courseId)return false;await cachedRead('read',doc.id);}catch{}
   return true;
  }catch{return false;}
 }
 return {refreshCount,prefetch,readCatalog:(id,force)=>readCatalog(id||state.courseId,force),mount(){clearTimeout(timer);closeRowMenu();epoch++;loading=false;if(course!==state.courseId){course=state.courseId;pendingFiles=[];uploadMessage='';uploadChapter='';data=null;results=null;chapter='';kindFilter='';statusFilter='';sortBy='name';selectedIds.clear();filter='';query='';notice='';syncedAt='';uploadState=null;searchError=null;searching=false;reader?.close();}uploadDialog?.close();if(state.view!=='knowledge')return;listOpen=true;if(location.protocol==='file:'){$('#spaceContent').innerHTML='<div class="panel"><h1>知识库</h1><p>请通过本机服务打开，离线预览不能读取知识库。</p></div>';return;}const root=document.createElement('div');root.id='knowledgeWorkspace';$('#spaceContent').append(root);draw();void load();}};
}};
})();
