"""釋出儲存旁路單測（M4：lane 隔離、冪等、有效性）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.service.publication import PublicationStore

T0 = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)


def _pub_event(store, run_id, symbol="XAUUSD", bias="bullish", lane="prod", **kw):
    return store.publish(
        symbol, run_id=run_id, bias=bias,
        as_of=T0, timestamp=T0,
        available_at=kw.get("available_at", T0 + timedelta(minutes=1)),
        valid_until=kw.get("valid_until", T0 + timedelta(hours=4)),
        lane=lane,
        trigger_codes=kw.get("trigger_codes", []),
        change_reason_codes=kw.get("change_reason_codes", []),
    )


def test_publish_sets_pointer_for_prod(tmp_path):
    s = PublicationStore(base_dir=tmp_path)
    _pub_event(s, "r1")
    assert s.current("XAUUSD")["run_id"] == "r1"


def test_research_lane_does_not_update_pointer(tmp_path):
    """lane != prod 只寫歷史，不更新正式指標。"""
    s = PublicationStore(base_dir=tmp_path)
    _pub_event(s, "r_research", lane="research")
    assert s.current("XAUUSD") is None
    # 歷史裡有記錄
    assert s.last_run_record("r_research") is not None


def test_idempotent_republish(tmp_path):
    """同一 run_id 重複提交只發布一次。"""
    s = PublicationStore(base_dir=tmp_path)
    r1 = _pub_event(s, "r2")
    r2 = _pub_event(s, "r2", bias="bearish")  # 第二次換個方向，也應返回既有記錄、不覆蓋
    assert r1 == r2
    assert s.current("XAUUSD")["bias"] == "bullish"


def test_current_valid_before_expiry(tmp_path):
    s = PublicationStore(base_dir=tmp_path)
    _pub_event(s, "r3")
    assert s.is_current_valid("XAUUSD", T0 + timedelta(hours=3)) is True


def test_current_invalid_after_expiry(tmp_path):
    s = PublicationStore(base_dir=tmp_path)
    _pub_event(s, "r4")
    assert s.is_current_valid("XAUUSD", T0 + timedelta(hours=5)) is False


def test_no_record_not_valid(tmp_path):
    s = PublicationStore(base_dir=tmp_path)
    assert s.is_current_valid("XAUUSD", T0) is False


def test_research_then_prod_publishes(tmp_path):
    """研究 lane 反覆釋出不影響正式指標，之後 prod 釋出才更新。"""
    s = PublicationStore(base_dir=tmp_path)
    _pub_event(s, "rr1", lane="research")
    _pub_event(s, "rr2", lane="research")
    assert s.current("XAUUSD") is None
    _pub_event(s, "pp1")
    assert s.current("XAUUSD")["run_id"] == "pp1"