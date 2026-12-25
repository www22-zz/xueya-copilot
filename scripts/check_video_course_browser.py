"""Acceptance check for the video-course learning page and the Ask sidebar wheel.

Covers the 2026-11-13 delivery:
  * the account / verification panels at the top of the course page are gone;
  * the 算法机制演练屏 source tab and its canvas are gone;
  * in-class quick and custom questions are answered inline, on the same page,
    instead of navigating to the AI assistant;
  * the left sidebar scrolls with a real mouse wheel on the Ask page.

Runs against an isolated temporary host and account: no model call is made and
the stream endpoint is mocked, so no paid API is touched.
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
from playwright.sync_api import sync_playwright, expect

from backend.xueya.app import create_app
from backend.xueya.config import Config
from .browser_runtime import browser_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'test-results/video-course'
USERNAME = 'coursefixture'
COURSE = 'cs-arch-sys'
COURSE_HASH = '#space/learn/videos'
SESSIONS = 40


class NoModel:
    async def generate(self, *args, **kwargs):
        raise AssertionError('In-class answers must come from the mocked stream')


def workspace_seed():
    """A long recent-chat list so the sidebar list becomes scrollable."""
    owner = 'account-' + hashlib.sha256(USERNAME.encode()).hexdigest()[:40]
    sessions = [{
        'id': f's{i}',
        'title': f'第 {i + 1} 个对话：二叉搜索树复杂度复盘',
        'createdAt': '2026-11-12T00:00:00Z',
        'messages': [{'id': f'm{i}', 'role': 'user', 'text': '二叉搜索树查找复杂度为什么是 O(log n)？'}],
    } for i in range(SESSIONS)]
    state = {
        'version': 3,
        'activeId': 'course-default',
        'courses': [{
            'id': 'course-default', 'name': '数据结构', 'archived': False,
            'data': {'documents': [], 'documentCount': 2, 'messages': [],
                     'sessions': sessions, 'sessionId': f's{SESSIONS - 1}'},
        }],
    }
    return 'xueya-copilot-workspace-v3:' + owner, state


def sse(payload):
    return 'data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    storage_key, state = workspace_seed()
    seed_script = (
        "try{localStorage.setItem(" + json.dumps(storage_key) + "," +
        json.dumps(json.dumps(state, ensure_ascii=False)) + ");}catch(e){}"
    )
    checks, page_errors, external, stream_questions = [], [], [], []
    with tempfile.TemporaryDirectory(prefix='xueya-video-course-') as directory:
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
            assert server.started, 'isolated host failed to start'
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
                context = browser.new_context(viewport={'width': 1440, 'height': 1000})

                def local_only(route):
                    if route.request.url.startswith(base + '/'):
                        route.continue_()
                    else:
                        external.append(route.request.url)
                        route.abort()

                def mock_stream(route):
                    try:
                        payload = json.loads(route.request.post_data or '{}')
                    except ValueError:
                        payload = {}
                    question = str(payload.get('question') or '')
                    stream_questions.append(question)
                    answer = f'随堂回答：关于「{question[:60]}」的核心结论已按本节知识切片核对。'
                    body = sse({'type': 'workflow', 'label': '正在核对本节知识切片'})
                    body += sse({'type': 'content', 'text': json.dumps({'answer': answer}, ensure_ascii=False)})
                    body += sse({'type': 'done', 'ok': True, 'answer': answer, 'sources': [],
                                 'engine': '资料问答', 'online': True, 'model': 'controlled'})
                    route.fulfill(status=200, content_type='text/event-stream; charset=utf-8', body=body)

                context.route('**/*', local_only)
                context.route('**/api/agent/stream', mock_stream)
                context.add_init_script(seed_script)
                reply = context.request.post(base + '/api/account/register', data={
                    'username': USERNAME, 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
                assert reply.ok, reply.text()
                page = context.new_page()
                page.set_default_timeout(20000)
                page.on('pageerror', lambda error: page_errors.append(str(error)))

                # ---------- the course page top no longer carries banners ----------
                page.goto(base + '/' + COURSE_HASH)
                course_card = page.locator(f'[data-enter-course="{COURSE}"]')
                description = course_card.locator('.cv-description').inner_text()
                course_card.click()
                expect(page.locator('[data-back-to-catalog]')).to_be_visible()
                expect(page.locator('.cv-course-progress a')).to_have_count(0)
                expect(page.locator('#csBilibiliPlayer')).to_have_attribute('src', re.compile(r'[?&]autoplay=1(?:&|$)'))
                first_title = page.locator('[data-switch-episode] [title]').first.get_attribute('title')
                panel = page.locator('.cv-companion')
                expect(panel.get_by_role('tab')).to_have_text(['课程简介', 'AI 问答', '视频评论'])
                expect(panel.get_by_role('tabpanel')).to_have_count(1)
                expect(panel.get_by_role('tabpanel')).to_contain_text(description)
                player = page.locator('#csBilibiliPlayer').element_handle()
                page.locator('#cv-tab-intro').press('ArrowRight')
                expect(page.locator('#inClassCustomInput')).to_be_visible()
                page.locator('#inClassCustomInput').fill('问题草稿')
                page.locator('#cv-tab-qa').press('End')
                comment = panel.locator('textarea')
                send = panel.locator('[type="submit"]')
                comment.fill('  ')
                expect(send).to_be_disabled()
                message = '本集笔记 <b>缓存</b>'
                comment.fill(message)
                page.locator('#cv-tab-qa').click()
                expect(page.locator('#inClassCustomInput')).to_have_value('问题草稿')
                page.locator('#cv-tab-comments').click()
                expect(comment).to_have_value(message)
                send.click()
                expect(panel.locator('article p')).to_have_text(message)
                expect(panel.locator('article b')).to_have_count(0)
                assert player.evaluate('el => el === document.querySelector("#csBilibiliPlayer")')
                checks.append('video-tabs-keep-player-and-drafts')

                page.locator('[data-switch-episode]').nth(1).click()
                expect(panel.locator('.cv-comments-empty')).to_be_visible()
                page.reload()
                course_card.click()
                page.locator('[data-switch-episode]').first.click()
                page.locator('#cv-tab-comments').click()
                expect(panel.locator('article p')).to_have_text(message)
                page.once('dialog', lambda dialog: dialog.accept())
                panel.locator('[data-delete-comment]').click()
                expect(panel.locator('.cv-comments-empty')).to_be_visible()
                checks.append('episode-comments-persist-and-delete')
                page.locator('#cv-tab-qa').click()
                expect(page.locator('[data-ask-in-class]').first).to_be_visible()
                page_text = page.locator('#spaceContent').inner_text()
                assert '课程与手动完成记录保存在当前账号' not in page_text, 'account banner must be gone'
                assert '导入本账号的本机旧记录' not in page_text, 'import button must be gone'
                assert '平台课程 · 课程来源' not in page_text, 'verification banner must be gone'
                checks.append('course-top-banners-removed')

                # ---------- 算法机制演练屏 entry and canvas are gone ----------
                assert page.locator('[data-switch-source="algo-demo"]').count() == 0, 'demo tab must be gone'
                assert page.locator('#algoCanvas').count() == 0, 'demo canvas must be gone'
                assert '算法机制' not in page_text
                def check_companion_height():
                    video = page.locator('.cv-viewport').bounding_box()
                    panel = page.locator('.cv-companion').bounding_box()
                    assert abs(panel['y'] - video['y']) < 1, (panel, video)
                    assert abs(panel['height'] - video['height']) < 1, (panel, video)
                    field = page.locator('#inClassCustomInput').bounding_box()
                    assert panel['y'] <= field['y'] < field['y'] + field['height'] <= panel['y'] + panel['height']

                check_companion_height()
                page.screenshot(path=str(OUT / 'course-player.png'))
                checks.append('algorithm-demo-entry-removed')

                # ---------- the catalog page top no longer carries the banner ----------
                page.locator('[data-back-to-catalog]').click()
                expect(course_card).to_be_visible()
                catalog_text = page.locator('#lhVideoPane').inner_text()
                assert '课程与手动完成记录保存在当前账号' not in catalog_text
                assert '配套视频课程' not in catalog_text
                assert '进入伴学播放' not in catalog_text
                assert '站内通过 B 站' not in catalog_text
                expect(page.locator('[data-open-add-course]')).to_be_visible()
                courses = json.loads((ROOT / 'frontend/data/video-courses.json').read_text(encoding='utf-8'))
                for course in courses:
                    seconds = sum(sum(int(part) * 60**i for i, part in enumerate(reversed(ep['duration'].split(':'))))
                                  for ep in course['episodes'])
                    hours, rest = divmod(seconds, 3600)
                    minutes, seconds = divmod(rest, 60)
                    cover = page.locator(f'[data-enter-course="{course["id"]}"] .cv-cover')
                    expect(cover.locator('.cv-duration')).to_have_text(f'{hours:02}:{minutes:02}:{seconds:02}')
                checks.append('cover-duration-includes-every-episode')
                page.screenshot(path=str(OUT / 'course-catalog.png'))
                checks.append('catalog-banner-removed')

                # Recommendations are limited to other published courses, independent of filters.
                known = {course['id'] for course in courses}
                related = page.locator('.cv-related [data-enter-course]')
                for course in courses:
                    page.locator(f'.courses-grid [data-enter-course="{course["id"]}"]').click()
                    expect(related).to_have_count(2)
                    ids = [card.get_attribute('data-enter-course') for card in related.all()]
                    assert len(set(ids)) == 2 and set(ids) <= known - {course['id']}, ids
                    expect(related.locator('.cv-duration')).to_have_count(2)
                    if course['id'] == 'cs-ds-algo':
                        page.locator('[data-switch-episode="ds-ep-1"]').click()
                        expect(page.locator('.cv-details')).not_to_contain_text('本节核心考点')
                        title = page.locator('.cv-now-playing strong')
                        title.evaluate('el => el.style.maxWidth = "160px"')
                        assert title.bounding_box()['height'] > 30
                    for width in (1024, 1280, 1920, 1440):
                        page.set_viewport_size({'width': width, 'height': 1000})
                        offsets = page.evaluate("""() => {
                            const box = selector => document.querySelector(selector).getBoundingClientRect();
                            const picker = box('.cv-episodes');
                            const covers = [...document.querySelectorAll('.cv-related .cv-cover')];
                            return [picker.top - box('.cv-related .cv-cover').top,
                                    picker.bottom - box('.cv-related .cv-course:last-child .cv-title').bottom,
                                    box('.cv-now-playing').top - box('.cv-related h3').top,
                                    ...covers.map(el => {
                                        const rect = el.getBoundingClientRect();
                                        return rect.height - rect.width * 9 / 16;
                                    })];
                        }""")
                        assert all(abs(offset) < 1 for offset in offsets), (course['id'], width, offsets)
                    if course['id'] == 'cs-sys-database':
                        assert ids == ['cs-ds-algo', 'mooc-os']
                        related.first.click()
                        expect(page.locator('.cv-progress h2')).to_contain_text('数据结构与算法')
                        expect(page.locator('#csBilibiliPlayer')).to_have_attribute('src', re.compile('autoplay=1'))
                        expect(related).to_have_count(2)
                    page.locator('[data-back-to-catalog]').click()
                checks.append('two-related-courses-and-switch')

                # ---------- quick question is answered on the same page ----------
                course_card.press('Enter')
                page.locator('#cv-tab-qa').click()
                expect(page.locator('[data-ask-in-class]').first).to_be_visible()
                chip_question = page.locator('[data-ask-in-class]').first.inner_text().strip()
                page.locator('[data-ask-in-class]').first.click()
                thread_box = page.locator('#csInClassThread')
                expect(thread_box).to_be_visible()
                expect(thread_box.locator('.cs-inclass-answer')).to_have_count(1)
                expect(thread_box.locator('.cs-inclass-answer').first).to_contain_text('随堂回答')
                expect(thread_box.locator('.cs-inclass-user-bubble').first).to_contain_text(chip_question[:12])
                assert page.evaluate('() => location.hash') == COURSE_HASH, 'quick ask must not navigate away'
                assert stream_questions and first_title in stream_questions[-1]
                page.screenshot(path=str(OUT / 'course-inclass-quick.png'))
                checks.append('quick-question-answered-inline')

                # ---------- custom question via Enter is answered on the same page ----------
                page.locator('#inClassCustomInput').fill('CPI 和 MIPS 指标在评估 CPU 性能时有哪些局限？')
                page.locator('#inClassCustomInput').press('Enter')
                expect(thread_box.locator('.cs-inclass-answer')).to_have_count(2)
                expect(thread_box.locator('.cs-inclass-user-bubble')).to_have_count(2)
                assert page.evaluate('() => location.hash') == COURSE_HASH, 'custom ask must not navigate away'
                assert 'CPI 和 MIPS' in stream_questions[-1] and first_title in stream_questions[-1]
                assert page.locator('#inClassCustomInput').input_value() == ''
                page.screenshot(path=str(OUT / 'course-inclass-custom.png'))
                checks.append('custom-question-answered-inline')
                for width in (1024, 1280, 1920, 1440):
                    page.set_viewport_size({'width': width, 'height': 1000})
                    check_companion_height()
                    assert page.locator('.cv-discussion').evaluate("""node => {
                        node.scrollTop = node.scrollHeight;
                        return node.clientHeight > 0 && node.scrollTop > 0;
                    }""")
                checks.append('companion-matches-video-and-scrolls')

                # Completion must leave both the video and the conversation intact.
                player = page.locator('#csBilibiliPlayer')
                original = player.element_handle()
                progress = page.locator('.cv-progress progress')
                expect(progress).to_have_attribute('value', '0')
                mark = page.locator('[data-toggle-ep-complete]').first
                mark.click()
                expect(mark).to_have_attribute('aria-pressed', 'true')
                expect(progress).to_have_attribute('value', '1')
                assert original.evaluate('node => node === document.querySelector("#csBilibiliPlayer")')
                expect(page.locator('#csInClassThread')).to_be_visible()
                expect(thread_box.locator('.cs-inclass-answer')).to_have_count(2)
                assert page.evaluate('() => location.hash') == COURSE_HASH
                checks.append('mark-keeps-player-and-thread')

                # ---------- the thread can be cleared ----------
                page.locator('[data-inclass-clear]').click()
                expect(thread_box).to_be_hidden()
                checks.append('in-class-thread-clear')

                # ---------- every video course uses the same inline thread ----------
                page.locator('[data-back-to-catalog]').click()
                page.locator('[data-enter-course="cs-ds-algo"]').click()
                expect(progress).to_have_attribute('value', '0')
                expect(progress).to_have_attribute('max', '474')
                assert '关联学习闭环推荐' not in page.locator('#lhVideoPane').inner_text()
                groups = page.locator('[data-episode-page]')
                episodes = page.locator('[data-switch-episode]')
                expect(groups).to_have_count(10)
                expect(groups.last).to_have_text('451–474')
                expect(episodes).to_have_count(50)
                original = player.element_handle()
                groups.last.click()
                expect(episodes).to_have_count(24)
                expect(episodes.first.locator('.cv-episode-number')).to_have_text('451')
                mark.click()
                expect(progress).to_have_attribute('value', '1')
                expect(mark).to_have_attribute('aria-pressed', 'true')
                page.locator('.cv-episodes').screenshot(path=OUT / 'episodes-last.png')
                search = page.locator('#episodeSearchInput')
                search.fill('51')
                expect(episodes).to_have_count(1)
                expect(episodes.first.locator('.cv-episode-number')).to_have_text('51')
                mark.click()
                expect(progress).to_have_attribute('value', '2')
                expect(search).to_have_value('51')
                fold = page.locator('[data-fold-episodes]')
                fold.click()
                expect(episodes.first).to_be_hidden()
                expect(search).to_be_hidden()
                fold.click()
                expect(search).to_have_value('51')
                expect(mark).to_have_attribute('aria-pressed', 'true')
                mark.click()
                expect(progress).to_have_attribute('value', '1')
                search.fill('没有这个分集')
                expect(page.locator('.cv-no-results')).to_be_visible()
                search.fill('概论')
                expect(episodes.first).to_contain_text('概论')
                search.clear()
                assert original.evaluate('node => node === document.querySelector("#csBilibiliPlayer")')
                checks.append('groups-search-collapse-and-independent-marks')
                page.reload()
                page.locator('[data-enter-course="cs-ds-algo"]').click()
                expect(progress).to_have_attribute('value', '1')
                expect(groups.nth(1)).to_have_attribute('aria-pressed', 'true')
                groups.last.click()
                expect(mark).to_have_attribute('aria-pressed', 'true')
                checks.append('course-progress-persisted')
                for width in (1440, 1024, 390, 320):
                    page.set_viewport_size({'width': width, 'height': 1000})
                    page.evaluate("theme => window.XueyaThemes.applyTheme(theme)",
                                  'night-study' if width in (1440, 390) else 'clean-white')
                    page.wait_for_timeout(450)  # Allow the site's theme transition to finish.
                    page.locator('.cv-episodes').screenshot(path=OUT / f'episodes-{width}.png')
                    page.locator('.cv-course-progress').screenshot(path=OUT / f'progress-{width}.png')
                    assert page.evaluate("""() => {
                        const box = sel => document.querySelector(sel).getBoundingClientRect();
                        return box('.cv-episodes .cv-search span').right < box('#episodeSearchInput').left
                            && box('.cv-episodes').right <= innerWidth
                            && box('.cv-course-progress').right <= innerWidth
                            && [...document.querySelectorAll('.cv-episode')].every(row =>
                                row.scrollWidth <= row.clientWidth + 1 &&
                                (row.querySelector('[title]').getBoundingClientRect().right <=
                                 row.querySelector('.cv-mark').getBoundingClientRect().left + 1 ||
                                 row.querySelector('.cv-mark').getBoundingClientRect().right <=
                                 row.querySelector('[title]').getBoundingClientRect().left));
                    }"""), width
                checks.append('episode-layout-desktop-and-mobile')
                page.set_viewport_size({'width': 1440, 'height': 1000})
                episodes.last.click()
                expect(page.locator('.cv-open-episode')).to_have_attribute('href', re.compile(r'[?&]p=474$'))
                groups.first.click()
                episodes.nth(1).click()
                page.locator('#cv-tab-qa').click()
                expect(page.locator('.cv-open-episode')).to_have_attribute('href', re.compile(r'[?&]p=2$'))
                expect(page.locator('[data-ask-in-class]').first).to_be_visible()
                page.locator('[data-ask-in-class]').nth(1).click()
                expect(page.locator('#csInClassThread')).to_be_visible()
                expect(page.locator('#csInClassThread .cs-inclass-answer')).to_have_count(1)
                assert page.evaluate('() => location.hash') == COURSE_HASH
                checks.append('inline-thread-applies-to-every-video-course')

                # ---------- the Ask sidebar scrolls with a real mouse wheel ----------
                page.goto(base + '/#space/ask')
                expect(page.locator('#stitchSidebar')).to_be_visible()
                page.wait_for_function(
                    f'document.querySelectorAll("#stitchRecentSessions .session-item-row").length === {SESSIONS}')
                metrics = page.evaluate(
                    """() => {
                        const list = document.querySelector('#stitchRecentSessions');
                        return {scrollHeight: list.scrollHeight, clientHeight: list.clientHeight};
                    }""")
                assert metrics['scrollHeight'] > metrics['clientHeight'], metrics
                box = page.locator('#stitchRecentSessions').bounding_box()
                page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
                before = page.evaluate("() => document.querySelector('#stitchRecentSessions').scrollTop")
                page.mouse.wheel(0, 420)
                page.wait_for_timeout(500)
                after = page.evaluate("() => document.querySelector('#stitchRecentSessions').scrollTop")
                assert after > before, f'sidebar wheel did not scroll: {before} -> {after}'
                assert page.evaluate('() => scrollY') == 0, 'page itself must not scroll'
                page.screenshot(path=str(OUT / 'ask-sidebar-wheel.png'))
                checks.append('ask-sidebar-wheel-scroll')

                assert not page_errors, page_errors
                browser.close()
            result = {
                'status': 'passed',
                'checks': checks,
                'streamQuestions': stream_questions,
                'externalRequests': external,
                'pageErrors': page_errors,
                'paidApiCalls': 0,
                'screenshots': sorted(path.name for path in OUT.glob('*.png')),
            }
            (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=False))
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == '__main__':
    main()
