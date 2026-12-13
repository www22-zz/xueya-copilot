/* Source-backed course books and layered mind maps. No model calls on read.
   Layer rules: the canvas starts with the subject root plus every ready
   material; clicking a material or theme expands one branch at a time, and
   only leaf knowledge points open the practice popup. */
(() => {
  'use strict';
  const e = window.XueyaRich.escape;
  const messageFor = code => ({AI_CONNECTION_FAILED:'当前服务无法连接模型站点，未提交新批次。请检查服务启动环境或网络。',JOB_FAILED:'请求异常，尚无可核验结果；请先核对连接和调用。'}[code] || code);
  const titleOf = name => name.replace(/\.[a-z0-9]+$/i, '').replace(/^week\d+[\s_-]*/i, '').replace(/[\_-]+/g, ' ').trim();
  const clip = (text, n) => { const chars = Array.from(String(text || '')); return chars.length > n ? chars.slice(0, n - 1).join('') + '…' : chars.join(''); };
  let epoch = 0, timer, detach = () => {};
  // Memory only: account/course data must never leak through a shared cache.
  const snapshots = new Map(), requests = new Map();
  const scopedKey = course => (window.XueyaDataKey || (key => key))('course-graph:' + course);

  function rememberSnapshot(key, value) {
    snapshots.delete(key); snapshots.set(key, value);
    if (snapshots.size > 6) snapshots.delete(snapshots.keys().next().value);
  }
  function read(course, key) {
    if (!requests.has(key)) {
      const request = api(course).then(value => { rememberSnapshot(key, value); return value; })
        .finally(() => { if (requests.get(key) === request) requests.delete(key); });
      requests.set(key, request);
    }
    return requests.get(key);
  }
  async function api(course, body) {
    const response = await window.XueyaPlatform.spaceFetch('/api/learning/space/course-graph' + (body ? '/continue' : '?courseId=' + encodeURIComponent(course)), body ? {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...body, courseId:course})
    } : {});
    const value = await response.json();
    if (!response.ok || !value.ok) throw Error(value.error || '图谱读取失败');
    return value;
  }
  async function favoritesApi(body) {
    const response = await window.XueyaPlatform.spaceFetch('/api/learning/space/favorites' + (body ? '/toggle' : ''), body ? {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...body})
    } : {});
    const value = await response.json();
    if (!response.ok || !value.ok) throw Error(value.error || '收藏服务暂不可用');
    return value;
  }

  async function mount(target, course, options) {
    const stamp = ++epoch;
    clearTimeout(timer);
    detach();
    const given = typeof options === 'string' ? {reference: options} : (options || {});
    let reference = given.reference || '', focus = given.focus || null;
    const cacheKey = scopedKey(course);
    let data, signature = '', subject = '', filter = '', search = '';
    let expanded = {1: '', 2: '', 3: ''};
    let viewport, favorites = new Map(), pop = null, submitting = false, pendingJump = '';
    let concepts = new Map(), themes = new Map(), children = new Map(), subjects = [];
    const stateKey = (window.XueyaDataKey || ((k) => k))('course-graph-view:' + course);
    try { const old = JSON.parse(sessionStorage.getItem(stateKey) || '{}');
      subject = old.subject || '';
      expanded = {1: (old.expanded && old.expanded[1]) || '', 2: (old.expanded && old.expanded[2]) || '', 3: (old.expanded && old.expanded[3]) || ''};
      viewport = old.viewport;
    } catch {}
    const remember = () => { try { sessionStorage.setItem(stateKey, JSON.stringify({subject, expanded, viewport})); } catch {} };
    const alive = () => stamp === epoch && target.isConnected && scopedKey(course) === cacheKey;
    if (!snapshots.has(cacheKey)) target.innerHTML = '<p role="status">正在读取课程书架…</p>';
    const chapterNumber = text => {
      if (/^\d+$/.test(text)) return Number(text);
      const digits={'零':0,'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'两':2};
      if (text.includes('十')) { const [a,b]=text.split('十'); return (digits[a]||1)*10+(digits[b]||0); }
      return digits[text] ?? Infinity;
    };
    const orderOf = d => {
      const chapter=d.name.match(/第\s*([0-9零一二三四五六七八九十两]+)\s*章/);
      const part=d.name.match(/[（(]\s*(\d+)\s*[）)]/);
      const week=d.name.match(/week\s*(\d+)/i);
      return [chapter?chapterNumber(chapter[1]):Infinity,part?Number(part[1]):0,week?Number(week[1]):Infinity];
    };
    const documents = () => data.documents.filter(d => d.ready && (!subject || d.subject === subject)).sort((a,b)=>{
      const aa=orderOf(a),bb=orderOf(b);
      for(let i=0;i<aa.length;i++)if(aa[i]!==bb[i])return aa[i]<bb[i]?-1:1;
      return a.name.localeCompare(b.name,'zh-CN',{numeric:true});
    });
    const sectionsUnder = docId => {
      const out = [], stack = [...(children.get(docId) || [])];
      while (stack.length) {
        const id = stack.shift();
        const node = concepts.get(id);
        if (node) { out.push(node); continue; }
        if (themes.has(id)) stack.push(...(children.get(id) || []));
      }
      return out;
    };
    const sectionsOfSubject = () => [...new Map(documents().flatMap(d => sectionsUnder(d.id)).map(n => [n.id, n])).values()];
    const questionCount = nodes => new Set(nodes.flatMap(n => [...n.questionIds, ...(n.fixedQuestions || []).map(q => q.id)])).size;

    function index() {
      concepts = new Map(data.nodes.filter(n => n.kind === 'concept').map(n => [n.id, n]));
      themes = new Map(data.nodes.filter(n => n.kind === 'theme').map(n => [n.id, n]));
      children = new Map();
      for (const edge of data.edges) {
        if (!children.has(edge.source)) children.set(edge.source, []);
        if (!children.get(edge.source).includes(edge.target)) children.get(edge.source).push(edge.target);
      }
      subjects = [...new Set(data.documents.filter(d => d.ready).map(d => d.subject))];
      if (subject && !subjects.includes(subject)) { subject = ''; expanded = {1: '', 2: '', 3: ''}; }
      // Keep the restored expansion path consistent with the current data.
      if (expanded[1] && !documents().some(d => d.id === expanded[1])) expanded[1] = '';
      if (expanded[1] && expanded[2] && !(children.get(expanded[1]) || []).includes(expanded[2])) expanded[2] = '';
      if (expanded[2] && expanded[3] && !(children.get(expanded[2]) || []).includes(expanded[3])) expanded[3] = '';
      if (expanded[1] && !expanded[2]) expanded[3] = '';
    }
    function schedule() {
      clearTimeout(timer);
      if (alive()) timer = setTimeout(() => document.hidden ? schedule() : load(), data?.coverage.pendingJobs ? 8000 : 15000);
    }
    function apply(next) {
      const nextSignature = JSON.stringify(next);
      // Keep the currently rendered data, answers and popup intact while editing.
      const busy = target.querySelector('[data-quiz-card]') || pop?.overlay.isConnected ||
        (target.contains(document.activeElement) && document.activeElement.matches('input,textarea,select'));
      if (data && nextSignature !== signature && busy) return;
      data = next; index();
      if (reference || focus) {
        const node = resolveTarget(reference, focus);
        reference = ''; focus = null;
        if (node) {
          if (!subject) subject = data.documents.find(d => d.id === node.references?.[0]?.documentId)?.subject || subjects[0] || '';
          pendingJump = node.id;
        }
      }
      if (nextSignature !== signature) { signature = nextSignature; draw(); }
      if (pendingJump) { const id = pendingJump; pendingJump = ''; requestAnimationFrame(() => queueJump(id, true)); }
      const status = target.querySelector('[data-cg-load-status]');
      if (status) status.textContent = '';
    }
    const resolveTarget = (referenceId, focusTarget) => {
      if (focusTarget?.nodeId && concepts.has(focusTarget.nodeId)) return concepts.get(focusTarget.nodeId);
      if (referenceId) {
        const node = [...concepts.values()].find(n => n.references?.some(r => r.materialId === referenceId));
        if (node) return node;
      }
      return null;
    };
    let loading = false, refreshAgain = false;
    async function load() {
      if (!alive() || loading) return;
      loading = true;
      try {
        const next = await read(course, cacheKey);
        if (!alive()) return;
        apply(next);
      } catch (error) {
        if (!alive()) return;
        if (['AUTH_REQUIRED','AUTH_SCOPE_MISMATCH','FORBIDDEN','COURSE_NOT_FOUND'].includes(error.code || error.message)) {
          snapshots.delete(cacheKey); data = null;
          target.innerHTML = `<p role="alert">${e(messageFor(error.message))}</p>`;
          return;
        }
        const status = target.querySelector('[data-cg-load-status]');
        if (status) status.textContent = '更新暂不可用，当前内容已保留。' + messageFor(error.message);
        else target.innerHTML = `<p role="alert">${e(messageFor(error.message))}</p>`;
      } finally {
        loading = false;
        if (alive() && refreshAgain) { refreshAgain = false; void load(); }
        else schedule();
      }
    }

    function coverage() {
      const c = data.coverage;
      return `<details class="cg-coverage"><summary>资料生成进度 · 已处理 ${c.completedRanges}/${c.totalRanges} 批${c.pendingJobs ? ' · 正在处理 ' + c.pendingJobs + ' 批' : ''}</summary>
        <p>${c.questions}道已保存题 · ${data.blocked.length}批需核对 · ${c.unreadyDocuments}份未就绪。${c.inputComplete ? '当前可信输入均已处理，知识完整性仍待审校。' : '导图展示已保存的知识点，尚未完成全文提取。'}主题分组属于导航层级，不计入知识点总数。AI题目未经独立审校。</p>
        <details><summary>继续提取（调用外部模型）</summary><p>当前账号全部可访问资料还有${c.remainingCalls}批未提交。${subject || filter ? '本次仅提交“' + e(subject || filter) + '”范围内尚未开始的批次。' : ''}每批最多一次请求，成功批次复用，失败或状态未知不自动重试。</p>
        <label>本次最多调用次数 <input data-cg-limit type="number" min="1" max="50" value="10"></label>
        <label><input type="checkbox" data-cg-consent> 同意将所选范围发送给配置的外部模型并产生费用</label>
        <button type="button" class="button button-outline" data-cg-continue ${!c.remainingCalls || !data.available || submitting ? 'disabled' : ''}>继续提取</button><p data-cg-message role="status"></p>
        ${data.blocked.map(b => `<p>需核对：${e(messageFor(b.error || b.status))}。不会自动重放。</p>`).join('')}</details></details>`;
    }
    function draw() {
      if (!alive()) return;
      if (!subject) drawShelf(); else drawMap();
      remember();
      target.insertAdjacentHTML('beforeend', coverage() + '<p data-cg-load-status role="status"></p>');
      target.querySelector('[data-cg-continue]').onclick = async event => {
        const button = event.currentTarget, message = target.querySelector('[data-cg-message]');
        const limit = Number(target.querySelector('[data-cg-limit]').value);
        if (!target.querySelector('[data-cg-consent]').checked) { message.textContent = '请先确认外发和费用。'; return; }
        if (!Number.isInteger(limit) || limit < 1 || limit > 50) { message.textContent = '调用次数须为1至50之间的整数。'; return; }
        if (submitting) return;
        submitting = true; button.disabled = true;
        try {
          const result = await api(course, {confirmedExternal:true, callLimit:limit, subject:subject || filter});
          if (alive()) { message.textContent = `已提交${result.jobIds.length}批，可离开，后台继续处理。`; clearTimeout(timer); timer = setTimeout(load, 8000); }
        } catch (error) { if (alive()) message.textContent = messageFor(error.message); }
        finally { submitting = false; if (alive()) button.disabled = false; }
      };
    }

    function drawShelf() {
      const books = subjects.filter(s => !filter || s === filter);
      target.innerHTML = `<div class="cg-shelf-heading"><div><span class="cg-eyebrow">我的课程书架</span><h2>把一门课，读成一张知识地图</h2><p>每本课程书汇集同一科目的已有资料。点击封面，打开思维导图。</p></div>
        <label class="form-field">科目<select data-cg-subject><option value="">全部已有科目</option>${subjects.map(s => `<option ${s === filter ? 'selected' : ''}>${e(s)}</option>`).join('')}</select></label></div>
        <div class="cg-books">${books.map((s, i) => {
          const docs = data.documents.filter(d => d.ready && d.subject === s);
          const unique = [...new Map(docs.flatMap(d => sectionsUnder(d.id)).map(n => [n.id, n])).values()];
          return `<button type="button" class="cg-book" data-cg-book="${e(s)}" aria-label="打开${e(s)}思维导图" style="--book-hue:${[250,200,155,320][i % 4]}">
            <span class="cg-book-cover"><span class="cg-book-edition">课程知识手册 <span>LEARNING ATLAS</span></span><strong>${e(s)}</strong><span class="cg-book-subtitle">从资料出发 · 串联知识与练习</span>
            <svg class="cg-cover-art" viewBox="0 0 240 160" aria-hidden="true"><path d="M120 84 48 36M120 84 194 40M120 84 58 134M120 84 194 128M48 36 18 76M194 40 224 78"/><circle cx="120" cy="84" r="26"/><circle cx="48" cy="36" r="14"/><circle cx="194" cy="40" r="18"/><circle cx="58" cy="134" r="18"/><circle cx="194" cy="128" r="13"/><circle cx="18" cy="76" r="6"/><circle cx="224" cy="78" r="7"/></svg>
            <span class="cg-book-footer">${docs.length}份资料汇编 <span>打开导图 ↗</span></span></span>
            <span class="cg-book-caption"><strong>${e(s)}</strong><small data-cg-count>${unique.length}个知识点 · ${questionCount(unique)}道题</small><small>${unique.length ? '已有部分知识内容 · 可进入学习' : '资料已就绪 · 知识点尚待生成'}</small></span></button>`;
        }).join('') || '<p class="cg-empty">暂无可信解析资料。上传并完成解析后，这里会出现对应的课程书。</p>'}</div>`;
      target.querySelector('[data-cg-subject]').onchange = event => { filter = event.target.value; draw(); };
      target.querySelectorAll('[data-cg-book]').forEach(button => button.onclick = () => {
        subject = button.dataset.cgBook; expanded = {1: '', 2: '', 3: ''}; search = ''; draw();
        target.querySelector('[data-cg-back]')?.focus({preventScroll:true});
      });
    }

    function drawMap() {
      const docs = documents(), nodes = sectionsOfSubject(), doc = docs.find(d => d.id === expanded[1]);
      target.innerHTML = `<section class="cg-reader"><div class="cg-reader-heading"><button type="button" class="button button-outline" data-cg-back>← 返回书架</button><div><span class="cg-eyebrow">${e(subject)} / 知识图谱</span><h2>${e(doc ? titleOf(doc.title || doc.name) : subject)}</h2></div><span class="cg-reader-count">${docs.length}份资料 · ${nodes.length}个知识点 · ${questionCount(nodes)}道题</span></div>
        <div class="cg-map-area"><div class="cg-map-toolbar"><button class="button button-outline" data-cg-overview>课程总览</button><button class="button button-outline" data-cg-zoom="0.85" aria-label="放大导图">＋</button><button class="button button-outline" data-cg-zoom="1.18" aria-label="缩小导图">−</button><button class="button button-outline" data-cg-fit>适应画布</button><label class="cg-search">查找知识点<input type="search" data-cg-search placeholder="输入名称" value="${e(search)}"></label></div>
        <div class="cg-search-results" data-cg-results></div><div class="cg-map" data-cg-map></div>
        <p class="cg-map-legend"><span>● 课程 / 资料 / 主题</span><span>○ 知识点与固定练习</span><span>点击资料或主题逐层展开 · 点击知识点打开题目窗口 · 滚轮缩放 · 拖动画布平移</span></p></div></section>`;
      target.querySelector('[data-cg-back]').onclick = () => { const previous = subject; subject = ''; expanded = {1: '', 2: '', 3: ''}; draw(); target.querySelectorAll('[data-cg-book]').forEach(b => { if (b.dataset.cgBook === previous) b.focus({preventScroll:true}); }); };
      target.querySelector('[data-cg-overview]').onclick = () => { expanded = {1: '', 2: '', 3: ''}; remember(); drawCanvas(); };
      target.querySelector('[data-cg-search]').oninput = event => { search = event.target.value; drawSearch(); };
      drawCanvas(); drawSearch();
    }

    function drawSearch() {
      const box = target.querySelector('[data-cg-results]');
      if (!box) return;
      const term = search.trim().toLocaleLowerCase();
      const matches = sectionsOfSubject().filter(n => n.label.toLocaleLowerCase().includes(term));
      box.innerHTML = term ? (matches.slice(0, 30).map(n => {
        const doc = data.documents.find(d => d.id === n.references?.[0]?.documentId) || {};
        return `<button type="button" data-cg-result="${e(n.id)}">${e(n.label)}<small>${e(titleOf(doc.title || doc.name || ''))}${(n.themePath || []).length ? ' · ' + e(n.themePath.join(' / ')) : ''}</small></button>`;
      }).join('') || '<p>没有匹配的已保存知识点。</p>') : '';
      box.querySelectorAll('[data-cg-result]').forEach(b => b.onclick = () => jumpTo(b.dataset.cgResult));
      // A unique hit is a direct jump: expand its path and open the popup.
      if (term && matches.length === 1) jumpTo(matches[0].id);
    }
    function jumpTo(nodeId) {
      search = '';
      const input = target.querySelector('[data-cg-search]');
      if (input) input.value = '';
      queueJump(nodeId, true);
    }
    function queueJump(nodeId, open) {
      const node = concepts.get(nodeId);
      if (!node) return;
      const documentId = node.references?.[0]?.documentId || '';
      if (!documents().some(d => d.id === documentId)) { if (window.toast) window.toast('该知识点已不可用。'); return; }
      expanded[1] = documentId;
      expanded[2] = node.themeIds?.[0] && (children.get(documentId) || []).includes(node.themeIds[0]) ? node.themeIds[0] : '';
      expanded[3] = expanded[2] && node.themeIds?.[1] && (children.get(expanded[2]) || []).includes(node.themeIds[1]) ? node.themeIds[1] : '';
      remember(); drawCanvas(); drawSearch();
      requestAnimationFrame(() => {
        const element = canvasNode(nodeId);
        centerOn(element);
        if (open) openPopup(node, element);
        else element?.focus?.({preventScroll:true});
      });
    }
    const canvasNode = id => target.querySelector(`[data-cg-node="${CSS.escape(id)}"],[data-cg-parent="${CSS.escape(id)}"]`);

    function visibleRows() {
      const rows = [documents()];
      const level = parentId => (children.get(parentId) || []).map(id => themes.get(id) || concepts.get(id)).filter(Boolean);
      rows.push(expanded[1] ? level(expanded[1]) : []);
      rows.push(expanded[2] && themes.has(expanded[2]) ? level(expanded[2]) : []);
      rows.push(expanded[3] && themes.has(expanded[3]) ? level(expanded[3]) : []);
      return rows;
    }

    function updateCanvasMarkup(mapBox, markup) {
      const template = document.createElement('template');
      template.innerHTML = markup;
      const nextSvg = template.content.querySelector('.cg-star-map');
      const svg = mapBox.querySelector('.cg-star-map');
      const keyOf = element => element.dataset.cgKey
        || element.dataset.cgParent || element.dataset.cgNode || element.classList[0];
      const enter = element => {
        if (element.matches('.cg-star-root, .cg-chapter, .cg-theme, .cg-leaf, .cg-star-rail')) {
          element.classList.add('cg-enter');
          element.addEventListener('animationend', () => element.classList.remove('cg-enter'), {once: true});
        }
      };
      if (!svg) {
        Array.from(nextSvg.children).forEach(enter);
        mapBox.append(template.content);
        return;
      }

      const existing = new Map(Array.from(svg.children, element => [keyOf(element), element]));
      const nextElements = Array.from(nextSvg.children);
      const nextKeys = new Set(nextElements.map(keyOf));
      existing.forEach((element, key) => {
        if (!nextKeys.has(key)) element.remove();
      });
      let previous = null;
      for (const next of nextElements) {
        const key = keyOf(next);
        const current = existing.get(key);
        const element = current || next;
        if (current) {
          for (const {name, value} of next.attributes) {
            const updated = name === 'class' && current.classList.contains('cg-enter') ? value + ' cg-enter' : value;
            if (current.getAttribute(name) !== updated) current.setAttribute(name, updated);
          }
          if (current.innerHTML !== next.innerHTML) current.innerHTML = next.innerHTML;
        } else {
          enter(element);
        }
        const insertionPoint = previous ? previous.nextElementSibling : svg.firstElementChild;
        if (element !== insertionPoint) svg.insertBefore(element, insertionPoint);
        previous = element;
      }
    }

    function drawCanvas() {
      const mapBox = target.querySelector('[data-cg-map]');
      if (!mapBox) return;
      const rows = visibleRows();
      const W = 1620;
      const rowH = [78, 62, 62, 56], colX = [60, 350, 660, 950, 1240], colW = [250, 260, 250, 250, 330];
      const H = Math.max(640, ...rows.map((r, i) => r.length * rowH[i] + 190));
      const yOf = (depth, i) => (H - rows[depth].length * rowH[depth]) / 2 + i * rowH[depth] + rowH[depth] / 2;
      const connect = (x1, y1, x2, y2) => { const bend = (x1 + x2) / 2; return `M${x1} ${y1} C${bend} ${y1},${bend} ${y2},${x2} ${y2}`; };
      const rootY = H / 2, rootX = colX[0], rootW = colW[0];
      const rails = [];
      rows[0].forEach((d, i) => rails.push({id: d.id, d: connect(rootX + rootW, rootY, colX[1], yOf(0, i)), on: expanded[1] === d.id}));
      for (let depth = 1; depth <= 3; depth++) {
        const parentId = [expanded[1], expanded[2], expanded[3]][depth - 1];
        if (!parentId) continue;
        const parentY = depth === 1 ? yOf(0, documents().findIndex(d => d.id === parentId)) : yOf(depth - 1, rows[depth - 1].findIndex(n => n.id === parentId));
        rows[depth].forEach((n, i) => rails.push({id: n.id, d: connect(colX[depth] + colW[depth], parentY, colX[depth + 1], yOf(depth, i)), on: depth < 3 && expanded[depth + 1] === n.id}));
      }
      const docSub = d => {
        const kids = children.get(d.id) || [];
        const themeCount = kids.filter(id => themes.has(id)).length;
        const total = sectionsUnder(d.id).length;
        return themeCount ? `${themeCount}个主题 · ${total}个知识点` : `${total}个知识点`;
      };
      const nodeMarkup = (n, depth, x, w, y, i) => {
        if (n.kind === 'theme') {
          const isExpanded = expanded[depth] === n.id;
          const count = (children.get(n.id) || []).length;
          return `<g class="cg-theme${isExpanded?' is-active':''}" style="--i:${i}" transform="translate(${x} ${y-24})" tabindex="0" role="button" aria-expanded="${isExpanded}" aria-label="主题 ${e(n.label)}，${count}个子节点" data-cg-parent="${e(n.id)}"><rect width="${w}" height="48" rx="13"/><text x="15" y="21">${e(clip(n.label,16))}</text><text class="cg-star-sub" x="15" y="38">${count}个子节点</text><title>${e(n.label)}</title></g>`;
        }
        const fixed = (n.fixedQuestions || []).length, material = n.questionIds.length;
        const rating = Number.isInteger(n.difficulty?.stars) ? Math.max(1, Math.min(5, n.difficulty.stars)) : 0;
        const ratingText = rating ? '★'.repeat(rating) + '☆'.repeat(5 - rating) + ' · ' : '';
        return `<g class="cg-leaf${favorites.has(n.id)?' is-favorited':''}" style="--i:${i}" transform="translate(${x} ${y-22})" tabindex="0" role="button" aria-label="${e(n.label)}，${rating ? `参考难度 ${rating}/5 星，` : ''}${fixed+material}道关联题，打开题目窗口" data-cg-node="${e(n.id)}"><rect width="${w}" height="44" rx="12"/><circle cx="16" cy="22" r="4"/>${favorites.has(n.id)?`<text class="cg-leaf-star" x="${w-30}" y="27">★</text>`:''}<text x="30" y="19">${e(clip(n.label,20))}</text><text class="cg-star-sub" x="30" y="36">${ratingText}${fixed}道固定练习 · ${material}道资料题</text><title>${e(n.label)}</title></g>`;
      };
      const firstDraw = !mapBox.firstElementChild;
      updateCanvasMarkup(mapBox, `<div class="cg-nebula"><div class="cg-nebula-heading"><span>✦ 知识星轨</span><span>${e(subject)} · ${documents().length}份资料 · 逐层展开</span></div>
        <svg class="cg-star-map" role="group" aria-label="${e(subject)}知识图谱">
        <defs><linearGradient id="cg-rail"><stop stop-color="#ffd166"/><stop offset="1" stop-color="#38bdf8"/></linearGradient></defs>
        <g class="cg-stars" aria-hidden="true">${Array.from({length:65},(_,i)=>`<circle cx="${(i*173+31)%W}" cy="${(i*97+17)%H}" r="${i%3===0?1.4:.7}"/>`).join('')}</g>
        ${rails.map((r,i)=>`<path data-cg-key="rail:${e(r.id)}" class="cg-star-rail${r.on?' is-active':''}" d="${r.d}" pathLength="1" style="--i:${i}"/>${r.on?`<path data-cg-key="flow:${e(r.id)}" class="cg-star-flow" d="${r.d}"/>`:''}`).join('')}
        <g class="cg-star-root" transform="translate(${rootX} ${rootY - 40})" role="img" aria-label="${e(subject)}">
          <title>${e(subject)}</title><rect width="${rootW}" height="80" rx="18"/>
          <text x="${rootW / 2}" y="30" class="cg-star-sub" text-anchor="middle">课程主题</text>
          <text x="${rootW / 2}" y="58" class="cg-star-root-title" text-anchor="middle">${e(clip(subject,9))}</text></g>
        ${rows[0].map((d,i)=>`<g class="cg-chapter${expanded[1]===d.id?' is-active':''}" style="--i:${i}" transform="translate(${colX[1]} ${yOf(0,i)-27})" tabindex="0" role="button" aria-expanded="${expanded[1]===d.id}" aria-label="${e(titleOf(d.title||d.name))}" data-cg-parent="${e(d.id)}"><rect width="${colW[1]}" height="54" rx="15"/><text x="16" y="23">${e(clip(titleOf(d.title||d.name),22))}</text><text class="cg-star-sub" x="16" y="42">${e(docSub(d))}</text><title>${e(d.name)}</title></g>`).join('')}
        ${rows[1].map((n,i)=>nodeMarkup(n,2,colX[2],colW[2],yOf(1,i),i)).join('')}
        ${rows[2].map((n,i)=>nodeMarkup(n,3,colX[3],colW[3],yOf(2,i),i)).join('')}
        ${rows[3].map((n,i)=>nodeMarkup(n,4,colX[4],colW[4],yOf(3,i),i)).join('')}
        </svg><p class="cg-star-footer">点击资料或主题展开一级 · 点击知识点打开题目窗口 · 滚轮以指针为中心缩放 · 空白处拖动平移</p></div>`);
      const bind = (selector, action) => mapBox.querySelectorAll(selector).forEach(el => {
        el.onclick = () => action(el);
        el.onkeydown = ev => {if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();action(el);}};
      });
      bind('[data-cg-parent]', el => toggleBranch(el.dataset.cgParent));
      bind('[data-cg-node]', el => { const node = concepts.get(el.dataset.cgNode); if (node) openPopup(node, el); });

      const svg = mapBox.querySelector('.cg-star-map');
      if (!viewport || viewport.length !== 4) viewport = [0, 0, W, H];
      const applyView = () => { svg.setAttribute('viewBox', viewport.join(' ')); remember(); };
      applyView();
      const zoomAt = (factor, cx, cy) => {
        const next = Math.min(Math.max(viewport[2] * factor, 300), W * 2.4);
        const actual = next / viewport[2];
        viewport = [cx - (cx - viewport[0]) * actual, cy - (cy - viewport[1]) * actual, viewport[2] * actual, viewport[3] * actual];
        applyView();
      };
      const pointerPoint = event => {
        const rect = svg.getBoundingClientRect();
        const scale = viewport[2] / Math.max(rect.width, 1);
        return {x: viewport[0] + (event.clientX - rect.left) * scale, y: viewport[1] + (event.clientY - rect.top) * scale};
      };
      target.querySelectorAll('[data-cg-zoom]').forEach(b => b.onclick = () => {
        zoomAt(Number(b.dataset.cgZoom), viewport[0] + viewport[2] / 2, viewport[1] + viewport[3] / 2);
      });
      target.querySelector('[data-cg-fit]').onclick = () => {
        // Fit the currently visible nodes, not the whole logical canvas.
        const boxes = [[rootX, rootY - 40, rootW, 80]];
        rows.forEach((r, depth) => r.forEach((_, i) => boxes.push([colX[depth + 1], yOf(depth, i) - rowH[depth] / 2, colW[depth + 1], rowH[depth]])));
        const minX = Math.min(...boxes.map(b => b[0])), minY = Math.min(...boxes.map(b => b[1]));
        const maxX = Math.max(...boxes.map(b => b[0] + b[2])), maxY = Math.max(...boxes.map(b => b[1] + b[3]));
        const pad = 50;
        viewport = [minX - pad, minY - pad, Math.min(maxX - minX + pad * 2, W * 2.4), maxY - minY + pad * 2];
        applyView();
      };
      if (!firstDraw) return;
      svg.addEventListener('wheel', event => {
        event.preventDefault();
        const point = pointerPoint(event);
        zoomAt(event.deltaY < 0 ? 0.9 : 1 / 0.9, point.x, point.y);
      }, {passive: false});
      let drag = null;
      svg.addEventListener('pointerdown', event => {
        if (event.button !== 0 || event.target.closest('[role="button"]')) return;
        drag = {x: event.clientX, y: event.clientY};
        svg.setPointerCapture(event.pointerId);
      });
      svg.addEventListener('pointermove', event => {
        if (!drag) return;
        const rect = svg.getBoundingClientRect();
        const scale = viewport[2] / Math.max(rect.width, 1);
        viewport[0] -= (event.clientX - drag.x) * scale;
        viewport[1] -= (event.clientY - drag.y) * scale;
        if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 4) svg.classList.add('cg-panning');
        drag = {x: event.clientX, y: event.clientY};
        applyView();
      });
      const endDrag = () => { drag = null; svg.classList.remove('cg-panning'); };
      svg.addEventListener('pointerup', endDrag);
      svg.addEventListener('pointercancel', endDrag);
    }

    function centerOn(element) {
      const svg = target.querySelector('.cg-star-map');
      if (!element || !svg || !viewport) return;
      const point = (element.getAttribute('transform') || '').match(/translate\(([-\d.]+) ([-\d.]+)\)/);
      if (!point) return;
      const x = Number(point[1]), y = Number(point[2]);
      viewport[0] = x - viewport[2] * .3;
      viewport[1] = y - viewport[3] * .5;
      svg.setAttribute('viewBox', viewport.join(' '));
      remember();
    }

    function toggleBranch(id) {
      const theme = themes.get(id);
      const depth = theme ? theme.level + 1 : (documents().some(d => d.id === id) ? 1 : 0);
      if (!depth) return;
      expanded[depth] = expanded[depth] === id ? '' : id;
      for (let d = depth + 1; d <= 3; d++) expanded[d] = '';
      remember(); drawCanvas();
    }

    /* ---- Knowledge point popup: fixed practice, material questions, favorites. ---- */
    function openPopup(node, origin) {
      closePopup(true);
      const doc = data.documents.find(d => d.id === node.references?.[0]?.documentId);
      const themePath = node.themePath || [];
      const fixed = node.fixedQuestions || [];
      const difficulty = node.difficulty;
      const stars = Number.isInteger(difficulty?.stars) ? Math.max(1, Math.min(5, difficulty.stars)) : 0;
      const overlay = document.createElement('div');
      overlay.className = 'cg-pop-overlay';
      overlay.innerHTML = `<div class="cg-pop" role="dialog" aria-modal="true" aria-labelledby="cgPopTitle" data-cg-pop>
        <header class="cg-pop-head">
          <p class="cg-pop-breadcrumb">${e(doc ? titleOf(doc.title || doc.name) : '课程资料')}${themePath.map(t => ` <span aria-hidden="true">›</span> ${e(t)}`).join('')}</p>
          <div class="cg-pop-title-row">
            <h3 class="cg-pop-title" id="cgPopTitle">${e(node.label)}</h3>
            <button type="button" class="cg-pop-star" data-cg-star aria-pressed="false" aria-label="收藏知识点" title="收藏知识点"><span aria-hidden="true">★</span></button>
            <button type="button" class="cg-pop-close" data-cg-pop-close aria-label="关闭题目窗口" title="关闭"><span aria-hidden="true">✕</span></button>
          </div>
        </header>
        <div class="cg-pop-body" data-cg-pop-body>
          <section class="cg-pop-section cg-pop-introduction" aria-labelledby="cgPopIntroTitle">
            <h4 id="cgPopIntroTitle">知识点介绍 <small>${e(node.introductionSource || '资料简介')}</small></h4>
            <p>${e(node.introduction || node.descriptions?.join(' ') || '当前资料尚未提供正文简介。')}</p>
          </section>
          <section class="cg-pop-section cg-pop-difficulty" aria-labelledby="cgPopDifficultyTitle">
            <div class="cg-pop-difficulty-heading"><h4 id="cgPopDifficultyTitle">参考难度</h4>
              ${stars ? `<span class="cg-difficulty-stars" role="img" aria-label="难度 ${stars} / 5 星"><span aria-hidden="true">${'★'.repeat(stars)}<span class="cg-difficulty-unfilled">${'☆'.repeat(5 - stars)}</span></span></span><strong>${stars}/5 · ${e(difficulty.label)}</strong>` : '<span>待评估</span>'}
            </div>
            <p>${e(difficulty?.reason || '暂无难度依据。')}</p>
            <small>按知识点主题估计，5 星最高，供安排学习顺序参考。</small>
          </section>
          ${fixed.length || node.questionIds.length ? '' : '<p class="cg-pop-empty">暂无关联题目</p>'}
          ${fixed.length ? `<section class="cg-pop-section"><h4>课程固定练习</h4>${fixed.map(q => `<a class="cg-pop-question" href="${e(q.url)}"><strong>${e(q.title)}</strong><span>固定练习 ↗</span></a>`).join('')}</section>` : ''}
          <div data-cg-material-questions></div>
        </div></div>`;
      // A transformed/scrolling workspace ancestor can trap a fixed overlay.
      // Attach to the viewport root so long introductions stay usable on mobile.
      document.body.appendChild(overlay);
      pop = {node, overlay, origin: origin || null, focusReturn: origin || canvasNode(node.id)};
      const popEl = overlay.querySelector('[data-cg-pop]');
      const star = overlay.querySelector('[data-cg-star]');
      const syncStar = () => {
        const on = favorites.has(node.id);
        star.setAttribute('aria-pressed', String(on));
        star.setAttribute('aria-label', on ? '取消收藏' : '收藏知识点');
        star.title = on ? '取消收藏' : '收藏知识点';
        star.classList.toggle('is-favorited', on);
      };
      pop.syncStar = syncStar;
      syncStar();
      star.onclick = async () => {
        if (star.disabled) return;
        const wanted = !favorites.has(node.id);
        star.disabled = true;
        try {
          const value = await favoritesApi({courseId: course, documentId: node.references?.[0]?.documentId || '', nodeId: node.id, favorite: wanted});
          favorites = new Map((value.favorites || []).map(f => [f.nodeId, f]));
          syncStar();
          document.dispatchEvent(new CustomEvent('xueya:favorites-changed', {detail: {favorites: value.favorites || [], source: 'graph'}}));
        } catch (error) {
          if (window.toast) window.toast('收藏未保存：' + error.message);
        } finally { star.disabled = false; }
      };
      overlay.querySelector('[data-cg-pop-close]').onclick = () => closePopup();
      overlay.addEventListener('pointerdown', event => { if (event.target === overlay) closePopup(); });
      pop.escape = event => { if (event.key === 'Escape') closePopup(); };
      pop.trap = event => {
        if (event.key !== 'Tab') return;
        const focusables = [...popEl.querySelectorAll('button,a,input,select,[tabindex]:not([tabindex="-1"])')].filter(el => !el.disabled && el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0], last = focusables[focusables.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      };
      document.addEventListener('keydown', pop.escape);
      document.addEventListener('keydown', pop.trap);
      const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (!reduce && origin && origin.getBoundingClientRect) {
        const from = origin.getBoundingClientRect(), box = popEl.getBoundingClientRect();
        popEl.style.transform = `translate(${from.left + from.width / 2 - (box.left + box.width / 2)}px, ${from.top + from.height / 2 - (box.top + box.height / 2)}px) scale(.35)`;
        popEl.style.opacity = '0';
        requestAnimationFrame(() => { popEl.classList.add('is-open'); popEl.style.transform = ''; popEl.style.opacity = ''; });
      } else popEl.classList.add('is-open');
      overlay.querySelector('[data-cg-pop-close]').focus({preventScroll:true});
      if (node.questionIds.length) loadMaterialQuestions(node, overlay);
    }
    async function loadMaterialQuestions(node, overlay) {
      const holder = overlay.querySelector('[data-cg-material-questions]');
      if (!holder) return;
      holder.innerHTML = '<p class="cg-pop-note" role="status">正在读取资料生成题…</p>';
      try {
        const response = await window.XueyaPlatform.spaceFetch('/api/learning/space/materials/concept/' + encodeURIComponent(node.id) + '?courseId=' + encodeURIComponent(course));
        const value = await response.json();
        if (!response.ok || !value.ok) throw Error(value.error || '资料题读取失败');
        const rows = Object.values(value.groups || {}).flat();
        if (!rows.length) { holder.innerHTML = ''; return; }
        holder.innerHTML = `<section class="cg-pop-section"><h4>资料生成题 · ${rows.length}道</h4>${rows.map(q => `<button type="button" class="cg-pop-question" data-cg-material-question="${e(q.id)}"><strong>${e(clip(q.prompt || q.id, 46))}</strong><span>${e(q.difficulty || '待分级')} · 作答 →</span></button>`).join('')}<p class="cg-pop-note">资料生成题未经独立审校</p></section>`;
        holder.querySelectorAll('[data-cg-material-question]').forEach(button => button.onclick = () => {
          // Reuse the persisted concept practice flow inside the popup body.
          const body = overlay.querySelector('[data-cg-pop-body]');
          body.innerHTML = '<div class="cg-pop-practice" data-cg-practice-host></div>';
          window.XueyaConceptPractice.mount(body.querySelector('[data-cg-practice-host]'), node.id, course);
          body.scrollTop = 0;
        });
      } catch (error) { if (holder.isConnected) holder.innerHTML = `<p class="cg-pop-note" role="alert">资料题暂时无法读取：${e(error.message)}</p>`; }
    }
    function closePopup(immediate) {
      if (!pop) return;
      const current = pop; pop = null;
      document.removeEventListener('keydown', current.escape);
      document.removeEventListener('keydown', current.trap);
      const popEl = current.overlay.querySelector('[data-cg-pop]');
      const finish = () => { current.overlay.remove(); current.focusReturn?.focus?.({preventScroll:true}); };
      if (immediate) { finish(); return; }
      const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (!reduce && popEl && current.origin && current.origin.getBoundingClientRect) {
        const from = current.origin.getBoundingClientRect(), box = popEl.getBoundingClientRect();
        popEl.classList.remove('is-open');
        popEl.style.transform = `translate(${from.left + from.width / 2 - (box.left + box.width / 2)}px, ${from.top + from.height / 2 - (box.top + box.height / 2)}px) scale(.35)`;
        popEl.style.opacity = '0';
        setTimeout(finish, 170);
      } else { current.overlay.remove(); current.focusReturn?.focus?.({preventScroll:true}); }
    }

    const refresh = () => { if (!document.hidden) { if (loading) refreshAgain = true; else void load(); } };
    const onFavoritesChanged = event => {
      if (event.detail?.source === 'graph') return;
      const list = event.detail?.favorites;
      if (!Array.isArray(list)) return;
      favorites = new Map(list.map(f => [f.nodeId, f]));
      const node = pop?.node;
      if (node) {
        const star = pop.overlay.querySelector('[data-cg-star]');
        if (star) {
          const on = favorites.has(node.id);
          star.setAttribute('aria-pressed', String(on));
          star.setAttribute('aria-label', on ? '取消收藏' : '收藏知识点');
          star.classList.toggle('is-favorited', on);
        }
      }
      drawCanvas();
    };
    document.addEventListener('xueya:favorites-changed', onFavoritesChanged);
    window.addEventListener('focus', refresh);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('xueya:materials-changed', refresh);
    detach = () => {
      document.removeEventListener('xueya:favorites-changed', onFavoritesChanged);
      window.removeEventListener('focus', refresh);
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener('xueya:materials-changed', refresh);
      closePopup(true);
    };
    if (snapshots.has(cacheKey)) apply(snapshots.get(cacheKey));
    favoritesApi().then(value => { if (alive()) { favorites = new Map((value.favorites || []).map(f => [f.nodeId, f])); pop?.syncStar?.(); if (subject) drawCanvas(); } }).catch(() => {});
    await load();
  }
  window.XueyaCourseGraph = {mount, unmount() { epoch++; clearTimeout(timer); detach(); }};
})();
