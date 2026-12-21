/* Account-scoped IndexedDB persistence for the workspace and reusable read cache.
 * Extends the existing file-cache strategy (one IDB per data owner) with two
 * object stores: workspace (large state formerly in localStorage) and cache
 * (version-keyed JSON reads).  A synchronous facade keeps existing store APIs
 * working; writes are coalesced and verified; failed writes degrade to the
 * previous localStorage path and announce xueya:browser-cache-error. */
(function(root,factory){const api=factory(root);if(typeof module==='object'&&module.exports)module.exports=api;else root.XueyaBrowserCache=api;})(typeof globalThis!=='undefined'?globalThis:this,function(root){
'use strict';
const DB_PREFIX='xueya-browser-cache-v1:';
const WS='workspace', CACHE='cache';
const EMERGENCY_PREFIX='xueya-browser-cache-emergency:';
const LEGACY_SUFFIXES=['xueya-copilot-state-v2','xueya-copilot-state-v1'];
function requestResult(request){return new Promise(function(resolve,reject){request.onsuccess=function(){resolve(request.result);};request.onerror=function(){reject(request.error||new Error('IDB_REQUEST_FAILED'));};});}
function txDone(tx){return new Promise(function(resolve,reject){tx.oncomplete=function(){resolve();};tx.onerror=function(){reject(tx.error||new Error('IDB_TX_FAILED'));};tx.onabort=function(){reject(tx.error||new Error('IDB_TX_ABORTED'));};});}
function openDatabase(indexedDB,name){return new Promise(function(resolve,reject){let request;try{request=indexedDB.open(name,1);}catch(error){reject(error);return;}request.onupgradeneeded=function(){const db=request.result;if(!db.objectStoreNames.contains(WS))db.createObjectStore(WS);if(!db.objectStoreNames.contains(CACHE))db.createObjectStore(CACHE);};request.onsuccess=function(){resolve(request.result);};request.onerror=function(){reject(request.error||new Error('IDB_OPEN_FAILED'));};request.onblocked=function(){reject(new Error('IDB_BLOCKED'));};});}
function managedFor(owner,accountId){
  const exact=new Set(['xueya-copilot-workspace-v3:'+owner,'xueya-copilot-state-v2:'+owner,'xueya-copilot-state-v1:'+owner,'xueya-retained-learning-v1:'+owner,'xueya-platform-pending-v1:'+owner]);
  const prefixes=[];
  if(owner)prefixes.push('study-companion-v1:'+owner+':','xueya-code-practice-drafts-v1:'+owner);
  const ownerScoped=owner?['xueya-library-draft:']:[];
  if(accountId){prefixes.push('xueya-practice-v1:'+accountId,'xueya-practice-ops:'+accountId,'xueya-practice-bank:'+accountId+':');}
  return function(key){if(typeof key!=='string')return false;if(exact.has(key))return true;if(owner&&ownerScoped.some(prefix=>key.indexOf(prefix)===0&&key.endsWith(':'+owner)))return true;for(const prefix of prefixes){if(key===prefix||key.indexOf(prefix+':')===0||(prefix.endsWith(':')&&key.indexOf(prefix)===0))return true;}return false;};
}
function fallbackFacade(storage,state){return {large:false,mode:'localStorage',getItem:function(key){return storage.getItem(key);},setItem:function(key,value){return storage.setItem(key,value);},removeItem:function(key){return storage.removeItem(key);},get length(){return storage.length;},key:function(i){return storage.key(i);},flush:async function(){},getCache:async function(){return null;},setCache:async function(){return false;},deleteCache:async function(){return false;},clearCache:async function(){return 0;},status:function(){return Object.assign({mode:'localstorage-fallback'},state);}};}
async function open(options){
  options=options||{};
  const storage=options.storage||root.localStorage;
  const indexedDB=options.indexedDB===undefined?root.indexedDB:options.indexedDB;
  const owner=String(options.owner||'local');
  const accountId=String(options.accountId||'');
  const dbName=options.databaseName||(DB_PREFIX+owner);
  const managed=managedFor(owner,accountId);
  const state={mode:'indexeddb',owner,accountId,dbName,migrated:[],droppedLegacy:[],conflicts:[],errors:[],emergency:false,lastError:'',pending:0};
  if(!indexedDB||!storage)return fallbackFacade(storage||{getItem:function(){return null;},setItem:function(){throw new Error('STORAGE_UNAVAILABLE');},removeItem:function(){},get length(){return 0;},key:function(){return null;}},{reason:'indexeddb-unavailable'});
  let db;
  try{db=await openDatabase(indexedDB,dbName);}catch(error){state.errors.push(String(error&&error.message||error));return fallbackFacade(storage,{reason:'indexdb-open-failed',errors:state.errors});}
  const overlay=new Map(), pending=new Map();
  try{
    const tx=db.transaction(WS,'readonly'), store=tx.objectStore(WS);
    const valuesReq=store.getAll(), keysReq=store.getAllKeys();
    const [values,keys]=await Promise.all([requestResult(valuesReq),requestResult(keysReq)]);
    for(let i=0;i<keys.length;i++){const record=values[i];if(record&&typeof record.value==='string')overlay.set(keys[i],record.value);}
  }catch(error){state.errors.push('load:'+String(error&&error.message||error));try{db.close();}catch{} return fallbackFacade(storage,{reason:'indexdb-load-failed',errors:state.errors});}
  let emergencyMarker=false;try{emergencyMarker=storage.getItem(EMERGENCY_PREFIX+owner)!=null;}catch{}
  const v3Key='xueya-copilot-workspace-v3:'+owner, legacyKeys=new Set(['xueya-copilot-state-v2:'+owner,'xueya-copilot-state-v1:'+owner]);
  let localManaged=[];try{for(let i=0;i<storage.length;i++){const key=storage.key(i);if(managed(key))localManaged.push(key);}}catch(error){state.errors.push('scan:'+String(error&&error.message||error));}
  const hasV3=overlay.has(v3Key)||localManaged.indexOf(v3Key)!==-1;
  const toWrite=[], toDrop=[];
  for(const key of localManaged){
    if(hasV3&&legacyKeys.has(key)){toDrop.push(key);continue;}
    let localValue=null;try{localValue=storage.getItem(key);}catch{}
    if(localValue==null)continue;
    const existing=overlay.get(key);
    if(existing!==undefined&&existing!==localValue&&!emergencyMarker){state.conflicts.push(key);continue;}
    if(existing===localValue&&!emergencyMarker){toDrop.push(key);continue;}
    toWrite.push([key,localValue]);
  }
  async function putVerified(key,value){
    const tx=db.transaction(WS,'readwrite');tx.objectStore(WS).put({value:value,savedAt:Date.now()},key);await txDone(tx);
    const verify=db.transaction(WS,'readonly').objectStore(WS).get(key);const rec=await requestResult(verify);
    if(!rec||rec.value!==value)throw new Error('IDB_VERIFY_FAILED');
  }
  for(const pair of toWrite){
    try{await putVerified(pair[0],pair[1]);overlay.set(pair[0],pair[1]);state.migrated.push(pair[0]);toDrop.push(pair[0]);}
    catch(error){state.errors.push('migrate:'+pair[0]+':'+String(error&&error.name||error));}
  }
  // Only remove old copies after the authoritative v3 is verified in IndexedDB.
  const safeDrop=overlay.has(v3Key)?toDrop.filter(function(key){return overlay.has(key)||legacyKeys.has(key);}):toDrop.filter(function(key){return legacyKeys.has(key)===false&&overlay.has(key);});
  for(const key of safeDrop){try{storage.removeItem(key);if(!overlay.has(key)&&legacyKeys.has(key))state.droppedLegacy.push(key);}catch(error){state.errors.push('drop:'+key+':'+String(error&&error.message||error));}}
  if(emergencyMarker&&state.migrated.length){try{storage.removeItem(EMERGENCY_PREFIX+owner);}catch{}}
  function cleanupLegacyLocal(){
   if(!overlay.has(v3Key))return;
   for(const key of legacyKeys){try{if(storage.getItem(key)!=null){storage.removeItem(key);if(state.droppedLegacy.indexOf(key)<0)state.droppedLegacy.push(key);}}catch{}}
  }
  let timer=null, flushing=null, retryLeft=1, degraded=false;
  function notify(detail){state.lastError=detail.message||'';try{if(typeof root.dispatchEvent==='function'&&typeof root.CustomEvent==='function')root.dispatchEvent(new root.CustomEvent('xueya:browser-cache-error',{detail:detail}));}catch{}}
  function schedule(){if(timer||degraded)return;timer=setTimeout(function(){timer=null;void flush();},0);}
  async function emergency(batch,error){
    const latest=new Map(batch);for(const pair of pending)latest.set(pair[0],pair[1]);
    let saved=0,failed=[];
    for(const pair of latest){try{if(pair[1]===null)storage.removeItem(pair[0]);else storage.setItem(pair[0],pair[1]);saved++;}catch(error){failed.push(pair[0]);}}
    try{storage.setItem(EMERGENCY_PREFIX+owner,String(Date.now()));}catch{}
    if(overlay.has(v3Key))cleanupLegacyLocal();
    degraded=true;state.emergency=true;state.mode='degraded-localstorage';state.lastError=String(error&&error.message||error);
    state.errors.push('write:'+state.lastError);pending.clear();
    notify({message:'浏览器大容量缓存写入失败，已改用本地降级保存，请导出备份并释放存储空间。',keys:Array.from(latest.keys()),failed:failed,saved:saved,savedAll:failed.length===0,error:state.lastError});
  }
  async function flush(){
    if(flushing){try{await flushing;}catch{}return;}
    if(!pending.size||degraded)return;
    const batch=Array.from(pending);pending.clear();state.pending=0;
    flushing=(async function(){
      try{
        const tx=db.transaction(WS,'readwrite'),store=tx.objectStore(WS);
        for(const pair of batch){if(pair[1]===null)store.delete(pair[0]);else store.put({value:pair[1],savedAt:Date.now()},pair[0]);}
        await txDone(tx);retryLeft=1;cleanupLegacyLocal();
      }catch(error){
        for(const pair of batch)if(!pending.has(pair[0]))pending.set(pair[0],pair[1]);
        state.pending=pending.size;
        if(retryLeft>0){retryLeft-=1;if(!timer)timer=setTimeout(function(){timer=null;void flush();},300);return;}
        await emergency(batch,error);
      }
    })().finally(function(){flushing=null;});
    await flushing;
    if(pending.size&&!timer&&!degraded)schedule();
  }
  const facade={
    large:true,mode:'indexeddb',
    getItem:function(key){if(managed(key)){if(overlay.has(key))return overlay.get(key);return storage.getItem(key);}return storage.getItem(key);},
    setItem:function(key,value){value=String(value);if(!managed(key))return storage.setItem(key,value);if(degraded){storage.setItem(key,value);overlay.set(key,value);return;}overlay.set(key,value);pending.set(key,value);state.pending=pending.size;schedule();},
    removeItem:function(key){if(!managed(key))return storage.removeItem(key);if(degraded){storage.removeItem(key);overlay.delete(key);return;}overlay.delete(key);pending.set(key,null);state.pending=pending.size;schedule();},
    get length(){let count=0;try{for(let i=0;i<storage.length;i++)if(!managed(storage.key(i)))count++;}catch{}count+=overlay.size;return count;},
    key:function(index){const keys=[];try{for(let i=0;i<storage.length;i++){const key=storage.key(i);if(!managed(key))keys.push(key);}}catch{}for(const key of overlay.keys())if(keys.indexOf(key)===-1)keys.push(key);return keys[index]===undefined?null:keys[index];},
    flush:flush,
    status:function(){return Object.assign({},state,{pending:pending.size,mode:degraded?'degraded-localstorage':'indexeddb'});},
    async getCache(key){try{const rec=await requestResult(db.transaction(CACHE,'readonly').objectStore(CACHE).get(key));return rec&&Object.prototype.hasOwnProperty.call(rec,'value')?rec:null;}catch{return null;}},
    async setCache(key,value){try{const tx=db.transaction(CACHE,'readwrite');tx.objectStore(CACHE).put({value:value,savedAt:Date.now()},key);await txDone(tx);return true;}catch{return false;}},
    async deleteCache(key){try{const tx=db.transaction(CACHE,'readwrite');tx.objectStore(CACHE).delete(key);await txDone(tx);return true;}catch{return false;}},
    async clearCache(prefix){try{const tx=db.transaction(CACHE,'readwrite'),store=tx.objectStore(CACHE),keys=await requestResult(store.getAllKeys());for(const key of keys)if(typeof prefix!=='string'||String(key).indexOf(prefix)===0)store.delete(key);await txDone(tx);return keys.length;}catch{return 0;}},
    async pruneCache(prefix,maxEntries=8){
      try{
        const readTx=db.transaction(CACHE,'readonly'),readStore=readTx.objectStore(CACHE);
        const [keys,values]=await Promise.all([requestResult(readStore.getAllKeys()),requestResult(readStore.getAll())]);
        const rows=keys.map((key,index)=>({key,value:values[index]})).filter(row=>typeof prefix!=='string'||String(row.key).indexOf(prefix)===0).sort((a,b)=>((b.value&&b.value.savedAt)||0)-((a.value&&a.value.savedAt)||0));
        const drop=rows.slice(Math.max(0,maxEntries));if(!drop.length)return 0;
        const tx=db.transaction(CACHE,'readwrite'),store=tx.objectStore(CACHE);for(const row of drop)store.delete(row.key);await txDone(tx);return drop.length;
      }catch{return 0;}
    }
  };
  if(root.addEventListener){root.addEventListener('pagehide',function(){if(pending.size)void flush();});}
  return facade;
}
return {open:open};
});