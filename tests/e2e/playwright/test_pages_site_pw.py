"""部署前的 smoke test：對建好的 GitHub Pages 靜態網站（mock 後端）跑一輪。

    uv run python scripts/build_pages.py --out _site
    RUN_PLAYWRIGHT=1 PAGES_SITE_DIR=_site uv run pytest tests/e2e/playwright/test_pages_site_pw.py

網站放在 /book-spirit/ 子路徑下測，跟 github.io 專案頁的網址結構一樣。
"""

import functools
import http.server
import os
import re
import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.playwright.demo_page import DemoPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_PLAYWRIGHT") != "1" or not os.getenv("PAGES_SITE_DIR"),
        reason="set RUN_PLAYWRIGHT=1 PAGES_SITE_DIR=<built site> to smoke-test the Pages build",
    ),
]


@pytest.fixture(scope="module")
def site_url(tmp_path_factory):
    site = Path(os.environ["PAGES_SITE_DIR"]).resolve()
    root = tmp_path_factory.mktemp("pages")
    (root / "book-spirit").symlink_to(site, target_is_directory=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/book-spirit/"
    server.shutdown()


@pytest.fixture
def demo(page, site_url):
    page.goto(site_url)
    expect(page.get_by_test_id("mock-banner")).to_be_visible()
    return DemoPage(page)


def scenario(demo, name):
    demo.page.get_by_test_id("mock-scenario").select_option(name)


def test_search_returns_mock_sources(demo):
    demo.search("什麼是專長？")

    expect(demo.status).to_have_text(re.compile(r"^3 sources"))
    expect(demo.source_cards.first).to_contain_text("（mock）")


def test_backend_error_scenario(demo):
    scenario(demo, "crash")
    demo.search("什麼是專長？")

    expect(demo.status).to_have_text("執行失敗")
    expect(demo.answer).to_contain_text("qdrant down")


def test_proxy_502_scenario(demo):
    scenario(demo, "proxy502")
    demo.search("什麼是專長？")

    expect(demo.answer).to_have_text("HTTP 502：伺服器回傳非 JSON 內容")


def test_offline_scenario(demo):
    scenario(demo, "offline")
    demo.search("什麼是專長？")

    expect(demo.answer).to_contain_text("連不上伺服器")


def test_ollama_scenario_only_breaks_ask(demo):
    scenario(demo, "ollama")
    demo.ask("什麼是專長？")
    expect(demo.answer).to_contain_text("ollama serve")

    demo.search("什麼是專長？")
    expect(demo.status).to_have_text(re.compile(r"^3 sources"))


def test_scenario_is_kept_in_url(demo, site_url):
    scenario(demo, "empty")
    expect(demo.page).to_have_url(re.compile(r"scenario=empty"))

    demo.page.reload()
    expect(demo.page.get_by_test_id("mock-scenario")).to_have_value("empty")


def test_golden_picker_loads_dev_cases_and_scores(demo):
    expect(demo.golden_select.locator("option")).not_to_have_count(1)
    first_case = demo.golden_select.locator("option").nth(1).get_attribute("value")

    demo.score_golden(first_case)

    expect(demo.verdict).to_have_text(re.compile(r"^(PASS|FAIL) · "))


def test_report_panel_is_labelled_mock(demo):
    expect(demo.report_meta).to_contain_text("mock")


def test_reports_index_exists(page, site_url):
    page.goto(site_url + "reports/")
    expect(page.locator("h1")).to_have_text("Book Spirit 測試報告")
