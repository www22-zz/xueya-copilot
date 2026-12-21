'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {open}=require('../../frontend/js/services/browser-cache.js');
const {createStore}=require('../../frontend/js/state/workspace-store.js');
const L=require('../../shared/learning.js');

function fakeStorage(initial={}){
  const data=new Map(Object.entries(initial));
  return {
    get length(){return data.size;},
    key(i){return [...data.keys()][i]??null;},
    getItem(key){return data.has(key)?data.get(key):null;},
    setItem(key,value){data.set(key,String(value));},
    removeItem(key){data.delete(key);},
    data
  };
}

// Minimal asynchronous IndexedDB subset used by browser-cache.js.  It mirrors the
// request/tx event model closely enough to exercise migration, verification,
// retries and the emergency localStorage fallback in Node.
function fakeIDB(){
  const dbs=new Map();
  let failPuts=0;
  function openDatabase(name){
    return new Promise((resolve,reject)=>{
      const existing=dbs.get(name);
      const db={name,version:1,stores:new Map(),objectStoreNames:{contains:store=>db.stores.has(store)},createObjectStore(store){db.stores.set(store,new Map());},close(){}};
      if(!existing)dbs.set(name,db);
      queueMicrotask(()=>{if(!existing){try{resolve({db,upgrade:true});}catch(error){reject(error);}}else resolve({db,upgrade:false});});
    });
  }
  const factory={
    open(name){
      const request={};
      const record=dbs.get(name);
      const hasDb=Boolean(record);
      const db=record||{name,version:1,stores:new Map(),objectStoreNames:{contains:store=>db.stores.has(store)},createObjectStore(store){db.stores.set(store,new Map());},close(){}};
      if(!hasDb)dbs.set(name,db);
      queueMicrotask(()=>{
        request.result=db;
        if(!hasDb){try{request.onupgradeneeded?.();}catch(error){request.error=error;request.onerror?.();return;}}
        request.onsuccess?.();
      });
      return request;
    }
  };
  factory.dbs=dbs;
  factory.setFailPuts=value=>{failPuts=value;};
  // Return the public factory expected by browser-cache.open().
  const wrapped={
    get open(){return factory.open;},
    get failPuts(){return failPuts;},
    set failPuts(value){failPuts=value;},
    dbs
  };
  // Add transaction support to every database created from now on.
  Object.defineProperty(wrapped,'open',{value:function(name){
    const request={};
    let db=dbs.get(name);
    const fresh=!db;
    if(!db){db={name,version:1,stores:new Map()};dbs.set(name,db);}
    if(!db.objectStoreNames){db.objectStoreNames={contains:store=>db.stores.has(store)};}
    if(!db.createObjectStore)db.createObjectStore=store=>db.stores.set(store,new Map());
    if(!db.close)db.close=()=>{};
    if(!db.transaction)db.transaction=function(storeName){
      if(!db.stores.has(storeName))throw new Error('NO_STORE');
      const map=db.stores.get(storeName),tx={};
      function req(fn){
        const r={};
        queueMicrotask(()=>{try{r.result=fn();r.onsuccess?.();}catch(error){r.error=error;r.onerror?.();}});
        return r;
      }
      tx.objectStore=function(){return {
        get(key){return req(()=>map.get(key));},
        getAll(){return req(()=>Array.from(map.values()));},
        getAllKeys(){return req(()=>Array.from(map.keys()));},
        put(value,key){if(failPuts>0){failPuts--;const error=new Error('QuotaExceededError');error.name='QuotaExceededError';throw error;}map.set(key,value);return req(()=>key);},
        delete(key){map.delete(key);return req(()=>undefined);}
      };};
      setTimeout(()=>{tx.oncomplete?.();},0);
      return tx;
    };
    queueMicrotask(()=>{
      request.result=db;
      if(fresh){try{request.onupgradeneeded?.();}catch(error){request.error=error;request.onerror?.();return;}}
      request.onsuccess?.();
    });
    return request;
  }});
  return wrapped;
}

