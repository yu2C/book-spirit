"""金標題庫的契約測試：格式、split 比例、象限一致性。"""

import copy
import json
from pathlib import Path

import pytest

from eval.schema import validate_case, validate_cases

ROOT = Path(__file__).resolve().parent.parent
BOOK_CASES = json.loads((ROOT / "eval" / "test_cases.json").read_text(encoding="utf-8"))

VAULT_CASE = {
    "id": "s-catastrophe",
    "category": "單點",
    "quadrant": "Translation",
    "familiarity": "alien",
    "grounding": "low",
    "split": "dev",
    "question": "灾变论在讲什么？用我懂的东西帮我理解。",
    "gold_file_groups": [["10-sources/jason-member/灾变论.md"]],
    "expect_refusal": False,
    "answer_layer": "sources",
    "status": "draft",
}


def test_book_golden_set_is_valid():
    assert validate_cases(BOOK_CASES) == []


def test_book_golden_set_keeps_a_heldout_split():
    splits = [c.get("split", "dev") for c in BOOK_CASES["cases"]]
    heldout = splits.count("heldout")
    assert heldout >= 1
    assert 0.15 <= heldout / len(splits) <= 0.35  # 約四分之一留作驗收


def test_book_golden_set_has_refusal_cases():
    assert any(c.get("expect_refusal") for c in BOOK_CASES["cases"])


def test_vault_case_is_valid():
    assert validate_case(VAULT_CASE) == []


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"split": "test"}, "split"),
        ({"question": "  "}, "question"),
        ({"quadrant": "Recall"}, "quadrant"),
        ({"familiarity": "familiar"}, "quadrant=Translation"),
        ({"gold_file_groups": [[]]}, "gold_file_groups"),
        ({"gold_file_groups": [["/abs/path.md"]]}, "相對路徑"),
        ({"answer_layer": "maps"}, "answer_layer"),
        ({"expect_refusal": True}, "拒答題"),
    ],
)
def test_vault_case_errors_are_reported(patch, message):
    case = {**copy.deepcopy(VAULT_CASE), **patch}
    errors = validate_case(case)
    assert any(message in e for e in errors), errors


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"must_contain_any": [], "must_contain_groups": []}, "至少要有"),
        ({"must_contain_groups": [["ok"], []]}, "must_contain_groups"),
        ({"must_contain_any": "专长"}, "must_contain_any"),
        ({"expect_refusal": True}, "拒答題"),
        ({"expect_refusal": "yes"}, "bool"),
        ({"book_id": ""}, "book_id"),
    ],
)
def test_book_case_errors_are_reported(patch, message):
    base = next(c for c in BOOK_CASES["cases"] if c.get("must_contain_any"))
    case = {**copy.deepcopy(base), **patch}
    errors = validate_case(case)
    assert any(message in e for e in errors), errors


def test_duplicate_ids_are_reported():
    case = BOOK_CASES["cases"][0]
    errors = validate_cases({"cases": [case, case]})
    assert any("id 重複" in e for e in errors)


def test_quadrant_is_optional_for_book_cases():
    assert all("quadrant" not in c for c in BOOK_CASES["cases"])
