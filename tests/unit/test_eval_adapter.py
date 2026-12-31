"""評測介面卡單測：五檔歸三檔 + v2 題庫校驗。"""

from __future__ import annotations

import json

import pytest

from evals.adapter import (
    SENTINEL_CORRECTION,
    SENTINEL_LABEL,
    SENTINEL_OUTCOME,
    bias_to_threes,
    check_call_leaks,
    load_labels,
    validate_v2_dataset,
)


def test_bias_to_threes_mapping():
    assert bias_to_threes("strong_bullish") == "bullish"
    assert bias_to_threes("bullish") == "bullish"
    assert bias_to_threes("neutral") == "neutral"
    assert bias_to_threes("bearish") == "bearish"
    assert bias_to_threes("strong_bearish") == "bearish"


def test_bias_to_threes_unknown_raises():
    with pytest.raises(ValueError):
        bias_to_threes("maybe")


def test_validate_v2_ok():
    items = [{
        "schema_version": 2, "id": "e1", "asset": "XAUUSD",
        "as_of": "2026-12-15T13:31:00Z", "event_group_id": "g1",
        "split": "regression", "snapshot_ref": "ppi/post/context.json",
    }]
    assert validate_v2_dataset(items) == []


def test_validate_v2_catches_problems():
    items = [
        {"schema_version": 2, "id": "e1", "asset": "BAD", "as_of": "2026-12-15T13:31:00Z",
         "event_group_id": "g1", "split": "regression", "snapshot_ref": "x"},
        {"schema_version": 2, "id": "e1", "asset": "XAUUSD", "as_of": "2026-12-15T13:31:00Z",
         "event_group_id": "g2", "split": "nope", "snapshot_ref": "x"},
        {"schema_version": 2, "id": "e2", "asset": "XAUUSD", "as_of": "2026-12-15T13:31:00",
         "event_group_id": "g3", "split": "holdout", "snapshot_ref": "x"},
    ]
    problems = validate_v2_dataset(items)
    assert any("非法 asset" in p for p in problems)
    assert any("重複 id" in p for p in problems)
    assert any("非法 split" in p for p in problems)
    assert any("缺時區" in p for p in problems)


def test_check_call_leaks_clean():
    """T30：無哨兵值的呼叫不報洩漏。"""
    calls = [("系統提示", "使用者內容"), ("系統提示", "使用者內容2")]
    assert check_call_leaks(calls) == []


def test_check_call_leaks_detects_label():
    """T30：system 或 user 出現人工答案哨兵即判洩漏。"""
    calls = [("系統提示", f"答案 {SENTINEL_LABEL}xx"), ("s", "u")]
    leaks = check_call_leaks(calls)
    assert any("SENTINEL_LABEL_" in l for l in leaks)


def test_check_call_leaks_detects_correction_and_outcome():
    calls = [
        ("系統提示", "普通"),
        ("系統提示", f"糾錯 {SENTINEL_CORRECTION}yy"),
        (f"後驗 {SENTINEL_OUTCOME}zz", "u"),
    ]
    leaks = check_call_leaks(calls)
    assert len(leaks) == 2


def test_load_labels_returns_factual_errors_and_verdict(tmp_path):
    """標籤側提供「事實錯誤 + 開發者裁決」，僅供對照輸出，不進輸入。"""
    p = tmp_path / "labels.json"
    p.write_text(json.dumps({
        "factual_errors": ["引用了 as_of 之後的修訂值"],
        "developer_verdict": "方向對但引用未來資訊，判不過",
    }), encoding="utf-8")
    labels = load_labels("labels.json", tmp_path)
    assert labels["factual_errors"] == ["引用了 as_of 之後的修訂值"]
    assert labels["developer_verdict"] == "方向對但引用未來資訊，判不過"


def test_load_labels_missing_file_returns_empty(tmp_path):
    assert load_labels("nope.json", tmp_path) == {}
    assert load_labels(None, tmp_path) == {}