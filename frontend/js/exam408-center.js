/* R3 408 / 考试域 UI（exam408-center.js）
 * 五个主视图：备考中心（四入口）、历年真题（年份二级）、考点专项、模拟考试、学情分析；
 * 加上沉浸式整卷考试与考试报告。所有数字与题目来自 catalog 真实 API，
 * 未核验/未接入的数据（真题题面、考频、收藏、AI 诊断）一律显示明确空态，不造假。
 */
(function (root) {
  'use strict';

  var rich = root.XueyaRich || null;
  var TRUSTED_HTML = '<!--xueya-trusted-html-->';
  function trustedHtml(value) {
    var text = String(value == null ? '' : value);
    return text.indexOf(TRUSTED_HTML) === 0 ? text.slice(TRUSTED_HTML.length) : null;
  }
  function escapeHtml(value) {
    if (rich && rich.escape) return rich.escape(value);
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function inlineText(value) {
    var trusted = trustedHtml(value);
    if (trusted !== null) return trusted;
    if (rich && rich.inline) return rich.inline(String(value == null ? '' : value));
    return escapeHtml(value);
  }
  function proseHtml(value) {
    var trusted = trustedHtml(value);
    if (trusted !== null) return '<div class="e4-rich">' + trusted + '</div>';
    if (rich && rich.render) return '<div class="e4-rich">' + rich.render(String(value == null ? '' : value)) + '</div>';
    return '<div class="e4-rich"><p>' + escapeHtml(value) + '</p></div>';
  }
  function plainQuestionText(value) {
    var trusted = trustedHtml(value);
    if (trusted === null) return String(value == null ? '' : value);
    var box = document.createElement('div'); box.innerHTML = trusted; box.querySelectorAll('.svg-wrapper,.svg-container,script,style').forEach(function (node) { node.remove(); }); return (box.textContent || '').replace(/\s+/g, ' ').trim();
  }
  function safeUrl(value) {
    if (rich && rich.safeURL) return rich.safeURL(value);
    return /^https?:\/\//i.test(String(value || '')) ? escapeHtml(value) : '';
  }
  function pad2(n) { n = Number(n) || 0; return n < 10 ? '0' + n : String(n); }
  function fmtClock(seconds) {
    seconds = Math.max(0, Math.floor(Number(seconds) || 0));
    var h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
    return pad2(h) + ':' + pad2(m) + ':' + pad2(s);
  }
  function fmtWallClock(date) { return pad2(date.getHours()) + ':' + pad2(date.getMinutes()) + ':' + pad2(date.getSeconds()); }
  function fmtDateTime(iso) {
    if (!iso) return '—';
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso).replace('T', ' ').replace(/\..*$/, '');
    return date.getFullYear() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate()) + ' ' + pad2(date.getHours()) + ':' + pad2(date.getMinutes());
  }
  function fmtDate(iso) {
    if (!iso) return '—';
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.getFullYear() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate());
  }
  function pct(part, total) {
    if (!total) return 0;
    return Math.max(0, Math.min(100, Math.round((Number(part) || 0) / Number(total) * 100)));
  }
  function number(value) { return value == null ? 0 : Number(value) || 0; }
  function uuid() {
    try { if (root.crypto && root.crypto.randomUUID) return root.crypto.randomUUID(); } catch (error) { }
    return 'e4-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
  }
  function toast(message) { if (typeof root.toast === 'function') root.toast(message); }

  var SUBJECTS = [
    { id: 'course-data-structures', name: '数据结构', abbr: 'DS' },
    { id: 'course-computer-organization', name: '计算机组成原理', abbr: 'CO' },
    { id: 'course-operating-system', name: '操作系统', abbr: 'OS' },
    { id: 'course-computer-network', name: '计算机网络', abbr: 'CN' }
  ];
  var ROUTES = {
    home: '#space/exam408',
    years: '#space/exam408/years',
    special: '#space/exam408/special',
    papers: '#space/exam408/papers',
    analysis: '#space/exam408/analysis'
  };
  var TYPE_LABEL = { single: '单项选择', multiple: '多项选择', boolean: '判断', fill: '填空', short: '综合应用', comprehensive: '综合应用' };

  var target = null, mounted = false, seq = 0;
  var state = {
    home: null,
    years: { index: null, detail: null, year: '', past: null, pastError: '' },
    special: {
      courses: null, mastery: null, review: null, courseId: '', nodeId: '',
      graph: null, questions: [], courseCounts: {}, typeFilter: '', questionIndex: 0,
      detail: null, detailId: '', detailLoading: '', detailError: '',
      result: null, resultQuestionId: '', reviewItem: null,
      favorites: [], favoriteAvailable: true, favoriting: false, indexStats: null,
      openChapters: {}, treeOpen: true, filtersOpen: false
    },
    papers: {
      exams: null, templates: null, gaps: null, creating: false, error: '',
      ai: {
        requests: [], unavailable: false, error: '', createError: '', actionError: '',
        operationId: '', creating: false, selectedId: '', detail: null, detailError: '',
        canceling: '', pollTimer: null, pollGen: 0
      }
    },
    exam: {
      paper: null, answers: {}, marked: {}, deadline: 0, timer: null, saveTimer: null,
      dirty: false, saving: false, savedAt: null, saveError: '', currentPos: 0,
      mode: 'paper', expired: false, submitting: false, scrollHandler: null
    },
    report: null
  };

  /* ---------------------------------------------------------------- 数据层 */
  function spaceAvailable() { return !!(root.XueyaPlatform && root.XueyaPlatform.available); }
  function localToken() { return root.__XUEYA_LOCAL_TOKEN__ || ''; }
  function api(path, options) {
    if (!spaceAvailable()) return Promise.reject(new Error('本地服务未连接，请刷新页面后重试'));
    return root.XueyaPlatform.spaceFetch(path, options || {}).then(function (response) {
      return response.json();
    }).then(function (value) {
      if (!value || value.ok !== true) throw new Error((value && value.error) || 'REQUEST_FAILED');
      return value;
    });
  }
  function apiGet(path) { return api(path); }
  function postJson(path, body) {
    return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  }
  function rawJson(path, options) {
    var init = Object.assign({ credentials: 'same-origin', cache: 'no-store' }, options || {});
    var headers = Object.assign({}, init.headers || {});
    function send(token) {
      if (token) headers['X-Xueya-Token'] = token;
      init.headers = headers;
      return fetch(path, init).then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          try { data = JSON.parse(text); } catch (error) { data = null; }
          return { status: response.status, ok: response.ok, data: data };
        });
      });
    }
    if (localToken()) return send(localToken());
    return fetch('/api/platform/bootstrap', { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (boot) { return send(boot && boot.token ? boot.token : ''); })
      .catch(function () { return send(''); });
  }
  function guard(token) { return mounted && token === seq; }
  function subjectByCourse(courseId) {
    for (var i = 0; i < SUBJECTS.length; i += 1) if (SUBJECTS[i].id === courseId) return SUBJECTS[i];
    return null;
  }
  function courseBySubject(subjectName) {
    for (var i = 0; i < SUBJECTS.length; i += 1) if (SUBJECTS[i].name === subjectName) return SUBJECTS[i];
    return null;
  }
  function subjectNameOfCourse(courseId) {
    var subject = subjectByCourse(courseId);
    return subject ? subject.name : '';
  }
  function typeLabel(type) { return TYPE_LABEL[type] || (type || '未知题型'); }
  function isShortType(type) { return type === 'short' || type === 'comprehensive'; }

  /* ------------------------------------------------------------ 通用 UI 壳 */
  function setLoading(text) {
    if (!target) return;
    target.innerHTML = '<div class="e4-root"><div class="e4-state" role="status"><span class="e4-spinner" aria-hidden="true"></span><p>' + escapeHtml(text || '正在读取…') + '</p></div></div>';
  }
  function friendlyError(message) {
    var text = String(message || '');
    if (/Failed to fetch|NetworkError|Load failed|ERR_FAILED|ERR_CONNECTION|fetch failed/i.test(text)) {
      return '网络请求失败：本地服务可能未启动或连接中断。请确认本地服务已启动后重试。';
    }
    if (/401|LOGIN_REQUIRED|AUTH_REQUIRED/i.test(text)) return '登录状态已失效，请刷新页面重新登录。';
    if (/不完整|REQUEST_FAILED/i.test(text)) return '服务返回的数据不完整，请重试或稍后再试。';
    return text || '请求失败';
  }
  function renderFailure(message, retryLabel) {
    if (!target) return;
    message = friendlyError(message);
    target.innerHTML = '<div class="e4-root"><div class="e4-state e4-state-error" role="alert">' +
      '<span class="material-symbols-outlined" aria-hidden="true">error</span>' +
      '<h2>页面暂时无法读取</h2><p>' + escapeHtml(message || '请求失败') + '</p>' +
      '<div class="e4-state-actions"><button type="button" class="e4-btn e4-btn-primary" data-e4-retry>' + escapeHtml(retryLabel || '重新读取') + '</button>' +
      '<a class="e4-btn" href="' + ROUTES.home + '">返回备考中心</a></div></div></div>';
    var retry = target.querySelector('[data-e4-retry]');
    if (retry) retry.onclick = function () { retryView(); };
  }
  var currentRetry = null;
  function retryView() { if (typeof currentRetry === 'function') currentRetry(); }
  function pageHead(options) {
    options = options || {};
    var back = options.back ? '<a class="e4-back" href="' + options.back.href + '">← ' + escapeHtml(options.back.label) + '</a>' : '';
    var actions = options.actions ? '<div class="e4-actions">' + options.actions + '</div>' : '';
    return '<header class="e4-head">' + back +
      '<div class="e4-head-row"><div class="e4-head-main">' +
      (options.eyebrow ? '<p class="e4-eyebrow">' + escapeHtml(options.eyebrow) + '</p>' : '') +
      '<h1 class="e4-title">' + escapeHtml(options.title || '408 考研') + '</h1>' +
      (options.sub ? '<p class="e4-sub">' + options.sub + '</p>' : '') +
      '</div>' + actions + '</div></header>';
  }
  function linkButton(href, label, variant) {
    return '<a class="e4-btn' + (variant ? ' ' + variant : '') + '" href="' + href + '">' + label + '</a>';
  }
  function chip(text, tone) { return '<span class="e4-chip' + (tone ? ' e4-chip-' + tone : '') + '">' + escapeHtml(text) + '</span>'; }
  function emptyState(icon, title, text, actionHtml) {
    return '<div class="e4-empty"><span class="material-symbols-outlined" aria-hidden="true">' + escapeHtml(icon || 'inbox') + '</span>' +
      '<h3>' + escapeHtml(title || '暂无数据') + '</h3>' +
      (text ? '<p>' + text + '</p>' : '') + (actionHtml || '') + '</div>';
  }
  function metric(label, value, note, tone) {
    return '<div class="e4-metric' + (tone ? ' e4-metric-' + tone : '') + '"><span class="e4-metric-label">' + escapeHtml(label) + '</span>' +
      '<strong class="e4-metric-value">' + escapeHtml(value) + '</strong>' +
      (note ? '<span class="e4-metric-note">' + escapeHtml(note) + '</span>' : '') + '</div>';
  }
  function progressBar(percent, tone) {
    return '<div class="e4-bar' + (tone ? ' e4-bar-' + tone : '') + '"><i style="width:' + Math.max(0, Math.min(100, Number(percent) || 0)) + '%"></i></div>';
  }

  /* --------------------------------------------------------------- 路由入口 */
  function mount(el, pieces) {
    target = el; mounted = true; seq += 1;
    stopAiPolling();
    leaveSitting();
    stopExamClock();
    state.exam = {
      paper: null, answers: {}, marked: {}, deadline: 0, timer: null, saveTimer: null,
      dirty: false, saving: false, pendingSave: false, savePromise: null, savedAt: null, saveError: '', currentPos: 0,
      mode: 'paper', expired: false, submitting: false, scrollHandler: null
    };
    var tail = (pieces || location.hash.replace(/^#/, '').split('/')).slice(2);
    var name = tail[0] || 'home';
    if (name === 'paper' && tail[1]) { openPaperRoute(decodeURIComponent(tail[1])); return; }
    if (name === 'report' && tail[1]) { openReportRoute(decodeURIComponent(tail[1])); return; }
    if (name === 'years') { tail[1] ? openYearRoute(decodeURIComponent(tail[1])) : openYearsRoute(); return; }
    if (name === 'special') { openSpecialRoute(tail[1] ? decodeURIComponent(tail[1]) : '', tail[2] ? decodeURIComponent(tail[2]) : ''); return; }
    if (name === 'papers') { openPapersRoute(); return; }
    if (name === 'analysis') { openAnalysisRoute(); return; }
    openHomeRoute();
  }
  function unmount() {
    mounted = false; seq += 1;
    stopAiPolling();
    if (state.exam.timer) { clearInterval(state.exam.timer); state.exam.timer = null; }
    if (state.exam.saveTimer) { clearTimeout(state.exam.saveTimer); state.exam.saveTimer = null; }
    if (state.exam.paper && state.exam.dirty && !state.exam.expired && !state.exam.submitting) {
      flushDraftKeepalive();
    }
    leaveSitting();
    target = null; currentRetry = null;
  }
  function stopExamClock() { if (state.exam.timer) { clearInterval(state.exam.timer); state.exam.timer = null; } }
  function enterSitting() {
    document.body.classList.add('e4-sitting-active');
    window.addEventListener('beforeunload', onBeforeUnload);
  }
  function leaveSitting() {
    document.body.classList.remove('e4-sitting-active');
    window.removeEventListener('beforeunload', onBeforeUnload);
  }
  function onBeforeUnload(event) {
    if (state.exam.paper && state.exam.dirty && !state.exam.expired) {
      event.preventDefault();
      event.returnValue = '';
      return '';
    }
    return undefined;
  }
  function flushDraftKeepalive() {
    var paper = state.exam.paper;
    if (!paper) return;
    var headers = { 'Content-Type': 'application/json' };
    var token = localToken();
    if (token) headers['X-Xueya-Token'] = token;
    try {
      fetch('/api/learning/space/catalog/exams/' + encodeURIComponent(paper.id) + '/answers', {
        method: 'POST', credentials: 'same-origin', keepalive: true, headers: headers,
        body: JSON.stringify({ answers: state.exam.answers })
      }).catch(function () { });
    } catch (error) { }
  }
  function replaceHash(hash) {
    try { history.replaceState(null, '', '#' + hash); } catch (error) { location.hash = hash; }
  }

  /* ------------------------------------------------------------- 1. 备考中心 */
  function openHomeRoute() {
    currentRetry = openHomeRoute;
    var token = ++seq;
    setLoading('正在读取 408 备考数据…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exam-index'),
      apiGet('/api/learning/space/catalog/exam/questions?limit=1'),
      apiGet('/api/learning/space/catalog/mastery'),
      apiGet('/api/learning/space/catalog/exams'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [], count: 0 }; }),
      apiGet('/api/learning/space/catalog/past-papers').catch(function () { return { papers: [] }; })
    ]).then(function (values) {
      if (!guard(token)) return;
      state.home = {
        index: values[0], pool: values[1], mastery: values[2], exams: values[3], review: values[4], past: values[5]
      };
      renderHome();
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function poolTotal(pool) {
    var counts = (pool && pool.counts) || [], total = 0;
    counts.forEach(function (row) { total += number(row.n); });
    return total;
  }
  function masteryForSubject(mastery, subjectName) {
    var courses = (mastery && mastery.courses) || [];
    for (var i = 0; i < courses.length; i += 1) if (courses[i].name === subjectName) return courses[i];
    return null;
  }
  function renderHome() {
    var data = state.home, index = data.index || {}, mastery = data.mastery || {}, exams = (data.exams && data.exams.exams) || [];
    var years = index.years || [], entries = index.entries || [];
    var verified = entries.filter(function (entry) { return entry.verification === 'verified_index'; }).length;
    var poolCount = poolTotal(data.pool);
    var reviewList = (data.review && data.review.questions) || [];
    var courseCount = 0, nodeCount = 0, attemptedTotal = 0;
    var subjectCourseIds = SUBJECTS.map(function (subject) { return subject.id; });
    (mastery.courses || []).forEach(function (course) {
      // This card describes the four 408 subjects; unrelated courses (database,
      // machine-learning, ...) must not be aggregated into the 408 counters.
      if (subjectCourseIds.indexOf(course.courseId || course.id) < 0) return;
      courseCount += number(course.questionCount);
      nodeCount += (course.nodes || []).length;
      attemptedTotal += number(course.attempted);
    });
    var examOnly = Math.max(0, poolCount - courseCount);
    var pastPapers = (data.past && data.past.papers) || [];
    var pastPaperCount = pastPapers.length;
    var realQuestionCount = pastPapers.reduce(function (sum, item) { return sum + number(item.questionCount); }, 0);
    var baseCourseCount = Math.max(0, courseCount - realQuestionCount);
    var submitted = exams.filter(function (exam) { return exam.status === 'submitted'; });
    var running = exams.filter(function (exam) { return exam.status === 'running'; });
    var ready = exams.filter(function (exam) { return exam.status === 'ready'; });

    var totalAnswerable = examOnly + baseCourseCount + realQuestionCount;
    var overallPct = totalAnswerable ? Math.round((attemptedTotal / totalAnswerable) * 1000) / 10 : 0;
    var avgScore = submitted.length
      ? (submitted.reduce(function (sum, ex) { return sum + number(ex.score); }, 0) / submitted.length).toFixed(1) + ' 分'
      : '—';
    var realSubmittedCount = submitted.filter(function (ex) { return ex.mode === 'past_paper' || ex.mode === 'past_exam' || ex.exam_year; }).length;
    var statusText = attemptedTotal === 0 ? '尚未开始' : (reviewList.length > 10 ? '需重点巩固' : (attemptedTotal >= 100 ? '稳步推进' : '初阶起步'));

    // Exam countdown stored locally per browser (default: upcoming Dec 19)
    var targetDateKey = 'xueya-408-target-date';
    var savedDate = '';
    try { savedDate = localStorage.getItem(targetDateKey) || ''; } catch (err) {}
    if (!/^\d{4}-\d{2}-\d{2}$/.test(savedDate)) {
      var nowD = new Date();
      var y = nowD.getFullYear();
      var cand = new Date(y, 11, 19);
      if (cand.getTime() <= nowD.getTime()) cand = new Date(y + 1, 11, 19);
      savedDate = cand.getFullYear() + '-' + String(cand.getMonth() + 1).padStart(2, '0') + '-' + String(cand.getDate()).padStart(2, '0');
    }
    var diffDays = Math.max(0, Math.ceil((new Date(savedDate + 'T00:00:00').getTime() - new Date().setHours(0, 0, 0, 0)) / 86400000));

    var subjectMeta = {
      '数据结构': { icon: 'account_tree', tone: 'blue' },
      '计算机组成原理': { icon: 'developer_board', tone: 'violet' },
      '操作系统': { icon: 'terminal', tone: 'cyan' },
      '计算机网络': { icon: 'public', tone: 'green' }
    };
    var progressHtml = SUBJECTS.map(function (subject) {
      var course = masteryForSubject(mastery, subject.name);
      var meta = subjectMeta[subject.name] || { icon: 'menu_book', tone: 'blue' };
      var courseId = course ? (course.courseId || course.id || '') : '';
      var href = courseId ? '#space/exam408/special/' + encodeURIComponent(courseId) : ROUTES.special;
      var attempted = course ? number(course.attempted) : 0;
      var qCount = course ? number(course.questionCount) : 0;
      var attemptRatio = course ? pct(attempted, qCount) : 0;
      var wrongRate = course && attempted > 0 && course.accuracy != null
        ? Math.max(0, Math.round((1 - number(course.accuracy)) * 1000) / 10)
        : null;
      var seenWeak = {};
      var subWrong = reviewList.filter(function (item) {
        return (item.courseId && courseId && item.courseId === courseId) || item.subject === subject.name;
      }).map(function (item) { return item.nodeTitle || item.topic; }).filter(function (t) {
        if (!t || seenWeak[t]) return false;
        seenWeak[t] = true;
        return true;
      }).slice(0, 2);
      var metaFoot = wrongRate !== null
        ? ('<span class="e4-wrong-pill">错题率 ' + wrongRate + '%</span>' + (subWrong.length ? '<span class="e4-weak-inline">薄弱点：' + escapeHtml(subWrong.join('、')) + '</span>' : ''))
        : '<span class="e4-meta">尚未开始练习</span>';
      var starPct = Math.max(2, Math.min(99, attemptRatio));
      var starBar = '<div class="e4-star-track" role="progressbar" aria-valuenow="' + attemptRatio + '" aria-valuemin="0" aria-valuemax="100">' +
        '<div class="e4-star-fill e4-fill-' + meta.tone + '" style="width:' + attemptRatio + '%"></div>' +
        (attemptRatio > 0 ? '<span class="e4-star-tip" style="left:' + starPct + '%" aria-hidden="true">✦</span>' : '') +
      '</div>';
      return '<div class="e4-wb-subject">' +
        '<div class="e4-wb-subject-main">' +
          '<div class="e4-wb-subject-head">' +
            '<span class="e4-prog-icon e4-tone-' + meta.tone + ' material-symbols-outlined" aria-hidden="true">' + meta.icon + '</span>' +
            '<span class="e4-progress-name">' + escapeHtml(subject.name) + '</span>' +
            '<span class="e4-wb-ratio">' + (attempted ? (attemptRatio + '% ') : '') + '<small>(' + attempted + '/' + qCount + ' 题)</small></span>' +
          '</div>' +
          '<div class="e4-prog-track">' + starBar + '</div>' +
          '<div class="e4-wb-subject-foot">' + metaFoot + '</div>' +
        '</div>' +
        '<a class="e4-prog-btn" href="' + href + '">' + (attempted ? '继续刷题 →' : '去练习 →') + '</a>' +
      '</div>';
    }).join('');

    var coreEntries = [
      { href: ROUTES.papers, icon: 'edit_note', title: '全真模拟考试', desc: '47 题 · 150 分 · 180 分钟标准考场', cta: ready.length ? '继续开考' : '进入模考' },
      { href: ROUTES.years, icon: 'history_edu', title: '历年真题库', desc: (years.length ? years[0] + '–' + years[years.length - 1] + ' ' : '') + '按年份专项查阅', cta: '浏览真题' },
      { href: ROUTES.special, icon: 'account_tree', title: '考点专项练习', desc: nodeCount + ' 个考点逐章突破，即做即判', cta: '开始练习' },
      { href: ROUTES.analysis, icon: 'insights', title: '学情诊断分析', desc: '定位薄弱考点与复习建议', cta: '查看报告' }
    ];
    var coreGridHtml = coreEntries.map(function (item) {
      return '<a class="e4-wb-entry" href="' + item.href + '">' +
        '<div class="e4-wb-entry-head"><span class="material-symbols-outlined" aria-hidden="true">' + item.icon + '</span><strong>' + escapeHtml(item.title) + '</strong></div>' +
        '<p>' + escapeHtml(item.desc) + '</p>' +
        '<span class="e4-wb-entry-cta">' + escapeHtml(item.cta) + '</span></a>';
    }).join('');

    function paperDisplayName(exam) {
      if (exam.exam_year) return exam.exam_year + ' 年 408 真题卷';
      if (exam.mode === 'past_exam' || exam.mode === 'past_paper') {
        var yr = String(exam.id || '').match(/20\d{2}/);
        return yr ? (yr[0] + ' 年 408 真题卷') : ('408 真题卷 · ' + shortId(exam.id));
      }
      if (exam.mode === 'ai_original') return '408 AI 原创模拟卷';
      return '408 标准模拟卷';
    }
    var recent = exams.slice(0, 4);
    var recentHtml = recent.length ? '<ul class="e4-wb-recent-list">' + recent.map(function (exam) {
      var label = paperDisplayName(exam);
      var action = exam.status === 'submitted' ? '查看报告' : (exam.status === 'running' ? '继续考试' : (exam.status === 'ready' ? '进入考试' : '已隔离'));
      var href = exam.status === 'submitted' ? '#space/exam408/report/' + encodeURIComponent(exam.id) : '#space/exam408/paper/' + encodeURIComponent(exam.id);
      var score = exam.status === 'submitted' && exam.score != null ? number(exam.score) + ' 分' : paperStatusLabel(exam.status);
      return '<li class="e4-wb-recent-row"><span class="e4-wb-recent-title">' + escapeHtml(label) + '</span><span class="e4-wb-recent-score">' + escapeHtml(score) + '</span><span class="e4-meta">' + escapeHtml(fmtDateTime(exam.submitted_at || exam.created_at).slice(5, 16)) + '</span><a class="e4-list-link" href="' + href + '">' + action + ' →</a></li>';
    }).join('') + '</ul>' : '<div class="e4-wb-empty-inline"><p>还没有模考记录，完成首套全真模拟后成绩将显示在这里。</p><a class="e4-prog-btn" href="' + ROUTES.papers + '">进入模拟考试 →</a></div>';

    var runningExam = running[0] || null;
    var resumeBannerHtml = runningExam
      ? '<a class="e4-wb-resume" href="#space/exam408/paper/' + encodeURIComponent(runningExam.id) + '"><div><span class="e4-wb-resume-tag">继续上次学习</span><strong>' + escapeHtml(paperDisplayName(runningExam)) + '</strong></div><span class="e4-btn e4-btn-primary">继续练习 →</span></a>'
      : '';

    target.innerHTML = '<div class="e4-root e4-overview-v2 e4-wb-v3">' +
      '<header class="e4-wb-top">' +
        '<div class="e4-wb-top-left">' +
          '<div class="e4-wb-head-main">' +
            '<h1>408 考研工作台</h1>' +
          '</div>' +
          '<div class="e4-wb-kpi-inline">' +
            '<div class="e4-wb-kpi"><span>总进度</span><div class="e4-wb-kpi-val"><b>' + attemptedTotal + ' / ' + totalAnswerable.toLocaleString('en-US') + ' 题</b><small>(' + overallPct + '%)</small></div></div>' +
            '<div class="e4-wb-kpi"><span>历年真题</span><div class="e4-wb-kpi-val"><b>' + realSubmittedCount + ' / ' + pastPaperCount + ' 套</b></div></div>' +
            '<div class="e4-wb-kpi"><span>错题待复习</span><div class="e4-wb-kpi-val"><b class="' + (reviewList.length ? 'is-rose' : '') + '">' + reviewList.length + ' 题</b></div></div>' +
            '<div class="e4-wb-kpi"><span>模考均分</span><div class="e4-wb-kpi-val"><b>' + escapeHtml(avgScore) + '</b></div></div>' +
            '<div class="e4-wb-kpi"><span>备考状态</span><div class="e4-wb-kpi-val"><b>' + escapeHtml(statusText) + '</b></div></div>' +
          '</div>' +
        '</div>' +
        '<div class="e4-countdown-card" title="点击日期可修改目标初试日">' +
          '<span class="e4-countdown-label">距初试倒计时</span>' +
          '<div class="e4-countdown-num"><strong data-e4-cd-days>' + diffDays + '</strong><span>天</span></div>' +
          '<input type="date" class="e4-countdown-input" data-e4-cd-input value="' + escapeHtml(savedDate) + '" aria-label="目标初试日期">' +
        '</div>' +
      '</header>' +
      resumeBannerHtml +
      '<div class="e4-wb-grid">' +
        '<section class="e4-panel e4-progress-panel"><div class="e4-panel-head"><h2>四科备考进度与核心考点</h2></div>' +
          '<div class="e4-progress-list">' + progressHtml + '</div>' +
        '</section>' +
        '<aside class="e4-wb-side">' +
          '<section class="e4-panel"><div class="e4-panel-head"><h2>核心功能区</h2></div><div class="e4-wb-entries">' + coreGridHtml + '</div></section>' +
          '<section class="e4-panel e4-recent-panel"><div class="e4-panel-head"><h2>最近模考记录</h2>' + (recent.length ? '<a class="e4-list-link" href="' + ROUTES.papers + '">全部试卷</a>' : '') + '</div>' + recentHtml + '</section>' +
        '</aside>' +
      '</div></div>';

    var resumeCard = target.querySelector('.e4-wb-resume');
    if (resumeCard) {
      resumeCard.addEventListener('pointermove', function (event) {
        var rect = resumeCard.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        resumeCard.style.setProperty('--spot-x', (event.clientX - rect.left).toFixed(1) + 'px');
        resumeCard.style.setProperty('--spot-y', (event.clientY - rect.top).toFixed(1) + 'px');
      });
    }

    var cdInput = target.querySelector('[data-e4-cd-input]');
    var cdDays = target.querySelector('[data-e4-cd-days]');
    if (cdInput && cdDays) {
      cdInput.addEventListener('change', function () {
        var val = cdInput.value;
        if (!/^\d{4}-\d{2}-\d{2}$/.test(val)) return;
        try { localStorage.setItem(targetDateKey, val); } catch (err) {}
        var d = Math.max(0, Math.ceil((new Date(val + 'T00:00:00').getTime() - new Date().setHours(0, 0, 0, 0)) / 86400000));
        cdDays.textContent = String(d);
      });
    }
  }
  function shortId(id) { return String(id || '').replace(/^paper-/, '').slice(0, 10) + '…'; }
  function paperStatusLabel(status) {
    return { ready: '未开考', running: '进行中', submitted: '已交卷', quarantined: '已隔离', superseded: '已归档' }[status] || status || '未知';
  }
  function paperStatusTone(status) {
    return { ready: 'info', running: 'warn', submitted: 'ok', quarantined: 'red' }[status] || '';
  }

  /* ------------------------------------------------------------ 2. 历年真题 */
  function openYearsRoute() {
    currentRetry = openYearsRoute;
    var token = ++seq;
    setLoading('正在读取历年真题索引…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exam-index'),
      apiGet('/api/learning/space/catalog/past-papers').catch(function () { return { papers: [] }; })
    ]).then(function (values) {
      if (!guard(token)) return;
      state.years.index = values[0];
      state.years.coverage = values[1].papers || [];
      renderYears();
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function yearStats(entries) {
    var map = {};
    entries.forEach(function (entry) {
      var key = String(entry.year);
      var row = map[key] || (map[key] = { year: key, total: 0, single: 0, comprehensive: 0, verified: 0, points: 0 });
      row.total += 1;
      row.points += number(entry.points);
      if (entry.type === 'comprehensive' || entry.type === 'short') row.comprehensive += 1; else row.single += 1;
      if (entry.verification === 'verified_index') row.verified += 1;
    });
    return map;
  }
  function renderYears() {
    var value = state.years.index || {}, entries = value.entries || [], years = value.years || [];
    var stats = yearStats(entries);
    var coverage = {};
    (state.years.coverage || []).forEach(function (item) { coverage[String(item.year)] = item; });
    var covered = (state.years.coverage || []).length;
    var realCount = (state.years.coverage || []).reduce(function (sum, item) { return sum + number(item.questionCount); }, 0);
    var verified = entries.filter(function (entry) { return entry.verification === 'verified_index'; }).length;
    var cards = years.map(function (year) {
      var row = stats[String(year)] || { total: 0, verified: 0, single: 0, comprehensive: 0 };
      var real = coverage[String(year)];
      if (real) {
        return '<a class="e4-year is-real" href="' + ROUTES.years + '/' + encodeURIComponent(year) + '"><span class="e4-year-num">' + escapeHtml(year) + '</span><span class="e4-year-meta">' + real.questionCount + ' 题 · ' + number(real.totalScore) + ' 分 · ' + number(real.durationMinutes) + ' 分钟</span><span class="e4-year-tags">' + chip('真实真题', 'ok') + chip('可整卷', 'violet') + '</span></a>';
      }
      return '<a class="e4-year" href="' + ROUTES.years + '/' + encodeURIComponent(year) + '"><span class="e4-year-num">' + escapeHtml(year) + '</span><span class="e4-year-meta">' + row.total + ' 个题号 · ' + row.single + ' 单选 / ' + row.comprehensive + ' 综合</span><span class="e4-year-tags">' + chip('待补齐题面', 'warn') + chip('可作答 0', 'muted') + '</span></a>';
    }).join('');
    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'PAST PAPERS · 2009–2026',
        title: '历年真题',
        back: { href: ROUTES.home, label: '备考中心' },
        sub: '18 套年份（2009–2026）的真实题面、答案与解析已接入：可直接逐题练习或整卷限时考试。',
        actions: linkButton(ROUTES.special, '去考点专项练习')
      }) +
      '<div class="e4-metrics">' +
        metric('年份', years.length + ' 年', (years[0] || '') + ' – ' + (years[years.length - 1] || ''), 'amber') +
        metric('真题已收录', realCount + ' 道', covered + ' 套可整卷作答', 'green') +
        metric('年份覆盖', covered + ' / ' + years.length, '真实题面已接通', 'blue') +
        metric('年份覆盖', covered + ' / ' + years.length, '18 套真实题面已接通', 'green') +
      '</div>' +
      '<section class="e4-year-grid" aria-label="按年份查看真题索引">' + cards + '</section>' +
      '<section class="e4-panel e4-policy"><div class="e4-panel-head"><h2>来源与边界</h2>' + chip(value.sourcePolicy || 'index_only', 'muted') + '</div>' +
        '<p>18 套年份的真实题面、答案与解析已保存在本地学习库，可直接作答；2009/2010 两道图形选项题已从官方 Typst 源恢复并核对。</p>' +
        '<p class="e4-meta">索引版本：' + escapeHtml(value.version || '—') + ' · 共 ' + entries.length + ' 条 · 仅元数据，无题面。</p>' +
        '<div class="e4-inline-actions"><a class="e4-btn" href="' + ROUTES.papers + '">用原创题模拟考试</a><a class="e4-btn" href="' + ROUTES.special + '">去考点专项</a></div>' +
      '</section></div>';
  }
  function openYearRoute(year) {
    currentRetry = function () { openYearRoute(year); };
    var token = ++seq;
    state.years.year = year;
    setLoading('正在读取 ' + year + ' 年真题索引…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exam-index?year=' + encodeURIComponent(year)),
      apiGet('/api/learning/space/catalog/past-papers/' + encodeURIComponent(year)).catch(function (error) { return { error: error.message }; })
    ]).then(function (values) {
      if (!guard(token)) return;
      state.years.detail = values[0];
      state.years.past = values[1] && values[1].paper ? values[1] : null;
      state.years.pastError = values[1] && values[1].error ? values[1].error : '';
      renderYearDetail(year);
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function rangeLabel(entries) {
    var positions = entries.map(function (entry) { return number(entry.number); }).filter(Boolean).sort(function (a, b) { return a - b; });
    if (!positions.length) return '';
    var groups = [], start = positions[0], prev = positions[0];
    for (var i = 1; i < positions.length; i += 1) {
      if (positions[i] === prev + 1) { prev = positions[i]; continue; }
      groups.push(start === prev ? String(start) : start + '–' + prev);
      start = prev = positions[i];
    }
    groups.push(start === prev ? String(start) : start + '–' + prev);
    return groups.join('、');
  }
  function renderYearDetail(year) {
    var value = state.years.detail || {}, entries = (value.entries || []).slice().sort(function (a, b) { return number(a.number) - number(b.number); });
    var singles = entries.filter(function (entry) { return entry.type !== 'comprehensive' && entry.type !== 'short'; });
    var comprehensives = entries.filter(function (entry) { return entry.type === 'comprehensive' || entry.type === 'short'; });
    var verified = entries.filter(function (entry) { return entry.verification === 'verified_index'; }).length;
    function rows(list) {
      return list.map(function (entry) {
        var source = safeUrl(entry.sourceUrl);
        var answers = safeUrl(entry.answersUrl);
        return '<tr><td class="e4-num">' + escapeHtml(entry.number) + '</td>' +
          '<td>' + escapeHtml(typeLabel(entry.type)) + '</td>' +
          '<td>' + escapeHtml(entry.points) + ' 分</td>' +
          '<td>' + (entry.verification === 'verified_index' ? chip('已核验索引', 'ok') : chip('仅索引·未核验', 'muted')) + '</td>' +
          '<td>' + (entry.verification === 'verified_index' ? escapeHtml(entry.subject || '') + (entry.topic ? ' · ' + escapeHtml(entry.topic) : '') : '—') + '</td>' +
          '<td class="e4-source-cell">' + (source ? '<a href="' + source + '" target="_blank" rel="noopener noreferrer">原站</a>' : '—') +
          (answers ? ' · <a href="' + answers + '" target="_blank" rel="noopener noreferrer">答案页</a>' : '') + '</td>' +
          '<td>' + chip('资料索引', 'muted') + '</td></tr>';
      }).join('');
    }
    function indexSection(title, note, list) {
      if (!list.length) return '';
      return '<details class="e4-panel e4-index-details"><summary><span>' + escapeHtml(title) + '</span><span class="e4-meta">' + escapeHtml(note) + ' · 资料索引，默认折叠</span><span class="material-symbols-outlined" aria-hidden="true">expand_more</span></summary>' +
        '<div class="e4-table-wrap"><table class="e4-table"><thead><tr><th>题号</th><th>题型</th><th>分值</th><th>核验状态</th><th>科目 / 主题</th><th>来源</th><th>可用状态</th></tr></thead>' +
        '<tbody>' + rows(list) + '</tbody></table></div></details>';
    }
    var past = state.years.past || null;
    var pastQuestions = (past && past.questions) || [];
    var hasPast = pastQuestions.length === 47;
    var questionRows = pastQuestions.map(function (item) {
      var body = item.body || {};
      var preview = plainQuestionText(body.prompt || '');
      return '<li class="e4-past-row"><span class="e4-past-no">' + item.position + '</span><div class="e4-past-main"><div class="e4-past-title">' + escapeHtml(typeLabel(body.type)) + ' · ' + number(item.points) + ' 分 <span class="e4-meta">' + escapeHtml(body.subject || '') + '</span></div><p>' + escapeHtml(preview.slice(0, 180)) + (preview.length > 180 ? '…' : '') + '</p></div><span class="material-symbols-outlined" aria-hidden="true">chevron_right</span></li>';
    }).join('');
    var content = '';
    if (hasPast) {
      content = pageHead({
        eyebrow: 'PAST PAPER · ' + year,
        title: year + ' 年 408 真题',
        back: { href: ROUTES.years, label: '全部年份' },
        sub: '真实试卷已收录：47 题 · 150 分 · 180 分钟。可直接开始整套限时真题，也可先逐题练习。',
        actions: linkButton(ROUTES.papers, '模拟考试')
      }) +
      '<div class="e4-metrics">' +
        metric('收录题量', '47 题', '40 单选 + 7 综合 · 真实真题', 'green') +
        metric('试卷总分', '150 分', '按当年真实试卷结构', 'violet') +
        metric('单选题', '40 题', '每题 2 分 · 共 80 分', 'blue') +
        metric('综合应用题', '7 题', '共 70 分 · 保留小问与参考答案', 'amber') +
      '</div>' +
      '<div class="e4-past-actions"><button type="button" class="e4-btn e4-btn-primary" data-e4-start-past="' + year + '"><span class="material-symbols-outlined">timer</span>开始整套真题考试</button><button type="button" class="e4-btn" data-e4-past-scroll>逐题浏览与练习</button><span class="e4-meta">开始后生成当前账号独立试卷快照，按服务器计时。</span></div>' +
      '<section class="e4-panel e4-past-panel" id="e4-past-list"><div class="e4-panel-head"><h2>本年真题</h2><span class="e4-meta">点击任意题目开始单题练习；也可以直接开始整套考试</span></div><ol class="e4-past-list">' + questionRows + '</ol></section>' +
      '<div class="e4-past-index">' + indexSection('资料索引与来源', '题号、来源与核验状态', singles) + indexSection('综合题索引', '题号范围 ' + (rangeLabel(comprehensives) || '—'), comprehensives) + '</div>';
    } else {
      content = pageHead({
        eyebrow: 'PAST PAPER · ' + year,
        title: year + ' 年 408 真题',
        back: { href: ROUTES.years, label: '全部年份' },
        sub: '该年份的真实题面尚未完成导入或核验，当前只展示资料索引；不以索引冒充可作答题。',
        actions: linkButton(ROUTES.special, '去考点专项')
      }) + '<div class="e4-metrics">' +
        metric('题号', entries.length + ' 题', '第 ' + (entries[0] ? rangeLabel(entries) : '—') + ' 题', 'amber') +
        metric('单项选择题', singles.length + ' 题', rangeLabel(singles) ? '第 ' + rangeLabel(singles) + ' 题' : '—', 'blue') +
        metric('综合应用题', comprehensives.length + ' 题', rangeLabel(comprehensives) ? '第 ' + rangeLabel(comprehensives) + ' 题' : '—', 'violet') +
        metric('已核验索引', verified + ' 条', '仅元数据核验，不含题面', 'green') +
      '</div>' + indexSection('单项选择题索引', rangeLabel(singles) ? '第 ' + rangeLabel(singles) + ' 题' : '', singles) + indexSection('综合应用题索引', rangeLabel(comprehensives) ? '第 ' + rangeLabel(comprehensives) + ' 题' : '', comprehensives);
    }
    target.innerHTML = '<div class="e4-root">' + content + '</div>';
    var startButton = target.querySelector('[data-e4-start-past]');
    if (startButton) startButton.onclick = function () { startPastPaper(year, startButton); };
    var scrollButton = target.querySelector('[data-e4-past-scroll]');
    if (scrollButton) scrollButton.onclick = function () { var node = target.querySelector('#e4-past-list'); if (node) node.scrollIntoView({ behavior: 'smooth', block: 'start' }); };
    target.querySelectorAll('.e4-past-row').forEach(function (row, index) {
      row.onclick = function () {
        var item = pastQuestions[index]; if (!item) return;
        if ((item.body || {}).type === 'single') openPastQuestion(year, item);
        else startPastPaper(year, null, item.position);
      };
    });
  }
  function openPastQuestion(year, item) {
    var body = item.body || {};
    apiGet('/api/learning/space/catalog/questions/' + encodeURIComponent(item.questionId)).then(function (value) {
      var detail = value.question || {};
      var modal = document.createElement('div');
      modal.className = 'e4-past-modal';
      modal.innerHTML = '<div class="e4-past-dialog" role="dialog" aria-modal="true" aria-labelledby="e4-past-title">' +
        '<header class="e4-past-dialog-head"><div><span class="e4-eyebrow">' + escapeHtml(String(year)) + ' 年真题 · 第 ' + item.position + ' 题</span><h2 id="e4-past-title">' + escapeHtml(typeLabel(body.type)) + ' · ' + number(item.points) + ' 分</h2></div><button type="button" class="e4-past-close" data-e4-past-close aria-label="关闭">×</button></header>' +
        '<div class="e4-past-dialog-body"><div class="e4-q-prompt e4-rich">' + (trustedHtml(detail.prompt) !== null ? trustedHtml(detail.prompt) : escapeHtml(detail.prompt || '')) + '</div>' +
        '<div class="e4-options" role="group" aria-label="选项">' + (detail.options || []).map(function (text, index) {
          return '<label class="e4-option"><input type="radio" name="e4-past-answer" value="' + index + '"><span class="e4-option-key">' + String.fromCharCode(65 + index) + '</span><span class="e4-option-text">' + (trustedHtml(text) !== null ? trustedHtml(text) : escapeHtml(text)) + '</span></label>';
        }).join('') + '</div>' +
        '<div class="e4-past-dialog-feedback" data-e4-past-feedback></div></div>' +
        '<footer class="e4-past-dialog-foot"><button type="button" class="e4-btn" data-e4-past-close>关闭</button><button type="button" class="e4-btn e4-btn-primary" data-e4-past-submit>提交答案</button></footer></div>';
      document.body.appendChild(modal);
      function close() { modal.remove(); }
      modal.querySelectorAll('[data-e4-past-close]').forEach(function (button) { button.onclick = close; });
      modal.onclick = function (event) { if (event.target === modal) close(); };
      document.addEventListener('keydown', function esc(event) { if (event.key === 'Escape') { close(); document.removeEventListener('keydown', esc); } });
      modal.querySelector('[data-e4-past-submit]').onclick = function () {
        var checked = modal.querySelector('input[name="e4-past-answer"]:checked');
        if (!checked) { toast('请先选择一个选项'); return; }
        var button = modal.querySelector('[data-e4-past-submit]'); button.disabled = true; button.textContent = '提交中…';
        postJson('/api/learning/space/catalog/attempts', { questionId: detail.id, questionVersion: detail.version, scene: 'exam408', answer: Number(checked.value), operationId: 'pastp-' + uuid() }).then(function (result) {
          var attempt = result.attempt || {}, evidence = attempt.evidence || {}, grade = evidence.result || {};
          var correct = grade.correct === true || grade.status === 'correct';
          var correctAnswer = grade.correctAnswer != null ? grade.correctAnswer : null;
          modal.querySelectorAll('input[name="e4-past-answer"]').forEach(function (input) { input.disabled = true; });
          var feedback = modal.querySelector('[data-e4-past-feedback]');
          feedback.innerHTML = '<div class="e4-feedback ' + (correct ? 'is-good' : 'is-bad') + '"><strong>' + (correct ? '回答正确' : '回答错误') + '</strong>' +
            (correctAnswer != null ? '<p>参考答案：' + escapeHtml(String.fromCharCode(65 + Number(correctAnswer))) + '</p>' : '') +
            (grade.explanation ? proseHtml(grade.explanation) : '') + '</div>';
          button.textContent = '已提交';
        }).catch(function (error) { button.disabled = false; button.textContent = '提交答案'; toast(error.message || '提交失败'); });
      };
    }).catch(function (error) { toast(error.message || '题目读取失败'); });
  }
  function startPastPaper(year, button, position) {
    if (button) { button.disabled = true; button.dataset.old = button.innerHTML; button.innerHTML = '<span class="e4-spinner"></span>正在创建试卷…'; }
    postJson('/api/learning/space/catalog/past-papers/' + encodeURIComponent(year) + '/start', {}).then(function (value) {
      var paper = value && value.paper;
      if (!paper || !paper.id) throw new Error('试卷创建失败');
      location.hash = 'space/exam408/paper/' + encodeURIComponent(paper.id) + (position ? '/q/' + position : '');
    }).catch(function (error) {
      if (button) { button.disabled = false; button.innerHTML = button.dataset.old || '开始整套真题考试'; }
      toast(error.message || '试卷创建失败');
    });
  }
  /* ------------------------------------------------------------ 3. 考点专项 */
  function openSpecialRoute(courseId, nodeId) {
    currentRetry = function () { openSpecialRoute(courseId, nodeId); };
    var subject = subjectByCourse(courseId);
    var cid = subject ? courseId : (state.special.courseId || SUBJECTS[0].id);
    var token = ++seq;
    setLoading('正在读取四科考点与题库…');
    var courseQuestionRequests = SUBJECTS.map(function (item) {
      return apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(item.id) + '/questions').catch(function () { return { questions: [] }; });
    });
    Promise.all([
      apiGet('/api/learning/space/catalog/courses'),
      apiGet('/api/learning/space/catalog/mastery'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [], count: 0 }; }),
      apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(cid) + '/graph'),
      apiGet('/api/learning/space/catalog/exam-frequency').catch(function () { return null; }),
      apiGet('/api/learning/space/catalog/favorites').catch(function () { return { favorites: [], available: false }; })
    ].concat(courseQuestionRequests)).then(function (values) {
      if (!guard(token)) return;
      var counts = {}, lists = {};
      SUBJECTS.forEach(function (item, index) {
        var payload = values[6 + index] || { questions: [] };
        lists[item.id] = payload.questions || [];
        counts[item.id] = lists[item.id].length;
      });
      state.special.courses = values[0];
      state.special.mastery = values[1];
      state.special.review = values[2];
      state.special.courseId = cid;
      state.special.graph = values[3];
      state.special.indexStats = values[4] || null;
      state.special.favorites = (values[5] && values[5].favorites) || [];
      state.special.favoriteAvailable = !!(values[5] && values[5].available);
      state.special.favoriting = false;
      state.special.questions = lists[cid] || [];
      state.special.courseCounts = counts;
      state.special.detail = null;
      state.special.detailId = '';
      state.special.detailLoading = '';
      state.special.detailError = '';
      var nodes = specialLeafNodes();
      var wanted = null;
      if (nodeId) for (var i = 0; i < nodes.length; i += 1) if (nodes[i].id === nodeId) { wanted = nodeId; break; }
      if (!wanted) {
        for (var j = 0; j < nodes.length; j += 1) {
          if (specialNodeQuestions(nodes[j].id).length) { wanted = nodes[j].id; break; }
        }
      }
      state.special.nodeId = wanted || '';
      state.special.questionIndex = 0;
      state.special.result = null;
      state.special.resultQuestionId = '';
      state.special.reviewItem = null;
      state.special.openChapters = {};
      renderSpecial();
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function specialChapters() {
    var nodes = (state.special.graph && state.special.graph.nodes) || [];
    return nodes.filter(function (node) { return number(node.level) === 0; }).sort(function (a, b) {
      return (number(a.sort) - number(b.sort)) || String(a.title).localeCompare(String(b.title), 'zh');
    });
  }
  function specialLeafNodes() {
    var nodes = (state.special.graph && state.special.graph.nodes) || [];
    return nodes.filter(function (node) { return number(node.level) >= 1; });
  }
  function specialNodeQuestions(nodeId) {
    if (!nodeId) return [];
    return state.special.questions.filter(function (question) { return question.nodeId === nodeId; });
  }
  function specialChildNodes(chapterId) {
    return specialLeafNodes().filter(function (node) { return node.parent_id === chapterId; });
  }
  function specialCurrentNode() {
    var nodes = specialLeafNodes();
    for (var i = 0; i < nodes.length; i += 1) if (nodes[i].id === state.special.nodeId) return nodes[i];
    return null;
  }
  function specialFilteredQuestions() {
    var list = specialNodeQuestions(state.special.nodeId);
    var filter = state.special.typeFilter;
    if (filter) list = list.filter(function (question) { return question.type === filter; });
    return list;
  }
  function specialCurrentQuestion() {
    var list = specialFilteredQuestions();
    if (!list.length) return null;
    var index = Math.max(0, Math.min(state.special.questionIndex, list.length - 1));
    return list[index];
  }
  function specialMasteryNode(nodeId) {
    var courses = (state.special.mastery && state.special.mastery.courses) || [];
    for (var i = 0; i < courses.length; i += 1) {
      if (courses[i].courseId !== state.special.courseId) continue;
      var nodes = courses[i].nodes || [];
      for (var j = 0; j < nodes.length; j += 1) if (nodes[j].nodeId === nodeId) return nodes[j];
    }
    return null;
  }
  function specialReviewForCourse() {
    var list = (state.special.review && state.special.review.questions) || [];
    return list.filter(function (item) { return item.courseId === state.special.courseId; });
  }
  function specialSubjectFrequency() {
    var subjects = (state.special.indexStats && state.special.indexStats.subjects) || [];
    for (var i = 0; i < subjects.length; i += 1) {
      if (subjects[i].courseId === state.special.courseId) return subjects[i];
    }
    return null;
  }
  function specialNodeFrequency(nodeId) {
    if (!nodeId || !state.special.indexStats) return null;
    if (!specialSubjectFrequency()) return null;
    var record = (state.special.indexStats.nodes || {})[nodeId];
    if (record) return { mapped: true, count: number(record.count), years: record.years || [], topics: record.topics || [] };
    return { mapped: false };
  }
  function specialFavoritesForCourse() {
    return (state.special.favorites || []).filter(function (item) { return item.courseId === state.special.courseId; });
  }
  function isSpecialFavorite(nodeId) {
    return (state.special.favorites || []).some(function (item) { return item.nodeId === nodeId; });
  }
  function toggleSpecialFavorite(nodeId) {
    if (!nodeId || state.special.favoriting) return;
    if (!state.special.favoriteAvailable) { toast('收藏功能暂不可用，请刷新后重试。'); return; }
    var want = !isSpecialFavorite(nodeId);
    state.special.favoriting = true;
    postJson('/api/learning/space/catalog/favorites', { nodeId: nodeId, favorite: want }).then(function (value) {
      state.special.favoriting = false;
      var list = (state.special.favorites || []).filter(function (item) { return item.nodeId !== nodeId; });
      if (value.favorited) {
        var node = specialCurrentNode();
        list.unshift({ nodeId: nodeId, courseId: state.special.courseId, courseName: subjectNameOfCourse(state.special.courseId),
                       title: node ? node.title : nodeId, level: node ? node.level : 1, favoritedAt: new Date().toISOString() });
      }
      state.special.favorites = list;
      renderSpecial();
      toast(value.favorited ? '已收藏该考点（仅本人可见）' : '已取消收藏');
    }).catch(function (error) {
      state.special.favoriting = false;
      toast('收藏未保存：' + (error.message || '未知错误'));
    });
  }
  function resetSpecialDetail() {
    state.special.detail = null;
    state.special.detailId = '';
    state.special.detailLoading = '';
    state.special.detailError = '';
  }
  function ensureSpecialDetail() {
    var current = specialCurrentQuestion();
    if (!current) return;
    if (state.special.detail && state.special.detail.id === current.id) return;
    if (state.special.detailLoading === current.id) return;
    state.special.detailLoading = current.id;
    var requested = current.id, courseId = state.special.courseId, nodeId = state.special.nodeId;
    apiGet('/api/learning/space/catalog/questions/' + encodeURIComponent(requested)).then(function (value) {
      if (!mounted) return;
      if (state.special.courseId !== courseId || state.special.nodeId !== nodeId) return;
      state.special.detail = value.question || null;
      state.special.detailId = requested;
      state.special.detailLoading = '';
      state.special.detailError = '';
      renderSpecial();
    }).catch(function (error) {
      if (!mounted) return;
      state.special.detailLoading = '';
      state.special.detailError = error.message || '题目详情读取失败';
      renderSpecial();
    });
  }
  function setSpecialNode(nodeId) {
    state.special.nodeId = nodeId;
    state.special.questionIndex = 0;
    state.special.result = null;
    state.special.resultQuestionId = '';
    state.special.reviewItem = null;
    resetSpecialDetail();
    replaceHash('space/exam408/special/' + encodeURIComponent(state.special.courseId) + '/' + encodeURIComponent(nodeId));
    renderSpecial();
  }
  function renderSpecial() {
    var courseId = state.special.courseId;
    var subject = subjectByCourse(courseId) || SUBJECTS[0];
    var chapters = specialChapters();
    var leafNodes = specialLeafNodes();
    var selectedNode = specialCurrentNode();
    var questionList = specialFilteredQuestions();
    var current = specialCurrentQuestion();
    var totalQuestions = leafNodes.reduce(function (sum, node) { return sum + specialNodeQuestions(node.id).length; }, 0);

    var subjectTabs = SUBJECTS.map(function (item) {
      var questionsCount = item.id === courseId ? totalQuestions : number((state.special.courseCounts || {})[item.id]);
      return '<button type="button" class="e4-subject' + (item.id === courseId ? ' is-active' : '') + '" data-e4-subject="' + item.id + '" aria-pressed="' + (item.id === courseId) + '">' +
        '<span class="e4-subject-abbr">' + item.abbr + '</span><span class="e4-subject-name">' + escapeHtml(item.name) + '</span><small>' + questionsCount + ' 题</small></button>';
    }).join('');

    var treeHtml = chapters.map(function (chapter) {
      var children = specialChildNodes(chapter.id);
      var chapterQuestions = children.reduce(function (sum, node) { return sum + specialNodeQuestions(node.id).length; }, 0);
      var openKey = chapter.id;
      var open = state.special.openChapters[openKey];
      if (open === undefined) open = children.some(function (node) { return node.id === state.special.nodeId; });
      var childHtml = children.map(function (node) {
        var count = specialNodeQuestions(node.id).length;
        var mastery = specialMasteryNode(node.id);
        var masteryText = mastery && mastery.attempted ? '已答 ' + number(mastery.attempted) + '/' + number(mastery.questionCount) : (count ? count + ' 题' : '暂无题');
        return '<button type="button" class="e4-tree-node' + (node.id === state.special.nodeId ? ' is-active' : '') + '" data-e4-node="' + escapeHtml(node.id) + '" aria-pressed="' + (node.id === state.special.nodeId) + '">' +
          '<span class="e4-tree-node-title">' + escapeHtml(node.title) + '</span>' +
          '<small class="' + (count ? '' : 'is-muted') + '">' + escapeHtml(masteryText) + '</small></button>';
      }).join('');
      return '<div class="e4-tree-group"><button type="button" class="e4-tree-chapter" data-e4-chapter="' + escapeHtml(chapter.id) + '" aria-expanded="' + (open ? 'true' : 'false') + '">' +
        '<span class="material-symbols-outlined e4-tree-caret" aria-hidden="true">' + (open ? 'expand_more' : 'chevron_right') + '</span>' +
        '<span class="e4-tree-chapter-title">' + escapeHtml(chapter.title) + '</span>' +
        '<small>' + children.length + ' 考点 · ' + chapterQuestions + ' 题</small></button>' +
        '<div class="e4-tree-children"' + (open ? '' : ' hidden') + '>' + (childHtml || '<p class="e4-meta e4-tree-empty">本章暂无考点题目</p>') + '</div></div>';
    }).join('');

    var typeCounts = { '': specialNodeQuestions(state.special.nodeId).length };
    specialNodeQuestions(state.special.nodeId).forEach(function (question) {
      typeCounts[question.type] = (typeCounts[question.type] || 0) + 1;
    });
    var typeChips = [['', '全部'], ['single', '单选'], ['multiple', '多选']].map(function (pair) {
      var count = typeCounts[pair[0]] || 0;
      return '<button type="button" class="e4-filter-chip' + (state.special.typeFilter === pair[0] ? ' is-active' : '') + '" data-e4-type-filter="' + pair[0] + '" aria-pressed="' + (state.special.typeFilter === pair[0]) + '">' +
        pair[1] + ' <small>' + count + '</small></button>';
    }).join('');

    var currentNodeMastery = selectedNode ? specialMasteryNode(selectedNode.id) : null;
    var masteryLine = currentNodeMastery
      ? '已作答 ' + number(currentNodeMastery.attempted) + ' / ' + number(currentNodeMastery.questionCount) + ' 题 · 掌握 ' + number(currentNodeMastery.mastered) + ' 题'
      : (selectedNode ? '该考点尚无作答记录（未学习）' : '');
    var chapterOfNode = null;
    if (selectedNode) {
      for (var i = 0; i < chapters.length; i += 1) {
        if (chapters[i].id === selectedNode.parent_id) { chapterOfNode = chapters[i]; break; }
      }
    }
    var courseGraphHref = '#space/learn/' + encodeURIComponent(courseId) + '/graph' + (selectedNode ? '/' + encodeURIComponent(selectedNode.id) : '');

    var nodeFrequency = selectedNode ? specialNodeFrequency(selectedNode.id) : null;
    var subjectFrequency = specialSubjectFrequency();
    var favoriteSelected = selectedNode ? isSpecialFavorite(selectedNode.id) : false;
    var courseFavorites = specialFavoritesForCourse();
    var frequencyHtml = '';
    if (state.special.indexStats && subjectFrequency) {
      var topTopics = subjectFrequency.topics.slice(0, 5).map(function (item) {
        return '<li><span>' + escapeHtml(item.topic) + '</span><small>' + number(item.count) + ' 次 · ' +
          (item.nodeId ? '已映射课程考点' : '未映射') + '</small></li>';
      }).join('');
      var currentNodeFrequency = nodeFrequency
        ? (nodeFrequency.mapped
          ? '<p class="e4-meta">当前考点在已核验索引出现 <strong>' + number(nodeFrequency.count) + '</strong> 次' +
            (nodeFrequency.years.length ? '（' + escapeHtml(nodeFrequency.years.join('、')) + '）' : '') + '。</p>'
          : '<p class="e4-meta">当前考点暂无已映射真题；不推断考频。</p>')
        : '';
      frequencyHtml = currentNodeFrequency +
        (topTopics ? '<ul class="e4-topic-freq">' + topTopics + '</ul>' : '') +
        '<p class="e4-meta">按知识节点聚合自 ' + number(state.special.indexStats.verifiedEntries) + ' 道已收录真题；真实考频，不以索引估算。</p>';
    } else if (state.special.indexStats) {
      frequencyHtml = '<p class="e4-meta">exam408 索引中没有可归属于本科目的已核验元数据，不显示考频。</p>';
    } else {
      frequencyHtml = '<p class="e4-meta">考频暂不可用；不显示推断数字，也不冒充官方大纲。</p>';
    }
    var favoritesHtml = !state.special.favoriteAvailable
      ? '<p class="e4-meta">收藏数据暂不可用；当前不显示收藏状态，也不伪造收藏。</p>'
      : (courseFavorites.length
        ? '<div class="e4-wrong-list">' + courseFavorites.slice(0, 6).map(function (item) {
          return '<button type="button" class="e4-wrong-item" data-e4-fav-node="' + escapeHtml(item.nodeId) + '">' +
            '<span class="e4-wrong-title">' + escapeHtml(item.title) + '</span><span class="e4-meta">已收藏 · 点击定位</span></button>';
        }).join('') + '</div>'
        : '<p class="e4-meta">还没有收藏本考点的知识点；在“当前考点”点击 ☆ 收藏，收藏仅本人可见。</p>');
    var reviewItems = specialReviewForCourse();
    var reviewHtml = reviewItems.length ? '<div class="e4-wrong-list">' + reviewItems.slice(0, 5).map(function (item) {
      return '<button type="button" class="e4-wrong-item" data-e4-review="' + escapeHtml(item.questionId) + '">' +
        '<span class="e4-wrong-title">' + escapeHtml(item.nodeTitle || item.topic || '错题') + '</span>' +
        '<span class="e4-meta">错 ' + number(item.wrongCount) + ' 次 · ' + escapeHtml(typeLabel(item.type)) + '</span></button>';
    }).join('') + '</div>' : '<p class="e4-meta">本科目暂无关联错题。完成练习后，答错的课程题会自动出现在这里。</p>';

    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'TOPIC DRILL · ' + escapeHtml(subject.name),
        title: '408 考点专项',
        back: { href: ROUTES.home, label: '备考中心' },
        sub: '四科 → 章节 → 考点逐层训练；题目来自审核通过的原创题，提交后显示判定、参考答案与解析。',
        actions: '<button type="button" class="e4-btn" data-e4-toggle-tree aria-pressed="' + (state.special.treeOpen ? 'false' : 'true') + '">' + (state.special.treeOpen ? '收起考点树' : '展开考点树') + '</button>' +
          linkButton(ROUTES.papers, '去模拟考试')
      }) +
      '<div class="e4-special' + (state.special.treeOpen ? '' : ' is-tree-collapsed') + '">' +
        '<aside class="e4-tree-panel" aria-label="四科考点树">' +
          '<div class="e4-subjects" role="group" aria-label="选择科目">' + subjectTabs + '</div>' +
          '<details class="e4-filters" data-e4-filters' + (state.special.filtersOpen ? ' open' : '') + '>' +
            '<summary>筛选 <small>题型 · 难度 · 来源 · 年份</small></summary>' +
            '<div class="e4-filter-body">' +
              '<div class="e4-filter-group"><span class="e4-filter-label">题型</span><div class="e4-filter-chips">' + typeChips + '</div></div>' +
              '<div class="e4-filter-group"><span class="e4-filter-label">难度</span><p class="e4-filter-empty">题目未标注难度字段，暂无可筛选的难度值（不伪造难度）。</p></div>' +
              '<div class="e4-filter-group"><span class="e4-filter-label">来源</span><p class="e4-filter-empty">暂未接入：真题题面/答案授权未核验，专项只训练已发布原创题。</p></div>' +
              '<div class="e4-filter-group"><span class="e4-filter-label">年份</span><p class="e4-filter-empty">暂未接入：真题仅索引且不可作答，无法作为专项来源。</p></div>' +
            '</div>' +
          '</details>' +
          '<div class="e4-tree" role="tree" aria-label="' + escapeHtml(subject.name) + '章节与考点">' + (treeHtml || '<p class="e4-meta">课程图谱暂不可用</p>') + '</div>' +
        '</aside>' +
        '<section class="e4-special-main" aria-label="专项答题区">' + specialMainHtml(current, questionList, selectedNode, chapterOfNode) + '</section>' +
        '<aside class="e4-special-side" aria-label="考点信息与错题">' +
          '<section class="e4-panel e4-side-panel"><div class="e4-panel-head"><h2>当前考点</h2></div>' +
            (selectedNode ? '<h3 class="e4-side-title">' + escapeHtml(selectedNode.title) + '</h3>' +
              '<p class="e4-meta">' + escapeHtml(chapterOfNode ? chapterOfNode.title : '') + ' · ' + escapeHtml(subject.name) + ' · ' + number(specialNodeQuestions(selectedNode.id).length) + ' 道课程题</p>' +
              '<p class="e4-meta">' + escapeHtml(masteryLine) + '</p>' +
              '<div class="e4-inline-actions">' +
              '<button type="button" class="e4-btn e4-btn-small' + (favoriteSelected ? ' is-fav' : '') + '" data-e4-favorite="' + escapeHtml(selectedNode.id) + '" aria-pressed="' + favoriteSelected + '"' + (state.special.favoriteAvailable ? '' : ' disabled') + '>' + (favoriteSelected ? '★ 已收藏' : '☆ 收藏考点') + '</button>' +
              '<a class="e4-btn" href="' + courseGraphHref + '">打开知识图谱</a>' +
              '<a class="e4-btn" href="#space/learn/' + encodeURIComponent(courseId) + '">课程主页</a></div>'
              : '<p class="e4-meta">从左侧选择考点开始训练。</p>') +
          '</section>' +
          '<section class="e4-panel e4-side-panel"><div class="e4-panel-head"><h2>考频与范围</h2>' +
            (state.special.indexStats ? chip('真题 ' + number(state.special.indexStats.verifiedEntries) + ' 道', 'green') : chip('暂未接入', 'muted')) + '</div>' +
            frequencyHtml +
          '</section>' +
          '<section class="e4-panel e4-side-panel"><div class="e4-panel-head"><h2>错题</h2><span class="e4-meta">' + reviewItems.length + ' 条</span></div>' + reviewHtml + '</section>' +
          '<section class="e4-panel e4-side-panel"><div class="e4-panel-head"><h2>收藏</h2>' +
            (state.special.favoriteAvailable ? '<span class="e4-meta">' + courseFavorites.length + ' 条</span>' : chip('需迁移', 'muted')) + '</div>' +
            favoritesHtml + '</section>' +
        '</aside>' +
      '</div></div>';
    bindSpecial();
  }
  function specialMainHtml(current, questionList, selectedNode, chapterOfNode) {
    if (state.special.reviewItem) return specialReviewCardHtml(state.special.reviewItem);
    if (!selectedNode) {
      return '<div class="e4-panel">' + emptyState('account_tree', '选择一个考点', '左侧按「科目 → 章节 → 考点」选择，或在筛选里缩小题型。', '') + '</div>';
    }
    if (!questionList.length) {
      return '<div class="e4-panel">' + emptyState('quiz', '该考点暂无匹配题目', '当前筛选条件下没有可作答的已发布题目。可切换题型筛选，或选择其它考点。', '') + '</div>';
    }
    if (!current) return '<div class="e4-panel">' + emptyState('quiz', '暂无题目', '', '') + '</div>';
    var index = Math.max(0, Math.min(state.special.questionIndex, questionList.length - 1));
    var navHtml = '<div class="e4-qnav" role="group" aria-label="题号导航">' + questionList.map(function (item, qi) { return '<button type="button" class="e4-qnav-btn' + (qi === index ? ' is-active' : '') + '" data-e4-special-jump="' + qi + '" aria-label="第 ' + (qi + 1) + ' 题">' + (qi + 1) + '</button>'; }).join('') + '</div>';
    var detail = state.special.detail && state.special.detail.id === current.id ? state.special.detail : null;
    var result = state.special.resultQuestionId === current.id ? state.special.result : null;
    var options = result && Array.isArray(result.correctAnswer) ? result.correctAnswer : (result && typeof result.correctAnswer === 'number' ? [result.correctAnswer] : []);
    var userAnswer = result && result.userAnswer != null ? result.userAnswer : null;
    var optionHtml = '';
    if (!detail) {
      optionHtml = '<div class="e4-detail-loading" role="status"><span class="e4-spinner" aria-hidden="true"></span><span>' +
        (state.special.detailError ? '选项读取失败：' + escapeHtml(state.special.detailError) : '正在读取选项与解析…') + '</span></div>';
    } else if (current.type === 'single' || current.type === 'multiple') {
      var optionList = detail.options || [];
      optionHtml = '<div class="e4-options" role="group" aria-label="选项">' + optionList.map(function (text, optionIndex) {
        var inputType = current.type === 'multiple' ? 'checkbox' : 'radio';
        var isCorrect = result && options.indexOf(optionIndex) !== -1;
        var isWrongPick = result && userAnswer != null && (Array.isArray(userAnswer) ? userAnswer.indexOf(optionIndex) !== -1 : Number(userAnswer) === optionIndex) && !isCorrect;
        return '<label class="e4-option' + (isCorrect ? ' is-correct' : '') + (isWrongPick ? ' is-wrong' : '') + '">' +
          '<input type="' + inputType + '" name="e4-special-answer" value="' + optionIndex + '" data-e4-option="' + optionIndex + '"' + (result ? ' disabled' : '') + '>' +
          '<span class="e4-option-key">' + String.fromCharCode(65 + optionIndex) + '</span>' +
          '<span class="e4-option-text">' + inlineText(text) + '</span></label>';
      }).join('') + '</div>';
    } else if (current.type === 'boolean') {
      optionHtml = '<div class="e4-options" role="group" aria-label="判断">' +
        '<label class="e4-option"><input type="radio" name="e4-special-answer" value="true" data-e4-option="true"' + (result ? ' disabled' : '') + '><span class="e4-option-key">T</span><span class="e4-option-text">正确</span></label>' +
        '<label class="e4-option"><input type="radio" name="e4-special-answer" value="false" data-e4-option="false"' + (result ? ' disabled' : '') + '><span class="e4-option-key">F</span><span class="e4-option-text">错误</span></label></div>';
    } else {
      optionHtml = '<div class="e4-banner e4-banner-warn" role="note"><div><strong>该题型暂不支持在专项中作答</strong><p>当前专项支持单选、多选与判断题；其它题型请到课程练习或模拟考试完成。</p></div></div>';
    }
    var feedback = '';
    if (result) {
      if (result.status === 'graded') {
        feedback = '<div class="e4-feedback ' + (result.correct ? 'is-good' : 'is-bad') + '" role="status">' +
          '<strong>' + (result.correct ? '回答正确' : '回答错误') + '</strong>' +
          '<p>你的答案：' + escapeHtml(formatAnswerValue(userAnswer, detail)) + ' · 参考答案：' + escapeHtml(formatAnswerValue(result.correctAnswer, detail)) + '</p>' +
          (result.explanation ? proseHtml(result.explanation) : '') + '</div>';
      } else {
        feedback = '<div class="e4-feedback" role="status"><strong>已保存，待复核</strong><p>' + escapeHtml(result.feedback || '该题未自动判定，不记零分。') + '</p>' +
          (result.explanation ? proseHtml(result.explanation) : '') + '</div>';
      }
    }
    var actions = result
      ? '<button type="button" class="e4-btn" data-e4-special-next>下一题</button><button type="button" class="e4-btn" data-e4-special-retry>重做本题</button>'
      : '<button type="button" class="e4-btn e4-btn-primary" data-e4-special-submit' + (detail ? '' : ' disabled') + '>提交答案</button><button type="button" class="e4-btn" data-e4-special-next>下一题</button>';
    return '<article class="e4-panel e4-question">' +
      navHtml +
      '<div class="e4-q-meta"><span class="e4-chip">' + escapeHtml(typeLabel(current.type)) + '</span>' +
        '<span class="e4-meta">第 ' + (index + 1) + ' / ' + questionList.length + ' 题 · ' + escapeHtml(chapterOfNode ? chapterOfNode.title : '') + ' · ' + escapeHtml(selectedNode.title) + '</span></div>' +
      '<div class="e4-question-prompt">' + proseHtml((detail && detail.prompt) || current.prompt) + '</div>' +
      (current.type === 'multiple' ? '<p class="e4-hint">多选题：请选择所有正确选项（至少 2 项）。</p>' : '') +
      optionHtml + feedback +
      '<div class="e4-question-actions">' + actions + '<button type="button" class="e4-btn" data-e4-special-feedback>反馈本题</button></div>' +
      '<p class="e4-footnote">提交后显示判定与参考答案；本页作答会计入 408 专项的真实作答记录（与课程练习分开统计）。</p>' +
      '</article>';
  }
  function formatAnswerValue(value, question) {
    if (value == null || value === '') return '未作答';
    var options = (question && question.options) || [];
    function one(item) {
      if (typeof item === 'number' && options[item] != null) return String.fromCharCode(65 + item) + '. ' + options[item];
      if (typeof item === 'boolean') return item ? '正确' : '错误';
      return String(item);
    }
    if (Array.isArray(value)) return value.map(one).join('；');
    if (value && typeof value === 'object') return Object.keys(value).map(function (key) { return key + '：' + value[key]; }).join('；');
    return one(value);
  }
  function specialReviewCardHtml(item) {
    var options = item.options || [];
    var answerIndexes = Array.isArray(item.answer) ? item.answer : (typeof item.answer === 'number' ? [item.answer] : []);
    var optionHtml = options.length ? '<div class="e4-options">' + options.map(function (text, index) {
      var isCorrect = answerIndexes.indexOf(index) !== -1;
      return '<div class="e4-option' + (isCorrect ? ' is-correct' : '') + '"><span class="e4-option-key">' + String.fromCharCode(65 + index) + '</span>' +
        '<span class="e4-option-text">' + inlineText(text) + '</span>' + (isCorrect ? '<span class="e4-chip e4-chip-ok">正确选项</span>' : '') + '</div>';
    }).join('') + '</div>' : '';
    return '<article class="e4-panel e4-question">' +
      '<div class="e4-q-meta"><span class="e4-chip">错题回顾</span><span class="e4-meta">' + escapeHtml(item.courseId ? subjectNameOfCourse(item.courseId) : '408 题池') + ' · ' + escapeHtml(typeLabel(item.type)) + ' · 错 ' + number(item.wrongCount) + ' 次</span></div>' +
      '<div class="e4-question-prompt">' + proseHtml(item.prompt) + '</div>' + optionHtml +
      (item.explanation ? '<div class="e4-feedback"><strong>解析</strong>' + proseHtml(item.explanation) + '</div>' : '') +
      (item.nodeTitle ? '<p class="e4-meta">关联考点：' + escapeHtml(item.nodeTitle) + '</p>' : '') +
      '<p class="e4-footnote">408 题池题目不开放单独重做（避免与运行中考试答案旁路冲突）；可在模拟考试整卷中作答。课程题错题可点左侧考点重做。</p>' +
      '<div class="e4-question-actions"><button type="button" class="e4-btn" data-e4-special-back>返回考点</button>' +
      (item.nodeId && item.courseId ? '<a class="e4-btn" href="#space/exam408/special/' + encodeURIComponent(item.courseId) + '/' + encodeURIComponent(item.nodeId) + '">去对应考点重做</a>' : '') +
      '</div></article>';
  }
  function saveSpecialFeedback(question) {
    if (!question) return;
    var note = window.prompt('请描述本题的问题（题干、选项、答案或解析）：', '');
    if (note == null) return;
    note = String(note).trim();
    if (!note) return;
    var key = 'xueya-special-feedback-v1';
    var rows = [];
    try { rows = JSON.parse(localStorage.getItem(key) || '[]'); } catch (e) { rows = []; }
    rows.push({ questionId: question.id, version: question.current_version || question.version || 1, note: note.slice(0, 1000), at: new Date().toISOString() });
    rows = rows.slice(-100);
    try { localStorage.setItem(key, JSON.stringify(rows)); } catch (e) {}
    if (window.toast) window.toast('反馈已保存到本机，感谢指出问题');
  }
  function bindSpecial() {
    if (!target) return;
    target.querySelectorAll('[data-e4-subject]').forEach(function (button) {
      button.onclick = function () { openSpecialRoute(button.dataset.e4Subject, ''); };
    });
    target.querySelectorAll('[data-e4-chapter]').forEach(function (button) {
      button.onclick = function () {
        var id = button.dataset.e4Chapter;
        state.special.openChapters[id] = button.getAttribute('aria-expanded') !== 'true';
        renderSpecial();
      };
    });
    target.querySelectorAll('[data-e4-node]').forEach(function (button) {
      button.onclick = function () { setSpecialNode(button.dataset.e4Node); };
    });
    var favoriteButton = target.querySelector('[data-e4-favorite]');
    if (favoriteButton) favoriteButton.onclick = function () { toggleSpecialFavorite(favoriteButton.getAttribute('data-e4-favorite')); };
    target.querySelectorAll('[data-e4-fav-node]').forEach(function (button) {
      button.onclick = function () { setSpecialNode(button.getAttribute('data-e4-fav-node')); };
    });
    target.querySelectorAll('[data-e4-type-filter]').forEach(function (button) {
      button.onclick = function () {
        state.special.typeFilter = button.dataset.e4TypeFilter || '';
        state.special.questionIndex = 0;
        state.special.result = null;
        state.special.resultQuestionId = '';
        resetSpecialDetail();
        renderSpecial();
      };
    });
    var filters = target.querySelector('[data-e4-filters]');
    if (filters) filters.addEventListener('toggle', function () { state.special.filtersOpen = filters.open; });
    var toggleTree = target.querySelector('[data-e4-toggle-tree]');
    if (toggleTree) toggleTree.onclick = function () { state.special.treeOpen = !state.special.treeOpen; renderSpecial(); };
    var submit = target.querySelector('[data-e4-special-submit]');
    if (submit) submit.onclick = submitSpecialAnswer;
    target.querySelectorAll('[data-e4-special-jump]').forEach(function (button) {
      button.onclick = function () { state.special.questionIndex = Number(button.dataset.e4SpecialJump) || 0; state.special.resultQuestionId = ''; state.special.result = null; renderSpecial(); };
    });
    var feedbackButton = target.querySelector('[data-e4-special-feedback]');
    if (feedbackButton) feedbackButton.onclick = function () { saveSpecialFeedback(specialCurrentQuestion()); };
    var next = target.querySelector('[data-e4-special-next]');
    if (next) next.onclick = function () {
      var list = specialFilteredQuestions();
      if (!list.length) return;
      state.special.questionIndex = (state.special.questionIndex + 1) % list.length;
      state.special.result = null;
      state.special.resultQuestionId = '';
      resetSpecialDetail();
      renderSpecial();
    };
    var retry = target.querySelector('[data-e4-special-retry]');
    if (retry) retry.onclick = function () { state.special.result = null; state.special.resultQuestionId = ''; renderSpecial(); };
    ensureSpecialDetail();
    var back = target.querySelector('[data-e4-special-back]');
    if (back) back.onclick = function () { state.special.reviewItem = null; renderSpecial(); };
    target.querySelectorAll('[data-e4-review]').forEach(function (button) {
      button.onclick = function () {
        var id = button.dataset.e4Review;
        var list = (state.special.review && state.special.review.questions) || [];
        for (var i = 0; i < list.length; i += 1) {
          if (list[i].questionId === id) {
            if (list[i].nodeId && list[i].courseId) { setSpecialNode(list[i].nodeId); return; }
            state.special.reviewItem = list[i];
            state.special.result = null;
            renderSpecial();
            var panel = target && target.querySelector('.e4-special-main');
            if (panel && panel.scrollIntoView) panel.scrollIntoView({ block: 'start', behavior: 'smooth' });
            return;
          }
        }
      };
    });
  }
  function submitSpecialAnswer() {
    var question = specialCurrentQuestion();
    if (!question) return;
    var detail = state.special.detail && state.special.detail.id === question.id ? state.special.detail : null;
    if (!detail) { toast('题目仍在读取，请稍候'); return; }
    var answer;
    if (question.type === 'single') {
      var checked = target.querySelector('input[name="e4-special-answer"]:checked');
      if (!checked) { toast('请先选择一个选项'); return; }
      answer = Number(checked.value);
    } else if (question.type === 'multiple') {
      var picks = Array.prototype.slice.call(target.querySelectorAll('input[name="e4-special-answer"]:checked')).map(function (input) { return Number(input.value); });
      if (picks.length < 2) { toast('多选题请至少选择 2 个选项'); return; }
      answer = picks;
    } else if (question.type === 'boolean') {
      var bool = target.querySelector('input[name="e4-special-answer"]:checked');
      if (!bool) { toast('请选择正确或错误'); return; }
      answer = bool.value === 'true';
    } else {
      toast('该题型暂不支持在专项中作答');
      return;
    }
    var button = target.querySelector('[data-e4-special-submit]');
    if (button) { button.disabled = true; button.textContent = '提交中…'; }
    postJson('/api/learning/space/catalog/attempts', {
      questionId: detail.id,
      questionVersion: detail.version,
      scene: 'course',
      answer: answer,
      operationId: 'e4sp-' + uuid()
    }).then(function (value) {
      var attempt = value.attempt || {};
      var evidence = attempt.evidence || {};
      state.special.result = evidence.result || { status: 'pending-review' };
      state.special.resultQuestionId = question.id;
      renderSpecial();
    }).catch(function (error) {
      if (button) { button.disabled = false; button.textContent = '提交答案'; }
      toast('提交失败：' + error.message);
    });
  }

  /* ------------------------------------------------------------ 4. 模拟考试 */
  function openPapersRoute() {
    currentRetry = openPapersRoute;
    stopAiPolling();
    var token = ++seq;
    setLoading('正在读取模拟试卷…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exams'),
      apiGet('/api/learning/space/catalog/exams/ai/templates').catch(function () { return { templates: [] }; }),
      apiGet('/api/learning/space/catalog/exams/ai/requests').then(function (value) {
        return { requests: (value && value.requests) || [] };
      }).catch(function (error) {
        return { requests: [], error: error };
      })
    ]).then(function (values) {
      if (!guard(token)) return;
      var ai = state.papers.ai;
      ai.requests = [];
      ai.unavailable = false; ai.error = ''; ai.createError = ''; ai.actionError = '';
      ai.operationId = ''; ai.creating = false; ai.selectedId = '';
      ai.detail = null; ai.detailError = ''; ai.canceling = '';
      state.papers.exams = values[0].exams || [];
      state.papers.templates = values[1].templates || [];
      if (!state.papers.tab) state.papers.tab = 'featured';
      state.papers.error = '';
      if (values[2].error) {
        ai.unavailable = true;
        ai.error = aiRequestError(values[2].error);
      } else {
        ai.requests = values[2].requests || [];
      }
      var active = firstActiveAiRequest();
      if (active) ai.selectedId = active.requestId;
      renderPapers();
      if (active) loadAiDetail(active.requestId);
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function templateMeta(template) {
    var source = template.source || {};
    return { title: source.title || ('408 AI 原创模拟卷 ' + (template.id || '').slice(-2)), questions: number(source.questionCount) || 47, score: number(template.total_score) || 150, minutes: number(template.duration_minutes) || 180, source: source };
  }
  function featuredCard(template, index) {
    var meta = templateMeta(template);
    return '<article class="e4-featured-card"><div class="e4-featured-cover" aria-hidden="true"><span class="material-symbols-outlined">auto_awesome</span><b>' + String(index + 1).padStart(2, '0') + '</b></div><div class="e4-featured-main"><div class="e4-featured-title"><h3>' + escapeHtml(meta.title) + '</h3>' + chip('已审核', 'ok') + '</div><p class="e4-meta">' + meta.questions + ' 题 · ' + meta.score + ' 分 · ' + meta.minutes + ' 分钟 · 原创 AI 卷</p><p class="e4-meta">开始考试后生成属于当前账号的独立快照；开考前后已作答记录互不影响。</p></div><button type="button" class="e4-btn e4-btn-primary" data-e4-start-template="' + escapeHtml(template.id) + '">开始考试</button></article>';
  }
  function renderPapers() {
    if (!target) return;
    var exams = state.papers.exams || [], templates = state.papers.templates || [];
    var standards = exams.filter(function (exam) { return exam.mode !== 'ai_original'; });
    var aiCopies = exams.filter(function (exam) { return exam.mode === 'ai_original'; });
    var mine = exams.slice().sort(function (a, b) { return String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || '')); });
    var ai = state.papers.ai || {};
    var tab = state.papers.tab || 'featured';
    function paperRow(exam, tag) {
      var action = '进入考试', href = '#space/exam408/paper/' + encodeURIComponent(exam.id);
      if (exam.status === 'submitted') { action = '查看报告'; href = '#space/exam408/report/' + encodeURIComponent(exam.id); }
      else if (exam.status === 'running') { action = '继续考试'; }
      else if (exam.status !== 'ready') { action = '不可进入'; href = ''; }
      var score = exam.status === 'submitted' && exam.score != null ? '得分 ' + number(exam.score) + ' / ' + number(exam.total_score) : '';
      var actionHtml = href ? '<a class="e4-btn' + (exam.status === 'running' ? ' e4-btn-primary' : '') + '" href="' + href + '">' + action + '</a>' : chip(action, 'muted');
      return '<li class="e4-paper-row"><div class="e4-paper-main"><div class="e4-paper-title"><span>' + escapeHtml(tag || (exam.mode === 'ai_original' ? 'AI 原创卷' : '标准模拟卷')) + '</span>' + chip(paperStatusLabel(exam.status), paperStatusTone(exam.status)) + '</div><span class="e4-meta">' + escapeHtml(shortId(exam.id)) + ' · ' + number(exam.total_score) + ' 分 · ' + number(exam.duration_minutes) + ' 分钟' + (score ? ' · ' + escapeHtml(score) : '') + '</span><span class="e4-meta">' + escapeHtml(fmtDateTime(exam.submitted_at || exam.created_at)) + '</span></div>' + actionHtml + '</li>';
    }
    var gapsHtml = '';
    if (state.papers.gaps && state.papers.gaps.length) {
      gapsHtml = '<section class="e4-panel e4-gaps" role="alert"><div class="e4-panel-head"><h2>标准卷暂时无法生成</h2>' + chip('服务端真实缺口', 'warn') + '</div><ul class="e4-gap-list">' + state.papers.gaps.map(function (gap) { return '<li><b>第 ' + escapeHtml(gap.position) + ' 题</b> · ' + escapeHtml(gap.subject || '') + ' · ' + escapeHtml(typeLabel(gap.type)) + ' · ' + escapeHtml(gap.points) + ' 分 · 可选 ' + escapeHtml(gap.eligible == null ? 0 : gap.eligible) + ' 道</li>'; }).join('') + '</ul><p class="e4-footnote">题目池暂未满足标准蓝图；不会用旧卷或未审核题目补位。</p></section>';
    }
    var featured = templates.length ? templates.map(featuredCard).join('') : emptyState('auto_awesome', '暂无精选模拟卷', '可先使用上方标准随机组卷，或创建 AI 实时原创卷。', '');
    var mineHtml = mine.length ? '<ul class="e4-paper-list">' + mine.map(function (exam) { return paperRow(exam, exam.mode === 'ai_original' ? 'AI 原创卷' : '标准模拟卷'); }).join('') + '</ul>' : emptyState('edit_note', '还没有试卷', '生成标准卷或从精选卷开始考试后，记录会出现在这里。', '');
    var tabs = [['featured', '精选模拟卷'], ['mine', '我的试卷'], ['jobs', '生成任务']];
    target.innerHTML = '<div class="e4-root">' + pageHead({
      eyebrow: 'MOCK EXAM · 408',
      title: '模拟考试',
      back: { href: ROUTES.home, label: '备考中心' },
      sub: '47 题 · 150 分 · 180 分钟。可直接开始一套已审核的精选卷，或按标准结构随机组卷。',
      actions: linkButton(ROUTES.analysis, '学情分析')
    }) +
      '<div class="e4-exam-actions"><section class="e4-exam-action is-random"><span class="e4-exam-action-icon material-symbols-outlined">shuffle</span><div><h2>标准随机组卷</h2><p>从已审核题库按 47 题 / 150 分标准结构抽题，服务器计时与答案隔离。</p></div><button type="button" class="e4-btn e4-btn-primary" data-e4-create' + (state.papers.creating ? ' disabled' : '') + '>' + (state.papers.creating ? '正在组卷…' : '生成标准模拟卷') + '</button></section><section class="e4-exam-action is-ai"><span class="e4-exam-action-icon material-symbols-outlined">auto_awesome</span><div><h2>AI 实时原创命题</h2><p>后台后台生成并逐题审核，完成后即可开考；进度、失败原因与取消均来自真实服务端。</p></div><button type="button" class="e4-btn" data-e4-open-jobs>查看生成任务</button></section></div>' +
      (state.papers.error ? '<div class="e4-banner e4-banner-error" role="alert"><div><strong>组卷失败</strong><p>' + escapeHtml(state.papers.error) + '</p></div></div>' : '') + gapsHtml +
      '<div class="e4-papers-tabs" role="tablist" aria-label="模拟考试">' + tabs.map(function (item) { return '<button type="button" role="tab" aria-selected="' + (tab === item[0]) + '" class="e4-papers-tab' + (tab === item[0] ? ' is-active' : '') + '" data-e4-papers-tab="' + item[0] + '">' + item[1] + '</button>'; }).join('') + '</div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="featured"' + (tab === 'featured' ? '' : ' hidden') + '><div class="e4-featured-list">' + featured + '</div><p class="e4-footnote">五套精选卷来自已通过真实 API 生成与审核的资产；开考时复制为当前账号的独立快照，不共享作答和成绩。</p></div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="mine"' + (tab === 'mine' ? '' : ' hidden') + '>' + mineHtml + '</div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="jobs"' + (tab === 'jobs' ? '' : ' hidden') + '>' + aiSectionHtml() + '</div>' +
      '</div>';
    var create = target.querySelector('[data-e4-create]'); if (create) create.onclick = createStandardExam;
    var openJobs = target.querySelector('[data-e4-open-jobs]'); if (openJobs) openJobs.onclick = function () { state.papers.tab = 'jobs'; renderPapers(); };
    target.querySelectorAll('[data-e4-papers-tab]').forEach(function (button) { button.onclick = function () { state.papers.tab = button.dataset.e4PapersTab; renderPapers(); }; });
    target.querySelectorAll('[data-e4-start-template]').forEach(function (button) { button.onclick = function () { startFeaturedTemplate(button, button.dataset.e4StartTemplate); }; });
    bindAiEvents();
  }
  function startFeaturedTemplate(button, templateId) {
    if (!button || button.disabled) return;
    button.disabled = true; var old = button.textContent; button.textContent = '正在创建考试…';
    rawJson('/api/learning/space/catalog/exams/ai', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ templateId: templateId }) }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || !data.ok || !data.paper) throw new Error((data && data.error) || ('创建失败（HTTP ' + result.status + '）'));
      return rawJson('/api/learning/space/catalog/exams/' + encodeURIComponent(data.paper.id) + '/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(function (started) {
        var startedData = started.data || {};
        if (!started.ok || !startedData.ok || !startedData.paper) throw new Error((startedData && startedData.error) || ('开始考试失败（HTTP ' + started.status + '）'));
        location.hash = 'space/exam408/paper/' + encodeURIComponent(startedData.paper.id);
      });
    }).catch(function (error) { button.disabled = false; button.textContent = old; state.papers.error = error.message || '开始考试失败'; renderPapers(); });
  }
  function createStandardExam() {
    if (state.papers.creating) return;
    state.papers.creating = true; state.papers.error = ''; state.papers.gaps = null;
    renderPapers();
    rawJson('/api/learning/space/catalog/exams', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ seed: 'e4-' + Date.now() })
    }).then(function (result) {
      state.papers.creating = false;
      var data = result.data || {};
      if (result.ok && data.ok && data.paper) {
        location.hash = 'space/exam408/paper/' + encodeURIComponent(data.paper.id);
        return;
      }
      if (result.status === 409 && Array.isArray(data.gaps)) {
        state.papers.gaps = data.gaps;
        renderPapers();
        if (target) {
          var gaps = target.querySelector('.e4-gaps');
          if (gaps && gaps.scrollIntoView) gaps.scrollIntoView({ block: 'start', behavior: 'smooth' });
        }
        return;
      }
      state.papers.error = (data && data.error) || ('组卷失败（HTTP ' + result.status + '）');
      renderPapers();
    }).catch(function (error) {
      state.papers.creating = false;
      state.papers.error = error.message || '组卷请求失败';
      renderPapers();
    });
  }
  /* ------------------------------------------------ 4b. 实时 AI 原创卷（R5） */
  var AI_STATUS = {
    queued: { label: '排队中', tone: 'muted' },
    running: { label: '生成中', tone: 'info' },
    cancelling: { label: '取消中', tone: 'warn' },
    succeeded: { label: '已生成', tone: 'ok' },
    failed: { label: '生成失败', tone: 'red' },
    cancelled: { label: '已取消', tone: 'muted' }
  };
  function aiStatusMeta(status) {
    return AI_STATUS[status] || { label: status ? String(status) : '未知状态', tone: 'muted' };
  }
  function isAiActive(request) {
    return !!request && ['queued', 'running', 'cancelling'].indexOf(request.status) >= 0;
  }
  function aiState() { return state.papers.ai; }
  function aiRetries(request) {
    var progress = (request && request.progress) || {};
    return Math.max(0, number(progress.evaluations) - number(progress.audited));
  }
  function aiSlotCounts(request) {
    var counts = { pending: 0, approved: 0, retryPending: 0, exhausted: 0 };
    ((request && request.slots) || []).forEach(function (slot) {
      if (slot.status === 'approved') counts.approved += 1;
      else if (slot.status === 'rejected-retry-pending') counts.retryPending += 1;
      else if (slot.status === 'exhausted') counts.exhausted += 1;
      else counts.pending += 1;
    });
    return counts;
  }
  function findAiRequest(requestId) {
    var list = aiState().requests || [];
    for (var i = 0; i < list.length; i += 1) if (list[i].requestId === requestId) return list[i];
    return null;
  }
  function upsertAiRequest(request) {
    if (!request || !request.requestId) return;
    var list = aiState().requests || [];
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].requestId === request.requestId) { list[i] = request; return; }
    }
    list.unshift(request);
  }
  function firstActiveAiRequest() {
    var list = aiState().requests || [];
    for (var i = 0; i < list.length; i += 1) if (isAiActive(list[i])) return list[i];
    return null;
  }
  function aiSelected() {
    var ai = aiState();
    if (ai.detail && ai.detail.requestId === ai.selectedId) return ai.detail;
    return findAiRequest(ai.selectedId);
  }
  function aiRequestError(error) {
    var code = error && error.code;
    if (code === 'AI_EXAM_REQUEST_NOT_FOUND') return '请求不存在或已过期：服务端没有当前账号名下的这条记录。';
    if (code === 'AUTH_REQUIRED' || code === 'LOGIN_REQUIRED'
      || /AUTH_REQUIRED|LOGIN_REQUIRED|登录状态/.test(String((error && error.message) || ''))) {
      return '登录状态已失效，请刷新页面重新登录。';
    }
    if (code === 'AI_EXAM_INVALID_OPERATION_ID') return '本次操作编号无效，请重新创建。';
    if (code === 'INVALID_REQUEST') return '请求参数不合法：服务端拒绝了本次请求。';
    if (code === 'AI_EXAM_JOB_UNAVAILABLE' || code === 'PLATFORM_DISABLED') return '服务端任务队列未启用，暂时无法创建实时命题任务。';
    return friendlyError((error && error.message) || '请求失败');
  }
  function aiPaperLink(request) {
    if (!request || !request.paperId) return null;
    var paper = null, exams = state.papers.exams || [];
    for (var i = 0; i < exams.length; i += 1) if (exams[i].id === request.paperId) { paper = exams[i]; break; }
    var base = '#space/exam408/paper/' + encodeURIComponent(request.paperId);
    if (paper && paper.status === 'submitted') {
      return { href: '#space/exam408/report/' + encodeURIComponent(request.paperId), label: '查看考试报告', note: '该试卷已交卷，报告为真实判分结果。' };
    }
    if (paper && paper.status === 'running') return { href: base, label: '继续考试', note: '该试卷已开考，服务器仍在计时。' };
    if (paper && paper.status !== 'ready') {
      return { href: base, label: '打开试卷', note: '试卷当前状态：' + paperStatusLabel(paper.status) };
    }
    return { href: base, label: '进入考试', note: paper ? '个人实时原创卷已就绪。' : '试卷由本请求实时生成。' };
  }
  function aiListRow(request) {
    var ai = aiState(), meta = aiStatusMeta(request.status), progress = request.progress || {};
    var slots = aiSlotCounts(request), retries = aiRetries(request);
    var selected = request.requestId === ai.selectedId;
    var stage = request.stageLabel || request.stage || '';
    var failure = '';
    if (request.status === 'failed' && request.error) {
      failure = '<span class="e4-ai-row-error">失败原因：' + escapeHtml(String(request.error.reason || request.error.code || '服务端未返回原因')) + '</span>';
    }
    var actions = '';
    if (isAiActive(request)) {
      var canceling = ai.canceling === request.requestId || request.status === 'cancelling';
      actions = '<button type="button" class="e4-btn e4-btn-small" data-e4-ai-cancel="' + escapeHtml(request.requestId) + '"' + (ai.canceling === request.requestId ? ' disabled' : '') + '>' + (canceling ? '正在取消…' : '取消请求') + '</button>';
    } else if (request.status === 'succeeded') {
      var link = aiPaperLink(request);
      if (link) actions = '<a class="e4-btn e4-btn-small e4-btn-primary" href="' + link.href + '">' + escapeHtml(link.label) + '</a>';
    }
    return '<li class="e4-ai-row' + (selected ? ' is-selected' : '') + '">' +
      '<button type="button" class="e4-ai-row-main" data-e4-ai-select="' + escapeHtml(request.requestId) + '" aria-pressed="' + (selected ? 'true' : 'false') + '">' +
        '<span class="e4-ai-row-top">' + chip(meta.label, meta.tone) +
          (stage ? '<span class="e4-ai-row-stage">' + escapeHtml(stage) + '</span>' : '') +
          '<span class="e4-meta">完成 ' + number(progress.approved) + ' / ' + number(progress.total) + '</span>' +
          '<span class="e4-meta">重试 ' + retries + ' 次</span>' +
          (slots.retryPending ? '<span class="e4-meta">待重试槽位 ' + slots.retryPending + '</span>' : '') +
          (slots.exhausted ? '<span class="e4-chip e4-chip-red">重试耗尽 ' + slots.exhausted + ' 槽位</span>' : '') +
        '</span>' +
        '<span class="e4-ai-row-meta"><span class="e4-meta">创建 ' + escapeHtml(fmtDateTime(request.createdAt)) + ' · 更新 ' + escapeHtml(fmtDateTime(request.updatedAt)) + '</span>' + failure + '</span>' +
      '</button>' +
      (actions ? '<div class="e4-ai-row-actions">' + actions + '</div>' : '') +
    '</li>';
  }
  function aiListHtml() {
    var ai = aiState(), list = ai.requests || [];
    if (!list.length) {
      return '<p class="e4-ai-hint e4-meta">' + (ai.unavailable
        ? '实时命题接口不可用，未读取到请求。'
        : '还没有实时 AI 原创卷请求；点击上方按钮创建，创建后会在这里显示真实状态、阶段、完成数量、重试与失败原因。') + '</p>';
    }
    return '<ul class="e4-ai-list">' + list.map(aiListRow).join('') + '</ul>';
  }
  function aiMetric(label, value, note) {
    return '<div class="e4-ai-metric"><span class="e4-meta">' + escapeHtml(label) + '</span><strong>' + escapeHtml(value) + '</strong>' + (note ? '<small class="e4-meta">' + escapeHtml(note) + '</small>' : '') + '</div>';
  }
  function aiDetailHtml() {
    var ai = aiState();
    if (!ai.selectedId) return '<p class="e4-ai-hint e4-meta">选择上方任一请求，查看服务端返回的真实阶段、完成数量、重试次数与失败原因。</p>';
    if (ai.detailError) {
      return '<div class="e4-banner e4-banner-error" role="alert"><div><strong>请求详情读取失败</strong><p>' + escapeHtml(ai.detailError) + '</p></div></div>' +
        '<button type="button" class="e4-btn e4-btn-small" data-e4-ai-detail-retry="' + escapeHtml(ai.selectedId) + '">重新读取</button>';
    }
    var request = aiSelected();
    if (!request) return '<p class="e4-ai-hint e4-meta">正在读取服务端真实进度…</p>';
    var status = aiStatusMeta(request.status);
    var progress = request.progress || {}, blueprint = request.blueprint || {}, usage = request.usage || {};
    var slots = aiSlotCounts(request), retries = aiRetries(request);
    var total = number(progress.total) || number(blueprint.questionCount);
    var stage = request.stageLabel || request.stage || '等待服务端阶段';
    var tone = request.status === 'succeeded' ? 'e4-bar-green' : request.status === 'failed' ? 'e4-bar-warn' : '';
    var errorHtml = '';
    if (request.error) {
      errorHtml = '<div class="e4-ai-error" role="alert"><strong>失败原因</strong><p>' + escapeHtml(String(request.error.reason || request.error.code || '服务端未返回原因')) + '</p>' +
        '<p class="e4-meta">错误码 ' + escapeHtml(String(request.error.code || '—')) +
        (Array.isArray(request.error.positions) && request.error.positions.length ? ' · 涉及槽位 ' + escapeHtml(request.error.positions.join(',')) : '') +
        (request.error.at ? ' · ' + escapeHtml(fmtDateTime(request.error.at)) : '') + '</p></div>';
    }
    var action = '';
    if (request.status === 'succeeded') {
      var link = aiPaperLink(request);
      if (link) action = '<div class="e4-ai-detail-actions"><a class="e4-btn e4-btn-primary" href="' + link.href + '">' + escapeHtml(link.label) + '</a><span class="e4-meta">' + escapeHtml(link.note) + '</span></div>';
      else action = '<p class="e4-meta">请求已完成，但响应未提供 paperId，暂不能进入考试。</p>';
    } else if (isAiActive(request)) {
      var canceling = ai.canceling === request.requestId || request.status === 'cancelling';
      action = '<div class="e4-ai-detail-actions"><button type="button" class="e4-btn" data-e4-ai-cancel="' + escapeHtml(request.requestId) + '"' + (ai.canceling === request.requestId ? ' disabled' : '') + '>' + (canceling ? '正在取消…' : '取消本次实时命题') + '</button>' +
        '<span class="e4-meta">每 2 秒自动刷新真实进度；离开页面后停止刷新，后台任务继续运行。</span></div>';
    } else if (request.status === 'failed') {
      action = '<p class="e4-meta">失败任务不发布任何部分试卷；如需继续，请重新创建新的实时命题请求。</p>';
    } else if (request.status === 'cancelled') {
      action = '<p class="e4-meta">任务已取消，未发布任何试卷；已产生的模型调用仍计入后台账本。</p>';
    }
    var usageText = '模型调用 ' + number(usage.modelCalls) + ' 次（完成 ' + number(usage.completedCalls) + ' / 失败 ' + number(usage.failedCalls) + ' 次）';
    if (usage.promptTokens != null || usage.completionTokens != null) usageText += ' · token ' + number(usage.promptTokens) + ' + ' + number(usage.completionTokens);
    var blueprintText = blueprint.questionCount
      ? 'v' + String(blueprint.version || '?') + ' · ' + number(blueprint.questionCount) + ' 题 / ' + number(blueprint.totalScore) + ' 分 / ' + number(blueprint.durationMinutes) + ' 分钟'
      : '—';
    return '<div class="e4-ai-detail-inner">' +
      '<div class="e4-ai-detail-head"><div><h3>实时命题详情</h3>' +
        '<p class="e4-meta">请求 ' + escapeHtml(String(request.requestId || '—')) + '</p>' +
        '<p class="e4-meta">operationId ' + escapeHtml(String(request.operationId || '—')) + ' · 任务 ' + escapeHtml(String(request.jobId || '—')) + '</p></div>' +
        '<div>' + chip(status.label, status.tone) + '</div></div>' +
      '<p class="e4-ai-stage-line"><span class="e4-ai-stage-label">当前阶段</span><strong>' + escapeHtml(stage) + '</strong>' +
        '<span class="e4-meta">' + (isAiActive(request) ? '自动刷新中' : '已结束') + '</span></p>' +
      progressBar(number(progress.percent), tone) +
      '<p class="e4-meta">已完成 ' + number(progress.approved) + ' / ' + total + (total ? '（' + number(progress.percent) + '%）' : '') +
        ' · 审核评估 ' + number(progress.evaluations) + ' 次 · 已完成重试 ' + retries + ' 次' +
        (slots.retryPending ? ' · 待重试槽位 ' + slots.retryPending : '') + (slots.exhausted ? ' · 重试耗尽槽位 ' + slots.exhausted : '') + '</p>' +
      '<div class="e4-ai-detail-metrics">' +
        aiMetric('蓝图', blueprintText, blueprint.generationMode === 'realtime-ai-original' ? '实时原创模式' : '服务端未标注生成模式') +
        aiMetric('模型账本', usageText, '金额状态 ' + (usage.amountStatus === 'unknown' ? '未知（不虚构金额）' : String(usage.amountStatus || '未提供'))) +
        aiMetric('时间', fmtDateTime(request.createdAt) + ' 创建', (request.finishedAt ? '完成于 ' + fmtDateTime(request.finishedAt) : '更新于 ' + fmtDateTime(request.updatedAt))) +
      '</div>' + errorHtml + action + '</div>';
  }
  function aiCreateNote() {
    var ai = aiState();
    if (ai.unavailable) return '服务端未启用实时 AI 命题接口，当前不可创建。';
    if (ai.creating) return '正在提交幂等请求，请稍候…';
    if (firstActiveAiRequest()) return '已有实时命题任务进行中；完成或取消后才能创建新任务，避免重复计费。';
    return '提交失败后可安全重试，不会重复创建任务；生成会消耗真实模型调用。进度每 2 秒刷新，离开页面后后台任务继续。';
  }
  function aiSectionHtml() {
    var ai = aiState(), list = ai.requests || [], active = firstActiveAiRequest();
    return '<section class="e4-panel e4-ai-section" data-e4-ai-section aria-labelledby="e4-ai-title">' +
      '<div class="e4-panel-head"><h2 id="e4-ai-title">实时 AI 原创卷</h2><div class="e4-ai-head-chips">' +
        chip('AI 原创命题', 'violet') + chip('后台生成', 'info') + chip('真实进度', 'muted') + '</div></div>' +
      '<p class="e4-ai-lead">点击「创建实时 AI 原创卷」后，系统会在当前账号下建立命题任务，按 47 题标准结构分批生成并逐题审核；完成后出现个人试卷。进度、完成数量和失败原因均来自服务端，不模拟进度。</p>' +
      '<div class="e4-ai-kinds">' +
        '<div class="e4-ai-kind"><strong>标准模拟卷</strong><span>从已审核题库按标准结构直接组卷，秒级完成，不消耗命题模型调用。</span></div>' +
        '<div class="e4-ai-kind"><strong>预生成 AI 模板</strong><span>历史离线生成、审核后入库的模板卷；五套已审核模板在「精选模拟卷」中提供，实时命题不读取、不复用它们。</span></div>' +
        '<div class="e4-ai-kind is-live"><strong>实时 AI 原创卷（本区域）</strong><span>按标准结构实时命题、逐题审核，失败不发布整卷；会消耗真实模型调用，可取消并查看真实失败原因。</span></div>' +
      '</div>' +
      '<div class="e4-ai-create-row">' +
        '<button type="button" class="e4-btn e4-btn-primary" data-e4-ai-create' + (ai.creating || active || ai.unavailable ? ' disabled' : '') + '>' +
          (ai.creating ? '正在创建实时命题任务…' : (active ? '实时命题进行中…' : '创建实时 AI 原创卷')) + '</button>' +
        '<p class="e4-ai-create-note e4-meta" data-e4-ai-create-note>' + escapeHtml(aiCreateNote()) + '</p>' +
      '</div>' +
      (ai.createError ? '<div class="e4-banner e4-banner-error" role="alert"><div><strong>创建失败</strong><p>' + escapeHtml(ai.createError) + '</p></div></div>' : '') +
      (ai.actionError ? '<div class="e4-banner e4-banner-error" role="alert"><div><strong>操作失败</strong><p>' + escapeHtml(ai.actionError) + '</p></div></div>' : '') +
      (ai.unavailable && !ai.createError ? '<div class="e4-banner e4-banner-warn" role="status"><div><strong>实时命题接口不可用</strong><p>' + escapeHtml(ai.error || '服务端未启用该接口，当前只显示已读取到的历史请求。') + '</p></div></div>' : '') +
      '<div class="e4-ai-body">' +
        '<div class="e4-ai-list-head"><h3>我的实时命题请求</h3><span class="e4-meta">共 ' + list.length + ' 条 · 按服务端更新时间排序</span></div>' +
        '<div data-e4-ai-list>' + aiListHtml() + '</div>' +
        '<div class="e4-ai-detail" data-e4-ai-detail>' + aiDetailHtml() + '</div>' +
      '</div></section>';
  }
  function renderAiPanels() {
    if (!target) return;
    var ai = aiState();
    var list = target.querySelector('[data-e4-ai-list]');
    if (list) list.innerHTML = aiListHtml();
    var detail = target.querySelector('[data-e4-ai-detail]');
    if (detail) detail.innerHTML = aiDetailHtml();
    var create = target.querySelector('[data-e4-ai-create]');
    if (create) {
      var active = firstActiveAiRequest();
      create.disabled = !!(ai.creating || active || ai.unavailable);
      create.textContent = ai.creating ? '正在创建实时命题任务…' : (active ? '实时命题进行中…' : '创建实时 AI 原创卷');
    }
    var note = target.querySelector('[data-e4-ai-create-note]');
    if (note) note.textContent = aiCreateNote();
    bindAiEvents();
  }
  function bindAiEvents() {
    if (!target) return;
    var create = target.querySelector('[data-e4-ai-create]');
    if (create) create.onclick = createAiExam;
    target.querySelectorAll('[data-e4-ai-select]').forEach(function (button) {
      button.onclick = function () { selectAiRequest(button.getAttribute('data-e4-ai-select')); };
    });
    target.querySelectorAll('[data-e4-ai-cancel]').forEach(function (button) {
      button.onclick = function () { cancelAiExam(button.getAttribute('data-e4-ai-cancel')); };
    });
    target.querySelectorAll('[data-e4-ai-detail-retry]').forEach(function (button) {
      button.onclick = function () { loadAiDetail(button.getAttribute('data-e4-ai-detail-retry')); };
    });
  }
  function createAiExam() {
    var ai = aiState();
    if (ai.creating || firstActiveAiRequest()) return;
    if (!ai.operationId) ai.operationId = 'e4ai-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    ai.creating = true; ai.createError = ''; ai.actionError = '';
    renderAiPanels();
    postJson('/api/learning/space/catalog/exams/ai/requests', { operationId: ai.operationId, note: '前端实时 AI 原创卷' })
      .then(function (value) {
        if (!mounted) return;
        var request = (value && value.request) || null;
        ai.creating = false;
        if (!request || !request.requestId) {
          ai.createError = '服务端未返回请求记录，请重试。';
          renderAiPanels();
          return;
        }
        ai.operationId = '';
        ai.selectedId = request.requestId;
        ai.detail = request;
        upsertAiRequest(request);
        renderPapers();
        if (isAiActive(request)) startAiPolling();
        toast('已提交实时命题任务，由服务端真实生成');
      }).catch(function (error) {
        if (!mounted) return;
        ai.creating = false;
        ai.createError = aiRequestError(error) + '（可重试；重试会复用同一 operationId，服务端幂等，不会重复创建或重复计费）';
        renderAiPanels();
      });
  }
  function applyAiDetail(request) {
    var ai = aiState();
    ai.detail = request;
    ai.unavailable = false;
    ai.detailError = '';
    upsertAiRequest(request);
    renderAiPanels();
  }
  function stopAiPolling() {
    var ai = aiState();
    if (ai.pollTimer) { clearTimeout(ai.pollTimer); ai.pollTimer = null; }
    ai.pollGen = number(ai.pollGen) + 1;
  }
  function startAiPolling() {
    var ai = aiState();
    if (!mounted || !ai.selectedId || ai.pollTimer) return;
    var gen = ai.pollGen;
    ai.pollTimer = setTimeout(function () {
      ai.pollTimer = null;
      pollAiTick(gen);
    }, 2000);
  }
  function pollAiTick(gen) {
    var ai = aiState();
    if (!mounted || gen !== ai.pollGen) return;
    var requestId = ai.selectedId;
    if (!requestId) return;
    apiGet('/api/learning/space/catalog/exams/ai/requests/' + encodeURIComponent(requestId)).then(function (value) {
      if (!mounted || gen !== ai.pollGen || ai.selectedId !== requestId) return;
      var request = value.request;
      applyAiDetail(request);
      if (isAiActive(request)) startAiPolling();
      else finishAiTerminal(request);
    }).catch(function (error) {
      if (!mounted || gen !== ai.pollGen || ai.selectedId !== requestId) return;
      if (error && error.code === 'AI_EXAM_REQUEST_NOT_FOUND') {
        ai.detail = null;
        ai.detailError = aiRequestError(error);
        renderAiPanels();
        stopAiPolling();
        return;
      }
      ai.detailError = aiRequestError(error) + '；将自动重试。';
      renderAiPanels();
      startAiPolling();
    });
  }
  function finishAiTerminal(request) {
    if (!mounted) return;
    if (request.status === 'succeeded') {
      toast('实时 AI 原创卷已生成');
      apiGet('/api/learning/space/catalog/exams').then(function (value) {
        if (!mounted) return;
        state.papers.exams = value.exams || [];
        renderPapers();
      }).catch(function () { renderAiPanels(); });
      return;
    }
    if (request.status === 'failed') toast('实时命题失败：' + String((request.error && request.error.reason) || '服务端未返回原因'));
    else if (request.status === 'cancelled') toast('已取消实时命题任务');
    // A terminal request must refresh the page-level metrics/button note, not only the panels.
    renderPapers();
  }
  function loadAiDetail(requestId) {
    if (!requestId) return;
    var ai = aiState();
    ai.selectedId = requestId;
    stopAiPolling();
    var gen = ai.pollGen;
    apiGet('/api/learning/space/catalog/exams/ai/requests/' + encodeURIComponent(requestId)).then(function (value) {
      if (!mounted || gen !== ai.pollGen || ai.selectedId !== requestId) return;
      var request = value.request;
      applyAiDetail(request);
      if (isAiActive(request)) startAiPolling();
    }).catch(function (error) {
      if (!mounted || gen !== ai.pollGen || ai.selectedId !== requestId) return;
      ai.detail = null;
      ai.detailError = aiRequestError(error);
      renderAiPanels();
      if (!(error && error.code === 'AI_EXAM_REQUEST_NOT_FOUND')) startAiPolling();
    });
  }
  function selectAiRequest(requestId) {
    if (!requestId) return;
    var ai = aiState();
    ai.selectedId = requestId;
    ai.detail = findAiRequest(requestId);
    ai.detailError = '';
    ai.canceling = '';
    ai.actionError = '';
    stopAiPolling();
    renderAiPanels();
    loadAiDetail(requestId);
  }
  function cancelAiExam(requestId) {
    if (!requestId) return;
    var ai = aiState();
    if (ai.canceling) return;
    ai.canceling = requestId;
    ai.actionError = '';
    renderAiPanels();
    postJson('/api/learning/space/catalog/exams/ai/requests/' + encodeURIComponent(requestId) + '/cancel', {})
      .then(function (value) {
        if (!mounted) return;
        ai.canceling = '';
        var request = (value && value.request) || null;
        if (!request) {
          ai.actionError = '服务端未返回取消结果，请稍后重试。';
          renderAiPanels();
          return;
        }
        applyAiDetail(request);
        if (isAiActive(request)) startAiPolling();
        else if (request.status === 'cancelled') {
          toast('已取消实时命题任务');
          renderPapers();
        }
      }).catch(function (error) {
        if (!mounted) return;
        ai.canceling = '';
        ai.actionError = '取消失败：' + aiRequestError(error);
        renderAiPanels();
      });
  }
  function openPaperRoute(paperId) {
    currentRetry = function () { openPaperRoute(paperId); };
    var token = ++seq;
    setLoading('正在读取试卷…');
    apiGet('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId)).then(function (value) {
      if (!guard(token)) return;
      var paper = value.paper;
      if (!paper || !paper.questions) throw new Error('试卷数据不完整');
      if (paper.status === 'submitted') { replaceHash('space/exam408/report/' + encodeURIComponent(paper.id)); openReportRoute(paper.id); return; }
      if (paper.status === 'running') { startExamView(paper); return; }
      renderReady(paper);
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function examSectionData(questions) {
    var singles = [], shorts = [];
    questions.forEach(function (item) {
      if (item.body && item.body.type === 'single') singles.push(item);
      else if (item.body && isShortType(item.body.type)) shorts.push(item);
      else if (item.body && item.body.type) singles.push(item);
    });
    function build(key, title, numberTitle, list) {
      if (!list.length) return null;
      var points = list.reduce(function (sum, item) { return sum + number(item.points); }, 0);
      return {
        key: key, title: title, numberTitle: numberTitle, items: list,
        points: points, range: rangeLabel(list.map(function (item) { return { number: item.position }; }))
      };
    }
    return [
      build('single', '单项选择题', '一、单项选择题', singles),
      build('short', '综合应用题', '二、综合应用题', shorts)
    ].filter(Boolean);
  }
  function renderReady(paper) {
    var questions = paper.questions || [];
    var sections = examSectionData(questions);
    var composition = sections.map(function (section) {
      return section.title + ' ' + section.items.length + ' 题（第 ' + section.range + ' 题）· ' + section.points + ' 分';
    }).join('；');
    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'MOCK EXAM · READY',
        title: '全真模拟考试',
        back: { href: ROUTES.papers, label: '模拟考试列表' },
        sub: '考前确认：开考后服务器开始计时，中途刷新会以服务端剩余时间恢复，交卷前不展示答案。'
      }) +
      '<section class="e4-panel e4-ready">' +
        '<div class="e4-ready-main"><h2>计算机学科专业基础 · 模拟卷</h2>' +
          '<p class="e4-meta">' + escapeHtml(shortId(paper.id)) + ' · ' + questions.length + ' 题 · ' + number(paper.total_score) + ' 分 · ' + number(paper.duration_minutes) + ' 分钟' + (paper.blueprintVersion ? ' · 蓝图 v' + escapeHtml(paper.blueprintVersion) : '') + '</p>' +
          '<p class="e4-meta e4-paper-id">试卷 ID：' + escapeHtml(paper.id) + '</p>' +
          '<p class="e4-meta">' + escapeHtml(composition) + '</p>' +
        '</div>' +
        '<div class="e4-ready-actions"><button type="button" class="e4-btn e4-btn-primary e4-btn-lg" data-e4-start>开始考试</button>' +
        '<a class="e4-btn" href="' + ROUTES.papers + '">返回列表</a></div>' +
      '</section>' +
      '<div class="e4-ready-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>考试须知</h2></div><ul class="e4-rules">' +
          '<li>开始后由服务端计时 ' + number(paper.duration_minutes) + ' 分钟；剩余时间以服务端为准，刷新不会重置。</li>' +
          '<li>整卷连续滚动为主，右侧答题卡可分 1–40 / 41–47 定位；支持标记题目与修改自动保存。</li>' +
          '<li>客观题交卷后程序判分；综合题记为待评，不虚构综合题得分。</li>' +
          '<li>考试期间不提供 AI 解题与题库答案旁路；答案在交卷后才随报告返回。</li></ul></section>' +
        '<aside class="e4-panel"><div class="e4-panel-head"><h2>卷面构成</h2></div>' +
          sections.map(function (section) {
            return '<div class="e4-compose-row"><span>' + escapeHtml(section.title) + '</span><b>' + section.items.length + ' 题</b><span class="e4-meta">第 ' + escapeHtml(section.range) + ' 题 · ' + section.points + ' 分</span></div>';
          }).join('') +
          '<p class="e4-footnote">若题目/分值与 v2 蓝图不一致，本页按真实快照展示，不冒充标准卷。</p>' +
        '</aside>' +
      '</div></div>';
    var start = target.querySelector('[data-e4-start]');
    if (start) start.onclick = function () {
      start.disabled = true; start.textContent = '正在开考…';
      postJson('/api/learning/space/catalog/exams/' + encodeURIComponent(paper.id) + '/start', {}).then(function (value) {
        if (!mounted) return;
        startExamView(value.paper);
      }).catch(function (error) {
        start.disabled = false; start.textContent = '开始考试';
        toast('开考失败：' + error.message);
      });
    };
  }

  /* --------------------------------------------------------- 4b. 沉浸式考试 */
  function buildExamSections() {
    var questions = (state.exam.paper && state.exam.paper.questions) || [];
    return examSectionData(questions);
  }
  function examQuestionById(position) {
    var questions = (state.exam.paper && state.exam.paper.questions) || [];
    for (var i = 0; i < questions.length; i += 1) if (number(questions[i].position) === number(position)) return questions[i];
    return null;
  }
  function firstUnansweredPosition() {
    var questions = (state.exam.paper && state.exam.paper.questions) || [];
    for (var i = 0; i < questions.length; i += 1) {
      var item = questions[i];
      if (!examAnswerFilled(item)) return number(item.position);
    }
    return questions.length ? number(questions[0].position) : 1;
  }
  function examAnswerFilled(item) {
    var answer = state.exam.answers[item.questionId];
    if (answer == null) return false;
    if (typeof answer === 'number') return true;
    if (Array.isArray(answer)) return answer.length > 0;
    if (typeof answer === 'object') return Object.keys(answer).some(function (key) { return String(answer[key] || '').trim() !== ''; });
    return String(answer).trim() !== '';
  }
  function answeredCount() {
    var questions = (state.exam.paper && state.exam.paper.questions) || [];
    return questions.filter(examAnswerFilled).length;
  }
  function markedCount() {
    return Object.keys(state.exam.marked).filter(function (key) { return state.exam.marked[key]; }).length;
  }
  function marksStorageKey() { return 'xueya-exam408-marks:' + ((state.exam.paper && state.exam.paper.id) || ''); }
  function loadMarks() {
    try {
      var raw = localStorage.getItem(marksStorageKey());
      var value = raw ? JSON.parse(raw) : {};
      return value && typeof value === 'object' ? value : {};
    } catch (error) { return {}; }
  }
  function saveMarks() {
    try { localStorage.setItem(marksStorageKey(), JSON.stringify(state.exam.marked)); } catch (error) { }
  }
  function clearMarks(paperId) {
    try { localStorage.removeItem('xueya-exam408-marks:' + paperId); } catch (error) { }
  }
  function startExamView(paper) {
    state.exam.paper = paper;
    state.exam.answers = Object.assign({}, paper.savedAnswers || {});
    state.exam.marked = loadMarks();
    state.exam.deadline = Date.now() + Math.max(0, number(paper.remainingSeconds)) * 1000;
    state.exam.expired = !!paper.expired || number(paper.remainingSeconds) === 0;
    state.exam.mode = 'paper';
    state.exam.currentPos = firstUnansweredPosition();
    state.exam.dirty = false; state.exam.saving = false; state.exam.pendingSave = false;
    state.exam.savePromise = null; state.exam.submitting = false;
    state.exam.savedAt = null; state.exam.saveError = '';
    enterSitting();
    renderSitting();
    startExamClock();
  }
  function renderSitting() {
    var paper = state.exam.paper;
    if (!paper) return;
    var questions = paper.questions || [];
    var sections = buildExamSections();
    var totalPoints = questions.reduce(function (sum, item) { return sum + number(item.points); }, 0);
    var paperHtml = sections.map(function (section) {
      return '<section class="e4-paper-section" aria-label="' + escapeHtml(section.title) + '">' +
        '<header class="e4-paper-section-head"><h2>' + escapeHtml(section.numberTitle) + '</h2>' +
        '<p>第 ' + escapeHtml(section.range) + ' 题，共 ' + section.items.length + ' 题，' + section.points + ' 分。</p></header>' +
        section.items.map(function (item) { return examQuestionHtml(item); }).join('') + '</section>';
    }).join('');
    var singlePositions = [], shortPositions = [];
    questions.forEach(function (item) {
      if (item.body && item.body.type === 'single') singlePositions.push(number(item.position));
      else shortPositions.push(number(item.position));
    });
    function sheetGroup(title, positions) {
      if (!positions.length) return '';
      return '<div class="e4-sheet-group"><h3>' + escapeHtml(title) + ' <small>' + rangeLabel(positions.map(function (value) { return { number: value }; })) + '</small></h3>' +
        '<div class="e4-sheet-grid">' + positions.map(function (position) {
          var item = examQuestionById(position);
          var classes = 'e4-sheet-num';
          if (item && examAnswerFilled(item)) classes += ' is-answered';
          if (position === state.exam.currentPos) classes += ' is-current';
          if (state.exam.marked[position]) classes += ' is-marked';
          return '<button type="button" class="' + classes + '" data-e4-goto="' + position + '" aria-label="第 ' + position + ' 题' +
            (item && examAnswerFilled(item) ? '，已作答' : '，未作答') + (state.exam.marked[position] ? '，已标记' : '') + '">' + position + '</button>';
        }).join('') + '</div></div>';
    }
    target.innerHTML = '<div class="e4-root e4-sit">' +
      '<header class="e4-sit-head">' +
        '<div class="e4-sit-id"><a class="e4-sit-exit" href="' + ROUTES.papers + '" data-e4-exit>退出考试</a>' +
          '<p class="e4-eyebrow">408 全真模拟 · 服务器计时</p>' +
          '<h1 class="e4-sit-title">计算机学科专业基础</h1>' +
          '<p class="e4-sit-meta">' + questions.length + ' 题 · ' + totalPoints + ' 分 · ' + number(paper.duration_minutes) + ' 分钟 · 交卷前不展示答案</p></div>' +
        '<div class="e4-clock" data-e4-clock-wrap><span>剩余时间</span><strong data-e4-clock>--:--:--</strong></div>' +
        '<div class="e4-sit-side"><span class="e4-save-status" data-e4-save-status role="status">未修改</span>' +
          '<button type="button" class="e4-btn" data-e4-mark aria-pressed="false">标记当前题</button>' +
          '<button type="button" class="e4-btn" data-e4-save>保存</button>' +
          '<button type="button" class="e4-btn e4-btn-primary" data-e4-submit>交卷</button></div>' +
      '</header>' +
      '<div class="e4-sit-toolbar"><div class="e4-mode-group" role="group" aria-label="作答模式">' +
        '<button type="button" class="e4-mode-btn is-active" data-e4-mode="paper" aria-pressed="true">整卷滚动</button>' +
        '<button type="button" class="e4-mode-btn" data-e4-mode="single" aria-pressed="false">单题模式</button></div>' +
        '<div class="e4-sit-progress">已答 <b data-e4-answered>0</b> / ' + questions.length + ' · 标记 <b data-e4-marked-count>0</b></div>' +
        '<div class="e4-single-nav" data-e4-single-nav hidden><button type="button" class="e4-btn" data-e4-prev>上一题</button>' +
          '<span data-e4-single-label class="e4-meta">第 ' + state.exam.currentPos + ' 题</span>' +
          '<button type="button" class="e4-btn" data-e4-next>下一题</button></div>' +
        '<span class="e4-timeup-banner" data-e4-timeup hidden>考试时间已到，请交卷</span></div>' +
      '<div class="e4-sit-body">' +
        '<div class="e4-paper-scroll" data-e4-scroll><article class="e4-paper" aria-label="试卷正文">' + paperHtml + '</article></div>' +
        '<aside class="e4-sheet" aria-label="答题卡"><div class="e4-sheet-head"><strong>答题卡</strong><span class="e4-meta" data-e4-sheet-count>已答 0 / ' + questions.length + '</span></div>' +
          '<div class="e4-sheet-scroll">' + sheetGroup('单项选择题', singlePositions) + sheetGroup('综合应用题', shortPositions) +
            '<div class="e4-sheet-legend"><span><i class="is-answered"></i>已答</span><span><i class="is-blank"></i>未答</span><span><i class="is-marked"></i>标记</span><span><i class="is-current"></i>当前</span></div>' +
            '<button type="button" class="e4-btn e4-btn-primary e4-sheet-submit" data-e4-submit>交卷</button>' +
            '<p class="e4-footnote">综合题交卷后记为待评，不虚构分数。</p>' +
          '</div></aside>' +
      '</div>' +
      '</div>';
    bindSitting();
    refreshIndicators();
    if (state.exam.expired) expireExamUI();
  }
  function examQuestionHtml(item) {
    var body = item.body || {};
    var position = number(item.position);
    var type = body.type === 'single' ? 'single' : (isShortType(body.type) ? 'short' : 'other');
    var optionsHtml = '';
    if (type === 'single') {
      optionsHtml = '<div class="e4-options" role="group" aria-label="第 ' + position + ' 题选项">' + (body.options || []).map(function (text, index) {
        var checked = state.exam.answers[item.questionId] === index;
        return '<label class="e4-option' + (checked ? ' is-checked' : '') + '">' +
          '<input type="radio" name="e4-exam-' + position + '" value="' + index + '" data-e4-opt data-e4-pos="' + position + '" data-e4-qid="' + escapeHtml(item.questionId) + '"' + (checked ? ' checked' : '') + '>' +
          '<span class="e4-option-key">' + String.fromCharCode(65 + index) + '</span>' +
          '<span class="e4-option-text">' + inlineText(text) + '</span></label>';
      }).join('') + '</div>';
    } else if (type === 'short') {
      var saved = state.exam.answers[item.questionId] || {};
      optionsHtml = '<div class="e4-parts">' + (body.parts || []).map(function (part) {
        var value = saved[part.id] != null ? saved[part.id] : '';
        var rows = number(part.points) >= 8 ? 8 : number(part.points) >= 5 ? 6 : 4;
        return '<div class="e4-part"><label class="e4-part-label" for="e4-part-' + position + '-' + escapeHtml(part.id) + '">' +
          escapeHtml(part.label || '小问') + ' <span>（' + number(part.points) + ' 分）</span></label>' +
          '<textarea id="e4-part-' + position + '-' + escapeHtml(part.id) + '" class="e4-textarea" rows="' + rows + '" placeholder="在此作答（自动保存）" data-e4-part="' + escapeHtml(part.id) + '" data-e4-pos="' + position + '" data-e4-qid="' + escapeHtml(item.questionId) + '">' + escapeHtml(value) + '</textarea></div>';
      }).join('') + '</div>';
    }
    return '<section class="e4-q" data-pos="' + position + '" id="e4-q-' + position + '" aria-labelledby="e4-q-title-' + position + '">' +
      '<header class="e4-q-head"><span class="e4-q-num" id="e4-q-title-' + position + '">第 ' + position + ' 题</span>' +
      '<span class="e4-chip">' + escapeHtml(typeLabel(body.type)) + '</span><span class="e4-chip">' + number(item.points) + ' 分</span>' +
      (body.subject ? '<span class="e4-q-subject">' + escapeHtml(body.subject) + '</span>' : '') + '</header>' +
      '<div class="e4-q-prompt">' + proseHtml(body.prompt || '') + '</div>' + optionsHtml + '</section>';
  }
  function bindSitting() {
    if (!target) return;
    var rootEl = target.querySelector('.e4-sit');
    if (!rootEl) return;
    rootEl.addEventListener('input', onSittingInput);
    rootEl.addEventListener('click', onSittingClick);
    var scroller = target.querySelector('[data-e4-scroll]');
    if (scroller) {
      var scheduled = false;
      state.exam.scrollHandler = function () {
        if (scheduled) return;
        scheduled = true;
        requestAnimationFrame(function () {
          scheduled = false;
          if (state.exam.mode !== 'paper') return;
          var pos = currentPositionFromScroll(scroller);
          if (pos && pos !== state.exam.currentPos) setCurrentPosition(pos, false);
        });
      };
      scroller.addEventListener('scroll', state.exam.scrollHandler, { passive: true });
    }
  }
  function currentPositionFromScroll(scroller) {
    var blocks = scroller.querySelectorAll('.e4-q');
    if (!blocks.length) return 0;
    var top = scroller.scrollTop + 120;
    var current = number(blocks[0].dataset.pos);
    for (var i = 0; i < blocks.length; i += 1) {
      if (blocks[i].offsetTop <= top) current = number(blocks[i].dataset.pos); else break;
    }
    return current;
  }
  function onSittingInput(event) {
    var el = event.target;
    if (!el || !el.matches) return;
    if (el.matches('input[data-e4-opt]')) {
      var pos = number(el.dataset.e4Pos), qid = el.dataset.e4Qid;
      state.exam.answers[qid] = Number(el.value);
      var block = target.querySelector('.e4-q[data-pos="' + pos + '"]');
      if (block) {
        block.querySelectorAll('.e4-option').forEach(function (label) {
          var input = label.querySelector('input');
          label.classList.toggle('is-checked', !!(input && input.checked));
        });
      }
      markExamDirty();
      refreshIndicators();
      return;
    }
    if (el.matches('textarea[data-e4-part]')) {
      var position = number(el.dataset.e4Pos), questionId = el.dataset.e4Qid, partId = el.dataset.e4Part;
      var map = Object.assign({}, state.exam.answers[questionId] || {});
      if (el.value.trim()) map[partId] = el.value; else delete map[partId];
      // 全部小问清空时发送 null，让服务端删除旧草稿，避免旧文本残留。
      state.exam.answers[questionId] = Object.keys(map).length ? map : null;
      markExamDirty();
      refreshIndicators();
    }
  }
  function onSittingClick(event) {
    var el = event.target.closest ? event.target.closest('[data-e4-goto],[data-e4-mark],[data-e4-save],[data-e4-submit],[data-e4-exit],[data-e4-mode],[data-e4-prev],[data-e4-next]') : null;
    if (!el) return;
    if (el.hasAttribute('data-e4-goto')) {
      var position = number(el.dataset.e4Goto);
      if (state.exam.mode === 'single') setCurrentPosition(position, true);
      else {
        var block = target.querySelector('.e4-q[data-pos="' + position + '"]');
        if (block) block.scrollIntoView({ block: 'start', behavior: 'smooth' });
        setCurrentPosition(position, false);
      }
      return;
    }
    if (el.hasAttribute('data-e4-mark')) { toggleMark(); return; }
    if (el.hasAttribute('data-e4-save')) { saveDraft(true); return; }
    if (el.hasAttribute('data-e4-submit')) { confirmSubmit(); return; }
    if (el.hasAttribute('data-e4-exit')) {
      event.preventDefault();
      confirmExit();
      return;
    }
    if (el.hasAttribute('data-e4-mode')) { setExamMode(el.dataset.e4Mode); return; }
    if (el.hasAttribute('data-e4-prev')) { stepSingle(-1); return; }
    if (el.hasAttribute('data-e4-next')) { stepSingle(1); return; }
  }
  function examPositions() {
    return ((state.exam.paper && state.exam.paper.questions) || []).map(function (item) { return number(item.position); });
  }
  function stepSingle(delta) {
    var positions = examPositions();
    if (!positions.length) return;
    var index = positions.indexOf(state.exam.currentPos);
    index = Math.max(0, Math.min(positions.length - 1, (index < 0 ? 0 : index) + delta));
    setCurrentPosition(positions[index], true);
  }
  function setExamMode(mode) {
    state.exam.mode = mode === 'single' ? 'single' : 'paper';
    var sitting = target.querySelector('.e4-sit');
    if (sitting) sitting.classList.toggle('is-single', state.exam.mode === 'single');
    var nav = target.querySelector('[data-e4-single-nav]');
    if (nav) nav.hidden = state.exam.mode !== 'single';
    target.querySelectorAll('[data-e4-mode]').forEach(function (button) {
      var active = button.dataset.e4Mode === state.exam.mode;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (state.exam.mode === 'single') {
      setCurrentPosition(state.exam.currentPos, true);
    } else {
      var block = target.querySelector('.e4-q[data-pos="' + state.exam.currentPos + '"]');
      if (block) block.scrollIntoView({ block: 'start', behavior: 'auto' });
    }
  }
  function setCurrentPosition(position, scroll) {
    state.exam.currentPos = number(position);
    target.querySelectorAll('.e4-q').forEach(function (block) {
      block.classList.toggle('is-current', number(block.dataset.pos) === state.exam.currentPos);
    });
    target.querySelectorAll('[data-e4-goto]').forEach(function (button) {
      button.classList.toggle('is-current', number(button.dataset.e4Goto) === state.exam.currentPos);
    });
    var label = target.querySelector('[data-e4-single-label]');
    if (label) label.textContent = '第 ' + state.exam.currentPos + ' 题';
    var markButton = target.querySelector('[data-e4-mark]');
    if (markButton) {
      var marked = !!state.exam.marked[state.exam.currentPos];
      markButton.setAttribute('aria-pressed', marked ? 'true' : 'false');
      markButton.textContent = marked ? '取消标记' : '标记当前题';
    }
    if (state.exam.mode === 'single') {
      target.querySelectorAll('.e4-q').forEach(function (block) {
        block.classList.toggle('is-active-single', number(block.dataset.pos) === state.exam.currentPos);
      });
      if (scroll) {
        var active = target.querySelector('.e4-q.is-active-single');
        var scroller = target.querySelector('[data-e4-scroll]');
        if (active && scroller) scroller.scrollTop = 0;
      }
    }
  }
  function toggleMark() {
    var position = state.exam.currentPos;
    state.exam.marked[position] = !state.exam.marked[position];
    saveMarks();
    refreshIndicators();
  }
  function markExamDirty() {
    state.exam.dirty = true;
    setSaveStatus('有未保存修改');
    scheduleSave();
  }
  function setSaveStatus(text) {
    var el = target && target.querySelector('[data-e4-save-status]');
    if (el) el.textContent = text;
  }
  function scheduleSave() {
    if (state.exam.expired) return;
    if (state.exam.saveTimer) clearTimeout(state.exam.saveTimer);
    state.exam.saveTimer = setTimeout(function () { state.exam.saveTimer = null; saveDraft(false); }, 900);
  }
  function saveDraft(notify) {
    if (!state.exam.paper) return Promise.resolve();
    if (state.exam.expired) {
      if (notify) toast('考试时间已到，不能保存新作答');
      return Promise.resolve();
    }
    if (state.exam.saving) {
      state.exam.pendingSave = true;
      return state.exam.savePromise || Promise.resolve();
    }
    if (state.exam.saveTimer) { clearTimeout(state.exam.saveTimer); state.exam.saveTimer = null; }
    var paperId = state.exam.paper.id;
    var snapshot = JSON.stringify(state.exam.answers);
    state.exam.saving = true;
    state.exam.pendingSave = false;
    setSaveStatus('保存中…');
    var request = postJson('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId) + '/answers', { answers: state.exam.answers });
    state.exam.savePromise = request;
    return request.then(function (value) {
      state.exam.saving = false;
      state.exam.savePromise = null;
      if (!mounted || !state.exam.paper || state.exam.paper.id !== paperId) return;
      state.exam.saveError = '';
      state.exam.savedAt = new Date();
      if (JSON.stringify(state.exam.answers) === snapshot) {
        state.exam.dirty = false;
        setSaveStatus('已保存 ' + fmtWallClock(state.exam.savedAt));
      } else {
        state.exam.dirty = true;
        setSaveStatus('有未保存修改');
      }
      if (value.paper && typeof value.paper.remainingSeconds === 'number') {
        state.exam.deadline = Date.now() + Math.max(0, number(value.paper.remainingSeconds)) * 1000;
        updateClock();
      }
      if (state.exam.pendingSave) { state.exam.pendingSave = false; scheduleSave(); }
      else if (state.exam.dirty) scheduleSave();
      if (notify) toast('已保存');
    }).catch(function (error) {
      state.exam.saving = false; state.exam.savePromise = null;
      state.exam.saveError = error.message || '保存失败';
      setSaveStatus('保存失败：' + state.exam.saveError + '（可重试）');
      if (notify) toast('保存失败：' + error.message);
    });
  }
  function flushAllSaves() {
    return saveDraft(false).then(function () {
      if (state.exam.dirty && !state.exam.expired) return saveDraft(false);
      return null;
    });
  }
  function startExamClock() {
    stopExamClock();
    updateClock();
    state.exam.timer = setInterval(function () {
      if (!mounted || !state.exam.paper) { stopExamClock(); return; }
      updateClock();
    }, 1000);
  }
  function remainingSeconds() { return Math.max(0, Math.round((state.exam.deadline - Date.now()) / 1000)); }
  function updateClock() {
    var left = remainingSeconds();
    var clock = target && target.querySelector('[data-e4-clock]');
    if (clock) clock.textContent = fmtClock(left);
    var wrap = target && target.querySelector('[data-e4-clock-wrap]');
    if (wrap) {
      wrap.classList.toggle('is-warning', left <= 300 && left > 60);
      wrap.classList.toggle('is-danger', left <= 60);
    }
    if (left <= 0 && !state.exam.expired) expireExamUI();
  }
  function expireExamUI() {
    state.exam.expired = true;
    stopExamClock();
    if (state.exam.saveTimer) { clearTimeout(state.exam.saveTimer); state.exam.saveTimer = null; }
    if (!target) return;
    target.querySelectorAll('.e4-textarea,input').forEach(function (input) { input.disabled = true; });
    var banner = target.querySelector('[data-e4-timeup]');
    if (banner) banner.hidden = false;
    var saveButton = target.querySelector('[data-e4-save]');
    if (saveButton) saveButton.disabled = true;
    setSaveStatus('考试时间已到，仅可交卷');
    var clock = target.querySelector('[data-e4-clock]');
    if (clock) clock.textContent = '00:00:00';
    toast('考试时间已到，请交卷');
  }
  function refreshIndicators() {
    if (!target || !state.exam.paper) return;
    var total = (state.exam.paper.questions || []).length;
    var answered = answeredCount(), marked = markedCount();
    target.querySelectorAll('[data-e4-answered]').forEach(function (el) { el.textContent = String(answered); });
    target.querySelectorAll('[data-e4-marked-count]').forEach(function (el) { el.textContent = String(marked); });
    var sheetCount = target.querySelector('[data-e4-sheet-count]');
    if (sheetCount) sheetCount.textContent = '已答 ' + answered + ' / ' + total;
    target.querySelectorAll('[data-e4-goto]').forEach(function (button) {
      var position = number(button.dataset.e4Goto);
      var item = examQuestionById(position);
      button.classList.toggle('is-answered', !!(item && examAnswerFilled(item)));
      button.classList.toggle('is-marked', !!state.exam.marked[position]);
      button.classList.toggle('is-current', position === state.exam.currentPos);
    });
    var markButton = target.querySelector('[data-e4-mark]');
    if (markButton) {
      var isMarked = !!state.exam.marked[state.exam.currentPos];
      markButton.setAttribute('aria-pressed', isMarked ? 'true' : 'false');
      markButton.textContent = isMarked ? '取消标记' : '标记当前题';
    }
    var label = target.querySelector('[data-e4-single-label]');
    if (label) label.textContent = '第 ' + state.exam.currentPos + ' 题';
  }
  function showExamDialog(options) {
    var existing = target && target.querySelector('[data-e4-dialog]');
    if (existing) existing.remove();
    var holder = document.createElement('div');
    holder.className = 'e4-dialog-backdrop';
    holder.setAttribute('data-e4-dialog', '');
    holder.innerHTML = '<div class="e4-dialog" role="dialog" aria-modal="true" aria-labelledby="e4-dialog-title">' +
      '<h2 id="e4-dialog-title">' + escapeHtml(options.title) + '</h2>' +
      '<div class="e4-dialog-body">' + options.body + '</div>' +
      '<div class="e4-dialog-actions"><button type="button" class="e4-btn" data-e4-dialog-cancel>' + escapeHtml(options.cancelLabel || '取消') + '</button>' +
      '<button type="button" class="e4-btn e4-btn-primary" data-e4-dialog-confirm>' + escapeHtml(options.confirmLabel || '确认') + '</button></div></div>';
    (target.querySelector('.e4-sit') || target).appendChild(holder);
    var close = function () { holder.remove(); };
    holder.querySelector('[data-e4-dialog-cancel]').onclick = function () { close(); if (options.onCancel) options.onCancel(); };
    holder.querySelector('[data-e4-dialog-confirm]').onclick = function () { close(); options.onConfirm(); };
    holder.addEventListener('keydown', function (event) { if (event.key === 'Escape') close(); });
    var confirm = holder.querySelector('[data-e4-dialog-confirm]');
    if (confirm) confirm.focus();
  }
  function confirmSubmit() {
    if (!state.exam.paper || state.exam.submitting) return;
    var total = (state.exam.paper.questions || []).length;
    var answered = answeredCount();
    var shortPoints = ((state.exam.paper.questions || []).filter(function (item) {
      return item.body && isShortType(item.body.type) && !examAnswerFilled(item);
    })).reduce(function (sum, item) { return sum + number(item.points); }, 0);
    showExamDialog({
      title: '确认交卷？',
      body: '<p>已答 ' + answered + ' / ' + total + ' 题，标记 ' + markedCount() + ' 题。交卷后不可修改答案。</p>' +
        '<p>综合题交卷后记为待评（未作答综合题 ' + shortPoints + ' 分）；本报告不虚构综合题得分。</p>',
      confirmLabel: '确认交卷',
      onConfirm: doSubmitExam
    });
  }
  function confirmExit() {
    showExamDialog({
      title: '退出考试？',
      body: '<p>已作答内容会保存为草稿，服务器计时不会暂停；可从「模拟考试」继续本次考试。</p>',
      confirmLabel: '保存并退出',
      onConfirm: function () {
        flushAllSaves().then(function () {
          leaveSitting();
          stopExamClock();
          location.hash = 'space/exam408/papers';
        });
      }
    });
  }
  function doSubmitExam() {
    if (!state.exam.paper || state.exam.submitting || state.exam.expired) {
      if (state.exam.expired) { /* 超时仍允许交卷结算 */ } else return;
    }
    state.exam.submitting = true;
    var paperId = state.exam.paper.id;
    target.querySelectorAll('[data-e4-submit]').forEach(function (button) { button.disabled = true; button.textContent = '交卷中…'; });
    setSaveStatus('交卷中…');
    var savePromise = state.exam.expired ? Promise.resolve() : flushAllSaves();
    savePromise.then(function () {
      return postJson('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId) + '/submit', {});
    }).then(function (value) {
      clearMarks(paperId);
      state.exam.submitting = false;
      leaveSitting();
      stopExamClock();
      location.hash = 'space/exam408/report/' + encodeURIComponent(paperId);
    }).catch(function (error) {
      state.exam.submitting = false;
      target.querySelectorAll('[data-e4-submit]').forEach(function (button) { button.disabled = false; button.textContent = '交卷'; });
      setSaveStatus('交卷失败：' + error.message);
      toast('交卷失败：' + error.message);
    });
  }

  /* ------------------------------------------------------------ 5. 考试报告 */
  function openReportRoute(paperId) {
    currentRetry = function () { openReportRoute(paperId); };
    var token = ++seq;
    setLoading('正在读取考试报告…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId) + '/report'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [] }; }),
      apiGet('/api/learning/space/catalog/exams').catch(function () { return { exams: [] }; })
    ]).then(function (values) {
      if (!guard(token)) return;
      state.report = { paper: values[0].paper, review: values[1], exams: values[2].exams || [] };
      renderReport();
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function scoringModeInfo(result) {
    var mode = result.scoringMode;
    if (mode === 'ai-assisted-reference') return { label: 'AI 参考评分', tone: 'violet', note: '综合题分数来自 AI 参考评分，仅供练习参考，不代表官方成绩。' };
    if (mode === 'self-assessment') return { label: '自评', tone: 'blue', note: '综合题分数来自交卷时的自评，仅供练习参考。' };
    if (mode === 'timeout-settlement') return { label: '超时结算', tone: 'warn', note: '截止后交卷：只结算截止前保存的草稿，截止后的作答不计分。' };
    if (!mode) return { label: '未记录评分方式（历史试卷）', tone: 'muted', note: '该卷生成于当前计分格式之前；报告不补造评分方式或 AI 诊断。' };
    return { label: '综合题待评', tone: 'warn', note: '综合题尚未评分，总分只包含客观题；不虚构综合题得分。' };
  }
  function renderReport() {
    var paper = state.report.paper || {};
    var result = paper.result || {};
    var questions = paper.questions || [];
    var answers = paper.answers || {};
    var reviewMap = {};
    ((state.report.review && state.report.review.questions) || []).forEach(function (item) { reviewMap[item.questionId] = item; });
    var modeInfo = scoringModeInfo(result);
    var subjectStats = result.subjectStats || {};
    var results = result.questions || [];
    var resultMap = {};
    results.forEach(function (item) { resultMap[item.questionId] = item; });
    var lost = results.filter(function (item) {
      return item.status === 'pending' || item.correct === false || number(item.score) < number(item.points);
    }).sort(function (a, b) { return number(a.position) - number(b.position); });
    var pending = results.filter(function (item) { return item.status === 'pending'; });
    var pendingPoints = pending.reduce(function (sum, item) { return sum + number(item.points); }, 0);
    if (result.pendingPoints != null) pendingPoints = number(result.pendingPoints);
    var correctCount = results.filter(function (item) { return item.correct === true; }).length;
    var objectiveQuestions = results.filter(function (item) { return item.type === 'single'; });
    var shortQuestions = results.filter(function (item) { return isShortType(item.type); });
    var subjectRows = SUBJECTS.map(function (subject) {
      var stats = subjectStats[subject.name] || { score: 0, maxScore: 0, pending: 0, pendingPoints: 0, questionCount: 0 };
      return '<div class="e4-subject-row"><div class="e4-subject-top"><span>' + escapeHtml(subject.name) + '</span>' +
        '<span class="e4-meta">' + number(stats.score) + ' / ' + number(stats.maxScore) + ' 分' +
        (number(stats.pending) ? ' · ' + number(stats.pending) + ' 题待评（' + number(stats.pendingPoints) + ' 分）' : '') + '</span></div>' +
        progressBar(pct(stats.score, stats.maxScore)) + '</div>';
    }).join('');
    function questionOf(questionId) {
      for (var i = 0; i < questions.length; i += 1) if (questions[i].questionId === questionId) return questions[i];
      return null;
    }
    function answerOf(questionId) { return answers[questionId] || null; }
    function optionText(question, value) {
      var list = (question && question.body && question.body.options) || [];
      return list[value] != null ? String.fromCharCode(65 + value) + '. ' + list[value] : String(value);
    }
    function formatStudentAnswer(item, question) {
      // result.questions[].answer 是学生作答；paper.answers[].answer 才是参考答案，不能混用。
      var given = item.answer;
      if (given == null) return '未作答';
      if (item.type === 'single') return optionText(question, given);
      if (given && typeof given === 'object') {
        var parts = ((question && question.body && question.body.parts) || []);
        return Object.keys(given).map(function (key) {
          var part = null;
          for (var i = 0; i < parts.length; i += 1) if (parts[i].id === key) part = parts[i];
          return '<span class="e4-answer-part"><b>' + escapeHtml(part ? part.label : key) + '：</b>' + escapeHtml(String(given[key] || '（空）')) + '</span>';
        }).join('');
      }
      return escapeHtml(String(given));
    }
    function referenceAnswer(item, question) {
      var answer = answerOf(item.questionId);
      if (!answer || answer.answer == null) return '参考答案未随报告下发';
      if (item.type === 'single') return escapeHtml(optionText(question, answer.answer));
      var rubric = answer.rubric || [];
      if (rubric.length) {
        return rubric.map(function (part) {
          return '<span class="e4-answer-part"><b>' + escapeHtml(part.label || part.id) + '（' + number(part.points) + ' 分）：</b>' + escapeHtml(String(part.reference || '')) + '</span>';
        }).join('');
      }
      if (answer.answer && typeof answer.answer === 'object') {
        return Object.keys(answer.answer).map(function (key) { return escapeHtml(key + '：' + answer.answer[key]); }).join('；');
      }
      return escapeHtml(String(answer.answer));
    }
    var lossHtml = lost.length ? lost.map(function (item) {
      var question = questionOf(item.questionId);
      var review = reviewMap[item.questionId] || {};
      var subjectName = item.subject || (question && question.body && question.body.subject) || '';
      var statusChip;
      if (item.status === 'pending') statusChip = chip('待评', 'warn');
      else if (item.status === 'ai-assisted-reference') statusChip = chip('AI 参考评分', 'violet');
      else if (item.answer == null) statusChip = chip('未作答', 'muted');
      else if (item.correct === false) statusChip = chip('答错', 'red');
      else statusChip = chip('失分', 'warn');
      var reviewSubject = review.courseId ? subjectNameOfCourse(review.courseId) : subjectName;
      var graphSubject = courseBySubject(reviewSubject) || courseBySubject(subjectName);
      var nodeLink = '';
      if (graphSubject) {
        nodeLink = '<a class="e4-btn e4-btn-small" href="#space/learn/' + encodeURIComponent(graphSubject.id) + '/graph' + (review.nodeId ? '/' + encodeURIComponent(review.nodeId) : '') + '">知识点复习' +
          (review.nodeTitle ? ' · ' + escapeHtml(review.nodeTitle) : ' · ' + escapeHtml(graphSubject.name) + '图谱') + '</a>';
        nodeLink += '<a class="e4-btn e4-btn-small" href="' + ROUTES.special + (review.nodeId ? '/' + encodeURIComponent(graphSubject.id) + '/' + encodeURIComponent(review.nodeId) : '') + '">专项复练</a>';
      }
      return '<details class="e4-loss"><summary><span class="e4-loss-pos">第 ' + number(item.position) + ' 题</span>' +
        '<span class="e4-loss-subject">' + escapeHtml(subjectName) + ' · ' + escapeHtml(typeLabel(item.type)) + '</span>' +
        statusChip + '<span class="e4-loss-score">' + number(item.score) + ' / ' + number(item.points) + ' 分</span></summary>' +
        '<div class="e4-loss-body"><div class="e4-loss-prompt">' + proseHtml(question && question.body ? question.body.prompt : '') + '</div>' +
        ((question && question.body && question.body.options) ? '<div class="e4-options">' + question.body.options.map(function (text, index) {
          var reference = answerOf(item.questionId);
          var isReference = !!(reference && typeof reference.answer === 'number' && reference.answer === index);
          var isStudentWrong = item.correct === false && Number(item.answer) === index;
          return '<div class="e4-option' + (isReference ? ' is-correct' : '') + (isStudentWrong ? ' is-wrong' : '') + '"><span class="e4-option-key">' + String.fromCharCode(65 + index) + '</span><span class="e4-option-text">' + inlineText(text) + '</span>' +
            (isReference ? '<span class="e4-chip e4-chip-ok">参考答案</span>' : '') + '</div>';
        }).join('') + '</div>' : '') +
        '<div class="e4-loss-answers"><div><h4>你的作答</h4><p>' + formatStudentAnswer(item, question) + '</p></div>' +
        '<div><h4>参考答案</h4><p>' + referenceAnswer(item, question) + '</p></div></div>' +
        (review.explanation ? '<div class="e4-feedback"><strong>解析</strong>' + proseHtml(review.explanation) + '</div>' : '<p class="e4-meta">解析来自题库解析接口；本题未返回解析时如实显示为空。</p>') +
        '<div class="e4-inline-actions">' + nodeLink + '</div></div></details>';
    }).join('') : emptyState('verified', '没有失分题目', '本次考试客观题全部正确，或综合题已评分且满分。', '');
    var subjectLost = {};
    lost.forEach(function (item) {
      var key = item.subject || '其他';
      subjectLost[key] = (subjectLost[key] || 0) + (number(item.points) - number(item.score));
    });
    var priority = Object.keys(subjectLost).sort(function (a, b) { return subjectLost[b] - subjectLost[a]; }).slice(0, 4);
    var priorityHtml = priority.length ? priority.map(function (subjectName) {
      var subject = courseBySubject(subjectName);
      return '<div class="e4-priority-row"><div><span class="e4-list-title">' + escapeHtml(subjectName) + '</span>' +
        '<span class="e4-meta">失分 ' + subjectLost[subjectName] + ' 分</span></div>' +
        (subject ? '<a class="e4-list-link" href="' + ROUTES.special + '/' + encodeURIComponent(subject.id) + '">专项复练 →</a>' : '') + '</div>';
    }).join('') : '<p class="e4-meta">本次没有失分记录。</p>';
    var aiState = result.scoringMode === 'ai-assisted-reference'
      ? chip('已完成（参考）', 'violet') + '<p class="e4-meta">综合题分数来自 AI 参考评分：' + number(result.aiModelCalls) + ' 次模型调用，仅作参考。</p>'
      : chip('未发起', 'muted') + '<p class="e4-meta">本报告未自动调用 AI 参考评分；综合题显示为待评，不虚构分数。可选触发会消耗真实模型调用。</p>';
    if (paper.mode === 'past_exam' && result && result.scoringMode !== 'ai-assisted-reference') {
      aiState += '<button type="button" class="e4-btn e4-btn-small" data-e4-ai-score>AI 参考评分（综合题）</button><p class="e4-meta">可选：对 7 道综合题按评分点调用真实模型给出参考分，仅供练习参考。</p>';
    }
    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'EXAM REPORT · ' + escapeHtml(shortId(paper.id)),
        title: '考试分析报告',
        back: { href: ROUTES.home, label: '备考中心' },
        sub: '试卷 ' + escapeHtml(paper.id) + ' · ' + questions.length + ' 题 / ' + number(paper.total_score) + ' 分 / ' + number(paper.duration_minutes) + ' 分钟' +
          (paper.blueprintVersion ? ' · 蓝图 v' + escapeHtml(paper.blueprintVersion) : '') +
          '。真实得分、待评状态、四科分布与逐题失分；不虚构 AI 诊断，复习入口指向真实考点。',
        actions: linkButton(ROUTES.papers, '再做一套') + linkButton(ROUTES.special, '考点专项')
      }) +
      '<section class="e4-score-hero">' +
        '<div class="e4-score-main"><span class="e4-meta">本次成绩</span><div class="e4-score-big">' + number(result.score) + '<small>/ ' + number(result.maxScore != null ? result.maxScore : paper.total_score) + '</small></div>' +
          '<div class="e4-score-meta"><span>' + escapeHtml(modeInfo.label) + '</span><span>交卷 ' + escapeHtml(fmtDateTime(result.submittedAt || paper.submitted_at)) + '</span>' +
          (result.secondsUsed != null ? '<span>用时 ' + fmtClock(result.secondsUsed) + '</span>' : '') + '</div></div>' +
        '<div class="e4-score-cells">' +
          '<div class="e4-score-cell"><span>客观题</span><b>' + number(result.objectiveScore) + ' / ' + number(objectiveQuestions.reduce(function (sum, item) { return sum + number(item.points); }, 0)) + '</b><small>答对 ' + correctCount + ' 题</small></div>' +
          '<div class="e4-score-cell"><span>综合题</span><b>' + (number(result.subjectiveScore) ? number(result.subjectiveScore) : '待评') + ' / ' + number(shortQuestions.reduce(function (sum, item) { return sum + number(item.points); }, 0)) + '</b><small>' + (pendingPoints ? '待评 ' + pendingPoints + ' 分' : '已评分') + '</small></div>' +
          '<div class="e4-score-cell"><span>评分方式</span><b class="e4-score-mode">' + escapeHtml(modeInfo.label) + '</b><small>' + (paper.mode === 'ai_original' ? 'AI 原创卷' : paper.mode === 'past_exam' ? '历年真题' : '标准模拟卷') + '</small></div>' +
        '</div>' +
      '</section>' +
      '<div class="e4-report-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>四科得分</h2><span class="e4-meta">按真实快照的科目统计</span></div>' + subjectRows +
          '<p class="e4-footnote">' + escapeHtml(modeInfo.note) + '</p></section>' +
        '<aside class="e4-panel"><div class="e4-panel-head"><h2>AI 参考评分</h2></div>' + aiState + '</aside>' +
      '</div>' +
      '<section class="e4-panel"><div class="e4-panel-head"><h2>逐题失分</h2><span class="e4-meta">' + lost.length + ' 题需复核 · 共 ' + results.length + ' 题</span></div>' +
        '<div class="e4-loss-list">' + lossHtml + '</div></section>' +
      '<div class="e4-report-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>优先复习</h2><span class="e4-meta">按失分科目聚合</span></div>' + priorityHtml + '</section>' +
        '<aside class="e4-panel"><div class="e4-panel-head"><h2>下一步</h2></div>' +
          '<p class="e4-meta">用考点专项针对失分科目训练，或再做一套模拟卷检验。所有复习入口都指向真实课程图谱与考点。</p>' +
          '<div class="e4-inline-actions"><a class="e4-btn e4-btn-primary" href="' + ROUTES.papers + '">再做一套</a><a class="e4-btn" href="' + ROUTES.analysis + '">查看学情</a></div></aside>' +
      '</div></div>';
    var aiButton = target.querySelector('[data-e4-ai-score]');
    if (aiButton) aiButton.onclick = function () {
      aiButton.disabled = true; aiButton.textContent = 'AI 评分中…（真实模型调用）';
      postJson('/api/learning/space/catalog/exams/' + encodeURIComponent(paper.id) + '/ai-score', {}).then(function () {
        openReportRoute(paper.id);
      }).catch(function (error) {
        aiButton.disabled = false; aiButton.textContent = 'AI 参考评分（综合题）';
        toast(error.message || 'AI 评分失败');
      });
    };
  }

  /* ------------------------------------------------------------ 6. 学情分析 */
  function openAnalysisRoute() {
    currentRetry = openAnalysisRoute;
    var token = ++seq;
    setLoading('正在汇总真实作答与试卷记录…');
    Promise.all([
      apiGet('/api/learning/space/catalog/mastery'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [], count: 0 }; }),
      apiGet('/api/learning/space/catalog/exams')
    ]).then(function (values) {
      if (!guard(token)) return;
      state.analysis = { mastery: values[0], review: values[1], exams: values[2].exams || [] };
      renderAnalysis();
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }
  function renderAnalysis() {
    var data = state.analysis || {};
    var mastery = data.mastery || {}, review = data.review || {}, exams = data.exams || [];
    var courses = mastery.courses || [];
    var reviewList = review.questions || [];
    var submitted = exams.filter(function (exam) { return exam.status === 'submitted' && exam.score != null; });
    var running = exams.filter(function (exam) { return exam.status === 'running'; });
    var average = submitted.length ? Math.round(submitted.reduce(function (sum, exam) { return sum + number(exam.score); }, 0) / submitted.length) : null;
    var best = submitted.length ? Math.max.apply(null, submitted.map(function (exam) { return number(exam.score); })) : null;
    var attemptedTotal = courses.reduce(function (sum, course) { return sum + number(course.attempted); }, 0);
    var courseCards = SUBJECTS.map(function (subject) {
      var course = null;
      for (var i = 0; i < courses.length; i += 1) if (courses[i].name === subject.name) course = courses[i];
      if (!course) {
        return '<div class="e4-subject-card"><div class="e4-subject-top"><span>' + escapeHtml(subject.name) + '</span>' + chip('课程未发布', 'muted') + '</div>' +
          '<p class="e4-meta">暂无课程数据</p></div>';
      }
      var weak = (course.nodes || []).filter(function (node) { return number(node.attempted) > number(node.mastered); })
        .sort(function (a, b) { return (number(b.attempted) - number(b.mastered)) - (number(a.attempted) - number(a.mastered)); }).slice(0, 4);
      return '<div class="e4-subject-card"><div class="e4-subject-top"><span>' + escapeHtml(subject.name) + '</span>' +
        '<span class="e4-meta">' + (course.attempted ? '正确率 ' + Math.round(number(course.accuracy) * 100) + '%' : '未学习') + '</span></div>' +
        progressBar(pct(course.attempted, course.questionCount)) +
        '<p class="e4-meta">已答 ' + number(course.attempted) + ' / ' + number(course.questionCount) + ' 题 · 掌握 ' + number(course.mastered) + ' 题</p>' +
        (weak.length ? '<div class="e4-weak-list">' + weak.map(function (node) {
          return '<a class="e4-weak-row" href="#space/exam408/special/' + encodeURIComponent(subject.id) + '/' + encodeURIComponent(node.nodeId) + '">' +
            '<span>' + escapeHtml(node.title) + '</span><small>已答 ' + number(node.attempted) + ' · 掌握 ' + number(node.mastered) + '</small></a>';
        }).join('') + '</div>' : '<p class="e4-meta e4-weak-empty">暂无待巩固考点。</p>') +
        '<div class="e4-subject-links"><a class="e4-list-link" href="#space/learn/' + encodeURIComponent(subject.id) + '/graph">知识图谱</a>' +
        '<a class="e4-list-link" href="' + ROUTES.special + '/' + encodeURIComponent(subject.id) + '">专项练习</a></div></div>';
    }).join('');
    var examRows = exams.slice(0, 6);
    var examHtml = examRows.length ? '<ul class="e4-list">' + examRows.map(function (exam) {
      var action = exam.status === 'submitted' ? '查看报告' : (exam.status === 'running' ? '继续考试' : '进入考试');
      var href = exam.status === 'submitted' ? '#space/exam408/report/' + encodeURIComponent(exam.id) : '#space/exam408/paper/' + encodeURIComponent(exam.id);
      var score = exam.score != null ? '得分 ' + number(exam.score) + ' / ' + number(exam.total_score) : paperStatusLabel(exam.status);
      return '<li class="e4-list-row"><div class="e4-list-main"><span class="e4-list-title">' + (exam.mode === 'ai_original' ? 'AI 原创卷' : '标准模拟卷') + ' · ' + escapeHtml(shortId(exam.id)) + '</span>' +
        '<span class="e4-meta">' + escapeHtml(score) + ' · ' + escapeHtml(fmtDateTime(exam.submitted_at || exam.created_at)) + '</span></div>' +
        '<a class="e4-list-link" href="' + href + '">' + action + '</a></li>';
    }).join('') + '</ul>' : emptyState('event_note', '还没有考试记录', '完成一次模拟考试后，这里会显示真实成绩。', '<a class="e4-btn e4-btn-primary" href="' + ROUTES.papers + '">去模拟考试</a>');
    var reviewHtml = reviewList.length ? '<div class="e4-review-list">' + reviewList.slice(0, 10).map(function (item) {
      var subject = item.courseId ? subjectByCourse(item.courseId) : courseBySubject(item.subject || '');
      var href = item.nodeId && item.courseId ? '#space/exam408/special/' + encodeURIComponent(item.courseId) + '/' + encodeURIComponent(item.nodeId) : (subject ? ROUTES.special + '/' + encodeURIComponent(subject.id) : ROUTES.special);
      return '<div class="e4-review-row"><div class="e4-review-main"><span class="e4-list-title">' + escapeHtml(item.nodeTitle || item.topic || '待巩固题') + '</span>' +
        '<span class="e4-meta">' + escapeHtml(subject ? subject.name : '408 题池') + ' · 错 ' + number(item.wrongCount) + ' 次 · 最近 ' + escapeHtml(fmtDate(item.lastAttempt && item.lastAttempt.createdAt)) + '</span>' +
        '<span class="e4-review-prompt">' + escapeHtml(String(item.prompt || '').slice(0, 110)) + (String(item.prompt || '').length > 110 ? '…' : '') + '</span></div>' +
        '<a class="e4-list-link" href="' + href + '">去巩固</a></div>';
    }).join('') + '</div>' : emptyState('task_alt', '暂无待巩固错题', '完成练习或考试后，答错的题会在这里按真实记录汇总。', '<a class="e4-btn" href="' + ROUTES.special + '">去考点专项</a>');
    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'LEARNING DIAGNOSIS · REAL DATA',
        title: '备考学情分析',
        back: { href: ROUTES.home, label: '备考中心' },
        sub: '只汇总真实作答、试卷与待巩固错题；未学习显示未学习，不生成虚构 AI 诊断。',
        actions: linkButton(ROUTES.papers, '开始模拟') + linkButton(ROUTES.special, '考点专项')
      }) +
      '<div class="e4-metrics">' +
        metric('已交卷', submitted.length + ' 次', '真实判分报告', 'ok') +
        metric('平均分', average == null ? '—' : average + ' 分', submitted.length ? '最高 ' + best + ' 分' : '暂无交卷记录', 'violet') +
        metric('累计已答', attemptedTotal + ' 题', '课程题真实作答记录', 'blue') +
        metric('待巩固错题', reviewList.length + ' 道', '最近一次作答未掌握', 'red') +
      '</div>' +
      '<section class="e4-panel"><div class="e4-panel-head"><h2>四科画像</h2><span class="e4-meta">按课程与考点统计，未作答不预填</span></div>' +
        '<div class="e4-subject-grid">' + courseCards + '</div></section>' +
      '<div class="e4-analysis-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>最近考试</h2><a class="e4-list-link" href="' + ROUTES.papers + '">全部</a></div>' + examHtml +
          (running.length ? '<p class="e4-footnote">' + running.length + ' 套考试进行中，服务器计时仍在继续。</p>' : '') + '</section>' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>待巩固错题</h2><span class="e4-meta">按最近一次作答</span></div>' + reviewHtml + '</section>' +
      '</div>' +
      '<section class="e4-panel e4-note-panel"><div class="e4-panel-head"><h2>口径说明</h2></div>' +
        '<p>掌握 = 最近一次作答满分；正确率 = 已评分且答对的题目 / 已作答题数。408 题池与课程题分开统计，考试与专项记录分别计入。</p>' +
        '<p class="e4-meta">AI 诊断 / 自动归因未接入：本页不生成模型结论，也不推测未作答考点的水平。</p></section></div>';
  }

  root.XueyaExam408 = { mount: mount, unmount: unmount };
})(typeof globalThis !== 'undefined' ? globalThis : this);
