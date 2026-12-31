"""品種級風險暫停計算（Phase 4 W2）：純函式，離線可測。

把一組事件 + 當前時刻，換算成交易端需要的風險等級與暫停資訊。
嚴格延續「行情不參與」：風險只由事件的 tier/時間決定，與價格漲跌無關。

分級（需求書 §3.1）：
  risk 3：S 級釋出前後各 60 分鐘          → reason event_tier_s
  risk 2：A 級釋出前後各 30 分鐘          → reason event_tier_a
  risk 2：重大突發首次確認後 30 分鐘       → reason news_high
  risk 1：未來 2 小時內有尚未進入視窗的相關重要釋出 → reason event_soon
  risk 0：無命中（不表示市場無風險）

紀律：
  - 多原因同時命中要保留所有原因並去重（不是 if/elif 互斥丟原因）；
  - allow_new_entries == (risk < 2)，等價於 block_reasons 為空；
  - news_recent 只反映「重大新聞保護期」，不跟 S/A 級釋出視窗混；
  - 視窗左閉右開 [start, end)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# 各等級視窗寬度（秒）
S_WINDOW_S = 60 * 60          # S 級前後各 60 分鐘
A_WINDOW_S = 30 * 60          # A 級前後各 30 分鐘
NEWS_HOLD_S = 30 * 60         # 突發首次確認後 30 分鐘
SOON_HORIZON_S = 2 * 60 * 60  # 未來 2 小時


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@dataclass
class PauseEvent:
    """一個可能引起暫停的事件（釋出或突發）。"""

    event_id: str
    name: str = ""
    region: str = ""
    tier: str = ""                     # "S" / "A"（突發 tier 為空）
    kind: str = "release"              # release / news
    scheduled_at: datetime | None = None
    released_at: datetime | None = None   # 已公佈的實際時間；未公佈為 None
    cancelled: bool = False            # 改期/取消後作廢；不計入風險


@dataclass
class RiskAssessment:
    risk: int = 0
    risk_reasons: list[str] = field(default_factory=list)
    block_reasons: list[str] = field(default_factory=list)
    block_until_utc: datetime | None = None
    next_block_utc: datetime | None = None
    next_event_utc: datetime | None = None
    next_event_name: str | None = None
    news_recent: bool = False

    @property
    def allow_new_entries(self) -> bool:
        return self.risk < 2


def _block_window(e: PauseEvent) -> tuple[datetime, datetime | None] | None:
    """返回該事件當前生效的暫停視窗 [start, end)；不在視窗內返回 None。

    - 取消/改期作廢（cancelled）→ 無視窗；
    - 釋出事件：視窗 = [scheduled ± tier 寬度]，已公佈用 released_at 對齊基準；
    - 突發：視窗 = [confirmed_at, confirmed_at + hold]，未確認無視窗；
    - 已到計劃時刻但結果未確認：保持暫停，end 為 None（未知終點）。
    """
    if e.cancelled:
        return None
    if e.kind == "news":
        base = e.released_at or e.scheduled_at
        if base is None:
            return None
        return (_utc(base), _utc(base) + timedelta(seconds=NEWS_HOLD_S))

    if e.scheduled_at is None:
        return None
    sched = _utc(e.scheduled_at)
    width = S_WINDOW_S if e.tier == "S" else A_WINDOW_S
    start = sched - timedelta(seconds=width)
    if e.released_at is not None:
        end = _utc(e.released_at) + timedelta(seconds=width)
    else:
        end = None  # 到點未確認：保持暫停，終點未知
    return (start, end)


def _in_window(now: datetime, start: datetime, end: datetime | None) -> bool:
    n = _utc(now)
    if n < start:
        return False
    if end is None:
        return True
    return n < end


def compute_risk(
    events: list[PauseEvent],
    now: datetime,
    *,
    s_window_s: int = S_WINDOW_S,
    a_window_s: int = A_WINDOW_S,
    news_hold_s: int = NEWS_HOLD_S,
    soon_horizon_s: int = SOON_HORIZON_S,
) -> RiskAssessment:
    """彙總一組事件的風險。多原因疊加、保留所有當前原因並去重。"""
    n = _utc(now)
    ass = RiskAssessment()

    hit_s = hit_a = hit_news = False   # 正在視窗內命中的三類
    soon = False

    for e in events:
        win = _block_window(e)
        if win is None:
            continue
        start, end = win
        if _in_window(n, start, end):
            if e.kind == "news":
                hit_news = True
            elif e.tier == "S":
                hit_s = True
            elif e.tier == "A":
                hit_a = True
        else:
            # 未來 2 小時內要釋出（僅 S/A 釋出觸發 soon，突發不產生 soon 預告）
            if e.kind == "release" and n < start and (start - n) <= timedelta(seconds=soon_horizon_s):
                soon = True

    # 風險等級：S > A/news > soon
    if hit_s:
        ass.risk = 3
    elif hit_a or hit_news:
        ass.risk = 2
    elif soon:
        ass.risk = 1
    else:
        ass.risk = 0

    # 多原因合併（去重）
    if hit_s:
        ass.risk_reasons.append("event_tier_s")
        ass.block_reasons.append("event_tier_s")
    if hit_a:
        ass.risk_reasons.append("event_tier_a")
        ass.block_reasons.append("event_tier_a")
    if hit_news:
        ass.risk_reasons.append("news_high")
        ass.block_reasons.append("news_high")
    if soon and not hit_s and not hit_a and not hit_news:
        ass.risk_reasons.append("event_soon")  # soon 只在無 block 命中時作為唯一 reason

    # news_recent 只跟重大新聞保護期掛鉤，不跟 S/A 釋出視窗混
    ass.news_recent = hit_news

    ass.block_until_utc = _compute_block_until(events, n)
    ass.next_block_utc = _next_block_start(events, n)
    ass.next_event_utc, ass.next_event_name = _next_release(events, n)
    return ass


def _compute_block_until(events: list[PauseEvent], now: datetime) -> datetime | None:
    """當前連續暫停區間的終點（合併重疊/相接視窗）。"""
    active: list[tuple[datetime, datetime | None]] = []
    for e in events:
        win = _block_window(e)
        if win is None:
            continue
        start, end = win
        if _in_window(now, start, end):
            active.append((start, end))
    if not active:
        return None
    if any(end is None for _, end in active):
        return None  # 有未確認視窗，終點未知
    return max(end for _, end in active)  # type: ignore[type-var]


def _next_block_start(events: list[PauseEvent], now: datetime) -> datetime | None:
    """下一獨立暫停視窗的起點：尚未開始且 start 晚於 now 的最小 start。

    只考慮會真正 block 的事件（S/A 釋出 + 已確認突發）。
    """
    n = _utc(now)
    candidates: list[datetime] = []
    for e in events:
        win = _block_window(e)
        if win is None:
            continue
        start, end = win
        if end is None and start <= n:
            continue  # 已在生效且未確認的視窗，其「下一」起點不在未來
        if start > n:
            candidates.append(start)
    return min(candidates) if candidates else None


def _next_release(events: list[PauseEvent], now: datetime) -> tuple[datetime | None, str | None]:
    """下一相關釋出：scheduled_at 晚於 now 且最近的、未取消的釋出事件。"""
    n = _utc(now)
    upcoming = [e for e in events
                if e.kind == "release" and not e.cancelled
                and e.scheduled_at and _utc(e.scheduled_at) > n]
    if not upcoming:
        return None, None
    nxt = min(upcoming, key=lambda e: _utc(e.scheduled_at))  # type: ignore
    return _utc(nxt.scheduled_at), nxt.name or nxt.event_id