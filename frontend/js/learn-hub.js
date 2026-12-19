/* Learning center shell: shelf / video / question-bank tabs + legacy-route compatibility.
   The shelf and course internals stay owned by XueyaCourseCenter; this shell only adds the
   three mutually-exclusive top-level learning tabs required by the product closure spec. */
(function (root) {
  'use strict';
  var TAB_META = [
    { id: 'shelf', label: '课程书架', hash: '#space/learn' },
    { id: 'videos', label: '视频课程', hash: '#space/learn/videos' },
    { id: 'bank', label: '课程题库', hash: '#space/learn/bank' }
  ];
  var state = { host: null, parts: [], mode: '', videoUI: null, bank: null, bankLoading: false, bankError: '', query: '', type: '', difficulty: '', mounted: false, token: 0 };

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
  function tabsMarkup(mode) {
    return '<nav class="lh-tabs" role="tablist" aria-label="课程学习功能区">' + TAB_META.map(function (tab) {
      var active = (mode === 'shelf' || mode === 'course') ? tab.id === 'shelf' : tab.id === mode;
      return '<button type="button" role="tab" aria-selected="' + active + '" class="lh-tab' + (active ? ' is-active' : '') + '" data-lh-tab="' + tab.id + '">' + tab.label + '</button>';
    }).join('') + '</nav>';
  }
  function pageHead(mode) {
    var copy = mode === 'videos'
      ? ['视频课程', '沿用原有视频目录、播放、进度与伴学能力；没有真实视频的科目不生成占位内容。']
      : mode === 'bank'
        ? ['课程题库', '跨课程检索已发布题目；作答记录与章节练习共用同一份权威数据。']
        : ['课程学习', '从计算机基础到人工智能前沿'];
    var quote = mode === 'shelf'
      ? '<blockquote class="lh-quote" lang="en">“information is what generates information”</blockquote>'
      : '';
    return '<header class="lh-head"><h1>' + copy[0] + '</h1><p>' + copy[1] + '</p>' + quote + '</header>';
  }
  function renderShell() {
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
    state.host.innerHTML = '<div class="lh-shell">' + pageHead(state.mode) + tabsMarkup(state.mode) + body + '</div>';
    bindTabs();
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
  function bindTabs() {
    state.host.querySelectorAll('[data-lh-tab]').forEach(function (button) {
      button.onclick = function () {
        var meta = TAB_META.filter(function (item) { return item.id === button.dataset.lhTab; })[0];
        if (meta && location.hash !== meta.hash) location.hash = meta.hash;
      };
    });
  }
  function mountVideos() {
    var pane = state.host.querySelector('#lhVideoPane');
    if (!pane || !root.XueyaCourses) { if (pane) pane.innerHTML = '<p class="lh-error">视频课程模块加载中…</p>'; return; }
    state.videoUI = root.XueyaCourses.create({
      state: { courseId: 'course-default' }, store: null,
      toast: function (message) { if (root.toast) root.toast(message); },
      ask: root.XueyaAsk, render: function () { renderVideosOnly(); },
      navigate: function (hash) { location.hash = hash; },
      host: pane, embedded: true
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
    return '<div class="lh-bank-toolbar"><label class="lh-search"><span class="material-symbols-outlined">search</span><input type="search" data-lh-bank-query placeholder="搜索题干、知识点" aria-label="搜索课程题目"></label>' +
      '<select data-lh-bank-type aria-label="题型"><option value="">全部题型</option><option value="single">单选题</option><option value="multiple">多选题</option><option value="fill">填空题</option><option value="short">简答题</option><option value="code">编程题</option></select>' +
      '<select data-lh-bank-difficulty aria-label="难度"><option value="">全部难度</option><option value="简单">简单</option><option value="中等">中等</option><option value="困难">困难</option></select>' +
      '<span class="lh-bank-count" data-lh-bank-count>正在读取题库…</span></div>' +
      '<div class="lh-bank-list" data-lh-bank-list><div class="lh-loading">正在读取 8 门课程的已发布题目…</div></div>';
  }
  function bindBank() {
    var query = state.host.querySelector('[data-lh-bank-query]');
    var type = state.host.querySelector('[data-lh-bank-type]');
    var difficulty = state.host.querySelector('[data-lh-bank-difficulty]');
    if (query) query.oninput = function () { state.query = query.value; paintBank(); };
    if (type) type.onchange = function () { state.type = type.value; paintBank(); };
    if (difficulty) difficulty.onchange = function () { state.difficulty = difficulty.value; paintBank(); };
  }
  function loadBank() {
    var token = state.token;
    state.bankLoading = true; state.bankError = '';
    api('/api/learning/space/catalog/courses').then(function (payload) {
      var courses = payload.courses || [];
      return Promise.all(courses.map(function (course) {
        return api('/api/learning/space/catalog/courses/' + encodeURIComponent(course.id) + '/questions').then(function (value) {
          return (value.questions || []).map(function (question) { return { courseId: course.id, courseName: course.name, question: question }; });
        }).catch(function () { return []; });
      }));
    }).then(function (groups) {
      if (token !== state.token) return;
      state.bank = [].concat.apply([], groups);
      state.bankLoading = false;
      paintBank();
    }).catch(function (error) {
      if (token !== state.token) return;
      state.bankLoading = false; state.bankError = error.message || '题库读取失败'; paintBank();
    });
  }
  function difficultyOf(question) {
    var value = String(question.difficulty || '');
    if (/难|困难|hard/i.test(value)) return '困难';
    if (/易|简单|easy/i.test(value)) return '简单';
    return '中等';
  }
  function filteredBank() {
    var list = state.bank || [];
    var query = state.query.trim().toLowerCase();
    return list.filter(function (item) {
      var question = item.question;
      if (state.type && question.type !== state.type) return false;
      if (state.difficulty && difficultyOf(question) !== state.difficulty) return false;
      if (query && (String(question.prompt || '') + ' ' + String(question.topic || '') + ' ' + String(question.subject || '') + ' ' + String(item.courseName || '')).toLowerCase().indexOf(query) < 0) return false;
      return true;
    });
  }
  function paintBank() {
    var host = state.host && state.host.querySelector('[data-lh-bank-list]');
    var count = state.host && state.host.querySelector('[data-lh-bank-count]');
    if (!host || !count) return;
    if (state.bankLoading) { host.innerHTML = '<div class="lh-loading">正在读取 8 门课程的已发布题目…</div>'; return; }
    if (state.bankError) { host.innerHTML = '<div class="lh-error">' + esc(state.bankError) + '</div>'; return; }
    var list = filteredBank();
    count.textContent = '共 ' + list.length + ' 道课程题';
    if (!list.length) { host.innerHTML = '<div class="lh-empty">没有匹配的已发布题目。可调整筛选条件，或到课程内章节练习查看。</div>'; return; }
    host.innerHTML = list.slice(0, 200).map(function (item) {
      var question = item.question;
      var tag = ({ single: '单选', multiple: '多选', fill: '填空', short: '简答', code: '编程' })[question.type] || question.type || '题目';
      var href = '#space/learn/' + encodeURIComponent(item.courseId) + '/practice/' + encodeURIComponent(question.nodeId || '') + '/' + encodeURIComponent(question.id);
      return '<a class="lh-bank-row" href="' + esc(href) + '"><span class="lh-bank-type">' + tag + '</span><span class="lh-bank-main"><strong>' + esc(String(question.prompt || '').slice(0, 140)) + '</strong><small>' + esc(item.courseName || '') + ' · ' + esc(question.topic || question.subject || '') + ' · ' + esc(difficultyOf(question)) + '</small></span><span class="material-symbols-outlined">chevron_right</span></a>';
    }).join('') + (list.length > 200 ? '<p class="lh-note">当前显示前 200 道；可继续搜索缩小范围。</p>' : '');
  }
  function unmount() {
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
