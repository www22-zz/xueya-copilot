const test=require('node:test');
const assert=require('node:assert/strict');
const {normalizeDocument}=require('../../frontend/js/services/workspace-service.js');
const rich=require('../../frontend/js/ui/rich-content.js');

function memoryStorage(){const map=new Map();return{getItem:key=>map.has(key)?map.get(key):null,setItem:(key,value)=>map.set(key,String(value)),removeItem:key=>map.delete(key),map};}
function makeState(documents=[]){return{courses:[],courseId:'course-default',sessionId:'session-1',selectedDocuments:[],sessions:[],messages:[],documents,webSearch:false,deepThink:false,strictSources:false,pending:false,draft:''};}
function makeDoc(id,version=1,contentRevision=1,extra={}){return{id,name:id+'.md',status:'已解析，可检索',remote:true,version,contentRevision,chunks:[{id:id+'-s1',title:id,quote:'正文 '+id}],...extra};}
function catalog(docs){return{ok:true,documents:docs.map(d=>({id:d.id,name:d.name,version:d.version,contentRevision:d.contentRevision,archived:!!d.archived,status:d.status})),summary:{documents:docs.length},capabilities:{}};}
function deferred(){let resolve,reject;const promise=new Promise((ok,no)=>{resolve=ok;reject=no;});return{promise,resolve,reject};}

function harness({state,serviceCall,fetchImpl,uploadDocument=false}){
  const saved={platform:globalThis.XueyaPlatform,owner:globalThis.XueyaDataOwner,account:globalThis.XueyaAccountId,fetch:globalThis.fetch,local:globalThis.localStorage,service:globalThis.XueyaWorkspaceService,rich:globalThis.XueyaRich,cache:globalThis.XueyaFileCache,add:globalThis.addEventListener};
  const toasts=[],listCalls=[],events=[];
  globalThis.XueyaRich=rich;
  globalThis.XueyaPlatform={available:true,token:'token-a'};
  globalThis.XueyaDataOwner='owner-a';
  globalThis.XueyaAccountId='account-a';
  globalThis.localStorage=memoryStorage();
  globalThis.fetch=fetchImpl;
  globalThis.XueyaFileCache={createCache:()=>({put:async()=>{},get:async()=>null,remove:async()=>{}})};
  globalThis.XueyaWorkspaceService={normalizeDocument,createService:()=>({capabilities:{listDocuments:true,uploadDocument},call:async(name,input,options={})=>{if(name==='listDocuments')listCalls.push({input,options});return serviceCall(name,input,options);}})};
  globalThis.addEventListener=(name,handler)=>events.push({name,handler});
  const {createWorkspace}=require('../../frontend/js/workspace-controller.js');
  const workspace=createWorkspace({state,L:{},store:{},e:rich.escape,icon:()=>'',persist:()=>true,toast:value=>toasts.push(value),render:()=>{},sourceById:()=>null,allSources:()=>[],libraryService:{}});
  return{workspace,toasts,listCalls,events,restore(){
    for(const [key,value] of [['XueyaPlatform',saved.platform],['XueyaDataOwner',saved.owner],['XueyaAccountId',saved.account],['fetch',saved.fetch],['localStorage',saved.local],['XueyaWorkspaceService',saved.service],['XueyaRich',saved.rich],['XueyaFileCache',saved.cache],['addEventListener',saved.add]]){if(value===undefined)delete globalThis[key];else globalThis[key]=value;}
  }};
}

function response(value,status=200){return{ok:status>=200&&status<300,status,json:async()=>value};}

test('unchanged materials confirm once, skip catalog/full payload on warm sends, and still verify in background',async()=>{
  const docs=[makeDoc('doc-a',2,3),makeDoc('doc-b',1,1,{archived:true})];
  const state=makeState(structuredClone(docs));
  const requests=[];
  const h=harness({state,serviceCall:async()=>{throw Error('full list must not be requested');},fetchImpl:async(url,options)=>{requests.push({url,options});return response(catalog(docs));}});
  try{
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.match(requests[0].url,/^\/api\/platform\/knowledge\/catalog\?/);
    assert.equal(requests[0].options.cache,'no-store');
    assert.equal(requests[0].options.headers['X-Xueya-Token'],'token-a');
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(requests.length,1,'confirmed unchanged scope does not re-fetch catalog on warm send');
    assert.equal(await h.workspace.syncDocuments({background:true}),true);
    await new Promise(resolve=>setTimeout(resolve,20));
    assert.equal(requests.length,2,'background reconciliation still verifies the server catalog');
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(requests.length,2,'warm send skips again after background confirmation');
    assert.equal(h.listCalls.length,0,'no /documents full sync when metadata matches');
    assert.deepEqual(state.documents.map(d=>d.id),['doc-a','doc-b']);
    assert.deepEqual(h.toasts,[]);
  }finally{h.restore();}
});

