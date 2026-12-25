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
  var sanitizeTrustedHtml = function (html) {
    if (typeof document === 'undefined' || !document.createElement) return esc(html);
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
  };
  var trustedHtml = function (value) { var text = String(value == null ? '' : value); return text.indexOf(TRUSTED_HTML) === 0 ? sanitizeTrustedHtml(text.slice(TRUSTED_HTML.length)) : null; };
  var rich = function (value) { var trusted = trustedHtml(value); if (trusted !== null) return trusted; return root.XueyaRich && root.XueyaRich.render ? root.XueyaRich.render(value == null ? '' : value) : esc(value).replace(/\r?\n/g, '<br>'); };
  var richInline = function (value) { var trusted = trustedHtml(value); if (trusted !== null) return trusted; return root.XueyaRich && root.XueyaRich.inline ? root.XueyaRich.inline(value == null ? '' : value) : esc(value); };
  var clip = function (text, limit) { var chars = Array.from(String(text == null ? '' : text)); return chars.length > limit ? chars.slice(0, limit - 1).join('') + '…' : chars.join(''); };
  var uid = function () { return 'ccv-' + (root.crypto && root.crypto.randomUUID ? root.crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2)); };
  var percent = function (part, total) { total = Number(total) || 0; return total > 0 ? Math.max(0, Math.min(100, Math.round((Number(part) || 0) * 100 / total))) : 0; };

  var TYPE_LABELS = { single: '单选题', multiple: '多选题', boolean: '判断题', fill: '填空题', short: '简答题', comprehensive: '综合题', code: '编程题' };
  var DIFFICULTY_LABELS = {
    easy: '基础', '简单': '基础', '基础': '基础', '易': '基础',
    medium: '中等', '中等': '中等', '中': '中等', '提高': '中等',
    hard: '困难', '困难': '困难', '较难': '困难', '难': '困难', '进阶': '困难', '综合': '困难', '挑战': '困难'
  };
  var LICENSE_LABELS = { original: '原创', authorized: '已授权', public_domain: '公有领域', cc_by: 'CC BY', cc_by_sa: 'CC BY-SA', index_only: '仅索引/元数据', reference_only: '参考来源', unknown: '许可未知' };
  var SUMMARY_STATUS = { mastered: '已掌握', weak: '待巩固', learning: '学习中', unstarted: '未学习', none: '暂无配题' };

  var S = {
    host: null, mounted: false, token: 0, route: null, lastTimer: 0,
    shelf: null, shelfMeta: null, shelfError: '', shelfLoading: false, shelfSearch: '', shelfFilter: '',
    courseId: '', tab: '', legacyProgress: false, overviewView: 'list',
    course: null, graph: null, progress: null, masteryAll: null, masteryCourse: null, courseError: '', courseLoading: false,
    questions: null, questionsError: '', questionsLoading: false,
    chapterFilter: '', nodeFilter: '', typeFilter: '', choiceView: '', currentQuestionId: '', questionDetail: null, questionLoading: false, questionError: '', attempt: null, submitting: false, submitError: '',
    practiceChapterOpen: {}, practiceChapterPages: {},
    treeOpen: true, auxOpen: false,
    materials: null, materialsLoading: false, materialsError: '',
    nodeModal: null, nodeDetail: null, nodeDetailError: '', nodeTab: 'quick', nodeSources: null, nodeSourcesLoading: false,
    readerNodeId: '', readerDetail: null, readerLoading: false, readerError: '', readerPrefs: null,
    readerMode: 'spread', readerPaper: 'auto', readerDrawer: '', readerTurnDir: '', readerTurnPending: '', readerTurnTimer: 0,
    readerCache: {}, readerPrefetching: {}, readerFlipSession: null,
    readerSources: null, readerSourcesLoading: false, readerSourcesNodeId: '', readerKeydown: null,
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
      extra2: parts[5] ? decodeURIComponent(parts[5]) : '',
      practiceType: parts[6] === 'type' && parts[7] ? decodeURIComponent(parts[7]) : ''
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
    return '/practice' + (scope ? '/' + encodeURIComponent(scope) : '') + (questionId ? '/' + encodeURIComponent(questionId) : '') +
      (questionId && S.typeFilter ? '/type/' + encodeURIComponent(S.typeFilter) : '');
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
    try {
      var value = JSON.parse(localStorage.getItem(lastKey()) || 'null');
      return value && typeof value.course === 'string' && value.course ? value : null;
    } catch (error) { return null; }
  }
  function normalizeVisit(prev, patch) {
    var input = patch && typeof patch === 'object' ? patch : {};
    var prevObj = prev && typeof prev.course === 'string' && prev.course ? prev : null;
    var course = typeof input.course === 'string' && input.course ? input.course : (prevObj ? prevObj.course : '');
    if (!course) return null;
    var sameCourse = Boolean(prevObj && prevObj.course === course);
    var tab = ['overview', 'read', 'practice', 'graph'].indexOf(input.tab) >= 0
      ? input.tab
      : (sameCourse && ['overview', 'read', 'practice', 'graph'].indexOf(prevObj.tab) >= 0 ? prevObj.tab : 'overview');
    var sameContext = sameCourse && prevObj.tab === tab;
    var next = {
      course: course,
      courseName: input.courseName || (sameCourse ? prevObj.courseName : '') || '',
      tab: tab,
      updatedAt: Date.now()
    };
    if (tab !== 'overview') {
      var hasNode = Object.prototype.hasOwnProperty.call(input, 'node');
      var hasChapter = Object.prototype.hasOwnProperty.call(input, 'chapterTitle');
      var hasNodeTitle = Object.prototype.hasOwnProperty.call(input, 'nodeTitle');
      var node = hasNode ? input.node : (sameContext ? prevObj.node : '');
      var chapterTitle = hasChapter ? input.chapterTitle : (sameContext ? prevObj.chapterTitle : '');
      var nodeTitle = hasNodeTitle ? input.nodeTitle : (sameContext ? prevObj.nodeTitle : '');
      if (node) next.node = String(node);
      if (chapterTitle) next.chapterTitle = String(chapterTitle);
      if (nodeTitle) next.nodeTitle = String(nodeTitle);
      if (tab === 'practice') {
        var hasQ = Object.prototype.hasOwnProperty.call(input, 'questionId');
        var qid = hasQ ? input.questionId : (sameContext ? prevObj.questionId : '');
        if (qid) next.questionId = String(qid);
      }
    }
    return next;
  }
  function rememberVisit(patch) {
    try {
      var next = normalizeVisit(recallLast() || S.last, patch);
      if (!next) return;
      S.last = next;
      localStorage.setItem(lastKey(), JSON.stringify(next));
    } catch (error) { /* navigation memory is optional */ }
  }
  function lastVisitSuffix(last) {
    if (!last) return '';
    var tab = ['overview', 'read', 'practice', 'graph'].indexOf(last.tab) >= 0 ? last.tab : 'overview';
    if (tab === 'read') return last.node ? '/read/' + encodeURIComponent(last.node) : '/read';
    if (tab === 'practice') {
      if (last.node && last.questionId) return '/practice/' + encodeURIComponent(last.node) + '/' + encodeURIComponent(last.questionId);
      if (last.questionId) return '/practice/' + encodeURIComponent(last.questionId);
      if (last.node) return '/practice/' + encodeURIComponent(last.node);
      return '/practice';
    }
    if (tab === 'graph') return last.node ? '/graph/' + encodeURIComponent(last.node) : '/graph';
    return '';
  }
  function visitPatchForCurrentCourse() {
    var patch = { course: S.courseId, courseName: S.course ? S.course.name : '', tab: S.tab };
    var nodes = nodeById();
    if (S.tab === 'read' && S.readerNodeId) {
      var rNode = nodes[S.readerNodeId];
      patch.node = S.readerNodeId;
      if (rNode) {
        patch.chapterTitle = rNode.level === 0 ? rNode.title : chapterTitleOf(S.readerNodeId);
        patch.nodeTitle = rNode.title;
      }
    } else if (S.tab === 'graph' && S.focusNodeRequest) {
      var gNode = nodes[S.focusNodeRequest];
      patch.node = S.focusNodeRequest;
      if (gNode) {
        patch.chapterTitle = gNode.level === 0 ? gNode.title : chapterTitleOf(S.focusNodeRequest);
        patch.nodeTitle = gNode.title;
      }
    } else if (S.tab === 'practice' && S.currentQuestionId) {
      patch.questionId = S.currentQuestionId;
      var q = currentQuestion && currentQuestion();
      var qNode = q && q.nodeId ? nodes[q.nodeId] : null;
      if (qNode) {
        patch.node = qNode.id;
        patch.chapterTitle = qNode.level === 0 ? qNode.title : chapterTitleOf(qNode.id);
        patch.nodeTitle = qNode.title;
      }
    }
    return patch;
  }

  /* ------------------------------------------------------- star map assets */
  function ensureStarMapAssets() {
    if (root.XueyaCourseStarMapV2) return Promise.resolve();
    if (ASSETS.promise) return ASSETS.promise;
    ASSETS.promise = new Promise(function (resolve, reject) {
      if (!document.querySelector('link[data-ccv-star-map-css]')) {
        var link = document.createElement('link');
        link.rel = 'stylesheet'; link.href = 'css/course-star-map-v2.css?v=20261223-1'; link.setAttribute('data-ccv-star-map-css', '');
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
    var raw = masteryNodes()[id];
    var backendStatus = raw && typeof raw.status === 'string' ? raw.status : '';
    if (backendStatus === 'mastered' || backendStatus === 'weak' || backendStatus === 'learning') return backendStatus;
    if (backendStatus === 'pending') return 'learning';
    if (backendStatus === 'unlearned') return 'unstarted';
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
    S.courseError = ''; S.courseLoading = false; S.overviewView = 'list';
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
    S.readerMode = readReaderMode(); S.readerPaper = readReaderPaper(); S.readerDrawer = ''; S.readerTurnDir = ''; S.readerTurnPending = '';
    cancelSpreadFlip();
    S.readerCache = {}; S.readerPrefetching = {};
    if (S.readerTurnTimer) { clearTimeout(S.readerTurnTimer); S.readerTurnTimer = 0; }
    if (shelfSearchTimer) { clearTimeout(shelfSearchTimer); shelfSearchTimer = 0; }
    shelfRenderedIds = '';
    S.readerSources = null; S.readerSourcesLoading = false; S.readerSourcesNodeId = '';
    detachReaderKeydown();
    S._nodeById = null; S._nodeOrder = null; S._masteryNodes = null;
  }
  var treeLayout = root.matchMedia('(min-width:1080px)');
  var auxLayout = root.matchMedia('(min-width:1360px)');
  function syncPracticeLayout(event) {
    if (event.target === treeLayout) S.treeOpen = event.matches;
    else if (!event.matches) S.auxOpen = false;
    if (S.mounted && S.tab === 'practice') renderCourse();
  }
  function mount(host, parts) {
    if (!host) return;
    S.host = host; S.mounted = true; S.token += 1;
    closeNodeModal(true);
    destroyStarMap();
    resetForMount();
    S.last = recallLast();
    S.treeOpen = treeLayout.matches;
    S.auxOpen = false;
    lastChoicePanel = '';
    progressRuns.clear();
    treeLayout.addEventListener('change', syncPracticeLayout);
    auxLayout.addEventListener('change', syncPracticeLayout);
    renderRoute();
  }
  function unmount() {
    clearPracticeEffects();
    treeLayout.removeEventListener('change', syncPracticeLayout);
    auxLayout.removeEventListener('change', syncPracticeLayout);
    S.mounted = false; S.token += 1;
    clearBookHeaderControls();
    detachReaderKeydown();
    cancelSpreadFlip();
    if (S.readerTurnTimer) { clearTimeout(S.readerTurnTimer); S.readerTurnTimer = 0; }
    if (shelfSearchTimer) { clearTimeout(shelfSearchTimer); shelfSearchTimer = 0; }
    shelfRenderedIds = '';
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
    // Reset cached favorite/detail if switching course
    if (courseChanged) {
      S.readerCache = {}; S.readerPrefetching = {};
      cancelSpreadFlip();
      S.course = null; S.graph = null; S.progress = null; S.masteryAll = null; S.masteryCourse = null;
      S.questions = null; S.questionsError = ''; S.questionsLoading = false;
      S.chapterFilter = ''; S.nodeFilter = ''; S.currentQuestionId = ''; S.attempt = null;
      S.materials = null; S.programming = null; S.programmingError = '';
      S.favorites = []; S.favoritesAvailable = true; S.favoriting = false; S.examFrequency = null;
      S.practiceChapterOpen = {}; S.practiceChapterPages = {}; S.overviewView = 'list';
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
    S.typeFilter = '';
    S.choiceView = route.tab === 'practice' && ['types', 'sections'].includes(route.extra2) ? route.extra2 : '';
    S.pendingPractice = route.tab === 'practice' && (route.extra1 || route.extra2)
      ? { first: route.extra1 || '', second: route.extra2 || '', type: route.practiceType } : null;
    if (!S.course) loadCourse();
    else if (S.pendingPractice && S.questions && S.graph) applyPending();
    else renderCourse();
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
    if (pending.type && S.chapterFilter && !S.nodeFilter &&
        questionsOfChapter(S.chapterFilter).some(function (item) { return item.type === pending.type; })) {
      S.typeFilter = pending.type;
    }
    if (S.nodeFilter || S.typeFilter) {
      var scoped = filteredQuestions();
      if (!scoped.some(function (item) { return item.id === questionId; })) questionId = scoped.length ? scoped[0].id : '';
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
  // Keep each subject's palette and illustration together across the shelf and book pages.
  function bookDesign(course) {
    var id = courseKey(course);
    if (id.includes('data-structures')) return {
      tint: '#6544b2', ink: '#e3d1ff',
      art: '<path d="M110 24 66 64 40 104M66 64l26 40M110 24l44 40-26 40M154 64l26 40"/>' +
        '<g fill="currentColor"><circle cx="110" cy="24" r="11"/><circle cx="66" cy="64" r="8"/><circle cx="154" cy="64" r="8"/></g>' +
        '<g fill="var(--ccv-book-tint)"><circle cx="40" cy="104" r="6"/><circle cx="92" cy="104" r="6"/><circle cx="128" cy="104" r="6"/><circle cx="180" cy="104" r="6"/></g>'
    };
    if (id.includes('organization')) return {
      tint: '#1565a4', ink: '#a8edff',
      art: '<rect x="70" y="25" width="80" height="80" rx="10" fill="currentColor" fill-opacity=".12"/>' +
        '<path d="M87 25V12m15 13V12m16 13V12m15 13V12M87 105v13m15-13v13m16-13v13m15-13v13M70 42H55m15 15H44m26 16H44m26 15H55M150 42h15m-15 15h26m-26 16h26m-26 15h15"/>' +
        '<rect x="89" y="44" width="42" height="42" rx="5" fill="currentColor" fill-opacity=".32"/><path d="M98 67V53h13M122 63v14h-13"/>'
    };
    if (id.includes('operating')) return {
      tint: '#087860', ink: '#adffda',
      art: '<path opacity=".55" d="M41 78H30V15h116v10M54 93H42V30h119v10"/>' +
        '<rect x="56" y="45" width="128" height="68" rx="7" fill="currentColor" fill-opacity=".1"/>' +
        '<path d="M56 63h128M71 54h1m7 0h1m7 0h1M75 76l10 10-10 10m19 0h20M146 77h22v19h-22z"/>'
    };
    if (id.includes('network')) return {
      tint: '#394fbb', ink: '#c1deff',
      art: '<circle cx="110" cy="65" r="49" fill="currentColor" fill-opacity=".1"/>' +
        '<g opacity=".7"><ellipse cx="110" cy="65" rx="23" ry="49"/><path d="M61 65h98M69 39q41 18 82 0M69 91q41-18 82 0"/></g>' +
        '<ellipse cx="110" cy="65" rx="82" ry="21" transform="rotate(-24 110 65)"/>' +
        '<g fill="currentColor"><circle cx="42" cy="103" r="5"/><circle cx="173" cy="25" r="6"/><circle cx="106" cy="44" r="4"/></g>'
    };
    if (id.includes('database')) return {
      tint: '#ab5826', ink: '#ffe2a6',
      art: '<path d="M56 31v66a54 17 0 0 0 108 0V31" fill="currentColor" fill-opacity=".12"/>' +
        '<ellipse cx="110" cy="31" rx="54" ry="17" fill="currentColor" fill-opacity=".27"/>' +
        '<path d="M56 53a54 17 0 0 0 108 0M56 75a54 17 0 0 0 108 0M72 51l9 3m-9 19 9 3m-9 19 9 3"/>'
    };
    if (id.includes('machine-learning')) return {
      tint: '#117387', ink: '#a1f9ff',
      art: '<path d="M37 14v97h151M51 96C91 88 94 35 131 35c19 0 29 12 52-5"/>' +
        '<path d="M37 45h147M37 78h147M89 14v97M139 14v97" stroke-dasharray="2 8" opacity=".35"/>' +
        '<g fill="currentColor" stroke="none"><circle cx="59" cy="78" r="5"/><circle cx="82" cy="93" r="5"/><circle cx="99" cy="70" r="5"/><circle cx="114" cy="49" r="5"/><circle cx="132" cy="23" r="5"/><circle cx="155" cy="53" r="5"/><circle cx="176" cy="25" r="5"/></g>'
    };
    if (id.includes('deep-learning') || id.includes('deeplearning')) return {
      tint: '#933a88', ink: '#ffd0f1',
      art: '<path d="M44 40 110 17 176 40 110 65 44 40 110 113 176 40M44 90 110 17 176 90 110 65 44 90 110 113 176 90" opacity=".7"/>' +
        '<g fill="currentColor"><circle cx="44" cy="40" r="7"/><circle cx="44" cy="90" r="7"/><circle cx="110" cy="17" r="7"/><circle cx="110" cy="65" r="9"/><circle cx="110" cy="113" r="7"/><circle cx="176" cy="40" r="7"/><circle cx="176" cy="90" r="7"/></g>'
    };
    if (id.includes('agent')) return {
      tint: '#b03e50', ink: '#ffdbba',
      art: '<rect x="57" y="39" width="106" height="70" rx="22" fill="currentColor" fill-opacity=".15"/>' +
        '<path d="M110 38V23M57 62H46v24h11m106-24h11v24h-11M96 89q14 11 28 0"/>' +
        '<circle cx="110" cy="16" r="7" fill="currentColor"/><path d="M88 62v10m44-10v10" stroke-width="8"/>' +
        '<path d="m176 12 4 11 11 4-11 4-4 11-4-11-11-4 11-4Z" fill="currentColor" stroke="none"/>'
    };
    var hash = 0;
    for (var i = 0; i < id.length; i += 1) hash = (hash * 31 + id.charCodeAt(i)) % 997;
    return {
      tint: ['#51418d', '#215577', '#453d78', '#733d65'][hash % 4], ink: '#e5dcff',
      art: '<path d="M40 78 92 42 150 54 180 92"/><ellipse cx="110" cy="70" rx="58" ry="18" transform="rotate(-12 110 70)" opacity=".5"/><circle cx="40" cy="78" r="4"/><circle cx="92" cy="42" r="4"/><circle cx="150" cy="54" r="4"/><circle cx="180" cy="92" r="4"/>'
    };
  }

  function continueMarkup() {
    var last = S.last;
    var meta = last ? shelfMetaOf(last.course) : null;
    if (!last || !meta) {
      return '<div class="ccv-continue is-empty"><span class="material-symbols-outlined ccv-continue__icon" aria-hidden="true">explore</span>' +
        '<div class="ccv-continue__body"><small>继续学习</small><strong>还没有课程学习记录</strong><p>从下方书架选择一门课程开始；学习位置只记录在本机浏览器。</p></div></div>';
    }
    var counts = metaCounts(meta);
    var suffix = lastVisitSuffix(last);
    var name = (last.courseName || meta.course.name || '课程');
    var tabLabel = last.tab === 'practice' ? '章节练习' : last.tab === 'graph' ? '知识星轨' : last.tab === 'read' ? '阅读页' : '课程概览';
    var where = [last.chapterTitle, last.nodeTitle].filter(Boolean).join(' / ') || tabLabel;
    return '<div class="ccv-continue"><span class="material-symbols-outlined ccv-continue__icon" aria-hidden="true">auto_stories</span>' +
      '<div class="ccv-continue__body"><small>上次学习</small><strong>' + esc(name) + ' · ' + esc(where) + '</strong>' +
      (meta.pending ? '<small>正在读取学习进度…</small>' : '<span class="ccv-bar" role="img" aria-label="已答 ' + counts.attempted + ' / ' + counts.questions + ' 题"><i style="width:' + percent(counts.attempted, counts.questions) + '%"></i></span>' +
      '<small>真实进度：已作答 ' + counts.attempted + ' / ' + counts.questions + ' 题（' + percent(counts.attempted, counts.questions) + '%）</small>') + '</div>' +
      '<a class="ccv-btn ccv-btn--primary" data-ccv-continue-course="' + esc(last.course) + '" href="' + esc(bookUrl(last.course, suffix)) + '">继续学习 →</a></div>';
  }

  var books = root.createCourseBooks({esc, bookDesign, metaCounts, percent, bookUrl, isPersonal});
  var coverMarkup = books.coverMarkup;

  var shelfGooeyState = { id: null, x: 0, y: 0, w: 0, h: 0 };
  var shelfGooeyPending = false;
  var shelfGooeyTimer = null;
  var shelfSearchTimer = 0;
  var shelfRenderedIds = '';
  function syncShelfGooey(instant) {
    if (!S.host) return;
    var bar = S.host.querySelector('.ccv-chips');
    if (!bar) return;
    var active = bar.querySelector('.ccv-chip.is-active');
    if (!active || !active.offsetWidth) return;
    var nextId = active.dataset.ccvShelfFilter || S.shelfFilter || 'all';
    var nextX = active.offsetLeft;
    var nextY = active.offsetTop;
    var nextW = active.offsetWidth;
    var nextH = active.offsetHeight;
    var place = function (x, y, w, h) {
      bar.querySelectorAll('.ccv-chips-gooey .gooey-blob').forEach(function (el) {
        el.style.width = w + 'px';
        el.style.height = h + 'px';
        el.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)';
      });
    };
    var canAnimate = !instant && shelfGooeyState.id !== null && shelfGooeyState.id !== nextId && shelfGooeyState.w > 0;
    if (!canAnimate) {
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(nextX, nextY, nextW, nextH);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
    } else {
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(shelfGooeyState.x, shelfGooeyState.y, shelfGooeyState.w, shelfGooeyState.h);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
      bar.classList.add('is-moving');
      place(nextX, nextY, nextW, nextH);
      clearTimeout(shelfGooeyTimer);
      shelfGooeyTimer = setTimeout(function () { bar.classList.remove('is-moving'); }, 540);
    }
    shelfGooeyState = { id: nextId, x: nextX, y: nextY, w: nextW, h: nextH };
  }

  function buildShelfBody() {
    var list = [];
    var body;
    if (S.shelfError) {
      body = unifiedError('课程书架读取失败', S.shelfError, 'data-ccv-retry-shelf', '#space/overview');
    } else if (!S.shelf || !S.shelf.length) {
      body = emptyState('暂无已发布课程', '课程目录服务可用，但当前账号没有可见的已发布课程。');
    } else {
      list = shelfCourses();
      if (!list.length) {
        body = emptyState('没有匹配的课程', '换个关键词或切换分类看看。');
      } else {
        list.sort(function (a,b) { return books.rank(a.course)-books.rank(b.course); });
        body = books.markup(list);
      }
    }
    var key = S.shelfError ? '__err__' : (!S.shelf || !S.shelf.length) ? '__empty__' : !list.length ? '__none__' : list.map(function (item) { return item.course.id; }).join('|');
    return { body: body, list: list, key: key };
  }
  function updateShelfBody() {
    if (!S.host) return;
    var container = S.host.querySelector('[data-ccv-shelf-body]');
    if (!container) { renderShelf(); return; }
    var next = buildShelfBody();
    if (next.key === shelfRenderedIds) return;
    shelfRenderedIds = next.key;
    container.innerHTML = next.body;
    books.bind(S.host, next.list, locateCover);
    var retry = container.querySelector('[data-ccv-retry-shelf]');
    if (retry) retry.onclick = function () { loadShelf(); };
  }
  function renderShelf() {
    if (!S.host) return;
    if (S.shelfLoading) {
      S.host.innerHTML = skeletonState('shelf', '正在寻找图书');
      return;
    }
    var gooeySvg = '<svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false"><defs><filter id="xueya-ccv-gooey" x="-25%" y="-60%" width="150%" height="220%"><feGaussianBlur in="SourceGraphic" stdDeviation="4.6" result="blur"></feGaussianBlur><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix><feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite></filter></defs></svg>';
    var gooeyLayer = '<span class="ccv-chips-gooey" aria-hidden="true"><span class="gooey-blob is-lead"></span><span class="gooey-blob is-trail"></span></span>';
    var chips = '<div class="ccv-chips" role="group" aria-label="课程分类">' + gooeySvg + gooeyLayer + shelfFilters().map(function (item) {
      return '<button type="button" class="ccv-chip' + (S.shelfFilter === item.id ? ' is-active' : '') + '" data-ccv-shelf-filter="' + esc(item.id) + '" aria-pressed="' + (S.shelfFilter === item.id) + '">' + esc(item.label) + '</button>';
    }).join('') + '</div>';
    var search = '<label class="ccv-search"><span class="material-symbols-outlined" aria-hidden="true">search</span>' +
      '<input type="search" data-ccv-shelf-search value="' + esc(S.shelfSearch) + '" placeholder="搜索课程、学科或简介" aria-label="搜索课程"></label>';
    var built = buildShelfBody();
    shelfRenderedIds = built.key;
    S.host.innerHTML = '<div class="ccv-root">' + continueMarkup() +
      '<div class="ccv-shelf-toolbar">' + chips + search + '</div>' +
      '<div data-ccv-shelf-body>' + built.body + '</div></div>';
    bindShelf(built.list);
  }
  // Carry only viewport-relative geometry across the native noopener navigation.
  function locateCover(event) {
    if (event.defaultPrevented || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    var link = event.currentTarget;
    var original = link.getAttribute('href').replace(/&coverBox=[^&#]*/, '');
    var rect = link.closest('dialog').querySelector('.cb-turn').getBoundingClientRect();
    if (!rect.width || !rect.height || rect.bottom <= 0 || rect.top >= innerHeight) return;
    var box = [rect.left / innerWidth, rect.top / innerHeight, rect.width / innerWidth, rect.height / innerHeight];
    var href = original.replace('#', '&coverBox=' + box.map(function (v) { return Math.round(v * 10000); }).join(',') + '#');
    link.setAttribute('href', href);
    setTimeout(function () { if (link.getAttribute('href') === href) link.setAttribute('href', original); }, 0);
  }
  function bindShelf(items) {
    if (!S.host) return;
    books.bind(S.host, items, locateCover);
    S.host.querySelectorAll('.ccv-continue').forEach(function (card) {
      card.addEventListener('pointermove', function (event) {
        var rect = card.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        card.style.setProperty('--spot-x', (event.clientX - rect.left).toFixed(1) + 'px');
        card.style.setProperty('--spot-y', (event.clientY - rect.top).toFixed(1) + 'px');
      });
    });
    S.host.querySelectorAll('[data-ccv-shelf-filter]').forEach(function (button) {
      button.onclick = function () {
        var next = button.dataset.ccvShelfFilter;
        if (next === S.shelfFilter) return;
        S.shelfFilter = next;
        shelfGooeyPending = true;
        renderShelf();
      };
    });
    var search = S.host.querySelector('[data-ccv-shelf-search]');
    if (search) {
      var composing = false;
      var applySearch = function (immediate) {
        S.shelfSearch = search.value;
        clearTimeout(shelfSearchTimer);
        if (immediate) {
          updateShelfBody();
        } else {
          shelfSearchTimer = setTimeout(function () {
            shelfSearchTimer = 0;
            if (S.mounted) updateShelfBody();
          }, 110);
        }
      };
      search.addEventListener('compositionstart', function () { composing = true; });
      search.addEventListener('compositionend', function () { composing = false; applySearch(true); });
      search.oninput = function (event) {
        if (composing || (event && event.isComposing)) return;
        applySearch(false);
      };
      search.addEventListener('search', function () { applySearch(true); });
    }
    var retry = S.host.querySelector('[data-ccv-retry-shelf]');
    if (retry) retry.onclick = function () { loadShelf(); };
    syncShelfGooey(!shelfGooeyPending);
    shelfGooeyPending = false;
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
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/graph').then(function (graph) {
        if (token === S.token && S.mounted && graph.course && root.XueyaBookOpening?.preview) {
          var template = document.createElement('template');
          template.innerHTML = coverMarkup(graph.course, 'ccv-book__cover');
          root.XueyaBookOpening.preview(template.content.firstElementChild);
        }
        return graph;
      }),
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
      rememberVisit(visitPatchForCurrentCourse());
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
        else if (S.pendingPractice && S.graph) applyPending();
        else renderCourse();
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
    var left = S._nodeOrder[a.nodeId] ?? 99999, right = S._nodeOrder[b.nodeId] ?? 99999;
    if (left !== right) return left - right;
    return String(a.id).localeCompare(String(b.id), 'zh-CN', { numeric: true });
  }
  function filteredQuestions() {
    var list = questionsSorted();
    if (S.nodeFilter) return list.filter(function (question) { return question.nodeId === S.nodeFilter; });
    if (S.chapterFilter) return list.filter(function (question) {
      return questionChapterId(question) === S.chapterFilter && (!S.typeFilter || question.type === S.typeFilter);
    });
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
      title: scopeNode || S.typeFilter ? practiceRangeLabel() : nodeTitleOf(chapterId)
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
    if (!id || S.questionLoading === id) return;
    var token = S.token;
    S.questionLoading = id; S.questionError = ''; S.submitError = '';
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
      if (token !== S.token || !S.mounted || S.currentQuestionId !== id) return;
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
  function readReaderMode() {
    try { var v = localStorage.getItem('xueya-reader-mode'); return v === 'scroll' ? 'scroll' : 'spread'; } catch (e) { return 'spread'; }
  }
  function saveReaderMode(mode) {
    try { localStorage.setItem('xueya-reader-mode', mode === 'scroll' ? 'scroll' : 'spread'); } catch (e) {}
  }
  function readReaderPaper() {
    try { var v = localStorage.getItem('xueya-reader-paper'); return (v === 'cream' || v === 'dark') ? v : 'auto'; } catch (e) { return 'auto'; }
  }
  function saveReaderPaper(paper) {
    try { localStorage.setItem('xueya-reader-paper', (paper === 'cream' || paper === 'dark') ? paper : 'auto'); } catch (e) {}
  }
  function effectiveReaderPaper() {
    var choice = S.readerPaper || readReaderPaper();
    if (choice === 'cream' || choice === 'dark') return choice;
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'cream' : 'dark';
  }
  function readerPalette() {
    if (books && typeof books.palette === 'function') return books.palette(S.course || { id: S.courseId });
    var fallback = bookDesign(S.course || { id: S.courseId });
    return { tint: fallback.tint || '#234642', ink: fallback.ink || '#e9bd6d', english: '' };
  }
  function detachReaderKeydown() {
    if (S.readerKeydown) {
      document.removeEventListener('keydown', S.readerKeydown);
      S.readerKeydown = null;
    }
  }
  function readerRelationChips(detail, direction) {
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
    return ids.map(function (id) { return '<button type="button" class="ccv-chip ccv-chip--link" data-ccv-read-node="' + esc(id) + '">' + esc(nodes[id].title) + '</button>'; }).join('');
  }
  function loadReaderSources(nodeId) {
    var detail = S.readerDetail;
    if (!detail || !detail.node || detail.node.id !== nodeId) return;
    if (S.readerSourcesNodeId === nodeId && (S.readerSources || S.readerSourcesLoading)) return;
    var sourceIds = {};
    (detail.resources || []).forEach(function (r) { if (r && r.source_id) sourceIds[r.source_id] = true; });
    var ids = Object.keys(sourceIds);
    S.readerSourcesNodeId = nodeId;
    if (!ids.length) { S.readerSources = []; S.readerSourcesLoading = false; updateReaderDrawerDom(); return; }
    S.readerSourcesLoading = true; S.readerSources = null;
    updateReaderDrawerDom();
    var token = S.token;
    Promise.all(ids.map(function (id) {
      return api('/api/learning/space/catalog/sources/' + encodeURIComponent(id)).then(function (v) { return v.source || null; }).catch(function () { return null; });
    })).then(function (sources) {
      if (token !== S.token || !S.mounted || S.tab !== 'read' || S.readerSourcesNodeId !== nodeId) return;
      S.readerSources = sources.filter(Boolean);
      S.readerSourcesLoading = false;
      updateReaderDrawerDom();
    }).catch(function () {
      if (token !== S.token || !S.mounted || S.tab !== 'read' || S.readerSourcesNodeId !== nodeId) return;
      S.readerSources = [];
      S.readerSourcesLoading = false;
      updateReaderDrawerDom();
    });
  }
  function toggleReaderFavorite() {
    var detail = S.readerDetail;
    var node = detail && detail.node;
    if (!node || S.favoriting) return;
    if (!S.favoritesAvailable || detail.favoriteAvailable === false) { toast('收藏功能需先迁移数据库（catalog schema v5）。'); return; }
    var want = !detail.favorited;
    S.favoriting = true;
    post('/api/learning/space/catalog/favorites', { nodeId: node.id, favorite: want }).then(function (value) {
      S.favoriting = false;
      if (S.readerDetail && S.readerDetail.node && S.readerDetail.node.id === node.id) S.readerDetail.favorited = !!value.favorited;
      var set = favoriteSet();
      if (value.favorited) set[node.id] = true; else delete set[node.id];
      S.favorites = Object.keys(set);
      if (S.mounted && S.tab === 'read') {
        var favBtn = S.host && S.host.querySelector('[data-ccv-read-fav]');
        if (favBtn) {
          var on = !!value.favorited;
          favBtn.classList.toggle('is-on', on);
          favBtn.setAttribute('aria-pressed', String(on));
          favBtn.innerHTML = '<span class="material-symbols-outlined" aria-hidden="true">' + (on ? 'bookmark' : 'bookmark_border') + '</span>' + (on ? '已收藏' : '收藏');
        }
      }
      toast(value.favorited ? '已收藏该知识点（仅本人可见）' : '已取消收藏');
    }).catch(function (error) {
      S.favoriting = false;
      toast('收藏未保存：' + (error.message || '未知错误'));
    });
  }
  var segGooeyStates = {};
  var segGooeyTimers = {};
  var segSwitchTimer = 0;
  function readerGooeySvg() {
    return '<svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false"><defs><filter id="xueya-reader-gooey" x="-25%" y="-60%" width="150%" height="220%"><feGaussianBlur in="SourceGraphic" stdDeviation="4.4" result="blur"></feGaussianBlur><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix><feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite></filter></defs></svg>';
  }
  function segGooeyLayerHtml() {
    return '<span class="ccv-seg-gooey-shadow" aria-hidden="true"><span class="ccv-seg-gooey"><span class="gooey-blob is-lead"></span><span class="gooey-blob is-trail"></span></span></span>';
  }
  function syncReaderSegGooey(bar, key, animate) {
    if (!bar) return;
    var active = bar.querySelector('button.is-active');
    if (!active || !active.offsetWidth) return;
    var nextId = active.getAttribute('data-ccv-reader-paper') || active.getAttribute('data-ccv-reader-mode') || '';
    var nextX = active.offsetLeft;
    var nextY = active.offsetTop;
    var nextW = active.offsetWidth;
    var nextH = active.offsetHeight;
    var prev = segGooeyStates[key] || null;
    var place = function (x, y, w, h) {
      bar.querySelectorAll('.ccv-seg-gooey .gooey-blob').forEach(function (el) {
        el.style.width = w + 'px';
        el.style.height = h + 'px';
        el.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)';
      });
    };
    var canAnimate = !!animate && prev && prev.id !== nextId && prev.w > 0;
    if (!canAnimate) {
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(nextX, nextY, nextW, nextH);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
    } else {
      bar.classList.add('is-instant');
      bar.classList.remove('is-moving');
      place(prev.x, prev.y, prev.w, prev.h);
      void bar.offsetWidth;
      bar.classList.remove('is-instant');
      bar.classList.add('is-moving');
      place(nextX, nextY, nextW, nextH);
      clearTimeout(segGooeyTimers[key]);
      segGooeyTimers[key] = setTimeout(function () { bar.classList.remove('is-moving'); }, 540);
    }
    segGooeyStates[key] = { id: nextId, x: nextX, y: nextY, w: nextW, h: nextH };
  }
  function readerSegsMarkup(mode, resolvedPaper) {
    return readerGooeySvg() +
      (mode === 'spread' ? '<div class="ccv-reader-seg" data-ccv-seg="paper" role="group" aria-label="纸张色调">' +
        segGooeyLayerHtml() +
        '<button type="button" class="' + (resolvedPaper === 'dark' ? 'is-active' : '') + '" data-ccv-reader-paper="dark" title="哑光黑底白字笔记本">黑纸</button>' +
        '<button type="button" class="' + (resolvedPaper === 'cream' ? 'is-active' : '') + '" data-ccv-reader-paper="cream" title="米白纸质书页">米白</button>' +
      '</div>' : '') +
      '<div class="ccv-reader-seg" data-ccv-seg="mode" role="group" aria-label="阅读模式">' +
        segGooeyLayerHtml() +
        '<button type="button" class="' + (mode === 'spread' ? 'is-active' : '') + '" data-ccv-reader-mode="spread" aria-pressed="' + (mode === 'spread') + '"><span class="material-symbols-outlined" aria-hidden="true">menu_book</span>双页书本</button>' +
        '<button type="button" class="' + (mode === 'scroll' ? 'is-active' : '') + '" data-ccv-reader-mode="scroll" aria-pressed="' + (mode === 'scroll') + '"><span class="material-symbols-outlined" aria-hidden="true">view_agenda</span>滚动阅读</button>' +
      '</div>';
  }
  function bindReaderSegs(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll('[data-ccv-seg="paper"]').forEach(function (bar) {
      syncReaderSegGooey(bar, 'paper', false);
      bar.querySelectorAll('[data-ccv-reader-paper]').forEach(function (button) {
        button.onclick = function () {
          var nextPaper = button.getAttribute('data-ccv-reader-paper');
          if (nextPaper !== 'cream' && nextPaper !== 'dark' && nextPaper !== 'auto') return;
          if (effectiveReaderPaper() === nextPaper) return;
          S.readerPaper = nextPaper;
          saveReaderPaper(nextPaper);
          bar.querySelectorAll('[data-ccv-reader-paper]').forEach(function (b) {
            b.classList.toggle('is-active', b.getAttribute('data-ccv-reader-paper') === nextPaper);
          });
          syncReaderSegGooey(bar, 'paper', true);
          var stage = S.host && S.host.querySelector('.ccv-book-stage');
          if (stage) {
            stage.setAttribute('data-paper', nextPaper);
            applyReaderPrefs();
          } else {
            renderCourse();
          }
        };
      });
    });
    rootEl.querySelectorAll('[data-ccv-seg="mode"]').forEach(function (bar) {
      syncReaderSegGooey(bar, 'mode', false);
      bar.querySelectorAll('[data-ccv-reader-mode]').forEach(function (button) {
        button.onclick = function () {
          var nextMode = button.getAttribute('data-ccv-reader-mode') === 'scroll' ? 'scroll' : 'spread';
          if (S.readerMode === nextMode) return;
          bar.querySelectorAll('[data-ccv-reader-mode]').forEach(function (b) {
            var active = b.getAttribute('data-ccv-reader-mode') === nextMode;
            b.classList.toggle('is-active', active);
            b.setAttribute('aria-pressed', String(active));
          });
          syncReaderSegGooey(bar, 'mode', true);
          S.readerMode = nextMode;
          S.readerDrawer = '';
          S.readerTurnDir = '';
          saveReaderMode(nextMode);
          clearTimeout(segSwitchTimer);
          var reduced = root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches;
          if (reduced) { renderCourse(); return; }
          segSwitchTimer = setTimeout(function () { if (S.mounted && S.tab === 'read') renderCourse(); }, 220);
        };
      });
    });
  }
  function readerBarMarkup(mode, course, chapter, node) {
    var resolved = effectiveReaderPaper();
    return '<div class="ccv-reader-bar">' +
      '<div class="ccv-reader-bar__info">' +
        '<span>' + esc(course.name || '课程') + (chapter ? ' · ' + esc(chapter.title) : '') + '</span>' +
        '<span aria-hidden="true">/</span>' +
        '<strong>' + esc(node.title || '') + '</strong>' +
      '</div>' +
      '<div class="ccv-reader-bar__actions">' + readerSegsMarkup(mode, resolved) + '</div>' +
    '</div>';
  }
  function readerSettingsFieldsHtml(prefs) {
    var fields = [
      { key: 'font', label: '字号', min: 14, max: 22, step: 1, value: prefs.font, output: prefs.font + ' px' },
      { key: 'line', label: '行高', min: 1.5, max: 2.2, step: 0.1, value: prefs.line, output: prefs.line.toFixed(1) },
      { key: 'measure', label: '行宽', min: 30, max: 40, step: 1, value: prefs.measure, output: prefs.measure + ' 字' },
      { key: 'spacing', label: '字距', min: -0.02, max: 0.1, step: 0.01, value: prefs.spacing, output: formatReaderSpacing(prefs.spacing) }
    ];
    return fields.map(function (field) {
      var id = 'ccv-reader-setting-' + field.key;
      return '<div class="ccv-reader__field"><div class="ccv-reader__field-head"><label for="' + id + '">' + esc(field.label) + '</label><output for="' + id + '" data-ccv-reader-output="' + field.key + '">' + esc(field.output) + '</output></div>' +
        '<input id="' + id + '" type="range" min="' + field.min + '" max="' + field.max + '" step="' + field.step + '" value="' + field.value + '" data-ccv-reader-setting="' + field.key + '"></div>';
    }).join('');
  }
  function readerDrawerHtml(toc, prefs) {
    if (!S.readerDrawer) return '';
    var side = S.readerDrawer === 'toc' ? 'left' : 'right';
    var title = S.readerDrawer === 'toc' ? '课程目录' : S.readerDrawer === 'refs' ? '参考资料' : '阅读排版';
    var inner = '';
    if (S.readerDrawer === 'toc') {
      inner = '<div class="ccv-reader__toc-list">' + toc + '</div>';
    } else if (S.readerDrawer === 'refs') {
      if (S.readerSourcesLoading) inner = loadingState('正在读取参考资料…');
      else if (!S.readerSources || !S.readerSources.length) inner = emptyState('暂无关联参考资料', '该知识点资源关联为空，不展示虚构来源。');
      else inner = '<ul class="ccv-source-list">' + S.readerSources.map(function (source) {
        return '<li class="ccv-source-row"><div><strong>' + esc(source.title || source.id) + '</strong><span class="ccv-source-meta">' +
          esc(source.publisher || '来源方未知') + ' · ' + esc(LICENSE_LABELS[source.license_status] || source.license_status || '许可未知') + '</span></div>' +
          (source.url ? '<a class="ccv-source-link" href="' + esc(source.url) + '" target="_blank" rel="noopener noreferrer">打开 ↗</a>' : '<span class="ccv-muted">仅元数据</span>') + '</li>';
      }).join('') + '</ul>';
    } else {
      var paper = S.readerPaper || readReaderPaper();
      inner = '<p class="ccv-eyebrow" style="margin:0 0 6px">纸张色调</p>' +
        '<div class="ccv-paper-toggle">' +
          '<button type="button" class="' + (paper === 'auto' ? 'is-active' : '') + '" data-ccv-reader-paper="auto">随主题</button>' +
          '<button type="button" class="' + (paper === 'dark' ? 'is-active' : '') + '" data-ccv-reader-paper="dark">黑纸</button>' +
          '<button type="button" class="' + (paper === 'cream' ? 'is-active' : '') + '" data-ccv-reader-paper="cream">米白</button>' +
        '</div>' +
        readerSettingsFieldsHtml(prefs) +
        '<div class="ccv-reader__contrast"><span>对比度</span><strong data-ccv-reader-contrast>计算中…</strong></div>' +
        '<p class="ccv-reader__tip">一行 35–40 个汉字更好读；米白纸质书页在深色环境下也能独立开启。</p>' +
        '<button type="button" class="ccv-btn ccv-btn--ghost ccv-reader__reset" style="margin-top:10px;width:100%" data-ccv-reader-reset>重置排版参数</button>';
    }
    return '<div class="ccv-book-drawer-backdrop" data-ccv-drawer-close></div>' +
      '<aside class="ccv-book-drawer ccv-book-drawer--' + side + '" role="dialog" aria-modal="false" aria-label="' + esc(title) + '">' +
        '<div class="ccv-book-drawer__head"><h2>' + esc(title) + '</h2><button type="button" class="ccv-iconbtn" data-ccv-drawer-close aria-label="关闭' + esc(title) + '">×</button></div>' +
        '<div class="ccv-book-drawer__body">' + inner + '</div>' +
      '</aside>';
  }
  function updateReaderDrawerDom() {
    if (!S.mounted || !S.host || S.tab !== 'read') return;
    if ((S.readerMode || readReaderMode()) !== 'spread') return;
    renderCourse();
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
      var surface = S.host.querySelector('.ccv-page--left') || article;
      var foreground = parseCssColor(root.getComputedStyle(content).color);
      var background = effectiveBackgroundColor(surface);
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
    var mode = S.readerMode || readReaderMode();
    var prefs = S.readerPrefs || readReaderPrefs();
    var nodes = nodeById();
    var course = S.course || {};
    var chapter = node.level === 0 ? node : (nodes[node.parent_id] || null);
    var l1Html = node.content_l1 || '';
    var l2Html = node.content_l2 || '';
    var htmlContent = l2Html || l1Html || node.summary || '';
    var combinedPlain = String((l1Html + ' ' + l2Html) || node.summary || '').replace(/<[^>]*>/g, ' ').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, '');
    var charCount = Array.from(combinedPlain).length;
    var minutes = Math.max(1, Math.ceil(charCount / 400));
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
    var bar = readerBarMarkup(mode, course, chapter, node);

    if (mode === 'scroll') {
      var body = htmlContent
        ? '<div class="ccv-reader__content ccv-rich rich-content" data-ccv-reader-content>' + rich(htmlContent) + '</div>'
        : emptyState('暂无正文内容', '该知识点尚未提供可阅读正文。');
      return bar + '<div class="ccv-reader">' +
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
          readerSettingsFieldsHtml(prefs) +
          '<div class="ccv-reader__contrast"><span>对比度</span><strong data-ccv-reader-contrast>计算中…</strong></div>' +
          '<p class="ccv-reader__tip">一行 35–40 个汉字更好读。</p>' +
        '</aside>' +
      '</div>';
    }

    // 方案 B：语义双页对开书本阅读器（左页：快速理解·骨架 / 右页：深入学习·正文）
    var pal = readerPalette();
    var paper = effectiveReaderPaper();
    var model = spreadModelFor(S.readerDetail);
    var turnHint = '<span aria-hidden="true">·</span><span>按 <kbd>←</kbd> <kbd>→</kbd> 翻页</span>';
    var hasHeaderSlot = !!document.querySelector('[data-book-header-controls]');
    var controlsHtml = '<div class="ccv-reader-bar__actions">' + readerSegsMarkup('spread', paper) + '</div>';
    var stageTop = hasHeaderSlot ? '' : '<div class="ccv-book-stage__top">' + controlsHtml + '</div>';

    return '<div class="ccv-book-stage" data-paper="' + esc(paper) + '" style="--book-tint:' + esc(pal.tint) + ';--book-ink:' + esc(pal.ink) + '">' +
        stageTop +
        '<div class="ccv-book-loading-pill" role="status" aria-live="polite"><span class="ccv-spinner" aria-hidden="true"></span><span>正在翻阅…</span></div>' +
        '<button type="button" class="ccv-book-nav ccv-book-nav--prev" data-ccv-book-prev data-ccv-read-node="' + (model.previous ? esc(model.previous.id) : '') + '"' + (model.previous ? '' : ' disabled') + ' aria-label="上一节' + (model.previous ? '：' + esc(model.previous.title) : '') + '" title="上一节（←）"><span class="material-symbols-outlined" aria-hidden="true">chevron_left</span></button>' +
        '<div class="ccv-spread-wrap">' +
          '<nav class="ccv-book-tabs" aria-label="书页工具标签">' +
            '<div class="ccv-book-tabs__group">' +
              '<button type="button" class="ccv-book-tab ccv-book-tab--toc' + (S.readerDrawer === 'toc' ? ' is-active' : '') + '" data-ccv-read-drawer="toc" aria-expanded="' + (S.readerDrawer === 'toc') + '"><span class="material-symbols-outlined" aria-hidden="true">toc</span>目录</button>' +
              '<button type="button" class="ccv-book-tab ccv-book-tab--refs' + (S.readerDrawer === 'refs' ? ' is-active' : '') + '" data-ccv-read-drawer="refs" aria-expanded="' + (S.readerDrawer === 'refs') + '"><span class="material-symbols-outlined" aria-hidden="true">menu_book</span>参考</button>' +
            '</div>' +
            '<div class="ccv-book-tabs__group">' +
              '<button type="button" class="ccv-book-tab ccv-book-tab--fav' + (model.favOn ? ' is-on' : '') + '" data-ccv-read-fav aria-pressed="' + model.favOn + '"' + (model.starAvailable ? '' : ' disabled title="收藏功能需数据库迁移（catalog schema v5）"') + '><span class="material-symbols-outlined" aria-hidden="true">' + (model.favOn ? 'bookmark' : 'bookmark_border') + '</span>' + (model.favOn ? '已收藏' : '收藏') + '</button>' +
              '<button type="button" class="ccv-book-tab ccv-book-tab--aa' + (S.readerDrawer === 'settings' ? ' is-active' : '') + '" data-ccv-read-drawer="settings" aria-expanded="' + (S.readerDrawer === 'settings') + '" title="阅读排版与纸张">Aa</button>' +
              '<button type="button" class="ccv-book-tab ccv-book-tab--practice" data-ccv-book-tab-practice data-ccv-read-practice' + (model.practiceCount ? '' : ' disabled') + '><span class="material-symbols-outlined" aria-hidden="true">quiz</span>' + esc(model.practiceCount ? '练习 ' + model.practiceCount + ' 题' : '暂无配题') + '</button>' +
            '</div>' +
          '</nav>' +
          '<div class="ccv-spread-cover">' +
            '<div class="ccv-spread-inner" data-ccv-spread-inner>' +
              '<div class="ccv-spread" data-ccv-reader-article style="--reader-font-size:' + prefs.font + 'px;--reader-line-height:' + prefs.line + ';--reader-measure:' + prefs.measure + ';--reader-letter-spacing:' + prefs.spacing + 'em">' +
                model.leftHtml +
                model.rightHtml +
                '<div class="ccv-spread__spine" aria-hidden="true"></div>' +
              '</div>' +
              cornerZonesHtml(model) +
            '</div>' +
          '</div>' +
          '<div class="ccv-spread-progress">' +
            '<span data-ccv-spread-chapter>' + esc(model.chapterTitle) + '</span>' +
            '<span class="ccv-spread-progress__track" aria-hidden="true"><i data-ccv-spread-bar style="width:' + model.progressPct + '%"></i></span>' +
            '<span data-ccv-spread-count>' + model.folioNum + ' / ' + model.totalNum + '</span>' +
            turnHint +
          '</div>' +
        '</div>' +
        '<button type="button" class="ccv-book-nav ccv-book-nav--next" data-ccv-book-next data-ccv-read-node="' + (model.next ? esc(model.next.id) : '') + '"' + (model.next ? '' : ' disabled') + ' aria-label="下一节' + (model.next ? '：' + esc(model.next.title) : '') + '" title="下一节（→）"><span class="material-symbols-outlined" aria-hidden="true">chevron_right</span></button>' +
        readerDrawerHtml(toc, prefs) +
      '</div>';
  }
  function spreadModelFor(detail) {
    var node = (detail && detail.node) || {};
    var nodes = nodeById();
    var course = S.course || {};
    var chapter = node.level === 0 ? node : (nodes[node.parent_id] || null);
    var l1Html = node.content_l1 || '';
    var l2Html = node.content_l2 || '';
    var combinedPlain = String((l1Html + ' ' + l2Html) || node.summary || '').replace(/<[^>]*>/g, ' ').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, '');
    var charCount = Array.from(combinedPlain).length;
    var minutes = Math.max(1, Math.ceil(charCount / 400));
    var leaves = allLeafNodes();
    var currentIndex = -1;
    for (var index = 0; index < leaves.length; index += 1) { if (leaves[index].id === node.id) { currentIndex = index; break; } }
    var previous = currentIndex > 0 ? leaves[currentIndex - 1] : null;
    var next = currentIndex >= 0 && currentIndex < leaves.length - 1 ? leaves[currentIndex + 1] : null;
    var practiceCount = node.level === 0 ? Math.max(nodeStats(node.id).questionCount, questionsOfChapter(node.id).length) : nodeStats(node.id).questionCount;
    var practiceLabel = node.level === 0 ? '练习本章 ' : '练习本节 ';
    var goals = [];
    try { goals = JSON.parse(node.goals_json || '[]'); } catch (error) { goals = []; }
    var freq = examNodeFrequency(node);
    var freqHtml = '';
    if (freq) {
      freqHtml = '<div class="ccv-page__freq">' + (freq.mapped
        ? '<strong>408 索引考频：</strong>在 ' + freq.verifiedEntries + ' 条已核验真题索引中出现 <strong>' + freq.count + '</strong> 次' + (freq.years.length ? '（' + esc(freq.years.join('、')) + '）' : '') + '。仅索引级元数据。'
        : '<strong>408 索引考频：</strong>暂未映射到已核验真题索引（空态）。') + '</div>';
    }
    var folioNum = currentIndex >= 0 ? String(currentIndex + 1).padStart(2, '0') : '00';
    var totalNum = String(leaves.length || 0).padStart(2, '0');
    var pageLeftNum = currentIndex >= 0 ? String(currentIndex * 2 + 1).padStart(2, '0') : '01';
    var pageRightNum = currentIndex >= 0 ? String(currentIndex * 2 + 2).padStart(2, '0') : '02';
    var progressPct = leaves.length && currentIndex >= 0 ? Math.round(((currentIndex + 1) / leaves.length) * 100) : 0;
    var favOn = !!(detail && detail.favorited);
    var starAvailable = S.favoritesAvailable && (!detail || detail.favoriteAvailable !== false);
    var leftBody = l1Html
      ? '<div class="ccv-page__body ccv-rich rich-content" data-ccv-reader-content>' + rich(l1Html) + '</div>'
      : (node.summary
          ? '<div class="ccv-page__body ccv-rich rich-content" data-ccv-reader-content><p>' + esc(node.summary) + '</p></div>'
          : '<div class="ccv-page__empty-note" data-ccv-reader-content><strong>本节暂无快速理解摘要</strong>请直接阅读右侧正文。</div>');
    var rightBody = l2Html
      ? '<div class="ccv-page__body ccv-rich rich-content">' + rich(l2Html) + '</div>'
      : '<div class="ccv-page__empty-note"><strong>本节目前只有快速理解内容</strong>阅读左侧概念骨架后，可直接点击下方按钮进入针对性练习。</div>';
    var nodeStatsInfo = nodeStats(node.id);
    var chapterTitle = chapter ? chapter.title : (course.name || '课程');
    var leftHtml = '<section class="ccv-page ccv-page--left" aria-label="本节概览">' +
      '<div class="ccv-page__head"><span class="ccv-page__folio"><span class="ccv-page__stamp">№ ' + folioNum + '</span><span>本节概览</span></span><span class="ccv-page__chapter">' + esc(chapterTitle) + '</span></div>' +
      '<div class="ccv-page__scroll">' +
        '<h1 class="ccv-page__title">' + esc(node.title || '') + '</h1>' +
        '<div class="ccv-page__meta">' + statusChip(nodeStatus(node.id)) + '<span>约 ' + charCount + ' 字</span><span>阅读约 ' + minutes + ' 分钟</span><span>已作答 ' + nodeStatsInfo.attempted + ' / ' + nodeStatsInfo.questionCount + ' 题</span></div>' +
        '<p class="ccv-page__section-label">快速理解</p>' +
        leftBody +
        (goals.length ? '<div class="ccv-page__goals"><h3>学习目标</h3><ul>' + goals.map(function (goal) { return '<li>' + esc(goal) + '</li>'; }).join('') + '</ul></div>' : '') +
        '<div class="ccv-page__rels"><div><h4>前置知识</h4>' + readerRelationChips(detail, 'pre') + '</div><div><h4>后续知识</h4>' + readerRelationChips(detail, 'post') + '</div></div>' +
        freqHtml +
      '</div>' +
      '<div class="ccv-page__foot"><span>' + esc(course.name || '星途丛书') + '</span><span>P. ' + pageLeftNum + '</span></div>' +
    '</section>';
    var rightHtml = '<section class="ccv-page ccv-page--right" aria-label="深入学习">' +
      '<div class="ccv-page__head"><span class="ccv-page__folio"><span>深入学习</span></span><span class="ccv-page__chapter">' + esc(node.title || '') + '</span></div>' +
      '<div class="ccv-page__scroll">' +
        '<p class="ccv-page__section-label">推导 · 详解 · 示例</p>' +
        rightBody +
      '</div>' +
      '<div class="ccv-page__foot">' +
        '<div class="ccv-page__foot-actions">' +
          '<button type="button" class="ccv-page__mini-btn" data-ccv-read-node="' + (previous ? esc(previous.id) : '') + '"' + (previous ? '' : ' disabled') + '>← 上一节</button>' +
          '<button type="button" class="ccv-page__mini-btn ccv-page__mini-btn--primary" data-ccv-read-practice' + (practiceCount ? '' : ' disabled') + '>' + esc(practiceLabel + practiceCount + ' 题 →') + '</button>' +
          '<button type="button" class="ccv-page__mini-btn" data-ccv-read-node="' + (next ? esc(next.id) : '') + '"' + (next ? '' : ' disabled') + '>下一节 →</button>' +
        '</div>' +
        '<span>P. ' + pageRightNum + '</span>' +
      '</div>' +
    '</section>';
    return {
      leftHtml: leftHtml, rightHtml: rightHtml,
      folioNum: folioNum, totalNum: totalNum, progressPct: progressPct,
      chapterTitle: chapterTitle, courseName: course.name || '课程', nodeTitle: node.title || '',
      previous: previous, next: next,
      practiceCount: practiceCount, practiceLabel: practiceLabel,
      favOn: favOn, starAvailable: starAvailable
    };
  }
  function prefetchReaderNode(nodeId) {
    if (!nodeId || !S.mounted || !S.courseId) return;
    if (S.readerCache[nodeId] || S.readerPrefetching[nodeId]) return;
    var token = S.token, courseId = S.courseId;
    S.readerPrefetching[nodeId] = true;
    api('/api/learning/space/catalog/nodes/' + encodeURIComponent(nodeId)).then(function (value) {
      delete S.readerPrefetching[nodeId];
      if (token !== S.token || !S.mounted || S.courseId !== courseId) return;
      S.readerCache[nodeId] = value;
    }).catch(function () {
      delete S.readerPrefetching[nodeId];
    });
  }
  function prefetchAdjacentNodes(nodeId) {
    var leaves = allLeafNodes();
    var idx = -1;
    for (var i = 0; i < leaves.length; i += 1) { if (leaves[i].id === nodeId) { idx = i; break; } }
    if (idx < 0) return;
    if (leaves[idx + 1]) prefetchReaderNode(leaves[idx + 1].id);
    if (leaves[idx - 1]) prefetchReaderNode(leaves[idx - 1].id);
    if (leaves[idx + 2]) prefetchReaderNode(leaves[idx + 2].id);
  }
  function cancelSpreadFlip() {
    var session = S.readerFlipSession;
    if (!session) return;
    S.readerFlipSession = null;
    if (session.animations) session.animations.forEach(function (a) { try { a.cancel(); } catch (e) {} });
    if (session.cleanup) session.cleanup();
  }
  function parsePageNode(html) {
    var tpl = document.createElement('template');
    tpl.innerHTML = html;
    return tpl.content.firstElementChild;
  }
  function bindSpreadPageActions(container) {
    if (!container) return;
    container.querySelectorAll('[data-ccv-read-node]').forEach(function (button) {
      button.onclick = function () { var target = button.getAttribute('data-ccv-read-node'); if (target) openReader(target); };
    });
    container.querySelectorAll('[data-ccv-read-practice]').forEach(function (btn) {
      btn.onclick = function () { triggerReaderPractice(); };
    });
  }
  function triggerReaderPractice() {
    var node = S.readerDetail && S.readerDetail.node;
    if (!node) return;
    ensureQuestions().then(function () {
      if (S.tab !== 'read' || !S.readerDetail || !S.readerDetail.node || S.readerDetail.node.id !== node.id) return;
      var list = node.level === 0 ? questionsOfChapter(node.id) : (S.questions || []).filter(function (question) { return question.nodeId === node.id; });
      if (!list.length) { toast('本节暂无已发布题目。'); return; }
      openPractice(node.id, list[0].id);
    });
  }
  function cornerZonesHtml(model) {
    var prevId = model.previous ? esc(model.previous.id) : '';
    var nextId = model.next ? esc(model.next.id) : '';
    var prevTitle = model.previous ? '上一节：' + esc(model.previous.title) + '（点击或拖拽翻页）' : '';
    var nextTitle = model.next ? '下一节：' + esc(model.next.title) + '（点击或拖拽翻页）' : '';
    function one(pos, dir, id, title) {
      return '<button type="button" class="ccv-corner ccv-corner--' + pos + '" data-ccv-corner="' + dir + '" data-ccv-read-node="' + id + '"' +
        (id ? '' : ' disabled') + ' aria-label="' + title + '" title="' + title + '">' +
        '<span class="ccv-corner__peel" aria-hidden="true"></span>' +
        '<span class="ccv-corner__back" aria-hidden="true"></span>' +
      '</button>';
    }
    return one('tl', 'prev', prevId, prevTitle) +
      one('bl', 'prev', prevId, prevTitle) +
      one('tr', 'next', nextId, nextTitle) +
      one('br', 'next', nextId, nextTitle);
  }
  function buildCurlLeaf(dir, oldPageEl, newPageEl, spreadEl) {
    var STRIPS = 4;
    var sign = dir === 'next' ? -1 : 1;
    var curlRoot = document.createElement('div');
    curlRoot.className = 'ccv-curl-root ccv-curl-root--' + dir;
    curlRoot.setAttribute('aria-hidden', 'true');
    ['--reader-font-size', '--reader-line-height', '--reader-measure', '--reader-letter-spacing'].forEach(function (prop) {
      var val = spreadEl.style.getPropertyValue(prop);
      if (val) curlRoot.style.setProperty(prop, val);
    });

    var oldScroll = oldPageEl.querySelector('.ccv-page__scroll');
    var savedScrollTop = oldScroll ? oldScroll.scrollTop : 0;
    var strips = [];
    var frontShades = [];
    var backShades = [];
    var parent = curlRoot;

    for (var k = 0; k < STRIPS; k += 1) {
      var strip = document.createElement('div');
      strip.className = 'ccv-curl-strip';

      // Front slice of old page
      var frontFace = document.createElement('div');
      frontFace.className = 'ccv-curl-face ccv-curl-face--front';
      var frontSlice = document.createElement('div');
      frontSlice.className = 'ccv-curl-slice';
      var frontIdx = dir === 'next' ? k : (STRIPS - 1 - k);
      frontSlice.style.left = (-frontIdx * 100) + '%';
      var fClone = oldPageEl.cloneNode(true);
      var fScroll = fClone.querySelector('.ccv-page__scroll');
      if (fScroll) fScroll.scrollTop = savedScrollTop;
      frontSlice.appendChild(fClone);
      var frontShade = document.createElement('div');
      frontShade.className = 'ccv-curl-shade';
      frontFace.append(frontSlice, frontShade);

      // Back slice of new page (mirrored index so text reads left-to-right on flip)
      var backFace = document.createElement('div');
      backFace.className = 'ccv-curl-face ccv-curl-face--back';
      var backSlice = document.createElement('div');
      backSlice.className = 'ccv-curl-slice';
      var backIdx = dir === 'next' ? (STRIPS - 1 - k) : k;
      backSlice.style.left = (-backIdx * 100) + '%';
      var bClone = newPageEl.cloneNode(true);
      backSlice.appendChild(bClone);
      var backShade = document.createElement('div');
      backShade.className = 'ccv-curl-shade';
      backFace.append(backSlice, backShade);

      strip.append(frontFace, backFace);
      parent.appendChild(strip);
      strips.push(strip);
      frontShades.push(frontShade);
      backShades.push(backShade);
      parent = strip;
    }

    var castReveal = document.createElement('div');
    castReveal.className = 'ccv-flip-cast ccv-flip-cast--' + (dir === 'next' ? 'right' : 'left');
    var castLand = document.createElement('div');
    castLand.className = 'ccv-flip-cast ccv-flip-cast--' + (dir === 'next' ? 'left' : 'right');

    // Slight cascading bend per child strip (peaks at mid-turn sin(p*PI), flat at 0 and 1)
    var bendWeights = [0, 9, 13, 9];
    function applyProgress(rawP) {
      var p = Math.max(0, Math.min(1, rawP));
      var bend = Math.sin(p * Math.PI);
      for (var i = 0; i < STRIPS; i += 1) {
        if (i === 0) {
          strips[i].style.transform = 'rotateY(' + (sign * p * 180) + 'deg)';
        } else {
          strips[i].style.transform = 'rotateY(' + (sign * bend * bendWeights[i]) + 'deg)';
        }
        frontShades[i].style.opacity = String(Math.min(0.75, p * 0.62 + bend * (0.14 + i * 0.04)));
        backShades[i].style.opacity = String(Math.min(0.75, (1 - p) * 0.62 + bend * (0.14 + i * 0.04)));
      }
      castReveal.style.opacity = String(Math.max(0, (1 - p) * 0.56));
      castLand.style.opacity = String(Math.max(0, bend * 0.38));
    }

    applyProgress(0);
    return {
      root: curlRoot,
      castReveal: castReveal,
      castLand: castLand,
      applyProgress: applyProgress,
      remove: function () {
        curlRoot.remove();
        castReveal.remove();
        castLand.remove();
      }
    };
  }
  function animateCurlProgress(leafObj, fromP, toP, durationMs, onDone) {
    var startTime = performance.now();
    var rafId = 0;
    var cancelled = false;
    function ease(t) {
      return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    }
    function step(now) {
      if (cancelled) return;
      var t = durationMs > 0 ? Math.min(1, (now - startTime) / durationMs) : 1;
      leafObj.applyProgress(fromP + (toP - fromP) * ease(t));
      if (t < 1) {
        rafId = requestAnimationFrame(step);
      } else if (onDone) {
        onDone();
      }
    }
    rafId = requestAnimationFrame(step);
    return {
      cancel: function () {
        cancelled = true;
        if (rafId) cancelAnimationFrame(rafId);
      }
    };
  }
  function bindSpreadCorners() {
    if (!S.host) return;
    var inner = S.host.querySelector('[data-ccv-spread-inner]');
    if (!inner) return;
    inner.querySelectorAll('[data-ccv-corner]').forEach(function (corner) {
      var drag = null;
      corner.onpointerdown = function (event) {
        if (event.button !== 0 || corner.disabled) return;
        var dir = corner.getAttribute('data-ccv-corner');
        var targetId = corner.getAttribute('data-ccv-read-node');
        if (!dir || !targetId) return;
        if (root.innerWidth <= 960 || (root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches)) {
          return;
        }
        event.preventDefault();
        try { corner.setPointerCapture(event.pointerId); } catch (e) {}
        drag = {
          id: event.pointerId,
          dir: dir,
          targetId: targetId,
          startX: event.clientX,
          lastX: event.clientX,
          lastTime: event.timeStamp,
          velocity: 0,
          active: false,
          progress: 0,
          session: null
        };
      };
      corner.onpointermove = function (event) {
        if (!drag || event.pointerId !== drag.id) return;
        var rawDx = drag.dir === 'next' ? (drag.startX - event.clientX) : (event.clientX - drag.startX);
        var dt = event.timeStamp - drag.lastTime;
        if (dt > 0) {
          var instDx = drag.dir === 'next' ? (drag.lastX - event.clientX) : (event.clientX - drag.lastX);
          drag.velocity = 0.65 * (instDx / dt) + 0.35 * drag.velocity;
          drag.lastX = event.clientX;
          drag.lastTime = event.timeStamp;
        }
        if (!drag.active) {
          if (Math.abs(event.clientX - drag.startX) < 8) return;
          if (!S.readerCache[drag.targetId]) {
            // Silently trigger prefetch; on pointerup we'll flip once fetched
            prefetchReaderNode(drag.targetId);
            return;
          }
          cancelSpreadFlip();
          var spread = S.host.querySelector('.ccv-spread');
          if (!spread) return;
          var oldLeft = spread.querySelector('.ccv-page--left');
          var oldRight = spread.querySelector('.ccv-page--right');
          if (!oldLeft || !oldRight) return;
          var nextDetail = S.readerCache[drag.targetId];
          var model = spreadModelFor(nextDetail);
          var newLeft = parsePageNode(model.leftHtml);
          var newRight = parsePageNode(model.rightHtml);
          bindSpreadPageActions(newLeft);
          bindSpreadPageActions(newRight);
          var oldPageEl = drag.dir === 'next' ? oldRight : oldLeft;
          var newBackEl = drag.dir === 'next' ? newLeft : newRight;
          var leafObj = buildCurlLeaf(drag.dir, oldPageEl, newBackEl, spread);
          var savedReveal = drag.dir === 'next' ? oldRight : oldLeft;
          if (drag.dir === 'next') oldRight.replaceWith(newRight);
          else oldLeft.replaceWith(newLeft);
          inner.classList.add('is-flipping');
          inner.append(leafObj.castReveal, leafObj.castLand, leafObj.root);
          drag.active = true;
          drag.session = {
            leafObj: leafObj, spread: spread, savedReveal: savedReveal,
            oldLeft: oldLeft, oldRight: oldRight,
            newLeft: newLeft, newRight: newRight,
            nextDetail: nextDetail, model: model, dir: drag.dir, targetId: drag.targetId
          };
        }
        var spreadW = Math.max(320, inner.getBoundingClientRect().width || 800);
        drag.progress = Math.max(0, Math.min(1, rawDx / (spreadW * 0.56)));
        drag.session.leafObj.applyProgress(drag.progress);
      };
      function finishDrag(event, cancelled) {
        if (!drag || event.pointerId !== drag.id) return;
        var d = drag;
        drag = null;
        if (!d.active) {
          if (!cancelled && event.type === 'pointerup') {
            openReader(d.targetId);
          }
          return;
        }
        var s = d.session;
        var shouldComplete = !cancelled && (d.progress > 0.3 || d.velocity > 0.35);
        var duration = Math.max(160, Math.min(460, Math.round((shouldComplete ? (1 - d.progress) : d.progress) * 480)));
        if (shouldComplete) {
          var node = nodeById()[d.targetId];
          S.readerNodeId = d.targetId;
          S.readerDetail = s.nextDetail;
          S.readerLoading = false;
          S.readerError = '';
          replaceUrl(courseUrl(S.courseId, '/read/' + encodeURIComponent(d.targetId)));
          if (node) rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: 'read', chapterTitle: node.level === 0 ? node.title : chapterTitleOf(d.targetId), nodeTitle: node.title, node: d.targetId });
          updateSpreadChrome(s.model);
          var runner = null;
          var done = false;
          function commit() {
            if (done) return;
            done = true;
            if (runner) runner.cancel();
            s.leafObj.remove();
            inner.classList.remove('is-flipping');
            if (d.dir === 'next') {
              var curL = s.spread.querySelector('.ccv-page--left');
              if (curL && curL !== s.newLeft) curL.replaceWith(s.newLeft);
            } else {
              var curR = s.spread.querySelector('.ccv-page--right');
              if (curR && curR !== s.newRight) curR.replaceWith(s.newRight);
            }
            applyReaderPrefs();
            if (S.readerFlipSession === flipSession) S.readerFlipSession = null;
            prefetchAdjacentNodes(d.targetId);
          }
          var flipSession = { animations: [], cleanup: commit };
          runner = animateCurlProgress(s.leafObj, d.progress, 1, duration, commit);
          flipSession.animations = [runner];
          S.readerFlipSession = flipSession;
        } else {
          var backRunner = null;
          var reverted = false;
          function revert() {
            if (reverted) return;
            reverted = true;
            if (backRunner) backRunner.cancel();
            s.leafObj.remove();
            inner.classList.remove('is-flipping');
            if (d.dir === 'next') {
              var liveR = s.spread.querySelector('.ccv-page--right');
              if (liveR && liveR !== s.savedReveal) liveR.replaceWith(s.savedReveal);
            } else {
              var liveL = s.spread.querySelector('.ccv-page--left');
              if (liveL && liveL !== s.savedReveal) liveL.replaceWith(s.savedReveal);
            }
            applyReaderPrefs();
            if (S.readerFlipSession === revertSession) S.readerFlipSession = null;
          }
          var revertSession = { animations: [], cleanup: revert };
          backRunner = animateCurlProgress(s.leafObj, d.progress, 0, Math.max(150, duration), revert);
          revertSession.animations = [backRunner];
          S.readerFlipSession = revertSession;
        }
      }
      corner.onpointerup = function (e) { finishDrag(e, false); };
      corner.onpointercancel = function (e) { finishDrag(e, true); };
      corner.onlostpointercapture = function (e) { if (drag && e.pointerId === drag.id) finishDrag(e, true); };
      corner.onclick = function (e) {
        // Prevent synthetic click after pointerup already handled it
        if (e.detail > 0) e.preventDefault();
        else { var id = corner.getAttribute('data-ccv-read-node'); if (id) openReader(id); }
      };
    });
  }
  function updateSpreadChrome(model) {
    if (!S.host) return;
    var barInfo = S.host.querySelector('.ccv-reader-bar__info');
    if (barInfo) {
      barInfo.innerHTML = '<span>' + esc(model.courseName + (model.chapterTitle ? ' · ' + model.chapterTitle : '')) + '</span><span aria-hidden="true">/</span><strong>' + esc(model.nodeTitle) + '</strong>';
    }
    var bookTitle = document.querySelector('[data-book-title]');
    if (bookTitle && model.courseName) {
      bookTitle.textContent = model.courseName + (model.chapterTitle && model.chapterTitle !== model.courseName ? ' · ' + model.chapterTitle : '');
    }
    var ruler = S.host.querySelector('[data-ccv-spread-ruler]');
    if (ruler) ruler.textContent = 'NO. ' + model.folioNum + ' / ' + model.totalNum;
    var chapterEl = S.host.querySelector('[data-ccv-spread-chapter]');
    if (chapterEl) chapterEl.textContent = model.chapterTitle;
    var barEl = S.host.querySelector('[data-ccv-spread-bar]');
    if (barEl) barEl.style.width = model.progressPct + '%';
    var countEl = S.host.querySelector('[data-ccv-spread-count]');
    if (countEl) countEl.textContent = model.folioNum + ' / ' + model.totalNum;
    var prevBtn = S.host.querySelector('[data-ccv-book-prev]');
    if (prevBtn) {
      prevBtn.disabled = !model.previous;
      prevBtn.setAttribute('data-ccv-read-node', model.previous ? model.previous.id : '');
      prevBtn.setAttribute('aria-label', '上一节' + (model.previous ? '：' + model.previous.title : ''));
    }
    var nextBtn = S.host.querySelector('[data-ccv-book-next]');
    if (nextBtn) {
      nextBtn.disabled = !model.next;
      nextBtn.setAttribute('data-ccv-read-node', model.next ? model.next.id : '');
      nextBtn.setAttribute('aria-label', '下一节' + (model.next ? '：' + model.next.title : ''));
    }
    var practiceTab = S.host.querySelector('[data-ccv-book-tab-practice]');
    if (practiceTab) {
      practiceTab.disabled = !model.practiceCount;
      practiceTab.innerHTML = '<span class="material-symbols-outlined" aria-hidden="true">quiz</span>' + esc(model.practiceCount ? '练习 ' + model.practiceCount + ' 题' : '暂无配题');
    }
    var favBtn = S.host.querySelector('[data-ccv-read-fav]');
    if (favBtn) {
      favBtn.disabled = !model.starAvailable;
      favBtn.classList.toggle('is-on', model.favOn);
      favBtn.setAttribute('aria-pressed', String(model.favOn));
      favBtn.innerHTML = '<span class="material-symbols-outlined" aria-hidden="true">' + (model.favOn ? 'bookmark' : 'bookmark_border') + '</span>' + (model.favOn ? '已收藏' : '收藏');
    }
    S.host.querySelectorAll('[data-ccv-corner="prev"]').forEach(function (c) {
      c.disabled = !model.previous;
      c.setAttribute('data-ccv-read-node', model.previous ? model.previous.id : '');
      var lbl = model.previous ? '上一节：' + model.previous.title + '（点击或拖拽翻页）' : '';
      c.setAttribute('aria-label', lbl);
      c.title = lbl;
    });
    S.host.querySelectorAll('[data-ccv-corner="next"]').forEach(function (c) {
      c.disabled = !model.next;
      c.setAttribute('data-ccv-read-node', model.next ? model.next.id : '');
      var lbl = model.next ? '下一节：' + model.next.title + '（点击或拖拽翻页）' : '';
      c.setAttribute('aria-label', lbl);
      c.title = lbl;
    });
    S.host.querySelectorAll('.ccv-reader__toc-chapter,.ccv-reader__toc-node').forEach(function (btn) {
      var active = btn.getAttribute('data-ccv-read-node') === S.readerNodeId;
      btn.classList.toggle('is-active', active);
      if (active) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });
  }
  function flipSpreadTo(nextDetail, dir) {
    if (!S.host) return false;
    var stage = S.host.querySelector('.ccv-book-stage');
    var inner = S.host.querySelector('[data-ccv-spread-inner]');
    var spread = S.host.querySelector('.ccv-spread');
    if (!stage || !inner || !spread) return false;
    stage.classList.remove('is-fetching');
    cancelSpreadFlip();

    var model = spreadModelFor(nextDetail);
    var newLeft = parsePageNode(model.leftHtml);
    var newRight = parsePageNode(model.rightHtml);
    bindSpreadPageActions(newLeft);
    bindSpreadPageActions(newRight);

    var oldLeft = spread.querySelector('.ccv-page--left');
    var oldRight = spread.querySelector('.ccv-page--right');
    var spine = spread.querySelector('.ccv-spread__spine');

    var reduced = root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var narrow = root.innerWidth <= 960;
    if (!dir || reduced || narrow || !oldLeft || !oldRight || typeof Element.prototype.animate !== 'function') {
      if (oldLeft) oldLeft.replaceWith(newLeft);
      if (oldRight) oldRight.replaceWith(newRight);
      updateSpreadChrome(model);
      applyReaderPrefs();
      return true;
    }

    // 4-strip cascading soft-paper 3D curl leaf (GPU-composited at 60fps)
    var oldPageEl = dir === 'next' ? oldRight : oldLeft;
    var newBackEl = dir === 'next' ? newLeft : newRight;
    var leafObj = buildCurlLeaf(dir, oldPageEl, newBackEl, spread);

    // Immediately swap the page revealed underneath the turning leaf
    if (dir === 'next') {
      oldRight.replaceWith(newRight);
    } else {
      oldLeft.replaceWith(newLeft);
    }

    inner.classList.add('is-flipping');
    inner.append(leafObj.castReveal, leafObj.castLand, leafObj.root);
    updateSpreadChrome(model);
    applyReaderPrefs();

    var committed = false;
    var runner = null;
    function cleanup() {
      if (committed) return;
      committed = true;
      if (runner) runner.cancel();
      leafObj.remove();
      inner.classList.remove('is-flipping');
      var curSpread = S.host && S.host.querySelector('.ccv-spread');
      if (curSpread) {
        if (dir === 'next') {
          var liveLeft = curSpread.querySelector('.ccv-page--left');
          if (liveLeft && liveLeft !== newLeft) liveLeft.replaceWith(newLeft);
        } else {
          var liveRight = curSpread.querySelector('.ccv-page--right');
          if (liveRight && liveRight !== newRight) liveRight.replaceWith(newRight);
        }
        if (spine && !spine.parentNode) curSpread.appendChild(spine);
        applyReaderPrefs();
      }
      if (S.readerFlipSession === session) S.readerFlipSession = null;
    }

    var session = { animations: [], cleanup: cleanup };
    runner = animateCurlProgress(leafObj, 0, 1, 560, cleanup);
    session.animations = [runner];
    S.readerFlipSession = session;
    return true;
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
      S.readerNodeId = fallback; S.readerDetail = S.readerCache[fallback] || null; S.readerError = ''; S.readerLoading = false;
      replaceUrl(courseUrl(S.courseId, '/read/' + encodeURIComponent(fallback)));
      renderCourse();
      return;
    }
    if (S.readerCache[id] && (!S.readerDetail || !S.readerDetail.node || S.readerDetail.node.id !== id)) {
      S.readerDetail = S.readerCache[id];
      S.readerLoading = false; S.readerError = '';
      renderCourse();
      prefetchAdjacentNodes(id);
      return;
    }
    if (S.readerDetail && S.readerDetail.node && S.readerDetail.node.id === id) {
      prefetchAdjacentNodes(id);
      return;
    }
    if (S.readerLoading) return;
    var token = S.token, courseId = S.courseId;
    S.readerLoading = true; S.readerError = '';
    api('/api/learning/space/catalog/nodes/' + encodeURIComponent(id)).then(function (value) {
      if (token !== S.token || !S.mounted || S.courseId !== courseId) return;
      S.readerCache[id] = value;
      if (S.tab !== 'read' || S.readerNodeId !== id) return;
      S.readerDetail = value; S.readerLoading = false; S.readerError = '';
      renderCourse();
      prefetchAdjacentNodes(id);
    }).catch(function (error) {
      if (token !== S.token || !S.mounted || S.tab !== 'read' || S.courseId !== courseId || S.readerNodeId !== id) return;
      S.readerLoading = false; S.readerError = error.message || '文章读取失败';
      renderCourse();
    });
  }
  function openReader(nodeId) {
    var node = nodeById()[nodeId];
    if (!node) { toast('该知识点不在当前课程图谱中。'); return; }
    if (S.tab === 'read' && S.readerNodeId === nodeId && S.readerDetail && S.readerDetail.node && S.readerDetail.node.id === nodeId) {
      if (S.readerDrawer) { S.readerDrawer = ''; renderCourse(); }
      return;
    }
    var inSpread = S.tab === 'read' && (S.readerMode || readReaderMode()) === 'spread' && S.host && !!S.host.querySelector('[data-ccv-spread-inner]');
    var prevId = S.tab === 'read' ? S.readerNodeId : '';
    if (S.tab && S.tab !== 'read') rememberBookBack('read');
    var dir = '';
    if (prevId && (S.readerMode || readReaderMode()) === 'spread') {
      var leaves = allLeafNodes();
      var fromIdx = -1, toIdx = -1;
      for (var i = 0; i < leaves.length; i += 1) {
        if (leaves[i].id === prevId) fromIdx = i;
        if (leaves[i].id === nodeId) toIdx = i;
      }
      if (fromIdx >= 0 && toIdx >= 0 && fromIdx !== toIdx) dir = toIdx > fromIdx ? 'next' : 'prev';
    }
    closeNodeModal(true);
    S.tab = 'read'; S.readerNodeId = nodeId; S.readerError = '';
    S.readerDrawer = ''; S.readerSources = null; S.readerSourcesLoading = false; S.readerSourcesNodeId = '';
    S.currentQuestionId = ''; S.attempt = null; S.questionDetail = null; S.questionError = ''; S.submitError = '';
    replaceUrl(courseUrl(S.courseId, '/read/' + encodeURIComponent(nodeId)));
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: 'read', chapterTitle: node.level === 0 ? node.title : chapterTitleOf(nodeId), nodeTitle: node.title, node: nodeId });

    // Instant zero-flash flip when already inside the spread book and target is cached!
    if (inSpread && S.readerCache[nodeId]) {
      S.readerDetail = S.readerCache[nodeId];
      S.readerLoading = false;
      flipSpreadTo(S.readerDetail, dir);
      prefetchAdjacentNodes(nodeId);
      return;
    }

    // Keep the current spread visible with a tiny status pill while fetching an uncached node!
    if (inSpread) {
      var stage = S.host.querySelector('.ccv-book-stage');
      if (stage) stage.classList.add('is-fetching');
      var token = S.token, courseId = S.courseId;
      S.readerLoading = true;
      api('/api/learning/space/catalog/nodes/' + encodeURIComponent(nodeId)).then(function (value) {
        if (token !== S.token || !S.mounted || S.courseId !== courseId) return;
        S.readerCache[nodeId] = value;
        if (S.tab !== 'read' || S.readerNodeId !== nodeId) return;
        S.readerDetail = value; S.readerLoading = false; S.readerError = '';
        if (!flipSpreadTo(value, dir)) renderCourse();
        prefetchAdjacentNodes(nodeId);
      }).catch(function (error) {
        if (token !== S.token || !S.mounted || S.tab !== 'read' || S.courseId !== courseId || S.readerNodeId !== nodeId) return;
        S.readerLoading = false;
        if (stage) stage.classList.remove('is-fetching');
        toast('章节读取失败：' + (error.message || '请稍后重试'));
      });
      return;
    }

    S.readerDetail = S.readerCache[nodeId] || null;
    S.readerLoading = false;
    S.readerTurnDir = ''; S.readerTurnPending = dir;
    if (S.readerTurnTimer) { clearTimeout(S.readerTurnTimer); S.readerTurnTimer = 0; }
    if (shelfSearchTimer) { clearTimeout(shelfSearchTimer); shelfSearchTimer = 0; }
    shelfRenderedIds = '';
    renderCourse();
  }
  function clearBookHeaderControls() {
    var slot = document.querySelector('[data-book-header-controls]');
    if (slot) slot.innerHTML = '';
  }
  function bookBackKey(destTab) {
    return 'xueya-book-back:' + (S.courseId || '') + ':' + (destTab || '');
  }
  function rememberBookBack(destTab) {
    if (!root.XueyaBookPage || !S.courseId || !destTab) return;
    var labelMap = { overview: '返回课程', read: '返回阅读', graph: '返回星轨', practice: '返回练习' };
    var label = labelMap[S.tab] || '返回课程';
    var href = root.location.href;
    if (S.tab === 'overview') href = bookUrl(S.courseId, '');
    try {
      sessionStorage.setItem(bookBackKey(destTab), JSON.stringify({ label: label, href: href }));
    } catch (e) {}
  }
  function clearBookBackLink() {
    var link = document.querySelector('[data-book-back]');
    if (!link) return;
    link.textContent = '返回书架';
    link.setAttribute('href', './#space/learn');
  }
  function syncBookBackLink() {
    var link = document.querySelector('[data-book-back]');
    if (!link || !root.XueyaBookPage) return;
    if (!S.courseId || !S.tab || S.tab === 'overview') {
      clearBookBackLink();
      return;
    }
    var defaultHref = bookUrl(S.courseId, '');
    var label = '返回课程';
    var href = defaultHref;
    try {
      var saved = JSON.parse(sessionStorage.getItem(bookBackKey(S.tab)) || 'null');
      if (saved && saved.href && saved.label) {
        // Avoid looping back to the same tab we are already on
        var curHash = (root.location.hash || '').split('/');
        var savedHash = '';
        try { savedHash = (new URL(saved.href, root.location.href).hash || '').split('/')[3] || 'overview'; } catch (e) {}
        if (savedHash !== (curHash[3] || 'overview')) {
          label = saved.label;
          href = saved.href;
        }
      }
    } catch (e) {}
    link.textContent = label;
    link.setAttribute('href', href);
  }
  function syncBookHeaderTitle() {
    var titleEl = document.querySelector('[data-book-title]');
    if (!titleEl || !S.course) return;
    var node = S.tab === 'read' && S.readerDetail && S.readerDetail.node;
    var chapterTitle = node ? (node.level === 0 ? node.title : chapterTitleOf(node.id)) : '';
    titleEl.textContent = (S.course.name || '课程') + (chapterTitle && chapterTitle !== S.course.name ? ' · ' + chapterTitle : '');
  }
  function syncBookHeaderControls() {
    var slot = document.querySelector('[data-book-header-controls]');
    if (!slot) return;
    var mode = S.readerMode || readReaderMode();
    if (S.tab !== 'read' || mode !== 'spread' || !S.readerDetail || !S.readerDetail.node) {
      slot.innerHTML = '';
      return;
    }
    var paper = effectiveReaderPaper();
    slot.innerHTML = readerSegsMarkup('spread', paper);
    bindReaderSegs(slot);
  }
  function bindReader() {
    detachReaderKeydown();
    if (!S.host) return;
    if (S.tab !== 'read') { clearBookHeaderControls(); return; }
    syncBookHeaderTitle();
    syncBookHeaderControls();
    S.host.querySelectorAll('[data-ccv-read-node]').forEach(function (button) {
      if (button.hasAttribute('data-ccv-corner')) return;
      button.onclick = function () { var target = button.getAttribute('data-ccv-read-node'); if (target) openReader(target); };
    });
    bindSpreadCorners();
    bindReaderSegs(S.host);
    S.host.querySelectorAll('[data-ccv-read-drawer]').forEach(function (button) {
      button.onclick = function () {
        var target = button.getAttribute('data-ccv-read-drawer') || '';
        S.readerDrawer = S.readerDrawer === target ? '' : target;
        if (S.readerDrawer === 'refs' && S.readerDetail && S.readerDetail.node) {
          loadReaderSources(S.readerDetail.node.id);
        } else {
          renderCourse();
        }
      };
    });
    S.host.querySelectorAll('[data-ccv-drawer-close]').forEach(function (el) {
      el.onclick = function () { S.readerDrawer = ''; renderCourse(); };
    });
    var favButton = S.host.querySelector('[data-ccv-read-fav]');
    if (favButton) favButton.onclick = function () { toggleReaderFavorite(); };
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
    var practiceButton = S.host.querySelectorAll('[data-ccv-read-practice]');
    practiceButton.forEach(function (btn) {
      btn.onclick = function () { triggerReaderPractice(); };
    });
    S.readerKeydown = function (event) {
      if (!S.mounted || S.tab !== 'read' || S.nodeModal) return;
      var tag = event.target && event.target.tagName ? event.target.tagName.toLowerCase() : '';
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || (event.target && event.target.isContentEditable)) return;
      if (event.key === 'Escape' && S.readerDrawer) {
        event.preventDefault();
        S.readerDrawer = '';
        renderCourse();
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if ((S.readerMode || readReaderMode()) !== 'spread') return;
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        var leaves = allLeafNodes();
        var current = S.readerNodeId;
        var idx = -1;
        for (var i = 0; i < leaves.length; i += 1) { if (leaves[i].id === current) { idx = i; break; } }
        var target = event.key === 'ArrowLeft' ? (idx > 0 ? leaves[idx - 1] : null) : (idx >= 0 && idx < leaves.length - 1 ? leaves[idx + 1] : null);
        if (target) {
          event.preventDefault();
          openReader(target.id);
        }
      }
    };
    document.addEventListener('keydown', S.readerKeydown);
    applyReaderPrefs();
  }

  function courseHeadMarkup() {
    var course = S.course || {};
    if (S.tab === 'overview') {
      var stats = courseProgressStats();
      var pal = books && typeof books.palette === 'function' ? books.palette(course) : {};
      var subtitle = pal.english || course.category || '';
      var rec = recommendNode();
      var leaves = allLeafNodes();
      var firstLeaf = leaves[0];
      var readNodeId = (rec && rec.node && rec.node.id) || (firstLeaf && firstLeaf.id) || '';
      var readSuffix = readNodeId ? '/read/' + encodeURIComponent(readNodeId) : '/read';
      var accuracyText = stats.accuracy == null ? '—' : stats.accuracy + '%';
      var masteredCnt = 0, learningCnt = 0, weakCnt = 0;
      leaves.forEach(function (n) {
        var st = nodeStatus(n.id);
        if (st === 'mastered') masteredCnt += 1;
        else if (st === 'weak') weakCnt += 1;
        else if (st === 'learning') learningCnt += 1;
      });
      var totalNodes = leaves.length || stats.nodeTotal || 0;
      var ringR = 40;
      var ringC = 2 * Math.PI * ringR;
      var mLen = totalNodes > 0 ? (masteredCnt / totalNodes) * ringC : 0;
      var lLen = totalNodes > 0 ? (learningCnt / totalNodes) * ringC : 0;
      var wLen = totalNodes > 0 ? (weakCnt / totalNodes) * ringC : 0;
      var mOff = 0;
      var lOff = -mLen;
      var wOff = -(mLen + lLen);
      var masteredPct = totalNodes > 0 ? Math.round((masteredCnt / totalNodes) * 100) : 0;
      var ringTip = '已掌握：该知识点全部配题最新一次均满分&#10;学习中：已做题均满分但尚未做完（含待批改）&#10;待巩固：至少有 1 道题最新一次未满分';
      var ringSvg = '<div class="ccv-hero-ring-box" title="' + ringTip + '">' +
        '<svg class="ccv-hero-ring" width="96" height="96" viewBox="0 0 96 96" role="img" aria-label="知识点分布：掌握 ' + masteredCnt + '，学习中 ' + learningCnt + '，待巩固 ' + weakCnt + '，共 ' + totalNodes + '">' +
          '<circle class="ccv-hero-ring__track" cx="48" cy="48" r="' + ringR + '" fill="none" stroke-width="8"/>' +
          (mLen > 0 ? '<circle cx="48" cy="48" r="' + ringR + '" fill="none" stroke="#34d399" stroke-width="8" stroke-dasharray="' + mLen.toFixed(2) + ' ' + ringC.toFixed(2) + '" stroke-dashoffset="' + mOff.toFixed(2) + '" transform="rotate(-90 48 48)"/>' : '') +
          (lLen > 0 ? '<circle cx="48" cy="48" r="' + ringR + '" fill="none" stroke="#a5b4fc" stroke-width="8" stroke-dasharray="' + lLen.toFixed(2) + ' ' + ringC.toFixed(2) + '" stroke-dashoffset="' + lOff.toFixed(2) + '" transform="rotate(-90 48 48)"/>' : '') +
          (wLen > 0 ? '<circle cx="48" cy="48" r="' + ringR + '" fill="none" stroke="#f59e0b" stroke-width="8" stroke-dasharray="' + wLen.toFixed(2) + ' ' + ringC.toFixed(2) + '" stroke-dashoffset="' + wOff.toFixed(2) + '" transform="rotate(-90 48 48)"/>' : '') +
        '</svg>' +
        '<div class="ccv-hero-ring__center" aria-hidden="true">' +
          '<strong>' + masteredPct + '%</strong>' +
          '<span>已掌握</span>' +
        '</div>' +
      '</div>';
      return '<header class="ccv-hero-compact">' +
        '<div class="ccv-hero-compact__main">' +
          coverMarkup(course, 'ccv-hero-compact__cover') +
          '<div class="ccv-hero-compact__info">' +
            '<h1 class="ccv-hero-compact__title">' + esc(course.name || '课程') + '</h1>' +
            (subtitle ? '<p class="ccv-hero-compact__sub">' + esc(subtitle) + '</p>' : '') +
            '<div class="ccv-hero-compact__actions" role="group" aria-label="课程学习入口">' +
              '<a class="ccv-hero-compact__btn is-primary" data-ccv-book-read href="' + esc(bookUrl(S.courseId, readSuffix)) + '">' +
                '<span class="material-symbols-outlined" aria-hidden="true">menu_book</span><span>翻书阅读</span>' +
              '</a>' +
              '<a class="ccv-hero-compact__btn is-secondary" data-ccv-book-practice href="' + esc(bookUrl(S.courseId, '/practice')) + '">' +
                '<span class="material-symbols-outlined" aria-hidden="true">quiz</span><span>题目练习</span>' +
              '</a>' +
            '</div>' +
            '<div class="ccv-hero-compact__progress">' +
              '<div class="ccv-hero-compact__progress-meta">' +
                '<span class="ccv-hero-compact__pct">' + stats.percent + '%</span>' +
                '<span class="ccv-hero-compact__plabel">课程学习进度</span>' +
                '<span class="ccv-hero-compact__pcount">' + stats.attempted + ' / ' + stats.questionCount + ' 道题</span>' +
              '</div>' +
              '<span class="ccv-bar ccv-hero-compact__bar" role="img" aria-label="课程学习进度 ' + stats.percent + '%"><i style="width:' + stats.percent + '%"></i></span>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="ccv-hero-compact__divider" aria-hidden="true"></div>' +
        '<div class="ccv-hero-compact__stats">' +
          '<span class="ccv-hero-compact__stats-title">学习概览</span>' +
          '<div class="ccv-hero-compact__overview-row">' +
            '<div class="ccv-hero-compact__ring-wrap">' +
              ringSvg +
              '<div class="ccv-hero-compact__ring-meta">' +
                '<strong>' + masteredCnt + ' / ' + totalNodes + '</strong>' +
                '<small>已掌握知识点</small>' +
                '<div class="ccv-hero-compact__legend">' +
                  '<span><i style="background:#34d399"></i>掌握 ' + masteredCnt + '</span>' +
                  '<span><i style="background:#a5b4fc"></i>学习中 ' + learningCnt + '</span>' +
                  '<span><i style="background:#f59e0b"></i>待巩固 ' + weakCnt + '</span>' +
                '</div>' +
              '</div>' +
            '</div>' +
            '<div class="ccv-hero-compact__metric ccv-hero-compact__metric--accuracy"><strong>' + accuracyText + '</strong><small>练习正确率</small></div>' +
          '</div>' +
        '</div>' +
      '</header>';
    }
    var titles = { graph: ['知识星轨', '逐层展开，定位知识点与学习资源；掌握状态来自真实作答记录。'], practice: ['题目练习', '按章节与知识点精确练习；提交后由服务端记录真实作答。'] };
    var info = titles[S.tab] || titles.graph;
    var quote = S.tab === 'practice'
      ? '<blockquote class="ccv-practice-quote" lang="en">“What feels difficult today becomes familiar with practice.”</blockquote>' : '';
    return '<header class="ccv-course-head"><div><p class="ccv-eyebrow">' + esc(course.name || '课程') + '</p>' +
      '<h1 class="ccv-title">' + esc(info[0]) + '</h1><p class="ccv-sub">' + esc(info[1]) + '</p></div>' + quote + '</header>';
  }
  function bookActionsMarkup() {
    if (S.tab !== 'overview') return '';
    var arrow = '<span class="material-symbols-outlined ccv-hero-arrow" aria-hidden="true">arrow_outward</span>';
    var rec = recommendNode();
    var firstLeaf = allLeafNodes()[0];
    var readNodeId = (rec && rec.node && rec.node.id) || (firstLeaf && firstLeaf.id) || '';
    var readSuffix = readNodeId ? '/read/' + encodeURIComponent(readNodeId) : '/read';
    return '<nav class="ccv-hero-actions" aria-label="课程学习入口">' +
      '<a class="ccv-glass-action ccv-hero-link" data-ccv-book-read href="' + esc(bookUrl(S.courseId, readSuffix)) + '"><span class="material-symbols-outlined" aria-hidden="true">menu_book</span>' + arrow + '<span>翻书阅读</span></a>' +
      '<a class="ccv-glass-action ccv-hero-link" data-ccv-book-practice href="' + esc(bookUrl(S.courseId, '/practice')) + '"><span class="material-symbols-outlined" aria-hidden="true">quiz</span>' + arrow + '<span>题目练习</span></a></nav>';
  }
  function renderCourse() {
    clearPracticeEffects();
    if (!S.host) return;
    var crumbs;
    if (S.courseLoading || !S.course) {
      crumbs = '<div class="ccv-root"><p class="ccv-breadcrumb"><a href="#space/learn">课程书架</a></p>';
      S.host.innerHTML = crumbs + (S.courseError ? unifiedError('课程内容读取失败', S.courseError, 'data-ccv-retry-course', '#space/learn') : skeletonState('course', '正在读取课程内容')) + '</div>';
      bindCourse();
      return;
    }
    var shelfUrl = root.XueyaBookPage ? './#space/learn' : '#space/learn';
    var practiceFromBank = S.tab === 'practice' && !root.XueyaBookPage;
    var parentUrl = practiceFromBank ? shelfUrl + '/bank' : shelfUrl;
    var parentLabel = practiceFromBank ? '课程题库' : '课程书架';
    var crumb = S.tab === 'overview' ? (root.XueyaBookPage ? '' : '<p class="ccv-breadcrumb"><a href="' + shelfUrl + '">← 返回课程书架</a></p>') : '<p class="ccv-breadcrumb"><a href="' + parentUrl + '">' + parentLabel + '</a><span aria-hidden="true">/</span><a href="' + esc(bookUrl(S.courseId, '')) + '">' + esc(S.course.name || '课程') + '</a><span aria-hidden="true">/</span><span>' + esc({ graph: '知识星轨', practice: '题目练习', read: '阅读' }[S.tab] || '') + '</span></p>';
    var tabBody;
    if (S.tab === 'read') tabBody = readerMarkup();
    else if (S.tab === 'graph') tabBody = graphTabMarkup();
    else if (S.tab === 'practice') tabBody = practiceTabMarkup();
    else tabBody = overviewMarkup();
    S.host.innerHTML = '<div class="ccv-root">' + crumb + (S.tab === 'read' ? '' : courseHeadMarkup()) + '<div class="ccv-tabpanel">' + tabBody + '</div></div>';
    syncBookHeaderTitle();
    syncBookBackLink();
    bindCourse();
    afterRender();
  }
  function bindCourse() {
    if (!S.host) return;
    var retry = S.host.querySelector('[data-ccv-retry-course]');
    if (retry) retry.onclick = function () { loadCourse(); };
    S.host.querySelectorAll('[data-ccv-goto-graph]').forEach(function (graphButton) { graphButton.onclick = function () { switchTab('graph'); }; });
    S.host.querySelectorAll('[data-ccv-book-read]').forEach(function (link) { link.addEventListener('click', function () { rememberBookBack('read'); }); });
    S.host.querySelectorAll('[data-ccv-overview-view]').forEach(function (button) {
      button.onclick = function () {
        var next = button.getAttribute('data-ccv-overview-view') || 'list';
        if (next === S.overviewView) return;
        S.overviewView = next;
        var toggle = button.closest('[data-ccv-view-toggle]');
        if (toggle) {
          toggle.querySelectorAll('[data-ccv-overview-view]').forEach(function (btn) {
            var active = btn === button;
            btn.classList.toggle('is-active', active);
            btn.setAttribute('aria-pressed', String(active));
          });
          syncViewToggleGooey(toggle, false);
        }
        var grid = S.host.querySelector('[data-ccv-overview-grid]');
        var body = S.host.querySelector('[data-ccv-overview-body]');
        var heading = S.host.querySelector('[data-ccv-overview-heading]');
        if (!grid || !body) { renderCourse(); return; }
        if (next === 'graph') {
          grid.classList.add('is-graph');
          if (heading) heading.textContent = '知识星轨';
          body.innerHTML = '<div class="ccv-graph-host ccv-graph-host--inline" data-ccv-graph-host>' + loadingState('正在加载知识星轨…') + '</div>';
          mountGraph(true);
        } else {
          destroyStarMap();
          grid.classList.remove('is-graph');
          if (heading) heading.textContent = '章节清单';
          body.innerHTML = S._overviewChaptersHtml || '';
          bindChapterListActions(body);
        }
      };
    });
    S.host.querySelectorAll('[data-ccv-view-toggle]').forEach(function (toggle) {
      syncViewToggleGooey(toggle, true);
    });
    S.host.querySelectorAll('[data-ccv-book-practice]').forEach(function (link) { link.addEventListener('click', function () { rememberBookBack('practice'); }); });
    S.host.querySelectorAll('[data-ccv-continue-learn]').forEach(function (continueButton) { continueButton.onclick = function () {
      var recommendation = recommendNode();
      if (root.XueyaBookPage) {
        rememberBookBack('graph');
        var suffix = recommendation && recommendation.node ? '/graph/' + encodeURIComponent(recommendation.node.id) : '/graph';
        root.location.href = bookUrl(S.courseId, suffix);
        return;
      }
      if (recommendation && recommendation.node) { S.tab = 'graph'; S.focusNodeRequest = recommendation.node.id; replaceUrl(courseUrl(S.courseId, '/graph/' + encodeURIComponent(recommendation.node.id))); renderCourse(); }
      else switchTab('graph');
    }; });
    S.host.querySelectorAll('[data-ccv-node]').forEach(function (button) {
      button.onclick = function (event) { event.preventDefault(); openNodeModal(button.dataset.ccvNode, button); };
    });
    bindChapterListActions(S.host);
    var sheet = S.host.querySelector('[data-ccv-retry-materials]');
    if (sheet) sheet.onclick = function () { loadMaterials(); };
    if (S.tab === 'practice') bindPractice();
    if (S.tab === 'read') bindReader();
    else { clearBookHeaderControls(); detachReaderKeydown(); cancelSpreadFlip(); }
  }
  function switchTab(tab, options) {
    if (root.XueyaBookPage && (tab === 'graph' || tab === 'practice')) {
      rememberBookBack(tab);
      root.location.href = bookUrl(S.courseId, '/' + tab);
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
    if (S.tab === 'graph' || (S.tab === 'overview' && S.overviewView === 'graph')) mountGraph();
    if (S.tab === 'practice') { ensureQuestions(); if (S.currentQuestionId && !currentQuestion()) loadQuestionDetail(); }
    if (S.tab === 'read') { ensureQuestions(); loadReaderNode(); }
    if (S.tab === 'overview') loadProgrammingIfNeeded();
  }

  /* --------------------------------------------------------------- overview */
  function statCard(label, value, detail, extra) {
    return '<div class="ccv-stat">' + (extra ? '<span class="material-symbols-outlined ccv-stat__icon" aria-hidden="true">' + extra + '</span>' : '') +
      '<small>' + esc(label) + '</small><strong>' + value + '</strong>' + (detail ? '<span>' + detail + '</span>' : '') + '</div>';
  }
  function bindChapterListActions(scope) {
    if (!scope) return;
    scope.querySelectorAll('[data-ccv-toc-read]').forEach(function (el) {
      el.onclick = function (event) {
        event.preventDefault();
        event.stopPropagation();
        var nodeId = el.getAttribute('data-ccv-toc-read');
        if (nodeId) openReader(nodeId);
      };
    });
    scope.querySelectorAll('[data-ccv-toc-practice]').forEach(function (el) {
      el.onclick = function (event) {
        event.preventDefault();
        event.stopPropagation();
        if (el.disabled) return;
        var nodeId = el.getAttribute('data-ccv-toc-practice');
        if (!nodeId) return;
        ensureQuestions().then(function () {
          var list = (S.questions || []).filter(function (q) { return q.nodeId === nodeId; });
          if (!list.length) { toast('该知识点暂无已发布配题。'); return; }
          openPractice(nodeId, list[0].id);
        });
      };
    });
    scope.querySelectorAll('.ccv-toc-row[data-ccv-toc-node]').forEach(function (row) {
      row.onclick = function (event) {
        if (event.target.closest('button')) return;
        var nodeId = row.getAttribute('data-ccv-toc-node');
        if (nodeId) openReader(nodeId);
      };
    });
  }
  function syncViewToggleGooey(toggle, instant) {
    if (!toggle) return;
    var active = toggle.querySelector('.ccv-view-toggle__btn.is-active');
    if (!active || !active.offsetWidth) return;
    var x = active.offsetLeft, y = active.offsetTop, w = active.offsetWidth, h = active.offsetHeight;
    var blobs = toggle.querySelectorAll('.ccv-view-toggle__gooey .gooey-blob');
    var place = function () {
      blobs.forEach(function (el) {
        el.style.width = w + 'px';
        el.style.height = h + 'px';
        el.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)';
      });
    };
    if (instant) {
      toggle.classList.add('is-instant');
      toggle.classList.remove('is-moving');
      place();
      void toggle.offsetWidth;
      toggle.classList.remove('is-instant');
      return;
    }
    toggle.classList.add('is-moving');
    place();
    clearTimeout(toggle._gooeyTimer);
    toggle._gooeyTimer = setTimeout(function () { toggle.classList.remove('is-moving'); }, 520);
  }
  function overviewMarkup() {
    var recommendation = recommendNode();
    var weak = weakNodes();
    var chapters = chapterList();
    var totalQuestions = 0;
    var chapterHtml = chapters.map(function (chapter, index) {
      var chNo = index + 1;
      var children = childNodes(chapter.id);
      var answered = children.reduce(function (sum, node) { return sum + nodeStats(node.id).attempted; }, 0);
      var total = children.reduce(function (sum, node) { return sum + nodeStats(node.id).questionCount; }, 0);
      totalQuestions += total;
      var pct = percent(answered, total);
      var nodeRows = children.map(function (node, kIdx) {
        var status = nodeStatus(node.id);
        var stats2 = nodeStats(node.id);
        var hasQuestions = stats2.questionCount > 0;
        var qText = hasQuestions ? ('练习 ' + stats2.questionCount + ' 题') : '暂无配题';
        return '<li class="ccv-toc-item">' +
          '<div class="ccv-toc-row" data-ccv-toc-node="' + esc(node.id) + '">' +
            '<span class="ccv-toc-node ccv-toc-node--' + esc(status) + '" aria-hidden="true">' + (status === 'mastered' ? '✓' : status === 'weak' ? '!' : '') + '</span>' +
            '<span class="ccv-toc-num">' + chNo + '.' + (kIdx + 1) + '</span>' +
            '<button type="button" class="ccv-toc-title" data-ccv-toc-read="' + esc(node.id) + '" title="进入阅读页：' + esc(node.title) + '">' + esc(node.title) + '</button>' +
            '<span class="ccv-toc-actions">' +
              '<button type="button" class="ccv-toc-btn ccv-toc-btn--read" data-ccv-toc-read="' + esc(node.id) + '">进入阅读页</button>' +
              '<button type="button" class="ccv-toc-btn ccv-toc-btn--practice" data-ccv-toc-practice="' + esc(node.id) + '"' + (hasQuestions ? '' : ' disabled title="暂无已发布配题"') + '>开始针对练习</button>' +
            '</span>' +
            '<span class="ccv-toc-pill ccv-toc-pill--' + esc(status) + '">' + esc(SUMMARY_STATUS[status] || '未学习') + '</span>' +
            '<span class="ccv-toc-count">' + esc(qText) + '</span>' +
          '</div></li>';
      }).join('');
      return '<li class="ccv-chapter-row"><details ' + (index === 0 ? 'open' : '') + ' data-ccv-chapter-details="' + esc(chapter.id) + '">' +
        '<summary class="ccv-chapter-row__summary">' +
          '<span class="material-symbols-outlined ccv-chapter-row__tri" aria-hidden="true">arrow_right</span>' +
          '<span class="ccv-chapter-row__label">第' + chNo + '章</span>' +
          '<strong class="ccv-chapter-row__name">' + esc(chapter.title) + '</strong>' +
          '<span class="ccv-chapter-row__right">' +
            '<span class="ccv-bar ccv-chapter-row__bar" role="img" aria-label="本章已作答进度 ' + pct + '%"><i style="width:' + pct + '%"></i></span>' +
            '<span class="ccv-chapter-row__meta">' + children.length + ' 节 · ' + total + ' 题</span>' +
          '</span>' +
          '<span class="material-symbols-outlined ccv-chapter-row__chevron" aria-hidden="true">expand_more</span>' +
        '</summary>' +
        (nodeRows ? '<ol class="ccv-toc-list">' + nodeRows + '</ol>' : '<p class="ccv-toc-empty">本章暂无知识点</p>') +
      '</details></li>';
    }).join('');
    var continueCard = recommendation
      ? '<section class="ccv-panel ccv-panel--continue">' +
          '<div class="ccv-continue-card__head"><h2>继续学习</h2>' + statusChip(recommendation.status) + '</div>' +
          '<div class="ccv-continue-card__body">' +
            '<span class="ccv-continue-card__chapter">' + esc(recommendation.chapter.title) + '</span>' +
            '<strong class="ccv-continue-card__node">' + esc(recommendation.node.title) + '</strong>' +
          '</div>' +
          '<button type="button" class="ccv-btn ccv-btn--primary ccv-continue-card__btn" data-ccv-continue-learn>继续学习 →</button>' +
        '</section>'
      : '<section class="ccv-panel ccv-panel--continue">' +
          '<div class="ccv-continue-card__head"><h2>继续学习</h2></div>' +
          '<div class="ccv-continue-card__body"><strong class="ccv-continue-card__node">全部已发布配题均已掌握</strong></div>' +
          '<button type="button" class="ccv-btn ccv-continue-card__btn" data-ccv-goto-graph>打开知识星轨</button>' +
        '</section>';
    var weakHtml = weak.length ? weak.slice(0, 8).map(function (node) {
      return '<button type="button" class="ccv-weak-row" data-ccv-toc-practice="' + esc(node.id) + '"><span>' + esc(node.title) + '</span><small>' + esc(chapterTitleOf(node.id)) + ' · 待巩固</small></button>';
    }).join('') : '<p class="ccv-muted">暂无待巩固知识点。</p>';
    var chaptersListHtml = chapterHtml ? '<ol class="ccv-chapters">' + chapterHtml + '</ol>' : emptyState('课程内容准备中', '该课程暂无已发布的章节与知识点。');
    S._overviewChaptersHtml = chaptersListHtml;
    var isGraph = S.overviewView === 'graph';
    var panelBodyHtml = isGraph
      ? '<div class="ccv-graph-host ccv-graph-host--inline" data-ccv-graph-host>' + loadingState('正在加载知识星轨…') + '</div>'
      : chaptersListHtml;
    return '<div class="ccv-overview-grid' + (isGraph ? ' is-graph' : '') + '" data-ccv-overview-grid><section class="ccv-panel"><div class="ccv-panel__head"><h2 data-ccv-overview-heading>' + (isGraph ? '知识星轨' : '章节清单') + '</h2>' +
      '<div class="ccv-panel__head-right">' +
      (chapters.length ? '<span class="ccv-muted">' + chapters.length + ' 章 · ' + totalQuestions + ' 题</span>' : '') +
      '<div class="ccv-view-toggle" data-ccv-view-toggle role="group" aria-label="知识结构视图">' +
        '<svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden;pointer-events:none" aria-hidden="true" focusable="false"><defs><filter id="xueya-ccv-vt-gooey" x="-25%" y="-60%" width="150%" height="220%"><feGaussianBlur in="SourceGraphic" stdDeviation="3.8" result="blur"></feGaussianBlur><feColorMatrix in="blur" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="goo"></feColorMatrix><feComposite in="SourceGraphic" in2="goo" operator="atop"></feComposite></filter></defs></svg>' +
        '<span class="ccv-view-toggle__shadow" aria-hidden="true"><span class="ccv-view-toggle__gooey"><span class="gooey-blob is-lead"></span><span class="gooey-blob is-trail"></span></span></span>' +
        '<button type="button" class="ccv-view-toggle__btn' + (!isGraph ? ' is-active' : '') + '" data-ccv-overview-view="list" aria-pressed="' + (!isGraph) + '">列表</button>' +
        '<button type="button" class="ccv-view-toggle__btn' + (isGraph ? ' is-active' : '') + '" data-ccv-overview-view="graph" aria-pressed="' + isGraph + '">星轨</button>' +
      '</div></div></div>' +
      '<div data-ccv-overview-body>' + panelBodyHtml + '</div></section>' +
      '<aside class="ccv-aside">' + continueCard +
      '<section class="ccv-panel ccv-panel--weak"><h2>待巩固</h2>' + weakHtml + '</section></aside></div>' +
      (S.legacyProgress ? '<p class="ccv-footnote">你正在访问旧路由“学情与错题”，内容已合并到课程概览。</p>' : '');
  }

  /* ----------------------------------------------------------- graph tab */
  function graphTabMarkup() {
    return '<section class="ccv-graph-wrap"><div class="ccv-graph-host" data-ccv-graph-host>' + loadingState('正在加载知识星轨…') + '</div>' +
      '<p class="ccv-hint">星轨初始只显示课程根节点与一级章；点击章节逐层展开，点击知识点打开宽详情弹窗（不挤压画布）。掌握状态来自真实作答，★ 为本人真实收藏；408 四门课程可开启“索引考频”（仅已核验真题索引元数据，非官方大纲）；考纲范围数据未接入时显示明确空态。</p></section>';
  }
  function mountGraph(autoScroll) {
    var showGraph = S.tab === 'graph' || (S.tab === 'overview' && S.overviewView === 'graph');
    if (!S.host || !showGraph || !S.graph) return;
    var host = S.host.querySelector('[data-ccv-graph-host]');
    if (!host) return;
    destroyStarMap();
    ensureStarMapAssets().then(function () {
      var stillShowing = S.tab === 'graph' || (S.tab === 'overview' && S.overviewView === 'graph');
      if (!S.mounted || !stillShowing || !S.host || !host.isConnected) return;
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
      if (autoScroll && S.tab === 'overview' && S.overviewView === 'graph') {
        var grid = S.host.querySelector('[data-ccv-overview-grid]');
        if (grid) {
          var behavior = (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) ? 'auto' : 'smooth';
          setTimeout(function () {
            if (!grid.isConnected || S.overviewView !== 'graph') return;
            var header = document.querySelector('.book-header');
            var headerOffset = header && getComputedStyle(header).position === 'sticky' || (header && getComputedStyle(header).position === 'fixed') ? header.offsetHeight : 0;
            var top = grid.getBoundingClientRect().top + window.scrollY - headerOffset - 12;
            window.scrollTo({ top: Math.max(0, top), behavior: behavior });
          }, 80);
        }
      }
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
    var raw = String(question.difficulty || '').trim();
    return DIFFICULTY_LABELS[raw.toLowerCase()] || raw || '难度未标注';
  }
  function typeBadge(question) {
    return '<span class="ccv-badge" data-ccv-type="' + esc(question.type) + '">' + esc(questionTypeLabel(question)) + '</span>';
  }
  function practiceTreeMarkup() {
    var counts = {}, answeredByNode = {}, attemptedMap = attemptMap(), done = 0;
    var questions = S.questions || [];
    questions.forEach(function (question) {
      var id = question.nodeId;
      counts[id] = (counts[id] || 0) + 1;
      if (attemptedMap[question.id]) {
        answeredByNode[id] = (answeredByNode[id] || 0) + 1;
        done++;
      }
    });
    var current = S.currentQuestionId && practiceQuestionRow(S.currentQuestionId);
    var activeNode = S.nodeFilter || (current && current.nodeId);
    var openChapter = S.chapterFilter || (current && questionChapterId(current));
    var chapterRows = chapterList().map(function (chapter, index) {
      var children = childNodes(chapter.id);
      var total = children.reduce(function (sum, node) { return sum + (counts[node.id] || 0); }, counts[chapter.id] || 0);
      var selected = openChapter === chapter.id;
      var panelId = 'ccv-points-' + chapter.id;
      var rows = children.map(function (node) {
        var qCount = counts[node.id] || 0;
        var answered = answeredByNode[node.id] || 0;
        var status = !answered ? 'idle' : answered === qCount ? 'done' : 'partial';
        var active = activeNode === node.id;
        return '<button type="button" class="ccv-tree-node' + (active ? ' is-active' : '') + '" data-ccv-filter-node="' + esc(node.id) + '" aria-current="' + active + '"' + (qCount ? '' : ' disabled aria-disabled="true"') + '>' +
          '<span class="ccv-tree-node__dot ccv-tree-node__dot--' + status + '" aria-hidden="true"></span>' +
          '<span class="ccv-tree-node__name">' + esc(node.title) + '</span>' +
          '<small>' + (qCount ? answered + '/' + qCount : '无配题') + '</small></button>';
      }).join('');
      return '<div class="ccv-tree-chapter' + (selected ? ' is-open' : '') + '">' +
        '<button type="button" class="ccv-tree-item' + (selected && !S.nodeFilter ? ' is-active' : '') + '" data-ccv-filter-chapter="' + esc(chapter.id) + '"' +
        (total > 0 ? ' aria-expanded="' + selected + '" aria-controls="' + esc(panelId) + '"' : '') + '>' +
        '<span class="ccv-tree-number">' + String(index + 1).padStart(2, '0') + '</span>' +
        '<span class="ccv-tree-item__label">' + esc(chapter.title) + '</span><small>' + total + ' 题</small>' +
        (total > 0 ? '<span class="material-symbols-outlined ccv-tree-item__chevron" aria-hidden="true">expand_more</span>' : '') + '</button>' +
        (total > 0 ? '<div class="ccv-tree-reveal" id="' + esc(panelId) + '"' + (selected ? '' : ' inert') +
          '><div class="ccv-tree-clip"><div class="ccv-tree-children">' + rows + '</div></div></div>' : '') + '</div>';
    }).join('');
    var total = questions.length;
    return '<div class="ccv-tree-overview"><div class="ccv-tree-summary"><div class="ccv-tree-all">' +
      '<span>全部章节</span><small>' + (S.questions ? '<span data-ccv-done>' + done + '</span> / ' + total + ' 题' : '加载中') + '</small></div>' +
      '<button type="button" class="ccv-iconbtn" data-ccv-tree-toggle aria-label="收起章节树" aria-expanded="' + S.treeOpen + '">«</button></div>' +
      '<progress aria-label="课程作答进度" max="' + (total || 1) + '" value="' + done + '"></progress></div>' +
      '<div class="ccv-practice__tree-body">' + chapterRows + '</div>';
  }
  function updatePracticeTree() {
    var tree = S.host.querySelector('[data-ccv-tree]');
    tree.querySelectorAll('[data-ccv-filter-chapter]').forEach(function (button) {
      var chapterId = button.dataset.ccvFilterChapter;
      var selected = chapterId === S.chapterFilter;
      button.classList.toggle('is-active', selected && !S.nodeFilter);
      var chapter = button.closest('.ccv-tree-chapter');
      if (!chapter) return;
      chapter.classList.toggle('is-open', selected);
      var panel = chapter.querySelector('.ccv-tree-reveal');
      if (!panel) return;
      button.setAttribute('aria-expanded', String(selected));
      panel.inert = !selected;
    });
    tree.querySelectorAll('[data-ccv-filter-node]').forEach(function (button) {
      var active = button.dataset.ccvFilterNode === S.nodeFilter;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-current', String(active));
    });
  }
  function practiceRangeLabel() {
    if (S.nodeFilter) return chapterTitleOf(S.nodeFilter) + ' → ' + nodeTitleOf(S.nodeFilter);
    if (S.typeFilter) return nodeTitleOf(S.chapterFilter) + ' → ' + questionTypeLabel({ type: S.typeFilter });
    if (S.chapterFilter) return nodeTitleOf(S.chapterFilter);
    return '全部章节';
  }
  function practiceTabMarkup() {
    var classes = 'ccv-practice' + (S.treeOpen ? ' is-tree-open' : '') + (S.auxOpen ? ' is-aux-open' : '');
    var tree = '<aside class="ccv-practice__tree" data-ccv-tree aria-label="章节与考点">' +
      practiceTreeMarkup() + '</aside>';
    var main = '<section class="ccv-practice__main" data-ccv-practice-main>' + practiceMainMarkup() + '</section>';
    var aux = '<aside class="ccv-practice__aux" data-ccv-aux aria-label="辅助信息">' + practiceAuxMarkup() + '</aside>';
    return '<div class="' + classes + '" data-ccv-practice>' +
      (S.questionsError ? errorState('题库读取失败', S.questionsError, 'data-ccv-retry-questions') : '') +
      tree + main + aux + '</div>';
  }
  function practiceToolbarMarkup() {
    var list = filteredQuestions();
    var index = S.currentQuestionId ? list.findIndex(function (question) { return question.id === S.currentQuestionId; }) : -1;
    var resume = S.currentQuestionId || S.chapterFilter ? null : practiceResumeTarget(list);
    var scope = practiceSheetContext();
    var compactStats = practiceSheetCounts(scope);
    return '<div class="ccv-practice__bar"><div class="ccv-practice__crumb"><span class="ccv-eyebrow">当前练习</span><strong>' + esc(practiceRangeLabel()) + '</strong>' +
      '<small>' + (S.questions ? list.length + ' 题' : '读取中…') + (index >= 0 ? ' · 第 ' + (index + 1) + ' / ' + list.length + ' 题' : '') + '</small></div>' +
      '<div class="ccv-practice__progress" data-ccv-practice-progress="' + esc([scope.chapterId, S.nodeFilter, S.typeFilter].join('/')) + '" role="progressbar" aria-label="当前范围作答进度" aria-valuemin="0" aria-valuemax="' + compactStats.total + '" aria-valuenow="' + compactStats.attempted + '"><span class="ccv-practice__progress-label">已作答 <span data-ccv-done>' + compactStats.attempted + '</span> / ' + compactStats.total + '</span><span class="ccv-practice__progress-track" aria-hidden="true"><i style="transform:scaleX(' + (compactStats.attempted / (compactStats.total || 1)) + ')"></i></span><small>' + compactStats.percent + '%</small></div>' +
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
    if (question) return practiceToolbarMarkup() + questionCardMarkup(question);
    return practiceToolbarMarkup() + (S.chapterFilter ? chapterChoicesMarkup() : practiceListMarkup());
  }
  function chapterChoicesMarkup() {
    var list = questionsOfChapter(S.chapterFilter), attempts = attemptMap();
    var types = new Map(['single', 'multiple', 'fill', 'short'].map(function (type) { return [type, 0]; }));
    var sections = new Map();
    list.forEach(function (item) {
      types.set(item.type, (types.get(item.type) || 0) + 1);
      if (!sections.has(item.nodeId)) sections.set(item.nodeId, { total: 0, done: 0 });
      var section = sections.get(item.nodeId);
      section.total++;
      if (attempts[item.id]) section.done++;
    });
    if (!list.length) return '<div class="ccv-panel">本章暂无可练习的题目。</div>';
    var arrow = '<span aria-hidden="true" class="ccv-choice-arrow">→</span>';
    var nodes = childNodes(S.chapterFilter).filter(function (node) { return sections.has(node.id); });
    var back = '<button type="button" class="ccv-btn ccv-btn--primary ccv-choice-back" data-ccv-choice-view="">← 重新选择</button>';
    if (!S.choiceView) {
      function entry(view, icon, title, hint) {
        return '<button type="button" class="ccv-route-card" data-ccv-choice-view="' + view + '">' +
          '<span class="material-symbols-outlined" aria-hidden="true">' + icon + '</span>' +
          '<strong>' + title + '</strong><span>' + hint + '</span>' + arrow + '</button>';
      }
      return '<section class="ccv-panel ccv-choices"><h2>从哪里开始练习？</h2><div class="ccv-route-grid">' +
        entry('types', 'category', '从题目出发', '按题型练习 · 共 ' + list.length + ' 题') +
        entry('sections', 'account_tree', '从知识小节出发', '按小节练习 · 共 ' + nodes.length + ' 节') +
        '</div></section>';
    }
    if (S.choiceView === 'types') {
      var typeCards = Array.from(types, function (entry) {
        return '<button type="button" class="ccv-choice" data-ccv-start-type="' + esc(entry[0]) + '"' +
          (entry[1] ? '' : ' disabled title="本章暂无此题型"') + '>' + typeBadge({ type: entry[0] }) +
          '<span>' + entry[1] + ' 题</span>' + (entry[1] ? arrow : '') + '</button>';
      }).join('');
      return '<section class="ccv-panel ccv-choices"><div class="ccv-choice-head"><h2>从题目出发</h2>' +
        back + '</div><div class="ccv-choice-types">' + typeCards + '</div></section>';
    }
    var rows = nodes.map(function (node, index) {
      var stats = sections.get(node.id);
      return '<button type="button" class="ccv-choice" data-ccv-start-node="' + esc(node.id) + '">' +
        '<span class="ccv-tree-number">' + String(index + 1).padStart(2, '0') + '</span><strong>' + esc(node.title) +
        '</strong><small>已答 ' + stats.done + ' / ' + stats.total + '</small>' + arrow + '</button>';
    }).join('');
    return '<section class="ccv-panel ccv-choices"><div class="ccv-choice-head"><h2>从知识小节出发</h2>' + back +
      '</div>' + (rows || '本章暂无配题小节。') + '</section>';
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
          '<span class="ccv-question-row__meta">' + typeBadge(question) +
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
    var level = esc(difficultyLabel(question));
    var parts = Array.isArray(question.parts) ? question.parts : [];
    var answerArea = optionsMarkup(question, attempt);
    if (parts.length) {
      answerArea += '<div class="ccv-parts">' + parts.map(function (part) { return '<span class="ccv-chip">' + esc(part.label || part.id || '小问') + (part.points ? ' · ' + esc(part.points) + ' 分' : '') + '</span>'; }).join('') + '</div>';
    }
    return '<article class="ccv-qcard" data-ccv-qcard tabindex="-1" aria-label="第 ' + (index + 1) + ' 题">' +
      '<div class="ccv-qcard__head"><span class="ccv-qcard__num">第 ' + (index + 1) + ' / ' + list.length + ' 题</span>' +
      typeBadge(question) +
      '<span class="ccv-badge ccv-badge--ghost" data-ccv-level="' + level + '">' + level + '</span>' +
      '<span class="ccv-badge ccv-badge--ghost">' + esc(nodeTitleOf(question.nodeId)) + '</span>' +
      (submitted ? '<span class="ccv-qcard__submitted">已提交</span>' : '') + '</div>' +
      '<div class="ccv-qcard__prompt">' + richInline(question.prompt) + '</div>' +
      '<fieldset class="ccv-answer-fields" aria-label="作答区域"' + (S.submitting || submitted ? ' disabled' : '') + '>' + answerArea + '</fieldset>' +
      (S.submitError ? '<p class="ccv-submit-error" role="alert">' + esc(S.submitError) + ' 作答内容已保留。</p>' : '') +
      (submitted ? feedbackMarkup(question, attempt) : '<p class="ccv-qcard__hint">答案与解析会在提交后显示；提交由服务端确定性判定客观题并记录真实作答。</p>') +
      '<footer class="ccv-qcard__foot">' +
      '<div class="ccv-qcard__nav">' +
      '<button type="button" class="ccv-btn" data-ccv-prev-question' + (S.submitting || index <= 0 ? ' disabled' : '') + '>← 上一题</button>' +
      '<button type="button" class="ccv-btn' + (submitted ? ' ccv-btn--primary' : '') + '" data-ccv-next-question' +
        (S.submitting || index < 0 || index >= list.length - 1 ? ' disabled' : '') + '>下一题 →</button></div>' +
      '<div class="ccv-qcard__foot-main">' +
      (submitted ? '<button type="button" class="ccv-btn" data-ccv-retry-answer>重新作答</button>' :
        '<button type="button" class="ccv-btn ccv-btn--primary" data-ccv-submit' + (S.submitting ? ' disabled' : '') + '>' + (S.submitting ? '提交中…' : S.submitError ? '重试提交' : '提交答案') + '</button>') +
      '<button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-back-list>返回章节</button></div></footer></article>';
  }
  function practiceAuxMarkup() {
    var sheet = practiceSheetContext();
    var counts = practiceSheetCounts(sheet);
    var question = currentQuestion();
    var cells = sheet.questions.map(function (item, index) {
      var attempt = attemptOf(item.id);
      var stateClass = attempt ? (attempt.status === 'correct' ? ' is-correct' : attempt.status === 'pending' ? ' is-pending' : ' is-wrong') : '';
      var label = '第 ' + (index + 1) + ' 题' + (attempt ? (attempt.status === 'correct' ? '，已答对' : attempt.status === 'pending' ? '，待评阅' : '，待巩固') : '，未作答');
      return '<button type="button" class="ccv-sheet__cell' + stateClass + (question && question.id === item.id ? ' is-current' : '') + '" data-ccv-open-question="' + esc(item.id) + '" aria-label="' + label + '"' + (question && question.id === item.id ? ' aria-current="true"' : '') + '>' + (index + 1) + '</button>';
    }).join('');
    var progress = S.typeFilter ? { total: counts.total, mastered: counts.correct } : sheet.isNode && sheet.node ? nodeStats(sheet.node.id) : chapterQuestionStats(sheet.chapterId);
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
        '<div class="ccv-sheet__progress"><div class="ccv-sheet__progress-head"><span>' + (S.typeFilter ? '本题型进度' : sheet.isNode ? '本节进度' : '本章进度') + '</span><small>已掌握 ' + progressMastered + ' / ' + progressTotal + ' 题</small></div><div class="ccv-sheet__meter"><i style="width:' + progressPercent + '%"></i></div></div>' +
      '</section>' +
      '<details class="ccv-aux-more"><summary>学习辅助信息</summary><div class="ccv-aux-more__body">' +
        (infoNode ? '<button type="button" class="ccv-aux-node" data-ccv-node="' + esc(infoNode.id) + '"><strong>' + esc(infoNode.title) + '</strong><small>' + esc(chapterTitleOf(infoNode.id) || '课程知识点') + '</small></button>' +
          '<div class="ccv-aux-more__actions"><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-ai-hint>了解学习建议</button><button type="button" class="ccv-btn ccv-btn--ghost" data-ccv-open-sources>查看本知识点参考资料</button></div>' :
          '<p class="ccv-muted">选择题目后显示知识点与学习辅助信息。</p>') +
        '<p class="ccv-muted">当前练习范围：' + esc(range) + '。掌握度只在提交作答后更新。</p></div></details>';
  }
  function revealTreeSelection(body) {
    var chapter = body.querySelector('.ccv-tree-chapter.is-open');
    if (!chapter || !body.clientHeight) return;
    var target = chapter.offsetHeight <= body.clientHeight ? chapter :
      chapter.querySelector('.ccv-tree-node.is-active') || chapter.querySelector('.ccv-tree-item');
    var viewport = body.getBoundingClientRect(), rect = target.getBoundingClientRect();
    if (rect.top < viewport.top) body.scrollTop += rect.top - viewport.top - 10;
    else if (rect.bottom > viewport.bottom) body.scrollTop += rect.bottom - viewport.bottom + 10;
  }
  // Preserve the clock across question-detail renders and navigation within a scope.
  var progressRuns = new Map(), progressFrame = 0;
  function createProgressRun(target, now, previous) {
    var from = previous ? previous.value : 0;
    var duration = previous ? 240 : Math.min(480, 260 + 4 * target);
    var elapsed = 0, last = now;
    return {
      value: from, target: target,
      advance: function (time, reduced) {
        var step = Math.max(0, time - last);
        last = time;
        elapsed += Math.min(step, 48);
        var t = reduced || this.value === target ? 1 : Math.min(1, elapsed / duration);
        var eased = 1 - Math.pow(1 - t, 3);
        this.value = t === 1 ? target : from + (target - from) * eased;
        return t < 1;
      }
    };
  }
  function animatePracticeProgress() {
    if (!S.questions || !S.questions.length) return;
    var reduced = root.matchMedia('(prefers-reduced-motion: reduce)');
    var now = performance.now();
    var updates = [];
    S.host.querySelectorAll('.ccv-tree-overview, [data-ccv-practice-progress]').forEach(function (box) {
      if (!box.getClientRects().length) return;
      var bar = box.querySelector('progress');
      var counter = box.querySelector('[data-ccv-done]');
      var fill = box.querySelector('i');
      var percent = box.querySelector('small');
      var key = bar ? 'course' : box.dataset.ccvPracticeProgress;
      var total = bar ? bar.max : Number(box.getAttribute('aria-valuemax'));
      var target = bar ? Number(bar.getAttribute('aria-valuenow') || bar.value) : Number(box.getAttribute('aria-valuenow'));
      if (!counter || !total) return;
      if (bar) bar.setAttribute('aria-valuenow', String(target));
      var run = progressRuns.get(key);
      if (!run || run.target !== target) {
        run = createProgressRun(target, now, run);
        progressRuns.set(key, run);
      }
      updates.push(function (time) {
        var active = run.advance(time, reduced.matches);
        var count = String(Math.round(run.value));
        if (counter.textContent !== count) counter.textContent = count;
        if (bar) bar.value = run.value;
        else {
          var ratio = run.value / total;
          fill.style.transform = 'scaleX(' + ratio + ')';
          var label = Math.round(ratio * 100) + '%';
          if (percent.textContent !== label) percent.textContent = label;
        }
        return active;
      });
    });
    function tick(time) {
      var active = false;
      updates.forEach(function (update) { if (update(time)) active = true; });
      if (active) progressFrame = requestAnimationFrame(tick);
    }
    tick(now);
  }
  var disposeEffects, lastChoicePanel;
  function clearPracticeEffects() {
    cancelAnimationFrame(progressFrame);
    if (disposeEffects) disposeEffects();
    disposeEffects = null;
  }
  function bindPractice() {
    var panel = S.host && S.host.querySelector('.ccv-choices');
    var panelKey = panel && S.choiceView ? S.chapterFilter + '/' + S.choiceView : '';
    if (panel && root.XueyaPracticeEffects) {
      disposeEffects = root.XueyaPracticeEffects.mount(panel, panelKey !== lastChoicePanel);
    }
    lastChoicePanel = panelKey;
    if (!S.host) return;
    animatePracticeProgress();
    var body = S.host.querySelector('.ccv-practice__tree-body');
    if (body) {
      revealTreeSelection(body);
      body.ontransitionend = function (event) {
        if (event.propertyName === 'grid-template-rows') revealTreeSelection(body);
      };
    }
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
        if (next && next === S.chapterFilter && !S.choiceView && !S.currentQuestionId && !S.nodeFilter) {
          var open = button.getAttribute('aria-expanded') !== 'true';
          button.setAttribute('aria-expanded', String(open));
          var group = button.closest('.ccv-tree-chapter');
          group.classList.toggle('is-open', open);
          var panel = group.querySelector('.ccv-tree-reveal');
          if (panel) panel.inert = !open;
          return;
        }
        showChapterChoices(next);
      };
    });
    S.host.querySelectorAll('[data-ccv-choice-view]').forEach(function (button) {
      button.onclick = function (event) {
        function navigate() {
          if (button.isConnected) showChapterChoices(S.chapterFilter, button.dataset.ccvChoiceView);
        }
        if (event.detail && button.querySelector('canvas')) setTimeout(navigate, 160);
        else navigate();
      };
    });
    S.host.querySelectorAll('[data-ccv-filter-node],[data-ccv-start-node],[data-ccv-start-type]:enabled').forEach(function (button) {
      var type = button.dataset.ccvStartType;
      function start() {
        if (!button.isConnected) return;
        var nodeId = button.dataset.ccvFilterNode || button.dataset.ccvStartNode;
        if (nodeId) applyPracticeScope(nodeId);
        else S.nodeFilter = '';
        S.typeFilter = type || '';
        var first = filteredQuestions()[0];
        if (!first) return;
        if (window.innerWidth < 1080) S.treeOpen = false;
        selectQuestion(first.id);
      }
      if (type) {
        var lastWave = 0, lastX = 0, lastY = 0;
        button.onpointerenter = button.onpointermove = function (event) {
          if (event.pointerType === 'touch' || event.buttons) return;
          if (event.type === 'pointermove' && (event.timeStamp - lastWave < 95 ||
              Math.hypot(event.clientX - lastX, event.clientY - lastY) < 13)) return;
          lastWave = event.timeStamp;
          lastX = event.clientX;
          lastY = event.clientY;
          choiceRipple(button, event, false);
        };
      }
      button.onclick = function (event) {
        if (type && event.detail && choiceRipple(button, event, true)) setTimeout(start, 300);
        else start();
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
      showChapterChoices(S.chapterFilter || questionChapterId(practiceQuestionRow(S.currentQuestionId)));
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
    bindChapterListActions(S.host);
  }
  function choiceRipple(button, event, click) {
    if (!button.animate || root.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
    var rect = button.getBoundingClientRect();
    var x = event.clientX - rect.left;
    var y = event.clientY - rect.top;
    var radius = Math.hypot(Math.max(x, rect.width - x), Math.max(y, rect.height - y));
    if (!click) radius = Math.min(radius, 84);
    var wave = document.createElement('span');
    wave.className = 'ccv-choice-wave';
    wave.setAttribute('aria-hidden', 'true');
    wave.style.left = x + 'px';
    wave.style.top = y + 'px';
    wave.style.width = wave.style.height = radius * 2 + 'px';
    button.appendChild(wave);
    var animation = wave.animate([
      { transform: 'translate(-50%,-50%) scale(.02)', opacity: click ? 1 : .68 },
      { transform: 'translate(-50%,-50%) scale(.58)', opacity: click ? .88 : .38, offset: .53 },
      { transform: 'translate(-50%,-50%) scale(1.24)', opacity: 0 }
    ], { duration: click ? 340 : 690, easing: 'cubic-bezier(.2,.5,.4,1)' });
    animation.onfinish = function () { wave.remove(); };
    return true;
  }
  function showChapterChoices(id, view) {
    S.choiceView = view || '';
    S.chapterFilter = id;
    S.nodeFilter = ''; S.typeFilter = ''; S.currentQuestionId = ''; S.questionDetail = null;
    S.questionLoading = false; S.questionError = ''; S.attempt = null; S.submitError = '';
    S.practiceChapterOpen = {}; S.practiceChapterPages = {};
    replaceUrl(courseUrl(S.courseId, practicePath('') + (view ? '/' + view : '')));
    if (window.innerWidth < 1080 && S.treeOpen) {
      S.treeOpen = false;
      renderCourse();
    } else {
      updatePracticeTree();
      renderPracticeMainOnly();
    }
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
    S.questionError = '';
    S.questionDetail = null;
    S.attempt = null; S.submitError = '';
    var node = nodeById()[question.nodeId];
    replaceUrl(courseUrl(S.courseId, practicePath(id)));
    rememberVisit({ course: S.courseId, courseName: S.course ? S.course.name : '', tab: 'practice', node: node ? node.id : (question.nodeId || ''), chapterTitle: node ? (node.level === 0 ? node.title : nodeTitleOf(node.parent_id)) : '', nodeTitle: node ? node.title : '', questionId: id });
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
    clearPracticeEffects();
    if (!S.host) return;
    var main = S.host.querySelector('[data-ccv-practice-main]');
    if (main) main.innerHTML = practiceMainMarkup();
    var aux = S.host.querySelector('[data-ccv-aux]');
    if (aux) aux.innerHTML = practiceAuxMarkup();
    bindPractice();
  }
  function openPractice(nodeId, questionId) {
    if (root.XueyaBookPage) {
      rememberBookBack('practice');
      var target = '/practice' + (nodeId ? '/' + encodeURIComponent(nodeId) : '') + (questionId ? '/' + encodeURIComponent(questionId) : '');
      root.location.href = bookUrl(S.courseId, target);
      return;
    }
    closeNodeModal(true);
    var node = nodeById()[nodeId];
    S.tab = 'practice';
    S.choiceView = '';
    S.typeFilter = '';
    S.nodeFilter = node && node.level !== 0 ? nodeId : '';
    S.chapterFilter = node ? (node.level === 0 ? nodeId : (node.parent_id || '')) : '';
    S.currentQuestionId = questionId || '';
    if (S.nodeFilter && !questionId) {
      if (!S.questions) S.pendingPractice = { first: nodeId };
      else {
        var first = filteredQuestions()[0];
        if (first) S.currentQuestionId = first.id;
      }
    }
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
            '<small>' + typeBadge(question) + '<span class="ccv-node-question__state">' + state + '</span></small></button></li>';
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
  function refreshContinueCard() {
    if (!S.mounted || !S.host || !S.route || !S.route.shelf) return;
    S.last = recallLast();
    var card = S.host.querySelector('.ccv-continue');
    if (card) card.outerHTML = continueMarkup();
  }
  root.addEventListener('storage', function (event) {
    if (event.key !== lastKey()) return;
    refreshContinueCard();
  });
  root.addEventListener('pageshow', function (event) {
    if (event && event.persisted) refreshContinueCard();
  });
  root.addEventListener('xueya:reader-settings', function () {
    S.readerPrefs = readReaderPrefs();
    applyReaderPrefs();
  });
  root.XueyaCourseCenter = { mount: mount, unmount: unmount, difficultyLabel: difficultyLabel, typeBadge: typeBadge, createProgressRun: createProgressRun };
})(typeof globalThis !== 'undefined' ? globalThis : this);
