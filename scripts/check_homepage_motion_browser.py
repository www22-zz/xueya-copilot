"""Browser acceptance for the public homepage motion system; no external calls."""
from __future__ import annotations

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
from .check_homepage_browser import NoModel

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test-results" / "homepage-motion"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []
    page_errors: list[str] = []
    console_errors: list[str] = []
    external: list[str] = []

    with tempfile.TemporaryDirectory(prefix="xueya-home-motion-") as directory:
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

                    context.route("**/*", local_only)
                    context.add_init_script("history.scrollRestoration='manual'")
                    page = context.new_page()
                    page.set_default_timeout(20000)
                    page.on("pageerror", lambda error: page_errors.append(str(error)))
                    page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
                    page.goto(base + "/#home")
                    expect(page.locator(".home-nav-indicator")).to_be_attached()
                    expect(page.locator(".route-node")).to_have_count(6)
                    expect(page.locator(".learning-route-wrap")).not_to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    expect(page.locator(".route-footprints ellipse").first).to_have_css("opacity", "0")
                    expect(page.locator("#possibilitiesTitle")).to_have_css("opacity", "0")
                    expect(page.locator(".excerpt-paper")).to_have_css("opacity", "0")
                    expect(page.locator(".citation-float")).to_have_css("opacity", "0")
                    global_layout_js = "() => ({height:document.documentElement.scrollHeight,sections:['homePage','possibilities','evidence','rhythm','learning-path'].map(id=>{const el=document.getElementById(id),r=el.getBoundingClientRect();return [id,r.top+scrollY,r.height]})})"
                    global_layout_baseline = page.evaluate(global_layout_js)
                    initial_document_hero_y = page.evaluate("() => {const r=document.querySelector('.hero').getBoundingClientRect();return r.top+scrollY}")
                    page.mouse.move(300, 300)
                    assert not page.locator("body").evaluate("el => el.classList.contains('custom-cursor')")
                    assert page.locator("body").evaluate("el => getComputedStyle(el).cursor !== 'none'")
                    checks.append("native-homepage-cursor-and-route-nodes")

                    possibilities = page.get_by_role("link", name="功能演示", exact=True)
                    possibilities.click()
                    page.wait_for_function("() => location.hash === '#possibilities'")
                    page.wait_for_function("() => Math.abs(document.querySelector('#possibilities').getBoundingClientRect().top - 80) <= 5")
                    expect(possibilities).to_have_attribute("aria-current", "location")
                    expect(page.locator(".home-header")).to_have_css("height", "64px")
                    expect(page.locator(".home-header")).to_have_css("background-color", "rgba(16, 17, 27, 0.62)")
                    assert "blur(20px)" in page.locator(".home-header").evaluate("el => getComputedStyle(el).backdropFilter")
                    indicator = page.locator(".home-nav-indicator")
                    first_transform = indicator.evaluate("el => getComputedStyle(el).transform")
                    page.get_by_role("link", name="原文引用", exact=True).hover()
                    page.wait_for_timeout(350)
                    assert indicator.evaluate("el => getComputedStyle(el).transform") == first_transform
                    expect(possibilities).to_have_attribute("aria-current", "location")
                    hover_indicator = page.locator(".home-nav-hover-indicator")
                    expect(hover_indicator).to_have_css("opacity", "1")
                    first_hover_transform = hover_indicator.evaluate("el => getComputedStyle(el).transform")
                    page.get_by_role("link", name="练习巩固", exact=True).hover()
                    page.wait_for_timeout(280)
                    assert hover_indicator.evaluate("el => getComputedStyle(el).transform") != first_hover_transform
                    assert indicator.evaluate("el => getComputedStyle(el).transform") == first_transform
                    page.screenshot(path=str(OUT / "nav-shared-soft-hover.png"), full_page=False, animations="disabled")
                    page.locator(".home-header .brand").hover()
                    expect(hover_indicator).to_have_css("opacity", "0")
                    checks.append("click-scroll-fixed-header-independent-hover-and-active-indicators")

                    page.evaluate("() => scrollTo({top:scrollY+document.querySelector('#evidence').getBoundingClientRect().top-80,behavior:'instant'})")
                    evidence_nav = page.get_by_role("link", name="原文引用", exact=True)
                    expect(evidence_nav).to_have_attribute("aria-current", "location")
                    expect(possibilities).not_to_have_attribute("aria-current", "location")
                    page.wait_for_timeout(350)
                    assert indicator.evaluate("el => getComputedStyle(el).transform") != first_transform
                    checks.append("scrollspy-tracks-user-scroll")

                    page.get_by_role("link", name="学习路线", exact=True).click()
                    route = page.locator(".learning-route-wrap")
                    expect(route).to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    assert page.evaluate("() => document.querySelector('#learningPathTitle').getBoundingClientRect().top >= document.querySelector('.home-header').getBoundingClientRect().bottom")
                    page.wait_for_timeout(1750)
                    expect(page.locator(".route-road-center")).to_have_css("stroke-dashoffset", "0px")
                    expect(page.locator(".route-flag")).to_have_css("opacity", "1")
                    expect(page.locator(".route-card").first).to_have_css("opacity", "1")
                    expect(page.locator(".route-flow")).to_have_count(1)
                    expect(page.locator(".route-flow")).to_have_class(re.compile(r"(?:^|\s)is-flowing(?:\s|$)"), timeout=7000)
                    checks.append("one-shot-path-entry-and-independent-decorative-flow")

                    second = page.locator(".route-card").nth(1)
                    second.hover()
                    expect(page.locator(".route-stop").nth(1)).to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    expect(page.locator(".route-flow")).not_to_have_class(re.compile(r"(?:^|\s)is-flowing(?:\s|$)"))
                    page.wait_for_timeout(300)
                    expect(second).to_have_css("background-color", "rgb(41, 43, 68)")
                    expect(second.locator("h3")).to_have_css("color", "rgb(203, 176, 249)")
                    expect(page.locator(".route-node").nth(1)).to_have_css("background-color", "rgb(248, 248, 255)")
                    expect(page.locator(".route-node").first).to_have_css("opacity", "0.42")
                    assert page.locator(".route-stop").nth(1).evaluate("""el => {
                      const progress=parseFloat(el.style.getPropertyValue('--step-delay'))/1800;
                      const rendered=parseFloat(getComputedStyle(document.querySelector('.route-progress')).strokeDashoffset);
                      return Math.abs(rendered-(1-progress))<.02;
                    }""")
                    checks.append("card-hover-drives-shared-route-state")

                    fourth = page.locator(".route-card").nth(3)
                    fourth.hover()
                    expect(page.locator(".route-stop").nth(3)).to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    expect(page.locator(".route-stop").nth(1)).not_to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    page.locator(".route-node").nth(2).hover()
                    expect(page.locator(".route-stop").nth(2)).to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    expect(page.locator(".route-stop").nth(3)).not_to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    page.mouse.move(12, 12)
                    expect(route).not_to_have_class(re.compile(r"(?:^|\s)has-active(?:\s|$)"))
                    page.locator(".route-card").nth(4).focus()
                    expect(page.locator(".route-stop").nth(4)).to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    page.keyboard.press("Tab")
                    expect(page.locator(".route-node").nth(4)).to_be_focused()
                    expect(page.locator(".route-stop").nth(4)).to_have_class(re.compile(r"(?:^|\s)is-active(?:\s|$)"))
                    page.evaluate("() => document.activeElement.blur()")
                    checks.append("fast-card-switch-node-hover-keyboard-focus-and-clean-exit")
                    page.screenshot(path=str(OUT / "route-default.png"), full_page=False, animations="disabled")

                    possibilities.click()
                    page.wait_for_function("() => Math.abs(document.querySelector('#possibilities').getBoundingClientRect().top - 80) <= 5")
                    expect(page.locator("#possibilitiesTitle")).to_have_css("opacity", "1")
                    section = page.locator("#possibilities")
                    section_rect = section.bounding_box()
                    assert section_rect
                    section_layer = section.locator(".home-section-spotlight")
                    page.mouse.move(section_rect["x"] + section_rect["width"] * .06, section_rect["y"] + section_rect["height"] * .46, steps=5)
                    expect(section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                    expect(section_layer).to_have_css("opacity", "1")
                    first_section_position = section.evaluate("el => [el.style.getPropertyValue('--section-mouse-x'),el.style.getPropertyValue('--section-mouse-y')]")
                    expect(page.locator("#demoPanel")).not_to_have_class(re.compile(r"(?:^|\s)is-pointer-inside(?:\s|$)"))
                    page.mouse.move(section_rect["x"] + section_rect["width"] * .28, section_rect["y"] + section_rect["height"] * .58, steps=5)
                    page.wait_for_timeout(350)
                    second_section_position = section.evaluate("el => [el.style.getPropertyValue('--section-mouse-x'),el.style.getPropertyValue('--section-mouse-y')]")
                    assert first_section_position != second_section_position
                    page.screenshot(path=str(OUT / "section-light-text-area.png"), full_page=False, animations="disabled")
                    panel = page.locator("#demoPanel")
                    panel.hover(position={"x": 130, "y": 100})
                    layer = panel.locator(".home-spotlight-layer")
                    rect = panel.bounding_box()
                    assert rect
                    positions = set()
                    points = [("top-left", .06, .08), ("top-right", .94, .08),
                              ("bottom-right", .94, .90), ("bottom-left", .06, .90),
                              ("center", .5, .5)]
                    for name, x, y in points:
                        page.mouse.move(rect["x"] + rect["width"] * x, rect["y"] + rect["height"] * y, steps=5)
                        page.wait_for_timeout(350)
                        expect(panel).to_have_class(re.compile(r"(?:^|\s)is-pointer-inside(?:\s|$)"))
                        expect(layer).to_have_css("opacity", "1")
                        expect(layer).to_have_css("z-index", "2")
                        expect(section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                        position = panel.evaluate("el => [el.style.getPropertyValue('--card-mouse-x'),el.style.getPropertyValue('--card-mouse-y')]")
                        positions.add(tuple(position))
                        panel.screenshot(path=str(OUT / f"spotlight-{name}.png"), animations="disabled")
                    assert len(positions) == len(points)
                    page.mouse.move(section_rect["x"] + section_rect["width"] * .08, section_rect["y"] + section_rect["height"] * .45, steps=5)
                    page.wait_for_timeout(400)
                    expect(layer).to_have_css("opacity", "0")
                    expect(section_layer).to_have_css("opacity", "1")
                    expect(section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                    page.screenshot(path=str(OUT / "dual-layer-card-to-section.png"), full_page=False, animations="disabled")
                    page.mouse.move(10, 10)
                    expect(layer).to_have_css("opacity", "0")
                    expect(section_layer).to_have_css("opacity", "0")
                    expect(page.locator(".home-section-spotlight")).to_have_count(3)
                    expect(page.locator(".home-spotlight-layer")).to_have_count(3)
                    expect(page.locator(".evidence-art.home-spotlight")).to_have_count(0)
                    checks.append("dual-layer-section-and-card-spotlights-follow-and-fade")
                    page.locator("#possibilities").screenshot(path=str(OUT / "possibilities-static.png"), animations="disabled")

                    evidence_nav.click()
                    page.wait_for_function("() => Math.abs(document.querySelector('#evidence').getBoundingClientRect().top - 80) <= 5")
                    evidence_section = page.locator("#evidence")
                    evidence_rect = evidence_section.bounding_box()
                    assert evidence_rect
                    page.mouse.move(evidence_rect["x"] + evidence_rect["width"] * .18, evidence_rect["y"] + evidence_rect["height"] * .48, steps=5)
                    expect(evidence_section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                    first_evidence_position = evidence_section.evaluate("el => [el.style.getPropertyValue('--section-mouse-x'),el.style.getPropertyValue('--section-mouse-y')]")
                    assert page.locator(".excerpt-paper").evaluate("el => getComputedStyle(el).transitionDelay.split(',')[0].trim()") == "0s"
                    assert "0.26s" in page.locator(".citation-float").evaluate("el => getComputedStyle(el).transitionDelay")
                    assert "0.12s" in page.locator("#evidenceTitle").evaluate("el => getComputedStyle(el).transitionDelay")
                    page.wait_for_timeout(900)
                    expect(page.locator(".excerpt-paper")).to_have_css("opacity", "1")
                    expect(page.locator(".citation-float")).to_have_css("opacity", "1")
                    expect(page.locator("#evidenceTitle")).to_have_css("opacity", "1")
                    page.screenshot(path=str(OUT / "evidence-light-document.png"), full_page=False, animations="disabled")
                    page.mouse.move(evidence_rect["x"] + evidence_rect["width"] * .84, evidence_rect["y"] + evidence_rect["height"] * .44, steps=5)
                    page.wait_for_timeout(350)
                    second_evidence_position = evidence_section.evaluate("el => [el.style.getPropertyValue('--section-mouse-x'),el.style.getPropertyValue('--section-mouse-y')]")
                    assert first_evidence_position != second_evidence_position
                    expect(evidence_section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                    page.screenshot(path=str(OUT / "evidence-light-copy.png"), full_page=False, animations="disabled")
                    checks.append("evidence-section-light-crosses-document-and-copy-without-card-clipping")
                    paper = page.locator(".excerpt-paper")
                    first_paper = paper.evaluate("el => getComputedStyle(el).transform")
                    page.mouse.wheel(0, 90)
                    page.wait_for_timeout(350)
                    second_paper = paper.evaluate("el => getComputedStyle(el).transform")
                    assert first_paper != second_paper
                    checks.append("isolated-evidence-paper-parallax")
                    page.evaluate("() => {const r=document.querySelector('.excerpt-paper').getBoundingClientRect();scrollTo({top:scrollY+r.top-18,behavior:'instant'})}")
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(OUT / "nav-glass-over-paper.png"), full_page=False, animations="disabled")

                    page.get_by_role("link", name="练习巩固", exact=True).click()
                    page.wait_for_function("() => Math.abs(document.querySelector('#rhythm').getBoundingClientRect().top - 80) <= 5")
                    page.wait_for_timeout(600)
                    rhythm_section = page.locator("#rhythm")
                    rhythm_rect = rhythm_section.bounding_box()
                    assert rhythm_rect
                    page.mouse.move(rhythm_rect["x"] + rhythm_rect["width"] * .12, rhythm_rect["y"] + rhythm_rect["height"] * .45, steps=5)
                    expect(rhythm_section).to_have_class(re.compile(r"(?:^|\s)is-section-pointer(?:\s|$)"))
                    rhythm_position = rhythm_section.evaluate("el => [el.style.getPropertyValue('--section-mouse-x'),el.style.getPropertyValue('--section-mouse-y')]")
                    assert rhythm_position
                    page.screenshot(path=str(OUT / "practice-light-text-area.png"), full_page=False, animations="disabled")
                    page.locator(".preview-screen").hover(position={"x": 240, "y": 180})
                    expect(page.locator(".preview-screen")).to_have_class(re.compile(r"(?:^|\s)is-pointer-inside(?:\s|$)"))
                    expect(page.locator(".preview-screen .home-spotlight-layer")).to_have_css("opacity", "1")
                    page.screenshot(path=str(OUT / "practice-dual-light.png"), full_page=False, animations="disabled")
                    checks.append("practice-section-and-card-lights-both-render")

                    relative_practice = "() => {const r=document.querySelector('#rhythm .home-feature-grid').getBoundingClientRect();const copy=document.querySelector('#rhythm .home-feature-copy').getBoundingClientRect();const stage=document.querySelector('#rhythm .home-feature-stage').getBoundingClientRect();return {containerTop:r.top+scrollY,containerHeight:r.height,delta:copy.top-stage.top,copyHeight:copy.height,stageHeight:stage.height,height:document.documentElement.scrollHeight}}"
                    first_layout = page.evaluate(relative_practice)
                    page.evaluate("() => scrollBy({top:180,behavior:'instant'})")
                    page.wait_for_timeout(120)
                    second_layout = page.evaluate(relative_practice)
                    page.evaluate("() => scrollBy({top:-90,behavior:'instant'})")
                    page.wait_for_timeout(120)
                    third_layout = page.evaluate(relative_practice)
                    assert first_layout["delta"] == second_layout["delta"] == third_layout["delta"]
                    assert first_layout["containerHeight"] == second_layout["containerHeight"] == third_layout["containerHeight"]
                    assert first_layout["height"] == second_layout["height"] == third_layout["height"]
                    checks.append("practice-columns-and-scroll-height-stay-stable-through-scroll")

                    page.goto(base + "/#home")
                    page.reload()
                    page.evaluate("() => scrollTo(0,0)")
                    route = page.locator(".learning-route-wrap")
                    expect(route).not_to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    page.evaluate("() => {const r=document.querySelector('.learning-route-wrap').getBoundingClientRect();scrollTo({top:scrollY+r.top-innerHeight*.9,behavior:'instant'})}")
                    page.wait_for_timeout(250)
                    expect(route).not_to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    route_layout_js = "() => ({height:document.documentElement.scrollHeight,body:document.body.scrollHeight,route:document.querySelector('.learning-route-wrap').getBoundingClientRect().height,rhythm:['.home-practice-grid','.rhythm-title','.home-practice-preview','.preview-screen','.preview-workbench','.practice-split','.practice-list-pane','.practice-detail'].map(selector=>{const el=document.querySelector('#rhythm '+selector);return el?[selector,el.getBoundingClientRect().height]:[selector,null]}),grid:['display','gridTemplateRows','alignContent','alignItems','rowGap'].reduce((out,key)=>{out[key]=getComputedStyle(document.querySelector('#rhythm .home-feature-grid'))[key];return out},{}),stage:['alignSelf','height','minHeight','display','gridTemplateRows'].reduce((out,key)=>{out[key]=getComputedStyle(document.querySelector('#rhythm .home-feature-stage'))[key];return out},{}),sections:['homePage','possibilities','evidence','rhythm','learning-path'].map(id=>{const el=document.getElementById(id);return [id,el.getBoundingClientRect().height,el.getBoundingClientRect().top+scrollY]})})"
                    route_layout_before = page.evaluate(route_layout_js)
                    route_height_before = [route_layout_before["height"], route_layout_before["route"]]
                    page.screenshot(path=str(OUT / "route-before-entry.png"), full_page=False, animations="disabled")
                    page.evaluate("() => {const r=document.querySelector('.learning-route-wrap').getBoundingClientRect();scrollTo({top:scrollY+r.top-innerHeight*.55,behavior:'instant'})}")
                    expect(route).to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    page.wait_for_timeout(650)
                    page.screenshot(path=str(OUT / "route-mid-entry.png"), full_page=False, animations="allow")
                    page.wait_for_timeout(1250)
                    expect(page.locator(".route-road-center")).to_have_css("stroke-dashoffset", "0px")
                    route_layout_after = page.evaluate(route_layout_js)
                    route_height_after = [route_layout_after["height"], route_layout_after["route"]]
                    assert route_height_before == route_height_after, (route_layout_before, route_layout_after)
                    page.screenshot(path=str(OUT / "route-after-entry.png"), full_page=False, animations="disabled")
                    checks.append("slow-scroll-waits-for-forty-five-percent-route-visibility")

                    page.reload()
                    page.evaluate("() => {const r=document.querySelector('.learning-route-wrap').getBoundingClientRect();scrollTo({top:scrollY+r.top-innerHeight*.55,behavior:'instant'})}")
                    expect(page.locator(".learning-route-wrap")).to_have_class(re.compile(r"(?:^|\s)has-entered(?:\s|$)"))
                    checks.append("fast-scroll-triggers-the-same-one-shot-route-entry")

                    page.evaluate("() => scrollTo({top:0,behavior:'instant'})")
                    expect(page.locator(".home-header")).not_to_have_class(re.compile(r"(?:^|\s)is-compact(?:\s|$)"))
                    expect(page.locator(".home-header")).to_have_css("height", "76px")
                    expect(page.locator(".home-header")).to_have_css("top", "0px")
                    final_document_hero_y = page.evaluate("() => {const r=document.querySelector('.hero').getBoundingClientRect();return r.top+scrollY}")
                    global_layout_final = page.evaluate(global_layout_js)
                    assert abs(initial_document_hero_y - final_document_hero_y) < 1
                    assert global_layout_baseline == global_layout_final, (global_layout_baseline, global_layout_final)
                    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                    checks.append("glass-header-shape-and-all-sections-keep-global-document-layout")
                finally:
                    context.close()

                reduced = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce", service_workers="block")
                try:
                    reduced.route("**/*", local_only)
                    page = reduced.new_page()
                    page.on("pageerror", lambda error: page_errors.append(str(error)))
                    page.goto(base + "/#home")
                    expect(page.locator(".route-node")).to_have_count(6)
                    expect(page.locator(".home-feature-copy h2").first).to_have_css("opacity", "1")
                    page.locator("#learning-path").scroll_into_view_if_needed()
                    expect(page.locator(".route-road-center")).to_have_css("animation-name", "none")
                    expect(page.locator(".route-road-center")).to_have_css("stroke-dashoffset", "0px")
                    expect(page.locator(".route-footprints ellipse").first).to_have_css("opacity", "1")
                    expect(page.locator(".route-card").first).to_have_css("opacity", "1")
                    expect(page.locator(".route-flow")).to_have_css("display", "none")
                    page.locator("#demoPanel").scroll_into_view_if_needed()
                    page.locator("#demoPanel").hover(position={"x": 100, "y": 80})
                    expect(page.locator("#demoPanel")).not_to_have_class(re.compile(r"(?:^|\s)is-pointer-inside(?:\s|$)"))
                    expect(page.locator("#demoPanel .home-spotlight-layer")).to_have_css("display", "none")
                    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                    checks.append("mobile-reduced-motion-static-readable-and-no-spotlight")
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
              "externalRequests": external, "screenshots": str(OUT)}
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
