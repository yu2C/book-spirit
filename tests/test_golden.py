"""Golden eval scoring (no Qdrant)."""

from eval.golden import (
    answer_similarity,
    chunk_matches_phrases,
    load_test_cases,
    score_case,
    summarize_golden,
)


def test_chunk_matches_phrases():
    assert chunk_matches_phrases("专长是无法通过培训获得的知识", ["无法通过培训获得"])
    assert not chunk_matches_phrases("无关段落", ["杠杆"])


def test_score_case_hit_at_k():
    case = {
        "id": "t1",
        "question": "什么是专长？",
        "book_id": "naval-almanac",
        "must_contain_any": ["无法通过培训获得"],
        "expected_chapter": "第一章",
    }
    results = [
        {"text": "其他内容", "score": 0.9, "chapter": "序"},
        {"text": "专长是无法通过培训获得的知识", "score": 0.7, "chapter": "第一章　积累财富"},
        {"text": "无关", "score": 0.6, "chapter": ""},
    ]
    row = score_case(case, results, top_k=3)
    assert row["hit_at_k"] is True
    assert row["relevant_in_top"] == 1
    assert row["precision_at_k"] == 1 / 3
    assert row["mrr"] == 0.5
    assert row["chapter_ok"] is True


def test_load_test_cases():
    cases = load_test_cases(split="all")
    assert len(cases) >= 50
    assert all(c.get("expected_answer") for c in cases)
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))


def test_load_test_cases_split():
    dev = load_test_cases(split="dev")
    held = load_test_cases(split="heldout")
    assert dev and held
    assert {c["id"] for c in dev}.isdisjoint({c["id"] for c in held})
    assert len(dev) + len(held) == len(load_test_cases(split="all"))
    assert load_test_cases() == load_test_cases(split="all")


def test_chunk_matches_across_line_breaks():
    assert chunk_matches_phrases("杠杆是判断力的\n倍增器", ["杠杆是判断力的倍增器"])


def test_score_case_groups_need_every_group():
    case = {
        "id": "m1",
        "must_contain_groups": [["财富创造"], ["正和游戏才能"]],
    }
    one = [{"text": "财富创造是正和游戏", "score": 0.9}, {"text": "无关", "score": 0.5}]
    row = score_case(case, one, top_k=2)
    assert row["hit_at_k"] is True
    assert row["group_recall"] == 0.5
    assert row["full_support"] is False
    assert row["pass"] is False

    both = one + [{"text": "正和游戏才能造就积极向上的人", "score": 0.4}]
    row = score_case(case, both, top_k=3)
    assert row["full_support"] is True
    assert row["pass"] is True


def test_summarize_by_category():
    s = summarize_golden(
        [
            {
                "pass": True,
                "precision_at_k": 1.0,
                "mrr": 1.0,
                "category": "比較",
                "group_recall": 1.0,
            },
            {
                "pass": False,
                "precision_at_k": 0.0,
                "mrr": 0.0,
                "category": "比較",
                "group_recall": 0.5,
            },
        ]
    )
    assert s["by_category"]["比較"] == {"total": 2, "passed": 1, "pass_rate": 0.5}
    assert s["avg_group_recall"] == 0.75


def test_summarize_golden():
    s = summarize_golden(
        [
            {"pass": True, "precision_at_k": 0.33, "mrr": 0.5},
            {
                "pass": True,
                "precision_at_k": 0.0,
                "mrr": 0.0,
                "expect_refusal": True,
                "refusal_correct": True,
            },
        ]
    )
    assert s["total"] == 2
    assert s["passed"] == 2
    assert s["pass_rate"] == 1.0
    assert s["avg_mrr"] == 0.25
    assert s["refusal_total"] == 1
    assert s["refusal_passed"] == 1
    assert s["refusal_rate"] == 1.0
    assert s["answer_total"] == 0
    assert s["hallucination_rate"] == 0.0


def test_score_case_refusal_expected():
    case = {
        "id": "r1",
        "question": "今天台北天气怎么样？",
        "book_id": "naval-almanac",
        "must_contain_any": [],
        "expect_refusal": True,
    }
    row = score_case(case, [], top_k=3)
    assert row["expect_refusal"] is True
    assert row["refusal_correct"] is True
    assert row["pass"] is True
    assert row["mrr"] == 0.0


def test_answer_similarity_nonzero():
    assert answer_similarity("專長是無法透過培訓取得的知識", "專長是無法透過培訓取得的知識") > 0.9


def test_score_case_answer_pass():
    case = {
        "id": "a1",
        "question": "什么是专长？",
        "book_id": "naval-almanac",
        "expected_answer": "專長是無法透過培訓取得的知識",
        "must_contain_any": ["无法通过培训获得"],
    }
    results = [{"text": "专长是无法通过培训获得的知识", "score": 0.9, "chapter": "第一章"}]
    row = score_case(case, results, top_k=1, answer="專長是無法透過培訓取得的知識")
    assert row["answer_evaluated"] is True
    assert row["answer_pass"] is True
    assert row["answer_score"] >= 0.35