test('changed or deleted revisions fetch the full list once and clean revoked selections',async()=>{
  const state=makeState([makeDoc('doc-a',1,1),makeDoc('doc-deleted',1,1)]);
  state.selectedDocuments=['doc-a','doc-deleted'];
  const fresh=[makeDoc('doc-a',2,2),makeDoc('doc-new',1,1)];
  const scopeKey='xueya-c-learning:course-default:scope:session-1';
  let listCount=0;
  const h=harness({state,serviceCall:async()=>{listCount++;return{ok:true,documents:fresh};},fetchImpl:async()=>response(catalog(fresh))});
  globalThis.localStorage.setItem(scopeKey,JSON.stringify(['doc-a','doc-deleted']));
  try{
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(listCount,1);
    assert.deepEqual(state.documents.map(d=>d.id),['doc-a','doc-new']);
    assert.deepEqual(state.selectedDocuments,['doc-a']);
    assert.deepEqual(JSON.parse(globalThis.localStorage.getItem(scopeKey)),['doc-a']);
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(listCount,1,'second send only rechecks metadata');
  }finally{h.restore();}
});

test('concurrent background and foreground sends share one catalog flight',async()=>{
  const docs=[makeDoc('doc-a',1,1)];
  const state=makeState(structuredClone(docs));
  const gate=deferred();let catalogs=0;
  const h=harness({state,serviceCall:async()=>{throw Error('no full list');},fetchImpl:async()=>{catalogs++;if(catalogs===1)await gate.promise;return response(catalog(docs));}});
  try{
    const background=h.workspace.syncDocuments({background:true});
    assert.equal(await background,true);
    const foreground=h.workspace.syncDocuments();
    const foreground2=h.workspace.syncDocuments();
    gate.resolve();
    assert.equal(await foreground,true);
    assert.equal(await foreground2,true);
    assert.equal(catalogs,1,'one shared catalog request for same scope/revision');
  }finally{h.restore();}
});

test('stale responses from a previous course cannot overwrite the newly selected course',async()=>{
  const oldDocs=[makeDoc('old',1,1)];
  const newDocs=[makeDoc('new',1,1)];
  const state=makeState(structuredClone(oldDocs));
  state.courseId='course-a';
  const listGate=deferred();let catalogs=[];
  const h=harness({state,serviceCall:async(name,input)=>{if(name==='listDocuments'&&input.courseId==='course-a')return await listGate.promise;return{documents:newDocs};},fetchImpl:async url=>{const course=new URL(url,'http://local').searchParams.get('courseId');catalogs.push(course);return response(catalog(course==='course-a'?[makeDoc('old',2,2)]:newDocs));}});
  try{
    const oldSync=h.workspace.syncDocuments();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(h.listCalls.length,1);
    state.courseId='course-b';
    state.documents=structuredClone(newDocs);
    assert.equal(await h.workspace.syncDocuments(),true);
    listGate.resolve({documents:[makeDoc('old',2,2)]});
    assert.equal(await oldSync,true);
    assert.deepEqual(state.documents.map(d=>d.id),['new'],'stale course-a response was discarded');
    assert.ok(h.listCalls.every(call=>call.input.courseId==='course-a'));
  }finally{h.restore();}
});

