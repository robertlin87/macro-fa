"""釋出狀態核心單測（M5 方向連續性 + 改向依據）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.service.state import (
    PublishedBias,
    is_unattributed_flip,
    to_public_bias,
    update_continuity,
)

T0 = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


def _pub(bias, available_at, valid_until=None, change_reasons=None, trigger=None):
    return PublishedBias(
        symbol="XAUUSD", bias=bias, available_at=available_at,
        valid_until=valid_until or (available_at + timedelta(hours=4)),
        change_reason_codes=change_reasons or [],
        trigger_codes=trigger or [],
    )


def test_to_public_bias_mapping():
    assert to_public_bias("strong_bullish") == "bullish"
    assert to_public_bias("bullish") == "bullish"
    assert to_public_bias("neutral") == "neutral"
    assert to_public_bias("bearish") == "bearish"
    assert to_public_bias("strong_bearish") == "bearish"


def test_first_publication_starts_continuity():
    h: list[PublishedBias] = []
    p = _pub("bullish", T0)
    update_continuity(h, p)
    assert p.bias_since == T0
    assert p.raw_bias_since == T0


def test_same_direction_does_not_reset():
    """P2-T16：連續同向重新整理不重置起點。"""
    h: list[PublishedBias] = []
    p1 = _pub("bullish", T0)
    update_continuity(h, p1)
    h.append(p1)
    p2 = _pub("bullish", T0 + timedelta(hours=1), valid_until=T0 + timedelta(hours=4))
    update_continuity(h, p2)
    assert p2.bias_since == T0
    assert p2.raw_bias_since == T0


def test_strong_to_normal_resets_raw_only():
    """P2-T16：強多變普通偏多隻重置五檔起點，公開三檔起點不變。"""
    h: list[PublishedBias] = []
    p1 = _pub("strong_bullish", T0)
    update_continuity(h, p1)
    h.append(p1)
    p2 = _pub("bullish", T0 + timedelta(hours=1), valid_until=T0 + timedelta(hours=4))
    update_continuity(h, p2)
    assert p2.bias_since == T0  # 公開三檔仍 bullish
    assert p2.raw_bias_since == p2.available_at  # 五檔起點重置


def test_enter_neutral_resets_both():
    """P2-T16：進出中性重置兩者。"""
    h: list[PublishedBias] = []
    p1 = _pub("bullish", T0)
    update_continuity(h, p1)
    h.append(p1)
    p2 = _pub("neutral", T0 + timedelta(hours=1), valid_until=T0 + timedelta(hours=4))
    update_continuity(h, p2)
    assert p2.bias_since == p2.available_at
    assert p2.raw_bias_since == p2.available_at


def test_gap_resets_continuity():
    """P2-T17：斷檔（新發布晚於舊 valid_until）重置起點。"""
    h: list[PublishedBias] = []
    p1 = _pub("bullish", T0, valid_until=T0 + timedelta(hours=2))
    update_continuity(h, p1)
    h.append(p1)
    late = T0 + timedelta(hours=5)  # 超過了 4h（valid_until）
    p2 = _pub("bullish", late)
    update_continuity(h, p2)
    assert p2.bias_since == late
    assert p2.raw_bias_since == late


def test_seamless_handoff_keeps_continuity():
    """P2-T17：恰在 valid_until 無縫銜接，連續。"""
    h: list[PublishedBias] = []
    p1 = _pub("bullish", T0, valid_until=T0 + timedelta(hours=4))
    update_continuity(h, p1)
    h.append(p1)
    seamless = T0 + timedelta(hours=4)  # == valid_until
    p2 = _pub("bullish", seamless, change_reasons=["new_fact"])
    update_continuity(h, p2)
    assert p2.bias_since == T0  # 無縫，延續


def test_unattributed_flip_needs_review():
    """P2-T18：同證據無依據翻向 → 待複核。"""
    prev = _pub("bullish", T0, change_reasons=["new_fact"])
    new = _pub("bearish", T0 + timedelta(hours=1))  # 無改向依據
    assert is_unattributed_flip(prev, new) is True


def test_attributed_flip_ok():
    prev = _pub("bullish", T0)
    new = _pub("bearish", T0 + timedelta(hours=1), change_reasons=["forecast_revision"])
    assert is_unattributed_flip(prev, new) is False


def test_same_direction_not_flip():
    prev = _pub("bullish", T0)
    new = _pub("strong_bullish", T0 + timedelta(hours=1))
    assert is_unattributed_flip(prev, new) is False  # 公開三檔未變