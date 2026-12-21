/* Shared reading-position controller for the main chat thread and Xiaoya.
   A new answer may be anchored to the top of its scroll container once; after
   that the controller never chases the growing tail or overrides user scroll.
   Renders capture a message id + viewport offset and restore it afterwards. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.XueyaChatScroll=api;})(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
  const now=()=>globalThis.performance?.now?.()||Date.now();
  const SCROLL_KEYS=new Set(['PageUp','PageDown','ArrowUp','ArrowDown','Home','End',' ','Spacebar']);

  function create({getContainer,itemSelector='[data-message-id]',topOffset=12,bottomThreshold=24,onChange=()=>{}}={}){
    let container=null,bound=null,mode='free',activeId=null,streaming=false,sessionId=null;
    let renderSnapshot=null,positionRaf=null,destroyed=false,touchY=null,resizeObserver=null,lastWriteAt=0;
    const savedPositions=new Map(),recentWrites=[];

    function notify(){if(destroyed)return;try{onChange(state());}catch{}}
    function state(){
      const distance=container?Math.max(0,container.scrollHeight-container.scrollTop-container.clientHeight):0;
      return{mode,activeId,streaming,sessionId,nearBottom:distance<=bottomThreshold,distanceFromBottom:distance,canJumpToLatest:Boolean(container&&mode!=='follow'&&distance>bottomThreshold)};
    }
    function maxScroll(){return container?Math.max(0,container.scrollHeight-container.clientHeight):0;}
    function findItem(id){if(!container||id==null)return null;return [...container.querySelectorAll(itemSelector)].find(el=>el.dataset.messageId===String(id))||null;}
    function contentTop(el){return el.getBoundingClientRect().top-container.getBoundingClientRect().top+container.scrollTop;}
    function cancelPosition(){if(positionRaf!==null){cancelAnimationFrame(positionRaf);positionRaf=null;}}
    function writeScroll(value){
      if(!container)return;
      const target=clamp(value,0,maxScroll());
      if(Math.abs(container.scrollTop-target)<=0.5)return;
      container.scrollTop=target;
      // Remember the actual (possibly browser-clamped/rounded) value so its
      // asynchronous scroll event is not mistaken for user takeover.
      const at=now();
      lastWriteAt=at;
      recentWrites.push({value:container.scrollTop,at});
      if(recentWrites.length>8)recentWrites.shift();
    }
    function isProgrammaticScroll(value){
      const at=now();
      while(recentWrites.length&&at-recentWrites[0].at>350)recentWrites.shift();
      if(recentWrites.some(entry=>Math.abs(value-entry.value)<=1.5))return true;
      // A layout/font/style update right after our write can lower the maximum
      // scrollTop and make the browser clamp it; the resulting scroll event is
      // still ours when it lands at the current maximum.
      return Boolean(lastWriteAt&&at-lastWriteAt<350&&Math.abs(value-maxScroll())<=2);
    }
    function markFree(notifyEvenIfFree=false){
      lastWriteAt=0;
      recentWrites.length=0;
      cancelPosition();
      const changed=mode!=='free'||activeId!==null;
      mode='free';activeId=null;
      if(changed||notifyEvenIfFree)notify();
    }
    function onScroll(){
      if(!container)return;
      if(isProgrammaticScroll(container.scrollTop))return;
      markFree(true);
    }
    function onPointerDown(event){if(event.target===bound)markFree(true);}
    function onWheel(event){if(!event.deltaY&&!event.deltaX)return;markFree();}
    function onTouchStart(event){const touch=event.touches?.[0];touchY=Number.isFinite(touch?.clientY)?touch.clientY:null;}
    function onTouchMove(event){
      const touch=event.touches?.[0];
      if(touchY!==null&&Number.isFinite(touch?.clientY)&&Math.abs(touch.clientY-touchY)>4)markFree();
    }
    function onKeyDown(event){if(SCROLL_KEYS.has(event.key))markFree();}
    function unbind(){
      if(!bound)return;
      bound.removeEventListener('scroll',onScroll);
      bound.removeEventListener('wheel',onWheel);
      bound.removeEventListener('touchstart',onTouchStart);
      bound.removeEventListener('touchmove',onTouchMove);
      bound.removeEventListener('keydown',onKeyDown);
      bound.removeEventListener('pointerdown',onPointerDown);
      bound.removeEventListener('mousedown',onPointerDown);
      bound=null;
      if(resizeObserver){resizeObserver.disconnect();resizeObserver=null;}
    }
    function bind(target){
      if(bound===target){container=target||null;return;}
      unbind();container=bound=target||null;
      if(!bound)return;
      bound.addEventListener('scroll',onScroll,{passive:true});
      bound.addEventListener('wheel',onWheel,{passive:true});
      bound.addEventListener('touchstart',onTouchStart,{passive:true});
      bound.addEventListener('touchmove',onTouchMove,{passive:true});
      bound.addEventListener('keydown',onKeyDown);
      bound.addEventListener('pointerdown',onPointerDown,{passive:true});
      bound.addEventListener('mousedown',onPointerDown,{passive:true});
      if(typeof ResizeObserver==='function'){
        resizeObserver=new ResizeObserver(()=>{
          if(destroyed)return;
          if(mode!=='free')position();
          else notify();
        });
        resizeObserver.observe(bound);
      }
    }
    function position(){
      if(!container||mode==='free')return;
      if(mode==='follow'){writeScroll(maxScroll());return;}
      const el=findItem(activeId);if(!el)return;
      const max=maxScroll(),target=contentTop(el)-topOffset;
      if(mode==='anchoring'){
        if(target<=max+1){writeScroll(target);mode='anchored';notify();}
        else writeScroll(max);
        return;
      }
      if(mode==='anchored'){
        const desired=clamp(target,0,max);
        if(Math.abs(container.scrollTop-desired)>1)writeScroll(desired);
      }
    }
    function schedulePosition(){
      if(positionRaf!==null||mode==='free')return;
      positionRaf=requestAnimationFrame(()=>{positionRaf=null;if(!destroyed)position();});
    }
    function resetTurn(){mode='free';activeId=null;streaming=false;cancelPosition();recentWrites.length=0;lastWriteAt=0;}
    function prepare(session){
      const target=session==null?'':String(session);
      if(!target)return;
      const saved=savedPositions.get(target);
      writeScroll(saved!=null?saved:maxScroll());
    }
    function beforeRender({sessionId:nextSession}={}){
      bind(getContainer());
      // When the container is absent (first render / route switch) the DOM has no
      // session id to read; remember our last rendered session separately so the
      // snapshot cannot pretend the old scroll position belongs to the new render.
      const priorSession=container?(container.dataset.sessionId||sessionId||''):(sessionId||'');
      const snapshot={
        priorSession:String(priorSession),
        nextSession:nextSession==null?sessionId:nextSession,
        hadContainer:Boolean(container),
        anchor:null,
        scrollTop:0
      };
      if(container){
        snapshot.scrollTop=container.scrollTop;
        if(priorSession)savedPositions.set(String(priorSession),container.scrollTop);
        const rect=container.getBoundingClientRect();
        for(const el of container.querySelectorAll(itemSelector)){
          const box=el.getBoundingClientRect();
          if(box.bottom>rect.top+1&&box.top<rect.bottom){
            const id=el.dataset.messageId;
            if(id){snapshot.anchor={id,offset:box.top-rect.top};break;}
          }
        }
      }
      renderSnapshot=snapshot;
      return snapshot;
    }
    function afterRender({sessionId:nextSession}={}){
      bind(getContainer());
      const snapshot=renderSnapshot;renderSnapshot=null;
      const targetSession=nextSession==null?(snapshot?.nextSession??sessionId):nextSession;
      const target=targetSession==null?'':String(targetSession);
      const prior=snapshot?.priorSession??'';
      const switched=Boolean(prior)&&prior!==target;
      if(target)sessionId=target;
      if(switched)resetTurn();
      if(!container){notify();return;}
      if(!snapshot){
        if(mode!=='free'&&activeId)position();
        notify();return;
      }
      if(!snapshot.hadContainer){
        // Container was absent during beforeRender: first render, route leave/
        // return, or a session switch outside the ask view. Restore the target
        // session's saved position, falling back to the bottom once.
        prepare(target);
        notify();return;
      }
      if(switched){
        prepare(target);
        notify();return;
      }
      if(!snapshot.priorSession){
        if(mode!=='free'&&activeId)position();
        else writeScroll(snapshot.scrollTop||maxScroll());
        notify();return;
      }
      if(mode==='anchoring'||mode==='anchored'||mode==='follow'){
        position();
      }else if(snapshot.anchor){
        const el=findItem(snapshot.anchor.id);
        if(el)writeScroll(contentTop(el)-snapshot.anchor.offset);
        else writeScroll(Math.min(snapshot.scrollTop,maxScroll()));
      }else writeScroll(Math.min(snapshot.scrollTop,maxScroll()));
      notify();
    }
    function startAnswer(id,nextSession){
      if(destroyed||id==null)return;
      if(nextSession!=null)sessionId=String(nextSession);
      bind(getContainer());
      activeId=String(id);streaming=true;mode='anchoring';renderSnapshot=null;
      position();schedulePosition();notify();
    }
    function contentChanged(){
      bind(getContainer());
      if(mode==='anchoring'){position();schedulePosition();}
      else if(mode==='anchored'||mode==='follow')position();
      notify();
    }
    function finishAnswer(id){
      if(id!=null&&activeId!==null&&activeId!==String(id))return;
      streaming=false;
      if(mode!=='free'||activeId!==null){
        mode='free';activeId=null;cancelPosition();notify();
      }else notify();
    }
    function jumpToLatest(){
      bind(getContainer());
      if(!container)return;
      cancelPosition();activeId=null;
      mode=streaming?'follow':'free';
      writeScroll(maxScroll());notify();
    }
    function refresh(){bind(getContainer());notify();}
    return{bind,beforeRender,afterRender,startAnswer,contentChanged,finishAnswer,jumpToLatest,refresh,getState:state,
      destroy(){destroyed=true;cancelPosition();unbind();container=null;}};
  }
  return{create};
});
