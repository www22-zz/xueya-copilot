const test=require('node:test');
const assert=require('node:assert/strict');
const {createChatService}=require('../../frontend/js/services/chat-service.js');

test('P0 stream failure drops unverified client hits and maps API_BUSY',async()=>{
  const clientHit={id:'client-only-hit',title:'无关客户端命中',quote:'无关内容',location:'x'};
  const service=createChatService({fetchImpl:async()=>{throw Object.assign(new Error('API_BUSY'),{code:'API_BUSY'});}});
  const result=await service.stream({question:'什么是迪杰斯特拉算法',sources:[clientHit]},{workflow:true});
  assert.equal(result.answerStatus,'unavailable');
  assert.equal(result.reason,'API_BUSY');
  assert.deepEqual(result.sources,[]);
  assert.match(result.answer,/繁忙/);
  assert.equal(result.answer.includes('相关资料保留在下方'),false);
  assert.ok(result.notices.some(n=>n.code==='API_BUSY'));
});

test('P0 SSE error before content gives timeout message and no citations/retry',async()=>{
  const stream='data: '+JSON.stringify({type:'error',error:'AI_TIMEOUT'})+'\n\n';
  const bytes=new TextEncoder().encode(stream);
  const body=new ReadableStream({start(c){c.enqueue(bytes);c.close();}});
  const clientHit={id:'client-only-hit',quote:'无关内容'};
  const service=createChatService({fetchImpl:async()=>new Response(body,{headers:{'Content-Type':'text/event-stream'}})});
  const result=await service.stream({question:'什么是迪杰斯特拉算法',sources:[clientHit]},{workflow:true});
  assert.equal(result.answerStatus,'unavailable');
  assert.equal(result.reason,'AI_TIMEOUT');
  assert.deepEqual(result.sources,[]);
  assert.match(result.answer,/超时/);
  assert.equal(result.failed,true);
});
