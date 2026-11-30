"""跟 tests/e2e/test_demo_flows.py 同一組情境，用 Playwright 寫。

對照重點：
- expect(...) 會自動重試到條件成立或逾時，斷言本身就是等待。
- page.route() 能在瀏覽器層攔截請求，造出後端做不到的回應（502 HTML、斷線）。
"""

import os
import re
import threading

import pytest
from fastapi import HTTPException
from playwright.sync_api import expect

from tests.e2e.conftest import SOURCE_DOC
from tests.e2e.playwright.demo_page import DemoPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_PLAYWRIGHT") != "1",
        reason="set RUN_PLAYWRIGHT=1 to run Playwright tests",
    ),
]


@pytest.fixture
def demo(page, fake_backend):
    return DemoPage(page).open()


def test_search_flow_shows_grounded_source(demo):
    demo.search("什麼是專長？")

    expect(demo.answer).to_contain_text("deterministic regression oracle")
    expect(demo.source_cards).to_have_count(1)
    expect(demo.source_cards.first).to_contain_text("第一章　積累財富")
    expect(demo.source_cards.first).to_contain_text("score 0.910")
    expect(demo.source_cards.first).to_contain_text(SOURCE_DOC["text"])


def test_ask_mode_shows_llm_answer_and_sources(demo, fake_backend):
    demo.ask("什麼是專長？")

    expect(demo.status).not_to_have_class(re.compile(r"\berror\b"))
    expect(demo.status).to_have_text(re.compile(r"^1 sources"))
    expect(demo.answer).to_contain_text("專長是無法被教授")
    expect(demo.source_cards).to_have_count(1)
    assert fake_backend.ask.call_args.kwargs["temperature"] == 0


def test_empty_retrieval_shows_empty_state(demo, fake_backend):
    fake_backend.retrieve.return_value = []

    demo.search("書裡沒有的東西")

    expect(demo.status).to_have_text(re.compile(r"^0 sources"))
    expect(demo.source_cards).to_have_count(0)
    expect(demo.sources).to_contain_text("沒有找到相關證據")


def test_backend_crash_shows_readable_error(demo, fake_backend):
    fake_backend.retrieve.side_effect = RuntimeError("qdrant down")

    demo.search("什麼是專長？")

    expect(demo.status).to_have_class(re.compile(r"\berror\b"))
    expect(demo.status).to_have_text("執行失敗")
    expect(demo.answer).to_contain_text("搜尋失敗: qdrant down")
    expect(demo.source_cards).to_have_count(0)


def test_ollama_down_in_ask_mode_tells_user_what_to_do(demo, fake_backend):
    fake_backend.check_ollama_health.return_value = False

    demo.ask("什麼是專長？")

    expect(demo.answer).to_contain_text("ollama serve")
    fake_backend.ask.assert_not_called()


def test_validation_error_is_human_readable_not_object_object(demo, fake_backend):
    demo.fill("什麼是專長？").force_top_k("0").submit()

    expect(demo.status).to_have_class(re.compile(r"\berror\b"))
    expect(demo.answer).to_contain_text("top_k")
    expect(demo.answer).not_to_contain_text("[object Object]")
    fake_backend.retrieve.assert_not_called()


def test_blank_question_is_blocked_in_browser(demo, fake_backend, page):
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/search" in r.url else None)

    demo.fill("    ").submit()

    expect(demo.answer).to_contain_text("請輸入問題")
    assert requests == []  # Playwright 可以直接看瀏覽器有沒有發出請求
    fake_backend.retrieve.assert_not_called()


def test_source_text_is_rendered_as_text_not_html(demo, fake_backend, page):
    payload = "<img src=x onerror=\"document.title='pwned'\"><b>粗體</b>"
    fake_backend.retrieve.return_value = [
        {"text": payload, "score": 0.5, "chapter": "<script>x</script>", "page": 1}
    ]

    demo.search("什麼是專長？")

    expect(demo.sources).to_contain_text(payload)
    expect(demo.sources.locator("img, b, script")).to_have_count(0)
    expect(page).not_to_have_title("pwned")


def test_submit_is_disabled_while_request_is_in_flight(demo, fake_backend):
    release = threading.Event()

    def slow_retrieve(*args, **kwargs):
        release.wait(timeout=5)
        return [dict(SOURCE_DOC)]

    fake_backend.retrieve.side_effect = slow_retrieve
    try:
        demo.fill("什麼是專長？").click_submit()
        expect(demo.status).to_have_text("執行中")
        expect(demo.submit_button).to_be_disabled()
        demo.force_resubmit()
    finally:
        release.set()
    demo.wait_until_done()

    expect(demo.submit_button).to_be_enabled()
    assert fake_backend.retrieve.call_count == 1


def test_route_error_with_list_detail_is_joined(demo, fake_backend):
    fake_backend.retrieve.side_effect = HTTPException(
        status_code=422,
        detail=[{"loc": ["body", "book_id"], "msg": "unknown book", "type": "value_error"}],
    )

    demo.search("什麼是專長？")

    expect(demo.answer).to_contain_text("book_id: unknown book")


# --- 只有 Playwright 做得到（Selenium 4 要另外接 CDP / BiDi）-------------------


def test_proxy_html_error_page_is_reported_not_crashing(demo, page, fake_backend):
    """反向代理回 502 HTML（不是 JSON）時，前端要說清楚，而不是丟出 JSON parse error。"""
    page.route(
        "**/search",
        lambda route: route.fulfill(
            status=502, content_type="text/html", body="<html><h1>502 Bad Gateway</h1></html>"
        ),
    )

    demo.search("什麼是專長？")

    expect(demo.status).to_have_text("執行失敗")
    expect(demo.answer).to_have_text("HTTP 502：伺服器回傳非 JSON 內容")
    fake_backend.retrieve.assert_not_called()


def test_network_failure_is_reported(demo, page):
    page.route("**/search", lambda route: route.abort("connectionrefused"))

    demo.search("什麼是專長？")

    expect(demo.status).to_have_text("執行失敗")
    expect(demo.answer).to_contain_text("連不上伺服器")


def test_request_payload_matches_form(demo, page):
    """檢查前端送出的 JSON 契約，而不只是畫面。"""
    with page.expect_request("**/search") as captured:
        demo.fill("什麼是專長？", strategy="hybrid_rerank")
        demo.top_k.select_option("3")
        demo.submit()

    body = captured.value.post_data_json
    assert body == {
        "question": "什麼是專長？",
        "backend": "native",
        "book_id": "naval-almanac",
        "top_k": 3,
        "retrieval_strategy": "hybrid_rerank",
    }
