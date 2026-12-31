"""事件/覆蓋/檢查的 PG 倉儲（Phase 3 M4）。

沿用 repo.py 的容錯約定：PG 不可用或寫入失敗返回 None，不阻斷主流程；
離線測試注入隔離 DSN 或不設 PG_DSN。所有函式冪等（ON CONFLICT DO NOTHING）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import psycopg

from macro_fa.models import EconomicEvent


def _dsn() -> str | None:
    return os.getenv("PG_DSN") or None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def upsert_event(e: EconomicEvent, source_name: str) -> bool:
    """寫入一個事件版本（等冪：同 event_id+revision_id 不重複）。返回是否成功。"""
    dsn = _dsn()
    if not dsn:
        return False
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute(
                """INSERT INTO event_versions
                   (event_id, revision_id, release_id, region, indicator, period,
                    basis, adjustment, unit, scheduled_at, released_at, first_seen_at,
                    forecast, forecast_observed_at, actual, previous, previous_revised,
                    source, source_ref, supersedes, tier)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (event_id, revision_id) DO NOTHING""",
                (
                    e.event_id, e.revision_id, e.release_id, e.region, e.indicator,
                    e.period, e.basis, e.adjustment, e.unit,
                    e.scheduled_at, e.released_at, e.first_seen_at,
                    e.forecast, e.forecast_observed_at, e.actual, e.previous,
                    e.previous_revised, source_name, e.source_ref, None, e.tier,
                ),
            )
        return True
    except Exception:  # noqa: BLE001 — 儲存故障不阻斷
        return False


def link_symbol_event(
    *, event_id: str, symbol: str, relevance: str, reason: str,
    evidence_ref: str = "", rule_version: str,
) -> bool:
    """記錄一條事件×品種評級關係（等冪）。"""
    dsn = _dsn()
    if not dsn:
        return False
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute(
                """INSERT INTO symbol_events
                   (event_id, symbol, relevance, reason, evidence_ref, rule_version, assessed_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (event_id, symbol, rule_version) DO NOTHING""",
                (event_id, symbol, relevance, reason, evidence_ref, rule_version, _now()),
            )
        return True
    except Exception:  # noqa: BLE001
        return False


def record_check(
    *, symbol: str, trigger_type: str, decision: str,
    reason_codes: list[str], evidence_ref: str = "", task_id: str | None = None,
    next_check_at: datetime | None = None,
) -> bool:
    """記錄一次監測檢查決定（monitor_checks）。"""
    dsn = _dsn()
    if not dsn:
        return False
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute(
                """INSERT INTO monitor_checks
                   (symbol, trigger_type, decision, reason_codes, evidence_ref, task_id, next_check_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (symbol, trigger_type, decision,
                 json.dumps(reason_codes), evidence_ref, task_id, next_check_at),
            )
        return True
    except Exception:  # noqa: BLE001
        return False


def record_coverage(*, run_id: str, event_id: str, symbol: str, covered: bool) -> bool:
    """記錄某次執行的覆蓋面（關鍵事實是否真的進入送模文字）。等冪。"""
    dsn = _dsn()
    if not dsn:
        return False
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute(
                """INSERT INTO analysis_coverage (run_id, event_id, symbol, covered)
                   VALUES (%s,%s,%s,%s)
                   ON CONFLICT (run_id, event_id, symbol) DO NOTHING""",
                (run_id, event_id, symbol, covered),
            )
        return True
    except Exception:  # noqa: BLE001
        return False


def source_authorized(name: str) -> bool:
    """查詢來源是否登記為已授權（預設 False）。"""
    dsn = _dsn()
    if not dsn:
        return False
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            row = conn.execute(
                "SELECT authorized FROM event_sources WHERE name = %s", (name,)
            ).fetchone()
            return bool(row[0]) if row else False
    except Exception:  # noqa: BLE001
        return False