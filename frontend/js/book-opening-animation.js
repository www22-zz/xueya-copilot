/* One-shot, local-only transition. The real catalog continues loading underneath. */
(() => {
  'use strict';
  if (!window.XueyaBookOpeningRequested) return;
  const html = document.documentElement;
  const animations = [];
  let scene, observer, finished = false, started = false, timer;
  const blocked = [...document.querySelectorAll('.book-header,.book-main')];
  const previousInert = blocked.map(node => node.inert);
  blocked.forEach(node => { node.inert = true; });
  function finish() {
    if (finished) return;
    finished = true;
    observer?.disconnect();
    clearTimeout(timer);
    window.XueyaBookOpeningClearWatchdog?.();
    animations.forEach(animation => animation.cancel());
    scene?.remove();
    html.classList.remove('book-opening-pending');
    blocked.forEach((node, index) => { node.inert = previousInert[index]; });
    html.classList.add('book-opening-revealed');
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('pagehide', finish);
    motion.removeEventListener('change', onMotion);
  }
  function onKey(event) { if (event.key === 'Escape') { event.preventDefault(); finish(); } }
  function onMotion(event) { if (event.matches) finish(); }
  function onVisibility() {
    if (finished) return;
    if (document.hidden) {
      animations.forEach(animation => animation.pause());
      clearTimeout(timer);
    } else if (!started) {
      // A native new tab can load in the background before it is painted.
      // Begin only once the user can actually see the book.
      requestAnimationFrame(() => requestAnimationFrame(inspect));
    } else {
      animations.forEach(animation => animation.play());
      timer = setTimeout(finish, 900);
    }
  }
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  window.XueyaBookOpening = {finish};
  document.addEventListener('keydown', onKey);
  document.addEventListener('visibilitychange', onVisibility);
  window.addEventListener('pagehide', finish, {once: true});
  motion.addEventListener('change', onMotion);
  function element(className, parent) {
    const node = document.createElement('div');
    node.className = className;
    parent.append(node);
    return node;
  }
  function animate(node, frames, duration, delay = 0, easing = 'cubic-bezier(.22,1,.36,1)') {
    const animation = node.animate(frames, {duration, delay, easing, fill: 'both'});
    animations.push(animation);
    return animation;
  }
  function play(source) {
    if (started || finished || document.hidden) return;
    started = true;
    observer.disconnect();
    scene = element('book-opening-scene', document.body);
    scene.setAttribute('role', 'button');
    scene.setAttribute('aria-label', '正在翻开' + source.querySelector('.ccv-book__name').textContent + '，点击或按 Esc 跳过');
    scene.tabIndex = 0;
    scene.addEventListener('click', finish, {once: true});
    scene.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); finish(); } });
    const hint = document.createElement('span');
    hint.className = 'book-opening-hint';
    hint.textContent = '点击或按 Esc 跳过';
    scene.append(hint);
    const space = element('book-opening-space', scene);
    const shadow = element('book-opening-shadow', space);
    const book = element('book-opening-book', space);
    const tint = source.style.getPropertyValue('--ccv-book-tint');
    const ink = source.style.getPropertyValue('--ccv-book-ink');
    book.style.setProperty('--ccv-book-tint', tint);
    book.style.setProperty('--ccv-book-ink', ink);
    element('book-opening-board', book);
    element('book-opening-stack', book);
    element('book-opening-spine', book);
    const right = element('book-opening-right book-opening-paper-face', book);
    element('book-opening-print', right);
    const count = 2;
    const sheets = [];
    for (let i = count - 1; i >= 0; i--) {
      const sheet = element('book-opening-sheet', book);
      sheet.style.setProperty('--depth', (3 + i * .6) + 'px');
      const strips = [];
      let parent = sheet;
      for (let j = 0; j < 3; j++) {
        const strip = element('book-opening-strip', parent);
        element('book-opening-paper-face book-opening-strip-front', strip);
        element('book-opening-paper-face book-opening-strip-back', strip);
        strips.push(strip);
        parent = strip;
      }
      sheets.unshift({sheet, strips});
    }
    const cover = element('book-opening-cover', book);
    const front = source.cloneNode(true);
    front.className = 'ccv-book__cover book-opening-front';
    front.setAttribute('aria-hidden', 'true');
    cover.append(front);
    element('book-opening-cover-back book-opening-paper-face', cover);
    element('book-opening-cover-light', front);
    const cast = element('book-opening-cast', right);
    animate(space, [{transform:'translateY(16px) scale(.9) rotateX(8deg)'},
      {transform:'translateY(0) scale(1) rotateX(0deg)'}], 300, 0, 'cubic-bezier(.22,.8,.28,1)');
    animate(book, [{transform:'translateX(0)'},{transform:'translateX(50%)'}], 440, 30, 'cubic-bezier(.22,.8,.28,1)');
    animate(cover, [{transform:'translateZ(8px) rotateY(0deg)'},
      {transform:'translateZ(8px) rotateY(-168deg)'}], 430, 90, 'cubic-bezier(.25,.7,.25,1)');
    animate(front.lastElementChild, [{opacity:0},{opacity:.45,offset:.5},{opacity:.1}], 430, 90, 'ease-out');
    animate(cast, [{opacity:.55,transform:'scaleX(1)'},{opacity:.08,transform:'scaleX(.1)'}], 460, 80, 'ease-out');
    animate(shadow, [{transform:'translateX(0) scaleX(.85)',opacity:.55},
      {transform:'translateX(-22%) scaleX(1.4)',opacity:.25}], 520, 0, 'cubic-bezier(.22,.8,.28,1)');
    sheets.forEach(({sheet, strips}, index) => {
      const delay = 190 + index * 55;
      animate(sheet, [{transform:'translateZ(var(--depth)) rotateY(0deg)'},
        {transform:'translateZ(' + (10 + index) + 'px) rotateY(-170deg)'}], 330, delay, 'cubic-bezier(.22,.75,.25,1)');
      strips.slice(1).forEach((strip, segment) => {
        animate(strip, [{transform:'rotateY(0deg)'},{transform:'rotateY(-' + (7 + segment * 4) + 'deg)',offset:.45},
          {transform:'rotateY(0deg)'}], 330, delay, 'ease-out');
      });
    });
    const expansion = animate(space, [{transform:'scale(1)'},{transform:'scale(' + Math.max(4.5, innerWidth / 260 * 1.35) + ')'}], 200, 420, 'cubic-bezier(.4,0,.2,1)');
    animate(scene, [{opacity:1},{opacity:0}], 140, 460, 'ease-in');
    // Leave the true course layout unscaled, revealing it beneath the expanding book.
    html.classList.add('book-opening-revealed');
    expansion.finished.then(finish).catch(finish);
    timer = setTimeout(finish, 900);
  }
  function inspect() {
    try {
      const source = document.querySelector('.ccv-course-hero__cover');
      if (source) play(source);
      else if (document.querySelector('#bookContent .ccv-error')) finish();
    } catch (_) { finish(); }
  }
  observer = new MutationObserver(inspect);
  observer.observe(document.querySelector('#bookContent'), {childList:true, subtree:true});
  if (motion.matches) finish();
  else requestAnimationFrame(() => requestAnimationFrame(inspect));
})();
