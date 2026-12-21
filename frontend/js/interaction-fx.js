/* Theme-aware pointer/click burst for the learning workspace and book pages. */
(() => {
  'use strict';
  if (window.XueyaClickFx) return;
  const STORAGE_KEY = 'xueya-click-fx';
  const reduceMotion = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  let optedOut = false;
  try { optedOut = localStorage.getItem(STORAGE_KEY) === 'off'; } catch {}
  let canvas = null;
  let ctx = null;
  let width = 0;
  let height = 0;
  let particles = [];
  let raf = 0;
  let lastTime = 0;
  let touchStart = null;
  const TAU = Math.PI * 2;
  /** 只在学习空间或书本页响应，首页、登录门和开场动画不触发 */
  function isActive() {
    if (document.visibilityState === 'hidden') return false;
    const space = document.getElementById('spacePage');
    if (space && !space.hidden) return true;
    return document.body?.classList.contains('book-page') &&
      !document.documentElement.classList.contains('book-opening-pending');
  }
  function isEnabled() {
    return !optedOut && !(reduceMotion && reduceMotion.matches) &&
      document.documentElement.dataset.motion !== 'reduce';
  }
  /** 把主题 token（#rrggbb 或 rgb()）转成带透明度的颜色，渐变边缘才不带黑边 */
  function withAlpha(color, alpha) {
    const value = String(color || '').trim();
    const hex = value.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
    if (hex) {
      let h = hex[1];
      if (h.length === 3) h = h.split('').map((ch) => ch + ch).join('');
      const n = parseInt(h, 16);
      return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + alpha + ')';
    }
    const rgb = value.match(/^rgba?\(([^)]+)\)/i);
    if (rgb) {
      const parts = rgb[1].split(/[\s,\/]+/).filter(Boolean).slice(0, 3).map(Number);
      if (parts.length === 3 && parts.every((n) => Number.isFinite(n))) {
        return 'rgba(' + parts[0] + ',' + parts[1] + ',' + parts[2] + ',' + alpha + ')';
      }
    }
    return value;
  }
  function readToken(name, fallback) {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }
  function ensureCanvas() {
    if (canvas) return;
    const style = document.createElement('style');
    style.textContent = '.xueya-click-fx{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:9998;display:block}';
    document.head.appendChild(style);
    canvas = document.createElement('canvas');
    canvas.className = 'xueya-click-fx';
    canvas.setAttribute('aria-hidden', 'true');
    document.body.appendChild(canvas);
    ctx = canvas.getContext('2d');
    resize();
    window.addEventListener('resize', resize, { passive: true });
  }
  function resize() {
    if (!canvas || !ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.max(1, Math.round(width * dpr));
    canvas.height = Math.max(1, Math.round(height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function ease(k) {
    return 1 - Math.pow(1 - k, 2.4);
  }
  function addParticles(x, y) {
    ensureCanvas();
    if (canvas.width !== Math.round(width * Math.min(window.devicePixelRatio || 1, 2)) ||
        canvas.height !== Math.round(height * Math.min(window.devicePixelRatio || 1, 2))) resize();
    const dark = document.documentElement.dataset.theme === 'dark';
    const accent = readToken('--tp-accent', dark ? '#c9b8ff' : '#5b57c9');
    const secondary = readToken('--tp-success', dark ? '#7bd3b6' : '#2f6f62');
    const baseAngle = Math.random() * TAU;
    particles.push({ kind: 'flash', x, y, life: 200, t: 0, radius: 20, color: dark ? '#ffffff' : accent, alpha: dark ? 0.95 : 0.55, add: dark });
    particles.push({ kind: 'core', x, y, life: 280, t: 0, radius: 30, color: accent, alpha: dark ? 0.85 : 0.58, add: dark });
    particles.push({ kind: 'ring', x, y, life: 560, t: 0, r0: 5, r1: 52, lineWidth: 2.2, color: accent, alpha: dark ? 0.82 : 0.62, add: dark });
    particles.push({ kind: 'ring', x, y, life: 720, t: 0, r0: 5, r1: 86, lineWidth: 1.4, color: accent, alpha: dark ? 0.42 : 0.3, add: dark });
    for (let i = 0; i < 5; i += 1) {
      particles.push({ kind: 'tri', x, y, life: 600 + i * 10, t: 0, angle: baseAngle + i * TAU / 5, r0: 10, r1: 44 + i * 6, size: dark ? 5.5 : 4.5, color: i % 2 ? secondary : accent, alpha: dark ? 0.75 : 0.55, add: dark });
    }
    if (!raf) {
      lastTime = 0;
      raf = requestAnimationFrame(frame);
    }
  }
  function drawParticle(p) {
    const k = Math.min(1, p.t / p.life);
    const e = ease(k);
    const fade = (1 - k) * (1 - k);
    ctx.save();
    ctx.globalAlpha = p.alpha * fade;
    ctx.globalCompositeOperation = p.add ? 'lighter' : 'source-over';
    if (p.kind === 'flash' || p.kind === 'core') {
      const radius = p.radius * (0.55 + 0.75 * e);
      const gradient = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, radius);
      gradient.addColorStop(0, withAlpha(p.color, 1));
      gradient.addColorStop(1, withAlpha(p.color, 0));
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(p.x, p.y, radius, 0, TAU);
      ctx.fill();
    } else if (p.kind === 'ring') {
      ctx.strokeStyle = p.color;
      ctx.lineWidth = p.lineWidth * (1 - 0.35 * k);
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r0 + (p.r1 - p.r0) * e, 0, TAU);
      ctx.stroke();
    } else {
      const distance = p.r0 + (p.r1 - p.r0) * e;
      const size = p.size * (0.65 + 0.35 * e);
      ctx.translate(p.x + Math.cos(p.angle) * distance, p.y + Math.sin(p.angle) * distance);
      ctx.rotate(p.angle);
      ctx.fillStyle = p.color;
      ctx.beginPath();
      ctx.moveTo(size, 0);
      ctx.lineTo(-size * 0.8, size * 0.75);
      ctx.lineTo(-size * 0.8, -size * 0.75);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  }
  function frame(now) {
    const dt = lastTime ? Math.min(50, now - lastTime) : 16;
    lastTime = now;
    ctx.clearRect(0, 0, width, height);
    const alive = [];
    for (const p of particles) {
      p.t += dt;
      if (p.t < p.life) {
        drawParticle(p);
        alive.push(p);
      }
    }
    particles = alive;
    if (particles.length) {
      raf = requestAnimationFrame(frame);
    } else {
      raf = 0;
      lastTime = 0;
      ctx.clearRect(0, 0, width, height);
    }
  }
  function trigger(x, y) {
    if (!isEnabled() || !isActive() || !Number.isFinite(x) || !Number.isFinite(y)) return false;
    addParticles(x, y);
    return true;
  }
  function clear() {
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    lastTime = 0;
    particles = [];
    if (ctx) ctx.clearRect(0, 0, width, height);
  }
  function setEnabled(value) {
    optedOut = !value;
    try { localStorage.setItem(STORAGE_KEY, optedOut ? 'off' : 'on'); } catch {}
    if (optedOut) clear();
    return !optedOut;
  }
  document.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || !isEnabled() || !isActive()) return;
    const target = event.target instanceof Element ? event.target : null;
    if (target && target.closest('[data-no-click-fx]')) return;
    if (event.pointerType === 'touch') {
      touchStart = { id: event.pointerId, x: event.clientX, y: event.clientY };
      return;
    }
    addParticles(event.clientX, event.clientY);
  }, { capture: true, passive: true });
  window.addEventListener('pointerup', (event) => {
    if (!touchStart || event.pointerId !== touchStart.id) return;
    const start = touchStart;
    touchStart = null;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) <= 10) {
      trigger(event.clientX, event.clientY);
    }
  }, true);
  window.addEventListener('pointercancel', () => { touchStart = null; }, true);
  document.addEventListener('click', (event) => {
    if (event.detail !== 0) return;
    const target = event.target instanceof Element ? event.target.closest('button, a[href], [role="button"], summary, label') : null;
    if (!target || target.closest('[data-no-click-fx]')) return;
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    trigger(rect.left + rect.width / 2, rect.top + rect.height / 2);
  }, true);
  if (reduceMotion) {
    const onChange = () => { if (reduceMotion.matches) clear(); };
    if (reduceMotion.addEventListener) reduceMotion.addEventListener('change', onChange);
    else if (reduceMotion.addListener) reduceMotion.addListener(onChange);
  }
  window.addEventListener('xueya:motionchange', () => {
    if (document.documentElement.dataset.motion === 'reduce') clear();
  });
  window.addEventListener('hashchange', () => { if (!isActive()) clear(); });

  /* Chromatic refraction lens on the AI chat empty-state hero text */
  let activeRefract = null;
  function clearRefract() {
    if (activeRefract) {
      activeRefract.classList.remove('is-refracting');
      activeRefract = null;
    }
  }
  document.addEventListener('pointermove', (event) => {
    if (reduceMotion && reduceMotion.matches) { clearRefract(); return; }
    const target = event.target instanceof Element ? event.target.closest('[data-refract-hero]') : null;
    if (!target) { clearRefract(); return; }
    if (activeRefract && activeRefract !== target) activeRefract.classList.remove('is-refracting');
    activeRefract = target;
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    target.style.setProperty('--rx', (event.clientX - rect.left).toFixed(1) + 'px');
    target.style.setProperty('--ry', (event.clientY - rect.top).toFixed(1) + 'px');
    target.classList.add('is-refracting');
  }, { passive: true });
  document.addEventListener('pointerleave', clearRefract);
  window.addEventListener('blur', clearRefract);

  window.XueyaClickFx = {
    trigger,
    clear,
    setEnabled,
    active: isActive,
    get enabled() { return isEnabled(); },
    get userEnabled() { return !optedOut; },
  };
})();
