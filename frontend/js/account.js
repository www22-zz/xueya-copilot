/* One shared local account; the server owns sessions and password verification. */
(() => {
'use strict';
const e=v=>window.XueyaRich.escape(String(v)),errors={USERNAME_TAKEN:'这个账号已注册，请换一个账号或返回登录。',PASSWORD_FORMAT:'密码需要在8–16个字符之间，并包含字母和数字。',PASSWORD_MISMATCH:'两次输入的密码不一致。',ACCOUNT_NOT_CONFIGURED:'请先点击下方注册，创建空间账号。',LOGIN_INVALID:'账号或密码不正确。',LOGIN_THROTTLED:'尝试次数较多，请等一分钟再试。',PASSWORD_LENGTH:'密码需为6至256个字符。',INVALID_USERNAME:'账号需为3至40位字母、数字、点、横线或下划线。',ACCOUNT_ALREADY_CONFIGURED:'共享空间已经配置，请返回登录。',LOGIN_REQUIRED:'登录已失效，请刷新并重新登录。'};
let status=null,enteringTimer=0,enteringShown=false;
// Full-screen status while the first account bootstrap provisions the workspace.
function showEntering(){
  if(window.XueyaFeedback?.isBootSkeletonActive?.())return;
  if(enteringTimer||enteringShown||document.querySelector('#xueyaEntering'))return;
  enteringTimer=setTimeout(()=>{enteringTimer=0;if(enteringShown||document.querySelector('#xueyaEntering'))return;enteringShown=true;const box=document.createElement('div');box.id='xueyaEntering';box.className='xueya-entering';box.setAttribute('role','status');box.setAttribute('aria-live','polite');box.innerHTML='<div class="xueya-entering__card"><span class="xueya-entering__spinner" aria-hidden="true"></span><strong>正在准备你的学习空间…</strong><p>正在加载学习空间，请稍候。</p></div>';document.body.append(box);},250);
}
function hideEntering(){if(enteringTimer){clearTimeout(enteringTimer);enteringTimer=0;}enteringShown=false;const box=document.querySelector('#xueyaEntering');if(box)box.remove();}
window.XueyaEntering={show:showEntering,hide:hideEntering};
async function request(path,body,protectedAction=false){let token='';if(protectedAction){const b=await fetch('/api/platform/bootstrap',{cache:'no-store'});const data=await b.json();if(!b.ok)throw Error(errors[data.error]||'无法读取登录状态');token=data.token;}
const response=await fetch('/api/account/'+path,{method:body?'POST':'GET',cache:'no-store',credentials:'same-origin',headers:{...(body?{'Content-Type':'application/json'}:{}),...(token?{'X-Xueya-Token':token}:{})},...(body?{body:JSON.stringify(body)}:{})});const value=await response.json().catch(()=>({}));if(!response.ok){const error=Error(response.status===404?'当前后台尚未加载账号功能，请重启星途服务后再试。':errors[value.error]||'操作未完成，请稍后再试。');error.status=response.status;throw error;}return value;}
const fields=(change=false)=>`${change?'<label>当前密码<input name="currentPassword" type="password" autocomplete="current-password" maxlength="256" required></label>':'<label>团队账号<input name="username" value="xueya-team" autocomplete="username" minlength="3" maxlength="40" required></label>'}<label>${change?'新密码':'密码'}<input name="password" type="password" autocomplete="${change?'new-password':'current-password'}" minlength="${change?'6':'1'}" maxlength="256" required></label>`;
function identify(){window.XueyaDataOwner=status?.dataOwner||'';window.XueyaAccountId=status?.username||'local';try{localStorage.setItem('xueya-last-account',window.XueyaAccountId);}catch{}}
function isAuthenticated(){return !!(status?.authenticated&&(status?.configured||status?.username));}
function notifyAccount(){window.dispatchEvent(new CustomEvent('xueya:accountstatus',{detail:{authenticated:isAuthenticated()}}));}
async function refresh(){if(location.protocol==='file:')return;try{status=await request('status');identify();notifyAccount();draw();}catch(error){const root=document.querySelector('#accountSettingsBody');if(root)root.textContent=error.message;}}
function draw(){const root=document.querySelector('#accountSettingsBody');if(!root||!status)return;root.innerHTML=status.authenticated?`<p>已登录团队账号 <strong>${e(status.username)}</strong></p><p>私人资料与学习记录按账号隔离；旧共享资料保留在原兼容空间，不自动分配。不同电脑不会自动同步。</p><details><summary>修改团队密码</summary><form class="account-form" data-account-action="password">${fields(true)}<button class="button button-blue button-small">保存新密码</button></form></details><button type="button" class="button button-outline button-small" data-account-logout style="margin-top:24px">退出登录</button>`:`<p>当前为本地学习空间。设置团队账号后，重新打开时需要登录。</p><form class="account-form" data-account-action="setup">${fields()}<small>密码至少6个字符，三位成员共用此账号。</small><button class="button button-blue button-small">启用团队账号</button></form>`;root.insertAdjacentHTML('beforeend','<p class="account-message" role="status" data-account-message></p>');}
function validate(form){
 const p=form.elements.password,c=form.elements.confirmPassword;
 if(!c)return form.reportValidity();
 const good=p.value.length>=8&&p.value.length<=16&&/[A-Za-z]/.test(p.value)&&/[0-9]/.test(p.value);
 p.setAttribute('aria-invalid',String(!good));c.setAttribute('aria-invalid',String(c.value!==p.value));
 form.querySelector('[data-password-error]').textContent=good?'':'! 密码需要在8–16个字符之间，并包含字母和数字';
 form.querySelector('[data-confirm-error]').textContent=c.value===p.value?'':'! 两次输入的密码不一致';
 return good&&c.value===p.value&&form.reportValidity();
}
document.addEventListener('input',event=>{const f=event.target.closest('[data-account-action="register"]');if(f&&['password','confirmPassword'].includes(event.target.name))validate(f);});
document.addEventListener('submit',async event=>{const form=event.target.closest('[data-account-action]');if(!form)return;event.preventDefault();if(!validate(form))return;const button=form.querySelector('button[type=submit],button:not([type])'),root=form.closest('dialog'),message=root.querySelector('[data-account-message]'),fb=window.XueyaFeedback;if(fb?.setBusy)fb.setBusy(button,true,'正在处理…');else button.disabled=true;message.textContent='正在处理…';try{const action=form.dataset.accountAction;const effect=action==='login'?sphere:null;
 if(effect?.layer.querySelector('[data-xt-login-sphere]'))root.dataset.spherePending='';
 await request(action,Object.fromEntries(new FormData(form)),!['login','register'].includes(action));form.reset();if(['login','register'].includes(action)){
 const animated=effect&&effect===sphere&&root.open&&effect.fx;
 if(!animated){root.close();root.remove();}
 status=await request('status');identify();notifyAccount();
 if(animated){
  if(effect===sphere&&isAuthenticated()){
   try{await effect.fx.success();}catch{/* Animation failure must not block login. */}
  }
  clearSphere();root.close();root.remove();
 }
 showEntering();loginResolve?.();loginResolve=null;}else{await refresh();root.querySelector('[data-account-message]').textContent='账号设置已保存。';}}catch(error){
 if(root.hasAttribute('data-sphere-pending')){
  root.removeAttribute('data-sphere-pending');
  form.elements.password?.focus();
 }
 message.textContent=error.message;message.setAttribute('role','alert');}finally{if(fb?.setBusy)fb.setBusy(button,false);else button.disabled=false;}});
document.addEventListener('click',async event=>{if(!event.target.closest('[data-account-logout]'))return;const b=event.target.closest('button'),fb=window.XueyaFeedback;if(fb?.setBusy)fb.setBusy(b,true,'正在退出…');else b.disabled=true;try{await request('logout',{},true);window.XueyaPlatform?.clearLearningCache();try{localStorage.removeItem('xueya-last-account');}catch{}location.reload();}catch(error){if(fb?.setBusy)fb.setBusy(b,false);else b.disabled=false;const message=document.querySelector('[data-account-message]');if(message)message.textContent=error.message;}});
let loginResolve=null;
let sphere=null;
function clearSphere(){
 const current=sphere;
 sphere=null;
 if(!current)return;
 current.layer.parentElement?.removeAttribute('data-sphere-pending');
 current.events.abort();
 current.fx?.destroy();
 current.layer.remove();
}
async function startSphere(dialog){
 if(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)return;
 const layer=document.createElement('div');
 layer.className='login-sphere-layer';
 layer.setAttribute('aria-hidden','true');
 layer.style.cssText='position:fixed;inset:0;overflow:hidden;pointer-events:none;z-index:-1';
 dialog.prepend(layer);
 const current=sphere={layer,events:new AbortController()};
 const options={signal:current.events.signal};
 dialog.addEventListener('close',()=>{if(!dialog.open)clearSphere();},options);
 window.addEventListener('pagehide',clearSphere,options);
 window.addEventListener('hashchange',clearSphere,options);
 try{
  const {mountLoginSphere}=await import('./login-sphere.js');
  if(sphere!==current||!dialog.open)return;
  current.fx=mountLoginSphere({layer,panel:dialog,source:document.querySelector('.knowledge-universe'),submit:dialog.querySelector('button[type=submit]')});
 }catch{
  if(sphere===current)clearSphere();
 }
}
function showLogin(register=false,animate=false){
 clearSphere();
 let dialog=document.querySelector('#accountLoginDialog');
 if(!dialog){dialog=document.createElement('dialog');dialog.id='accountLoginDialog';dialog.className='account-login';document.body.append(dialog);}
 dialog.setAttribute('aria-label',register?'注册星途账号':'登录星途');
 dialog.innerHTML=`<button type="button" class="auth-close" aria-label="关闭登录">×</button><img src="assets/mark.svg" width="42" height="42" alt="星途"><p class="eyebrow">学习，从这里继续</p><h1>${register?'创建你的学习账号':'欢迎回到星途'}</h1><p>${register?'把资料、思考和理解，一点点积累起来。':'登录后，进入你的学习空间。'}</p><form class="account-form" data-account-action="${register?'register':'login'}" novalidate><label>账号<input name="username" placeholder="请输入账号" autocomplete="username" minlength="3" maxlength="40" required></label><small>3–40位字母、数字、点、横线或下划线</small><label>密码<input name="password" type="password" placeholder="请输入密码" autocomplete="${register?'new-password':'current-password'}" maxlength="${register?'16':'256'}" required></label>${register?'<small>密码需要在8–16个字符之间，包括字母和数字</small><small class="auth-error" data-password-error></small><label>确认密码<input name="confirmPassword" type="password" placeholder="请再次确认密码" autocomplete="new-password" maxlength="16" required></label><small class="auth-error" data-confirm-error></small>':''}<button type="submit" class="button button-blue">${register?'注册并进入学习空间':'登录'}</button></form><p class="account-message" role="status" data-account-message></p><p class="auth-switch">${register?'已有账号？':'没有账号？'}<button type="button" data-auth-switch>${register?'点击登录':'点击注册'}</button></p><small class="auth-space-note">私人资料与学习记录按账号隔离，并保留在当前设备的服务中。</small>`;
 dialog.querySelector('[data-auth-switch]').onclick=()=>showLogin(!register,animate);
  dialog.querySelector('.auth-close').onclick=()=>{clearSphere();dialog.close();history.replaceState(null,'','#home');window.XueyaFeedback?.cancelBoot?.();};
  dialog.oncancel=()=>{clearSphere();history.replaceState(null,'','#home');window.XueyaFeedback?.cancelBoot?.();};
 if(!dialog.open)dialog.showModal();dialog.querySelector('[name=username]').focus();
 if(animate&&!register)void startSphere(dialog);
}
async function gate(){
 if(location.protocol==='file:')return;
 try{status=await request('status');}catch(error){if(error.status===404)return;status=null;}
 notifyAccount();
 if(status&&typeof status.configured!=='boolean')return;
 if(status?.authenticated&&(status.configured||status.username)){identify();showEntering();return;}
 if(status?.configured&&!status.authenticated)window.XueyaPlatform?.clearLearningCache();
 if(!status){try{window.XueyaAccountId=localStorage.getItem('xueya-last-account')||'local';}catch{}return;}
 await new Promise(resolve=>{
 loginResolve=resolve;
 document.addEventListener('click',event=>{const link=event.target.closest('a[href^="#space/"]');if(!link||!loginResolve)return;event.preventDefault();history.replaceState(null,'',link.getAttribute('href'));showLogin(false,link.matches('.header-cta, .learning-path-cta a[href="#space/overview"]'));},true);
 window.addEventListener('hashchange',()=>{if(loginResolve&&location.hash.startsWith('#space/'))showLogin();});
 if(location.hash.startsWith('#space/'))showLogin();
 });
}
window.XueyaDataKey=key=>window.XueyaDataOwner?key+':'+window.XueyaDataOwner:key;
// The cookie can change in another tab while this page still has pending saves.
// This header is only a freshness guard; the server cookie remains the identity.
const originalFetch=window.fetch.bind(window);
window.fetch=(input,options={})=>{
  const url=new URL(typeof input==='string'?input:input.url,location.href);
  if(window.XueyaDataOwner&&url.origin===location.origin&&url.pathname.startsWith('/api/')&&!url.pathname.startsWith('/api/account/')){
    const headers=new Headers(options.headers||(typeof input==='object'?input.headers:undefined));
    headers.set('X-Xueya-Owner',window.XueyaDataOwner);options={...options,headers};
  }
  return originalFetch(input,options);
};
window.addEventListener('storage',event=>{if(event.key==='xueya-last-account'&&event.newValue!==(window.XueyaAccountId||'local'))location.reload();});
window.XueyaAccount={refresh,isAuthenticated,async login(){await new Promise(resolve=>{loginResolve=resolve;showLogin();});location.reload();}};window.XueyaAccountReady=gate();
})();
