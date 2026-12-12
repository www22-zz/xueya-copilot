(function(root){
  'use strict';
  var e = root.XueyaRich ? root.XueyaRich.escape : function(value){return String(value==null?'':value).replace(/[&<>"']/g,function(ch){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch];});};
  var state = { course: '', tab: 'overview', graph: null, courseRow: null, chapter: '', node: '', questions: [], current: null, attempt: null, progress: null, loading: false, error: '', last: null };
  var target = null, mounted = false, requestToken = 0;

  function api(path, options){
    if(!root.XueyaPlatform || !root.XueyaPlatform.available) return Promise.reject(new Error('请先登录本地服务'));
    return root.XueyaPlatform.spaceFetch(path, options || {}).then(function(response){
      return response.json().then(function(value){
        if(!value || value.ok !== true) throw new Error((value && value.error) || 'REQUEST_FAILED');
        return value;
      });
    });
  }
  function post(path, body){
    return api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body || {})});
  }
  function hashParts(){ return location.hash.replace(/^#/,'').split('/'); }
  function storageKey(){ return (root.XueyaDataKey ? root.XueyaDataKey('course-center-last') : 'course-center-last'); }
  function remember(){ try{ localStorage.setItem(storageKey(), JSON.stringify(state.last || {})); }catch(error){} }
  function recall(){ try{ return JSON.parse(localStorage.getItem(storageKey()) || 'null'); }catch(error){ return null; } }
  function nodeMap(nodes){ var map = {}; (nodes||[]).forEach(function(node){ map[node.id] = node; }); return map; }
  function childNodes(chapterId){ return (state.graph && state.graph.nodes || []).filter(function(node){ return node.parent_id === chapterId; }); }
  function chapters(){ return (state.graph && state.graph.nodes || []).filter(function(node){ return node.level === 0; }); }
  function statusLabel(node){ return node.status === 'published' ? '已发布' : node.status; }
  function esc(value){ return e(value); }

  function mount(el, parts){
    target = el; mounted = true;
    var pieces = parts || hashParts();
    state.course = pieces[2] ? decodeURIComponent(pieces[2]) : '';
    state.tab = state.course ? (pieces[3] || 'overview') : '';
    state.error = ''; state.current = null; state.attempt = null;
    state.last = recall();
    if(!state.course){ loadShelf(); return; }
    if(['overview','graph','practice','progress','materials'].indexOf(state.tab) < 0) state.tab = 'overview';
    loadCourse();
  }
  function unmount(){ mounted = false; target = null; }
  function guard(token){ return mounted && token === requestToken; }

  function loading(text){ if(target) target.innerHTML = '<div class="cc-root"><div class="cc-empty">' + esc(text || '正在读取课程…') + '</div></div>'; }
  function failure(message){ if(!target) return; target.innerHTML = '<div class="cc-root"><div class="cc-empty" role="alert">课程功能暂时无法读取：' + esc(message) + '<br><br><button class="cc-tab" type="button" data-cc-retry>重新读取</button> <a class="cc-tab" href="#space/materials">打开旧课程资料学习</a></div></div>'; var retry = target.querySelector('[data-cc-retry]'); if(retry) retry.onclick = function(){ state.course ? loadCourse() : loadShelf(); }; }

  function loadShelf(){
    var token = ++requestToken; loading('正在读取课程书架…');
    api('/api/learning/space/catalog/courses').then(function(result){
      if(!guard(token)) return;
      var courses = (result.courses || []).filter(function(course){ return course.published || course.visibility === 'personal'; });
      var last = state.last || {};
      var cards = courses.map(function(course){
        var isLast = last.course === course.id;
        return '<button type="button" class="cc-card" data-cc-course="' + esc(course.id) + '" aria-label="打开课程 ' + esc(course.name) + '">' +
          '<span class="cc-badge">' + (course.kind === 'personal_material' ? '个人课程' : '平台课程') + '</span>' +
          '<h3>' + esc(course.name) + '</h3>' +
          '<p>' + esc(course.description || '打开课程查看章节、知识点与练习。') + '</p>' +
          '<span class="cc-meta"><span>' + esc(course.category || '计算机核心课程') + '</span>' + (isLast ? '<span>上次学习</span>' : '') + '</span>' +
          '<span class="cc-meta"><span>继续学习 →</span></span></button>';
      }).join('');
      target.innerHTML = '<div class="cc-root"><header class="cc-header"><div><p class="cc-eyebrow">LEARNING CENTER</p><h1 class="cc-title">课程学习</h1>' +
        '<p class="cc-sub">从课程书架进入课程主页，按章节、知识点、练习与资料逐层学习。所有进度来自真实作答记录。</p></div>' +
        '<div class="cc-actions"><a class="cc-tab" href="#space/practice/hot100">算法学习</a><a class="cc-tab" href="#space/exams">408 考研</a><a class="cc-tab" href="#space/knowledge">个人资料库</a></div></header>' +
        (courses.length ? '<div class="cc-grid">' + cards + '</div>' : '<div class="cc-empty">暂无已发布课程。完成阶段内容导入后会显示课程书架。</div>') +
        '</div>';
      bindShelf();
    }).catch(function(error){ if(guard(token)) failure(error.message); });
  }

  function courseUrl(course, tab){ return 'space/learn/' + encodeURIComponent(course) + (tab ? '/' + tab : ''); }

  function loadCourse(){
    var token = ++requestToken; loading('正在读取课程内容…');
    var courseId = state.course;
    Promise.all([
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/graph'),
      api('/api/learning/space/catalog/courses/' + encodeURIComponent(courseId) + '/progress').catch(function(){ return {attempted:0, mastered:0, questionCount:0}; })
    ]).then(function(results){
      if(!guard(token)) return;
      state.graph = results[0]; state.courseRow = results[0].course; state.progress = results[1] || {};
      state.last = {course:courseId};
      remember();
      renderCourse();
    }).catch(function(error){ if(guard(token)) failure(error.message); });
  }

  function renderCourse(){
    var course = state.courseRow || {};
    var nodes = state.graph.nodes || [];
    var questions = state.progress.questionCount || 0;
    var tabs = [['overview','概览'],['graph','知识图谱'],['practice','章节练习'],['progress','学情与错题'],['materials','课程资料']];
    var tabHtml = tabs.map(function(item){ return '<button type="button" class="cc-tab ' + (state.tab === item[0] ? 'is-active' : '') + '" data-cc-tab="' + item[0] + '">' + item[1] + '</button>'; }).join('');
    var header = '<header class="cc-header"><div><p class="cc-eyebrow"><a class="cc-tab" href="#space/learn">← 课程书架</a></p>' +
      '<h1 class="cc-title">' + esc(course.name || '课程') + '</h1><p class="cc-sub">' + esc(course.description || '') + '</p></div>' +
      '<div class="cc-actions"><span class="cc-badge">' + esc(course.category || '课程') + '</span><span class="cc-badge">已发布 v' + esc(course.version || 1) + '</span></div></header>';
    var body = state.tab === 'graph' ? graphMarkup() : state.tab === 'practice' ? practiceMarkup() : state.tab === 'progress' ? progressMarkup() : state.tab === 'materials' ? materialsMarkup() : overviewMarkup();
    target.innerHTML = '<div class="cc-root">' + header + '<nav class="cc-tabs" aria-label="课程内页">' + tabHtml + '</nav>' + body + '</div>';
    bindCourse();
  }

  function overviewMarkup(){
    var chaptersList = chapters();
    var leafCount = (state.graph.nodes || []).filter(function(node){ return node.level >= 1; }).length;
    var progress = state.progress || {};
    var chapterHtml = chaptersList.map(function(chapter){
      var children = childNodes(chapter.id);
      return '<details class="cc-chapter" data-cc-chapter="' + esc(chapter.id) + '"><summary>' + esc(chapter.title) + ' <small class="cc-meta">' + children.length + ' 个知识点</small></summary>' +
        '<div class="cc-node-list">' + children.map(function(node){
          return '<button type="button" class="cc-node" data-cc-node="' + esc(node.id) + '">' + esc(node.title) + '<small>' + esc(node.summary || '').slice(0,42) + '</small></button>';
        }).join('') + '</div></details>';
    }).join('');
    return '<div class="cc-layout"><section class="cc-panel"><h2>课程概览</h2><div class="cc-stat"><div><strong>' + chaptersList.length + '</strong><small>章节</small></div><div><strong>' + leafCount + '</strong><small>知识点</small></div><div><strong>' + (progress.attempted || 0) + '</strong><small>已作答</small></div></div>' +
      '<h3 style="margin-top:22px">章节与知识点</h3><div class="cc-chapters">' + (chapterHtml || '<div class="cc-empty">内容导入中</div>') + '</div></section>' +
      '<aside class="cc-detail"><h3>继续学习</h3><p>' + (progress.attempted ? '你已作答 ' + progress.attempted + ' 道课程题，已掌握 ' + (progress.mastered || 0) + ' 道。选择左侧章节继续。' : '还没有课程作答记录。选择一个知识点开始练习。') + '</p>' +
      '<h4>学习路径</h4><ul><li>先读知识点讲解与例子</li><li>完成 3 道精确配题</li><li>提交后记录真实作答与解析</li><li>回到章节或知识图谱复习薄弱点</li></ul></aside></div>';
  }

  function graphMarkup(){
    var nodes = state.graph.nodes || [];
    var chaptersList = chapters();
    var width = 980, height = Math.max(520, chaptersList.length * 95 + 90);
    var chapterY = {}; chaptersList.forEach(function(chapter, index){ chapterY[chapter.id] = 70 + index * 95; });
    var parts = ['<div class="cc-layout"><section><div class="cc-map"><svg viewBox="0 0 ' + width + ' ' + height + '" style="width:100%;height:' + height + 'px" role="img" aria-label="课程知识图谱">'];
    parts.push('<text x="30" y="30" fill="var(--stitch-outline)" font-size="12">课程知识图谱 · 点击知识点查看讲解与练习</text>');
    chaptersList.forEach(function(chapter){
      var y = chapterY[chapter.id];
      parts.push('<rect x="30" y="' + (y - 24) + '" width="210" height="48" rx="12" fill="var(--stitch-surface-container)" stroke="var(--stitch-primary)" data-cc-graph-chapter="' + esc(chapter.id) + '" style="cursor:pointer"></rect>');
      parts.push('<text x="48" y="' + (y + 6) + '" fill="var(--stitch-on-surface)" font-size="14" pointer-events="none">' + esc(chapter.title) + '</text>');
      var children = childNodes(chapter.id);
      children.forEach(function(node, index){
        var column = index % 3, row = Math.floor(index / 3);
        var x = 330 + column * 200, cy = y - 26 + row * 30;
        parts.push('<path d="M240 ' + y + ' C285 ' + y + ',295 ' + cy + ',' + (x - 6) + ' ' + cy + '" fill="none" stroke="var(--stitch-outline-variant)" stroke-width="1.2"></path>');
        parts.push('<circle cx="' + x + '" cy="' + cy + '" r="5" fill="var(--stitch-primary)"></circle>');
        parts.push('<text x="' + (x + 10) + '" y="' + (cy + 4) + '" fill="var(--stitch-on-surface-variant)" font-size="11" data-cc-graph-node="' + esc(node.id) + '" style="cursor:pointer">' + esc(node.title).slice(0, 10) + '</text>');
      });
    });
    parts.push('</svg></div></section><aside class="cc-detail" data-cc-node-detail><h3>知识点详情</h3><p>点击图谱节点查看 L1/L2 讲解、前置关系与配题。</p></aside></div>');
    return parts.join('');
  }

  function progressMarkup(){
    return '<div class="cc-layout"><section class="cc-panel"><h2>学情与错题</h2><p class="cc-meta">数据来自服务端真实作答记录；运行中考试涉及的题目不会显示答案。</p><div data-cc-progress><div class="cc-empty">正在读取学情…</div></div></section>' +
      '<aside class="cc-detail"><h3>闭环说明</h3><p>掌握度以最近一次作答为准：客观题满分记为已掌握；未满分/待评进入错题复习。点击错题可直接重做，提交后刷新本页。</p><p>课程与 408 场景分开统计，不把旧题库记忆当成新题掌握。</p><div class="cc-actions"><a class="cc-tab" href="#space/review">旧错题本（兼容）</a></div></aside></div>';
  }

  function loadProgress(){
    var t=requestToken;
    Promise.all([api('/api/learning/space/catalog/review?limit=100'), api('/api/learning/space/catalog/mastery')]).then(function(values){
      if(!mounted || t !== requestToken) return;
      var review=values[0]||{}, mastery=values[1]||{};
      var mine=(mastery.courses||[]).filter(function(c){return c.courseId===state.course;})[0] || {questionCount:0,attempted:0,mastered:0,accuracy:null,nodes:[]};
      var nodes=(mine.nodes||[]).map(function(node){ return '<div class="cc-node"><strong>'+esc(node.title)+'</strong><small>已答 '+esc(node.attempted)+' / '+esc(node.questionCount)+' · 掌握 '+esc(node.mastered)+'</small></div>'; }).join('');
      var scoped=(review.questions||[]).filter(function(item){ return item.courseId===state.course; });
      var wrong=scoped.map(function(item){ return '<button type="button" class="cc-node" data-cc-review-question="'+esc(item.questionId)+'">'+esc(item.prompt).slice(0,90)+'<small>'+esc(item.nodeTitle||'')+' · 错误 '+esc(item.wrongCount)+' 次 · 最近 '+esc(item.lastAttempt.score)+'/'+esc(item.lastAttempt.maxScore)+'</small></button>'; }).join('');
      var holder=target.querySelector('[data-cc-progress]'); if(!holder) return;
      holder.innerHTML='<div class="cc-stat"><div><strong>'+esc(mine.questionCount||0)+'</strong><small>课程题</small></div><div><strong>'+esc(mine.attempted||0)+'</strong><small>已作答</small></div><div><strong>'+esc(mine.mastered||0)+'</strong><small>已掌握</small></div></div>' +
        '<h3 style="margin-top:18px">节点掌握度</h3><div class="cc-node-list">'+(nodes||'<span class="cc-meta">尚无节点作答记录。</span>')+'</div>' +
        '<h3 style="margin-top:20px">待复习错题（'+scoped.length+'）</h3><div class="cc-list">'+(wrong||'<span class="cc-meta">没有待复习错题，继续保持。</span>')+'</div>';
      holder.querySelectorAll('[data-cc-review-question]').forEach(function(button){ button.onclick=function(){ state.tab='practice'; history.replaceState(null,'','#'+courseUrl(state.course,'practice')); renderCourse(); openQuestion(button.dataset.ccReviewQuestion); }; });
    }).catch(function(error){ var holder=target&&target.querySelector('[data-cc-progress]'); if(holder) holder.innerHTML='<div class="cc-empty">'+esc(error.message)+'</div>'; });
  }

  function materialsMarkup(){
    return '<div class="cc-layout"><section class="cc-panel"><h2>课程资料与编程实践</h2><p>平台课程资料只读，个人资料默认私有；关联与解除关联不会删除公共节点。</p>' +
      '<div class="cc-list"><a class="cc-tab" href="#space/knowledge">打开个人资料库</a><a class="cc-tab" href="#space/materials/corpus">旧资料学习页（兼容入口）</a></div>' +
      '<h3 style="margin-top:22px">编程实践（代码阅读 / 离线验证）</h3><p class="cc-meta">以下练习复用既有 curated code bank；新课程页面不执行不可信代码，不冒充自动判题。</p><div class="cc-list" data-cc-programming><span class="cc-meta">正在读取编程练习…</span></div></section>' +
      '<aside class="cc-detail"><h3>资料边界</h3><p>平台课程资料只读，个人资料默认私有；关联与解除关联不会删除公共节点。</p><p>当前课程共 ' + (state.graph.nodes || []).filter(function(node){return node.level >= 1;}).length + ' 个知识点。</p><p>编程练习题提供参考实现、样例与边界提示，状态为 reference_only_offline。</p></aside></div>';
  }

  function loadProgramming(){
    var t=requestToken;
    api('/api/learning/space/catalog/courses/'+encodeURIComponent(state.course)+'/programming').then(function(value){
      if(!mounted || t !== requestToken) return;
      var holder=target.querySelector('[data-cc-programming]'); if(!holder) return;
      holder.innerHTML=(value.programming||[]).map(function(item){ return '<details class="cc-chapter"><summary>'+esc(item.title)+' <small class="cc-meta">'+esc(item.chapterId)+' · '+esc(item.judgeStatus)+'</small></summary><p>'+esc(item.prompt)+'</p>' +
        '<p class="cc-meta">样例：'+esc(JSON.stringify(item.samples||[]).slice(0,260))+'</p>' +
        '<p class="cc-meta">复杂度：'+esc(JSON.stringify(item.complexity||{}))+'</p>' +
        '<details><summary>参考实现（Python）</summary><pre class="cc-code">'+esc((item.solutions||{}).python||'')+'</pre></details>' +
        '<p class="cc-meta">'+esc(item.verificationNote||'')+'</p></details>'; }).join('') || '<span class="cc-meta">暂无编程实践内容。</span>';
    }).catch(function(error){ var holder=target.querySelector('[data-cc-programming]'); if(holder) holder.textContent=error.message; });
  }

  function practiceMarkup(){
    var chaptersList = chapters();
    var chapterOptions = '<option value="">全部章节</option>' + chaptersList.map(function(chapter){ return '<option value="' + esc(chapter.id) + '">' + esc(chapter.title) + '</option>'; }).join('');
    var current = state.current;
    var listPanel = '<aside class="cc-detail"><h3>选择练习</h3><label class="cc-meta">章节<select class="cc-input" data-cc-chapter-select>' + chapterOptions + '</select></label>' +
      '<div class="cc-list" data-cc-question-list style="margin-top:12px"><span class="cc-meta">正在读取题目…</span></div></aside>';
    var main = current ? questionMarkup(current) : '<section class="cc-panel"><h2>章节练习</h2><p>选择左侧章节或知识点，完成精确配题；提交后由服务端确定性判定客观题并记录作答。</p><div class="cc-empty">尚未选择题目</div></section>';
    return '<div class="cc-practice">' + main + listPanel + '</div>';
  }

  function questionMarkup(question){
    var attempt = state.attempt;
    var options = (question.options || []).map(function(option, index){
      var inputType = question.type === 'multiple' ? 'checkbox' : 'radio';
      var checked = attempt && attempt.answer != null && (Array.isArray(attempt.answer) ? attempt.answer.indexOf(index) >= 0 : attempt.answer === index) ? ' checked' : '';
      return '<label class="cc-option"><input type="' + inputType + '" name="cc-answer" value="' + index + '"' + checked + '><span>' + esc(option) + '</span></label>';
    }).join('');
    var fill = question.type === 'fill' ? '<input class="cc-input" data-cc-fill aria-label="填写答案" placeholder="填写答案">' : '';
    var feedback = '';
    if(attempt){
      var evidence = attempt.evidence || {};
      var result = evidence.result || {};
      var ok = result.status === 'graded' && result.correct === true;
      feedback = '<div class="cc-feedback ' + (ok ? 'is-good' : (result.status === 'graded' ? 'is-bad' : '')) + '">' + (result.status === 'graded' ? (ok ? '回答正确。' : '回答错误。') : '已保存，等待评阅。') +
        (result.correctAnswer != null ? '<br>正确答案：' + esc(JSON.stringify(result.correctAnswer)) : '') +
        (result.explanation ? '<br>' + esc(result.explanation) : '') + (result.feedback ? '<br>' + esc(result.feedback) : '') + '</div>';
    }
    return '<section class="cc-question"><p class="cc-eyebrow">' + esc(question.type) + ' · 第 ' + esc(question.version) + ' 版 · ' + esc(question.topic || '') + '</p>' +
      '<h3>' + esc(question.prompt) + '</h3><div class="cc-options" data-cc-options>' + options + fill + '</div>' +
      '<div class="cc-actions"><button type="button" class="cc-tab is-active" data-cc-submit>提交答案</button><button type="button" class="cc-tab" data-cc-next>下一题</button><button type="button" class="cc-tab" data-cc-close-question>收起</button></div>' +
      feedback + '</section>';
  }

  function bindCourse(){
    if(!target) return;
    target.querySelectorAll('[data-cc-tab]').forEach(function(button){
      button.onclick = function(){ state.tab = button.dataset.ccTab; state.current = null; state.attempt = null; history.replaceState(null, '', '#' + courseUrl(state.course, state.tab)); renderCourse(); };
    });
    target.querySelectorAll('[data-cc-node]').forEach(function(button){
      button.onclick = function(){ state.tab = 'graph'; history.replaceState(null, '', '#' + courseUrl(state.course, 'graph')); renderCourse(); openNode(button.dataset.ccNode); };
    });
    target.querySelectorAll('[data-cc-graph-node]').forEach(function(node){
      node.onclick = function(event){ event.stopPropagation(); openNode(node.dataset.ccGraphNode); };
    });
    var map = target.querySelector('.cc-map');
    if(map) map.onclick = function(event){ var node = event.target && event.target.closest ? event.target.closest('[data-cc-graph-node]') : null; if(node) openNode(node.dataset.ccGraphNode); };
    target.querySelectorAll('[data-cc-chapter]').forEach(function(details){ details.open = true; });
    target.querySelector('[data-cc-retry]') ? target.querySelector('[data-cc-retry]').onclick = loadCourse : null;
    var select = target.querySelector('[data-cc-chapter-select]');
    if(select) select.onchange = function(){ state.chapter = select.value; state.node = ''; loadQuestions(); };
    var list = target.querySelector('[data-cc-question-list]');
    var submit = target.querySelector('[data-cc-submit]');
    if(submit) submit.onclick = submitAnswer;
    var next = target.querySelector('[data-cc-next]');
    if(next) next.onclick = function(){ state.current = null; state.attempt = null; renderCourse(); };
    var close = target.querySelector('[data-cc-close-question]');
    if(close) close.onclick = function(){ state.current = null; state.attempt = null; renderCourse(); };
    if(state.tab === 'practice' && !state.questions.length) loadQuestions();
    if(state.tab === 'progress') loadProgress();
    if(state.tab === 'materials') loadProgramming();
  }

  function openNode(nodeId){
    state.node = nodeId;
    var token = requestToken;
    api('/api/learning/space/catalog/nodes/' + encodeURIComponent(nodeId)).then(function(result){
      if(!mounted || token !== requestToken) return;
      var node = result.node || {};
      var holder = target.querySelector('[data-cc-node-detail]') || target.querySelector('.cc-detail');
      if(!holder) return;
      var questions = (result.questions || []).map(function(item){ return '<button type="button" class="cc-node" data-cc-detail-question="' + esc(item.id) + '">' + esc(item.prompt).slice(0, 60) + '<small>' + esc(item.type) + ' · 进入练习</small></button>'; }).join('');
      var relations = (result.relations || []).map(function(rel){ return '<li>' + esc(rel.type) + '：' + esc(rel.from_node) + ' → ' + esc(rel.to_node) + '</li>'; }).join('');
      var resources = (result.resources || []).map(function(item){ return '<li>' + esc(item.kind) + ' · ' + esc(item.source_id || item.document_id || '') + '</li>'; }).join('');
      holder.innerHTML = '<button type="button" class="cc-close" data-cc-close-detail aria-label="关闭">×</button><h3>' + esc(node.title) + '</h3><p class="cc-meta">' + esc(node.summary || '') + '</p>' +
        '<h4>知识点介绍</h4><p>' + esc(node.content_l1 || '') + '</p><h4>深入学习</h4><p>' + esc(node.content_l2 || '') + '</p>' +
        '<h4>前置与相关</h4><ul>' + (relations || '<li>暂无关系</li>') + '</ul>' +
        '<h4>练习</h4><div class="cc-list">' + (questions || '<span class="cc-meta">该知识点暂无已发布配题</span>') + '</div>' +
        '<h4>资料</h4><ul>' + (resources || '<li>暂无关联资料</li>') + '</ul>' +
        '<div class="cc-actions"><button type="button" class="cc-tab is-active" data-cc-practice-node>做本知识点练习</button></div>';
      var closeButton = holder.querySelector('[data-cc-close-detail]');
      if(closeButton) closeButton.onclick = function(){ holder.innerHTML = '<h3>知识点详情</h3><p>点击图谱节点查看 L1/L2 讲解、前置关系与配题。</p>'; };
      var practiceButton = holder.querySelector('[data-cc-practice-node]');
      if(practiceButton) practiceButton.onclick = function(){ state.tab = 'practice'; state.chapter = node.parent_id || ''; state.node = nodeId; state.current = null; state.attempt = null; history.replaceState(null, '', '#' + courseUrl(state.course, 'practice')); renderCourse(); };
      holder.querySelectorAll('[data-cc-detail-question]').forEach(function(button){ button.onclick = function(){ state.tab = 'practice'; history.replaceState(null, '', '#' + courseUrl(state.course, 'practice')); renderCourse(); openQuestion(button.dataset.ccDetailQuestion); }; });
    }).catch(function(error){ if(root.toast) root.toast(error.message); });
  }

  function loadQuestions(){
    var token = requestToken;
    api('/api/learning/space/catalog/courses/' + encodeURIComponent(state.course) + '/questions').then(function(result){
      if(!mounted || token !== requestToken) return;
      state.questions = result.questions || [];
      paintQuestionList();
    }).catch(function(error){ if(root.toast) root.toast(error.message); });
  }

  function paintQuestionList(){
    var list = target && target.querySelector('[data-cc-question-list]');
    if(!list) return;
    var rows = state.questions;
    if(state.chapter){ rows = rows.filter(function(item){ var node = nodeMap((state.graph && state.graph.nodes) || [])[item.nodeId]; return node && node.parent_id === state.chapter; }); }
    if(state.node){ rows = rows.filter(function(item){ return item.nodeId === state.node; }); }
    list.innerHTML = rows.map(function(item){ return '<button type="button" data-cc-question="' + esc(item.id) + '">' + esc(item.prompt).slice(0, 70) + '<small>' + esc(item.topic || '') + ' · ' + esc(item.type) + '</small></button>'; }).join('') || '<span class="cc-meta">该范围内暂无已发布题目。</span>';
    list.querySelectorAll('[data-cc-question]').forEach(function(button){ button.onclick = function(){ openQuestion(button.dataset.ccQuestion); }; });
  }

  function openQuestion(questionId){
    var token = requestToken;
    api('/api/learning/space/catalog/questions/' + encodeURIComponent(questionId)).then(function(result){
      if(!mounted || token !== requestToken) return;
      state.current = result.question;
      state.attempt = null;
      renderCourse();
    }).catch(function(error){ if(root.toast) root.toast(error.message); });
  }

  function collectAnswer(question){
    if(question.type === 'fill'){ var fill = target.querySelector('[data-cc-fill]'); return fill ? fill.value.trim() : ''; }
    var selected = Array.prototype.slice.call(target.querySelectorAll('input[name="cc-answer"]:checked')).map(function(input){ return Number(input.value); });
    return question.type === 'multiple' ? selected.sort(function(a,b){return a-b;}) : (selected.length ? selected[0] : null);
  }

  function submitAnswer(){
    if(!state.current) return;
    var answer = collectAnswer(state.current);
    var button = target.querySelector('[data-cc-submit]');
    if(button) button.disabled = true;
    post('/api/learning/space/catalog/attempts', {questionId: state.current.id, questionVersion: state.current.version,
      scene: 'course', answer: answer, operationId: (root.crypto && root.crypto.randomUUID ? root.crypto.randomUUID() : 'cc-' + Date.now())}).then(function(result){
      state.attempt = result.attempt;
      renderCourse();
    }).catch(function(error){ if(root.toast) root.toast(error.message); if(button) button.disabled = false; });
  }

  function bindShelf(){
    if(!target) return;
    target.querySelectorAll('[data-cc-course]').forEach(function(button){ button.onclick = function(){ location.hash = 'space/learn/' + encodeURIComponent(button.dataset.ccCourse); }; });
  }

  root.XueyaCourseCenter = {mount: function(el, parts){ mount(el, parts); bindShelf(); }, unmount: unmount};
})(typeof globalThis !== 'undefined' ? globalThis : this);
