"""金標題庫的格式檢查（契約）：題目格式壞掉時，在 CI 就擋下來，而不是等到 Mac 上跑 eval 才發現。

支援兩種題庫：
- 書本題（eval/test_cases.json）：證據是片段文字 must_contain_any / must_contain_groups。
- vault 題（Obsidian 草稿）：證據是檔案路徑 gold_file_groups，另有象限標籤。
"""

from __future__ import annotations

from typing import Any

SPLITS = {"dev", "heldout"}
QUADRANTS = {"Recognition", "Recall+Grounding", "Translation", "Bridge+Grounding"}
FAMILIARITY = {"familiar", "alien"}
GROUNDING = {"low", "high"}
ANSWER_LAYERS = {"notes", "sources", "none"}
# 象限 = (熟悉度, 錨定需求)，兩邊要一致
QUADRANT_AXES = {
    "Recognition": ("familiar", "low"),
    "Recall+Grounding": ("familiar", "high"),
    "Translation": ("alien", "low"),
    "Bridge+Grounding": ("alien", "high"),
}


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def _is_groups(value: Any) -> bool:
    return isinstance(value, list) and all(_is_str_list(g) and g for g in value)


def validate_case(case: dict[str, Any]) -> list[str]:
    """回傳這一題的所有問題（空 list 代表合格）。"""
    errors: list[str] = []
    cid = case.get("id")
    if not isinstance(cid, str) or not cid.strip():
        return ["缺少 id"]

    def err(msg: str) -> None:
        errors.append(f"{cid}: {msg}")

    if not isinstance(case.get("question"), str) or not case["question"].strip():
        err("question 必須是非空字串")
    if not isinstance(case.get("category"), str) or not case["category"].strip():
        err("category 必須是非空字串")
    split = case.get("split", "dev")
    if split not in SPLITS:
        err(f"split 必須是 {sorted(SPLITS)}，拿到 {split!r}")
    if "expect_refusal" in case and not isinstance(case["expect_refusal"], bool):
        err("expect_refusal 必須是 bool")
    refusal = bool(case.get("expect_refusal"))

    is_vault = "gold_file_groups" in case
    if is_vault:
        groups = case["gold_file_groups"]
        if not isinstance(groups, list) or (groups and not _is_groups(groups)):
            err("gold_file_groups 必須是 list[list[str]]，每組至少一個路徑")
        elif refusal and groups:
            err("拒答題不該有 gold_file_groups")
        elif not refusal and not groups:
            err("非拒答題至少要有一組 gold_file_groups")
        elif any(p.startswith("/") or ".." in p for g in groups for p in g):
            err("gold_file_groups 要用 vault 相對路徑")
        if case.get("answer_layer") is not None and case["answer_layer"] not in ANSWER_LAYERS:
            err(f"answer_layer 必須是 {sorted(ANSWER_LAYERS)}")
    else:
        any_ = case.get("must_contain_any", [])
        groups = case.get("must_contain_groups", [])
        if not isinstance(any_, list) or (any_ and not _is_str_list(any_)):
            err("must_contain_any 必須是 list[str]")
        if not isinstance(groups, list) or (groups and not _is_groups(groups)):
            err("must_contain_groups 必須是 list[list[str]]，每組至少一個片段")
        has_evidence = bool(any_) or bool(groups)
        if refusal and has_evidence:
            err("拒答題的證據片段要是空的")
        if not refusal and not has_evidence:
            err("非拒答題至少要有 must_contain_any 或 must_contain_groups")
        if not isinstance(case.get("book_id"), str) or not case["book_id"].strip():
            err("book_id 必須是非空字串")

    # 象限標籤：選填（書本題沒有），有寫就要跟兩個軸一致
    quadrant = case.get("quadrant")
    if quadrant is not None:
        if quadrant not in QUADRANTS:
            err(f"quadrant 必須是 {sorted(QUADRANTS)}")
        else:
            fam, grd = case.get("familiarity"), case.get("grounding")
            if fam is not None and fam not in FAMILIARITY:
                err(f"familiarity 必須是 {sorted(FAMILIARITY)}")
            if grd is not None and grd not in GROUNDING:
                err(f"grounding 必須是 {sorted(GROUNDING)}")
            if (fam, grd) != QUADRANT_AXES[quadrant] and fam and grd:
                err(f"quadrant={quadrant} 但 familiarity/grounding={fam}/{grd}")
    return errors


def validate_cases(data: dict[str, Any]) -> list[str]:
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        return ["cases 必須是非空 list"]
    errors: list[str] = []
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            errors.append("每一題都必須是 object")
            continue
        errors.extend(validate_case(case))
        cid = case.get("id")
        if cid in seen:
            errors.append(f"{cid}: id 重複")
        seen.add(cid)
    return errors
