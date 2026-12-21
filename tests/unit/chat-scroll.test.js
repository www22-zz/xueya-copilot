'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {create}=require('../../frontend/js/ui/chat-scroll.js');

function makeItem(id,top,height=80){
  return{id,top,height,dataset:{messageId:id},getBoundingClientRect(){return{top:top-container.scrollTop,bottom:top+height-container.scrollTop};}};
}
let container;
function makeContainer({height=200,scrollHeight=1200,scrollTop=0,dataset={sessionId:'s1'}}={}){
  const listeners=new Map();
  container={
    dataset:{...dataset},clientHeight:height,scrollHeight,scrollTop,
    items:[],
    addEventListener(type,fn){(listeners.get(type)||listeners.set(type,[]).get(type)).push(fn);},
    removeEventListener(type,fn){listeners.set(type,(listeners.get(type)||[]).filter(item=>item!==fn));},
    querySelectorAll(){return this.items;},
    getBoundingClientRect(){return{top:0,bottom:this.clientHeight};},
    fire(type,event={}){for(const fn of listeners.get(type)||[])fn({target:this,...event});},
  };
  return container;
}
function item(id,top,height){const value=makeItem(id,top,height);container.items.push(value);return value;}
globalThis.requestAnimationFrame=fn=>{fn();return 1;};
globalThis.cancelAnimationFrame=()=>{};

test('startAnswer anchors the answer start near the container top and never follows the tail',()=>{
  const el=makeContainer({scrollHeight:1500});const answer=item('a1',900);
  const controller=create({getContainer:()=>el,topOffset:12});
  controller.bind(el);controller.startAnswer('a1','s1');
  assert.equal(el.scrollTop,888);
  assert.equal(controller.getState().mode,'anchored');
  el.scrollHeight=2600;controller.contentChanged();
  assert.equal(el.scrollTop,888,'answer growth below the start must not scroll to the bottom');
});

test('short answer follows only until its start reaches the top anchor, then locks',()=>{
  const el=makeContainer({scrollHeight:1000});const answer=item('a1',900);
  const controller=create({getContainer:()=>el,topOffset:12});
  controller.bind(el);controller.startAnswer('a1','s1');
  assert.equal(el.scrollTop,800,'clamped to max while the answer is shorter than the viewport');
  assert.equal(controller.getState().mode,'anchoring');
  el.scrollHeight=1100;controller.contentChanged(); // max=900, target=888 is reachable
  assert.equal(el.scrollTop,888);assert.equal(controller.getState().mode,'anchored');
  el.scrollHeight=1900;controller.contentChanged();
  assert.equal(el.scrollTop,888,'after reaching the top anchor, further growth does not move the view');
});

test('programmatic scroll events are not mistaken for user takeover, while real scroll events are',()=>{
  const el=makeContainer({scrollHeight:1500});item('a1',900);
  const controller=create({getContainer:()=>el,topOffset:12});
  controller.bind(el);controller.startAnswer('a1','s1');
  assert.equal(el.scrollTop,888);
  el.fire('scroll'); // matching write
  assert.equal(controller.getState().mode,'anchored');
  el.scrollTop=300;el.fire('scroll');
  assert.equal(controller.getState().mode,'free');
  el.scrollHeight=2500;controller.contentChanged();
  assert.equal(el.scrollTop,300,'user scroll wins over later content updates');
});

test('wheel, touch, keyboard and scrollbar-like pointer interactions immediately release control',()=>{
  for(const [name,event] of [
    ['wheel',{deltaY:-12}],
    ['touchstart',{touches:[{clientY:100}]}],
    ['pointerdown',{}],
  ]){
    const el=makeContainer({scrollHeight:1500});item('a1',900);
    const controller=create({getContainer:()=>el,topOffset:12});
    controller.bind(el);controller.startAnswer('a1','s1');
    if(name==='touchstart'){el.fire('touchstart',event);el.fire('touchmove',{touches:[{clientY:140}]});}
    else el.fire(name,event);
    assert.equal(controller.getState().mode,'free',name);
    el.scrollHeight=2400;controller.contentChanged();
    assert.equal(el.scrollTop,888,name+' must freeze position');
    controller.destroy();
  }
  const el=makeContainer({scrollHeight:1500});item('a1',900);
  const controller=create({getContainer:()=>el,topOffset:12});
  controller.bind(el);controller.startAnswer('a1','s1');
  el.fire('keydown',{key:'PageUp'});
  assert.equal(controller.getState().mode,'free');
});

test('render captures a message id and viewport offset and restores it after DOM replacement',()=>{
  const el=makeContainer({scrollHeight:1600,scrollTop:250});
  item('m1',200,80);item('m2',700,200);
  const controller=create({getContainer:()=>el});
  controller.bind(el);
  const snapshot=controller.beforeRender({sessionId:'s1'});
  assert.deepEqual(snapshot.anchor,{id:'m1',offset:-50});
  container.items=[];
  item('m1',260,80);item('m2',760,200);
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,310,'same message and relative viewport offset are restored');
});

