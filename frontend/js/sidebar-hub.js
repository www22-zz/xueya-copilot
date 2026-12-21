/* Sidebar learning hub: favorite knowledge points, today's plan tasks, recent-chat entry.
   Reads only existing workspace state and the existing /api/learning/space endpoints. */
(() => {
  'use strict';

  const CN_DATE = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' });
  const todayKey = () => CN_DATE.format(new Date());
  const escape = value => (window.XueyaRich?.escape ? window.XueyaRich.escape(String(value ?? '')) : String(value ?? ''));
  const FAVORITES_TTL = 45000;

  function create({ state, store, toast, platform }) {
    let plan = null;
    let planLoaded = false;
    let planFailed = false;
    let planAt = 0;
    let planRequest = null;
    /* Favorites card state: cached list, last sync time, expanded flag, failure flag
       and the in-flight request. The sidebar DOM is static, so the expanded state
       naturally survives view switches; only the list content is ever re-rendered. */
    const favorites = { list: [], at: 0, expanded: false, failed: false, request: null };

    const available = () => Boolean(platform?.available);

    /* ---------- Favorite knowledge points ---------- */

    function findFavorite(id) {
      return favorites.list.find(entry => String(entry.id) === String(id)) || null;
    }

    function favoriteContext(item) {
      const material = String(item.materialTitle ?? '');
      const theme = (Array.isArray(item.themePath) ? item.themePath : []).join(' / ');
      return theme ? material + ' · ' + theme : material;
    }

    function favoriteItemHtml(item) {
      const dead = item.available === false;
      const main =
        '<button type="button" class="sidebar-favorite-item" data-fav-id="' + escape(item.id) + '">' +
          '<span class="sidebar-favorite-copy">' +
            '<span class="sidebar-favorite-label">' + escape(item.label) + '</span>' +
            '<span class="sidebar-favorite-context">' + escape(favoriteContext(item)) + '</span>' +
            (dead ? '<span class="sidebar-favorite-dead">该知识点已不可用</span>' : '') +
          '</span>' +
        '</button>';
      if (!dead) return main;
      /* HTML forbids nesting a button inside a button, so the remove control sits
         beside the entry button inside one row. */
      return '<div class="sidebar-favorite-row">' + main +
        '<button type="button" class="sidebar-favorite-remove" aria-label="移除该收藏">移除</button>' +
        '</div>';
    }

    function renderFavorites() {
      const countNode = document.querySelector('#stitchFavoritesCount');
      if (countNode) countNode.textContent = favorites.list.length ? String(favorites.list.length) : '';
      const listNode = document.querySelector('#stitchFavoritesList');
      if (!listNode || !favorites.expanded) return;
      if (!favorites.at) {
        listNode.innerHTML = '<p class="sidebar-favorites-empty"><strong>正在同步收藏</strong>马上就好。</p>';
        return;
      }
      if (favorites.failed) {
        listNode.innerHTML = '<p class="sidebar-favorites-empty"><strong>收藏暂未同步</strong>学习服务暂时不可用。<button type="button" class="sidebar-inline-action" data-sidebar-retry-favorites>重新同步</button></p>';
        return;
      }
      if (!favorites.list.length) {
        listNode.innerHTML = '<p class="sidebar-favorites-empty"><strong>还没有收藏的知识点</strong>在知识点窗口点击 ☆ 即可收藏</p>';
        return;
      }
      listNode.innerHTML = favorites.list.map(favoriteItemHtml).join('');
    }

    function applyExpanded() {
      const card = document.querySelector('#stitchFavoritesCard');
      if (card) card.classList.toggle('is-expanded', favorites.expanded);
      const toggle = document.querySelector('#stitchFavoritesToggle');
      if (toggle) toggle.setAttribute('aria-expanded', favorites.expanded ? 'true' : 'false');
      const listNode = document.querySelector('#stitchFavoritesList');
      if (listNode) listNode.hidden = !favorites.expanded;
    }

    function loadFavorites(force) {
      if (!available()) {
        /* Without the learning service the card settles on its local fallback,
           exactly like the today-plan card does. */
        favorites.at = Date.now();
        renderFavorites();
        return Promise.resolve();
      }
      if (!force && Date.now() - favorites.at < FAVORITES_TTL) {
        renderFavorites();
        return Promise.resolve();
      }
      if (favorites.request) return favorites.request;
      favorites.request = (async () => {
        renderFavorites();
        try {
          const response = await platform.spaceFetch('/api/learning/space/favorites');
          const data = await response.json();
          if (data?.ok && Array.isArray(data.favorites)) {
            favorites.list = data.favorites;
            favorites.failed = false;
          } else {
            favorites.failed = true;
          }
        } catch {
          favorites.failed = true;
        } finally {
          favorites.at = Date.now();
          favorites.request = null;
          renderFavorites();
        }
      })();
      return favorites.request;
    }

    function jump(item) {
      if (item.courseId && state.courseId !== item.courseId && typeof store?.switchCourse === 'function') {
        try { store.switchCourse(item.courseId); } catch { /* Keep the current course when the switch is rejected. */ }
      }
      location.hash = '#space/materials/graph/' + encodeURIComponent(item.documentId) + '/' + encodeURIComponent(item.nodeId);
    }

    async function removeFavorite(item, button) {
      if (!available()) {
        toast?.('服务未连接，暂时无法移除收藏');
        return;
      }
      button.disabled = true;
      try {
        const response = await platform.spaceFetch('/api/learning/space/favorites/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ courseId: item.courseId, documentId: item.documentId, nodeId: item.nodeId, favorite: false }),
        });
        const value = await response.json();
        if (!value?.ok) throw new Error(value?.error || '收藏更新未完成');
        if (Array.isArray(value.favorites)) {
          favorites.list = value.favorites;
          favorites.failed = false;
          favorites.at = Date.now();
          renderFavorites();
        } else {
          await loadFavorites(true);
        }
        toast?.('已移除该收藏');
      } catch (error) {
        button.disabled = false;
        toast?.(error?.message || '收藏更新未完成');
      }
    }

    /* ---------- Today's plan ---------- */

    function planLink(label) {
      return escape(label) + '<span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span>';
    }

    function renderPlan() {
      const section = document.querySelector('#stitchTodaySection');
      const tasksNode = document.querySelector('#stitchTodayTasks');
      const countNode = document.querySelector('#stitchTodayCount');
      const link = document.querySelector('#stitchTodayPlanLink');
      if (!section || !tasksNode || !countNode || !link) return;
      if (state.view !== 'overview' || !available()) {
        section.hidden = true;
        return;
      }
      section.hidden = false;
      link.href = '#space/analysis/plans';

      if (!planLoaded) {
        countNode.textContent = '…';
        tasksNode.innerHTML = '<p class="sidebar-empty"><strong>正在同步今日计划</strong>马上就好。</p>';
        link.innerHTML = planLink('打开学习计划');
        return;
      }
      if (planFailed) {
        countNode.textContent = '—';
        tasksNode.innerHTML = '<p class="sidebar-empty"><strong>今日计划暂未同步</strong>学习服务暂时不可用。<button type="button" class="sidebar-inline-action" data-sidebar-retry-plan>重新同步</button></p>';
        link.innerHTML = planLink('打开学习计划');
        return;
      }
      if (!plan) {
        countNode.textContent = '0/0';
        tasksNode.innerHTML = '<p class="sidebar-empty"><strong>还没有学习计划</strong>先定一个今天能完成的小目标。</p>';
        link.innerHTML = planLink('制定学习计划');
        return;
      }
      const day = (plan.days || []).find(item => item.date === todayKey());
      const tasks = Array.isArray(day?.tasks) ? day.tasks : [];
      if (!tasks.length) {
        countNode.textContent = '0/0';
        tasksNode.innerHTML = '<p class="sidebar-empty"><strong>今天没有安排任务</strong>可以提前看看后续安排。</p>';
        link.innerHTML = planLink('查看完整计划');
        return;
      }
      const done = tasks.filter(task => task.completed).length;
      countNode.textContent = done + '/' + tasks.length;
      tasksNode.innerHTML = tasks.slice(0, 4).map(task => (
        '<label class="sidebar-task' + (task.completed ? ' is-done' : '') + '">' +
          '<input type="checkbox" data-sidebar-task="' + escape(task.id) + '"' + (task.completed ? ' checked' : '') + '>' +
          '<span class="sidebar-task-copy">' +
            '<span class="sidebar-task-title">' + escape(task.title) + '</span>' +
            '<span class="sidebar-task-meta">' + (Number(task.minutes) || 0) + ' 分钟' + (task.completed ? ' · 已完成' : '') + '</span>' +
          '</span>' +
        '</label>'
      )).join('');
      link.innerHTML = planLink('查看完整计划');
    }

    function loadPlan(force) {
      if (!available()) {
        planLoaded = true;
        renderPlan();
        return Promise.resolve();
      }
      if (!force && planLoaded && Date.now() - planAt < 8000) {
        renderPlan();
        return Promise.resolve();
      }
      if (planRequest) return planRequest;
      planRequest = (async () => {
        try {
          const response = await platform.spaceFetch('/api/learning/space/plan/active');
          const data = await response.json();
          plan = data?.plan || null;
          planFailed = false;
        } catch {
          planFailed = true;
        } finally {
          planLoaded = true;
          planAt = Date.now();
          planRequest = null;
          renderPlan();
        }
      })();
      return planRequest;
    }

    async function toggleTask(input) {
      if (!plan?.id) return;
      const taskId = input.dataset.sidebarTask;
      input.disabled = true;
      try {
        const response = await platform.spaceFetch('/api/learning/space/plan/task/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            planId: plan.id,
            taskId,
            completed: input.checked,
            expectedRevision: plan.revision,
            operationId: 'sidebar-' + taskId + '-' + plan.revision + '-' + input.checked,
          }),
        });
        const value = await response.json();
        if (value?.plan) plan = value.plan;
        planLoaded = true;
        planFailed = false;
        planAt = Date.now();
        renderPlan();
        toast?.('已同步到我的计划');
      } catch (error) {
        input.checked = !input.checked;
        input.disabled = false;
        toast?.(error?.message || '任务同步失败，请稍后重试');
      }
    }

    function handleClick(event) {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      if (target.closest('[data-sidebar-retry-plan]')) {
        event.preventDefault();
        planLoaded = false;
        planFailed = false;
        void loadPlan(true);
        return;
      }
      if (target.closest('[data-sidebar-retry-favorites]')) {
        event.preventDefault();
        favorites.failed = false;
        favorites.at = 0;
        void loadFavorites(true);
        return;
      }
      const removeButton = target.closest('.sidebar-favorite-remove');
      if (removeButton) {
        const itemNode = removeButton.closest('.sidebar-favorite-row');
        const item = findFavorite(itemNode?.querySelector('.sidebar-favorite-item')?.dataset.favId);
        if (item) {
          event.preventDefault();
          event.stopPropagation();
          void removeFavorite(item, removeButton);
        }
        return;
      }
      if (target.closest('#stitchFavoritesToggle')) {
        event.preventDefault();
        favorites.expanded = !favorites.expanded;
        applyExpanded();
        renderFavorites();
        if (favorites.expanded) void loadFavorites(false);
        return;
      }
      const favoriteItem = target.closest('.sidebar-favorite-item');
      if (favoriteItem) {
        const item = findFavorite(favoriteItem.dataset.favId);
        if (item) {
          event.preventDefault();
          if (item.available === false) toast?.('该知识点已不可用');
          else jump(item);
        }
        return;
      }
      const recentSession = target.closest('#stitchRecentSessions .session-item-btn');
      if (recentSession && state.view === 'overview') {
        setTimeout(() => {
          if (location.hash !== '#space/ask') location.hash = 'space/ask';
        }, 0);
      }
    }

    function handleChange(event) {
      const target = event.target instanceof Element ? event.target : null;
      const input = target?.closest('[data-sidebar-task]');
      if (input) void toggleTask(input);
    }

    function bindFavoritesGlass() {
      const card = document.querySelector('#stitchFavoritesCard');
      if (!card || card.dataset.glassBound) return;
      card.dataset.glassBound = '1';
      card.addEventListener('pointermove', event => {
        if (card.closest('.stitch-sidebar.collapsed')) return;
        const rect = card.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const gx = Math.max(0, Math.min(100, ((event.clientX - rect.left) / rect.width) * 100));
        const gy = Math.max(0, Math.min(100, ((event.clientY - rect.top) / rect.height) * 100));
        card.style.setProperty('--fav-gx', gx.toFixed(1) + '%');
        card.style.setProperty('--fav-gy', gy.toFixed(1) + '%');
      });
      card.addEventListener('pointerleave', () => {
        card.style.setProperty('--fav-gx', '24%');
        card.style.setProperty('--fav-gy', '18%');
      });
    }

    document.addEventListener('click', handleClick);
    document.addEventListener('change', handleChange);
    bindFavoritesGlass();
    document.addEventListener('xueya:favorites-changed', () => {
      /* A star was toggled elsewhere (for example in the graph view): re-fetch so
         the count and the list reflect the new favorites. */
      void loadFavorites(true);
    });

    function sync(view) {
      renderFavorites();
      const section = document.querySelector('#stitchTodaySection');
      if (view !== 'overview') {
        if (section) section.hidden = true;
        return;
      }
      renderPlan();
      if (available()) void loadPlan(false);
    }

    return { sync };
  }

  window.XueyaSidebarHub = { create };
})();
