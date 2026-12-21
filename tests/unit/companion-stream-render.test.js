'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const SOURCE=fs.readFileSync(path.resolve(__dirname,'../../frontend/js/study-companion.js'),'utf8');
const STORAGE_KEY='study-companion-v1:chat:course-default';

function makeElement(tag){
  const el={
    tagName:String(tag).toUpperCase(),dataset:{},style:{},attributes:{},children:[],
    hidden:false,className:'',textContent:'',innerHTML:'',value:'',disabled:false,
    offsetWidth:80,parentNode:null,removed:false,listeners:new Map(),
    onclick:null,onsubmit:null,oninput:null,onkeydown:null,onpointerdown:null,
    setAttribute(name,value){this.attributes[name]=String(value);},
    getAttribute(name){return this.attributes[name];},
    addEventListener(type,fn){const list=this.listeners.get(type)||[];list.push(fn);this.listeners.set(type,list);},
    removeEventListener(type,fn){this.listeners.set(type,(this.listeners.get(type)||[]).filter(item=>item!==fn));},
    append(child){this.children.push(child);child.parentNode=this;},
    remove(){this.removed=true;if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(item=>item!==this);},
    focus(){},
    requestSubmit(){return this.onsubmit?.({preventDefault(){}});},
    getBoundingClientRect(){return{left:100,top:500,right:180,bottom:580,width:80,height:80,x:100,y:500};},
    contains(node){return node===this||this.children.includes(node);},
    querySelector(){return null;},
    querySelectorAll(){return [];},
    closest(){return null;},
    setPointerCapture(){},
  };
  return el;
}

function answerMarkup(inner){
  const openTag='<div data-companion-answer>';
  const start=inner.indexOf(openTag);
  if(start<0)return null;
  let depth=1;
  const tags=/<div\b[^>]*>|<\/div>/g;
  tags.lastIndex=start+openTag.length;
  let match;
  while((match=tags.exec(inner))){
    depth+=match[0].startsWith('</')?-1:1;
    if(depth===0)return inner.slice(start+openTag.length,match.index);
  }
  return inner.slice(start+openTag.length);
}

function makeArticle(id,initialHtml){
  const article=makeElement('article');
  article.dataset.messageId=id;
  const body=makeElement('div');
  let html=initialHtml||'';
  body.writes=0;
  Object.defineProperty(body,'innerHTML',{
    get(){return html;},
    set(value){html=String(value);body.writes+=1;},
  });
  article._body=body;
  article.querySelector=selector=>selector==='[data-companion-answer]'?body:null;
  article.closest=selector=>selector==='[data-message-id]'?article:null;
  return article;
}

function parseArticles(html){
  const articles=[];
  const pattern=/<article\b[^>]*\bdata-message-id="([^"]*)"[^>]*>([\s\S]*?)<\/article>/g;
  let match;
  while((match=pattern.exec(html))){
    articles.push(makeArticle(match[1],answerMarkup(match[2])||''));
  }
  return articles;
}

