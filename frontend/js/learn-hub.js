/* Course learning routes for the shelf, videos, and question bank.
   The shelf and course internals are owned by XueyaCourseCenter. */
(function (root) {
  'use strict';
  var state = { host: null, parts: [], mode: '', videoUI: null, bank: null, bankLoading: false, bankError: '', query: '', subject: '', type: '', difficulty: '', mounted: false, token: 0 };

  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function platform() { return root.XueyaPlatform; }
  function api(path) {
    if (!platform() || !platform().spaceFetch) return Promise.reject(new Error('本地服务未连接'));
    return platform().spaceFetch(path).then(function (response) {
      if (!response.ok) return response.json().catch(function () { return {}; }).then(function (value) { throw new Error(value.error || ('HTTP ' + response.status)); });
      return response.json();
    });
  }
  function routeMode(parts) {
    var tail = (parts || []).slice(2);
    if (tail[0] === 'videos') return 'videos';
    if (tail[0] === 'bank') return 'bank';
    if (tail[0]) return 'course';
    return 'shelf';
  }
  function pageHead(mode) {
    if (mode === 'videos') return '';
    var copy = mode === 'bank'
      ? ['课程题库', '选择章节开始练习，作答记录与课程同步。']
      : ['课程学习', '从计算机基础到人工智能前沿'];
    var motto = { shelf: 'information is what generates information', bank: 'Every skill begins with a single question.' }[mode];
    var quote = motto ? '<blockquote class="lh-quote" lang="en">“' + motto + '”</blockquote>' : '';
    return '<header class="lh-head"><h1>' + copy[0] + '</h1><p>' + copy[1] + '</p>' + quote + '</header>';
  }
  function renderShell() {
    stopBankMotion();
    if (!state.host) return;
    state.token += 1;
    if (state.videoUI) { try { state.videoUI.unmount(); } catch (e) {} state.videoUI = null; }
    if (state.mode === 'course') {
      state.host.className = 'lh-root lh-mode-course';
      state.host.innerHTML = '<div class="lh-course-host" id="lhCourseHost"></div>';
      if (root.XueyaCourseCenter && typeof root.XueyaCourseCenter.mount === 'function') {
        root.XueyaCourseCenter.mount(state.host.querySelector('#lhCourseHost'), state.parts);
      } else {
        state.host.querySelector('#lhCourseHost').innerHTML = '<p class="lh-error">课程模块加载中…</p>';
      }
      return;
    }
    state.host.className = 'lh-root lh-mode-' + state.mode;
    var body;
    if (state.mode === 'videos') {
      body = '<section class="lh-pane lh-video-pane" id="lhVideoPane" aria-label="视频课程"></section>';
    } else if (state.mode === 'bank') {
      body = '<section class="lh-pane" id="lhBankPane" aria-label="课程题库">' + bankMarkup() + '</section>';
    } else {
      body = '<section class="lh-pane lh-shelf-pane" id="lhShelfPane" aria-label="课程书架"><div id="lhShelfHost"></div></section>';
    }
    state.host.innerHTML = '<div class="lh-shell">' + pageHead(state.mode) + body + '</div>';
    if (state.mode === 'videos') mountVideos();
    else if (state.mode === 'bank') { bindBank(); loadBank(); }
    else if (state.mode === 'shelf') {
      if (root.XueyaCourseCenter && typeof root.XueyaCourseCenter.mount === 'function') {
        root.XueyaCourseCenter.mount(state.host.querySelector('#lhShelfHost'), ['space', 'learn']);
      } else {
        state.host.querySelector('#lhShelfHost').innerHTML = '<p class="lh-error">课程模块加载中…</p>';
      }
    }
  }
  function mountVideos() {
    var pane = state.host.querySelector('#lhVideoPane');
    if (!pane || !root.XueyaCourses) { if (pane) pane.innerHTML = '<p class="lh-error">视频课程模块加载中…</p>'; return; }
    state.videoUI = root.XueyaCourses.create({
      state: { courseId: 'course-default' }, store: null,
      toast: function (message) { if (root.toast) root.toast(message); },
      ask: root.XueyaAsk, render: function () { renderVideosOnly(); },
      navigate: function (hash) { location.hash = hash; },
      host: pane, embedded: true, pageTitle: '视频课程'
    });
    pane.innerHTML = state.videoUI.render();
    try { state.videoUI.mount(); } catch (error) { pane.insertAdjacentHTML('afterbegin', '<p class="lh-error">视频模块初始化失败：' + esc(error.message) + '</p>'); }
  }
  function renderVideosOnly() {
    var pane = state.host && state.host.querySelector('#lhVideoPane');
    if (!pane || !state.videoUI) return;
    pane.innerHTML = state.videoUI.render();
    try { state.videoUI.mount(); } catch (e) {}
  }
  function bankMarkup() {
    return '<div class="lh-bank-toolbar"><label class="lh-search"><span class="material-symbols-outlined">search</span><input type="search" data-lh-bank-query placeholder="搜索章节、知识点或题干" aria-label="搜索课程题目"></label>' +
      '<select data-lh-bank-subject aria-label="科目" disabled><option value="">全部科目</option></select>' +
      '<select data-lh-bank-type aria-label="题型"><option value="">全部题型</option><option value="single">单选题</option><option value="multiple">多选题</option><option value="fill">填空题</option><option value="short">简答题</option><option value="code">编程题</option></select>' +
      '<select data-lh-bank-difficulty aria-label="难度"><option value="">全部难度</option><option value="简单">简单</option><option value="中等">中等</option><option value="困难">困难</option></select>' +
      '<span class="lh-bank-count" data-lh-bank-count role="status">正在读取题库…</span></div>' +
      '<div class="lh-bank-list" data-lh-bank-list><div class="lh-loading">正在读取已发布题目…</div></div>';
  }
  function bindBank() {
    var query = state.host.querySelector('[data-lh-bank-query]');
    var subject = state.host.querySelector('[data-lh-bank-subject]');
    var type = state.host.querySelector('[data-lh-bank-type]');
    var difficulty = state.host.querySelector('[data-lh-bank-difficulty]');
    query.value = state.query;
    type.value = state.type;
    difficulty.value = state.difficulty;
    query.oninput = function () { state.query = query.value; paintBank(); };
    subject.onchange = function () { state.subject = subject.value; paintBank(true); };
    type.onchange = function () { state.type = type.value; paintBank(); };
    difficulty.onchange = function () { state.difficulty = difficulty.value; paintBank(); };
  }
  function populateSubjects() {
    var select = state.host.querySelector('[data-lh-bank-subject]');
    var subjects = new Map(state.bank.map(function (item) { return [item.courseId, item.courseName]; }));
    subjects.forEach(function (name, id) {
      var option = document.createElement('option');
      option.value = id;
      option.textContent = name || id;
      select.append(option);
    });
    if (!subjects.has(state.subject)) state.subject = '';
    select.value = state.subject;
    select.disabled = !subjects.size;
  }
  function loadBank() {
    var token = state.token;
    state.bankLoading = true; state.bankError = '';
    api('/api/learning/space/catalog/courses').then(function (payload) {
      var courses = payload.courses || [];
      return Promise.all(courses.map(function (course) {
        var base = '/api/learning/space/catalog/courses/' + encodeURIComponent(course.id);
        return Promise.all([api(base + '/graph'), api(base + '/questions'),
          api(base + '/progress').catch(function () { return null; })]).then(function (data) {
          var answered = data[2] && Array.isArray(data[2].latest) && new Set(data[2].latest.map(function (row) { return row.question_id; }));
          var nodes = data[0].nodes || [];
          var byId = new Map(nodes.map(function (node) { return [node.id, node]; }));
          var chapters = new Map();
          nodes.filter(function (node) { return node.level === 0; })
            .sort(function (a, b) { return a.sort - b.sort; })
            .forEach(function (chapter, index) {
              chapters.set(chapter.id, { id: chapter.id, title: chapter.title, number: index + 1, total: 0, done: answered ? 0 : null, levels: { '基础': 0, '中等': 0, '困难': 0 } });
            });
          return (data[1].questions || []).map(function (question) {
            var node = byId.get(question.nodeId);
            var chapter = node && chapters.get(node.level === 0 ? node.id : node.parent_id);
            // Count the full chapter once so filtering never changes its rating.
            var level = root.XueyaCourseCenter.difficultyLabel(question);
            if (chapter) {
              chapter.total++;
              if (answered && answered.has(question.id)) chapter.done++;
              if (Object.hasOwn(chapter.levels, level)) chapter.levels[level]++;
            }
            return { courseId: course.id, courseName: course.name, question: question,
              nodeTitle: node && node.title, nodeOrder: node && node.sort || 0, chapter: chapter };
          }).filter(function (item) { return item.chapter; })
            .sort(function (a, b) { return a.chapter.number - b.chapter.number || a.nodeOrder - b.nodeOrder ||
                String(a.question.id).localeCompare(String(b.question.id), 'zh-CN', { numeric: true }); });
        }).catch(function () { return []; });
      }));
    }).then(function (groups) {
      if (token !== state.token) return;
      state.bank = [].concat.apply([], groups);
      state.bankLoading = false;
      populateSubjects();
      paintBank(true);
    }).catch(function (error) {
      if (token !== state.token) return;
      state.bankLoading = false; state.bankError = error.message || '题库读取失败'; paintBank();
    });
  }
  function isBankSearch() {
    return !!(state.difficulty || state.type || state.query.trim());
  }
  function filteredBank() {
    var list = state.bank || [];
    var query = state.query.trim().toLowerCase();
    var level = state.difficulty === '简单' ? '基础' : state.difficulty;
    return list.filter(function (item) {
      var question = item.question;
      if (state.subject && item.courseId !== state.subject) return false;
      if (state.type && question.type !== state.type) return false;
      if (level && root.XueyaCourseCenter.difficultyLabel(question) !== level) return false;
      if (query && ([item.chapter.title, item.nodeTitle, question.prompt, question.topic, question.subject, item.courseName].join(' ')).toLowerCase().indexOf(query) < 0) return false;
      return true;
    });
  }
  function paintBank(enter) {
    stopBankMotion();
    var host = state.host && state.host.querySelector('[data-lh-bank-list]');
    var count = state.host && state.host.querySelector('[data-lh-bank-count]');
    if (!host || !count) return;
    if (state.bankLoading) return;
    if (state.bankError) {
      count.textContent = '题库读取失败';
      host.innerHTML = '<div class="lh-error">' + esc(state.bankError) + '</div>';
      return;
    }
    var list = filteredBank();
    var courses = new Map();
    var chapterCount = 0;
    list.forEach(function (item) {
      if (!courses.has(item.courseId)) courses.set(item.courseId, new Map());
      var chapters = courses.get(item.courseId);
      if (!chapters.has(item.chapter.id)) {
        chapters.set(item.chapter.id, []);
        chapterCount++;
      }
      chapters.get(item.chapter.id).push(item);
    });
    count.textContent = isBankSearch()
      ? '查询结果，包含（' + list.length + '）道题'
      : chapterCount + ' 章 · ' + list.length + ' 道题';
    if (!list.length) { host.innerHTML = '<div class="lh-empty">没有匹配的章节，请调整关键词或筛选条件。</div>'; return; }
    host.innerHTML = Array.from(courses.values()).map(function (chapters) {
      var groups = Array.from(chapters.values());
      return '<section class="lh-bank-course"><h2>' + esc(groups[0][0].courseName) +
        '<small>' + groups.length + ' 章</small></h2><div class="lh-bank-grid">' +
        groups.map(chapterCard).join('') + '</div></section>';
    }).join('');
    startBankMotion(host, enter);
  }

  function chapterProgress(chapter) {
    if (chapter.done === null) return '<span class="lh-bank-progress">进度暂不可用</span>';
    var ratio = chapter.done / chapter.total;
    return '<span class="lh-bank-progress" role="progressbar" aria-label="本章已作答" aria-valuemin="0" aria-valuemax="' +
      chapter.total + '" aria-valuenow="' + chapter.done + '"><span>已作答 <b>' + chapter.done + '</b> / ' +
      chapter.total + '</span><span class="lh-bank-track"><i style="transform:scaleX(' + ratio + ')"></i></span><em>' +
      Math.round(ratio * 100) + '%</em></span>';
  }
  function observeProgress(host) {
    var active = new Map(), frame = 0;
    function paint(meter, value) {
      var ratio = value / meter.total;
      meter.fill.style.transform = 'scaleX(' + ratio + ')';
      var count = String(Math.round(value)), percent = Math.round(ratio * 100) + '%';
      if (meter.count.textContent !== count) meter.count.textContent = count;
      if (meter.percent.textContent !== percent) meter.percent.textContent = percent;
    }
    function tick(time) {
      active.forEach(function (meter, card) {
        var more = meter.run.advance(time);
        paint(meter, meter.run.value);
        if (!more) active.delete(card);
      });
      frame = active.size ? requestAnimationFrame(tick) : 0;
    }
    var waiting = new Map();
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        var meter = waiting.get(entry.target);
        if (!meter || !entry.isIntersecting) return;
        observer.unobserve(entry.target);
        waiting.delete(entry.target);
        meter.run = root.XueyaCourseCenter.createProgressRun(meter.done, performance.now());
        active.set(entry.target, meter);
        if (!frame) frame = requestAnimationFrame(tick);
      });
    });
    host.querySelectorAll('.lh-bank-progress[aria-valuenow]').forEach(function (bar) {
      var done = Number(bar.getAttribute('aria-valuenow'));
      if (!done) return;
      var meter = { done: done, total: Number(bar.getAttribute('aria-valuemax')), fill: bar.querySelector('i'),
        count: bar.querySelector('b'), percent: bar.querySelector('em') };
      paint(meter, 0);
      waiting.set(bar, meter);
    });
    return {
      watch: function (card) {
        var bar = card.querySelector('.lh-bank-progress');
        if (waiting.has(bar)) observer.observe(bar);
      },
      stop: function () {
        observer.disconnect();
        cancelAnimationFrame(frame);
        waiting.forEach(function (meter) { paint(meter, meter.done); });
        active.forEach(function (meter) { paint(meter, meter.done); });
        waiting.clear();
        active.clear();
      }
    };
  }
  var stopBankMotion = function () {};
  function startBankMotion(host, enter) {
    var motion = root.matchMedia('(prefers-reduced-motion: reduce)');
    if (motion.matches || !host.animate || !root.IntersectionObserver) return;
    var first = host.querySelector('.lh-bank-grid');
    // Observe only after arrival: stacked cards initially share the first card's position.
    var progress = observeProgress(host);
    var running = new Set();
    var timer, observer;
    function play(card, from, duration, delay) {
      var animation = card.animate([
        { transform: from, opacity: 0, easing: 'cubic-bezier(.2,.75,.25,1)' },
        { transform: 'translateY(-3px) scale(1.016)', opacity: 1, offset: .76, easing: 'ease-out' },
        { transform: 'translateY(0) scale(1)', opacity: 1 }
      ], { duration: duration, delay: delay, fill: 'backwards' });
      running.add(animation);
      card.classList.add('is-revealing');
      animation.onfinish = animation.oncancel = function () {
        card.classList.remove('is-revealing');
        running.delete(animation);
        progress.watch(card);
      };
    }
    function unlock() {
      first.inert = false;
      first.classList.remove('is-entering');
    }
    if (enter) {
      var cards = Array.from(first.children);
      // Read all positions before starting any transforms.
      var rects = cards.map(function (card) { return card.getBoundingClientRect(); });
      first.inert = true;
      first.classList.add('is-entering');
      cards.forEach(function (card, i) {
        var dx = rects[0].left - rects[i].left;
        var dy = rects[0].top - rects[i].top;
        play(card, 'translate(' + dx + 'px,' + dy + 'px) scale(.18)', 320, Math.min(i, 9) * 14);
        progress.watch(card);
      });
      timer = setTimeout(unlock, 380);
    } else Array.from(first.children).forEach(progress.watch);
    var nextStart = 0;
    observer = new IntersectionObserver(function (entries) {
      var now = performance.now();
      entries.forEach(function (entry) {
        var card = entry.target;
        if (entry.intersectionRatio < .15 || !card.classList.contains('is-pending')) return;
        observer.unobserve(card);
        card.classList.remove('is-pending');
        nextStart = Math.max(now, nextStart);
        play(card, 'translateY(22px) scale(.96)', 280, nextStart - now);
        progress.watch(card);
        nextStart += 35;
      });
    }, { threshold: .15 });
    host.querySelectorAll('.lh-bank-course ~ .lh-bank-course .lh-bank-row').forEach(function (card) {
      card.classList.add('is-pending');
      observer.observe(card);
    });
    function showFocused(event) {
      var card = event.target.closest('.lh-bank-row');
      if (!card) return;
      observer.unobserve(card);
      progress.watch(card);
      card.classList.remove('is-pending');
      running.forEach(function (animation) {
        if (animation.effect.target === card) { animation.cancel(); running.delete(animation); }
      });
    }
    host.addEventListener('focusin', showFocused);
    stopBankMotion = function cleanup() {
      clearTimeout(timer);
      unlock();
      observer.disconnect();
      progress.stop();
      running.forEach(function (animation) {
        animation.effect.target.classList.remove('is-revealing');
        animation.cancel();
      });
      host.querySelectorAll('.is-pending').forEach(function (card) { card.classList.remove('is-pending'); });
      host.removeEventListener('focusin', showFocused);
      motion.removeEventListener('change', cleanup);
      stopBankMotion = function () {};
    };
    motion.addEventListener('change', stopBankMotion);
  }
  function chapterStars(levels) {
    var total = levels['基础'] + levels['中等'] + levels['困难'];
    if (!total) return '<span class="lh-bank-unrated">难度未标注</span>';
    var stars = Math.round((levels['基础'] + 3 * levels['中等'] + 5 * levels['困难']) / total);
    var label = '章节难度 ' + stars + ' / 5 星 · 基础 ' + levels['基础'] + ' 道 · 中等 ' +
      levels['中等'] + ' 道 · 困难 ' + levels['困难'] + ' 道';
    return '<span class="lh-bank-stars" role="img" aria-label="' + label + '" title="' + label + '">' +
      '⭐'.repeat(stars) + '</span>';
  }
  function chapterCard(items) {
    var first = items[0], chapter = first.chapter;
    var href = '#space/learn/' + [first.courseId, 'practice', chapter.id, first.question.id].map(encodeURIComponent).join('/');
    var types = new Set(items.map(function (item) { return item.question.type; }));
    var badges = ['single', 'multiple', 'fill', 'short', 'code', 'boolean', 'comprehensive']
      .filter(function (type) { return types.has(type); })
      .map(function (type) { return root.XueyaCourseCenter.typeBadge({ type: type }); }).join('');
    return '<article class="lh-bank-row">' +
      '<span class="lh-bank-meta"><span class="lh-bank-type">第 ' + String(chapter.number).padStart(2, '0') +
      ' 章</span>' + (isBankSearch() ? '匹配 ' : '') + items.length + ' 道题</span>' +
      '<span class="lh-bank-title"><strong>' + esc(chapter.title) + '</strong>' + chapterStars(chapter.levels) + '</span>' +
      chapterProgress(chapter) +
      '<span class="lh-bank-footer"><span class="lh-bank-badges">' + badges + '</span>' +
      '<a class="lh-bank-action" href="' + esc(href) + '">进入练习<span aria-hidden="true">→</span></a></span></article>';
  }
  function unmount() {
    stopBankMotion();
    state.token += 1;
    if (state.videoUI) { try { state.videoUI.unmount(); } catch (e) {} state.videoUI = null; }
    if (root.XueyaCourseCenter && typeof root.XueyaCourseCenter.unmount === 'function') {
      try { root.XueyaCourseCenter.unmount(); } catch (e) {}
    }
    state.host = null; state.mounted = false; state.bank = null;
  }
  function mount(host, parts) {
    if (!host) return;
    parts = parts || location.hash.replace(/^#/, '').split('/');
    var nextMode = routeMode(parts);
    state.host = host; state.parts = parts; state.mode = nextMode; state.mounted = true;
    renderShell();
  }
  root.XueyaLearnHub = { mount: mount, unmount: unmount, mode: function () { return state.mode; } };
})(window);
