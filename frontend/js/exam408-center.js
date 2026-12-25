/* R3 408 / 考试域 UI（exam408-center.js）
 * 五个主视图：备考中心（四入口）、历年真题（年份二级）、考点专项、模拟考试、学情分析；
 * 加上沉浸式整卷考试与考试报告。所有数字与题目来自 catalog 真实 API，
 * 未核验/未接入的数据（真题题面、考频、收藏、AI 诊断）一律显示明确空态，不造假。
 */
(function (root) {
  'use strict';

  var rich = root.XueyaRich || null;
  var TRUSTED_HTML = '<!--xueya-trusted-html-->';
  function sanitizeTrustedHtml(html) {
    if (typeof document === 'undefined' || !document.createElement) return escapeHtml(html);
    var tpl = document.createElement('template');
    tpl.innerHTML = String(html == null ? '' : html);
    var blocked = tpl.content.querySelectorAll('script,iframe,object,embed,form,link,style,meta,base');
    for (var i = 0; i < blocked.length; i++) blocked[i].remove();
    var all = tpl.content.querySelectorAll('*');
    for (var j = 0; j < all.length; j++) {
      var attrs = Array.prototype.slice.call(all[j].attributes || []);
      for (var k = 0; k < attrs.length; k++) {
        var name = attrs[k].name.toLowerCase(), val = String(attrs[k].value || '').trim();
        if (name.indexOf('on') === 0 || ((name === 'href' || name === 'src' || name === 'xlink:href') && /^(?:javascript|vbscript|data\s*:\s*text\/html)/i.test(val))) {
          all[j].removeAttribute(attrs[k].name);
        }
      }
    }
    return tpl.innerHTML;
  }
  function trustedHtml(value) {
    var text = String(value == null ? '' : value);
    return text.indexOf(TRUSTED_HTML) === 0 ? sanitizeTrustedHtml(text.slice(TRUSTED_HTML.length)) : null;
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

  var subjectMeta = {
    '数据结构': { icon: 'account_tree', tone: 'blue' },
    '计算机组成原理': { icon: 'developer_board', tone: 'violet' },
    '操作系统': { icon: 'terminal', tone: 'cyan' },
    '计算机网络': { icon: 'public', tone: 'green' }
  };
  var SUBJECTS = [
    { id: 'course-data-structures', name: '数据结构', abbr: 'DS' },
    { id: 'course-computer-organization', name: '计算机组成原理', abbr: 'CO' },
    { id: 'course-operating-system', name: '操作系统', abbr: 'OS' },
    { id: 'course-computer-network', name: '计算机网络', abbr: 'CN' }
  ];
  var ROUTES = {
    home: '#space/exam408',
    years: '#space/exam408/years',
    pastRecords: '#space/exam408/years/records',
    special: '#space/exam408/special',
    papers: '#space/exam408/papers',
    analysis: '#space/exam408/analysis'
  };
  var TYPE_LABEL = { single: '单项选择', multiple: '多项选择', boolean: '判断', fill: '填空', short: '综合应用', comprehensive: '综合应用' };
  var REVIEW_CAUSE_LABEL = { concept: '概念不清', careless: '审题粗心', method: '方法不当', calculation: '计算失误', other: '其他原因' };
  var REVIEW_STATUS_LABEL = { due: '待回访', scheduled: '已排期', pending: '待判定', mastered: '已掌握' };

  var target = null, mounted = false, seq = 0;
  var state = {
    home: null,
    special: {
      courses: null, mastery: null, review: null, courseId: '', nodeId: '',
      graph: null, questions: [], typeFilter: '', questionIndex: 0,
      detail: null, detailId: '', detailLoading: '', detailError: '',
      result: null, resultQuestionId: '', reviewItem: null,
      favorites: [], favoriteAvailable: true, favoriting: false, indexStats: null,
      chapterId: "", view: "guide", expanded: true, treeOpen: true,
      plan: null, planError: '', attemptId: '', selectedCause: '', causeNote: '',
      diagnosisSaving: false, diagnosisSaved: false, diagnosisError: '',
      variants: [], variantsLoading: false, variantError: '', reviewTarget: null, variant: null,
      rounds: {}, drafts: {}, focus: false
    },
    papers: {
      exams: null, templates: null, gaps: null, creating: false, error: '',
      library: [], standardTasks: [], nextStandardName: '', pendingStandard: null,
      ai: {
        requests: [], unavailable: false, error: '', createError: '', actionError: '',
        creating: false, selectedId: '', detail: null, detailError: '',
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
      '</div>' + (options.quote ? '<blockquote class="ccv-practice-quote" lang="en">“' + escapeHtml(options.quote) + '”</blockquote>' : '') + actions + '</div></header>';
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
    clearDrillEffects();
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
    if (name === 'years') {
      if (tail[1] === 'records') openPastRecords();
      else if (tail[1]) openYearRoute(tail[1], tail[2], tail[3] && decodeURIComponent(tail[3]));
      else openYearsRoute();
      return;
    }
    if (name === 'special') { openSpecialRoute(tail[1] ? decodeURIComponent(tail[1]) : '', tail[2] ? decodeURIComponent(tail[2]) : ''); return; }
    if (name === 'papers') { openPapersRoute(); return; }
    if (name === 'analysis') { openAnalysisRoute(); return; }
    openHomeRoute();
  }
  function unmount() {
    clearDrillEffects();
    mounted = false; seq += 1;
    stopAiPolling();
    if (state.exam.timer) { clearInterval(state.exam.timer); state.exam.timer = null; }
    if (state.exam.saveTimer) { clearTimeout(state.exam.saveTimer); state.exam.saveTimer = null; }
    if (state.exam.paper && state.exam.dirty && !state.exam.expired && !state.exam.submitting) {
      flushDraftKeepalive();
    }
    leaveSitting();
    state.special.focus = false;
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

    target.querySelectorAll('.e4-wb-resume, .e4-countdown-card').forEach(function (card) {
      card.addEventListener('pointermove', function (event) {
        var rect = card.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        card.style.setProperty('--spot-x', (event.clientX - rect.left).toFixed(1) + 'px');
        card.style.setProperty('--spot-y', (event.clientY - rect.top).toFixed(1) + 'px');
      });
    });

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
  var PAST_PAPERS = '/api/learning/space/catalog/past-papers';
  function pastRoute(year, view, id) {
    return ROUTES.years + '/' + encodeURIComponent(year) + (view ? '/' + view : '') + (id ? '/' + encodeURIComponent(id) : '');
  }
  function examListRoute(paper) {
    return paper.mode === 'past_exam' ? ROUTES.pastRecords : ROUTES.papers;
  }
  function reportRoute(paper) {
    return paper.mode === 'past_exam' ? pastRoute(paper.exam_year, 'review', paper.id) :
      '#space/exam408/report/' + encodeURIComponent(paper.id);
  }
  // Paint the distant stars once. Only the few foreground stars twinkle via CSS.
  function paintPastSky(canvas) {
    var ctx = canvas.getContext('2d');
    if (!ctx) return;
    var seed = 408;
    function random() {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    }
    function glow(x, y, size, color) {
      var light = ctx.createRadialGradient(x, y, 0, x, y, size);
      light.addColorStop(0, color);
      light.addColorStop(1, 'transparent');
      ctx.fillStyle = light;
      ctx.fillRect(x - size, y - size, size * 2, size * 2);
    }
    var colors = ['#fff', '#ccc', '#eee', '#ddd'];
    ctx.globalCompositeOperation = 'lighter';
    for (var i = 0; i < 2300; i++) {
      var x = random() * canvas.width;
      var y = random() * canvas.height;
      // Concentrate fine dust along a curved band that crosses the top of the fan.
      var dust = i < 1250;
      if (dust) {
        y = 420 - x * .19 + 85 * Math.cos(x / 245) + (random() + random() - 1) * 220;
        if (i < 145) glow(x, y, 36 + random() * 120, '#ffffff05');
      }
      var radius = dust ? .35 + random() * .65 : .5 + Math.pow(random(), 5) * 1.65;
      if (radius > 1.8) glow(x, y, 12, '#ffffff48');
      ctx.globalAlpha = (dust ? .16 : .35) + random() * .54;
      ctx.fillStyle = colors[Math.floor(random() * colors.length)];
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
    }
  }

  function openYearsRoute(initialYear) {
    currentRetry = function () { openYearsRoute(initialYear); };
    var token = ++seq;
    setLoading('正在读取历年真题…');
    apiGet(PAST_PAPERS).then(function (value) {
      if (!guard(token)) return;
      var years = Array.from(new Set(value.papers.filter(function (item) {
        return item.questionCount && /^\d{4}$/.test(item.year);
      }).map(function (item) { return Number(item.year); }))).sort(function (a, b) { return a - b; });
      var sub = years.length ? years[0] + ' — ' + years[years.length - 1] + ' 年 · 共 ' + years.length + ' 套试卷' : '暂无真题';
      var sheets = [
        { key: 'train', icon: 'timer', title: '整套练习', code: 'FULL EXAM', description: '按考试时间完成整张试卷' },
        { key: 'practice', icon: 'edit_note', title: '逐题查看', code: 'BY QUESTION', description: '按科目和题号选题作答' },
        { key: 'history', icon: 'history', title: '做题记录', code: 'ARCHIVE LOG', description: '继续做题或回顾已交试卷' }
      ];
      var tabs = sheets.map(function (sheet, index) {
        return `<button type="button" data-e4-select="${sheet.key}">${pad2(index + 1)} ${sheet.title}</button>`;
      }).join('');
      var range = years.length ? years[0] + ' — ' + years[years.length - 1] : '';
      target.innerHTML = `<div class="e4-root e4-past-hub e4-archive">
        ${pageHead({ title: '历年真题', sub: sub, back: { href: ROUTES.home, label: '备考中心' }, actions: tabs })}
        <section class="e4-desk" aria-label="真题练习方式">
          <div class="e4-sky" aria-hidden="true">
            <canvas width="2000" height="1000"></canvas>
            <i></i><i></i><i></i><i></i><i></i><i></i>
          </div>
          <div class="e4-archive-stamp">408 ARCHIVE · ${range}</div>
          <div class="e4-past-menu">${sheets.map(function (sheet, index) {
            var action = '进入' + sheet.title + '<span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span>';
            return `<article class="e4-fan-sheet" data-sheet="${sheet.key}">
              <button type="button" class="e4-sheet-face" data-e4-select="${sheet.key}" aria-label="抽出${sheet.title}">
                <span class="e4-sheet-top">SHEET ${pad2(index + 1)} · ${sheet.code}
                  <span class="material-symbols-outlined" aria-hidden="true">${sheet.icon}</span>
                </span>
                <strong>${sheet.title}</strong>
                <span class="e4-sheet-desc">${sheet.description}</span>
                <span class="e4-sheet-stats"></span>
              </button>
              ${sheet.key === 'history' ? `<a class="e4-sheet-enter" href="${ROUTES.pastRecords}">${action}</a>` :
                `<button type="button" class="e4-sheet-enter" data-e4-picker="${sheet.key}" aria-haspopup="dialog"${years.length ? '' : ' disabled'}>${action}</button>`}
            </article>`;
          }).join('')}</div>
        </section></div>`;

      var desk = target.querySelector('.e4-desk');
      paintPastSky(desk.querySelector('.e4-sky canvas'));
      var controls = target.querySelectorAll('[data-e4-select]');
      function selectSheet(key) {
        desk.dataset.active = key;
        controls.forEach(function (control) {
          control.setAttribute('aria-pressed', String(control.dataset.e4Select === key));
        });
      }
      controls.forEach(function (control) {
        control.onclick = function () { selectSheet(control.dataset.e4Select); };
      });
      selectSheet('practice');
      desk.querySelectorAll('[data-e4-picker]').forEach(function (button) {
        button.onclick = function () {
          openPastPicker(years, button.dataset.e4Picker, null, button.closest('.e4-fan-sheet'));
          selectSheet(button.dataset.e4Picker);
        };
      });

      function showStats(key, entries) {
        desk.querySelector('[data-sheet="' + key + '"] .e4-sheet-stats').innerHTML = entries.map(function (entry) {
          return `<span>${entry[0]}<b>${escapeHtml(entry[1])}</b></span>`;
        }).join('');
      }
      function paperValue(field, unit) {
        var values = new Set(value.papers.filter(function (paper) { return paper.questionCount; })
          .map(function (paper) { return number(paper[field]); }));
        var first = values.values().next().value;
        return values.size === 1 && first ? first + unit : '以试卷为准';
      }
      showStats('train', [['模拟限时', paperValue('durationMinutes', ' MIN')], ['试卷总分', paperValue('totalScore', ' PTS')],
        ['覆盖年份', years.length + ' 套真题']]);
      showStats('practice', [['四大科目', 'DS / CO / OS / CN'], ['题型筛选', '选择 + 综合应用'], ['作答方式', '逐题提交']]);
      apiGet(PAST_PAPERS + '/records').then(function (data) {
        if (!guard(token)) return;
        var active = data.records.find(function (row) { return row.status === 'running' && !row.expired; });
        var done = data.records.filter(function (row) { return row.status === 'submitted'; });
        var graded = done.filter(function (row) { return row.score != null && !row.pendingPoints; }).slice(0, 5);
        var sum = graded.reduce(function (total, row) { return total + number(row.score); }, 0);
        showStats('history', [['最近进行', active ? active.year + ' 年真题' : '暂无'],
          ['已交试卷', done.length + ' 次'], ['近期均分', graded.length ? Math.round(sum / graded.length) + ' 分' : '—']]);
      }).catch(function () {
        if (guard(token)) showStats('history', [['记录概览', '暂时无法读取']]);
      });
      if (initialYear) {
        replaceHash(ROUTES.years.slice(1));
        if (years.includes(Number(initialYear))) openPastPicker(years, 'year', initialYear);
      }
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }

  function pastAction(icon, title) {
    return `<span class="material-symbols-outlined" aria-hidden="true">${icon}</span>
      <strong>${title}</strong><span class="material-symbols-outlined" aria-hidden="true">arrow_forward</span>`;
  }
  // Measure the actual fan position, including hover and any unfinished sheet movement.
  function pickerOrigin(sheet, dialog) {
    var from = sheet.getBoundingClientRect();
    var to = dialog.getBoundingClientRect();
    var dx = from.left + from.width / 2 - to.left - to.width / 2;
    var dy = from.top + from.height / 2 - to.top - to.height / 2;
    var matrix = new DOMMatrixReadOnly(getComputedStyle(sheet).transform);
    var angle = Math.atan2(matrix.b, matrix.a);
    var scale = .72 * Math.min(from.width / to.width, from.height / to.height, 1);
    return { transform: `translate(${dx}px, ${dy}px) rotate(${angle}rad) scale(${scale})`, opacity: 0 };
  }

  function openPastPicker(years, mode, year, sheet) {
    var token = seq;
    var dialog = document.createElement('dialog');
    var title = year ? year + ' 年真题' : mode === 'train' ? '整套练习' : '逐题查看';
    dialog.className = 'e4-past-picker';
    dialog.setAttribute('aria-labelledby', 'e4-picker-title');
    var choices = year ? `<div class="e4-past-actions">
      <button type="button" data-e4-start-past="${year}">${pastAction('timer', '整套练习')}</button>
      <a href="${pastRoute(year, 'practice')}">${pastAction('edit_note', '逐题查看')}</a></div>` :
      `<div class="e4-picker-years">${years.slice().reverse().map(function (value) {
        return mode === 'train' ? `<button type="button" data-e4-start-past="${value}">${value} 年</button>` :
          `<a href="${pastRoute(value, 'practice')}">${value} 年</a>`;
      }).join('')}</div>`;
    dialog.innerHTML = `<header><h2 id="e4-picker-title">${title}</h2>
      <button type="button" data-e4-picker-close aria-label="关闭"><span class="material-symbols-outlined" aria-hidden="true">close</span></button></header>
      ${year ? '' : '<p>选择试卷年份</p>'}${choices}
      <div role="status"></div>`;
    target.querySelector('.e4-past-hub').appendChild(dialog);
    var status = dialog.querySelector('[role="status"]');
    var close = dialog.querySelector('[data-e4-picker-close]');
    var opening;
    function motionEnabled() {
      return sheet && sheet.isConnected && dialog.animate && root.DOMMatrixReadOnly &&
        document.documentElement.dataset.motion !== 'reduce' && !root.matchMedia('(prefers-reduced-motion: reduce)').matches;
    }
    function dismiss() {
      if (close.disabled) return;
      if (!opening || !motionEnabled()) { dialog.close(); return; }
      close.disabled = true;
      dialog.querySelector('.e4-picker-years').inert = true;
      var style = getComputedStyle(dialog);
      var current = { transform: style.transform, opacity: style.opacity };
      opening.cancel();
      dialog.classList.add('is-closing');
      var closing = dialog.animate([current, pickerOrigin(sheet, dialog)], {
        duration: 225, easing: 'cubic-bezier(.45, 0, .75, .38)', fill: 'forwards'
      });
      closing.onfinish = function () { dialog.close(); };
    }
    close.onclick = dismiss;
    dialog.onclose = function () { dialog.remove(); };
    dialog.oncancel = function (event) { event.preventDefault(); dismiss(); };
    dialog.querySelectorAll('a').forEach(function (link) {
      link.onclick = function () { dialog.close(); };
    });
    dialog.querySelectorAll('[data-e4-start-past]').forEach(function (button) {
      button.onclick = async function () {
        var selectedYear = button.dataset.e4StartPast;
        var path = PAST_PAPERS + '/' + selectedYear;
        var options = dialog.querySelector('.e4-picker-years, .e4-past-actions');
        if (close.disabled) return;
        options.inert = true;
        close.disabled = true;
        status.textContent = '正在打开 ' + selectedYear + ' 年真题…';
        try {
          var history = await apiGet(path + '/records');
          if (!guard(token)) return;
          var active = history.records.find(function (row) { return row.status === 'running' && !row.expired; });
          var paper = active || (await postJson(path + '/start', {})).paper;
          if (!guard(token)) return;
          dialog.close();
          location.hash = pastRoute(selectedYear, 'train', paper.id);
        } catch (error) {
          if (!guard(token)) return;
          status.textContent = '试卷打开失败，请重试。';
          options.inert = false;
          close.disabled = false;
          button.focus();
        }
      };
    });
    if (sheet) dialog.style.setProperty('--binding', getComputedStyle(sheet).getPropertyValue('--binding'));
    dialog.showModal();
    if (motionEnabled()) {
      opening = dialog.animate([
        { ...pickerOrigin(sheet, dialog), easing: 'cubic-bezier(.2, .72, .24, 1)' },
        { opacity: 1, offset: .35 },
        { transform: 'translate(0, -4px) rotate(0rad) scale(1.016)', offset: .76, easing: 'ease-in-out' },
        { transform: 'none', opacity: 1 }
      ], { duration: 435 });
    }
  }

  function trashIcon() {
    return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
      <path d="M3 6h18M9 6V3h6v3M5.5 6l1 13a2 2 0 0 0 2 2h7a2 2 0 0 0 2-2l1-13M10 10v7m4-7v7"/>
    </svg>`;
  }

  function openPastRecords() {
    currentRetry = openPastRecords;
    var token = ++seq;
    setLoading('正在读取做题记录…');
    apiGet(PAST_PAPERS + '/records').then(function (value) {
      if (!guard(token)) return;
      var rows = value.records.map(function (row) {
        var done = row.status === 'submitted';
        var score = row.score == null ? '暂无成绩' : number(row.score) + ' / ' + number(row.totalScore) + ' 分';
        if (row.pendingPoints) score += ' · 待评 ' + number(row.pendingPoints) + ' 分';
        var label = done ? '试题回顾' : row.expired ? '去交卷' : '继续做题';
        var duration = done && row.secondsUsed != null ? '<small>用时 ' + fmtClock(row.secondsUsed) + '</small>' : '';
        return `<li><a href="${pastRoute(row.year, done ? 'review' : 'train', row.id)}">
          <strong>${escapeHtml(row.year)} 年真题</strong>
          <time>${escapeHtml(fmtDateTime(row.date))}${duration}</time>
          ${chip(done ? '已完成' : row.expired ? '已到时' : '进行中', done ? 'ok' : 'warn')}
          <span class="e4-past-score">${done ? score : '—'}</span>
          <span class="e4-past-go">${label}<span class="material-symbols-outlined" aria-hidden="true">chevron_right</span></span>
        </a><button type="button" class="e4-trash" data-e4-record-delete title="删除记录"
          aria-label="删除 ${escapeHtml(row.year)} 年真题 ${escapeHtml(fmtDateTime(row.date))} 的记录">${trashIcon()}</button></li>`;
      }).join('');
      target.innerHTML = `<div class="e4-root e4-past-hub e4-past-history">
        ${pageHead({ title: '做题记录', back: { href: ROUTES.years, label: '返回历年真题' } })}
        <section class="e4-panel e4-records" aria-label="整套练习记录">
          ${rows ? `<div class="e4-record-head"><span>真题年份</span><span>做题时间</span><span>状态</span><span>成绩</span><span>操作</span></div>
            <ol>${rows}</ol>` : emptyState('history', '暂无整套练习记录', '开始整套练习后，可以在这里继续做题或回顾试卷。', linkButton(ROUTES.years, '选择试卷'))}
        </section></div>`;
      target.querySelectorAll('[data-e4-record-delete]').forEach(function (button, index) {
        var row = value.records[index];
        button.onclick = async function () {
          var message = '删除 ' + row.year + ' 年真题在 ' + fmtDateTime(row.date) + ' 的做题记录？';
          if (row.status === 'running') message += '删除后将无法继续本次作答。';
          if (!root.confirm(message)) return;
          var item = button.closest('li');
          item.inert = true;
          try {
            await api(PAST_PAPERS + '/records/' + encodeURIComponent(row.id), { method: 'DELETE' });
            if (!guard(token)) return;
            var next = item.nextElementSibling || item.previousElementSibling;
            item.remove();
            if (next) next.querySelector('a').focus({ preventScroll: true });
            else openPastRecords();
          } catch (error) {
            if (!guard(token)) return;
            item.inert = false;
            button.focus();
            toast('删除记录失败，请重试');
          }
        };
      });
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }

  function openYearRoute(year, view, id) {
    if (!/^\d{4}$/.test(year)) { openYearsRoute(); return; }
    if (view === 'train' && id) { openPaperRoute(id, year); return; }
    if (view === 'review' && id) { openReportRoute(id, year); return; }
    if (view !== 'practice') { openYearsRoute(year); return; }
    currentRetry = function () { openYearRoute(year, view); };
    var token = ++seq;
    var path = PAST_PAPERS + '/' + year;
    setLoading('正在读取 ' + year + ' 年真题…');
    Promise.all([apiGet(path + '/records'), apiGet(path)]).then(function (values) {
      if (guard(token)) renderPastPractice(year, values[1].questions, new Set(values[0].practicedIds));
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
  function renderPastPractice(year, questions, practiced) {
    var groups = SUBJECTS.map(function (subject) {
      return questions.filter(function (item) { return item.body.subject === subject.name; });
    });
    var selected = Math.max(0, groups.findIndex(function (group) { return group.length > 0; }));
    var current = groups[selected][0], openType = '', expanded = true;
    var panels = new Map();

    target.innerHTML = `<div class="e4-root">
      ${pageHead({ title: year + ' 年真题 · 逐题查看', back: { href: ROUTES.years, label: '返回历年真题' } })}
      <div class="e4-past-practice">
        <aside class="e4-panel e4-past-nav" aria-label="真题题号导航">
          <div class="e4-panel-head"><h2>答题卡</h2><span data-e4-past-total></span></div>
          <div data-e4-past-progress></div>
          <button type="button" class="e4-btn e4-past-nav-toggle" aria-expanded="false" aria-controls="e4-past-groups">选题</button>
          <div id="e4-past-groups"></div>
        </aside>
        <section class="e4-panel e4-past-main" aria-label="当前题目"></section>
      </div></div>`;

    var nav = target.querySelector('#e4-past-groups');
    var total = target.querySelector('[data-e4-past-total]');
    var progress = target.querySelector('[data-e4-past-progress]');
    var navToggle = target.querySelector('.e4-past-nav-toggle');
    var main = target.querySelector('.e4-past-main');

    function completed(items) {
      return items.filter(function (item) { return practiced.has(item.questionId); }).length;
    }

    function drawNav() {
      var focusId = nav.contains(document.activeElement) ? document.activeElement.id : '';
      var done = completed(questions);
      total.textContent = done + ' / ' + questions.length + ' 题';
      progress.innerHTML = progressBar(pct(done, questions.length));
      nav.innerHTML = SUBJECTS.map(function (subject, index) {
        var group = groups[index];
        var open = index === selected && expanded;
        var types = Array.from(new Set(group.map(function (item) { return item.body.type; })));
        return `<div class="e4-past-group ${index === selected ? 'is-current' : ''}">
          <button type="button" id="e4-past-subject-${index}" data-e4-subject="${index}" aria-expanded="${open}" aria-controls="e4-past-types-${index}">
            ${subject.name}<small>${completed(group)}/${group.length}</small>
            <span class="material-symbols-outlined" aria-hidden="true">${open ? 'expand_less' : 'expand_more'}</span>
          </button>
          <div id="e4-past-types-${index}"${open ? '' : ' hidden'}>${open ? types.map(function (type, typeIndex) {
            var subset = group.filter(function (item) { return item.body.type === type; });
            var typeOpen = openType === type;
            var id = 'e4-past-type-' + index + '-' + typeIndex;
            return `<button type="button" id="${id}" data-e4-type="${escapeHtml(type)}" aria-expanded="${typeOpen}" aria-controls="${id}-numbers">
              ${escapeHtml(typeLabel(type))}题<small>${completed(subset)}/${subset.length}</small>
              <span class="material-symbols-outlined" aria-hidden="true">${typeOpen ? 'expand_less' : 'expand_more'}</span></button>
              <div id="${id}-numbers" class="e4-past-numbers"${typeOpen ? '' : ' hidden'}>${typeOpen ? subset.map(function (item) {
                var answered = practiced.has(item.questionId);
                return `<button type="button" id="e4-past-number-${item.position}" data-e4-position="${item.position}"
                  aria-label="第 ${item.position} 题${answered ? '，已作答' : ''}" ${item === current ? 'aria-current="true"' : ''}
                  class="${answered ? 'is-answered' : ''}">${item.position}</button>`;
              }).join('') : ''}</div>`;
          }).join('') : ''}</div>
        </div>`;
      }).join('');
      var focused = focusId && document.getElementById(focusId);
      if (focused) focused.focus({ preventScroll: true });
    }

    function showQuestion(item) {
      current = item;
      if (!item) { main.innerHTML = '<p>该科目暂无题目</p>'; return; }
      if (!panels.has(item)) panels.set(item, createPastQuestion(item, function () {
        practiced.add(item.questionId);
        drawNav();
      }));
      var panel = panels.get(item);
      if (main.firstElementChild !== panel) main.replaceChildren(panel);
    }

    navToggle.onclick = function () {
      navToggle.setAttribute('aria-expanded', navToggle.getAttribute('aria-expanded') === 'false');
    };
    nav.onclick = function (event) {
      var button = event.target.closest('button');
      if (!button) return;
      var data = button.dataset;
      if (data.e4Subject !== undefined) {
        var index = Number(data.e4Subject);
        if (index !== selected) {
          selected = index;
          expanded = true;
          openType = '';
          showQuestion(groups[selected][0]);
        } else {
          expanded = !expanded;
        }
      } else if (data.e4Type !== undefined) {
        openType = openType === data.e4Type ? '' : data.e4Type;
      } else if (data.e4Position !== undefined) {
        showQuestion(groups[selected].find(function (item) { return item.position === Number(data.e4Position); }));
        if (navToggle.getClientRects().length) {
          navToggle.setAttribute('aria-expanded', 'false');
          main.querySelector('h2').focus({ preventScroll: true });
        }
        main.querySelector('h2').scrollIntoView({ block: 'nearest' });
      }
      drawNav();
    };
    showQuestion(current);
    drawNav();
  }

  function createPastQuestion(item, onSubmitted) {
    var body = item.body, single = body.type === 'single', token = seq;
    var panel = document.createElement('form');
    panel.className = 'e4-past-question';
    var options = single ? (body.options || []).map(function (text, index) {
      return `<label class="e4-option"><input type="radio" name="e4-past-answer" value="${index}">
        <span class="e4-option-key">${String.fromCharCode(65 + index)}</span><span class="e4-option-text">${inlineText(text)}</span></label>`;
    }).join('') : '<textarea class="e4-textarea" rows="6" maxlength="10000" aria-label="你的作答" placeholder="写下你的解题过程和答案"></textarea>';
    panel.innerHTML = `<header class="e4-past-question-head">
      <h2 tabindex="-1">第 ${item.position} 题</h2>
      <span class="e4-meta">${escapeHtml(body.subject)} · ${escapeHtml(typeLabel(body.type))}题 · ${number(item.points)} 分</span></header>
      <div class="e4-q-prompt">${proseHtml(body.prompt)}</div>
      <div class="e4-options">${options}</div>
      <div class="e4-past-question-actions">
        <button type="submit" class="e4-btn e4-btn-primary" data-e4-past-submit>提交答案</button>
        <button type="button" class="e4-btn" data-e4-past-reset hidden>重新作答</button>
      </div>
      <div data-e4-past-feedback role="status"></div>`;
    var operation = '', previous;
    var feedback = panel.querySelector('[data-e4-past-feedback]');
    var button = panel.querySelector('[data-e4-past-submit]');
    var reset = panel.querySelector('[data-e4-past-reset]');
    var fields = panel.querySelectorAll('input,textarea');
    reset.onclick = function () {
      panel.reset();
      operation = '';
      previous = undefined;
      feedback.textContent = '';
      fields.forEach(function (field) { field.disabled = false; });
      button.disabled = false;
      button.textContent = '提交答案';
      reset.hidden = true;
      fields[0].focus();
    };
    panel.onsubmit = async function (event) {
      event.preventDefault();
      if (button.disabled) return;
      var input = panel.querySelector(single ? 'input:checked' : 'textarea');
      if (!input || !input.value.trim()) { feedback.textContent = single ? '请先选择一个选项' : '请先填写答案'; return; }
      var answer = single ? Number(input.value) : input.value.trim();
      if (previous !== answer) { operation = 'pastp-' + uuid(); previous = answer; }
      button.disabled = true;
      button.textContent = '提交中…';
      feedback.textContent = '';
      fields.forEach(function (field) { field.disabled = true; });
      try {
        var result = await postJson('/api/learning/space/catalog/attempts', {
          questionId: item.questionId, questionVersion: item.questionVersion, scene: 'exam408', answer: answer, operationId: operation
        });
        var grade = result.attempt.evidence.result;
        if (!guard(token)) return;
        var correct = grade.correct === true || grade.status === 'correct';
        var message = single ? (correct ? '回答正确' : '回答错误') : '答案已保存，综合题待评';
        feedback.innerHTML = `<div class="e4-feedback ${single ? (correct ? 'is-good' : 'is-bad') : ''}">
          <strong>${message}</strong>
          ${single && grade.correctAnswer != null ? '<p>参考答案：' + String.fromCharCode(65 + Number(grade.correctAnswer)) + '</p>' : ''}
          ${grade.explanation ? proseHtml(grade.explanation) : ''}</div>`;
        button.textContent = '已提交';
        reset.hidden = false;
        onSubmitted();
      } catch (error) {
        if (!guard(token)) return;
        fields.forEach(function (field) { field.disabled = false; });
        button.disabled = false;
        button.textContent = '重新提交';
        feedback.textContent = error.message === 'EXAM_ANSWER_FORBIDDEN' ? '本题正在整套训练中，请先交卷。' : error.message || '提交失败';
      }
      if (panel.isConnected) feedback.scrollIntoView({ block: 'nearest' });
    };
    return panel;
  }
  /* ------------------------------------------------------------ 3. 考点专项 */
  var DRILL_TOPICS = {
    DS: '线性表、树与图、查找与排序',
    CO: '数据表示、存储系统、指令与处理器',
    OS: '进程与线程、内存管理、文件系统',
    CN: '物理层、数据链路层、网络层与传输层'
  };
  var LAST_SPECIAL_COURSE_KEY = 'xueya.e4.lastSpecialCourse';
  function getLastSpecialCourseId() {
    try {
      var v = localStorage.getItem(LAST_SPECIAL_COURSE_KEY) || '';
      return subjectByCourse(v) ? v : '';
    } catch (e) { return ''; }
  }
  function setLastSpecialCourseId(courseId) {
    if (!subjectByCourse(courseId)) return;
    try { localStorage.setItem(LAST_SPECIAL_COURSE_KEY, courseId); } catch (e) {}
  }
  var DRILL_BOOK_COVER = {
    DS: 'assets/exam408/cover-ds.webp?v=2',
    CO: 'assets/exam408/cover-co.webp?v=2',
    OS: 'assets/exam408/cover-os.webp?v=2',
    CN: 'assets/exam408/cover-cn.webp?v=2'
  };
  var DRILL_HERO_ART = {
    DS: 'assets/exam408/ds-hero.webp',
    CO: 'assets/exam408/co-hero.webp',
    OS: 'assets/exam408/os-hero.webp',
    CN: 'assets/exam408/cn-hero.webp'
  };
  function drillBookHtml(abbr, isHero) {
    var src = DRILL_BOOK_COVER[abbr] || DRILL_BOOK_COVER.DS;
    return '<div class="e4-3d-book-stage' + (isHero ? ' is-hero' : '') + '" aria-hidden="true">' +
      '<div class="e4-3d-book">' +
        '<div class="e4-3d-back"></div>' +
        '<div class="e4-3d-spine"></div>' +
        '<div class="e4-3d-pages"></div>' +
        '<div class="e4-3d-top"></div>' +
        '<div class="e4-3d-cover"><img src="' + src + '" alt=""></div>' +
      '</div>' +
    '</div>';
  }
  function drillSegBar(done, total, count, label) {
    var segs = count || 10;
    var exact = total > 0 ? Math.max(0, Math.min(segs, (Number(done) || 0) / Number(total) * segs)) : 0;
    var html = '<div class="e4-drill-segs" role="progressbar" aria-label="' + escapeHtml(label || '练习进度') + '" aria-valuemin="0" aria-valuemax="' + (total || 0) + '" aria-valuenow="' + (done || 0) + '">';
    for (var i = 0; i < segs; i += 1) {
      var fill = Math.max(0, Math.min(1, exact - i));
      html += '<span class="e4-drill-seg"><i style="width:' + Math.round(fill * 100) + '%"></i></span>';
    }
    return html + '</div>';
  }
  function drillChapterIcon(title) {
    var t = String(title || '');
    if (/树|二叉/.test(t)) return 'account_tree';
    if (/图|网络|拓扑/.test(t)) return 'hub';
    if (/查找|排序|检索/.test(t)) return 'sort';
    if (/存储|内存|缓冲/.test(t)) return 'layers';
    if (/指令|处理器|CPU|运算/.test(t)) return 'memory';
    if (/进程|线程|调度|同步/.test(t)) return 'terminal';
    if (/文件|输入|输出|I\/O/i.test(t)) return 'folder_open';
    if (/物理|链路|传输|应用|协议/.test(t)) return 'lan';
    return 'format_list_bulleted';
  }
  function drillHubChapters(graph) {
    var nodes = (graph && graph.nodes) || [];
    return nodes.filter(function (node) { return number(node.level) === 0; }).sort(function (a, b) {
      return (number(a.sort) - number(b.sort)) || String(a.title).localeCompare(String(b.title), 'zh');
    });
  }
  function openDrillSubjects() {
    var token = ++seq;
    state.special.courseId = '';
    state.special.nodeId = '';
    state.special.detailLoading = '';
    state.special.focus = false;
    if (!state.special.hubGraphs) state.special.hubGraphs = {};
    setLoading('正在读取四科进度…');
    apiGet('/api/learning/space/catalog/mastery').then(function (mastery) {
      if (!guard(token)) return;
      var courses = mastery.courses || [];
      function courseOf(id) {
        for (var i = 0; i < courses.length; i += 1) if (courses[i].courseId === id) return courses[i];
        return null;
      }
      var activeId = state.special.hubCourseId;
      if (!subjectByCourse(activeId)) {
        var lastSaved = getLastSpecialCourseId();
        if (lastSaved) {
          activeId = lastSaved;
        } else {
          var best = null;
          SUBJECTS.forEach(function (item) {
            var row = courseOf(item.id);
            var tried = row ? number(row.attempted) : 0;
            if (!best || tried > best.tried) best = { id: item.id, tried: tried };
          });
          activeId = (best && best.tried > 0) ? best.id : SUBJECTS[0].id;
        }
        state.special.hubCourseId = activeId;
      }

      function renderHub(graphState) {
        if (!guard(token) || !target) return;
        var active = subjectByCourse(state.special.hubCourseId) || SUBJECTS[0];
        var activeRow = courseOf(active.id);
        var activeDone = activeRow ? number(activeRow.attempted) : 0;
        var activeTotal = activeRow ? number(activeRow.questionCount) : 0;
        var activePct = pct(activeDone, activeTotal);
        var activeHeroMode = 'etching';
        var activeArtHtml = '<img src="' + (DRILL_HERO_ART[active.abbr] || DRILL_HERO_ART.DS) + '" alt="">';
        var activeCta = activeDone > 0 ? '继续练习' : '开始练习';

        var chaptersExpanded = !!state.special.hubChaptersExpanded;
        var COLLAPSED_LIMIT = 4;
        var chaptersHtml = '';
        if (graphState === 'loading') {
          chaptersHtml = '<div class="e4-drill-ch-state"><span class="e4-spinner" aria-hidden="true"></span><span>正在读取章节目录…</span></div>';
        } else if (graphState === 'error') {
          chaptersHtml = '<div class="e4-drill-ch-state">章节目录暂不可用，可直接进入科目开始练习。</div>';
        } else {
          var chList = drillHubChapters(graphState);
          if (!chList.length) {
            chaptersHtml = '<div class="e4-drill-ch-state">暂无章节记录，点击上方「' + activeCta + '」查看考点。</div>';
          } else {
            var visible = chaptersExpanded ? chList : chList.slice(0, COLLAPSED_LIMIT);
            chaptersHtml = visible.map(function (ch) {
              var chHref = ROUTES.special + '/' + encodeURIComponent(active.id) + '/' + encodeURIComponent(ch.id);
              return '<a class="e4-drill-ch-row" href="' + chHref + '">' +
                '<span class="e4-drill-ch-icon material-symbols-outlined" aria-hidden="true">' + drillChapterIcon(ch.title) + '</span>' +
                '<span class="e4-drill-ch-title">' + escapeHtml(ch.title || '未命名章节') + '</span>' +
                '<span class="e4-drill-ch-arrow material-symbols-outlined" aria-hidden="true">chevron_right</span>' +
                '</a>';
            }).join('');
            if (chList.length > COLLAPSED_LIMIT) {
              chaptersHtml += '<button type="button" class="e4-drill-ch-toggle" data-e4-hub-toggle-chapters aria-expanded="' + (chaptersExpanded ? 'true' : 'false') + '">' +
                '<span>' + (chaptersExpanded ? '收起章节列表' : '展开全部（共 ' + chList.length + ' 章）') + '</span>' +
                '<span class="material-symbols-outlined" aria-hidden="true">' + (chaptersExpanded ? 'expand_less' : 'expand_more') + '</span>' +
                '</button>';
            }
          }
        }

        var sideCards = SUBJECTS.filter(function (item) { return item.id !== active.id; }).map(function (item) {
          var row = courseOf(item.id);
          var done = row ? number(row.attempted) : 0;
          var total = row ? number(row.questionCount) : 0;
          var percent = pct(done, total);
          var href = ROUTES.special + '/' + encodeURIComponent(item.id);
          return '<div class="e4-drill-side-card" role="button" tabindex="0" data-e4-hub-select="' + item.id + '" aria-label="切换预览 ' + escapeHtml(item.name) + '">' +
            '<div class="e4-drill-side-book">' + drillBookHtml(item.abbr, false) + '</div>' +
            '<div class="e4-drill-side-body">' +
              '<h3>' + escapeHtml(item.name) + '</h3>' +
              '<p>' + escapeHtml(DRILL_TOPICS[item.abbr] || '') + '</p>' +
              '<div class="e4-drill-progress-meta">' +
                (row ? '<span>练习进度 <b>' + done + ' / ' + total + '</b></span><small>' + percent + '%</small>' : '<span>进度暂不可用</span>') +
              '</div>' +
              (row ? drillSegBar(done, total, 8, item.name + '练习进度') : '') +
            '</div>' +
            '<a class="e4-drill-side-go" href="' + href + '" data-e4-subject="' + item.id + '" aria-label="进入' + escapeHtml(item.name) + '练习" title="直接进入练习">' +
              '<span aria-hidden="true">→</span>' +
            '</a>' +
          '</div>';
        }).join('');

        var heroHref = ROUTES.special + '/' + encodeURIComponent(active.id);
        target.innerHTML = '<div class="e4-root e4-drill-hub-root">' +
          '<div class="e4-drill-hub-head">' +
            '<div class="e4-drill-hub-title">' +
              '<h1>408 考点专项</h1>' +
              '<p>按学科与章节系统练习 408 核心考点，夯实基础、查漏补缺。</p>' +
            '</div>' +
            '<a class="e4-drill-hub-back" href="' + ROUTES.home + '"><span aria-hidden="true">←</span> 备考中心</a>' +
          '</div>' +
          '<div class="e4-drill-hub">' +
            '<section class="e4-drill-hub-main" aria-label="当前主推科目">' +
              '<div class="e4-drill-hero is-' + activeHeroMode + '" data-e4-active-subject="' + active.id + '">' +
                '<div class="e4-drill-hero-art" aria-hidden="true">' + activeArtHtml + '</div>' +
                '<div class="e4-drill-hero-copy">' +
                  '<h2>' + escapeHtml(active.name) + '</h2>' +
                  '<p class="e4-drill-hero-topics">' + escapeHtml(DRILL_TOPICS[active.abbr] || '') + '</p>' +
                  '<div class="e4-drill-progress-meta is-hero">' +
                    (activeRow ? '<span>练习进度 <b>' + activeDone + ' / ' + activeTotal + '</b></span><small>' + activePct + '%</small>' : '<span>进度暂不可用</span>') +
                  '</div>' +
                  (activeRow ? drillSegBar(activeDone, activeTotal, 10, active.name + '练习进度') : '') +
                  '<a class="e4-drill-hero-btn" href="' + heroHref + '" data-e4-subject="' + active.id + '">' +
                    activeCta + ' <span aria-hidden="true">→</span>' +
                  '</a>' +
                '</div>' +
              '</div>' +
              '<div class="e4-drill-chapters">' +
                '<div class="e4-drill-ch-head">' +
                  '<span class="material-symbols-outlined" aria-hidden="true">menu_book</span>' +
                  '<h3>章节练习</h3>' +
                '</div>' +
                '<nav class="e4-drill-ch-list" aria-label="' + escapeHtml(active.name) + '章节列表">' + chaptersHtml + '</nav>' +
              '</div>' +
            '</section>' +
            '<aside class="e4-drill-hub-side" aria-label="切换其他科目">' + sideCards + '</aside>' +
          '</div>' +
        '</div>';

        var chToggle = target.querySelector('[data-e4-hub-toggle-chapters]');
        if (chToggle) {
          chToggle.addEventListener('click', function () {
            state.special.hubChaptersExpanded = !state.special.hubChaptersExpanded;
            renderHub(graphState);
          });
        }

        target.querySelectorAll('[data-e4-hub-select]').forEach(function (card) {
          function pick(event) {
            if (event && event.target && event.target.closest && event.target.closest('.e4-drill-side-go')) return;
            var nextId = card.getAttribute('data-e4-hub-select');
            if (!nextId || nextId === state.special.hubCourseId) return;
            state.special.hubCourseId = nextId;
            state.special.hubChaptersExpanded = false;
            loadHubGraph(nextId);
          }
          card.addEventListener('click', pick);
          card.addEventListener('keydown', function (event) {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              pick(event);
            }
          });
        });
      }

      function loadHubGraph(courseId) {
        var cached = state.special.hubGraphs[courseId];
        if (cached) {
          renderHub(cached);
          return;
        }
        renderHub('loading');
        apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/graph').then(function (graph) {
          state.special.hubGraphs[courseId] = graph;
          if (guard(token) && state.special.hubCourseId === courseId) renderHub(graph);
        }).catch(function () {
          if (guard(token) && state.special.hubCourseId === courseId) renderHub('error');
        });
      }

      loadHubGraph(activeId);
    }).catch(function (error) { if (guard(token)) renderFailure(error.message); });
  }

  function openSpecialRoute(courseId, nodeId) {
    clearDrillEffects();
    currentRetry = function () { openSpecialRoute(courseId, nodeId); };
    var subject = subjectByCourse(courseId);
    if (!subject) return openDrillSubjects();
    var cid = subject.id;
    setLastSpecialCourseId(cid);
    state.special.hubCourseId = cid;
    var progressRequest = apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(cid) + '/progress').catch(function () { return null; });
    var token = ++seq;
    setLoading('正在读取四科考点与题库…');
    var questionsRequest = apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(cid) + '/questions');
    var planRequest = apiGet('/api/learning/space/catalog/review/plan').catch(function () { return null; });
    Promise.all([
      apiGet('/api/learning/space/catalog/courses'),
      apiGet('/api/learning/space/catalog/mastery'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [], count: 0 }; }),
      apiGet('/api/learning/space/catalog/courses/' + encodeURIComponent(cid) + '/graph'),
      apiGet('/api/learning/space/catalog/exam-frequency').catch(function () { return null; }),
      apiGet('/api/learning/space/catalog/favorites').catch(function () { return { favorites: [], available: false }; }),
      questionsRequest, planRequest, progressRequest
    ]).then(function (values) {
      if (!guard(token)) return;
      state.special.courses = values[0];
      state.special.mastery = values[1];
      state.special.review = values[2];
      state.special.courseId = cid;
      state.special.graph = values[3];
      state.special.indexStats = values[4] || null;
      state.special.favorites = (values[5] && values[5].favorites) || [];
      state.special.favoriteAvailable = !!(values[5] && values[5].available);
      state.special.favoriting = false;
      state.special.questions = values[6].questions || [];
      state.special.detail = null;
      state.special.detailId = '';
      state.special.detailLoading = '';
      state.special.detailError = '';
      var progress = values[8];
      state.special.answered = new Set(((progress && progress.latest) || []).map(function (row) { return row.question_id; }));
      var wanted = specialLeafNodes().find(function (node) { return node.id === nodeId; });
      var chapters = specialChapters();
      var chapter = chapters.find(function (item) { return item.id === nodeId; }) || chapters[0];
      state.special.chapterId = wanted ? wanted.parent_id : (chapter && chapter.id);
      state.special.nodeId = wanted ? wanted.id : '';
      state.special.view = wanted ? 'node' : 'guide';
      state.special.typeFilter = '';
      state.special.expanded = true;
      state.special.side = false;
      state.special.treeOpen = true;
      var path = location.hash.split('/');
      if (!wanted && nodeId && nodeId === state.special.chapterId) {
        if (['types', 'sections'].includes(path[5])) state.special.view = path[5];
        if (path[5] === 'type') {
          var start = drillQuestions().find(function (q) { return q.type === path[6]; });
          if (start) {
            state.special.typeFilter = start.type;
            state.special.nodeId = start.nodeId;
            state.special.view = 'type';
          }
        }
      }
      state.special.questionIndex = 0;
      state.special.result = null;
      state.special.resultQuestionId = '';
      state.special.reviewItem = null;
      state.special.plan = values[7] || null;
      state.special.planError = '';
      state.special.attemptId = '';
      state.special.selectedCause = '';
      state.special.causeNote = '';
      state.special.diagnosisSaving = false;
      state.special.diagnosisSaved = false;
      state.special.diagnosisError = '';
      state.special.variants = [];
      state.special.variantsLoading = false;
      state.special.variantError = '';
      state.special.reviewTarget = null;
      state.special.variant = null;
      state.special.rounds = {};
      state.special.drafts = {};
      state.special.focus = false;
      drillHash();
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
    if (!['type','node'].includes(state.special.view)) return [];
    var list = state.special.view === 'type' ? drillQuestions() : specialNodeQuestions(state.special.nodeId);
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
  function specialRoundsFor(nodeId) {
    var rounds = state.special.rounds || {};
    return rounds[nodeId] || {};
  }
  function specialRoundRecord(nodeId, questionId) {
    if (!nodeId || !questionId) return null;
    return specialRoundsFor(nodeId)[questionId] || null;
  }
  function rememberSpecialRound(nodeId, questionId, patch) {
    if (!nodeId || !questionId) return null;
    if (!state.special.rounds) state.special.rounds = {};
    var map = state.special.rounds[nodeId] || (state.special.rounds[nodeId] = {});
    var record = map[questionId] || {
      result: null, attemptId: '', selectedCause: '', causeNote: '',
      diagnosisSaved: false, variants: [], variantError: ''
    };
    Object.keys(patch || {}).forEach(function (key) { record[key] = patch[key]; });
    map[questionId] = record;
    return record;
  }
  function forgetSpecialRound(nodeId, questionId) {
    var map = state.special.rounds && state.special.rounds[nodeId];
    if (!map) return;
    delete map[questionId];
    if (!Object.keys(map).length) delete state.special.rounds[nodeId];
  }
  function specialRoundMark(record) {
    if (!record || !record.result) return '';
    if (record.result.status === 'graded') return record.result.correct ? 'correct' : 'wrong';
    return 'pending';
  }
  function specialRoundSummary(questionList) {
    var total = questionList.length, answered = 0, correct = 0, pending = 0;
    questionList.forEach(function (question) {
      var record = specialRoundRecord(question.nodeId, question.id);
      if (!record || !record.result) return;
      answered += 1;
      if (record.result.status === 'graded') {
        if (record.result.correct) correct += 1;
      } else {
        pending += 1;
      }
    });
    return { total: total, answered: answered, correct: correct, pending: pending };
  }
  function specialRoundSummaryText(questionList) {
    var summary = specialRoundSummary(questionList);
    return '本轮 ' + summary.answered + ' / ' + summary.total + ' · 答对 ' + summary.correct +
      (summary.pending ? ' · 待复核 ' + summary.pending : '');
  }
  function specialDraftsFor(nodeId) {
    var drafts = state.special.drafts || {};
    return drafts[nodeId] || {};
  }
  function specialDraftFor(nodeId, questionId) {
    if (!nodeId || !questionId) return [];
    var values = specialDraftsFor(nodeId)[questionId];
    return Array.isArray(values) ? values : [];
  }
  function setSpecialDraft(nodeId, questionId, values) {
    if (!nodeId || !questionId) return;
    if (!state.special.drafts) state.special.drafts = {};
    var map = state.special.drafts[nodeId] || (state.special.drafts[nodeId] = {});
    if (values && values.length) map[questionId] = values;
    else {
      delete map[questionId];
      if (!Object.keys(map).length) delete state.special.drafts[nodeId];
    }
  }
  function applySpecialRound(nodeId, questionId) {
    var record = specialRoundRecord(nodeId, questionId);
    state.special.result = record && record.result ? record.result : null;
    state.special.resultQuestionId = record && record.result ? questionId : '';
    state.special.attemptId = record ? record.attemptId || '' : '';
    state.special.selectedCause = record ? record.selectedCause || '' : '';
    state.special.causeNote = record ? record.causeNote || '' : '';
    state.special.diagnosisSaved = !!(record && record.diagnosisSaved);
    state.special.diagnosisError = '';
    state.special.variants = record && Array.isArray(record.variants) ? record.variants.slice() : [];
    state.special.variantsLoading = false;
    state.special.variantError = record && record.variantError ? record.variantError : '';
    state.special.variant = null;
    state.special.reviewItem = null;
  }
  function updateCurrentSpecialRound(patch) {
    var qid = state.special.resultQuestionId;
    if (!qid || !specialRoundRecord(state.special.nodeId, qid)) return;
    rememberSpecialRound(state.special.nodeId, qid, patch);
  }
  function specialOnQuestion(nodeId, questionId) {
    if (!mounted || !target || !questionId) return false;
    if (state.special.variant || state.special.reviewItem) return false;
    if (state.special.nodeId !== nodeId) return false;
    var current = specialCurrentQuestion();
    return !!(current && current.id === questionId);
  }
  function specialViewingQuestion(nodeId, questionId, attemptId) {
    if (!specialOnQuestion(nodeId, questionId)) return false;
    if (state.special.resultQuestionId !== questionId) return false;
    if (attemptId != null && state.special.attemptId !== attemptId) return false;
    return true;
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
    if (!current || state.special.detailError) return;
    if (state.special.detail && state.special.detail.id === current.id) return;
    if (state.special.detailLoading === current.id) return;
    state.special.detailLoading = current.id;
    var requested = current.id, courseId = state.special.courseId, nodeId = state.special.nodeId;
    apiGet('/api/learning/space/catalog/questions/' + encodeURIComponent(requested)).then(function (value) {
      if (!mounted) return;
      if (state.special.courseId !== courseId || state.special.nodeId !== nodeId || state.special.detailLoading !== requested) return;
      state.special.detail = value.question || null;
      state.special.detailId = requested;
      state.special.detailLoading = '';
      state.special.detailError = '';
      renderSpecial();
    }).catch(function (error) {
      if (!mounted || state.special.detailLoading !== requested) return;
      state.special.detailLoading = '';
      state.special.detailError = error.message || '题目详情读取失败';
      renderSpecial();
    });
  }
  function showSpecialQuestionAt(index) {
    var list = specialFilteredQuestions();
    if (!list.length) {
      state.special.questionIndex = 0;
      applySpecialRound(state.special.nodeId, '');
      resetSpecialDetail();
      renderSpecial();
      return;
    }
    var next = Number(index);
    if (!isFinite(next)) next = 0;
    state.special.questionIndex = ((next % list.length) + list.length) % list.length;
    var current = list[state.special.questionIndex];
    state.special.nodeId = current.nodeId;
    applySpecialRound(state.special.nodeId, current ? current.id : '');
    resetSpecialDetail();
    renderSpecial();
  }
  function setSpecialNode(nodeId) {
    var selected = specialLeafNodes().find(function (node) { return node.id === nodeId; });
    if (!selected) return;
    state.special.nodeId = nodeId;
    state.special.chapterId = selected.parent_id;
    state.special.view = 'node';
    state.special.expanded = true;
    state.special.typeFilter = '';
    state.special.questionIndex = 0;
    replaceHash('space/exam408/special/' + encodeURIComponent(state.special.courseId) + '/' + encodeURIComponent(nodeId));
    showSpecialQuestionAt(0);
  }
  function specialFocusBarHtml(subject, selectedNode, questionList) {
    return '<div class="e4-focus-bar" role="region" aria-label="专注模式控制栏">' +
      '<div class="e4-focus-info"><span class="e4-focus-eyebrow">FOCUS DRILL</span>' +
      '<strong class="e4-focus-title">' + escapeHtml(subject.name) + ' · ' + escapeHtml(selectedNode ? selectedNode.title : '未选择考点') + '</strong>' +
      '<span class="e4-focus-summary" role="status" aria-live="polite">' + escapeHtml(specialRoundSummaryText(questionList)) + '</span></div>' +
      '<button type="button" class="e4-btn e4-focus-exit" data-e4-focus-toggle aria-pressed="true">退出专注</button></div>';
  }
  var releaseDrill, lastDrillView;
  function clearDrillEffects() {
    if (releaseDrill) releaseDrill();
    releaseDrill = null;
  }
  function drillQuestions() {
    var ids = new Set(specialChildNodes(state.special.chapterId).map(function (n) { return n.id; }));
    return state.special.questions.filter(function (q) { return ids.has(q.nodeId); });
  }
  function drillHash() {
    var sp = state.special;
    var suffix = sp.view === 'node' ? encodeURIComponent(sp.nodeId) : encodeURIComponent(sp.chapterId || '') +
      (sp.view === 'guide' ? '' : '/' + sp.view + (sp.view === 'type' ? '/' + encodeURIComponent(sp.typeFilter) : ''));
    replaceHash('space/exam408/special/' + encodeURIComponent(sp.courseId) + '/' + suffix);
  }
  function drillView(view, type) {
    var sp = state.special;
    sp.view = view;
    sp.typeFilter = type || '';
    sp.expanded = true;
    sp.nodeId = '';
    sp.reviewTarget = null;
    drillHash();
    showSpecialQuestionAt(0);
  }
  function drillDone(list) {
    return list.filter(function (q) { return state.special.answered.has(q.id); }).length;
  }
  function drillTree(chapters) {
    var sp = state.special;
    return chapters.map(function (chapter, i) {
      var active = sp.chapterId === chapter.id;
      var open = active && sp.expanded;
      var total = 0;
      var rows = specialChildNodes(chapter.id).map(function (node) {
        var list = specialNodeQuestions(node.id), done = drillDone(list);
        total += list.length;
        var selected = sp.nodeId === node.id;
        var status = !done ? 'idle' : done === list.length ? 'done' : 'partial';
        return '<button class="ccv-tree-node' + (selected ? ' is-active' : '') + '" data-e4-node="' + escapeHtml(node.id) +
          '" aria-current="' + selected + '"' + (list.length ? '' : ' disabled') + '><span class="ccv-tree-node__dot ccv-tree-node__dot--' + status +
          '"></span><span class="ccv-tree-node__name">' + escapeHtml(node.title) + '</span><small>' + done + '/' + list.length + '</small></button>';
      }).join('');
      return '<div class="ccv-tree-chapter' + (open ? ' is-open' : '') + '"><button class="ccv-tree-item" data-e4-chapter="' +
        escapeHtml(chapter.id) + '" aria-expanded="' + open + '"><span class="ccv-tree-number">' + String(i+1).padStart(2,'0') +
        '</span><span class="ccv-tree-item__label">' + escapeHtml(chapter.title) + '</span><small>' + total +
        ' 题</small><span class="material-symbols-outlined ccv-tree-item__chevron" aria-hidden="true">expand_more</span></button>' +
        (open ? '<div class="ccv-tree-children">' + rows + '</div>' : '') + '</div>';
    }).join('');
  }
  function drillFrequency(node) {
    var stats = state.special.indexStats;
    var subject = specialSubjectFrequency();
    var freq = node && specialNodeFrequency(node.id);
    var label = '考频与范围';
    var body = '';
    if (!subject || !stats) {
      body = '<p class="e4-meta">本科目考频暂不可用。</p>';
    } else {
      if (freq && freq.mapped) {
        label = '本考点考频 · ' + freq.count + ' 次';
        body = '<p class="e4-meta">' + escapeHtml(node.title) + ' · ' + freq.count + ' 次' +
          (freq.years.length ? '（' + escapeHtml(freq.years.join('、')) + '）' : '') + '</p>';
      } else if (node) {
        body = '<p class="e4-meta">当前考点暂无已映射真题。</p>';
      }
      var topics = (subject.topics || []).slice(0, 5);
      body += '<p class="e4-freq-heading">本科目高频考点 · ' + number(subject.verifiedEntries) + ' 条记录</p>' +
        '<ul class="e4-topic-freq">' + topics.map(function (item) {
          return '<li><span>' + escapeHtml(item.nodeTitle || item.topic || '未映射考点') +
            '</span><small>' + number(item.count) + ' 次</small></li>';
        }).join('') + '</ul><p class="e4-meta">统计范围 · 四科共 ' + number(stats.verifiedEntries) +
          (stats.realQuestionCount ? ' 道真题' : ' 条已核验索引') + '</p>';
    }
    return '<details class="e4-freq"><summary>' + label + '</summary><div class="e4-freq-body" tabindex="0">' + body + '</div></details>';
  }

  function drillSidePanel(key, title, info, body) {
    var open = target.querySelector('[data-e4-panel="' + key + '"][open]');
    return '<details class="e4-panel e4-side-panel e4-fold" data-e4-panel="' + key + '"' + (open ? ' open' : '') +
      '><summary><span>' + title + '</span>' + info + '</summary>' + body + '</details>';
  }

  function drillMain(current, list, node, parent) {
    var sp = state.special;
    var chapter = specialChapters().find(function (c) { return c.id === sp.chapterId; });
    if (!chapter || sp.reviewItem || sp.variant) return specialMainHtml(current, list, node, parent);
    var questions = drillQuestions(), scope = current ? list : questions;
    var nodes = specialChildNodes(chapter.id).filter(function (n) { return specialNodeQuestions(n.id).length; });
    var done = drillDone(scope), percent = scope.length ? Math.round(100 * done / scope.length) : 0;
    var subtitle = sp.view === 'type' ? typeLabel(sp.typeFilter) : node && node.title;
    var bar = '<div class="ccv-practice__bar"><div class="ccv-practice__crumb"><div class="e4-drill-label">' +
      '<span class="ccv-eyebrow">当前练习</span>' + drillFrequency(node) + '</div><strong>' +
      escapeHtml(chapter.title + (subtitle ? ' → ' + subtitle : '')) + '</strong></div>' +
      '<div class="ccv-practice__progress"><span class="ccv-practice__progress-label">已作答 ' + done + ' / ' + scope.length +
      '</span><progress aria-label="当前范围作答进度" value="' + done + '" max="' + (scope.length || 1) + '"></progress><small>' + percent + '%</small></div>' +
      (current ? '<div class="e4-actions"><button class="e4-btn" data-e4-view="guide">返回章节</button></div>' : '') + '</div>';
    if (current) return bar + specialMainHtml(current,list,node,parent);
    if (!questions.length) return bar + '<div class="e4-panel">本章暂无已发布题目。</div>';
    var arrow = '<span class="ccv-choice-arrow" aria-hidden="true">→</span>';
    function entry(view, icon, title, hint) {
      return '<button class="ccv-route-card" data-e4-view="' + view + '"><span class="material-symbols-outlined" aria-hidden="true">' +
        icon + '</span><strong>' + title + '</strong><span>' + hint + '</span>' + arrow + '</button>';
    }
    if (sp.view === 'guide') return bar + '<section class="ccv-panel ccv-choices"><h2>从哪里开始练习？</h2><div class="ccv-route-grid">' +
      entry('types','category','从题目出发','按题型专项训练 · 共 ' + questions.length + ' 题') +
      entry('sections','account_tree','从知识小节出发','逐个攻克考点 · 共 ' + nodes.length + ' 节') + '</div></section>';
    var types = sp.view === 'types';
    var head = '<section class="ccv-panel ccv-choices"><div class="ccv-choice-head"><h2>' + (types ? '从题目出发' : '从知识小节出发') +
      '</h2><button class="ccv-btn ccv-btn--primary" data-e4-view="guide">← 重新选择</button></div>';
    if (types) {
      var counts = new Map();
      questions.forEach(function (q) { counts.set(q.type,(counts.get(q.type) || 0) + 1); });
      return bar + head + '<div class="ccv-choice-types">' + Array.from(counts).sort(function (a, b) {
        var order = Object.keys(TYPE_LABEL);
        return order.indexOf(a[0]) - order.indexOf(b[0]);
      }).map(function (pair) {
        var key = escapeHtml(pair[0]);
        return '<button class="ccv-choice" data-e4-drill-type="' + key + '" data-ccv-start-type="' + key + '"><span class="ccv-badge" data-ccv-type="' +
          key + '">' + escapeHtml(typeLabel(pair[0])) + '</span><span>' + pair[1] + ' 题</span>' + arrow + '</button>';
      }).join('') + '</div></section>';
    }
    return bar + head + nodes.map(function (n,i) {
      var items = specialNodeQuestions(n.id);
      return '<button class="ccv-choice" data-ccv-start-node="' + escapeHtml(n.id) + '" data-e4-node="' + escapeHtml(n.id) +
        '"><span class="ccv-tree-number">' + String(i+1).padStart(2,'0') + '</span><strong>' + escapeHtml(n.title) +
        '</strong><small>已答 ' + drillDone(items) + ' / ' + items.length + '</small>' + arrow + '</button>';
    }).join('') + '</section>';
  }
  function renderSpecial() {
    if (!state.special.courseId) return;
    clearDrillEffects();
    var oldTree = target.querySelector('.e4-tree');
    var scroll = oldTree ? oldTree.scrollTop : 0;
    var courseId = state.special.courseId;
    var subject = subjectByCourse(courseId) || SUBJECTS[0];
    var chapters = specialChapters();
    var leafNodes = specialLeafNodes();
    var selectedNode = specialCurrentNode();
    var questionList = specialFilteredQuestions();
    var current = specialCurrentQuestion();
    var totalQuestions = leafNodes.reduce(function (sum, node) { return sum + specialNodeQuestions(node.id).length; }, 0);
    var focusBar = state.special.focus ? specialFocusBarHtml(subject, selectedNode, questionList) : '';

    var treeHtml = drillTree(chapters);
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

    var favoriteSelected = selectedNode ? isSpecialFavorite(selectedNode.id) : false;
    var courseFavorites = specialFavoritesForCourse();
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

    var treeWidth = 290;
    try {
      var savedW = Number(localStorage.getItem('xueya.e4.treeWidth'));
      if (savedW >= 210 && savedW <= 480) treeWidth = savedW;
    } catch (e) {}

    target.innerHTML = '<div class="e4-root e4-drill-page">' +
      pageHead({
        eyebrow: 'TOPIC DRILL · ' + escapeHtml(subject.name),
        title: '408 考点专项',
        quote: 'One concept at a time, four subjects within reach.',
        back: { href: ROUTES.special, label: '返回科目选择' },
        sub: '选择章节，按题型或知识小节开始练习。'
      }) +
      '<div class="e4-special is-resizable" style="--e4-tree-w:' + treeWidth + 'px">' +
        '<aside class="e4-tree-panel" aria-label="四科考点树">' +
          '<div class="ccv-tree-overview"><div class="ccv-tree-all"><span>全部章节</span><small>' + drillDone(state.special.questions) + ' / ' + totalQuestions +
          ' 题</small></div><progress aria-label="本科目作答进度" max="' + (totalQuestions || 1) + '" value="' + drillDone(state.special.questions) + '"></progress></div>' +
          '<div class="e4-tree" role="group" aria-label="' + escapeHtml(subject.name) + '章节与考点">' + (treeHtml || '<p class="e4-meta">课程图谱暂不可用</p>') + '</div>' +
        '</aside>' +
        '<div class="e4-tree-resizer" role="separator" aria-orientation="vertical" aria-label="拖动调整考点树宽度" title="拖动调整宽度，双击重置" tabindex="0"></div>' +
        '<section class="e4-special-main" aria-label="专项答题区">' + drillMain(current, questionList, selectedNode, chapterOfNode) + '</section>' +
      '</div></div>';
    bindSpecial();
    var split = target.querySelector('.e4-special.is-resizable');
    var resizer = target.querySelector('.e4-tree-resizer');
    if (split && resizer) {
      function applyTreeWidth(px, persist) {
        var clamped = Math.max(210, Math.min(480, Math.round(px)));
        split.style.setProperty('--e4-tree-w', clamped + 'px');
        resizer.setAttribute('aria-valuenow', String(clamped));
        if (persist) {
          try { localStorage.setItem('xueya.e4.treeWidth', String(clamped)); } catch (e) {}
        }
        return clamped;
      }
      resizer.setAttribute('aria-valuemin', '210');
      resizer.setAttribute('aria-valuemax', '480');
      resizer.setAttribute('aria-valuenow', String(treeWidth));
      resizer.addEventListener('pointerdown', function (event) {
        if (event.button !== 0 && event.pointerType === 'mouse') return;
        event.preventDefault();
        var startX = event.clientX;
        var treePanel = split.querySelector('.e4-tree-panel');
        var startW = treePanel ? treePanel.getBoundingClientRect().width : treeWidth;
        var latest = startW;
        resizer.classList.add('is-dragging');
        document.body.classList.add('e4-is-resizing');
        try { resizer.setPointerCapture(event.pointerId); } catch (e) {}
        function onMove(ev) {
          latest = applyTreeWidth(startW + (ev.clientX - startX), false);
        }
        function onUp() {
          resizer.classList.remove('is-dragging');
          document.body.classList.remove('e4-is-resizing');
          resizer.removeEventListener('pointermove', onMove);
          resizer.removeEventListener('pointerup', onUp);
          resizer.removeEventListener('pointercancel', onUp);
          applyTreeWidth(latest, true);
        }
        resizer.addEventListener('pointermove', onMove);
        resizer.addEventListener('pointerup', onUp);
        resizer.addEventListener('pointercancel', onUp);
      });
      resizer.addEventListener('dblclick', function () { applyTreeWidth(290, true); });
      resizer.addEventListener('keydown', function (event) {
        var cur = Number(resizer.getAttribute('aria-valuenow')) || treeWidth;
        if (event.key === 'ArrowLeft') { event.preventDefault(); applyTreeWidth(cur - 20, true); }
        if (event.key === 'ArrowRight') { event.preventDefault(); applyTreeWidth(cur + 20, true); }
        if (event.key === 'Home') { event.preventDefault(); applyTreeWidth(290, true); }
      });
    }
    var tree = target.querySelector('.e4-tree');
    tree.scrollTop = scroll;
    var selected = tree.querySelector('.is-active') || tree.querySelector('.is-open .ccv-tree-item');
    if (selected) {
      var rect = selected.getBoundingClientRect(), bounds = tree.getBoundingClientRect();
      if (rect.bottom > bounds.bottom) tree.scrollTop += rect.bottom - bounds.bottom + 8;
      if (rect.top < bounds.top) tree.scrollTop += rect.top - bounds.top - 8;
    }
    var panel = target.querySelector('.ccv-choices');
    var key = state.special.chapterId + '/' + state.special.view;
    if (panel && root.XueyaPracticeEffects) releaseDrill = root.XueyaPracticeEffects.mount(panel, key !== lastDrillView);
    lastDrillView = key;
  }
  function specialMainHtml(current, questionList, selectedNode, chapterOfNode) {
    if (state.special.variant) return specialVariantHtml();
    if (state.special.reviewItem) return specialReviewCardHtml(state.special.reviewItem);
    if (!selectedNode) {
      return '<div class="e4-panel">' + emptyState('account_tree', '选择一个考点', '请展开章节，选择要练习的知识小节。', '') + '</div>';
    }
    if (!questionList.length) {
      return '<div class="e4-panel">' + emptyState('quiz', '该考点暂无匹配题目', '请返回章节，选择其他题型或知识小节。', '') + '</div>';
    }
    if (!current) return '<div class="e4-panel">' + emptyState('quiz', '暂无题目', '', '') + '</div>';
    var index = Math.max(0, Math.min(state.special.questionIndex, questionList.length - 1));
    var navHtml = '<div class="e4-qnav-head"><span class="e4-qnav-summary" role="status" aria-live="polite">' + escapeHtml(specialRoundSummaryText(questionList)) + '</span>' +
      '<span class="e4-qnav-legend" aria-hidden="true"><i class="is-correct"></i>答对<i class="is-wrong"></i>答错<i class="is-pending"></i>待复核</span></div>' +
      '<div class="e4-qnav" role="group" aria-label="题号导航">' + questionList.map(function (item, qi) {
        var mark = specialRoundMark(specialRoundRecord(item.nodeId, item.id));
        var markLabel = mark === 'correct' ? '答对' : (mark === 'wrong' ? '答错' : (mark === 'pending' ? '待复核' : '未作答'));
        return '<button type="button" class="e4-qnav-btn' + (qi === index ? ' is-active' : '') + (mark ? ' is-' + mark : '') +
          '" data-e4-special-jump="' + qi + '" aria-label="第 ' + (qi + 1) + ' 题，' + markLabel + '" title="第 ' + (qi + 1) + ' 题 · ' + markLabel + '">' + (qi + 1) + '</button>';
      }).join('') + '</div>';
    var detail = state.special.detail && state.special.detail.id === current.id ? state.special.detail : null;
    var result = state.special.resultQuestionId === current.id ? state.special.result : null;
    var options = result && Array.isArray(result.correctAnswer) ? result.correctAnswer : (result && typeof result.correctAnswer === 'number' ? [result.correctAnswer] : []);
    var userAnswer = result && result.userAnswer != null ? result.userAnswer : null;
    var draft = specialDraftFor(state.special.nodeId, current.id);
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
        var isChecked = !result && draft.indexOf(String(optionIndex)) !== -1;
        return '<label class="e4-option' + (isChecked ? ' is-checked' : '') + (isCorrect ? ' is-correct' : '') + (isWrongPick ? ' is-wrong' : '') + '">' +
          '<input type="' + inputType + '" name="e4-special-answer" value="' + optionIndex + '" data-e4-option="' + optionIndex + '"' + (isChecked ? ' checked' : '') + (result ? ' disabled' : '') + '>' +
          '<span class="e4-option-key">' + String.fromCharCode(65 + optionIndex) + '</span>' +
          '<span class="e4-option-text">' + inlineText(text) + '</span></label>';
      }).join('') + '</div>';
    } else if (current.type === 'boolean') {
      var trueChecked = !result && draft.indexOf('true') !== -1;
      var falseChecked = !result && draft.indexOf('false') !== -1;
      optionHtml = '<div class="e4-options" role="group" aria-label="判断">' +
        '<label class="e4-option' + (trueChecked ? ' is-checked' : '') + '"><input type="radio" name="e4-special-answer" value="true" data-e4-option="true"' + (trueChecked ? ' checked' : '') + (result ? ' disabled' : '') + '><span class="e4-option-key">T</span><span class="e4-option-text">正确</span></label>' +
        '<label class="e4-option' + (falseChecked ? ' is-checked' : '') + '"><input type="radio" name="e4-special-answer" value="false" data-e4-option="false"' + (falseChecked ? ' checked' : '') + (result ? ' disabled' : '') + '><span class="e4-option-key">F</span><span class="e4-option-text">错误</span></label></div>';
    } else if (current.type === 'fill' || current.type === 'short' || current.type === 'comprehensive') {
      var saved = result ? (Array.isArray(userAnswer) ? userAnswer : [userAnswer]) : draft;
      var disabled = result ? ' disabled' : '';
      if (current.type === 'fill') {
        var blanks = (String(detail.prompt || current.prompt).match(/____/g) || []).length || 1;
        for (var blank = 0; blank < blanks; blank++) {
          optionHtml += '<input class="e4-drill-input" data-e4-text-answer aria-label="第 ' + (blank+1) + ' 空" placeholder="第 ' +
            (blank+1) + ' 空" value="' + escapeHtml(saved[blank] || '') + '"' + disabled + '>';
        }
      } else optionHtml = '<textarea class="e4-drill-input" rows="6" data-e4-text-answer aria-label="综合应用题作答" placeholder="写下解题思路与答案"' +
        disabled + '>' + escapeHtml(saved[0] || '') + '</textarea>';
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
      '<div class="e4-q-meta"><span class="ccv-badge" data-ccv-type="' + escapeHtml(current.type) + '">' + escapeHtml(typeLabel(current.type)) + '</span>' +
        '<span class="e4-meta">第 ' + (index + 1) + ' / ' + questionList.length + ' 题 · ' + escapeHtml(chapterOfNode ? chapterOfNode.title : '') + ' · ' + escapeHtml(selectedNode.title) + '</span></div>' +
      '<div class="e4-question-prompt">' + proseHtml((detail && detail.prompt) || current.prompt) + '</div>' +
      (current.type === 'multiple' ? '<p class="e4-hint">多选题：请选择所有正确选项（至少 2 项）。</p>' : '') +
      optionHtml + feedback +
      (result && result.status === 'graded' && !result.correct && state.special.resultQuestionId === current.id ? specialDiagnosisHtml() : '') +
      '<div class="e4-question-actions">' + actions + '<button type="button" class="e4-btn" data-e4-special-feedback>反馈本题</button></div>' +
      '</article>';
  }
  function reviewCauseLabel(cause) { return REVIEW_CAUSE_LABEL[cause] || '未标注'; }
  function planDueText(item) {
    if (item.status === 'mastered') return '已掌握';
    if (item.status === 'pending') return '待判定';
    if (item.overdue) return '已到回访时间';
    if (!item.dueAt) return '';
    var date = new Date(item.dueAt);
    if (isNaN(date.getTime())) return '';
    return (date.getMonth() + 1) + ' 月 ' + date.getDate() + ' 日回访';
  }
  function specialPlanHtml() {
    if (state.special.planError) return '<p class="e4-meta">回访计划暂时读取失败：' + escapeHtml(state.special.planError) + '</p>';
    var plan = state.special.plan;
    if (!plan) return '<p class="e4-meta">回访计划已准备好，作答后按 2 / 3 天节奏提醒回访。</p>';
    var counts = [['due', '待回访'], ['scheduled', '已排期'], ['pending', '待判定'], ['mastered', '已掌握']];
    var summary = '<div class="e4-plan-counts">' + counts.map(function (pair) {
      return '<span class="e4-plan-count is-' + pair[0] + '"><b>' + (Number(plan[pair[0]]) || 0) + '</b>' + pair[1] + '</span>';
    }).join('') + '</div>';
    var cid = state.special.courseId;
    var items = (plan.questions || []).filter(function (item) { return item.courseId === cid; }).slice(0, 6);
    var list = items.length ? items.map(function (item) {
      var active = state.special.reviewTarget && state.special.reviewTarget.questionId === item.questionId;
      var bare = String(item.prompt || '').replace(/<[^>]*>/g, ' ').slice(0, 46);
      return '<button type="button" class="e4-plan-item' + (active ? ' is-active' : '') + '" data-e4-plan-open="' + escapeHtml(item.questionId) + '" aria-label="回访错题：' + escapeHtml(bare) + '">' +
        '<span class="e4-plan-main"><b>' + escapeHtml(item.nodeTitle || item.topic || '408 错题') + '</b><small>' + escapeHtml(bare) + '</small></span>' +
        '<span class="e4-plan-state is-' + escapeHtml(item.status || 'due') + '">' + escapeHtml(REVIEW_STATUS_LABEL[item.status] || item.status || '待回访') + '</span>' +
        '<span class="e4-plan-due">' + escapeHtml(planDueText(item)) + (item.cause ? ' · ' + escapeHtml(reviewCauseLabel(item.cause)) : '') + '</span></button>';
    }).join('') : '<p class="e4-meta">当前课程暂无错题回访，答错的题会自动出现在这里。</p>';
    return summary + list + '<p class="e4-footnote">记录错因 → 同考点变式 → 2 天、3 天后回访；回访答对逐步升级，三次拿下标为已掌握。</p>';
  }
  function specialDiagnosisHtml() {
    if (!state.special.resultQuestionId || !state.special.attemptId) return '';
    var causes = ['concept', 'careless', 'method', 'calculation', 'other'];
    var buttons = causes.map(function (key) {
      var active = state.special.selectedCause === key;
      return '<button type="button" class="e4-cause' + (active ? ' is-active' : '') + '" data-e4-cause="' + key + '" aria-pressed="' + active + '">' + escapeHtml(REVIEW_CAUSE_LABEL[key]) + '</button>';
    }).join('');
    var saved = state.special.diagnosisSaved ? '<span class="e4-chip e4-chip-ok">错因已记录</span>' : '';
    var variants = '';
    if (state.special.variantsLoading) variants = '<p class="e4-meta">正在同考点里找变式题…</p>';
    else if (state.special.variantError) variants = '<p class="e4-meta">变式题暂时读取失败：' + escapeHtml(state.special.variantError) + '</p>';
    else if (state.special.variants.length) {
      variants = '<div class="e4-variant-list"><p class="e4-meta">同考点变式题（任选一道）：</p>' + state.special.variants.map(function (item, i) {
        var bare = String(item.prompt || '').replace(/<[^>]*>/g, ' ').slice(0, 42);
        return '<button type="button" class="e4-variant-item" data-e4-variant-start="' + escapeHtml(item.questionId) + '"><span><b>变式 ' + (i + 1) + '</b> · ' + escapeHtml(typeLabel(item.type)) + ' · ' + escapeHtml(item.topic || '同考点') + '<small>' + escapeHtml(bare) + '</small></span><em>去做 →</em></button>';
      }).join('') + '</div>';
    } else if (state.special.diagnosisSaved) variants = '<p class="e4-meta">同考点暂时没有可用的变式题，已记录错因并加入回访计划。</p>';
    return '<section class="e4-diagnosis" aria-label="错因诊断"><div class="e4-diagnosis-head"><strong>这一步错在哪？</strong><span class="e4-meta">选一个原因，2 / 3 天后回访；也可以马上做一道同考点变式。</span></div>' +
      '<div class="e4-cause-grid" role="group" aria-label="错因">' + buttons + '</div>' +
      '<textarea class="e4-textarea e4-cause-note" data-e4-cause-note rows="2" maxlength="300" placeholder="补充一句当时的想法（可选）">' + escapeHtml(state.special.causeNote || '') + '</textarea>' +
      '<div class="e4-diagnosis-actions"><button type="button" class="e4-btn e4-btn-primary" data-e4-cause-save' + (state.special.selectedCause && !state.special.diagnosisSaving ? '' : ' disabled') + '>' + (state.special.diagnosisSaving ? '保存中…' : '保存错因') + '</button>' + saved +
      (state.special.diagnosisError ? '<span class="e4-diag-error" role="alert">' + escapeHtml(state.special.diagnosisError) + '</span>' : '') + '</div>' + variants + '</section>';
  }
  function specialVariantHtml() {
    var v = state.special.variant;
    if (!v) return '';
    var back = '<button type="button" class="e4-btn" data-e4-variant-back>← 回到刚才的错题</button>';
    if (v.loading) return '<article class="e4-panel e4-question"><p class="e4-detail-loading" role="status"><span class="e4-spinner" aria-hidden="true"></span><span>正在读取同考点变式题…</span></p><div class="e4-question-actions">' + back + '</div></article>';
    if (v.error && !v.question) return '<article class="e4-panel e4-question"><div class="e4-banner e4-banner-warn" role="alert"><div><strong>变式题读取失败</strong><p>' + escapeHtml(v.error) + '</p></div></div><div class="e4-question-actions">' + back + '</div></article>';
    var q = v.question;
    var result = v.result || null;
    var optionHtml = '';
    if (q.type === 'single' || q.type === 'multiple' || q.type === 'boolean') {
      var items = q.type === 'boolean' ? [['true', 'T', '正确'], ['false', 'F', '错误']] : (q.options || []).map(function (text, i) { return [String(i), String.fromCharCode(65 + i), String(text)]; });
      var inputType = q.type === 'multiple' ? 'checkbox' : 'radio';
      optionHtml = '<div class="e4-options" role="group" aria-label="变式题选项">' + items.map(function (item) {
        return '<label class="e4-option"><input type="' + inputType + '" name="e4-variant-answer" value="' + escapeHtml(item[0]) + '"' + (result ? ' disabled' : '') + '><span class="e4-option-key">' + escapeHtml(item[1]) + '</span><span class="e4-option-text">' + escapeHtml(item[2]) + '</span></label>';
      }).join('') + '</div>' + (q.type === 'multiple' ? '<p class="e4-hint">多选题：请选择所有正确选项（至少 2 项）。</p>' : '');
    } else {
      optionHtml = '<textarea class="e4-textarea" data-e4-variant-text rows="4" placeholder="写下你的答案或关键步骤"' + (result ? ' disabled' : '') + '>' + escapeHtml(v.answerText || '') + '</textarea>';
    }
    var feedback = '';
    if (result) {
      feedback = result.status === 'graded'
        ? '<div class="e4-feedback ' + (result.correct ? 'is-good' : 'is-bad') + '" role="status"><strong>' + (result.correct ? '变式答对，掌握度升级' : '变式再试一次') + '</strong><p>你的答案：' + escapeHtml(formatAnswerValue(result.userAnswer, q)) + ' · 参考答案：' + escapeHtml(formatAnswerValue(result.correctAnswer, q)) + '</p>' + (result.explanation ? proseHtml(result.explanation) : '') + '</div>'
        : '<div class="e4-feedback" role="status"><strong>已保存，待复核</strong><p>' + escapeHtml(result.feedback || '该题未自动判定，不记零分。') + '</p></div>';
    }
    return '<article class="e4-panel e4-question e4-variant-card">' +
      '<div class="e4-q-meta"><span class="e4-chip e4-chip-ok">同考点变式</span><span class="e4-meta">' + escapeHtml(typeLabel(q.type)) + ' · ' + escapeHtml(q.topic || '') + ' · 由刚才的错题生成回访</span></div>' +
      '<div class="e4-question-prompt">' + proseHtml(q.prompt || '') + '</div>' + optionHtml + feedback +
      (v.error ? '<p class="e4-diag-error" role="alert">' + escapeHtml(v.error) + '</p>' : '') +
      '<div class="e4-question-actions">' + (result ? '' : '<button type="button" class="e4-btn e4-btn-primary" data-e4-variant-submit' + (v.submitting ? ' disabled' : '') + '>' + (v.submitting ? '提交中…' : '提交变式') + '</button>') + back + '</div>' +
      '<p class="e4-footnote">答对变式后，原错题会在 3 天后回访；下一次答对即标为已掌握。</p></article>';
  }
  function startSpecialVariant(questionId) {
    if (!questionId) return;
    var parentId = state.special.resultQuestionId || '';
    if (!parentId) { toast('请先完成当前题目'); return; }
    state.special.variant = { parentId: parentId, questionId: questionId, version: '', type: '', loading: true, error: '', question: null, result: null, submitting: false };
    renderSpecial();
    apiGet('/api/learning/space/catalog/questions/' + encodeURIComponent(questionId)).then(function (value) {
      if (!mounted || !state.special.variant || state.special.variant.questionId !== questionId) return;
      state.special.variant.question = value.question || null;
      if (!state.special.variant.question) state.special.variant.error = '题目不存在或尚未发布';
      state.special.variant.loading = false;
      renderSpecial();
    }).catch(function (error) {
      if (!mounted || !state.special.variant || state.special.variant.questionId !== questionId) return;
      state.special.variant.loading = false;
      state.special.variant.error = error.message || '变式题读取失败';
      renderSpecial();
    });
  }
  function submitSpecialVariant() {
    var v = state.special.variant;
    if (!v || !v.question || v.submitting) return;
    var q = v.question;
    var answer;
    if (q.type === 'single') {
      var checked = target.querySelector('input[name="e4-variant-answer"]:checked');
      if (!checked) { toast('请先选择一个选项'); return; }
      answer = Number(checked.value);
    } else if (q.type === 'multiple') {
      var picks = Array.prototype.slice.call(target.querySelectorAll('input[name="e4-variant-answer"]:checked')).map(function (input) { return Number(input.value); });
      if (picks.length < 2) { toast('多选题请至少选择 2 个选项'); return; }
      answer = picks;
    } else if (q.type === 'boolean') {
      var bool = target.querySelector('input[name="e4-variant-answer"]:checked');
      if (!bool) { toast('请选择正确或错误'); return; }
      answer = bool.value === 'true';
    } else {
      var field = target.querySelector('[data-e4-variant-text]');
      var text = field ? field.value.trim() : '';
      if (!text) { toast('请写下你的答案或关键步骤'); return; }
      v.answerText = text;
      answer = text;
    }
    v.submitting = true;
    v.error = '';
    renderSpecial();
    postJson('/api/learning/space/catalog/attempts', {
      questionId: v.questionId,
      questionVersion: q.version || v.version,
      scene: q.scene || 'course',
      answer: answer,
      operationId: 'e4var-' + uuid(),
      reviewParentQuestionId: v.parentId
    }).then(function (value) {
      if (!mounted || !state.special.variant || state.special.variant.questionId !== v.questionId) return;
      var attempt = value.attempt || {};
      var evidence = attempt.evidence || {};
      state.special.variant.submitting = false;
      state.special.variant.result = evidence.result || { status: 'pending-review' };
      renderSpecial();
      refreshSpecialPlan();
    }).catch(function (error) {
      if (!mounted || !state.special.variant || state.special.variant.questionId !== v.questionId) return;
      state.special.variant.submitting = false;
      state.special.variant.error = error.message || '提交失败';
      renderSpecial();
    });
  }
  function saveSpecialDiagnosis() {
    if (!state.special.attemptId) { toast('请先完成本题再记录错因'); return; }
    if (!state.special.selectedCause) { toast('请选择一个错因'); return; }
    state.special.diagnosisSaving = true;
    state.special.diagnosisError = '';
    renderSpecial();
    var nodeId = state.special.nodeId;
    var qid = state.special.resultQuestionId;
    var attemptId = state.special.attemptId;
    var cause = state.special.selectedCause;
    var note = state.special.causeNote || '';
    var saved = false;
    postJson('/api/learning/space/catalog/review/diagnose', { attemptId: attemptId, cause: cause, note: note }).then(function () {
      if (!mounted) return null;
      state.special.diagnosisSaving = false;
      var record = specialRoundRecord(nodeId, qid);
      if (!record || record.attemptId !== attemptId) { renderSpecial(); return null; }
      saved = true;
      rememberSpecialRound(nodeId, qid, { diagnosisSaved: true, selectedCause: cause, causeNote: note });
      if (specialViewingQuestion(nodeId, qid, attemptId)) {
        state.special.diagnosisSaved = true;
        state.special.variantsLoading = true;
        state.special.variantError = '';
      }
      renderSpecial();
      return apiGet('/api/learning/space/catalog/review/variants?questionId=' + encodeURIComponent(qid) + '&exclude=' + encodeURIComponent(qid));
    }).then(function (value) {
      if (!mounted || !value) return;
      var record = specialRoundRecord(nodeId, qid);
      if (!record || record.attemptId !== attemptId) return;
      var variants = value.variants || [];
      rememberSpecialRound(nodeId, qid, { variants: variants, variantError: '' });
      if (specialViewingQuestion(nodeId, qid, attemptId)) {
        state.special.variants = variants.slice();
        state.special.variantsLoading = false;
        renderSpecial();
      }
      refreshSpecialPlan();
    }).catch(function (error) {
      if (!mounted) return;
      state.special.diagnosisSaving = false;
      var record = specialRoundRecord(nodeId, qid);
      if (saved) {
        var variantError = error.message || '变式题读取失败';
        if (record && record.attemptId === attemptId) rememberSpecialRound(nodeId, qid, { variantError: variantError });
        if (specialViewingQuestion(nodeId, qid, attemptId)) {
          state.special.variantsLoading = false;
          state.special.variantError = variantError;
          renderSpecial();
        }
        return;
      }
      if (record && record.attemptId === attemptId && specialViewingQuestion(nodeId, qid, attemptId)) {
        state.special.variantsLoading = false;
        state.special.diagnosisError = error.message || '保存错因失败';
        renderSpecial();
      } else {
        renderSpecial();
        toast('保存错因失败：' + (error.message || '未知错误'));
      }
    });
  }
  function refreshSpecialPlan() {
    apiGet('/api/learning/space/catalog/review/plan').then(function (value) {
      if (!mounted) return;
      state.special.plan = value || null;
      state.special.planError = '';
      renderSpecial();
    }).catch(function (error) {
      if (!mounted) return;
      state.special.planError = error.message || '回访计划读取失败';
      renderSpecial();
    });
  }
  function openPlanQuestion(questionId) {
    if (!questionId) return;
    var item = null;
    var planList = (state.special.plan && state.special.plan.questions) || [];
    for (var i = 0; i < planList.length; i += 1) if (planList[i].questionId === questionId && planList[i].courseId === state.special.courseId) { item = planList[i]; break; }
    var question = null;
    for (var j = 0; j < state.special.questions.length; j += 1) if (state.special.questions[j].id === questionId) { question = state.special.questions[j]; break; }
    if (!item || !question) { toast('该错题不在当前课程列表中'); return; }
    var nodeId = item.nodeId || question.nodeId || '';
    state.special.reviewItem = null;
    var selected = specialLeafNodes().find(function (node) { return node.id === nodeId; });
    if (!selected) return;
    state.special.nodeId = nodeId;
    state.special.chapterId = selected.parent_id;
    state.special.view = 'node';
    state.special.expanded = true;
    state.special.typeFilter = '';
    forgetSpecialRound(nodeId, questionId);
    setSpecialDraft(nodeId, questionId, []);
    var filtered = specialFilteredQuestions();
    var index = 0;
    for (var k = 0; k < filtered.length; k += 1) if (filtered[k].id === questionId) { index = k; break; }
    state.special.questionIndex = index;
    state.special.reviewTarget = { questionId: questionId, stage: Number(item.stage) || 0 };
    applySpecialRound(nodeId, questionId);
    resetSpecialDetail();
    replaceHash('space/exam408/special/' + encodeURIComponent(state.special.courseId) + '/' + encodeURIComponent(nodeId));
    renderSpecial();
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
  function toggleSpecialFocus() {
    state.special.focus = !state.special.focus;
    renderSpecial();
  }
  function syncSpecialOptionMarks() {
    if (!target) return;
    target.querySelectorAll('.e4-option').forEach(function (label) {
      var input = label.querySelector('input[type="radio"], input[type="checkbox"]');
      if (!input) return;
      label.classList.toggle('is-checked', !!input.checked);
    });
  }
  function handleSpecialKeydown(event) {
    if (!mounted || !target) return;
    if (event.defaultPrevented || event.isComposing) return;
    if (document.querySelector('dialog[open], .e4-past-modal, [data-e4-dialog]')) return;
    var key = event.key || '';
    if (key === 'Escape') {
      if (state.special.focus) {
        event.preventDefault();
        toggleSpecialFocus();
      }
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    if (state.special.variant || state.special.reviewItem || !specialCurrentQuestion()) return;
    var active = document.activeElement;
    if (active) {
      var tag = (active.tagName || '').toLowerCase();
      var isOption = !!(active.matches && active.matches('input[name="e4-special-answer"]'));
      var onButton = tag === 'button';
      if (!isOption && (tag === 'input' || tag === 'textarea' || tag === 'select' || tag === 'a' || tag === 'summary' || active.isContentEditable)) return;
    }
    var current = specialCurrentQuestion();
    if (!current) return;
    var result = state.special.resultQuestionId === current.id ? state.special.result : null;
    var lower = key.length === 1 ? key.toLowerCase() : key;
    if (!result) {
      if ((current.type === 'single' || current.type === 'multiple') && lower.length === 1 && lower >= 'a' && lower <= 'd') {
        var optionIndex = lower.charCodeAt(0) - 97;
        var input = target.querySelector('input[name="e4-special-answer"][data-e4-option="' + optionIndex + '"]');
        if (input && !input.disabled) { event.preventDefault(); input.click(); }
        return;
      }
      if (current.type === 'boolean' && (lower === 't' || lower === 'f')) {
        var boolInput = target.querySelector('input[name="e4-special-answer"][data-e4-option="' + (lower === 't' ? 'true' : 'false') + '"]');
        if (boolInput && !boolInput.disabled) { event.preventDefault(); boolInput.click(); }
        return;
      }
      if (lower === 'Enter') {
        if (onButton) return;
        var submitButton = target.querySelector('[data-e4-special-submit]');
        if (submitButton && !submitButton.disabled) { event.preventDefault(); submitButton.click(); }
      }
      return;
    }
    if (lower === 'Enter') {
      if (onButton) return;
      var nextButton = target.querySelector('[data-e4-special-next]');
      if (nextButton) { event.preventDefault(); nextButton.click(); }
    }
  }
  function bindSpecial() {
    if (!target) return;
    target.querySelectorAll('[data-e4-chapter]').forEach(function (button) {
      button.onclick = function () {
        var id = button.dataset.e4Chapter;
        var sp = state.special;
        if (sp.chapterId === id && sp.view === 'guide' && !sp.reviewItem) {
          sp.expanded = !sp.expanded;
          renderSpecial();
        } else {
          sp.chapterId = id;
          drillView('guide');
        }
      };
    });
    var frequency = target.querySelector('.e4-freq');
    if (frequency) {
      frequency.ontoggle = function () {
        if (!frequency.open) return;
        var body = frequency.querySelector('.e4-freq-body');
        if (body.getBoundingClientRect().bottom > window.innerHeight) {
          frequency.closest('.ccv-practice__bar').scrollIntoView({ block: 'start' });
        }
      };
      frequency.onkeydown = function (event) {
        if (event.key === 'Escape' && frequency.open) {
          event.stopPropagation();
          frequency.open = false;
          frequency.querySelector('summary').focus();
        }
      };
      frequency.onfocusout = function (event) {
        if (!frequency.contains(event.relatedTarget)) frequency.open = false;
      };
    }
    var side = target.querySelector('[data-e4-side]');
    if (side) side.onclick = function () { state.special.side = !state.special.side; renderSpecial(); };
    target.querySelectorAll('[data-e4-view]').forEach(function (button) {
      button.onclick = function () { drillView(button.dataset.e4View); };
    });
    target.querySelectorAll('[data-e4-drill-type]').forEach(function (button) {
      button.onclick = function () { drillView('type', button.dataset.e4DrillType); };
    });
    target.querySelectorAll('[data-e4-text-answer]').forEach(function (field) {
      field.oninput = function () {
        var values = Array.from(target.querySelectorAll('[data-e4-text-answer]'), function (input) { return input.value; });
        setSpecialDraft(state.special.nodeId, specialCurrentQuestion().id, values);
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
    var toggleTree = target.querySelector('[data-e4-toggle-tree]');
    if (toggleTree) toggleTree.onclick = function () { state.special.treeOpen = !state.special.treeOpen; renderSpecial(); };
    target.querySelectorAll('[data-e4-focus-toggle]').forEach(function (button) {
      button.onclick = function () { toggleSpecialFocus(); };
    });
    target.querySelectorAll('.e4-option input[type="radio"], .e4-option input[type="checkbox"]').forEach(function (input) {
      input.onchange = function () {
        syncSpecialOptionMarks();
        if (input.name !== 'e4-special-answer') return;
        var question = specialCurrentQuestion();
        if (!question) return;
        var picks = Array.prototype.slice.call(target.querySelectorAll('input[name="e4-special-answer"]:checked')).map(function (item) { return item.value; });
        setSpecialDraft(state.special.nodeId, question.id, picks);
      };
    });
    var submit = target.querySelector('[data-e4-special-submit]');
    if (submit) submit.onclick = submitSpecialAnswer;
    target.querySelectorAll('[data-e4-cause]').forEach(function (button) {
      button.onclick = function () {
        var noteInput = target.querySelector('[data-e4-cause-note]');
        if (noteInput) state.special.causeNote = noteInput.value;
        state.special.selectedCause = button.dataset.e4Cause || '';
        state.special.diagnosisError = '';
        updateCurrentSpecialRound({ selectedCause: state.special.selectedCause, causeNote: state.special.causeNote });
        renderSpecial();
      };
    });
    var causeNote = target.querySelector('[data-e4-cause-note]');
    if (causeNote) causeNote.oninput = function () {
      state.special.causeNote = causeNote.value;
      updateCurrentSpecialRound({ causeNote: state.special.causeNote });
    };
    var diagnoseSave = target.querySelector('[data-e4-cause-save]');
    if (diagnoseSave) diagnoseSave.onclick = saveSpecialDiagnosis;
    target.querySelectorAll('[data-e4-variant-start]').forEach(function (button) {
      button.onclick = function () { startSpecialVariant(button.dataset.e4VariantStart || ''); };
    });
    var variantSubmit = target.querySelector('[data-e4-variant-submit]');
    if (variantSubmit) variantSubmit.onclick = submitSpecialVariant;
    var variantBack = target.querySelector('[data-e4-variant-back]');
    if (variantBack) variantBack.onclick = function () { state.special.variant = null; renderSpecial(); };
    target.querySelectorAll('[data-e4-plan-open]').forEach(function (button) {
      button.onclick = function () { openPlanQuestion(button.dataset.e4PlanOpen || ''); };
    });
    target.querySelectorAll('[data-e4-special-jump]').forEach(function (button) {
      button.onclick = function () { showSpecialQuestionAt(Number(button.dataset.e4SpecialJump) || 0); };
    });
    var feedbackButton = target.querySelector('[data-e4-special-feedback]');
    if (feedbackButton) feedbackButton.onclick = function () { saveSpecialFeedback(specialCurrentQuestion()); };
    var next = target.querySelector('[data-e4-special-next]');
    if (next) next.onclick = function () {
      var list = specialFilteredQuestions();
      if (!list.length) return;
      var nextIndex = (Math.min(state.special.questionIndex, list.length - 1) + 1) % list.length;
      showSpecialQuestionAt(nextIndex);
    };
    var retry = target.querySelector('[data-e4-special-retry]');
    if (retry) retry.onclick = function () {
      var question = specialCurrentQuestion();
      if (question) {
        forgetSpecialRound(state.special.nodeId, question.id);
        setSpecialDraft(state.special.nodeId, question.id, []);
      }
      applySpecialRound(state.special.nodeId, question ? question.id : '');
      state.special.diagnosisSaving = false;
      renderSpecial();
    };
    syncSpecialOptionMarks();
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
    } else if (['fill', 'short', 'comprehensive'].includes(question.type)) {
      var values = Array.from(target.querySelectorAll('[data-e4-text-answer]'), function (input) { return input.value.trim(); });
      if (!values.length || values.some(function (value) { return !value; })) { toast('请填写完整答案'); return; }
      answer = question.type === 'fill' ? values : values[0];
    } else {
      toast('该题型暂不支持在专项中作答');
      return;
    }
    var button = target.querySelector('[data-e4-special-submit]');
    if (button) { button.disabled = true; button.textContent = '提交中…'; }
    var reviewStage;
    if (state.special.reviewTarget && state.special.reviewTarget.questionId === question.id) reviewStage = Math.min(2, (Number(state.special.reviewTarget.stage) || 0) + 1);
    var nodeId = state.special.nodeId;
    var questionId = question.id;
    postJson('/api/learning/space/catalog/attempts', {
      questionId: detail.id,
      questionVersion: detail.version,
      scene: detail.scene || 'course',
      answer: answer,
      reviewStage: reviewStage,
      operationId: 'e4sp-' + uuid()
    }).then(function (value) {
      if (!mounted) return;
      var attempt = value.attempt || {};
      var evidence = attempt.evidence || {};
      if (evidence.result && evidence.result.userAnswer == null) evidence.result.userAnswer = answer;
      state.special.answered.add(questionId);
      rememberSpecialRound(nodeId, questionId, {
        result: evidence.result || { status: 'pending-review' },
        attemptId: attempt.id || '',
        selectedCause: '', causeNote: '', diagnosisSaved: false,
        variants: [], variantError: ''
      });
      setSpecialDraft(nodeId, questionId, []);
      if (state.special.reviewTarget && state.special.reviewTarget.questionId === questionId) state.special.reviewTarget = null;
      if (specialOnQuestion(nodeId, questionId)) {
        applySpecialRound(nodeId, questionId);
        renderSpecial();
      }
      refreshSpecialPlan();
    }).catch(function (error) {
      if (!mounted) return;
      if (specialOnQuestion(nodeId, questionId)) {
        var currentButton = target.querySelector('[data-e4-special-submit]');
        if (currentButton) { currentButton.disabled = false; currentButton.textContent = '提交答案'; }
      }
      toast('提交失败：' + (error.message || '未知错误'));
    });
  }

  /* ------------------------------------------------------------ 4. 模拟考试 */
  function openPapersRoute() {
    currentRetry = openPapersRoute;
    state.papers.selection = null;
    stopAiPolling();
    var token = ++seq;
    setLoading('正在读取模拟试卷…');
    Promise.all([
      apiGet(MOCK_EXAMS + '?library=1'),
      apiGet('/api/learning/space/catalog/exams/ai/templates').catch(function () { return { templates: [] }; }),
      apiGet('/api/learning/space/catalog/exams/ai/requests').then(function (value) {
        return value;
      }).catch(function (error) {
        return { requests: [], error: error };
      })
    ]).then(function (values) {
      if (!guard(token)) return;
      var ai = state.papers.ai;
      ai.requests = [];
      ai.unavailable = false; ai.error = ''; ai.createError = ''; ai.actionError = '';
      ai.creating = false; ai.selectedId = '';
      ai.detail = null; ai.detailError = ''; ai.canceling = '';
      loadMockLibrary(values[0]);
      state.papers.templates = values[1].templates || [];
      if (!state.papers.tab) state.papers.tab = 'featured';
      state.papers.error = '';
      if (values[2].error) {
        ai.unavailable = true;
        ai.error = aiRequestError(values[2].error);
      } else {
        ai.requests = values[2].requests || [];
        ai.nextName = values[2].nextAiName;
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
  var MOCK_EXAMS = '/api/learning/space/catalog/exams';
  function loadMockLibrary(value) {
    state.papers.exams = value.exams || [];
    state.papers.library = value.mockPapers || [];
    state.papers.standardTasks = value.standardTasks || [];
    state.papers.nextStandardName = value.nextStandardName;
  }
  function mockPaperCover(index) {
    return '<div class="e4-featured-cover e4-cover-' + (index % 5) + '" aria-hidden="true">' +
      '<span class="e4-cover-star">✦</span><span class="e4-cover-kicker">408 · 全真模拟</span><b>' +
      String(index + 1).padStart(2, '0') + '</b><i></i><span class="e4-cover-foot">STARWAY MOCK PAPER</span></div>';
  }
  function featuredCard(template, index) {
    var meta = templateMeta(template);
    return '<article class="e4-featured-card e4-featured-card-v2">' + mockPaperCover(index) +
      '<div class="e4-featured-main"><div class="e4-featured-title"><h3>' + escapeHtml(meta.title) + '</h3>' + chip('已审核', 'ok') + '</div><p class="e4-meta">' + meta.questions + ' 题 · ' + meta.score + ' 分 · ' + meta.minutes + ' 分钟 · 原创 AI 卷</p><p class="e4-meta">开始考试后生成属于当前账号的独立快照；开考前后已作答记录互不影响。</p></div><button type="button" class="e4-btn e4-btn-primary" data-e4-start-template="' + escapeHtml(template.id) + '">开始考试</button></article>';
  }
  function focusText(subjects) {
    return !subjects || subjects.length === 4 ? '综合试卷' : '侧重 ' + subjects.join('、');
  }
  function examIllustration(generating) {
    var sheet = `<rect width="56" height="72" rx="5" fill="#fafaff"/>
      <path d="M8 10h26m-26 5h17" stroke="#6866b1" stroke-width="3" stroke-linecap="round"/>
      <path d="M7 22h42M19 31h28M19 42h22M19 53h26M8 63h21" stroke="#c6cae6" stroke-width="2" stroke-linecap="round"/>
      <g stroke="#989bd1" fill="none"><rect x="8" y="28" width="6" height="6" rx="1.5"/>
        <rect x="8" y="39" width="6" height="6" rx="1.5"/><rect x="8" y="50" width="6" height="6" rx="1.5"/></g>
      <path d="m9 30 2 2 5-6m-7 16 2 2 5-6" stroke="#32a692" stroke-width="1.8" fill="none" stroke-linecap="round"/>`;
    return `<svg class="e4-exam-art" aria-hidden="true" viewBox="0 0 116 102" fill="none">
      <ellipse cx="58" cy="91" rx="42" ry="5" fill="#141538" opacity=".16"/>
      ${generating ? `<rect x="15" y="54" width="86" height="33" rx="9" fill="#7775d4"/>
        <rect x="15" y="49" width="86" height="29" rx="9" fill="#b6b0ff"/>
        <rect x="23" y="54" width="70" height="9" rx="4" fill="#474581"/>
        <g transform="translate(30 9) scale(1 .68)">${sheet}</g>
        <rect x="24" y="71" width="68" height="7" rx="3" fill="#4e4c89"/>
        <path d="M31 75h54l6 16H25z" fill="#dfe5ff"/>
        <path d="M37 81h40m-42 5h34" stroke="#989bd1" stroke-width="2"/>
        <circle cx="93" cy="68" r="2.5" fill="#58ffcd"/>
        <path d="M88 3q2 14 14 16-12 2-14 16-2-14-14-16Q86 17 88 3" fill="#ffce7e"/>
        <path d="M103 26q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8M16 17q1 9 9 10-8 1-9 10-1-9-9-10 8-1 9-10" fill="#bbb1ff"/>` :
        `<rect x="25" y="15" width="57" height="73" rx="5" transform="rotate(-13 53 51)" fill="#9998e5"/>
        <rect x="30" y="14" width="57" height="74" rx="5" transform="rotate(-3 58 51)" fill="#c3c6fb"/>
        <g transform="translate(36 9) rotate(7 28 36)">${sheet}
          <path d="M43 14V6a3 3 0 0 1 6 0v7a2 2 0 0 1-4 0V8" stroke="#9a93ed" stroke-width="1.6" stroke-linecap="round"/></g>
        <g transform="translate(95 33) rotate(32)">
          <rect width="10" height="54" rx="3" fill="#ffca73"/>
          <path d="M6 8h4v46H6z" fill="#eda457"/><path d="M0 54h10L5 65z" fill="#ffe1c0"/>
          <path d="M3 61h4l-2 4zM0 6h10v4H0z" fill="#645f9d"/></g>`}
    </svg>`;
  }
  function paperHistory(paper, index) {
    var attempts = paper.attempts || [];
    if (!attempts.length) return '';
    return `<ol hidden class="e4-paper-history" id="e4-history-${index}">
      ${attempts.slice().reverse().map(function (attempt, offset) {
        var pending = attempt.pendingPoints ? ' · 待评 ' + number(attempt.pendingPoints) + ' 分' : '';
        var score = attempt.score == null ? '暂无成绩' : number(attempt.score) + ' / ' + number(attempt.maxScore) + ' 分';
        return `<li><a href="#space/exam408/report/${encodeURIComponent(attempt.id)}">
          <span>第 ${attempts.length - offset} 次</span><time>${escapeHtml(fmtDateTime(attempt.submittedAt))}</time>
          <strong>${escapeHtml(score + pending)}</strong><span class="e4-history-review">试卷回顾 ›</span>
        </a></li>`;
      }).join('')}
    </ol>`;
  }
  function myPaperCard(paper, index) {
    var attempts = paper.attempts || [];
    var latest = attempts[attempts.length - 1];
    var status = paper.current && paper.current.status;
    var kind = { featured: '精选模拟卷', standard: '随机组卷', ai: 'AI 原创卷' }[paper.kind];
    var primary = paper.current
      ? linkButton('#space/exam408/paper/' + encodeURIComponent(paper.current.id), status === 'running' ? '继续考试' : '开始考试', 'e4-btn-primary')
      : latest ? '<button type="button" class="e4-btn e4-btn-primary" data-e4-paper-retry="' + escapeHtml(latest.id) + '">再做一次</button>' : '';
    var id = escapeHtml(paper.id);
    var selected = state.papers.selection;
    var count = '已做 ' + attempts.length + ' 次';
    var toggle = attempts.length
      ? `<button type="button" class="e4-done-count" aria-expanded="false" aria-controls="e4-history-${index}">${count}<span aria-hidden="true"></span></button>`
      : `<span class="e4-done-count">${count}</span>`;
    return `<article class="e4-featured-card e4-my-paper">
      ${selected ? `<input type="checkbox" data-e4-pick="${id}" aria-label="选择${escapeHtml(paper.title)}" ${selected.has(paper.id) ? 'checked' : ''}>` : ''}
      <div class="e4-library-cover">${examIllustration(false)}</div>
      <div class="e4-featured-main">
        <div class="e4-featured-title"><h3>${escapeHtml(paper.title)}</h3>
          ${status ? chip(paperStatusLabel(status), paperStatusTone(status)) : chip('已完成', 'ok')}
        </div>
        <p class="e4-meta">${escapeHtml(kind)}${paper.kind === 'featured' ? '' : ' · ' + escapeHtml(focusText(paper.focusSubjects))} · ${number(paper.questionCount)} 题 · ${number(paper.totalScore)} 分 · ${number(paper.durationMinutes)} 分钟</p>
        ${toggle}
      </div>
      ${selected ? '' : `<div class="e4-my-paper-actions">${primary}
        <button type="button" class="e4-trash" data-e4-paper-delete="${id}" title="删除试卷" aria-label="删除试卷">
          ${trashIcon()}
        </button>
      </div>`}
      ${paperHistory(paper, index)}
    </article>`;
  }
  function bindPaperLibrary() {
    var pane = target.querySelector('[data-e4-papers-pane="mine"]');
    pane.querySelectorAll('button.e4-done-count').forEach(function (button) {
      button.onclick = function () {
        var list = document.getElementById(button.getAttribute('aria-controls'));
        list.hidden = !list.hidden;
        button.setAttribute('aria-expanded', String(!list.hidden));
      };
    });
    var batch = target.querySelector('[data-e4-batch]');
    if (!batch || state.papers.removing) return;
    var selection = state.papers.selection;
    batch.onclick = function () {
      state.papers.selection = selection ? null : new Set();
      renderPapers();
      target.querySelector('[data-e4-batch]').focus();
    };
    if (!selection) return;
    var all = pane.querySelector('[data-e4-pick-all]');
    var remove = pane.querySelector('[data-e4-batch-delete]');
    var boxes = pane.querySelectorAll('[data-e4-pick]');
    function update() {
      all.checked = selection.size === boxes.length;
      all.indeterminate = selection.size > 0 && !all.checked;
      remove.disabled = !selection.size;
      pane.querySelector('[data-e4-picked]').textContent = '已选 ' + selection.size + ' 份';
    }
    boxes.forEach(function (box) {
      box.onchange = function () {
        if (box.checked) selection.add(box.dataset.e4Pick);
        else selection.delete(box.dataset.e4Pick);
        update();
      };
    });
    all.onchange = function () {
      selection.clear();
      boxes.forEach(function (box) {
        box.checked = all.checked;
        if (box.checked) selection.add(box.dataset.e4Pick);
      });
      update();
    };
    remove.onclick = function () { removeMockPapers(Array.from(selection)); };
    update();
  }
  function renderPapers() {
    if (!target) return;
    var templates = state.papers.templates || [];
    var mine = state.papers.library || [];
    var ai = state.papers.ai || {};
    var tab = state.papers.tab || 'featured';
    var gapsHtml = '';
    if (state.papers.gaps && state.papers.gaps.length) {
      gapsHtml = '<section class="e4-panel e4-gaps" role="alert"><div class="e4-panel-head"><h2>标准卷暂时无法生成</h2>' + chip('服务端真实缺口', 'warn') + '</div><ul class="e4-gap-list">' + state.papers.gaps.map(function (gap) { return '<li><b>第 ' + escapeHtml(gap.position) + ' 题</b> · ' + escapeHtml(gap.subject || '') + ' · ' + escapeHtml(typeLabel(gap.type)) + ' · ' + escapeHtml(gap.points) + ' 分 · 可选 ' + escapeHtml(gap.eligible == null ? 0 : gap.eligible) + ' 道</li>'; }).join('') + '</ul><p class="e4-footnote">题目池暂未满足标准蓝图；不会用旧卷或未审核题目补位。</p></section>';
    }
    var featured = templates.length ? templates.map(featuredCard).join('') : emptyState('auto_awesome', '暂无精选模拟卷', '可先使用上方标准随机组卷，或创建 AI 实时原创卷。', '');
    var selection = state.papers.selection;
    var batchButton = tab === 'mine' && mine.length
      ? `<button type="button" class="e4-batch-toggle" data-e4-batch ${state.papers.removing ? 'disabled' : ''}>${selection ? '取消' : '批量操作'}</button>` : '';
    var toolbar = selection ? `<div class="e4-batch-bar">
      <label><input type="checkbox" data-e4-pick-all>全选</label>
      <span aria-live="polite" data-e4-picked></span>
      <button type="button" data-e4-batch-delete>删除所选</button>
    </div>` : '';
    var mineHtml = state.papers.removing ? '<p class="e4-meta" role="status">正在删除试卷…</p>' :
      mine.length ? toolbar + '<div class="e4-featured-list">' + mine.map(myPaperCard).join('') + '</div>' :
      emptyState('edit_note', '还没有试卷', '生成试卷或从精选卷开始考试后，记录会出现在这里。', '');
    var tabs = [['featured', '精选模拟卷'], ['mine', '我的试卷'], ['jobs', '生成任务']];
    target.innerHTML = '<div class="e4-root">' + pageHead({
      eyebrow: 'MOCK EXAM · 408',
      title: '模拟考试',
      back: { href: ROUTES.home, label: '备考中心' },
      sub: '47 题 · 150 分 · 180 分钟',
      actions: linkButton(ROUTES.analysis, '学情分析')
    }) +
      '<div class="e4-exam-actions">' +
      generationAction('shuffle', '标准随机组卷', '从已审核题库抽题', 'data-e4-create', state.papers.creating) +
      generationAction('auto_awesome', 'AI 原创命题', '实时命题并逐题审核', 'data-e4-ai-create', ai.creating || firstActiveAiRequest()) +
      '</div>' +
      (state.papers.error ? '<div class="e4-banner e4-banner-error" role="alert"><div><strong>组卷失败</strong><p>' + escapeHtml(state.papers.error) + '</p></div></div>' : '') + gapsHtml +
      '<div class="e4-tabs-line"><div class="e4-papers-tabs" role="tablist" aria-label="模拟考试">' + tabs.map(function (item) { return '<button type="button" role="tab" aria-selected="' + (tab === item[0]) + '" class="e4-papers-tab' + (tab === item[0] ? ' is-active' : '') + '" data-e4-papers-tab="' + item[0] + '">' + item[1] + '</button>'; }).join('') + '</div>' + batchButton + '</div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="featured"' + (tab === 'featured' ? '' : ' hidden') + '><div class="e4-featured-list">' + featured + '</div><p class="e4-footnote">五套精选卷来自已通过真实 API 生成与审核的资产；开考时复制为当前账号的独立快照，不共享作答和成绩。</p></div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="mine"' + (tab === 'mine' ? '' : ' hidden') + '>' + mineHtml + '</div>' +
      '<div class="e4-papers-pane" data-e4-papers-pane="jobs"' + (tab === 'jobs' ? '' : ' hidden') + '>' + aiSectionHtml() + '</div>' +
      '</div>';
    var create = target.querySelector('[data-e4-create]'); if (create) create.onclick = function () { openGenerationDialog('standard'); };
    target.querySelectorAll('[data-e4-paper-retry], [data-e4-paper-delete]').forEach(function (button) {
      button.onclick = function () {
        if (button.dataset.e4PaperRetry) retryMockPaper(button);
        else removeMockPapers([button.dataset.e4PaperDelete]);
      };
    });
    bindPaperLibrary();
    target.querySelectorAll('[data-e4-papers-tab]').forEach(function (button) { button.onclick = function () { state.papers.selection = null; state.papers.tab = button.dataset.e4PapersTab; renderPapers(); }; });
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
  function generationAction(icon, title, note, attribute, busy) {
    return `<section class="e4-exam-action">
      <span class="e4-exam-action-icon material-symbols-outlined" aria-hidden="true">${icon}</span>
      <div><h2>${title}</h2><p>${note}</p></div>
      <button type="button" class="e4-btn e4-btn-primary" ${attribute} ${busy ? 'disabled' : ''}>生成试卷</button>
    </section>`;
  }

  function openGenerationDialog(mode) {
    var ai = mode === 'ai';
    var next = ai ? (aiState().nextName || 'AI 原创卷' + (aiState().requests.length + 1)) :
      (state.papers.nextStandardName || '随机组卷1');
    var dialog = document.createElement('dialog');
    dialog.className = 'e4-generation-dialog';
    dialog.setAttribute('aria-labelledby', 'e4-gen-title');
    dialog.innerHTML = `<form>
      <h2 id="e4-gen-title">${ai ? 'AI 原创命题' : '标准随机组卷'}</h2>
      <label class="e4-gen-name">试卷名称<input name="paperName" type="text" maxlength="80" value="${escapeHtml(next)}" autofocus></label>
      <fieldset>
        <legend>侧重科目</legend>
        <div class="e4-gen-options">${SUBJECTS.map(function (subject) {
          return `<label><input type="checkbox" name="focus" value="${subject.name}" checked> ${subject.name}</label>`;
        }).join('')}</div>
        <p class="e4-meta">全选为综合试卷。选择部分科目会增加这些科目的选择题占比。</p>
      </fieldset>
      ${ai ? '<p class="e4-meta">提交后会调用命题模型，并在后台审核题目。</p>' : ''}
      <div class="e4-gen-footer">
        <button type="button" class="e4-btn" data-e4-gen-cancel>取消</button>
        <button type="submit" class="e4-btn e4-btn-primary">确认生成</button>
      </div>
    </form>`;
    target.querySelector('.e4-root').appendChild(dialog);
    var form = dialog.querySelector('form');
    var subjects = Array.from(form.querySelectorAll('[name="focus"]'));
    var submit = form.querySelector('[type="submit"]');
    form.onchange = function () { submit.disabled = !subjects.some(function (option) { return option.checked; }); };
    dialog.querySelector('[data-e4-gen-cancel]').onclick = function () { dialog.close(); };
    dialog.addEventListener('close', function () { dialog.remove(); }, { once: true });
    form.onsubmit = function (event) {
      event.preventDefault();
      var focus = subjects.filter(function (option) { return option.checked; }).map(function (option) { return option.value; });
      if (!focus.length) return;
      var name = form.elements.paperName.value.trim();
      var options = { name: name === next ? '' : name, focusSubjects: focus };
      var key = mode + JSON.stringify(options);
      var operations = state.papers.operations || (state.papers.operations = new Map());
      if (!operations.has(key)) operations.set(key, 'e4-' + crypto.randomUUID());
      options.operationId = operations.get(key);
      dialog.close();
      state.papers.tab = 'jobs';
      state.papers.error = '';
      state.papers.gaps = null;
      var created = ai ? createAiExam(options) : createStandardExam(options, name || next);
      created.then(function (accepted) { if (accepted) operations.delete(key); });
    };
    dialog.showModal();
  }

  async function removeMockPapers(ids) {
    if (!ids.length || state.papers.removing) return;
    var message = '从「我的试卷」删除选中的 ' + ids.length + ' 份试卷？对应的作答记录将从列表移除，进行中的考试将结束。';
    if (!root.confirm(message)) return;
    var token = seq;
    state.papers.removing = true;
    var failures = [];
    try {
      renderPapers();
      // Each request updates a whole attempt group in its own database transaction.
      for (var id of ids) {
        try {
          var result = await rawJson(MOCK_EXAMS + '/' + encodeURIComponent(id), { method: 'DELETE' });
          if (!result.ok || !result.data || !result.data.ok) failures.push(id);
        } catch (error) {
          failures.push(id);
        }
      }
    } finally {
      state.papers.removing = false;
    }
    if (!guard(token) && !target?.querySelector('[data-e4-papers-pane="mine"]')) return;
    if (failures.length) toast('有 ' + failures.length + ' 份试卷删除失败，请重试');
    openPapersRoute();
  }

  function retryMockPaper(button) {
    button.disabled = true;
    var token = seq;
    postJson(MOCK_EXAMS + '/' + encodeURIComponent(button.dataset.e4PaperRetry) + '/retry', {}).then(function (value) {
      if (guard(token)) location.hash = 'space/exam408/paper/' + encodeURIComponent(value.paper.id);
    }).catch(function (error) {
      if (!guard(token)) return;
      button.disabled = false;
      toast(error.message || '操作失败');
    });
  }
  function createStandardExam(options, title) {
    if (state.papers.creating) return Promise.resolve(false);
    var token = seq;
    state.papers.creating = true;
    state.papers.pendingStandard = { title: title, status: 'running', focusSubjects: options.focusSubjects };
    renderPapers();
    return postJson(MOCK_EXAMS, options).then(function (value) {
      state.papers.creating = false;
      state.papers.pendingStandard = null;
      if (!guard(token)) return true;
      var task = value.task;
      if (task && task.gaps) state.papers.gaps = task.gaps;
      return apiGet(MOCK_EXAMS + '?library=1').then(function (listing) {
        if (guard(token)) {
          loadMockLibrary(listing);
          renderPapers();
        }
        return true;
      });
    }).catch(function (error) {
      state.papers.creating = false;
      state.papers.pendingStandard = null;
      if (guard(token)) {
        state.papers.error = error.message || '组卷请求失败';
        renderPapers();
      }
      return false;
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
    if (!(state.papers.library || []).some(function (group) {
      return group.id === request.paperId || (group.current && group.current.id === request.paperId) ||
        group.attempts.some(function (attempt) { return attempt.id === request.paperId; });
    })) return null;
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
      examIllustration(true) +
      '<button type="button" class="e4-ai-row-main" data-e4-ai-select="' + escapeHtml(request.requestId) + '" aria-pressed="' + (selected ? 'true' : 'false') + '">' +
        '<span class="e4-ai-row-top"><strong>' + escapeHtml(request.title || 'AI 原创卷') + '</strong>' + chip(meta.label, meta.tone) +
          (stage ? '<span class="e4-ai-row-stage">' + escapeHtml(stage) + '</span>' : '') +
          '<span class="e4-meta">完成 ' + number(progress.approved) + ' / ' + number(progress.total) + '</span>' +
          '<span class="e4-meta">重试 ' + retries + ' 次</span>' +
          (slots.retryPending ? '<span class="e4-meta">待重试槽位 ' + slots.retryPending + '</span>' : '') +
          (slots.exhausted ? '<span class="e4-chip e4-chip-red">重试耗尽 ' + slots.exhausted + ' 槽位</span>' : '') +
        '</span>' +
        generationProgress(request) +
        '<span class="e4-ai-row-meta"><span class="e4-meta">创建 ' + escapeHtml(fmtDateTime(request.createdAt)) + ' · 更新 ' + escapeHtml(fmtDateTime(request.updatedAt)) + '</span>' + failure + '</span>' +
      '</button>' +
      (actions ? '<div class="e4-ai-row-actions">' + actions + '</div>' : '') +
    '</li>';
  }
  function generationProgress(request) {
    var progress = request.progress;
    var percent = progress ? Math.max(0, Math.min(100, number(progress.percent))) : null;
    var eta = request.estimatedRemainingSeconds;
    var timing = request.status === 'succeeded' ? '已完成' : '';
    if (isAiActive(request)) {
      timing = eta == null ? (request.status === 'queued' ? '排队中，等待开始' : '预计剩余时间计算中') :
        '预计剩余 ' + (eta < 60 ? '不到 1 分钟' : Math.ceil(eta / 60) + ' 分钟');
    }
    var label = percent == null ? '正在组卷' : '生成进度 ' + percent + '%';
    return `<span class="e4-task-progress">
      <progress max="100" ${percent == null ? '' : 'value="' + percent + '"'} aria-label="${label}"></progress>
      <span>${percent == null ? '' : percent + '%'}</span>
    </span><span class="e4-meta">${escapeHtml(focusText(request.focusSubjects))}${timing ? ' · ' + timing : ''}</span>`;
  }
  function standardTaskRow(request) {
    var status = aiStatusMeta(request.status);
    var link = request.paperId ? aiPaperLink(request) : null;
    return `<li class="e4-ai-row">${examIllustration(true)}<div class="e4-ai-row-main e4-standard-task">
      <span class="e4-ai-row-top"><strong>${escapeHtml(request.title)}</strong>${chip(status.label, status.tone)}</span>
      ${generationProgress(request)}
      ${request.error ? '<span class="e4-ai-row-error">' + escapeHtml(request.error.reason) + '</span>' : ''}
      ${request.createdAt ? '<span class="e4-meta">' + escapeHtml(fmtDateTime(request.createdAt)) + '</span>' : ''}
    </div>${link ? linkButton(link.href, link.label) : ''}</li>`;
  }
  function aiListHtml() {
    var tasks = (state.papers.standardTasks || []).concat(aiState().requests || []);
    tasks.sort(function (a, b) { return String(b.updatedAt || '').localeCompare(String(a.updatedAt || '')); });
    if (state.papers.pendingStandard) tasks.unshift(state.papers.pendingStandard);
    if (!tasks.length) return '<p class="e4-meta e4-ai-empty">还没有生成任务。</p>';
    return '<ul class="e4-ai-list">' + tasks.map(function (task) {
      return task.mode === 'standard' || task === state.papers.pendingStandard ? standardTaskRow(task) : aiListRow(task);
    }).join('') + '</ul>';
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
  function aiSectionHtml() {
    var ai = aiState();
    var message = ai.createError || ai.actionError;
    return `<section class="e4-panel e4-ai-section" data-e4-ai-section aria-labelledby="e4-ai-title">
      <div class="e4-panel-head"><h2 id="e4-ai-title">生成任务</h2></div>
      ${message ? '<p class="e4-ai-row-error" role="alert">' + escapeHtml(message) + '</p>' : ''}
      ${ai.creating ? '<p class="e4-meta" role="status">正在提交 AI 命题任务…</p>' : ''}
      ${ai.unavailable ? '<p class="e4-meta" role="status">' + escapeHtml(ai.error) + '</p>' : ''}
      <div data-e4-ai-list>${aiListHtml()}</div>
      <div class="e4-ai-detail" data-e4-ai-detail ${ai.selectedId ? '' : 'hidden'}>${ai.selectedId ? aiDetailHtml() : ''}</div>
    </section>`;
  }
  function renderAiPanels() {
    if (!target) return;
    var ai = aiState();
    var list = target.querySelector('[data-e4-ai-list]');
    if (list) list.innerHTML = aiListHtml();
    var detail = target.querySelector('[data-e4-ai-detail]');
    if (detail) {
      detail.hidden = !ai.selectedId;
      detail.innerHTML = ai.selectedId ? aiDetailHtml() : '';
    }
    var create = target.querySelector('[data-e4-ai-create]');
    if (create) create.disabled = !!(ai.creating || firstActiveAiRequest());
    bindAiEvents();
  }
  function bindAiEvents() {
    if (!target) return;
    var create = target.querySelector('[data-e4-ai-create]');
    if (create) create.onclick = function () { openGenerationDialog('ai'); };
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
  function createAiExam(options) {
    var ai = aiState(), token = seq;
    if (ai.creating || firstActiveAiRequest()) return Promise.resolve(false);
    ai.creating = true;
    ai.createError = '';
    ai.actionError = '';
    renderPapers();
    return postJson(MOCK_EXAMS + '/ai/requests', options).then(function (value) {
      ai.creating = false;
      if (!guard(token)) return true;
      var request = value && value.request;
      if (!request || !request.requestId) throw new Error('服务端未返回任务记录');
      ai.nextName = value.nextAiName || '';
      ai.selectedId = request.requestId;
      ai.detail = request;
      upsertAiRequest(request);
      renderPapers();
      if (isAiActive(request)) startAiPolling();
      else finishAiTerminal(request);
      return true;
    }).catch(function (error) {
      ai.creating = false;
      if (guard(token)) {
        ai.createError = aiRequestError(error);
        renderPapers();
      }
      return false;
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
    if (!mounted || !firstActiveAiRequest() || ai.pollTimer) return;
    var gen = ai.pollGen;
    ai.pollTimer = setTimeout(function () {
      ai.pollTimer = null;
      pollAiTick(gen);
    }, 2000);
  }
  function pollAiTick(gen) {
    var ai = aiState();
    if (!mounted || gen !== ai.pollGen) return;
    var active = firstActiveAiRequest();
    if (!active) return;
    var requestId = active.requestId;
    apiGet(MOCK_EXAMS + '/ai/requests/' + encodeURIComponent(requestId)).then(function (value) {
      if (!mounted || gen !== ai.pollGen) return;
      var request = value.request;
      if (ai.selectedId === requestId) applyAiDetail(request);
      else {
        upsertAiRequest(request);
        renderAiPanels();
      }
      if (!isAiActive(request)) finishAiTerminal(request);
      startAiPolling();
    }).catch(function (error) {
      if (!mounted || gen !== ai.pollGen) return;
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
      var token = seq;
      apiGet(MOCK_EXAMS + '?library=1').then(function (value) {
        if (!guard(token)) return;
        loadMockLibrary(value);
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
      else if (request.status === 'succeeded' && !aiPaperLink(request) &&
          ((state.papers.exams || []).every(function (paper) { return paper.id !== request.paperId; }))) {
        finishAiTerminal(request);
      }
      startAiPolling();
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
  function openPaperRoute(paperId, year) {
    currentRetry = function () { openPaperRoute(paperId, year); };
    var token = ++seq;
    setLoading('正在读取试卷…');
    apiGet('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId)).then(function (value) {
      if (!guard(token)) return;
      var paper = value.paper;
      if (!paper || !paper.questions) throw new Error('试卷数据不完整');
      if (year && (paper.mode !== 'past_exam' || String(paper.exam_year) !== year)) throw new Error('试卷与年份不符');
      if (paper.status === 'submitted') { replaceHash(reportRoute(paper).slice(1)); openReportRoute(paper.id, year); return; }
      if (!year && paper.mode === 'past_exam') replaceHash(pastRoute(paper.exam_year, 'train', paper.id).slice(1));
      if (paper.status === 'running') { startExamView(paper); return; }
      if (paper.status !== 'ready') throw new Error('这次考试已结束');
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
    var injections = paper.reviewInjections || [];
    var injectionHtml = injections.length ? '<div class="e4-review-insert" role="note">' +
      '<b>回访专练 · 本卷已插入 ' + injections.length + ' 道同考点新题</b>' +
      '<span>来自你以往错过的知识点：' + injections.map(function (item) {
        return escapeHtml(item.nodeTitle || item.nodeId || '知识点');
      }).join('、') + '。答对后会推进对应错题的回访计划。</span></div>' : '';
    target.innerHTML = '<div class="e4-root">' +
      pageHead({
        eyebrow: 'MOCK EXAM · READY',
        title: '全真模拟考试',
        back: { href: ROUTES.papers, label: '模拟考试列表' },
        sub: '考前确认：开考后服务器开始计时，中途刷新会以服务端剩余时间恢复，交卷前不展示答案。'
      }) +
      '<section class="e4-panel e4-ready">' +
        '<div class="e4-ready-main"><h2>' + escapeHtml(paper.title || '计算机学科专业基础 · 模拟卷') + '</h2>' +
          '<p class="e4-meta">' + escapeHtml(shortId(paper.id)) + ' · ' + questions.length + ' 题 · ' + number(paper.total_score) + ' 分 · ' + number(paper.duration_minutes) + ' 分钟' + (paper.blueprintVersion ? ' · 蓝图 v' + escapeHtml(paper.blueprintVersion) : '') + '</p>' +
          '<p class="e4-meta e4-paper-id">试卷 ID：' + escapeHtml(paper.id) + '</p>' +
          '<p class="e4-meta">' + escapeHtml(composition) + '</p>' +
          injectionHtml +
        '</div>' +
        '<div class="e4-ready-actions"><button type="button" class="e4-btn e4-btn-primary e4-btn-lg" data-e4-start>开始考试</button>' +
        '<a class="e4-btn" href="' + ROUTES.papers + '">返回列表</a></div>' +
      '</section>' +
      '<div class="e4-ready-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>考试须知</h2></div><ul class="e4-rules">' +
          '<li>开始后由服务端计时 ' + number(paper.duration_minutes) + ' 分钟；剩余时间以服务端为准，刷新不会重置。</li>' +
          '<li>用右侧答题卡跳转题目。支持标记题目，修改自动保存。</li>' +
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
        '<div class="e4-sit-id"><a class="e4-sit-exit" href="' + examListRoute(paper) + '" data-e4-exit>退出考试</a>' +
          '<p class="e4-eyebrow">' + (paper.mode === 'past_exam' ? paper.exam_year + ' 年真题 · 整套练习' : '408 全真模拟 · 服务器计时') + '</p>' +
          '<h1 class="e4-sit-title">' + escapeHtml(paper.title || '计算机学科专业基础') + '</h1>' +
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
        '<div class="e4-sit-progress"><div class="e4-sit-progress-copy">已答 <b data-e4-answered>0</b> / ' + questions.length + ' · 标记 <b data-e4-marked-count>0</b></div>' +
        '<div class="e4-sit-meter" role="progressbar" aria-label="作答进度" aria-valuemin="0" aria-valuemax="' + questions.length + '" aria-valuenow="0" data-e4-progress><i data-e4-progress-fill style="width:0%"></i></div></div>' +
        '<div class="e4-single-nav" data-e4-single-nav hidden><button type="button" class="e4-btn" data-e4-prev>上一题</button>' +
          '<span data-e4-single-label class="e4-meta">第 ' + state.exam.currentPos + ' 题</span>' +
          '<button type="button" class="e4-btn" data-e4-next>下一题</button></div>' +
        '<button type="button" class="e4-btn e4-mobile-sheet-btn e4-toolbar-sheet-btn" data-e4-sheet-toggle aria-expanded="false" aria-controls="e4-sheet">答题卡</button>' +
        '<div class="e4-sit-keys" aria-label="键盘快捷键：A 到 D 或 1 到 4 选择选项，左右方向键切换题目，M 标记题目，回车下一题"><kbd>A</kbd>–<kbd>D</kbd><span>选项</span><i>·</i><kbd>←</kbd><kbd>→</kbd><span>切题</span><i>·</i><kbd>M</kbd><span>标记</span><i>·</i><kbd>Enter</kbd><span>下一题</span></div>' +
        '<span class="e4-timeup-banner" data-e4-timeup hidden>考试时间已到，请交卷</span></div>' +
      '<div class="e4-sit-body">' +
        '<div class="e4-paper-scroll" data-e4-scroll><article class="e4-paper" aria-label="试卷正文">' + paperHtml + '</article></div>' +
        '<button type="button" class="e4-sheet-scrim" data-e4-sheet-close aria-label="关闭答题卡" tabindex="-1"></button>' +
        '<aside class="e4-sheet" id="e4-sheet" data-e4-sheet-mode="all" aria-label="答题卡"><div class="e4-sheet-head"><strong>答题卡</strong><span class="e4-sheet-head-meta"><span class="e4-meta" data-e4-sheet-count>已答 0 / ' + questions.length + '</span><button type="button" class="e4-sheet-close" data-e4-sheet-close aria-label="关闭答题卡">收起</button></span></div>' +
          '<div class="e4-sheet-tools"><div class="e4-sheet-filters" role="group" aria-label="答题卡筛选">' +
            '<button type="button" class="e4-sheet-filter" data-e4-sheet-filter="all" aria-pressed="true">全部 <b data-e4-filter-count="all">' + questions.length + '</b></button>' +
            '<button type="button" class="e4-sheet-filter" data-e4-sheet-filter="unanswered" aria-pressed="false">未答 <b data-e4-filter-count="unanswered">' + questions.length + '</b></button>' +
            '<button type="button" class="e4-sheet-filter" data-e4-sheet-filter="marked" aria-pressed="false">标记 <b data-e4-filter-count="marked">0</b></button>' +
          '</div><div class="e4-sheet-jumps">' +
            '<button type="button" class="e4-sheet-jump" data-e4-jump="unanswered">下一道未答</button>' +
            '<button type="button" class="e4-sheet-jump" data-e4-jump="marked" disabled>下一道标记</button>' +
          '</div></div>' +
          '<div class="e4-sheet-scroll">' + sheetGroup('单项选择题', singlePositions) + sheetGroup('综合应用题', shortPositions) +
            '<p class="e4-sheet-empty" data-e4-sheet-empty hidden>当前筛选下没有题目</p>' +
            '<div class="e4-sheet-legend"><span><i class="is-answered"></i>已答</span><span><i class="is-blank"></i>未答</span><span><i class="is-marked"></i>标记</span><span><i class="is-current"></i>当前</span></div>' +
            '<button type="button" class="e4-btn e4-btn-primary e4-sheet-submit" data-e4-submit>交卷</button>' +
            '<p class="e4-footnote">综合题交卷后记为待评，不虚构分数。</p>' +
          '</div></aside>' +
      '</div>' +
      '<div class="e4-quick-nav" data-e4-quick-nav><button type="button" class="e4-quick-btn" data-e4-prev aria-label="上一题">← 上一题</button><span class="e4-quick-pos" data-e4-quick-pos>第 ' + state.exam.currentPos + ' 题 / 共 ' + questions.length + ' 题</span><button type="button" class="e4-quick-btn e4-mobile-sheet-btn e4-quick-sheet-btn" data-e4-sheet-toggle aria-expanded="false" aria-controls="e4-sheet">答题卡</button><button type="button" class="e4-quick-btn" data-e4-next aria-label="下一题">下一题 →</button></div>' +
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
    // 以滚动容器顶部为基准换算题目位置；题目 offsetTop 相对外层 .e4-sit，不含工具栏高度。
    var top = scroller.getBoundingClientRect().top + 120;
    var current = number(blocks[0].dataset.pos);
    for (var i = 0; i < blocks.length; i += 1) {
      if (blocks[i].getBoundingClientRect().top <= top) current = number(blocks[i].dataset.pos); else break;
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
    var el = event.target.closest ? event.target.closest('[data-e4-goto],[data-e4-mark],[data-e4-save],[data-e4-submit],[data-e4-exit],[data-e4-mode],[data-e4-prev],[data-e4-next],[data-e4-sheet-toggle],[data-e4-sheet-close],[data-e4-sheet-filter],[data-e4-jump]') : null;
    if (!el) return;
    if (el.hasAttribute('data-e4-sheet-toggle')) { setSheetOpen(!sheetOpen()); return; }
    if (el.hasAttribute('data-e4-sheet-close')) { setSheetOpen(false); return; }
    if (el.hasAttribute('data-e4-sheet-filter')) { setSheetFilter(el.getAttribute('data-e4-sheet-filter')); return; }
    if (el.hasAttribute('data-e4-jump')) { jumpToNext(el.getAttribute('data-e4-jump')); return; }
    if (el.hasAttribute('data-e4-goto')) {
      goToExamPosition(number(el.dataset.e4Goto));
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
    var nextPosition = positions[index];
    setCurrentPosition(nextPosition, true);
    if (state.exam.mode !== 'single') {
      var block = target.querySelector('.e4-q[data-pos="' + nextPosition + '"]');
      if (block) block.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  }
  function sheetOpen() {
    var sit = target && target.querySelector('.e4-sit');
    return !!(sit && sit.classList.contains('is-sheet-open'));
  }
  function setSheetOpen(open) {
    var sit = target && target.querySelector('.e4-sit');
    if (!sit) return;
    sit.classList.toggle('is-sheet-open', !!open);
    target.querySelectorAll('[data-e4-sheet-toggle]').forEach(function (button) {
      button.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    if (open) {
      var close = target.querySelector('.e4-sheet-close');
      if (close) close.focus();
    }
  }
  function setSheetFilter(mode) {
    var sheet = target && target.querySelector('.e4-sheet');
    if (!sheet) return;
    sheet.setAttribute('data-e4-sheet-mode', mode === 'unanswered' || mode === 'marked' ? mode : 'all');
    applySheetFilter();
  }
  function applySheetFilter() {
    if (!target) return;
    var sheet = target.querySelector('.e4-sheet');
    if (!sheet) return;
    var mode = sheet.getAttribute('data-e4-sheet-mode') || 'all';
    var visible = 0;
    sheet.querySelectorAll('.e4-sheet-group').forEach(function (group) {
      var shown = 0;
      group.querySelectorAll('.e4-sheet-num').forEach(function (button) {
        var hide = mode === 'unanswered' ? button.classList.contains('is-answered') : mode === 'marked' ? !button.classList.contains('is-marked') : false;
        button.hidden = hide;
        if (!hide) shown += 1;
      });
      group.hidden = shown === 0;
      visible += shown;
    });
    target.querySelectorAll('[data-e4-sheet-filter]').forEach(function (button) {
      button.setAttribute('aria-pressed', button.getAttribute('data-e4-sheet-filter') === mode ? 'true' : 'false');
    });
    var empty = target.querySelector('[data-e4-sheet-empty]');
    if (empty) empty.hidden = visible !== 0;
  }
  function goToExamPosition(position) {
    var pos = number(position);
    if (!examQuestionById(pos)) return;
    if (sheetOpen()) setSheetOpen(false);
    if (state.exam.mode === 'single') {
      setCurrentPosition(pos, true);
      return;
    }
    var block = target.querySelector('.e4-q[data-pos="' + pos + '"]');
    if (block && block.scrollIntoView) block.scrollIntoView({ block: 'start', behavior: 'smooth' });
    setCurrentPosition(pos, false);
  }
  function jumpToNext(kind) {
    var positions = examPositions();
    if (!positions.length) return;
    var current = state.exam.currentPos;
    var ordered = positions.filter(function (position) { return position > current; }).concat(positions.filter(function (position) { return position <= current; }));
    var found = null;
    for (var i = 0; i < ordered.length; i += 1) {
      var position = ordered[i];
      var item = examQuestionById(position);
      var match = kind === 'marked' ? !!state.exam.marked[position] : !!(item && !examAnswerFilled(item));
      if (match) { found = position; break; }
    }
    if (found == null) { toast(kind === 'marked' ? '当前没有标记题目' : '所有题目都已作答'); return; }
    goToExamPosition(found);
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
    var quickPos = target.querySelector('[data-e4-quick-pos]');
    if (quickPos) quickPos.textContent = '第 ' + state.exam.currentPos + ' 题 / 共 ' + ((state.exam.paper.questions || []).length) + ' 题';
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
    var percent = total ? Math.round((answered / total) * 100) : 0;
    var meter = target.querySelector('[data-e4-progress]');
    if (meter) meter.setAttribute('aria-valuenow', String(percent));
    var meterFill = target.querySelector('[data-e4-progress-fill]');
    if (meterFill) meterFill.style.width = percent + '%';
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
    var quickPos = target.querySelector('[data-e4-quick-pos]');
    if (quickPos) quickPos.textContent = '第 ' + state.exam.currentPos + ' 题 / 共 ' + total + ' 题';
    var unanswered = Math.max(0, total - answered);
    target.querySelectorAll('[data-e4-filter-count]').forEach(function (el) {
      var key = el.getAttribute('data-e4-filter-count');
      el.textContent = String(key === 'marked' ? marked : key === 'unanswered' ? unanswered : total);
    });
    target.querySelectorAll('[data-e4-jump]').forEach(function (button) {
      var key = button.getAttribute('data-e4-jump');
      button.disabled = key === 'marked' ? marked === 0 : unanswered === 0;
    });
    applySheetFilter();
  }
  function handleSittingKeydown(event) {
    if (!mounted || !target) return;
    if (event.defaultPrevented || event.isComposing) return;
    var sit = target.querySelector('.e4-sit');
    if (!sit) return;
    if (target.querySelector('[data-e4-dialog]')) return;
    var key = event.key || '';
    if (sheetOpen()) {
      if (key === 'Escape') {
        event.preventDefault();
        setSheetOpen(false);
      }
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    if (state.exam.expired || !state.exam.paper) return;
    var active = document.activeElement;
    var tag = active ? (active.tagName || '').toLowerCase() : '';
    var inputType = tag === 'input' ? (active.type || 'text').toLowerCase() : '';
    if (active && (active.isContentEditable || tag === 'textarea' || tag === 'select' || (tag === 'input' && inputType !== 'radio' && inputType !== 'checkbox'))) return;
    var lower = key.length === 1 ? key.toLowerCase() : key;
    if (lower === 'm') {
      event.preventDefault();
      toggleMark();
      return;
    }
    if (lower === 'Enter') {
      if (tag === 'button' || tag === 'a' || tag === 'summary') return;
      event.preventDefault();
      stepSingle(1);
      return;
    }
    if (key === 'ArrowLeft' || key === 'ArrowRight') {
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      event.preventDefault();
      stepSingle(key === 'ArrowLeft' ? -1 : 1);
      return;
    }
    var index = -1;
    if (lower.length === 1 && lower >= 'a' && lower <= 'd') index = lower.charCodeAt(0) - 97;
    else if (lower.length === 1 && lower >= '1' && lower <= '4') index = Number(lower) - 1;
    if (index < 0) return;
    var item = examQuestionById(state.exam.currentPos);
    if (!item || !item.body || item.body.type !== 'single') return;
    var input = target.querySelector('.e4-q[data-pos="' + state.exam.currentPos + '"] input[data-e4-opt][value="' + index + '"]');
    if (!input || input.disabled) return;
    event.preventDefault();
    input.click();
  }
  function positionListText(positions) {
    var shown = positions.slice(0, 12);
    var text = '第 ' + shown.join('、') + ' 题';
    if (positions.length > shown.length) text = text.slice(0, -1) + ' 等';
    return text;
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
      '<div class="e4-dialog-actions">' + (options.extraLabel ? '<button type="button" class="e4-btn e4-dialog-extra" data-e4-dialog-extra>' + escapeHtml(options.extraLabel) + '</button>' : '') +
      '<button type="button" class="e4-btn" data-e4-dialog-cancel>' + escapeHtml(options.cancelLabel || '取消') + '</button>' +
      '<button type="button" class="e4-btn e4-btn-primary" data-e4-dialog-confirm>' + escapeHtml(options.confirmLabel || '确认') + '</button></div></div>';
    (target.querySelector('.e4-sit') || target).appendChild(holder);
    var close = function () { holder.remove(); };
    holder.querySelector('[data-e4-dialog-cancel]').onclick = function () { close(); if (options.onCancel) options.onCancel(); };
    holder.querySelector('[data-e4-dialog-confirm]').onclick = function () { close(); options.onConfirm(); };
    var extra = holder.querySelector('[data-e4-dialog-extra]');
    if (extra) extra.onclick = function () { close(); if (options.onExtra) options.onExtra(); };
    holder.addEventListener('keydown', function (event) { if (event.key === 'Escape') close(); });
    var focusTarget = extra || holder.querySelector('[data-e4-dialog-confirm]');
    if (focusTarget) focusTarget.focus();
  }
  function confirmSubmit() {
    if (!state.exam.paper || state.exam.submitting) return;
    var questions = state.exam.paper.questions || [];
    var total = questions.length;
    var answered = answeredCount();
    var blankPositions = questions.filter(function (item) { return !examAnswerFilled(item); }).map(function (item) { return number(item.position); });
    var shortPoints = questions.filter(function (item) {
      return item.body && isShortType(item.body.type) && !examAnswerFilled(item);
    }).reduce(function (sum, item) { return sum + number(item.points); }, 0);
    showExamDialog({
      title: '确认交卷？',
      body: '<p>已答 ' + answered + ' / ' + total + ' 题，标记 ' + markedCount() + ' 题。交卷后不可修改答案。</p>' +
        (blankPositions.length ? '<p>未答 ' + blankPositions.length + ' 题：' + positionListText(blankPositions) + '</p>' : '<p>全部题目已作答。</p>') +
        '<p>综合题交卷后记为待评（未作答综合题 ' + shortPoints + ' 分）；本报告不虚构综合题得分。</p>',
      confirmLabel: '确认交卷',
      extraLabel: blankPositions.length ? '先去补未答' : '',
      onExtra: function () { if (blankPositions.length) goToExamPosition(blankPositions[0]); },
      onConfirm: doSubmitExam
    });
  }
  function confirmExit() {
    var paper = state.exam.paper;
    showExamDialog({
      title: '退出考试？',
      body: paper.mode === 'past_exam' ? '<p>保存后可在「历年真题」的「做题记录」里继续作答，退出期间仍会计时。</p>' : '<p>已作答内容会保存为草稿，服务器计时不会暂停；可从「模拟考试」继续本次考试。</p>',
      confirmLabel: '保存并退出',
      onConfirm: function () {
        flushAllSaves().then(function () {
          if (state.exam.paper !== paper) return;
          if (state.exam.dirty && !state.exam.expired) { toast('尚未保存，请重试'); return; }
          leaveSitting();
          stopExamClock();
          location.hash = examListRoute(paper);
        }).catch(function () {
          toast('保存失败，请重试');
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
      location.hash = reportRoute(value.paper);
    }).catch(function (error) {
      state.exam.submitting = false;
      target.querySelectorAll('[data-e4-submit]').forEach(function (button) { button.disabled = false; button.textContent = '交卷'; });
      setSaveStatus('交卷失败：' + error.message);
      toast('交卷失败：' + error.message);
    });
  }

  /* ------------------------------------------------------------ 5. 考试报告 */
  function openReportRoute(paperId, year) {
    currentRetry = function () { openReportRoute(paperId, year); };
    var token = ++seq;
    setLoading('正在读取考试报告…');
    Promise.all([
      apiGet('/api/learning/space/catalog/exams/' + encodeURIComponent(paperId) + '/report'),
      apiGet('/api/learning/space/catalog/review').catch(function () { return { questions: [] }; }),
      apiGet('/api/learning/space/catalog/exams').catch(function () { return { exams: [] }; })
    ]).then(function (values) {
      if (!guard(token)) return;
      var paper = values[0].paper;
      if (year && (paper.mode !== 'past_exam' || String(paper.exam_year) !== year)) throw new Error('试卷与年份不符');
      if (!year && paper.mode === 'past_exam') replaceHash(reportRoute(paper).slice(1));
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
      return list[value] != null ? String.fromCharCode(65 + value) + '. ' + inlineText(list[value]) : escapeHtml(String(value));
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
      var rubric = (answer.rubric || []).filter(function (part) { return part.reference; });
      if (answer.answer == null && !rubric.length) return '暂无参考答案';
      if (item.type === 'single') return optionText(question, answer.answer);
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
    var isMockPaper = paper.mode === 'standard' || paper.mode === 'ai_original';
    var isPast = paper.mode === 'past_exam';
    var reviewed = isMockPaper || isPast ? results.slice().sort(function (a, b) { return number(a.position) - number(b.position); }) : lost;
    var lossHtml = reviewed.length ? reviewed.map(function (item) {
      var question = questionOf(item.questionId);
      var review = reviewMap[item.questionId] || {};
      var subjectName = item.subject || (question && question.body && question.body.subject) || '';
      var statusChip;
      if (item.status === 'pending') statusChip = chip('待评', 'warn');
      else if (item.status === 'ai-assisted-reference') statusChip = chip('AI 参考评分', 'violet');
      else if (item.answer == null) statusChip = chip('未作答', 'muted');
      else if (item.correct === true) statusChip = chip('答对', 'ok');
      else if (item.correct === false) statusChip = chip('答错', 'red');
      else if (number(item.score) === number(item.points)) statusChip = chip('满分', 'ok');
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
          var isStudentWrong = item.answer != null && item.correct === false && Number(item.answer) === index;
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
      pageHead(isPast ? {
        title: paper.exam_year + ' 年真题 · 试卷回顾',
        back: { href: examListRoute(paper), label: '做题记录' },
        actions: linkButton(pastRoute(paper.exam_year, 'practice'), '逐题查看')
      } : {
        eyebrow: 'EXAM REPORT · ' + escapeHtml(shortId(paper.id)),
        title: paper.title || '考试分析报告',
        back: isMockPaper ? { href: ROUTES.papers, label: '模拟考试列表' } : { href: ROUTES.home, label: '备考中心' },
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
      '<section class="e4-panel"><div class="e4-panel-head"><h2>' + (isMockPaper || isPast ? '逐题回顾' : '逐题失分') +
        '</h2><span class="e4-meta">' + lost.length + ' 题需复核 · 共 ' + results.length + ' 题</span></div>' +
        '<div class="e4-loss-list">' + lossHtml + '</div></section>' +
      (isPast ? '<div class="e4-inline-actions">' + linkButton(examListRoute(paper), '返回做题记录') + '</div>' :
      '<div class="e4-report-grid">' +
        '<section class="e4-panel"><div class="e4-panel-head"><h2>优先复习</h2><span class="e4-meta">按失分科目聚合</span></div>' + priorityHtml + '</section>' +
        '<aside class="e4-panel"><div class="e4-panel-head"><h2>下一步</h2></div>' +
          '<p class="e4-meta">用考点专项针对失分科目训练，或再做一套模拟卷检验。所有复习入口都指向真实课程图谱与考点。</p>' +
          '<div class="e4-inline-actions"><a class="e4-btn e4-btn-primary" href="' + ROUTES.papers + '">再做一套</a><a class="e4-btn" href="' + ROUTES.analysis + '">查看学情</a></div></aside>' +
      '</div>') + '</div>';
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

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', handleSpecialKeydown);
    document.addEventListener('keydown', handleSittingKeydown);
  }
  root.XueyaExam408 = { mount: mount, unmount: unmount };
})(typeof globalThis !== 'undefined' ? globalThis : this);
