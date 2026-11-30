"""網站的非 happy-path 情境：錯誤、空結果、輸入驗證、XSS、重複送出。

每個測試只改 fake_backend 的行為，就能在瀏覽器裡重現一種「真實世界會發生的狀況」，
而且結果是確定的（不需要 Ollama / Qdrant），所以可以放進 CI。
"""

import os
import threading

import pytest
from fastapi import HTTPException

from tests.e2e.conftest import SOURCE_DOC
from tests.e2e.pages.book_spirit_page import BookSpiritPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_SELENIUM") != "1",
        reason="set RUN_SELENIUM=1 to run browser smoke tests",
    ),
]


@pytest.fixture
def page(driver, live_server, fake_backend):
    return BookSpiritPage(driver, live_server).open()


def test_ask_mode_shows_llm_answer_and_sources(page, fake_backend):
    page.ask("什麼是專長？")

    assert not page.is_error()
    assert page.status_text().startswith("1 sources")
    assert "專長是無法被教授" in page.answer_text()
    assert len(page.source_texts()) == 1
    _, kwargs = fake_backend.ask.call_args
    assert kwargs["temperature"] == 0  # 網站的 ask 固定 temperature=0，回答才可重現


def test_empty_retrieval_shows_empty_state(page, fake_backend):
    fake_backend.retrieve.return_value = []

    page.search("書裡沒有的東西")

    assert page.status_text().startswith("0 sources")
    assert page.source_texts() == []
    assert "沒有找到相關證據" in page.sources_text()


def test_backend_crash_shows_readable_error(page, fake_backend):
    fake_backend.retrieve.side_effect = RuntimeError("qdrant down")

    page.search("什麼是專長？")

    assert page.is_error()
    assert page.status_text() == "執行失敗"
    assert "搜尋失敗: qdrant down" in page.answer_text()
    assert page.source_texts() == []


def test_ollama_down_in_ask_mode_tells_user_what_to_do(page, fake_backend):
    fake_backend.check_ollama_health.return_value = False

    page.ask("什麼是專長？")

    assert page.is_error()
    assert "ollama serve" in page.answer_text()
    fake_backend.ask.assert_not_called()


def test_validation_error_is_human_readable_not_object_object(page, fake_backend):
    """回歸測試：以前 422 的 detail 是陣列，畫面會顯示 [object Object]。"""
    page.fill("什麼是專長？").force_top_k("0").submit()

    assert page.is_error()
    assert "[object Object]" not in page.answer_text()
    assert "top_k" in page.answer_text()
    fake_backend.retrieve.assert_not_called()


def test_blank_question_is_blocked_in_browser(page, fake_backend):
    page.fill("    ").submit()

    assert page.is_error()
    assert "請輸入問題" in page.answer_text()
    fake_backend.retrieve.assert_not_called()


def test_source_text_is_rendered_as_text_not_html(page, fake_backend):
    """書本內容是外部資料；如果被當 HTML 插進頁面就是 XSS。"""
    payload = "<img src=x onerror=\"document.title='pwned'\"><b>粗體</b>"
    fake_backend.retrieve.return_value = [
        {"text": payload, "score": 0.5, "chapter": "<script>x</script>", "page": 1}
    ]

    page.search("什麼是專長？")

    assert page.count_in_sources("img, b, script") == 0
    assert payload in page.sources_text()
    assert "pwned" not in page.driver.title


def test_submit_is_disabled_while_request_is_in_flight(page, fake_backend):
    release = threading.Event()

    def slow_retrieve(*args, **kwargs):
        release.wait(timeout=5)
        return [dict(SOURCE_DOC)]  # 回空的話 fallback 梯子會再呼叫 retrieve，次數就不準

    fake_backend.retrieve.side_effect = slow_retrieve
    try:
        page.fill("什麼是專長？").click_submit().wait_until_running()
        assert not page.submit_enabled()
        page.force_resubmit()  # 繞過 disabled 按鈕再送一次表單（例如程式化送出）
    finally:
        release.set()
    page.wait_until_done()

    assert page.submit_enabled()
    assert fake_backend.retrieve.call_count == 1


def test_route_error_with_list_detail_is_joined(page, fake_backend):
    """後端自己丟出陣列型 detail 時（跟 422 同格式），也要能讀。"""
    fake_backend.retrieve.side_effect = HTTPException(
        status_code=422,
        detail=[{"loc": ["body", "book_id"], "msg": "unknown book", "type": "value_error"}],
    )

    page.search("什麼是專長？")

    assert page.is_error()
    assert "book_id: unknown book" in page.answer_text()
