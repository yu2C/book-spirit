import os

import pytest

from tests.e2e.pages.book_spirit_page import BookSpiritPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_SELENIUM") != "1",
        reason="set RUN_SELENIUM=1 to run browser smoke tests",
    ),
]


def test_search_flow_shows_grounded_source(driver, live_server, fake_backend):
    page = BookSpiritPage(driver, live_server).open().search("什麼是專長？")

    assert "deterministic regression oracle" in page.answer_text()
    source_texts = page.source_texts()
    assert len(source_texts) == 1
    assert "第一章　積累財富" in source_texts[0]
    assert "score 0.910" in source_texts[0]
    assert "專長無法被教授，但能透過實作與師徒傳承學習。" in source_texts[0]
