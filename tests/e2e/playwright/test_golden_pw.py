"""網站上的金標評分：選題 → 檢索 → 用 eval/golden.py 同一套規則判 PASS/FAIL。"""

import json
import os
import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import golden_doc
from tests.e2e.playwright.demo_page import DemoPage

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.getenv("RUN_PLAYWRIGHT") != "1",
        reason="set RUN_PLAYWRIGHT=1 to run Playwright tests",
    ),
]


@pytest.fixture
def demo(page, fake_backend, golden_files):
    return DemoPage(page).open()


def test_selecting_a_case_fills_the_form(demo):
    demo.golden_select.select_option("g-multi")

    expect(demo.question).to_have_value("杠杆和判断力有什么关系？")
    expect(demo.mode).to_have_value("golden")
    expect(demo.submit_button).to_have_text("評分")


def test_hit_shows_pass_and_highlights_evidence(demo, fake_backend):
    fake_backend.retrieve.return_value = [
        golden_doc("无关段落", 1),
        golden_doc("专长指的是无法通过培训获得的知识", 2),
    ]

    demo.score_golden("g-single")

    expect(demo.verdict).to_have_text("PASS · 證據在第 2 名")
    expect(demo.verdict).to_have_class(re.compile(r"\bpass\b"))
    expect(demo.source_cards.nth(1)).to_have_attribute("data-matched", "true")
    expect(demo.source_cards.nth(0)).not_to_have_attribute("data-matched", "true")
    assert fake_backend.retrieve.call_args.args[0] == "什么是专长？"


def test_miss_shows_fail(demo, fake_backend):
    fake_backend.retrieve.return_value = [golden_doc("无关段落")]

    demo.score_golden("g-single")

    expect(demo.verdict).to_have_text(re.compile(r"^FAIL · top-\d+ 沒有證據"))
    expect(demo.verdict).to_have_class(re.compile(r"\bfail\b"))


def test_partial_multi_hop_support_fails(demo, fake_backend):
    fake_backend.retrieve.return_value = [golden_doc("杠杆是判断力的倍增器")]

    demo.score_golden("g-multi")

    expect(demo.verdict).to_have_text("FAIL · 證據在第 1 名 · 證據組 1/2")


def test_refusal_case_passes_when_book_has_nothing(demo, fake_backend):
    fake_backend.retrieve.return_value = [golden_doc("无关段落")]

    demo.score_golden("g-refuse")

    expect(demo.verdict).to_have_text("PASS · 拒答題：top-k 沒有相關段落")


def test_golden_mode_without_a_case_is_blocked(demo, fake_backend):
    demo.fill("什麼是專長？", mode="golden").submit()

    expect(demo.answer).to_contain_text("先從上面選一題")
    fake_backend.retrieve.assert_not_called()


def test_switching_back_to_search_clears_verdict(demo, fake_backend):
    fake_backend.retrieve.return_value = [golden_doc("专长指的是无法通过培训获得")]
    demo.score_golden("g-single")
    expect(demo.verdict).to_contain_text("PASS")

    demo.search("什麼是專長？")

    expect(demo.verdict).to_be_hidden()


def test_report_panel_explains_how_to_generate_report(demo):
    expect(demo.report_meta).to_contain_text("scripts/eval.py --golden")


def test_report_panel_shows_category_table(page, fake_backend, golden_files):
    summary = {
        "total": 4,
        "passed": 3,
        "pass_rate": 0.75,
        "avg_group_recall": 0.5,
        "by_category": {
            "單點事實": {"total": 2, "passed": 2, "pass_rate": 1.0},
            "跨章節": {"total": 2, "passed": 1, "pass_rate": 0.5},
        },
    }
    (golden_files / "report.json").write_text(
        json.dumps({"summary": summary, "config": {"split": "dev", "mode": "hybrid", "top_k": 3}}),
        encoding="utf-8",
    )
    (golden_files / "compare.json").write_text(
        json.dumps({"vector": {"pass_rate": 0.5}, "hybrid_rerank": {"pass_rate": 0.75}}),
        encoding="utf-8",
    )

    demo = DemoPage(page).open()

    expect(demo.report_meta).to_have_text(
        "3/4 pass（75%）· split=dev · hybrid · top-3 · group recall 50%"
    )
    expect(demo.report_rows).to_have_count(2)
    expect(demo.report_rows.nth(1)).to_have_text(re.compile(r"跨章節\s*1/2\s*50%"))
    expect(demo.report.get_by_test_id("golden-compare")).to_have_text(
        "策略比較：vector 50% · hybrid_rerank 75%"
    )
