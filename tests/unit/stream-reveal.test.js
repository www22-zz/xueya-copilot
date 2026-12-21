'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {createStreamReveal}=require('../../frontend/js/services/chat-service.js');

function fakeClock(){
  let now=0,nextId=0;const timers=new Map();
  return{
    now:()=>now,
    setTimeout(fn,ms){const id=++nextId;timers.set(id,{id,at:now+Math.max(0,Number(ms)||0),fn});return id;},
    clearTimeout(id){timers.delete(id);},
    pending(){return timers.size;},
    step(){if(!timers.size)return false;const item=[...timers.values()].sort((a,b)=>a.at-b.at||a.id-b.id)[0];timers.delete(item.id);now=Math.max(now,item.at);item.fn();return true;},
    run(){let guard=0;while(this.step()){if(++guard>10000)throw new Error('timer loop');}}
  };
}

test('stream reveal paces a large burst instead of dumping it in one frame',async()=>{
  const clock=fakeClock(),frames=[];
  const reveal=createStreamReveal({onFrame:text=>frames.push(text),baseCps:100,maxCps:200,freeBacklog:0,intervalMs:50,setTimeoutImpl:clock.setTimeout,clearTimeoutImpl:clock.clearTimeout,now:clock.now});
  const target='冒泡排序'.repeat(50);
  reveal.setTarget(target);
  assert.equal(reveal.text,'');
  assert.equal(frames.length,0);
  clock.step();
  assert.ok(frames.length===1);
  assert.ok(frames[0].length>=1&&frames[0].length<=10,'first frame should be paced');
  clock.run();
  assert.equal(reveal.text,target);
  assert.ok(frames.length>10,'answer should be revealed across many paints');
  assert.equal(frames.at(-1),target);
});

test('stream reveal drains appended chunks to the final target and preserves ordering',async()=>{
  const clock=fakeClock(),frames=[];
  const reveal=createStreamReveal({onFrame:text=>frames.push(text),baseCps:80,maxCps:200,freeBacklog:40,intervalMs:50,setTimeoutImpl:clock.setTimeout,clearTimeoutImpl:clock.clearTimeout,now:clock.now});
  reveal.setTarget('第一段');
  clock.step();
  reveal.setTarget('第一段\n第二段继续流式内容');
  const drained=reveal.drain();
  clock.run();
  assert.equal(await drained,'第一段\n第二段继续流式内容');
  assert.equal(reveal.text,'第一段\n第二段继续流式内容');
  for(let i=1;i<frames.length;i++)assert.ok(frames[i].startsWith(frames[i-1]),'visible text must grow monotonically');
});

test('stream reveal resets when the target is replaced by a reset event',async()=>{
  const clock=fakeClock(),frames=[];
  const reveal=createStreamReveal({onFrame:text=>frames.push(text),baseCps:100,maxCps:200,freeBacklog:0,intervalMs:50,setTimeoutImpl:clock.setTimeout,clearTimeoutImpl:clock.clearTimeout,now:clock.now});
  reveal.setTarget('旧内容'.repeat(10));
  clock.step();
  assert.ok(reveal.text.length>0);
  reveal.setTarget('新');
  assert.equal(reveal.text,'');
  clock.run();
  assert.equal(reveal.text,'新');
});

test('stream reveal honours reduced motion and cancellation',async()=>{
  const clock=fakeClock(),frames=[];
  const instant=createStreamReveal({onFrame:text=>frames.push(text),reducedMotion:true,setTimeoutImpl:clock.setTimeout,clearTimeoutImpl:clock.clearTimeout,now:clock.now});
  instant.setTarget('立即显示');
  assert.deepEqual(frames,['立即显示']);
  assert.equal(instant.text,'立即显示');
  const controller=new AbortController();
  const reveal=createStreamReveal({onFrame:()=>{},baseCps:20,maxCps:20,freeBacklog:0,intervalMs:50,setTimeoutImpl:clock.setTimeout,clearTimeoutImpl:clock.clearTimeout,now:clock.now});
  reveal.setTarget('很长的流式回答'.repeat(20));
  const pending=reveal.drain(controller.signal);
  controller.abort();
  await assert.rejects(pending);
  reveal.cancel();
  assert.equal(clock.pending(),0);
});
