"""Isolated visual and navigation check using real fixed-bank question metadata.

Covers the layered star map: root plus every material first, one expanded
branch at a time, leaf popups with fixed-practice links, wheel/button zoom,
fit-to-visible and stable hover, desktop and mobile.
"""
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from backend.xueya.graph_practice import attach_practice
from .browser_runtime import browser_path

ROOT = Path(__file__).resolve().parents[1]


def check_hover_positions(page):
    # Keep :hover active even if a regression moves the node away from the pointer.
    page.mouse.move(0, 0)
    session = page.context.new_cdp_session(page)
    session.send('DOM.enable')
    session.send('CSS.enable')
    root_id = session.send('DOM.getDocument')['root']['nodeId']
    for motion in ('no-preference', 'reduce'):
        page.emulate_media(reduced_motion=motion)
        for selector in ('.cg-chapter.is-active', '.cg-leaf'):
            node = page.locator(selector).first
            node_id = session.send('DOM.querySelector', {'nodeId': root_id, 'selector': selector})['nodeId']
            before = node.evaluate('node => node.getBoundingClientRect().toJSON()')
            session.send('CSS.forcePseudoState', {'nodeId': node_id, 'forcedPseudoClasses': ['hover']})
            after = node.evaluate('''async node => {
                node.getBoundingClientRect();
                await Promise.all(node.getAnimations().map(animation => animation.finished));
                return node.getBoundingClientRect().toJSON();
            }''')
            assert before == after, f'{selector} moved on hover ({motion}): {before} -> {after}'
            session.send('CSS.forcePseudoState', {'nodeId': node_id, 'forcedPseudoClasses': []})
    session.detach()
    page.emulate_media(reduced_motion='no-preference')


