(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.XueyaWorkspaceViews=api;})(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
function createViews(ctx,base){
  const {state,L,e,icon,store,service,rich,getAttachments,getQueue}=ctx;
  const button=(label,attrs='',style='button-outline')=>`<button type="button" class="button button-small ${style}" ${attrs}>${label}</button>`;
  const heading=(title,description,actions='')=>`<div class="view-heading"><div><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${actions}</div></div>`;
  const INCOMPLETE_STATUS=['partial','unavailable','stale','cancelled'];
  const GUIDE_ENGINES=['系统指南','系统指南未收录','学习数据','system-guide','guide-not-found','learning-data'];
  const SAFE_HASH=/^#(?:space\/[A-Za-z0-9_\/-]+|home)$/;
  const allowedSourceUrls=sources=>(sources||[]).flatMap(source=>{const urls=[];if(typeof source?.url==='string'&&/^https?:\/\//i.test(source.url))urls.push(source.url);if(typeof source?.location==='string'&&/^https?:\/\//i.test(source.location))urls.push(source.location);return urls;});
  const isGuideSource=source=>Boolean(source&&(source.isGuide===true||source.kind==='guide'||source.type==='guide'||source.route==='system'));
  function messageNotices(m){
    const rows=[],seen=new Set();
    const push=(code,message)=>{const text=typeof message==='string'?message.trim():'';if(!text||seen.has(text))return;seen.add(text);rows.push({code:typeof code==='string'?code:'',message:text});};
    for(const item of Array.isArray(m.notices)?m.notices:[]){
      if(typeof item==='string')push('',item);
      else if(item&&typeof item==='object'&&typeof item.message==='string')push(item.code||'',item.message);
    }
    const hasWebNotice=rows.some(row=>/^(WEB|NET)/i.test(row.code)||/联网|网页|搜索/.test(row.message));
    if(!hasWebNotice&&m.webStatus&&typeof m.webStatus==='object'){
      const status=m.webStatus.status,reason=typeof m.webStatus.reason==='string'&&m.webStatus.reason?'（'+m.webStatus.reason+'）':'';
      if(status==='failed')push('WEB_FAILED','联网检索未能完成'+reason+'；本次回答未引用实时网页结果。');
      else if(status==='no_results')push('WEB_NO_RESULTS','未检索到相关网页结果；本次回答未引用实时网页信息。');
      else if(status==='skipped')push('WEB_SKIPPED','本轮未执行联网检索'+reason+'。');
    }
    const hasRetrievalNotice=rows.some(row=>/^(RETRIEVAL|RAG|VECTOR)/i.test(row.code)||/检索降级|检索结果存在冲突|向量|资料库|资料检索/.test(row.message));
    if(!hasRetrievalNotice&&m.retrieval&&typeof m.retrieval==='object'){
      const warnings=Array.isArray(m.retrieval.warnings)?m.retrieval.warnings.filter(item=>typeof item==='string'&&item.trim()):[];
      const conflicts=Array.isArray(m.retrieval.conflicts)?m.retrieval.conflicts:[];
      if(warnings.length)push('RETRIEVAL_DEGRADED','检索降级：'+warnings.join('；'));
      if(conflicts.length)push('RETRIEVAL_CONFLICTS','检索结果存在冲突，请核对来源。');
      if(!warnings.length&&!conflicts.length&&['degraded','failed','unavailable'].includes(m.retrieval.status))push('RETRIEVAL_DEGRADED','资料检索未能完全成功，请核对来源。');
    }
    if(m.answerStatus==='partial'&&!rows.some(row=>row.code==='ANSWER_PARTIAL'||/回答未完成/.test(row.message)))push('ANSWER_PARTIAL','回答未完成，已保留已生成的部分内容。');
    if(m.verification==='repaired-excerpts')push('REPAIRED_EXCERPTS','本轮模型正文未通过核对，当前展示的是服务器逐字核对后的原文摘录，未将未核验正文作为答案发布。');
    return rows;
  }
  function messageLinks(m){
    const links=(Array.isArray(m.links)?m.links:[]).filter(link=>link&&typeof link.title==='string'&&link.title.trim()&&typeof link.hash==='string'&&SAFE_HASH.test(link.hash)&&!link.hash.includes('..')).slice(0,8);
    if(!links.length)return '';
    return `<div class="message-links" role="group" aria-label="相关页面">${links.map(link=>`<button type="button" class="button button-outline button-small message-link-button" data-open-hash="${e(link.hash)}" title="打开页面：${e(link.title)}">${e(link.title)} →</button>`).join('')}</div>`;
  }
  const citations=sources=>`<div class="citations">${(sources||[]).map((s,index)=>{
    if(!s||typeof s!=='object')return '';
    const webURL=typeof s.url==='string'&&/^https?:\/\//i.test(s.url)?s.url:(typeof s.location==='string'&&/^https?:\/\//i.test(s.location)?s.location:'');
    const isWeb=Boolean(s.isWeb||webURL||s.id?.startsWith('web-'));
    const isGuide=!isWeb&&isGuideSource(s);
    let webHost='';if(isWeb){try{webHost=new URL(webURL).hostname.replace(/^www\./,'');}catch{webHost='';}}
    const label=isWeb?(webHost||s.location||'网页'):(isGuide?(s.location||s.path||'系统指南'):(s.location||'原文片段'));
    const title=isWeb?'点击在新窗口打开网页：'+e(webURL||s.location||''):isGuide?'点击查看系统指南依据与原文':s.isPlatform?'点击查看公共资料原文':'点击查看课程资料原文';
    return `<button type="button" class="citation-chip ${isWeb?'citation-web':''} ${isGuide?'citation-guide':''}" data-citation="${e(s.id)}" title="${title}">[${index+1}] ${isWeb?'🌐 ':isGuide?'🧭 ':icon('file')} ${e(s.title)} · ${e(label)}${s.isPlatform&&s.originCourseName?' · '+e(s.originCourseName):''}</button>`;
  }).join('')}</div>`;
  const unavailable=label=>`<p class="capability-note">${e(label)}的这个入口尚未接通。可使用本页“进阶学习功能”中的对应操作；原有浏览器内容仍可使用。</p>`;
  const cartoonAvatarSvg = `<svg class="doubao-user-avatar" viewBox="0 0 100 100" width="36" height="36" aria-hidden="true"><defs><linearGradient id="dbAvatarBg" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#6366f1"/><stop offset="100%" stop-color="#a855f7"/></linearGradient><linearGradient id="dbHoodie" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#3b82f6"/><stop offset="100%" stop-color="#2563eb"/></linearGradient><linearGradient id="dbHair" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#334155"/><stop offset="100%" stop-color="#1e293b"/></linearGradient></defs><circle cx="50" cy="50" r="50" fill="url(#dbAvatarBg)"/><path d="M22 92 C22 75 35 68 50 68 C65 68 78 75 78 92 Z" fill="url(#dbHoodie)"/><path d="M42 68 L50 82 L58 68 Z" fill="#ffffff" opacity="0.9"/><rect x="44" y="60" width="12" height="12" rx="3" fill="#fed7aa"/><ellipse cx="50" cy="46" rx="22" ry="24" fill="#ffedd5"/><ellipse cx="36" cy="51" rx="4.5" ry="2.5" fill="#f43f5e" opacity="0.4"/><ellipse cx="64" cy="51" rx="4.5" ry="2.5" fill="#f43f5e" opacity="0.4"/><path d="M45 54 Q50 60 55 54" stroke="#e11d48" stroke-width="2.5" stroke-linecap="round" fill="none"/><ellipse cx="38" cy="44" rx="3" ry="4" fill="#0f172a"/><circle cx="37" cy="42" r="1.2" fill="#ffffff"/><ellipse cx="62" cy="44" rx="3" ry="4" fill="#0f172a"/><circle cx="61" cy="42" r="1.2" fill="#ffffff"/><rect x="31" y="38" width="15" height="12" rx="4" fill="none" stroke="#0284c7" stroke-width="2"/><rect x="54" y="38" width="15" height="12" rx="4" fill="none" stroke="#0284c7" stroke-width="2"/><line x1="46" y1="44" x2="54" y2="44" stroke="#0284c7" stroke-width="2"/><path d="M28 42 C26 28 35 18 50 18 C65 18 74 28 72 42 C68 30 60 26 50 26 C40 26 32 30 28 42 Z" fill="url(#dbHair)"/><path d="M32 34 C38 28 46 32 48 38 C42 36 36 38 32 34 Z" fill="url(#dbHair)"/><path d="M50 18 Q53 10 60 12" stroke="#334155" stroke-width="2.5" stroke-linecap="round" fill="none"/></svg>`;
  const chatBubbleSvg = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  const leafBranchSvg = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>';
  const pinIconSvg = '<svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true"><path d="M16 12V4h1V2H7v2h1v8l-2 2v2h5.2v6h1.6v-6H18v-2l-2-2z"/></svg>';
  const dotsIconSvg = '<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><circle cx="12" cy="12" r="2"/><circle cx="5" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>';
  const archiveIconSvg = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/><line x1="10" y1="12" x2="14" y2="12"/></svg>';

  function renderSessionItem(s){
    const isSelected = s.id === state.sessionId;
    const isMenuOpen = state.activeSessionMenuId === s.id;
    const userCount = (s.messages || []).filter(m => m.role === "user").length;
    const isBranch = Boolean(s.parentSessionId);
    const isPendingSession = Boolean(ctx.isSessionPending?.(s.id));
    return `<div class="session-item-row ${isSelected?'active':''} ${isMenuOpen?'is-menu-open':''}">`+
      `<button type="button" data-session="${e(s.id)}" class="session-item-btn ${isSelected?'active':''}" aria-pressed="${isSelected}" title="${e(s.title)}${isPendingSession?'（生成中…）':''}">`+
        `<span class="session-bubble-badge ${isBranch?'badge-branch':'badge-chat'}">${isBranch?leafBranchSvg:chatBubbleSvg}</span>`+
        (isPendingSession?'<span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" aria-label="生成中"></span>':'')+
        `<span class="session-title">${e(s.title)}</span>`+
        `<span class="session-count-tag">${userCount} 问</span>`+
        (s.pinned?`<span class="session-pinned-tag" title="已置顶">${pinIconSvg}</span>`:'')+
      `</button>`+
      `<div class="session-hover-actions">`+
        `<button type="button" class="session-hover-btn" data-archive-session="${e(s.id)}" title="${s.archived?'取消归档':'归档对话'}" aria-label="${s.archived?'取消归档':'归档对话'}">${archiveIconSvg}</button>`+
        `<button type="button" class="session-hover-btn session-menu-trigger" data-session-menu="${e(s.id)}" aria-label="更多操作" title="更多操作">${dotsIconSvg}</button>`+
      `</div>`+
      (isMenuOpen?`<div class="session-dropdown-menu" role="menu" data-session-dropdown="${e(s.id)}">`+
        `<button type="button" class="menu-item" data-pin-session="${e(s.id)}" role="menuitem"><span class="menu-icon">${s.pinned?'📌':'📍'}</span><span>${s.pinned?'取消置顶':'置顶'}</span></button>`+
        `<button type="button" class="menu-item" data-rename-session="${e(s.id)}" role="menuitem"><span class="menu-icon">✏️</span><span>重命名</span></button>`+
        `<button type="button" class="menu-item" data-branch-session="${e(s.id)}" role="menuitem"><span class="menu-icon">🔀</span><span>在新对话中继续</span></button>`+
        `<button type="button" class="menu-item" data-archive-session="${e(s.id)}" role="menuitem"><span class="menu-icon">🗃️</span><span>${s.archived?'取消归档':'归档对话'}</span></button>`+
        `<div class="menu-divider"></div>`+
        `<button type="button" class="menu-item menu-item-danger" data-delete-session="${e(s.id)}" role="menuitem"><span class="menu-icon">🗑️</span><span>删除</span></button>`+
      `</div>`:'')+
    `</div>`;
  }

  function sessions(){
    const q = (state.sessionQuery || '').trim().toLowerCase();
    const filtered = state.sessions.filter(s => {
      if (!q) return true;
      const fullText = (s.title + ' ' + (s.messages || []).map(m => m.text).join(' ')).toLowerCase();
      return fullText.includes(q);
    });
    const activeSessions = filtered.filter(s => !s.archived);
    const pinnedList = activeSessions.filter(s => s.pinned);
    const recentList = activeSessions.filter(s => !s.pinned);
    const archivedList = filtered.filter(s => s.archived);

    const listHtml = (activeSessions.length || archivedList.length) ? (
      (pinnedList.length ? `<div class="session-group-title">已置顶</div>${pinnedList.map(renderSessionItem).join('')}` : '') +
      (recentList.length ? `<div class="session-group-title">最近</div>${recentList.map(renderSessionItem).join('')}` : '') +
      `<details class="session-group-archived" ${state.archivedOpen || archivedList.some(s=>s.id===state.sessionId)?'open':''}>`+
        `<summary class="session-group-title session-archived-summary" data-toggle-archived>`+
          `<span class="archived-summary-left">${archiveIconSvg}<span>已归档对话 (${archivedList.length})</span></span>`+
          `<span class="archived-arrow">▾</span>`+
        `</summary>`+
        `<div class="archived-session-list">`+
          (archivedList.length ? archivedList.map(renderSessionItem).join('') : '<p class="panel-description panel-description-sm">暂无已归档对话</p>')+
        `</div>`+
      `</details>`
    ) : '<p class="panel-description">没有匹配的对话。</p>';

    const userFooterHtml = `<div class="doubao-user-profile" data-open-settings role="button" tabindex="0" title="点击打开系统设置">`+
      `<div class="user-avatar-wrap">${cartoonAvatarSvg}</div>`+
      `<div class="user-info">`+
        `<div class="user-name-row"><span class="user-nickname">星途学习者</span><span class="user-arrow">›</span></div>`+
        `<span class="user-badge">AI 伴学中</span>`+
      `</div>`+
      `<button type="button" class="user-settings-btn" data-open-settings aria-label="系统设置" title="系统设置">`+
        `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`+
      `</button>`+
    `</div>`;

    return `<aside id="chatHistoryPanel" class="session-panel panel doubao-sidebar" aria-label="历史对话">`+
      `<div class="doubao-sidebar-header">`+
        `<div class="doubao-brand"><span class="doubao-brand-title">星途</span></div>`+
        `<div class="doubao-header-actions">`+
          `<button type="button" class="doubao-icon-btn ${state.sessionSearchOpen?'is-active':''}" data-toggle-session-search title="搜索历史对话" aria-label="搜索历史对话"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg></button>`+
          `<button type="button" class="doubao-icon-btn history-mobile-close" data-history-close aria-label="关闭对话历史">×</button>`+
        `</div>`+
      `</div>`+
      `<button type="button" class="doubao-new-chat-btn" data-new-session aria-label="开启新对话">`+
        `<span class="doubao-new-chat-icon"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg></span>`+
        `<span class="doubao-new-chat-text">新对话</span>`+
        `<span class="doubao-new-chat-shortcut"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg></span>`+
      `</button>`+
      `<div class="doubao-search-box ${state.sessionSearchOpen||state.sessionQuery?'is-open':''}">`+
        `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" class="doubao-search-icon" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`+
        `<input class="filter-input doubao-search-input" id="sessionSearch" aria-label="搜索历史对话" placeholder="搜索标题与内容" value="${e(state.sessionQuery||'')}">`+
        (state.sessionQuery?`<button type="button" class="doubao-search-clear" data-clear-session-search aria-label="清空搜索">×</button>`:'')+
      `</div>`+
      `<div class="session-list">${listHtml}</div>`+
      userFooterHtml+
      `<div role="separator" aria-orientation="vertical" aria-label="调整对话历史宽度" aria-controls="chatHistoryPanel" tabindex="0" title="拖动调整宽度，双击恢复默认" data-history-resize></div>`+
    `</aside>`+
    `<button type="button" class="history-backdrop" data-history-close aria-label="关闭对话历史"></button>`;
  }
  function composer(){
    const currentPending=Boolean(ctx.isSessionPending?ctx.isSessionPending(state.sessionId):state.pending);
    const libraryScope=state.sessions.find(session=>session.id===state.sessionId)?.libraryScope;
    const explicitLibraryScope=libraryScope?.mode==='libraries'||libraryScope?.mode==='files';
    const libraryLabel=libraryScope?.mode==='libraries'?`${libraryScope.libraryIds.length} 个资料库`:libraryScope?.mode==='files'?`${libraryScope.files.length} 份文件`:'资料范围';
    const noteText=currentPending?'生成中 · 可继续输入排队追加或新建对话':(getAttachments().length&&!window.XueyaPlatform?.available?'启动本地服务后可发送附件':'');
    const voice=ctx.getVoiceState?.()||{phase:'idle'},recording=voice.phase==='recording',voiceBusy=['requesting','recording','transcribing'].includes(voice.phase),locked=currentPending||voiceBusy;
    const mic='<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>';
    const plusIcon='<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>';
    const sendArrow='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M12 5l7 7-7 7"/></svg>';
    return `<form id="chatForm" class="composer">`+
      `<label class="sr-only" for="chatInput">输入课程问题</label>`+
      `<textarea id="chatInput" aria-label="输入课程问题" placeholder="输入你想问的问题，或选择一条旧回答继续追问…" rows="2" maxlength="4000">${e(state.draft)}</textarea>`+
      (state.followupIndex!==null&&state.followupIndex!==undefined?`<div class="reply-context">正在追问：${e(state.messages[state.followupIndex]?.title||'指定回答')}${button('取消','data-cancel-followup')}</div>`:'')+
      `<div class="attachment-list">${getAttachments().map((a,i)=>`<div class="image-attachment">${a.file.type.startsWith('audio/')||/\.(wav|mp3)$/i.test(a.file.name)?`<audio controls preload="metadata" src="${e(a.url)}" aria-label="待提问语音：${e(a.file.name)}"></audio>`:a.file.type.startsWith('image/')?`<img src="${e(a.url)}" alt="待提问图片：${e(a.file.name)}">`:'<span class="composer-file-icon" aria-hidden="true">'+icon('file')+'</span>'}<span>${e(a.file.name)}</span><button type="button" data-remove-image="${i}" aria-label="移除附件 ${e(a.file.name)}" ${locked?'disabled':''}>×</button></div>`).join('')}</div>`+
      `<input id="imageInput" type="file" accept="image/png,image/jpeg,image/webp,.pdf,.docx,.txt,.md,.markdown" multiple hidden>`+
      `<input id="audioInput" type="file" accept="audio/wav,audio/mpeg,.wav,.mp3" hidden>`+
      `<div class="composer-bottom">`+
        `<div class="composer-tools">`+
          `<button type="button" class="composer-icon-button composer-add p-1.5 rounded-lg hover:bg-surface-container-low text-on-surface-variant hover:text-on-surface transition-colors" data-add-images aria-label="添加文件或图片" title="添加文件或图片（PDF、Word、TXT、Markdown）" ${locked?'disabled':''}>${plusIcon}</button>`+
          `<button type="button" class="composer-icon-button composer-mic p-1.5 rounded-lg hover:bg-surface-container-low text-on-surface-variant hover:text-on-surface transition-colors ${recording?'is-recording':''}" data-add-audio aria-label="${recording?'停止录音并识别':voice.phase==='transcribing'?'正在识别语音':'开始录音'}" title="录音停止后识别为文字，核对后发送" aria-pressed="${recording}" ${currentPending||['requesting','transcribing'].includes(voice.phase)?'disabled':''}>${recording?'<span class="record-stop" aria-hidden="true"></span>':mic}</button>`+
          `<button type="button" class="composer-web ${state.webSearch&&!explicitLibraryScope?'is-active':''}" data-toggle-web-search aria-label="联网搜索（开启后结合互联网与课程知识库）" title="${explicitLibraryScope?'指定资料范围时仅检索所选资料':state.webSearch?'联网搜索已开启（结合互联网与课程知识库）':'开启联网搜索（结合互联网与课程知识库）'}" aria-pressed="${Boolean(state.webSearch&&!explicitLibraryScope)}" ${locked||explicitLibraryScope?'disabled':''}>`+
            `<span class="text-sm">🌐</span> <span class="web-search-text">联网搜索</span>`+
          `</button>`+
          `<button type="button" class="composer-web composer-fast ${state.deepThink?'is-active':''}" data-toggle-deep-think aria-label="深度思考" title="${state.deepThink?'深度思考已开启：模型先推理再回答，速度较慢':'开启深度思考：模型先推理再回答，适合复杂问题'}" aria-pressed="${Boolean(state.deepThink)}" ${locked?'disabled':''}>`+
            `<span class="text-sm">🧠</span> <span class="web-search-text">深度思考</span>`+
          `</button>`+
          `<button type="button" class="composer-web composer-strict ${state.strictSources?'is-active':''}" data-toggle-strict aria-label="仅资料（仅依据课程/指南回答，不联网、不补充外部知识）" title="${state.strictSources?'仅资料已开启：仅依据课程/指南回答（课程资料与系统指南），不联网、不补充外部知识':'开启仅资料：仅依据课程/指南回答（课程资料与系统指南），不联网、不补充外部知识'}" aria-pressed="${Boolean(state.strictSources)}" ${locked?'disabled':''}>`+
            `<span class="text-sm">📚</span> <span class="web-search-text">仅资料</span>`+
          `</button>`+
          (typeof window!=='undefined'&&window.XueyaPlatform?.personalLibraryScope?`<button type="button" class="composer-web ${explicitLibraryScope?'is-active':''}" data-library-chat-scope aria-label="选择资料范围：${e(libraryLabel)}" aria-haspopup="dialog" ${locked?'disabled':''}>${e(libraryLabel)}</button>`:'')+
        `</div>`+
        `<div class="flex items-center gap-3">`+
          `<span class="composer-note text-xs text-on-surface-variant hidden sm:inline"${noteText?'':' hidden'}>${noteText}</span>`+
          (currentPending?`<button class="stop-button" type="button" data-stop-chat>停止生成</button><button class="send-button" type="submit" aria-label="排队追加问题" title="发送后将在当前回答完成后自动继续" ${voiceBusy?'disabled':''}>${sendArrow}</button>`:`<button class="send-button" type="submit" aria-label="发送问题" ${voiceBusy?'disabled':''}>${sendArrow}</button>`)+
        `</div>`+
      `</div>`+
      (voice.phase!=='idle'?`<div class="composer-voice-status" role="status"><span data-voice-status>${e(voice.phase==='requesting'?'请允许浏览器使用麦克风…':recording?'正在录音 · 停止后识别，核对后发送':voice.phase==='transcribing'?'正在识别语音，识别后可编辑文字…':voice.error)}</span>${voice.phase==='error'&&voice.canRetry?button('重试识别','data-retry-voice'):''}${button('取消','data-cancel-voice')}</div>`:'')+
    `</form>`;
  }

  const XueyaDailyCheckin = {
    getToday: function() {
      const d = new Date();
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${y}-${m}-${day}`;
    },
    getYesterday: function() {
      const d = new Date();
      d.setDate(d.getDate() - 1);
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${y}-${m}-${day}`;
    },
    load: function() {
      try {
        const raw = localStorage.getItem('xueya_daily_checkin');
        if (raw) return JSON.parse(raw);
      } catch(e) {}
      return { streak: 0, total: 0, lastDate: '', history: [] };
    },
    save: function(data) {
      try {
        localStorage.setItem('xueya_daily_checkin', JSON.stringify(data));
      } catch(e) {}
    },
    getStatus: function() {
      const data = this.load();
      const today = this.getToday();
      const yesterday = this.getYesterday();
      const isCheckedToday = data.lastDate === today;
      let streak = Number(data.streak) || 0;
      if (!isCheckedToday && data.lastDate && data.lastDate !== yesterday) {
        streak = 0;
      }
      const history = Array.isArray(data.history) ? data.history : [];
      return {
        isCheckedToday,
        streak,
        total: data.total || history.length || 0,
        lastDate: data.lastDate,
        history
      };
    },
    checkin: function() {
      const status = this.getStatus();
      if (status.isCheckedToday) {
        return { already: true, streak: status.streak, total: status.total };
      }
      const today = this.getToday();
      const yesterday = this.getYesterday();
      const data = this.load();
      const wasYesterday = data.lastDate === yesterday;
      const newStreak = wasYesterday ? (Number(data.streak) || 0) + 1 : 1;
      const history = Array.isArray(data.history) ? [...data.history] : [];
      if (!history.includes(today)) history.push(today);
      const updated = {
        streak: newStreak,
        total: history.length,
        lastDate: today,
        history
      };
      this.save(updated);
      return { success: true, streak: newStreak, total: history.length, already: false };
    },
    getWeekDays: function(history) {
      const d = new Date();
      const currentDay = d.getDay();
      const mondayOffset = currentDay === 0 ? -6 : 1 - currentDay;
      const dayNames = ['一', '二', '三', '四', '五', '六', '日'];
      const todayStr = this.getToday();
      const week = [];
      for (let i = 0; i < 7; i++) {
        const target = new Date();
        target.setDate(d.getDate() + mondayOffset + i);
        const yr = target.getFullYear();
        const mo = String(target.getMonth() + 1).padStart(2, '0');
        const da = String(target.getDate()).padStart(2, '0');
        const dateStr = `${yr}-${mo}-${da}`;
        week.push({
          label: dayNames[i],
          dayNum: target.getDate(),
          dateStr,
          isToday: dateStr === todayStr,
          isPast: dateStr < todayStr,
          isChecked: history.includes(dateStr)
        });
      }
      return week;
    },
    celebrate: function(targetEl) {
      try {
        const card = document.querySelector('#dailyCheckinCard');
        if (card) {
          card.classList.remove('checkin-celebrating');
          void card.offsetWidth;
          card.classList.add('checkin-celebrating');
        }
        const rect = targetEl ? targetEl.getBoundingClientRect() : (card ? card.getBoundingClientRect() : null);
        const x = rect ? rect.left + rect.width / 2 : window.innerWidth / 3;
        const y = rect ? rect.top + rect.height / 2 : window.innerHeight / 3;
        const colors = ['#6366f1', '#ec4899', '#f59e0b', '#10b981', '#3b82f6', '#8b5cf6'];
        for (let i = 0; i < 18; i++) {
          const p = document.createElement('div');
          p.className = 'checkin-confetti-particle';
          const angle = (Math.PI * 2 * i) / 18 + (Math.random() - 0.5) * 0.4;
          const dist = 35 + Math.random() * 55;
          const tx = Math.cos(angle) * dist;
          const ty = Math.sin(angle) * dist - 25;
          p.style.setProperty('--tx', `${tx}px`);
          p.style.setProperty('--ty', `${ty}px`);
          p.style.setProperty('--bg', colors[i % colors.length]);
          p.style.left = `${x}px`;
          p.style.top = `${y}px`;
          document.body.appendChild(p);
          setTimeout(() => p.remove(), 850);
        }
      } catch(e) {}
    }
  };
  globalThis.XueyaDailyCheckin = XueyaDailyCheckin;

  function renderCheckinWidget() {
    const status = XueyaDailyCheckin.getStatus();
    const week = XueyaDailyCheckin.getWeekDays(status.history);
    const weekHtml = week.map(day => {
      let statusClass = '';
      let iconMarkup = '';
      if (day.isChecked) {
        statusClass = 'is-checked';
        iconMarkup = '<svg viewBox="0 0 24 24" width="10" height="10" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
      } else if (day.isToday) {
        statusClass = 'is-today';
        iconMarkup = '<span class="today-dot"></span>';
      } else if (day.isPast) {
        statusClass = 'is-missed';
        iconMarkup = '';
      } else {
        statusClass = 'is-future';
        iconMarkup = '';
      }
      return `<div class="checkin-week-item ${statusClass}" title="${day.dateStr} (周${day.label})${day.isChecked ? ' · 已打卡' : (day.isToday ? ' · 今日待打卡' : '')}">`+
        `<span class="week-day-label">周${day.label}</span>`+
        `<div class="week-day-dot">${iconMarkup}</div>`+
      `</div>`;
    }).join('');

    return `<div class="overview-top-bar">`+
      `<div class="daily-checkin-card" id="dailyCheckinCard">`+
        `<div class="checkin-main-row">`+
          `<div class="checkin-icon-badge" aria-hidden="true">`+
            `<svg class="checkin-flame-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">`+
              `<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>`+
            `</svg>`+
          `</div>`+
          `<div class="checkin-content">`+
            `<div class="checkin-title-line">`+
              `<span class="checkin-heading">每日打卡</span>`+
              `<span class="checkin-streak-tag">已坚持学习 <strong class="streak-num">${status.streak}</strong> 天</span>`+
            `</div>`+
            `<p class="checkin-subtitle">${status.isCheckedToday ? '今日已打卡 · 每天进步一点点' : '今日未打卡 · 坚持是最好的习惯'}</p>`+
          `</div>`+
          `<button type="button" class="checkin-action-btn ${status.isCheckedToday ? 'is-checked' : ''}" data-daily-checkin aria-label="${status.isCheckedToday ? '今日已打卡' : '立即打卡'}" title="${status.isCheckedToday ? '今日已打卡，明天继续保持！' : '点击完成今日学习打卡'}">`+
            (status.isCheckedToday ?
              `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg> <span>已打卡</span>` :
              `<span class="checkin-spark-icon" aria-hidden="true">✨</span> <span>立即打卡</span>`
            )+
          `</button>`+
        `</div>`+
        `<div class="checkin-week-bar" role="group" aria-label="本周打卡记录">`+
          weekHtml+
        `</div>`+
      `</div>`+
    `</div>`;
  }

  function overview(){
    const bottomBarHtml = `<div class="overview-bottom-bar">`+
      `<div class="overview-account-card" data-open-settings role="button" tabindex="0" title="点击打开系统设置">`+
        `<div class="user-avatar-wrap">${cartoonAvatarSvg}</div>`+
        `<div class="user-info">`+
          `<div class="user-name-row"><span class="user-nickname">星途学习者</span><span class="user-arrow">›</span></div>`+
          `<span class="user-badge">AI 伴学中</span>`+
        `</div>`+
        `<button type="button" class="overview-settings-btn" data-open-settings aria-label="系统设置" title="系统设置">`+
          `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`+
          `<span>设置</span>`+
        `</button>`+
      `</div>`+
      `<a href="#home" class="overview-home-btn" title="回到首页">`+
        `<span>回到首页</span>`+
        `<span class="home-arrow" aria-hidden="true">↗</span>`+
      `</a>`+
    `</div>`;
    return renderCheckinWidget() + base.renders.overview().replace(/<form id="chatForm"[\s\S]*?<\/form>/,composer()) + bottomBarHtml;
  }

  function getFollowupQuestions(m, state) {
    if (Array.isArray(m.suggestedQuestions) && m.suggestedQuestions.length) {
      return m.suggestedQuestions;
    }
    const text = (m.title || '') + ' ' + (m.text || '');
    const title = String(m.title || '');
    const questions = [];
    if (/循环队列|队列|queue|FIFO|enqueue|dequeue/i.test(title)) {
      questions.push('循环队列怎么区分队空和队满？保留一个空位与计数法有什么区别？');
      questions.push('用数组和用链表实现队列，在时间、空间和扩容上怎么选？');
      questions.push('为什么广度优先搜索（BFS）一定要用队列而不是栈？');
    } else if (/栈|stack|LIFO|push|pop|括号匹配|逆波兰/i.test(title)) {
      questions.push('如何用两个栈实现一个队列，它的均摊时间复杂度是多少？');
      questions.push('单调栈适合解决哪些典型题目？');
      questions.push('顺序栈和链栈在溢出处理和内存开销上有何差异？');
    } else if (/二叉搜索树|BST|二叉树|树高|AVL|平衡树|红黑树/i.test(text)) {
      questions.push('如果二叉搜索树极度倾斜退化为链表，该如何恢复平衡？');
      questions.push('AVL 树与红黑树在插入和查找性能上有什么核心区别？');
      questions.push('如何在代码中用非递归方式实现二叉树遍历？');
    } else if (/快速排序|归并排序|堆排序|冒泡|选择排序|插入排序|排序算法/i.test(text)) {
      questions.push('快速排序在什么特殊数据分布下会退化到 O(n²)？');
      questions.push('归并排序和堆排序各自适用的工业级场景是什么？');
      questions.push('这几种排序算法的空间复杂度和稳定性如何对比？');
    } else if (/哈希|散列表|hash|冲突|拉链法|开放寻址/i.test(text)) {
      questions.push('哈希冲突的常见解决方式（拉链法 vs 开放寻址）各有什么优缺点？');
      questions.push('当哈希表的装载因子过高时，rehash 的渐进式扩容是如何实现的？');
      questions.push('在 Java HashMap 或 Python dict 中底层是如何优化的？');
    } else if (/链表|顺序表|线性表|单链表|双链表/i.test(title)) {
      questions.push('单链表反转的迭代和递归写法分别需要注意哪些边界条件？');
      questions.push('顺序表和链表在随机访问、插入删除和缓存友好性上怎么对比？');
      questions.push('如何用快慢指针判断链表是否存在环并找到入环点？');
    } else if (/进程|线程|死锁|互斥|并发|CPU|调度/i.test(text)) {
      questions.push('死锁产生的四个必要条件是什么，如何在设计中预防？');
      questions.push('进程上下文切换与线程切换在性能开销上有何本质差异？');
      questions.push('常见的进程间通信方式（IPC）有哪些，各自速度如何？');
    } else if (/TCP|UDP|握手|挥手|HTTP|网络/i.test(text)) {
      questions.push('为什么 TCP 挥手需要经历 TIME_WAIT 状态（2MSL）？');
      questions.push('TCP 的拥塞控制机制（慢启动、拥塞避免、快重传）是如何协同工作的？');
      questions.push('HTTP/2 的多路复用与 HTTP/3 基于 QUIC 的改进有什么关键点？');
    } else if (/动态规划|DP|背包|贪心|状态转移/i.test(text)) {
      questions.push('如何判断一个问题是否满足“最优子结构”和“重叠子问题”？');
      questions.push('动态规划的状态转移方程在推导时有哪些系统化的思路？');
      questions.push('空间压缩技巧：如何将二维 DP 数组优化为一维？');
    } else {
      const prevUser = [...(state.messages || [])].reverse().find(msg => msg.role === 'user' && msg.text !== m.title);
      if (prevUser && prevUser.text) {
        questions.push(`结合刚才讨论的「${prevUser.text.slice(0, 16)}」，这个方案有什么优化空间？`);
      } else {
        questions.push('能为我针对刚才解释的要点，出一道经典考查题吗？');
      }
      questions.push('在实际工业生产环境或大型项目中，通常怎么落地该技术？');
      questions.push('这个概念最容易混淆的误区或踩坑点有哪些？');
    }
    m.suggestedQuestions = questions.slice(0, 3);
    return m.suggestedQuestions;
  }

  function getInitialCourseSuggestions(state) {
    if (globalThis.XueyaPromptRecs && typeof globalThis.XueyaPromptRecs.get === 'function') {
      return globalThis.XueyaPromptRecs.get(state, { count: 4, sessionKey: state.sessionId });
    }
    return {
      label: '猜你想问 · 跨学科精选问题',
      items: [
        { tag: '数据结构', text: '红黑树相比 AVL 树为什么在插入删除频繁时性能通常更好？' },
        { tag: '操作系统', text: '虚拟内存分页管理中，快表（TLB）是如何加速地址转换的？' },
        { tag: '计算机网络', text: '为什么 TCP 握手需要三次，而挥手需要四次？TIME_WAIT 状态有何作用？' },
        { tag: '数据库', text: 'MySQL InnoDB 的 B+ 树索引相比哈希索引在范围查询上有什么优势？' }
      ]
    };
  }
  function renderStarterCards(items) {
    return items.map(item => `
            <button type="button" class="suggest-card-item" data-prompt="${e(item.text)}" title="点击立即向星途提问">
              <span class="suggest-tag">${e(item.tag)}</span>
              <span class="suggest-text">${e(item.text)}</span>
              <span class="suggest-arrow">↗</span>
            </button>
          `).join('');
  }

  function deriveSidebarTopic(state) {
    const msgs = Array.isArray(state.messages) ? state.messages : [];
    const idx = Number.isInteger(state.sidebarAskIndex) ? state.sidebarAskIndex : -1;
    const aiMsg = (idx >= 0 && msgs[idx]?.role === 'ai') ? msgs[idx] : [...msgs].reverse().find(m => m && m.role === 'ai');
    if (aiMsg) {
      const headingMatch = String(aiMsg.text || '').match(/^#{1,3}\s+([^\n(（]{2,26})/m);
      if (headingMatch && headingMatch[1]) return headingMatch[1].trim();
      const aiIdx = msgs.indexOf(aiMsg);
      for (let i = aiIdx - 1; i >= 0; i -= 1) {
        if (msgs[i]?.role === 'user' && msgs[i].text) {
          return msgs[i].text.replace(/\s+/g, ' ').trim().slice(0, 22);
        }
      }
    }
    const course = (state.courses || []).find(c => c.id === state.courseId);
    return course?.name || '';
  }

  function getSelectionQuestions(rawText, topicTitle = '', sourceText = '') {
    const text = String(rawText || '').trim();
    const context = (text + ' ' + topicTitle + ' ' + String(sourceText || '').slice(0, 700));
    const chips = [];
    const seen = new Set();
    const add = (icon, label, prompt) => {
      if (chips.length >= 3 || seen.has(label)) return;
      seen.add(label);
      chips.push({ icon, label, prompt });
    };

    // 1. Sentence intent signals (from the highlighted snippet itself)
    if (/就像|好比|仿佛|犹如|类似|比喻|一样|形象|通俗/.test(text)) {
      add('💡', '举个生活例子', `为什么说「${text.slice(0, 24)}」？结合「${topicTitle || '这个概念'}」，再用一个直观例子帮我彻底理解这个比喻，以及它有哪些不严谨的地方。`);
    } else if (/[a-z_][a-z0-9_]*\s*\[|\b(for|while|def|function|return|if)\b|==|!=|\+\+|->/.test(text)) {
      add('🧩', '逐行拆解代码', `请结合「${topicTitle || '当前内容'}」逐行解释这段代码的执行逻辑、关键变量变化与边界条件。`);
    } else if (/O\(|复杂度|均摊|最坏|最好|概率|推导|公式|log|n²/.test(text)) {
      add('📐', '推导复杂度', `请把这里提到的复杂度或公式一步步推导出来，并说明最坏/最好情况是否会退化。`);
    }

    // 2. Domain / topic signals (from snippet + surrounding answer title/body)
    if (/排序|冒泡|快排|快速排序|归并|堆排序|插入排序|选择排序|希尔|基数/.test(context)) {
      add('⚡', '算法执行流程', `以一个小数组为例，逐步演示「${topicTitle || '该排序算法'}」每一轮的比较、交换和范围变化。`);
      add('💡', '举个生活例子', `用更直观的生活类比解释「${topicTitle || '该排序算法'}」的核心思想，以及它和常见排序算法的区别。`);
      add('⚠️', '408考研常考点', `总结「${topicTitle || '该排序算法'}」的时间/空间复杂度、稳定性以及 408 考研常见易错点。`);
    } else if (/树|AVL|红黑树|BST|二叉|图|DFS|BFS|Dijkstra|迪杰斯特拉|拓扑|生成树/i.test(context)) {
      add('⚡', '画清执行流程', `用简单示例分步演示「${topicTitle || '该结构/算法'}」的核心操作与状态变化。`);
      add('⚖️', '对比同类结构', `对比「${topicTitle || '该结构'}」与相近数据结构在适用场景和性能上的核心差异。`);
      add('⚠️', '408考研常考点', `总结「${topicTitle || '该知识点'}」的高频考查形式与容易踩坑的边界条件。`);
    } else if (/链表|顺序表|数组|栈|队列|哈希|散列|hash/i.test(context)) {
      add('⚡', '底层内存与步骤', `讲清「${topicTitle || '该数据结构'}」在内存中的布局与核心操作步骤。`);
      add('💡', '举个生活例子', `用一个贴近生活的例子解释「${topicTitle || '该概念'}」，顺便说明常见误区。`);
      add('⚠️', '408考研常考点', `总结「${topicTitle || '该数据结构'}」的判空/判满、扩容或指针边界等常考点。`);
    } else if (/动态规划|DP|背包|贪心|状态转移/i.test(context)) {
      add('⚡', '状态转移怎么推', `带我一步步推导「${topicTitle || '这个 DP 问题'}」的状态定义、转移方程与初始化。`);
      add('🧩', '空间优化技巧', `讲解这里能不能做滚动数组/一维空间压缩，以及遍历顺序要注意什么。`);
      add('⚠️', '常见易错点', `列举这类题最容易写错的边界条件与贪心/DP 辨析要点。`);
    } else if (/进程|线程|死锁|内存|分页|分段|TLB|调度|文件系统|中断|互斥|信号量/i.test(context)) {
      add('⚡', '内核执行流程', `结合操作系统底层机制，梳理「${topicTitle || '该机制'}」的完整执行与状态转换流程。`);
      add('💡', '通俗类比理解', `用直观例子解释「${topicTitle || '该机制'}」要解决的核心痛点。`);
      add('⚠️', '408考研常考点', `总结「${topicTitle || '该知识点'}」在 408 里的常见计算题与概念辨析易错点。`);
    } else if (/TCP|UDP|HTTP|HTTPS|IP|路由|握手|挥手|拥塞|DNS|OSI|协议/i.test(context)) {
      add('⚡', '报文交互流程', `按时序拆解「${topicTitle || '该协议机制'}」的关键报文交互与状态变化。`);
      add('🛠️', '异常情况处理', `当出现丢包、超时或高延迟时，这一机制是怎么应对和保障可靠性的？`);
      add('⚠️', '408考研常考点', `总结「${topicTitle || '该知识点'}」最常考的参数计算与概念陷阱。`);
    } else if (/CPU|流水线|Cache|指令|总线|补码|浮点|寻址|中断/i.test(context)) {
      add('⚡', '硬件数据通路', `拆解「${topicTitle || '该机制'}」在 CPU/存储层次中的数据流转过程。`);
      add('⚠️', '408考研常考点', `总结这里的典型计算题型与容易忽略的细节（如溢出、对齐、命中率）。`);
      add('💡', '举个直观例子', `用更易懂的例子解释这里为什么需要这样设计。`);
    } else if (/SQL|索引|B\+|事务|MVCC|范式|隔离级别|数据库/i.test(context)) {
      add('⚡', '底层执行原理', `结合存储引擎与索引结构，讲清「${topicTitle || '该机制'}」是怎么执行的。`);
      add('🛠️', '工程实战坑点', `在实际业务高并发/大数据量场景下，这里容易出现什么性能或一致性问题？`);
      add('💡', '举个直观例子', `用一条具体表结构和查询示例来说明它的效果。`);
    } else if (/梯度|损失|正则|Attention|Transformer|CNN|RNN|Agent|RAG|ReAct|Embedding/i.test(context)) {
      add('💡', '直觉与原理', `用直觉和简洁公式解释「${topicTitle || '该概念'}」为什么有效。`);
      add('🛠️', '工程落地细节', `在真实训练或部署链路中，它常见的调参/设计坑点有哪些？`);
      add('⚖️', '对比替代方案', `和传统方法或同类架构相比，它的核心取舍是什么？`);
    }

    // 3. Universal fallbacks to ensure 3 useful chips
    add('💡', '举个生活例子', `用通俗易懂的生活例子解释「${text.slice(0, 30)}」。`);
    add('⚡', '底层执行流程', `拆解这段话背后对应的核心原理与执行步骤。`);
    add('⚠️', '常见易错考点', `针对这段内容，有哪些容易混淆的误区或常考点？`);
    return chips;
  }

  globalThis.XueyaSidebarRecs = { deriveSidebarTopic, getSelectionQuestions };

  function renderSidebarAskMessage(msg) {
    if (msg.role === 'user') {
      return `<div class="sa-msg is-user"><div class="sa-bubble">${e(msg.text)}</div></div>`;
    }
    const thinking = Boolean(msg.pending);
    const body = msg.text && globalThis.XueyaRich && typeof globalThis.XueyaRich.render === 'function'
      ? globalThis.XueyaRich.render(msg.text, { allowedUrls: [] })
      : e(msg.text || (thinking ? '正在思考…' : ''));
    return `<div class="sa-msg is-ai${msg.failed ? ' is-error' : ''}" data-sa-msg-id="${e(msg.id || '')}">` +
      `<div class="sa-ai-head"><span class="sa-ai-avatar" aria-hidden="true">${icon('spark')}</span><strong>星途 AI</strong></div>` +
      `<div class="sa-ai-body rich-content">${body}${thinking && msg.text ? '<span class="stream-cursor" aria-hidden="true"></span>' : ''}</div>` +
      `</div>`;
  }

  function sidebarAskPanel() {
    const msgs = Array.isArray(state.messages) ? state.messages : [];
    const idx = Number.isInteger(state.sidebarAskIndex) ? state.sidebarAskIndex : -1;
    const sourceMsg = (idx >= 0 && msgs[idx]?.role === 'ai') ? msgs[idx] : [...msgs].reverse().find(m => m && m.role === 'ai');
    const topicTitle = state.sidebarAskText ? deriveSidebarTopic(state) : '';
    const chips = state.sidebarAskText ? getSelectionQuestions(state.sidebarAskText, topicTitle, sourceMsg?.text || '') : [];
    const thread = Array.isArray(state.sidebarAskMessages) ? state.sidebarAskMessages : [];
    const busy = Boolean(state.sidebarAskPending);

    return `<aside id="chatSidebarAskPanel" class="chat-sidebar-ask-panel ${state.sidebarAskOpen?'is-open':''}" aria-label="划词追问" ${state.sidebarAskOpen?'':'hidden'}>`+
      `<div class="sidebar-ask-header">`+
        `<div class="sidebar-ask-title-group">`+
          `<span class="sa-head-spark" aria-hidden="true">${icon('spark')}</span>`+
          `<h3 class="sidebar-ask-title">划词追问</h3>`+
          `<span class="sidebar-ask-badge">独立对话</span>`+
        `</div>`+
        `<button type="button" class="sidebar-ask-close" data-close-sidebar-ask aria-label="关闭划词追问">×</button>`+
      `</div>`+
      `<div class="sidebar-ask-body">`+
        (state.sidebarAskText ? `
          <div class="sidebar-ask-quote-card">
            <div class="quote-card-header">
              <span class="quote-icon" aria-hidden="true">❝</span>
              <span>选中内容</span>
            </div>
            <blockquote class="quote-card-text">${e(state.sidebarAskText)}</blockquote>
            ${topicTitle ? `<div class="quote-card-source">《${e(topicTitle)}》</div>` : ''}
          </div>
          <div class="sidebar-ask-thread" data-sidebar-ask-thread role="log" aria-label="划词追问对话">
            ${thread.length ? thread.map(renderSidebarAskMessage).join('') : '<p class="sa-thread-hint">点下方推荐词句，或在底部输入你的疑问，这里会独立作答、不打断主对话。</p>'}
          </div>
        ` : `
          <div class="sidebar-ask-empty-guide">
            <div class="empty-guide-icon">✦</div>
            <h4>划词追问已就绪</h4>
            <p>在左侧回答中划选任意词句，点击<strong>【侧边提问】</strong>，即可在此独立追问、不影响主对话。</p>
          </div>
        `)+
      `</div>`+
      `<div class="sidebar-ask-footer">`+
        (chips.length ? `<div class="sidebar-ask-chip-row">${chips.map(c => `<button type="button" class="sa-pill-chip" data-sidebar-chip-prompt="${e(c.prompt)}" title="${e(c.prompt)}" ${busy?'disabled':''}><span class="sa-chip-ico" aria-hidden="true">${c.icon}</span><span>${e(c.label)}</span></button>`).join('')}</div>` : '')+
        `<form id="sidebarAskForm" class="sidebar-ask-composer">`+
          `<label class="sr-only" for="sidebarAskInput">侧边追问输入框</label>`+
          `<textarea id="sidebarAskInput" class="sidebar-ask-textarea" placeholder="${state.sidebarAskText ? '输入对选中内容继续追问的问题…' : '先在左侧划选内容，或直接输入问题…'}" rows="2" maxlength="4000">${e(state.sidebarAskDraft||'')}</textarea>`+
          `<div class="sa-composer-bar">`+
            `<div class="sa-composer-tools">`+
              `<button type="button" class="sa-tool-btn" data-sidebar-clear-thread title="清空当前追问记录" aria-label="清空当前追问记录" ${thread.length||state.sidebarAskDraft?'':'disabled'}><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6m3 0V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/></svg></button>`+
              (state.sidebarAskText ? `<button type="button" class="sa-tool-btn" data-sidebar-fill-composer title="带入主输入框" aria-label="带入主输入框"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6M10 14L21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg></button>` : '')+
            `</div>`+
            (busy
              ? `<button type="button" class="sa-send-btn is-stop" data-sidebar-stop>停止</button>`
              : `<button type="submit" class="sa-send-btn" data-sidebar-send><span>发送</span><span aria-hidden="true">→</span></button>`)+
          `</div>`+
        `</form>`+
      `</div>`+
    `</aside>`;
  }

  function message(m,index){
    if(m.role==='user')return `<article class="message user-message" data-message-id="${e(m.id||index)}"><div class="message-body">${m.images?.length?`<div class="sent-image-gallery">${m.images.map(ref=>`<button type="button" class="sent-image-thumb" data-message-image="${e(ref.key)}" title="${e(ref.name)}" aria-label="放大图片 ${e(ref.name)}"><img data-sent-image="${e(ref.key)}" ${ctx.getMessageImage?.(ref)?`src="${e(ctx.getMessageImage(ref))}"`:'hidden'} alt="${e(ref.name)}" title="${e(ref.name)}"><span data-image-missing ${ctx.getMessageImage?.(ref)?'hidden':''}>${e(ref.name)} · 读取图片</span></button>`).join('')}</div>`:''}<p>${e(m.text)}</p>${(m.attachmentNames||m.imageNames)?.length?`<small>附件：${(m.attachmentNames||m.imageNames).map(e).join('、')}</small>`:''}${m.transcript?`<details><summary>已核对的语音文字</summary><p>${e(m.transcript)}</p></details>`:''}</div></article>`;
    const interactive=Boolean(state.agentFeatures?.interactive&&state.agentFeatures?.configured);
    const isThinking=m.engine==='正在回答';
    const durationSec=Number.isFinite(m.thinkingSeconds)?m.thinkingSeconds:Number.isFinite(m.timings?.totalMs)?Math.max(1,Math.round(m.timings.totalMs/1000)):Number.isFinite(m.timings?.phasesMs?.evidenceReview)?Math.max(1,Math.round(m.timings.phasesMs.evidenceReview/1000)):null;
    const hasThinking=Boolean(m.reasoning||m.progress||(isThinking&&!m.text));
    const thinkingLabel=isThinking?'思考中…':('已思考'+(durationSec?`（用时 ${durationSec} 秒）`:''));
    const thinkingText=m.reasoning||m.progress||'正在思考并核查课程依据…';
    const thinkingBlock=hasThinking?`<details class="thinking-box" ${isThinking?'open':''}><summary class="thinking-summary"><span class="thinking-spark">✳</span><span class="thinking-label">${e(thinkingLabel)}</span><span class="thinking-arrow">▾</span></summary><div class="thinking-content">${e(thinkingText)}</div></details>`:'';
    const renderedBody=m.text?rich.render(m.text,{allowedUrls:allowedSourceUrls(m.sources)}):(isThinking&&!hasThinking?'<p class="streaming-placeholder">正在组织回答…</p>':'');
    const isReadingThis=Boolean(ctx.isSpeaking?.(m.text)||globalThis.XueyaTTS?.isPlaying?.(m.text));
    const myFeedback=state.feedback?.find(f=>f.messageId===(m.id||String(index)));
    const copySvg='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
    const ttsSvg=isReadingThis?'<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><rect x="15" y="9" width="6" height="6" rx="1" fill="currentColor"/></svg>':'<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';
    const thumbUpSvg=`<svg viewBox="0 0 24 24" width="16" height="16" fill="${myFeedback?.rating==='helpful'?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>`;
    const thumbDownSvg=`<svg viewBox="0 0 24 24" width="16" height="16" fill="${myFeedback?.rating==='unhelpful'?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3zm7-13h3a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-3"/></svg>`;
    const alertSvg=`<svg viewBox="0 0 24 24" width="16" height="16" fill="${myFeedback?.rating==='incorrect'?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`;
    const branchSvg='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>';
    const regenSvg='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>';
    const actionButtons=!isThinking&&!m.failed&&!m.cancelled?`<div class="message-actions doubao-action-bar" role="toolbar" aria-label="回答操作"><button type="button" class="action-icon-btn" data-copy-message="${index}" title="复制回答" aria-label="复制回答">${copySvg}</button><button type="button" class="action-icon-btn ${isReadingThis?'is-playing':''}" data-tts-read="${index}" title="${isReadingThis?'停止朗读':'语音朗读'}" aria-label="${isReadingThis?'停止朗读':'语音朗读'}">${ttsSvg}</button><button type="button" class="action-icon-btn ${myFeedback?.rating==='helpful'?'is-active is-helpful':''}" data-feedback="${index}" data-rating="helpful" title="赞" aria-label="赞">${thumbUpSvg}</button><button type="button" class="action-icon-btn ${myFeedback?.rating==='unhelpful'?'is-active is-unhelpful':''}" data-feedback="${index}" data-rating="unhelpful" title="踩" aria-label="踩">${thumbDownSvg}</button><button type="button" class="action-icon-btn" data-branch="${index}" title="新建分支（从此处开启新对话）" aria-label="新建分支（从此处开启新对话）">${branchSvg}</button><button type="button" class="action-icon-btn action-icon-warn ${myFeedback?.rating==='incorrect'?'is-active':''}" data-feedback="${index}" data-rating="incorrect" title="引用或内容有误（报错）" aria-label="引用或内容有误（报错）">${alertSvg}</button><button type="button" class="action-icon-btn" data-regenerate="${index}" title="重新生成" aria-label="重新生成">${regenSvg}</button></div>`:'';
    const activeEngine=String(m.engine||'').replace(/^DeepSeek\s*/,'').trim();
    const suggestionsBlocked=isThinking||m.failed||m.cancelled||INCOMPLETE_STATUS.includes(m.answerStatus)||GUIDE_ENGINES.includes(activeEngine)||GUIDE_ENGINES.includes(m.engine);
    const followupBlock = (!suggestionsBlocked && m.text && !m.artifacts?.studyPlanning && !m.artifacts?.quiz) ?
      `<div class="suggested-followup-box" data-parent-index="${index}"><div class="suggested-followup-title"><span class="suggested-spark">✦</span><span>用户可能会提问的问题：</span></div><div class="suggested-chips">${getFollowupQuestions(m, state).map(q => `<button type="button" class="suggested-chip" data-prompt="${e(q)}" title="点击直接向星途提问"><span>${e(q)}</span><span class="chip-arrow" aria-hidden="true">↗</span></button>`).join('')}</div></div>` : '';
    const engineLabel=INCOMPLETE_STATUS.includes(m.answerStatus)&&activeEngine!=='已停止'?'回答未完成':(activeEngine||'资料问答');
    const sourceCount=Array.isArray(m.sources)?m.sources.length:0;
    const metaParts=[e(engineLabel)];
    if(sourceCount>0)metaParts.push(sourceCount+' 个来源');
    if(Number.isFinite(m.timings?.totalMs))metaParts.push((m.timings.totalMs/1000).toFixed(1)+' 秒');
    const metaText=metaParts.join(' · ');
    const noticeRows=messageNotices(m);
    const noticesBlock=noticeRows.length?`<div class="message-notices">${noticeRows.map(item=>`<p class="capability-note message-notice${item.code==='ANSWER_PARTIAL'?' message-partial-note':''}" role="status">${e(item.message)}</p>`).join('')}</div>`:'';
    const linksBlock=messageLinks(m);
    const mcpTraceBlock=globalThis.XueyaMCPTrace?.render?globalThis.XueyaMCPTrace.render(m):'';
    return `<article class="message ai-message ${isThinking?'loading-message':''}${INCOMPLETE_STATUS.includes(m.answerStatus)?' is-incomplete':''}" data-message-index="${index}" data-message-id="${e(m.id||index)}"${m.answerStatus?` data-answer-status="${e(m.answerStatus)}"`:''}><div class="message-avatar">${icon('spark')}</div><div class="message-body"><div class="message-meta"><strong>星途</strong><span ${isThinking?'hidden':''}>${metaText}</span></div>${thinkingBlock}${mcpTraceBlock}<div class="rich-content">${renderedBody}${isThinking&&m.text?'<span class="stream-cursor" aria-hidden="true"></span>':''}</div>${noticesBlock}${citations(m.sources)}${linksBlock}${globalThis.XueyaStudyChat?.markup(m)||''}${globalThis.XueyaStudyQuiz?.markup(m)||''}${globalThis.XueyaAgentRuns?.markup(m,index,interactive)||''}${actionButtons}${followupBlock}</div></article>`;
  }
  function explicitScope(){try{const v=JSON.parse(localStorage.getItem((window.XueyaDataKey||((key)=>key))('xueya-c-learning:'+state.courseId+':scope:'+state.sessionId)));return Array.isArray(v)?v:null;}catch{return null;}}
  
  function renderSessionListContent(limit){
    const limitCount = Number.isInteger(limit) && limit > 0 ? limit : 0;
    const q = (state.sessionQuery || '').trim().toLowerCase();
    const filtered = state.sessions.filter(s => {
      if (!q) return true;
      const fullText = (s.title + ' ' + (s.messages || []).map(m => m.text).join(' ')).toLowerCase();
      return fullText.includes(q);
    });
    const activeSessions = filtered.filter(s => !s.archived);
    const archivedList = limitCount ? [] : filtered.filter(s => s.archived);
    const pool = limitCount ? activeSessions.filter(s => (s.messages || []).length) : activeSessions;
    const ordered = limitCount ? pool : [...pool.filter(s => s.pinned), ...pool.filter(s => !s.pinned)];
    const shown = limitCount ? ordered.slice(0, limitCount) : ordered;
    const pinnedList = shown.filter(s => s.pinned);
    const recentList = shown.filter(s => !s.pinned);

    if (!shown.length && !archivedList.length) {
      return limitCount
        ? `<div class="sidebar-session-empty"><span>还没有 AI 对话</span><a href="#space/ask">问第一个问题 <span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span></a></div>`
        : '<p class="panel-description px-2 py-1 text-xs text-on-surface-variant">没有匹配的对话。</p>';
    }

    return (pinnedList.length ? `<div class="stitch-session-group-title session-group-title">已置顶</div>${pinnedList.map(renderSessionItem).join('')}` : '') +
      (recentList.length ? `<div class="stitch-session-group-title session-group-title">最近</div>${recentList.map(renderSessionItem).join('')}` : '') +
      (limitCount
        ? `<a class="sidebar-session-more" href="#space/ask">查看全部对话<span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span></a>`
        : `<details class="session-group-archived" ${state.archivedOpen || archivedList.some(s=>s.id===state.sessionId)?'open':''}>`+
            `<summary class="stitch-session-group-title session-group-title session-archived-summary" data-toggle-archived>`+
              `<span class="archived-summary-left">${archiveIconSvg}<span>已归档 (${archivedList.length})</span></span>`+
              `<span class="archived-arrow">▾</span>`+
            `</summary>`+
            `<div class="archived-session-list">`+
              (archivedList.length ? archivedList.map(renderSessionItem).join('') : '<p class="panel-description panel-description-sm px-2 py-1 text-xs text-on-surface-variant">暂无已归档对话</p>')+
            `</div>`+
          `</details>`);
  }
  globalThis.XueyaWorkspaceSessionList = renderSessionListContent;
function chat(){
    const rec = getInitialCourseSuggestions(state);
    if (!state.messages.length && globalThis.XueyaPromptRecs && typeof globalThis.XueyaPromptRecs.ensureLoaded === 'function') {
      globalThis.XueyaPromptRecs.ensureLoaded(() => {
        const grid = document.getElementById('starterSuggestionsGrid');
        if (!grid) return;
        const next = getInitialCourseSuggestions(state);
        grid.innerHTML = renderStarterCards(next.items);
        const sub = document.querySelector('[data-suggest-subtitle]');
        if (sub) sub.textContent = next.label;
      });
    }

    const emptyWorkbench = `<div class="chat-empty-workbench">`+
      `<div class="chat-empty-glow-icon">`+
        `<img src="assets/mark.svg" alt="" width="28" height="28">`+
      `</div>`+
      `<h1 class="chat-empty-headline font-headline-lg">从一个问题开始，走向真正理解。</h1>`+
      `<div class="chat-empty-suggest-card">`+
        `<div class="chat-empty-card-head">`+
          `<div class="flex items-center gap-2">`+
            `<span class="w-2 h-2 rounded-full bg-indigo-600"></span>`+
            `<span class="text-xs font-bold text-on-surface" data-suggest-subtitle>${e(rec.label)}</span>`+
          `</div>`+
          `<button type="button" class="text-xs text-on-surface-variant hover:text-primary flex items-center gap-1.5 transition-colors cursor-pointer py-1 px-2 rounded-lg hover:bg-primary-fixed/50" data-refresh-suggestions title="换一批推荐问题">`+
            `<span class="material-symbols-outlined text-[15px]">sync</span>`+
            `<span>换一批</span>`+
          `</button>`+
        `</div>`+
        `<div class="chat-empty-grid" id="starterSuggestionsGrid">`+
          renderStarterCards(rec.items)+
        `</div>`+
      `</div>`+
    `</div>`;

    return `<div class="workspace-chat"><div class="chat-main">`+
      `<div class="chat-thread" id="chatThread" data-session-id="${e(state.sessionId)}" tabindex="0" aria-label="对话记录" aria-live="polite" aria-busy="${Boolean(ctx.isSessionPending?ctx.isSessionPending(state.sessionId):state.pending)}">`+
        (state.messages.length ? state.messages.map(message).join('') : emptyWorkbench)+
      `</div>`+
      composer()+
    `</div>`+sidebarAskPanel()+`</div>`;
  }
  function documentRows(query=''){
    const list=state.documents.filter(d=>(!globalThis.XueyaPlatform?.available||!d.remote)&&((d.name+' '+(d.tags||[]).join(' ')+' '+(d.chapter||'')).toLowerCase().includes(query.toLowerCase())));
    return list.length?list.map(d=>`<article class="document-row ${d.superseded?'document-history':''}"><span class="document-icon">${icon('file')}</span><div class="document-copy"><strong>${e(d.name)}</strong><small>${e(d.meta||'')} · v${Number(d.version)||1}${d.superseded?' · 历史版本':''}</small><div class="document-tags">${(d.tags||[]).map(t=>`<span>${e(t)}</span>`).join('')}${d.chapter?`<span>${e(d.chapter)}</span>`:''}</div></div><span class="status-pill ${!d.chunks?.length&&!L.sources.some(s=>s.documentId===d.id)?'pending':''}">${e(d.status)}</span><div class="row-actions">${d.chunks?.length&&!d.superseded?button('生成题库',`data-generate-questions="${e(d.id)}"`):''}${button('原文',`data-document="${e(d.id)}" aria-label="查看 ${e(d.name)}"`)}${button('整理',`data-edit-document="${e(d.id)}"`)}${!L.documents.some(s=>s.id===d.id)?`${button('新版本',`data-version-document="${e(d.id)}"`)}${!d.chunks?.length?button('重选原件',`data-retry-document="${e(d.id)}"`):''}${button('移除',`data-remove-document="${e(d.id)}" aria-label="移除 ${e(d.name)}"`)}`:''}</div></article>`).join(''):'<div class="empty-state"><h2>这里还没有资料</h2><p>添加讲义或笔记，也可换个关键词搜索。</p></div>';
  }
  function queue(){return getQueue().length?`<section class="panel upload-progress" aria-label="资料处理进度"><h2>资料处理</h2>${getQueue().map(item=>`<div class="queue-item"><strong>${e(item.name)}</strong><span role="status">${e(item.status)}</span><progress max="100" value="${item.progress}" aria-label="${e(item.name)}处理进度"></progress>${item.failed?button('重试',`data-retry-upload="${e(item.id)}"`):''}</div>`).join('')}</section>`:'';}
  function library(){const local=state.documents.filter(d=>!d.remote);return `${heading('课程资料','上传讲义或笔记，开始学习。')}<input type="file" id="fileInput" accept=".txt,.md,.pdf,.docx${service.capabilities.uploadDocument?',.pptx':''}" multiple hidden><div class="upload-zone library-primary-upload" id="uploadZone"><div class="upload-zone-left">${icon('upload')}<div><h2>上传你的课程资料</h2><p>支持拖入文件或批量选择 · TXT / MD / PDF / DOCX${service.capabilities.uploadDocument?' / PPTX':''}</p></div></div>${button('上传资料','data-upload','button-blue')}</div><div id="uploadProgress">${queue()}</div><details id="localLibraryRecords" class="library-local-records"><summary>内置示例与本地旧资料 · ${local.length} 份</summary><section class="panel"><div class="list-toolbar"><input type="search" class="filter-input" id="librarySearch" placeholder="搜索本地资料" aria-label="搜索课程资料" value="${e(state.libraryQuery)}"></div><div id="documentList">${documentRows(state.libraryQuery)}</div></section></details><p class="library-note">上传后自动解析并显示在下方。扫描件需要配置文字识别服务。</p>`;}
  function practice(){return base.renders.practice();}
  function review(){return base.renders.review();}
  function media(){return `${heading('图片、声音，也能成为学习材料。','选择文件后预览，再交给已接通的学习服务。')}<div class="media-grid">${[['transcribe','课程录音','audio/*','上传音频并转写'],['video','课程片段','video/*','提取片段要点']].map(([name,title,accept,label])=>`<section class="panel media-panel"><h2>${title}</h2><p class="panel-description">${name==='transcribe'?'保留原音频与实际片段时间，转写可修改。':'片段分析会标明实际采样与时间，不等于观察所有帧。'}</p><label class="form-field">选择本地文件<input type="file" data-media-file="${name}" accept="${accept}"></label><span class="media-filename">${e(state.mediaFiles?.[name]||'尚未选择文件')}</span>${state.mediaPreviews?.[name]?`<${name==='video'?'video':'audio'} id="mediaPreview-${name}" class="media-preview" controls preload="metadata" src="${e(state.mediaPreviews[name])}" aria-label="本地${title}预览"></${name==='video'?'video':'audio'}>`:''}${button(label,`data-media-run="${name}" ${service.capabilities[name]?'':'disabled'}`,'button-blue')}${service.capabilities[name]?'':unavailable(title+'服务')}</section>`).join('')}<section class="panel media-panel"><h2>语音讲解</h2><label class="form-field">想听的内容<textarea id="speechText" rows="4" maxlength="6000" placeholder="粘贴或输入需要讲解的重点">${e(state.speechText||'')}</textarea></label>${button('生成语音',`data-media-run="speak" ${service.capabilities.speak?'':'disabled'}`,'button-blue')}${service.capabilities.speak?'':unavailable('语音合成')}</section><section class="panel media-panel"><h2>拍照与图表问答</h2><p class="panel-description">在资料问答中添加图片，选择课程资料作为依据；先确认图像服务已接通。</p><a class="button button-outline button-small" href="#space/ask">进入图文问答 →</a>${service.capabilities.imageChat?'':unavailable('图像理解')}</section></div><div id="mediaJob">${state.mediaJob?`<section class="panel media-job" role="status"><strong>${e(state.mediaJob.label)}</strong>${state.mediaJob.running?button('停止处理','data-stop-media'):''}${state.mediaJob.error?`<p>${e(state.mediaJob.error)}</p>`:''}</section>`:''}</div>${state.mediaResults?.length?`<section class="panel media-results"><h2>处理结果</h2>${state.mediaResults.map((r,i)=>`<article><h3>${e(r.title)}</h3><div class="rich-content">${rich.render(r.text)}</div>${r.audioURL?`<audio controls src="${e(r.audioURL)}"></audio>`:''}${Array.isArray(r.segments)?r.segments.map(s=>`<p>${Number.isFinite(Number(s.start))&&r.inputToken&&r.inputToken===state.mediaTokens?.[r.kind]?button(Number(s.start).toFixed(1)+'s',`data-seek-media="${i}" data-seconds="${Math.max(0,Number(s.start))}"`):Number.isFinite(Number(s.start))?Number(s.start).toFixed(1)+'s':'时间未提供'} · ${e(s.text)}</p>`).join(''):''}${button('编辑并保存笔记',`data-media-note="${i}"`)}</article>`).join('')}</section>`:''}`;}
  return{titles:{...base.titles,media:'录音与视频工具'},renders:{...base.renders,overview,ask:chat,chat,library,practice,review,media},messageHtml:message,documentRows,currentQuestions:base.currentQuestions};
}
return{createViews};
});
