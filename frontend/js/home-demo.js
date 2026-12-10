(() => {
  const content = document.getElementById('demoContent');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const canObserve = 'IntersectionObserver' in window;
  const shortViewportThreshold = .4, startThreshold = .88;
  let inView = false, played = false, frame = 0, restoreText;
  const section = document.getElementById('possibilities');
  const grid = section.querySelector('.home-question-grid');
  const preview = grid.querySelector('.product-demo');
  const copy = grid.querySelector('.home-feature-copy');
  const link = grid.querySelector('.home-feature-link');
  const wide = matchMedia('(min-width: 901px) and (min-height: 700px)');
  let layoutTimer = 0, layoutComplete = false;

  // Keep the final grid in normal flow. Only the preview moves, so the next
  // section never jumps and the existing conversation keeps its DOM and state.
  function finishLayout() {
    clearTimeout(layoutTimer);
    layoutTimer = 0;
    layoutComplete = true;
    delete section.dataset.demoLayout;
    copy.inert = link.inert = false;
  }

  function prepareLayout() {
    if (!canObserve || reduced.matches || !wide.matches || layoutComplete) {
      finishLayout();
      return;
    }
    const scale = Math.min(1.28, (innerHeight - 180) / preview.offsetHeight);
    const shift = (grid.clientWidth - preview.offsetWidth) / 2 - preview.offsetLeft;
    section.style.setProperty('--demo-intro-x', `${shift}px`);
    section.style.setProperty('--demo-intro-scale', Math.max(1, scale));
    section.dataset.demoLayout = 'centered';
    copy.inert = link.inert = true;
  }

  function revealLayout() {
    if (section.dataset.demoLayout !== 'centered') return;
    section.dataset.demoLayout = 'arranging';
    copy.inert = link.inert = false;
    layoutTimer = setTimeout(finishLayout, 2200);
  }

  prepareLayout();
  wide.addEventListener('change', finishLayout);
  window.addEventListener('resize', () => {
    if (section.dataset.demoLayout === 'centered') prepareLayout();
    else if (section.dataset.demoLayout) finishLayout();
  });

  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    restoreText?.();
    restoreText = undefined;
    delete content.dataset.demoStage;
  }

  function play() {
    if (content.dataset.demoStage !== 'waiting') content.dataset.demoStage = 'waiting';
    const message = content.querySelector('.demo-question-text');
    const question = Array.from(message.textContent);
    const draft = content.querySelector('.demo-draft');
    const response = content.querySelector('.demo-response');
    const walker = document.createTreeWalker(response, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    const segments = nodes.map(node => {
      const letters = Array.from(node.data);
      const rest = document.createElement('span');
      rest.className = 'demo-stream-rest';
      rest.setAttribute('aria-hidden', 'true');
      rest.textContent = node.data;
      node.after(rest);
      node.data = '';
      return {node, letters, rest};
    });
    const answerLength = segments.reduce((total, {letters}) => total + letters.length, 0);
    let slide;
    restoreText = () => {
      slide?.cancel();
      for (const {node, letters, rest} of segments) {
        node.data = letters.join('');
        rest.remove();
      }
      draft.textContent = '';
    };

    const clickAt = 360, typingAt = 560, sendAt = 1830, arriveAt = 2330, answerAt = 2810, completeAt = 4870;
    let start, shown = -1;
    function step(now) {
      start ??= now;
      const elapsed = now - start;
      // Start the layout after one second while input and answer keep playing.
      if (elapsed >= 1000) revealLayout();
      if (elapsed >= completeAt) {
        played = true;
        stop();
        content.querySelector('.demo-source').animate([{opacity: 0}, {opacity: 1}], {duration: 180});
        return;
      }
      const stage = elapsed < clickAt ? 'aiming'
        : elapsed < typingAt ? 'clicking'
        : elapsed < sendAt ? 'typing'
        : elapsed < arriveAt ? 'sending'
        : elapsed < answerAt ? 'thinking' : 'answering';
      if (content.dataset.demoStage !== stage) {
        const from = stage === 'sending' ? draft.getBoundingClientRect() : null;
        content.dataset.demoStage = stage;
        if (from?.height) {
          const to = message.getBoundingClientRect();
          const scale = parseFloat(getComputedStyle(draft).fontSize) / parseFloat(getComputedStyle(message).fontSize);
          const previewScale = preview.getBoundingClientRect().width / preview.offsetWidth;
          slide = message.animate([
            {transform: `translate(${(from.left - to.left) / previewScale}px,${(from.top - to.top) / previewScale}px) scale(${scale})`},
            {transform: 'translate(0,0) scale(1)'}
          ], {duration: arriveAt - elapsed, easing: 'cubic-bezier(.22,.68,.18,1)', fill: 'both'});
        } else {
          slide?.cancel();
          slide = undefined;
        }
      }
      if (stage === 'typing') {
        const count = Math.ceil(question.length * (elapsed - typingAt) / (sendAt - typingAt));
        if (count !== shown) draft.textContent = question.slice(0, count).join('');
        shown = count;
      }
      if (stage === 'answering') {
        let count = Math.ceil(answerLength * (elapsed - answerAt) / (completeAt - answerAt));
        for (const {node, letters, rest} of segments) {
          const visible = letters.slice(0, Math.max(0, count)).join('');
          if (node.data !== visible) {
            node.data = visible;
            rest.textContent = letters.slice(Math.max(0, count)).join('');
          }
          count -= letters.length;
        }
      }
      frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  }

  function sync() {
    if (!canObserve || reduced.matches) {
      stop();
      finishLayout();
      return;
    }
    if (played) return;
    if (!inView || document.hidden) {
      if (frame) stop();
      if (content.dataset.demoStage !== 'waiting') content.dataset.demoStage = 'waiting';
    } else if (!frame) {
      play();
    }
  }

  if (canObserve) {
    new IntersectionObserver(([entry]) => {
      const viewportHeight = entry.rootBounds?.height ?? innerHeight;
      const threshold = viewportHeight < entry.boundingClientRect.height ? shortViewportThreshold : startThreshold;
      inView = entry.intersectionRatio >= (section.dataset.demoLayout ? .65 : threshold);
      sync();
    }, {threshold: [shortViewportThreshold, .65, startThreshold]}).observe(wide.matches ? grid : content);
  }
  document.addEventListener('visibilitychange', sync);
  reduced.addEventListener('change', sync);
  sync();

})();

// Preserve the ring's current angle when changing speed on hover or focus.
(() => {
  document.querySelectorAll('.home-ask-link, .home-resource-link, .home-practice-link').forEach(link => {
    const surface = link.querySelector('.home-ask-pill, .home-resource-button, .home-practice-button');
    if (!surface?.getAnimations) return;
    function syncSpeed() {
      const speed = link.matches(':hover, :focus-visible') ? 2.8 : 1;
      surface.getAnimations({subtree: true}).filter(animation => animation.animationName === 'home-ask-orbit')
        .forEach(animation => animation.updatePlaybackRate(speed));
    }
    ['pointerenter', 'pointerleave', 'focus', 'blur'].forEach(event => link.addEventListener(event, syncSpeed));
  });
})();

// Draw the original citation highlight once the paper is comfortably in view.
(() => {
  const paper = document.querySelector('#evidence .excerpt-paper');
  const mark = paper?.querySelector('mark');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  if (!mark || !('IntersectionObserver' in window) || reduced.matches) return;

  mark.dataset.highlight = 'waiting';
  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting || entry.intersectionRatio < .65) return;
    mark.dataset.highlight = 'revealed';
    observer.disconnect();
  }, {threshold: .65});
  observer.observe(paper);
  reduced.addEventListener('change', () => {
    if (reduced.matches) {
      delete mark.dataset.highlight;
      observer.disconnect();
    }
  });
})();
