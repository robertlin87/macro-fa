"""後臺檢查決策單測（M3：五分類 / 到期重新整理 / 行情無關性）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.monitoring.checks import (
    FeedState,
    check_duplicate_fact,
    check_expiry_refresh,
    check_new_fact,
    check_recompute_needed,
    check_source_failure,
)

T0 = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)


def test_no_new_fact_skips():
    """P2-T03：無新增 → skip(no_new_evidence)。"""
    out = check_new_fact(T0, T0 + timedelta(hours=1))
    assert out.decision == "skip"
    assert "no_new_evidence" in out.reason_codes


def test_first_run_enqueues():
    out = check_new_fact(None, T0)
    assert out.decision == "enqueue"
    assert "first_run" in out.reason_codes


def test_duplicate_fact_skips():
    """P2-T03：同事實轉載 → duplicate_fact，不重算。"""
    out = check_duplicate_fact({"fact-1"}, "fact-1")
    assert out.decision == "skip"
    assert "duplicate_fact" in out.reason_codes


def test_new_fact_enqueues():
    out = check_duplicate_fact({"fact-1"}, "fact-2")
    assert out.decision == "enqueue"


def test_source_failure_failed():
    """P2-T03：來源失敗 → failed，且不重新整理分析時間。"""
    out = check_source_failure(FeedState("fred", healthy=False))
    assert out.decision == "failed"
    assert "source_unavailable" in out.reason_codes


def test_source_ok_skips():
    out = check_source_failure(FeedState("fred", healthy=True))
    assert out.decision == "skip"


def test_expiry_refresh_scheduled_at_lead():
    """P2-T04：11:00 生成、15:00 到期 → refresh 落在 14:50。"""
    ts = T0
    vu = T0 + timedelta(hours=4)  # 15:00
    now = T0 + timedelta(hours=3, minutes=49)  # 14:49 尚未到重新整理點
    out = check_expiry_refresh(ts, vu, now=now)
    assert out.decision == "skip"
    assert out.next_check_at == T0 + timedelta(hours=3, minutes=50)  # 14:50


def test_expiry_refresh_due():
    ts = T0
    vu = T0 + timedelta(hours=4)
    now = T0 + timedelta(hours=3, minutes=51)  # 14:51 已過重新整理點
    out = check_expiry_refresh(ts, vu, now=now)
    assert out.decision == "enqueue"
    assert "refresh_due" in out.reason_codes


def test_expiry_past_now_enqueues_expired():
    ts = T0
    vu = T0 + timedelta(hours=4)
    out = check_expiry_refresh(ts, vu, now=T0 + timedelta(hours=5))
    assert out.decision == "enqueue"
    assert "expired" in out.reason_codes


def test_recompute_needed_on_new_fact_invalid():
    out = check_recompute_needed(
        has_new_fact=True, current_valid=False, current_now=T0,
    )
    assert out.decision == "enqueue"


def test_recompute_coalesced_when_no_change():
    out = check_recompute_needed(
        has_new_fact=False, current_valid=True, current_now=T0,
    )
    assert out.decision == "coalesced"