test('sync failures are surfaced, keep dirty state and recover on the next send',async()=>{
  const docs=[makeDoc('doc-a',1,1)];
  const state=makeState(structuredClone(docs));
  let calls=0;
  const h=harness({state,serviceCall:async()=>{throw Error('no full list');},fetchImpl:async()=>{calls++;return calls===1?response({ok:false,error:'AUTH_REQUIRED'},401):response(catalog(docs));}});
  try{
    await assert.rejects(()=>h.workspace.syncDocuments(),/AUTH_REQUIRED/);
    assert.equal(h.toasts.length,1);
    assert.match(h.toasts[0],/资料目录同步未完成/);
    assert.deepEqual(state.documents.map(d=>d.id),['doc-a']);
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(calls,2,'failure was not cached as ready');
  }finally{h.restore();}
});

test('materials-changed invalidates and runs one coalesced background catalog check',async()=>{
  const docs=[makeDoc('doc-a',1,1)];
  const state=makeState(structuredClone(docs));
  let catalogs=0;
  const h=harness({state,serviceCall:async()=>{throw Error('no full list');},fetchImpl:async()=>{catalogs++;return response(catalog(docs));}});
  try{
    const listener=h.events.find(item=>item.name==='xueya:materials-changed');
    assert.ok(listener,'workspace registers materials-changed listener');
    listener.handler();
    listener.handler();
    assert.equal(catalogs,0);
    await new Promise(resolve=>setTimeout(resolve,780));
    assert.equal(catalogs,1,'debounced background sync coalesces repeated events');
  }finally{h.restore();}
});

test('cold empty state starts background hydration without blocking the caller',async()=>{
  const state=makeState([]);
  const docs=[makeDoc('cold-doc',1,1)];
  const gate=deferred();let catalogs=0,lists=0;
  const h=harness({state,serviceCall:async()=>{lists++;return{ok:true,documents:docs};},fetchImpl:async()=>{catalogs++;await gate.promise;return response(catalog(docs));}});
  try{
    assert.equal(await h.workspace.syncDocuments({background:true}),true);
    assert.equal(state.documents.length,0,'caller returns before background catalog resolves');
    assert.equal(catalogs,1,'background verification started immediately');
    gate.resolve();
    await new Promise(resolve=>setTimeout(resolve,20));
    assert.deepEqual(state.documents.map(d=>d.id),['cold-doc']);
    assert.equal(lists,1,'full payload fetched only by background hydration');
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(catalogs,1,'confirmed warm send skips catalog again');
    assert.equal(lists,1,'confirmed warm send skips full payload');
  }finally{h.restore();}
});

test('upload mutation invalidates the old revision and reconciles with the new document',async()=>{
  const state=makeState([]);
  const newDoc=makeDoc('uploaded',2,1);
  const h=harness({state,uploadDocument:true,serviceCall:async(name,input)=>{if(name==='uploadDocument')return normalizeDocument(newDoc);return{ok:true,documents:[newDoc]};},fetchImpl:async()=>response(catalog([newDoc]))});
  try{
    await h.workspace.upload([{name:'uploaded.md',size:5,type:'text/markdown'}]);
    assert.equal(state.documents[0].id,'uploaded');
    assert.equal(state.documents[0].remote,true);
    await new Promise(resolve=>setTimeout(resolve,780));
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.equal(h.listCalls.length,0,'the uploaded document version is reconciled by catalog');
  }finally{h.restore();}
});

test('document sync reuses the shared knowledge catalog cache and leaves focus refresh throttled',async()=>{
  const docs=[makeDoc('doc-a',1,1)];
  const state=makeState(structuredClone(docs));
  const reads=[];
  const previous=globalThis.XueyaKnowledgeUI;
  globalThis.XueyaKnowledgeUI={readCatalog:async(id,fresh)=>{reads.push({id,fresh});return catalog(docs);}};
  const h=harness({state,serviceCall:async()=>{throw Error('no full list');},fetchImpl:async()=>{throw Error('direct catalog fetch should be avoided');}});
  try{
    assert.equal(await h.workspace.syncDocuments(),true);
    assert.deepEqual(reads,[{id:'course-default',fresh:false}]);
    const focus=h.events.find(item=>item.name==='focus');
    assert.ok(focus,'workspace registers focus reconciliation');
    focus.handler();
    await new Promise(resolve=>setTimeout(resolve,30));
    assert.equal(reads.length,1,'recent warm focus does not refetch the catalog');
  }finally{
    h.restore();
    if(previous===undefined)delete globalThis.XueyaKnowledgeUI;else globalThis.XueyaKnowledgeUI=previous;
  }
});