function createHarness({stored,ask}={}){
  const storageData=new Map();
  const storage={
    getItem:key=>storageData.has(key)?storageData.get(key):null,
    setItem:(key,value)=>storageData.set(key,String(value)),
    removeItem:key=>storageData.delete(key),
  };
  if(stored!==undefined)storage.setItem(STORAGE_KEY,JSON.stringify(stored));

  const list=makeElement('div');
  list._articles=[];
  list.draws=0;
  list.contains=node=>node===list||list._articles.includes(node);
  let listHtml='';
  Object.defineProperty(list,'innerHTML',{
    get(){return listHtml;},
    set(value){listHtml=String(value);list.draws+=1;list._articles=parseArticles(listHtml);},
  });

  const tabs=['chat','today'].map(name=>{const tab=makeElement('button');tab.dataset.companionTab=name;return tab;});
  const root=makeElement('aside');
  const stubs=new Map();
  root.messageLookups=0;
  root.querySelector=selector=>{
    if(selector==='[data-companion-messages]')return list;
    if(!stubs.has(selector))stubs.set(selector,makeElement('div'));
    return stubs.get(selector);
  };
  root.querySelectorAll=selector=>{
    if(selector==='[data-message-id]'){root.messageLookups+=1;return list._articles;}
    if(selector==='[data-companion-tab]')return tabs;
    return [];
  };
  const document={
    createElement:tag=>tag==='aside'?root:makeElement(tag),
    getElementById:()=>null,
    body:{children:[],append(node){this.children.push(node);node.parentNode=this;}},
  };

  const scrollState={canJumpToLatest:false};
  const scrollCalls={contentChanged:0,starts:[],finishes:[],before:0,after:0,refresh:0,jump:0,destroyed:0};
  const scroll={
    beforeRender(){scrollCalls.before+=1;},
    afterRender(){scrollCalls.after+=1;},
    startAnswer(id,course){scrollCalls.starts.push([id,course]);},
    finishAnswer(id){scrollCalls.finishes.push(id);},
    contentChanged(){scrollCalls.contentChanged+=1;},
    refresh(){scrollCalls.refresh+=1;},
    jumpToLatest(){scrollCalls.jump+=1;},
    getState(){return{canJumpToLatest:scrollState.canJumpToLatest,mode:'free'};},
    destroy(){scrollCalls.destroyed+=1;},
  };
  const window={
    XueyaWorkspaceStorage:storage,
    XueyaChatScroll:{create(){return scroll;}},
    addEventListener(){},
    removeEventListener(){},
  };
  const frames=[];
  const canceled=[];
  let nextFrame=1,uuid=0;
  const requestAnimationFrame=callback=>{
    const frame={id:nextFrame++,callback,canceled:false};
    frames.push(frame);
    return frame.id;
  };
  const cancelAnimationFrame=id=>{
    canceled.push(id);
    const frame=frames.find(item=>item.id===id);
    if(frame)frame.canceled=true;
  };
  const sandbox={
    window,document,storage,innerWidth:1200,innerHeight:800,
    requestAnimationFrame,cancelAnimationFrame,setTimeout,clearTimeout,AbortController,
    crypto:{randomUUID:()=>'companion-test-'+(++uuid)},
  };
  vm.runInNewContext(SOURCE,sandbox,{filename:'study-companion.js'});
  const dispatching=[];
  const companion=sandbox.window.XueyaStudyCompanion.mount({
    ask:(question,options)=>{
      dispatching.push({question,options});
      return ask?ask(question,options):Promise.resolve({answer:'好的。',status:'ok',answerStatus:'answered',route:'general',engine:'general-chat',sources:[],links:[]});
    },
    getCourseId:()=>'course-default',
    getBusy:()=>false,
    navigate:()=>{},
  });
  while(frames.length)flushNextFrame(frames);
  canceled.length=0;
  const input=root.querySelector('[data-companion-input]');
  const form=root.querySelector('[data-companion-form]');
  const send=question=>{input.value=question;return form.requestSubmit();};
  return{companion,root,list,storage,document,window,scroll,scrollState,scrollCalls,frames,canceled,input,form,send,dispatching};
}

function flushNextFrame(frames){
  const frame=frames.shift();
  assert.ok(frame,'expected a scheduled animation frame');
  frame.callback();
  return frame;
}

test('companion history payload is clipped to the newest bounded context without mutating stored rows',async()=>{
  const stored=Array.from({length:12},(_,index)=>({
    id:'m'+index,role:index%2===0?'user':'assistant',text:'msg-'+index+'-'+'汉'.repeat(5000),
  }));
  stored.push({id:'failed',role:'assistant',text:'失败回答',failed:true});
  const originalTexts=stored.map(row=>row.text);
  const harness=createHarness({stored});
  await harness.send('继续说说');
  assert.equal(harness.dispatching.length,1);
  const history=harness.dispatching[0].options.history;
  assert.equal(history.length,4);
  assert.deepEqual(Array.from(history,item=>item.content.match(/^msg-\d+-/)[0]),['msg-8-','msg-9-','msg-10-','msg-11-']);
  assert.ok(history.every(item=>item.content.length<=4000));
  assert.equal(history.reduce((total,item)=>total+item.content.length,0),16000);
  assert.ok(history.at(-1).content.startsWith('msg-11-'));
  assert.equal(history.some(item=>item.content==='失败回答'),false);
  const saved=JSON.parse(harness.storage.getItem(STORAGE_KEY));
  for(let index=0;index<12;index++)assert.equal(saved.find(row=>row.id==='m'+index).text,originalTexts[index]);
  harness.companion.destroy();
});

