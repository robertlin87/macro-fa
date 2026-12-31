"""evidence 校驗單測（T09/T10/T11/T12/T13/T15/T16 核心）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from macro_fa.analyzer.evidence import (
    compute_deviations,
    entity_mismatch,
    in_forward_window,
    is_known_at,
    quote_is_fresh,
    same_basis,
)
from macro_fa.models import EconomicEvent, QuoteEvidence


def _event(**kw) -> EconomicEvent:
    base = dict(
        release_id="r1", event_id="e1", region="US", indicator="PPI", period="2026-11",
        basis="YoY", unit="percent",
        scheduled_at=datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc),
        released_at=datetime(2026, 12, 15, 13, 30, 2, tzinfo=timezone.utc),
        first_seen_at=datetime(2026, 12, 15, 13, 30, 8, tzinfo=timezone.utc),
        forecast=5.9,
        forecast_observed_at=datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc),
        actual=5.7, previous=5.6,
    )
    base.update(kw)
    return EconomicEvent(**base)


def test_deviations_previous_vs_forecast_distinct():
    """T09：較前值 +0.1、較預期 -0.2，兩者不混用。"""
    d = compute_deviations(_event())
    assert d["vs_previous"] == pytest.approx(0.1)
    assert d["vs_forecast"] == pytest.approx(-0.2)
    assert d["previous_comparable"] is True
    assert d["forecast_comparable"] is True


def test_no_forecast_not_comparable():
    """T10：無預期 → 預期差不可比，但較前值仍可比。"""
    d = compute_deviations(_event(forecast=None, forecast_observed_at=None))
    assert d["forecast_comparable"] is False
    assert d["vs_forecast"] is None
    assert d["previous_comparable"] is True


def test_forecast_after_release_not_comparable():
    """T10：預期觀測時間晚於公佈 → 不可比。"""
    d = compute_deviations(_event(forecast_observed_at=datetime(2026, 12, 15, 13, 30, 3, tzinfo=timezone.utc)))
    assert d["forecast_comparable"] is False


def test_zero_forecast_is_valid():
    """T10：預測為 0 仍可正常比較，不等於缺失。"""
    d = compute_deviations(_event(forecast=0.0))
    assert d["forecast_comparable"] is True
    assert d["vs_forecast"] == pytest.approx(5.7)


def test_is_known_at_release_vs_pre():
    """T13：釋出前快照實際值不可知，釋出後可知。"""
    as_of_pre = datetime(2026, 12, 15, 13, 29, tzinfo=timezone.utc)
    as_of_post = datetime(2026, 12, 15, 13, 31, tzinfo=timezone.utc)
    assert is_known_at(_event(), as_of_pre) is False
    assert is_known_at(_event(), as_of_post) is True


def test_quote_freshness():
    """T15：過期報價不新鮮，新鮮報價透過。"""
    as_of = datetime(2026, 12, 15, 13, 31, tzinfo=timezone.utc)
    old = QuoteEvidence(symbol="XAU", price=1.0,
                        quoted_at=datetime(2026, 12, 9, tzinfo=timezone.utc))
    fresh = QuoteEvidence(symbol="XAU", price=1.0,
                          quoted_at=datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc))
    assert quote_is_fresh(fresh, as_of, 3600) is True
    assert quote_is_fresh(old, as_of, 3600) is False  # 延遲遠超上限


# -- T11 同批分項不串值 ------------------------------------------------------

def test_same_basis_same_series_comparable():
    """T11：同口徑（指標/期/年增率/季調/單位一致）即同一比較基準。"""
    a = _event()
    b = _event()
    assert same_basis(a, b) is True


def test_same_basis_diff_basis_incomparable():
    """T11：年增率 vs 月增率不可比，不能互相配預期。"""
    assert same_basis(_event(basis="YoY"), _event(basis="MoM")) is False


def test_same_basis_diff_adjustment_incomparable():
    """T11：季調 vs 未季調不可比。"""
    assert same_basis(_event(adjustment="SA"), _event(adjustment="NSA")) is False


# -- T12 地區錯配 -------------------------------------------------------------

def test_entity_mismatch_detects_foreign_region():
    """T12：英國事件下出現德國解釋 → 返回 ['DE']。"""
    assert entity_mismatch("UK", "German manufacturing PMI declined") == ["DE"]


def test_entity_mismatch_clean_when_region_matches():
    assert entity_mismatch("UK", "British manufacturing PMI declined") == []


def test_entity_mismatch_ignores_own_region():
    """T12：分割槽內只有本地區詞，無錯配。"""
    assert entity_mismatch("US", "Federal Reserve held rates") == []


# -- T16 日曆視窗邊界 ---------------------------------------------------------

def test_forward_window_within_horizon():
    as_of = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
    sched = as_of + timedelta(days=3)
    assert in_forward_window(sched, as_of, horizon_days=7) is True


def test_forward_window_exact_boundary():
    as_of = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
    sched = as_of + timedelta(days=7)
    assert in_forward_window(sched, as_of, horizon_days=7) is True  # 右閉


def test_forward_window_past_excluded():
    as_of = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
    sched = as_of - timedelta(seconds=1)
    assert in_forward_window(sched, as_of, horizon_days=7) is False


def test_forward_window_beyond_horizon_excluded():
    as_of = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
    sched = as_of + timedelta(days=7, seconds=1)
    assert in_forward_window(sched, as_of, horizon_days=7) is False


def test_forward_window_naive_clock_rejected():
    """T16：無時區的時刻不能判斷同日先後，一律不進。"""
    as_of = datetime(2026, 12, 15, 13, 30)
    sched = as_of + timedelta(hours=1)
    assert in_forward_window(sched, as_of) is False