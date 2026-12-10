"""Isolated browser acceptance for the public homepage learning journey.

Runs with a temporary database and a controlled, browser-mocked answer stream.
No external request or paid model call is allowed. Screenshots and a JSON report
are written to the ignored test-results/homepage directory.
"""
from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

from backend.xueya.app import create_app
from backend.xueya.config import Config
from .browser_runtime import browser_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test-results" / "homepage"
USERNAME = "homepagefixture"
ROUTES = [
    "#space/knowledge",
    "#space/ask",
    "#space/materials",
    "#space/practice",
    "#space/practice/hot100",
    "#space/exams",
    "#space/review",
    "#space/materials/plan",
    "#space/analysis/plans",
]


class NoModel:
    async def generate(self, *args, **kwargs):
        raise AssertionError("The isolated homepage check must not call a real model")


def sse(payload: dict) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def reveal_page(page: Page) -> None:
    reveals = page.locator("#homePage .reveal")
    for index in range(reveals.count()):
        reveal = reveals.nth(index)
        # Center the target inside the reveal observer's inset viewport, even
        # when it was already visible at the very bottom of the screen.
        reveal.evaluate("el => { const r=el.getBoundingClientRect(); scrollTo({top:scrollY+r.top+r.height/2-innerHeight/2,behavior:'instant'}); }")
        page.wait_for_function(
            "el => el.classList.contains('is-visible')", arg=reveal.element_handle()
        )
    page.evaluate("() => scrollTo({top: 0, behavior: 'instant'})")


