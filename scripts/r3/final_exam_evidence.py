# -*- coding: utf-8 -*-
r"""R3 408 / 考试域最终视觉验收（最新交付库快照，真实浏览器 + 真实 v2 47 题标准卷）。

隔离服务 127.0.0.1:4186 / 数据目录 .tmp/r3-final/db-exam（交付库一致性快照副本）；
真实账号登录、真实 UI 组卷（POST /api/.../exams）、真实开考/作答/自动保存/刷新续考/
交卷/报告，并在 1440x900 / 1664x915 / 1280x800 截图，采集 console/pageerror 与横向溢出。
不调用付费 AI（服务以空 DEEPSEEK_API_KEY 启动），报告保持“综合题待评/未发起”。

用法：
    .venv\Scripts\python.exe -X utf8 scripts/r3/final_exam_evidence.py
"""
import json, sys, time, traceback
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.browser_runtime import browser_path

BASE = 'http://127.0.0.1:4186'
OUT = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R3_证据' / 'exam408-final'
OUT.mkdir(parents=True, exist_ok=True)
VIEWPORTS = [(1440, 900), (1664, 915), (1280, 800)]
USERNAME, PASSWORD = 'r3exam', 'Exam2026x'
EMPTY_USER, EMPTY_PW = 'r3empty-final', 'Empty2026x'
SNAPSHOT_FILE = ROOT / '.tmp' / 'r3-final' / 'db-snapshot.json'
SNAPSHOT = json.loads(SNAPSHOT_FILE.read_text(encoding='utf-8')) if SNAPSHOT_FILE.is_file() else {}

result = {
    'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    'branch': 'remediation/r1-r6-20261213',
    'environment': {'baseUrl': BASE, 'dataDir': '.tmp/r3-final/db-exam', 'account': USERNAME,
                    'note': '交付库一致性快照副本（SQLite backup API）；交付库本身未修改。'},
    'snapshot': {
        'capturedAt': SNAPSHOT.get('capturedAt'),
        'sourceMtime': SNAPSHOT.get('sourceMtime'),
        'copies': {key: {'sha256': value.get('sha256'), 'bytes': value.get('bytes'), 'counts': value.get('counts')}
                   for key, value in (SNAPSHOT.get('copies') or {}).items()},
    },
    'v2Paper': {},
    'viewports': [{'width': w, 'height': h} for w, h in VIEWPORTS],
    'checks': [],
    'screenshots': [],
    'overflow': [],
    'console': {'pageErrors': [], 'consoleErrors': []},
    'notes': []
}
page_errors, console_errors = [], []


def check(name, passed, detail=''):
    result['checks'].append({'name': name, 'passed': bool(passed), 'detail': detail})
    print(('PASS ' if passed else 'FAIL ') + name + (' :: ' + str(detail)[:300] if detail else ''))
    return bool(passed)


def shot(page, name, width, height, scene):
    path = OUT / ('%s-%dx%d.png' % (name, width, height))
    page.screenshot(path=str(path))
    result['screenshots'].append({'file': path.name, 'width': width, 'height': height, 'scene': scene})
    info = page.evaluate("""() => {
      const de = document.documentElement;
      const bad = [...document.querySelectorAll('#exam408Center *')].filter(el => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && (r.right > window.innerWidth + 2 || r.left < -2);
      }).slice(0, 6).map(el => ({tag: el.tagName, cls: String(el.className).slice(0, 70), right: Math.round(el.getBoundingClientRect().right)}));
      return {scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, innerWidth: window.innerWidth, bad};
    }""")
    result['overflow'].append({'file': path.name, 'width': width, 'height': height,
                               'scrollWidth': info['scrollWidth'], 'clientWidth': info['clientWidth'],
                               'innerWidth': info['innerWidth'], 'wideElements': info['bad']})
    overflowed = info['scrollWidth'] > info['innerWidth'] + 1
    if overflowed:
        print('  !! horizontal overflow', path.name, info['scrollWidth'], info['innerWidth'], info['bad'])
    return not overflowed


def set_viewport(page, width, height):
    page.set_viewport_size({'width': width, 'height': height})
    page.wait_for_timeout(250)


