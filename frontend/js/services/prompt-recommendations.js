/* Shared zero-API prompt recommendations for #space/overview and #space/ask.
   Priority: weak/wrong nodes (catalog review API) -> course-center-last ->
   recent chat history follow-ups -> cross-subject curated fallback.
   Each chat session keeps its own diversified, independently refreshable set. */
(() => {
  'use strict';

  const CACHE_TTL_MS = 60 * 1000;
  const FALLBACK_POOL = [
    { tag: '数据结构', courseKey: 'ds', text: '红黑树相比 AVL 树为什么在插入删除频繁时性能通常更好？', source: 'fallback' },
    { tag: '操作系统', courseKey: 'os', text: '虚拟内存分页管理中，快表（TLB）是如何加速地址转换的？', source: 'fallback' },
    { tag: '计算机网络', courseKey: 'net', text: '为什么 TCP 握手需要三次，而挥手需要四次？TIME_WAIT 状态有何作用？', source: 'fallback' },
    { tag: '计组原理', courseKey: 'co', text: 'CPU 流水线中的结构、数据和控制冒险分别是怎么产生和缓解的？', source: 'fallback' },
    { tag: '数据库', courseKey: 'db', text: 'MySQL InnoDB 的 B+ 树索引相比哈希索引在范围查询上有什么优势？', source: 'fallback' },
    { tag: '数据结构', courseKey: 'ds', text: '快速排序在什么数据分布下会退化到 O(n²)？工程上如何规避？', source: 'fallback' },
    { tag: '机器学习', courseKey: 'ml', text: 'L1 和 L2 正则化在防过拟合以及产生稀疏解上的本质区别是什么？', source: 'fallback' },
    { tag: '深度学习', courseKey: 'dl', text: 'Transformer 中的 Self-Attention 为什么要除以 √d_k 再做 softmax？', source: 'fallback' },
    { tag: 'AI Agent', courseKey: 'agent', text: 'ReAct 与 Function Calling 在工具调用流程与可靠性上有什么差异？', source: 'fallback' },
    { tag: '操作系统', courseKey: 'os', text: '死锁产生的四个必要条件是什么？工程设计中通常如何预防或避免？', source: 'fallback' },
    { tag: '数据结构', courseKey: 'ds', text: '二叉搜索树查找复杂度为什么是 O(log n)？最坏情况如何退化？', source: 'fallback' },
    { tag: '计算机网络', courseKey: 'net', text: 'HTTPS 握手阶段是如何结合非对称加密与对称加密保证效率与安全的？', source: 'fallback' },
    { tag: '计组原理', courseKey: 'co', text: 'Cache 的直接映射、全相联和组相联在命中率与硬件开销上怎么权衡？', source: 'fallback' },
    { tag: '数据库', courseKey: 'db', text: 'MySQL 事务隔离级别里，MVCC 是如何避免读写相互阻塞的？', source: 'fallback' }
  ];

  const WEAK_TEMPLATES = [
    (c, t) => `帮我梳理「${c} · ${t}」的核心要点与常见易错点。`,
    (c, t) => `用直观例子讲解「${c} · ${t}」，再给我一道易错辨析。`,
    (c, t) => `在「${c}」里，「${t}」最常怎么考？有哪些解题套路？`,
    (c, t) => `从底层原理出发，帮我彻底理清「${c} · ${t}」。`
  ];

  let cache = { key: '', at: 0, loaded: false, weakNodes: [], wrongCount: 0, error: false };
  let inflight = null;
  let listeners = [];
  // Per-session independent state: Map<sessionKey, { seed, step, items, poolSig, sources }>
  const sessionState = new Map();

  function dataKey(name) {
    return typeof window.XueyaDataKey === 'function' ? window.XueyaDataKey(name) : name;
  }

  function currentCacheKey() {
    return dataKey('prompt-recs');
  }

  function hashString(str) {
    let h = 2166136261 >>> 0;
    const s = String(str || '');
    for (let i = 0; i < s.length; i += 1) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return h >>> 0;
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function seededShuffle(list, seed) {
    const out = list.slice();
    const rand = mulberry32(seed);
    for (let i = out.length - 1; i > 0; i -= 1) {
      const j = Math.floor(rand() * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  function readLastVisit() {
    try {
      const raw = JSON.parse(localStorage.getItem(dataKey('course-center-last')) || 'null');
      return raw && typeof raw.course === 'string' && raw.course ? raw : null;
    } catch {
      return null;
    }
  }

  function clipText(text, max) {
    const clean = String(text || '').replace(/\s+/g, ' ').trim();
    const chars = Array.from(clean);
    return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : clean;
  }

  function normKey(text) {
    return String(text || '').toLowerCase().replace(/[\s，。？！、；：""''（）()「」·—,.?!:;'"`-]+/g, '').slice(0, 28);
  }

  function pushUnique(list, seen, item) {
    if (!item || !item.text) return;
    const key = normKey(item.text);
    if (!key || seen.has(key)) return;
    seen.add(key);
    list.push(item);
  }

  function buildHistoryPrompts(state) {
    const sessions = Array.isArray(state?.sessions) ? state.sessions : [];
    const currentId = state?.sessionId;
    const rows = [];
    for (const session of sessions) {
      if (!session || session.archived || session.id === currentId) continue;
      const msgs = Array.isArray(session.messages) ? session.messages : [];
      for (const msg of msgs) {
        if (!msg || msg.role !== 'user' || typeof msg.text !== 'string') continue;
        const text = msg.text.replace(/\s+/g, ' ').trim();
        if (text.length < 2 || text.length > 90) continue;
        if (/^(你好|hi|hello|谢谢|好的|在吗|测试)$/i.test(text)) continue;
        if (/^继续深入探索|^结合我之前问过的/.test(text)) continue;
        rows.push({ text, ts: Number(msg.ts || session.updatedAt || 0) });
      }
    }
    rows.sort((a, b) => b.ts - a.ts);
    const seenTopic = new Set();
    const out = [];
    for (const row of rows) {
      const k = normKey(row.text);
      if (!k || seenTopic.has(k)) continue;
      seenTopic.add(k);
      const snippet = clipText(row.text, 22);
      out.push({
        tag: '延伸',
        courseKey: 'history:' + k.slice(0, 8),
        text: `结合我之前问过的「${snippet}」，进一步讲讲它的底层原理和常见考点。`,
        source: 'history'
      });
      if (out.length >= 4) break;
    }
    return out;
  }

  function interleaveByCourse(nodes) {
    const buckets = new Map();
    for (const node of nodes) {
      const cid = node.courseId || node.courseName || 'course';
      if (!buckets.has(cid)) buckets.set(cid, []);
      buckets.get(cid).push(node);
    }
    const groups = Array.from(buckets.values());
    const out = [];
    let round = 0;
    let added = true;
    while (added) {
      added = false;
      for (const g of groups) {
        if (round < g.length) {
          out.push(g[round]);
          added = true;
        }
      }
      round += 1;
    }
    return out;
  }

  function buildPool(state, seed) {
    const key = currentCacheKey();
    const activeCache = cache.key === key ? cache : { weakNodes: [], wrongCount: 0, loaded: false };
    const weakItems = [];
    const lastItems = [];
    const historyItems = [];
    const fallbackItems = FALLBACK_POOL.slice();
    const seen = new Set();
    const usedSources = new Set();

    // 1. Weak knowledge nodes interleaved across courses & varied phrasing
    if (Array.isArray(activeCache.weakNodes) && activeCache.weakNodes.length) {
      const interleaved = interleaveByCourse(activeCache.weakNodes);
      for (const node of interleaved.slice(0, 8)) {
        const courseLabel = clipText(node.courseName || '课程', 10);
        const titleLabel = clipText(node.title || node.nodeId, 20);
        const tplIdx = hashString(String(node.nodeId || titleLabel) + ':' + seed) % WEAK_TEMPLATES.length;
        const tag = node.wrongCount > 0 ? `错 ${node.wrongCount} 次` : '待巩固';
        pushUnique(weakItems, seen, {
          tag,
          courseKey: node.courseId || courseLabel,
          text: WEAK_TEMPLATES[tplIdx](courseLabel, titleLabel),
          source: 'weak'
        });
        usedSources.add('weak');
      }
    }
    if (activeCache.wrongCount > 0) {
      pushUnique(weakItems, seen, {
        tag: '错题本',
        courseKey: 'wrong-book',
        text: `我错题本里还有 ${activeCache.wrongCount} 道待重做题，帮我先总结高频易错的解题思路。`,
        source: 'wrong'
      });
      usedSources.add('wrong');
    }

    // 2. Last visited course / chapter / node
    const last = readLastVisit();
    if (last) {
      const courseName = clipText(last.courseName || '当前课程', 12);
      const nodeTitle = last.nodeTitle ? clipText(last.nodeTitle, 20) : '';
      const chapterTitle = last.chapterTitle ? clipText(last.chapterTitle, 18) : '';
      let prompt = '';
      if (nodeTitle) {
        prompt = `我正在学「${courseName}」的「${nodeTitle}」，用通俗例子讲清核心原理和易考点。`;
      } else if (chapterTitle) {
        prompt = `刚看到「${courseName} · ${chapterTitle}」，帮我整理这一章的知识脉络和常考题型。`;
      } else {
        prompt = `我正在复习「${courseName}」，帮我列出最值得优先攻克的 3 个核心知识点。`;
      }
      pushUnique(lastItems, seen, {
        tag: last.tab === 'practice' ? '续练' : '续学',
        courseKey: last.course || courseName,
        text: prompt,
        source: 'last'
      });
      usedSources.add('last');
    }

    // 3. Recent chat history follow-ups
    for (const item of buildHistoryPrompts(state)) {
      pushUnique(historyItems, seen, item);
      usedSources.add('history');
    }

    // Shuffle within each tier using the session's seed so every new chat gets a distinct mix
    const sWeak = seededShuffle(weakItems, seed ^ 0x9e3779b9);
    const sLast = seededShuffle(lastItems, seed ^ 0x85ebca6b);
    const sHist = seededShuffle(historyItems, seed ^ 0xc2b2ae35);
    const sFall = seededShuffle(fallbackItems, seed ^ 0x27d4eb2f);

    // Compose a balanced, diverse ordered pool:
    // keep strong personal signals near the front while avoiding 3-of-the-same-course walls
    const combined = [];
    const maxLen = Math.max(sWeak.length, sLast.length, sHist.length, sFall.length);
    for (let i = 0; i < maxLen; i += 1) {
      if (i < sWeak.length) combined.push(sWeak[i]);
      if (i < sLast.length) combined.push(sLast[i]);
      if (i < sHist.length) combined.push(sHist[i]);
      if (i < sFall.length && i < 2) combined.push(sFall[i]);
    }
    for (let i = 2; i < sFall.length; i += 1) combined.push(sFall[i]);

    // Dedup final combined pool
    const finalSeen = new Set();
    const pool = [];
    for (const item of combined) pushUnique(pool, finalSeen, item);

    return {
      pool,
      availableSources: Array.from(usedSources),
      loaded: Boolean(activeCache.loaded),
      loading: Boolean(inflight)
    };
  }

  function pickDiverseSlice(pool, count, step) {
    if (!pool.length) return [];
    const start = ((step * count) % pool.length + pool.length) % pool.length;
    const rotated = [...pool.slice(start), ...pool.slice(0, start)];
    const picked = [];
    const courseCounts = new Map();
    const sourceCounts = new Map();

    // First pass: prefer distinct courses & balanced sources
    for (const item of rotated) {
      if (picked.length >= count) break;
      const ck = item.courseKey || item.tag || item.source;
      const cCnt = courseCounts.get(ck) || 0;
      const sCnt = sourceCounts.get(item.source) || 0;
      if (cCnt >= 1 && pool.length > count + 2) continue;
      if (item.source === 'weak' && sCnt >= 2 && pool.length > count + 1) continue;
      picked.push(item);
      courseCounts.set(ck, cCnt + 1);
      sourceCounts.set(item.source, sCnt + 1);
    }
    // Second pass: fill any remaining slots
    if (picked.length < count) {
      const usedText = new Set(picked.map(p => p.text));
      for (const item of rotated) {
        if (picked.length >= count) break;
        if (usedText.has(item.text)) continue;
        picked.push(item);
        usedText.add(item.text);
      }
    }
    return picked;
  }

  function labelForSources(sources) {
    const names = [];
    if (sources.includes('weak') || sources.includes('wrong')) names.push('薄弱点与错题');
    if (sources.includes('last')) names.push('最近学习');
    if (sources.includes('history')) names.push('历史提问');
    if (!names.length) return '猜你想问 · 跨学科精选问题';
    return '猜你想问 · 基于' + names.slice(0, 3).join('、') + '推荐';
  }

  function sessionKeyOf(state, explicitKey) {
    const sid = explicitKey || (state && state.sessionId) || 'default';
    return currentCacheKey() + '::' + String(sid);
  }

  function ensureSessionEntry(key) {
    let entry = sessionState.get(key);
    if (!entry) {
      entry = { seed: hashString(key), step: 0 };
      sessionState.set(key, entry);
    }
    return entry;
  }

  function get(state, options = {}) {
    const count = Math.max(1, Number(options.count || 4));
    const skey = sessionKeyOf(state, options.sessionKey);
    const entry = ensureSessionEntry(skey);
    const step = Number.isInteger(options.offset) && options.offset >= 0
      ? Math.floor(options.offset / count)
      : entry.step;
    const built = buildPool(state, entry.seed);
    const items = pickDiverseSlice(built.pool, count, step);
    const shownSources = Array.from(new Set(items.map(i => i.source).filter(s => s !== 'fallback')));
    return {
      items,
      poolSize: built.pool.length,
      sources: shownSources,
      hasRealSignals: shownSources.length > 0,
      loaded: built.loaded,
      loading: built.loading,
      label: labelForSources(shownSources)
    };
  }

  function refresh(sessionId) {
    const skey = sessionKeyOf(null, sessionId);
    const entry = ensureSessionEntry(skey);
    entry.step += 1;
    return entry.step;
  }

  function notify() {
    const queue = listeners.splice(0, listeners.length);
    for (const cb of queue) {
      try { cb(); } catch {}
    }
  }

  function ensureLoaded(onUpdate) {
    if (typeof onUpdate === 'function') listeners.push(onUpdate);
    const key = currentCacheKey();
    const fresh = cache.key === key && cache.loaded && (Date.now() - cache.at) < CACHE_TTL_MS;
    if (fresh) {
      listeners = [];
      return Promise.resolve(cache);
    }
    if (!window.XueyaPlatform || !window.XueyaPlatform.available) {
      listeners = [];
      return Promise.resolve(cache);
    }
    if (inflight) return inflight;

    inflight = window.XueyaPlatform.spaceFetch('/api/learning/space/catalog/learning-loop/review?overview=1')
      .then(response => response.json().then(data => ({ ok: response.ok, data })))
      .then(({ ok, data }) => {
        if (!ok || !data || data.ok !== true) throw new Error('REVIEW_UNAVAILABLE');
        const wrongCount = Array.isArray(data.questions) ? data.questions.length : 0;
        const courses = data.overview && data.overview.weak && Array.isArray(data.overview.weak.courses)
          ? data.overview.weak.courses : [];
        const weakNodes = [];
        for (const c of courses) {
          for (const n of (Array.isArray(c.nodes) ? c.nodes : [])) {
            if (n && n.status === 'weak' && n.nodeId) {
              weakNodes.push({
                courseId: c.courseId || '',
                courseName: c.name || c.courseId || '课程',
                nodeId: n.nodeId,
                title: n.title || n.nodeId,
                wrongCount: Number(n.wrongCount || 0)
              });
            }
          }
        }
        weakNodes.sort((a, b) => b.wrongCount - a.wrongCount);
        cache = { key, at: Date.now(), loaded: true, weakNodes, wrongCount, error: false };
        return cache;
      })
      .catch(() => {
        cache = { key, at: Date.now(), loaded: true, weakNodes: [], wrongCount: 0, error: true };
        return cache;
      })
      .finally(() => {
        inflight = null;
        notify();
      });

    return inflight;
  }

  function invalidate() {
    cache = { key: '', at: 0, loaded: false, weakNodes: [], wrongCount: 0, error: false };
    sessionState.clear();
  }

  window.XueyaPromptRecs = {
    get,
    refresh,
    ensureLoaded,
    invalidate,
    labelFor: result => labelForSources((result && result.sources) || [])
  };
})();
