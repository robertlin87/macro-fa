"""回測對比（Phase 4 W4）：四組策略的離線評估邏輯。

四組：原策略(original)、僅事件(event_only)、僅方向(direction_only)、聯合(joint)。
純函式，離線可測；輸入是同一批訊號的模擬結果，不觸網、不涉及真實交易。

紀律：
  - 僅方向是隔離研究組，不作為線上繞開暫停的開關；
  - 同事件全部相鄰時點同品種進同一分割槽，避免重複樣本誇大可信度。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Signal:
    """一條原始訊號。"""

    ts: datetime
    symbol: str
    side: int            # 1 多 / -1 空
    event_blocked: bool  # 該時刻事件規則是否暫停（來自服務端），決定「僅事件」能否放行
    bias_ok: bool        # 該時刻方向是否有效且同向（決定「僅方向/聯合」能否放行）
    pnl: float           # 這條訊號若成交的淨結果（模擬口徑已含點差/滑點/費用）
    event_group_id: str = ""  # 事件分割槽標識：同一事件的全部相鄰時點同分割槽（T33）



def partition_violations(signals: list[Signal]) -> list[str]:
    """T33：同一 event_group 只允許一個分割槽樣本，檢查是否跨分割槽重複放樣。

    返回違規描述；空 = 無分割槽洩漏（同一組訊號裡不該出現「同一 event_group 卻不同符號/被拆散」）。
    實際「相鄰時點同分割槽」由呼叫方在上游聚合，這裡校驗的是：給定時點序列，同組內
    不能把同一事件組的訊號分到不同的評測分割槽。
    """
    # 簡化校驗：event_group_id 相同的訊號必須 symbol 相同（跨品種錯配是分割槽洩漏）
    seen: dict[str, str] = {}
    problems: list[str] = []
    for s in signals:
        if not s.event_group_id:
            continue
        if s.event_group_id in seen and seen[s.event_group_id] != s.symbol:
            problems.append(
                f"event_group '{s.event_group_id}' 跨品種："
                f"{seen[s.event_group_id]} vs {s.symbol}"
            )
        else:
            seen[s.event_group_id] = s.symbol
    return problems


def split_into_partitions(signals: list[Signal]) -> dict[str, list[Signal]]:
    """按 event_group_id 分割槽（T33）。無 group 的歸入單獨 '_ungrouped' 分割槽。"""
    parts: dict[str, list[Signal]] = {}
    for s in signals:
        key = s.event_group_id or "_ungrouped"
        parts.setdefault(key, []).append(s)
    return parts


@dataclass
class StrategyResult:
    executed: int = 0
    net_pnl: float = 0.0
    blocked: int = 0
    blocked_reasons: dict = field(default_factory=dict)


def run_group(signals: list[Signal], mode: str) -> StrategyResult:
    """對一批訊號按某模式結算。mode ∈ original/event_only/direction_only/joint。"""
    res = StrategyResult()
    for s in signals:
        allowed = True
        reason = None
        if mode == "event_only":
            if s.event_blocked:
                allowed = False
                reason = "event"
        elif mode == "direction_only":
            if not s.bias_ok:
                allowed = False
                reason = "direction"
        elif mode == "joint":
            if s.event_blocked:
                allowed = False
                reason = "event"
            elif not s.bias_ok:
                allowed = False
                reason = "direction"
        # original：全部放行

        if allowed:
            res.executed += 1
            res.net_pnl += s.pnl
        else:
            res.blocked += 1
            if reason:
                res.blocked_reasons[reason] = res.blocked_reasons.get(reason, 0) + 1
    return res


def compare_four_groups(signals: list[Signal]) -> dict[str, StrategyResult]:
    """四組對比，返回 {mode: StrategyResult}。"""
    return {
        "original": run_group(signals, "original"),
        "event_only": run_group(signals, "event_only"),
        "direction_only": run_group(signals, "direction_only"),
        "joint": run_group(signals, "joint"),
    }


def joint_vs_event_only_value(joint: StrategyResult, event_only: StrategyResult) -> float:
    """聯合相對僅事件的樣本外增益：收益改善裡來自「方向過濾」的部分。

    若兩者淨收益相等，說明方向過濾沒有增量價值（改善全來自事件暫停）。
    """
    return joint.net_pnl - event_only.net_pnl