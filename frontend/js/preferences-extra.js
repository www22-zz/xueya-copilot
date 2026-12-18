/* Expand the settings dialog with local appearance, reading and interaction controls. */
(() => {
  "use strict";
  const dialog = document.querySelector("#appSettingsDialog");
  if (!dialog || dialog.dataset.settingsExtra === "true") return;
  dialog.dataset.settingsExtra = "true";
  const tabs = dialog.querySelector(".settings-layout > nav");
  const content = dialog.querySelector(".settings-content");
  if (!tabs || !content) return;
  const STORAGE_READER = "xueya-reader-defaults";
  const READER_DEFAULTS = { font: 16, line: 1.8, measure: 37, spacing: 0 };
  const READER_LIMITS = { font: [14, 22, 0], line: [1.5, 2.2, 1], measure: [30, 40, 0], spacing: [-0.02, 0.1, 2] };
  let reader = Object.assign({}, READER_DEFAULTS);
  // Rebuild the side navigation while keeping the legacy "general" key for appearance.
  tabs.innerHTML = [
    ["general", "外观"],
    ["reading", "阅读"],
    ["interaction", "交互"],
    ["account", "账号"],
    ["services", "服务"],
  ].map(([key, label]) => {
    const current = key === "general" ? ' aria-current="page"' : "";
    return '<button type="button" data-settings-tab="' + key + '"' + current + ">" + label + "</button>";
  }).join("");
  const heading = dialog.querySelector(".settings-heading");
  if (heading && !heading.querySelector(".settings-heading-copy")) {
    const title = heading.querySelector("h2");
    const wrap = document.createElement("div");
    wrap.className = "settings-heading-copy";
    heading.insertBefore(wrap, heading.firstChild);
    if (title) wrap.appendChild(title);
    const copy = document.createElement("p");
    copy.textContent = "按你的习惯调整外观、阅读与操作反馈。";
    wrap.appendChild(copy);
  }
  const themeNote = dialog.querySelector(".xy-theme-note");
  if (themeNote) themeNote.textContent = "主题未登录也能切换，立即生效并保存在这台设备上；只改变颜色，不影响学习进度。";
  function clampReader(key, value) {
    const range = READER_LIMITS[key] || READER_LIMITS.font;
    const fallback = READER_DEFAULTS[key];
    let number = Number(value);
    if (!isFinite(number)) number = fallback;
    number = Math.max(range[0], Math.min(range[1], number));
    const factor = Math.pow(10, range[2] || 0);
    return Math.round(number * factor) / factor;
  }
  function readJson(key) {
    try { return JSON.parse(localStorage.getItem(key) || "null") || null; } catch (error) { return null; }
  }
  function readerScopedKey() {
    try { return window.XueyaDataKey ? window.XueyaDataKey("course-reader-settings") : "course-reader-settings"; } catch (error) { return "course-reader-settings"; }
  }
  function writeJson(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (error) { /* optional persistence */ }
  }
  function readReader() {
    const keyList = ["font", "line", "measure", "spacing"];
    const defaultsSaved = readJson(STORAGE_READER) || {};
    const scopedSaved = readJson(readerScopedKey()) || {};
    const prefs = {};
    keyList.forEach((key) => {
      let value = scopedSaved[key];
      if (value === undefined || value === null) value = defaultsSaved[key];
      if (value === undefined || value === null) value = READER_DEFAULTS[key];
      prefs[key] = clampReader(key, value);
    });
    return prefs;
  }
  function saveReader(prefs) {
    const payload = {
      font: clampReader("font", prefs.font),
      line: clampReader("line", prefs.line),
      measure: clampReader("measure", prefs.measure),
      spacing: clampReader("spacing", prefs.spacing),
    };
    writeJson(STORAGE_READER, payload);
    writeJson(readerScopedKey(), payload);
    return payload;
  }
  function readerValueText(key, value) {
    if (key === "font") return value + " px";
    if (key === "line") return Number(value).toFixed(1) + " 倍";
    if (key === "measure") return value + " 字";
    return String(value);
  }
  function optionText(key, value) {
    if (key === "line") return Number(value).toFixed(1);
    return String(value);
  }
  function segmentRow(key, title, hint, options) {
    const buttons = options.map((value) => '<button type="button" data-reader-pref="' + key + '" data-value="' + value + '" aria-pressed="false">' + optionText(key, value) + "</button>").join("");
    return '<div class="pref-row"><div class="pref-row-copy"><strong>' + title + '</strong><small>' + hint + ' · <span class="pref-row-value" data-reader-value="' + key + '">' + readerValueText(key, READER_DEFAULTS[key]) + '</span></small></div><div class="pref-segmented" role="group" aria-label="' + title + '">' + buttons + "</div></div>";
  }
  const readingHtml =
    '<section data-settings-panel="reading" hidden>' +
      '<div class="pref-head"><div><h3>阅读排版</h3><p>先调成读起来最舒服的样子，进入文章后还可以继续微调。</p></div></div>' +
      '<div class="pref-reader-preview" aria-label="阅读排版预览">' +
        '<span class="pref-preview-kicker">阅读预览 · 数据结构</span>' +
        '<strong>3.3　栈的应用：括号匹配</strong>' +
        '<p data-reader-preview-text>栈是一种只允许在一端进行插入和删除的线性表。扫描表达式时，遇到左括号就把它压入栈中；遇到右括号，就检查栈顶是否为与之匹配的左括号。这样，括号的嵌套与配对都能被准确地检验。</p>' +
      '</div>' +
      '<div class="pref-rows">' +
        segmentRow("font", "字号", "正文大小", [15, 16, 18, 20]) +
        segmentRow("line", "行距", "段内每一行的高度", [1.6, 1.8, 2.0]) +
        segmentRow("measure", "每行字数", "一行大约容纳的汉字数", [34, 37, 40]) +
      '</div>' +
      '<p class="pref-note">这些默认值会用于阅读页；阅读页右上角的排版面板里也可以随时微调。偏好保存在这台设备上。</p>' +
    '</section>';
  const interactionHtml =
    '<section data-settings-panel="interaction" hidden>' +
      '<div class="pref-head"><div><h3>交互与动态</h3><p>按自己的节奏来：喜欢有回应，就保留点击反馈；容易分心，就减少动态效果。</p></div></div>' +
      '<div class="pref-toggle-list">' +
        '<div class="pref-toggle-row">' +
          '<div class="pref-toggle-copy"><strong>点击反馈</strong><span>点击按钮和题目选项时，泛起一圈轻轻的光。</span><small data-clickfx-paused hidden>「减少动态效果」开启期间，点击反馈会暂停。</small></div>' +
          '<button type="button" class="xy-follow pref-switch" role="switch" aria-checked="true" aria-label="点击反馈" data-clickfx-switch><span class="xy-follow-track" aria-hidden="true"><i></i></span></button>' +
        '</div>' +
        '<div class="pref-toggle-row">' +
          '<div class="pref-toggle-copy"><strong>减少动态效果</strong><span>收起装饰性动画与过渡，让阅读和操作更稳。</span><small data-motion-system hidden>系统已开启「减少动态效果」，这里已自动遵循。</small></div>' +
          '<button type="button" class="xy-follow pref-switch" role="switch" aria-checked="false" aria-label="减少动态效果" data-motion-switch><span class="xy-follow-track" aria-hidden="true"><i></i></span></button>' +
        '</div>' +
      '</div>' +
      '<p class="pref-note">点击反馈只在学习空间和书本页出现，首页不会被打扰。偏好保存在这台设备上。</p>' +
    '</section>';
  const generalPanel = content.querySelector('[data-settings-panel="general"]');
  if (generalPanel) generalPanel.insertAdjacentHTML("afterend", readingHtml + interactionHtml);
  else content.insertAdjacentHTML("afterbegin", readingHtml + interactionHtml);
  function isAuthenticated() {
    try { return !!(window.XueyaAccount && typeof window.XueyaAccount.isAuthenticated === "function" && window.XueyaAccount.isAuthenticated()); } catch (error) { return false; }
  }
  function syncAccountTabs() {
    const visible = isAuthenticated();
    tabs.querySelectorAll('[data-settings-tab="account"], [data-settings-tab="services"]').forEach((tab) => { tab.hidden = !visible; });
  }
  function activateTab(key) {
    let target = tabs.querySelector('[data-settings-tab="' + key + '"]');
    if (!target || target.hidden) target = tabs.querySelector('[data-settings-tab="general"]');
    if (!target) return;
    const name = target.getAttribute("data-settings-tab");
    dialog.querySelectorAll("[data-settings-panel]").forEach((panel) => { panel.hidden = panel.getAttribute("data-settings-panel") !== name; });
    tabs.querySelectorAll("[data-settings-tab]").forEach((tab) => { if (tab === target) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current"); });
  }
  function paintReader() {
    const previewText = dialog.querySelector("[data-reader-preview-text]");
    if (previewText) {
      previewText.style.fontSize = reader.font + "px";
      previewText.style.lineHeight = String(reader.line);
      previewText.style.letterSpacing = reader.spacing + "em";
      previewText.style.maxWidth = "min(100%, " + reader.measure + "em)";
    }
    dialog.querySelectorAll("[data-reader-value]").forEach((item) => {
      const key = item.getAttribute("data-reader-value");
      if (Object.prototype.hasOwnProperty.call(reader, key)) item.textContent = readerValueText(key, reader[key]);
    });
    dialog.querySelectorAll("[data-reader-pref]").forEach((button) => {
      const key = button.getAttribute("data-reader-pref");
      const value = Number(button.getAttribute("data-value"));
      button.setAttribute("aria-pressed", Number(reader[key]) === value ? "true" : "false");
    });
  }
  function syncComfort() {
    const motion = window.XueyaMotionPrefs;
    const choice = motion ? motion.getChoice() : "full";
    const system = motion ? motion.systemReduced() === true : false;
    const effective = motion ? motion.isReduced() === true : false;
    const motionSwitch = dialog.querySelector("[data-motion-switch]");
    if (motionSwitch) {
      motionSwitch.setAttribute("aria-checked", choice === "reduce" || system ? "true" : "false");
      motionSwitch.disabled = system;
    }
    const systemNote = dialog.querySelector("[data-motion-system]");
    if (systemNote) systemNote.hidden = !system;
    const clickSwitch = dialog.querySelector("[data-clickfx-switch]");
    const clickEnabled = !!(window.XueyaClickFx && window.XueyaClickFx.userEnabled !== false);
    if (clickSwitch) {
      clickSwitch.setAttribute("aria-checked", clickEnabled ? "true" : "false");
      clickSwitch.disabled = effective;
    }
    const pausedNote = dialog.querySelector("[data-clickfx-paused]");
    if (pausedNote) pausedNote.hidden = !effective;
  }
  function refreshContents() {
    reader = readReader();
    paintReader();
    syncComfort();
    syncAccountTabs();
    const active = tabs.querySelector('[data-settings-tab][aria-current="page"]');
    if (active && active.hidden) activateTab("general");
  }
  function refreshAccount() {
    if (window.XueyaAccount && typeof window.XueyaAccount.refresh === "function") {
      try {
        const pending = window.XueyaAccount.refresh();
        if (pending && typeof pending.catch === "function") pending.catch(function () {});
      } catch (error) { /* account refresh is best effort */ }
    }
  }
  function open(tabKey) {
    refreshAccount();
    syncAccountTabs();
    let key = !tabKey || tabKey === "appearance" ? "general" : tabKey;
    const target = tabs.querySelector('[data-settings-tab="' + key + '"]');
    if (!target || target.hidden) key = "general";
    if (!dialog.open) dialog.showModal();
    activateTab(key);
    refreshContents();
    if (window.XueyaThemes && typeof window.XueyaThemes.sync === "function") window.XueyaThemes.sync();
  }
  dialog.addEventListener("click", (event) => {
    if (event.target.closest('[data-settings-tab="account"]')) refreshAccount();
    const readerButton = event.target.closest("[data-reader-pref]");
    if (readerButton) {
      const key = readerButton.getAttribute("data-reader-pref");
      const value = Number(readerButton.getAttribute("data-value"));
      if (key && isFinite(value)) {
        const next = saveReader(Object.assign({}, reader, { [key]: value }));
        reader = next;
        paintReader();
        try { window.dispatchEvent(new CustomEvent("xueya:reader-settings", { detail: next })); } catch (error) { /* ignore */ }
      }
      return;
    }
    const clickSwitch = event.target.closest("[data-clickfx-switch]");
    if (clickSwitch && !clickSwitch.disabled) {
      const nextEnabled = clickSwitch.getAttribute("aria-checked") !== "true";
      if (window.XueyaClickFx && typeof window.XueyaClickFx.setEnabled === "function") window.XueyaClickFx.setEnabled(nextEnabled);
      syncComfort();
      return;
    }
    const motionSwitch = event.target.closest("[data-motion-switch]");
    if (motionSwitch && !motionSwitch.disabled) {
      const nextChoice = window.XueyaMotionPrefs && window.XueyaMotionPrefs.getChoice() === "reduce" ? "full" : "reduce";
      if (window.XueyaMotionPrefs) window.XueyaMotionPrefs.setChoice(nextChoice);
      syncComfort();
    }
  });
  dialog.addEventListener("toggle", () => {
    if (!dialog.open) return;
    refreshAccount();
    refreshContents();
    if (window.XueyaThemes && typeof window.XueyaThemes.sync === "function") window.XueyaThemes.sync();
  });
  window.addEventListener("xueya:accountstatus", () => {
    syncAccountTabs();
    const active = tabs.querySelector('[data-settings-tab][aria-current="page"]');
    if (active && active.hidden) activateTab("general");
  });
  window.addEventListener("xueya:motionchange", () => { syncComfort(); });
  document.addEventListener("click", (event) => {
    const opener = event.target && event.target.closest ? event.target.closest("[data-open-settings], [data-open-appearance]") : null;
    if (!opener) return;
    event.preventDefault();
    open("general");
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const target = event.target;
    if (!target || !target.closest) return;
    const opener = target.closest("[data-open-settings], [data-open-appearance]");
    if (!opener) return;
    if (opener.tagName === "BUTTON" || opener.tagName === "A") return;
    event.preventDefault();
    open("general");
  });
  const api = window.XueyaPreferences || {};
  api.open = open;
  api.refresh = refreshContents;
  window.XueyaPreferences = api;
})();
