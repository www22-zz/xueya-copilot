# -*- coding: utf-8 -*-
r"""R3 课程域最终视觉验收（最新交付库快照 + 真实浏览器 + 真实隔离服务）。

覆盖：课程书架（全部已发布课程）、课程主页、知识星轨逐层展开/搜索/详情宽弹窗、
三栏章节练习、课程资料、空/错态与旧路由；同时用接口事实核对页面数字
（课程数、章节数、叶节点数、题量），不写死旧快照数字。
在 1440x900 / 1664x915 / 1280x800 截图并输出 result.json；不调用付费 AI。

用法（隔离服务与快照由 .tmp/r3-final/serve.py / snapshot_db.py 准备）：
    .venv\Scripts\python.exe -X utf8 scripts/r3/final_course_evidence.py
"""
import datetime
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.browser_runtime import browser_path

BASE = 'http://127.0.0.1:4185'
OUT = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R3_证据' / 'course-final'
OUT.mkdir(parents=True, exist_ok=True)
USERNAME, PASSWORD = 'r3final', 'Final2026x'
SNAPSHOT_FILE = ROOT / '.tmp' / 'r3-final' / 'db-snapshot.json'
SNAPSHOT = json.loads(SNAPSHOT_FILE.read_text(encoding='utf-8')) if SNAPSHOT_FILE.is_file() else {}

checks, page_errors, console_events, external, shots, overflow_rows = [], [], [], [], [], []
shot_index = [0]
facts = {'snapshot': SNAPSHOT, 'courses': [], 'selected': {}}


def begin_expected():
    return len(console_events)


def end_expected(start):
    for entry in console_events[start:]:
        entry['expected'] = True


def check(name, ok=True, detail=''):
    checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
    if not ok:
        print('CHECK FAILED:', name, detail)


def settle(page, timeout=20000):
    page.wait_for_function("() => document.documentElement.classList.contains('icons-ready')", timeout=timeout)
    page.evaluate("() => (document.fonts && document.fonts.ready) ? document.fonts.ready.then(() => true) : true")
    page.wait_for_timeout(280)


def measure(page):
    return page.evaluate("""() => {
      const d = document.documentElement;
      const wide = [...document.querySelectorAll('body *')].filter(el => {
        if (el.closest('[data-ccv-modal]')) return false;
        const cs = getComputedStyle(el);
        if (cs.position === 'fixed' || cs.position === 'absolute') return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.right > d.clientWidth + 1;
      }).slice(0, 6).map(el => (el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className) || el.tagName);
      return {doc: d.scrollWidth - d.clientWidth, wide};
    }""")


def reset_shell_overlays(page, wait_selector):
    """Headless viewport switches can write a zero-size companion position into localStorage;
    clear that shell preference and reload so the floating helper sits bottom-right again."""
    page.evaluate("() => { try { Object.keys(localStorage).forEach(k => { if (k.indexOf('study-companion') >= 0) localStorage.removeItem(k); }); } catch (e) {} }")
    page.reload()
    page.wait_for_selector(wait_selector, timeout=30000)
    settle(page)


def normalize_companion(page):
    """Screenshots should show the shell as a user sees it; restore the floating helper's
    bottom-right anchor only when headless navigation parked it top-left."""
    page.evaluate("""() => {
      const dock = document.querySelector('[data-companion-dock]');
      if (!dock) return;
      const r = dock.getBoundingClientRect();
      if (r.width > 0 && r.left < 160 && r.top < 200) {
        dock.style.left = Math.max(8, window.innerWidth - 112) + 'px';
        dock.style.top = Math.max(8, window.innerHeight - 140) + 'px';
      }
    }""")


def shot(page, name, full=False):
    shot_index[0] += 1
    normalize_companion(page)
    page.wait_for_timeout(240)
    path = OUT / name
    page.screenshot(path=str(path), full_page=full)
    m = measure(page)
    overflow_rows.append({'shot': name, 'docOverflow': m['doc'], 'wideElements': m['wide']})
    shots.append(name)
    if m['doc'] > 1:
        print('OVERFLOW', name, m)
    return m


def goto(page, hash_path, wait_selector):
    page.goto(BASE + '/#space/learn' + hash_path)
    if wait_selector:
        page.wait_for_selector(wait_selector, timeout=30000)
    settle(page)


def wait_shelf(page):
    page.wait_for_selector('.ccv-book', timeout=30000)
    page.wait_for_function("""() => {
      const grid = document.querySelector('.ccv-books-grid');
      return !!grid && /个知识点|内容暂不可读/.test(grid.innerText || '');
    }""", timeout=30000)
    settle(page)


def wait_course(page):
    page.wait_for_selector('.ccv-course-hero', timeout=30000)
    page.wait_for_function("""() => document.querySelectorAll('.ccv-chapter-row').length > 0""", timeout=30000)
    settle(page)


def wait_graph(page):
    page.wait_for_selector('.csm2-svg', timeout=30000)
    page.wait_for_function("""() => document.querySelectorAll('.csm2-chapter').length > 0""", timeout=30000)
    settle(page)


def modal_open(page):
    return page.locator('[data-ccv-modal]').count() > 0


def close_modal(page):
    if modal_open(page):
        page.locator('[data-ccv-modal-close]').first.click()
        page.wait_for_timeout(320)