const OWNER='account-test-owner', ACCOUNT='student';
const V3='xueya-copilot-workspace-v3:'+OWNER, V2='xueya-copilot-state-v2:'+OWNER;
function workspacePayload(text){
  return JSON.stringify({version:3,activeId:'course-default',courses:[{id:'course-default',name:'测试课程',data:{messages:[{id:'m1',role:'user',text}],sessions:[]}}]});
}

test('browser-cache migrates v3, verifies it in IndexedDB and only then removes the old localStorage copy',async()=>{
  const storage=fakeStorage({[V3]:workspacePayload('历史消息'),[V2]:JSON.stringify({legacy:true}),'xueya-theme':'dark'});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(facade.large,true);
  assert.equal(facade.getItem(V3),workspacePayload('历史消息'));
  assert.equal(facade.getItem(V2),null);
  assert.equal(facade.getItem('xueya-theme'),'dark');
  assert.equal(storage.getItem(V3),null);
  assert.equal(storage.getItem(V2),null);
  assert.equal(facade.status().mode,'indexeddb');
  assert.deepEqual(facade.status().errors,[]);
  assert.ok(facade.status().migrated.includes(V3));
  assert.ok(facade.status().droppedLegacy.includes(V2));
  await facade.flush();
});

test('browser-cache keeps localStorage intact when IndexedDB migration put fails',async()=>{
  const storage=fakeStorage({[V3]:workspacePayload('不可丢失的历史')});
  const idb=fakeIDB();idb.failPuts=50;
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(facade.getItem(V3),workspacePayload('不可丢失的历史'));
  assert.equal(storage.getItem(V3),workspacePayload('不可丢失的历史'));
  assert.ok(facade.status().errors.length>0);
  assert.equal(facade.status().migrated.length,0);
});

test('browser-cache persists coalesced writes and reloads from IndexedDB',async()=>{
  const storage=fakeStorage({});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  const first=workspacePayload('第一条');
  const second=workspacePayload('第二条');
  facade.setItem(V3,first);
  facade.setItem(V3,second);
  await facade.flush();
  assert.equal(facade.getItem(V3),second);
  assert.equal(storage.getItem(V3),null);
  const record=idb.dbs.get('xueya-browser-cache-v1:'+OWNER).stores.get('workspace').get(V3);
  assert.equal(record.value,second);
  const reloaded=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(reloaded.getItem(V3),second);
  assert.equal(reloaded.status().migrated.length,0);
});

test('browser-cache falls back to localStorage and recovers the latest state after IndexedDB write failure',async()=>{
  const storage=fakeStorage({});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  const oldValue=workspacePayload('旧状态'),newValue=workspacePayload('故障期间的新状态');
  facade.setItem(V3,oldValue);await facade.flush();
  idb.failPuts=100;
  facade.setItem(V3,newValue);
  await new Promise(resolve=>setTimeout(resolve,650));
  assert.equal(facade.status().emergency,true);
  assert.equal(storage.getItem(V3),newValue);
  assert.equal(facade.getItem(V3),newValue);
  assert.ok(storage.getItem('xueya-browser-cache-emergency:'+OWNER));
  // Next session: local emergency copy is newer than the stale IDB record and is
  // migrated back to IndexedDB before the localStorage copy is cleared.
  idb.failPuts=0;
  const recovered=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(recovered.getItem(V3),newValue);
  assert.equal(storage.getItem(V3),null);
  assert.equal(storage.getItem('xueya-browser-cache-emergency:'+OWNER),null);
});

test('browser-cache falls back cleanly when IndexedDB cannot open',async()=>{
  const storage=fakeStorage({[V3]:workspacePayload('降级')});
  const broken={open(){const request={};queueMicrotask(()=>{request.error=new Error('IDB_BLOCKED');request.onerror?.();});return request;}};
  const facade=await open({storage,indexedDB:broken,owner:OWNER,accountId:ACCOUNT});
  assert.equal(facade.large,false);
  assert.equal(facade.getItem(V3),workspacePayload('降级'));
  facade.setItem(V3,workspacePayload('降级新值'));
  assert.equal(storage.getItem(V3),workspacePayload('降级新值'));
});

