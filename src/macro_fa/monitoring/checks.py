"""後臺檢查決策（Phase 3 M3）：觸發/重算判斷的純函式，與排程器分離。

排程器（scheduler）只負責按時間/事件觸發，檢查與決策在這裡獨立可測。
每個檢查返回六選一決策：skip / investigate / enqueue / coalesced / failed。

本期只落決策純函式，不接 APScheduler 常駐程序（無外部客戶，可後續按需加）。
行情一律不參與觸發（延續 V1.15+ 排除行情規則）；來源新鮮度檢查按
PubLicationStore / 記憶體態判斷，不依賴 DB。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# 檢查決策
DECISIONS = ("skip", "investigate", "enqueue", "coalesced", "failed")


@dataclass
class CheckOutcome:
    decision: str  # skip / investigate / enqueue / coalesced / failed
    reason_codes: list[str] = field(default_factory=list)  # no_new_evidence / duplicate_fact / ...
    evidence_ref: str = ""
    next_check_at: datetime | None = None


@dataclass
class FeedState:
    """來源健康快照（記憶體態，無需 DB）。"""

    source: str
    last_success: datetime | None = None
    healthy: bool = True


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def check_new_fact(last_run: datetime | None, now: datetime) -> CheckOutcome:
    """P2-T03：巡檢時是否有新事實。無新增 → skip（no_new_evidence）。"""
    if last_run is None:
        return CheckOutcome("enqueue", ["first_run"])
    return CheckOutcome("skip", ["no_new_evidence"], next_check_at=now + timedelta(minutes=5))


def check_duplicate_fact(existing_fact_ids: set[str], incoming_fact_id: str) -> CheckOutcome:
    """P2-T03：同事實轉載 → duplicate_fact，不重算。"""
    if incoming_fact_id in existing_fact_ids:
        return CheckOutcome("skip", ["duplicate_fact"])
    return CheckOutcome("enqueue", ["new_fact"])


def check_source_failure(feed: FeedState) -> CheckOutcome:
    """P2-T03：來源抓取失敗 → failed，但不重新整理分析時間。"""
    if not feed.healthy:
        return CheckOutcome("failed", ["source_unavailable"])
    return CheckOutcome("skip", ["source_ok"])


def check_expiry_refresh(
    timestamp: datetime,
    valid_until: datetime,
    *,
    fallback_refresh_s: int = 14400,
    refresh_lead_s: int = 600,
    now: datetime | None = None,
) -> CheckOutcome:
    """P2-T04：到期重新整理時機 = min(timestamp + fallback, valid_until - lead)。

    11:00 生成、15:00 到期 → 14:50 安排重新整理；到期後 precise 失效由有效性判斷接管。
    """
    now = _utc(now) or datetime.now(timezone.utc)
    t = _utc(timestamp)
    vu = _utc(valid_until)
    if t is None or vu is None:
        return CheckOutcome("failed", ["bad_clock"])
    refresh_at = min(
        t + timedelta(seconds=fallback_refresh_s),
        vu - timedelta(seconds=refresh_lead_s),
    )
    if now >= vu:
        return CheckOutcome("enqueue", ["expired"])
    if now >= refresh_at:
        return CheckOutcome("enqueue", ["refresh_due"], next_check_at=refresh_at)
    return CheckOutcome("skip", ["not_due"], next_check_at=refresh_at)


def check_recompute_needed(
    *,
    has_new_fact: bool,
    current_valid: bool,
    current_now: datetime,
) -> CheckOutcome:
    """組合判斷：有新事實且當前方向已失效/需覆蓋 → enqueue；否則 coalesced/skip。"""
    if has_new_fact and not current_valid:
        return CheckOutcome("enqueue", ["new_fact", "current_invalid"])
    if has_new_fact:
        return CheckOutcome("enqueue", ["new_fact"])
    if not current_valid:
        return CheckOutcome("enqueue", ["expired"])
    return CheckOutcome("coalesced", ["no_change"])