"""四組回測邏輯單測（W4）。"""

from __future__ import annotations

from datetime import datetime, timezone

from macro_fa.service.backtest import (
    Signal,
    compare_four_groups,
    joint_vs_event_only_value,
    partition_violations,
    run_group,
    split_into_partitions,
)

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _s(pnl=1.0, event_blocked=False, bias_ok=True, side=1):
    return Signal(ts=T0, symbol="XAUUSD", side=side, event_blocked=event_blocked,
                  bias_ok=bias_ok, pnl=pnl)


def test_original_executes_all():
    r = run_group([_s(1.0), _s(-2.0), _s(0.5)], "original")
    assert r.executed == 3
    assert r.net_pnl == -0.5


def test_event_only_blocks_event():
    r = run_group([_s(event_blocked=True), _s(event_blocked=False)], "event_only")
    assert r.executed == 1
    assert r.blocked == 1
    assert r.blocked_reasons.get("event") == 1


def test_direction_only_blocks_wrong_bias():
    r = run_group([_s(bias_ok=False), _s(bias_ok=True)], "direction_only")
    assert r.executed == 1
    assert r.blocked_reasons.get("direction") == 1


def test_joint_blocks_both():
    r = run_group(
        [_s(event_blocked=True, bias_ok=True),
         _s(event_blocked=False, bias_ok=False),
         _s(event_blocked=False, bias_ok=True)],
        "joint",
    )
    assert r.executed == 1
    assert r.blocked == 2


def test_compare_four_groups_and_value():
    signals = [
        _s(2.0, event_blocked=True, bias_ok=True),   # 被事件攔，若成交賺 2
        _s(-1.0, event_blocked=False, bias_ok=False),  # 被方向攔，若成交虧 1
        _s(3.0, event_blocked=False, bias_ok=True),  # 放行，賺 3
    ]
    g = compare_four_groups(signals)
    assert g["original"].net_pnl == 4.0   # 2 - 1 + 3
    assert g["joint"].net_pnl == 3.0      # 只有第三條放行
    assert g["event_only"].net_pnl == 2.0  # 攔第一條(+2被攔)，放行第2(-1)、第3(+3)
    # 聯合相對僅事件的差異 = 方向過濾攔下了第二條(-1) → -2 - 3 = 3 - 2 = 1
    assert joint_vs_event_only_value(g["joint"], g["event_only"]) == 1.0


def test_joint_value_attribute_to_direction():
    """聯合的額外價值應能歸因到方向過濾。"""
    sig = [
        _s(5.0, event_blocked=True),   # 僅事件攔，方向放
        _s(5.0, event_blocked=False, bias_ok=False),  # 僅事件放行但方向攔
    ]
    g = compare_four_groups(sig)
    # event_only 攔第一條、放第二條 → +5
    # joint 攔兩條 → 0
    assert g["event_only"].net_pnl == 5.0
    assert g["joint"].net_pnl == 0.0
    assert joint_vs_event_only_value(g["joint"], g["event_only"]) == -5.0


def test_partition_violation_detects_cross_symbol():
    """T33：同一事件組跨品種 = 分割槽洩漏。"""
    sig = [
        Signal(ts=T0, symbol="XAUUSD", side=1, event_blocked=False, bias_ok=True,
               pnl=1.0, event_group_id="g1"),
        Signal(ts=T0, symbol="EURUSD", side=1, event_blocked=False, bias_ok=True,
               pnl=1.0, event_group_id="g1"),
    ]
    problems = partition_violations(sig)
    assert len(problems) == 1
    assert "g1" in problems[0]


def test_partition_split_groups_by_event():
    """T33：同一事件組歸入同一分割槽，無組的單獨存放。"""
    sig = [
        Signal(ts=T0, symbol="XAUUSD", side=1, event_blocked=False, bias_ok=True,
               pnl=1.0, event_group_id="g1"),
        Signal(ts=T0, symbol="XAUUSD", side=-1, event_blocked=False, bias_ok=True,
               pnl=-1.0, event_group_id="g1"),
        Signal(ts=T0, symbol="XAUUSD", side=1, event_blocked=False, bias_ok=True,
               pnl=2.0),  # 無 group
    ]
    parts = split_into_partitions(sig)
    assert len(parts["g1"]) == 2
    assert len(parts["_ungrouped"]) == 1