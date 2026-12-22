/* The shelf, inspection dialog and native book-opening animation share one cover. */
'use strict';
window.createCourseBooks = function ({esc, bookDesign, metaCounts, percent, bookUrl, isPersonal}) {
  const editions = [
    ['data-structures', 'Data Structures', '#234642', '#e9bd6d', '树 · 图 · 查找与排序'],
    ['computer-organization', 'Computer Organization', '#213763', '#b6e0e7', '指令 · 运算 · 存储'],
    ['operating-system', 'Operating Systems', '#902f26', '#fcd9a5', '进程 · 调度 · 内存'],
    ['computer-network', 'Computer Networks', '#0c223d', '#ffc974', '路由 · 传输 · 应用'],
    ['database', 'Database Systems', '#604167', '#ecd3a1', '关系模型 · SQL · 事务'],
    ['machine-learning', 'Machine Learning', '#105d6f', '#c7e5b2', '分类 · 回归 · 聚类'],
    ['deep-learning', 'Deep Learning', '#343264', '#f0a3a0', '神经网络 · 视觉识别'],
    ['ai-agent', 'Building Intelligent Agents', '#68283f', '#ffcc92', '规划 · 工具调用 · 记忆']
  ];
  const series = course => editions.findIndex(e => course.id === 'course-' + e[0]);
  function rank(course) {
    const n=series(course);
    return n>=0 ? n : editions.length+Number(isPersonal(course));
  }
  const icon = name => '<span class="material-symbols-outlined" aria-hidden="true">' + name + '</span>';
  const repeat = (count, draw) => Array.from({length:count}, (_,i)=>draw(i)).join('');
  const artwork = new Map();

  // Vector plates drawn in print coordinates. No remote assets or per-frame rendering.
  function plate(n) {
    if (artwork.has(n)) return artwork.get(n);
    if ([2,4,5,7].includes(n)) {
      return '<img alt="" draggable="false" src="assets/cover-'+editions[n][0]+'.svg">';
    }
    let drawing;
    if (n === 0) {
      // Recursive botanical branching for the data structures volume.
      const branches = [], nodes = [];
      function grow(x,y,length,angle,level) {
        const u = x + length*Math.sin(angle), v = y - length*Math.cos(angle);
        const end = u.toFixed(1)+' '+v.toFixed(1);
        branches.push('<path d="M'+x.toFixed(1)+' '+y.toFixed(1)+' L'+end+'" stroke-width="'+(level*.58+.8)+'"/>');
        if (level>=3) nodes.push('<circle cx="'+u.toFixed(1)+'" cy="'+v.toFixed(1)+'" r="'+(level+1)+'" fill="#234642" stroke-width="2.5"/>');
        if (!level) {
          branches.push('<ellipse cx="'+u.toFixed(1)+'" cy="'+v.toFixed(1)+'" rx="3.8" ry="7" transform="rotate('+Math.round(angle*57.3)+' '+end+')" fill="currentColor" stroke="none"/>');
          return;
        }
        grow(u,v,length*.77,angle-.54,level-1);
        grow(u,v,length*.77,angle+.54,level-1);
      }
      grow(180,224,58,0,6);
      drawing = '<circle cx="180" cy="130" r="107" opacity=".32"/><circle cx="180" cy="130" r="99" stroke-dasharray="1 5"/>'+
        '<g opacity=".32">'+repeat(9,i=>'<path d="M'+(92+i*9)+' '+(224+i*3)+'h'+(176-i*18)+'"/>')+'</g>'+branches.join('')+nodes.join('');
    } else if (n === 1) {
      drawing = '<g transform="translate(180 130) rotate(45)">'+repeat(4,k=>'<g transform="rotate('+(k*90)+')">'+
        repeat(11,i=>'<path d="M'+(i*10-50)+' -60v-'+(i%3*8+14)+'l-12 -12v-90" opacity="'+(.4+i*.05)+'"/>')+
        '</g>')+'<rect x="-60" y="-60" width="120" height="120" stroke-width="3"/>'+
        '<rect x="-51" y="-51" width="102" height="102" fill="#4c78a3"/>'+
        '<g fill="#203968" stroke-width="2">'+repeat(4,i=>'<rect x="'+(-46+48*(i%2))+'" y="'+(-46+36*Math.floor(i/2))+'" width="43" height="31"/>')+
        '<path d="M-46 27h92v18h-92z"/></g>'+
        repeat(4,i=>'<path d="M-42 '+(30+4*i)+'h84"/>')+
        '<path d="M-39-39h19v17h-19zM8-39h19v17H8zM-39-3h19v17h-19zM8-3h19v17H8z" fill="#ffca7b" stroke="none"/></g>';
    } else if (n === 3) {
      const hubs=[[86,113],[145,72],[176,132],[233,94],[260,154],[211,197],[123,173]];
      drawing='<circle cx="180" cy="130" r="116" opacity=".4"/>'+
        '<path d="M86 113Q97 43 145 72T233 94Q267 98 260 154T211 197Q139 228 123 173T86 113M86 113Q141 88 176 132T260 154M145 72Q184 89 176 132T123 173M233 94Q166 123 211 197" stroke-width="2.3"/>'+
        hubs.map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="9"/><circle cx="'+x+'" cy="'+y+'" r="4" fill="#fff2be"/>').join('');
    } else if (n === 6) {
      // A pixelated input, two hidden layers and a ten-class readout for digits 0–9.
      const layers=[7,6,10], y=(layer,j)=>130+(j-(layers[layer]-1)/2)*192/(layers[layer]-1);
      drawing='<rect x="22" y="82" width="75" height="96" stroke="#a8cfea"/>'+
        ['111111','000011','000110','001100','001100','011000','011000'].map((row,j)=>
          repeat(row.length,k=>'<rect x="'+(27+k*11)+'" y="'+(90+j*11.5)+'" width="10" height="10" fill="'+(row[k]==='1'?'#ffe097':'#54558c')+'" stroke="none"/>')).join('')+
        '<path d="M103 130h18m-8-7 8 7-8 7" stroke-width="3"/>'+
        repeat(2,i=>repeat(layers[i],j=>repeat(layers[i+1],k=>'<path d="M'+(139+i*73)+' '+y(i,j)+'L'+(212+i*73)+' '+y(i+1,k)+'" opacity=".35"/>')))+
        '<path d="M139 98 212 72.4 285 '+y(2,7)+'H309M139 162 212 187.6 285 '+y(2,7)+'" stroke-width="3" stroke="#ffe097"/>'+
        layers.map((size,i)=>repeat(size,j=>'<circle cx="'+(139+i*73)+'" cy="'+y(i,j)+'" r="7" stroke-width="2" fill="'+(i===2&&j===7?'#ffe097':i===1?'#f0a3a0':'#343264')+'"/>')).join('')+
        '<text x="316" y="194" font-family="Georgia,serif" font-size="44" fill="#ffe097" stroke="none">7</text>';
    } else {
      drawing = repeat(35,i=>'<ellipse cx="180" cy="130" rx="115" ry="53" transform="rotate('+(i*5.14)+' 180 130)"/>')+
        '<path fill="currentColor" d="M180 91Q185 125 219 130Q185 135 180 169Q175 135 141 130Q175 125 180 91Z"/>';
    }
    const result = '<svg viewBox="0 0 360 260" fill="none" stroke="currentColor" stroke-width="1.2" aria-hidden="true">'+drawing+'</svg>';
    artwork.set(n,result);
    return result;
  }

  function edition(course) {
    const n = series(course), design = bookDesign(course);
    const [,english,tint,ink] = editions[n] || ['', 'Course Notes', design.tint, design.ink];
    const number = n<0 ? '✦' : String(n+1).padStart(2,'0');
    const title = esc(course.name || '课程');
    const style = '--ccv-book-tint:'+tint+';--ccv-book-ink:'+ink;
    return {n,english,number,title,style,design};
  }
  function coverMarkup(course,className) {
    const {n,english,number,title,style} = edition(course);
    return '<span class="'+className+'" style="'+style+'" data-edition="'+n+'"><span class="cb-print">'+
      '<span class="cb-series">'+(isPersonal(course)?'个人学习笔记':'星途 · 计算机科学丛书')+'<b>'+number+'</b></span>'+
      '<strong class="ccv-book__name">'+title+'</strong><span class="cb-english">'+english+'</span>'+
      '<span class="cb-plate'+(n===3?' cb-earth':'')+'">'+plate(n)+'</span>'+
      '<span class="cb-imprint"><i aria-hidden="true">✦</i> 星途书系 <small>'+esc(editions[n]?.[4] || course.category || '个人课程')+'</small></span></span></span>';
  }

  function volume(course,nodes) {
    // Spread the current 46–64 point range across 10–22.6% of book width.
    // Keep the scale fixed across filters and bound unusually short or long courses.
    const thickness=Math.max(.085,Math.min(.23,.10+(nodes-46)*.007));
    const {english,number,title,style,design} = edition(course);
    return '<span class="cb-volume" style="'+style+';--thickness:'+thickness+'" aria-hidden="true">'+coverMarkup(course,'ccv-book__cover')+
      '<span class="cb-spine"><b>'+number+'</b><strong>'+title+'</strong>✦</span>'+
      '<span class="cb-pages"></span><span class="cb-top"></span><span class="cb-bottom"></span>'+
      '<span class="cb-back"><small>星途书系　/　'+number+'</small><b>'+title+'</b><em>'+english+'</em>'+
      '<svg viewBox="0 0 220 130" fill="none" stroke="currentColor" stroke-width="3">'+design.art+'</svg>'+
      '<span>'+esc(clipDescription(course.description))+'</span><small>✦　星途 · 书本学习</small></span></span>';
  }
  function clipDescription(text) {
    const s = Array.from(text||'');
    return s.length>65 ? s.slice(0,64).join('')+'…' : s.join('');
  }
  function markup(items) {
    const tracks=items.map(item=>'<button type="button" class="cb-slot" data-ccv-open-course="'+esc(item.course.id)+'" aria-label="查看《'+esc(item.course.name)+'》详情">'+
      volume(item.course,metaCounts(item).nodes)+'</button>').join('');
    const arrows=items.length>1?'<button class="cb-prev" type="button" aria-label="上一本">'+icon('chevron_left')+'</button>'+
      '<button class="cb-next" type="button" aria-label="下一本">'+icon('chevron_right')+'</button>':'';
    return '<section class="cb-shelf" aria-label="课程书架" aria-roledescription="轮播图">'+
      '<div class="cb-caption" aria-live="polite" aria-atomic="true"></div>'+
      '<div class="cb-stage"><div class="cb-track">'+tracks+'</div></div>'+
      '<div class="cb-controls"><span class="cb-index"></span>'+arrows+'</div>'+
      '<dialog class="cb-dialog" aria-labelledby="cb-title"></dialog></section>';
  }
  function bindRotation(dialog,stage) {
    const model=stage.querySelector('.cb-volume');
    const reduced=matchMedia('(prefers-reduced-motion: reduce)');
    const lowMotion=()=>reduced.matches || document.documentElement.dataset.motion==='reduce';
    const clamp=(x,limit)=>Math.max(-limit,Math.min(limit,x));
    const followMs=42, glideMs=115;
    let yaw=31,pitch=-6,targetYaw=yaw,targetPitch=pitch,drag=null,frame=0,last=0;
    function draw() {
      model.style.transform='rotateX('+pitch+'deg) rotateY('+yaw+'deg)';
    }
    function stop() {
      cancelAnimationFrame(frame);
      frame=0;
      targetYaw=yaw;
      targetPitch=pitch;
    }
    function step(now) {
      frame=0;
      if(!dialog.open || !model.isConnected)return;
      const dt=Math.max(0,now-last);
      last=now;
      const blend=1-Math.exp(-dt/(drag?followMs:glideMs));
      yaw+=(targetYaw-yaw)*blend;
      pitch+=(targetPitch-pitch)*blend;
      if(lowMotion() || Math.max(Math.abs(targetYaw-yaw),Math.abs(targetPitch-pitch))<.06) {
        yaw=targetYaw;
        pitch=targetPitch;
      } else frame=requestAnimationFrame(step);
      draw();
    }
    function turn(y,x) {
      targetYaw=y;
      targetPitch=clamp(x,80);
      if(lowMotion()){
        yaw=targetYaw;
        pitch=targetPitch;
        stop();
        draw();
      } else if(!frame) {
        last=performance.now();
        frame=requestAnimationFrame(step);
      }
    }
    draw();
    dialog.onclose=stop;
    stage.onpointerdown=e=>{
      if(drag || !e.isPrimary || e.button!==0)return;
      stop();
      stage.setPointerCapture(e.pointerId);
      drag={id:e.pointerId,x:e.clientX,y:e.clientY,yaw,pitch,width:stage.clientWidth,time:e.timeStamp};
      stage.classList.add('dragging');
    };
    stage.onpointermove=e=>{
      if(!drag || drag.id!==e.pointerId)return;
      drag.time=e.timeStamp;
      turn(drag.yaw+(e.clientX-drag.x)*230/drag.width,drag.pitch-(e.clientY-drag.y)*.45);
    };
    function release(e) {
      if(!drag || drag.id!==e.pointerId)return;
      const coast=e.type==='pointerup' && e.timeStamp-drag.time<90 && !lowMotion();
      drag=null;
      stage.classList.remove('dragging');
      if(!coast)return stop();
      // The follow error divided by followMs is the current angular velocity.
      // Preserve it when switching to the slower decay, with a cap for quick swipes.
      const extra=glideMs/followMs-1;
      turn(targetYaw+clamp((targetYaw-yaw)*extra,32),targetPitch+clamp((targetPitch-pitch)*extra,14));
    }
    stage.onpointerup=stage.onpointercancel=release;
    stage.onlostpointercapture=e=>{if(e.target===stage)release(e);};
    stage.onkeydown=e=>{
      const delta={ArrowLeft:[-15,0],ArrowRight:[15,0],ArrowUp:[0,10],ArrowDown:[0,-10]}[e.key];
      if(delta && !drag){e.preventDefault();turn(targetYaw+delta[0],targetPitch+delta[1]);}
    };
    dialog.querySelectorAll('[data-angle]').forEach(button=>{
      button.onclick=()=>{
        const target=Number(button.dataset.angle);
        turn(target+360*Math.round((yaw-target)/360),0);
      };
    });
  }

  function inspect(dialog,item,origin,locateCover) {
    const {course,progress,summary}=item;
    const counts=metaCounts(item);
    const hasProgress=Boolean(progress || summary);
    const p=percent(counts.attempted,counts.questions);
    const info=counts.error ? '<p>暂时无法读取课程，请稍后重试。</p>' :
      '<dl class="cb-stats"><div><dt>章节</dt><dd>'+counts.chapters+'</dd></div><div><dt>知识点</dt><dd>'+counts.nodes+'</dd></div>'+
      '<div><dt>练习题</dt><dd>'+ (hasProgress?counts.questions:'—')+'</dd></div></dl>'+
      (hasProgress ? '<div class="cb-progress"><span>学习进度 <b>'+p+'%</b></span><span>已作答 '+counts.attempted+' / '+counts.questions+' 题</span></div>'+
      '<div class="ccv-bar"><i style="width:'+p+'%"></i></div>' : '<p>暂时无法读取学习进度</p>')+
      '<a class="cb-start" href="'+esc(bookUrl(course.id).replace('#','&openAnimation=1#'))+'">开始学习 '+icon('arrow_forward')+'</a>';
    dialog.innerHTML='<div class="cb-inspect"><button type="button" class="cb-close" aria-label="关闭预览">'+icon('close')+'</button>'+
      '<section class="cb-info"><small>'+esc(course.category || '个人课程')+'</small><h2 id="cb-title">'+esc(course.name)+'</h2>'+
      '<p>'+esc(course.description || '该课程暂无简介。')+'</p>'+info+'</section>'+
      '<section class="cb-display"><div class="cb-turn" tabindex="0" role="group" aria-label="拖动或用方向键旋转书本">'+volume(course,counts.nodes)+'</div>'+
      '<div class="cb-angles"><button type="button" data-angle="0">封面</button><button type="button" data-angle="90">书脊</button><button type="button" data-angle="180">封底</button></div>'+
      '<small>'+icon('360')+' 按住书本拖动旋转</small></section></div>';
    dialog.querySelector('.cb-close').onclick=()=>dialog.close();
    dialog.onclick=e=>{if(e.target===dialog)dialog.close();};
    const start=dialog.querySelector('.cb-start');
    if(start) {
      start.addEventListener('click',locateCover);
      start.addEventListener('auxclick',locateCover);
    }
    const stage=dialog.querySelector('.cb-turn');
    bindRotation(dialog,stage);
    dialog.showModal();
    dialog.scrollTop=0;
    // Lift the preview from the centered book.
    const target=stage.getBoundingClientRect();
    stage.style.setProperty('--origin-x',origin.x+origin.width/2-target.x-target.width/2+'px');
    stage.style.setProperty('--origin-y',origin.y+origin.height/2-target.y-target.height/2+'px');
    stage.style.setProperty('--origin-scale',origin.height/target.height);
  }

  function bind(host,items,locateCover) {
    const shelf=host.querySelector('.cb-shelf');
    if(!shelf)return;
    const slots=[...shelf.querySelectorAll('.cb-slot')], count=slots.length;
    const track=shelf.querySelector('.cb-track'), dialog=shelf.querySelector('.cb-dialog');
    const reduced=matchMedia('(prefers-reduced-motion: reduce)');
    const prevButton=shelf.querySelector('.cb-prev'), nextButton=shelf.querySelector('.cb-next');
    // Five books fit across the shelf. Leave a full position offstage on each
    // side for recycling. A shorter list stays in its original order.
    const loop=count>=7;
    const limit=x=>loop ? x : Math.max(0,Math.min(count-1,x));
    const wrap=i=>((i%count)+count)%count;
    const distance=(i,x)=>loop ? wrap(i-x+count/2)-count/2 : i-x;
    let position=0, target=0, selected=-1, frame=0, speed=0, swipe=null;
    let pendingOpen=false;
    function select(next) {
      const index=wrap(next);
      if(selected===index)return;
      selected=index;
      if(!loop && prevButton){
        prevButton.setAttribute('aria-disabled',selected===0);
        nextButton.setAttribute('aria-disabled',selected===count-1);
      }
      slots.forEach((slot,i)=>{
        slot.dataset.distance=distance(i,selected);
        slot.tabIndex=i===selected ? 0 : -1;
      });
      const {course}=items[selected];
      const n=series(course);
      shelf.style.setProperty('--shelf-color',n<0?bookDesign(course).tint:editions[n][2]);
      shelf.querySelector('.cb-caption').innerHTML='<strong>'+esc(course.name)+'</strong>'+
        '<span>'+esc(course.category || '个人课程')+'　·　'+esc(editions[n]?.[1] || 'Course Notes')+'</span>';
      shelf.querySelector('.cb-index').textContent=String(selected+1).padStart(2,'0')+'　/　'+String(count).padStart(2,'0');
    }
    function paint(x) {
      position=x;
      slots.forEach((slot,i)=>{
        const d=distance(i,x), depth=Math.abs(d);
        // Fully hide each book before its distance can change sign at the seam.
        // Opacity and motion follow the same continuous position, even on reversal.
        if(depth>=2.8){
          if(!slot.inert)slot.inert=true;
          return;
        }
        const fade=Math.max(0,(depth-2)/.8);
        slot.style.opacity=1-fade*fade*(3-2*fade);
        if(slot.inert)slot.inert=false;
        // Smoothly compress the spacing and scale along the arc, even between slots.
        const offset=.86*d+.15*Math.tanh(1.65*d);
        const scale=1-.2*d*d/(.33+d*d);
        slot.style.transform='translate3d('+offset*100+'%,0,0) scale('+scale+')';
        slot.firstElementChild.style.transform='translateZ(calc(-1 * var(--half))) rotateY('+(-9*d)+'deg)';
      });
    }
    function stop() {
      cancelAnimationFrame(frame);
      frame=0;
      speed=0;
      pendingOpen=false;
    }
    function openCentered() {
      if(!pendingOpen)return;
      stop();
      const slot=slots[selected];
      if(dialog.open || !slot.getClientRects().length)return;
      slot.focus({preventScroll:true});
      inspect(dialog,items[selected],slot.getBoundingClientRect(),locateCover);
    }
    function slide(next,velocity=speed,openAfter=false) {
      stop();
      pendingOpen=openAfter;
      target=limit(next);
      select(target);
      const start=position, delta=target-start;
      if(Math.abs(delta)<.001 || reduced.matches || document.documentElement.dataset.motion==='reduce'){
        paint(target);
        openCentered();
        return;
      }
      // Hermite easing starts at the current drag speed and ends at rest without overshoot.
      const duration=Math.min(480,150+240*Math.sqrt(Math.abs(delta)));
      const slope=Math.max(0,Math.min(3,velocity*duration/delta));
      const started=performance.now();
      function tick(now) {
        if(!shelf.isConnected)return;
        const t=Math.min(1,Math.max(0,(now-started)/duration));
        const u=1-t;
        speed=delta*(6*t*u+slope*u*(1-3*t))/duration;
        paint(start+delta*(t*t*(3-2*t)+slope*t*u*u));
        if(t<1)frame=requestAnimationFrame(tick);
        // Show the final upright frame before the modal covers the shelf.
        else if(pendingOpen)frame=requestAnimationFrame(openCentered);
        else stop();
      }
      frame=requestAnimationFrame(tick);
    }
    slots.forEach((slot,i)=>{
      slot.onclick=()=>{
        if(dialog.open)return;
        slide(Math.round(position+distance(i,position)),speed,true);
      };
    });
    select(0);
    paint(0);
    if(count>1){
      prevButton.onclick=()=>slide(target-1);
      nextButton.onclick=()=>slide(target+1);
    }
    shelf.onkeydown=e=>{
      if(e.key==='Escape')pendingOpen=false;
      if(dialog.open || !['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      slide(target+(e.key==='ArrowRight'?1:-1));
      slots[selected].focus({preventScroll:true});
    };
    track.onpointerdown=e=>{
      if(!e.isPrimary || e.button!==0)return;
      pendingOpen=false;
      swipe={id:e.pointerId,x:e.clientX,y:e.clientY,width:slots[0].offsetWidth,
        last:e.clientX,time:e.timeStamp,velocity:0,active:false};
    };
    track.onpointermove=e=>{
      if(!swipe || e.pointerId!==swipe.id || !e.buttons || count===1)return;
      const dx=e.clientX-swipe.x;
      if(!swipe.active){
        if(Math.abs(dx)<6 || Math.abs(dx)<Math.abs(e.clientY-swipe.y))return;
        track.setPointerCapture(e.pointerId);
        stop();
        swipe.active=true;
        swipe.start=position;
        track.classList.add('dragging');
      }
      const dt=e.timeStamp-swipe.time;
      if(dt>0){
        const v=(swipe.last-e.clientX)/swipe.width/dt;
        swipe.velocity=dt>80 ? v : .6*v+.4*swipe.velocity;
        swipe.last=e.clientX;
        swipe.time=e.timeStamp;
      }
      const x=swipe.start-dx/swipe.width;
      paint(limit(x));
      select(Math.round(position));
    };
    function release(e) {
      if(!swipe || e.pointerId!==swipe.id)return;
      const drag=swipe;
      swipe=null;
      if(drag.active){
        track.classList.remove('dragging');
        const velocity=e.type==='pointerup' && e.timeStamp-drag.time<80 ? drag.velocity : 0;
        const projected=position+Math.max(-.4,Math.min(.4,velocity*115));
        slide(Math.round(projected),velocity);
      }else if(e.type==='pointerup' && e.pointerType==='touch' && Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<8){
        // A tap immediately following a swipe may not produce a compatibility click.
        e.target.closest('.cb-slot')?.click();
      }
    }
    track.onpointerup=track.onpointercancel=release;
    track.onlostpointercapture=e=>{if(e.target===track)release(e);};
    track.addEventListener('touchend',e=>{
      if((dialog.open || pendingOpen) && e.cancelable)e.preventDefault();
    },{passive:false});
  }
  function palette(course) {
    const n = series(course || {});
    if (n >= 0) return { tint: editions[n][2], ink: editions[n][3], english: editions[n][1], tags: editions[n][4], edition: n };
    const fallback = bookDesign(course || {});
    return { tint: fallback.tint || '#234642', ink: fallback.ink || '#e9bd6d', english: '', tags: '', edition: -1 };
  }
  return {coverMarkup,markup,bind,rank,palette};
};
