/* UI-owned browser workspace. No server database or learning algorithm lives here. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.XueyaWorkspaceStore=api;})(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
const KEY='xueya-copilot-workspace-v3',LEGACY='xueya-copilot-state-v2';
const fields=['documents','documentCount','messages','sessions','sessionId','courseId','libraryTags','mediaResults','feedback','webSearch','deepThink','strictSources'];
const clone=value=>JSON.parse(JSON.stringify(value));
function createStore({storage,learning:L,accountId=globalThis.XueyaDataOwner||'',id=()=>globalThis.crypto.randomUUID(),now=()=>new Date().toISOString()}={}){
  const scoped=key=>accountId?key+':'+accountId:key;
  const KEY=scoped('xueya-copilot-workspace-v3'),LEGACY=scoped('xueya-copilot-state-v2');
  let error='';
  function read(key){try{const value=JSON.parse(storage.getItem(key)||'null');return value&&typeof value==='object'&&!Array.isArray(value)?value:null;}catch{return null;}}
  const workspace=read(KEY),legacy=read(LEGACY),old=read(scoped('xueya-copilot-state-v1'));
  // Erase retired payloads in raw compatibility keys and historical restore copies,
  // preserving documents and conversations rather than deleting entire workspaces.
  function scrub(value){
    if(!value||typeof value!=='object'||Array.isArray(value))return value;
    const out={...value};
    for(const k of ['cards','bank','records','notes','plan','plans','planHistory','graph','chapters','reviewLog','quizDraft','corrections','examRun','quizFilter','quizPool','quizIndex'])delete out[k];
    if(Array.isArray(out.courses))out.courses=out.courses.map(c=>({...c,data:scrub(c.data)}));
    for(const k of ['data','workspace','previous'])if(out[k]&&typeof out[k]==='object')out[k]=scrub(out[k]);
    return out;
  }
  const legacyKeys=[scoped('xueya-copilot-state-v1'),LEGACY,KEY,scoped('xueya-platform-pending-v1')];
  for(let i=0;i<(storage.length||0);i++){const k=storage.key(i);if(!accountId&&k?.startsWith('xueya-platform-before-restore-'))legacyKeys.push(k);}
  // Keep the original private payload before the current UI hides retired fields.
  // This archive is never fed back into the active learning modules.
  const archiveKey=scoped('xueya-retained-learning-v1'),retainedArchive=read(archiveKey)||{version:1,keys:{}};
  retainedArchive.keys=retainedArchive.keys||{};
  for(const k of legacyKeys){const v=read(k);if(v){const clean=scrub(v);if(JSON.stringify(clean)!==JSON.stringify(v)&&!retainedArchive.keys[k]){
    retainedArchive.keys[k]=v;
    try{storage.setItem(archiveKey,JSON.stringify(retainedArchive));}catch{throw Error('无法保留旧学习记录，请先导出浏览器备份并释放存储空间');}
  }try{storage.setItem(k,JSON.stringify(clean));}catch{error='旧版数据清理失败，请释放浏览器存储空间后刷新';}}}
  const defaults=()=>({documents:[],documentCount:null,messages:[],sessions:[],sessionId:'',libraryTags:[],mediaResults:[],feedback:[],webSearch:false,deepThink:false,strictSources:false});
  function normalize(value={}){
    const result={...defaults(),...value};
    for(const key of ['cards','bank','records','notes','plan','plans','planHistory','graph','chapters','reviewLog','quizDraft','corrections','examRun','quizFilter','quizPool','quizIndex'])delete result[key];
    for(const field of ['documents','messages','sessions','libraryTags','mediaResults','feedback'])if(!Array.isArray(result[field]))result[field]=[];
    for(const field of ['webSearch','deepThink','strictSources'])result[field]=result[field]===true;
    result.documents=result.documents.filter(d=>d&&!(d.status==='示例已索引'&&!d.fileHash&&!d.chunks?.length&&L.documents.some(s=>s.id===d.id&&s.name===d.name)));
    result.sessions=result.sessions.filter(s=>s&&typeof s.id==='string'&&Array.isArray(s.messages));
    if(!result.sessions.length)result.sessions=[{id:id(),title:String(result.messages.find(m=>m.role==='user')?.text||'新的对话').slice(0,40),messages:clone(result.messages),createdAt:now()}];
    result.sessionId=result.sessions.some(s=>s.id===result.sessionId)?result.sessionId:result.sessions[0].id;
    result.messages=clone(result.sessions.find(s=>s.id===result.sessionId).messages||[]);
    const scope=result.sessions.find(s=>s.id===result.sessionId).scopeDocumentIds;
    result.selectedDocuments=(Array.isArray(scope)?scope:[]).filter(value=>typeof value==='string');
    result.messages=result.messages.filter(message=>message&&typeof message==='object');
    for(const message of result.messages){message.id=message.id||id();if(message.role==='ai'&&message.engine==='正在回答')Object.assign(message,{text:'上次生成已中断，请重新发送。',failed:true,sources:[],engine:'回答未完成'});}
    result.sessions.find(s=>s.id===result.sessionId).messages=clone(result.messages);
    return result;
  }
  const initial=normalize(legacy||{documents:(old?.documents||[]).filter(d=>!L.documents.some(s=>s.id===d.id&&s.name===d.name)).map(d=>({...d,status:'内容待解析',meta:'旧版资料记录 · 请重新选择原件'}))});
  let courses=Array.isArray(workspace?.courses)&&workspace.courses.length?workspace.courses:[{id:'course-default',name:'个人参考资料',archived:false,data:initial}];
  courses=courses.filter(c=>c&&typeof c.id==='string'&&typeof c.name==='string').map(c=>({...c,data:normalize(c.data)}));
  if(!courses.length)courses=[{id:'course-default',name:'个人参考资料',archived:false,data:initial}];
  let activeId=courses.some(c=>c.id===workspace?.activeId&&!c.archived)?workspace.activeId:(courses.find(c=>!c.archived)||courses[0]).id;
  const state={...normalize(courses.find(c=>c.id===activeId).data),courseId:activeId,mode:'ask',view:'overview',pending:false,selected:null,submitted:false,draft:'',activeSource:null,libraryQuery:'',cardQuery:'',bankSelected:[],followupIndex:null};
  function snapshot(){const output={};for(const field of fields)output[field]=state[field];output.mediaResults=(state.mediaResults||[]).map(({audioURL,...result})=>result);return clone(output);}
  function sync(){
    const session=state.sessions.find(s=>s.id===state.sessionId);
    if(session){session.messages=clone(state.messages);session.scopeDocumentIds=[...state.selectedDocuments];if(!session.customTitle)session.title=String(state.messages.find(m=>m.role==='user')?.text||session.title||'新的对话').slice(0,40);session.updatedAt=now();}
    const course=courses.find(c=>c.id===activeId);if(course)course.data=snapshot();
  }
  function persist(){
    sync();error='';
    try{storage.setItem(KEY,JSON.stringify({version:3,activeId,courses}));}catch{error='浏览器空间不足或禁止保存。请先导出备份，本次修改暂未持久保存。';return false;}
    // Keep the legacy mirror only for plain-localStorage fallback/tests.  With the
    // IndexedDB facade the full payload lives once in IDB and v3 is authoritative.
    if(!storage.large){try{storage.setItem(LEGACY,JSON.stringify(snapshot()));}catch{/* A compatibility mirror must not invalidate the durable v3 save. */}}
    if(typeof globalThis.dispatchEvent==='function')globalThis.dispatchEvent(new Event('xueya:workspace-save'));
    return true;
  }
  function switchCourse(courseId){
    if(state.pending)return false;
    const course=courses.find(c=>c.id===courseId&&!c.archived);if(!course)return false;
    sync();activeId=courseId;
    Object.assign(state,normalize(course.data),{courseId,pending:false,quizPool:undefined,selected:null,submitted:false,draft:'',activeSource:null,followupIndex:null,libraryQuery:'',cardQuery:'',bankSelected:[]});
    persist();return true;
  }
  function addCourse(name){
    if(state.pending||!String(name).trim())return null;
    const course={id:'course-'+id(),name:String(name).trim().slice(0,60),archived:false,data:normalize()};courses.push(course);switchCourse(course.id);return course;
  }
  function adoptCourse(course){
    if(!course||typeof course.id!=='string'||typeof course.name!=='string'||course.archived)return false;
    const existing=courses.find(c=>c.id===course.id);
    if(existing){if(existing.name!==course.name){existing.name=course.name;return persist();}return true;}
    courses.push({id:course.id,name:course.name,archived:false,data:normalize()});return persist();
  }
  function newSession(){sync();const session={id:id(),title:'新的对话',messages:[],scopeDocumentIds:[],createdAt:now()};state.sessions.unshift(session);state.sessionId=session.id;state.messages=session.messages;state.selectedDocuments=[];state.draft='';state.followupIndex=null;persist();return session;}
  function selectSession(sessionId){const session=state.sessions.find(s=>s.id===sessionId);if(!session)return false;sync();state.sessionId=sessionId;if(!Array.isArray(session.messages))session.messages=[];state.messages=session.messages;state.selectedDocuments=[...(session.scopeDocumentIds||[])];state.draft='';state.followupIndex=null;persist();return true;}
  function branchSession(messageIndex){if(state.pending)return false;sync();const currentSession=state.sessions.find(s=>s.id===state.sessionId);const maxIdx=Number(messageIndex);const forkedMessages=clone(state.messages.slice(0,Math.max(0,maxIdx)+1));const baseTitle=String(currentSession?.title||'对话').replace(/\s*\(分支(\s*\d+)?\)$/,'');const branchCount=state.sessions.filter(s=>s.title.startsWith(baseTitle)&&s.title.includes('分支')).length+1;const title=branchCount>1?`${baseTitle} (分支 ${branchCount})`:`${baseTitle} (分支)`;const session={id:id(),title:title.slice(0,40),customTitle:true,messages:forkedMessages,scopeDocumentIds:[...(state.selectedDocuments||[])],createdAt:now(),parentSessionId:state.sessionId,branchPointIndex:maxIdx};state.sessions.unshift(session);state.sessionId=session.id;state.messages=clone(forkedMessages);state.draft='';state.followupIndex=null;persist();return session;}
  function deleteSession(sessionId){if(state.pending)return false;const idx=state.sessions.findIndex(s=>s.id===sessionId);if(idx===-1)return false;state.sessions.splice(idx,1);if(!state.sessions.length){const fresh={id:id(),title:'新的对话',messages:[],scopeDocumentIds:[],createdAt:now()};state.sessions.push(fresh);state.sessionId=fresh.id;state.messages=[];state.selectedDocuments=[];}else if(state.sessionId===sessionId){const next=state.sessions[0];state.sessionId=next.id;state.messages=clone(next.messages||[]);state.selectedDocuments=[...(next.scopeDocumentIds||[])];}state.draft='';state.followupIndex=null;persist();return true;}
  function renameSession(sessionId,title){const session=state.sessions.find(s=>s.id===sessionId);if(!session)return false;session.title=String(title||'新的对话').trim().slice(0,40);session.customTitle=true;persist();return true;}
  function togglePinSession(sessionId){const session=state.sessions.find(s=>s.id===sessionId);if(!session)return false;session.pinned=!session.pinned;persist();return session.pinned;}
  function toggleArchiveSession(sessionId){if(state.pending)return false;const session=state.sessions.find(s=>s.id===sessionId);if(!session)return false;session.archived=!session.archived;if(session.archived&&state.sessionId===sessionId){const nextActive=state.sessions.find(s=>s.id!==sessionId&&!s.archived);if(nextActive){state.sessionId=nextActive.id;state.messages=clone(nextActive.messages||[]);state.selectedDocuments=[...(nextActive.scopeDocumentIds||[])];}else{const fresh={id:id(),title:'新的对话',messages:[],scopeDocumentIds:[],createdAt:now()};state.sessions.unshift(fresh);state.sessionId=fresh.id;state.messages=[];state.selectedDocuments=[];}state.draft='';state.followupIndex=null;}persist();return session.archived;}
  function archive(courseId){const course=courses.find(c=>c.id===courseId);if(!course||state.pending||courses.filter(c=>!c.archived).length<2)return false;if(activeId===courseId)switchCourse(courses.find(c=>!c.archived&&c.id!==courseId).id);course.archived=true;persist();return true;}
  function updateSession(sessionId,changes){
    if(state.pending)return false;
    sync();const session=state.sessions.find(s=>s.id===sessionId);if(!session)return false;
    if('title'in changes){const title=String(changes.title).trim().slice(0,80);if(!title)return false;session.title=title;session.customTitle=true;}
    if('pinned'in changes)session.pinned=!!changes.pinned;
    if('archived'in changes)session.archived=!!changes.archived;
    persist();return true;
  }
  function removeSession(sessionId){
    if(state.pending)return false;sync();if(!state.sessions.some(s=>s.id===sessionId))return false;
    state.sessions=state.sessions.filter(s=>s.id!==sessionId);
    if(state.sessionId===sessionId){const next=state.sessions.find(s=>!s.archived);if(next)selectSession(next.id);else newSession();}
    persist();return true;
  }
  function copySession(sessionId,{courseId=activeId,activate=false}={}){
    if(state.pending)return false;sync();const source=state.sessions.find(s=>s.id===sessionId),target=courses.find(c=>c.id===courseId&&!c.archived);if(!source||!target)return false;
    const copy={...clone(source),id:id(),title:source.title+'（副本）',customTitle:true,pinned:false,archived:false,createdAt:now(),updatedAt:now()};
    if(courseId!==activeId)copy.scopeDocumentIds=[];
    if(courseId===activeId){state.sessions.unshift(copy);if(activate)selectSession(copy.id);}else target.data.sessions.unshift(copy);
    persist();return copy;
  }
  function moveSession(sessionId,courseId){
    if(courseId===activeId)return false;const copied=copySession(sessionId,{courseId});if(!copied)return false;
    const target=courses.find(c=>c.id===courseId);const session=target.data.sessions.find(s=>s.id===copied.id);session.title=state.sessions.find(s=>s.id===sessionId).title;
    return removeSession(sessionId);
  }
  return{state,persist,newSession,selectSession,branchSession,deleteSession,renameSession,togglePinSession,toggleArchiveSession,switchCourse,addCourse,adoptCourse,archive,updateSession,removeSession,copySession,moveSession,get courses(){return courses;},get error(){return error;},exportData(){sync();return JSON.stringify({version:3,exportedAt:now(),activeId,courses},null,2);},restoreCourse(courseId){const course=courses.find(c=>c.id===courseId);if(!course)return false;course.archived=false;return persist();}};
}
return{createStore,KEY,LEGACY};
});
