"""金標評分的 Selenium 版（Playwright 版在 tests/e2e/playwright/test_golden_pw.py）。"""

import json
import os

import pytest

from tests.e2e.conftest import golden_doc
from tests.e2e.pages.book_spirit_page import BookSpiritPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_SELENIUM") != "1",
        reason="set RUN_SELENIUM=1 to run browser smoke tests",
    ),
]


@pytest.fixture
def page(driver, live_server, fake_backend, golden_files):
    return BookSpiritPage(driver, live_server).open()


def test_hit_shows_pass_and_highlights_evidence(page, fake_backend):
    fake_backend.retrieve.return_value = [
        golden_doc("无关段落", 1),
        golden_doc("专长指的是无法通过培训获得的知识", 2),
    ]

    page.score_golden("g-single")

    assert page.verdict_text() == "PASS · 證據在第 2 名"
    assert page.matched_flags() == [False, True]


def test_partial_multi_hop_support_fails(page, fake_backend):
    fake_backend.retrieve.return_value = [golden_doc("杠杆是判断力的倍增器")]

    page.score_golden("g-multi")

    assert page.verdict_text() == "FAIL · 證據在第 1 名 · 證據組 1/2"


def test_report_panel_shows_category_table(driver, live_server, fake_backend, golden_files):
    summary = {
        "total": 2,
        "passed": 1,
        "pass_rate": 0.5,
        "avg_group_recall": 0.5,
        "by_category": {"跨章節": {"total": 2, "passed": 1, "pass_rate": 0.5}},
    }
    (golden_files / "report.json").write_text(
        json.dumps({"summary": summary, "config": {"split": "dev", "mode": "vector", "top_k": 3}}),
        encoding="utf-8",
    )

    page = BookSpiritPage(driver, live_server).open()

    assert page.report_meta_text().startswith("1/2 pass（50%）· split=dev")
    assert len(page.report_rows()) == 1
    assert "跨章節" in page.report_rows()[0]
