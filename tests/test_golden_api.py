"""/golden/* 端點：用一份小題庫 + mock retriever，檢查網站拿到的評分跟 CLI 同規則。"""

import json

import pytest

LONG_PREFIX = "前言" * 80  # 讓證據片段落在第 100 字之後（text_preview 會截掉）

CASES = {
    "version": 2,
    "cases": [
        {
            "id": "single",
            "category": "單點事實",
            "split": "dev",
            "question": "什么是专长？",
            "book_id": "naval-almanac",
            "must_contain_any": ["专长指的是无法通过培训获得"],
        },
        {
            "id": "multi",
            "category": "跨章節",
            "split": "dev",
            "question": "杠杆和判断力？",
            "book_id": "naval-almanac",
            "must_contain_any": ["杠杆是判断力的倍增器", "判断力来自经验"],
            "must_contain_groups": [["杠杆是判断力的倍增器"], ["判断力来自经验"]],
        },
        {
            "id": "refuse",
            "category": "拒答",
            "split": "dev",
            "question": "今天台北天气怎么样？",
            "book_id": "naval-almanac",
            "must_contain_any": [],
            "expect_refusal": True,
        },
        {
            "id": "hidden",
            "category": "單點事實",
            "split": "heldout",
            "question": "held-out 題",
            "book_id": "naval-almanac",
            "must_contain_any": ["秘密"],
        },
    ],
}


def _doc(text, chunk_id=1):
    return {"text": text, "score": 0.8, "chapter": "第一章", "page": 1, "chunk_id": chunk_id}


@pytest.fixture
def golden_client(client, app_module, tmp_path, monkeypatch):
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(CASES, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(app_module, "GOLDEN_CASES_PATH", cases_path)
    monkeypatch.setattr(app_module, "GOLDEN_REPORT_PATH", tmp_path / "report.json")
    monkeypatch.setattr(app_module, "GOLDEN_COMPARE_PATH", tmp_path / "compare.json")
    backend = app_module.backends["native"]
    backend.retrieve.reset_mock()
    yield client, backend, tmp_path
    backend.retrieve.side_effect = None


def _score(client, case_id, **extra):
    return client.post("/golden/score", json={"case_id": case_id, "backend": "native", **extra})


def test_cases_list_defaults_to_dev_and_hides_evidence(golden_client):
    client, _, _ = golden_client
    response = client.get("/golden/cases")

    assert response.status_code == 200
    rows = response.json()
    assert [r["id"] for r in rows] == ["single", "multi", "refuse"]
    assert all("must_contain_any" not in r and "must_contain_groups" not in r for r in rows)
    assert rows[1]["group_count"] == 2
    assert rows[2]["expect_refusal"] is True


def test_heldout_only_when_asked(golden_client):
    client, _, _ = golden_client
    assert [r["id"] for r in client.get("/golden/cases?split=heldout").json()] == ["hidden"]
    assert client.get("/golden/cases?split=test").status_code == 400


def test_hit_passes_even_when_evidence_is_past_preview(golden_client):
    client, backend, _ = golden_client
    backend.retrieve.return_value = [_doc(LONG_PREFIX + "专长指的是无法通过培训获得的知识")]

    data = _score(client, "single").json()

    assert data["result"]["pass"] is True
    assert data["result"]["hit_at_k"] is True
    assert data["matched_ranks"] == [1]
    assert "专长" not in data["sources"][0]["text_preview"]  # 預覽截斷了，評分仍看全文


def test_miss_fails(golden_client):
    client, backend, _ = golden_client
    backend.retrieve.return_value = [_doc("完全無關的段落")]

    data = _score(client, "single", use_fallback=False).json()

    assert data["result"]["pass"] is False
    assert data["matched_ranks"] == []


def test_multi_group_partial_support_fails(golden_client):
    client, backend, _ = golden_client
    backend.retrieve.return_value = [_doc("杠杆是判断力的倍增器"), _doc("无关", 2)]

    data = _score(client, "multi", use_fallback=False).json()

    assert data["result"]["group_hits"] == [True, False]
    assert data["result"]["group_recall"] == 0.5
    assert data["result"]["full_support"] is False
    assert data["result"]["pass"] is False


def test_refusal_case_passes_when_nothing_relevant(golden_client):
    client, backend, _ = golden_client
    backend.retrieve.return_value = [_doc("杠杆是判断力的倍增器")]

    data = _score(client, "refuse", use_fallback=False).json()

    assert data["result"]["expect_refusal"] is True
    assert data["result"]["pass"] is True


def test_no_fallback_calls_retrieve_once(golden_client):
    client, backend, _ = golden_client
    backend.retrieve.return_value = []

    _score(client, "single", use_fallback=False)

    assert backend.retrieve.call_count == 1


def test_unknown_case_is_404(golden_client):
    client, _, _ = golden_client
    assert _score(client, "nope").status_code == 404


def test_report_404_until_eval_has_run(golden_client):
    client, _, _ = golden_client
    response = client.get("/golden/report")
    assert response.status_code == 404
    assert "scripts/eval.py --golden" in response.json()["detail"]


def test_report_returns_summary_and_compare(golden_client):
    client, _, tmp_path = golden_client
    summary = {"total": 39, "passed": 30, "pass_rate": 30 / 39, "by_category": {}}
    (tmp_path / "report.json").write_text(
        json.dumps({"summary": summary, "config": {"split": "dev"}, "cases": []}),
        encoding="utf-8",
    )
    (tmp_path / "compare.json").write_text(json.dumps({"vector": summary}), encoding="utf-8")

    data = client.get("/golden/report").json()

    assert data["summary"]["passed"] == 30
    assert data["config"]["split"] == "dev"
    assert list(data["compare"]) == ["vector"]


def test_report_with_broken_json_is_500(golden_client):
    client, _, tmp_path = golden_client
    (tmp_path / "report.json").write_text("{not json", encoding="utf-8")
    assert client.get("/golden/report").status_code == 500
