"""重算編排（Phase 3 M4）：確認事實 → 領任務 → 調分析 → 釋出。

把三段事務串成一條可復現鏈路，供 monitoring/scheduler 或手動觸發使用。
分析呼叫走統一 analyze()（事務外），釋出走 service.publish。
"""

from __future__ import annotations

from datetime import datetime

from macro_fa.models import EconomicEvent
from macro_fa.service import publish


def enqueue_for_symbol(
    symbol: str,
    events: list[EconomicEvent],
    *,
    rule_version: str,
    lane: str = "prod",
    source_name: str = "unknown",
) -> bool:
    """確認事務：登記必需事實版本與品種關係 + 排隊一個待執行任務。"""
    return publish.confirm_required_versions(
        symbol, events, rule_version=rule_version, lane=lane, source_name=source_name
    )


def recompute(
    symbol: str,
    *,
    run_result: dict,
    lane: str = "prod",
    triggered_by: list[str] | None = None,
    change_reasons: list[str] | None = None,
    covered_event_ids: list[str] | None = None,
) -> bool:
    """執行 + 釋出：領租約 → （呼叫方已用 analyze() 算出 run_result）→ 釋出。

    run_result 由呼叫方在事務外 computed（保持「分析在事務外」紀律）；
    covered_event_ids 宣告哪些關鍵事實真的進入了本次分析（落 analysis_coverage）。
    """
    handle = publish.acquire_job(symbol, lane=lane)
    if handle is None:
        return False  # 無待執行任務

    return publish.publish_result(
        handle,
        run_id=run_result["run_id"],
        bias=run_result["bias"],
        as_of=run_result["as_of"],
        valid_until=run_result["valid_until"],
        trigger_codes=triggered_by,
        change_reason_codes=change_reasons,
        covered_event_ids=covered_event_ids,
    )