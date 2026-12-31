"""biquote 日曆 provider 單測（離線：parse_calendar_item 純函式 + 錄製快照）。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from macro_fa.providers.calendar import parse_calendar_item


def test_parse_full_item():
    raw = {
        "eventId": "a:840220001",
        "time": "2026-08-17T20:00:00Z",
        "countryCode": "US",
        "currency": "USD",
        "name": "TIC Net Long-Term Transactions",
        "importance": "medium",
        "type": "indicator",
        "unit": "currency",
        "actual": 172.7,
        "forecast": 90.5,
        "previous": 232.7,
        "revisedPrevious": 231.2,
        "timeMode": "exact",
    }
    e = parse_calendar_item(raw)
    assert e.event_id == "a:840220001"
    assert e.region == "US"
    assert e.indicator == "TIC Net Long-Term Transactions"
    assert e.actual == 172.7
    assert e.forecast == 90.5
    assert e.previous == 232.7
    assert e.previous_revised == 231.2
    assert e.source == "biquote"
    assert e.released_at is not None  # 有 actual → 已公佈
    assert e.scheduled_at == datetime(2026, 8, 17, 20, 0, tzinfo=timezone.utc)


def test_parse_unpublished_has_null_actual():
    """未公佈：actual 為 null → released_at 為空（不猜已釋出）。"""
    raw = {
        "eventId": "x1", "time": "2026-09-01T12:00:00Z",
        "countryCode": "US", "name": "CPI", "importance": "high",
        "actual": None, "forecast": 2.1, "previous": 2.0,
    }
    e = parse_calendar_item(raw)
    assert e.actual is None
    assert e.forecast == 2.1
    assert e.released_at is None  # 未公佈，釋放時間空


def test_parse_null_means_no_value_not_zero():
    """null 表示無值，不轉成 0。"""
    raw = {
        "eventId": "x2", "time": "2026-09-01T12:00:00Z",
        "countryCode": "US", "name": "NFP", "importance": "high",
        "actual": None, "forecast": None, "previous": 150000,
    }
    e = parse_calendar_item(raw)
    assert e.actual is None
    assert e.forecast is None
    assert e.previous == 150000


def test_parse_missing_id_raises():
    with pytest.raises(ValueError):
        parse_calendar_item({"name": "", "time": "2026-09-01T12:00:00Z"})


def test_parse_importance_and_timemode_in_source_ref():
    raw = {
        "eventId": "x3", "time": "2026-09-01T12:00:00Z",
        "countryCode": "EU", "name": "ECB decision",
        "importance": "high", "timeMode": "exact",
    }
    e = parse_calendar_item(raw)
    assert "importance=high" in (e.source_ref or "")
    assert "timeMode=exact" in (e.source_ref or "")