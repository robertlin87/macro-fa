"""後臺排程編排（Phase 3 M3）：把 checks 決策串成一次巡檢流程。

不引入 APScheduler 常駐程序（按需求書：先跑最小排程、無外部客戶暫不常駐），
只提供可測試的一次巡檢函式；將來要常駐時用這個函式作為每次 tick 的入口即可。

一次巡檢（run_tick）：
  1) 對每個品種取當前方向有效性 + 是否有高於閾的新事實；
  2) 呼叫 check_recompute_needed 決定是 skip/coalesced/enqueue/failed；
  3) 決定 enqueue 時，把關鍵事實版本確認進 PG（service.recompute.enqueue_for_symbol）；
  4) 記錄本次檢查（monitor_checks）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from macro_fa.monitoring.checks import check_recompute_needed
from macro_fa.service import publication, publish
from macro_fa.storage import event_repo


@dataclass
class TickResult:
    symbol: str
    decision: str
    reason_codes: list[str] = field(default_factory=list)
    enqueued: bool = False
    error: str | None = None


def run_tick(
    symbol: str,
    *,
    has_new_fact: bool,
    current_valid: bool,
    rule_version: str,
    events: list | None = None,
    lane: str = "prod",
    source_name: str = "unknown",
    now: datetime | None = None,
    store: publication.PublicationStore | None = None,
) -> TickResult:
    """一次巡檢。返回決策與是否已排隊重算。行情不參與，只憑事實與有效性。

    events 為 EconomicEvent 列表（關鍵事實版本），enqueue 時隨確認事務落庫。
    """
    now = now or datetime.now(timezone.utc)
    store = store or publication.PublicationStore()

    outcome = check_recompute_needed(
        has_new_fact=has_new_fact,
        current_valid=current_valid,
        current_now=now,
    )

    res = TickResult(symbol=symbol, decision=outcome.decision,
                     reason_codes=outcome.reason_codes)

    if outcome.decision == "enqueue":
        try:
            publish.confirm_required_versions(
                symbol, events or [], rule_version=rule_version,
                lane=lane, source_name=source_name,
            )
            res.enqueued = True
        except publish.PublicationError as e:
            res.error = str(e)

    # 記錄檢查（PG 不可用則靜默失敗，不影響巡檢）
    event_repo.record_check(
        symbol=symbol, trigger_type="scheduled", decision=outcome.decision,
        reason_codes=outcome.reason_codes, task_id=None,
        next_check_at=outcome.next_check_at,
    )
    return res


def pre_release_check(
    *,
    last_analysis_at: datetime,
    scheduled_at: datetime,
    now: datetime,
    age_threshold_s: int = 5400,   # 90 分鐘
    pre_release_lead_s: int = 2700,  # 45 分鐘
) -> str:
    """釋出前準備檢查（需求書 4.3，45/90 分鐘為對照引數，非生產固定值）。

    返回 skip / prepare / cooldown：
    - 距釋出 > 45 分鐘 → skip（未進入準備視窗）
    - 距釋出 <= 45 分鐘，且上一份分析已超過 90 分鐘 → prepare
    - 距釋出 <= 45 分鐘，但上一份還很新 → cooldown（不重複）
    """
    to_release = (scheduled_at - now).total_seconds()
    if to_release > pre_release_lead_s:
        return "skip"
    age = (now - last_analysis_at).total_seconds()
    if age > age_threshold_s:
        return "prepare"
    return "cooldown"