def check_width(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 1000 if width >= 768 else 844})
    page.goto(page.url.split("#", 1)[0] + "#home")
    page.reload()
    expect(page.locator(".home-header")).to_be_visible()
    expect(page.get_by_role("link", name="功能演示", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="原文引用", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="练习巩固", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="学习路线", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="进入学习空间", exact=True)).to_be_visible()
    expect(page.locator(".home-nav a")).to_have_count(4)
    expect(page.locator("#motionToggle, .scroll-note")).to_have_count(0)
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), f"horizontal overflow at {width}"

    geometry = page.evaluate(
        """() => {
            const rect = selector => document.querySelector(selector).getBoundingClientRect().toJSON();
            return {copy: rect('#possibilities .home-feature-copy'),
                    demo: rect('#possibilities .home-feature-stage'),
                    evidenceArt: rect('#evidence .evidence-art'),
                    evidenceCopy: rect('#evidence .evidence-copy'),
                    route: [...document.querySelectorAll('.route-stop')].map(el => el.getBoundingClientRect().toJSON())};
        }"""
    )
    if width > 900:
        assert geometry["copy"]["x"] < geometry["demo"]["x"], "question columns are not text/demo"
        assert geometry["evidenceArt"]["x"] < geometry["evidenceCopy"]["x"], "evidence columns are not demo/text"
        assert geometry["copy"]["y"] > geometry["demo"]["y"], "question copy must sit below the demo's top edge"
        assert geometry["evidenceCopy"]["y"] > geometry["evidenceArt"]["y"], "evidence copy must sit below the art's top edge"
    else:
        assert geometry["copy"]["y"] < geometry["demo"]["y"], "mobile copy must precede the demo"
        assert geometry["evidenceCopy"]["y"] < geometry["evidenceArt"]["y"], "mobile evidence copy must precede the art"
    if width <= 700:
        assert all(a["y"] < b["y"] for a, b in zip(geometry["route"], geometry["route"][1:])), "mobile route is not vertical"

    reveal_page(page)
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), f"revealed page overflows at {width}"
    # Freeze the already-exercised, one-shot reveal end state for truthful full-page captures.
    page.add_style_tag(content="#homePage .reveal{opacity:1!important;transform:none!important}"
                       "#homePage #demoContent[data-demo-stage] :is(.demo-question,.demo-answer,.demo-response,.demo-source,.demo-answer-note){visibility:visible!important}"
                       "#homePage #demoContent :is(.demo-thinking,.demo-draft,.demo-pointer){display:none!important}")
    names = {1440: "desktop-full", 768: "tablet-768-full", 390: "mobile-390-full", 360: "mobile-360-full"}
    page.screenshot(path=str(OUT / f"{names[width]}.png"), full_page=True, animations="disabled")
    if width in (1440, 390):
        page.add_style_tag(content=".home-header,.skip-link{display:none!important}")
        page.locator("#learning-path").screenshot(path=str(OUT / f"learning-route-{width}.png"), animations="disabled")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []
    page_errors: list[str] = []
    console_errors: list[str] = []
    external: list[str] = []
    stream_questions: list[str] = []

    with tempfile.TemporaryDirectory(prefix="xueya-homepage-") as directory:
        app = create_app(Config(root=ROOT, data_dir=Path(directory), api_key="",
                                auto_import_demo=False, preserve_legacy_data=True), provider=NoModel())
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=3))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started, "isolated host failed to start"

            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 1000}, service_workers="block")
                try:
                    def local_only(route):
                        if route.request.url.startswith(base + "/"):
                            route.continue_()
                        else:
                            external.append(route.request.url)
                            route.abort()

                    def mock_stream(route):
                        payload = json.loads(route.request.post_data or "{}")
                        question = str(payload.get("question") or "")
                        stream_questions.append(question)
                        answer = "受控回答：平衡二叉搜索树的查找复杂度为 O(log n)。"
                        body = sse({"type": "workflow", "label": "正在核对受控讲义"})
                        body += sse({"type": "content", "text": json.dumps({"answer": answer}, ensure_ascii=False)})
                        body += sse({"type": "done", "ok": True, "answer": answer, "sources": [],
                                     "engine": "资料问答", "online": True, "model": "controlled"})
                        route.fulfill(status=200, content_type="text/event-stream; charset=utf-8", body=body)

                    context.route("**/*", local_only)
                    context.route("**/api/agent/stream", mock_stream)
                    reply = context.request.post(base + "/api/account/register", data={
                        "username": USERNAME, "password": "Fixture123", "confirmPassword": "Fixture123"})
                    assert reply.ok, reply.text()
                    page = context.new_page()
                    page.set_default_timeout(20000)
                    page.on("pageerror", lambda error: page_errors.append(str(error)))
                    page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)

                    page.goto(base + "/#home")
                    expect(page.locator(".home-header")).to_be_visible()
                    expect(page.locator(".closing-section")).to_have_count(0)
                    expect(page.locator(".route-stop")).to_have_count(6)
                    expect(page.locator(".route-road-edge")).to_have_count(2)
                    expect(page.locator(".route-footprints ellipse")).to_have_count(24)
                    for selector, title in {
                        "#possibilitiesTitle": "让每一份资料，都能与你对话",
                        "#evidenceTitle": "每一个答案，都有迹可循",
                        "#rhythmTitle": "从理解知识，到真正掌握",
                        "#learningPathTitle": "让每一次学习，成为下一次进步的起点",
                    }.items():
                        expect(page.locator(selector)).to_have_text(title)
                    assert page.locator(".home-header .brand").get_attribute("href") == "#home"
                    assert not stream_questions, "viewing the homepage must not call the model"
                    checks.append("navigation-and-static-examples")

                    page.evaluate(
                        """() => {
                            window.homeDemoStages = [];
                            const el = document.querySelector('#demoContent');
                            const record = () => {
                                window.homeDemoStages.push(el.dataset.demoStage || 'complete');
                                if (el.dataset.demoStage === 'aiming') {
                                    window.demoStartedAt = performance.now();
                                    window.homeIntro = {
                                        preview: document.querySelector('#possibilities .product-demo').getBoundingClientRect().toJSON(),
                                        section: document.querySelector('#possibilities').getBoundingClientRect().toJSON(),
                                        inert: document.querySelector('#possibilities .home-feature-link').inert
                                    };
                                }
                            };
                            record();
                            new MutationObserver(record).observe(el, {attributes: true, attributeFilter: ['data-demo-stage']});
                            const section = document.querySelector('#possibilities');
                            new MutationObserver(() => {
                                if (section.dataset.demoLayout === 'arranging') {
                                    window.homeLayoutStarted = {elapsed: performance.now() - window.demoStartedAt, stage: el.dataset.demoStage};
                                }
                            }).observe(section, {attributes: true, attributeFilter: ['data-demo-layout']});
                        }"""
                    )
                    page.locator("#demoContent").scroll_into_view_if_needed()
                    page.wait_for_function("() => document.querySelector('#demoContent').dataset.demoStage === 'typing'")
                    initial = page.evaluate('() => window.homeIntro')
                    intro, section = initial['preview'], initial['section']
                    assert intro and section
                    assert abs(intro["x"] + intro["width"] / 2 - section["x"] - section["width"] / 2) < 2
                    assert initial['inert']
                    page.screenshot(path=str(OUT / "question-centered.png"))
                    page.wait_for_function("() => window.homeLayoutStarted")
                    layout_start = page.evaluate('() => window.homeLayoutStarted')
                    elapsed = layout_start['elapsed']
                    assert 900 <= elapsed < 1600, f"copy entry started at {elapsed}ms"
                    assert layout_start['stage'] == 'typing'
                    page.wait_for_timeout(800)
                    page.screenshot(path=str(OUT / "question-moving.png"))
                    assert page.locator("#demoContent").get_attribute("data-demo-stage"), "conversation must continue during layout movement"
                    page.wait_for_function(
                        "() => window.homeDemoStages.includes('answering') && !document.querySelector('#demoContent').dataset.demoStage"
                    )
                    expect(page.locator(".demo-response")).to_be_visible()
                    expect(page.locator(".demo-source")).to_be_visible()
                    assert "O(log n)" in page.locator(".demo-response").inner_text()
                    assert not stream_questions, "playing the example must not call the model"
                    checks.append("question-answer-citation-playback")
                    page.wait_for_function("() => !document.querySelector('#possibilities').dataset.demoLayout")
                    settled = page.locator("#possibilities .product-demo").bounding_box()
                    assert settled and settled["x"] > intro["x"] + 100
                    assert settled["width"] < intro["width"] * .9
                    assert not page.locator("#possibilities .home-feature-link").evaluate("el => el.inert")
                    assert page.locator("#possibilities h2").evaluate("el => getComputedStyle(el).opacity") == "1"
                    page.screenshot(path=str(OUT / "question-settled.png"))
                    checks.append("centered-conversation-copy-entry-and-right-settle")

                    ask_link = page.locator('.home-ask-link')
                    assert ask_link.get_attribute('aria-label') == '用我的资料提问'
                    assert ask_link.get_attribute('href') == '#space/ask'
                    labels = ask_link.locator('.home-ask-labels > span')
                    assert labels.nth(0).inner_text() == '用我的资料提问'
                    assert labels.nth(1).inner_text() == '立即上传或关联资料'
                    box = ask_link.bounding_box()
                    assert box
                    clip = dict(x=box['x'] - 8, y=box['y'] - 8, width=box['width'] + 16, height=box['height'] + 16)
                    page.screenshot(path=str(OUT / 'ask-pill-default.png'), clip=clip)
                    await_hover = "() => getComputedStyle(document.querySelector('.home-ask-labels > span + span')).opacity === '1'"
                    ask_link.hover()
                    page.wait_for_function(await_hover)
                    page.wait_for_function("() => document.querySelector('.home-ask-pill').getAnimations().some(a => a.animationName === 'home-ask-orbit' && a.playbackRate > 2)")
                    page.screenshot(path=str(OUT / 'ask-pill-hover.png'), clip=clip)
                    ask_link.focus()
                    page.keyboard.press('Tab')
                    page.keyboard.press('Shift+Tab')
                    assert ask_link.evaluate("el => el.matches(':focus-visible')")
                    page.mouse.move(0, 0)
                    page.wait_for_function(await_hover)
                    ask_link.evaluate('el => el.blur()')
                    page.wait_for_function("() => getComputedStyle(document.querySelector('.home-ask-labels > span + span')).opacity === '0'")
                    checks.append('ask-pill-hover-keyboard-label-swap-and-orbit-speed')

                    highlight = page.locator('#evidence .excerpt-paper mark')
                    assert highlight.inner_text() == "最多沿着一条根到叶的路径进行。"
                    assert highlight.get_attribute('data-highlight') == 'waiting'
                    expect(page.locator('.evidence-page-back')).to_have_count(2)
                    page.evaluate("""() => {
                        const art = document.querySelector('.evidence-art');
                        const record = () => {
                            if (art.classList.contains('is-stacked') && !window.paperStackStart) {
                                window.paperStackStart = getComputedStyle(art.querySelector('.evidence-page-far')).transform;
                            }
                        };
                        new MutationObserver(record).observe(art, {attributes:true,attributeFilter:['class']});
                    }""")
                    page.locator('#evidence .excerpt-paper').scroll_into_view_if_needed()
                    page.wait_for_function("() => document.querySelector('.evidence-art').classList.contains('is-unfolding')")
                    paper_positions = page.locator('.evidence-page-back, .excerpt-paper').evaluate_all("els => els.map(el => el.getBoundingClientRect().x)")
                    page.wait_for_function("() => document.querySelector('#evidence mark').dataset.highlight === 'revealed'")
                    page.wait_for_timeout(400)
                    progress = highlight.evaluate("el => parseFloat(getComputedStyle(el).backgroundSize)")
                    assert 0 < progress < 100, f"highlight did not sweep: {progress}"
                    page.screenshot(path=str(OUT / 'evidence-highlighting.png'))
                    page.wait_for_timeout(600)
                    spread_positions = page.locator('.evidence-page-back, .excerpt-paper').evaluate_all("els => els.map(el => el.getBoundingClientRect().x)")
                    assert spread_positions[0] < paper_positions[0] - 25
                    assert spread_positions[1] < paper_positions[1] - 10
                    assert spread_positions[2] > paper_positions[2] + 8
                    page.screenshot(path=str(OUT / 'evidence-three-page-unfold.png'))
                    page.wait_for_function("() => getComputedStyle(document.querySelector('#evidence mark')).backgroundSize === '100% 100%'")
                    page.screenshot(path=str(OUT / 'evidence-highlighted.png'))
                    assert '188, 236, 255' in highlight.evaluate('el => getComputedStyle(el).backgroundImage')
                    page.wait_for_function("() => document.querySelector('.evidence-art').classList.contains('is-stacked')")
                    page.wait_for_timeout(400)
                    assert page.locator('.evidence-page-far').evaluate('el => getComputedStyle(el).transform') != page.evaluate('() => window.paperStackStart')
                    expect(page.locator('.paper-tree')).to_have_attribute('aria-label', '二叉搜索树示意：查找路径从根节点 8 经过 4，到达叶节点 6。')
                    expect(page.locator('.paper-verified')).to_have_text('示例引用已核对')
                    expect(page.locator('.evidence-orbit, .paper-lines')).to_have_count(0)
                    assert page.locator('.evidence-tether path').get_attribute('d')
                    page.wait_for_function("() => !document.querySelector('.evidence-art').classList.contains('is-unfolding')")
                    page.screenshot(path=str(OUT / 'evidence-stacked-complete.png'))
                    page.evaluate("() => scrollTo({top:0,behavior:'instant'})")
                    page.wait_for_function("() => !document.querySelector('.evidence-art').classList.contains('is-stacked')")
                    page.locator('.evidence-art').scroll_into_view_if_needed()
                    page.wait_for_function("() => document.querySelector('.evidence-art').classList.contains('is-unfolding')")
                    checks.append('all-three-pages-slide-apart-settle-and-replay-on-reentry')
                    checks.append('scroll-revealed-paper-stack-tree-and-citation-anchor')
                    checks.append('citation-highlight-scroll-trigger-and-bright-ice-blue-sweep')

                    page.locator("[data-preview-detail]").scroll_into_view_if_needed()
                    page.wait_for_function(
                        "() => ['complete', 'static'].includes(document.querySelector('#practicePreview .preview-screen').dataset.playback)"
                    )
                    expect(page.locator("[data-preview-feedback]")).to_contain_text("回答正确")
                    expect(page.locator("[data-preview-status]").first).to_have_text("已掌握")
                    assert not stream_questions, "playing practice must not call the model"
                    checks.append("practice-playback-and-state")

                    route_cards = page.locator(".learning-route .route-card")
                    expect(route_cards).to_have_count(6)
                    assert route_cards.evaluate_all("els => els.every(el => el.tagName === 'A' && el.querySelector('p') && !el.querySelector('a'))")
                    assert route_cards.evaluate_all("els => els.map(el => el.getAttribute('href'))") == [
                        "#space/knowledge", "#space/ask", "#space/materials",
                        "#space/practice", "#space/review", "#space/materials/plan",
                    ]
                    route_cards.first.locator("p").click()
                    page.wait_for_function("() => location.hash === '#space/knowledge'")
                    expect(page.locator("#spacePage")).to_be_visible()
                    page.goto(base + "/#home")
                    checks.append("whole-route-card-links-and-updated-titles")

                    page.goto(base + "/#learning-path")
                    page.wait_for_function(
                        "() => { const top = document.querySelector('#learning-path').getBoundingClientRect().top; return top >= 75 && top <= 135; }"
                    )
                    page.reload()
                    expect(page.locator("#learning-path")).to_be_visible()
                    assert page.evaluate("() => location.hash") == "#learning-path"
                    page.locator(".home-header .brand").click()
                    page.wait_for_function("() => location.hash === '#home'")
                    page.go_back()
                    page.wait_for_function("() => location.hash === '#learning-path'")
                    page.go_forward()
                    page.wait_for_function("() => location.hash === '#home'")
                    checks.append("hash-direct-refresh-back-forward")

                    for width in (1440, 768, 390, 360):
                        check_width(page, width)
                    checks.append("responsive-1440-768-390-360-and-screenshots")

                    page.set_viewport_size({"width": 1440, "height": 1000})
                    for route in ROUTES:
                        page.goto(base + "/" + route)
                        expect(page.locator("#spacePage")).to_be_visible()
                        expect(page.locator("#homePage")).to_be_hidden()
                    checks.append("all-learning-route-destinations")

                    for area in ("materials", "algorithms", "exams"):
                        page.goto(base + f"/#space/review/{area}")
                        expect(page.locator(".wrong-area-tabs")).to_be_visible()
                        expect(page.locator(".practice-review-title")).to_be_visible()
                        expect(page.locator(".practice-review .study-quiz-card")).to_have_count(0)
                        expect(page.locator("[data-wrong-refresh]")).to_have_count(0)
                    checks.append("review-summary-banners-removed")

                    page.goto(base + "/#home")
                    page.locator(".home-feature-link").click()
                    expect(page.locator("#chatInput")).to_be_visible()
                    page.locator("#chatInput").fill("平衡二叉搜索树为什么是对数复杂度？")
                    page.get_by_role("button", name="发送问题", exact=True).click()
                    expect(page.locator(".ai-message").last).to_contain_text("受控回答")
                    assert stream_questions == ["平衡二叉搜索树为什么是对数复杂度？"]
                    checks.append("configured-path-with-controlled-stream")

                    context.unroute("**/api/agent/stream")
                    page.locator("#chatInput").fill("缺少配置时如何反馈？")
                    page.get_by_role("button", name="发送问题", exact=True).click()
                    page.wait_for_function(
                        "() => { const el = [...document.querySelectorAll('.ai-message')].at(-1); return el && !el.classList.contains('loading-message') && el.innerText.length > 0; }"
                    )
                    missing_feedback = page.locator(".ai-message").last.inner_text()
                    assert any(text in missing_feedback for text in ("未配置", "不可用", "本地", "失败")), missing_feedback
                    assert not any(text in missing_feedback for text in ("受控回答",)), "missing configuration must not reuse a controlled answer"
                    checks.append("missing-configuration-feedback")

                    page.goto(base + "/#home")
                    page.locator("#demoContent").scroll_into_view_if_needed()
                    page.wait_for_function("() => document.querySelector('#demoContent').dataset.demoStage === 'answering'")
                    page.wait_for_function("() => !document.querySelector('#demoContent').dataset.demoStage")
                    expect(page.locator(".demo-response")).to_be_visible()
                    expect(page.locator(".home-header")).to_be_visible()
                    page.locator(".home-header .brand").focus()
                    assert page.evaluate("() => document.activeElement === document.querySelector('.home-header .brand')")
                    for theme in ("light", "dark"):
                        page.evaluate("theme => localStorage.setItem('xueya-theme', theme)", arg=theme)
                        page.reload()
                        assert page.evaluate("() => document.documentElement.dataset.theme") == theme
                        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                    checks.append("workspace-return-keyboard-focus-and-themes")
                finally:
                    context.close()

                reduced = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce",
                                              service_workers="block")
                try:
                    reduced_page = reduced.new_page()
                    reduced_page.goto(base + "/#home")
                    expect(reduced_page.locator(".demo-response")).to_be_visible()
                    expect(reduced_page.locator(".home-feature-link")).to_be_visible()
                    assert reduced_page.locator('#evidence mark').get_attribute('data-highlight') is None
                    expect(reduced_page.locator('.evidence-page-far')).to_have_css('opacity', '1')
                    expect(reduced_page.locator('.evidence-tether path')).to_have_css('animation-name', 'none')
                    assert reduced_page.locator('.home-ask-pill').evaluate("el => getComputedStyle(el).animationName") == 'none'
                    reduced_page.locator("[data-preview-detail]").scroll_into_view_if_needed()
                    reduced_page.wait_for_function(
                        "() => document.querySelector('#practicePreview .preview-screen').dataset.playback === 'static'"
                    )
                    expect(reduced_page.locator("[data-preview-feedback]")).to_contain_text("回答正确")
                    assert reduced_page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                    checks.append("reduced-motion-readable-and-usable")
                finally:
                    reduced.close()
                    browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            sock.close()

    assert not external, f"external requests were attempted: {external}"
    assert not page_errors, f"page errors: {page_errors}"
    assert not console_errors, f"console errors: {console_errors}"
    report = {"checks": checks, "pageErrors": page_errors, "consoleErrors": console_errors,
              "externalRequests": external, "controlledQuestions": stream_questions,
              "screenshots": str(OUT)}
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
