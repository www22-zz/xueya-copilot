/* Xueya Copilot - Welcome & Workspace Navigator Overview (Stitch Screen 4) */
(() => {
  'use strict';
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  function getOverviewPrompts(state) {
    if (window.XueyaPromptRecs && typeof window.XueyaPromptRecs.get === 'function') {
      return window.XueyaPromptRecs.get(state, { count: 3, sessionKey: 'overview' }).items;
    }
    return [
      { tag: '数据结构', text: '二叉搜索树查找复杂度为什么是 O(log n)？' },
      { tag: '数据结构', text: '解析 AVL 树 LL/RR 旋转平衡机制' },
      { tag: '操作系统', text: '操作系统虚拟内存段页式地址转换图解' }
    ];
  }
  function renderOverviewChips(items) {
    return items.map(item => `<button class="overview-prompt-chip px-2.5 py-1 rounded-full bg-surface-container-lowest hover:bg-primary-fixed hover:text-primary text-on-surface text-xs transition-all border border-outline-variant/20 shadow-sm text-left" type="button" data-prompt="${escape(item.text)}">${escape(item.text)}</button>`).join('');
  }

  function render(ctx) {
    const { state } = ctx;
    const sessionCount = state.sessions?.filter(s => !s.archived).length || 0;
    const quickPrompts = getOverviewPrompts(state);

    // Date and Greeting
    const now = new Date();
    const dateStr = now.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' });
    const hour = now.getHours();
    const greetingTime = hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好';

    return `
    <div class="stitch-overview-view flex flex-col gap-4 w-full animate-fade-in pb-4">
      <!-- Section 1: Top Welcome & Daily Intent Bar -->
      <section class="w-full">
        <div class="bg-surface-container-lowest/85 backdrop-blur-xl rounded-2xl p-4 sm:p-5 shadow-sm border border-outline-variant/30 flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4 relative overflow-hidden">
          <div class="absolute -right-24 -top-24 w-80 h-80 rounded-full bg-primary/10 blur-3xl pointer-events-none"></div>
          
          <!-- Left Greeting & Metrics -->
          <div class="flex flex-col gap-2 max-w-3xl relative z-10">
            <div class="flex flex-wrap items-center gap-2">
              <span class="inline-flex items-center gap-1.5 px-3 py-0.5 rounded-full bg-surface-container text-on-surface-variant text-xs font-medium">
                <span class="w-1.5 h-1.5 rounded-full bg-secondary"></span>
                ${dateStr}
              </span>
              <span class="inline-flex items-center gap-1 px-3 py-0.5 rounded-full bg-primary-fixed text-primary text-xs font-semibold">
                <span class="material-symbols-outlined text-[14px]">timer</span>
                制定我的学习计划
              </span>
              <span class="inline-flex items-center gap-1 px-3 py-0.5 rounded-full bg-surface-container-high text-on-surface text-xs font-medium">
                <span class="material-symbols-outlined text-[14px] text-primary">bolt</span>
                按实际学习记录回顾
              </span>
            </div>
            
            <h1 class="font-display-lg text-2xl sm:text-3xl text-on-surface tracking-tight font-bold mt-1">
              ${greetingTime}，<span class="bg-gradient-to-r from-primary to-tertiary bg-clip-text text-transparent">${escape(window.XueyaAccountId||'同学')}</span>，今天想点亮哪个知识点？
            </h1>
            <p class="font-body-md text-sm text-on-surface-variant">
              结合资料、知识点练习与计划安排学习。
            </p>
          </div>

          <!-- Right Frosted 3D Stacked Learning Heatmap -->
          <div class="ov-heatmap-stack relative z-10 flex-shrink-0" data-ov-heatmap>
            <div class="ov-heatmap-tabs-bar">
              <span class="ov-heatmap-bar-label">学习活动</span>
              <div class="ov-heatmap-tabs" role="tablist" aria-label="活动筛选">
                <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false">
                  <defs>
                    <filter id="xueya-ov-hm-gooey" x="-30%" y="-60%" width="160%" height="220%">
                      <feGaussianBlur in="SourceGraphic" stdDeviation="3.8" result="blur"></feGaussianBlur>
                      <feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix>
                      <feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite>
                    </filter>
                  </defs>
                </svg>
                <span class="ov-hm-gooey-wrap" aria-hidden="true"><span class="ov-hm-gooey"><span class="gooey-blob is-trail"></span><span class="gooey-blob is-lead"></span></span></span>
                <span class="ov-hm-neu" aria-hidden="true"></span>
                <button type="button" role="tab" class="is-active" data-ov-hm-scene="all">全部</button>
                <button type="button" role="tab" data-ov-hm-scene="course">课程</button>
                <button type="button" role="tab" data-ov-hm-scene="algorithm">算法</button>
                <button type="button" role="tab" data-ov-hm-scene="exam408">408</button>
              </div>
            </div>
            <div class="ov-hm-deck" data-ov-hm-deck>
              <div class="ov-hm-tooltip" data-ov-hm-tip hidden></div>
              <div class="ov-hm-layer" data-scene-card="all" data-depth="0">
                <div class="ov-hm-layer-head"><strong>全部模块</strong><small data-hm-meta="all">最近 14 周</small></div>
                <div class="ov-heatmap-grid" data-hm-grid="all" aria-label="全部学习活动星图"></div>
                <div class="ov-heatmap-foot"><span data-hm-note="all">题+1 / 复练+1 / 章节+2 / 模考+5</span><div class="ov-heatmap-legend" aria-hidden="true"><span>少</span><i data-level="0"></i><i data-level="1"></i><i data-level="2"></i><i data-level="3"></i><i data-level="4"></i><span>多</span></div></div>
              </div>
              <div class="ov-hm-layer" data-scene-card="course" data-depth="1">
                <div class="ov-hm-layer-head"><strong>课程学习</strong><small data-hm-meta="course">最近 14 周</small></div>
                <div class="ov-heatmap-grid" data-hm-grid="course" aria-label="课程学习热力图"></div>
                <div class="ov-heatmap-foot"><span data-hm-note="course">章节与视频学习记录</span><div class="ov-heatmap-legend" aria-hidden="true"><span>少</span><i data-level="0"></i><i data-level="1"></i><i data-level="2"></i><i data-level="3"></i><i data-level="4"></i><span>多</span></div></div>
              </div>
              <div class="ov-hm-layer" data-scene-card="algorithm" data-depth="2">
                <div class="ov-hm-layer-head"><strong>算法学习</strong><small data-hm-meta="algorithm">最近 14 周</small></div>
                <div class="ov-heatmap-grid" data-hm-grid="algorithm" aria-label="算法学习热力图"></div>
                <div class="ov-heatmap-foot"><span data-hm-note="algorithm">Hot 100 与复练记录</span><div class="ov-heatmap-legend" aria-hidden="true"><span>少</span><i data-level="0"></i><i data-level="1"></i><i data-level="2"></i><i data-level="3"></i><i data-level="4"></i><span>多</span></div></div>
              </div>
              <div class="ov-hm-layer" data-scene-card="exam408" data-depth="3">
                <div class="ov-hm-layer-head"><strong>408 考研</strong><small data-hm-meta="exam408">最近 14 周</small></div>
                <div class="ov-heatmap-grid" data-hm-grid="exam408" aria-label="408 考研热力图"></div>
                <div class="ov-heatmap-foot"><span data-hm-note="exam408">408 刷题与模考记录</span><div class="ov-heatmap-legend" aria-hidden="true"><span>少</span><i data-level="0"></i><i data-level="1"></i><i data-level="2"></i><i data-level="3"></i><i data-level="4"></i><span>多</span></div></div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- Section 2: Dual Primary Mode Trackers -->
      <section class="w-full grid grid-cols-1 lg:grid-cols-2 gap-4">
        <!-- Card Left: AI 伴学助手 -->
        <div class="relative bg-surface-container-lowest/85 backdrop-blur-xl rounded-2xl p-6 sm:p-7 shadow-sm border border-outline-variant/30 hover:shadow-md transition-all flex flex-col justify-between group">
          <div class="absolute -top-3 -right-3 w-28 h-28 bg-primary-fixed/20 rounded-full blur-2xl pointer-events-none"></div>
          <div>
            <!-- Top Metadata -->
            <div class="flex items-center justify-between gap-2 mb-3">
              <div class="flex items-center gap-2.5">
                <div class="w-9 h-9 rounded-xl bg-primary flex items-center justify-center text-on-primary shadow-sm">
                  <span class="material-symbols-outlined text-[20px]">psychology</span>
                </div>
                <div>
                  <span class="text-[11px] font-bold text-primary tracking-wider uppercase">MODE ALPHA</span>
                  <h2 class="font-headline-lg text-lg text-on-surface font-bold">AI 伴学助手</h2>
                </div>
              </div>
              <span id="overviewEngineBadge" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-primary-fixed text-primary text-xs font-semibold">
                <span class="material-symbols-outlined text-[13px]">neurology</span>
                <span data-engine-label>检测 AI 引擎中…</span>
              </span>
            </div>
            
            <p class="text-sm text-on-surface-variant mb-4">
              碎片化探索 · 遇到不懂随时问 · 资料来源定位与学习记录关联
            </p>

            <!-- Quick Ask Input Box -->
            <div class="bg-surface-container-low rounded-xl p-3.5 mb-4 border border-outline-variant/30">
              <div class="relative flex items-center">
                <span class="material-symbols-outlined text-outline absolute left-3 text-[18px]">search</span>
                <input class="w-full pl-9 pr-20 py-2 bg-surface-container-lowest text-on-surface text-sm rounded-lg outline-none transition-all border border-outline-variant/30 focus:border-primary shadow-sm" id="overviewPromptInput" placeholder="输入讲义疑问、算法代码或考点公式..." type="text"/>
                <button class="absolute right-1.5 px-3 py-1 bg-primary text-on-primary rounded-md flex items-center gap-1 text-xs font-semibold hover:bg-primary-container transition-all active:scale-95 shadow-sm" id="overviewSubmitPromptBtn" type="button">
                  <span>提问</span>
                  <span class="material-symbols-outlined text-[14px]">arrow_forward</span>
                </button>
              </div>

              <!-- Clickable Suggestion Chips -->
              <div class="mt-3 flex flex-col gap-1.5">
                <span class="text-xs text-on-surface-variant flex items-center gap-1">
                  <span class="material-symbols-outlined text-[13px] text-primary">lightbulb</span>
                  快速点火探索节点：
                </span>
                <div class="flex flex-wrap gap-1.5 pt-0.5" data-ov-prompt-chips>
                  ${renderOverviewChips(quickPrompts)}
                </div>
              </div>
            </div>

            <!-- Features check list -->
            <div class="flex flex-col gap-1 text-xs text-on-surface-variant mb-4">
              <div class="flex items-center gap-2">
                <span class="material-symbols-outlined text-[15px] text-primary">check_circle</span>
                <span>查看资料来源与对应知识点，便于核对</span>
              </div>
              <div class="flex items-center gap-2">
                <span class="material-symbols-outlined text-[15px] text-primary">check_circle</span>
                <span>支持随笔批注、代码高亮与白板公式推导</span>
              </div>
            </div>
          </div>

          <!-- Mode Entry Button -->
          <a class="w-full py-2.5 px-4 rounded-xl bg-surface-container-high hover:bg-primary-fixed text-primary font-semibold text-sm flex items-center justify-center gap-2 transition-all group-hover:shadow-sm" href="#space/ask">
            <span>进入 AI 助手问答空间</span>
            <span class="material-symbols-outlined text-[18px] transition-transform group-hover:translate-x-1">arrow_forward</span>
          </a>
        </div>

        <!-- Card Right: 学习中心四大核心板块 -->
        <div class="relative bg-surface-container-lowest/85 backdrop-blur-xl rounded-2xl p-6 sm:p-7 shadow-sm border border-outline-variant/30 hover:shadow-md transition-all flex flex-col justify-between group">
          <div class="absolute -top-3 -right-3 w-28 h-28 bg-secondary-fixed/20 rounded-full blur-2xl pointer-events-none"></div>
          <div>
            <!-- Top Metadata -->
            <div class="flex items-center justify-between gap-2 mb-3">
              <div class="flex items-center gap-2.5">
                <div class="w-9 h-9 rounded-xl bg-secondary flex items-center justify-center text-on-secondary shadow-sm">
                  <span class="material-symbols-outlined text-[20px]">school</span>
                </div>
                <div>
                  <span class="text-[11px] font-bold text-secondary tracking-wider uppercase">MODE BETA</span>
                  <h2 class="font-headline-lg text-lg text-on-surface font-bold">学习中心核心板块</h2>
                </div>
              </div>
              <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-secondary-fixed text-on-secondary-fixed text-xs font-semibold">
                <span class="material-symbols-outlined text-[13px]">verified</span>
                体系化研习与考点攻坚
              </span>
            </div>

            <p class="text-sm text-on-surface-variant mb-4">
              从视频精讲、专项题库刷题到错题定期归纳与 AI 全域诊断报告
            </p>

            <!-- 4 Module Mini Tiles Grid -->
            <div class="grid grid-cols-2 gap-3 mb-4">
              <!-- Tile 1: 课程学习 -->
              <a href="#space/courses" class="p-3.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-all border border-outline-variant/30 flex flex-col justify-between group/tile">
                <div class="flex items-center justify-between mb-2">
                  <div class="w-8 h-8 rounded-lg bg-primary-fixed text-primary flex items-center justify-center">
                    <span class="material-symbols-outlined text-[18px]">play_lesson</span>
                  </div>
                  <span class="material-symbols-outlined text-outline text-[16px] group-hover/tile:text-primary transition-colors">arrow_forward</span>
                </div>
                <div class="flex flex-col">
                  <span class="font-semibold text-sm text-on-surface">课程学习中心</span>
                  <span class="text-[11px] text-on-surface-variant">精选视频课 · 实时伴学</span>
                </div>
              </a>

              <!-- Tile 2: 专项练习 -->
              <a href="#space/practice" class="p-3.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-all border border-outline-variant/30 flex flex-col justify-between group/tile">
                <div class="flex items-center justify-between mb-2">
                  <div class="w-8 h-8 rounded-lg bg-secondary-fixed text-secondary flex items-center justify-center">
                    <span class="material-symbols-outlined text-[18px]">quiz</span>
                  </div>
                  <span class="material-symbols-outlined text-outline text-[16px] group-hover/tile:text-secondary transition-colors">arrow_forward</span>
                </div>
                <div class="flex flex-col">
                  <span class="font-semibold text-sm text-on-surface">专项练习与题库</span>
                  <span class="text-[11px] text-on-surface-variant">Hot100 · 408考研真题</span>
                </div>
              </a>

              <!-- Tile 3: 错题复习 -->
              <a href="#space/review" class="p-3.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-all border border-outline-variant/30 flex flex-col justify-between group/tile">
                <div class="flex items-center justify-between mb-2">
                  <div class="w-8 h-8 rounded-lg bg-tertiary-fixed text-tertiary flex items-center justify-center">
                    <span class="material-symbols-outlined text-[18px]">edit_note</span>
                  </div>
                  <span class="material-symbols-outlined text-outline text-[16px] group-hover/tile:text-tertiary transition-colors">arrow_forward</span>
                </div>
                <div class="flex flex-col">
                  <span class="font-semibold text-sm text-on-surface">错题复习与笔记</span>
                  <span class="text-[11px] text-on-surface-variant">艾宾浩斯记忆循环 · 错因</span>
                </div>
              </a>

              <!-- Tile 4: 学情分析 -->
              <a href="#space/analysis" class="p-3.5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-all border border-outline-variant/30 flex flex-col justify-between group/tile">
                <div class="flex items-center justify-between mb-2">
                  <div class="w-8 h-8 rounded-lg bg-surface-container-high text-primary flex items-center justify-center">
                    <span class="material-symbols-outlined text-[18px]">insights</span>
                  </div>
                  <span class="material-symbols-outlined text-outline text-[16px] group-hover/tile:text-primary transition-colors">arrow_forward</span>
                </div>
                <div class="flex flex-col">
                  <span class="font-semibold text-sm text-on-surface">AI 学情诊断报告</span>
                  <span class="text-[11px] text-on-surface-variant">断层预警 · 针对性行动</span>
                </div>
              </a>
            </div>
          </div>

          <!-- Bottom CTA -->
          <a class="w-full py-2.5 px-4 rounded-xl bg-surface-container-high hover:bg-secondary-fixed text-secondary font-semibold text-sm flex items-center justify-center gap-2 transition-all group-hover:shadow-sm" href="#space/courses">
            <span>浏览课程学习中心</span>
            <span class="material-symbols-outlined text-[18px] transition-transform group-hover:translate-x-1">arrow_forward</span>
          </a>
        </div>
      </section>
    </div>
    `;
  }

  function mountListeners(root, { ask, navigate }) {
    if (!root) return;

    /* Single entry for every overview -> ask jump. Prefer the app-level helper
       that keeps the question through the route render and queues it when the
       previous answer is still streaming; fall back to the legacy navigation. */
    function askFromOverview(prompt) {
      const question = String(prompt == null ? '' : prompt).trim();
      if (!question) return false;
      if (typeof window.XueyaOpenAsk === 'function') return window.XueyaOpenAsk(question);
      navigate('#space/ask');
      setTimeout(() => {
        if (typeof ask === 'function') ask(question);
      }, 120);
      return true;
    }

    // Handle suggestion prompt chips via delegation so live recommendation updates stay clickable
    const chipBox = root.querySelector('[data-ov-prompt-chips]');
    if (chipBox) {
      chipBox.addEventListener('click', event => {
        const btn = event.target.closest('.overview-prompt-chip');
        if (!btn) return;
        askFromOverview(btn.getAttribute('data-prompt'));
      });
      if (window.XueyaPromptRecs && typeof window.XueyaPromptRecs.ensureLoaded === 'function') {
        window.XueyaPromptRecs.ensureLoaded(() => {
          if (!chipBox.isConnected) return;
          chipBox.innerHTML = renderOverviewChips(getOverviewPrompts(ctx.state));
        });
      }
    }

    // Handle overview input submit
    const input = root.querySelector('#overviewPromptInput');
    const submitBtn = root.querySelector('#overviewSubmitPromptBtn');
    function submit() {
      if (!askFromOverview(input?.value)) {
        input?.focus();
      }
    }
    submitBtn?.addEventListener('click', submit);
    input?.addEventListener('keydown', e => {
      if (e.key === 'Enter') submit();
    });

    // Frosted 3D stacked learning activity heatmap deck (all -> course -> algorithm -> exam408)
    const hmBox = root.querySelector('[data-ov-heatmap]');
    if (hmBox) {
      const ORDER = ['all', 'course', 'algorithm', 'exam408'];
      const tabs = hmBox.querySelectorAll('[data-ov-hm-scene]');
      const layers = {};
      ORDER.forEach(sc => { layers[sc] = hmBox.querySelector('[data-scene-card="' + sc + '"]'); });
      let activeScene = 'all';
      const cache = {};

      function placeholderDays(count) {
        const out = [];
        const today = new Date();
        for (let i = count - 1; i >= 0; i--) {
          const d = new Date(today);
          d.setDate(today.getDate() - i);
          const iso = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
          out.push({ date: iso, points: 0, attempts: 0, papers: 0, lessons: 0, retries: 0, level: 0 });
        }
        return out;
      }

      const starSvg = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 1.5C12.8 7.8 16.2 11.2 22.5 12C16.2 12.8 12.8 16.2 12 22.5C11.2 16.2 7.8 12.8 1.5 12C7.8 11.2 11.2 7.8 12 1.5Z"/></svg>';
      function renderCells(gridEl, days) {
        if (!gridEl) return;
        gridEl.innerHTML = days.map(d => {
          const lv = Number(d.level || 0);
          const parts = [];
          if (d.attempts) parts.push('作答 ' + d.attempts + ' 题');
          if (d.papers) parts.push('交卷 ' + d.papers + ' 套');
          if (d.lessons) parts.push('完成 ' + d.lessons + ' 节');
          if (d.retries) parts.push('复练 ' + d.retries + ' 题');
          const detail = parts.length ? ('积分 ' + d.points + ' · ' + parts.join(' · ')) : '当日暂无学习记录';
          const tip = d.date + ' ' + detail;
          const inner = lv > 0 ? starSvg : '<em class="ov-hm-dot" aria-hidden="true"></em>';
          return '<span class="ov-hm-cell" data-level="' + lv + '" data-tip-date="' + escape(d.date) + '" data-tip-detail="' + escape(detail) + '" aria-label="' + escape(tip) + '">' + inner + '</span>';
        }).join('');
      }

      const deckEl = hmBox.querySelector('[data-ov-hm-deck]');
      const tipEl = hmBox.querySelector('[data-ov-hm-tip]');
      if (deckEl && tipEl) {
        deckEl.addEventListener('mouseover', ev => {
          const cell = ev.target?.closest?.('.ov-hm-cell');
          if (!cell || !deckEl.contains(cell)) return;
          const date = cell.getAttribute('data-tip-date') || '';
          const detail = cell.getAttribute('data-tip-detail') || '';
          tipEl.innerHTML = '<strong>' + escape(date) + '</strong><span>' + escape(detail) + '</span>';
          tipEl.hidden = false;
          const dr = deckEl.getBoundingClientRect();
          const cr = cell.getBoundingClientRect();
          const left = Math.max(8, Math.min(dr.width - 8, (cr.left - dr.left) + cr.width / 2));
          tipEl.style.left = left + 'px';
          tipEl.style.top = ((cr.top - dr.top) - 8) + 'px';
        });
        deckEl.addEventListener('mouseleave', () => { tipEl.hidden = true; });
      }

      const hmTabsWrap = hmBox.querySelector('.ov-heatmap-tabs');
      if (hmTabsWrap && !hmTabsWrap.dataset.neuBound) {
        hmTabsWrap.dataset.neuBound = '1';
        const clearPress = () => hmTabsWrap.classList.remove('is-pressing');
        hmTabsWrap.addEventListener('pointerdown', ev => { if (ev.target.closest('button')) hmTabsWrap.classList.add('is-pressing'); });
        ['pointerup', 'pointercancel', 'pointerleave'].forEach(evt => hmTabsWrap.addEventListener(evt, clearPress));
      }
      let hmGooeyScene = null, hmGooeyTimer = null;
      function syncHmGooey(instant) {
        if (!hmTabsWrap) return;
        const activeBtn = hmTabsWrap.querySelector('button.is-active');
        if (!activeBtn || !activeBtn.offsetWidth) return;
        const sc = activeBtn.getAttribute('data-ov-hm-scene') || 'all';
        const x = activeBtn.offsetLeft, w = activeBtn.offsetWidth;
        const place = () => hmTabsWrap.querySelectorAll('.ov-hm-gooey .gooey-blob, .ov-hm-neu').forEach(el => {
          el.style.width = w + 'px';
          el.style.transform = 'translate3d(' + x + 'px,0,0)';
        });
        if (instant || hmGooeyScene === null || hmGooeyScene === sc) {
          hmTabsWrap.classList.add('is-instant');
          hmTabsWrap.classList.remove('is-moving');
          place();
          void hmTabsWrap.offsetWidth;
          hmTabsWrap.classList.remove('is-instant');
        } else {
          hmTabsWrap.classList.remove('is-instant');
          hmTabsWrap.classList.remove('is-moving');
          void hmTabsWrap.offsetWidth;
          hmTabsWrap.classList.add('is-moving');
          place();
          clearTimeout(hmGooeyTimer);
          hmGooeyTimer = setTimeout(() => hmTabsWrap.classList.remove('is-moving'), 500);
        }
        hmGooeyScene = sc;
      }

      function applyDeckDepth(frontScene, instantGooey) {
        activeScene = frontScene;
        const startIdx = ORDER.indexOf(frontScene);
        tabs.forEach(btn => {
          const active = btn.getAttribute('data-ov-hm-scene') === frontScene;
          btn.classList.toggle('is-active', active);
          btn.setAttribute('aria-selected', String(active));
        });
        syncHmGooey(Boolean(instantGooey));
        for (let step = 0; step < ORDER.length; step++) {
          const sc = ORDER[(startIdx + step) % ORDER.length];
          const el = layers[sc];
          if (el) el.setAttribute('data-depth', String(step));
        }
      }

      async function fetchScene(scene) {
        if (cache[scene]) return;
        const gridEl = hmBox.querySelector('[data-hm-grid="' + scene + '"]');
        const metaEl = hmBox.querySelector('[data-hm-meta="' + scene + '"]');
        const noteEl = hmBox.querySelector('[data-hm-note="' + scene + '"]');
        renderCells(gridEl, placeholderDays(98));
        if (!window.XueyaPlatform?.available) return;
        try {
          const tz = new Date().getTimezoneOffset();
          const res = await window.XueyaPlatform.spaceFetch('/api/learning/space/catalog/activity?scene=' + encodeURIComponent(scene) + '&days=98&tzOffsetMinutes=' + tz);
          const data = await res.json();
          if (!hmBox.isConnected) return;
          cache[scene] = data;
          const days = Array.isArray(data.days) && data.days.length ? data.days : placeholderDays(98);
          renderCells(gridEl, days);
          if (metaEl) metaEl.textContent = data.activeDays > 0 ? ('活跃 ' + data.activeDays + ' 天 · 连续 ' + data.streak + ' 天') : '最近 14 周';
          if (noteEl) noteEl.textContent = data.totalPoints > 0 ? ('累计 ' + data.totalPoints + ' 积分 · 作答 ' + data.totalAttempts + ' 题') : '题+1 / 复练+1 / 章节+2 / 模考+5';
        } catch {}
      }

      tabs.forEach(btn => {
        btn.addEventListener('click', () => {
          const sc = btn.getAttribute('data-ov-hm-scene') || 'all';
          if (sc === activeScene) return;
          applyDeckDepth(sc);
          void fetchScene(sc);
        });
      });

      applyDeckDepth('all', true);
      // Load active scene immediately and warm the other 3 cards so 3D switching is instant
      ORDER.forEach(sc => { void fetchScene(sc); });
    }
    const engineBadge = document.getElementById('overviewEngineBadge');
    if (engineBadge) {
      const labelEl = engineBadge.querySelector('[data-engine-label]');
      const applyEngine = (engine) => {
        if (!engineBadge.isConnected || !labelEl) return;
        const ready = engine && engine !== 'local-fallback';
        labelEl.textContent = ready ? 'AI 引擎已就绪' : '本地模式（未配置外部模型）';
        engineBadge.classList.toggle('opacity-75', !ready);
      };
      if (window.XueyaHealthEngine) applyEngine(window.XueyaHealthEngine);
      else fetch('/api/health', { cache: 'no-store' }).then(r => r.json()).then(d => {
        window.XueyaHealthEngine = d?.engine || 'local-fallback';
        applyEngine(window.XueyaHealthEngine);
      }).catch(() => applyEngine('local-fallback'));
    }
  }

  window.XueyaOverview = { render, mountListeners };
})();
