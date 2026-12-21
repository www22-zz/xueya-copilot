/* Dedicated document for one book. Reuses the shared account, catalog and course UI. */
(() => {
  'use strict';
  const params = new URLSearchParams(location.search);
  const courseId = params.get('courseId') || '';
  const view = ['graph', 'practice', 'read'].includes(params.get('view')) ? params.get('view') : '';
  const host = document.querySelector('#bookContent');
  const baseHash = '#space/learn/' + encodeURIComponent(courseId);
  const entryHash = baseHash + (view ? '/' + view : '');
  let ready = false, toastTimer;

  window.toast = message => {
    const output = document.querySelector('[data-book-toast]');
    output.textContent = String(message || '');
    output.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { output.hidden = true; }, 3500);
  };

  function normalizeRoute() {
    if ((location.hash !== baseHash && !location.hash.startsWith(baseHash + '/')) ||
        location.hash === baseHash + '/materials' || (view && location.hash === baseHash)) {
      history.replaceState(null, '', location.pathname + location.search + entryHash);
    }
  }
  function mount() {
    window.XueyaEntering?.hide();
    normalizeRoute();
    window.XueyaCourseCenter.unmount();
    window.XueyaCourseCenter.mount(host, location.hash.slice(1).split('/'));
  }
  function fail(message) {
    window.XueyaEntering?.hide();
    host.replaceChildren();
    const panel = document.createElement('div');
    panel.className = 'ccv-error';
    const text = document.createElement('p');
    text.textContent = message;
    const retry = document.createElement('button');
    retry.className = 'ccv-btn';
    retry.textContent = '重新读取';
    retry.onclick = () => location.reload();
    panel.append(text, retry);
    host.append(panel);
  }

  async function start() {
    if (!courseId || courseId.length > 200) {
      document.querySelector('[data-book-title]').textContent = '请选择一本书';
      fail('没有指定有效的书本，请返回书架选择。');
      return;
    }
    normalizeRoute();
    // Also wake the shared login gate if its status request finished before
    // this document normalized its initial hash.
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    try {
      await window.XueyaAccountReady;
      await window.XueyaPlatform.initialize();
      if (!window.XueyaPlatform.available) throw Error('本地服务未连接，请启动星途后重新读取。');
      const observer = new MutationObserver(() => {
        const label = host.querySelector('.ccv-course-hero h1,.ccv-course-head .ccv-eyebrow,.ccv-reader__course');
        if (label) {
          document.querySelector('[data-book-title]').textContent = label.textContent;
          const section = location.hash.split('/')[3];
          document.title = label.textContent + ' · ' + ({graph:'知识星轨',practice:'题目练习',read:'阅读'}[section] || '书本') + ' · 星途';
        }
      });
      observer.observe(host, {childList: true, subtree: true});
      ready = true;
      mount();
      window.addEventListener('hashchange', () => { if (ready) mount(); });
      window.addEventListener('pageshow', event => { if (event.persisted && ready) mount(); });
      window.addEventListener('pagehide', () => {
        observer.disconnect();
        window.XueyaCourseCenter.unmount();
      }, {once: true});
    } catch (error) {
      fail(error.message || '书本暂时无法打开，请重试。');
    }
  }
  if (document.fonts) {
    document.fonts.load('24px "Material Symbols Outlined"')
      .then(() => document.documentElement.classList.add('icons-ready')).catch(() => {});
  }
  setTimeout(() => document.documentElement.classList.add('icons-ready'), 5000);
  start();
})();
