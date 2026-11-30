"""Playwright 版 flaky 示範。跟 Selenium 版同一個情境：後端延遲 0～0.6 秒隨機。

RUN_PLAYWRIGHT=1 RUN_FLAKY_DEMO=1 RAG_SKIP_INIT=1 uv run pytest tests/e2e/playwright/test_flaky_demo_pw.py -q
"""

import os
import random
import time

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import SOURCE_DOC
from tests.e2e.playwright.demo_page import DemoPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_PLAYWRIGHT") != "1" or os.getenv("RUN_FLAKY_DEMO") != "1",
        reason="set RUN_PLAYWRIGHT=1 RUN_FLAKY_DEMO=1 to run the flaky-test demo",
    ),
]

ATTEMPTS = range(int(os.getenv("FLAKY_ATTEMPTS", "10")))


@pytest.fixture
def jittery_demo(page, fake_backend):
    def jittery_retrieve(*args, **kwargs):
        time.sleep(random.uniform(0.0, 0.6))
        return [dict(SOURCE_DOC)]

    fake_backend.retrieve.side_effect = jittery_retrieve
    return DemoPage(page).open()


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_flaky_fixed_timeout(jittery_demo, attempt):
    """壞寫法：Playwright 一樣擋不住你自己去 sleep，再用「立即」讀值的 API 斷言。"""
    jittery_demo.fill("什麼是專長？").click_submit()
    jittery_demo.page.wait_for_timeout(300)

    assert jittery_demo.source_cards.count() == 1  # count() 不會等，是當下的快照


@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_stable_web_first_assertion(jittery_demo, attempt):
    """好寫法：expect 會重試到條件成立（預設最多 5 秒）。"""
    jittery_demo.fill("什麼是專長？").click_submit()

    expect(jittery_demo.source_cards).to_have_count(1)