test('workspace store mounted on the IDB facade writes v3 once and does not mirror legacy localStorage',async()=>{
  const storage=fakeStorage({});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  const store=createStore({storage:facade,learning:L,accountId:OWNER});
  store.state.messages.push({id:'m1',role:'user',text:'离线保存的对话'});
  assert.equal(store.persist(),true);
  await facade.flush();
  assert.equal(storage.getItem(V3),null);
  assert.equal(storage.getItem(V2),null);
  assert.ok(facade.getItem(V3).includes('离线保存的对话'));
  const reopenedFacade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  const reopened=createStore({storage:reopenedFacade,learning:L,accountId:OWNER});
  assert.ok(reopened.state.messages.some(message=>message.text==='离线保存的对话'));
});

test('browser-cache persistent read cache survives reopening and can be invalidated by prefix',async()=>{
  const storage=fakeStorage({});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(await facade.getCache('read:knowledge:course-default:doc-1:4'),null);
  assert.equal(await facade.setCache('read:knowledge:course-default:doc-1:4',{document:{id:'doc-1',chunks:[{text:'正文'}]}}),true);
  assert.equal(await facade.setCache('other',{value:1}),true);
  const reopened=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  const hit=await reopened.getCache('read:knowledge:course-default:doc-1:4');
  assert.equal(hit.value.document.chunks[0].text,'正文');
  assert.ok(hit.savedAt>0);
  await reopened.clearCache('read:knowledge:');
  assert.equal(await reopened.getCache('read:knowledge:course-default:doc-1:4'),null);
  assert.ok(await reopened.getCache('other'));
});

test('browser-cache migration is isolated to the active data owner',async()=>{
  const OTHER='xueya-copilot-workspace-v3:account-other';
  const storage=fakeStorage({[V3]:workspacePayload('当前账号'),[OTHER]:workspacePayload('其他账号'),['study-companion-v1:'+OWNER+':chat:c']:'当前伴学',['study-companion-v1:account-other:chat:c']:'其他伴学'});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(facade.getItem(V3),workspacePayload('当前账号'));
  assert.equal(storage.getItem(OTHER),workspacePayload('其他账号'));
  const ws=idb.dbs.get('xueya-browser-cache-v1:'+OWNER).stores.get('workspace');
  assert.equal(ws.has(OTHER),false);
  assert.equal(ws.has('study-companion-v1:account-other:chat:c'),false);
  assert.equal(facade.getItem(OTHER),workspacePayload('其他账号'));
  assert.equal(storage.getItem('study-companion-v1:account-other:chat:c'),'其他伴学');
  assert.equal(storage.getItem('study-companion-v1:'+OWNER+':chat:c'),null);
});

test('legacy-only migration clears the old copy only after v3 is durably written',async()=>{
  const storage=fakeStorage({[V2]:workspacePayload('来自旧版的历史'),'xueya-theme':'light'});
  const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  assert.equal(facade.getItem(V2),workspacePayload('来自旧版的历史'));
  assert.equal(storage.getItem(V2),workspacePayload('来自旧版的历史'));
  facade.setItem(V3,workspacePayload('已升级为新版'));
  await facade.flush();
  assert.equal(storage.getItem(V2),null);
  assert.ok(facade.status().droppedLegacy.includes(V2));
  assert.ok(facade.getItem(V3).includes('已升级为新版'));
  assert.equal(storage.getItem('xueya-theme'),'light');
});

test('browser-cache prunes the oldest persistent read entries beyond the limit',async()=>{
  const storage=fakeStorage({});const idb=fakeIDB();
  const facade=await open({storage,indexedDB:idb,owner:OWNER,accountId:ACCOUNT});
  for(let i=0;i<5;i++){assert.equal(await facade.setCache('read:doc:'+i,{i}),true);await new Promise(resolve=>setTimeout(resolve,2));}
  assert.equal(await facade.setCache('unrelated',{keep:true}),true);
  const dropped=await facade.pruneCache('read:',2);
  assert.equal(dropped,3);
  assert.equal(await facade.getCache('read:doc:0'),null);
  assert.equal(await facade.getCache('read:doc:1'),null);
  assert.equal(await facade.getCache('read:doc:2'),null);
  assert.ok(await facade.getCache('read:doc:3'));
  assert.ok(await facade.getCache('read:doc:4'));
  assert.ok(await facade.getCache('unrelated'));
});
