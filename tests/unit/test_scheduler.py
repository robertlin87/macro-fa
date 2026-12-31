"""排程編排單測（M3：巡檢流程 + 釋出前準備）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.monitoring.scheduler import pre_release_check, run_tick

T0 = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)


def test_tick_skip_when_no_change(tmp_path):
    from macro_fa.service.publication import PublicationStore

    res = run_tick(
        "XAUUSD", has_new_fact=False, current_valid=True,
        rule_version="v1", store=PublicationStore(base_dir=tmp_path),
    )
    assert res.decision == "coalesced"
    assert res.enqueued is False


def test_tick_enqueue_on_new_fact(tmp_path, monkeypatch):
    from macro_fa.service.publication import PublicationStore

    # 無 PG 時 enqueue 會失敗，但不拋（記錄 error）
    monkeypatch.setenv("PG_DSN", "")
    res = run_tick(
        "XAUUSD", has_new_fact=True, current_valid=False,
        rule_version="v1", events=[],
        store=PublicationStore(base_dir=tmp_path),
    )
    assert res.decision == "enqueue"
    # 無 PG_DSN，enqueue 失敗但不中斷巡檢
    assert res.error is not None or res.enqueued is True


def test_pre_release_skip_far_ahead():
    now = T0
    scheduled = T0 + timedelta(hours=2)  # 2h 後釋出
    last = T0 - timedelta(hours=2)       # 上次分析 2h 前
    assert pre_release_check(last_analysis_at=last, scheduled_at=scheduled, now=now) == "skip"


def test_pre_release_prepare_stale_analysis():
    now = T0
    scheduled = T0 + timedelta(minutes=30)  # 30min 後釋出（<45）
    last = T0 - timedelta(hours=2)          # 上次分析 2h 前（>90min）
    assert pre_release_check(last_analysis_at=last, scheduled_at=scheduled, now=now) == "prepare"


def test_pre_release_cooldown_fresh_analysis():
    now = T0
    scheduled = T0 + timedelta(minutes=30)
    last = T0 - timedelta(minutes=10)  # 10min 前剛分析過（<90min）
    assert pre_release_check(last_analysis_at=last, scheduled_at=scheduled, now=now) == "cooldown"