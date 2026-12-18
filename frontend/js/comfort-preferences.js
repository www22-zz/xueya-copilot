/* Local motion preference: a user switch layered over the system reduced-motion setting. */
(() => {
  'use strict';
  const STORAGE_KEY = 'xueya-motion';
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function getChoice() {
    try { return localStorage.getItem(STORAGE_KEY) === 'reduce' ? 'reduce' : 'full'; } catch (error) { return 'full'; }
  }
  function systemReduced() { return !!(media && media.matches); }
  function isReduced() { return getChoice() === 'reduce' || systemReduced(); }
  function notify() {
    try {
      window.dispatchEvent(new CustomEvent('xueya:motionchange', { detail: { reduced: isReduced(), choice: getChoice(), system: systemReduced() } }));
    } catch (error) { /* older engines without CustomEvent constructor can ignore the notification */ }
  }
  function apply() { root.dataset.motion = isReduced() ? 'reduce' : 'full'; }
  function setChoice(choice) {
    const next = choice === 'reduce' ? 'reduce' : 'full';
    const before = isReduced();
    try { localStorage.setItem(STORAGE_KEY, next); } catch (error) { /* optional persistence */ }
    apply();
    if (before !== isReduced()) notify();
    return next;
  }
  if (media) {
    const onChange = () => { apply(); notify(); };
    if (media.addEventListener) media.addEventListener('change', onChange);
    else if (media.addListener) media.addListener(onChange);
  }
  apply();
  window.XueyaMotionPrefs = {
    getChoice,
    setChoice,
    isReduced,
    systemReduced,
    get reduced() { return isReduced(); },
  };
})();
