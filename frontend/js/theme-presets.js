/* 学涯预设主题：六套配色 + 跟随系统。只切换颜色变量，不改内容、进度与排版。 */
(() => {
"use strict";
const THEMES = [
  { slug: "night-study", name: "深夜书房", tags: ["默认", "夜间"], dark: true, bg: "#0D1626", surface: "#152238", accent: "#C9B8FF", text: "#ECEAE4", contrast: "15.1" },
  { slug: "warm-paper", name: "暖纸", tags: ["阅读", "柔和"], dark: false, bg: "#F5EFE3", surface: "#FBF7EE", accent: "#5B57C9", text: "#2B2B27", contrast: "12.4" },
  { slug: "clean-white", name: "明净白", tags: ["日间", "清透"], dark: false, bg: "#F7F8FA", surface: "#FFFFFF", accent: "#4F46B8", text: "#1F2733", contrast: "14.2" },
  { slug: "eye-green", name: "护眼绿", tags: ["护眼", "柔绿"], dark: false, bg: "#E6EEDF", surface: "#F3F8EE", accent: "#2F6A52", text: "#223125", contrast: "11.5" },
  { slug: "mist-blue", name: "晨雾蓝", tags: ["清爽", "晨间"], dark: false, bg: "#E8F0F9", surface: "#F7FAFD", accent: "#2F6BB0", text: "#1B2B3E", contrast: "12.5" },
  { slug: "night-lamp", name: "夜灯", tags: ["夜晚", "暖棕"], dark: true, bg: "#1A1512", surface: "#2A2019", accent: "#E5B36A", text: "#F2E9DC", contrast: "15.1" },
  { slug: "geek-black", name: "极客黑", tags: ["Linear", "曜石"], dark: true, bg: "#08090A", surface: "#111214", accent: "#F4F5F6", text: "#F7F8F8", contrast: "18.7" },
  { slug: "cobalt-dark", name: "深炭钴蓝", tags: ["工程", "钴蓝"], dark: true, bg: "#0F1115", surface: "#161A22", accent: "#4C8DFF", text: "#ECEFF4", contrast: "16.4" }
];
const BY_SLUG = Object.fromEntries(THEMES.map(theme => [theme.slug, theme]));
const LEGACY = { dark: "night-study", light: "clean-white", system: "system" };
const media = matchMedia("(prefers-color-scheme: dark)");
const state = { choice: "night-study", preset: "night-study" };
function normalize(value) {
  if (value === "system") return "system";
  if (BY_SLUG[value]) return value;
  return LEGACY[value] || "night-study";
}
function readChoice() {
  let saved = null;
  try { saved = localStorage.getItem("xueya-theme"); } catch {}
  return normalize(saved || window.XUEYA_INITIAL_PRESET || window.XUEYA_INITIAL_THEME || "night-study");
}
function resolve(choice) {
  if (choice === "system") return media.matches ? "night-study" : "clean-white";
  return BY_SLUG[choice] ? choice : "night-study";
}
function setThemeColor(color) {
  let meta = document.querySelector("meta[name=theme-color]");
  if (!meta) {
    meta = document.createElement("meta");
    meta.name = "theme-color";
    document.head.append(meta);
  }
  meta.setAttribute("content", color);
}
function syncUI(choice, slug) {
  document.querySelectorAll(".xy-theme-card[data-theme-preset]").forEach(card => {
    card.setAttribute("aria-pressed", String(choice === card.dataset.themePreset));
  });
  document.querySelectorAll("[data-theme-choice]").forEach(control => {
    if (control.hasAttribute("data-theme-preset")) return;
    const value = control.dataset.themeChoice;
    if (value === "system") {
      control.setAttribute("aria-checked", String(choice === "system"));
      control.setAttribute("aria-pressed", String(choice === "system"));
    } else {
      control.setAttribute("aria-pressed", String(choice === normalize(value)));
    }
  });
}
function applyTheme(value) {
  const choice = normalize(value == null ? readChoice() : value);
  const slug = resolve(choice);
  const theme = BY_SLUG[slug];
  const root = document.documentElement;
  state.choice = choice;
  state.preset = slug;
  root.dataset.themePreset = slug;
  root.dataset.theme = theme.dark ? "dark" : "light";
  root.style.colorScheme = root.dataset.theme;
  setThemeColor(theme.bg);
  try { localStorage.setItem("xueya-theme", choice); } catch {}
  syncUI(choice, slug);
  window.dispatchEvent(new CustomEvent("xueya:themechange", { detail: { choice, preset: slug, theme: root.dataset.theme } }));
  return { choice, preset: slug, theme: root.dataset.theme };
}
function initTheme() {
  applyTheme(readChoice());
  if (media.addEventListener) media.addEventListener("change", () => { if (state.choice === "system") applyTheme("system"); });
}
initTheme();
window.XueyaThemes = {
  list: THEMES,
  get: slug => BY_SLUG[slug] || null,
  normalize,
  resolve,
  getChoice: () => state.choice,
  getPreset: () => state.preset,
  applyTheme,
  sync: () => applyTheme(state.choice),
  media
};
})();