def main():
    bank = json.loads((ROOT/'backend/xueya/data/data_structures_practice.json').read_text(encoding='utf-8'))
    docs = [{'id': str(i), 'name': name, 'subject': '数据结构', 'ready': True} for i, name in enumerate(
        ['第1章 绪论', '第2章 线性表(1) 顺序表', '第2章 线性表(2) 链表', '第3章 栈和队列', '第4章 数组'])]
    nodes, edges = {}, []
    attach_practice(docs, nodes, edges, [dict(q, bankSource='legacy') for q in bank['questions']])
    graph = dict(documents=docs, nodes=list(nodes.values()), edges=edges, blocked=[], available=False,
                 coverage=dict(completedRanges=0,totalRanges=0,pendingJobs=0,questions=0,
                               unreadyDocuments=0,remainingCalls=0,outlineNodes=len(nodes)))
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(ROOT/'frontend')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    output = ROOT/'test-results/star-graph'; output.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            base = f'http://127.0.0.1:{server.server_port}'
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
            page.goto(base+'/css/course-star-map.css')
            page.set_content('<html><head></head><body><main id="graph"></main></body></html>')
            for css in ['styles.css', 'workspace.css', 'learning.css', 'stitch-theme.css', 'course-star-map.css']:
                page.add_style_tag(path=str(ROOT/'frontend/css'/css))
            page.evaluate('''data => {window.fixture=data;window.XueyaRich={escape:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))};window.XueyaPlatform={spaceFetch:async url=>({ok:true,json:async()=>url.includes('course-graph')?{ok:true,...window.fixture}:{ok:true,favorites:[],courses:[]}})};}''', graph)
            page.add_script_tag(path=str(ROOT/'frontend/js/course-graph.js'))
            page.evaluate("XueyaCourseGraph.mount(document.querySelector('#graph'),'course-default')")
            page.locator('[data-cg-book]').click()
            # Entry state: one subject root plus every material, nothing expanded.
            root = page.get_by_role('img', name='数据结构', exact=True)
            expect_root = page.locator('.cg-star-root')
            assert expect_root.count() == 1 and root.is_visible()
            chapters = page.locator('[data-cg-parent]')
            assert chapters.count() == len(docs), 'all materials stay visible'
            assert page.locator('.cg-leaf').count() == 0 and page.locator('.cg-theme').count() == 0
            # One branch at a time: expanding another material collapses the first.
            page.get_by_role('button', name='第1章 绪论').click()
            stack = page.get_by_role('button', name='第3章 栈和队列')
            stack.click()
            assert page.locator('.cg-leaf').count() == len(nodes), 'direct children of the material only'
            active = page.locator('.cg-chapter.is-active')
            assert active.count() == 1
            page.get_by_role('button', name='第2章 线性表(1) 顺序表').click()
            assert page.locator('.cg-leaf').count() == 0, 'previous branch collapsed'
            stack.click()
            assert page.locator('.cg-leaf').count() == len(nodes)
            # Zoom buttons and fit-to-visible keep the same visible tree.
            canvas = page.locator('.cg-star-map')
            start_width = float(canvas.get_attribute('viewBox').split()[2])
            page.locator('[data-cg-zoom="0.85"]').click()
            zoomed = canvas.get_attribute('viewBox')
            assert float(zoomed.split()[2]) < start_width
            page.locator('[data-cg-fit]').click()
            fitted = float(canvas.get_attribute('viewBox').split()[2])
            assert 800 <= fitted <= 1250, f'fit hugs the visible columns, got {fitted}'
            assert page.evaluate('''() => {
                const svg = document.querySelector('.cg-star-map');
                const box = svg.getBoundingClientRect();
                const groups = [...svg.querySelectorAll('[data-cg-parent],[data-cg-node]')];
                return groups.length > 0 && groups.every(g => {
                    const rect = g.getBoundingClientRect();
                    return rect.left >= box.left - 2 && rect.right <= box.right + 2
                        && rect.top >= box.top - 2 && rect.bottom <= box.bottom + 2;
                });
            }'''), 'every visible node stays inside the fitted viewBox'
            # Wheel zoom centers on the pointer and stays inside the limits.
            box = canvas.bounding_box()
            page.mouse.move(box['x'] + box['width'] * .6, box['y'] + box['height'] * .5)
            page.mouse.wheel(0, -360)
            wheeled = float(canvas.get_attribute('viewBox').split()[2])
            assert wheeled < fitted, 'wheel up zooms in'
            page.mouse.wheel(0, 720)
            assert float(canvas.get_attribute('viewBox').split()[2]) > wheeled, 'wheel down zooms out'
            # Dragging blank canvas pans; node clicks still work afterwards.
            canvas.scroll_into_view_if_needed()
            box = canvas.bounding_box()
            start = None
            for fx, fy in ((.03, .93), (.5, .97), (.97, .5), (.06, .06)):
                x, y = box['x'] + box['width'] * fx, box['y'] + box['height'] * fy
                if page.evaluate('([x, y]) => {const el = document.elementFromPoint(x, y); return el && !el.closest("[role=button]")}', [x, y]):
                    start = (x, y)
                    break
            assert start, 'no blank canvas point found for the pan test'
            page.mouse.move(*start)
            before_pan = canvas.get_attribute('viewBox')
            page.mouse.down()
            page.mouse.move(start[0] + 110, start[1] + 70, steps=6)
            page.mouse.up()
            assert canvas.get_attribute('viewBox') != before_pan, 'drag pans the canvas'
            assert page.locator('.cg-leaf').count() == len(nodes), 'panning must not collapse the branch'
            check_hover_positions(page)
            # Leaf popup: title, fixed practice links, favorite star, no video links.
            page.locator('.cg-leaf').first.click()
            popup = page.locator('[data-cg-pop]')
            assert popup.is_visible()
            star = page.locator('[data-cg-star]')
            assert star.get_attribute('aria-pressed') == 'false'
            assert star.get_attribute('aria-label') == '收藏知识点'
            assert page.locator('.cg-pop-question').count() >= 1
            link = page.locator('.cg-pop-question').first
            practice_href = link.get_attribute('href')
            assert practice_href.startswith('#space/practice/legacy/')
            assert page.locator('[data-cg-pop] .cg-video-link').count() == 0
            page.screenshot(path=str(output/'desktop.png'), full_page=True)
            # Esc closes and returns focus to the leaf node.
            leaf_label = page.locator('.cg-leaf').first.get_attribute('aria-label')
            page.keyboard.press('Escape')
            expect(page.locator('[data-cg-pop]')).to_have_count(0)
            assert page.evaluate("document.activeElement && document.activeElement.getAttribute('aria-label')") == leaf_label
            page.locator('.cg-leaf').first.click()
            page.locator('[data-cg-pop-close]').click()
            expect(page.locator('[data-cg-pop]')).to_have_count(0)
            # Keyboard activation opens the same popup.
            page.evaluate("document.querySelector('.cg-leaf').focus()")
            page.keyboard.press('Enter')
            assert page.locator('[data-cg-pop]').is_visible()
            page.keyboard.press('Escape')
            expect(page.locator('[data-cg-pop]')).to_have_count(0)
            page.evaluate('href => { location.hash = href; }', practice_href.lstrip('#'))
            assert '#space/practice/legacy/' in page.url
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(output/'mobile.png'), full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert not errors, errors
            browser.close()
            print('PASS: layered branches, exclusive expansion, wheel/button zoom, fit, pan, popup, focus, keyboard, desktop/mobile')
    finally:
        server.shutdown(); server.server_close()


if __name__ == '__main__':
    main()
