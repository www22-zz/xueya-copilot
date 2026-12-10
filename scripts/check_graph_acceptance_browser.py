"""Full acceptance run for the layered graph, popup and favorited knowledge points.

Imports the eight local library materials into a throwaway account, then walks
the documented acceptance path: enter the graph, drill into 括号匹配, favorite it,
return from the practice page through the sidebar entry, unfavorite, and check
persistence after refresh. Never calls a model; blocks every external request.
"""
import hashlib
import json
import re
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.xueya.app import create_app
from backend.xueya.config import Config
from .browser_runtime import browser_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'test-results/graph-acceptance'
USERNAME = 'graphaccept'
LIBRARY = ROOT / '资料库'
STACK_QUEUE = ROOT / 'materials' / 'stack-queue' / '栈与队列知识库.md'
MATERIALS = [
    (STACK_QUEUE, '栈与队列'),
    (LIBRARY / 'graph(1).md', '图知识库：从基础到进阶'),
    (LIBRARY / 'linear-list(1).md', '线性表与链表知识库：从基础到进阶'),
    (LIBRARY / 'algorithm-design(1).md', '算法设计与复杂度知识库：从基础到进阶'),
    (LIBRARY / 'sorting(1).md', '排序知识库：从基础到进阶'),
    (LIBRARY / 'string-array(1).md', '字符串与多维数组知识库：从基础到进阶'),
    (LIBRARY / 'tree-binary-tree(1).md', '树和二叉树知识库：从基础到进阶'),
    (LIBRARY / 'search-hash(1).md', '查找与哈希知识库：从基础到进阶'),
]


class NoModel:
    async def generate(self, *args, **kwargs):
        raise AssertionError('Acceptance rendering must not call an AI service')


