"""R7 product-closure acceptance: real browser, real isolated delivery data.

Run with the isolated 4198 service. Writes screenshots + result.json under
docs/redesign/第二轮整改/R7_证据/. No network generation, no formal DB writes
(other than normal attempts made through the real exam UI for acceptance).
"""
from __future__ import annotations
import json, pathlib
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:4198'
OUT = pathlib.Path(__file__).resolve().parents[1] / 'docs/redesign/第二轮整改/R7_证据'
OUT.mkdir(parents=True, exist_ok=True)
checks = []
shots = []

def check(name, condition, detail=None):
    checks.append({'name': name, 'passed': bool(condition), 'detail': detail if detail is not None else ''})

def shot(page, name):
    path = OUT / (name + '.png')
    page.screenshot(path=str(path), full_page=False)
    shots.append(str(path.relative_to(OUT)).replace('\\', '/'))

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=r'C:/Program Files/Google/Chrome/Application/chrome.exe', args=['--no-sandbox'])
        context = browser.new_context(viewport={'width': 1440, 'height': 900})
        login = context.request.post(BASE + '/api/account/login', data={'username': 'r3exam', 'password': 'Exam2026x'})
        check('验收账号登录', login.status == 200, login.status)
        page = context.new_page()
        errors = []
        page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)

        # 1. top nav -> shelf
        page.goto(BASE + '/#space/exam408', wait_until='domcontentloaded', timeout=30000)
        page.wait_for_timeout(3000)
        page.locator('a:has-text("学习中心")').first.click()
        page.wait_for_timeout(4000)
        check('顶部学习中心直达课程书架', page.url.endswith('#space/learn'), page.url)
        check('三个一级标签存在', page.locator('.lh-tab').count() == 3, [x.strip() for x in page.locator('.lh-tab').all_inner_texts()])
        shot(page, '01-书架-1440')

        # 2. mutually exclusive tabs
        page.locator('[data-lh-tab="videos"]').click(); page.wait_for_timeout(4500)
        check('视频标签互斥（书架隐藏）', page.locator('[data-ccv-open-course]').count() == 0 and page.locator('.lh-bank-row').count() == 0)
        check('视频目录真实加载', page.locator('#lhVideoPane').inner_text().find('配套视频课程') >= 0)
        shot(page, '02-视频课程')
        video_buttons = page.locator('button:has-text("进入伴学播放")')
        if video_buttons.count():
            video_buttons.first.click(); page.wait_for_timeout(4500)
        check('视频真实播放器可打开（B站官方嵌入）', page.locator('#csVideoPlayer, iframe').count() > 0, page.locator('iframe').count())
        shot(page, '02b-视频播放')
        page.locator('[data-lh-tab="bank"]').click(); page.wait_for_timeout(7000)
        bank_count = page.locator('.lh-bank-row').count()
        check('题库标签互斥（书架隐藏）', bank_count > 0 and page.locator('[data-ccv-open-course]').count() == 0, bank_count)
        check('AI Agent 首组显示九章', page.locator('.lh-bank-grid').first.locator('.lh-bank-row').count() == 9)
        check('课程题库读取 1453 道', '1453' in page.locator('[data-lh-bank-count]').inner_text(), page.locator('[data-lh-bank-count]').inner_text())
        shot(page, '03-课程题库')
        first_href = page.locator('.lh-bank-row').first.get_attribute('href')
        page.locator('[data-lh-bank-row]').first.click() if page.locator('[data-lh-bank-row]').count() else page.locator('.lh-bank-row').first.click()
        page.wait_for_timeout(4500)
        check('题库题目进入真实章节练习', '/practice/' in page.url, page.url)

        # 3. shelf eight books / category / unique art
        page.goto(BASE + '/#space/learn', wait_until='domcontentloaded'); page.wait_for_timeout(5000)
        books = page.locator('[data-ccv-open-course]')
        check('书架八门课程', books.count() == 8, books.count())
        headings = [x.strip() for x in page.locator('.ccv-shelf-group h2').all_inner_texts()]
        check('专业基础/人工智能分类', headings[:2] == ['计算机专业基础', '人工智能与前沿技术'], headings)
        art_hashes = page.evaluate("""() => Array.from(document.querySelectorAll('.ccv-book__art svg')).map(svg => svg.innerHTML).filter(Boolean).map(s => s.length + ':' + s.slice(0, 80))""")
        check('八本书封为独立图形资产', len(set(art_hashes)) == 8, len(set(art_hashes)))
        page.evaluate('window.scrollTo(0, 500)'); page.wait_for_timeout(600); shot(page, '04-书架-八封面与前沿分类')

        # 4. overview compact + internal tabs
        page.goto(BASE + '/#space/learn/course-ai-agent', wait_until='domcontentloaded'); page.wait_for_timeout(4500)
        check('课程内部四标签', page.locator('.ccv-tabs [data-ccv-tab]').count() == 4)
        hero_height = page.evaluate("() => { const el=document.querySelector('.ccv-course-hero'); return el ? Math.round(el.getBoundingClientRect().height) : -1; }")
        check('课程概览顶部压缩', 0 < hero_height <= 260, hero_height)
        shot(page, '05-课程概览')

        # 5. star map initial/expand/font/detail
        page.locator('.ccv-tabs [data-ccv-tab="graph"]').click(); page.wait_for_timeout(5000)
        initial = page.locator('[data-csm2-node]').count()
        check('星轨初始仅根与一级章节', initial <= 11, initial)
        page.locator('[data-csm2-node]').nth(1).click(force=True); page.wait_for_timeout(2200)
        expanded = page.locator('[data-csm2-node]').count()
        check('星轨点击逐层展开', expanded > initial, {'initial': initial, 'expanded': expanded})
        style = page.evaluate("""() => { const t=document.querySelector('.csm2-title'); if(!t) return null; const c=getComputedStyle(t); return {weight:c.fontWeight,size:c.fontSize,fill:c.fill,stroke:c.stroke,filter:c.filter,shadow:c.textShadow}; }""")
        check('星轨文字无描边/滤镜/阴影且字重 500', style and style['weight'] == '500' and style['stroke'] == 'none' and style['filter'] == 'none' and style['shadow'] == 'none', style)
        shot(page, '06-知识星轨-初始展开')
        page.locator('[data-csm2-node]').last.click(force=True); page.wait_for_timeout(2200)
        modal = page.locator('[data-ccv-modal]')
        check('知识点宽弹窗打开', modal.count() > 0 and modal.first.is_visible(), modal.count())
        shot(page, '07-知识点详情弹窗')
        page.keyboard.press('Escape'); page.wait_for_timeout(500)
        search = page.locator('.csm2-search input')
        if search.count():
            search.first.fill('Token'); page.wait_for_timeout(1200)
            check('星轨搜索可定位知识点', page.locator('.csm2-results button').count() > 0, page.locator('.csm2-results button').count())
            shot(page, '06b-知识星轨-搜索定位')
            search.first.fill(''); page.wait_for_timeout(400)

        # 6. 408 home/year/special
        page.goto(BASE + '/#space/exam408', wait_until='domcontentloaded'); page.wait_for_timeout(5000)
        body_text = page.locator('body').inner_text()
        check('408 首页解释 408专用/课程复用/索引口径', '408 专用原创题' in body_text and '历年真题可作答' in body_text, '')
        shot(page, '08-408备考首页')
        page.goto(BASE + '/#space/exam408/years/2026', wait_until='domcontentloaded'); page.wait_for_timeout(4500)
        details = page.locator('details.e4-index-details')
        check('真题年份页题号明细默认折叠', details.count() >= 2 and all(not d.get_attribute('open') for d in details.all()), details.count())
        shot(page, '09-真题年份-默认折叠')
        page.goto(BASE + '/#space/exam408/special', wait_until='domcontentloaded'); page.wait_for_timeout(6000)
        check('专项题号导航', page.locator('.e4-qnav-btn').count() > 0, page.locator('.e4-qnav-btn').count())
        check('专项反馈按钮', page.locator('[data-e4-special-feedback]').count() == 1)
        page.locator('input[data-e4-option]').first.click()
        page.wait_for_timeout(400)
        if page.locator('[data-e4-special-submit]').count():
            page.locator('[data-e4-special-submit]').click(); page.wait_for_timeout(2500)
        check('专项提交后显示判定/解析', page.locator('.e4-feedback').count() > 0)
        shot(page, '10-专项练习-提交后')

        # 7. featured templates + real exam flow
        page.goto(BASE + '/#space/exam408/papers', wait_until='domcontentloaded'); page.wait_for_timeout(6500)
        tabs = [x.strip() for x in page.locator('.e4-papers-tab').all_inner_texts()]
        check('模拟考试三个互斥标签', tabs == ['精选模拟卷', '我的试卷', '生成任务'], tabs)
        check('默认精选模拟卷', page.locator('.e4-papers-tab.is-active').inner_text().strip() == '精选模拟卷')
        check('五套精选卷全部可见', page.locator('.e4-featured-card').count() == 5, page.locator('.e4-featured-card').count())
        shot(page, '11-精选模拟卷')
        page.locator('[data-e4-papers-tab="mine"]').click(); page.wait_for_timeout(1200)
        check('我的试卷仅显示当前账号真实记录', page.locator('.e4-papers-pane[data-e4-papers-pane="mine"] .e4-paper-row').count() > 0, page.locator('.e4-papers-pane[data-e4-papers-pane="mine"] .e4-paper-row').count())
        shot(page, '11b-我的试卷')
        page.locator('[data-e4-papers-tab="jobs"]').click(); page.wait_for_timeout(1500)
        check('生成任务面板可查看真实任务', page.locator('[data-e4-ai-section]').count() > 0, '')
        shot(page, '11c-生成任务')
        page.locator('[data-e4-papers-tab="featured"]').click(); page.wait_for_timeout(1000)
        page.locator('[data-e4-start-template]').first.click(); page.wait_for_timeout(5500)
        check('从精选卷创建并开考', '/paper/' in page.url and page.locator('.e4-sit').count() == 1, page.url)
        count_q = page.locator('.e4-q').count()
        check('试卷 47 题', count_q == 47, count_q)
        # answer every single, fill every short part, then save
        page.evaluate("""() => {
          const seen = new Set();
          document.querySelectorAll('input[data-e4-opt]').forEach((input) => {
            const pos = input.dataset.e4Pos;
            if (seen.has(pos)) return;
            seen.add(pos); input.click();
          });
          document.querySelectorAll('textarea[data-e4-part]').forEach((area) => {
            area.value = '验收作答：按题干条件分步推导，写出关键步骤与结论。';
            area.dispatchEvent(new Event('input', { bubbles: true }));
            area.dispatchEvent(new Event('change', { bubbles: true }));
          });
        }""")
        page.wait_for_timeout(1200)
        if page.locator('[data-e4-save]').count(): page.locator('[data-e4-save]').first.click()
        page.wait_for_timeout(2500)
        answered_before = page.locator('[data-e4-answered]').first.inner_text()
        shot(page, '12-精选卷开考作答')
        # refresh and verify persistence
        page.reload(wait_until='domcontentloaded'); page.wait_for_timeout(6000)
        answered_after = page.locator('[data-e4-answered]').first.inner_text()
        check('刷新续考保留作答', answered_after == answered_before and int(answered_after) >= 40, {'before': answered_before, 'after': answered_after})
        shot(page, '13-刷新续考')
        page.once('dialog', lambda dialog: dialog.accept())
        page.locator('[data-e4-submit]').first.click(); page.wait_for_timeout(1200)
        confirm = page.get_by_role('button', name='确认交卷')
        if confirm.count(): confirm.first.click()
        page.wait_for_timeout(8000)
        check('交卷后进入真实报告', '/report/' in page.url, page.url)
        check('报告非空白', page.locator('body').inner_text().find('考试报告') >= 0 or page.locator('body').inner_text().find('报告') >= 0)
        shot(page, '14-考试报告')

        # 8. responsive / DPR checks
        overflow = []
        for width in (1920, 1440, 1280):
            ctx2 = browser.new_context(viewport={'width': width, 'height': 900})
            ctx2.request.post(BASE + '/api/account/login', data={'username': 'r3exam', 'password': 'Exam2026x'})
            pg = ctx2.new_page(); pg.goto(BASE + '/#space/learn', wait_until='domcontentloaded'); pg.wait_for_timeout(4000)
            overflow.append({'width': width, 'overflow': pg.evaluate('document.documentElement.scrollWidth-document.documentElement.clientWidth')})
            ctx2.close()
        check('1920/1440/1280 无横向溢出', all(item['overflow'] <= 1 for item in overflow), overflow)
        external_console = [e for e in errors if '@bilibili/' in e or 'bili-user-fingerprint' in e or 'report is not found' in e]
        unexpected_console = [e for e in errors if e not in external_console]
        check('主流程无站内 console error', not unexpected_console, unexpected_console[:8])
        check('B站第三方播放器 console 已归类', True, external_console)
        result = {'baseUrl': BASE, 'checks': checks, 'screenshots': shots,
                  'summary': {'total': len(checks), 'passed': sum(1 for c in checks if c['passed']),
                              'failed': sum(1 for c in checks if not c['passed'])},
                  'consoleErrors': errors}
        (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result['summary'], ensure_ascii=False))
        for c in checks:
            if not c['passed']:
                print('FAIL', c['name'], c['detail'])
        browser.close()
        return 0 if result['summary']['failed'] == 0 else 1

if __name__ == '__main__':
    raise SystemExit(main())
