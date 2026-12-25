"""R8 real past-exam acceptance: 18 papers, 846 questions, practice/exam/report."""
from __future__ import annotations
import json, pathlib
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:4198'
OUT = pathlib.Path(__file__).resolve().parents[1] / 'docs/redesign/第二轮整改/R8_证据'
OUT.mkdir(parents=True, exist_ok=True)
checks, shots = [], []

def check(name, cond, detail=None):
    checks.append({'name': name, 'passed': bool(cond), 'detail': detail if detail is not None else ''})

def shot(page, name):
    path = OUT / (name + '.png')
    page.screenshot(path=str(path))
    shots.append(str(path.relative_to(OUT)).replace('\\', '/'))

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=r'C:/Program Files/Google/Chrome/Application/chrome.exe', args=['--no-sandbox'])
        context = browser.new_context(viewport={'width': 1440, 'height': 900})
        user = 'r8accept'
        login = context.request.post(BASE + '/api/account/login', data={'username': user, 'password': 'Xueya2026!'})
        if login.status != 200:
            reg = context.request.post(BASE + '/api/account/register', data={'username': user, 'password': 'Xueya2026!', 'confirmPassword': 'Xueya2026!'})
            check('验收账号可用', reg.status in (200, 409), reg.status)
            login = context.request.post(BASE + '/api/account/login', data={'username': user, 'password': 'Xueya2026!'})
        check('验收账号登录', login.status == 200, login.status)
        page = context.new_page(); errors = []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)

        page.goto(BASE + '/#space/exam408', wait_until='domcontentloaded', timeout=30000); page.wait_for_timeout(5500)
        metrics = page.locator('.e4-metric-value').all_inner_texts()
        check('408 首页显示 846 真题', '846 道' in metrics, metrics)
        shot(page, '01-408首页-真实题库')

        page.goto(BASE + '/#space/exam408/years', wait_until='domcontentloaded'); page.wait_for_timeout(4500)
        check('历年真题显示三个入口', page.locator('.e4-past-menu strong').all_inner_texts()
              == ['整套练习', '逐题查看', '做题记录'] and page.locator('.e4-past-cover').count() == 0)
        shot(page, '02-历年真题')

        page.locator('[data-e4-picker="practice"]').click()
        check('逐题查看可选 18 套试卷', page.locator('.e4-picker-years a').count() == 18)
        page.locator('dialog a[href$="/2009/practice"]').click()
        page.locator('.e4-past-group').first.wait_for()
        check('2009 逐题练习四科共 47 题', page.locator('.e4-past-group').count() == 4
              and '/ 47 题' in page.locator('.e4-past-practice aside').inner_text())
        check('进入逐题练习直接显示第一题', page.locator('.e4-past-question h2').inner_text() == '第 1 题')
        page.locator('[data-e4-type="single"]').click()
        page.locator('[data-e4-position="4"]').click()
        check('2009 第4题恢复四个图形选项', page.locator('.e4-past-question img').count() == 4)
        page.locator('.e4-back').click()
        page.locator('[data-e4-picker="train"]').click()
        check('整套练习可选 18 套试卷', page.locator('.e4-picker-years button').count() == 18)
        page.locator('[data-e4-start-past="2009"]').click(); page.wait_for_timeout(4500)
        page.locator('#e4-q-4').scroll_into_view_if_needed(); page.wait_for_timeout(800)
        check('2009 第4题图片实际加载', page.locator('#e4-q-4 img').count() == 4, page.locator('#e4-q-4 img').count())
        shot(page, '03-2009第4题-图形选项')

        page.goto(BASE + '/#space/exam408/years/2010', wait_until='domcontentloaded'); page.wait_for_timeout(3500)
        page.locator('[data-e4-start-past]').click(); page.wait_for_timeout(4000)
        page.locator('#e4-q-3').scroll_into_view_if_needed(); page.wait_for_timeout(800)
        check('2010 第3题图片实际加载', page.locator('#e4-q-3 img').count() == 4, page.locator('#e4-q-3 img').count())
        shot(page, '04-2010第3题-图形选项')

        page.goto(BASE + '/#space/exam408/years/2026', wait_until='domcontentloaded'); page.wait_for_timeout(3500)
        check('2026 年真题显示练习方式', page.locator('dialog [data-e4-start-past="2026"]').is_visible())
        page.locator('[data-e4-start-past]').click(); page.wait_for_timeout(4500)
        check('2026 整卷 47 题可开考', page.locator('.e4-q').count() == 47, page.locator('.e4-q').count())
        raw = page.locator('.e4-q').first.inner_text()
        check('2026 题面无 Typst 原始命令泄漏', '#cetz' not in raw and '#inline-node' not in raw and '#choices' not in raw, raw[:120])
        shot(page, '05-2026整卷')

        page.goto(BASE + '/#space/exam408/years/2024', wait_until='domcontentloaded'); page.wait_for_timeout(3500)
        page.locator('[data-e4-start-past]').click(); page.wait_for_timeout(5000)
        page.evaluate("""() => { const seen=new Set(); document.querySelectorAll('input[data-e4-opt]').forEach((input)=>{const p=input.dataset.e4Pos;if(!seen.has(p)){seen.add(p);input.click();}}); document.querySelectorAll('textarea[data-e4-part]').forEach(t=>{t.value='按评分点分步作答，给出关键过程与结论。';t.dispatchEvent(new Event('input',{bubbles:true}));}); }""")
        page.wait_for_timeout(600)
        if page.locator('[data-e4-save]').count(): page.locator('[data-e4-save]').first.click()
        page.wait_for_timeout(1800)
        before = page.locator('[data-e4-answered]').first.inner_text()
        page.reload(wait_until='domcontentloaded'); page.wait_for_timeout(5000)
        after = page.locator('[data-e4-answered]').first.inner_text()
        check('刷新续考保留作答', after == before and int(after) >= 40, {'before': before, 'after': after})
        page.once('dialog', lambda d: d.accept())
        page.locator('[data-e4-submit]').first.click(); page.wait_for_timeout(900)
        confirm = page.get_by_role('button', name='确认交卷')
        if confirm.count(): confirm.first.click()
        page.wait_for_timeout(6500)
        check('交卷后进入年度真题回顾', '/years/2024/review/' in page.url and page.locator('.e4-loss').count() == 47, page.url)
        body = page.locator('body').inner_text()
        check('报告含客观题真实得分', '客观题' in body and '待评' in body, body[:300])
        check('历年真题报告显示 AI 参考评分入口', page.locator('[data-e4-ai-score]').count() == 1, page.locator('[data-e4-ai-score]').count())
        shot(page, '06-2024真题报告')

        page.locator('.e4-back').click()
        page.locator('.e4-records li').first.wait_for()
        check('做题记录汇总年份和试题回顾', page.locator('.e4-records li').filter(has_text='2024 年真题')
              .filter(has_text='试题回顾').count() >= 1)
        page.locator('.e4-back').click()
        page.locator('[data-e4-picker="practice"]').click()
        page.locator('dialog a[href$="/2024/practice"]').click()
        page.locator('.e4-past-question .e4-option').first.click()
        check('逐题练习在主页面作答', page.locator('.e4-past-question').is_visible()
              and page.locator('dialog[open]').count() == 0)
        page.locator('[data-e4-past-submit]').click(); page.wait_for_timeout(2500)
        check('逐题练习提交后显示判定/解析', page.locator('[data-e4-past-feedback] .e4-feedback').count() == 1)
        shot(page, '07-逐题练习反馈')

        page.goto(BASE + '/#space/exam408/special', wait_until='domcontentloaded'); page.wait_for_timeout(5000)
        freq = page.locator('.e4-side-panel .e4-chip').first.inner_text()
        check('考点专项考频来自 846 真题', '846' in freq, freq)
        shot(page, '08-专项-真实考频')

        overflow = []
        for width in (1920, 1440, 1280):
            c = browser.new_context(viewport={'width': width, 'height': 900})
            c.request.post(BASE + '/api/account/login', data={'username': user, 'password': 'Xueya2026!'})
            pg = c.new_page(); pg.goto(BASE + '/#space/exam408/years/2026', wait_until='domcontentloaded'); pg.wait_for_timeout(3000)
            overflow.append({'width': width, 'overflow': pg.evaluate('document.documentElement.scrollWidth-document.documentElement.clientWidth')})
            c.close()
        check('1920/1440/1280 无横向溢出', all(x['overflow'] <= 1 for x in overflow), overflow)
        check('主流程无站内 console error', not [e for e in errors if 'bilibili' not in e.lower()], errors[:8])
        result = {'baseUrl': BASE, 'account': user, 'checks': checks, 'screenshots': shots,
                  'summary': {'total': len(checks), 'passed': sum(1 for c in checks if c['passed']), 'failed': sum(1 for c in checks if not c['passed'])},
                  'consoleErrors': errors}
        (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result['summary'], ensure_ascii=False))
        for c in checks:
            if not c['passed']: print('FAIL', c['name'], c['detail'])
        browser.close()
        return 0 if result['summary']['failed'] == 0 else 1

if __name__ == '__main__':
    raise SystemExit(main())