def workspace_seed(owner):
    return {
        'version': 3, 'activeId': 'course-default',
        'courses': [{'id': 'course-default', 'name': '数据结构', 'archived': False,
                     'data': {'documents': [], 'documentCount': 0, 'messages': [], 'sessions': [
                         {'id': 's1', 'title': '新的对话', 'createdAt': '2026-12-10T08:00:00Z', 'messages': []}],
                         'sessionId': 's1'}}],
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    owner = 'account-' + hashlib.sha256(USERNAME.encode()).hexdigest()[:40]
    key = 'xueya-copilot-workspace-v3:' + owner
    seed = workspace_seed(owner)
    seed_script = ("try{localStorage.setItem(" + json.dumps(key) + "," +
                   json.dumps(json.dumps(seed, ensure_ascii=False)) + ");}catch(e){}")
    checks, errors, external = [], [], []
    with tempfile.TemporaryDirectory(prefix='xueya-graph-acceptance-') as directory:
        app = create_app(Config(root=ROOT, data_dir=Path(directory), api_key='',
                                auto_import_demo=False, preserve_legacy_data=True), provider=NoModel())
        sock = socket.socket(); sock.bind(('127.0.0.1', 0))
        base = f'http://127.0.0.1:{sock.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', timeout_graceful_shutdown=3))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
                context = browser.new_context(viewport={'width': 1440, 'height': 1000})

                def local_only(route):
                    if route.request.url.startswith(base + '/'):
                        route.continue_()
                    else:
                        external.append(route.request.url)
                        route.abort()

                context.route('**/*', local_only)
                context.add_init_script(seed_script)
                reply = context.request.post(base + '/api/account/register', data={
                    'username': USERNAME, 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
                assert reply.ok
                token = context.request.get(base + '/api/platform/bootstrap').json()['token']
                headers = {'Content-Type': 'application/json', 'X-Xueya-Token': token}
                for path, chapter in MATERIALS:
                    text = path.read_text(encoding='utf-8')
                    response = context.request.post(
                        base + '/api/platform/library/text', headers=headers,
                        data=json.dumps({'courseId': 'course-default', 'title': path.stem,
                                         'chapter': chapter, 'text': text,
                                         'idempotencyKey': 'accept-' + re.sub(r'[^\w.-]', '-', path.stem)},
                                        ensure_ascii=False))
                    assert response.ok, f'import failed for {path.name}: {response.text}'
                graph = None
                for _ in range(240):
                    graph = context.request.get(base + '/api/learning/space/course-graph',
                                                headers=headers).json()
                    ready = sum(1 for d in graph['documents'] if d['ready'])
                    if ready == len(MATERIALS) and graph['coverage']['outlineNodes'] >= 120:
                        break
                    time.sleep(.5)
                else:
                    raise AssertionError('materials did not finish parsing in time')
                concepts = [n for n in graph['nodes'] if n['kind'] == 'concept']
                assert all(n.get('introduction') and 1 <= n['difficulty']['stars'] <= 5 for n in concepts)
                checks.append('all-leaves-have-introduction-and-five-star-rating')

                page = context.new_page()
                page.set_default_timeout(15000)
                page.on('pageerror', lambda error: errors.append(str(error)))

                # ---------- enter the graph ----------
                page.goto(base + '/#space/materials')
                expect(page.locator('#materialLearning')).to_be_visible()
                page.locator('[data-cg-book="数据结构"]').click()
                expect(page.locator('.cg-star-root')).to_have_count(1)
                expect(page.locator('.cg-chapter')).to_have_count(len(MATERIALS))
                expect(page.locator('.cg-theme')).to_have_count(0)
                expect(page.locator('.cg-leaf')).to_have_count(0)
                checks.append('enter-nine-nodes-root-plus-materials')

                # ---------- layered drill-down (counts are relational: the
                # freshly imported markdown also yields code-section leaves) ----------
                page.get_by_role('button', name='栈与队列').click()
                first_themes = page.locator('.cg-theme').count()
                first_leaves = page.locator('.cg-leaf').count()
                assert first_themes >= 5, first_themes
                assert page.get_by_role('button', name=re.compile('^主题 队列')).count() == 1
                page.get_by_role('button', name=re.compile('^主题 队列')).click()
                assert page.locator('.cg-theme').count() > first_themes
                mid_leaves = page.locator('.cg-leaf').count()
                assert mid_leaves >= 3, mid_leaves
                page.get_by_role('button', name=re.compile('^主题 循环队列')).click()
                assert page.locator('.cg-leaf').count() >= 4
                assert page.get_by_role('button', name=re.compile('循环队列的统一约定与公式')).count() == 1
                checks.append('expand-one-level-per-click')

                # ---------- wheel zoom and drag pan ----------
                canvas = page.locator('.cg-star-map')
                canvas.scroll_into_view_if_needed()
                box = canvas.bounding_box()
                page.mouse.move(box['x'] + box['width'] * .55, box['y'] + box['height'] * .5)
                zoomed_out = canvas.get_attribute('viewBox')
                page.mouse.wheel(0, -300)
                page.wait_for_function("width => Number(document.querySelector('.cg-star-map').getAttribute('viewBox').split(' ')[2]) < width",
                                       arg=float(zoomed_out.split()[2]))
                zoomed_in = float(canvas.get_attribute('viewBox').split()[2])
                page.mouse.wheel(0, 600)
                page.wait_for_function("width => Number(document.querySelector('.cg-star-map').getAttribute('viewBox').split(' ')[2]) > width",
                                       arg=zoomed_in)
                start = None
                for fx, fy in ((.03, .93), (.5, .97), (.97, .5)):
                    x, y = box['x'] + box['width'] * fx, box['y'] + box['height'] * fy
                    if page.evaluate('([x, y]) => {const el = document.elementFromPoint(x, y); return el && !el.closest("[role=button]")}', [x, y]):
                        start = (x, y)
                        break
                assert start, 'no blank canvas point found'
                before_pan = canvas.get_attribute('viewBox')
                page.mouse.move(*start)
                page.mouse.down()
                page.mouse.move(start[0] + 100, start[1] + 60, steps=5)
                page.mouse.up()
                assert canvas.get_attribute('viewBox') != before_pan
                checks.append('wheel-zoom-and-pan')

                # ---------- popup on the leaf ----------
                page.locator('#stitchFavoritesToggle').click()
                ring_leaf = page.get_by_role('button', name=re.compile('循环队列的统一约定与公式'))
                ring_leaf.click()
                expect(page.locator('[data-cg-pop]')).to_be_visible()
                expect(page.locator('#cgPopTitle')).to_have_text('循环队列的统一约定与公式')
                expect(page.locator('.cg-pop-breadcrumb')).to_contain_text('栈与队列')
                expect(page.locator('.cg-pop-breadcrumb')).to_contain_text('队列')
                expect(page.locator('.cg-pop-breadcrumb')).to_contain_text('循环队列')
                expect(page.locator('.cg-pop-question')).not_to_have_count(0)
                expect(page.locator('.cg-pop-introduction p')).not_to_be_empty()
                expect(page.locator('.cg-difficulty-stars')).to_have_attribute('aria-label', '难度 2 / 5 星')
                expect(ring_leaf).to_have_attribute('aria-label', re.compile('参考难度 2/5 星'))
                expect(ring_leaf.locator('.cg-star-sub')).to_contain_text('★★☆☆☆')
                assert '%2218%22' in page.locator('body').evaluate('el => getComputedStyle(el).cursor')
                assert '%2218%22' in page.locator('.cg-star-map').evaluate('el => getComputedStyle(el).cursor')
                assert page.locator('[data-cg-pop] .cg-video-link').count() == 0
                checks.append('leaf-popup-title-and-fixed-practice')

                # ---------- favorite and sidebar sync ----------
                star = page.locator('[data-cg-star]')
                expect(star).to_have_attribute('aria-pressed', 'false')
                star.click()
                expect(star).to_have_attribute('aria-pressed', 'true')
                expect(star).to_have_attribute('aria-label', '取消收藏')
                expect(page.locator('#stitchFavoritesList')).to_be_visible()
                items = page.locator('.sidebar-favorite-item')
                expect(items).to_have_count(1)
                expect(items.first).to_contain_text('循环队列的统一约定与公式')
                expect(items.first).to_contain_text('队列 / 循环队列')
                expect(page.locator('#stitchFavoritesCount')).to_have_text('1')
                checks.append('favorite-syncs-sidebar-list')

                # ---------- Esc keeps canvas state and returns focus ----------
                kept_view = canvas.get_attribute('viewBox')
                kept_leaves = page.locator('.cg-leaf').count()
                assert kept_leaves >= 4
                page.keyboard.press('Escape')
                expect(page.locator('[data-cg-pop]')).to_have_count(0)
                assert page.evaluate(
                    "document.activeElement && document.activeElement.getAttribute('aria-label') || ''"
                ).startswith('循环队列的统一约定与公式')
                assert canvas.get_attribute('viewBox') == kept_view
                expect(page.locator('.cg-leaf')).to_have_count(kept_leaves)
                checks.append('close-keeps-canvas-and-returns-focus')

                # ---------- another material collapses the old branch ----------
                page.get_by_role('button', name='排序知识库：从基础到进阶').click()
                expect(page.locator('.cg-star-map').get_by_role('button', name=re.compile('循环队列的统一约定与公式'))).to_have_count(0)
                expect(page.get_by_role('button', name=re.compile('^主题 队列'))).to_have_count(0)
                assert page.locator('.cg-theme').count() >= 5
                checks.append('sibling-branch-exclusive')

                # ---------- unique search hit jumps and opens the popup ----------
                page.locator('[data-cg-search]').fill('栈应用：括号匹配')
                expect(page.locator('#cgPopTitle')).to_have_text('栈应用：括号匹配')
                expect(page.locator('.cg-pop-empty')).to_contain_text('暂无关联题目')
                star = page.locator('[data-cg-star]')
                star.click()
                expect(star).to_have_attribute('aria-pressed', 'true')
                expect(page.locator('.sidebar-favorite-item')).to_have_count(2)
                checks.append('search-unique-hit-opens-popup')

                # ---------- practice page then sidebar deep link back ----------
                page.locator('[data-cg-pop-close]').click()
                expect(page.locator('[data-cg-pop]')).to_have_count(0)
                # The reported empty algorithm leaf now shows source prose and a rating.
                page.locator('[data-cg-search]').fill('算法、输入契约与正确性证明')
                expect(page.locator('#cgPopTitle')).to_have_text('算法、输入契约与正确性证明')
                expect(page.locator('.cg-pop-introduction p')).to_contain_text('有限步骤')
                expect(page.locator('.cg-difficulty-stars')).to_have_attribute('aria-label', '难度 3 / 5 星')
                expect(page.locator('.cg-pop-empty')).to_be_visible()
                page.locator('[data-cg-pop]').screenshot(path=str(OUT / 'algorithm-introduction-dark.png'))
                checks.append('empty-algorithm-leaf-shows-source-introduction-and-difficulty')
                page.locator('[data-cg-pop-close]').click()
                page.goto(base + '/#space/practice/legacy')
                expect(page.locator('#practiceModule')).to_be_visible()
                expect(page.locator('.sidebar-favorite-item')).to_have_count(2)
                page.locator('.sidebar-favorite-item', has_text='括号匹配').first.click()
                expect(page.locator('#cgPopTitle')).to_have_text('栈应用：括号匹配')
                expect(page.locator('[data-cg-star]')).to_have_attribute('aria-pressed', 'true')
                assert re.search(r'#space/materials/graph/[^/]+/.+', page.url), page.url
                checks.append('sidebar-entry-returns-to-same-node')

                # ---------- unfavorite, then persistence across reload ----------
                page.locator('[data-cg-star]').click()
                expect(page.locator('[data-cg-star]')).to_have_attribute('aria-pressed', 'false')
                expect(page.locator('.sidebar-favorite-item')).to_have_count(1)
                page.reload()
                page.goto(base + '/#space/overview')
                expect(page.locator('#stitchSidebar')).to_be_visible()
                page.locator('#stitchFavoritesToggle').click()
                expect(page.locator('.sidebar-favorite-item')).to_have_count(1)
                expect(page.locator('.sidebar-favorite-item').first).to_contain_text('循环队列的统一约定与公式')
                checks.append('unfavorite-and-persistence-after-reload')

                # ---------- keyboard entry and narrow screens ----------
                page.goto(base + '/#space/materials')
                expect(page.locator('.cg-leaf').first).to_be_visible()
                page.evaluate("document.querySelector('.cg-leaf').focus()")
                page.keyboard.press('Enter')
                expect(page.locator('[data-cg-pop]')).to_be_visible()
                page.screenshot(path=str(OUT / 'popup-keyboard-dark.png'), full_page=True)
                page.keyboard.press('Escape')
                expect(page.locator('[data-cg-pop]')).to_have_count(0)
                page.set_viewport_size({'width': 390, 'height': 844})
                expect(page.locator('.cg-leaf').first).to_be_visible()
                page.locator('.cg-leaf').first.click()
                expect(page.locator('[data-cg-pop]')).to_be_visible()
                page.wait_for_function("getComputedStyle(document.querySelector('[data-cg-pop]')).transform === 'none'")
                pop_box = page.locator('[data-cg-pop]').bounding_box()
                page.screenshot(path=str(OUT / 'popup-narrow.png'), full_page=False)
                assert pop_box['x'] >= -1 and pop_box['y'] >= -1, pop_box
                assert pop_box['x'] + pop_box['width'] <= 391 and pop_box['y'] + pop_box['height'] <= 845, pop_box
                assert page.locator('[data-cg-pop-close]').is_visible()
                page.keyboard.press('Escape')
                page.set_viewport_size({'width': 1440, 'height': 1000})
                page.evaluate("window.XueyaPreferences.applyTheme('light')")
                page.wait_for_timeout(150)
                page.locator('.cg-leaf').first.click()
                expect(page.locator('[data-cg-pop]')).to_be_visible()
                page.wait_for_function("getComputedStyle(document.querySelector('[data-cg-pop]')).transform === 'none'")
                page.screenshot(path=str(OUT / 'popup-light.png'), full_page=True)
                page.evaluate("window.XueyaPreferences.applyTheme('dark')")

                assert not external, external
                assert not errors, errors
                browser.close()
            result = {'status': 'passed', 'checks': checks, 'pageErrors': errors,
                      'externalRequests': external, 'paidApiCalls': 0,
                      'screenshots': sorted(path.name for path in OUT.glob('*.png'))}
            (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=False))
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == '__main__':
    main()
