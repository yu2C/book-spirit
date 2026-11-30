"""Flaky test 示範：同一個情境，一個用固定 sleep（會時好時壞），一個用明確等待（穩定）。

預設跳過。要親眼看它 flaky：

    RUN_SELENIUM=1 RUN_FLAKY_DEMO=1 RAG_SKIP_INIT=1 uv run pytest tests/e2e/test_flaky_demo.py -q

sleep 版大約一半失敗、一半通過；wait 版全部通過。說明見 docs/TESTING.md。
"""

import os
import random
import time

import pytest

from tests.e2e.conftest import SOURCE_DOC
from tests.e2e.pages.book_spirit_page import BookSpiritPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_SELENIUM") != "1" or os.getenv("RUN_FLAKY_DEMO") != "1",
        reason="set RUN_SELENIUM=1 RUN_FLAKY_DEMO=1 to run the flaky-test demo",
    ),
]

ATTEMPTS = range(int(os.getenv("FLAKY_ATTEMPTS", "10")))


@pytest.fixture
def jittery_page(driver, live_server, fake_backend):
    """後端延遲在 0～0.6 秒間隨機跳動，模擬真實環境（CI 機器忙、網路慢、GC）。"""

    def jittery_retrieve(*args, **kwargs):
        time.sleep(random.uniform(0.0, 0.6))
        return [dict(SOURCE_DOC)]

    fake_backend.retrieve.side_effect = jittery_retrieve
    return BookSpiritPage(driver, live_server).open()


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_flaky_fixed_sleep(jittery_page, attempt):
    """壞寫法：猜「0.3 秒應該夠了」。後端慢於 0.3 秒時就失敗。"""
    jittery_page.fill("什麼是專長？").click_submit()
    time.sleep(0.3)

    assert len(jittery_page.source_texts()) == 1


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_stable_explicit_wait(jittery_page, attempt):
    """好寫法：等「畫面進入完成狀態」這個條件，而不是等一段時間。"""
    jittery_page.fill("什麼是專長？").submit()  # submit() 內部是 WebDriverWait

    assert len(jittery_page.source_texts()) == 1