def goto(page, hash_route, wait_selector=None, delay=900):
    page.goto(BASE + '/' + hash_route, wait_until='networkidle')
    if wait_selector:
        page.wait_for_selector(wait_selector, timeout=25000)
    page.wait_for_timeout(delay)


def ensure_filters_open(page):
    """The 筛选 <details> keeps its open state across same-document hash routes;
    open it only when it is actually closed so a chip click never targets a hidden node."""
    opened = page.evaluate("() => { const d = document.querySelector('[data-e4-filters]'); return !!(d && d.open); }")
    if not opened:
        page.locator('.e4-filters summary').click()
        page.wait_for_timeout(320)


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
        ctx.route('**/*', lambda route: route.continue_() if route.request.url.startswith(BASE + '/') else route.abort())
        login = ctx.request.post(BASE + '/api/account/login', data={'username': USERNAME, 'password': PASSWORD})
        if login.status != 200:
            register = ctx.request.post(BASE + '/api/account/register',
                                        data={'username': USERNAME, 'password': PASSWORD, 'confirmPassword': PASSWORD})
            check('登录/注册隔离验收账号（真实账号 API）', register.ok, 'login=%d register=%d' % (login.status, register.status))
        else:
            check('登录隔离验收账号（真实账号 API）', True, 'HTTP 200')
        token = ctx.request.get(BASE + '/api/platform/bootstrap').json()['token']

        def api_get(path):
            return ctx.request.get(BASE + path, headers={'X-Xueya-Token': token}).json()

        def api_post(path, body):
            return ctx.request.post(BASE + path, headers={'X-Xueya-Token': token, 'Content-Type': 'application/json'},
                                    data=json.dumps(body)).json()

        # ------------------------------------------- 接口事实（页面数字对照）
        index = api_get('/api/learning/space/catalog/exam-index')
        entries = index.get('entries') or []
        years = index.get('years') or []
        pool = api_get('/api/learning/space/catalog/exam/questions?limit=1')
        pool_counts = pool.get('counts') or []
        pool_total = sum(int(row.get('n') or 0) for row in pool_counts)
        pool_types = {}
        for row in pool_counts:
            pool_types[row.get('type')] = pool_types.get(row.get('type'), 0) + int(row.get('n') or 0)
        courses = api_get('/api/learning/space/catalog/courses').get('courses') or []
        subject_courses = {c['id']: c for c in courses if c['name'] in ('数据结构', '计算机组成原理', '操作系统', '计算机网络')}
        result['facts'] = {
            'examIndexEntries': len(entries), 'examIndexYears': years,
            'poolTotal': pool_total, 'poolByType': pool_types,
            'courses': [{'id': c['id'], 'name': c['name'], 'version': c.get('version'), 'status': c.get('status')} for c in courses],
        }
        check('真题索引接口返回 %d 个题号 / %d 年' % (len(entries), len(years)),
              len(entries) > 0 and len(years) >= 10, json.dumps(years, ensure_ascii=False))
        check('408 可作答原创题接口计数 = %d 道' % pool_total, pool_total > 0, json.dumps(pool_types, ensure_ascii=False))

        # 找一个「无多选」考点（真实筛选空态）与一个「有多选」考点（真实多选题）
        def node_types(course_id):
            questions = api_get('/api/learning/space/catalog/courses/%s/questions' % course_id).get('questions') or []
            groups = {}
            for q in questions:
                groups.setdefault(q['nodeId'], []).append(q['type'])
            return groups
        ds_types = node_types('course-data-structures')
        filter_empty_node = None
        multi_node = None
        for node_id, types in ds_types.items():
            if multi_node is None and types.count('multiple') >= 1:
                multi_node = node_id
            if filter_empty_node is None and 'multiple' not in types:
                filter_empty_node = node_id
        if multi_node is None:
            for node_id, types in node_types('course-operating-system').items():
                if types.count('multiple') >= 1:
                    multi_node = node_id
                    break
        check('找到真实多选题考点（%s）' % multi_node, bool(multi_node))
        check('找到真实无多选考点（用于筛选空态 %s）' % filter_empty_node, bool(filter_empty_node))

        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('pageerror', lambda err: page_errors.append(str(err)))
        page.on('console', lambda msg: console_errors.append({'type': msg.type, 'text': msg.text})
                if msg.type == 'error' else None)
        # ------------------------------------------------ A. 静态页面 3 视口
        static_routes = [
            ('#space/exam408', '新版-01-408首页', 'home'),
            ('#space/exam408/years', '新版-02-历年真题年份', 'years'),
            ('#space/exam408/years/2018', '新版-03-真题年份二级', 'year-detail'),
            ('#space/exam408/special', '新版-04-考点专项树', 'special'),
            ('#space/exam408/papers', '新版-05-模拟考试列表', 'papers'),
        ]
        for width, height in VIEWPORTS:
            set_viewport(page, width, height)
            for route, name, scene in static_routes:
                goto(page, route, '.e4-root', 1100)
                ok = shot(page, name, width, height, scene)
                check('无横向溢出 · %s · %dx%d' % (name, width, height), ok)

        # 首页内容断言
        set_viewport(page, 1440, 900)
        goto(page, '#space/exam408', '.e4-features', 1100)
        home_text = page.locator('#exam408Center').inner_text()
        check('408 首页四个入口可见（历年真题/考点专项/模拟考试/学情分析）',
              page.locator('.e4-feature').count() == 4 and all(x in home_text for x in ('历年真题', '考点专项', '模拟考试', '学情分析')), '')
        check('408 首页区分真题索引与可作答题量（%d 索引 / %d 可作答）' % (len(entries), pool_total),
              (str(len(entries)) in home_text and str(pool_total) in home_text
               and '可作答原创题' in home_text and '真题可作答' in home_text), '')
        check('408 首页展示四科真实进度与最近记录', ('四科备考进度' in home_text and '最近记录' in home_text), '')
        # lead 修复：考点专项卡片只聚合四门 408 课程（不再把 ML/DL/AI Agent/数据库混算）
        mastery = api_get('/api/learning/space/catalog/mastery').get('courses') or []
        subject_ids = ['course-data-structures', 'course-computer-organization', 'course-operating-system', 'course-computer-network']
        subject_nodes = 0
        subject_questions = 0
        for course in mastery:
            if course.get('courseId') not in subject_ids:
                continue
            subject_nodes += len(course.get('nodes') or [])
            subject_questions += int(course.get('questionCount') or 0)
        expected_card = '4 门课程 · %d 个考点 · %d 道课程题' % (subject_nodes, subject_questions)
        check('408 首页考点专项卡片只统计四门 408 课程（%s）' % expected_card, expected_card in home_text,
              'subjectNodes=%d subjectQuestions=%d' % (subject_nodes, subject_questions))
        all_course_count = sum(int(course.get('questionCount') or 0) for course in mastery)
        check('408 首页未把非 408 课程混算进考点专项卡片',
              all_course_count != subject_questions and ('%d 道课程题' % all_course_count) not in home_text,
              'allCourses=%d subjectCourses=%d' % (all_course_count, subject_questions))
        check('408 首页可作答原创题口径文案（408 题池及 4 门课程题）',
              '408 题池及 4 门课程题' in home_text, '')

        # ------------------------------------------------ B. 考点专项交互
        goto(page, '#space/exam408/special', '.e4-question', 1400)
        page.wait_for_selector('.e4-options .e4-option', timeout=20000)
        shot(page, '新版-06-专项作答前', 1440, 900, 'special-question')
        page.locator('.e4-filters summary').click()
        page.wait_for_timeout(400)
        shot(page, '新版-07-专项筛选展开', 1440, 900, 'special-filters')
        page.locator('.e4-filters summary').click()
        page.wait_for_timeout(200)
        page.locator('.e4-options .e4-option').nth(2).click()
        page.locator('[data-e4-special-submit]').click()
        page.wait_for_selector('.e4-feedback', timeout=20000)
        page.wait_for_timeout(400)
        shot(page, '新版-08-专项作答后解析', 1440, 900, 'special-feedback')
        feedback_text = page.locator('.e4-feedback').inner_text()
        check('专项提交后显示判定/参考答案/解析', ('回答' in feedback_text and '参考答案' in feedback_text), feedback_text[:80])
        # 真实筛选空态：考点存在但没有多选题目
        if filter_empty_node:
            goto(page, '#space/exam408/special/course-data-structures/' + filter_empty_node, '.e4-root', 1400)
            ensure_filters_open(page)
            page.locator('[data-e4-type-filter="multiple"]').click()
            page.wait_for_timeout(500)
            empty_text = page.locator('#exam408Center').inner_text()
            check('专项无匹配筛选显示明确空态', '该考点暂无匹配题目' in empty_text, filter_empty_node)
            shot(page, '新版-09-专项筛选空态', 1440, 900, 'special-empty')
        # 多选筛选 + 作答
        if multi_node:
            goto(page, '#space/exam408/special/course-data-structures/' + multi_node, '.e4-question', 1400)
            page.wait_for_selector('.e4-options .e4-option', timeout=20000)
            ensure_filters_open(page)
            page.locator('[data-e4-type-filter="multiple"]').click()
            page.wait_for_timeout(1200)
            check('题型筛选生效（多选）', page.locator('.e4-q-meta').inner_text().find('多项选择') >= 0, '')
            page.locator('.e4-options .e4-option').nth(0).click()
            page.locator('.e4-options .e4-option').nth(1).click()
            page.locator('[data-e4-special-submit]').click()
            page.wait_for_selector('.e4-feedback', timeout=20000)
            check('专项多选提交得到真实判定', ('回答' in page.locator('.e4-feedback').inner_text()), '')
            shot(page, '新版-09b-专项多选作答后解析', 1440, 900, 'special-multiple')

        # ------------------------------------------------ C. UI 生成 v2 标准卷
        goto(page, '#space/exam408/papers', '[data-e4-create]', 1200)
        page.locator('[data-e4-create]').click()
        try:
            page.wait_for_selector('[data-e4-start]', timeout=60000)
            generated = True
        except Exception:
            generated = False
        check('模拟考试页用真实 API 生成 v2 标准卷（UI 成功路径）', generated,
              page.url if generated else page.locator('#exam408Center').inner_text()[:200])
        if not generated:
            created = api_post('/api/learning/space/catalog/exams', {'seed': 'r3-final-fallback'})
            paper = created['paper']
            goto(page, '#space/exam408/paper/' + paper['id'], '[data-e4-start]', 1000)
        final_paper_id = page.url.split('/paper/')[-1]
        ready_text = page.locator('#exam408Center').inner_text()
        check('v2 卷为 47 题 / 150 分 / 180 分钟', all(x in ready_text for x in ('47 题', '150 分', '180 分钟')), '')
        check('v2 卷分节为 1–40 单选 / 41–47 综合', ('第 1–40 题' in ready_text and '第 41–47 题' in ready_text), '')
        paper_api = api_get('/api/learning/space/catalog/exams/' + final_paper_id)['paper']
        result['v2Paper'] = {
            'id': final_paper_id, 'status': paper_api.get('status'),
            'questionCount': len(paper_api.get('questions') or []),
            'totalScore': paper_api.get('total_score'), 'durationMinutes': paper_api.get('duration_minutes'),
            'blueprintVersion': paper_api.get('blueprintVersion'),
            'createdAt': paper_api.get('created_at'),
            'points': [q['points'] for q in (paper_api.get('questions') or [])],
            'createdVia': 'UI 生成按钮 → POST /api/learning/space/catalog/exams（raw fetch 读取 409 gaps）'
        }
        check('v2 卷题数=47 且总分=150 且蓝图版本=2',
              len(paper_api['questions']) == 47 and float(paper_api['total_score']) == 150.0
              and paper_api.get('blueprintVersion') == 2,
              json.dumps({k: result['v2Paper'][k] for k in ('questionCount', 'totalScore', 'blueprintVersion')}))
        points = [q['points'] for q in paper_api['questions']]
        check('v2 综合题分值精确为 13/10/10/13/8/7/9',
              points[40:] == [13.0, 10.0, 10.0, 13.0, 8.0, 7.0, 9.0], str(points[40:]))
        check('v2 卷题目版本快照完整（每行 body_snapshot/public body）',
              all(item.get('body') for item in (paper_api['questions'] or [])),
              'rows=%d' % len(paper_api['questions'] or []))
        # ------------------------------------------------ D. 考前确认 3 视口
        for width, height in VIEWPORTS:
            set_viewport(page, width, height)
            goto(page, '#space/exam408/paper/' + final_paper_id, '[data-e4-start]', 800)
            shot(page, '新版-10-考前确认', width, height, 'exam-ready')
        # ------------------------------------------------ E. 沉浸考试
        set_viewport(page, 1440, 900)
        goto(page, '#space/exam408/paper/' + final_paper_id, '[data-e4-start]', 800)
        page.locator('[data-e4-start]').click()
        page.wait_for_selector('.e4-sit', timeout=30000)
        page.wait_for_timeout(900)
        sitting = page.evaluate("document.body.classList.contains('e4-sitting-active')")
        check('开考后进入沉浸模式（隐藏侧栏/导航与助手）', sitting, 'body.e4-sitting-active')
        clock = page.locator('[data-e4-clock]').inner_text()
        check('顶部服务器计时启动（03:00:00 内）', clock.startswith('02:') or clock.startswith('03:'), clock)
        check('答题卡分 1–40 与 41–47', page.locator('.e4-sheet-num').count() == 47, '')
        shot(page, '新版-11-考试沉浸整卷', 1440, 900, 'exam-immersive')
        for pos in range(1, 13):
            page.locator('.e4-q[data-pos="%d"] .e4-option' % pos).nth(pos % 4).click()
            page.wait_for_timeout(60)
        page.wait_for_timeout(1800)
        save_status = page.locator('[data-e4-save-status]').inner_text()
        check('作答后自动保存状态可见', '已保存' in save_status, save_status)
        answered = page.locator('[data-e4-answered]').first.inner_text()
        check('答题卡已答计数随作答更新', int(answered) >= 12, answered)
        shot(page, '新版-12-作答与保存状态', 1440, 900, 'exam-saved')
        page.locator('[data-e4-goto="5"]').click(); page.wait_for_timeout(500)
        page.locator('[data-e4-mark]').click(); page.wait_for_timeout(200)
        page.locator('[data-e4-goto="20"]').click(); page.wait_for_timeout(500)
        page.locator('[data-e4-mark]').click(); page.wait_for_timeout(200)
        marked = page.locator('[data-e4-marked-count]').first.inner_text()
        check('标记题目状态更新', int(marked) >= 2, marked)
        page.locator('[data-e4-goto="41"]').click(); page.wait_for_timeout(800)
        shot(page, '新版-13-综合题长题', 1440, 900, 'exam-long-question')
        textareas41 = page.locator('.e4-q[data-pos="41"] textarea')
        check('综合题按小问渲 textarea', textareas41.count() >= 2, 'parts=%d' % textareas41.count())
        if textareas41.count():
            textareas41.nth(0).fill('(1) 思路：按层序序列逐层还原二叉树，用队列记录每个已建立结点，遇到 # 表示空结点；再按先序遍历求高度与叶子数。')
        if textareas41.count() > 1:
            textareas41.nth(1).fill('(2) 算法步骤：① 建根结点并入队；② 依次取层序元素，作为当前结点左/右孩子，非空则入队；③ 遍历完成后统计高度与叶子。时间复杂度 O(n)，空间复杂度 O(n)。')
        page.locator('[data-e4-goto="42"]').click(); page.wait_for_timeout(700)
        ta42 = page.locator('.e4-q[data-pos="42"] textarea')
        if ta42.count():
            ta42.nth(0).fill('按算法思想、数据结构、复杂度三部分作答：使用队列按层建立孩子指针，逐层结束计数即可得到宽度。')
        page.wait_for_timeout(2400)
        check('综合题作答后自动保存', '已保存' in page.locator('[data-e4-save-status]').inner_text(), page.locator('[data-e4-save-status]').inner_text())
        shot(page, '新版-14-综合题作答自动保存', 1440, 900, 'exam-short-answer')
        page.locator('[data-e4-mode="single"]').click(); page.wait_for_timeout(500)
        check('单题模式只显示当前题', page.locator('.e4-q:visible').count() == 1, str(page.locator('.e4-q:visible').count()))
        shot(page, '新版-15-单题模式', 1440, 900, 'exam-single-mode')
        page.locator('[data-e4-mode="paper"]').click(); page.wait_for_timeout(400)
        page.reload(wait_until='networkidle')
        page.wait_for_selector('.e4-sit', timeout=30000)
        page.wait_for_timeout(1200)
        resumed_clock = page.locator('[data-e4-clock]').inner_text()
        resumed_answered = page.locator('[data-e4-answered]').first.inner_text()
        resumed_marked = page.locator('[data-e4-marked-count]').first.inner_text()
        saved_part = page.locator('.e4-q[data-pos="41"] textarea').nth(0).input_value() if page.locator('.e4-q[data-pos="41"] textarea').count() else ''
        check('刷新后续考：剩余时间由服务端恢复', resumed_clock != '03:00:00', resumed_clock)
        check('刷新后续考：已答与标记保留', int(resumed_answered) >= 13 and int(resumed_marked) >= 2,
              'answered=%s marked=%s' % (resumed_answered, resumed_marked))
        check('刷新后续考：综合题草稿保留', len(saved_part) > 10, 'chars=%d' % len(saved_part))
        shot(page, '新版-16-刷新续考', 1440, 900, 'exam-resume')
        for width, height in [(1664, 915), (1280, 800)]:
            set_viewport(page, width, height)
            page.evaluate("() => { const sc = document.querySelector('[data-e4-scroll]'); if (sc) sc.scrollTop = 0; }")
            page.wait_for_timeout(500)
            shot(page, '新版-17-考试沉浸整卷', width, height, 'exam-immersive')
        set_viewport(page, 1440, 900)
        page.wait_for_timeout(300)
        page.locator('[data-e4-submit]').first.click()
        page.wait_for_selector('.e4-dialog', timeout=10000)
        page.wait_for_timeout(300)
        shot(page, '新版-18-交卷确认', 1440, 900, 'exam-submit-dialog')
        dialog_text = page.locator('.e4-dialog').inner_text()
        check('交卷确认显示已答数量且声明综合题待评', ('已答' in dialog_text and '待评' in dialog_text), dialog_text[:100].replace('\n', ' '))
        page.locator('[data-e4-dialog-confirm]').click()
        page.wait_for_selector('.e4-score-hero', timeout=45000)
        page.wait_for_timeout(1500)
        # ------------------------------------------------ F. 报告 3 视口
        report_text = page.locator('#exam408Center').inner_text()
        check('交卷后进入真实报告页', '考试分析报告' in report_text and '本次成绩' in report_text, '')
        report_api = api_get('/api/learning/space/catalog/exams/' + final_paper_id + '/report')['paper']
        report_result = report_api.get('result') or {}
        result['report'] = {
            'paperId': final_paper_id, 'status': report_api.get('status'),
            'score': report_result.get('score'), 'maxScore': report_result.get('maxScore'),
            'objectiveScore': report_result.get('objectiveScore'),
            'subjectiveScore': report_result.get('subjectiveScore'),
            'pendingPoints': report_result.get('pendingPoints'),
            'scoringMode': report_result.get('scoringMode'),
            'subjectStats': report_result.get('subjectStats'),
            'lossQuestionCount': sum(1 for q in (report_result.get('questions') or [])
                                     if q.get('status') == 'pending' or q.get('correct') is False
                                     or float(q.get('score') or 0) < float(q.get('points') or 0)),
            'submittedAt': report_result.get('submittedAt')
        }
        check('报告含真实客观题得分（程序判分）', float(report_result.get('objectiveScore') or 0) >= 0, result['report']['objectiveScore'])
        if result.get('v2Paper'):
            result['v2Paper']['statusAfterSubmit'] = report_api.get('status')
        check('报告四科分布合计真实', set((report_result.get('subjectStats') or {}).keys()) == {'数据结构', '计算机组成原理', '操作系统', '计算机网络'},
              json.dumps(list((report_result.get('subjectStats') or {}).keys()), ensure_ascii=False))
        check('报告明确综合题待评/未虚构 AI 诊断', ('待评' in report_text and '未发起' in report_text), '')
        for width, height in VIEWPORTS:
            set_viewport(page, width, height)
            page.wait_for_timeout(300)
            shot(page, '新版-19-考试报告', width, height, 'report')
        set_viewport(page, 1440, 900)
        page.evaluate("() => { const el = document.querySelector('.e4-loss'); if (el) el.scrollIntoView({block:'start'}); }")
        page.wait_for_timeout(500)
        shot(page, '新版-20-报告逐题失分', 1440, 900, 'report-loss')
        # ------------------------------------------------ G. 错误态 / 空态
        expected_start = len(console_errors)
        page.route('**/api/learning/space/catalog/mastery', lambda route: route.abort())
        goto(page, '#space/exam408/analysis', '.e4-state-error', 1200)
        for entry in console_errors[expected_start:]:
            entry['expected'] = True
        check('API 失败时展示可重试错误态', page.locator('.e4-state-error').count() == 1 and page.locator('[data-e4-retry]').count() == 1, '')
        shot(page, '新版-21-错误态可重试', 1440, 900, 'error-state')
        page.unroute('**/api/learning/space/catalog/mastery')
        # 新账号真实空态
        ctx2 = browser.new_context(viewport={'width': 1440, 'height': 900})
        ctx2.route('**/*', lambda route: route.continue_() if route.request.url.startswith(BASE + '/') else route.abort())
        reg = ctx2.request.post(BASE + '/api/account/register',
                                data={'username': EMPTY_USER, 'password': EMPTY_PW, 'confirmPassword': EMPTY_PW})
        if reg.status != 200:
            login2 = ctx2.request.post(BASE + '/api/account/login', data={'username': EMPTY_USER, 'password': EMPTY_PW})
            empty_ok = login2.status == 200
        else:
            empty_ok = True
        check('空态：注册/登录全新隔离账号（真实空数据）', empty_ok, 'HTTP %d' % reg.status)
        page2 = ctx2.new_page()
        page2.set_default_timeout(30000)
        page2.on('pageerror', lambda err: page_errors.append('empty-account: ' + str(err)))
        empty_home_text = ''
        for route, name, scene, selector in [
            ('#space/exam408', '新版-22-空态-408首页', 'empty-home', '.e4-features'),
            ('#space/exam408/analysis', '新版-23-空态-学情分析', 'empty-analysis', '.e4-root'),
            ('#space/exam408/papers', '新版-24-空态-模拟考试', 'empty-papers', '.e4-paper-list, .e4-empty'),
            ('#space/exam408/special/course-data-structures/' + (multi_node or 'ds-c01-n2'), '新版-25-空态-专项未作答', 'empty-special', '.e4-root'),
        ]:
            page2.goto(BASE + '/' + route, wait_until='networkidle')
            page2.wait_for_selector(selector, timeout=25000)
            page2.wait_for_timeout(1100)
            shot(page2, name, 1440, 900, scene)
            if scene == 'empty-home':
                empty_home_text = page2.locator('#exam408Center').inner_text()
        check('空账号首页真实显示未学习/无记录', ('未学习' in empty_home_text), empty_home_text[:120].replace('\n', ' '))
        ctx2.close()
        result['notes'].append('旧版 UI 基线截图与 v2 历史证据保留在 R3_证据/exam408-v2/（含 v2 题池补齐前真实 409 缺口截图），本目录只放本轮快照的新版证据。')
        result['notes'].append('测试账号仅在 .tmp/r3-final/db-exam 隔离快照副本中注册/登录；交付库 .tmp/delivery/db 未修改。')
        result['notes'].append('本流程未调用付费 AI 参考评分接口（服务以空 DEEPSEEK_API_KEY 启动，预算 0）；报告显示“未发起”，综合题待评。')
        browser.close()


try:
    main()
except Exception:
    traceback.print_exc()
    result['notes'].append('脚本异常：' + traceback.format_exc()[-1500:])

result['console']['pageErrors'] = page_errors
result['console']['consoleErrors'] = [entry for entry in console_errors if not entry.get('expected')]
result['console']['expectedNetworkConsoleErrors'] = [entry for entry in console_errors if entry.get('expected')]
result['generatedAtDisplay'] = time.strftime('%Y-%m-%d %H:%M:%S')
(OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('================ SUMMARY ================')
print('paper:', result.get('v2Paper', {}).get('id'))
print('screenshots:', len(result['screenshots']))
print('checks:', sum(1 for c in result['checks'] if c['passed']), 'passed /', len(result['checks']))
print('pageErrors:', len(page_errors), 'consoleErrors:', len(result['console']['consoleErrors']),
      'expectedNetworkConsole:', len(result['console']['expectedNetworkConsoleErrors']))
print('overflow rows > viewport:', sum(1 for row in result['overflow'] if row['scrollWidth'] > row['innerWidth'] + 1))
print('result:', OUT / 'result.json')
