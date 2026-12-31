"""風險分級單測（W2：risk 0-3、視窗、突發、事件列表）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.events.risk import PauseEvent, compute_risk

T0 = datetime(2026, 12, 15, 13, 30, 0, tzinfo=timezone.utc)  # S 級釋出時刻


def _s_event(t=T0):
    return PauseEvent(event_id="ev-cpi", name="US CPI", region="US", tier="S",
                      scheduled_at=t, released_at=t)


def _a_event(t=T0):
    return PauseEvent(event_id="ev-retail", name="US Retail Sales", region="US", tier="A",
                      scheduled_at=t, released_at=t)


def _news(t):
    return PauseEvent(event_id="ev-news", name="突發", tier="", kind="news",
                      scheduled_at=t, released_at=t)


def test_no_events_risk_zero():
    """無事件 → risk 0。"""
    r = compute_risk([], T0)
    assert r.risk == 0
    assert r.allow_new_entries is True
    assert r.block_reasons == []


def test_s_event_in_window_risk_3():
    """P2-T11：S 級釋出前後 60 分鐘視窗內 → risk 3。"""
    # 13:30 釋出，視窗 [12:30, 14:30)
    for dt, expected in [
        (T0, 3),                              # 正點
        (T0 + timedelta(minutes=30), 3),      # 釋出後 30 分，仍在視窗
        (T0 + timedelta(minutes=59), 3),      # 釋出後 59 分
    ]:
        r = compute_risk([_s_event()], dt)
        assert r.risk == expected, dt
        assert r.allow_new_entries is False
        assert "event_tier_s" in r.block_reasons


def test_s_event_outside_window_risk_1_then_0():
    """視窗外：未來 2h 內 → risk1(soon)；視窗結束後 → risk0。"""
    # 12:28 距 13:30 還有 62 分，>60 分視窗、但 <2h → soon
    r = compute_risk([_s_event()], T0 - timedelta(minutes=62))
    assert r.risk == 1
    assert r.allow_new_entries is True  # soon 不block
    # 14:31 視窗已閉，無後續事件 → risk 0
    r = compute_risk([_s_event()], T0 + timedelta(minutes=61))
    assert r.risk == 0


def test_a_event_risk_2():
    """A 級釋出前後 30 分鐘 → risk 2。"""
    r = compute_risk([_a_event()], T0)
    assert r.risk == 2
    assert "event_tier_a" in r.block_reasons
    assert r.allow_new_entries is False
    # 31 分鐘前，視窗外但 <2h → soon
    r = compute_risk([_a_event()], T0 - timedelta(minutes=31))
    assert r.risk == 1


def test_news_hold_risk_2():
    """突發首次確認後 30 分鐘 → risk 2，reason 為 news_high。"""
    r = compute_risk([_news(T0)], T0 + timedelta(minutes=10))
    assert r.risk == 2
    assert "news_high" in r.block_reasons   # 突發 reason 必須是 news_high，不是 event_tier_a
    assert "event_tier_a" not in r.block_reasons
    assert r.news_recent is True
    # 31 分鐘後保護結束
    r = compute_risk([_news(T0)], T0 + timedelta(minutes=31))
    assert r.risk == 0
    assert r.news_recent is False


def test_news_recent_false_when_only_release():
    """news_recent 只跟突發新聞保護掛鉤，S/A 釋出視窗生效也不置 true。"""
    r = compute_risk([_s_event()], T0)
    assert r.risk == 3
    assert r.news_recent is False


def test_multiple_reasons_merge():
    """S 視窗與突發同時生效 → risk 3，且兩個原因都保留。"""
    s = _s_event(T0)                          # 13:30 S，視窗至 14:30
    news = _news(T0 + timedelta(minutes=30))  # 14:00 突發，hold 至 14:30
    r = compute_risk([s, news], T0 + timedelta(minutes=40))  # 14:10 兩者都在視窗內
    assert r.risk == 3
    assert "event_tier_s" in r.risk_reasons
    assert "news_high" in r.risk_reasons


def test_next_block_and_next_event_computed():
    """下一視窗起點與下一相關釋出都真算出，不填 None。"""
    s = _s_event(T0)  # 13:30 釋出，視窗 [12:30, 14:30)
    # 當前 12:00，S 視窗尚未開始，next_block = 12:30，next_event = 13:30
    r = compute_risk([s], T0 - timedelta(minutes=90))
    assert r.next_block_utc == T0 - timedelta(minutes=60)  # 12:30 = S 視窗起點
    assert r.next_event_utc == T0
    assert r.next_event_name == "US CPI"


def test_next_block_none_when_no_future():
    """無未來事件時 next_block / next_event 為空，但那是因為真的沒有，不是硬編碼。"""
    r = compute_risk([_s_event()], T0 + timedelta(minutes=120))  # 視窗早已結束
    assert r.risk == 0
    assert r.next_block_utc is None
    assert r.next_event_utc is None


def test_cancelled_event_no_window():
    """P2-T09：取消/改期作廢的事件不產生暫停視窗。"""
    s = PauseEvent(event_id="ev", name="CPI", tier="S",
                   scheduled_at=T0, released_at=None, cancelled=True)
    r = compute_risk([s], T0 + timedelta(minutes=5))
    assert r.risk == 0


def test_cancelled_removed_from_next_event():
    """取消的事件不算進下一發布。"""
    s = PauseEvent(event_id="ev", name="CPI", tier="S",
                   scheduled_at=T0, released_at=None, cancelled=True)
    r = compute_risk([s], T0 - timedelta(hours=1))
    assert r.next_event_utc is None


def test_p2_t11_timeline():
    """P2-T11：13:30 S 事件 + 14:15 突發。12:28/12:30/14:15/14:30/14:45 → 1/3/3/2/0。"""
    s = _s_event(T0)                       # 13:30 S
    news = _news(T0 + timedelta(minutes=45))  # 14:15 突發
    events = [s, news]
    cases = [
        (T0 - timedelta(minutes=62), 1),   # 12:28 soon
        (T0 - timedelta(minutes=60), 3),   # 12:30 進入 S 視窗
        (T0 + timedelta(minutes=45), 3),   # 14:15 突發確認，S 視窗仍在(至14:30)
        (T0 + timedelta(minutes=60), 2),   # 14:30 S視窗閉，突發hold中(至14:45)
        (T0 + timedelta(minutes=75), 0),   # 14:45 全部結束
    ]
    for dt, expected in cases:
        r = compute_risk(events, dt)
        assert r.risk == expected, f"{dt} → {r.risk} != {expected}"


def test_p2_t08_released_after_minutes_negative():
    """P2-T08：釋出後 1 秒查詢仍在保護，minutes 計算由 API 層負責 -1（此處測風險仍生效）。"""
    r = compute_risk([_s_event()], T0 + timedelta(seconds=1))
    assert r.risk == 3  # 釋出後 1 秒仍在 60 分鐘視窗


def test_block_until_consecutive_window():
    """block_until：S 事件視窗終點 = 釋出 + 60 分鐘。"""
    r = compute_risk([_s_event()], T0)
    assert r.block_until_utc == T0 + timedelta(minutes=60)


def test_unconfirmed_release_holds_with_null_end():
    """P2-T09：到點但未確認 → 保持暫停，終點未知（None）。"""
    e = PauseEvent(event_id="ev-x", name="X", tier="S",
                   scheduled_at=T0, released_at=None)  # 到點未公佈
    r = compute_risk([e], T0 + timedelta(minutes=5))
    assert r.risk == 3
    assert r.block_until_utc is None  # 未知終點