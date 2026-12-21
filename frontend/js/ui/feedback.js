/* 学涯 · 统一加载骨架与反馈（Top 8 #5）
   约定：#toast 仍是唯一 toast 容器；.show 类与字符串 textContent 保持旧接口兼容。
   XueyaFeedback 是唯一实现，各模块只调用它，不直接改 #toast。 */
(() => {
  'use strict';

  const SLOW_TEXT = '正在加载学习空间…';
  const state = { booted: false, queue: [], active: null, timer: 0, hideTimer: 0, moveFrame: 0 };

  function toastEl() { return document.getElementById('toast'); }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  /* ---------------------------------------------------------------- skeletons */
  function skBlock(width, height, extra) {
    const styleWidth = typeof width === 'number' ? width + 'px' : width;
    return '<div class="xy-sk-block xy-sk-line' + (extra ? ' ' + extra : '') + '" style="width:' + styleWidth + ';height:' + height + 'px"></div>';
  }
  function skPill(width) { return skBlock(width, 22, 'xy-sk-pill'); }

  function overviewShape() {
    const tags = '<div class="xy-sk-row">' + skPill(104) + skPill(126) + '</div>';
    const hero = '<section class="xy-sk-card xy-sk-hero"><div class="xy-sk-hero__main">' + tags + skBlock('64%', 28, 'xy-sk-mt') + skBlock('84%', 12, 'xy-sk-mt-sm') + skBlock('46%', 12, 'xy-sk-mt-sm') + '</div><div class="xy-sk-hero__side">' + skBlock(196, 56, 'xy-sk-round') + '</div></section>';
    const cards = [];
    for (let i = 0; i < 2; i++) {
      cards.push('<section class="xy-sk-card"><div class="xy-sk-row">' + skBlock(36, 36, 'xy-sk-square') + skBlock(128, 16, 'xy-sk-round') + '</div>' + skBlock('78%', 10, 'xy-sk-mt') + skBlock('58%', 10, 'xy-sk-mt-sm') + skBlock('100%', 34, 'xy-sk-round xy-sk-mt') + skBlock(102, 28, 'xy-sk-round xy-sk-mt-sm') + '</section>');
    }
    return '<div class="xy-sk-stack">' + hero + '<div class="xy-sk-grid-2">' + cards.join('') + '</div>' + skBlock('100%', 42, 'xy-sk-round') + '</div>';
  }

  // Shared by the initial #space/learn route and subsequent catalog loads.
  function shelfLoader() {
    const page = '<path d="M0 24Q36 3 84 12Q88 13 88 17V104Q88 108 84 107Q38 99 0 120Z"/>';
    const lines = '<path class="xy-leaf-lines" d="M16 41Q40 30 72 33M16 54Q40 43 72 46M16 67Q40 56 72 59M16 80Q31 73 50 72"/>';
    const leaf = '<svg class="xy-leaf-turn" viewBox="0 0 100 132">' + page + '</svg>';
    return '<div class="xy-book-loader" role="status">' +
      '<div class="xy-book-glow" aria-hidden="true"><div class="xy-book-spread">' +
        '<svg class="xy-book-base" viewBox="-100 0 200 132">' +
          '<path class="xy-book-board" d="M0 31Q-38 13-93 21Q-97 22-97 26V114Q-97 118-92 117Q-47 110-5 126H5Q47 110 92 117Q97 118 97 114V26Q97 22 93 21Q38 13 0 31Z"/>' +
          '<g transform="scale(-1 1)">' + page + lines + '</g>' + page + lines +
          '<path class="xy-book-ribbon" d="M55 105V129L63 123L71 129V105Z"/>' +
        '</svg>' + leaf + leaf + leaf +
      '</div></div><span>正在寻找图书</span></div>';
  }

  function videoShape() {
    const chips = [78, 58, 70, 92, 66].map(function (w) { return skBlock(w, 30, 'xy-sk-pill'); }).join('');
    const books = [];
    for (let i = 0; i < 6; i++) {
      books.push('<div class="xy-sk-book"><div class="xy-sk-block xy-sk-book__cover"></div><div class="xy-sk-book__meta">' + skBlock('78%', 12) + skBlock('52%', 10, 'xy-sk-mt-sm') + '</div></div>');
    }
    return '<div class="xy-sk-stack"><div class="xy-sk-row xy-sk-row--between"><div class="xy-sk-row">' + chips + '</div>' + skBlock(216, 38, 'xy-sk-round') + '</div><div class="xy-sk-books">' + books.join('') + '</div></div>';
  }

  function courseShape() {
    const stats = [];
    for (let i = 0; i < 4; i++) stats.push('<div class="xy-sk-card xy-sk-stat">' + skBlock(48, 24) + skBlock('82%', 10, 'xy-sk-mt-sm') + '</div>');
    const rows = [];
    for (let i = 0; i < 4; i++) rows.push('<div class="xy-sk-row xy-sk-row--between xy-sk-course-row">' + skBlock('44%', 12) + skBlock(58, 16, 'xy-sk-pill') + '</div>');
    return '<div class="xy-sk-stack"><div class="xy-sk-row">' + skBlock(96, 12) + '</div><div class="xy-sk-course-head"><div class="xy-sk-block xy-sk-course-cover"></div><div class="xy-sk-course-copy">' + skBlock('44%', 30) + skBlock('72%', 12, 'xy-sk-mt') + skBlock('56%', 12, 'xy-sk-mt-sm') + '<div class="xy-sk-row xy-sk-mt">' + skBlock(106, 34, 'xy-sk-round') + skBlock(106, 34, 'xy-sk-round') + '</div></div></div><div class="xy-sk-grid-4">' + stats.join('') + '</div><section class="xy-sk-card">' + skBlock('32%', 18) + '<div class="xy-sk-rows xy-sk-mt">' + rows.join('') + '</div></section></div>';
  }

  function practiceShape() {
    const rows = [];
    for (let i = 0; i < 7; i++) {
      rows.push('<div class="xy-sk-row xy-sk-practice-row">' + skBlock(30, 30, 'xy-sk-square xy-sk-soft') + '<div class="xy-sk-grow">' + skBlock('76%', 11) + skBlock('46%', 9, 'xy-sk-mt-sm') + '</div>' + skBlock(52, 18, 'xy-sk-pill') + '</div>');
    }
    const options = [];
    for (let i = 0; i < 4; i++) options.push('<div class="xy-sk-row xy-sk-option">' + skBlock(24, 24, 'xy-sk-circle') + skBlock('66%', 12) + '</div>');
    const detail = '<div class="practice-detail"><div class="xy-sk-row xy-sk-row--between">' + skBlock(112, 24, 'xy-sk-round') + skBlock(66, 24, 'xy-sk-round') + '</div>' + skBlock('80%', 22, 'xy-sk-mt') + skBlock('56%', 22, 'xy-sk-mt-sm') + '<div class="xy-sk-options xy-sk-mt">' + options.join('') + '</div><div class="xy-sk-row xy-sk-mt-lg">' + skBlock(108, 34, 'xy-sk-round') + skBlock(108, 34, 'xy-sk-round xy-sk-soft') + '</div></div>';
    return '<div class="practice-split"><section class="practice-list-pane xy-sk-pane" aria-hidden="true"><div class="xy-sk-list">' + rows.join('') + '</div></section><section class="practice-detail-pane" aria-hidden="true">' + detail + '</section></div>';
  }

  function reviewShape() {
    const stats = [];
    for (let i = 0; i < 4; i++) stats.push('<div class="xy-sk-card xy-sk-stat">' + skBlock('52%', 22) + skBlock('74%', 10, 'xy-sk-mt-sm') + '</div>');
    const rows = [];
    for (let i = 0; i < 6; i++) rows.push('<div class="xy-sk-row xy-sk-review-row">' + skBlock(30, 30, 'xy-sk-square xy-sk-soft') + '<div class="xy-sk-grow">' + skBlock('84%', 11) + skBlock('56%', 9, 'xy-sk-mt-sm') + '</div>' + skBlock(44, 16, 'xy-sk-pill') + '</div>');
    const detail = '<div class="xy-sk-detail">' + skBlock('42%', 20) + '<div class="xy-sk-row xy-sk-mt">' + skBlock(68, 20, 'xy-sk-pill') + skBlock(86, 20, 'xy-sk-pill') + '</div>' + skBlock('90%', 12, 'xy-sk-mt') + skBlock('82%', 12, 'xy-sk-mt-sm') + skBlock('88%', 12, 'xy-sk-mt-sm') + skBlock('44%', 12, 'xy-sk-mt-sm') + '</div>';
    return '<div class="xy-sk-stack"><div class="xy-sk-stats">' + stats.join('') + '</div><div class="ll-split"><div class="ll-list-pane"><div class="xy-sk-list">' + rows.join('') + '</div></div><div class="ll-detail">' + detail + '</div></div></div>';
  }

  function genericShape() {
    const bubbles = [];
    for (let i = 0; i < 3; i++) bubbles.push('<div class="xy-sk-row"><div class="xy-sk-block xy-sk-avatar"></div><div class="xy-sk-grow">' + skBlock(i === 1 ? '62%' : '74%', 12) + skBlock('46%', 10, 'xy-sk-mt-sm') + '</div></div>');
    return '<div class="xy-sk-stack"><div class="xy-sk-row">' + skBlock(122, 20, 'xy-sk-round') + skBlock(72, 20, 'xy-sk-round') + '</div><div class="xy-sk-card xy-sk-panel">' + skBlock('38%', 24) + skBlock('68%', 12, 'xy-sk-mt') + '<div class="xy-sk-bubbles xy-sk-mt">' + bubbles.join('') + '</div>' + skBlock('100%', 48, 'xy-sk-round xy-sk-mt-lg') + '</div></div>';
  }

  function skeleton(kind, options) {
    options = options || {};
    let shape;
    if (kind === 'overview') shape = overviewShape();
    else if (kind === 'shelf') return shelfLoader();
    else if (kind === 'videos') shape = videoShape();
    else if (kind === 'course') shape = courseShape();
    else if (kind === 'practice') shape = practiceShape();
    else if (kind === 'review') shape = reviewShape();
    else shape = genericShape();
    const message = options.message || SLOW_TEXT;
    const label = options.label || '正在加载';
    const className = 'xy-sk xy-sk--' + (kind || 'generic') + (options.className ? ' ' + options.className : '');
    return '<div class="' + esc(className) + '" role="status" aria-busy="true" aria-live="polite" aria-label="' + esc(label) + '">' +
      '<div class="xy-sk__shape" aria-hidden="true">' + shape + '</div>' +
      '<div class="xy-sk__slow"><span class="xy-sk__dots" aria-hidden="true"><i></i><i></i><i></i></span><span>' + esc(message) + '</span></div>' +
    '</div>';
  }

  /* ---------------------------------------------------------------- errors */
  function describeError(error, fallback) {
    const code = String(error && error.code || '');
    const name = String(error && error.name || '');
    if (code === 'AUTH_REQUIRED' || code === 'LOGIN_REQUIRED' || error && error.status === 401) return '登录状态已失效，请重新登录后继续。当前学习记录不会丢失。';
    if (code === 'SERVICE_UNAVAILABLE' || code === 'PLATFORM_DISABLED') return '学习服务暂时不可用，请确认本机服务已启动后重试。';
    if (name === 'TimeoutError' || code === 'TIMEOUT' || code === 'ETIMEDOUT') return '这次读取超时了，请稍后重试。';
    if (error && error.message && /failed to fetch|networkerror|network request failed|load failed/i.test(String(error.message))) return '网络连接失败，请检查本机服务是否启动，然后重试。';
    return error && error.message ? String(error.message) : (fallback || '操作没有完成，请稍后重试。');
  }

  function errorBlock(options) {
    options = options || {};
    const title = esc(options.title || '这一步没有完成');
    const message = options.message ? '<p class="xy-error__message">' + esc(options.message) + '</p>' : '';
    let actions = '';
    if (options.retryAttribute || options.retryAction) {
      const attr = options.retryAttribute ? ' ' + options.retryAttribute : ' data-action="' + esc(String(options.retryAction)) + '"';
      actions += '<button type="button" class="button button-blue button-small xy-error__retry"' + attr + '>' + esc(options.retryLabel || '重试') + '</button>';
    }
    if (options.backHref !== false) {
      actions += '<a class="button button-outline button-small xy-error__back" href="' + esc(options.backHref || '#space/overview') + '">' + esc(options.backLabel || '返回学习概览') + '</a>';
    }
    return '<div class="xy-error' + (options.className ? ' ' + esc(options.className) : '') + '" role="alert">' +
      '<span class="xy-error__icon" aria-hidden="true"></span>' +
      '<div class="xy-error__copy"><h3 class="xy-error__title">' + title + '</h3>' + message + '<div class="xy-error__actions">' + actions + '</div></div>' +
    '</div>';
  }

  /* ---------------------------------------------------------------- buttons */
  function setBusy(button, busy, label) {
    if (!button) return;
    if (busy) {
      if (button.__xyBusy) return;
      button.__xyBusy = { html: button.innerHTML, disabled: !!button.disabled, ariaBusy: button.getAttribute('aria-busy') };
      button.disabled = true;
      button.classList.add('is-busy');
      button.setAttribute('aria-busy', 'true');
      button.innerHTML = '<span class="xy-btn-spinner" aria-hidden="true"></span><span>' + esc(label || '处理中…') + '</span>';
      return;
    }
    const previous = button.__xyBusy;
    if (!previous) return;
    button.innerHTML = previous.html;
    button.disabled = previous.disabled;
    if (previous.ariaBusy == null) button.removeAttribute('aria-busy'); else button.setAttribute('aria-busy', previous.ariaBusy);
    button.classList.remove('is-busy');
    delete button.__xyBusy;
  }

  /* ---------------------------------------------------------------- boot skeleton */
  function isSpaceHash() {
    return location.hash === '#space' || String(location.hash || '').indexOf('#space/') === 0;
  }
  function routeKind() {
    if (!location.hash || location.hash.indexOf('#space') !== 0) return 'generic';
    const parts = location.hash.replace('#space', '').replace(/^\//, '').split('/');
    const view = parts[0] || '';
    if (view === 'overview') return 'overview';
    if (view === 'review') return 'review';
    if (view === 'practice') return parts[1] ? 'practice' : 'practiceHub';
    if (view === 'learn') return !parts[1] ? 'shelf' : parts[1] === 'videos' ? 'videos' : 'course';
    if (view === 'ask') return 'ask';
    return 'generic';
  }
  function boot() {
    if (state.booted || !isSpaceHash()) return;
    const space = document.getElementById('spacePage');
    const home = document.getElementById('homePage');
    const content = document.getElementById('spaceContent');
    if (!space || !content) return;
    if (home) home.hidden = true;
    space.hidden = false;
    document.body.classList.add('in-space', 'xy-booting');
    content.innerHTML = skeleton(routeKind(), { label: '正在准备学习空间', message: SLOW_TEXT });
    content.setAttribute('aria-busy', 'true');
    state.booted = true;
  }
  function finishBoot() {
    if (!state.booted) return;
    state.booted = false;
    document.body.classList.remove('xy-booting');
    const content = document.getElementById('spaceContent');
    if (content) content.removeAttribute('aria-busy');
  }
  function isBootSkeletonActive() {
    return state.booted && document.body.classList.contains('xy-booting');
  }
  function clearBootOnHomeHash() {
    if (!state.booted || isSpaceHash()) return;
    finishBoot();
    const home = document.getElementById('homePage');
    const space = document.getElementById('spacePage');
    if (home) home.hidden = false;
    if (space) space.hidden = true;
    document.body.classList.remove('in-space');
  }

  /* ---------------------------------------------------------------- toast */
  const TOAST_BOTTOM = 22;
  const TOAST_GAP = 12;
  const AVOID = [
    '.practice-actions .button',
    '.practice-actions .button-blue',
    '[data-action="next"]',
    '.cp-runbar .button',
    '.code-run-button',
    '.ccv-btn--primary',
    '#spacePage .button-blue'
  ].join(',');

  function renderToast(el, item) {
    el.textContent = '';
    el.className = 'toast ' + (item.kind === 'error' ? 'is-error' : item.kind === 'success' ? 'is-success' : 'is-info');
    el.setAttribute('role', item.kind === 'error' ? 'alert' : 'status');
    el.setAttribute('aria-live', item.kind === 'error' ? 'assertive' : 'polite');
    el.setAttribute('aria-atomic', 'true');
    el.dataset.xyToastKind = item.kind || 'info';
    const icon = document.createElement('span');
    icon.className = 'xy-toast__icon';
    icon.setAttribute('aria-hidden', 'true');
    el.append(icon);
    const body = document.createElement('div');
    body.className = 'xy-toast__body';
    if (item.title) {
      const title = document.createElement('strong');
      title.className = 'xy-toast__title';
      title.textContent = item.title;
      body.append(title);
    }
    const text = document.createElement('span');
    text.className = 'xy-toast__text';
    text.textContent = item.message;
    body.append(text);
    if (item.action) {
      const action = item.action;
      if (action.href) {
        const link = document.createElement('a');
        link.className = 'xy-toast__action';
        link.href = action.href;
        link.textContent = action.label || '打开';
        body.append(link);
      } else if (typeof action.onClick === 'function') {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'xy-toast__action';
        button.dataset.xyToastAction = '1';
        button.textContent = action.label || '处理';
        body.append(button);
      }
    }
    el.append(body);
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'xy-toast__close';
    close.dataset.xyToastClose = '1';
    close.setAttribute('aria-label', '关闭提示');
    el.append(close);
  }

  function showNext() {
    if (state.active) return;
    const item = state.queue.shift();
    if (!item) return;
    const el = toastEl();
    if (!el) { state.queue.length = 0; return; }
    state.active = item;
    clearTimeout(state.timer);
    clearTimeout(state.hideTimer);
    state.hideTimer = 0;
    if (el) el.classList.remove('show');
    renderToast(el, item);
    el.style.removeProperty('--xy-toast-bottom');
    void el.offsetWidth;
    el.classList.add('show');
    state.timer = setTimeout(hideToast, item.duration || 3000);
    schedulePosition();
    setTimeout(schedulePosition, 240);
  }

  function hideToast() {
    if (!state.active) return;
    clearTimeout(state.timer);
    state.timer = 0;
    const el = toastEl();
    if (el) el.classList.remove('show');
    if (state.hideTimer) clearTimeout(state.hideTimer);
    state.hideTimer = setTimeout(function () {
      state.hideTimer = 0;
      state.active = null;
      if (state.queue.length) showNext();
    }, 240);
  }

  function schedulePosition() {
    if (state.moveFrame) return;
    state.moveFrame = requestAnimationFrame(function () {
      state.moveFrame = 0;
      if (state.active) positionToast();
    });
  }

  function positionToast() {
    const el = toastEl();
    if (!el || !el.classList.contains('show')) return;
    el.style.removeProperty('--xy-toast-bottom');
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
    let bottom = TOAST_BOTTOM;
    for (let attempt = 0; attempt < 4; attempt++) {
      const rect = el.getBoundingClientRect();
      const targets = document.querySelectorAll(AVOID);
      let conflictTop = Infinity;
      for (let i = 0; i < targets.length; i++) {
        const target = targets[i];
        if (target.closest('dialog') || target.closest('#toast')) continue;
        const targetRect = target.getBoundingClientRect();
        if (targetRect.width <= 0 || targetRect.height <= 0) continue;
        if (targetRect.bottom <= 0 || targetRect.top >= viewportHeight) continue;
        const overlapsX = targetRect.right > rect.left + 2 && targetRect.left < rect.right - 2;
        const overlapsY = targetRect.bottom > rect.top + 2 && targetRect.top < rect.bottom - 2;
        if (overlapsX && overlapsY && targetRect.top < conflictTop) conflictTop = targetRect.top;
      }
      if (conflictTop === Infinity) break;
      const nextBottom = viewportHeight - conflictTop + TOAST_GAP;
      if (nextBottom <= bottom) break;
      if (viewportHeight - nextBottom - el.offsetHeight < 60) break;
      bottom = nextBottom;
      el.style.setProperty('--xy-toast-bottom', bottom + 'px');
    }
  }

  function toast(input, options) {
    let item;
    if (input && typeof input === 'object') {
      item = {
        kind: input.kind || (options && options.kind) || 'info',
        title: input.title || '',
        message: input.message || input.text || '',
        action: input.action || (options && options.action) || null,
        duration: input.duration || (options && options.duration) || 3000
      };
    } else {
      item = {
        kind: (options && options.kind) || 'info',
        title: (options && options.title) || '',
        message: String(input == null ? '' : input),
        action: (options && options.action) || null,
        duration: (options && options.duration) || 3000
      };
    }
    if (!item.message && !item.title) return;
    if (item.kind === 'error' && !item.title) item.title = '操作没有完成';
    state.queue.push(item);
    if (!state.active) showNext();
  }

  function onDocumentClick(event) {
    const close = event.target.closest('[data-xy-toast-close]');
    if (close) {
      event.preventDefault();
      hideToast();
      return;
    }
    const action = event.target.closest('[data-xy-toast-action]');
    if (action) {
      const active = state.active;
      if (active && active.action && typeof active.action.onClick === 'function') {
        try { active.action.onClick(); } catch (error) {}
      }
      hideToast();
    }
  }

  function setup() {
    boot();
    document.addEventListener('click', onDocumentClick, true);
    window.addEventListener('resize', function () { if (state.active) schedulePosition(); });
    window.addEventListener('scroll', function () { if (state.active) schedulePosition(); }, true);
    window.addEventListener('hashchange', clearBootOnHomeHash);
    if (typeof window.toast !== 'function') {
      window.toast = function (text, options) { toast(text, options); };
    }
  }

  window.XueyaFeedback = {
    toast: toast,
    dismiss: hideToast,
    skeleton: skeleton,
    errorBlock: errorBlock,
    setBusy: setBusy,
    describeError: describeError,
    boot: boot,
    finishBoot: finishBoot,
    isBootSkeletonActive: isBootSkeletonActive,
    cancelBoot: clearBootOnHomeHash
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup, { once: true });
  else setup();
})();
