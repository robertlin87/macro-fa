"""事件列表構建單測（W3：P2-T07 62/212 分鐘、截斷、-1 分鐘）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.api.bias_query import build_event_list
from macro_fa.events.risk import PauseEvent

NOW = datetime(2026, 12, 15, 12, 28, 0, tzinfo=timezone.utc)


def _rel(minutes: int, tier="S", name="x", eid="e"):
    t = NOW + timedelta(minutes=minutes)
    return PauseEvent(event_id=eid, name=name, region="US", tier=tier,
                      scheduled_at=t, released_at=None)


def test_p2_t07_two_events_62_212_minutes():
    """P2-T07：兩項事件 62、212 分鐘；無截斷。"""
    evs = [_rel(62, tier="S", name="US CPI", eid="cpi"),
           _rel(212, tier="A", name="US Retail", eid="retail")]
    out = build_event_list(evs, NOW)
    assert out["events_truncated"] is False
    assert len(out["events"]) == 2
    # 按時間升序
    assert out["events"][0]["minutes"] == 62
    assert out["events"][1]["minutes"] == 212


def test_released_one_second_ago_minutes_negative():
    """P2-T08：釋出後 1 秒 → minutes = -1。"""
    ev = PauseEvent(event_id="e", name="x", tier="S",
                    scheduled_at=NOW - timedelta(seconds=1),
                    released_at=NOW - timedelta(seconds=1))
    out = build_event_list([ev], NOW)
    assert out["events"][0]["minutes"] == -1
    assert out["events"][0]["status"] == "released"


def test_truncation_marks_flag():
    """超過 max_items 截斷並標 events_truncated。"""
    evs = [_rel(i, eid=f"e{i}") for i in range(1, 10)]
    out = build_event_list(evs, NOW, max_items=5)
    assert out["events_truncated"] is True
    assert len(out["events"]) == 5