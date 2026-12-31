"""FRED provider 解析單測（離線：錄製 fixtures + 手工樣例）。"""

from __future__ import annotations

import json

import pytest

from macro_fa.providers.base import ProviderError
from macro_fa.providers.fred import parse_series


def test_parse_recorded_fixture(fixtures_dir):
    """真實錄制的 FEDFUNDS 響應 → MacroDataPoint 欄位齊全。"""
    raw = json.loads((fixtures_dir / "fred_fedfunds_sample.json").read_text(encoding="utf-8"))
    dp = parse_series("FEDFUNDS", raw["meta"], raw["payload"], lookback_days=7)
    assert dp.series_id == "FEDFUNDS"
    assert dp.series_name  # 標題非空
    assert dp.value > 0
    assert dp.prev_value is not None
    assert dp.source == "FRED"
    assert dp.date.tzinfo is not None


def test_parse_manual_payload():
    """手工樣例：前值 = 倒數第二個觀測。"""
    payload = {
        "index": ["2026-12-01", "2026-12-05", "2026-12-10", "2026-12-12"],
        "values": [4.25, 4.30, 4.40, 4.50],
    }
    dp = parse_series("TEST", {"title": "Test Series", "units": "percent"}, payload, lookback_days=7)
    assert dp.value == 4.50
    assert dp.prev_value == 4.40  # 上一觀測


def test_parse_single_observation():
    payload = {"index": ["2026-12-12"], "values": [4.5]}
    dp = parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)
    assert dp.value == 4.5
    assert dp.prev_value is None  # 只有一條：無前值（不偽造 0 變化）


def test_parse_trailing_null_uses_last_valid():
    """T14：末端缺失 → 取最後有效值，前值是上一個有效觀測，配真實日期。"""
    payload = {
        "index": ["2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13"],
        "values": [4.2, 4.3, 4.4, None],
    }
    dp = parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)
    assert dp.value == 4.4
    assert dp.prev_value == 4.3
    assert dp.date.strftime("%Y-%m-%d") == "2026-12-12"


def test_parse_skips_none_gap_in_prev():
    payload = {
        "index": ["2026-12-10", "2026-12-11", "2026-12-12"],
        "values": [4.2, None, 4.4],
    }
    dp = parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)
    assert dp.value == 4.4
    assert dp.prev_value == 4.2  # 跳過 None 缺口


def test_parse_all_none_raises():
    payload = {"index": ["2026-12-10", "2026-12-11"], "values": [None, None]}
    with pytest.raises(ProviderError):
        parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)


def test_parse_length_mismatch_raises():
    payload = {"index": ["2026-12-10", "2026-12-11"], "values": [4.2]}
    with pytest.raises(ProviderError):
        parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)


def test_parse_zero_prev_is_valid():
    payload = {"index": ["2026-12-10", "2026-12-11"], "values": [0.0, 0.2]}
    dp = parse_series("TEST", {"title": "t", "units": ""}, payload, lookback_days=7)
    assert dp.prev_value == 0.0  # 0 是有效前值，不是缺失
