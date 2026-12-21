/* Public homepage motion: shared route state, scroll awareness and local light. */
(() => {
  'use strict';

  document.addEventListener('DOMContentLoaded', () => {
    const home = document.getElementById('homePage');
    if (!home) return;

    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const fine = matchMedia('(hover: hover) and (pointer: fine)');
    const narrowRoute = matchMedia('(max-width: 800px)');
    const abort = new AbortController();
    const observers = new Set();
    const cleanups = [];
    let scrollFrame = 0;

    function listen(target, type, handler, options = {}) {
      target.addEventListener(type, handler, {...options, signal: abort.signal});
    }

    function observe(observer) {
      observers.add(observer);
      return observer;
    }

    function setupReveals() {
      const elements = [...home.querySelectorAll('.reveal')];
      if (!('IntersectionObserver' in window)) {
        elements.forEach(element => element.classList.add('is-visible'));
        return;
      }
      document.body.classList.add('js-motion');
      const observer = observe(new IntersectionObserver(entries => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      }, {threshold: .16, rootMargin: '0px 0px -10% 0px'}));
      elements.forEach(element => observer.observe(element));
    }

    function setupNavigation() {
      const header = home.querySelector('.home-header');
      const nav = home.querySelector('.home-nav');
      const links = [...nav.querySelectorAll('a[href^="#"]')];
      const sections = links.map(link => ({link, id: link.getAttribute('href').slice(1)}))
        .map(item => ({...item, section: document.getElementById(item.id)}))
        .filter(item => item.section);
      if (!header || !nav || !sections.length) return {update() {}};

      const indicator = document.createElement('span');
      indicator.className = 'home-nav-indicator';
      indicator.setAttribute('aria-hidden', 'true');
      const hoverIndicator = document.createElement('span');
      hoverIndicator.className = 'home-nav-hover-indicator';
      hoverIndicator.setAttribute('aria-hidden', 'true');
      nav.append(hoverIndicator, indicator);
      let activeSection = null;
      let hoveredNavItem = null;
      let compact = false;
      let clickScroll = null;
      let indicatorFrame = 0;

      function updateIndicator() {
        indicatorFrame = 0;
        const navRect = nav.getBoundingClientRect();
        const originX = navRect.left + nav.clientLeft;
        const active = sections.find(item => item.id === activeSection);
        if (active && !home.hidden) {
          const rect = active.link.getBoundingClientRect();
          const x = rect.left - originX;
          indicator.style.width = `${Math.max(0, rect.width)}px`;
          indicator.style.transform = `translate3d(${x}px, 0, 0)`;
          indicator.classList.add('is-visible');
        } else {
          indicator.classList.remove('is-visible');
        }
        const hovered = sections.find(item => item.id === hoveredNavItem);
        if (hovered && !home.hidden) {
          const rect = hovered.link.getBoundingClientRect();
          const x = rect.left - originX;
          hoverIndicator.style.width = `${Math.max(0, rect.width)}px`;
          hoverIndicator.style.transform = `translate3d(${x}px, 0, 0)`;
          hoverIndicator.classList.add('is-visible');
        } else {
          hoverIndicator.classList.remove('is-visible');
        }
      }

      function queueIndicator() {
        if (!indicatorFrame) indicatorFrame = requestAnimationFrame(updateIndicator);
      }

      function setActiveSection(id) {
        if (activeSection === id) return;
        activeSection = id;
        for (const item of sections) {
          const selected = item.id === id;
          item.link.classList.toggle('is-current', selected);
          if (selected) item.link.setAttribute('aria-current', 'location');
          else item.link.removeAttribute('aria-current');
        }
        queueIndicator();
      }

      function setHoveredNavItem(id) {
        if (hoveredNavItem === id) return;
        hoveredNavItem = id;
        for (const item of sections) item.link.classList.toggle('is-hovered', item.id === id);
        queueIndicator();
      }

      function interruptClickScroll() {
        if (!clickScroll) return;
        clickScroll = null;
        update();
      }

      function update() {
        const y = window.scrollY;
        compact = compact ? y > 48 : y > 96;
        header.classList.toggle('is-compact', compact);
        if (clickScroll) {
          const reached = Math.abs(y - clickScroll.target) <= 4;
          if (reached || performance.now() > clickScroll.deadline) clickScroll = null;
        }
        if (!clickScroll) {
          const reference = Math.max(header.getBoundingClientRect().bottom + 16, innerHeight * .38);
          let next = null;
          for (const item of sections) {
            if (item.section.getBoundingClientRect().top <= reference) next = item.id;
            else break;
          }
          setActiveSection(next);
        } else {
          setActiveSection(clickScroll.id);
        }
        queueIndicator();
      }

      for (const item of sections) {
        listen(item.link, 'pointerenter', event => {
          if (event.pointerType === 'mouse' && fine.matches) setHoveredNavItem(item.id);
        }, {passive: true});
        listen(item.link, 'click', event => {
          if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          const offset = innerWidth <= 600 ? 104 : 80;
          const maximum = Math.max(0, document.documentElement.scrollHeight - innerHeight);
          const target = Math.min(maximum, Math.max(0, scrollY + item.section.getBoundingClientRect().top - offset));
          clickScroll = {id: item.id, target, deadline: performance.now() + 1400};
          setActiveSection(item.id);
          try { history.pushState(null, '', `#${item.id}`); } catch { /* Static file fallback keeps native anchors. */ }
          window.scrollTo({top: target, behavior: reduced.matches ? 'instant' : 'smooth'});
          update();
        });
      }

      listen(nav, 'pointermove', event => {
        if (event.pointerType !== 'mouse' || !fine.matches) return;
        const rect = nav.getBoundingClientRect();
        nav.style.setProperty('--glass-x', `${(event.clientX - rect.left).toFixed(1)}px`);
        nav.style.setProperty('--glass-y', `${(event.clientY - rect.top).toFixed(1)}px`);
      }, {passive: true});
      listen(nav, 'pointerleave', () => setHoveredNavItem(null), {passive: true});
      listen(window, 'wheel', interruptClickScroll, {passive: true});
      listen(window, 'touchstart', interruptClickScroll, {passive: true});
      listen(window, 'keydown', event => {
        if (['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End', ' '].includes(event.key)) interruptClickScroll();
      });
      listen(window, 'resize', queueIndicator, {passive: true});
      listen(window, 'hashchange', () => {
        clickScroll = null;
        requestAnimationFrame(() => { if (!home.hidden) update(); });
      });
      if ('ResizeObserver' in window) {
        const resize = observe(new ResizeObserver(queueIndicator));
        resize.observe(nav);
        resize.observe(header);
      }
      cleanups.push(() => cancelAnimationFrame(indicatorFrame));
      return {update};
    }

    function setupSpotlights() {
      const resets = [];
      const sectionConfigs = [
        {section: home.querySelector('#evidence'), card: null, sectionResponse: .22, cardResponse: .12},
      ];
      const extraCards = [home.querySelector('.learning-path-cta'), home.querySelector('.home-practice-button')].filter(Boolean);

      function follow(element, {xProperty, yProperty, stateClass, response}) {
        const nudge = element.matches('.home-practice-button');
        let frame = 0, last = 0, x = 0, y = 0, vx = 0, vy = 0, targetX = 0, targetY = 0;
        function allowed(event) {
          return event.pointerType === 'mouse' && fine.matches && !reduced.matches && !home.hidden;
        }
        function paint() {
          element.style.setProperty(xProperty, `${x}px`);
          element.style.setProperty(yProperty, `${y}px`);
          if (nudge) {
            element.style.setProperty('--button-nudge-x', `${(x - element.clientWidth / 2) * .035}px`);
            element.style.setProperty('--button-nudge-y', `${(y - element.clientHeight / 2) * .08}px`);
          }
        }
        function tick(time) {
          frame = 0;
          const dt = last ? Math.min((time - last) / 1000, .05) : 1 / 60;
          last = time;
          if (window.XueyaMotion) {
            const sx = window.XueyaMotion.spring(x, vx, targetX, dt, response);
            const sy = window.XueyaMotion.spring(y, vy, targetY, dt, response);
            x = sx.position; vx = sx.velocity; y = sy.position; vy = sy.velocity;
          } else {
            x = targetX; y = targetY;
          }
          paint();
          if (Math.hypot(targetX - x, targetY - y) > .05 || Math.hypot(vx, vy) > .05) frame = requestAnimationFrame(tick);
          else last = 0;
        }
        function locate(event, immediate = false) {
          const rect = element.getBoundingClientRect();
          targetX = event.clientX - rect.left;
          targetY = event.clientY - rect.top;
          if (immediate) {
            x = targetX; y = targetY; vx = 0; vy = 0; last = 0;
            paint();
          }
          if (!frame) frame = requestAnimationFrame(tick);
        }
        function enter(event) {
          if (!allowed(event)) return;
          element.classList.add(stateClass);
          locate(event, true);
        }
        function move(event) {
          if (!allowed(event)) return;
          if (!element.classList.contains(stateClass)) enter(event);
          else locate(event);
        }
        function reset() {
          element.classList.remove(stateClass);
          if (nudge) {
            element.style.setProperty('--button-nudge-x', '0px');
            element.style.setProperty('--button-nudge-y', '0px');
          }
          cancelAnimationFrame(frame);
          frame = 0; last = 0; vx = 0; vy = 0;
        }
        listen(element, 'pointerenter', enter, {passive: true});
        listen(element, 'pointermove', move, {passive: true});
        listen(element, 'pointerleave', reset, {passive: true});
        resets.push(reset);
        cleanups.push(reset);
      }

      for (const {section, card, sectionResponse, cardResponse} of sectionConfigs) {
        if (!section) continue;
        const layer = document.createElement('span');
        layer.className = 'home-section-spotlight';
        layer.setAttribute('aria-hidden', 'true');
        section.prepend(layer);
        follow(section, {xProperty: '--section-mouse-x', yProperty: '--section-mouse-y', stateClass: 'is-section-pointer', response: sectionResponse});
        if (card) {
          card.classList.add('home-spotlight');
          const cardLayer = document.createElement('span');
          cardLayer.className = 'home-spotlight-layer';
          cardLayer.setAttribute('aria-hidden', 'true');
          card.append(cardLayer);
          follow(card, {xProperty: '--card-mouse-x', yProperty: '--card-mouse-y', stateClass: 'is-pointer-inside', response: cardResponse});
        }
      }

      for (const card of extraCards) {
        card.classList.add('home-spotlight');
        const layer = document.createElement('span');
        layer.className = 'home-spotlight-layer';
        layer.setAttribute('aria-hidden', 'true');
        card.append(layer);
        follow(card, {xProperty: '--card-mouse-x', yProperty: '--card-mouse-y', stateClass: 'is-pointer-inside', response: .12});
      }

      const resetAll = () => resets.forEach(reset => reset());
      listen(window, 'hashchange', resetAll);
      listen(document, 'visibilitychange', () => { if (document.hidden) resetAll(); });
      listen(reduced, 'change', resetAll);
      listen(fine, 'change', resetAll);
    }

    function setupRoute() {
      const wrap = home.querySelector('.learning-route-wrap');
      const svg = home.querySelector('.learning-route-map');
      const center = home.querySelector('.route-road-center');
      const stops = [...home.querySelectorAll('.route-stop')];
      if (!wrap || !svg || !center || !stops.length) return {update() {}};

      wrap.classList.add('route-motion-ready');
      const pathDuration = 1800;
      const totalLength = center.getTotalLength();
      const samples = Array.from({length: 501}, (_, index) => center.getPointAtLength(totalLength * index / 500));
      const progressAt = (x, y) => {
        let nearest = 0, distance = Infinity;
        samples.forEach((point, index) => {
          const next = (point.x - x) ** 2 + (point.y - y) ** 2;
          if (next < distance) { distance = next; nearest = index; }
        });
        return nearest / 500;
      };
      const stepProgress = stops.map((stop, index) => {
        const x = 100 + index * 200;
        const y = parseFloat(stop.style.getPropertyValue('--dot-y')) / 100 * 420;
        return progressAt(x, y);
      });
      svg.querySelectorAll('.route-road-edge, .route-road-center').forEach(path => path.setAttribute('pathLength', '1'));
      stops.forEach((stop, index) => {
        stop.dataset.step = String(index);
        stop.style.setProperty('--step-delay', `${stepProgress[index] * pathDuration}ms`);
        const card = stop.querySelector('.route-card');
        card.dataset.routeLink = String(index);
        const node = document.createElement('a');
        node.className = 'route-node';
        node.dataset.routeLink = String(index);
        node.href = card.getAttribute('href');
        node.setAttribute('aria-label', card.getAttribute('aria-label') || card.querySelector('h3').textContent);
        stop.append(node);
      });

      const svgNS = 'http://www.w3.org/2000/svg';
      const defs = document.createElementNS(svgNS, 'defs');
      defs.innerHTML = `
        <linearGradient id="homeRouteActiveGradient" gradientUnits="userSpaceOnUse" x1="100" y1="0" x2="1100" y2="0">
          <stop offset="0" stop-color="#747DE8"></stop><stop offset="1" stop-color="#CBB0F9"></stop>
        </linearGradient>
        <linearGradient id="homeRouteFlowGradient" gradientUnits="userSpaceOnUse" x1="100" y1="0" x2="1100" y2="0">
          <stop offset="0" stop-color="#747DE8" stop-opacity="0"></stop>
          <stop offset=".58" stop-color="#747DE8"></stop>
          <stop offset="1" stop-color="#CBB0F9"></stop>
        </linearGradient>
        <linearGradient id="homeRouteCreekGradient" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="220" y2="0" spreadMethod="repeat">
          <stop offset="0" stop-color="#8edbff" stop-opacity="0"></stop>
          <stop offset=".22" stop-color="#8edbff" stop-opacity="0"></stop>
          <stop offset=".52" stop-color="#dff7ff" stop-opacity=".95"></stop>
          <stop offset=".76" stop-color="#8edbff" stop-opacity=".18"></stop>
          <stop offset="1" stop-color="#8edbff" stop-opacity="0"></stop>
          <animateTransform id="homeRouteCreekMotion" attributeName="gradientTransform" type="translate" from="0 0" to="220 0" dur="2600ms" repeatCount="indefinite" begin="indefinite"></animateTransform>
        </linearGradient>`;

      svg.prepend(defs);
      const creekMotion = defs.querySelector('#homeRouteCreekMotion');
      function path(className) {
        const element = document.createElementNS(svgNS, 'path');
        element.setAttribute('class', className);
        element.setAttribute('d', center.getAttribute('d'));
        element.setAttribute('pathLength', '1');
        center.after(element);
        return element;
      }
      const progress = path('route-progress');
      const flow = path('route-flow');
      const creek = path('route-creek');
      progress.after(creek);
      const stones = [...svg.querySelectorAll('.route-footprints ellipse')].map(ellipse => {
        const progress = progressAt(Number(ellipse.getAttribute('cx')), Number(ellipse.getAttribute('cy')));
        ellipse.style.transitionDelay = `${progress * pathDuration}ms`;
        ellipse.style.setProperty('--creek-delay', `${-(1 - progress) * 2400}ms`);
        return {element: ellipse, progress};
      });
      const nodes = stops.map(stop => stop.querySelector('.route-node'));
      let activeStep = null;
      let entered = false;
      let visible = false;
      let routeOnScreen = false;
      let flowTimer = 0;
      let focusFrame = 0;
      let passTimers = [];

      function syncCreek() {
        const running = activeStep !== null && activeStep > 0 && routeOnScreen &&
          !home.hidden && !document.hidden && !reduced.matches && !narrowRoute.matches;
        const limit = running ? stepProgress[activeStep] : 0;
        const wasRunning = wrap.classList.contains('has-creek');
        wrap.classList.toggle('has-creek', running);
        if (running && !wasRunning) creekMotion.beginElement();
        if (!running && wasRunning) creekMotion.endElement();
        stones.forEach(stone => stone.element.classList.toggle('is-streaming', running && stone.progress < limit));
        if (running) {
          const points = samples.slice(0, Math.ceil(limit * 500));
          points.push(center.getPointAtLength(totalLength * limit));
          creek.setAttribute('d', points.map((point, index) => `${index ? 'L' : 'M'}${point.x},${point.y}`).join(' '));
        }
      }

      function stopFlow() {
        clearTimeout(flowTimer);
        flowTimer = 0;
        passTimers.forEach(timer => clearTimeout(timer));
        passTimers = [];
        flow.classList.remove('is-flowing');
        nodes.forEach(node => node.classList.remove('is-flow-passing'));
      }

      function canFlow() {
        return entered && visible && activeStep === null && !home.hidden && !document.hidden && !reduced.matches && !narrowRoute.matches;
      }

      function scheduleFlow(delay = 10000) {
        clearTimeout(flowTimer);
        flowTimer = 0;
        if (!canFlow() || flow.classList.contains('is-flowing')) return;
        flowTimer = setTimeout(startFlow, delay);
      }

      function startFlow() {
        flowTimer = 0;
        if (!canFlow()) return;
        flow.classList.add('is-flowing');
        nodes.forEach((node, index) => {
          passTimers.push(setTimeout(() => {
            if (!flow.classList.contains('is-flowing')) return;
            node.classList.add('is-flow-passing');
            passTimers.push(setTimeout(() => node.classList.remove('is-flow-passing'), 420));
          }, Math.max(0, stepProgress[index] * 3600 - 160)));
        });
      }

      function setActive(index) {
        if (activeStep === index) return;
        activeStep = index;
        if (index !== null) wrap.classList.add('entry-complete');
        wrap.classList.toggle('has-active', index !== null);
        wrap.classList.toggle('is-finish-active', index === stops.length - 1);
        stops.forEach((stop, stopIndex) => stop.classList.toggle('is-active', stopIndex === index));
        progress.style.strokeDashoffset = index === null ? '1' : String(1 - stepProgress[index]);
        syncCreek();
        if (index === null) scheduleFlow();
        else stopFlow();
      }

      function clearActive() {
        const focused = document.activeElement instanceof Element ? document.activeElement.closest('[data-route-link]') : null;
        setActive(focused && wrap.contains(focused) ? Number(focused.dataset.routeLink) : null);
      }

      for (const link of wrap.querySelectorAll('[data-route-link]')) {
        listen(link, 'pointerenter', event => {
          if (event.pointerType === 'mouse' && fine.matches) setActive(Number(link.dataset.routeLink));
        }, {passive: true});
        listen(link, 'pointerleave', clearActive, {passive: true});
      }
      listen(wrap, 'focusin', event => {
        const link = event.target instanceof Element ? event.target.closest('[data-route-link]') : null;
        if (link) setActive(Number(link.dataset.routeLink));
      });
      listen(wrap, 'focusout', () => {
        cancelAnimationFrame(focusFrame);
        focusFrame = requestAnimationFrame(clearActive);
      });
      listen(flow, 'animationend', () => {
        stopFlow();
        scheduleFlow();
      });
      const observer = observe(new IntersectionObserver(([entry]) => {
        visible = entry.intersectionRatio >= .45;
        routeOnScreen = entry.isIntersecting;
        syncCreek();
        if (visible && !entered) {
          entered = true;
          wrap.classList.add('has-entered');
        }
        if (visible) scheduleFlow(entered ? 2600 : 10000);
        else stopFlow();
      }, {threshold: [.05, .45]}));
      observer.observe(wrap);
      listen(document, 'visibilitychange', () => {
        syncCreek();
        document.hidden ? stopFlow() : scheduleFlow();
      });
      listen(window, 'hashchange', () => {
        if (home.hidden) {
          setActive(null);
          stopFlow();
        } else scheduleFlow();
        syncCreek();
      });
      listen(reduced, 'change', () => { syncCreek(); reduced.matches ? stopFlow() : scheduleFlow(); });
      listen(narrowRoute, 'change', () => { syncCreek(); narrowRoute.matches ? stopFlow() : scheduleFlow(); });
      cleanups.push(() => {
        stopFlow();
        cancelAnimationFrame(focusFrame);
      });
      return {update() {}};
    }

    function setupEvidenceDepth() {
      const art = home.querySelector('.evidence-art');
      const paper = art?.querySelector('.excerpt-paper');
      const citation = art?.querySelector('.citation-float');
      const anchor = art?.querySelector('.evidence-anchor-dot');
      const tether = art?.querySelector('.evidence-tether');
      if (!paper || !citation || !anchor || !tether) return {update() {}};
      let frame = 0, until = 0, inView = false, eligible = false;
      let startTimer = 0, finishTimer = 0;
      art.classList.add('depth-ready');

      function update() {
        if (home.hidden || !art.clientWidth) return;
        art.style.setProperty('--evidence-paper-width', `${paper.offsetWidth}px`);
        art.style.setProperty('--evidence-paper-height', `${paper.offsetHeight}px`);
        tether.setAttribute('viewBox', `0 0 ${art.clientWidth} ${art.clientHeight}`);
        const origin = art.getBoundingClientRect(), from = citation.getBoundingClientRect(), to = anchor.getBoundingClientRect();
        const x1 = from.left + from.width * .3 - origin.left, y1 = from.top + 2 - origin.top;
        const x2 = to.left + to.width / 2 - origin.left, y2 = to.top + to.height / 2 - origin.top;
        tether.querySelector('path').setAttribute('d', `M${x1},${y1} C${Math.min(x1,x2)-46},${y1-60} ${x2-65},${y2+12} ${x2},${y2}`);
      }
      function tick(now) {
        frame = 0;
        if (document.hidden) return;
        update();
        if (now < until) frame = requestAnimationFrame(tick);
      }
      function enter() {
        if (art.classList.contains('is-stacked')) return;
        art.classList.add('is-stacked');
        if (!reduced.matches) {
          art.classList.add('is-unfolding');
          finishTimer = setTimeout(() => art.classList.remove('is-unfolding'), 2500);
        }
        until = performance.now() + 2800;
        if (!frame) frame = requestAnimationFrame(tick);
      }
      function clearTimers() {
        clearTimeout(startTimer);
        clearTimeout(finishTimer);
        startTimer = finishTimer = 0;
      }
      function resetStack() {
        clearTimers();
        cancelAnimationFrame(frame);
        frame = 0;
        art.classList.remove('is-stacked', 'is-unfolding');
      }
      if ('IntersectionObserver' in window && !reduced.matches) {
        const observer = observe(new IntersectionObserver(([entry]) => {
          inView = entry.isIntersecting;
          art.classList.toggle('is-depth-visible', inView && !document.hidden);
          const threshold = Math.min(.65, innerHeight / art.clientHeight * .75);
          eligible = entry.intersectionRatio >= threshold;
          if (!inView && !reduced.matches) resetStack();
          else if (eligible && !startTimer && !art.classList.contains('is-stacked')) {
            // Wait until the reader has arrived, rather than unfolding while
            // the section merely passes through the bottom of the viewport.
            startTimer = setTimeout(() => {
              startTimer = 0;
              if (eligible && !document.hidden) enter();
            }, 280);
          } else if (!eligible) {
            clearTimeout(startTimer);
            startTimer = 0;
          }
        }, {threshold: [0, .35, .5, .65]}));
        observer.observe(art);
      } else enter();
      if ('ResizeObserver' in window) {
        const resize = observe(new ResizeObserver(update));
        [art, paper, citation].forEach(element => resize.observe(element));
      }
      listen(reduced, 'change', () => {
        if (reduced.matches) {
          clearTimers();
          art.classList.remove('is-unfolding');
          enter();
        }
        update();
      });
      listen(document, 'visibilitychange', () => {
        art.classList.toggle('is-depth-visible', inView && !document.hidden);
        if (!document.hidden) {
          if (eligible && !art.classList.contains('is-stacked')) enter();
          update();
        }
      });
      cleanups.push(() => { clearTimers(); cancelAnimationFrame(frame); });
      update();
      return {update};
    }

    function setupParallax() {
      const section = home.querySelector('.evidence-section');
      const paper = home.querySelector('.excerpt-paper');
      const citation = home.querySelector('.citation-float');
      const orbit = home.querySelector('.evidence-halo');
      if (!section || !paper || !citation || !orbit) return {update() {}};

      function reset() {
        paper.style.transform = '';
        citation.style.transform = '';
        orbit.style.transform = '';
      }

      function update() {
        if (reduced.matches || innerWidth <= 800 || home.hidden) {
          reset();
          return;
        }
        const rect = section.getBoundingClientRect();
        if (rect.bottom < 0 || rect.top > innerHeight) {
          reset();
          return;
        }
        const progress = (innerHeight / 2 - (rect.top + rect.height / 2)) / (innerHeight + rect.height);
        paper.style.transform = `translate3d(0, ${progress * 12}px, 0) rotate(2deg)`;
        citation.style.transform = `translate3d(0, ${progress * 24}px, 0) rotate(-3deg)`;
          orbit.style.transform = `translate3d(0, ${progress * 8}px, 0)`;
      }

      listen(reduced, 'change', update);
      cleanups.push(reset);
      return {update};
    }

    setupReveals();
    const navigation = setupNavigation();
    setupSpotlights();
    setupRoute();
    const parallax = setupParallax();
    const evidenceDepth = setupEvidenceDepth();

    function requestScrollUpdate() {
      if (scrollFrame) return;
      scrollFrame = requestAnimationFrame(() => {
        scrollFrame = 0;
        if (document.hidden || home.hidden) return;
        navigation.update();
        parallax.update();
        evidenceDepth.update();
      });
    }

    listen(window, 'scroll', requestScrollUpdate, {passive: true});
    listen(window, 'resize', requestScrollUpdate, {passive: true});
    listen(document, 'visibilitychange', () => { if (!document.hidden) requestScrollUpdate(); });
    requestScrollUpdate();

    listen(window, 'pagehide', event => {
      if (event.persisted) return;
      abort.abort();
      observers.forEach(observer => observer.disconnect());
      cleanups.forEach(cleanup => cleanup());
      cancelAnimationFrame(scrollFrame);
    });
  });
})();
