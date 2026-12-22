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
    let blinkTimer, blinkEndTimer, typingTimer, sleepTimer, hoverTimer, eyeFrame = null, pointerTarget = null;
    let todayPlan = null, todayStage = null, todayDate = '', tab = 'chat', opened = false, lastDrag = false, messageSeq = 0;
    const reducedMotion = () => { try { return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches); } catch { return false; } };
    let paintScheduled = false, paintFrame = null, paintRow = null, paintArticle = null, paintArticleId = '';
    const newMessageId = () => typeof globalThis.crypto?.randomUUID === 'function' ? globalThis.crypto.randomUUID() : 'companion-' + (++messageSeq) + '-' + Date.now().toString(36);
    const ensureMessageId = row => { if (!row || typeof row !== 'object') return null; if (!row.id) row.id = newMessageId(); return row.id; };
    try { const saved = JSON.parse((window.XueyaWorkspaceStorage||localStorage).getItem(key) || '{}'); preferences = saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {}; } catch {}
    const root = document.createElement('aside');
    root.className = 'study-companion'; root.dataset.state = 'idle'; root.setAttribute('aria-label', '小星学习伙伴');
    root.innerHTML = `<div class="companion-dock" data-companion-dock>
      <span class="companion-speech" data-companion-speech hidden></span>
      <button type="button" class="companion-robot" data-companion-robot aria-label="打开小星学习伙伴，可拖动移动" aria-expanded="false">
        <svg class="companion-art" viewBox="0 0 100 120" aria-hidden="true"><defs>
          <linearGradient id="companion-shell" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#91acff"/><stop offset=".55" stop-color="#6877ed"/><stop offset="1" stop-color="#895bd6"/></linearGradient>
          <linearGradient id="companion-screen" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#263966"/><stop offset="1" stop-color="#101b36"/></linearGradient>
          <linearGradient id="companion-laptop-lid" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#2f447b"/><stop offset="1" stop-color="#162140"/></linearGradient>
          <radialGradient id="companion-face-glow" cx="50%" cy="100%" r="72%"><stop stop-color="#7efce8" stop-opacity=".38"/><stop offset="1" stop-color="#7efce8" stop-opacity="0"/></radialGradient>
        </defs>
        <ellipse class="companion-shadow" cx="50" cy="111" rx="24" ry="4" fill="#8b8cfc" opacity=".2"/>
        <g class="companion-body">
          <g class="companion-antenna"><path d="M50 18v-8" stroke="#b0bfff" stroke-width="3" stroke-linecap="round"/><circle class="companion-antenna-bulb" cx="50" cy="8" r="4" fill="#9bf6ee"/></g>
          <g class="companion-legs">
            <g class="companion-leg companion-leg-left"><rect x="36" y="101" width="12" height="8" rx="4" fill="#727dde"/></g>
            <g class="companion-leg companion-leg-right"><rect x="53" y="101" width="12" height="8" rx="4" fill="#727dde"/></g>
          </g>
          <g class="companion-arm companion-arm-left"><rect x="23" y="78" width="13" height="23" rx="6" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/></g>
          <g class="companion-arm companion-arm-right"><rect x="64" y="78" width="13" height="23" rx="6" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/></g>
          <rect x="34" y="74" width="32" height="30" rx="10" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/>
          <path d="M43 86l5 4-5 4m10 0h6" fill="none" stroke="#d9ffff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
          <g class="companion-head">
            <path d="M24 30c-5-12 10-19 18-13 6-9 20-8 25 1 11-3 21 7 17 17 9 8 6 23-3 27 1 11-10 19-20 15-7 5-19 5-26-1-12 2-22-8-19-19-9-9-5-23 8-27Z" fill="url(#companion-shell)" stroke="#42499c" stroke-width="2"/>
            <path d="M26 30c2-5 6-7 11-7" fill="none" stroke="#c4d3ff" stroke-width="3" stroke-linecap="round" opacity=".8"/>
            <rect x="24" y="32" width="52" height="34" rx="10" fill="url(#companion-screen)" stroke="#a0b6ff" stroke-opacity=".55" stroke-width="1.5"/>
            <rect class="companion-screen-glow" x="24" y="32" width="52" height="34" rx="10" fill="url(#companion-face-glow)"/>
            <g class="companion-face-track">
              <g class="companion-eyes-open"><path d="m35 43 8 6-8 6m19 1h10" fill="none" stroke="#a1fff2" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></g>
              <g class="companion-eyes-closed"><path d="M34 48q5.5 6 11 0M55 48q5.5 6 11 0" fill="none" stroke="#a1fff2" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/></g>
              <g class="companion-eyes-happy"><path d="M34 51q5.5-6.5 11 0M55 51q5.5-6.5 11 0" fill="none" stroke="#a1fff2" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/></g>
              <g class="companion-eyes-error"><path d="M36 45l7 7m0-7l-7 7M56 49h10" fill="none" stroke="#ffbbb8" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></g>
            </g>
          </g>
          <g class="companion-laptop">
            <path d="M24 98h25v4H26a2 2 0 0 1-2-2v-2Z" fill="#182242" stroke="#4d63a8" stroke-width="1.4" stroke-linejoin="round"/>
            <path d="M47 74h30a3 3 0 0 1 3 3.4l-4.5 21.8a3 3 0 0 1-3 2.4H45a2.4 2.4 0 0 1-2.4-2.8l2.2-22.4A2.6 2.6 0 0 1 47 74Z" fill="url(#companion-laptop-lid)" stroke="#5b72bd" stroke-width="1.6" stroke-linejoin="round"/>
            <path d="M48 77h28" stroke="#8ba2f2" stroke-opacity=".42" stroke-width="1.2" stroke-linecap="round"/>
            <path class="companion-laptop-logo" d="M57 82.8l5.8 4.6-5.8 4.6" fill="none" stroke="#8ffcf0" stroke-width="2.9" stroke-linecap="round" stroke-linejoin="round"/>
          </g>
          <g class="companion-sparkles">
            <path class="companion-sparkle s1" d="M13 22l1.6 3.8L18.4 27.4l-3.8 1.6L13 32.8l-1.6-3.8L7.6 27.4l3.8-1.6z" fill="#9bf6ee"/>
            <path class="companion-sparkle s2" d="M87 18l1.3 3.1L91.4 22.4l-3.1 1.3L87 26.8l-1.3-3.1L82.6 22.4l3.1-1.3z" fill="#d0c2ff"/>
            <circle class="companion-sparkle s3" cx="85" cy="39" r="2.2" fill="#9bf6ee"/>
          </g>
          <g class="companion-sleep">
            <text class="z1" x="75" y="23" fill="#b9c8ff" font-size="11" font-weight="700">z</text>
            <text class="z2" x="83" y="13" fill="#9bf6ee" font-size="9" font-weight="700">z</text>
          </g>
        </g></svg>
      </button><div class="companion-dock-actions"><button type="button" data-companion-wave aria-label="和小星打招呼">✦</button><button type="button" data-companion-open title="打开对话">小星</button><button type="button" data-companion-minimize aria-label="收起小人物">−</button></div>
    </div><button type="button" class="companion-restore" data-companion-restore aria-label="展开小星学习伙伴" hidden>✦ 小星</button>
    <section class="companion-panel" data-companion-panel role="dialog" aria-modal="false" aria-labelledby="companionTitle" hidden>
      <header class="companion-header"><div><span class="companion-status-dot"></span><strong id="companionTitle">小星</strong><small data-companion-status>你的学习伙伴</small></div><button type="button" data-companion-close aria-label="收起小星对话">×</button></header>
      <nav class="companion-tabs" data-companion-tabs aria-label="学习伙伴功能">
        <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false"><defs><filter id="xueya-companion-gooey" x="-25%" y="-60%" width="150%" height="220%"><feGaussianBlur in="SourceGraphic" stdDeviation="4.2" result="blur"></feGaussianBlur><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix><feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite></filter></defs></svg>
        <span class="companion-tabs-gooey" aria-hidden="true"><span class="gooey-blob is-lead"></span><span class="gooey-blob is-trail"></span></span>
        <button type="button" data-companion-tab="chat" aria-pressed="true">聊一聊</button><button type="button" data-companion-tab="today" aria-pressed="false">今日学习</button>
      </nav>
      <div class="companion-chat" data-companion-chat><div class="companion-messages" data-companion-messages role="log" aria-label="小星对话" tabindex="0"></div>
        <form class="companion-form" data-companion-form>
          <button type="button" class="chat-scroll-bottom companion-scroll-bottom" data-companion-scroll-bottom aria-label="回到最新" hidden>↓ 回到最新</button>
          <label class="visually-hidden" for="companionQuestion">向小星提问</label>
          <div class="companion-input-wrap">
            <textarea id="companionQuestion" data-companion-input rows="2" maxlength="2000" placeholder="想问什么，直接告诉我…"></textarea>
            <button type="submit" class="companion-enter-btn" data-companion-send aria-label="发送" title="发送（Enter）" disabled><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 6v6a3 3 0 0 1-3 3H6"/><path d="M10 11l-4 4 4 4"/></svg></button>
            <button type="button" class="companion-enter-btn is-stop" data-companion-stop aria-label="停止生成" title="停止生成" hidden><svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="2.5"/></svg></button>
          </div>
        </form>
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
    function setState(value) {
      clearTimeout(timer);
      root.dataset.state = value;
      if (value !== 'idle' && value !== 'sleep') resetEyeTrack();
      if (value === 'idle' || value === 'sleep') scheduleSleep();
      else clearTimeout(sleepTimer);
    }
    const faceTrack = find('.companion-face-track');
    function resetEyeTrack() {
      if (faceTrack) faceTrack.style.transform = '';
    }
    function scheduleBlink(delay) {
      clearTimeout(blinkTimer);
      clearTimeout(blinkEndTimer);
      if (destroyed || reducedMotion()) return;
      const wait = typeof delay === 'number' ? delay : 2600 + Math.random() * 3400;
      blinkTimer = setTimeout(() => {
        if (destroyed || document.hidden) { scheduleBlink(2500); return; }
        const st = root.dataset.state;
        if (st === 'idle') {
          root.classList.add('is-blinking');
          blinkEndTimer = setTimeout(() => {
            root.classList.remove('is-blinking');
            if (!destroyed && Math.random() < 0.22 && root.dataset.state === 'idle') {
              blinkTimer = setTimeout(() => {
                if (destroyed || root.dataset.state !== 'idle') { scheduleBlink(); return; }
                root.classList.add('is-blinking');
                blinkEndTimer = setTimeout(() => {
                  root.classList.remove('is-blinking');
                  scheduleBlink();
                }, 125);
              }, 130);
            } else {
              scheduleBlink();
            }
          }, 150);
        } else {
          root.classList.remove('is-blinking');
          scheduleBlink(2800);
        }
      }, wait);
    }
    function scheduleSleep() {
      clearTimeout(sleepTimer);
      if (destroyed || busy || opened || reducedMotion()) return;
      sleepTimer = setTimeout(() => {
        if (!destroyed && !busy && !opened && root.dataset.state === 'idle') {
          root.dataset.state = 'sleep';
          resetEyeTrack();
        }
      }, 45000);
    }
    function wakeUp() {
      if (root.dataset.state === 'sleep') {
        root.dataset.state = 'idle';
        scheduleBlink(420);
      }
      scheduleSleep();
    }
    function triggerHoverJump() {
      if (destroyed || drag || busy || reducedMotion()) return;
      const st = root.dataset.state;
      if (st === 'thinking' || st === 'composing' || st === 'wave' || st === 'done') return;
      wakeUp();
      clearTimeout(hoverTimer);
      root.classList.remove('is-hover-jump');
      void root.offsetWidth;
      root.classList.add('is-hover-jump');
      hoverTimer = setTimeout(() => { root.classList.remove('is-hover-jump'); }, 760);
    }
    function onUserTyping() {
      if (destroyed || busy) return;
      wakeUp();
      clearTimeout(typingTimer);
      if (input.value.trim()) {
        if (root.dataset.state !== 'composing') setState('composing');
        typingTimer = setTimeout(() => {
          if (!destroyed && !busy && root.dataset.state === 'composing') setState('idle');
        }, 1800);
      } else if (root.dataset.state === 'composing') {
        setState('idle');
      }
    }
    function updateEyeTrack(event) {
      if (destroyed || drag || busy || reducedMotion() || root.dataset.state !== 'idle' || dock.hidden) return;
      pointerTarget = {x: event.clientX, y: event.clientY};
      if (eyeFrame !== null) return;
      eyeFrame = requestAnimationFrame(() => {
        eyeFrame = null;
        if (!pointerTarget || !faceTrack || root.dataset.state !== 'idle' || drag || dock.hidden) return;
        const rect = dock.getBoundingClientRect();
        const cx = rect.left + 48, cy = rect.top + 48;
        const dx = pointerTarget.x - cx, dy = pointerTarget.y - cy;
        const dist = Math.hypot(dx, dy) || 1;
        const max = 2.6;
        const scale = Math.min(1, dist / 240);
        const tx = (dx / dist) * max * scale;
        const ty = (dy / dist) * 1.8 * scale;
        faceTrack.style.transform = `translate(${tx.toFixed(2)}px, ${ty.toFixed(2)}px)`;
      });
    }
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
    const tabsBar = find('[data-companion-tabs]');
    let tabGooeyTimer = 0, lastTabGooey = '';
    function syncTabGooey(instant) {
      if (!tabsBar || panel.hidden) return;
      const active = tabsBar.querySelector('[data-companion-tab][aria-pressed="true"]');
      if (!active || !active.offsetWidth) return;
      const id = active.dataset.companionTab || '';
      const x = active.offsetLeft, y = active.offsetTop, w = active.offsetWidth, h = active.offsetHeight;
      const blobs = tabsBar.querySelectorAll('.companion-tabs-gooey .gooey-blob');
      if (instant || lastTabGooey === id || reducedMotion()) {
        tabsBar.classList.add('is-instant');
        tabsBar.classList.remove('is-moving');
        blobs.forEach(el => {
          el.style.width = w + 'px';
          el.style.height = h + 'px';
          el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
        });
        void tabsBar.offsetWidth;
        tabsBar.classList.remove('is-instant');
      } else {
        tabsBar.classList.add('is-moving');
        blobs.forEach(el => {
          el.style.width = w + 'px';
          el.style.height = h + 'px';
          el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
        });
        clearTimeout(tabGooeyTimer);
        tabGooeyTimer = setTimeout(() => { tabsBar.classList.remove('is-moving'); }, 540);
      }
      lastTabGooey = id;
    }
    function placePanel() {
      const box = dock.getBoundingClientRect(), width = Math.min(360, innerWidth - 24), height = Math.min(510, innerHeight - 24);
      panel.style.width = width + 'px'; panel.style.height = height + 'px';
      const position = positionOutsideComposer(box.left > innerWidth / 2 ? box.left - width - 12 : box.right + 12, box.bottom - height, width, height);
      panel.style.left = position.left + 'px'; panel.style.top = position.top + 'px';
      syncTabGooey(true);
    }
    function placeDock(x = preferences.x, y = preferences.y) {
      x = Number.isFinite(x) ? x : innerWidth - 112; y = Number.isFinite(y) ? y : innerHeight - 140;
      const dockHeight = Math.max(140, dockActions.offsetTop + dockActions.offsetHeight);
      const position = positionOutsideComposer(x,y,96,dockHeight);
      dock.style.left = position.left + 'px'; dock.style.top = position.top + 'px';
      if (!restore.hidden) {
        const width = restore.offsetWidth || 72, height = restore.offsetHeight || 34;
        const targetX = position.left + (96 - width) / 2;
        const targetY = position.top + Math.max(0, dockHeight - height - 8);
        const compact = positionOutsideComposer(targetX, targetY, width, height);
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
      const header = row.role === 'user' ? '' : `<small>小星${row.pending ? ' · 回答核对中' : (row.meta ? ' · ' + escape(row.meta) : (row.failed ? ' · 回答未完成' : ''))}${notices ? ' · ' + escape(notices) : ''}</small>`;
      return `<article class="companion-message is-${row.role}${row.failed ? ' is-error' : ''}${row.pending ? ' is-pending' : ''}" data-message-id="${escape(id)}">${header}<div data-companion-answer>${companionBody(row)}</div>${row.links?.length ? `<div class="companion-links" role="group" aria-label="可打开的页面">${row.links.map((link, linkIndex) => `<button type="button" data-companion-link="${linkIndex}" style="display:inline-block;margin:6px 4px 0 0;padding:5px 9px;border:1px solid var(--buddy-line);border-radius:7px;background:transparent;color:var(--buddy-accent);font-size:11px;line-height:1.4">${escape(link.title)} →</button>`).join('')}</div>` : ''}${row.sources?.length ? `<details><summary>参考资料依据 ${row.sources.length} 处</summary>${row.sources.map((source, sourceIndex) => `<button type="button" data-companion-source="${sourceIndex}">${escape(source.title || '资料原文')} · ${escape(source.location || source.path || '查看出处')}</button>`).join('')}</details>` : ''}</article>`;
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
      list.innerHTML = messages.length ? messages.map(companionMessageHtml).join('') : '<div class="companion-welcome"><span>✦</span><strong>你好，我是小星。</strong><p>可以陪你解题、梳理知识，也能帮你打开今天的学习任务。</p><small>点击发送后才会请求模型。</small></div>';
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
    function toggle(force) { sync(); wakeUp(); opened = force ?? !opened; panel.hidden = !opened; find('[data-companion-robot]').setAttribute('aria-expanded', String(opened)); if (opened) { clearTimeout(sleepTimer); placePanel(); if (tab === 'chat') input.focus(); else loadToday(); requestAnimationFrame(() => scroll?.refresh()); } else { scheduleSleep(); } }
    function wave() { if (busy) { say('我正在认真想这道题。'); return; } wakeUp(); setState('wave'); say('你好呀，今天也一起学一点吧。'); timer = setTimeout(() => setState('idle'), 1800); }
    async function send(event) {
      event.preventDefault(); sync(); const question = input.value.trim();
      if (!question || busy || getBusy()) { if (getBusy()) say('主问答正在回答，请稍后再问。'); return; }
      if (typeof ask !== 'function') { say('问答服务还没准备好，请刷新后再试。'); return; }
      const history = companionHistoryPayload(messages.filter(row => !row.failed && !row.pending));
      const previousSources = [...messages].reverse().find(row => row.sources?.length)?.sources || [];
      messages.push({id:newMessageId(), role:'user', text:question}); const answer = {id:newMessageId(), role:'assistant', text:'', pending:true}; messages.push(answer);
      input.value = ''; clearTimeout(typingTimer); busy = true; setState('thinking'); find('[data-companion-status]').textContent = '正在检索系统百科…'; saveMessages(); drawMessages(); scroll?.startAnswer(answer.id, course); controls(); controller = new AbortController();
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
          if (controller.signal.aborted) setState('idle'); else { setState('error'); timer = setTimeout(() => setState('idle'), 1600); } return;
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
          if (controller?.signal.aborted || answerStatus === 'cancelled') setState('idle'); else { setState('error'); timer = setTimeout(() => setState('idle'), 1600); } return;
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
        answer.failed = true; answer.text = controller?.signal.aborted ? '已停止回答，不会自动重试。' : ({AI_UNAVAILABLE:'模型暂不可用，请检查星途的模型配置。',AI_CONNECTION_FAILED:'暂时连接不上模型，请检查网络后再试。',AUTH_REQUIRED:'登录已失效，请重新登录后再问。',EXAM_AI_FORBIDDEN:'考试进行中暂不可使用 AI 问答。'}[error.code || error.message] || '这次回答没有完成，请检查服务设置后再试。'); answer.answerStatus = controller?.signal.aborted ? 'cancelled' : 'unavailable'; if (controller?.signal.aborted) setState('idle'); else { setState('error'); timer = setTimeout(() => setState('idle'), 1600); }
      } finally { delete answer.pending; busy = false; controller = null; if (!destroyed) { saveMessages(); drawMessages(); scroll?.finishAnswer(answer.id); sync(); updateScrollButton(); } }
    }
    async function loadToday() {
      const target = find('[data-companion-today]');
      todayDate = new Date().toLocaleDateString('en-CA', {timeZone:'Asia/Shanghai'});
      target.innerHTML = `<span class="companion-day-label">${escape(todayDate)} · 今日推荐</span><p role="status">正在读取学习进度…</p>`;

      let last = null;
      try {
        const lastKey = (window.XueyaDataKey || (k => k))('course-center-last');
        const raw = JSON.parse(localStorage.getItem(lastKey) || 'null');
        if (raw && raw.course) last = raw;
      } catch {}

      let weakTop = [];
      let wrongCount = 0;
      let apiFailed = false;
      if (window.XueyaPlatform && window.XueyaPlatform.available) {
        try {
          const response = await window.XueyaPlatform.spaceFetch('/api/learning/space/catalog/learning-loop/review?overview=1');
          const review = await response.json();
          if (destroyed) return;
          if (!response.ok || !review || review.ok !== true) throw Error('READ_FAILED');
          wrongCount = Array.isArray(review.questions) ? review.questions.length : 0;
          const courses = review.overview && review.overview.weak && Array.isArray(review.overview.weak.courses)
            ? review.overview.weak.courses : [];
          const allWeak = [];
          courses.forEach(c => {
            (Array.isArray(c.nodes) ? c.nodes : []).forEach(n => {
              if (n.status === 'weak' && n.nodeId) {
                allWeak.push({
                  courseId: c.courseId || '',
                  courseName: c.name || c.courseId || '课程',
                  nodeId: n.nodeId,
                  title: n.title || n.nodeId,
                  wrongCount: Number(n.wrongCount || 0)
                });
              }
            });
          });
          allWeak.sort((a, b) => b.wrongCount - a.wrongCount);
          weakTop = allWeak.slice(0, 2);
        } catch {
          apiFailed = true;
        }
      } else {
        apiFailed = true;
      }
      if (destroyed) return;

      const items = [];
      if (last && last.course) {
        const tab = ['read', 'practice', 'graph', 'overview'].includes(last.tab) ? last.tab : 'overview';
        let suffix = '';
        if (tab === 'read') suffix = last.node ? '/read/' + encodeURIComponent(last.node) : '/read';
        else if (tab === 'practice') {
          if (last.node && last.questionId) suffix = '/practice/' + encodeURIComponent(last.node) + '/' + encodeURIComponent(last.questionId);
          else if (last.questionId) suffix = '/practice/' + encodeURIComponent(last.questionId);
          else if (last.node) suffix = '/practice/' + encodeURIComponent(last.node);
          else suffix = '/practice';
        } else if (tab === 'graph') suffix = last.node ? '/graph/' + encodeURIComponent(last.node) : '/graph';
        const viewParam = ['read', 'practice', 'graph'].includes(tab) ? '&view=' + tab : '';
        const href = 'book.html?courseId=' + encodeURIComponent(last.course) + viewParam + '#space/learn/' + encodeURIComponent(last.course) + suffix;
        const tabFallback = tab === 'practice' ? '章节练习' : tab === 'graph' ? '知识星轨' : tab === 'read' ? '阅读页' : '课程概览';
        const sub = [last.chapterTitle, last.nodeTitle].filter(Boolean).join(' · ') || tabFallback;
        const actionLabel = tab === 'practice' ? '继续练习' : tab === 'graph' ? '打开星轨' : tab === 'read' ? '继续阅读' : '继续学习';
        items.push({
          tag: '继续学习',
          title: (last.courseName || '课程') + ' · ' + sub,
          action: actionLabel,
          href,
          isExternalDoc: true
        });
      }
      weakTop.forEach(w => {
        const href = 'book.html?courseId=' + encodeURIComponent(w.courseId) + '&view=practice#space/learn/' + encodeURIComponent(w.courseId) + '/practice/' + encodeURIComponent(w.nodeId);
        items.push({
          tag: '待巩固' + (w.wrongCount ? ' · 错 ' + w.wrongCount + ' 次' : ''),
          title: w.courseName + ' · ' + w.title,
          action: '去练习',
          href,
          isExternalDoc: true,
          tone: 'weak'
        });
      });
      if (wrongCount > 0) {
        items.push({
          tag: '错题本',
          title: '还有 ' + wrongCount + ' 道错题待重做',
          action: '去错题本',
          href: '#space/review',
          isExternalDoc: false,
          tone: 'wrong'
        });
      }

      if (!items.length) {
        target.innerHTML = `<span class="companion-day-label">${escape(todayDate)} · 今日推荐</span>` +
          `<h4>${apiFailed ? '暂时无法读取学习进度' : '还没有学习记录'}</h4>` +
          `<p>${apiFailed ? '可以稍后重试，或先去课程书架挑选一本书开始学习。' : '先去课程书架选一本书开始阅读或刷题，这里会自动汇总每日建议。'}</p>` +
          `<button type="button" data-companion-go-shelf>去课程书架 →</button>` +
          (apiFailed ? ` <button type="button" class="companion-ghost-btn" data-companion-retry>重试</button>` : '');
        const shelfBtn = target.querySelector('[data-companion-go-shelf]');
        if (shelfBtn) shelfBtn.onclick = () => { toggle(false); navigate('#space/learn'); };
        const retryBtn = target.querySelector('[data-companion-retry]');
        if (retryBtn) retryBtn.onclick = loadToday;
        return;
      }

      target.innerHTML = `<span class="companion-day-label">${escape(todayDate)} · 今日推荐</span>` +
        `<h4>今天建议先做这 ${items.length} 件事</h4>` +
        `<div class="companion-rec-list">${items.map((item, idx) =>
          `<button type="button" class="companion-rec-item${item.tone ? ' is-' + item.tone : ''}" data-companion-rec="${idx}">` +
            `<span class="companion-rec-tag">${escape(item.tag)}</span>` +
            `<strong class="companion-rec-title">${escape(item.title)}</strong>` +
            `<span class="companion-rec-cta">${escape(item.action)} →</span>` +
          `</button>`
        ).join('')}</div>` +
        (apiFailed ? '<p class="companion-rec-note">错题与薄弱点暂未读取成功，已显示本机上次学习记录。</p>' : '');

      target.querySelectorAll('[data-companion-rec]').forEach(btn => {
        btn.onclick = () => {
          const item = items[Number(btn.getAttribute('data-companion-rec'))];
          if (!item) return;
          toggle(false);
          if (item.isExternalDoc) {
            window.location.href = item.href;
          } else {
            navigate(item.href);
          }
        };
      });
    }
    find('[data-companion-form]').onsubmit = send; input.oninput = () => { controls(); onUserTyping(); };
    input.onblur = () => { clearTimeout(typingTimer); if (!busy && root.dataset.state === 'composing') setState('idle'); };
    find('[data-companion-stop]').onclick = () => controller?.abort();
    input.onkeydown = event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); find('[data-companion-form]').requestSubmit(); } };
    find('[data-companion-close]').onclick = () => { toggle(false); find('[data-companion-robot]').focus(); };
    find('[data-companion-open]').onclick = () => toggle(); find('[data-companion-wave]').onclick = wave;
    find('[data-companion-minimize]').onclick = () => { toggle(false); preferences.compact = true; dock.hidden = true; restore.hidden = false; placeDock(); savePreferences(); };
    let restoreDrag = null, restoreMoved = false;
    restore.onpointerdown = event => {
      if (event.button !== 0) return;
      event.preventDefault(); event.stopPropagation();
      const box = restore.getBoundingClientRect();
      restoreDrag = { x: event.clientX, y: event.clientY, left: box.left, top: box.top, w: box.width, h: box.height };
      restoreMoved = false;
      try { restore.setPointerCapture(event.pointerId); } catch {}
    };
    const moveRestore = event => {
      if (!restoreDrag) return;
      const dx = event.clientX - restoreDrag.x, dy = event.clientY - restoreDrag.y;
      if (Math.hypot(dx, dy) > 6) restoreMoved = true;
      if (restoreMoved) {
        const dockHeight = Math.max(140, dockActions.offsetTop + dockActions.offsetHeight);
        preferences.x = restoreDrag.left + dx - (96 - restoreDrag.w) / 2;
        preferences.y = restoreDrag.top + dy - Math.max(0, dockHeight - restoreDrag.h - 8);
        placeDock();
      }
    };
    const endRestore = () => { if (restoreDrag && restoreMoved) savePreferences(); restoreDrag = null; };
    window.addEventListener('pointermove', moveRestore);
    window.addEventListener('pointerup', endRestore);
    window.addEventListener('pointercancel', endRestore);
    restore.onclick = () => { if (restoreMoved) { restoreMoved = false; return; } preferences.compact = false; dock.hidden = false; restore.hidden = true; placeDock(); savePreferences(); };
    root.onkeydown = event => { if (event.key === 'Escape' && opened) { event.preventDefault(); event.stopPropagation(); toggle(false); find('[data-companion-robot]').focus(); } };
    root.querySelectorAll('[data-companion-tab]').forEach(button => button.onclick = () => { tab = button.dataset.companionTab; root.querySelectorAll('[data-companion-tab]').forEach(item => item.setAttribute('aria-pressed', String(item === button))); syncTabGooey(false); find('[data-companion-chat]').hidden = tab !== 'chat'; find('[data-companion-today]').hidden = tab !== 'today'; if (tab === 'today') loadToday(); else input.focus(); });
    const robot = find('[data-companion-robot]'); let drag;
    robot.addEventListener?.('pointerenter', triggerHoverJump);
    robot.addEventListener?.('focus', triggerHoverJump);
    robot.onpointerdown = event => { if (event.button !== 0) return; event.preventDefault(); event.stopPropagation(); wakeUp(); const box = dock.getBoundingClientRect(); drag = {x:event.clientX, y:event.clientY, left:box.left, top:box.top}; lastDrag = false; try { robot.setPointerCapture(event.pointerId); } catch {} };
    const moveDrag = event => { if (!drag) { updateEyeTrack(event); return; } const dx = event.clientX - drag.x, dy = event.clientY - drag.y; if (Math.hypot(dx,dy) > 6) lastDrag = true; if (lastDrag) {preferences.x=drag.left+dx;preferences.y=drag.top+dy;placeDock();} };
    const endDrag = () => { if (drag) savePreferences(); drag = null; };
    const onVisibility = () => { if (document.hidden) clearTimeout(blinkTimer); else scheduleBlink(); };
    window.addEventListener('pointermove', moveDrag); window.addEventListener('pointerup', endDrag); window.addEventListener('pointercancel', endDrag);
    document.addEventListener?.('visibilitychange', onVisibility);
    robot.onclick = () => { if (lastDrag) { lastDrag = false; return; } toggle(); };
    window.addEventListener('resize', schedulePlacement); window.addEventListener('scroll', schedulePlacement, true);
    dock.hidden = Boolean(preferences.compact); restore.hidden = !preferences.compact;
    placeDock(); schedulePlacement(); loadMessages(); drawMessages(); controls(); scheduleBlink(); scheduleSleep();
    return {sync, destroy() { destroyed = true; cancelStreamingPaint(); controller?.abort(); clearTimeout(timer); clearTimeout(speechTimer); clearTimeout(blinkTimer); clearTimeout(blinkEndTimer); clearTimeout(typingTimer); clearTimeout(sleepTimer); clearTimeout(hoverTimer); clearTimeout(tabGooeyTimer); if(eyeFrame!==null)cancelAnimationFrame(eyeFrame); scroll?.destroy(); if(placeFrame!==null)cancelAnimationFrame(placeFrame); composerObserver?.disconnect(); window.removeEventListener('resize', schedulePlacement); window.removeEventListener('scroll', schedulePlacement, true); window.removeEventListener('pointermove', moveDrag); window.removeEventListener('pointerup', endDrag); window.removeEventListener('pointercancel', endDrag); window.removeEventListener('pointermove', moveRestore); window.removeEventListener('pointerup', endRestore); window.removeEventListener('pointercancel', endRestore); document.removeEventListener?.('visibilitychange', onVisibility); robot.removeEventListener?.('pointerenter', triggerHoverJump); robot.removeEventListener?.('focus', triggerHoverJump); root.remove(); }};
  }
  window.XueyaStudyCompanion = {mount(options) { instance?.destroy(); instance = create(options); return instance; }, sync() { instance?.sync(); }, destroy() { instance?.destroy(); instance = null; }};
})();