test('suggestions or final render after user scrolled keep the reading position instead of jumping to bottom',()=>{
  const el=makeContainer({scrollHeight:2000,scrollTop:150});
  item('m1',100,90);item('m2',400,90);
  const controller=create({getContainer:()=>el});
  controller.bind(el);
  // User is reading m2 at 250px from the viewport top.
  controller.beforeRender({sessionId:'s1'});
  container.items=[];
  item('m1',100,90);item('m2',400,90);
  // Simulate appended suggestion chips changing scrollHeight only below the reader.
  el.scrollHeight=2500;
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,150);
  assert.ok(el.scrollTop<el.scrollHeight-el.clientHeight,'never forced to bottom');
});

test('first render with no container goes to the bottom once, then keeps the reading position',()=>{
  let el=null;
  const controller=create({getContainer:()=>el});
  const snapshot=controller.beforeRender({sessionId:'s1'});
  assert.equal(snapshot.hadContainer,false);
  el=makeContainer({scrollHeight:1500,scrollTop:0,dataset:{sessionId:'s1'}});
  item('m1',100,80);item('m2',900,200);
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,1300,'first render scrolls to the bottom');
  el.scrollTop=400;el.fire('scroll');
  controller.beforeRender({sessionId:'s1'});
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,400,'subsequent renders preserve the reading position instead of resetting to 0');
});

test('session switch restores each session saved position or falls back to the bottom',()=>{
  let el=makeContainer({scrollHeight:1500,scrollTop:300,dataset:{sessionId:'s1'}});
  item('m1',900,200);
  const controller=create({getContainer:()=>el});
  controller.bind(el);
  controller.beforeRender({sessionId:'s1'});
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,300,'s1 starts at its saved position');
  controller.beforeRender({sessionId:'s2'});
  el=makeContainer({scrollHeight:500,scrollTop:0,dataset:{sessionId:'s2'}});
  controller.afterRender({sessionId:'s2'});
  assert.equal(el.scrollTop,300,'a new session without a saved position goes to the bottom');
  el.scrollTop=120;el.fire('scroll');
  controller.beforeRender({sessionId:'s1'});
  el=makeContainer({scrollHeight:1500,scrollTop:0,dataset:{sessionId:'s1'}});
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,300,'s1 restores its saved position');
  controller.beforeRender({sessionId:'s2'});
  el=makeContainer({scrollHeight:500,scrollTop:0,dataset:{sessionId:'s2'}});
  controller.afterRender({sessionId:'s2'});
  assert.equal(el.scrollTop,120,'s2 restores its saved position');
});

test('leaving and returning to the ask view restores the saved reading position',()=>{
  let el=makeContainer({scrollHeight:1500,scrollTop:450,dataset:{sessionId:'s1'}});
  item('m1',900,200);
  const controller=create({getContainer:()=>el});
  controller.bind(el);
  controller.beforeRender({sessionId:'s1'});
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,450);
  // Leave the ask view: the old container still exists in beforeRender, then the
  // route replaces #spaceContent so afterRender sees no chat container.
  controller.beforeRender({sessionId:'s1'});
  el=null;
  controller.afterRender({sessionId:'s1'});
  // Return to ask: beforeRender runs while no container exists yet, then the
  // fresh thread starts at scrollTop 0 and must restore the saved position.
  controller.beforeRender({sessionId:'s1'});
  el=makeContainer({scrollHeight:1500,scrollTop:0,dataset:{sessionId:'s1'}});
  item('m1',900,200);
  controller.afterRender({sessionId:'s1'});
  assert.equal(el.scrollTop,450,'returning restores the saved position instead of writing scrollTop 0');
});

test('session switch uses independent state and jump-to-latest follows only after explicit click',()=>{
  const el=makeContainer({scrollHeight:1500,scrollTop:100});
  item('m1',100,80);item('a1',900,80);
  const controller=create({getContainer:()=>el});
  controller.bind(el);controller.startAnswer('a1','s1');
  assert.equal(controller.getState().mode,'anchored');
  controller.beforeRender({sessionId:'s2'});
  el.dataset.sessionId='s2';el.scrollTop=0;el.scrollHeight=500;
  controller.afterRender({sessionId:'s2'});
  assert.equal(controller.getState().mode,'free');
  assert.equal(controller.getState().activeId,null);
  el.scrollHeight=1500;
  controller.startAnswer('a1','s2');
  assert.equal(controller.getState().mode,'anchored');
  el.scrollHeight=3000;controller.jumpToLatest();
  assert.equal(controller.getState().mode,'follow');
  assert.equal(el.scrollTop,2800);
  el.scrollHeight=3400;controller.contentChanged();
  assert.equal(el.scrollTop,3200,'explicit jump may follow until the user scrolls');
  el.fire('wheel',{deltaY:-10});
  assert.equal(controller.getState().mode,'free');
  el.scrollHeight=3800;controller.contentChanged();
  assert.equal(el.scrollTop,3200,'user scrolling ends follow mode');
  controller.finishAnswer('a1');
  assert.equal(controller.getState().streaming,false);
});
