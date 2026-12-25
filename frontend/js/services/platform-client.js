/* E's same-origin adapter. Paid/model capabilities remain absent until real implementations exist. */
(() => {
'use strict';
if(location.protocol==='file:')return;
let bootstrap,token='',etag=0,enabled=false,conflict=false,restoring=false,timer,context,chain=Promise.resolve();
let KEY='xueya-copilot-workspace-v3',MARK='xueya-platform-sync-v1',PENDING='xueya-platform-pending-v1';
const LEARNING_CACHE='xueya-learning-session-cache-v2';
const catalogPrefix='/api/learning/space/catalog/';
const learningReads=new Map(),pendingLearningReads=new Map();
const learningRevisions={progress:'',outline:'',node:'',content:'',courses:'',plan:''};
const nodeRevisions=new Map();
const MAX_LEARNING_BYTES=64*1024*1024;
let learningScope='',learningOwner='',learningGeneration=0,learningBytes=0,preloadTask=null;
let learningChannel=null;
const peerReads=new Map();
const ensuredCourses=new Map(),pendingEnsureCourses=new Map();
let foregroundChats=0,foregroundWait=null,resolveForegroundWait=null;

// Background catalog reads use the same server and SQLite connection as chat.
// Stop scheduling new warmup reads while interactive generations are active.
function deferLearningPreload(){
  foregroundChats++;
  if(!foregroundWait)foregroundWait=new Promise(resolve=>{resolveForegroundWait=resolve;});
  let released=false;
  return ()=>{
    if(released)return;
    released=true;
    if(--foregroundChats===0){const resolve=resolveForegroundWait;foregroundWait=null;resolveForegroundWait=null;resolve?.();}
  };
}
async function waitForForegroundChat(){while(foregroundWait)await foregroundWait;}

function learningReadKind(path){
  if(path==='/api/learning/space/courses')return 'courses';
  if(path==='/api/learning/space/plan/active')return 'plan';
  if(path===catalogPrefix+'courses?summary=1')return 'progress';
  if(!path.startsWith(catalogPrefix))return '';
  const endpoint=path.slice(catalogPrefix.length).split('?')[0];
  if(/^(?:mastery|review|past-papers|courses\/[^/]+\/progress|learning-loop\/(?:summary|review|weak-points|mastery)|programming\/problems)$/.test(endpoint))return 'progress';
  if(/^(?:favorites|courses\/[^/]+\/graph)$/.test(endpoint))return 'outline';
  if(/^nodes\/[^/]+$/.test(endpoint))return 'node';
  if(/^(?:courses(?:\/[^/]+(?:\/(?:questions|programming))?)?|sources\/[^/]+|exam-index|exam-frequency|exam\/questions|past-papers\/\d{4}|exams\/ai\/templates)$/.test(endpoint))return 'content';
  return '';
}
function currentLearningOwner(){return String(window.XueyaDataOwner||window.XueyaAccountId||'local');}
function readLearningRevision(kind,path){
  const key=LEARNING_CACHE+':'+learningScope+':'+kind;
  let revision=learningRevisions[kind];
  try{revision=localStorage.getItem(key)||revision;}catch{}
  if(kind!=='node')return revision;
  let nodeRevision=nodeRevisions.get(path)||'';
  try{nodeRevision=localStorage.getItem(key+':'+path)||nodeRevision;}catch{}
  return revision+'\n'+nodeRevision;
}
function clearReadEntries(){
  learningGeneration++;learningReads.clear();pendingLearningReads.clear();learningBytes=0;preloadTask=null;
  for(const kind of Object.keys(learningRevisions))learningRevisions[kind]='';
  nodeRevisions.clear();
}
function closeLearningChannel(){
  learningChannel?.close();learningChannel=null;
  for(const finish of peerReads.values())finish(null);
  peerReads.clear();
}
function clearLearningCache(){ensuredCourses.clear();pendingEnsureCourses.clear();
  clearReadEntries();closeLearningChannel();learningScope='';learningOwner='';
  try{sessionStorage.removeItem(LEARNING_CACHE);sessionStorage.removeItem('xueya-learning-session-cache-v1');}catch{}
}
function openLearningChannel(){
  if(learningChannel||!learningScope||typeof BroadcastChannel!=='function')return;
  learningChannel=new BroadcastChannel('xueya-learning-'+learningScope);
  learningChannel.onmessage=event=>{
    const message=event.data;
    if(!message||learningOwner!==currentLearningOwner())return;
    if(message.type==='read'){
      const entry=learningReads.get(message.path);
      if(entry&&entry.revision===readLearningRevision(entry.kind,message.path))learningChannel?.postMessage({type:'reply',id:message.id,entry});
    }else if(message.type==='reply')peerReads.get(message.id)?.(message.entry);
  };
}
function readFromLearningPeer(path,kind,revision){
  // Books open in a separate tab; ask the authenticated learning workspace for its warm data.
    if(!learningChannel||!location.pathname.endsWith('/book.html'))return Promise.resolve(null);
  return new Promise(resolve=>{
    const id=Date.now()+'-'+Math.random();
    const finish=entry=>{
      clearTimeout(timer);peerReads.delete(id);
      resolve(entry&&entry.kind===kind&&entry.revision===revision?entry:null);
    };
    const timer=setTimeout(()=>finish(null),70);
    peerReads.set(id,finish);learningChannel.postMessage({type:'read',id,path});
  });
}
async function initializeLearningCache(){
  clearReadEntries();closeLearningChannel();learningOwner=currentLearningOwner();learningScope='';
  try{
    const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(learningOwner+'\n'+token));
    learningScope=Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
    openLearningChannel();
    const saved=JSON.parse(sessionStorage.getItem(LEARNING_CACHE)||'null');
    sessionStorage.removeItem(LEARNING_CACHE);
    sessionStorage.removeItem('xueya-learning-session-cache-v1');
    if(performance.getEntriesByType('navigation')[0]?.type==='reload'||saved?.scope!==learningScope)return;
    for(const [path,entry] of saved.entries||[]){
      if(learningReadKind(path)===entry.kind&&entry.revision===readLearningRevision(entry.kind,path))rememberLearningRead(path,entry);
    }
  }catch{}
}
function isFineLearningRead(path){return /^\/api\/learning\/space\/catalog\/(?:nodes|sources)\//.test(path);}
function removeLearningRead(path){
  const old=learningReads.get(path);
  if(old){learningBytes-=old.body.length*2;learningReads.delete(path);}
}
function rememberLearningRead(path,entry){
  removeLearningRead(path);learningReads.set(path,entry);learningBytes+=entry.body.length*2;
  while(learningBytes>MAX_LEARNING_BYTES||learningReads.size>1200){
    const oldestDetail=Array.from(learningReads.keys()).find(isFineLearningRead);
    removeLearningRead(oldestDetail||learningReads.keys().next().value);
  }
}
function saveLearningCache(){
  if(!learningScope||learningOwner!==currentLearningOwner())return;
  try{
    const entries=[];let size=0;
    const reads=Array.from(learningReads).reverse().sort((a,b)=>Number(isFineLearningRead(a[0]))-Number(isFineLearningRead(b[0])));
    for(const [path,entry] of reads){
      if(entry.revision!==readLearningRevision(entry.kind,path))continue;
      const bytes=entry.body.length*2+path.length*2+150;
      if(size+bytes>2500000)continue;
      size+=bytes;entries.unshift([path,entry]);
    }
    sessionStorage.setItem(LEARNING_CACHE,JSON.stringify({scope:learningScope,entries}));
  }catch{}
}
window.addEventListener('pagehide',()=>{saveLearningCache();closeLearningChannel();});
window.addEventListener('pageshow',()=>openLearningChannel());
function invalidateLearningKind(kind){
  learningRevisions[kind]=Date.now()+'-'+Math.random();
  try{if(learningScope)localStorage.setItem(LEARNING_CACHE+':'+learningScope+':'+kind,learningRevisions[kind]);}catch{}
  for(const [path,entry] of learningReads)if(entry.kind===kind)removeLearningRead(path);
}
function invalidateLearningMutation(path,body){
  if(path===catalogPrefix+'favorites'){
    invalidateLearningKind('outline');
    let nodeId;
    try{nodeId=JSON.parse(body).nodeId;}catch{}
    if(nodeId){
      const nodePath=catalogPrefix+'nodes/'+encodeURIComponent(nodeId),revision=Date.now()+'-'+Math.random();
      nodeRevisions.set(nodePath,revision);removeLearningRead(nodePath);
      try{if(learningScope)localStorage.setItem(LEARNING_CACHE+':'+learningScope+':node:'+nodePath,revision);}catch{}
    }else invalidateLearningKind('node');
  }else if(path.startsWith(catalogPrefix+'learning-loop/personal/')){invalidateLearningKind('outline');invalidateLearningKind('node');}
  else if(path.startsWith('/api/learning/space/plan/'))invalidateLearningKind('plan');
  else if(path.startsWith('/api/learning/space/courses/')){invalidateLearningKind('courses');invalidateLearningKind('plan');}
  else if(path.startsWith(catalogPrefix)||path==='/api/learning/space/quiz/fixed-attempt')invalidateLearningKind('progress');
}
window.addEventListener('xueya:materials-changed',()=>{invalidateLearningKind('content');invalidateLearningKind('node');});
window.addEventListener('xueya:practice-changed',()=>{invalidateLearningKind('progress');});
function learningResponse(entry){return new Response(entry.body,{status:200,headers:{'Content-Type':'application/json; charset=utf-8'}});}
async function cachedLearningRead(path,kind,load,force=false){
  const revision=readLearningRevision(kind,path),generation=learningGeneration,owner=learningOwner;
  const saved=learningReads.get(path);
  if(!force&&saved&&saved.revision===revision){rememberLearningRead(path,saved);return learningResponse(saved);}
  const key=revision+'\n'+path;
  let pending=pendingLearningReads.get(key);
  if(!pending){
    pending=readFromLearningPeer(path,kind,revision).then(async remote=>{
      const response=remote?null:await load();
      const body=remote?remote.body:await response.text(),data=JSON.parse(body);
      const entry={body,kind,revision};
      if(data.ok===true&&body.length<1500000&&generation===learningGeneration&&owner===currentLearningOwner()&&revision===readLearningRevision(kind,path))rememberLearningRead(path,entry);
      return entry;
    }).finally(()=>{if(pendingLearningReads.get(key)===pending)pendingLearningReads.delete(key);});
    pendingLearningReads.set(key,pending);
  }
  return learningResponse(await pending);
}

// Start only after the visible route has been mounted. Each level is completed
// before discovering the next, with a small pool of low-priority requests.
function preloadLearningPages(){
  // The shelf already warms every book's graph, progress and mastery. Bulk reads
  // for other modules can block even the new tab's HTML on the local server.
  const onShelf=()=>/^#space\/learn(?:\/|$)/.test(location.hash||'');
  if(!bootstrap||!learningOwner||onShelf())return Promise.resolve();
  if(preloadTask)return preloadTask;
  const generation=learningGeneration,owner=learningOwner;
  const active=()=>generation===learningGeneration&&owner===currentLearningOwner()&&!onShelf();
  const catalog=endpoint=>catalogPrefix+endpoint;
  const coursePath=(id,part)=>catalog('courses/'+encodeURIComponent(id)+'/'+part);
  const pause=()=>new Promise(resolve=>setTimeout(resolve,25));
  const waitForPaint=()=>new Promise(resolve=>{
    setTimeout(()=>{
      if(typeof requestIdleCallback==='function')requestIdleCallback(()=>resolve(),{timeout:1000});
      else resolve();
    },1500);
  });
  async function runPool(items,read){
    const queue=Array.from(new Set(items)),results=new Map();let next=0;
    const workerCount=Math.min(3,queue.length);
    async function worker(){
      while(active()&&next<queue.length){
        await waitForForegroundChat();
        if(!active()||next>=queue.length)return;
        const item=queue[next++];
        try{
          const data=await read(item);
          if(data&&active())results.set(item,data);
        }catch{/* A failed preload can be retried when its page is opened. */}
        await pause();
      }
    }
    if(workerCount)await Promise.all(Array.from({length:workerCount},worker));
    return results;
  }
  async function batch(paths){
    return runPool(paths,async path=>{
      const response=await window.XueyaPlatform.spaceFetch(path,{priority:'low'});
      const data=await response.json();
      return data?.ok?data:null;
    });
  }
  async function readNodeGroup(ids){
    const waiting=[],missing=[];
    for(const id of ids){
      const path=catalog('nodes/'+encodeURIComponent(id)),revision=readLearningRevision('node',path);
      const key=revision+'\n'+path,saved=learningReads.get(path),pending=pendingLearningReads.get(key);
      if(saved?.revision===revision)waiting.push(Promise.resolve(saved));
      else if(pending)waiting.push(pending);
      else missing.push({id,path,key,revision});
    }
    if(missing.length&&active()){
      const query=new URLSearchParams();
      missing.forEach(node=>query.append('id',node.id));
      const grouped=window.XueyaPlatform.spaceFetch(catalog('nodes?'+query),{priority:'low'}).then(response=>response.json()).catch(()=>null);
      let fallback=Promise.resolve();
      for(const node of missing){
        let pending=grouped.then(async result=>{
          let data=result?.results?.[node.id];
          if(!data){
            // Older servers still support single-node reads. Keep that fallback serialized per worker.
            const one=fallback.then(async()=>{
              await waitForForegroundChat();
              if(!active())return null;
              const response=await window.XueyaPlatform.spaceFetch(node.path,{priority:'low',cache:'no-store'});
              return response.json();
            });
            fallback=one.catch(()=>{});data=await one;
          }
          if(!data?.ok)throw Object.assign(new Error(data?.error||'REQUEST_FAILED'),{code:data?.error});
          const body=JSON.stringify(data),entry={body,kind:'node',revision:node.revision};
          if(active()&&node.revision===readLearningRevision('node',node.path)&&body.length<1500000)rememberLearningRead(node.path,entry);
          return entry;
        }).finally(()=>{if(pendingLearningReads.get(node.key)===pending)pendingLearningReads.delete(node.key);});
        pendingLearningReads.set(node.key,pending);waiting.push(pending);
      }
    }
    const entries=await Promise.allSettled(waiting);
    return entries.filter(item=>item.status==='fulfilled').map(item=>JSON.parse(item.value.body)).filter(data=>data?.ok);
  }
  async function nodeLevel(nodes){
    const ids=Array.from(new Set(nodes.map(node=>node.id))),groups=[];
    for(let index=0;index<ids.length;index+=12)groups.push(ids.slice(index,index+12));
    const loaded=await runPool(groups,readNodeGroup);
    return Array.from(loaded.values()).flat();
  }
  preloadTask=(async()=>{
    await waitForPaint();
    if(!active())return;
    // Level 1: module entry data, shared counters and course/annual catalogs.
    const roots=await batch([
      catalog('courses'),catalog('exam-index'),catalog('past-papers'),'/api/learning/space/courses',
      '/api/learning/space/plan/active',
      catalog('mastery'),catalog('review'),catalog('exam/questions?limit=1'),
      catalog('exam-frequency'),catalog('favorites'),catalog('exams/ai/templates'),
      catalog('learning-loop/review?overview=1'),
      catalog('programming/problems?courseId=course-data-structures')
    ]);
    if(!active())return;
    // Priority: common knowledge materials and their first read payloads before the
    // course graph/tree pass.  This is cache-fill only and never blocks paint.
    if(window.XueyaKnowledgeUI&&typeof window.XueyaKnowledgeUI.prefetch==='function'){
      try{await waitForForegroundChat();if(active())await window.XueyaKnowledgeUI.prefetch({waitForIdle:waitForForegroundChat});}catch{}
    }
    const courses=(roots.get(catalog('courses'))?.courses||[]).filter(course=>course.id);
    const years=(roots.get(catalog('past-papers'))?.papers||[]).map(paper=>String(paper.year)).filter(year=>/^\d{4}$/.test(year));
    // Level 2: the structure and progress of every course, then their banks and each annual paper.
    const graphs=await batch(courses.flatMap(course=>[coursePath(course.id,'graph'),coursePath(course.id,'progress')]));
    if(!active())return;
    await batch([
      ...courses.flatMap(course=>[coursePath(course.id,'questions'),coursePath(course.id,'programming')]),
      ...years.flatMap(year=>[catalog('past-papers/'+year),catalog('exam-index?year='+year)])
    ]);
    if(!active())return;
    // Level 3 onwards: chapters, knowledge-point reading content and their sources.
    const nodes=courses.flatMap(course=>graphs.get(coursePath(course.id,'graph'))?.nodes||[]).filter(node=>node.id);
    const levels=Array.from(new Set(nodes.map(node=>Number(node.level)||0))).sort((a,b)=>a-b);
    const sourceIds=new Set();
    for(const level of levels){
      if(!active())return;
      const details=await nodeLevel(nodes.filter(node=>(Number(node.level)||0)===level));
      for(const detail of details)for(const resource of detail.resources||[])if(resource.source_id)sourceIds.add(resource.source_id);
    }
    if(active())await batch(Array.from(sourceIds,id=>catalog('sources/'+encodeURIComponent(id))));
  })().catch(()=>{preloadTask=null;}).finally(()=>{
    if(generation===learningGeneration&&onShelf())preloadTask=null;
  });
  return preloadTask;
}
async function request(path,{method='GET',body,signal,headers={}}={}){
  const response=await fetch('/api/platform'+path,{method,headers:{...(token?{'X-Xueya-Token':token}:{}),...(body!==undefined&&!((body instanceof Blob))?{'Content-Type':'application/json'}:{}),...headers},body:body===undefined?undefined:body instanceof Blob?body:JSON.stringify(body),signal});
  if(path.startsWith('/documents/original')){if(!response.ok)throw new Error('原件下载失败');return{blob:await response.blob()};}
  const data=await response.json();if(!response.ok||!data.ok){const error=new Error(data.error||'本地服务暂不可用');error.code=data.error;throw error;}return data;
}
function workspace(){const value=JSON.parse(context.store.exportData());delete value.exportedAt;return value;}
function mark(){localStorage.setItem(MARK,JSON.stringify({enabled,version:etag}));}
function status(text){const el=document.getElementById('platformStatus');if(el)el.textContent=text;}
function workspaceStorage(){return window.XueyaWorkspaceStorage||localStorage;}
function changed(){if(window.XueyaWorkspaceStorage?.large)return;if(restoring||!enabled||conflict||!context)return;try{workspaceStorage().setItem(PENDING,JSON.stringify(workspace()));}catch{context.toast('本地服务同步队列未保存，请导出备份。');return;}clearTimeout(timer);timer=setTimeout(()=>void flush().catch(()=>{}),400);}
function flush(){clearTimeout(timer);chain=chain.catch(()=>{}).then(async()=>{if(!enabled||conflict)return;const pending=workspaceStorage().getItem(PENDING);if(!pending)return;try{const saved=await request('/workspace',{method:'PUT',body:{workspace:JSON.parse(pending),expectedVersion:etag}});etag=saved.workspace.version;mark();if(workspaceStorage().getItem(PENDING)===pending)workspaceStorage().removeItem(PENDING);status('已保存到本地服务');}catch(error){conflict=error.code==='VERSION_CONFLICT';status(conflict?'发现数据版本冲突，请先备份并选择恢复版本':'尚未同步，浏览器副本仍保留');throw error;}});return chain;}
async function ensureCourse(courseId){const course=context?.store.courses.find(c=>c.id===courseId);if(!course)return;const sig=course.name+'\u0000'+(course.archived?1:0);if(ensuredCourses.get(course.id)===sig)return;const key=course.id+'|'+sig;let pending=pendingEnsureCourses.get(key);if(!pending){pending=request('/courses',{method:'POST',body:{id:course.id,name:course.name,archived:!!course.archived}}).then(()=>{ensuredCourses.set(course.id,sig);}).finally(()=>pendingEnsureCourses.delete(key));pendingEnsureCourses.set(key,pending);}await pending;}
const adapter={
  async uploadDocument({courseId,file,previousDocumentId,generatePractice=false},{signal,onProgress=()=>{}}={}){
    await ensureCourse(courseId);const query=new URLSearchParams({courseId,name:file.name,...(previousDocumentId?{previousDocumentId}:{}),...(generatePractice?{generatePractice:'1'}:{})});
    const result=await request('/documents/upload?'+query,{method:'POST',body:file,signal,headers:{'Idempotency-Key':crypto.randomUUID()}});
    let job=result.job;
    while(!['succeeded','failed','cancelled','unknown'].includes(job.status)){signal?.throwIfAborted();onProgress(job.progress?.label?job.progress:{label:'等待后台解析',percent:5});await new Promise((resolve,reject)=>{const timeout=setTimeout(done,200);function done(){signal?.removeEventListener('abort',abort);resolve();}function abort(){clearTimeout(timeout);reject(signal.reason);}signal?.addEventListener('abort',abort,{once:true});});job=(await request('/jobs/status?id='+job.id,{signal})).job;}
    if(job.status!=='succeeded')throw new Error(job.error||'资料处理未完成，可在本地数据面板重试');const documents=(await request('/documents?'+new URLSearchParams({courseId}),{signal})).documents;const document=documents.find(d=>d.id===job.result.documentId);if(!document)throw new Error('解析完成但资料记录缺失');return document;
  },
  async listDocuments({courseId},options){await ensureCourse(courseId);return request('/documents?'+new URLSearchParams({courseId}),options);},
  async updateDocument(input,options){const result=await request('/documents/update',{...options,method:'POST',body:{...input,changes:input.metadata}});const doc=context?.state.documents.find(d=>d.id===input.documentId);if(doc)doc.version=result.document.version;return result;},
  async correctOCR({courseId,documentId,version,correction},{signal}={}){
    const source=await request('/rag/read?'+new URLSearchParams({courseId,sourceId:correction.sourceId}),{signal});
    const start=source.source.start-source.parent.start,end=source.source.end-source.parent.start;
    // B offsets count Unicode code points; JS string indices count UTF-16 units.
    const characters=Array.from(source.parent.text);
    const replacement=characters.slice(0,start).join('')+correction.text+characters.slice(end).join('');
    await request('/rag/correct',{method:'POST',signal,body:{courseId,documentId,version,blockId:source.parent.id,replacement,reason:'学习者对照原件核对纠错'}});
    const documents=(await request('/documents?'+new URLSearchParams({courseId}),{signal})).documents;
    const doc=context?.state.documents.find(d=>d.id===documentId),updated=documents.find(d=>d.id===documentId);
    if(doc&&updated)Object.assign(doc,updated);return{corrected:true};
  },
  removeDocument:(input,options)=>request('/documents/remove',{...options,method:'POST',body:input}),
  original:(input,options)=>request('/documents/original?'+new URLSearchParams(input),options)
};
function download(name,value){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function adopt(){
  const response=await request('/workspace');if(!response.workspace)throw new Error('本地服务暂无学习数据');
  restoring=true;clearTimeout(timer);
  try{const ws=workspaceStorage(),old=ws.getItem(KEY);if(old)ws.setItem('xueya-platform-before-restore-'+Date.now(),old);ws.setItem(KEY,JSON.stringify(response.workspace.data));ws.removeItem(PENDING);enabled=true;etag=response.workspace.version;mark();await ws.flush?.();location.reload();}
  catch(error){restoring=false;throw error;}
}
function attach(ctx){
  context=ctx;if(!bootstrap)return;
  if(bootstrap.portableKnowledge?.status==='failed')ctx.toast('内置知识库接入未完成：'+bootstrap.portableKnowledge.error+'。请核对资料包后重启服务。');
  const button=document.createElement('button');button.type='button';button.className='subtle-button';button.id='platformData';button.textContent='本地数据';document.querySelector('.space-top-right')?.append(button);
  const dialog=document.createElement('dialog');dialog.id='platformDialog';dialog.className='source-dialog';dialog.setAttribute('aria-label','本地数据与任务');dialog.innerHTML='<div class="dialog-head"><strong>本地数据与任务</strong><button type="button" class="subtle-button" id="platformClose">关闭</button></div><div class="bank-dialog-body"><p id="platformStatus"></p><div class="dialog-actions"><button type="button" class="button button-outline button-small" id="platformBackup">导出浏览器备份</button><button type="button" class="button button-blue button-small" id="platformPreview">预览迁移到本地服务</button><button type="button" class="button button-outline button-small" id="platformRestore">使用服务端版本</button></div><pre id="platformPreviewText" style="white-space:pre-wrap;max-height:230px;overflow:auto"></pre><button type="button" class="button button-blue button-small" id="platformApply" hidden>确认迁移并启用同步</button><hr><h3>后台任务</h3><div id="platformJobs"></div><p id="platformError" role="alert"></p></div>';
  document.body.append(dialog);const $=id=>document.getElementById(id);let preview;
  const safe=fn=>async()=>{try{$('platformError').textContent='';await fn();}catch(error){$('platformError').textContent=error.message;}};
  button.onclick=safe(async()=>{dialog.showModal();status(enabled?conflict?'同步冲突；请先导出浏览器备份':'自动同步已启用，修改会保留浏览器和本地服务副本':'目前保存在浏览器。迁移会保留原数据和备份，不会清空浏览器。');const jobs=(await request('/jobs')).jobs;$('platformJobs').replaceChildren();for(const job of jobs){const row=document.createElement('div');row.textContent=job.type+' · '+job.status+' · '+(job.error||'');for(const [label,endpoint] of ['queued','running','cancelling'].includes(job.status)?[['取消','cancel']]:['failed','cancelled'].includes(job.status)?[['重试','retry']]:[]){const b=document.createElement('button');b.textContent=label;b.type='button';b.className='subtle-button';b.onclick=safe(async()=>{await request('/jobs/'+endpoint,{method:'POST',body:{id:job.id}});row.textContent+=' · 已提交'+label;});row.append(b);}$('platformJobs').append(row);}});
  $('platformClose').onclick=()=>dialog.close();
  $('platformBackup').onclick=()=>download('xueya-browser-backup.json',{workspace:workspace(),raw:raw()});
  function raw(){const ws=workspaceStorage();return Object.fromEntries([(window.XueyaDataKey||((k)=>k))('xueya-copilot-state-v1'),(window.XueyaDataKey||((k)=>k))('xueya-copilot-state-v2'),KEY,PENDING].map(key=>[key,ws.getItem(key)]));}
  $('platformPreview').onclick=safe(async()=>{preview=(await request('/migration/preview',{method:'POST',body:{workspace:workspace(),raw:raw()}})).preview;$('platformPreviewText').textContent=JSON.stringify(preview.counts,null,2)+(preview.expectedVersion?'\n本地服务已有数据；确认将以当前浏览器完整版本替换，原服务版本会保留备份。':'\n将建立本地服务副本。');$('platformApply').hidden=false;});
  $('platformApply').onclick=safe(async()=>{const result=await request('/migration/apply',{method:'POST',body:{id:preview.id,hash:preview.hash}});etag=result.version;enabled=true;conflict=false;mark();workspaceStorage().removeItem(PENDING);$('platformApply').hidden=true;
    let originals=0,missing=0;const cache=globalThis.XueyaFileCache.createCache();
    for(const course of ctx.store.courses)for(const document of course.data.documents||[]){if(document.remote)continue;try{const file=await cache.get(document.id);if(!file){missing++;continue;}await request('/documents/import-original?'+new URLSearchParams({courseId:course.id,documentId:document.id}),{method:'POST',body:file});originals++;}catch{missing++;}}
    status('迁移完成，自动同步已启用。原件迁移'+originals+'份'+(missing?'，'+missing+'份原件不在当前缓存中，请保留文件或重新上传。':''));});
  $('platformRestore').onclick=safe(async()=>{download('xueya-before-restore.json',{workspace:workspace(),raw:raw()});await adopt();});
  window.addEventListener('xueya:workspace-save',changed);if(enabled&&workspaceStorage().getItem(PENDING))void flush().catch(()=>{});
}
window.XueyaPlatform={
  async spaceFetch(path,options={}){
    if(!bootstrap)throw Object.assign(new Error('服务未连接，请刷新页面重试。'),{code:'SERVICE_UNAVAILABLE'});
    if(!path.startsWith('/api/learning/space/'))throw new Error('无效的学习空间接口');
    if(learningOwner&&learningOwner!==currentLearningOwner())clearLearningCache();
    const method=(options.method||'GET').toUpperCase();
    const load=async()=>{
      const response=await fetch(path,{...options,headers:{...options.headers,'X-Xueya-Token':token}});
      if(!response.ok){let data;try{data=await response.clone().json();}catch{}if(response.status===401||data?.error==='ACCOUNT_CHANGED')clearLearningCache();throw Object.assign(new Error(data?.error||'学习操作未完成'),{code:data?.error});}
      return response;
    };
    const kind=method==='GET'&&Object.keys(options).every(key=>key==='method'||key==='priority'||key==='refresh')?learningReadKind(path):'';
    if(kind&&learningOwner)return cachedLearningRead(path,kind,load,options.refresh===true);
    const response=await load();
    if(method!=='GET')invalidateLearningMutation(path,options.body);
    return response;
  },
  clearLearningCache,preloadLearningPages,deferLearningPreload,
  async ragRequest(path,body,{signal}={}){await ensureCourse(body.courseId);return request('/rag/'+path,{method:'POST',body,signal});},
  async learningRequest(path,{courseId='course-default',method='GET',body,signal,headers={}}={}){
    if(!bootstrap)throw Object.assign(new Error('请先启动本地服务，再刷新页面使用学习功能。'),{code:'SERVICE_UNAVAILABLE'});
    await ensureCourse(courseId);
    const separator=path.includes('?')?'&':'?';
    const response=await fetch('/api/learning/'+path+separator+new URLSearchParams({courseId}),{method,signal,headers:{'X-Xueya-Token':token,...(body!==undefined&&!(body instanceof Blob)?{'Content-Type':'application/json'}:{}),...headers},body:body===undefined?undefined:body instanceof Blob?body:JSON.stringify(body)});
    let result;try{result=await response.json();}catch{throw Object.assign(new Error('当前服务尚未启用课程学习接口，请使用最新版后端启动后刷新。'),{code:'SERVICE_UNAVAILABLE'});}if(!response.ok||!result.ok)throw Object.assign(new Error(result.error||'学习操作未完成'),{code:result.error});return result.result;
  },
  get available(){return Boolean(bootstrap);},
  get personalLibraryScope(){return bootstrap?.libraryScopeVersion===1;},
  get token(){return token;},
  get isRestoring(){return restoring;},
  async initialize(){try{const scoped=window.XueyaDataKey||((key)=>key);KEY=scoped('xueya-copilot-workspace-v3');MARK=scoped('xueya-platform-sync-v1');PENDING=scoped('xueya-platform-pending-v1');bootstrap=await request('/bootstrap',{signal:AbortSignal.timeout(60000)});token=bootstrap.token;await initializeLearningCache();if(window.XueyaWorkspaceReady)try{await window.XueyaWorkspaceReady;}catch{}try{globalThis.__XUEYA_LOCAL_TOKEN__=token;}catch{}ensuredCourses.clear();for(const course of bootstrap.courses||[])if(course&&typeof course.id==='string')ensuredCourses.set(course.id,String(course.name||'')+'\u0000'+(course.archived?1:0));let marker;try{marker=JSON.parse(localStorage.getItem(MARK));}catch{}const bookPage=location.pathname.endsWith('/book.html');enabled=(Boolean(window.XueyaDataOwner)||!!marker?.enabled)&&!window.XueyaWorkspaceStorage?.large&&!bookPage;etag=marker?.version||0;if(!bookPage&&bootstrap.workspace&&!workspaceStorage().getItem(PENDING)){const localMissing=workspaceStorage().getItem(KEY)==null;if(enabled||localMissing){workspaceStorage().setItem(KEY,JSON.stringify(bootstrap.workspace.data));etag=bootstrap.workspace.version;if(enabled)mark();}}if(!window.XueyaWorkspaceBackend)window.XueyaWorkspaceBackend=adapter;}catch{bootstrap=null;clearLearningCache();}},attach,flush
};
})();