test('streaming paints coalesce per animation frame, reuse the answer article and keep final state authoritative',async()=>{
  let captured;
  let resolveAsk;
  const harness=createHarness({
    ask:(question,options)=>{
      captured={question,options};
      options.onUpdate({answer:'片段1'});
      options.onUpdate({answer:'片段2'});
      options.onUpdate({answer:'片段3'});
      return new Promise(resolve=>{resolveAsk=resolve;});
    },
  });
  const pending=harness.send('解释链表');
  const isPaint=frame=>String(frame.callback).includes('paintStreamingAnswer');
  const drainNonPaint=()=>{for(let i=harness.frames.length-1;i>=0;i--){if(!isPaint(harness.frames[i])){const [f]=harness.frames.splice(i,1);f.callback();}}};
  drainNonPaint();
  assert.equal(harness.frames.length,1,'multiple updates in one frame schedule one paint');
  assert.equal(harness.list._articles.length,2);
  assert.equal(harness.list._articles[1]._body.writes,0,'no synchronous paint before the frame');
  assert.equal(harness.scrollCalls.contentChanged,0);
  assert.equal(harness.root.messageLookups,0);

  harness.scrollState.canJumpToLatest=true;
  flushNextFrame(harness.frames);
  const answerBody=harness.list._articles[1]._body;
  assert.equal(answerBody.writes,1);
  assert.match(answerBody.innerHTML,/片段3/);
  assert.equal(harness.root.messageLookups,1);
  assert.equal(harness.scrollCalls.contentChanged,1);
  assert.equal(harness.root.querySelector('[data-companion-scroll-bottom]').hidden,false);

  harness.scrollState.canJumpToLatest=false;
  captured.options.onUpdate({answer:'片段4'});
  captured.options.onUpdate({answer:'片段5'});
  assert.equal(harness.frames.length,1,'a new frame is scheduled after the previous paint');
  flushNextFrame(harness.frames);
  assert.equal(answerBody.writes,2);
  assert.match(answerBody.innerHTML,/片段5/);
  assert.equal(harness.root.messageLookups,1,'the article lookup is cached across streaming paints');
  assert.equal(harness.scrollCalls.contentChanged,2);
  assert.equal(harness.root.querySelector('[data-companion-scroll-bottom]').hidden,true);

  captured.options.onUpdate({answer:'片段6'});
  const staleFrame=harness.frames.pop();
  assert.ok(staleFrame);
  resolveAsk({answer:'最终回答',status:'ok',answerStatus:'answered',route:'general',engine:'general-chat',sources:[],links:[]});
  await pending;
  assert.ok(harness.canceled.includes(staleFrame.id),'final render cancels the pending coalesced paint');
  const finalArticles=harness.list._articles;
  assert.equal(finalArticles.length,2);
  assert.match(finalArticles[1]._body.innerHTML,/最终回答/);
  const writesBeforeStale=finalArticles[1]._body.writes;
  staleFrame.callback();
  assert.equal(finalArticles[1]._body.writes,writesBeforeStale,'a stale frame callback must not repaint');
  assert.match(finalArticles[1]._body.innerHTML,/最终回答/);
  harness.companion.destroy();
});

test('destroy cancels a scheduled streaming paint and stale callbacks are inert',()=>{
  let captured;
  const harness=createHarness({
    ask:(question,options)=>{
      captured={question,options};
      options.onUpdate({answer:'还没画完'});
      return new Promise(()=>{});
    },
  });
  harness.send('解释队列');
  const staleFrame=harness.frames.shift();
  assert.ok(staleFrame);
  const body=harness.list._articles.at(-1)._body;
  const drawsBeforeDestroy=harness.list.draws;
  harness.companion.destroy();
  assert.ok(harness.canceled.includes(staleFrame.id));
  assert.equal(harness.root.removed,true);
  assert.equal(captured.options.signal.aborted,true);
  staleFrame.callback();
  assert.equal(body.writes,0);
  assert.equal(harness.list.draws,drawsBeforeDestroy,'the stale callback does not trigger a render');
});

test('stale, cancelled and failed fallback results stay failed and keep notices visible',async()=>{
  const results=[
    {answer:'资料已更新，本次回答未能完成，请重新提问。',status:'stale',answerStatus:'stale',failed:true,
      route:'general',engine:'general-chat',reason:'STALE_EVIDENCE',
      notices:[{code:'STALE_SOURCE',message:'资料版本已变化'}]},
    {answer:'回答已取消，不会自动重试。',status:'cancelled',answerStatus:'cancelled',failed:true,
      route:'general',engine:'general-chat',notices:[{code:'CANCELLED',message:'请求已取消'}]},
    {answer:'这次回答没有完成，请检查服务设置后再试。',failed:true,route:'general',engine:'回答未完成',
      notices:[{code:'STREAM_INTERRUPTED',message:'连接中断，回答未完成'}]},
  ];
  const harness=createHarness({ask:async()=>results.shift()});

  await harness.send('问题一');
  let saved=JSON.parse(harness.storage.getItem(STORAGE_KEY));
  let answer=saved.at(-1);
  assert.equal(answer.answerStatus,'stale');
  assert.equal(answer.status,'stale');
  assert.equal(answer.failed,true);
  assert.equal(answer.reason,'STALE_EVIDENCE');
  assert.deepEqual(answer.notices,[{code:'STALE_SOURCE',message:'资料版本已变化'}]);
  assert.match(harness.list.innerHTML,/资料版本已变化/);

  await harness.send('问题二');
  saved=JSON.parse(harness.storage.getItem(STORAGE_KEY));
  answer=saved.at(-1);
  assert.equal(answer.answerStatus,'cancelled');
  assert.equal(answer.status,'cancelled');
  assert.equal(answer.failed,true);
  assert.equal(answer.text,'回答已取消，不会自动重试。');
  assert.match(harness.list.innerHTML,/请求已取消/);

  await harness.send('问题三');
  saved=JSON.parse(harness.storage.getItem(STORAGE_KEY));
  answer=saved.at(-1);
  assert.equal(answer.answerStatus,'unavailable');
  assert.equal(answer.failed,true);
  assert.match(harness.list.innerHTML,/连接中断，回答未完成/);
  harness.companion.destroy();
});
