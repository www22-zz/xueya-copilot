const test=require('node:test');
const assert=require('node:assert/strict');
const {createPracticeClient}=require('../../frontend/js/services/practice-client.js');

test('cache-first practice initialization renders the cached bank before revalidation and avoids repeated auth checks',async()=>{
  const cache=new Map(),storage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v)};
  const cachedQuestions=Array.from({length:100},(_,i)=>({id:'h'+i,category:'hot100',bankSource:'algorithm'}))
    .concat(Array.from({length:300},(_,i)=>({id:'e'+i,category:'exam408',bankSource:'exam408'})));
  cache.set('xueya-practice-bank:u1:workspace-v1',JSON.stringify({version:'cached-v1',questions:cachedQuestions}));
  const requests=[];
  const service=createPracticeClient({accountId:'u1',workspaceMode:true,storage,request:async(path)=>{
    requests.push(path);
    if(path==='/api/account/status')return {ok:true,username:'u1',configured:true,authenticated:true};
    if(path==='/api/platform/bootstrap')return {ok:true,token:'controlled'};
    if(path==='/api/practice/state')return {ok:true,statuses:{},notes:{},serverSeq:7};
    throw new Error('unexpected request '+path);
  }});
  const result=await service.initialize({cacheFirst:true});
  assert.equal(result.version,'cached-v1');
  assert.equal(service.bank().length,400,'cached bank is visible before the network returns');
  await new Promise(resolve=>setTimeout(resolve,15));
  assert.equal(service.version,'cached-v1','background revalidation refreshes state without re-downloading the 1MB bank');
  assert.equal(service.state().serverSeq,7);
  assert.equal(requests.includes('/api/practice/bank?source=workspace'),false);
  const statusCalls=requests.filter(path=>path==='/api/account/status').length;
  assert.equal(statusCalls,1);
  await service.refreshState();
  assert.equal(requests.filter(path=>path==='/api/account/status').length,statusCalls,'verified auth is reused within the polling window');
  assert.equal(requests.filter(path=>path==='/api/practice/state').length,2);
});
