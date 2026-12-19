// Xingtu / Knowledge Sphere. ES module, no dependencies, no auth or navigation.
// Mount once inside the open login dialog's existing full-viewport overlay.
export function mountLoginSphere({layer,panel,source,submit,fadeTarget}={}) {
 const noop={destroy(){},success(){return Promise.resolve()}}
 if(typeof window==='undefined'||!layer||!panel||!layer.isConnected||!panel.isConnected)return noop
 const reduced=window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
 if(reduced||layer.querySelector('[data-xt-login-sphere]'))return noop
 const canvas=document.createElement('canvas')
 canvas.dataset.xtLoginSphere=''
 canvas.setAttribute('aria-hidden','true')
 canvas.style.cssText='position:absolute;inset:0;width:100%;height:100%;pointer-events:none;display:block'
 const g=canvas.getContext('2d')
 if(!g)return noop
 const {sin,cos,PI:pi}=Math,tau=2*pi,clamp=x=>Math.min(1,Math.max(0,x))
 const mix=(a,b,u)=>a+(b-a)*u,ease=x=>.5-.5*cos(pi*clamp(x))
 let W=0,H=0,dpr=0,px=0,py=0,leaving=false,hover=false,finish=0
 const origin=source?.getBoundingClientRect()
 const scanStart=performance.now()
const dots=Array.from({length:1100},(_,i)=>{
 let y=1-2*(i+.5)/1100
 return [i*2.39996323,y,Math.sqrt(1-y*y),Math.random()]
})
function star(x,y,s,alpha=1){
 g.save();g.translate(x,y);g.globalAlpha=clamp(alpha)
 let l=g.createRadialGradient(0,0,0,0,0,s*2.8);l.addColorStop(0,'#d7e8ff');l.addColorStop(.16,'#a28bff66');l.addColorStop(1,'transparent')
 g.fillStyle=l;g.fillRect(-3*s,-3*s,6*s,6*s);g.fillStyle='#f5f1ff'
 g.beginPath();g.moveTo(0,-s);g.quadraticCurveTo(s*.07,-s*.06,s*.85,0);g.quadraticCurveTo(s*.06,s*.08,0,s);g.quadraticCurveTo(-s*.07,s*.06,-s*.85,0);g.quadraticCurveTo(-s*.06,-s*.06,0,-s);g.fill();g.restore()
}
function arc(x,y,w,h,angle,s,e,a,weight){
 g.beginPath();g.ellipse(x,y,w,h,angle,s,e);g.globalAlpha=clamp(a);g.strokeStyle='#c0bdff';g.lineWidth=weight;g.stroke()
}
// Cache the light falloff once. Star picking and bloom use CSS pixels.
const halo=document.createElement('canvas')
halo.width=halo.height=128
{
 const ctx=halo.getContext('2d'),light=ctx.createRadialGradient(64,64,0,64,64,64)
 for(const [stop,color] of [[0,'#e8f6ff'],[.09,'#bcdcffb0'],[.24,'#91b1ff6a'],[.55,'#8b79ff25'],[1,'#796cff00']])light.addColorStop(stop,color)
 ctx.fillStyle=light;ctx.fillRect(0,0,128,128)
}
function bloom(x,y,r,a){
 g.globalAlpha=clamp(a);g.drawImage(halo,x-r,y-r,r*2,r*2)
}

 const pointer={x:0,y:0,active:false}
 function move(e){
  pointer.x=e.clientX;pointer.y=e.clientY
  px=pointer.x/Math.max(innerWidth,1)-.5
  py=pointer.y/Math.max(innerHeight,1)-.5
  // Native dialog backdrops retarget pointer events to the dialog itself.
  const rect=panel.getBoundingClientRect()
  pointer.active=e.pointerType!=='touch'&&(pointer.x<rect.left||pointer.x>rect.right||pointer.y<rect.top||pointer.y>rect.bottom)
  hover=!!submit?.contains(e.target)
 }
 function clearHover(){pointer.active=false;hover=false}
const count=dots.length+3,heat=new Float32Array(count),sx=new Float32Array(count),syPos=new Float32Array(count)
let previous=0
function highlight(dt,m,left,top){
 const end=dots.length+(m>0?3:0)
 let best=24*24,selected=-1
 if(pointer.active&&!leaving){
  for(let i=0;i<end;i++){
   const d=(sx[i]-pointer.x+left)**2+(syPos[i]-pointer.y+top)**2
   if(d<best){best=d;selected=i}
  }
 }
 for(let i=0;i<end;i++){
  const X=sx[i],Y=syPos[i]
  const target=i===selected?1-ease((Math.sqrt(best)-9)/15):0
  heat[i]=reduced?target:mix(heat[i],target,1-Math.exp(-dt/(target>heat[i]?46:166)))
  const h=heat[i]
  if(h<.014)continue
  bloom(X,Y,21+37*h,.83*h)
  star(X,Y,4+11*h,h)
  g.globalAlpha=h;g.fillStyle='#fff';g.beginPath();g.arc(X,Y,1.4+1.6*h,0,tau);g.fill()
 }
}

 let ended=false,raf=0,timer,settle,completion,fade
 function destroy(){
  if(ended)return
  ended=true
  cancelAnimationFrame(raf);clearTimeout(timer)
  window.removeEventListener('pointermove',move,true)
  window.removeEventListener('blur',clearHover)
  document.documentElement.removeEventListener('pointerleave',clearHover)
  document.removeEventListener('visibilitychange',visibility)
  panel.removeAttribute?.('data-sphere-pending')
  canvas.remove()
  try{fade?.cancel()}finally{settle?.()}
 }
 function visibility(){if(document.hidden&&leaving)destroy()}
 function success(){
  if(ended)return Promise.resolve()
  if(completion)return completion
  completion=new Promise(resolve=>{settle=resolve})
  leaving=true;finish=performance.now()
  if(document.hidden){destroy();return completion}
  timer=setTimeout(destroy,1300)
  // Only animate a wrapper that is not owned by another transition.
  try{fade=fadeTarget?.animate?.([{opacity:1,transform:'scale(1)',filter:'blur(0px)'},{opacity:0,transform:'scale(.83)',filter:'blur(7px)'}],{duration:350,fill:'forwards',easing:'ease'})}catch{}
  return completion
 }
 function draw(now){
  if(!canvas.isConnected||!panel.isConnected){destroy();return}
  const rect=canvas.getBoundingClientRect(),f=panel.getBoundingClientRect()
  const ratio=Math.min(2,window.devicePixelRatio||1)
  if(rect.width<1||rect.height<1)return
  if(W!==rect.width||H!==rect.height||dpr!==ratio){
   W=rect.width;H=rect.height;dpr=ratio
   canvas.width=Math.round(W*dpr);canvas.height=Math.round(H*dpr);g.setTransform(dpr,0,0,dpr,0,0)
  }
  g.clearRect(0,0,W,H)
  const m=ease((now-scanStart)/790),t=now*.001,q=leaving?clamp((now-finish)/1150):0,k=ease((q-.26)/.74)
  const cx=f.left+f.width/2-rect.left,cy=f.top+f.height/2-rect.top
  const visible=origin&&origin.width>0&&origin.height>0&&origin.bottom>0&&origin.top<innerHeight&&origin.right>0&&origin.left<innerWidth
  const x=mix(visible?origin.left+origin.width*.5-rect.left:cx,cx,m)
  const y=mix(visible?origin.top+origin.height*.51-rect.top:cy,cy,m)
  const radius=visible?Math.min(origin.width*.365,origin.height*.355):Math.min(W,H)*.16
  const rx=mix(radius,Math.min(W*(W < 520 ? .48 : .443),Math.max(422,H*.58)),m)
  const ry=mix(radius,W<520?H*.475:Math.min(H*.44,418),m)
  const pending=leaving||panel.hasAttribute?.('data-sphere-pending')
  const grow=1-.19*ease(q/.26)+k*2.6
  if(pending){
   g.fillStyle='rgba(9,18,38,'+(.62+.34*k)+')'
   g.fillRect(0,0,W,H)
  }
  g.globalCompositeOperation='lighter'
 const dt=Math.min(80,now-previous);previous=now
 const illuminated=m>0
 const phase=reduced?.5:(Math.max(0,now-scanStart)*.000255)%1
 let angle=t*.09+(reduced?0:px*.25),tilt=.28+.16*sin(t*.18)+(reduced?0:py*.3),beam=illuminated?-cos(pi*phase):1-2*((t*.27)%1)
 if(illuminated){
  const sw=rx*Math.sqrt(Math.max(0,1-beam*beam))*grow,cy=y+ry*beam*grow
  const intensity=m*sin(pi*phase)*(1-k)*(pending?.4:1)
  // Multiple translucent strokes spread light across the scan's edge.
  for(const [size,alpha] of [[96,.019],[68,.031],[44,.044],[26,.065],[14,.095],[7,.15],[2.6,.29],[1.1,.67]]){
   arc(x,cy,sw,sw*.11,0,0,tau/2,intensity*alpha,size)
   arc(x,cy,sw,sw*.11,0,tau/2,tau,intensity*alpha*.5,size)
  }
  bloom(x-sw,cy,72,.56*intensity);bloom(x+sw,cy,72,.56*intensity)
 }
 for(let i=0;i<dots.length;i++){
 let [a,v,r,l]=dots[i],X=r*cos(a+angle),Z=r*sin(a+angle),Y=v*cos(tilt)-Z*sin(tilt),depth=Z*cos(tilt)+v*sin(tilt)
 let lum=clamp(1-Math.abs(Y-beam)*12)
 let xx=x+X*rx*grow,yy=y+Y*ry*grow
 {
  sx[i]=xx;syPos[i]=yy
  if(illuminated){
   const gap=Y-beam-depth*.11*rx/ry
   const width=gap<0?.135:.068
   lum=Math.exp(-((gap/width)**2))*m*(1-k)*sin(pi*phase)
   if(lum>.025)bloom(xx,yy,10+lum*(12+l*10),lum*(.44+.21*depth))
  }
 }
 let alpha=(.38+depth*.25+.07*sin(t+i))*(1+.42*m)+lum*.4

 if(k>.06){
 g.globalAlpha=clamp(alpha*(1-.78*k));g.strokeStyle='#c2ceff';g.lineWidth=1.25;g.beginPath();g.moveTo(xx,yy);g.lineTo(xx+(xx-x)*k*.53,yy+(yy-y)*k*.53);g.stroke()
 }else if(l>.989||lum>.74&&l>.85)star(xx,yy,2.3+lum*2.6,alpha+.1)
 else{g.fillStyle='#adbcff';g.globalAlpha=clamp(alpha);let side=1.15+l*1.25+lum*.8;g.fillRect(xx,yy,side,side)}
 }
 if(m>0){
 let pulse=hover?.22:0
 for(let j=0;j<3;j++){
 let spin=.08*sin(t*.38+j)+j*.11-.09
 let rw=rx*grow*(1+j*.045),rh=ry*grow*(.91-j*.07),p=t*.34+j*2.19
 arc(x,y,rw,rh,spin,0,tau,m*(.26)+pulse,.9)
 for(let n=0;n<15;n++)arc(x,y,rw,rh,spin,p-n*.049,p-n*.049+.05,m*(1-n/15)*.75,1.6)
 const id=dots.length+j
 sx[id]=x+rw*cos(p)*cos(spin)-rh*sin(p)*sin(spin)
 syPos[id]=y+rw*cos(p)*sin(spin)+rh*sin(p)*cos(spin)
 star(sx[id],syPos[id],9+pulse*16,m)
 }
 }

 highlight(dt,m,rect.left,rect.top)
 g.globalCompositeOperation='source-over';g.globalAlpha=1
 if(pending){
  // Keep a single focal point as the surrounding stars stretch into trails.
  const size=4+8*ease(q/.58)+Math.min(W,H)*.084*clamp((q-.54)/.46)**2
  bloom(x,y,size*3.4,.32+.3*k)
  star(x,y,size,1)
  if(q>=1)destroy()
  return
 }

 // A fixed child of the native dialog shares its top layer. Cut out the card.
 g.save()
 g.globalCompositeOperation='destination-out'
 g.globalAlpha=1
 g.fillStyle='#000'
 g.beginPath()
 if(g.roundRect)g.roundRect(cx-f.width/2,cy-f.height/2,f.width,f.height,26)
 else g.rect(cx-f.width/2,cy-f.height/2,f.width,f.height)
 g.fill()
 g.restore()
 }
 function tick(now){
  if(ended)return
  try{
   if(!document.hidden)draw(now)
   if(!ended)raf=requestAnimationFrame(tick)
  }catch(error){destroy();console.warn('[Xingtu] animation disabled',error)}
 }
 try{
  layer.appendChild(canvas)
  window.addEventListener('pointermove',move,{passive:true,capture:true})
  window.addEventListener('blur',clearHover)
  document.documentElement.addEventListener('pointerleave',clearHover)
  document.addEventListener('visibilitychange',visibility)
  raf=requestAnimationFrame(tick)
 }catch{destroy();return noop}
 return {success,destroy}
}
