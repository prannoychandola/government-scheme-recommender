"""Real browser smoke test for an isolated local Sarkari Saathi instance."""
from pathlib import Path
import os
import sys
import tempfile
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright, expect


def run(base_url):
    errors = []
    with sync_playwright() as playwright:
        binary = os.environ.get("CHROMIUM_EXECUTABLE")
        browser = playwright.chromium.launch(**({"executable_path": binary} if binary else {}))
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base_url)
        expect(page.locator("#hero-count")).to_have_text("100")
        expect(page.locator("#catalogue-grid article")).to_have_count(12)
        expect(page.locator("#result-count")).to_contain_text("of 100 schemes")
        page.get_by_role("button",name="Next page").click()
        expect(page.locator("#result-count")).to_contain_text("13–24")
        page.locator('[data-category="Agriculture"]').click()
        expect(page.locator("#result-count")).to_contain_text("of 15 schemes")
        page.locator("#sort").select_option("name")
        expect(page.locator("#catalogue-grid article")).to_have_count(12)
        page.get_by_role("button",name="Clear filters").click()
        expect(page.locator("#result-count")).to_contain_text("of 100 schemes")
        page.get_by_role("searchbox").fill("scholarship")
        page.get_by_role("button",name="Search",exact=True).click()
        expect(page.locator("#catalogue-grid article").first).to_be_visible()
        first = page.locator("#catalogue-grid article").first
        first.get_by_role("button",name="View details").click()
        expect(page.locator("dialog")).to_be_visible()
        expect(page.locator("#dialog-content")).to_contain_text("Eligibility criteria")
        page.get_by_role("button",name="Save to shortlist",exact=True).click()
        expect(page.locator("#dialog-save")).to_have_text("Remove from shortlist")
        page.get_by_role("button",name="Close dialog").click()
        boxes = page.locator("#catalogue-grid input[data-compare]")
        boxes.nth(0).check()
        boxes.nth(1).check()
        page.get_by_role("button",name="Compare →").click()
        expect(page.locator(".compare-table")).to_be_visible()
        page.keyboard.press("Escape")
        page.get_by_role("button",name="Clear",exact=True).click()
        page.get_by_role("link",name="My shortlist").click()
        expect(page.locator(".saved-row")).to_have_count(1)
        page.locator(".status-select").select_option("researching")
        expect(page.locator(".summary-card").nth(1)).to_contain_text("1")
        page.reload()
        expect(page.locator(".status-select")).to_have_value("researching")
        other = browser.new_page()
        other.goto(base_url+"#shortlist")
        expect(other.locator("#shortlist-list")).to_contain_text("Your shortlist is empty")
        other.close()
        page.get_by_role("button",name="Remove",exact=True).click()
        expect(page.locator("#shortlist-list")).to_contain_text("Your shortlist is empty")
        page.get_by_role("link",name="Find matches",exact=True).click()
        page.get_by_role("button",name="Start finding matches").click()
        page.get_by_role("button",name="Education and scholarships",exact=True).click()
        for step in range(2,10):
            expect(page.locator("#step-label")).to_have_text(f"Question {step} of 9")
            page.get_by_role("button",name="Skip this question").click()
        expect(page.locator("#match-summary")).to_contain_text("candidates found")
        expect(page.locator("#match-grid article").first).to_be_visible()
        page.get_by_role("button",name="How matches are ranked").click()
        expect(page.locator("#match-reply")).to_contain_text("Candidates are ranked")
        page.get_by_role("button",name="Start over",exact=True).click()
        expect(page.locator("#step-label")).to_have_text("Question 1 of 9")
        mobile = browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        mobile.on("pageerror",lambda error:errors.append(str(error)))
        mobile.goto(base_url)
        expect(mobile.locator("#catalogue-grid article").first).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile page horizontally overflows"
        mobile.locator("#catalogue-grid article").first.get_by_role("button",name="View details").click()
        expect(mobile.locator("dialog")).to_be_visible()
        mobile.get_by_role("button",name="Close dialog").click()
        if os.environ.get("SCREENSHOT_DIR"):
            dest=Path(os.environ["SCREENSHOT_DIR"]); dest.mkdir(parents=True,exist_ok=True)
            page.goto(base_url)
            expect(page.locator("#catalogue-grid article")).to_have_count(12)
            page.screenshot(path=dest/"dashboard.png")
            mobile.evaluate("window.scrollTo(0,0)")
            mobile.screenshot(path=dest/"mobile.png")
        browser.close()
        assert not errors, errors
        print("Browser smoke test passed: catalogue, details, compare, saves, isolation, tracking, matching, mobile.")


if __name__ == "__main__" and "--static" in sys.argv:
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from build_pages import build

    with tempfile.TemporaryDirectory() as temp:
        build(temp)
        handler = partial(SimpleHTTPRequestHandler, directory=temp)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
elif __name__ == "__main__":
    from app import create_app
    from werkzeug.serving import make_server
    with tempfile.TemporaryDirectory() as temp:
        app = create_app(config={"DATABASE_PATH":str(Path(temp)/"smoke.sqlite3"),"SECRET_KEY":"browser-test-only","SESSION_COOKIE_SECURE":False})
        server = make_server("127.0.0.1",0,app)
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            run(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            thread.join()
