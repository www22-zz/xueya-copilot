/* 学涯 · 课程中心（R3 重构版）
   页面：课程书架 / 课程主页（概览·知识星轨·章节练习·课程资料）/ 知识点详情弹窗。
   数据全部来自真实 catalog API 与真实作答记录；掌握状态只用已提交作答；
   收藏走 catalog owner 隔离 API（真实表/状态），408 四门课程展示已核验真题索引的 topic 考频（仅元数据）；
   考纲范围（syllabus_mappings 为空）显示明确空态，不伪造数据，不调用付费 AI。
   挂载契约：window.XueyaCourseCenter.mount(el, parts) / unmount()。 */
(function (root) {
  'use strict';
  var esc = root.XueyaRich && root.XueyaRich.escape ? root.XueyaRich.escape : function (value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]; });
  };
  var TRUSTED_HTML = '<!--xueya-trusted-html-->';
  var trustedHtml = function (value) { var text = String(value == null ? '' : value); return text.indexOf(TRUSTED_HTML) === 0 ? text.slice(TRUSTED_HTML.length) : null; };
  var rich = function (value) { var trusted = trustedHtml(value); if (trusted !== null) return trusted; return root.XueyaRich && root.XueyaRich.render ? root.XueyaRich.render(value == null ? '' : value) : esc(value).replace(/\r?\n/g, '<br>'); };
  var richInline = function (value) { var trusted = trustedHtml(value); if (trusted !== null) return trusted; return root.XueyaRich && root.XueyaRich.inline ? root.XueyaRich.inline(value == null ? '' : value) : esc(value); };
  var clip = function (text, limit) { var chars = Array.from(String(text == null ? '' : text)); return chars.length > limit ? chars.slice(0, limit - 1).join('') + '…' : chars.join(''); };
  var uid = function () { return 'ccv-' + (root.crypto && root.crypto.randomUUID ? root.crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2)); };
  var percent = function (part, total) { total = Number(total) || 0; return total > 0 ? Math.max(0, Math.min(100, Math.round((Number(part) || 0) * 100 / total))) : 0; };

  var TYPE_LABELS = { single: '单选题', multiple: '多选题', boolean: '判断题', fill: '填空题', short: '简答题', comprehensive: '综合题', code: '编程题' };
  var DIFFICULTY_LABELS = { easy: '简单', medium: '中等', hard: '较难', '简单': '简单', '中等': '中等', '较难': '较难', '困难': '困难', '基础': '基础' };
  var LICENSE_LABELS = { original: '原创', authorized: '已授权', public_domain: '公有领域', cc_by: 'CC BY', cc_by_sa: 'CC BY-SA', index_only: '仅索引/元数据', reference_only: '参考来源', unknown: '许可未知' };
  var SUMMARY_STATUS = { mastered: '已掌握', weak: '待巩固', learning: '学习中', unstarted: '未学习', none: '暂无配题' };

  var S = {
    host: null, mounted: false, token: 0, route: null, lastTimer: 0,
    shelf: null, shelfMeta: null, shelfError: '', shelfLoading: false, shelfSearch: '', shelfFilter: '',
    courseId: '', tab: '', legacyProgress: false,
    course: null, graph: null, progress: null, masteryAll: null, masteryCourse: null, courseError: '', courseLoading: false,
    questions: null, questionsError: '', questionsLoading: false,
    chapterFilter: '', nodeFilter: '', currentQuestionId: '', questionDetail: null, questionLoading: false, questionError: '', attempt: null, submitting: false, submitError: '',
    practiceChapterOpen: {}, practiceChapterPages: {},
    treeOpen: true, auxOpen: true,
    materials: null, materialsLoading: false, materialsError: '',
    nodeModal: null, nodeDetail: null, nodeDetailError: '', nodeTab: 'quick', nodeSources: null, nodeSourcesLoading: false,
    readerNodeId: '', readerDetail: null, readerLoading: false, readerError: '', readerPrefs: null,
    focusNodeRequest: '', pendingPractice: null, resolving: false,
    last: null, starMap: null, programming: null, programmingError: '',
    favorites: [], favoritesAvailable: true, favoriting: false, examFrequency: null
  };
  var ASSETS = { css: false, promise: null };

  /* ------------------------------------------------------------------ utils */
  function api(path, options) {
    if (!root.XueyaPlatform || !root.XueyaPlatform.available) {
      return Promise.reject(Object.assign(new Error('请先启动本地服务并登录后再打开课程学习。'), { code: 'SERVICE_UNAVAILABLE' }));
    }
    return root.XueyaPlatform.spaceFetch(path, options || {}).then(function (response) { return response.json(); });
  }
  function post(path, body, options) {
    return api(path, Object.assign({}, options || {}, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }));
  }
  function toast(message) { if (typeof root.toast === 'function') root.toast(message); }
  function statusIcon(status) { return { mastered: '✓', weak: '!', learning: '◔', unstarted: '○', none: '—' }[status] || '·'; }
  function statusChip(status, text) {
    return '<span class="ccv-status ccv-status--' + esc(status) + '"><span class="ccv-status__icon" aria-hidden="true">' + statusIcon(status) + '</span>' + esc(text || SUMMARY_STATUS[status] || '') + '</span>';
  }
  function emptyState(title, detail, action) {
    return '<div class="ccv-empty" role="status"><strong>' + esc(title) + '</strong>' + (detail ? '<p>' + esc(detail) + '</p>' : '') + (action || '') + '</div>';
  }
  function loadingState(text) { return '<div class="ccv-loading" role="status"><span class="ccv-spinner" aria-hidden="true"></span>' + esc(text || '正在读取…') + '</div>'; }
  function errorState(title, detail, retryAttribute) {
    return '<div class="ccv-error" role="alert"><strong>' + esc(title) + '</strong><p>' + esc(detail || '') + '</p>' +
      (retryAttribute ? '<button type="button" class="ccv-btn" ' + retryAttribute + '>重新读取</button>' : '') + '</div>';
  }
  function skeletonState(kind, label) {
    var fb = window.XueyaFeedback;
    if (fb && fb.skeleton) return fb.skeleton(kind, { label: label || '正在读取', message: '正在加载课程内容…' });
    return loadingState(label || '正在读取…');
  }
  function unifiedError(title, detail, retryAttribute, backHref) {
    var fb = window.XueyaFeedback;
    if (fb && fb.errorBlock) return fb.errorBlock({ title: title, message: detail, retryAttribute: retryAttribute, retryLabel: '重新读取', backHref: backHref || '#space/overview' });
    return errorState(title, detail, retryAttribute);
  }

  /* ------------------------------------------------------------------ route */
  function parseRoute() {
    var parts = String(location.hash || '').replace(/^#/, '').split('/');
    if (parts[0] !== 'space' || parts[1] !== 'learn') return { shelf: true };
    var courseId = parts[2] ? decodeURIComponent(parts[2]) : '';
    if (!courseId) return { shelf: true };
    var rawTab = (parts[3] || '').toLowerCase();
    var tab = ['overview', 'graph', 'practice', 'progress', 'read'].indexOf(rawTab) >= 0 ? rawTab : 'overview';
    return {
      shelf: false, courseId: courseId, rawTab: rawTab,
      tab: tab === 'progress' ? 'overview' : tab,
      extra1: parts[4] ? decodeURIComponent(parts[4]) : '',
      extra2: parts[5] ? decodeURIComponent(parts[5]) : ''
    };
  }
  function replaceUrl(hash) {
    try { history.replaceState(null, '', '#' + hash); }
    catch (error) { location.hash = hash; }
  }
  function courseUrl(courseId, suffix) { return 'space/learn/' + encodeURIComponent(courseId) + (suffix || ''); }
  function bookUrl(courseId, suffix) {
    var view = String(suffix || '').split('/')[1];
    var query = view === 'graph' || view === 'practice' || view === 'read' ? '&view=' + view : '';
    return 'book.html?courseId=' + encodeURIComponent(courseId) + query + '#' + courseUrl(courseId, suffix);
  }
  function practicePath(questionId) {
    var scope = S.nodeFilter || S.chapterFilter || '';
    return '/practice' + (scope ? '/' + encodeURIComponent(scope) : '') + (questionId ? '/' + encodeURIComponent(questionId) : '');
  }
  function applyPracticeScope(scopeId) {
    var node = nodeById()[scopeId];
    if (!node) return false;
    if (node.level === 0) { S.chapterFilter = scopeId; S.nodeFilter = ''; }
    else { S.nodeFilter = scopeId; S.chapterFilter = node.parent_id || ''; }
    return true;
  }

  /* ------------------------------------------------------------- last visit */
  function lastKey() { return root.XueyaDataKey ? root.XueyaDataKey('course-center-last') : 'course-center-last'; }
  function recallLast() {
    try { var value = JSON.parse(localStorage.getItem(lastKey()) || 'null'); return value && value.course ? value : null; }
    catch (error) { return null; }
  }
  function rememberVisit(patch) {
    try {
      var next = Object.assign({}, S.last || {}, patch || {});
      S.last = next;
      localStorage.setItem(lastKey(), JSON.stringify(next));
    } catch (error) { /* navigation memory is optional */ }
  }

  /* ------------------------------------------------------- star map assets */
  function ensureStarMapAssets() {
    if (root.XueyaCourseStarMapV2) return Promise.resolve();
    if (ASSETS.promise) return ASSETS.promise;
    ASSETS.promise = new Promise(function (resolve, reject) {
      if (!document.querySelector('link[data-ccv-star-map-css]')) {
        var link = document.createElement('link');
        link.rel = 'stylesheet'; link.href = 'css/course-star-map-v2.css'; link.setAttribute('data-ccv-star-map-css', '');
        document.head.appendChild(link);
      }
      var existing = document.querySelector('script[data-ccv-star-map-js]');
      if (existing && root.XueyaCourseStarMapV2) { resolve(); return; }
      var script = document.createElement('script');
      script.src = 'js/course-star-map-v2.js';
      script.setAttribute('data-ccv-star-map-js', '');
      script.onload = function () { resolve(); };
      script.onerror = function () { reject(new Error('知识星轨组件加载失败，请刷新页面重试。')); };
      document.head.appendChild(script);
    });
    return ASSETS.promise;
  }
  function destroyStarMap() {
    if (S.starMap && typeof S.starMap.destroy === 'function') { try { S.starMap.destroy(); } catch (error) {} }
    S.starMap = null;
  }

  /* --------------------------------------------------------- derived state */
  function nodeList() { return (S.graph && S.graph.nodes) || []; }
  function chapterList() { return nodeList().filter(function (node) { return node.level === 0; }).sort(function (a, b) { return (a.sort || 0) - (b.sort || 0); }); }
  function nodeById() {
    if (S._nodeById && S._nodeByIdFor === S.graph) return S._nodeById;
    var map = {};
    nodeList().forEach(function (node) { map[node.id] = node; });
    S._nodeById = map; S._nodeByIdFor = S.graph;
    return map;
  }
  function childNodes(chapterId) {
    return nodeList().filter(function (node) { return node.parent_id === chapterId; }).sort(function (a, b) { return (a.sort || 0) - (b.sort || 0); });
  }
  function masteryNodes() {
    if (S._masteryNodes && S._masteryFor === S.masteryCourse) return S._masteryNodes;
    var map = {};
    ((S.masteryCourse && S.masteryCourse.nodes) || []).forEach(function (node) { map[node.nodeId] = node; });
    S._masteryNodes = map; S._masteryFor = S.masteryCourse;
    return map;
  }
  function nodeStats(id) {
    var stats = masteryNodes()[id];
    var questionCount = stats && Number.isInteger(stats.questionCount) ? stats.questionCount : 0;
    var localCount = (S.questions || []).filter(function (q) { return q.nodeId === id; }).length;
    return {
      questionCount: questionCount || localCount,
      attempted: stats && Number.isInteger(stats.attempted) ? stats.attempted : 0,
      mastered: stats && Number.isInteger(stats.mastered) ? stats.mastered : 0
    };
  }
  function nodeStatus(id) {
    var stats = nodeStats(id);
    if (!stats.questionCount) return 'none';
    if (!stats.attempted) return 'unstarted';
    if (stats.mastered >= stats.questionCount) return 'mastered';
    if (stats.mastered < stats.attempted) return 'weak';
    return 'learning';
  }
  function chapterRollup(chapterId) {
    var total = 0, mastered = 0, started = 0;
    childNodes(chapterId).forEach(function (node) {
      total += 1;
      var status = nodeStatus(node.id);
      if (status === 'mastered') mastered += 1;
      else if (status === 'weak' || status === 'learning') started += 1;
    });
    return { total: total, mastered: mastered, started: started };
  }
  function allLeafNodes() { return nodeList().filter(function (node) { return node.level > 0; }); }
  function weakNodes() {
    return allLeafNodes().filter(function (node) { return nodeStatus(node.id) === 'weak'; });
  }
  function masteredNodeCount() {
    return allLeafNodes().filter(function (node) { return nodeStatus(node.id) === 'mastered'; }).length;
  }
  function recommendNode() {
    var order = chapterList();
    for (var index = 0; index < order.length; index += 1) {
      var children = childNodes(order[index].id);
      for (var row = 0; row < children.length; row += 1) {
        var status = nodeStatus(children[row].id);
        if (status === 'weak' || status === 'learning' || status === 'unstarted') return { chapter: order[index], node: children[row], status: status };
      }
    }
    return null;
  }
  function attemptMap() {
    var map = {};
    ((S.progress && S.progress.latest) || []).forEach(function (item) { map[item.question_id] = item; });
    return map;
  }
  function attemptOf(questionId) {
    var row = attemptMap()[questionId];
    if (!row) return null;
    var status = row.grading_status === 'pending' ? 'pending' : (row.score != null && row.max_score != null && row.score >= row.max_score) ? 'correct' : 'wrong';
    return { status: status, score: row.score, maxScore: row.max_score };
  }
  function courseProgressStats() {
    var progress = S.progress || {};
    var questionCount = S.masteryCourse && Number.isInteger(S.masteryCourse.questionCount) ? S.masteryCourse.questionCount : (progress.questionCount || (S.questions ? S.questions.length : 0));
    var attempted = S.masteryCourse && Number.isInteger(S.masteryCourse.attempted) ? S.masteryCourse.attempted : (progress.attempted || 0);
    var mastered = S.masteryCourse && Number.isInteger(S.masteryCourse.mastered) ? S.masteryCourse.mastered : (progress.mastered || 0);
    var accuracy = S.masteryCourse && S.masteryCourse.accuracy != null ? Math.round(S.masteryCourse.accuracy * 100) : null;
    return {
      questionCount: questionCount, attempted: attempted, mastered: mastered,
      accuracy: accuracy,
      percent: percent(attempted, questionCount),
      masteredNodes: masteredNodeCount(),
      nodeTotal: allLeafNodes().length,
      weak: weakNodes().length
    };
  }

  /* -------------------------------------------------------------- mount flow */
  function resetForMount() {
    S.shelf = null; S.shelfMeta = null; S.shelfError = ''; S.shelfLoading = false;
    S.shelfSearch = ''; S.shelfFilter = '';
    S.course = null; S.graph = null; S.progress = null; S.masteryAll = null; S.masteryCourse = null;
    S.courseError = ''; S.courseLoading = false;
    S.questions = null; S.questionsError = ''; S.questionsLoading = false; S.questionsPromise = null;
    S.chapterFilter = ''; S.nodeFilter = ''; S.currentQuestionId = ''; S.questionDetail = null;
    S.questionLoading = false; S.questionError = ''; S.attempt = null; S.submitting = false; S.submitError = '';
    S.materials = null; S.materialsLoading = false; S.materialsError = '';
    S.programming = null; S.programmingError = ''; S._programmingLoading = false;
    S.favorites = []; S.favoritesAvailable = true; S.favoriting = false; S.examFrequency = null;
    S.nodeModal = null; S.nodeDetail = null; S.nodeDetailError = '';
    S.nodeSources = null; S.nodeSourcesLoading = false; S.nodeTab = 'quick';
    S.focusNodeRequest = ''; S.pendingPractice = null; S.resolving = false;
    S.practiceChapterOpen = {}; S.practiceChapterPages = {};
    S.readerNodeId = ''; S.readerDetail = null; S.readerLoading = false; S.readerError = ''; S.readerPrefs = readReaderPrefs();
    S._nodeById = null; S._nodeOrder = null; S._masteryNodes = null;
  }
  function mount(host, parts) {
    if (!host) return;
    S.host = host; S.mounted = true; S.token += 1;
    closeNodeModal(true);
    destroyStarMap();
    resetForMount();
    S.last = recallLast();
    S.treeOpen = window.innerWidth >= 1080;
    S.auxOpen = window.innerWidth >= 1360;
    renderRoute();
  }
  function unmount() {
    S.mounted = false; S.token += 1;
    closeNodeModal(true);
    destroyStarMap();
    S.host = null;
  }

  function renderRoute() {
    if (!S.mounted || !S.host) return;
    var route = parseRoute();
    S.route = route;
    if (route.shelf) {
      S.courseId = ''; S.tab = ''; S.course = null; S.graph = null; S.progress = null; S.masteryCourse = null;
      S.questions = null; S.currentQuestionId = ''; S.attempt = null;
      loadShelf();
      return;
    }
    var courseChanged = S.courseId !== route.courseId;
    var tabChanged = S.tab !== route.tab;
    var previousReader = S.readerNodeId;
    S.courseId = route.courseId;
    S.tab = route.tab;
    S.legacyProgress = route.rawTab === 'progress';
    if (courseChanged) {
      S.course = null; S.graph = null; S.progress = null; S.masteryAll = null; S.masteryCourse = null;
      S.questions = null; S.questionsError = ''; S.questionsLoading = false;
      S.chapterFilter = ''; S.nodeFilter = ''; S.currentQuestionId = ''; S.attempt = null;
      S.materials = null; S.programming = null; S.programmingError = '';
      S.favorites = []; S.favoritesAvailable = true; S.favoriting = false; S.examFrequency = null;
      S.practiceChapterOpen = {}; S.practiceChapterPages = {};
    }
    if (tabChanged) {
      if (route.tab !== 'practice') { S.currentQuestionId = ''; S.attempt = null; }
      if (route.tab === 'overview') { S.chapterFilter = ''; S.nodeFilter = ''; }
    }
    if (route.tab === 'read') {
      S.readerNodeId = route.extra1 || '';
      if (courseChanged || tabChanged || previousReader !== S.readerNodeId) {
        S.readerDetail = null; S.readerError = ''; S.readerLoading = false;
      }
    } else {
      S.readerNodeId = ''; S.readerDetail = null; S.readerError = ''; S.readerLoading = false;
    }
    S.focusNodeRequest = route.tab === 'graph' ? (route.extra1 || '') : '';
    S.pendingPractice = route.tab === 'practice' && (route.extra1 || route.extra2)
      ? { first: route.extra1 || '', second: route.extra2 || '' } : null;
    if (!S.course) loadCourse();
    else { renderCourse(); applyPending(); }
  }

  function applyPending() {
    if (S.tab === 'practice' && S.pendingPractice) resolvePendingPractice();
  }
  function resolvePendingPractice() {
    var pending = S.pendingPractice;
    if (!pending || S.resolving) return;
    if (!S.questions || !S.graph) return;
    S.resolving = true;
    S.pendingPractice = null;
    var nodes = nodeById();
    var questions = S.questions || [];
    var isQuestion = function (id) { return !!id && questions.some(function (q) { return q.id === id; }); };
    var first = pending.first || '', second = pending.second || '', questionId = '';
    if (second) {
      // Scope first, then question id, so chapter and node scopes both survive reload.
      applyPracticeScope(first);
      if (isQuestion(second)) questionId = second;
    } else if (isQuestion(first)) {
      // Legacy/book links with only a question id open it in the full question list.
      questionId = first;
      S.chapterFilter = ''; S.nodeFilter = '';
    } else {
      applyPracticeScope(first);
    }
    S.currentQuestionId = questionId;
    S.attempt = null;
    S.resolving = false;
    renderCourse();
  }

  /* ------------------------------------------------------------------ shelf */
  function loadShelf() {
    var token = ++S.token;
    S.shelfLoading = true; S.shelfError = ''; S.shelf = null; S.shelfMeta = null;
    renderShelf();
    api('/api/learning/space/catalog/courses?summary=1')
      .then(function (value) {
        if (token !== S.token || !S.mounted) return null;
        var courses = (value.courses || []).filter(function (course) {
          if (course.visibility === 'personal') return true;
          return course.visibility === 'public' && course.status === 'published';
        });
        S.shelf = courses;
        S.shelfMeta = courses.map(function (course, index) { return { course: course, index: index, summary: course.shelfSummary, pending: !course.shelfSummary }; });
        renderShelf();
        return Promise.all(courses.map(function (course, index) {
          if (course.shelfSummary) return { course: course, index: index, summary: course.shelfSummary };
          return Promise.all([
            api('/api/learning/space/catalog/courses/' + encodeURIComponent(course.id) + '/graph').catch(function (error) { return { error: error }; }),
            api('/api/learning/space/catalog/courses/' + encodeURIComponent(course.id) + '/progress').catch(function () { return null; })
          ]).then(function (pair) { return { course: course, graph: pair[0], progress: pair[1], index: index }; });
        }));
      })
      .then(function (meta) {
        if (token !== S.token || !S.mounted) return;
        S.shelfMeta = meta || [];
        S.shelfLoading = false;
        renderShelf();
      })
      .catch(function (error) {
        if (token !== S.token || !S.mounted) return;
        S.shelfLoading = false; S.shelfError = (window.XueyaFeedback && window.XueyaFeedback.describeError ? window.XueyaFeedback.describeError(error, '课程目录读取失败') : error.message || '课程目录读取失败');
        renderShelf();
      });
  }
  function shelfCourses() {
    var courses = (S.shelfMeta || []).map(function (item) { return item.course; });
    var term = S.shelfSearch.trim().toLocaleLowerCase();
    return (S.shelfMeta || []).filter(function (item) {
      var course = item.course;
      if (S.shelfFilter) {
        if (S.shelfFilter === 'personal') { if (!isPersonal(course)) return false; }
        else if (S.shelfFilter === 'platform') { if (isPersonal(course)) return false; }
        else if ((course.category || '') !== S.shelfFilter) return false;
      }
      if (!term) return true;
      return [course.name, course.description, course.category].join(' ').toLocaleLowerCase().indexOf(term) >= 0;
    });
  }
  function isPersonal(course) { return course.visibility === 'personal' || (course.kind && course.kind !== 'platform_course'); }
  function shelfMetaOf(courseId) { return (S.shelfMeta || []).filter(function (item) { return item.course.id === courseId; })[0] || null; }
  function shelfFilters() {
    var options = [{ id: '', label: '全部课程' }, { id: 'platform', label: '平台课程' }];
    var hasPersonal = (S.shelf || []).some(isPersonal);
    if (hasPersonal) options.push({ id: 'personal', label: '个人课程' });
    var categories = {};
    (S.shelf || []).forEach(function (course) { if (course.category) categories[course.category] = true; });
    Object.keys(categories).forEach(function (category) { options.push({ id: category, label: category }); });
    return options;
  }
  function metaCounts(meta) {
    if (meta && meta.summary) return { ...meta.summary, error: '' };
    if (!meta || !meta.graph || meta.graph.error) return { chapters: 0, nodes: 0, attempted: 0, questions: 0, error: (meta && meta.graph && meta.graph.error) ? meta.graph.error.message : '' };
    var nodes = meta.graph.nodes || [];
    var progress = meta.progress || {};
    return {
      chapters: nodes.filter(function (node) { return node.level === 0; }).length,
      nodes: nodes.filter(function (node) { return node.level > 0; }).length,
      attempted: progress.attempted || 0,
      questions: progress.questionCount || 0,
      error: ''
    };
  }
  function courseKey(course) { return String((course && course.id) || '').toLowerCase(); }
  function bookArt(course) {
    var id = courseKey(course);
    var svg = function (inner) { return '<svg viewBox="0 0 220 130" aria-hidden="true" focusable="false"><g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">' + inner + '</g></svg>'; };
    if (id.indexOf('data-structures') >= 0) {
      return svg('<path d="M110 24 64 58M110 24 156 58M64 58 40 92M64 58 88 92M156 58 132 92M156 58 180 92"/><g fill="currentColor" stroke="none"><circle cx="110" cy="24" r="6"/><circle cx="64" cy="58" r="5"/><circle cx="156" cy="58" r="5"/><circle cx="40" cy="92" r="3.5"/><circle cx="88" cy="92" r="3.5"/><circle cx="132" cy="92" r="3.5"/><circle cx="180" cy="92" r="3.5"/></g>');
    }
    if (id.indexOf('organization') >= 0) {
      return svg('<rect x="80" y="34" width="60" height="62" rx="7"/><rect x="96" y="50" width="28" height="30" rx="3"/><path d="M80 49H61m0 0V33m0 0h19m59 16h19m0 0V33m0 0h-19M80 83H61m0 0v16m0 0h19m59-16h19m0 0v16m0 0h-19M96 42v8M124 42v8M96 80v8M124 80v8"/><g fill="currentColor" stroke="none"><circle cx="70" cy="33" r="2.4"/><circle cx="150" cy="33" r="2.4"/><circle cx="70" cy="99" r="2.4"/><circle cx="150" cy="99" r="2.4"/></g>');
    }
    if (id.indexOf('operating') >= 0) {
      return svg('<path d="M28 27h136" opacity=".5"/><rect x="38" y="34" width="58" height="17" rx="4"/><rect x="104" y="34" width="34" height="17" rx="4" opacity=".55"/><rect x="56" y="61" width="82" height="17" rx="4"/><path d="M25 96h52M25 108h76M25 120h43" opacity=".55"/><path d="M154 57v50M154 70h20M154 88h20M154 106h20" opacity=".65"/><g fill="currentColor" stroke="none"><circle cx="180" cy="57" r="3"/><circle cx="180" cy="88" r="3"/><circle cx="180" cy="106" r="3"/></g>');
    }
    if (id.indexOf('network') >= 0) {
      return svg('<path d="M38 30 110 61 182 30M38 100 110 69 182 100M38 30v70M182 30v70M110 61v8"/><g fill="currentColor" stroke="none"><circle cx="38" cy="30" r="5"/><circle cx="110" cy="61" r="8"/><circle cx="182" cy="30" r="5"/><circle cx="38" cy="100" r="5"/><circle cx="182" cy="100" r="5"/><circle cx="74" cy="47" r="2.2"/><circle cx="146" cy="47" r="2.2"/></g><path d="M74 47h72" stroke-dasharray="2 6" opacity=".5"/>');
    }
    if (id.indexOf('database') >= 0) {
      return svg('<rect x="22" y="24" width="82" height="26" rx="4"/><path d="M22 36h82M22 47h82" opacity=".45"/><path d="M44 50v10m0 0h26m0 0v7" opacity=".65"/><rect x="72" y="67" width="92" height="28" rx="4"/><path d="M72 80h92M72 91h92" opacity=".45"/><rect x="142" y="24" width="56" height="26" rx="4"/><path d="M142 36h56M142 47h56" opacity=".45"/><path d="M170 50v10m0 0h-52m0 0v7" opacity=".65"/><g fill="currentColor" stroke="none"><circle cx="30" cy="30" r="2"/><circle cx="80" cy="73" r="2"/><circle cx="150" cy="30" r="2"/></g>');
    }
    if (id.indexOf('machine-learning') >= 0) {
      return svg('<path d="M32 18v92h164" opacity=".6"/><path d="M44 25v84M32 104h156" opacity=".28"/><path d="M48 88C82 76 94 40 126 34c28-6 40 12 60 4"/><g fill="currentColor" stroke="none"><circle cx="60" cy="74" r="4"/><circle cx="78" cy="80" r="4"/><circle cx="92" cy="60" r="4"/><circle cx="116" cy="48" r="4"/><rect x="126" y="28" width="5" height="5" transform="rotate(45 128.5 30.5)"/><rect x="152" y="34" width="5" height="5" transform="rotate(45 154.5 36.5)"/><rect x="166" y="30" width="5" height="5" transform="rotate(45 168.5 32.5)"/></g>');
    }
    if (id.indexOf('deep-learning') >= 0 || id.indexOf('deeplearning') >= 0) {
      return svg('<path d="M45 34 94 22 143 38 178 30M45 66 94 52 143 68 178 58M45 98 94 84 143 98 178 88M45 34v64M94 22v62M143 38v60M178 30v58"/><path d="M45 34 94 52M45 66 94 52M94 22 143 38M94 52 143 68M94 84 143 98M143 38 178 58M143 68 178 58M143 98 178 88" opacity=".45"/><g fill="currentColor" stroke="none"><circle cx="45" cy="34" r="3.5"/><circle cx="45" cy="66" r="3.5"/><circle cx="45" cy="98" r="3.5"/><circle cx="94" cy="22" r="3.5"/><circle cx="94" cy="52" r="3.5"/><circle cx="94" cy="84" r="3.5"/><circle cx="143" cy="38" r="3.5"/><circle cx="143" cy="68" r="3.5"/><circle cx="143" cy="98" r="3.5"/><circle cx="178" cy="30" r="3.5"/><circle cx="178" cy="58" r="3.5"/><circle cx="178" cy="88" r="3.5"/></g>');
    }
    if (id.indexOf('agent') >= 0) {
      return svg('<rect x="82" y="44" width="56" height="44" rx="9"/><path d="M110 44V26M110 26l10-8M110 26l-10-8" opacity=".7"/><rect x="18" y="20" width="44" height="22" rx="5"/><rect x="18" y="88" width="44" height="22" rx="5"/><rect x="158" y="20" width="44" height="22" rx="5"/><rect x="158" y="88" width="44" height="22" rx="5"/><path d="M62 31h10c8 0 10 8 10 18M62 99h10c8 0 10-8 10-18M148 31h-10c-8 0-10 8-10 18M148 99h-10c-8 0-10-8-10-18" opacity=".8"/><path d="M38 20V8h36M38 110V122h36M182 20V8h-36M182 110V122h-36" opacity=".45"/><g fill="currentColor" stroke="none"><circle cx="28" cy="31" r="2.5"/><circle cx="28" cy="99" r="2.5"/><circle cx="192" cy="31" r="2.5"/><circle cx="192" cy="99" r="2.5"/><circle cx="110" cy="66" r="5"/></g>');
    }
    return svg('<path d="M40 78 92 42 150 54 180 92"/><ellipse cx="110" cy="70" rx="58" ry="18" transform="rotate(-12 110 70)" opacity=".5"/><circle cx="40" cy="78" r="4"/><circle cx="92" cy="42" r="4"/><circle cx="150" cy="54" r="4"/><circle cx="180" cy="92" r="4"/>');
  }
  function bookTint(course) {
    var id = courseKey(course);
    if (id.indexOf('data-structures') >= 0) return '#40386b';
    if (id.indexOf('organization') >= 0) return '#29475e';
    if (id.indexOf('operating') >= 0) return '#30504d';
    if (id.indexOf('network') >= 0) return '#3d435f';
    if (id.indexOf('database') >= 0) return '#51443d';
    if (id.indexOf('machine-learning') >= 0) return '#304e60';
    if (id.indexOf('deep-learning') >= 0 || id.indexOf('deeplearning') >= 0) return '#49365b';
    if (id.indexOf('agent') >= 0) return '#514064';
    var hash = 0; for (var i = 0; i < id.length; i += 1) hash = (hash * 31 + id.charCodeAt(i)) % 997;
    return ['#3a2f6e', '#22384d', '#2f3355', '#3c2b4e'][hash % 4];
  }
  function bookInk(course) {
    var id = courseKey(course);
    if (id.indexOf('data-structures') >= 0) return '#cabdf2';
    if (id.indexOf('organization') >= 0) return '#a9d6ee';
    if (id.indexOf('operating') >= 0) return '#a9ddcd';
    if (id.indexOf('network') >= 0) return '#b3c6f2';
    if (id.indexOf('database') >= 0) return '#e8c39a';
    if (id.indexOf('machine-learning') >= 0) return '#aedae8';
    if (id.indexOf('deep-learning') >= 0 || id.indexOf('deeplearning') >= 0) return '#d9b9ee';
    if (id.indexOf('agent') >= 0) return '#d7bcf4';
    return '#c7bdf0';
  }

  function continueMarkup() {
    var last = S.last;
    var meta = last ? shelfMetaOf(last.course) : null;
    if (!last || !meta) {
      return '<div class="ccv-continue is-empty"><span class="material-symbols-outlined ccv-continue__icon" aria-hidden="true">explore</span>' +
        '<div class="ccv-continue__body"><small>继续学习</small><strong>还没有课程学习记录</strong><p>从下方书架选择一门课程开始；学习位置只记录在本机浏览器。</p></div></div>';
    }
    var counts = metaCounts(meta);
    var suffix = last.node ? '/graph/' + encodeURIComponent(last.node) : last.tab === 'practice' ? '/practice' : '';
    var name = (last.courseName || meta.course.name || '课程');
    var where = [last.chapterTitle, last.nodeTitle].filter(Boolean).join(' / ') || (last.tab === 'practice' ? '章节练习' : last.tab === 'graph' ? '知识星轨' : '课程概览');
    return '<div class="ccv-continue"><span class="material-symbols-outlined ccv-continue__icon" aria-hidden="true">auto_stories</span>' +
      '<div class="ccv-continue__body"><small>上次学习</small><strong>' + esc(name) + ' · ' + esc(where) + '</strong>' +
      (meta.pending ? '<small>正在读取学习进度…</small>' : '<span class="ccv-bar" role="img" aria-label="已答 ' + counts.attempted + ' / ' + counts.questions + ' 题"><i style="width:' + percent(counts.attempted, counts.questions) + '%"></i></span>' +
      '<small>真实进度：已作答 ' + counts.attempted + ' / ' + counts.questions + ' 题（' + percent(counts.attempted, counts.questions) + '%）</small>') + '</div>' +
      '<a class="ccv-btn ccv-btn--primary" data-ccv-continue-course="' + esc(last.course) + '" href="' + esc(bookUrl(last.course, suffix)) + '" target="_blank" rel="noopener">继续学习 →</a></div>';
  }

  function bookCardMarkup(meta, index) {
    var course = meta.course;
    var counts = metaCounts(meta);
    var p = percent(counts.attempted, counts.questions);
    var personal = isPersonal(course);
    var disabled = !!counts.error;
    var lastBadge = S.last && S.last.course === course.id;
    var inner = '<span class="ccv-book__cover" style="--ccv-book-tint:' + bookTint(course) + ';--ccv-book-ink:' + bookInk(course) + '">' +
      '<span class="ccv-book__spine" aria-hidden="true"></span>' +
      '<span class="ccv-book__kicker">' + esc(personal ? '个人课程' : '平台课程') + '</span>' +
      '<strong class="ccv-book__name">' + esc(course.name) + '</strong>' +
      '<span class="ccv-book__art" aria-hidden="true">' + bookArt(course) + '</span>' +
      '<span class="ccv-book__imprint">' + esc(course.category || '计算机核心课程') + '</span>' +
      '</span>' +
      '<span class="ccv-book__caption">' +
      '<span class="ccv-book__title-row"><strong>' + esc(course.name) + '</strong>' + (lastBadge ? '<span class="ccv-chip ccv-chip--soft">上次学习</span>' : '') + '</span>' +
      '<span class="ccv-book__meta">' + esc(course.category || '课程') + ' · ' + esc(personal ? '个人课程' : '平台课程') + '</span>' +
      '<span class="ccv-book__stats">' + (meta.pending ? '正在读取课程统计…' : counts.error ? '内容暂不可读' : counts.chapters + ' 章 · ' + counts.nodes + ' 个知识点') + '</span>' +
      (meta.pending ? '<span class="ccv-book__progress-note">正在读取学习进度…</span>' : counts.error ? '<span class="ccv-book__progress-note">课程内容读取失败，稍后重试</span>' :
        '<span class="ccv-book__progress"><span class="ccv-bar" role="img" aria-label="学习进度 ' + p + '%"><i style="width:' + p + '%"></i></span><small>' + p + '% · 已作答 ' + counts.attempted + ' / ' + counts.questions + ' 题</small></span>') +
      '</span>';
    if (disabled) return '<div class="ccv-book is-disabled" aria-label="' + esc(course.name) + '，内容暂不可读">' + inner + '</div>';
    return '<a class="ccv-book" data-ccv-open-course="' + esc(course.id) + '" href="' + esc(bookUrl(course.id).replace('#', '&openAnimation=1#')) + '" target="_blank" rel="noopener" aria-label="打开课程 ' + esc(course.name) + '（新标签页）">' + inner + '</a>';
  }

  function renderShelf() {
    if (!S.host) return;
    var chips = '<div class="ccv-chips" role="group" aria-label="课程分类">' + shelfFilters().map(function (item) {
      return '<button type="button" class="ccv-chip' + (S.shelfFilter === item.id ? ' is-active' : '') + '" data-ccv-shelf-filter="' + esc(item.id) + '" aria-pressed="' + (S.shelfFilter === item.id) + '">' + esc(item.label) + '</button>';
    }).join('') + '</div>';
    var search = '<label class="ccv-search"><span class="material-symbols-outlined" aria-hidden="true">search</span>' +
      '<input type="search" data-ccv-shelf-search value="' + esc(S.shelfSearch) + '" placeholder="搜索课程、学科或简介" aria-label="搜索课程"></label>';
    var body;
    if (S.shelfError) {
      body = unifiedError('课程书架读取失败', S.shelfError, 'data-ccv-retry-shelf', '#space/overview');
    } else if (!S.shelf) {
      body = skeletonState('shelf', '正在读取课程目录');
    } else if (!S.shelf.length) {
      body = emptyState('暂无已发布课程', '课程目录服务可用，但当前账号没有可见的已发布课程。');
    } else {
      var list = shelfCourses();
      if (!list.length) {
        body = emptyState('没有匹配的课程', '换个关键词或切换分类看看。');
      } else {
        var groups = [];
        var basicIds = ['course-data-structures', 'course-computer-organization', 'course-operating-system', 'course-computer-network', 'course-database'];
        var frontierIds = ['course-machine-learning', 'course-deep-learning', 'course-ai-agent'];
        var platform = list.filter(function (item) { return !isPersonal(item.course); });
        var personal = list.filter(function (item) { return isPersonal(item.course); });
        function groupOf(item) { var id = courseKey(item.course); return basicIds.indexOf(id) >= 0 ? 'basic' : frontierIds.indexOf(id) >= 0 ? 'frontier' : 'other'; }
        var basic = basicIds.map(function (id) { return platform.filter(function (item) { return courseKey(item.course) === id; })[0]; }).filter(Boolean);
        var frontier = frontierIds.map(function (id) { return platform.filter(function (item) { return courseKey(item.course) === id; })[0]; }).filter(Boolean);
        var other = platform.filter(function (item) { return groupOf(item) === 'other'; });
        if (basic.length) groups.push('<section class="ccv-shelf-group"><h2>计算机专业基础</h2><div class="ccv-books-grid">' + basic.map(function (item) { return bookCardMarkup(item, item.index); }).join('') + '</div></section>');
        if (frontier.length) groups.push('<section class="ccv-shelf-group"><h2>人工智能与前沿技术</h2><div class="ccv-books-grid">' + frontier.map(function (item) { return bookCardMarkup(item, item.index); }).join('') + '</div></section>');
        if (other.length) groups.push('<section class="ccv-shelf-group"><h2>其他平台课程</h2><div class="ccv-books-grid">' + other.map(function (item) { return bookCardMarkup(item, item.index); }).join('') + '</div></section>');
        if (personal.length) groups.push('<section class="ccv-shelf-group"><h2>我的自建课程</h2><div class="ccv-books-grid">' + personal.map(function (item) { return bookCardMarkup(item, item.index); }).join('') + '</div></section>');
        body = groups.join('');
      }
    }
    S.host.innerHTML = '<div class="ccv-root">' + continueMarkup() +
      '<div class="ccv-shelf-toolbar">' + chips + search + '</div>' +
      '<p class="ccv-hint">书籍封面与学科线稿为视觉元素；章节数、知识点数与进度均读取课程目录与真实作答记录，未学习显示 0%。</p>' +
      body +
      '<p class="ccv-footnote">课程正文、题目与来源来自本地 catalog 服务；未发布课程不会出现可点击空壳。</p></div>';
    bindShelf();
  }
  function bindShelf() {
    if (!S.host) return;
    S.host.querySelectorAll('[data-ccv-shelf-filter]').forEach(function (button) {
      button.onclick = function () { S.shelfFilter = button.dataset.ccvShelfFilter; renderShelf(); };
    });
    var search = S.host.querySelector('[data-ccv-shelf-search]');
    if (search) search.oninput = function () { S.shelfSearch = search.value; var active = document.activeElement === search; renderShelf(); if (active) { var next = S.host.querySelector('[data-ccv-shelf-search]'); if (next) { next.focus({ preventScroll: true }); next.setSelectionRange(next.value.length, next.value.length); } } };
    var retry = S.host.querySelector('[data-ccv-retry-shelf]');
    if (retry) retry.onclick = function () { loadShelf(); };
  }

  /* ----------------------------------------------------------------- course */
  function findMastery(courseId) {
    var rows = (S.masteryAll && S.masteryAll.courses) || [];
    return rows.filter(function (row) { return row.courseId === courseId; })[0] || null;
  }
  function loadCourse() {
    var token = ++S.token;
    S.courseLoading = true; S.courseError = '';
    renderCourse();
    var courseId = S.courseId;
    Promise.all([
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/graph'),
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/progress').catch(function () { return { questionCount: 0, attempted: 0, mastered: 0, latest: [] }; }),
      api('/api/learning/space/catalog/mastery').catch(function () { return { courses: [] }; }),
      api('/api/learning/space/catalog/exam-frequency').catch(function () { return null; })
    ]).then(function (values) {
      if (token !== S.token || !S.mounted) return;
      S.courseLoading = false;
      S.course = values[0].course || {};
      S.graph = values[0];
      S.progress = values[1] || {};
      S.masteryAll = values[2] || { courses: [] };
      S.favorites = (values[0].favorites || []).map(String);
      S.favoritesAvailable = values[0].favoriteAvailable !== false;
      S.examFrequency = values[3] || null;
      S.masteryCourse = findMastery(courseId);
      S._nodeById = null; S._masteryNodes = null; S._nodeOrder = null;
      rememberVisit({ course: courseId, courseName: S.course.name, tab: S.tab });
      renderCourse();
      applyPending();
    }).catch(function (error) {
      if (token !== S.token || !S.mounted) return;
      S.courseLoading = false;
      S.courseError = (window.XueyaFeedback && window.XueyaFeedback.describeError ? window.XueyaFeedback.describeError(error, '课程内容读取失败') : error.message || '课程内容读取失败');
      renderCourse();
    });
  }
  function reloadProgress() {
    var courseId = S.courseId;
    return Promise.all([
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/progress').catch(function () { return S.progress; }),
      api('/api/learning/space/catalog/mastery').catch(function () { return null; })
    ]).then(function (values) {
      if (S.courseId !== courseId) return;
      S.progress = values[0] || S.progress;
      if (values[1]) { S.masteryAll = values[1]; S.masteryCourse = findMastery(courseId); S._masteryNodes = null; }
    });
  }
  function favoriteSet() {
    var map = {};
    (S.favorites || []).forEach(function (id) { map[String(id)] = true; });
    return map;
  }
  function examSubjectFrequency() {
    var subjects = (S.examFrequency && S.examFrequency.subjects) || [];
    for (var i = 0; i < subjects.length; i += 1) if (subjects[i].courseId === S.courseId) return subjects[i];
    return null;
  }
  function examNodeFrequency(node) {
    if (!node || !S.examFrequency) return null;
    if (!examSubjectFrequency()) return null; // only the four 408 courses carry verified-index metadata
    var record = (S.examFrequency.nodes || {})[node.id];
    if (record) {
      return { mapped: true, count: record.count, years: record.years || [], topics: record.topics || [],
               verifiedEntries: S.examFrequency.verifiedEntries };
    }
    return { mapped: false, verifiedEntries: S.examFrequency.verifiedEntries };
  }
  function examFrequencyForMap() {
    var subject = examSubjectFrequency();
    if (!subject || !S.examFrequency) return null;
    var map = {};
    var all = S.examFrequency.nodes || {};
    Object.keys(all).forEach(function (id) { if (all[id].courseId === S.courseId) map[id] = all[id]; });
    var syllabus = S.examFrequency.syllabus || null;
    var syllabusSubject = null;
    ((syllabus && syllabus.subjects) || []).forEach(function (item) { if (item.courseId === S.courseId) syllabusSubject = item; });
    return { available: true, nodes: map, verifiedEntries: S.examFrequency.verifiedEntries,
             syllabusReady: !!(syllabusSubject && (syllabusSubject.nodeIds || []).length),
             syllabusNodeIds: syllabusSubject ? (syllabusSubject.nodeIds || []) : [],
             syllabusVersion: syllabus ? syllabus.version : '',
             note: '真题考频来自 ' + S.examFrequency.verifiedEntries + ' 道已收录真题的知识节点聚合；' +
               '按名称匹配到 ' + Object.keys(map).length + ' 个章节/知识点，未匹配考点不显示考频。' };
  }
  function ensureQuestions() {
    if (S.questions) return Promise.resolve(S.questions);
    if (S.questionsLoading) return S.questionsPromise;
    S.questionsLoading = true; S.questionsError = '';
    var token = S.token;
    var courseId = S.courseId;
    S.questionsPromise = api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/questions')
      .then(function (value) {
        if (token !== S.token || !S.mounted || S.courseId !== courseId) return S.questions;
        S.questions = value.questions || [];
        S.questionsLoading = false;
        if (S.nodeModal) renderNodeModal();
        else { renderCourse(); applyPending(); }
        return S.questions;
      })
      .catch(function (error) {
        if (token !== S.token) return;
        S.questionsLoading = false; S.questionsError = error.message || '题库读取失败';
        renderCourse();
      });
    return S.questionsPromise;
  }
  function questionsSorted() { return (S.questions || []).slice().sort(compareQuestions); }
  function chapterIndexOf() {
    var map = {};
    chapterList().forEach(function (chapter, index) { map[chapter.id] = index; });
    return map;
  }
  function compareQuestions(a, b) {
    if (!S._nodeOrder) {
      var chapters = chapterIndexOf(), order = {};
      nodeList().filter(function (node) { return node.level > 0; }).forEach(function (node) {
        order[node.id] = (chapters[node.parent_id] || 0) * 1000 + (node.sort || 0);
      });
      S._nodeOrder = order;
    }
    var left = S._nodeOrder[a.nodeId] || 99999, right = S._nodeOrder[b.nodeId] || 99999;
    if (left !== right) return left - right;
    return String(a.id).localeCompare(String(b.id), 'zh-CN', { numeric: true });
  }
  function filteredQuestions() {
    var list = questionsSorted();
    if (S.nodeFilter) return list.filter(function (question) { return question.nodeId === S.nodeFilter; });
    if (S.chapterFilter) return list.filter(function (question) { var node = nodeById()[question.nodeId]; return node && node.parent_id === S.chapterFilter; });
    return list;
  }
  function currentQuestion() {
    if (!S.currentQuestionId) return null;
    if (S.questionDetail && S.questionDetail.id === S.currentQuestionId) return S.questionDetail;
    return null;
  }
  var PRACTICE_PAGE_SIZE = 20;
  function practiceQuestionRow(id) { return (S.questions || []).filter(function (question) { return question.id === id; })[0] || null; }
  function questionChapterId(question) {
    var node = question ? nodeById()[question.nodeId] : null;
    return node ? (node.level === 0 ? node.id : (node.parent_id || '')) : '';
  }
  function questionsOfChapter(chapterId) {
    if (!chapterId) return [];
    return questionsSorted().filter(function (question) {
      var node = nodeById()[question.nodeId];
      return node && (node.level === 0 ? node.id : node.parent_id) === chapterId;
    });
  }
  function chapterQuestionStats(chapterId) {
    var total = 0, attempted = 0, mastered = 0;
    childNodes(chapterId).forEach(function (node) {
      var stats = nodeStats(node.id);
      total += stats.questionCount; attempted += stats.attempted; mastered += stats.mastered;
    });
    var local = questionsOfChapter(chapterId).length;
    if (local) total = local;
    return { total: total, attempted: Math.min(attempted, total), mastered: Math.min(mastered, total) };
  }
  function practiceRecommendedChapter() {
    var recommendation = recommendNode();
    if (recommendation && recommendation.chapter) return recommendation.chapter.id;
    var latest = (S.progress && S.progress.latest) || [];
    for (var index = 0; index < latest.length; index += 1) {
      var question = practiceQuestionRow(latest[index].question_id);
      if (question) return questionChapterId(question);
    }
    var chapters = chapterList();
    return chapters.length ? chapters[0].id : '';
  }
  function practiceDefaultChapter() {
    if (S.chapterFilter) return S.chapterFilter;
    if (S.nodeFilter) { var node = nodeById()[S.nodeFilter]; if (node) return node.parent_id || ''; }
    var question = currentQuestion() || (S.currentQuestionId ? practiceQuestionRow(S.currentQuestionId) : null);
    if (question) return questionChapterId(question);
    return practiceRecommendedChapter();
  }
  function practiceChapterIsOpen(chapterId) {
    if (typeof S.practiceChapterOpen[chapterId] === 'boolean') return S.practiceChapterOpen[chapterId];
    return chapterId === practiceDefaultChapter();
  }
  function practiceNavigationQuestions() {
    if (S.nodeFilter || S.chapterFilter) return filteredQuestions();
    var question = currentQuestion() || (S.currentQuestionId ? practiceQuestionRow(S.currentQuestionId) : null);
    if (question) {
      var chapterQuestions = questionsOfChapter(questionChapterId(question));
      if (chapterQuestions.length) return chapterQuestions;
    }
    return filteredQuestions();
  }
  function practiceSheetQuestions() {
    if (currentQuestion() || (S.currentQuestionId && practiceQuestionRow(S.currentQuestionId))) return practiceNavigationQuestions();
    if (S.nodeFilter || S.chapterFilter) return filteredQuestions();
    var chapterQuestions = questionsOfChapter(practiceDefaultChapter());
    return chapterQuestions.length ? chapterQuestions : filteredQuestions();
  }
  function practiceSheetContext() {
    var scopeNode = S.nodeFilter ? nodeById()[S.nodeFilter] : null;
    var question = currentQuestion() || (S.currentQuestionId ? practiceQuestionRow(S.currentQuestionId) : null);
    var chapterId = scopeNode ? (scopeNode.parent_id || '') : (S.chapterFilter || (question ? questionChapterId(question) : practiceDefaultChapter()));
    return {
      questions: practiceSheetQuestions(),
      chapterId: chapterId,
      isNode: !!scopeNode,
      node: scopeNode,
      title: scopeNode ? (chapterTitleOf(scopeNode.id) + ' / ' + nodeTitleOf(scopeNode.id)) : nodeTitleOf(chapterId)
    };
  }
  function practiceSheetCounts(sheet) {
    var total = sheet.questions.length, attempted = 0, correct = 0, wrong = 0, pending = 0;
    sheet.questions.forEach(function (question) {
      var attempt = attemptOf(question.id);
      if (!attempt) return;
      attempted += 1;
      if (attempt.status === 'correct') correct += 1;
      else if (attempt.status === 'pending') pending += 1;
      else wrong += 1;
    });
    return { total: total, attempted: attempted, correct: correct, wrong: wrong, pending: pending, unanswered: Math.max(0, total - attempted), percent: total ? Math.round(attempted / total * 100) : 0 };
  }
  function practiceResumeTarget(list) {
    if (!list.length) return null;
    var index = S.currentQuestionId ? list.findIndex(function (question) { return question.id === S.currentQuestionId; }) : -1;
    if (index < 0 && S.last && S.last.course === S.courseId && S.last.tab === 'practice' && S.last.questionId) {
      index = list.findIndex(function (question) { return question.id === S.last.questionId; });
    }
    if (index < 0) {
      var latest = (S.progress && S.progress.latest) || [];
      for (var row = 0; row < latest.length && index < 0; row += 1) {
        index = list.findIndex(function (question) { return question.id === latest[row].question_id; });
      }
    }
    if (index < 0) index = 0;
    return { question: list[index], index: index, total: list.length };
  }
  var draftMemory = Object.create(null);
  function draftKey(question) {
    var key = 'course-answer-draft:' + S.courseId + ':' + question.id + ':' + question.version;
    return root.XueyaDataKey ? root.XueyaDataKey(key) : key;
  }
  function readDraft(question) {
    var key = draftKey(question);
    if (draftMemory[key]) return draftMemory[key];
    try {
      var draft = JSON.parse(sessionStorage.getItem(key) || 'null');
      if (draft && Object.prototype.hasOwnProperty.call(draft, 'answer') && typeof draft.operationId === 'string') {
        draft.persisted = true;
        return draftMemory[key] = draft;
      }
    } catch (error) { /* the in-page draft still works when storage is blocked */ }
    return null;
  }
  function writeDraft(question, answer) {
    var key = draftKey(question), previous = readDraft(question);
    var draft = { answer: answer, operationId: previous && JSON.stringify(previous.answer) === JSON.stringify(answer) ? previous.operationId : uid(), persisted: true };
    draftMemory[key] = draft;
    try { sessionStorage.setItem(key, JSON.stringify(draft)); }
    catch (error) { draft.persisted = false; }
    return draft;
  }
  function clearDraft(key) {
    delete draftMemory[key];
    try { sessionStorage.removeItem(key); } catch (error) {}
  }
  function submitErrorMessage(error) {
    var code = error.code || error.message || '';
    var messages = {
      AUTH_REQUIRED: '登录状态已失效，请刷新页面后重新登录。',
      AUTH_SCOPE_MISMATCH: '登录账号发生变化，请刷新页面后重新登录。',
      STALE_QUESTION_VERSION: '题目版本已更新，请重新打开题目核对后提交。',
      EXAM_ANSWER_FORBIDDEN: '这道题仍在未交卷的试卷中，请先交卷后再单题作答。'
    };
    if (messages[code]) return messages[code];
    if (error.name === 'TimeoutError' || error.name === 'AbortError') return '请求超时，暂未确认保存结果，可以重试确认。';
    if (/Failed to fetch|NetworkError|Load failed|SERVICE_UNAVAILABLE/i.test(code)) return '无法连接本地服务，服务恢复后可以重试。';
    return '本次提交未确认成功，请重试。';
  }
  function loadQuestionDetail() {
    var id = S.currentQuestionId;
    if (!id || S.questionLoading) return;
    var token = S.token;
    S.questionLoading = true; S.questionError = ''; S.submitError = '';
    api('/api/learning/space/catalog/questions/' + encodeURIComponent(id)).then(function (value) {
      if (token !== S.token || !S.mounted || S.currentQuestionId !== id) return;
      var row = (S.questions || []).filter(function (item) { return item.id === id; })[0] || {};
      S.questionDetail = Object.assign({}, row, value.question || {});
      var latest = attemptMap()[id];
      if (!latest || latest.question_version !== S.questionDetail.version) return null;
      // Restore the latest submitted attempt for every question type, so a
      // reopened or refreshed question keeps its answer and graded feedback.
      return api('/api/learning/space/catalog/attempts/' + encodeURIComponent(latest.id)).then(function (saved) {
        if (token !== S.token || !S.mounted || S.currentQuestionId !== id) return null;
        var draft = readDraft(S.questionDetail), attempt = saved.attempt;
        if (!attempt || attempt.question_id !== id || attempt.question_version !== S.questionDetail.version) return null;
        // A lost acknowledgement can leave a draft whose operation already
        // exists on the host. Restore that receipt rather than submitting twice.
        if (draft && draft.operationId === attempt.idempotency_key) clearDraft(draftKey(S.questionDetail));
        return attempt;
      }).catch(function () { return null; });
    }).then(function (attempt) {
      if (token !== S.token || !S.mounted || S.currentQuestionId !== id) return;
      S.questionLoading = false;
      S.attempt = attempt;
      renderCourse();
      var card = S.host && S.host.querySelector('[data-ccv-qcard]');
      if (card) { try { card.focus({ preventScroll: true }); } catch (error) {} }
    }).catch(function (error) {
      if (token !== S.token || !S.mounted) return;
      S.questionLoading = false; S.questionError = error.message || '题目读取失败';
      renderCourse();
    });
  }
  function nodeTitleOf(id) { var node = nodeById()[id]; return node ? node.title : ''; }
  function chapterTitleOf(nodeId) { var node = nodeById()[nodeId]; return node ? nodeTitleOf(node.parent_id) : ''; }

  /* --------------------------------------------------------------- reader */
  function readerPrefsKey() { return root.XueyaDataKey ? root.XueyaDataKey('course-reader-settings') : 'course-reader-settings'; }
  function clampReaderSetting(value, min, max, fallback, decimals) {
    var number = Number(value);
    if (!isFinite(number)) number = fallback;
    number = Math.max(min, Math.min(max, number));
    var factor = Math.pow(10, decimals || 0);
    return Math.round(number * factor) / factor;
  }
  function mergeReaderPrefs(prefs, saved) {
    if (!saved || typeof saved !== 'object') return prefs;
    if (saved.font !== undefined && saved.font !== null) prefs.font = clampReaderSetting(saved.font, 14, 22, 16, 0);
    if (saved.line !== undefined && saved.line !== null) prefs.line = clampReaderSetting(saved.line, 1.5, 2.2, 1.8, 1);
    if (saved.measure !== undefined && saved.measure !== null) prefs.measure = clampReaderSetting(saved.measure, 30, 40, 37, 0);
    if (saved.spacing !== undefined && saved.spacing !== null) prefs.spacing = clampReaderSetting(saved.spacing, -0.02, 0.1, 0, 2);
    return prefs;
  }
  function readReaderPrefs() {
    var prefs = { font: 16, line: 1.8, measure: 37, spacing: 0 };
    try { mergeReaderPrefs(prefs, JSON.parse(localStorage.getItem('xueya-reader-defaults') || 'null')); } catch (error) { /* global defaults are optional */ }
    try { mergeReaderPrefs(prefs, JSON.parse(localStorage.getItem(readerPrefsKey()) || 'null')); } catch (error) { /* scoped overrides are optional */ }
    return prefs;
  }
  function saveReaderPrefs(prefs) {
    try { localStorage.setItem(readerPrefsKey(), JSON.stringify(prefs || {})); } catch (error) { /* optional persistence */ }
  }
  function parseCssColor(value) {
    var match = String(value || '').match(/rgba?\(([^)]+)\)/);
    if (!match) return null;
    var parts = match[1].split(/[\s,\/]+/).filter(function (part) { return part !== ''; });
    if (parts.length < 3) return null;
    return [Number(parts[0]), Number(parts[1]), Number(parts[2]), parts.length > 3 ? Number(parts[3]) : 1];
  }
  function effectiveBackgroundColor(element) {
    var current = element;
    while (current && current.nodeType === 1) {
      var rgba = parseCssColor(root.getComputedStyle(current).backgroundColor);
      if (rgba && rgba[3] > 0.01) return rgba;
      current = current.parentElement;
    }
    return [255, 255, 255, 1];
  }
  function relativeLuminance(rgba) {
    var channels = [0, 1, 2].map(function (index) {
      var value = Math.min(255, Math.max(0, rgba[index])) / 255;
      return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  }
  function contrastRatio(foreground, background) {
    var left = relativeLuminance(foreground), right = relativeLuminance(background);
    return (Math.max(left, right) + 0.05) / (Math.min(left, right) + 0.05);
  }
  function formatReaderSpacing(value) {
    var text = Number(value).toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
    return (text === '' || text === '-0' ? '0' : text) + ' em';
  }
  function applyReaderPrefs() {
    if (!S.host) return;
    var prefs = S.readerPrefs || readReaderPrefs();
    var article = S.host.querySelector('[data-ccv-reader-article]');
    if (!article) return;
    article.style.setProperty('--reader-font-size', prefs.font + 'px');
    article.style.setProperty('--reader-line-height', String(prefs.line));
    article.style.setProperty('--reader-measure', String(prefs.measure));
    article.style.setProperty('--reader-letter-spacing', prefs.spacing + 'em');
    var outputValues = { font: prefs.font + ' px', line: prefs.line.toFixed(1), measure: prefs.measure + ' 字', spacing: formatReaderSpacing(prefs.spacing) };
    S.host.querySelectorAll('[data-ccv-reader-output]').forEach(function (output) {
      var key = output.getAttribute('data-ccv-reader-output');
      if (Object.prototype.hasOwnProperty.call(outputValues, key)) output.textContent = outputValues[key];
    });
    var content = S.host.querySelector('[data-ccv-reader-content]');
    var contrast = S.host.querySelector('[data-ccv-reader-contrast]');
    if (content && contrast) {
      var foreground = parseCssColor(root.getComputedStyle(content).color);
      var background = effectiveBackgroundColor(article);
      if (foreground && background) {
        var ratio = contrastRatio(foreground, background);
        contrast.textContent = '正文对比度 ' + ratio.toFixed(1) + ' : 1 · WCAG ' + (ratio >= 7 ? 'AAA' : ratio >= 4.5 ? 'AA' : '偏低');
      }
    }
  }
  function readerMarkup() {
    if (S.readerError) return '<div class="ccv-reader__state">' + unifiedError('文章读取失败', S.readerError, 'data-ccv-reader-retry', '#space/learn') + '</div>';
    if (!S.readerDetail || !S.readerDetail.node) return '<div class="ccv-reader__state">' + skeletonState('course', '正在打开阅读') + '</div>';
    var node = S.readerDetail.node;
    var prefs = S.readerPrefs || readReaderPrefs();
    var nodes = nodeById();
    var course = S.course || {};
    var chapter = node.level === 0 ? node : (nodes[node.parent_id] || null);
    var htmlContent = node.content_l2 || node.content_l1 || node.summary || '';
    var plain = String(htmlContent).replace(/<[^>]*>/g, ' ').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, '');
    var charCount = Array.from(plain).length;
    var minutes = Math.max(1, Math.ceil(charCount / 400));
    var body = htmlContent
      ? '<div class="ccv-reader__content ccv-rich rich-content" data-ccv-reader-content>' + rich(htmlContent) + '</div>'
      : emptyState('暂无正文内容', '该知识点尚未提供可阅读正文。');
    var toc = chapterList().map(function (chapterNode) {
      var chapterActive = chapterNode.id === node.id;
      var chapterButton = '<button type="button" class="ccv-reader__toc-chapter' + (chapterActive ? ' is-active' : '') + '" data-ccv-read-node="' + esc(chapterNode.id) + '"' + (chapterActive ? ' aria-current="page"' : '') + '>' + esc(chapterNode.title) + '</button>';
      var kids = childNodes(chapterNode.id);
      var children = kids.length ? '<div class="ccv-reader__toc-children">' + kids.map(function (kid) {
        var active = kid.id === node.id;
        var kidStats = nodeStats(kid.id);
        var status = nodeStatus(kid.id);
        return '<button type="button" class="ccv-reader__toc-node' + (active ? ' is-active' : '') + '" data-ccv-read-node="' + esc(kid.id) + '"' + (active ? ' aria-current="page"' : '') + '>' +
          '<span class="ccv-reader__toc-dot ccv-reader__toc-dot--' + esc(status) + '" aria-hidden="true"></span>' +
          '<span class="ccv-reader__toc-label">' + esc(kid.title) + '</span>' +
          (kidStats.questionCount ? '<small>' + kidStats.mastered + '/' + kidStats.questionCount + '</small>' : '') +
          '</button>';
      }).join('') + '</div>' : '';
      return '<div class="ccv-reader__toc-group">' + chapterButton + children + '</div>';
    }).join('');
    var leaves = allLeafNodes();
    var currentIndex = -1;
    for (var index = 0; index < leaves.length; index += 1) { if (leaves[index].id === node.id) { currentIndex = index; break; } }
    var previous = currentIndex > 0 ? leaves[currentIndex - 1] : null;
    var next = currentIndex >= 0 && currentIndex < leaves.length - 1 ? leaves[currentIndex + 1] : null;
    var practiceCount = node.level === 0 ? Math.max(nodeStats(node.id).questionCount, questionsOfChapter(node.id).length) : nodeStats(node.id).questionCount;
    var practiceLabel = node.level === 0 ? '练习本章 ' : '练习本节 ';
    var fields = [
      { key: 'font', label: '字号', min: 14, max: 22, step: 1, value: prefs.font, output: prefs.font + ' px' },
      { key: 'line', label: '行高', min: 1.5, max: 2.2, step: 0.1, value: prefs.line, output: prefs.line.toFixed(1) },
      { key: 'measure', label: '行宽', min: 30, max: 40, step: 1, value: prefs.measure, output: prefs.measure + ' 字' },
      { key: 'spacing', label: '字距', min: -0.02, max: 0.1, step: 0.01, value: prefs.spacing, output: formatReaderSpacing(prefs.spacing) }
    ];
    var settings = fields.map(function (field) {
      var id = 'ccv-reader-setting-' + field.key;
      return '<div class="ccv-reader__field"><div class="ccv-reader__field-head"><label for="' + id + '">' + esc(field.label) + '</label><output for="' + id + '" data-ccv-reader-output="' + field.key + '">' + esc(field.output) + '</output></div>' +
        '<input id="' + id + '" type="range" min="' + field.min + '" max="' + field.max + '" step="' + field.step + '" value="' + field.value + '" data-ccv-reader-setting="' + field.key + '"></div>';
    }).join('');
    return '<div class="ccv-reader">' +
      '<aside class="ccv-reader__toc" aria-label="课程目录"><div class="ccv-reader__toc-head"><p class="ccv-eyebrow">目录</p><h2>课程目录</h2></div><div class="ccv-reader__toc-list">' + toc + '</div></aside>' +
      '<article class="ccv-reader__article" data-ccv-reader-article style="--reader-font-size:' + prefs.font + 'px;--reader-line-height:' + prefs.line + ';--reader-measure:' + prefs.measure + ';--reader-letter-spacing:' + prefs.spacing + 'em">' +
        '<header class="ccv-reader__head"><p class="ccv-eyebrow ccv-reader__course">' + esc((course.name || '课程') + (chapter ? ' · ' + chapter.title : '')) + '</p>' +
        '<h1 class="ccv-reader__title">' + esc(node.title || '') + '</h1>' +
        '<div class="ccv-reader__meta">' + statusChip(nodeStatus(node.id)) + '<span>约 ' + charCount + ' 字</span><span>阅读约 ' + minutes + ' 分钟</span></div></header>' +
        body +
        '<footer class="ccv-reader__foot">' +
          '<button type="button" class="ccv-btn ccv-btn--ghost ccv-reader__step" data-ccv-read-node="' + (previous ? esc(previous.id) : '') + '"' + (previous ? '' : ' disabled') + '>← 上一节</button>' +
          '<button type="button" class="ccv-btn ccv-btn--primary ccv-reader__practice" data-ccv-read-practice' + (practiceCount ? '' : ' disabled') + '>' + esc(practiceLabel + practiceCount + ' 题 →') + '</button>' +
          '<button type="button" class="ccv-btn ccv-btn--ghost ccv-reader__step" data-ccv-read-node="' + (next ? esc(next.id) : '') + '"' + (next ? '' : ' disabled') + '>下一节 →</button>' +
        '</footer>' +
      '</article>' +
      '<aside class="ccv-reader__settings" aria-label="阅读排版">' +
        '<div class="ccv-reader__settings-head"><h2>阅读排版</h2><button type="button" class="ccv-btn ccv-btn--ghost ccv-reader__reset" data-ccv-reader-reset>重置</button></div>' +
        settings +
        '<div class="ccv-reader__contrast"><span>对比度</span><strong data-ccv-reader-contrast>计算中…</strong></div>' +
        '<p class="ccv-reader__tip">一行 35–40 个汉字更好读。</p>' +
      '</aside>' +
    '</div>';
  }
  function loadReaderNode() {
    if (!S.mounted || S.tab !== 'read' || !S.course) return;
    var id = S.readerNodeId;
    var nodes = nodeById();
    if (!id || !nodes[id]) {
      var recommendation = recommendNode();
      var fallback = recommendation && recommendation.node ? recommendation.node.id : (allLeafNodes()[0] ? allLeafNodes()[0].id : '');
      if (!fallback) {
        if (S.readerError !== '当前课程暂无可阅读的知识点。') { S.readerLoading = false; S.readerDetail = null; S.readerError = '当前课程暂无可阅读的知识点。'; renderCourse(); }
        return;
      }
      S.readerNodeId = fallback; S.readerDetail = null; S.readerError = ''; S.readerLoading = false;
      replaceUrl(courseUrl(S.courseId, '/read/' + encodeURIComponent(fallback)));
      renderCourse();
      return;
    }
    if (S.readerLoading) return;
    if (S.readerDetail && S.readerDetail.node && S.readerDetail.node.id === id) return;
    var token = S.token, courseId = S.courseId;
    S.readerLoading = true; S.readerError = '';
    api('/api/learning/space/catalog/nodes/' + encodeURIComponent(id)).then(function (value) {
      if (token !== S.token || !S.mounted || S.tab !== 'read' || S.courseId !== courseId || S.readerNodeId !== id) return;
      S.readerDetail = value; S.readerLoading = false; S.readerError = '';
      renderCourse();
    }).catch(function (error) {
      if (token !== S.token || !S.mounted || S.tab !== 'read' || S.courseId !== courseId || S.readerNodeId !== id) return;
      S.readerLoading = false; S.readerError = error.message || '文章读取失败';
      renderCourse();
    });
  }
  function openReader(nodeId) {
    var node = nodeById()[nodeId];
    if (!node) { toast('该知识点不在当前课程图谱中。'); return; }
    if (S.tab === 'read' && S.readerNodeId === nodeId && S.readerDetail && S.readerDetail.node && S.readerDetail.node.id === nodeId) return;
    closeNodeModal(true);
    S.tab = 'read'; S.readerNodeId = nodeId; S.readerDetail = null; S.readerLoading = false; S.readerError = '';
    S.currentQuestionId = ''; S.attempt = null; S.questionDetail = null; S.questionError = ''; S.submitError = '';
    replaceUrl(courseUrl(S.courseId, '/read/' + encodeURIComponent(nodeId)));
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: 'read', chapterTitle: node.level === 0 ? node.title : chapterTitleOf(nodeId), nodeTitle: node.title, node: nodeId });
    renderCourse();
  }
  function bindReader() {
    if (!S.host) return;
    S.host.querySelectorAll('[data-ccv-read-node]').forEach(function (button) {
      button.onclick = function () { var target = button.getAttribute('data-ccv-read-node'); if (target) openReader(target); };
    });
    var retry = S.host.querySelector('[data-ccv-reader-retry]');
    if (retry) retry.onclick = function () { S.readerDetail = null; S.readerError = ''; S.readerLoading = false; renderCourse(); };
    S.host.querySelectorAll('[data-ccv-reader-setting]').forEach(function (input) {
      input.oninput = function () {
        var prefs = S.readerPrefs || readReaderPrefs();
        var key = input.getAttribute('data-ccv-reader-setting');
        if (key === 'font') prefs.font = clampReaderSetting(input.value, 14, 22, 16, 0);
        else if (key === 'line') prefs.line = clampReaderSetting(input.value, 1.5, 2.2, 1.8, 1);
        else if (key === 'measure') prefs.measure = clampReaderSetting(input.value, 30, 40, 37, 0);
        else if (key === 'spacing') prefs.spacing = clampReaderSetting(input.value, -0.02, 0.1, 0, 2);
        S.readerPrefs = prefs;
        saveReaderPrefs(prefs);
        applyReaderPrefs();
      };
    });
    var reset = S.host.querySelector('[data-ccv-reader-reset]');
    if (reset) reset.onclick = function () {
      S.readerPrefs = { font: 16, line: 1.8, measure: 37, spacing: 0 };
      saveReaderPrefs(S.readerPrefs);
      renderCourse();
    };
    var practiceButton = S.host.querySelector('[data-ccv-read-practice]');
    if (practiceButton) practiceButton.onclick = function () {
      var node = S.readerDetail && S.readerDetail.node;
      if (!node) return;
      ensureQuestions().then(function () {
        if (S.tab !== 'read' || !S.readerDetail || !S.readerDetail.node || S.readerDetail.node.id !== node.id) return;
        var list = node.level === 0 ? questionsOfChapter(node.id) : (S.questions || []).filter(function (question) { return question.nodeId === node.id; });
        if (!list.length) { toast('本节暂无已发布题目。'); return; }
        openPractice(node.id, list[0].id);
      });
    };
    applyReaderPrefs();
  }

  function courseHeadMarkup() {
    var course = S.course || {};
    if (S.tab === 'overview') {
      return '<header class="ccv-course-hero">' +
        '<div class="ccv-course-hero__cover" style="--ccv-book-tint:' + bookTint(course) + ';--ccv-book-ink:' + bookInk(course) + '"><span class="ccv-book__spine" aria-hidden="true"></span>' +
        '<span class="ccv-book__kicker">' + esc(isPersonal(course) ? '个人课程' : '平台课程') + '</span>' +
        '<strong class="ccv-book__name">' + esc(course.name || '课程') + '</strong>' +
        '<span class="ccv-book__art" aria-hidden="true">' + bookArt(course) + '</span>' +
        '<span class="ccv-book__imprint">' + esc(course.category || '计算机核心课程') + '</span></div>' +
        '<div class="ccv-course-hero__body"><p class="ccv-eyebrow">' + esc(course.category || 'COURSE') + '</p>' +
        '<h1 class="ccv-title">' + esc(course.name || '课程') + '</h1>' +
        '<p class="ccv-sub">' + esc(course.description || '该课程暂无简介。') + '</p>' +
        '<div class="ccv-hero-actions"><button type="button" class="ccv-btn ccv-btn--primary" data-ccv-continue-learn>继续学习 →</button>' + bookActionsMarkup() + '</div></div></header>';
    }
    var titles = { graph: ['知识星轨', '逐层展开，定位知识点与学习资源；掌握状态来自真实作答记录。'], practice: ['题目', '按章节与知识点精确练习；提交后由服务端记录真实作答。'] };
    var info = titles[S.tab] || titles.graph;
    return '<header class="ccv-course-head"><div><p class="ccv-eyebrow">' + esc(course.name || '课程') + '</p>' +
      '<h1 class="ccv-title">' + esc(info[0]) + '</h1><p class="ccv-sub">' + esc(info[1]) + '</p></div></header>';
  }
  function bookActionsMarkup() {
    if (S.tab !== 'overview') return '';
    return '<a class="ccv-btn ccv-btn--ghost ccv-hero-link" data-ccv-book-graph href="' + esc(bookUrl(S.courseId, '/graph')) + '" target="_blank" rel="noopener"><span class="material-symbols-outlined" aria-hidden="true">hub</span><span>知识星轨</span></a>' +
      '<a class="ccv-btn ccv-btn--ghost ccv-hero-link" data-ccv-book-practice href="' + esc(bookUrl(S.courseId, '/practice')) + '" target="_blank" rel="noopener"><span class="material-symbols-outlined" aria-hidden="true">quiz</span><span>题目</span></a>';
  }
  function renderCourse() {
    if (!S.host) return;
    var crumbs;
    if (S.courseLoading || !S.course) {
      crumbs = '<div class="ccv-root"><p class="ccv-breadcrumb"><a href="#space/learn">课程书架</a></p>';
      S.host.innerHTML = crumbs + (S.courseError ? unifiedError('课程内容读取失败', S.courseError, 'data-ccv-retry-course', '#space/learn') : skeletonState('course', '正在读取课程内容')) + '</div>';
      bindCourse();
      return;
    }
    var shelfUrl = root.XueyaBookPage ? './#space/learn' : '#space/learn';
    var crumb = S.tab === 'overview' ? (root.XueyaBookPage ? '' : '<p class="ccv-breadcrumb"><a href="' + shelfUrl + '">← 返回课程书架</a></p>') : '<p class="ccv-breadcrumb"><a href="' + shelfUrl + '">课程书架</a><span aria-hidden="true">/</span><span>' + esc(S.course.name || '课程') + '</span><span aria-hidden="true">/</span><span>' + esc({ graph: '知识星轨', practice: '题目', read: '阅读' }[S.tab] || '') + '</span></p>';
    var tabBody;
    if (S.tab === 'read') tabBody = readerMarkup();
    else if (S.tab === 'graph') tabBody = graphTabMarkup();
    else if (S.tab === 'practice') tabBody = practiceTabMarkup();
    else tabBody = overviewMarkup();
    var overviewLabel = S.tab === 'overview' ? '<h2 class="ccv-overview-label">课程概览</h2>' : '';
    S.host.innerHTML = '<div class="ccv-root">' + crumb + (S.tab === 'read' ? '' : courseHeadMarkup()) + overviewLabel + '<div class="ccv-tabpanel">' + tabBody + '</div></div>';
    bindCourse();
    afterRender();
  }
  function bindCourse() {
    if (!S.host) return;
    var retry = S.host.querySelector('[data-ccv-retry-course]');
    if (retry) retry.onclick = function () { loadCourse(); };
    S.host.querySelectorAll('[data-ccv-goto-graph]').forEach(function (graphButton) { graphButton.onclick = function () { switchTab('graph'); }; });
    S.host.querySelectorAll('[data-ccv-continue-learn]').forEach(function (continueButton) { continueButton.onclick = function () {
      var recommendation = recommendNode();
      if (root.XueyaBookPage) {
        var suffix = recommendation && recommendation.node ? '/graph/' + encodeURIComponent(recommendation.node.id) : '/graph';
        root.open(bookUrl(S.courseId, suffix), '_blank', 'noopener');
        return;
      }
      if (recommendation && recommendation.node) { S.tab = 'graph'; S.focusNodeRequest = recommendation.node.id; replaceUrl(courseUrl(S.courseId, '/graph/' + encodeURIComponent(recommendation.node.id))); renderCourse(); }
      else switchTab('graph');
    }; });
    S.host.querySelectorAll('[data-ccv-node]').forEach(function (button) {
      button.onclick = function (event) { event.preventDefault(); openNodeModal(button.dataset.ccvNode, button); };
    });
    var sheet = S.host.querySelector('[data-ccv-retry-materials]');
    if (sheet) sheet.onclick = function () { loadMaterials(); };
    if (S.tab === 'practice') bindPractice();
    if (S.tab === 'read') bindReader();
  }
  function switchTab(tab, options) {
    if (root.XueyaBookPage && (tab === 'graph' || tab === 'practice')) {
      root.open(bookUrl(S.courseId, '/' + tab), '_blank', 'noopener');
      return;
    }
    options = options || {};
    if (S.tab === tab && !options.force) return;
    S.tab = tab;
    S.attempt = null;
    closeNodeModal(true);
    if (tab !== 'practice') { S.currentQuestionId = ''; }
    replaceUrl(courseUrl(S.courseId, tab === 'overview' ? '' : '/' + tab));
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: tab });
    renderCourse();
  }
  function afterRender() {
    if (!S.host || !S.mounted) return;
    if (S.tab === 'graph') mountGraph();
    if (S.tab === 'practice') { ensureQuestions(); if (S.currentQuestionId && !currentQuestion()) loadQuestionDetail(); }
    if (S.tab === 'read') { ensureQuestions(); loadReaderNode(); }
    if (S.tab === 'overview') loadProgrammingIfNeeded();
  }

  /* --------------------------------------------------------------- overview */
  function statCard(label, value, detail, extra) {
    return '<div class="ccv-stat">' + (extra ? '<span class="material-symbols-outlined ccv-stat__icon" aria-hidden="true">' + extra + '</span>' : '') +
      '<small>' + esc(label) + '</small><strong>' + value + '</strong><span>' + detail + '</span></div>';
  }
  function overviewMarkup() {
    var stats = courseProgressStats();
    var recommendation = recommendNode();
    var weak = weakNodes();
    var statHtml = '<div class="ccv-stats">' +
      statCard('课程学习进度', stats.percent + '%', '已作答 ' + stats.attempted + ' / ' + stats.questionCount + ' 题', 'insights') +
      statCard('已掌握知识点', stats.masteredNodes + ' / ' + stats.nodeTotal, '以最近一次作答为准', 'verified') +
      statCard('待巩固知识', String(stats.weak), stats.weak ? '点击下方“待巩固”进入练习' : '暂无待巩固知识点', 'priority_high') +
      statCard('练习正确率', stats.accuracy == null ? '暂无' : stats.accuracy + '%', stats.accuracy == null ? '还没有作答记录，不预填' : '按每题最近一次作答计算', 'percent') +
      '</div>';
    var chapterHtml = chapterList().map(function (chapter, index) {
      var children = childNodes(chapter.id);
      var roll = chapterRollup(chapter.id);
      var answered = children.reduce(function (sum, node) { return sum + nodeStats(node.id).attempted; }, 0);
      var total = children.reduce(function (sum, node) { return sum + nodeStats(node.id).questionCount; }, 0);
      var nodeLinks = children.map(function (node) {
        var status = nodeStatus(node.id);
        var stats2 = nodeStats(node.id);
        return '<button type="button" class="ccv-node-link" data-ccv-node="' + esc(node.id) + '" title="打开知识点详情：' + esc(node.title) + '">' +
          '<span class="ccv-node-link__dot ccv-node-link__dot--' + esc(status) + '" aria-hidden="true">' + statusIcon(status) + '</span>' +
          '<span class="ccv-node-link__name">' + esc(node.title) + '</span>' +
          '<small>' + esc(SUMMARY_STATUS[status]) + (stats2.questionCount ? ' · ' + stats2.questionCount + ' 题' : '') + '</small></button>';
      }).join('');
      return '<li class="ccv-chapter-row"><details ' + (index === 0 ? 'open' : '') + ' data-ccv-chapter-details="' + esc(chapter.id) + '">' +
        '<summary class="ccv-chapter-row__summary">' +
        '<span class="ccv-chapter-row__index">' + String(index + 1).padStart(2, '0') + '</span>' +
        '<span class="ccv-chapter-row__main"><strong>' + esc(chapter.title) + '</strong>' +
        '<span class="ccv-chapter-row__meta">' + children.length + ' 个知识点 · 已作答 ' + answered + ' / ' + total + ' 题' + (roll.mastered ? ' · 已掌握 ' + roll.mastered : roll.started ? ' · 学习中 ' + roll.started : '') + '</span></span>' +
        '<span class="ccv-bar ccv-chapter-row__bar" role="img" aria-label="本章已作答进度"><i style="width:' + percent(answered, total) + '%"></i></span>' +
        '<span class="material-symbols-outlined ccv-chapter-row__chevron" aria-hidden="true">expand_more</span></summary>' +
        '<p class="ccv-chapter-row__desc">' + esc(chapter.summary || '') + '</p>' +
        '<div class="ccv-node-links">' + (nodeLinks || '<span class="ccv-muted">本章暂无知识点</span>') + '</div></details></li>';
    }).join('');
    var continueDetail = recommendation
      ? '<small>建议继续</small><strong>' + esc(recommendation.chapter.title) + ' · ' + esc(recommendation.node.title) + '</strong>' +
        statusChip(recommendation.status) +
        '<p class="ccv-muted">基于真实作答记录推荐：优先未掌握的知识点。</p>' +
        '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-continue-learn>继续学习 →</button>'
      : '<small>课程练习</small><strong>全部已发布配题均已掌握</strong><p class="ccv-muted">可以回看知识星轨或选择其他章节复习。</p><button type="button" class="ccv-btn" data-ccv-goto-graph>打开知识星轨</button>';
    var weakHtml = weak.length ? weak.slice(0, 8).map(function (node) {
      return '<button type="button" class="ccv-weak-row" data-ccv-node="' + esc(node.id) + '"><span>' + esc(node.title) + '</span><small>' + esc(chapterTitleOf(node.id)) + ' · 待巩固</small></button>';
    }).join('') : '<p class="ccv-muted">暂无待巩固知识点。所有已作答记录都在最近一次作答中达到满分。</p>';
    return statHtml +
      '<div class="ccv-overview-grid"><section class="ccv-panel"><div class="ccv-panel__head"><h2>章节清单</h2><span class="ccv-muted">纵向章节结构，展开查看知识点与真实状态</span></div>' +
      (chapterHtml ? '<ol class="ccv-chapters">' + chapterHtml + '</ol>' : emptyState('课程内容准备中', '该课程暂无已发布的章节与知识点。')) + '</section>' +
      '<aside class="ccv-aside"><section class="ccv-panel"><h2>继续学习</h2>' + continueDetail + '</section>' +
      '<section class="ccv-panel"><h2>待巩固</h2>' + weakHtml + '</section>' +
      '<section class="ccv-panel ccv-panel--note"><h2>学情说明</h2><p class="ccv-muted">学情已并入本概览（原“学情与错题”入口仍可访问，自动显示本页）。掌握度只在提交作答后更新；未作答显示未学习，不预填进度。</p></section></aside></div>' +
      (S.legacyProgress ? '<p class="ccv-footnote">你正在访问旧路由“学情与错题”，内容已合并到课程概览。</p>' : '');
  }

  /* ----------------------------------------------------------- graph tab */
  function graphTabMarkup() {
    return '<section class="ccv-graph-wrap"><div class="ccv-graph-host" data-ccv-graph-host>' + loadingState('正在加载知识星轨…') + '</div>' +
      '<p class="ccv-hint">星轨初始只显示课程根节点与一级章；点击章节逐层展开，点击知识点打开宽详情弹窗（不挤压画布）。掌握状态来自真实作答，★ 为本人真实收藏；408 四门课程可开启“索引考频”（仅已核验真题索引元数据，非官方大纲）；考纲范围数据未接入时显示明确空态。</p></section>';
  }
  function mountGraph() {
    if (!S.host || S.tab !== 'graph' || !S.graph) return;
    var host = S.host.querySelector('[data-ccv-graph-host]');
    if (!host) return;
    destroyStarMap();
    ensureStarMapAssets().then(function () {
      if (!S.mounted || S.tab !== 'graph' || !S.host || !host.isConnected) return;
      host.innerHTML = '';
      var instance = root.XueyaCourseStarMapV2.mount(host, {
        course: S.course,
        nodes: S.graph.nodes || [],
        edges: S.graph.edges || [],
        mastery: (function () {
          var map = {};
          var stats = masteryNodes();
          Object.keys(stats).forEach(function (id) { map[id] = { questionCount: stats[id].questionCount, attempted: stats[id].attempted, mastered: stats[id].mastered }; });
          return map;
        })(),
        syllabusReady: !!(examFrequencyForMap() && examFrequencyForMap().syllabusReady),
        syllabus: (function () { var f = examFrequencyForMap(); return f ? { ready: f.syllabusReady, nodeIds: f.syllabusNodeIds, version: f.syllabusVersion } : null; })(),
        favorites: S.favorites.slice(),
        favoriteAvailable: S.favoritesAvailable,
        frequency: examFrequencyForMap(),
        onOpenNode: function (nodeId, origin) { openNodeModal(nodeId, origin); },
        onPractice: function (nodeId) { openPractice(nodeId, ''); }
      });
      S.starMap = instance;
      if (S.focusNodeRequest) {
        var target = S.focusNodeRequest;
        S.focusNodeRequest = '';
        var element = instance.locate(target);
        openNodeModal(target, element);
      }
    }).catch(function (error) {
      if (host) host.innerHTML = errorState('知识星轨加载失败', error.message, 'data-ccv-retry-graph');
      var retry = host && host.querySelector('[data-ccv-retry-graph]');
      if (retry) retry.onclick = function () { mountGraph(); };
    });
  }

  /* ------------------------------------------------------------- practice */
  function questionTypeLabel(question) { return TYPE_LABELS[question.type] || question.type || '题目'; }
  function difficultyLabel(question) {
    var raw = question.difficulty || '';
    return DIFFICULTY_LABELS[raw] || raw || '难度未标注';
  }
  function practiceTreeMarkup() {
    var counts = {};
    (S.questions || []).forEach(function (question) { counts[question.nodeId] = (counts[question.nodeId] || 0) + 1; });
    var attemptedMap = attemptMap();
    var chapterRows = chapterList().map(function (chapter) {
      var children = childNodes(chapter.id);
      var total = children.reduce(function (sum, node) { return sum + (counts[node.id] || 0); }, 0);
      var selected = S.chapterFilter === chapter.id;
      var rows = children.map(function (node) {
        var qCount = counts[node.id] || 0;
        var answered = (S.questions || []).filter(function (question) { return question.nodeId === node.id && attemptedMap[question.id]; }).length;
        var status = nodeStatus(node.id);
        return '<button type="button" class="ccv-tree-node' + (S.nodeFilter === node.id ? ' is-active' : '') + '" data-ccv-filter-node="' + esc(node.id) + '"' + (qCount ? '' : ' disabled aria-disabled="true"') + '>' +
          '<span class="ccv-tree-node__dot ccv-tree-node__dot--' + esc(status) + '" aria-hidden="true">' + statusIcon(status) + '</span>' +
          '<span class="ccv-tree-node__name">' + esc(node.title) + '</span>' +
          '<small>' + (qCount ? answered + '/' + qCount : '无配题') + '</small></button>';
      }).join('');
      return '<div class="ccv-tree-chapter' + (selected ? ' is-open' : '') + '">' +
        '<button type="button" class="ccv-tree-item' + (selected && !S.nodeFilter ? ' is-active' : '') + '" data-ccv-filter-chapter="' + esc(chapter.id) + '" aria-expanded="' + selected + '">' +
        '<span class="ccv-tree-item__label">' + esc(chapter.title) + '</span><small>' + total + ' 题</small>' +
        '<span class="material-symbols-outlined ccv-tree-item__chevron" aria-hidden="true">expand_more</span></button>' +
        (qCountRows(children, total) ? '<div class="ccv-tree-children"' + (selected ? '' : ' hidden') + '>' + rows + '</div>' : '') + '</div>';
    }).join('');
    function qCountRows(children, total) { return total > 0; }
    return '<button type="button" class="ccv-tree-item' + (!S.chapterFilter && !S.nodeFilter ? ' is-active' : '') + '" data-ccv-filter-chapter="">' +
      '<span class="ccv-tree-item__label">全部章节</span><small>' + (S.questions ? S.questions.length : '—') + ' 题</small></button>' + chapterRows;
  }
  function practiceRangeLabel() {
    if (S.nodeFilter) return chapterTitleOf(S.nodeFilter) + ' / ' + nodeTitleOf(S.nodeFilter);
    if (S.chapterFilter) return nodeTitleOf(S.chapterFilter);
    return '全部章节';
  }
  function practiceTabMarkup() {
    var classes = 'ccv-practice' + (S.treeOpen ? ' is-tree-open' : '') + (S.auxOpen ? ' is-aux-open' : '');
    var tree = '<aside class="ccv-practice__tree" data-ccv-tree aria-label="章节与考点">' +
      '<div class="ccv-practice__tree-head"><h2>章节与考点</h2><button type="button" class="ccv-iconbtn" data-ccv-tree-toggle aria-label="' + (S.treeOpen ? '收起章节树' : '展开章节树') + '" aria-expanded="' + S.treeOpen + '">' + (S.treeOpen ? '«' : '»') + '</button></div>' +
      '<div class="ccv-practice__tree-body">' + practiceTreeMarkup() + '</div></aside>';
    var main = '<section class="ccv-practice__main" data-ccv-practice-main>' + practiceMainMarkup() + '</section>';
    var aux = '<aside class="ccv-practice__aux" data-ccv-aux aria-label="辅助信息">' + practiceAuxMarkup() + '</aside>';
    return '<div class="' + classes + '" data-ccv-practice>' +
      (S.questionsError ? errorState('题库读取失败', S.questionsError, 'data-ccv-retry-questions') : '') +
      tree + main + aux + '</div>';
  }
  function practiceToolbarMarkup() {
    var list = filteredQuestions();
    var index = S.currentQuestionId ? list.findIndex(function (question) { return question.id === S.currentQuestionId; }) : -1;
    var resume = practiceResumeTarget(list);
    var compactStats = practiceSheetCounts(practiceSheetContext());
    return '<div class="ccv-practice__bar"><div class="ccv-practice__crumb"><span class="ccv-eyebrow">章节练习</span><strong>' + esc(practiceRangeLabel()) + '</strong>' +
      '<small>' + (S.questions ? list.length + ' 题' : '读取中…') + (index >= 0 ? ' · 第 ' + (index + 1) + ' / ' + list.length + ' 题' : '') + '</small></div>' +
      '<div class="ccv-practice__progress" data-ccv-practice-progress role="progressbar" aria-label="当前范围作答进度" aria-valuemin="0" aria-valuemax="' + compactStats.total + '" aria-valuenow="' + compactStats.attempted + '"><span class="ccv-practice__progress-label">已作答 ' + compactStats.attempted + ' / ' + compactStats.total + '</span><span class="ccv-practice__progress-track" aria-hidden="true"><i style="width:' + compactStats.percent + '%"></i></span><small>' + compactStats.percent + '%</small></div>' +
      '<div class="ccv-practice__bar-actions">' +
      (resume ? '<button type="button" class="ccv-btn ccv-btn--primary ccv-practice__resume" data-ccv-resume-practice>继续上次：第 ' + (resume.index + 1) + ' / ' + resume.total + ' 题</button>' : '') +
      '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-tree-toggle aria-expanded="' + S.treeOpen + '">' + (S.treeOpen ? '收起章节' : '章节树') + '</button>' +
      '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-aux-toggle aria-expanded="' + S.auxOpen + '">' + (S.auxOpen ? '收起辅助' : '辅助栏') + '</button>' +
      '</div></div>';
  }
  function practiceMainMarkup() {
    if (S.questionsLoading && !S.questions) return practiceToolbarMarkup() + '<div class="ccv-panel">' + loadingState('正在读取课程题目…') + '</div>';
    if (S.questionsError && !S.questions) return practiceToolbarMarkup();
    var question = currentQuestion();
    if (S.currentQuestionId && !question) {
      return practiceToolbarMarkup() + '<div class="ccv-panel">' + (S.questionError ? errorState('题目读取失败', S.questionError, 'data-ccv-retry-question') : loadingState('正在读取题目…')) + '</div>';
    }
    return practiceToolbarMarkup() + (question ? questionCardMarkup(question) : practiceListMarkup());
  }
  function practiceListMarkup() {
    var list = filteredQuestions();
    if (!list.length) {
      return '<div class="ccv-panel">' + emptyState('该范围内暂无已发布题目', '换一个章节或知识点；题目必须通过发布门禁后才会出现。') + '</div>';
    }
    var chapters = chapterList();
    var chapterPosition = {};
    chapters.forEach(function (chapter, order) { chapterPosition[chapter.id] = order; });
    var grouped = {};
    list.forEach(function (question, index) {
      var chapterId = questionChapterId(question);
      if (!grouped[chapterId]) grouped[chapterId] = [];
      grouped[chapterId].push({ question: question, index: index });
    });
    var defaultChapter = practiceDefaultChapter();
    var groups = chapters.filter(function (chapter) { return grouped[chapter.id] && grouped[chapter.id].length; }).map(function (chapter) {
      var entries = grouped[chapter.id];
      var stats = { total: entries.length, attempted: 0, mastered: 0 };
      entries.forEach(function (entry) {
        var entryAttempt = attemptOf(entry.question.id);
        if (!entryAttempt) return;
        stats.attempted += 1;
        if (entryAttempt.status === 'correct') stats.mastered += 1;
      });
      var open = practiceChapterIsOpen(chapter.id);
      var pageCount = Math.max(1, Math.ceil(entries.length / PRACTICE_PAGE_SIZE));
      var page = Math.min(Math.max(1, parseInt(S.practiceChapterPages[chapter.id], 10) || 1), pageCount);
      S.practiceChapterPages[chapter.id] = page;
      var pageEntries = entries.slice((page - 1) * PRACTICE_PAGE_SIZE, page * PRACTICE_PAGE_SIZE);
      var rows = pageEntries.map(function (entry) {
        var question = entry.question, attempt = attemptOf(question.id);
        var state = attempt ? (attempt.status === 'correct' ? '已答对' : attempt.status === 'pending' ? '待评阅' : '待巩固') : '未作答';
        return '<button type="button" class="ccv-question-row" data-ccv-open-question="' + esc(question.id) + '">' +
          '<span class="ccv-question-row__num">' + String(entry.index + 1).padStart(2, '0') + '</span>' +
          '<span class="ccv-question-row__body"><span class="ccv-question-row__prompt">' + esc(clip(question.prompt, 88)) + '</span>' +
          '<span class="ccv-question-row__meta"><span class="ccv-badge">' + esc(questionTypeLabel(question)) + '</span>' +
          '<span class="ccv-badge ccv-badge--ghost">' + esc(nodeTitleOf(question.nodeId)) + '</span>' +
          '<span class="ccv-question-row__state' + (attempt ? (attempt.status === 'correct' ? ' is-good' : attempt.status === 'pending' ? ' is-pending' : ' is-bad') : '') + '">' + state + '</span></span></span>' +
          '<span class="material-symbols-outlined" aria-hidden="true">chevron_right</span></button>';
      }).join('');
      var pager = pageCount > 1 ? '<div class="ccv-list-pager"><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-chapter-prev="' + esc(chapter.id) + '"' + (page <= 1 ? ' disabled' : '') + '>上一页</button>' +
        '<span>第 ' + page + ' / ' + pageCount + ' 页 · 每页 ' + PRACTICE_PAGE_SIZE + ' 题</span>' +
        '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-chapter-next="' + esc(chapter.id) + '"' + (page >= pageCount ? ' disabled' : '') + '>下一页</button></div>' : '';
      return '<section class="ccv-practice-chapter' + (open ? ' is-open' : '') + '" data-ccv-practice-chapter="' + esc(chapter.id) + '">' +
        '<button type="button" class="ccv-list-chapter" data-ccv-list-chapter="' + esc(chapter.id) + '" aria-expanded="' + open + '">' +
        '<span class="ccv-list-chapter__index">第 ' + ((chapterPosition[chapter.id] || 0) + 1) + ' 章</span>' +
        '<span class="ccv-list-chapter__title">' + esc(chapter.title) + '</span>' +
        (chapter.id === defaultChapter && stats.mastered < stats.total ? '<span class="ccv-list-chapter__flag">正在学</span>' : '') +
        '<span class="ccv-list-chapter__meta">已作答 <b>' + stats.attempted + '</b> · 已掌握 <b>' + stats.mastered + '</b> · 共 <b>' + stats.total + '</b> 题</span>' +
        '<span class="material-symbols-outlined ccv-list-chapter__chevron" aria-hidden="true">expand_more</span></button>' +
        (open ? '<div class="ccv-practice-chapter__body"><div class="ccv-question-list">' + rows + '</div>' + pager + '</div>' : '') +
      '</section>';
    }).join('');
    return '<div class="ccv-panel ccv-practice-list"><div class="ccv-panel__head"><h2>题目列表</h2><span class="ccv-muted">共 ' + list.length + ' 道已发布题目 · 提交后显示答案与解析</span></div>' + groups + '</div>';
  }
  function optionsMarkup(question, attempt) {
    var result = attempt && attempt.evidence && attempt.evidence.result ? attempt.evidence.result : null;
    var revealed = !!result && result.status !== 'pending-review';
    var correct = revealed ? result.correctAnswer : null;
    var draft = attempt ? null : readDraft(question);
    var selected = attempt ? attempt.answer : draft ? draft.answer : null;
    var letters = ['A', 'B', 'C', 'D', 'E', 'F'];
    if (question.type === 'single' || question.type === 'multiple' || question.type === 'boolean') {
      var options = question.type === 'boolean' ? ['正确', '错误'] : (question.options || []);
      var inputType = question.type === 'multiple' ? 'checkbox' : 'radio';
      return '<div class="ccv-options">' + options.map(function (option, index) {
        var value = question.type === 'boolean' ? (index === 0) : index;
        var isChosen = question.type === 'multiple' ? Array.isArray(selected) && selected.indexOf(index) >= 0 : selected === value;
        var isCorrect = false, isWrong = false;
        if (revealed && correct != null) {
          if (question.type === 'multiple') {
            var correctList = Array.isArray(correct) ? correct : [correct];
            isCorrect = correctList.indexOf(index) >= 0;
            isWrong = isChosen && !isCorrect;
          } else {
            var correctValue = question.type === 'boolean' ? (correct === true ? 0 : 1) : correct;
            isCorrect = correctValue === index;
            isWrong = isChosen && !isCorrect;
          }
        }
        return '<label class="ccv-option' + (isCorrect ? ' is-correct' : '') + (isWrong ? ' is-wrong' : '') + (isChosen ? ' is-chosen' : '') + '">' +
          '<input type="' + inputType + '" name="ccv-answer" value="' + esc(String(value === true ? 'true' : value === false ? 'false' : value)) + '"' + (isChosen ? ' checked' : '') + '>' +
          '<span class="ccv-option__key" aria-hidden="true">' + letters[index] + '</span>' +
          '<span class="ccv-option__text">' + richInline(option) + '</span>' +
          (isCorrect ? '<span class="ccv-option__mark is-correct" aria-label="正确选项">✓</span>' : isWrong ? '<span class="ccv-option__mark is-wrong" aria-label="你的错误选项">✕</span>' : '') +
          '</label>';
      }).join('') + '</div>';
    }
    if (question.type === 'fill') {
      var blanks = (String(question.prompt || '').match(/____/g) || []).length || 1;
      var answer = Array.isArray(selected) ? selected : [];
      var expected = result && Array.isArray(result.correctAnswer) ? result.correctAnswer : null;
      var html = '<div class="ccv-fills">';
      for (var index = 0; index < blanks; index += 1) {
        var value = answer[index] || '';
        var ok = null;
        if (expected && expected[index]) {
          var choices = Array.isArray(expected[index]) ? expected[index] : [expected[index]];
          ok = choices.some(function (choice) { return String(choice).trim() === String(value).trim(); });
        }
        html += '<label class="ccv-fill"><span>第 ' + (index + 1) + ' 空</span><input type="text" data-ccv-fill="' + index + '" value="' + esc(value) + '"' + (ok === null ? '' : ok ? ' class="is-correct"' : ' class="is-wrong"') + ' aria-label="第 ' + (index + 1) + ' 空答案"></label>';
      }
      return html + '</div>';
    }
    var textValue = typeof selected === 'string' ? selected : '';
    return '<label class="ccv-textarea-label"><span>' + (question.type === 'code' ? '代码作答' : '文字作答') + '</span>' +
      '<textarea data-ccv-text rows="' + (question.type === 'code' ? 10 : 7) + '" spellcheck="false" aria-label="作答内容" placeholder="' + (question.type === 'code' ? '写出你的实现或伪代码…' : '写出你的分析或解答…') + '">' + esc(textValue) + '</textarea></label>' +
      (question.type === 'code' ? '<p class="ccv-field-note">编程题仅保存作答文本，本版本不提供可信自动判题，不伪造得分。</p>' : '');
  }
  function feedbackMarkup(question, attempt) {
    var evidence = (attempt && attempt.evidence) || {};
    var result = evidence.result || {};
    if (!result || !result.status) {
      return '<div class="ccv-attempt-saved" role="status" data-ccv-feedback>已保存作答（' + esc(attempt.grading_status || 'pending') + '）。</div>';
    }
    var pending = result.status === 'pending-review' || attempt.grading_status === 'pending';
    if (pending) {
      return '<div class="ccv-feedback is-pending" role="status" data-ccv-feedback><div class="ccv-feedback__head"><strong><span aria-hidden="true">◔</span> 作答已保存，待评阅</strong><span>文字题不自动判分</span></div>' +
        (result.feedback ? '<p>' + esc(result.feedback) + '</p>' : '') +
        (result.explanation ? '<div class="ccv-feedback__explain"><h4>解析</h4>' + rich(result.explanation) + '</div>' : '') + '</div>';
    }
    var ok = result.correct === true;
    var yourAnswer = attempt.answer;
    var answerText = '';
    if (question.type === 'single' || question.type === 'boolean') {
      var idx = question.type === 'boolean' ? (yourAnswer === true ? 0 : 1) : yourAnswer;
      answerText = answerLetter(question, idx);
    } else if (question.type === 'multiple') {
      answerText = (Array.isArray(yourAnswer) ? yourAnswer : []).map(function (index) { return answerLetter(question, index); }).join('、') || '未作答';
    } else {
      answerText = Array.isArray(yourAnswer) ? yourAnswer.join(' / ') : String(yourAnswer == null ? '' : yourAnswer);
    }
    var correctText = '';
    if (result.correctAnswer != null) {
      if (question.type === 'single') correctText = answerLetter(question, result.correctAnswer);
      else if (question.type === 'boolean') correctText = result.correctAnswer ? '正确' : '错误';
      else if (question.type === 'multiple') correctText = (Array.isArray(result.correctAnswer) ? result.correctAnswer : []).map(function (index) { return answerLetter(question, index); }).join('、');
      else if (question.type === 'fill') correctText = Array.isArray(result.correctAnswer) ? result.correctAnswer.map(function (choices) { return Array.isArray(choices) ? choices[0] : choices; }).join(' / ') : String(result.correctAnswer);
    }
    return '<div class="ccv-feedback ' + (ok ? 'is-good' : 'is-bad') + '" role="status" data-ccv-feedback>' +
      '<div class="ccv-feedback__head"><strong><span aria-hidden="true">' + (ok ? '✓' : '✕') + '</span> ' + (ok ? '回答正确' : '回答错误') + '</strong><span>已记入真实作答记录</span></div>' +
      '<dl class="ccv-feedback__answer"><div><dt>你的答案</dt><dd>' + esc(answerText) + '</dd></div>' +
      (correctText ? '<div><dt>正确答案</dt><dd>' + esc(correctText) + '</dd></div>' : '') + '</dl>' +
      (result.explanation ? '<div class="ccv-feedback__explain"><h4>解析</h4>' + rich(result.explanation) + '</div>' : '<p class="ccv-muted">该题暂无解析文本。</p>') +
      (result.feedback ? '<p>' + esc(result.feedback) + '</p>' : '') + '</div>';
  }
  function answerLetter(question, index) {
    var letters = ['A', 'B', 'C', 'D', 'E', 'F'];
    if (question.type === 'boolean') return index === 0 ? '正确' : '错误';
    var options = question.options || [];
    return (letters[index] || String(index)) + '. ' + clip(options[index] == null ? '' : options[index], 60);
  }
  function questionCardMarkup(question) {
    var list = practiceNavigationQuestions();
    var index = list.findIndex(function (item) { return item.id === question.id; });
    var attempt = S.attempt && S.attempt.question_id === question.id ? S.attempt : null;
    var submitted = !!attempt;
    var parts = Array.isArray(question.parts) ? question.parts : [];
    var answerArea = optionsMarkup(question, attempt);
    if (parts.length) {
      answerArea += '<div class="ccv-parts">' + parts.map(function (part) { return '<span class="ccv-chip">' + esc(part.label || part.id || '小问') + (part.points ? ' · ' + esc(part.points) + ' 分' : '') + '</span>'; }).join('') + '</div>';
    }
    return '<article class="ccv-qcard" data-ccv-qcard tabindex="-1" aria-label="第 ' + (index + 1) + ' 题">' +
      '<div class="ccv-qcard__head"><span class="ccv-qcard__num">第 ' + (index + 1) + ' / ' + list.length + ' 题</span>' +
      '<span class="ccv-badge">' + esc(questionTypeLabel(question)) + '</span>' +
      '<span class="ccv-badge ccv-badge--ghost">' + esc(difficultyLabel(question)) + '</span>' +
      '<span class="ccv-badge ccv-badge--ghost">' + esc(nodeTitleOf(question.nodeId)) + '</span>' +
      (submitted ? '<span class="ccv-qcard__submitted">已提交</span>' : '') + '</div>' +
      '<div class="ccv-qcard__prompt">' + richInline(question.prompt) + '</div>' +
      '<fieldset class="ccv-answer-fields" aria-label="作答区域"' + (S.submitting || submitted ? ' disabled' : '') + '>' + answerArea + '</fieldset>' +
      (S.submitError ? '<p class="ccv-submit-error" role="alert">' + esc(S.submitError) + ' 作答内容已保留。</p>' : '') +
      (submitted ? feedbackMarkup(question, attempt) : '<p class="ccv-qcard__hint">答案与解析会在提交后显示；提交由服务端确定性判定客观题并记录真实作答。</p>') +
      '<footer class="ccv-qcard__foot">' +
      '<button type="button" class="ccv-btn" data-ccv-prev-question' + (index <= 0 ? ' disabled' : '') + '>← 上一题</button>' +
      '<div class="ccv-qcard__foot-main">' +
      (submitted ? '<button type="button" class="ccv-btn" data-ccv-retry-answer>重新作答</button>' : '') +
      (submitted ? '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-next-question' + (index >= list.length - 1 ? ' disabled' : '') + '>下一题 →</button>' :
        '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-submit' + (S.submitting ? ' disabled' : '') + '>' + (S.submitting ? '提交中…' : S.submitError ? '重试提交' : '提交答案') + '</button>') +
      '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-back-list>返回题目列表</button></div></footer></article>';
  }
  function practiceAuxMarkup() {
    var sheet = practiceSheetContext();
    var counts = practiceSheetCounts(sheet);
    var question = currentQuestion();
    var nav = practiceNavigationQuestions();
    var currentIndex = question ? nav.findIndex(function (item) { return item.id === question.id; }) : -1;
    var cells = sheet.questions.map(function (item, index) {
      var attempt = attemptOf(item.id);
      var stateClass = attempt ? (attempt.status === 'correct' ? ' is-correct' : attempt.status === 'pending' ? ' is-pending' : ' is-wrong') : '';
      var label = '第 ' + (index + 1) + ' 题' + (attempt ? (attempt.status === 'correct' ? '，已答对' : attempt.status === 'pending' ? '，待评阅' : '，待巩固') : '，未作答');
      return '<button type="button" class="ccv-sheet__cell' + stateClass + (question && question.id === item.id ? ' is-current' : '') + '" data-ccv-open-question="' + esc(item.id) + '" aria-label="' + label + '"' + (question && question.id === item.id ? ' aria-current="true"' : '') + '>' + (index + 1) + '</button>';
    }).join('');
    var progress = sheet.isNode && sheet.node ? nodeStats(sheet.node.id) : chapterQuestionStats(sheet.chapterId);
    var progressTotal = progress.total != null ? progress.total : progress.questionCount;
    var progressMastered = progress.mastered || 0;
    var progressPercent = progressTotal ? Math.round(progressMastered / progressTotal * 100) : 0;
    var infoNodeId = question ? question.nodeId : (sheet.node ? sheet.node.id : (sheet.questions[0] ? sheet.questions[0].nodeId : ''));
    var infoNode = infoNodeId ? nodeById()[infoNodeId] : null;
    var range = practiceRangeLabel();
    return '<div class="ccv-aux-head"><span class="ccv-eyebrow">答题卡</span><button type="button" class="ccv-btn ccv-btn--ghost ccv-aux-close" data-ccv-aux-close aria-label="收起答题卡">收起</button></div>' +
      '<section class="ccv-sheet" aria-label="答题卡">' +
        '<div class="ccv-sheet__title"><div><strong>答题卡</strong><small>' + esc(sheet.title || range) + '</small></div><span>' + counts.attempted + ' / ' + counts.total + '</span></div>' +
        '<div class="ccv-sheet__meter" role="img" aria-label="已作答 ' + counts.attempted + ' / ' + counts.total + ' 题"><i style="width:' + counts.percent + '%"></i></div>' +
        '<div class="ccv-sheet__stats"><div><small>已作答</small><strong>' + counts.attempted + '</strong></div><div><small>答对</small><strong>' + counts.correct + '</strong></div><div><small>答错</small><strong>' + counts.wrong + '</strong></div><div><small>未答</small><strong>' + counts.unanswered + '</strong></div></div>' +
        (counts.pending ? '<p class="ccv-sheet__pending">其中 ' + counts.pending + ' 题待评阅，结果以服务端评阅为准。</p>' : '') +
        '<div class="ccv-sheet__grid">' + cells + '</div>' +
        '<p class="ccv-sheet__tip">点击题号可跳转；已答题目会自动保存，刷新后仍在原题。</p>' +
        '<div class="ccv-sheet__nav"><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-prev-question' + (!question || currentIndex <= 0 ? ' disabled' : '') + '>← 上一题</button><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-next-question' + (!question || currentIndex < 0 || currentIndex >= nav.length - 1 ? ' disabled' : '') + '>下一题 →</button></div>' +
        '<div class="ccv-sheet__progress"><div class="ccv-sheet__progress-head"><span>' + (sheet.isNode ? '本节进度' : '本章进度') + '</span><small>已掌握 ' + progressMastered + ' / ' + progressTotal + ' 题</small></div><div class="ccv-sheet__meter"><i style="width:' + progressPercent + '%"></i></div></div>' +
      '</section>' +
      '<details class="ccv-aux-more"><summary>学习辅助信息</summary><div class="ccv-aux-more__body">' +
        (infoNode ? '<button type="button" class="ccv-aux-node" data-ccv-node="' + esc(infoNode.id) + '"><strong>' + esc(infoNode.title) + '</strong><small>' + esc(chapterTitleOf(infoNode.id) || '课程知识点') + '</small></button>' +
          '<div class="ccv-aux-more__actions"><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-ai-hint>了解学习建议</button><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-open-sources>查看本知识点参考资料</button></div>' :
          '<p class="ccv-muted">选择题目后显示知识点与学习辅助信息。</p>') +
        '<p class="ccv-muted">当前练习范围：' + esc(range) + '。掌握度只在提交作答后更新。</p></div></details>';
  }
  function bindPractice() {
    if (!S.host) return;
    S.host.querySelectorAll('.ccv-answer-fields input,.ccv-answer-fields textarea').forEach(function (input) {
      input.oninput = function () {
        var question = currentQuestion();
        if (question && !S.attempt && !S.submitting) {
          var value = collectAnswer(question, true);
          if (value.ok) writeDraft(question, value.value);
        }
      };
    });
    var retryAnswer = S.host.querySelector('[data-ccv-retry-answer]');
    if (retryAnswer) retryAnswer.onclick = function () {
      var question = currentQuestion();
      if (!question || !S.attempt) return;
      clearDraft(draftKey(question));
      writeDraft(question, S.attempt.answer);
      S.attempt = null; S.submitError = '';
      renderPracticeMainOnly();
    };
    S.host.querySelectorAll('[data-ccv-filter-chapter]').forEach(function (button) {
      button.onclick = function () {
        var next = button.dataset.ccvFilterChapter || '';
        if (next === S.chapterFilter && !S.nodeFilter) { S.chapterFilter = ''; }
        else { S.chapterFilter = next; }
        S.nodeFilter = ''; S.currentQuestionId = ''; S.attempt = null;
        S.practiceChapterOpen = {}; S.practiceChapterPages = {};
        replaceUrl(courseUrl(S.courseId, '/practice' + (S.chapterFilter ? '/' + encodeURIComponent(S.chapterFilter) : '')));
        renderCourse();
      };
    });
    S.host.querySelectorAll('[data-ccv-filter-node]').forEach(function (button) {
      button.onclick = function () {
        var id = button.dataset.ccvFilterNode;
        var node = nodeById()[id];
        S.nodeFilter = id; S.chapterFilter = node ? (node.parent_id || '') : '';
        S.currentQuestionId = ''; S.attempt = null;
        S.practiceChapterOpen = {}; S.practiceChapterPages = {};
        replaceUrl(courseUrl(S.courseId, '/practice/' + encodeURIComponent(id)));
        renderCourse();
      };
    });
    S.host.querySelectorAll('[data-ccv-open-question]').forEach(function (button) {
      button.onclick = function () { selectQuestion(button.dataset.ccvOpenQuestion); };
    });
    S.host.querySelectorAll('[data-ccv-list-chapter]').forEach(function (button) {
      button.onclick = function () {
        var chapterId = button.dataset.ccvListChapter;
        S.practiceChapterOpen[chapterId] = !practiceChapterIsOpen(chapterId);
        renderPracticeMainOnly();
      };
    });
    S.host.querySelectorAll('[data-ccv-chapter-prev], [data-ccv-chapter-next]').forEach(function (button) {
      button.onclick = function () {
        var chapterId = button.dataset.ccvChapterPrev || button.dataset.ccvChapterNext;
        var delta = button.dataset.ccvChapterPrev ? -1 : 1;
        S.practiceChapterPages[chapterId] = Math.max(1, (parseInt(S.practiceChapterPages[chapterId], 10) || 1) + delta);
        renderPracticeMainOnly();
      };
    });
    var resume = S.host.querySelector('[data-ccv-resume-practice]');
    if (resume) resume.onclick = function () { var target = practiceResumeTarget(filteredQuestions()); if (target) selectQuestion(target.question.id); };
    S.host.querySelectorAll('[data-ccv-tree-toggle]').forEach(function (treeToggle) {
      treeToggle.onclick = function () { S.treeOpen = !S.treeOpen; renderCourse(); };
    });
    S.host.querySelectorAll('[data-ccv-aux-toggle]').forEach(function (auxToggle) {
      auxToggle.onclick = function () { S.auxOpen = !S.auxOpen; renderCourse(); };
    });
    var auxClose = S.host.querySelector('[data-ccv-aux-close]');
    if (auxClose) auxClose.onclick = function () { S.auxOpen = false; renderCourse(); };
    var submit = S.host.querySelector('[data-ccv-submit]');
    if (submit) submit.onclick = submitAnswer;
    S.host.querySelectorAll('[data-ccv-prev-question]').forEach(function (prev) { prev.onclick = function () { moveQuestion(-1); }; });
    S.host.querySelectorAll('[data-ccv-next-question]').forEach(function (next) { next.onclick = function () { moveQuestion(1); }; });
    var back = S.host.querySelector('[data-ccv-back-list]');
    if (back) back.onclick = function () {
      var current = currentQuestion();
      if (current) {
        var chapterId = questionChapterId(current);
        if (chapterId) {
          S.practiceChapterOpen[chapterId] = true;
          var scopeQuestions = S.nodeFilter ? filteredQuestions() : questionsOfChapter(chapterId);
          var position = scopeQuestions.findIndex(function (item) { return item.id === current.id; });
          if (position >= 0) S.practiceChapterPages[chapterId] = Math.floor(position / PRACTICE_PAGE_SIZE) + 1;
        }
      }
      S.currentQuestionId = ''; S.questionDetail = null; S.attempt = null; S.questionError = ''; S.submitError = '';
      replaceUrl(courseUrl(S.courseId, practicePath('')));
      renderCourse();
    };
    var retryQuestion = S.host.querySelector('[data-ccv-retry-question]');
    if (retryQuestion) retryQuestion.onclick = function () { S.questionError = ''; S.questionLoading = false; loadQuestionDetail(); };
    var retry = S.host.querySelector('[data-ccv-retry-questions]');
    if (retry) retry.onclick = function () { S.questions = null; S.questionsError = ''; renderCourse(); };
    var ai = S.host.querySelector('[data-ccv-ai-hint]');
    if (ai) ai.onclick = function () { toast('AI 提示会调用外部模型并可能产生费用，本次验收未启用；请先阅读知识点与解析，或打开知识星轨回看前置知识。'); };
    var sources = S.host.querySelector('[data-ccv-open-sources]');
    if (sources) sources.onclick = function () {
      var node = currentQuestion() ? currentQuestion().nodeId : S.nodeFilter;
      if (!node) { var sheetContext = practiceSheetContext(); node = sheetContext.node ? sheetContext.node.id : (sheetContext.questions[0] ? sheetContext.questions[0].nodeId : ''); }
      if (node) openNodeModal(node, sources, 'refs');
    };
    S.host.querySelectorAll('[data-ccv-node]').forEach(function (button) {
      button.onclick = function (event) { event.preventDefault(); openNodeModal(button.dataset.ccvNode, button); };
    });
  }
  function selectQuestion(id) {
    var question = (S.questions || []).filter(function (item) { return item.id === id; })[0];
    if (!question) return;
    var chapterId = questionChapterId(question);
    if (chapterId) {
      var scopeQuestions = S.chapterFilter ? filteredQuestions() : questionsOfChapter(chapterId);
      var position = scopeQuestions.findIndex(function (item) { return item.id === id; });
      S.practiceChapterPages[chapterId] = position >= 0 ? Math.floor(position / PRACTICE_PAGE_SIZE) + 1 : 1;
      S.practiceChapterOpen[chapterId] = true;
    }
    S.currentQuestionId = id;
    S.questionDetail = null;
    S.attempt = null; S.submitError = '';
    var node = nodeById()[question.nodeId];
    replaceUrl(courseUrl(S.courseId, practicePath(id)));
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: 'practice', chapterTitle: node ? nodeTitleOf(node.parent_id) : '', nodeTitle: node ? node.title : '', questionId: id });
    renderCourse();
    var card = S.host && S.host.querySelector('[data-ccv-qcard]');
    if (card) { try { card.focus({ preventScroll: true }); card.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (error) {} }
  }
  function moveQuestion(delta) {
    var list = practiceNavigationQuestions();
    var index = list.findIndex(function (question) { return question.id === S.currentQuestionId; });
    var next = list[index + delta];
    if (next) selectQuestion(next.id);
  }
  function collectAnswer(question, draftMode) {
    if (!S.host) return { ok: false, message: '页面已刷新，请重新打开题目。' };
    if (question.type === 'single' || question.type === 'boolean') {
      var checked = S.host.querySelector('input[name="ccv-answer"]:checked');
      if (!checked) return draftMode ? { ok: true, value: null } : { ok: false, message: '请先选择一个选项。' };
      return { ok: true, value: question.type === 'boolean' ? checked.value === 'true' : Number(checked.value) };
    }
    if (question.type === 'multiple') {
      var values = Array.prototype.slice.call(S.host.querySelectorAll('input[name="ccv-answer"]:checked')).map(function (input) { return Number(input.value); }).sort(function (a, b) { return a - b; });
      if (!values.length && !draftMode) return { ok: false, message: '请至少选择一个选项。' };
      return { ok: true, value: values };
    }
    if (question.type === 'fill') {
      var inputs = Array.prototype.slice.call(S.host.querySelectorAll('[data-ccv-fill]'));
      var answers = inputs.map(function (input) { return input.value.trim(); });
      if (!draftMode && answers.some(function (value) { return !value; })) return { ok: false, message: '请填写所有空格后再提交。' };
      return { ok: true, value: answers };
    }
    var area = S.host.querySelector('[data-ccv-text]');
    var text = area ? (draftMode ? area.value : area.value.trim()) : '';
    if (!text && !draftMode) return { ok: false, message: '请先填写作答内容。' };
    return { ok: true, value: text };
  }
  function revealPracticeFeedback() {
    if (!S.host) return;
    var target = S.host.querySelector('[data-ccv-qcard] [data-ccv-feedback]');
    if (!target) return;
    var rect = target.getBoundingClientRect();
    var bar = S.host.querySelector('.ccv-practice__bar');
    var headerHeight = root.innerWidth < 761 ? 68 : 76;
    var barHeight = bar ? bar.getBoundingClientRect().height : 58;
    var safeTop = Math.min(headerHeight + barHeight + 14, root.innerHeight * 0.45);
    var bottomLimit = root.innerHeight - 16;
    if (rect.top >= safeTop && rect.bottom <= bottomLimit) return;
    var delta = rect.top - safeTop;
    try { root.scrollBy({ top: delta, left: 0, behavior: 'auto' }); }
    catch (error) { root.scrollBy(0, delta); }
  }
  function submitAnswer() {
    var question = currentQuestion();
    if (!question || S.submitting) return;
    var collected = collectAnswer(question);
    if (!collected.ok) { toast(collected.message); return; }
    var draft = writeDraft(question, collected.value), key = draftKey(question), token = S.token;
    var current = function () { return token === S.token && S.mounted && S.currentQuestionId === question.id; };
    S.submitError = '';
    S.submitting = true;
    renderPracticeMainOnly();
    post('/api/learning/space/catalog/attempts', {
      questionId: question.id,
      questionVersion: question.version,
      scene: 'course',
      answer: collected.value,
      operationId: draft.operationId
    }, { signal: AbortSignal.timeout(20000) }).then(function (result) {
      if (!result.attempt || result.attempt.question_id !== question.id) throw Error('MISSING_ATTEMPT_RECEIPT');
      clearDraft(key);
      if (token !== S.token || !S.mounted) return;
      S.submitting = false;
      if (current()) S.attempt = result.attempt;
      return reloadProgress().then(function () {
        if (!current()) return;
        renderCourse();
        revealPracticeFeedback();
      });
    }).catch(function (error) {
      if (token !== S.token || !S.mounted) return;
      S.submitting = false;
      if (!current()) return;
      S.submitError = submitErrorMessage(error);
      renderPracticeMainOnly();
    });
  }
  function renderPracticeMainOnly() {
    if (!S.host) return;
    var main = S.host.querySelector('[data-ccv-practice-main]');
    if (main) main.innerHTML = practiceMainMarkup();
    var aux = S.host.querySelector('[data-ccv-aux]');
    if (aux) aux.innerHTML = practiceAuxMarkup();
    bindPractice();
  }
  function openPractice(nodeId, questionId) {
    if (root.XueyaBookPage) {
      var target = '/practice' + (nodeId ? '/' + encodeURIComponent(nodeId) : '') + (questionId ? '/' + encodeURIComponent(questionId) : '');
      root.open(bookUrl(S.courseId, target), '_blank', 'noopener');
      return;
    }
    closeNodeModal(true);
    var node = nodeById()[nodeId];
    S.tab = 'practice';
    S.nodeFilter = node && node.level !== 0 ? nodeId : '';
    S.chapterFilter = node ? (node.level === 0 ? nodeId : (node.parent_id || '')) : '';
    S.currentQuestionId = questionId || '';
    S.questionDetail = null;
    S.attempt = null;
    var suffix = '/practice' + (nodeId ? '/' + encodeURIComponent(nodeId) : '') + (questionId ? '/' + encodeURIComponent(questionId) : '');
    replaceUrl(courseUrl(S.courseId, suffix));
    renderCourse();
  }

  /* ------------------------------------------------------------ materials */
  function materialsTabMarkup() {
    var sources = '<div data-ccv-sources>' + (S.materialsLoading && !S.materials ? loadingState('正在读取课程来源…') : '') + '</div>';
    var programming = '<div data-ccv-programming>' + (S.programming === null ? loadingState('正在读取编程实践…') : '') + '</div>';
    return '<div class="ccv-materials"><section class="ccv-panel"><div class="ccv-panel__head"><h2>课程资料与来源</h2><span class="ccv-muted">按知识点资源关联读取</span></div>' +
      sources + '<p class="ccv-hint">课程正文位于各知识点详情（快速理解 / 深入学习）；这里列出本课程知识点关联的来源与许可状态。</p></section>' +
      '<section class="ccv-panel"><div class="ccv-panel__head"><h2>编程实践</h2><span class="ccv-muted">代码阅读与离线验证，不执行不可信代码</span></div>' + programming + '</section>' +
      '<section class="ccv-panel ccv-panel--note"><h2>资料边界</h2><p class="ccv-muted">平台课程资料只读，个人资料默认私有；课程与 408 场景分开统计。知识点收藏已接通 catalog owner 隔离接口（仅本人可见）；408 四门课程显示已核验索引 topic 考频（仅元数据）；官方考纲范围仍未接入，界面显示明确空态，不伪造。</p>' +
      '<div class="ccv-inline-actions"><a class="ccv-btn" href="#space/knowledge">打开个人资料库</a><a class="ccv-btn" href="#space/materials">旧资料学习页（兼容入口）</a></div></section></div>';
  }
  function loadMaterials() {
    if (!S.graph || S.materialsLoading) return;
    S.materialsLoading = true; S.materialsError = '';
    renderMaterialsOnly();
    var chapters = chapterList();
    var firstNodes = chapters.map(function (chapter) { var children = childNodes(chapter.id); return children[0] ? children[0].id : ''; }).filter(Boolean);
    Promise.all(firstNodes.map(function (nodeId) {
      return api('/api/learning/space/catalog/nodes/' + encodeURIComponent(nodeId)).then(function (value) { return value; }).catch(function () { return null; });
    })).then(function (details) {
      var sourceIds = {};
      details.forEach(function (detail) {
        if (!detail) return;
        (detail.resources || []).forEach(function (resource) { if (resource.source_id) sourceIds[resource.source_id] = true; });
      });
      var ids = Object.keys(sourceIds);
      return Promise.all(ids.map(function (id) {
        return api('/api/learning/space/catalog/sources/' + encodeURIComponent(id)).then(function (value) { return value.source; }).catch(function () { return null; });
      }));
    }).then(function (sources) {
      S.materialsLoading = false;
      S.materials = (sources || []).filter(Boolean);
      renderMaterialsOnly();
    }).catch(function (error) {
      S.materialsLoading = false; S.materialsError = error.message || '课程来源读取失败';
      renderMaterialsOnly();
    });
    loadProgrammingIfNeeded(true);
  }
  function loadProgrammingIfNeeded(force) {
    if (S.programming !== null && !force) return;
    if (S._programmingLoading) return;
    if (S.tab !== 'materials' && !force) return;
    S._programmingLoading = true;
    api('/api/learning/space/catalog/courses/' + encodeURIComponent(S.courseId) + '/programming')
      .then(function (value) { S.programming = value.programming || []; S.programmingError = ''; })
      .catch(function (error) { S.programming = []; S.programmingError = error.message || '编程实践读取失败'; })
      .then(function () { S._programmingLoading = false; renderMaterialsOnly(); });
  }
  function renderMaterialsOnly() {
    if (!S.host) return;
    var sources = S.host.querySelector('[data-ccv-sources]');
    if (sources) {
      if (S.materialsLoading && !S.materials) sources.innerHTML = loadingState('正在读取课程来源…');
      else if (S.materialsError) sources.innerHTML = errorState('课程来源读取失败', S.materialsError, 'data-ccv-retry-materials');
      else if (!S.materials || !S.materials.length) sources.innerHTML = emptyState('暂无课程来源记录', '该课程知识点暂未关联来源；正文仍可在知识点详情中阅读。');
      else sources.innerHTML = '<ul class="ccv-source-list">' + S.materials.map(function (source) {
        return '<li class="ccv-source-row"><div><strong>' + esc(source.title || source.id) + '</strong>' +
          '<span class="ccv-source-meta">' + esc(source.publisher || '来源方未知') + ' · ' + esc(LICENSE_LABELS[source.license_status] || source.license_status || '许可未知') + ' · ' + esc(source.scope || 'metadata') + '</span></div>' +
          (source.url ? '<a class="ccv-source-link" href="' + esc(source.url) + '" target="_blank" rel="noopener noreferrer">打开来源 ↗</a>' : '<span class="ccv-muted">无外部链接</span>') + '</li>';
      }).join('') + '</ul>';
    }
    var programming = S.host.querySelector('[data-ccv-programming]');
    if (programming) {
      if (S.programming === null) programming.innerHTML = loadingState('正在读取编程实践…');
      else if (S.programmingError) programming.innerHTML = emptyState('编程实践暂不可用', S.programmingError);
      else if (!S.programming.length) programming.innerHTML = emptyState('该课程暂无编程实践内容', '课程内容尚未提供编程练习；不会伪造题目。');
      else programming.innerHTML = S.programming.map(function (item) {
        var samples = JSON.stringify(item.samples || [], null, 2);
        return '<details class="ccv-program"><summary><strong>' + esc(item.title || item.id) + '</strong><small>' + esc(item.judgeStatus || 'reference_only_offline') + '</small></summary>' +
          '<p>' + esc(item.prompt || '') + '</p>' +
          '<pre class="ccv-code" tabindex="0" aria-label="样例">' + esc(samples) + '</pre>' +
          '<details><summary>参考实现（Python）</summary><pre class="ccv-code" tabindex="0" aria-label="参考实现">' + esc(((item.solutions || {}).python) || '') + '</pre></details>' +
          '<p class="ccv-field-note">' + esc(item.verificationNote || '仅提供参考实现与样例，不冒充自动判题。') + '</p></details>';
      }).join('');
    }
    var retry = S.host.querySelector('[data-ccv-retry-materials]');
    if (retry) retry.onclick = function () { S.materials = null; S.materialsError = ''; loadMaterials(); };
  }

  /* ---------------------------------------------------------- node modal */
  function modalTabMarkup(active) {
    var tabs = [['quick', '快速理解'], ['deep', '深入学习'], ['practice', '练习实战'], ['refs', '参考资料']];
    return '<nav class="ccv-modal__tabs" role="tablist" aria-label="知识点内容">' + tabs.map(function (item) {
      return '<button type="button" role="tab" aria-selected="' + (active === item[0]) + '" class="ccv-modal__tab' + (active === item[0] ? ' is-active' : '') + '" data-ccv-modal-tab="' + item[0] + '">' + item[1] + '</button>';
    }).join('') + '</nav>';
  }
  function relationChips(detail, direction) {
    var relations = (detail && detail.relations) || [];
    var nodes = nodeById();
    var current = detail && detail.node && detail.node.id;
    var ids = [];
    relations.forEach(function (relation) {
      var other = direction === 'pre' ? (relation.to_node === current ? relation.from_node : '') : (relation.from_node === current ? relation.to_node : '');
      if (other && nodes[other]) ids.push(other);
    });
    ids = ids.filter(function (id, index) { return ids.indexOf(id) === index; });
    if (!ids.length) return '<span class="ccv-muted">无已确认的' + (direction === 'pre' ? '前置' : '后续') + '关系</span>';
    return ids.map(function (id) { return '<button type="button" class="ccv-chip ccv-chip--link" data-ccv-node="' + esc(id) + '">' + esc(nodes[id].title) + '</button>'; }).join('');
  }
  function nodeDetailBody() {
    if (S.nodeDetailError) return errorState('知识点读取失败', S.nodeDetailError, 'data-ccv-modal-retry');
    if (!S.nodeDetail) return loadingState('正在读取知识点…');
    var detail = S.nodeDetail;
    var node = detail.node || {};
    if (S.nodeTab === 'deep') {
      return node.content_l2 ? '<div class="ccv-rich rich-content">' + rich(node.content_l2) + '</div>' : emptyState('暂无深入学习正文', '该知识点目前只有快速理解内容。');
    }
    if (S.nodeTab === 'practice') {
      var questions = (S.questions || []).filter(function (question) { return question.nodeId === node.id; });
      var stats = nodeStats(node.id);
      return '<div class="ccv-node-practice"><p class="ccv-node-practice__meta">真实练习记录：已作答 ' + stats.attempted + ' / ' + stats.questionCount + ' 题，已掌握 ' + stats.mastered + ' 题。' +
        '关联练习共 ' + questions.length + ' 道（提交后才显示答案与解析）。</p>' +
        (questions.length ? '<ol class="ccv-node-practice__list">' + questions.map(function (question) {
          var attempt = attemptOf(question.id);
          var state = attempt ? (attempt.status === 'correct' ? '已答对' : attempt.status === 'pending' ? '待评阅' : '待巩固') : '未作答';
          return '<li><button type="button" class="ccv-node-question" data-ccv-practice-question="' + esc(question.id) + '">' +
            '<span class="ccv-node-question__prompt">' + esc(clip(question.prompt, 90)) + '</span>' +
            '<small><span class="ccv-badge">' + esc(questionTypeLabel(question)) + '</span><span class="ccv-node-question__state">' + state + '</span></small></button></li>';
        }).join('') + '</ol>' : emptyState('该知识点暂无已发布配题', '题目通过发布门禁后才会显示。')) +
        '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-modal-practice data-ccv-modal-practice-first="' + esc(questions.length ? questions[0].id : '') + '">开始针对性练习 →</button></div>';
    }
    if (S.nodeTab === 'refs') {
      if (S.nodeSourcesLoading) return loadingState('正在读取参考资料…');
      if (!S.nodeSources || !S.nodeSources.length) return emptyState('该知识点暂无关联资料', '资源关联为空；不展示虚构参考资料。');
      return '<ul class="ccv-source-list">' + S.nodeSources.map(function (source) {
        return '<li class="ccv-source-row"><div><strong>' + esc(source.title || source.id) + '</strong><span class="ccv-source-meta">' +
          esc(source.publisher || '来源方未知') + ' · ' + esc(LICENSE_LABELS[source.license_status] || source.license_status || '许可未知') + ' · ' + esc(source.scope || 'metadata') + '</span></div>' +
          (source.url ? '<a class="ccv-source-link" href="' + esc(source.url) + '" target="_blank" rel="noopener noreferrer">打开来源 ↗</a>' : '<span class="ccv-muted">仅元数据</span>') + '</li>';
      }).join('') + '</ul>' + (S.nodeDetail && (S.nodeDetail.resources || []).length ? '<p class="ccv-field-note">资源关联 ' + S.nodeDetail.resources.length + ' 条，来源信息来自 catalog sources 接口。</p>' : '');
    }
    var goals = [];
    try { goals = JSON.parse(node.goals_json || '[]'); } catch (error) { goals = []; }
    var status = nodeStatus(node.id);
    var stats = nodeStats(node.id);
    var freq = examNodeFrequency(node);
    var freqHtml = '';
    if (freq) {
      freqHtml = '<div class="ccv-freq"><h4>索引考频（408）</h4>' + (freq.mapped
        ? '<p class="ccv-muted">在 ' + freq.verifiedEntries + ' 条已核验真题索引中出现 <strong>' + freq.count + '</strong> 次' +
          (freq.years.length ? '（' + esc(freq.years.join('、')) + '）' : '') +
          '。仅索引级元数据，不含题面，不等同官方大纲或官方考频。</p>'
        : '<p class="ccv-muted">该知识点未映射到 ' + freq.verifiedEntries + ' 条已核验真题索引：暂无考频（空态），不推断数字。</p>') + '</div>';
    }
    return '<div class="ccv-node-quick">' +
      '<div class="ccv-node-quick__meta">' + statusChip(status) + '<span class="ccv-badge">' + esc(node.level === 0 ? '章节' : '第 ' + (node.level + 1) + ' 层知识点') + '</span>' +
      '<span class="ccv-muted">已作答 ' + stats.attempted + ' / ' + stats.questionCount + ' 题 · 已掌握 ' + stats.mastered + ' 题</span></div>' +
      '<div class="ccv-rich rich-content">' + (node.content_l1 ? rich(node.content_l1) : '<p>' + esc(node.summary || '该知识点暂无快速理解正文。') + '</p>') + '</div>' +
      (goals.length ? '<div class="ccv-goals"><h4>学习目标</h4><ul>' + goals.map(function (goal) { return '<li>' + esc(goal) + '</li>'; }).join('') + '</ul></div>' : '') +
      '<div class="ccv-relations"><div><h4>前置知识</h4>' + relationChips(detail, 'pre') + '</div><div><h4>后续知识</h4>' + relationChips(detail, 'post') + '</div></div>' +
      freqHtml +
      '</div>';
  }
  function renderNodeModal() {
    if (!S.nodeModal) return;
    var modal = document.querySelector('[data-ccv-modal]');
    if (!modal) return;
    var node = (S.nodeDetail && S.nodeDetail.node) || { title: S.nodeModal.title || '知识点' };
    var stats = nodeStats(node.id || S.nodeModal.nodeId);
    var status = node.id ? nodeStatus(node.id) : 'none';
    modal.querySelector('[data-ccv-modal-title]').textContent = node.title || '知识点详情';
    var crumb = modal.querySelector('[data-ccv-modal-crumb]');
    if (crumb) crumb.innerHTML = esc(S.course ? S.course.name : '课程') + ' <span aria-hidden="true">/</span> ' + esc(chapterTitleOf(node.id || '') || '章节') + ' <span aria-hidden="true">/</span> 知识点';
    var favoriteOn = !!(S.nodeDetail && S.nodeDetail.node && S.nodeDetail.node.id === node.id && S.nodeDetail.favorited);
    var starAvailable = S.favoritesAvailable && (!S.nodeDetail || S.nodeDetail.favoriteAvailable !== false);
    var favoriteChip = starAvailable
      ? '<span class="ccv-badge ccv-badge--ghost">' + (favoriteOn ? '已收藏' : '未收藏') + '</span>'
      : '<span class="ccv-badge ccv-badge--ghost" title="收藏功能需数据库迁移（catalog schema v5）">收藏需迁移</span>';
    var meta = modal.querySelector('[data-ccv-modal-meta]');
    if (meta) meta.innerHTML = statusChip(status) + '<span class="ccv-badge">' + esc(LEVEL_LABEL(node)) + '</span><span class="ccv-muted">' + stats.attempted + ' / ' + stats.questionCount + ' 题已作答</span>' + favoriteChip;
    var star = modal.querySelector('[data-ccv-modal-star]');
    if (star) {
      star.disabled = !starAvailable;
      star.setAttribute('aria-pressed', String(favoriteOn));
      star.classList.toggle('is-on', favoriteOn);
      star.textContent = favoriteOn ? '★' : '☆';
      star.setAttribute('aria-label', starAvailable ? (favoriteOn ? '取消收藏该知识点' : '收藏该知识点') : '收藏功能需数据库迁移');
      star.title = starAvailable ? (favoriteOn ? '取消收藏（保存到本人账号）' : '收藏该知识点（保存到本人账号）') : '收藏功能需数据库迁移（catalog schema v5）';
    }
    var tabs = modal.querySelector('[data-ccv-modal-tablist]');
    if (tabs) tabs.innerHTML = modalTabMarkup(S.nodeTab);
    var body = modal.querySelector('[data-ccv-modal-body]');
    if (body) { body.innerHTML = nodeDetailBody(); body.scrollTop = 0; }
    var footer = modal.querySelector('[data-ccv-modal-foot]');
    if (footer) footer.innerHTML = '<div class="ccv-modal__relations"><span class="ccv-muted">前置知识：</span>' + relationChips(S.nodeDetail, 'pre') + '</div>' +
      '<div class="ccv-modal__foot-actions"><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-modal-close>关闭</button>' +
      '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-open-reader>进入阅读页 →</button>' +
      '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-modal-practice data-ccv-modal-practice-first="">开始针对性练习 →</button></div>';
    bindModal();
  }
  function LEVEL_LABEL(node) { return node && node.level === 0 ? '章节' : '知识点'; }
  function openNodeModal(nodeId, origin, initialTab) {
    var node = nodeById()[nodeId];
    if (!node) { toast('该知识点不在当前课程图谱中。'); return; }
    closeNodeModal(true);
    S.nodeModal = { nodeId: nodeId, origin: origin && origin.focus ? origin : null, title: node.title };
    S.nodeDetail = null; S.nodeDetailError = ''; S.nodeTab = initialTab || 'quick'; S.nodeSources = null; S.nodeSourcesLoading = false;
    var overlay = document.createElement('div');
    overlay.className = 'ccv-modal-overlay';
    overlay.setAttribute('data-ccv-modal-overlay', '');
    overlay.innerHTML = '<div class="ccv-modal" role="dialog" aria-modal="true" aria-labelledby="ccv-modal-title" data-ccv-modal>' +
      '<header class="ccv-modal__head"><div class="ccv-modal__head-main"><p class="ccv-breadcrumb" data-ccv-modal-crumb></p>' +
      '<h2 class="ccv-modal__title" id="ccv-modal-title" data-ccv-modal-title>' + esc(node.title) + '</h2>' +
      '<div class="ccv-modal__meta" data-ccv-modal-meta></div></div>' +
      '<div class="ccv-modal__head-actions"><button type="button" class="ccv-iconbtn" data-ccv-modal-star aria-pressed="false" aria-label="收藏该知识点" title="收藏该知识点">☆</button>' +
      '<button type="button" class="ccv-iconbtn" data-ccv-modal-close aria-label="关闭知识点详情" title="关闭（Esc）">×</button></div></header>' +
      '<div data-ccv-modal-tablist></div>' +
      '<div class="ccv-modal__body" data-ccv-modal-body>' + loadingState('正在读取知识点…') + '</div>' +
      '<footer class="ccv-modal__foot" data-ccv-modal-foot></footer></div>';
    document.body.appendChild(overlay);
    document.body.classList.add('ccv-modal-open');
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) closeNodeModal(); });
    S.modalKeydown = function (event) {
      if (!S.nodeModal) return;
      if (event.key === 'Escape') { event.preventDefault(); closeNodeModal(); return; }
      if (event.key !== 'Tab') return;
      var modal = overlay.querySelector('[data-ccv-modal]');
      var focusable = Array.prototype.slice.call(modal.querySelectorAll('button:not([disabled]),a[href],input,textarea,select,[tabindex]:not([tabindex="-1"])')).filter(function (element) { return element.offsetParent !== null; });
      if (!focusable.length) return;
      var first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', S.modalKeydown);
    renderNodeModal();
    var closeButton = overlay.querySelector('[data-ccv-modal-close]');
    if (closeButton) closeButton.focus({ preventScroll: true });
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: S.tab, chapterTitle: chapterTitleOf(nodeId), nodeTitle: node.title, node: nodeId });
    ensureQuestions();
    var token = S.token;
    api('/api/learning/space/catalog/nodes/' + encodeURIComponent(nodeId)).then(function (value) {
      if (token !== S.token || !S.nodeModal || S.nodeModal.nodeId !== nodeId) return;
      S.nodeDetail = value;
      renderNodeModal();
      loadNodeSources();
    }).catch(function (error) {
      if (token !== S.token || !S.nodeModal) return;
      S.nodeDetailError = error.message || '知识点读取失败';
      renderNodeModal();
    });
  }
  function loadNodeSources() {
    var detail = S.nodeDetail;
    if (!detail) return;
    var ids = [];
    (detail.resources || []).forEach(function (resource) { if (resource.source_id) ids.push(resource.source_id); });
    ids = ids.filter(function (id, index) { return ids.indexOf(id) === index; });
    if (!ids.length) { S.nodeSources = []; S.nodeSourcesLoading = false; if (S.nodeTab === 'refs') renderNodeModal(); return; }
    S.nodeSourcesLoading = true;
    Promise.all(ids.map(function (id) {
      return api('/api/learning/space/catalog/sources/' + encodeURIComponent(id)).then(function (value) { return value.source; }).catch(function () { return null; });
    })).then(function (sources) {
      S.nodeSources = (sources || []).filter(Boolean);
      S.nodeSourcesLoading = false;
      if (S.nodeTab === 'refs') renderNodeModal();
    });
  }
  function bindModal() {
    var overlay = document.querySelector('[data-ccv-modal-overlay]');
    if (!overlay) return;
    overlay.querySelectorAll('[data-ccv-modal-close]').forEach(function (button) { button.onclick = function () { closeNodeModal(); }; });
    var starButton = overlay.querySelector('[data-ccv-modal-star]');
    if (starButton) starButton.onclick = function () { toggleNodeFavorite(); };
    overlay.querySelectorAll('[data-ccv-modal-tab]').forEach(function (button) {
      button.onclick = function () {
        S.nodeTab = button.dataset.ccvModalTab;
        renderNodeModal();
        if (S.nodeTab === 'refs' && S.nodeSources === null && !S.nodeSourcesLoading) loadNodeSources();
      };
    });
    overlay.querySelectorAll('[data-ccv-modal-practice]').forEach(function (button) {
      button.onclick = function () {
        var nodeId = S.nodeModal ? S.nodeModal.nodeId : '';
        var first = button.dataset.ccvModalPracticeFirst || '';
        if (!first) {
          var questions = (S.questions || []).filter(function (question) { return question.nodeId === nodeId; });
          first = questions.length ? questions[0].id : '';
        }
        ensureQuestions().then(function () {
          var target = '';
          if (first && (S.questions || []).some(function (question) { return question.id === first; })) target = first;
          else {
            var list = (S.questions || []).filter(function (question) { return question.nodeId === nodeId; });
            target = list.length ? list[0].id : '';
          }
          openPractice(nodeId, target);
        });
      };
    });
    overlay.querySelectorAll('[data-ccv-open-reader]').forEach(function (button) {
      button.onclick = function () { if (S.nodeModal) openReader(S.nodeModal.nodeId); };
    });
    overlay.querySelectorAll('[data-ccv-practice-question]').forEach(function (button) {
      button.onclick = function () { openPractice(S.nodeModal ? S.nodeModal.nodeId : '', button.dataset.ccvPracticeQuestion); };
    });
    overlay.querySelectorAll('[data-ccv-node]').forEach(function (button) {
      button.onclick = function (event) { event.preventDefault(); event.stopPropagation(); openNodeModal(button.dataset.ccvNode, button); };
    });
    var retry = overlay.querySelector('[data-ccv-modal-retry]');
    if (retry) retry.onclick = function () { var modal = S.nodeModal; closeNodeModal(true); if (modal) openNodeModal(modal.nodeId, modal.origin, modal.initialTab); };
  }
  function toggleNodeFavorite() {
    var nodeId = S.nodeModal ? S.nodeModal.nodeId : '';
    if (!nodeId || S.favoriting) return;
    if (!S.favoritesAvailable) { toast('收藏功能需先迁移数据库（catalog schema v5）。'); return; }
    var favoriteOn = !!(S.nodeDetail && S.nodeDetail.node && S.nodeDetail.node.id === nodeId && S.nodeDetail.favorited);
    var want = !favoriteOn;
    S.favoriting = true;
    post('/api/learning/space/catalog/favorites', { nodeId: nodeId, favorite: want }).then(function (value) {
      S.favoriting = false;
      if (S.nodeDetail && S.nodeDetail.node && S.nodeDetail.node.id === nodeId) S.nodeDetail.favorited = !!value.favorited;
      var set = favoriteSet();
      if (value.favorited) set[nodeId] = true; else delete set[nodeId];
      S.favorites = Object.keys(set);
      if (S.nodeModal && S.nodeModal.nodeId === nodeId) renderNodeModal();
      if (S.starMap && typeof S.starMap.refreshFavorites === 'function') S.starMap.refreshFavorites(S.favorites);
      toast(value.favorited ? '已收藏该知识点（仅本人可见）' : '已取消收藏');
    }).catch(function (error) {
      S.favoriting = false;
      toast('收藏未保存：' + (error.message || '未知错误'));
    });
  }
  function closeNodeModal(immediate) {
    var overlay = document.querySelector('[data-ccv-modal-overlay]');
    var state = S.nodeModal;
    S.nodeModal = null;
    if (S.modalKeydown) { document.removeEventListener('keydown', S.modalKeydown); S.modalKeydown = null; }
    document.body.classList.remove('ccv-modal-open');
    if (overlay) overlay.remove();
    if (!immediate && state && state.origin && state.origin.isConnected) { try { state.origin.focus({ preventScroll: true }); } catch (error) {} }
  }

  /* -------------------------------------------------------------- exports */
  // A separate book tab can update the last visited node while this shelf stays
  // open. Refresh only the visible shelf so its continue link follows that book.
  root.addEventListener('storage', function (event) {
    if (!S.mounted || !S.host || !S.route || !S.route.shelf || event.key !== lastKey()) return;
    S.last = recallLast();
    renderShelf();
  });
  root.addEventListener('xueya:reader-settings', function () {
    S.readerPrefs = readReaderPrefs();
    applyReaderPrefs();
  });
  root.XueyaCourseCenter = { mount: mount, unmount: unmount };
})(typeof globalThis !== 'undefined' ? globalThis : this);
