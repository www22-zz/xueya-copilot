/* A local UI companion. Animation/navigation never call a model. */
(() => {
  'use strict';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const safeCompanionHash = hash => typeof hash === 'string' && /^#space\/[A-Za-z0-9_\/-]+$/.test(hash) && !hash.includes('..');
  const safeCompanionLinks = value => Array.isArray(value) ? value.filter(link => link && typeof link.title === 'string' && link.title.trim() && safeCompanionHash(link.hash)).map(link => ({title:link.title.trim().slice(0,120), hash:link.hash.trim()})).slice(0, 6) : [];
  const HISTORY_LIMIT = 12, HISTORY_CHARS = 4000, HISTORY_TOTAL_CHARS = 16000;
  function companionHistoryPayload(rows) {
    const cleaned = [];
    for (const row of (Array.isArray(rows) ? rows : []).slice(-HISTORY_LIMIT)) {
      if (!row || !['user', 'assistant'].includes(row.role) || typeof row.text !== 'string') continue;
      const content = row.text.trim().slice(0, HISTORY_CHARS);
      if (content) cleaned.push({role: row.role, content});
    }
    const kept = [];
    let total = 0;
    for (let index = cleaned.length - 1; index >= 0; index--) {
      const item = cleaned[index], size = item.content.length;
      if (total + size > HISTORY_TOTAL_CHARS && kept.length) break;
      kept.unshift(item); total += size;
    }
    return kept;
  }
  function companionNoticeRows(value) {
    const rows = [];
    for (const item of Array.isArray(value) ? value : []) {
      const message = typeof item === 'string' ? item : (item && typeof item === 'object' && typeof item.message === 'string' ? item.message : '');
      const text = message.trim();
      if (!text || rows.some(row => row.message === text)) continue;
      rows.push({code: item && typeof item === 'object' && typeof item.code === 'string' ? item.code.slice(0, 80) : '', message: text.slice(0, 500)});
      if (rows.length >= 8) break;
    }
    return rows;
  }
  function companionSource(source) {
    if (!source || typeof source !== 'object') return null;
    const copy = {...source};
    if (typeof copy.quote !== 'string' || !copy.quote) copy.quote = typeof copy.excerpt === 'string' ? copy.excerpt : (typeof copy.content === 'string' ? copy.content : '');
    if (!copy.location && typeof copy.path === 'string') copy.location = copy.path;
    if (!copy.title) copy.title = '系统指南依据';
    return copy;
  }
  let instance;
  function create({ask, getCourseId = () => 'course-default', getBusy = () => false, navigate = hash => { location.hash = hash; }, openSource = () => {}} = {}) {
    const key = (window.XueyaDataKey || (k => k))('study-companion-v1');
    let preferences = {}, course = String(getCourseId()), messages = [], busy = false, controller, timer, speechTimer, destroyed = false;
    let todayPlan = null, todayStage = null, todayDate = '', tab = 'chat', opened = false, lastDrag = false, messageSeq = 0;
    let paintScheduled = false, paintFrame = null, paintRow = null, paintArticle = null, paintArticleId = '';
    const newMessageId = () => typeof globalThis.crypto?.randomUUID === 'function' ? globalThis.crypto.randomUUID() : 'companion-' + (++messageSeq) + '-' + Date.now().toString(36);
    const ensureMessageId = row => { if (!row || typeof row !== 'object') return null; if (!row.id) row.id = newMessageId(); return row.id; };
    try { const saved = JSON.parse((window.XueyaWorkspaceStorage||localStorage).getItem(key) || '{}'); preferences = saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {}; } catch {}
    const root = document.createElement('aside');
    root.className = 'study-companion'; root.dataset.state = 'idle'; root.setAttribute('aria-label', '小涯学习伙伴');
    root.innerHTML = `<div class="companion-dock" data-companion-dock>
      <span class="companion-speech" data-companion-speech hidden></span>
      <button type="button" class="companion-robot" data-companion-robot aria-label="打开小涯学习伙伴，可拖动移动" aria-expanded="false">
        <svg class="companion-art" viewBox="0 0 100 120" aria-hidden="true"><defs><linearGradient id="companion-shell" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#91acff"/><stop offset=".55" stop-color="#6877ed"/><stop offset="1" stop-color="#895bd6"/></linearGradient><linearGradient id="companion-screen" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#263966"/><stop offset="1" stop-color="#101b36"/></linearGradient></defs>
        <ellipse class="companion-shadow" cx="50" cy="111" rx="24" ry="4" fill="#8b8cfc" opacity=".2"/>
        <g class="companion-body"><path d="M50 18v-8" stroke="#b0bfff" stroke-width="3"/><circle cx="50" cy="8" r="4" fill="#9bf6ee"/>
          <g class="companion-arm companion-arm-left"><rect x="23" y="78" width="13" height="23" rx="6" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/></g>
          <g class="companion-arm companion-arm-right"><rect x="64" y="78" width="13" height="23" rx="6" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/></g>
          <rect x="34" y="74" width="32" height="30" rx="10" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/>
          <path d="M43 86l5 4-5 4m10 0h6" fill="none" stroke="#d9ffff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
          <rect x="36" y="101" width="12" height="8" rx="4" fill="#727dde"/><rect x="53" y="101" width="12" height="8" rx="4" fill="#727dde"/>
          <path d="M24 30c-5-12 10-19 18-13 6-9 20-8 25 1 11-3 21 7 17 17 9 8 6 23-3 27 1 11-10 19-20 15-7 5-19 5-26-1-12 2-22-8-19-19-9-9-5-23 8-27Z" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/>
          <path d="M26 30c2-5 6-7 11-7" fill="none" stroke="#c4d3ff" stroke-width="3" stroke-linecap="round" opacity=".8"/>
          <rect x="24" y="32" width="52" height="34" rx="10" fill="url(#companion-screen)" stroke="#a0b6ff" stroke-opacity=".55" stroke-width="1.5"/>
          <g class="companion-face"><path d="m35 43 8 6-8 6m19 1h10" fill="none" stroke="#a1fff2" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></g>
          <g class="companion-thinking" fill="#a1fff2"><circle cx="37" cy="49" r="3"/><circle cx="50" cy="49" r="3"/><circle cx="63" cy="49" r="3"/></g>
        </g></svg>
      </button><div class="companion-dock-actions"><button type="button" data-companion-wave aria-label="和小涯打招呼">✦</button><button type="button" data-companion-open title="打开对话">小涯</button><button type="button" data-companion-minimize aria-label="收起小人物">−</button></div>
    </div><button type="button" class="companion-restore" data-companion-restore aria-label="展开小涯学习伙伴" hidden>✦ 小涯</button>
    <section class="companion-panel" data-companion-panel role="dialog" aria-modal="false" aria-labelledby="companionTitle" hidden>
      <header class="companion-header"><div><span class="companion-status-dot"></span><strong id="companionTitle">小涯</strong><small data-companion-status>你的学习伙伴</small></div><button type="button" data-companion-close aria-label="收起小涯对话">×</button></header>
      <nav class="companion-tabs" aria-label="学习伙伴功能"><button type="button" data-companion-tab="chat" aria-pressed="true">聊一聊</button><button type="button" data-companion-tab="today" aria-pressed="false">今日学习</button></nav>
      <div class="companion-chat" data-companion-chat><div class="companion-messages" data-companion-messages role="log" aria-label="小涯对话" tabindex="0"></div>
        <button type="button" class="chat-scroll-bottom companion-scroll-bottom" data-companion-scroll-bottom aria-label="回到最新" hidden>↓ 回到最新</button>
        <form class="companion-form" data-companion-form><label class="visually-hidden" for="companionQuestion">向小涯提问</label><textarea id="companionQuestion" data-companion-input rows="2" maxlength="2000" placeholder="问我一道题，或聊聊学习…"></textarea>
          <div class="companion-send-row"><small>沿用星途模型 · 发送时可能产生费用</small><button type="submit" data-companion-send disabled>发送</button><button type="button" data-companion-stop hidden>停止</button></div></form>
      </div><div class="companion-today" data-companion-today hidden></div>
    </section>`;
    document.body.append(root);
    const find = selector => root.querySelector(selector), dock = find('[data-companion-dock]'), panel = find('[data-companion-panel]'), input = find('[data-companion-input]');
    const restore = find('[data-companion-restore]'), dockActions = find('.companion-dock-actions');
    const list = find('[data-companion-messages]'), scrollLatest = find('[data-companion-scroll-bottom]');
    root.addEventListener('click', event => event.stopPropagation());
    function updateScrollButton() { if (scrollLatest && scroll) scrollLatest.hidden = !scroll.getState().canJumpToLatest; }
    const scroll = window.XueyaChatScroll?.create({
      getContainer: () => find('[data-companion-messages]'),
      itemSelector: '[data-message-id]',
      topOffset: 8,
      onChange: updateScrollButton
    }) || null;
    if (scrollLatest) scrollLatest.onclick = () => { scroll?.jumpToLatest(); updateScrollButton(); };
    function historyKey() { return key + ':chat:' + course; }
    function loadMessages() { try { const rows = JSON.parse((window.XueyaWorkspaceStorage||localStorage).getItem(historyKey()) || '[]'); messages = Array.isArray(rows) ? rows.filter(row => row && ['user','assistant'].includes(row.role) && typeof row.text === 'string').map(row => { const value = {...row, sources:Array.isArray(row.sources) ? row.sources : [], links:safeCompanionLinks(row.links)}; ensureMessageId(value); return value; }) : []; } catch { messages = []; } }
    function saveMessages() { try { (window.XueyaWorkspaceStorage||localStorage).setItem(historyKey(), JSON.stringify(messages.filter(row => !row.pending))); } catch { say('本机空间不足，本次对话暂未保存。'); } }
    function savePreferences() { try { (window.XueyaWorkspaceStorage||localStorage).setItem(key, JSON.stringify(preferences)); } catch {} }
    function setState(value) { clearTimeout(timer); root.dataset.state = value; }
    function say(text) { clearTimeout(speechTimer); const speech = find('[data-companion-speech]'); speech.textContent = text; speech.hidden = false; const box = dock.getBoundingClientRect(); speech.style.transform = 'none'; speech.style.left = Math.max(12, Math.min(innerWidth - speech.offsetWidth - 12, box.left + 48 - speech.offsetWidth / 2)) - box.left + 'px'; speech.style.bottom = box.top < 70 ? 'auto' : '124px'; speech.style.top = box.top < 70 ? '124px' : 'auto'; speechTimer = setTimeout(() => { speech.hidden = true; }, 3200); }
    function composerBounds() {
      const box = (typeof document.getElementById === 'function' ? document.getElementById('chatForm') : null)?.getBoundingClientRect();
      return box && box.width && box.height && box.bottom > 0 && box.top < innerHeight ? box : null;
    }
    function positionOutsideComposer(x, y, width, height) {
      const maxX = Math.max(8, innerWidth - width - 8), maxY = Math.max(8, innerHeight - height - 8);
      const clamp = (left, top) => ({left:Math.max(8, Math.min(maxX,left)), top:Math.max(8, Math.min(maxY,top))});
      const preferred = clamp(x,y), box = composerBounds();
      if (!box) return preferred;
      const gap = 8;
      const overlaps = p => p.left < box.right + gap && p.left + width > box.left - gap && p.top < box.bottom + gap && p.top + height > box.top - gap;
      if (!overlaps(preferred)) return preferred;
      const candidates = [clamp(preferred.left,box.top-height-gap), clamp(box.right+gap,preferred.top), clamp(box.left-width-gap,preferred.top), clamp(preferred.left,box.bottom+gap)];
      return candidates.filter(p => !overlaps(p)).sort((a,b) => Math.hypot(a.left-preferred.left,a.top-preferred.top)-Math.hypot(b.left-preferred.left,b.top-preferred.top))[0] || preferred;
    }
    function placePanel() {
      const box = dock.getBoundingClientRect(), width = Math.min(360, innerWidth - 24), height = Math.min(510, innerHeight - 24);
      panel.style.width = width + 'px'; panel.style.height = height + 'px';
      const position = positionOutsideComposer(box.left > innerWidth / 2 ? box.left - width - 12 : box.right + 12, box.bottom - height, width, height);
      panel.style.left = position.left + 'px'; panel.style.top = position.top + 'px';
    }
    function placeDock(x = preferences.x, y = preferences.y) {
      x = Number.isFinite(x) ? x : innerWidth - 112; y = Number.isFinite(y) ? y : innerHeight - 140;
      const height = Math.max(140, dockActions.offsetTop + dockActions.offsetHeight);
      const position = positionOutsideComposer(x,y,96,height);
      dock.style.left = position.left + 'px'; dock.style.top = position.top + 'px';
      if (!restore.hidden) {
        const width = restore.offsetWidth, height = restore.offsetHeight;
        const compact = positionOutsideComposer(innerWidth-width-18,innerHeight-height-18,width,height);
        restore.style.left = compact.left + 'px'; restore.style.top = compact.top + 'px';
        restore.style.right = 'auto'; restore.style.bottom = 'auto';
      }
      if (opened) placePanel();
    }
    let placeFrame = null, observedComposer = null;
    const composerObserver = typeof ResizeObserver === 'function' ? new ResizeObserver(schedulePlacement) : null;
    function schedulePlacement() {
      if (destroyed || placeFrame !== null) return;
      placeFrame = requestAnimationFrame(() => {
        placeFrame = null;
        const composer = typeof document.getElementById === 'function' ? document.getElementById('chatForm') : null;
        if (composer !== observedComposer) {
          composerObserver?.disconnect(); observedComposer = composer;
          if (composer) composerObserver?.observe(composer);
        }
        placeDock();
      });
    }
    function controls() {
      find('[data-companion-send]').disabled = busy || getBusy() || !input.value.trim();
      find('[data-companion-send]').hidden = busy; find('[data-companion-stop]').hidden = !busy;
      find('[data-companion-status]').textContent = busy ? '正在思考…' : '你的学习伙伴';
    }
    const ROUTE_LABELS = [
      ['#space/practice/hot100', '算法学习'],
      ['#space/practice/exam408', '408考研学习'],
      ['#space/materials/corpus', '课程书架'],
      ['#space/materials/plan', '制定学习计划'],
      ['#space/analysis/plans', '我的学习计划'],
      ['#space/learn/videos', '视频课程'],
      ['#space/learn/bank', '课程题库'],
      ['#space/algorithms', '算法学习'],
      ['#space/frameworks', '知识框架'],
      ['#space/knowledge', '个人资料库'],
      ['#space/materials', '课程学习'],
      ['#space/analysis', '学情分析'],
      ['#space/overview', '学习概览'],
      ['#space/practice', '专项练习'],
      ['#space/exam408', '408考研学习'],
      ['#space/courses', '视频课程'],
      ['#space/review', '错题本'],
      ['#space/exams', '408模拟考试'],
      ['#space/learn', '课程学习'],
      ['#space/ask', 'AI 伴学助手'],
    ];
    function humanizeCompanionText(text) {
      let out = String(text || '');
      for (const [route, label] of ROUTE_LABELS) {
        const escaped = route.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        out = out.replace(new RegExp('`' + escaped + '(?:/[^`\\s]*)?`', 'gi'), '「' + label + '」');
        out = out.replace(new RegExp(escaped + '(?:/[a-z0-9/_-]+)?', 'gi'), '「' + label + '」');
      }
      out = out.replace(/`#space\/[^`\s]+`/gi, '对应页面').replace(/#space\/[a-z0-9/_-]+/gi, '对应页面');
      out = out.replace(/(?<![A-Za-z0-9_])(?:\s*\[[1-9]\d?\])+(?=\s|$|[。，；：！？、,.!?;:）)])/g, '');
      return out.trim();
    }
    function companionBody(row) {
      const displayText = row.role === 'assistant' && row.text ? humanizeCompanionText(row.text) : row.text;
      if (row.role === 'assistant' && displayText && globalThis.XueyaRich && typeof globalThis.XueyaRich.render === 'function') {
        try { return `<div class="companion-rich rich-content">${globalThis.XueyaRich.render(displayText, {allowedUrls: []})}</div>`; } catch { /* fall back to escaped text */ }
      }
      return `<div class="companion-plain">${escape(displayText || '正在想一想…')}</div>`;
    }
    function companionMessageHtml(row, index) {
      const id = ensureMessageId(row);
      const notices = companionNoticeRows(row.notices).map(item => item.message).join('；');
      return `<article class="companion-message is-${row.role}${row.failed ? ' is-error' : ''}${row.pending ? ' is-pending' : ''}" data-message-id="${escape(id)}"><small>${row.role === 'user' ? '你' : '小涯'}${row.pending ? ' · 回答核对中' : (row.meta ? ' · ' + escape(row.meta) : (row.failed ? ' · 回答未完成' : ''))}${notices ? ' · ' + escape(notices) : ''}</small><div data-companion-answer>${companionBody(row)}</div>${row.links?.length ? `<div class="companion-links" role="group" aria-label="可打开的页面">${row.links.map((link, linkIndex) => `<button type="button" data-companion-link="${linkIndex}" style="display:inline-block;margin:6px 4px 0 0;padding:5px 9px;border:1px solid var(--buddy-line);border-radius:7px;background:transparent;color:var(--buddy-accent);font-size:11px;line-height:1.4">${escape(link.title)} →</button>`).join('')}</div>` : ''}${row.sources?.length ? `<details><summary>参考资料依据 ${row.sources.length} 处</summary>${row.sources.map((source, sourceIndex) => `<button type="button" data-companion-source="${sourceIndex}">${escape(source.title || '资料原文')} · ${escape(source.location || source.path || '查看出处')}</button>`).join('')}</details>` : ''}</article>`;
    }
    function cancelStreamingPaint() {
      paintScheduled = false; paintRow = null; paintArticle = null; paintArticleId = '';
      if (paintFrame != null) {
        if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(paintFrame);
        else clearTimeout(paintFrame);
        paintFrame = null;
      }
    }
    function scheduleStreamingPaint(row) {
      if (destroyed) return;
      paintRow = row;
      if (paintScheduled) return;
      paintScheduled = true;
      const run = () => {
        if (!paintScheduled) return;
        paintScheduled = false; paintFrame = null;
        if (destroyed) { paintRow = null; return; }
        const pending = paintRow; paintRow = null;
        if (pending) paintStreamingAnswer(pending);
      };
      const frame = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(run) : setTimeout(run, 0);
      if (paintScheduled) paintFrame = frame;
    }
    function drawMessages() {
      cancelStreamingPaint();
      const list = find('[data-companion-messages]');
      scroll?.beforeRender({sessionId:course});
      list.innerHTML = messages.length ? messages.map(companionMessageHtml).join('') : '<div class="companion-welcome"><span>✦</span><strong>你好，我是小涯。</strong><p>可以陪你解题、梳理知识，也能帮你打开今天的学习任务。</p><small>点击发送后才会请求模型。</small></div>';
      list.dataset.sessionId = course;
      scroll?.afterRender({sessionId:course});
      updateScrollButton();
    }
    function paintStreamingAnswer(row) {
      if (destroyed) return;
      const id = String(row.id);
      let article = paintArticle && paintArticleId === id && list.contains(paintArticle) ? paintArticle : null;
      if (!article) {
        article = [...root.querySelectorAll('[data-message-id]')].find(el => el.dataset.messageId === id) || null;
        if (!article) { paintArticle = null; paintArticleId = ''; drawMessages(); return; }
        paintArticle = article; paintArticleId = id;
      }
      const body = article.querySelector('[data-companion-answer]');
      if (body) body.innerHTML = companionBody(row);
      scroll?.contentChanged();
      updateScrollButton();
    }
    list.addEventListener('click', event => {
      const sourceButton = event.target.closest('[data-companion-source]');
      const linkButton = event.target.closest('[data-companion-link]');
      if (!sourceButton && !linkButton) return;
      const article = event.target.closest('[data-message-id]');
      const row = messages.find(item => String(item.id) === article?.dataset.messageId);
      if (sourceButton) {
        const value = companionSource(row?.sources?.[Number(sourceButton.dataset.companionSource)]);
        if (value) { if (safeCompanionHash(value.hash)) navigate(value.hash); else openSource(value); }
      } else {
        const value = row?.links?.[Number(linkButton.dataset.companionLink)];
        if (value && safeCompanionHash(value.hash)) { toggle(false); navigate(value.hash); }
      }
    });
    function sync() { if (destroyed) return; const next = String(getCourseId()); if (next !== course && !busy) { cancelStreamingPaint(); course = next; loadMessages(); drawMessages(); } controls(); schedulePlacement(); }
    function toggle(force) { sync(); opened = force ?? !opened; panel.hidden = !opened; find('[data-companion-robot]').setAttribute('aria-expanded', String(opened)); if (opened) { placePanel(); if (tab === 'chat') input.focus(); else loadToday(); requestAnimationFrame(() => scroll?.refresh()); } }
    function wave() { if (busy) { say('我正在认真想这道题。'); return; } setState('wave'); say('你好呀，今天也一起学一点吧。'); timer = setTimeout(() => setState('idle'), 1800); }
    async function send(event) {
      event.preventDefault(); sync(); const question = input.value.trim();
      if (!question || busy || getBusy()) { if (getBusy()) say('主问答正在回答，请稍后再问。'); return; }
      if (typeof ask !== 'function') { say('问答服务还没准备好，请刷新后再试。'); return; }
      const history = companionHistoryPayload(messages.filter(row => !row.failed && !row.pending));
      const previousSources = [...messages].reverse().find(row => row.sources?.length)?.sources || [];
      messages.push({id:newMessageId(), role:'user', text:question}); const answer = {id:newMessageId(), role:'assistant', text:'', pending:true}; messages.push(answer);
      input.value = ''; busy = true; setState('thinking'); find('[data-companion-status]').textContent = '正在检索系统百科…'; saveMessages(); drawMessages(); scroll?.startAnswer(answer.id, course); controls(); controller = new AbortController();
      try {
        const result = await ask(question, {courseId:course, history, previousSources, signal:controller.signal, onUpdate(update) {
          if (destroyed || !update || typeof update.answer !== 'string' || update.draft === true) return;
          if (answer.text === update.answer) return;
          answer.text = update.answer;
          scheduleStreamingPaint(answer);
        }});
        if (destroyed) return;
        const notices = companionNoticeRows(result?.notices);
        const rawStatus = typeof result?.answerStatus === 'string' ? result.answerStatus : '';
        let answerStatus = ['answered', 'partial', 'stale', 'cancelled', 'unavailable', 'not_found'].includes(rawStatus) ? rawStatus : '';
        const resultStatus = result?.status;
        if ((!answerStatus || answerStatus === 'answered') && ['partial', 'stale', 'cancelled', 'unavailable', 'not_found', 'failed'].includes(resultStatus)) {
          answerStatus = resultStatus === 'failed' ? 'unavailable' : resultStatus;
        }
        if (!answerStatus) answerStatus = result?.failed === true ? 'unavailable' : 'answered';
        const notFound = answerStatus === 'not_found' || resultStatus === 'not_found' || result?.engine === '系统指南未收录';
        const partial = answerStatus === 'partial';
        const failedAnswer = answerStatus === 'stale' || answerStatus === 'cancelled' || (result?.failed === true && !partial && !notFound);
        const statusForRow = notFound ? 'not_found' : (answerStatus === 'answered' ? 'ok' : answerStatus);
        if (answerStatus === 'unavailable' && !notFound) {
          answer.text = controller.signal.aborted ? '已停止回答，不会自动重试。' : (result?.answer || '模型暂不可用，请稍后再试。');
          answer.failed = true; answer.status = 'unavailable'; answer.answerStatus = 'unavailable';
          answer.meta = result?.engine && result.engine !== '回答未完成' ? ('回答未完成 · ' + result.engine) : '回答未完成';
          answer.sources = Array.isArray(result?.sources) ? result.sources : []; answer.links = [];
          answer.notices = notices; if (typeof result?.reason === 'string' && result.reason) answer.reason = result.reason;
          setState('idle'); return;
        }
        if (failedAnswer) {
          const abortText = controller?.signal.aborted ? '已停止回答，不会自动重试。' : '';
          const answerText = abortText || (typeof result?.answer === 'string' ? result.answer.trim() : '');
          const fallbackText = answerStatus === 'stale'
            ? '资料已更新或失效，本次回答未能完成，请重新提问。'
            : answerStatus === 'cancelled' ? '回答已取消，不会自动重试。'
              : '这次回答没有完成，请检查服务设置后再试。';
          answer.text = answerText || fallbackText;
          const failedStatus = answerStatus === 'answered' ? 'unavailable' : answerStatus;
          answer.failed = true; answer.status = failedStatus; answer.answerStatus = failedStatus;
          answer.meta = answerStatus === 'cancelled' ? '回答已取消' : (result?.engine && result.engine !== '回答未完成' ? ('回答未完成 · ' + result.engine) : '回答未完成');
          answer.sources = Array.isArray(result?.sources) ? result.sources : []; answer.links = [];
          answer.notices = notices; if (typeof result?.reason === 'string' && result.reason) answer.reason = result.reason;
          setState('idle'); return;
        }
        if (!result?.answer) throw Error('AI_UNAVAILABLE');
        answer.text = result.answer;
        answer.failed = false;
        answer.status = statusForRow; answer.answerStatus = notFound ? 'not_found' : answerStatus;
        answer.sources = Array.isArray(result.sources) ? result.sources : [];
        answer.links = safeCompanionLinks(result.links);
        answer.notices = notices; if (typeof result?.reason === 'string' && result.reason) answer.reason = result.reason;
        if (notFound) {
          answer.meta = result.engine || '系统指南未收录'; setState('done'); say('系统使用指南里暂时没有找到相应条目。'); timer = setTimeout(() => setState('idle'), 2400);
        } else if (partial) {
          answer.meta = '回答未完成'; setState('idle');
        } else if (result.route === 'system') {
          answer.meta = result.engine || '系统指南'; setState('done'); say('查到系统里的位置了。'); timer = setTimeout(() => setState('idle'), 2400);
        } else {
          answer.meta = result.engine || (result.route === 'general' ? '通用问答' : ''); setState('done'); say('回答好了，来看看吧。'); timer = setTimeout(() => setState('idle'), 2400);
        }
      } catch (error) {
        if (error?.handled) { if (!destroyed) { answer.failed = true; setState('idle'); } return; }
        if (destroyed) return;
        answer.failed = true; answer.text = controller?.signal.aborted ? '已停止回答，不会自动重试。' : ({AI_UNAVAILABLE:'模型暂不可用，请检查星途的模型配置。',AI_CONNECTION_FAILED:'暂时连接不上模型，请检查网络后再试。',AUTH_REQUIRED:'登录已失效，请重新登录后再问。',EXAM_AI_FORBIDDEN:'考试进行中暂不可使用 AI 问答。'}[error.code || error.message] || '这次回答没有完成，请检查服务设置后再试。'); answer.answerStatus = controller?.signal.aborted ? 'cancelled' : 'unavailable'; setState('idle');
      } finally { delete answer.pending; busy = false; controller = null; if (!destroyed) { saveMessages(); drawMessages(); scroll?.finishAnswer(answer.id); sync(); updateScrollButton(); } }
    }
    async function loadToday() {
      const target = find('[data-companion-today]'); target.innerHTML = '<p role="status">正在读取今日学习安排…</p>';
      try {
        const response = await window.XueyaPlatform.spaceFetch('/api/learning/space/plan/list'), value = await response.json();
        if (!response.ok || !value.ok) throw Error('READ_FAILED'); if (destroyed) return;
        todayPlan = value.active; todayDate = new Date().toLocaleDateString('en-CA', {timeZone:'Asia/Shanghai'});
        const day = todayPlan?.days?.find(row => row.date === todayDate), tasks = day?.tasks || [];
        todayStage = todayPlan?.learningRoute?.phases?.flatMap(phase => phase.stages || []).find(stage => stage.nodes?.some(node => node.date === todayDate && !node.completed)) || todayPlan?.learningRoute?.phases?.flatMap(phase => phase.stages || []).find(stage => stage.nodes?.some(node => node.date === todayDate));
        target.innerHTML = `<span class="companion-day-label">${escape(todayDate)} · 今日学习</span><h4>${escape(todayPlan?.title || '还没有正在执行的计划')}</h4>${tasks.length ? `<p>${tasks.filter(t => t.completed).length} / ${tasks.length} 项已完成 · 预计 ${tasks.reduce((sum, t) => sum + (t.minutes || 0), 0)} 分钟</p><ul>${tasks.map(task => `<li><span>${task.completed ? '✓' : '○'}</span>${escape(task.title)}</li>`).join('')}</ul>` : `<p>${day?.isRestDay ? '今天是休息日，好好放松一下。' : todayPlan ? '今天没有已安排的任务，可以查看完整计划。' : '先定一个学习目标，我会在这里帮你找到每天的任务。'}</p>`}<button type="button" data-companion-start>${tasks.length && todayStage ? '开始今日学习' : todayPlan ? '查看学习计划' : '去定制学习计划'} →</button>`;
        target.querySelector('[data-companion-start]').onclick = () => {
          if (todayStage && tasks.length) { const routeKey = (window.XueyaDataKey || (k => k))('learning-route:' + todayPlan.id); sessionStorage.setItem(routeKey, todayStage.id); sessionStorage.setItem(routeKey + ':date', todayDate); sessionStorage.removeItem(routeKey + ':node'); }
          toggle(false); navigate(todayPlan ? '#space/analysis/plans' : '#space/materials/plan');
        };
      } catch { if (!destroyed) { target.innerHTML = '<p>今日学习安排暂时无法读取。</p><button type="button" data-companion-retry>重试读取</button>'; target.querySelector('button').onclick = loadToday; } }
    }
    find('[data-companion-form]').onsubmit = send; input.oninput = controls;
    find('[data-companion-stop]').onclick = () => controller?.abort();
    input.onkeydown = event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); find('[data-companion-form]').requestSubmit(); } };
    find('[data-companion-close]').onclick = () => { toggle(false); find('[data-companion-robot]').focus(); };
    find('[data-companion-open]').onclick = () => toggle(); find('[data-companion-wave]').onclick = wave;
    find('[data-companion-minimize]').onclick = () => { toggle(false); preferences.compact = true; dock.hidden = true; restore.hidden = false; placeDock(); savePreferences(); };
    restore.onclick = () => { preferences.compact = false; dock.hidden = false; restore.hidden = true; placeDock(); savePreferences(); };
    root.onkeydown = event => { if (event.key === 'Escape' && opened) { event.preventDefault(); event.stopPropagation(); toggle(false); find('[data-companion-robot]').focus(); } };
    root.querySelectorAll('[data-companion-tab]').forEach(button => button.onclick = () => { tab = button.dataset.companionTab; root.querySelectorAll('[data-companion-tab]').forEach(item => item.setAttribute('aria-pressed', String(item === button))); find('[data-companion-chat]').hidden = tab !== 'chat'; find('[data-companion-today]').hidden = tab !== 'today'; if (tab === 'today') loadToday(); else input.focus(); });
    const robot = find('[data-companion-robot]'); let drag;
    robot.onpointerdown = event => { if (event.button !== 0) return; event.preventDefault(); event.stopPropagation(); const box = dock.getBoundingClientRect(); drag = {x:event.clientX, y:event.clientY, left:box.left, top:box.top}; lastDrag = false; try { robot.setPointerCapture(event.pointerId); } catch {} };
    const moveDrag = event => { if (!drag) return; const dx = event.clientX - drag.x, dy = event.clientY - drag.y; if (Math.hypot(dx,dy) > 6) lastDrag = true; if (lastDrag) {preferences.x=drag.left+dx;preferences.y=drag.top+dy;placeDock();} };
    const endDrag = () => { if (drag) savePreferences(); drag = null; };
    window.addEventListener('pointermove', moveDrag); window.addEventListener('pointerup', endDrag); window.addEventListener('pointercancel', endDrag);
    robot.onclick = () => { if (lastDrag) { lastDrag = false; return; } toggle(); };
    window.addEventListener('resize', schedulePlacement); window.addEventListener('scroll', schedulePlacement, true);
    dock.hidden = Boolean(preferences.compact); restore.hidden = !preferences.compact;
    placeDock(); schedulePlacement(); loadMessages(); drawMessages(); controls();
    return {sync, destroy() { destroyed = true; cancelStreamingPaint(); controller?.abort(); clearTimeout(timer); clearTimeout(speechTimer); scroll?.destroy(); if(placeFrame!==null)cancelAnimationFrame(placeFrame); composerObserver?.disconnect(); window.removeEventListener('resize', schedulePlacement); window.removeEventListener('scroll', schedulePlacement, true); window.removeEventListener('pointermove', moveDrag); window.removeEventListener('pointerup', endDrag); window.removeEventListener('pointercancel', endDrag); root.remove(); }};
  }
  window.XueyaStudyCompanion = {mount(options) { instance?.destroy(); instance = create(options); return instance; }, sync() { instance?.sync(); }, destroy() { instance?.destroy(); instance = null; }};
})();
