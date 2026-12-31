"""一致讀（Phase 4 W1）：把當前指標 + 事件狀態合成一次 bias 響應。

只讀業務庫（publication_history / symbol_state），絕不觸網、絕不調模型、絕不觸發分析。
所有資料在此合成，供 HTTP 層直接返回。
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import psycopg

from macro_fa.events.risk import PauseEvent, RiskAssessment, compute_risk
from macro_fa.service.state import to_public_bias

STALE_REASONS = (
    "expired",
    "event_not_covered",
    "release_unconfirmed",
    "required_input_invalid",
    "coverage_gap",
)


def _dsn() -> str | None:
    return os.getenv("PG_DSN") or None


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _load_latest_publication(symbol: str):
    """讀取最新一次釋出（含方向、時間、起止），可能返回 None（從未釋出）。"""
    dsn = _dsn()
    if not dsn:
        raise RuntimeError("PG_DSN 未配置")
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        row = conn.execute(
            """SELECT run_id, bias, timestamp, available_at, valid_until,
                      bias_since, trigger_codes, change_reason_codes, payload
               FROM publication_history
               WHERE symbol=%s ORDER BY pub_seq DESC LIMIT 1""",
            (symbol,),
        ).fetchone()
        return row


def _covered_event_ids(run_id: str, event_ids: list[str]) -> set[str]:
    """查 analysis_coverage：本次執行到底覆蓋了哪些 event_id。"""
    dsn = _dsn()
    if not dsn:
        return set()
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            rows = conn.execute(
                "SELECT event_id FROM analysis_coverage WHERE run_id=%s AND covered=TRUE",
                (run_id,),
            ).fetchall()
        return {r[0] for r in rows}
    except Exception:  # noqa: BLE001
        return set()


def _load_events(symbol: str) -> list[PauseEvent]:
    dsn = _dsn()
    if not dsn:
        return []
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        rows = conn.execute(
            """SELECT ev.event_id, ev.indicator, ev.region, ev.tier,
                      ev.scheduled_at, ev.released_at, se.relevance
               FROM event_versions ev
               JOIN (
                   SELECT event_id, MAX(revision_id) AS latest
                   FROM event_versions GROUP BY event_id
               ) latest ON ev.event_id = latest.event_id
                     AND ev.revision_id = latest.latest
               JOIN symbol_events se ON se.event_id = ev.event_id
               WHERE se.symbol=%s
               ORDER BY ev.scheduled_at""",
            (symbol,),
        ).fetchall()
    events: list[PauseEvent] = []
    for r in rows:
        events.append(PauseEvent(
            event_id=r[0], name=r[1], region=r[2], tier=r[3] or "",
            kind="release",
            scheduled_at=_utc(r[4]) if r[4] else None,
            released_at=_utc(r[5]) if r[5] else None,
        ))
    return events


def build_detail_payload(symbol: str, *, now: datetime | None = None) -> dict:
    """組裝 detail=full 的詳情增量（在同一一致讀上追加，不重複觸網）。"""
    now = _utc(now or datetime.now(timezone.utc))
    dsn = _dsn()
    drivers: list[dict] = []
    opposing: list[dict] = []
    chain: list[str] = []
    assumptions: list[str] = []
    risk7d: list[dict] = []

    if dsn:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            row = conn.execute(
                """SELECT payload FROM publication_history
                   WHERE symbol=%s ORDER BY pub_seq DESC LIMIT 1""",
                (symbol,),
            ).fetchone()
        if row and row[0]:
            p = row[0]
            drivers = p.get("key_drivers", [])
            opposing = p.get("opposing_factors", [])
            chain = p.get("reasoning_chain", [])
            assumptions = p.get("key_assumptions", [])
            risk7d = p.get("risk_events_next_7d", [])

    events = _load_events(symbol)
    elist = build_event_list(events, now)
    return {
        "key_drivers": drivers,
        "opposing_factors": opposing,
        "reasoning_chain": chain,
        "key_assumptions": assumptions,
        "risk_events_next_7d": risk7d,
        "events": elist["events"],
        "events_truncated": elist["events_truncated"],
        "news_detail": [],
        "last_check": None,
        "watch_summary": None,
        "watch_items": None,
    }


def build_event_list(
    events: list[PauseEvent],
    now: datetime,
    *,
    horizon_hours: int = 24,
    max_items: int = 100,
) -> dict:
    """組裝 detail 的 events 陣列（P2-T07）：未來 horizon 內 S/A 項 + 保護期內/逾期未確認。

    - minutes = floor((事件時刻 - now) / 60s)，公佈後 1 秒為 -1；
    - 按時間、等級、id 排序；超過 max_items 截斷並標 events_truncated；
    - 風險計算必須用完整集合，不從可見陣列倒推。
    """
    n = _utc(now)
    items: list[dict] = []
    for e in events:
        moment = e.released_at or e.scheduled_at
        if moment is None:
            continue
        moment = _utc(moment)
        diff = (moment - n).total_seconds()
        # 過濾：只保留「未來 horizon 內」「保護期內(-window 內未結束)」「逾期未確認」
        if diff > horizon_hours * 3600:
            continue              # 超 horizon，不展示
        if diff < -3600:
            continue              # 已結束超過 1h，不展示
        minutes = int(diff // 60)
        items.append({
            "event_id": e.event_id,
            "revision_id": "initial",
            "name": e.name,
            "region": e.region,
            "tier": e.tier,
            "status": "released" if e.released_at else "scheduled",
            "scheduled_at": e.scheduled_at,
            "released_at": e.released_at,
            "minutes": minutes,
        })

    # 排序：時間升序，同刻按 tier（S 優先），再按 id 穩定
    items.sort(key=lambda x: (
        x["scheduled_at"] or x["released_at"],
        {"S": 0, "A": 1}.get(x["tier"], 2),
        x["event_id"],
    ))
    truncated = len(items) > max_items
    return {"events": items[:max_items], "events_truncated": truncated}


def feed_available() -> bool:
    """P2-T13：必需事件源是否可用。

    簡化判定：feed_health 表中任一來源 last_success 距今不過期（預設 < 30 分鐘），
    或表為空（尚未接入健康監測，視為可用、不誤報）。無可判定即 True（不阻塞）。
    """
    dsn = _dsn()
    if not dsn:
        return True
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            rows = conn.execute(
                "SELECT last_success FROM feed_health WHERE healthy=TRUE"
            ).fetchall()
        if not rows:
            return True
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        return any(r[0] and _utc(r[0]) >= cutoff for r in rows)
    except Exception:  # noqa: BLE001
        return True


def build_bias_payload(symbol: str, *, now: datetime | None = None) -> dict:
    """組裝一次 bias 響應所需的全部資料（不含 HTTP 層欄位）。"""
    now = _utc(now or datetime.now(timezone.utc))
    p = _load_latest_publication(symbol)

    if p is None:
        # 從未成功釋出 → 呼叫方據此返回 503 analysis_unavailable
        return {"available": False, "symbol": symbol}

    run_id, bias5, timestamp, available_at, valid_until, bias_since, _, _, payload = p
    public_bias = to_public_bias(bias5)

    # 風險分級（事件狀態）；events 也用於 stale 的 event_not_covered 判定
    events = _load_events(symbol)
    risk: RiskAssessment = compute_risk(events, now)

    # stale 判定
    stale_reasons: list[str] = []
    if _utc(valid_until) <= now:
        stale_reasons.append("expired")

    # event_not_covered：存在高等級事件但本次分析未覆蓋它（coverage 表查不到）
    high_event_ids = [e.event_id for e in events if e.tier in ("S", "A")]
    if high_event_ids:
        covered_ids = _covered_event_ids(run_id, high_event_ids)
        if not set(high_event_ids).issubset(covered_ids):
            stale_reasons.append("event_not_covered")

    # release_unconfirmed：有事件已到計劃時刻但未公佈，則本次分析建立在不完整輸入上
    if any(e.scheduled_at and _utc(e.scheduled_at) <= now and e.released_at is None
           for e in events):
        stale_reasons.append("release_unconfirmed")

    age_min = int((now - _utc(timestamp)).total_seconds() // 60)
    if age_min < 0:
        stale_reasons.append("required_input_invalid")  # 時鐘故障按輸入無效對待

    return {
        "available": True,
        "symbol": symbol,
        "analysis_id": str(run_id),
        "bias": public_bias,
        "confidence": int((payload or {}).get("confidence", 0)),
        "dominant_factor": (payload or {}).get("dominant_factor", ""),
        "timestamp": _utc(timestamp),
        "available_at": _utc(available_at),
        "valid_until": _utc(valid_until),
        "bias_since": _utc(bias_since) if bias_since else None,
        "analysis_age_min": age_min,
        "stale": bool(stale_reasons),
        "stale_reasons": stale_reasons,
        "risk": risk.risk,
        "risk_reasons": risk.risk_reasons,
        "news_recent": risk.news_recent,
        "block_reasons": risk.block_reasons,
        "block_until_utc": risk.block_until_utc,
        "next_block_utc": risk.next_block_utc,
        "next_event_utc": risk.next_event_utc,
        "next_event_name": risk.next_event_name,
        "checked_utc": now,
    }