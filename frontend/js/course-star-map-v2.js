/* Catalog knowledge star map v2 — layered expansion canvas for #space/learn/<course>/graph.
   Renders the course root plus level-1 chapters, expands one branch at a time, keeps the
   existing layout continuous, supports wheel zoom / drag pan / fit / search / keyboard.
   Data comes from the real catalog graph; mastery comes from the real attempts summary.
   No demo data, no fabricated syllabus marks, no paid model calls. */
(function () {
  'use strict';
  var escapeHTML = (window.XueyaRich && window.XueyaRich.escape) ||
    function (value) { return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]; }); };
  var clip = function (text, limit) { var chars = Array.from(String(text == null ? '' : text)); return chars.length > limit ? chars.slice(0, limit - 1).join('') + '…' : chars.join(''); };
  var dataKey = function (key) { return window.XueyaDataKey ? window.XueyaDataKey(key) : key; };

  var STATUS = {
    mastered: { label: '已掌握', icon: '✓' },
    weak: { label: '待巩固', icon: '!' },
    learning: { label: '学习中', icon: '◔' },
    unstarted: { label: '未学习', icon: '○' },
    none: { label: '暂无配题', icon: '—' }
  };

  function mount(host, options) {
    if (!host) return null;
    var opts = options || {};
    var course = opts.course || {};
    var courseId = String(course.id || '');
    var nodes = Array.isArray(opts.nodes) ? opts.nodes.slice() : [];
    var mastery = opts.mastery || {};
    var onOpenNode = typeof opts.onOpenNode === 'function' ? opts.onOpenNode : function () {};
    var syllabus = opts.syllabus || null;
  var syllabusSet = {};
  ((syllabus && syllabus.nodeIds) || []).forEach(function (id) { syllabusSet[id] = true; });
  var syllabusReady = !!(opts.syllabusReady || (syllabus && syllabus.ready && Object.keys(syllabusSet).length));
    var syllabusNote = opts.syllabusNote || '考纲范围数据未接入：syllabus_mappings 为空，无法按官方考纲筛选；不伪造考纲标记。408 四门课程可在“索引考频”查看已核验真题索引的 topic 聚合（仅元数据）。';
    var favoriteIds = Object.create(null);
    (Array.isArray(opts.favorites) ? opts.favorites : []).forEach(function (id) { favoriteIds[String(id)] = true; });
    var favoriteAvailable = opts.favoriteAvailable !== false;
    var frequency = opts.frequency && opts.frequency.available ? opts.frequency : null;
    var frequencyNodes = (frequency && frequency.nodes) || {};

    var byId = Object.create(null), kids = Object.create(null), order = [];
    nodes.forEach(function (node) {
      byId[node.id] = node;
      var parent = node.parent_id || '';
      (kids[parent] = kids[parent] || []).push(node);
      order.push(node.id);
    });
    Object.keys(kids).forEach(function (key) {
      kids[key].sort(function (a, b) { return (a.sort || 0) - (b.sort || 0) || String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN'); });
    });
    var chapters = kids[''] || [];
    var leafTotal = nodes.filter(function (node) { return (kids[node.id] || []).length === 0; }).length;
    if (!chapters.length) {
      host.innerHTML = '<div class="csm2"><div class="csm2-empty" role="status">该课程暂无已发布的知识节点，无法绘制知识星轨。</div></div>';
      return { destroy: function () { host.innerHTML = ''; }, focusNode: function () {} };
    }

    var storageKey = dataKey('course-star-map-v2:' + courseId);
    var state = { path: [], view: null, mastery: opts.masteryOn !== false, syllabus: false, frequency: false, focusId: '', search: '' };
    try {
      var saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
      if (saved) {
        if (Array.isArray(saved.path)) state.path = saved.path.filter(function (id) { return byId[id]; });
        if (Array.isArray(saved.view) && saved.view.length === 4 && saved.view.every(Number.isFinite)) state.view = saved.view;
        if (typeof saved.mastery === 'boolean') state.mastery = saved.mastery;
      }
    } catch (error) { /* storage is a convenience only */ }

    host.innerHTML = [
      '<div class="csm2" data-csm2>',
      '  <div class="csm2-bar">',
      '    <div class="csm2-tools" role="group" aria-label="星轨视图工具">',
      '      <button type="button" class="csm2-btn" data-csm2-zoom="0.85" aria-label="放大星轨" title="放大">＋</button>',
      '      <button type="button" class="csm2-btn" data-csm2-zoom="1.18" aria-label="缩小星轨" title="缩小">－</button>',
      '      <button type="button" class="csm2-btn" data-csm2-fit>适应画布</button>',
      '      <button type="button" class="csm2-btn csm2-toggle" data-csm2-mastery aria-pressed="true"><span class="material-symbols-outlined" aria-hidden="true">track_changes</span>掌握状态</button>',
      '      <button type="button" class="csm2-btn csm2-toggle" data-csm2-syllabus aria-pressed="false"><span class="material-symbols-outlined" aria-hidden="true">rule</span>考纲范围</button>',
      '      <button type="button" class="csm2-btn csm2-toggle" data-csm2-frequency aria-pressed="false" hidden><span class="material-symbols-outlined" aria-hidden="true">query_stats</span>索引考频</button>',
      '    </div>',
      '    <div class="csm2-search">',
      '      <span class="material-symbols-outlined csm2-search-icon" aria-hidden="true">search</span>',
      '      <input type="search" data-csm2-search aria-label="搜索章节或知识点" placeholder="搜索章节或知识点" autocomplete="off" spellcheck="false">',
      '      <button type="button" class="csm2-search-clear" data-csm2-search-clear aria-label="清空搜索" title="清空搜索">×</button>',
      '      <div class="csm2-results" data-csm2-results role="listbox" aria-label="知识星轨搜索结果" hidden></div>',
      '    </div>',
      '  </div>',
      '  <div class="csm2-banner" data-csm2-banner role="status" hidden></div>',
      '  <div class="csm2-stage" data-csm2-stage>',
      '    <svg class="csm2-svg" data-csm2-svg role="group" aria-label="' + escapeHTML(course.name || '课程') + '知识星轨"></svg>',
      '    <p class="csm2-corner">' + escapeHTML(course.name || '课程') + ' · ' + chapters.length + ' 章 · ' + leafTotal + ' 个知识点</p>',
      '  </div>',
      '  <div class="csm2-foot">',
      '    <ul class="csm2-legend" aria-label="节点状态图例">',
      '      <li class="is-mastered"><span aria-hidden="true">✓</span>已掌握</li>',
      '      <li class="is-weak"><span aria-hidden="true">!</span>待巩固</li>',
      '      <li class="is-learning"><span aria-hidden="true">◔</span>学习中</li>',
      '      <li class="is-unstarted"><span aria-hidden="true">○</span>未学习</li>',
      '      <li class="is-none"><span aria-hidden="true">—</span>暂无配题</li>',
      '    </ul>',
      '    <p class="csm2-tip">点击章节逐层展开 · 点击知识点打开详情 · 滚轮缩放 · 空白处拖动平移 · 节点可 Enter 打开 · Esc 关闭详情</p>',
      '    <p class="csm2-live" data-csm2-live role="status" aria-live="polite"></p>',
      '  </div>',
      '</div>'
    ].join('\n');

    var scope = host.firstElementChild;
    var svg = scope.querySelector('[data-csm2-svg]');
    var stage = scope.querySelector('[data-csm2-stage]');
    var searchInput = scope.querySelector('[data-csm2-search]');
    var searchClear = scope.querySelector('[data-csm2-search-clear]');
    var resultsBox = scope.querySelector('[data-csm2-results]');
    var banner = scope.querySelector('[data-csm2-banner]');
    var live = scope.querySelector('[data-csm2-live]');
    var masteryButton = scope.querySelector('[data-csm2-mastery]');
    var syllabusButton = scope.querySelector('[data-csm2-syllabus]');
    var frequencyButton = scope.querySelector('[data-csm2-frequency]');
    var results = [];
    var activeResult = -1;
    var saveTimer = 0;
    var destroyFns = [];
    var W = 0, H = 0, pos = Object.create(null), visibleLevels = [];

    function statsOf(id) {
      var value = mastery[id];
      return {
        q: value && Number.isInteger(value.questionCount) ? value.questionCount : 0,
        a: value && Number.isInteger(value.attempted) ? value.attempted : 0,
        m: value && Number.isInteger(value.mastered) ? value.mastered : 0
      };
    }
    function statusFromStats(stats) {
      if (!stats.q) return 'none';
      if (!stats.a) return 'unstarted';
      if (stats.m >= stats.q) return 'mastered';
      if (stats.m < stats.a) return 'weak';
      return 'learning';
    }
    function statusOf(id) { return statusFromStats(statsOf(id)); }
    function hasKids(id) { return !!(kids[id] && kids[id].length); }
    function chainOf(id) {
      var chain = [], node = byId[id];
      while (node && node.parent_id) {
        node = byId[node.parent_id];
        if (!node) break;
        chain.unshift(node.id);
      }
      return chain;
    }
    function rollup(id) {
      var total = 0, mastered = 0, started = 0;
      var stack = (kids[id] || []).slice();
      while (stack.length) {
        var node = stack.shift();
        if (hasKids(node.id)) { stack = (kids[node.id] || []).concat(stack); continue; }
        total += 1;
        var status = statusOf(node.id);
        if (status === 'mastered') mastered += 1;
        else if (status === 'weak' || status === 'learning') started += 1;
      }
      return { total: total, mastered: mastered, started: started };
    }
    function levelDepth(items) {
      var sample = items[0];
      var depth = 0, node = sample;
      while (node && node.parent_id) { depth += 1; node = byId[node.parent_id]; }
      return depth;
    }

    function computeLayout() {
      var levels = [{ parent: '', items: chapters }];
      var path = state.path.slice();
      for (var i = 0; i < path.length; i++) {
        var items = kids[path[i]] || [];
        if (!items.length) break;
        levels.push({ parent: path[i], items: items });
      }
      visibleLevels = levels;
      var rowH = 50, pitchGap = 22, pitch = rowH + pitchGap;
      var rows = Math.max(1, Math.ceil(chapters.length / 2));
      var block = rows * rowH + (rows - 1) * pitchGap;
      H = Math.max(500, block + 150);
      levels.forEach(function (level, index) {
        if (!index) return;
        H = Math.max(H, level.items.length * 50 + (level.items.length - 1) * 9 + 150);
      });
      var deepest = levels.length - 1;
      W = 836 + 300 + (deepest > 1 ? (deepest - 1) * 336 : 0) + 24;
      pos = Object.create(null);
      var rootBox = { x: 24, y: H / 2 - 48, w: 176, h: 96 };
      pos['__root__'] = rootBox;
      var top = (H - block) / 2;
      chapters.forEach(function (chapter, i) {
        var col = i % 2, row = Math.floor(i / 2);
        pos[chapter.id] = { x: col === 0 ? 252 : 544, y: top + row * pitch + (col === 1 ? pitch / 2 : 0), w: 260, h: rowH, depth: 0 };
      });
      var centers = chapters.map(function (chapter) { return pos[chapter.id].y + pos[chapter.id].h / 2; });
      pos['__trunk__'] = { x: 224, top: Math.min.apply(null, centers), bottom: Math.max.apply(null, centers) };
      levels.forEach(function (level, index) {
        if (!index) return;
        var parent = pos[level.parent];
        if (!parent) return;
        var count = level.items.length, leafH = 50, leafGap = 9;
        var total = count * leafH + (count - 1) * leafGap;
        var start = parent.y + parent.h / 2 - total / 2;
        var topLimit = 54, bottomLimit = H - 54;
        if (start < topLimit) start = topLimit;
        if (start + total > bottomLimit) start = bottomLimit - total;
        level.items.forEach(function (item, row) {
          pos[item.id] = { x: 836 + (index - 1) * 336, y: start + row * (leafH + leafGap), w: 300, h: leafH, depth: index };
        });
      });
    }

    function sublineFor(node) {
      var stats = statsOf(node.id);
      var status = STATUS[statusOf(node.id)];
      var practice = stats.q ? stats.q + ' 道练习' : '暂无配题';
      if (!state.mastery) return stats.q ? practice : '暂无配题';
      return status.icon + ' ' + status.label + ' · ' + practice;
    }
    function chapterSubline(chapter) {
      var roll = rollup(chapter.id);
      if (!state.mastery) return roll.total + ' 个知识点';
      var text = roll.total + ' 个知识点';
      if (roll.mastered) text += ' · 已掌握 ' + roll.mastered;
      else if (roll.started) text += ' · 学习中 ' + roll.started;
      return text;
    }
    function ariaFor(node) {
      var status = STATUS[statusOf(node.id)];
      var stats = statsOf(node.id);
      var parts = [node.title || ''];
      if (state.mastery) parts.push('掌握状态：' + status.label);
      if (stats.q) parts.push(stats.q + ' 道练习');
      if (favoriteAvailable && favoriteIds[node.id]) parts.push('已收藏');
      if (state.frequency) {
        var record = frequencyNodes[node.id];
        if (record) parts.push('已核验索引出现 ' + record.count + ' 次（仅索引级）');
        else parts.push('未映射到已核验索引');
      }
      if (hasKids(node.id)) {
        parts.push('共 ' + rollup(node.id).total + ' 个知识点');
        parts.push(state.path.indexOf(node.id) >= 0 ? '已展开，按 Enter 收起' : '按 Enter 展开下一级');
      } else {
        parts.push('按 Enter 打开知识点详情');
      }
      return parts.join('，');
    }

    function chapterNumber(id) {
      var index = chapters.map(function (chapter) { return chapter.id; }).indexOf(id);
      return index >= 0 ? String(index + 1).padStart(2, '0') : '';
    }
    function cardMarkup(node, box, mode) {
      var x = box.x, y = box.y, w = box.w, h = box.h;
      var key = 'node:' + node.id;
      var expandable = hasKids(node.id);
      var expanded = state.path.indexOf(node.id) >= 0;
      var status = statusOf(node.id);
      var stats = statsOf(node.id);
      var title = clip(node.title || '', mode === 'chapter' ? 15 : 18);
      var cls = 'csm2-card ' + (mode === 'chapter' ? 'csm2-chapter' : 'csm2-leaf') + ' is-' + status + (expanded ? ' is-expanded' : '') + (state.syllabus && mode !== 'chapter' && Object.keys(syllabusSet).length && !syllabusSet[node.id] ? ' is-out-syllabus' : '');
      var sub = mode === 'chapter' ? chapterSubline(node) : sublineFor(node);
      var right = '';
      if (mode === 'chapter') {
        right = '<text class="csm2-chevron" x="' + (w - 20) + '" y="' + (h / 2 + 5) + '" text-anchor="middle" aria-hidden="true">' + (expanded ? '⌃' : '⌄') + '</text>';
      } else {
        right = '<text class="csm2-count" x="' + (w - 14) + '" y="' + (h / 2 + 4) + '" text-anchor="end">' + (stats.q ? stats.q + '题' : '—') + '</text>';
      }
      var seqNumber = mode === 'chapter' && node.parent_id == null ? chapterNumber(node.id) : '';
      var textX = seqNumber ? 40 : 28;
      var favorite = favoriteAvailable && !!favoriteIds[node.id];
      var frequencyRecord = state.frequency ? frequencyNodes[node.id] : null;
      var badge = (favorite ? '★' : '') + (frequencyRecord ? (favorite ? ' ' : '') + '频' + frequencyRecord.count : '');
      var badgeMarkup = badge
        ? '<text class="csm2-count csm2-badge" x="' + (w - 14) + '" y="16" text-anchor="end" fill="#f6c453">' + escapeHTML(badge) + '</text>'
        : '';
      var lead = seqNumber
        ? '<rect class="csm2-seq-badge" x="10" y="' + (h / 2 - 11) + '" width="22" height="22" rx="7" aria-hidden="true"/><text class="csm2-seq" x="21" y="' + (h / 2 + 4) + '" text-anchor="middle" aria-hidden="true">' + escapeHTML(seqNumber) + '</text>'
        : '<circle class="csm2-status-dot" cx="15" cy="' + (h / 2) + '" r="4" aria-hidden="true"/>';
      return '<g data-csm2-key="' + escapeHTML(key) + '" class="' + cls + '" transform="translate(' + x + ' ' + y + ')" role="button" tabindex="0" data-csm2-node="' + escapeHTML(node.id) + '" aria-label="' + escapeHTML(ariaFor(node)) + '"' + (expandable ? ' aria-expanded="' + (expanded ? 'true' : 'false') + '"' : '') + '>' +
        '<rect width="' + w + '" height="' + h + '" rx="' + (mode === 'chapter' ? 13 : 11) + '"/>' +
        lead +
        '<text class="csm2-title" x="' + textX + '" y="22">' + escapeHTML(title) + '</text>' +
        '<text class="csm2-sub" x="' + textX + '" y="40">' + escapeHTML(sub) + '</text>' +
        right +
        badgeMarkup +
        '<title>' + escapeHTML(node.title || '') + (favorite ? '（已收藏）' : '') +
        (frequencyRecord ? '（已核验索引 ' + frequencyRecord.count + ' 次，仅索引元数据）' : '') +
        (expandable ? '（' + (expanded ? '收起' : '展开') + '）' : '') + '</title>' +
        '</g>';
    }

    function railPath(from, to) {
      var dx = Math.max(24, (to.x - from.x) / 2);
      return 'M' + from.x + ' ' + from.y + ' C' + (from.x + dx) + ' ' + from.y + ',' + (to.x - dx) + ' ' + to.y + ',' + to.x + ' ' + to.y;
    }
    function railMarkup(from, to, active, id) {
      var d = railPath(from, to);
      return '<path data-csm2-key="rail:' + escapeHTML(id) + '" class="csm2-rail' + (active ? ' is-active' : '') + '" d="' + d + '"/>' +
        (active ? '<path data-csm2-key="flow:' + escapeHTML(id) + '" class="csm2-flow" d="' + d + '" pathLength="1"/>' : '');
    }

    function partsMarkup() {
      var parts = [];
      var root = pos['__root__'];
      parts.push('<g data-csm2-key="stars" class="csm2-stars" aria-hidden="true">' + starMarkup() + '</g>');
      var rails = [];
      var trunk = pos['__trunk__'];
      var rootPoint = { x: root.x + root.w, y: root.y + root.h / 2 };
      rails.push('<path data-csm2-key="trunk-link" class="csm2-rail csm2-trunk-link" d="M' + rootPoint.x + ' ' + rootPoint.y + ' L' + trunk.x + ' ' + rootPoint.y + '"/>');
      rails.push('<path data-csm2-key="trunk" class="csm2-rail csm2-trunk" d="M' + trunk.x + ' ' + trunk.top + ' L' + trunk.x + ' ' + trunk.bottom + '"/>');
      chapters.forEach(function (chapter) {
        var box = pos[chapter.id];
        var y = box.y + box.h / 2;
        rails.push('<path data-csm2-key="rail:root-' + escapeHTML(chapter.id) + '" class="csm2-rail csm2-branch' + (state.path.indexOf(chapter.id) >= 0 ? ' is-active' : '') + '" d="M' + trunk.x + ' ' + y + ' L' + box.x + ' ' + y + '"/>');
      });
      visibleLevels.forEach(function (level, index) {
        if (!index) return;
        var parent = pos[level.parent];
        if (!parent) return;
        level.items.forEach(function (item) {
          var box = pos[item.id];
          rails.push(railMarkup({ x: parent.x + parent.w, y: parent.y + parent.h / 2 }, { x: box.x, y: box.y + box.h / 2 }, true, level.parent + '-' + item.id));
        });
      });
      parts.push('<g data-csm2-key="rails" class="csm2-rails" aria-hidden="true">' + rails.join('') + '</g>');
      parts.push('<g data-csm2-key="cards" class="csm2-cards">' +
        '<g data-csm2-key="root" class="csm2-root" transform="translate(' + root.x + ' ' + root.y + ')">' +
        '<rect width="' + root.w + '" height="' + root.h + '" rx="20"/>' +
        '<text class="csm2-root-star" x="24" y="34" aria-hidden="true">✦</text>' +
        '<text class="csm2-root-eyebrow" x="24" y="56">COURSE</text>' +
        '<text class="csm2-root-title" x="24" y="78">' + escapeHTML(clip(course.name || '课程', 9)) + '</text>' +
        '<title>' + escapeHTML(course.name || '') + '</title></g>' +
        chapters.map(function (chapter) { return cardMarkup(chapter, pos[chapter.id], 'chapter'); }).join('') +
        visibleLevels.slice(1).map(function (level) {
          return level.items.map(function (item) {
            return cardMarkup(item, pos[item.id], hasKids(item.id) ? 'chapter' : 'leaf');
          }).join('');
        }).join('') +
        '</g>');
      return parts;
    }
    function starMarkup() {
      var output = '';
      for (var i = 0; i < 84; i += 1) {
        var x = (i * 173 + 37) % W, y = (i * 97 + 19) % H;
        var radius = i % 11 === 0 ? 1.8 : i % 5 === 0 ? 1.15 : 0.7;
        output += '<circle cx="' + x + '" cy="' + y + '" r="' + radius + '"' + (i % 11 === 0 ? ' class="is-bright"' : '') + '/>';
      }
      output += '<circle cx="' + Math.round(W * 0.82) + '" cy="' + Math.round(H * 0.16) + '" r="2.2" class="is-bright"/>';
      output += '<circle cx="' + Math.round(W * 0.12) + '" cy="' + Math.round(H * 0.86) + '" r="2.4" class="is-bright"/>';
      return output;
    }

    function reconcile(parts) {
      var template = document.createElement('template');
      template.innerHTML = '<svg>' + parts.join('') + '</svg>';
      var next = Array.from(template.content.firstElementChild.children);
      var existing = Object.create(null);
      Array.from(svg.children).forEach(function (child) {
        var key = child.getAttribute('data-csm2-key');
        if (key) existing[key] = child;
      });
      var fragment = document.createDocumentFragment();
      next.forEach(function (element) {
        var key = element.getAttribute('data-csm2-key') || '';
        var current = existing[key];
        if (current) {
          for (var index = 0; index < element.attributes.length; index += 1) {
            var attr = element.attributes[index];
            if (current.getAttribute(attr.name) !== attr.value) current.setAttribute(attr.name, attr.value);
          }
          if (current.innerHTML !== element.innerHTML) current.innerHTML = element.innerHTML;
          fragment.appendChild(current);
        } else {
          element.classList.add('is-entering');
          fragment.appendChild(element);
        }
      });
      svg.appendChild(fragment);
      applyView();
      restoreFocus();
    }

    function draw() {
      computeLayout();
      reconcile(partsMarkup());
    }

    function applyView() {
      if (!state.view || state.view.length !== 4) fit(true);
      svg.setAttribute('viewBox', state.view.map(function (value) { return Math.round(value); }).join(' '));
    }
    function visibleBoxes() {
      var boxes = [];
      if (pos['__root__']) boxes.push(pos['__root__']);
      chapters.forEach(function (chapter) { if (pos[chapter.id]) boxes.push(pos[chapter.id]); });
      visibleLevels.slice(1).forEach(function (level) {
        level.items.forEach(function (item) { if (pos[item.id]) boxes.push(pos[item.id]); });
      });
      return boxes;
    }
    function fit(silent) {
      var boxes = visibleBoxes();
      if (!boxes.length) return;
      var pad = 46;
      var minX = Math.min.apply(null, boxes.map(function (box) { return box.x; })) - pad;
      var minY = Math.min.apply(null, boxes.map(function (box) { return box.y; })) - pad;
      var maxX = Math.max.apply(null, boxes.map(function (box) { return box.x + box.w; })) + pad;
      var maxY = Math.max.apply(null, boxes.map(function (box) { return box.y + box.h; })) + pad;
      state.view = [minX, minY, maxX - minX, maxY - minY];
      svg.setAttribute('viewBox', state.view.map(function (value) { return Math.round(value); }).join(' '));
      if (!silent) scheduleSave();
    }
    function currentView() {
      if (!state.view) fit(true);
      return state.view.slice();
    }
    function zoomAt(factor, cx, cy) {
      var view = currentView();
      var width = Math.min(Math.max(view[2] * factor, 220), 4200);
      var actual = width / view[2];
      state.view = [cx - (cx - view[0]) * actual, cy - (cy - view[1]) * actual, width, view[3] * actual];
      applyView();
      scheduleSave();
    }
    function centerOn(id) {
      var box = pos[id];
      if (!box) return;
      var view = currentView();
      state.view = [box.x + box.w / 2 - view[2] / 2, box.y + box.h / 2 - view[3] / 2, view[2], view[3]];
      applyView();
      scheduleSave();
    }
    function viewportPoint(event) {
      var rect = svg.getBoundingClientRect();
      var view = currentView();
      var scale = view[2] / Math.max(rect.width, 1);
      return { x: view[0] + (event.clientX - rect.left) * scale, y: view[1] + (event.clientY - rect.top) * scale };
    }
    function scheduleSave() {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(saveState, 280);
    }
    function saveState() {
      try {
        sessionStorage.setItem(storageKey, JSON.stringify({ path: state.path, view: state.view, mastery: state.mastery }));
      } catch (error) { /* ignore quota/privacy errors */ }
    }
    function elementFor(id) {
      var all = svg.querySelectorAll('[data-csm2-node]');
      for (var index = 0; index < all.length; index += 1) if (all[index].getAttribute('data-csm2-node') === id) return all[index];
      return null;
    }
    function focusNode(id) {
      state.focusId = id;
      var element = elementFor(id);
      if (element && element.focus) element.focus({ preventScroll: true });
    }
    function restoreFocus() {
      if (!state.focusId) return;
      var element = elementFor(state.focusId);
      if (element && element.focus) element.focus({ preventScroll: true });
    }
    function announce(text) {
      if (!live) return;
      live.textContent = '';
      setTimeout(function () { live.textContent = text; }, 20);
    }
    function setToggle(button, on) {
      if (!button) return;
      button.setAttribute('aria-pressed', String(on));
      button.classList.toggle('is-on', on);
    }
    function setBanner(text) {
      if (!banner) return;
      banner.hidden = false;
      banner.innerHTML = '<span class="material-symbols-outlined" aria-hidden="true">info</span><span>' + escapeHTML(text) + '</span>';
    }
    function hideBanner() {
      if (!banner) return;
      banner.hidden = true;
      banner.innerHTML = '';
    }
    function toggleSyllabus() {
      state.syllabus = !state.syllabus;
      if (state.syllabus) state.frequency = false;
      setToggle(syllabusButton, state.syllabus);
      setToggle(frequencyButton, state.frequency);
      if (state.syllabus) {
        setBanner(syllabusReady ? '已按 ' + (syllabus.version || '官方') + ' 考纲范围标记：范围外知识点变暗，范围与知识点来自公开考纲转录。' : syllabusNote);
        announce('已打开考纲范围说明：当前考纲数据未接入');
      } else if (!state.frequency) {
        hideBanner();
      }
      draw();
    }
    function toggleFrequency() {
      if (!frequency) return;
      state.frequency = !state.frequency;
      if (state.frequency) state.syllabus = false;
      setToggle(frequencyButton, state.frequency);
      setToggle(syllabusButton, state.syllabus);
      if (state.frequency) {
        setBanner(frequency.note || '索引考频来自已核验真题索引的 topic 聚合，仅元数据，不含题面。');
        announce('已显示索引级考频，仅元数据');
      } else if (!state.syllabus) {
        hideBanner();
      }
      draw();
    }

    function toggleNode(id) {
      var node = byId[id];
      if (!node) return;
      var expandable = hasKids(id);
      if (!expandable) {
        onOpenNode(id, elementFor(id));
        return;
      }
      var index = state.path.indexOf(id);
      if (index >= 0) {
        state.path = state.path.slice(0, index);
        announce('已收起 ' + node.title);
      } else {
        state.path = chainOf(id).concat([id]);
        announce('已展开 ' + node.title + '，' + (kids[id] || []).length + ' 个知识点');
      }
      state.focusId = id;
      draw();
      if (index < 0 && !viewCoversVisible()) fit(true);
      saveState();
    }
    function viewCoversVisible() {
      var view = state.view;
      if (!view) return false;
      return visibleBoxes().every(function (box) {
        return box.x >= view[0] && box.y >= view[1] && box.x + box.w <= view[0] + view[2] && box.y + box.h <= view[1] + view[3];
      });
    }
    function locate(id, openDetail) {
      var node = byId[id];
      if (!node) return;
      if (hasKids(id)) state.path = chainOf(id).concat([id]);
      else state.path = chainOf(id);
      state.focusId = id;
      state.search = '';
      searchInput.value = '';
      searchClear.hidden = true;
      hideResults();
      draw();
      centerOn(id);
      setTimeout(function () {
        focusNode(id);
        if (openDetail) {
          var element = elementFor(id);
          if (element) onOpenNode(id, element);
        }
      }, 20);
      announce('已定位到 ' + node.title);
    }

    function showResults() {
      var term = state.search.trim().toLocaleLowerCase();
      searchClear.hidden = !term;
      if (!term) { hideResults(); return; }
      results = nodes.filter(function (node) {
        return String(node.title || '').toLocaleLowerCase().indexOf(term) >= 0;
      }).slice(0, 8);
      activeResult = results.length ? 0 : -1;
      resultsBox.hidden = false;
      if (!results.length) {
        resultsBox.innerHTML = '<p class="csm2-results-empty" role="status">没有匹配“' + escapeHTML(state.search.trim()) + '”的章节或知识点。</p>';
        return;
      }
      resultsBox.innerHTML = results.map(function (node, index) {
        var breadcrumb = chainOf(node.id).map(function (id) { return byId[id] ? byId[id].title : ''; }).filter(Boolean).join(' / ');
        var status = STATUS[statusOf(node.id)];
        return '<button type="button" role="option" aria-selected="' + (index === activeResult ? 'true' : 'false') + '" class="' + (index === activeResult ? 'is-active' : '') + '" data-csm2-result="' + escapeHTML(node.id) + '">' +
          '<span class="csm2-result-title">' + escapeHTML(node.title || '') + '</span>' +
          '<span class="csm2-result-meta">' + escapeHTML(breadcrumb || '课程章节') + ' · ' + escapeHTML(state.mastery ? status.label : (hasKids(node.id) ? '章节' : '知识点')) + '</span></button>';
      }).join('');
    }
    function hideResults() { resultsBox.hidden = true; resultsBox.innerHTML = ''; activeResult = -1; }
    function moveActive(delta) {
      if (!results.length) return;
      activeResult = (activeResult + delta + results.length) % results.length;
      Array.from(resultsBox.querySelectorAll('[data-csm2-result]')).forEach(function (button, index) {
        var active = index === activeResult;
        button.classList.toggle('is-active', active);
        button.setAttribute('aria-selected', active ? 'true' : 'false');
      });
    }

    /* ---------- interactions ---------- */
    scope.addEventListener('click', function (event) {
      var zoomButton = event.target.closest('[data-csm2-zoom]');
      if (zoomButton) {
        var view = currentView();
        zoomAt(Number(zoomButton.getAttribute('data-csm2-zoom')) || 1, view[0] + view[2] / 2, view[1] + view[3] / 2);
        return;
      }
      if (event.target.closest('[data-csm2-fit]')) { fit(); announce('已适应画布'); return; }
      if (event.target.closest('[data-csm2-mastery]')) {
        state.mastery = !state.mastery;
        masteryButton.setAttribute('aria-pressed', String(state.mastery));
        masteryButton.classList.toggle('is-on', state.mastery);
        draw();
        saveState();
        announce(state.mastery ? '已显示真实掌握状态' : '已隐藏掌握状态');
        return;
      }
      if (event.target.closest('[data-csm2-syllabus]')) { toggleSyllabus(); return; }
      if (event.target.closest('[data-csm2-frequency]')) { toggleFrequency(); return; }
      if (event.target.closest('[data-csm2-search-clear]')) {
        searchInput.value = ''; state.search = ''; searchClear.hidden = true; hideResults(); searchInput.focus({ preventScroll: true }); return;
      }
      var result = event.target.closest('[data-csm2-result]');
      if (result) { locate(result.getAttribute('data-csm2-result'), false); return; }
      var card =cardFromTarget(event.target);
      if (card) { toggleNode(card.getAttribute('data-csm2-node')); return; }
    });
    function cardFromTarget(target) { return target && target.closest ? target.closest('[data-csm2-node]') : null; }

    scope.addEventListener('keydown', function (event) {
      var card = cardFromTarget(event.target);
      if (card) {
        if (event.key === 'Enter' || event.key === ' ' || event.key === 'Spacebar') {
          event.preventDefault();
          toggleNode(card.getAttribute('data-csm2-node'));
        }
        return;
      }
    });

    searchInput.addEventListener('input', function () { state.search = searchInput.value; showResults(); });
    searchInput.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown') { event.preventDefault(); moveActive(1); return; }
      if (event.key === 'ArrowUp') { event.preventDefault(); moveActive(-1); return; }
      if (event.key === 'Escape') { event.preventDefault(); searchInput.value = ''; state.search = ''; searchClear.hidden = true; hideResults(); return; }
      if (event.key === 'Enter') {
        event.preventDefault();
        if (!results.length) return;
        var target = results[Math.max(0, activeResult)];
        if (target) locate(target.id, !hasKids(target.id));
      }
    });
    resultsBox.addEventListener('mousedown', function (event) { event.preventDefault(); });
    searchInput.addEventListener('blur', function () { setTimeout(hideResults, 160); });
    searchInput.addEventListener('focus', function () { if (state.search.trim()) showResults(); });

    svg.addEventListener('focusin', function (event) {
      var card = cardFromTarget(event.target);
      if (card) card.classList.add('is-focused');
    });
    svg.addEventListener('focusout', function (event) {
      var card = cardFromTarget(event.target);
      if (card) card.classList.remove('is-focused');
    });

    svg.addEventListener('wheel', function (event) {
      event.preventDefault();
      var point = viewportPoint(event);
      zoomAt(event.deltaY < 0 ? 0.9 : 1 / 0.9, point.x, point.y);
    }, { passive: false });

    var drag = null;
    svg.addEventListener('pointerdown', function (event) {
      if (event.button !== 0 || cardFromTarget(event.target)) return;
      drag = { x: event.clientX, y: event.clientY };
      try { svg.setPointerCapture(event.pointerId); } catch (error) { /* older engines */ }
      stage.classList.add('is-panning');
    });
    svg.addEventListener('pointermove', function (event) {
      if (!drag) return;
      var rect = svg.getBoundingClientRect();
      var view = currentView();
      var scale = view[2] / Math.max(rect.width, 1);
      state.view = [view[0] - (event.clientX - drag.x) * scale, view[1] - (event.clientY - drag.y) * scale, view[2], view[3]];
      svg.setAttribute('viewBox', state.view.map(function (value) { return Math.round(value); }).join(' '));
      drag = { x: event.clientX, y: event.clientY };
    });
    function endDrag() {
      if (!drag) return;
      drag = null;
      stage.classList.remove('is-panning');
      scheduleSave();
    }
    svg.addEventListener('pointerup', endDrag);
    svg.addEventListener('pointercancel', endDrag);
    svg.addEventListener('pointerleave', endDrag);

    masteryButton.setAttribute('aria-pressed', String(state.mastery));
    masteryButton.classList.toggle('is-on', state.mastery);
    syllabusButton.setAttribute('aria-pressed', 'false');
    if (!syllabusReady) syllabusButton.setAttribute('title', '考纲范围数据未接入（空态）');
    if (frequencyButton) {
      frequencyButton.hidden = !frequency;
      setToggle(frequencyButton, false);
      frequencyButton.title = frequency
        ? '已核验真题索引的 topic 聚合（仅元数据，非官方大纲/考频）'
        : '本课程暂无已核验真题索引';
    }

    draw();
    focusNode(state.focusId);

    var instance = {
      destroy: function () {
        clearTimeout(saveTimer);
        saveState();
        destroyFns.forEach(function (fn) { try { fn(); } catch (error) {} });
        host.innerHTML = '';
        if (current === instance) current = null;
      },
      focusNode: focusNode,
      locate: function (id) { locate(id, false); return elementFor(id); },
      refreshMastery: function (nextMastery) { mastery = nextMastery || {}; draw(); },
      refreshFavorites: function (nextFavorites) {
        favoriteIds = Object.create(null);
        (Array.isArray(nextFavorites) ? nextFavorites : []).forEach(function (id) { favoriteIds[String(id)] = true; });
        draw();
      },
      getState: function () { return { path: state.path.slice(), view: state.view ? state.view.slice() : null }; }
    };
    if (current) current.destroy();
    current = instance;
    return instance;
  }

  var current = null;
  window.XueyaCourseStarMapV2 = {
    mount: mount,
    unmount: function () { if (current) { current.destroy(); current = null; } }
  };
})();