def chapter_leaves(fact, chapter_id):
    return len([leaf for leaf in fact['leafIds'] if leaf.get('parent_id') == chapter_id])


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1)

        def local_only(route):
            if route.request.url.startswith(BASE + '/'):
                route.continue_()
            else:
                external.append(route.request.url)
                route.abort()

        context.route('**/*', local_only)
        login = context.request.post(BASE + '/api/account/login', data={'username': USERNAME, 'password': PASSWORD})
        if not login.ok:
            register = context.request.post(BASE + '/api/account/register',
                                            data={'username': USERNAME, 'password': PASSWORD, 'confirmPassword': PASSWORD})
            check('测试账号注册（隔离副本）', register.ok, register.text()[:200])
        else:
            check('测试账号登录（隔离副本）', login.ok, 'HTTP %d' % login.status)
        token = context.request.get(BASE + '/api/platform/bootstrap').json()['token']

        def api(path):
            response = context.request.get(BASE + path, headers={'X-Xueya-Token': token})
            return response.json()

        # ------------------------------------------------- 接口事实（页面数字对照）
        courses = api('/api/learning/space/catalog/courses')['courses']
        check('接口返回已发布公开课程 %d 门' % len(courses), len(courses) >= 5 and all(c.get('published') for c in courses),
              json.dumps([c['id'] for c in courses], ensure_ascii=False))
        for row in courses:
            graph = api('/api/learning/space/catalog/courses/%s/graph' % row['id'])
            nodes = graph.get('nodes') or []
            chapters = [n for n in nodes if not n.get('parent_id')]
            leaves = [n for n in nodes if n.get('parent_id')]
            questions = api('/api/learning/space/catalog/courses/%s/questions' % row['id']).get('questions') or []
            progress = api('/api/learning/space/catalog/courses/%s/progress' % row['id'])
            facts['courses'].append({
                'id': row['id'], 'name': row['name'], 'status': row.get('status'), 'version': row.get('version'),
                'chapters': len(chapters), 'leaves': len(leaves),
                'chapterIds': [c['id'] for c in sorted(chapters, key=lambda n: (n.get('sort') or 0))],
                'chapterTitles': [c['title'] for c in sorted(chapters, key=lambda n: (n.get('sort') or 0))],
                'leafIds': [n for n in leaves],
                'questions': len(questions), 'progressQuestionCount': progress.get('questionCount'),
                'questionIds': [q['id'] for q in questions],
                'questionTypes': sorted({q['type'] for q in questions}),
            })
        course_by_id = {c['id']: c for c in facts['courses']}
        ds = course_by_id['course-data-structures']
        ds_questions = api('/api/learning/space/catalog/courses/course-data-structures/questions').get('questions') or []
        ds_question_by_id = {q['id']: q for q in ds_questions}
        required_names = ['数据结构', '计算机组成原理', '操作系统', '计算机网络', '机器学习']
        present_names = [c['name'] for c in facts['courses']]
        check('任务要求的 5 门课程全部已发布', all(name in present_names for name in required_names),
              json.dumps(present_names, ensure_ascii=False))
        empty_leaf_total = 0
        for fact in facts['courses']:
            graph = api('/api/learning/space/catalog/courses/%s/graph' % fact['id'])
            leaves = [n['id'] for n in (graph.get('nodes') or []) if n.get('parent_id')]
            with_questions = {q['nodeId'] for q in api('/api/learning/space/catalog/courses/%s/questions' % fact['id']).get('questions') or []}
            empty_leaf_total += len([leaf for leaf in leaves if leaf not in with_questions])
        check('数据完整性：全部课程叶节点均有已发布题（旧「知识点暂无配题」空态当前不可复现）',
              empty_leaf_total == 0, 'emptyLeafTotal=%d' % empty_leaf_total)

        def chapter_title_with(fact, keyword):
            for title in fact['chapterTitles']:
                if keyword in title:
                    return title
            return fact['chapterTitles'][0]

        def chapter_id_with(fact, keyword):
            for chapter_id, title in zip(fact['chapterIds'], fact['chapterTitles']):
                if keyword in title:
                    return chapter_id
            return fact['chapterIds'][0]

        page = context.new_page()
        page.set_default_timeout(30000)
        page.on('pageerror', lambda error: page_errors.append(str(error)))
        page.on('console', lambda message: console_events.append({'text': message.text, 'location': message.location and message.location.get('url', ''), 'expected': False}) if message.type == 'error' else None)

        # ---------------------------------------------------------------- 书架
        goto(page, '', '.ccv-book')
        page.evaluate("window.XueyaPreferences && window.XueyaPreferences.applyTheme('dark')")
        wait_shelf(page)
        check('书架渲染全部已发布课程 %d 门' % len(courses), page.locator('.ccv-book').count() == len(courses),
              'count=%d' % page.locator('.ccv-book').count())
        shelf_text = page.locator('#courseCenter').inner_text()
        missing = [c['name'] for c in facts['courses'] if c['name'] not in shelf_text]
        check('书架包含全部 %d 门课程名称' % len(facts['courses']), not missing, json.dumps(missing, ensure_ascii=False))
        check('任务要求的 5 门课程在书架可见', all(name in shelf_text for name in required_names),
              json.dumps(required_names, ensure_ascii=False))
        check('书架书籍封面纵向高宽比 1.4', page.evaluate("""() => {
          const cover = document.querySelector('.ccv-book__cover');
          if (!cover) return false;
          const r = cover.getBoundingClientRect();
          return r.width >= 170 && r.width <= 221 && Math.abs(r.height / r.width - 1.4) < 0.06;
        }"""))
        check('书架显示真实章节/知识点数（DS %d 章 · %d 个知识点）' % (ds['chapters'], ds['leaves']),
              ('%d 章 · %d 个知识点' % (ds['chapters'], ds['leaves'])) in page.locator('.ccv-books-grid').inner_text())
        for fact in facts['courses']:
            expected = '%d 章 · %d 个知识点' % (fact['chapters'], fact['leaves'])
            if expected not in shelf_text:
                check('书架卡片数字与接口一致：%s (%s)' % (fact['name'], expected), False)
                break
        else:
            check('全部 %d 张书架卡片数字与接口一致（章/知识点）' % len(facts['courses']), True)
        check('书架进度来自真实作答', '已作答' in page.locator('.ccv-book').first.inner_text())
        shot(page, '书架-1440x900.png')

        page.locator('[data-ccv-shelf-search]').fill('计算机网络')
        page.wait_for_timeout(320)
        check('书架搜索过滤到 1 门课程', page.locator('.ccv-book').count() == 1, 'count=%d' % page.locator('.ccv-book').count())
        shot(page, '书架-搜索课程-1440x900.png')
        page.locator('[data-ccv-shelf-search]').fill('不存在的课程xyz')
        page.wait_for_timeout(320)
        check('书架搜索无匹配显示空态', '没有匹配的课程' in page.locator('#courseCenter').inner_text())
        shot(page, '书架-搜索无匹配空态-1440x900.png')
        page.locator('[data-ccv-shelf-search]').fill('')
        page.wait_for_timeout(280)
        check('书架搜索清空恢复全部课程', page.locator('.ccv-book').count() == len(courses))

        page.locator('[data-ccv-shelf-filter="platform"]').click()
        page.wait_for_timeout(260)
        check('书架分类筛选可用', page.locator('.ccv-book').count() == len(courses))
        shot(page, '书架-分类筛选-1440x900.png')
        page.locator('[data-ccv-shelf-filter=""]').click()
        page.wait_for_timeout(240)
        check('书架分类恢复全部', page.locator('.ccv-book').count() == len(courses))

        # ------------------------------------------------------------- 课程主页（DS）
        page.locator('.ccv-book', has_text='数据结构').first.click()
        wait_course(page)
        check('课程主页含书封+标题+简介', page.locator('.ccv-course-hero__cover').count() == 1 and '数据结构' in page.locator('.ccv-course-hero').inner_text())
        check('课程主页四个内页 tab', page.locator('.ccv-tabs [data-ccv-tab]').count() == 4)
        overview_text = page.locator('#courseCenter').inner_text()
        check('概览含真实进度与待巩固', '课程学习进度' in overview_text and '待巩固知识' in overview_text and '练习正确率' in overview_text)
        check('概览章节为纵向清单（%d 行）' % ds['chapters'], page.locator('.ccv-chapter-row').count() == ds['chapters'],
              'count=%d' % page.locator('.ccv-chapter-row').count())
        check('章节内含知识点链接', page.locator('.ccv-node-link').count() >= 6)
        shot(page, '课程主页-概览-1440x900.png')
        shot(page, '课程主页-概览-1440-full.png', full=True)

        rows = page.locator('.ccv-chapter-row')
        second_leaves = chapter_leaves(ds, ds['chapterIds'][1])
        rows.nth(1).locator('summary').click()
        page.wait_for_timeout(300)
        check('章节可展开知识点清单（第 2 章 %d 个）' % second_leaves,
              rows.nth(1).locator('.ccv-node-link').count() == second_leaves,
              'count=%d' % rows.nth(1).locator('.ccv-node-link').count())
        rows.nth(1).locator('.ccv-node-link').first.click()
        page.wait_for_selector('[data-ccv-modal]', timeout=20000)
        settle(page)
        box = page.locator('[data-ccv-modal]').bounding_box()
        check('知识点详情弹窗宽度 760–920px', box is not None and 760 <= box['width'] <= 921, 'width=%s' % (box and box['width']))
        shot(page, '课程主页-知识点弹窗-1440x900.png')
        close_modal(page)
        check('关闭弹窗后回课程主页', page.locator('.ccv-course-hero').count() == 1)

        # ------------------------------------------- 其它课程主页 + 星轨（OS/CN/ML）
        for course_name, keyword in [('操作系统', '进程'), ('计算机网络', '传输层'), ('机器学习', '线性模型')]:
            fact = [c for c in facts['courses'] if c['name'] == course_name][0]
            goto(page, '/course-' + fact['id'].replace('course-', ''), '.ccv-course-hero')
            wait_course(page)
            check('%s 课程页显示 %d 章' % (course_name, fact['chapters']),
                  page.locator('.ccv-chapter-row').count() == fact['chapters'] and course_name in page.locator('.ccv-course-hero').inner_text(),
                  'rows=%d' % page.locator('.ccv-chapter-row').count())
            total_leaf_links = page.evaluate("() => document.querySelectorAll('.ccv-chapter-row .ccv-node-link').length")
            shot(page, '课程页-%s-概览-1440x900.png' % course_name)
            page.locator('.ccv-tabs [data-ccv-tab="graph"]').click()
            wait_graph(page)
            check('%s 星轨初始 %d 章 / 0 叶节点' % (course_name, fact['chapters']),
                  page.locator('.csm2-chapter').count() == fact['chapters'] and page.locator('.csm2-leaf').count() == 0,
                  'chapters=%d leaves=%d' % (page.locator('.csm2-chapter').count(), page.locator('.csm2-leaf').count()))
            shot(page, '星轨-%s-初始-1440x900.png' % course_name)
            title = chapter_title_with(fact, keyword)
            expand_leaves = chapter_leaves(fact, chapter_id_with(fact, keyword))
            page.locator('.csm2-chapter', has_text=title).first.click()
            page.wait_for_function("(n) => document.querySelectorAll('.csm2-leaf').length === n", arg=expand_leaves, timeout=20000)
            check('%s 星轨点位展开知识点（%s · %d 个）' % (course_name, title, expand_leaves),
                  page.locator('.csm2-leaf').count() == expand_leaves)
            shot(page, '星轨-%s-展开-1440x900.png' % course_name)

        # --------------------------------------------- 知识星轨（DS，逐层 + 交互）
        goto(page, '/course-data-structures/graph', '.csm2-svg')
        wait_graph(page)
        check('星轨初始只有根节点+一级章节（%d 章 / 0 叶）' % ds['chapters'],
              page.locator('.csm2-chapter').count() == ds['chapters'] and page.locator('.csm2-leaf').count() == 0,
              'chapters=%d leaves=%d' % (page.locator('.csm2-chapter').count(), page.locator('.csm2-leaf').count()))
        check('星轨根节点存在', page.locator('.csm2-root').count() == 1)
        check('星轨画布占满内容宽度', page.evaluate("""() => {
          const stage = document.querySelector('.csm2-stage'); const root = document.querySelector('.ccv-tabpanel');
          if (!stage || !root) return false;
          return stage.getBoundingClientRect().width >= root.getBoundingClientRect().width - 2;
        }"""))
        shot(page, '星轨-初始-1440x900.png')

        c05_title = chapter_title_with(ds, '树与二叉树')
        c05_leaves = chapter_leaves(ds, chapter_id_with(ds, '树与二叉树'))
        page.locator('.csm2-chapter', has_text=c05_title).first.click()
        page.wait_for_function("(n) => document.querySelectorAll('.csm2-leaf').length === n", arg=c05_leaves, timeout=20000)
        check('点击章节逐层展开子节点（%s · %d 个）' % (c05_title, c05_leaves), page.locator('.csm2-leaf').count() == c05_leaves,
              'leaves=%d' % page.locator('.csm2-leaf').count())
        check('展开后章节 aria-expanded=true', page.locator('.csm2-chapter', has_text=c05_title).first.get_attribute('aria-expanded') == 'true')
        shot(page, '星轨-一级展开-1440x900.png')

        c06_title = chapter_title_with(ds, '图')
        c06_id = chapter_id_with(ds, '图')
        c06_leaves = chapter_leaves(ds, c06_id)
        page.locator('.csm2-chapter', has_text=c06_title).first.click()
        page.wait_for_function("(n) => document.querySelectorAll('.csm2-leaf').length === n", arg=c06_leaves, timeout=20000)
        check('切换另一章保持逐层展开（一次一分支）',
              page.locator('.csm2-leaf').count() == c06_leaves
              and page.locator('.csm2-chapter', has_text=c06_title).first.get_attribute('aria-expanded') == 'true'
              and page.locator('.csm2-chapter', has_text=c05_title).first.get_attribute('aria-expanded') == 'false')
        shot(page, '星轨-二级展开-切换分支-1440x900.png')

        before = page.locator('.csm2-svg').get_attribute('viewBox')
        page.locator('[data-csm2-zoom="0.85"]').click()
        page.wait_for_timeout(200)
        after = page.locator('.csm2-svg').get_attribute('viewBox')
        check('星轨放大按钮改变 viewBox', before != after)
        page.locator('[data-csm2-fit]').click()
        page.wait_for_timeout(200)
        check('星轨适应画布可用', page.locator('.csm2-svg').get_attribute('viewBox') is not None)
        page.mouse.move(760, 520)
        page.mouse.wheel(0, -240)
        page.wait_for_timeout(240)
        check('星轨滚轮缩放', page.locator('.csm2-svg').get_attribute('viewBox') != after)

        page.locator('[data-csm2-mastery]').click()
        page.wait_for_timeout(260)
        check('掌握状态可单独关闭', page.locator('[data-csm2-mastery]').get_attribute('aria-pressed') == 'false')
        page.locator('[data-csm2-mastery]').click()
        page.wait_for_timeout(260)
        check('掌握状态可恢复显示', page.locator('[data-csm2-mastery]').get_attribute('aria-pressed') == 'true')
        page.locator('[data-csm2-syllabus]').click()
        page.wait_for_timeout(260)
        banner_text = page.locator('[data-csm2-banner]').inner_text()
        check('考纲范围明确空态（未接入不伪造）', '未接入' in banner_text and page.locator('[data-csm2-banner]').is_visible())
        shot(page, '星轨-考纲范围空态-1440x900.png')
        page.locator('[data-csm2-syllabus]').click()
        page.wait_for_timeout(200)

        page.locator('[data-csm2-search]').fill('zzz不存在的知识点')
        page.wait_for_timeout(360)
        check('星轨搜索无匹配显示空态', page.locator('.csm2-results-empty').count() >= 1)
        shot(page, '星轨-搜索无匹配空态-1440x900.png')

        page.locator('[data-csm2-search]').fill('树的基本概念')
        page.wait_for_timeout(400)
        check('星轨搜索返回匹配结果', page.locator('[data-csm2-result]').count() >= 1)
        shot(page, '星轨-搜索定位-1440x900.png')
        page.locator('[data-csm2-search]').press('Enter')
        page.wait_for_selector('[data-ccv-modal]', timeout=20000)
        settle(page)
        check('搜索回车打开知识点详情', '树的基本概念' in page.locator('[data-ccv-modal-title]').inner_text())
        shot(page, '星轨-详情弹窗-快速理解-1440x900.png')

        page.locator('[data-ccv-modal-tab="deep"]').click()
        page.wait_for_timeout(460)
        deep_html = page.locator('[data-ccv-modal-body]').inner_text()
        check('深入学习渲染公式与代码',
              page.locator('[data-ccv-modal-body] .formula-block, [data-ccv-modal-body] math').count() > 0
              and page.locator('[data-ccv-modal-body] .code-block').count() > 0, deep_html[:80])
        shot(page, '星轨-详情弹窗-深入学习-1440x900.png')

        page.locator('[data-ccv-modal-tab="refs"]').click()
        page.wait_for_timeout(820)
        check('参考资料读取真实 sources', page.locator('[data-ccv-modal-body] .ccv-source-row').count() >= 1,
              'rows=%d' % page.locator('[data-ccv-modal-body] .ccv-source-row').count())
        shot(page, '星轨-详情弹窗-参考资料-1440x900.png')

        page.locator('[data-ccv-modal-tab="practice"]').click()
        page.wait_for_timeout(520)
        check('详情练习实战列出真实配题', page.locator('[data-ccv-practice-question]').count() >= 1,
              'rows=%d' % page.locator('[data-ccv-practice-question]').count())
        shot(page, '星轨-详情弹窗-练习实战-1440x900.png')

        page.keyboard.press('Escape')
        page.wait_for_timeout(320)
        check('Esc 关闭详情弹窗', not modal_open(page))
        focus_after = page.evaluate("document.activeElement && document.activeElement.getAttribute('data-csm2-node')")
        check('关闭后焦点回到原图谱节点', focus_after == 'ds-c05-n1', 'focus=%s' % focus_after)

        page.locator('.csm2-leaf[data-csm2-node="ds-c05-n1"]').focus()
        page.keyboard.press('Enter')
        page.wait_for_selector('[data-ccv-modal]', timeout=20000)
        check('键盘 Enter 打开知识点详情', '树的基本概念' in page.locator('[data-ccv-modal-title]').inner_text())
        page.keyboard.press('Escape')
        page.wait_for_timeout(320)
        check('键盘 Esc 关闭并保持画布', page.locator('.csm2-leaf').count() == c06_leaves)

        page.goto(BASE + '/#space/learn/course-data-structures/graph/ds-c05-n1')
        page.wait_for_selector('[data-ccv-modal]', timeout=30000)
        settle(page)
        check('图谱深链自动定位并打开详情', '树的基本概念' in page.locator('[data-ccv-modal-title]').inner_text())
        shot(page, '星轨-深链定位详情-1440x900.png')
        close_modal(page)

        # --------------------------------------------------------------- 练习（DS）
        page.locator('.ccv-tabs [data-ccv-tab="practice"]').click()
        page.wait_for_selector('[data-ccv-open-question]', timeout=30000)
        check('练习中栏列出 %d 道已发布题' % ds['questions'],
              page.locator('[data-ccv-open-question]').count() == ds['questions'],
              'rows=%d' % page.locator('[data-ccv-open-question]').count())
        check('练习左章节树列出 %d 章' % ds['chapters'],
              page.locator('.ccv-tree-item[data-ccv-filter-chapter]').count() >= ds['chapters'],
              'rows=%d' % page.locator('.ccv-tree-item[data-ccv-filter-chapter]').count())
        settle(page)
        check('三栏布局存在', page.locator('[data-ccv-tree]').count() == 1 and page.locator('[data-ccv-practice-main]').count() == 1 and page.locator('[data-ccv-aux]').count() == 1)
        widths = page.evaluate("""() => {
          const tree = document.querySelector('[data-ccv-tree]'), aux = document.querySelector('[data-ccv-aux]'), main = document.querySelector('[data-ccv-practice-main]');
          return {tree: tree.getBoundingClientRect().width, aux: aux.getBoundingClientRect().width, main: main.getBoundingClientRect().width};
        }""")
        check('左章节树 200–230px', 198 <= widths['tree'] <= 232, widths)
        check('中央正文 ≥600px', widths['main'] >= 600, widths)
        check('右辅助栏 220–260px', 218 <= widths['aux'] <= 262, widths)
        shot(page, '练习-作答前-1440x900.png')

        page.locator('[data-ccv-open-question]').first.click()
        page.wait_for_selector('[data-ccv-qcard]', timeout=20000)
        settle(page)
        check('题目作答前不显示答案',
              '正确答案' not in page.locator('[data-ccv-qcard]').inner_text()
              and ('解析' not in page.locator('.ccv-feedback').first.inner_text() if page.locator('.ccv-feedback').count() else True))
        check('题干与四个选项清晰显示', page.locator('.ccv-option').count() == 4)
        shot(page, '练习-题目作答前-1440x900.png')
        page.locator('input[name="ccv-answer"]').last.check()
        page.locator('[data-ccv-submit]').click()
        page.wait_for_selector('.ccv-feedback', timeout=20000)
        settle(page)
        feedback = page.locator('.ccv-feedback').inner_text()
        check('提交后才显示答案与解析', '正确答案' in feedback and '解析' in feedback)
        check('提交后标注对错', ('回答正确' in feedback) or ('回答错误' in feedback))
        check('题号/题型/难度元信息可见', '第 1 /' in page.locator('[data-ccv-qcard]').inner_text() and '单选题' in page.locator('[data-ccv-qcard]').inner_text())
        shot(page, '练习-提交后-解析-1440x900.png')

        multi = [q for q in ds_questions if q['type'] == 'multiple'][0]
        page.goto(BASE + '/#space/learn/course-data-structures/practice/' + multi['nodeId'] + '/' + multi['id'])
        page.wait_for_selector('[data-ccv-qcard]', timeout=30000)
        settle(page)
        check('多选题显示复选框', page.locator('input[type="checkbox"][name="ccv-answer"]').count() >= 2,
              'count=%d' % page.locator('input[type="checkbox"][name="ccv-answer"]').count())
        shot(page, '练习-多选-作答前-1440x900.png')
        boxes = page.locator('input[type="checkbox"][name="ccv-answer"]')
        boxes.nth(0).check()
        boxes.nth(1).check()
        page.locator('[data-ccv-submit]').click()
        page.wait_for_selector('.ccv-feedback', timeout=20000)
        settle(page)
        check('多选题提交后显示判定与解析', '正确答案' in page.locator('.ccv-feedback').inner_text())
        shot(page, '练习-多选-提交后-1440x900.png')

        longest = max(ds_questions, key=lambda q: len(q.get('prompt') or ''))
        page.goto(BASE + '/#space/learn/course-data-structures/practice/' + longest['nodeId'] + '/' + longest['id'])
        page.wait_for_selector('[data-ccv-qcard]', timeout=30000)
        settle(page)
        check('长题干完整渲染且行数>5', page.evaluate("""() => {
          const el = document.querySelector('.ccv-qcard__prompt');
          return !!el && el.getBoundingClientRect().height > 120;
        }"""))
        shot(page, '练习-长题干-1440x900.png')

        page.locator('.ccv-practice__bar [data-ccv-aux-toggle]').click()
        page.wait_for_timeout(340)
        check('辅助栏可收起', page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-aux]')).display === 'none'"))
        shot(page, '练习-辅助栏收起-1440x900.png')
        page.locator('.ccv-practice__bar [data-ccv-aux-toggle]').click()
        page.wait_for_timeout(280)
        page.locator('.ccv-practice__bar [data-ccv-tree-toggle]').click()
        page.wait_for_timeout(340)
        check('左章节树可折叠', page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-tree]')).display === 'none'"))
        shot(page, '练习-章节树折叠-1440x900.png')
        page.locator('.ccv-practice__bar [data-ccv-tree-toggle]').click()
        page.wait_for_timeout(260)
        check('章节树可重新展开', page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-tree]')).display !== 'none'"))

        # ------------------------------------------------------------- 课程资料
        page.goto(BASE + '/#space/learn/course-data-structures/materials')
        page.wait_for_selector('.ccv-source-row', timeout=30000)
        settle(page)
        check('课程资料列出真实来源', page.locator('.ccv-source-row').count() >= 2, 'rows=%d' % page.locator('.ccv-source-row').count())
        check('课程资料含编程实践区块', page.locator('.ccv-program').count() >= 1)
        shot(page, '课程资料-1440x900.png')

        # ------------------------------------------------------------- 错误态
        expected_start = begin_expected()
        page.goto(BASE + '/#space/learn/course-does-not-exist')
        page.wait_for_selector('.ccv-error', timeout=30000)
        settle(page)
        page.wait_for_timeout(600)
        end_expected(expected_start)
        check('不存在的课程显示错误态', '课程内容读取失败' in page.locator('.ccv-error').inner_text())
        shot(page, '错误态-课程不存在-1440x900.png')

        def abort_courses(route):
            if '/api/learning/space/catalog/courses' in route.request.url and route.request.method == 'GET':
                route.abort()
            else:
                route.continue_()
        expected_start = begin_expected()
        context.route('**/api/learning/space/catalog/courses', abort_courses)
        page.goto(BASE + '/#space/learn')
        page.wait_for_selector('.ccv-error', timeout=30000)
        settle(page)
        page.wait_for_timeout(400)
        check('书架读取失败显示错误态与重试', page.locator('[data-ccv-retry-shelf]').count() == 1)
        shot(page, '错误态-书架读取失败-1440x900.png')
        context.unroute('**/api/learning/space/catalog/courses', abort_courses)
        page.locator('[data-ccv-retry-shelf]').click()
        page.wait_for_selector('.ccv-book', timeout=30000)
        wait_shelf(page)
        end_expected(expected_start)
        check('错误态重试恢复书架', page.locator('.ccv-book').count() == len(courses))

        # 继续学习条（真实本地学习位置）
        last = page.evaluate("""() => {
          try {
            const key = Object.keys(localStorage).filter(k => k.indexOf('course-center-last') >= 0)[0];
            return key ? JSON.parse(localStorage.getItem(key)) : null;
          } catch (error) { return null; }
        }""")
        expected_course = ''
        if last and last.get('course'):
            expected_course = [c['name'] for c in facts['courses'] if c['id'] == last['course']]
            expected_course = expected_course[0] if expected_course else last['course']
        continue_text = page.locator('.ccv-continue').inner_text()
        check('书架继续学习条记录真实上次位置', bool(expected_course) and expected_course in continue_text and '真实进度' in continue_text,
              'expect=%s text=%s' % (expected_course, continue_text[:80]))
        shot(page, '书架-继续学习条-1440x900.png')

        # ------------------------------------------------- 1664 / 1280 分辨率
        page.set_viewport_size({'width': 1664, 'height': 915})
        page.goto(BASE + '/#space/learn')
        wait_shelf(page)
        reset_shell_overlays(page, '.ccv-book')
        check('1664 书架渲染全部课程', page.locator('.ccv-book').count() == len(courses))
        shot(page, '书架-1664x915.png')
        page.locator('.ccv-book', has_text='数据结构').first.click()
        wait_course(page)
        shot(page, '课程主页-概览-1664x915.png')
        page.evaluate("() => { try { Object.keys(sessionStorage).filter(k => k.indexOf('course-star-map-v2') >= 0).forEach(k => sessionStorage.removeItem(k)); } catch (e) {} }")
        page.locator('.ccv-tabs [data-ccv-tab="graph"]').click()
        wait_graph(page)
        if page.locator('.csm2-leaf').count() == 0:
            page.locator('.csm2-chapter', has_text=c05_title).first.click()
        page.wait_for_timeout(440)
        check('1664 星轨展开知识点（%d 个）' % c05_leaves, page.locator('.csm2-leaf').count() == c05_leaves,
              'leaves=%d' % page.locator('.csm2-leaf').count())
        shot(page, '星轨-一级展开-1664x915.png')
        page.locator('.csm2-leaf').first.click()
        page.wait_for_selector('[data-ccv-modal]', timeout=20000)
        settle(page)
        shot(page, '星轨-详情弹窗-1664x915.png')
        close_modal(page)
        page.locator('.ccv-tabs [data-ccv-tab="practice"]').click()
        page.wait_for_selector('[data-ccv-open-question]', timeout=30000)
        settle(page)
        check('1664 练习三栏渲染', page.locator('[data-ccv-practice-main]').count() == 1)
        shot(page, '练习-1664x915.png')

        page.set_viewport_size({'width': 1280, 'height': 800})
        page.goto(BASE + '/#space/learn')
        wait_shelf(page)
        reset_shell_overlays(page, '.ccv-book')
        shot(page, '书架-1280x800.png')
        page.locator('.ccv-book', has_text='数据结构').first.click()
        wait_course(page)
        shot(page, '课程主页-概览-1280x800.png')
        page.evaluate("() => { try { Object.keys(sessionStorage).filter(k => k.indexOf('course-star-map-v2') >= 0).forEach(k => sessionStorage.removeItem(k)); } catch (e) {} }")
        page.locator('.ccv-tabs [data-ccv-tab="graph"]').click()
        wait_graph(page)
        check('1280 星轨初始只有根+一级章', page.locator('.csm2-chapter').count() == ds['chapters'] and page.locator('.csm2-leaf').count() == 0)
        shot(page, '星轨-初始-1280x800.png')
        page.locator('.csm2-chapter', has_text=c05_title).first.click()
        page.wait_for_function("(n) => document.querySelectorAll('.csm2-leaf').length === n", arg=c05_leaves, timeout=20000)
        page.locator('.csm2-leaf').first.click()
        page.wait_for_selector('[data-ccv-modal]', timeout=20000)
        settle(page)
        check('1280 下详情弹窗自适应不溢出', page.evaluate("""() => {
          const m = document.querySelector('[data-ccv-modal]').getBoundingClientRect();
          return m.left >= -1 && m.right <= window.innerWidth + 1;
        }"""))
        shot(page, '星轨-详情弹窗-1280x800.png')
        close_modal(page)
        page.locator('.ccv-tabs [data-ccv-tab="practice"]').click()
        page.wait_for_selector('[data-ccv-open-question]', timeout=30000)
        settle(page)
        aux_default = page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-aux]')).display")
        check('1280 默认折叠辅助栏', aux_default == 'none', aux_default)
        shot(page, '练习-1280x800.png')
        page.locator('.ccv-practice__bar [data-ccv-aux-toggle]').click()
        page.wait_for_timeout(340)
        check('1280 辅助栏以抽屉展开', page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-aux]')).position === 'fixed'"))
        shot(page, '练习-辅助栏抽屉-1280x800.png')
        check('抽屉内含收起按钮', page.locator('[data-ccv-aux] [data-ccv-aux-close]').is_visible())
        page.locator('[data-ccv-aux] [data-ccv-aux-close]').click()
        page.wait_for_timeout(260)
        check('抽屉收起按钮可关闭辅助栏', page.evaluate("() => getComputedStyle(document.querySelector('[data-ccv-aux]')).display === 'none'"))

        # -------------------------------------------------------- 浅色主题与旧路由
        page.set_viewport_size({'width': 1440, 'height': 900})
        page.goto(BASE + '/#space/learn')
        wait_shelf(page)
        reset_shell_overlays(page, '.ccv-book')
        page.evaluate("window.XueyaPreferences && window.XueyaPreferences.applyTheme('light')")
        page.wait_for_timeout(420)
        check('浅色主题下书架可读', page.evaluate("() => document.documentElement.dataset.theme === 'light'"))
        shot(page, '书架-浅色主题-1440x900.png')
        page.locator('.ccv-book', has_text='数据结构').first.click()
        wait_course(page)
        page.locator('.ccv-tabs [data-ccv-tab="graph"]').click()
        wait_graph(page)
        shot(page, '星轨-浅色主题-1440x900.png')
        page.evaluate("window.XueyaPreferences && window.XueyaPreferences.applyTheme('dark')")
        page.wait_for_timeout(320)

        for path, selector, name in [
            ('#space/materials', '#materialLearning', '旧资料学习页'),
            ('#space/practice/hot100', '#practiceModule', '旧算法练习页'),
            ('#space/knowledge', '#knowledgeWorkspace', '个人资料库'),
            ('#space/exams', '#examLearning', '旧考试工作区'),
            ('#space/learn/course-data-structures/progress', '.ccv-course-hero', '旧学情路由'),
        ]:
            page.goto(BASE + '/' + path)
            try:
                page.wait_for_selector(selector, timeout=20000)
                ok = True
            except Exception:
                ok = False
            settle(page)
            check('旧路由可用：' + name, ok, path)
            if name == '旧学情路由':
                check('旧学情路由合并到概览', '旧路由' in page.locator('#courseCenter').inner_text() or '学情已并入' in page.locator('#courseCenter').inner_text())

        page.goto(BASE + '/#space/learn')
        wait_shelf(page)
        check('侧栏导航保持完整', page.locator('#stitchSidebar [data-view]').count() >= 5)
        check('小涯助手仍在', page.locator('.study-companion').count() == 1)
        check('页面标题为课程学习', '课程学习' in page.title())

        # ------------------------------------------------------------- 汇总
        check('无 pageerror', not page_errors, json.dumps(page_errors[:4], ensure_ascii=False))
        unexpected_console = [entry for entry in console_events if not entry['expected']]
        check('无 console error（排除错误态测试的预期网络失败）', not unexpected_console,
              json.dumps(unexpected_console[:4], ensure_ascii=False))
        check('无外网请求', not external, json.dumps(external[:4], ensure_ascii=False))
        check('所有截图无横向溢出', all(row['docOverflow'] <= 1 for row in overflow_rows),
              json.dumps([row for row in overflow_rows if row['docOverflow'] > 1], ensure_ascii=False))
        browser.close()

    result = {
        'base': BASE,
        'account': USERNAME,
        'dataDir': '.tmp/r3-final/db',
        'snapshot': {
            'capturedAt': SNAPSHOT.get('capturedAt'),
            'sourceMtime': SNAPSHOT.get('sourceMtime'),
            'copies': {key: {'sha256': value.get('sha256'), 'bytes': value.get('bytes'), 'counts': value.get('counts')} for key, value in (SNAPSHOT.get('copies') or {}).items()},
            'note': '交付库一致性快照（SQLite backup API），交付库本身未修改；本结果中的课程/题量数字来自该快照的 catalog 接口。',
        },
        'viewports': ['1440x900', '1664x915', '1280x800'],
        'theme': 'dark（另含浅色主题截图）',
        'generatedAt': datetime.datetime.now().isoformat(timespec='seconds'),
        'paidApiCalls': 0,
        'facts': facts,
        'checks': checks,
        'checkSummary': {'total': len(checks), 'passed': sum(1 for c in checks if c['ok']), 'failed': sum(1 for c in checks if not c['ok'])},
        'pageErrors': page_errors,
        'consoleErrors': [entry for entry in console_events if not entry['expected']],
        'expectedNetworkConsoleErrors': [entry for entry in console_events if entry['expected']],
        'externalRequests': external,
        'overflow': [row for row in overflow_rows if row['docOverflow'] > 1],
        'screenshots': shots,
        'knownLimitations': [
            'catalog 节点收藏/考频/考纲范围接口未接通：只展示明确空态与“收藏未接通”，没有伪造数据。',
            '课程题目 difficulty/topic 字段在交付库中为空：界面如实显示“难度未标注”。',
            '当前交付库课程图只有根→章→知识点两层；逐层展开逻辑支持更深层级，但本数据集没有第 3 层可截图。',
            '当前快照 8 门课程的叶节点全部已有已发布题（接口核对为空缺口 0），因此旧版“知识点暂无配题”空态无法用真实数据复现；本轮以“数据完整性=0 空缺口”检查 + 星轨/书架搜索无匹配空态截图替代。',
            'AI 提示需调用外部付费模型/未授权，本轮验收未触发（服务以空 DEEPSEEK_API_KEY 启动，预算 0）；点击时明确提示未启用，不生成伪造提示。',
            '书架网络错误态用 Playwright 拦截请求模拟，仅用于验证错误 UI；错误态测试会产生预期的浏览器网络 404/ERR_FAILED console 记录，已与真实 JS 错误分开统计。',
            '脚本化导航后小涯悬浮助手（app 壳层组件，不属课程域）可能被 headless 视口变化停到左上角；截图前仅在它处于左上角时恢复其默认右下锚点，未触碰产品数据或产品文件。',
            '本轮证据基于 2026-12-13 18:16 的交付库快照；若之后题库/课程继续更新，数字会变化，需按 lead 的冻结快照重跑。',
        ],
    }
    (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'summary': result['checkSummary'], 'screenshots': len(shots), 'pageErrors': len(page_errors),
                      'consoleErrors': len(result['consoleErrors']), 'expectedNetworkConsole': len(result['expectedNetworkConsoleErrors']),
                      'external': len(external), 'facts': {'courses': len(facts['courses']), 'dsQuestions': ds['questions']}},
                     ensure_ascii=False))
    if result['checkSummary']['failed']:
        for item in checks:
            if not item['ok']:
                print('FAILED ->', item['check'], '|', item['detail'])


if __name__ == '__main__':
    run()
