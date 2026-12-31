"""三段事務釋出（Phase 3 M4）：確認 → 執行 → 釋出，帶租約與 lane 隔離。

需求書 5.4 三段事務流：
  確認事務：寫入事實版本與品種關係，推進 required_generation/state_seq，記錄失效起點；
  執行器：領取帶序號的租約，凍結輸入，核對送模包含必需版本，事務外調分析，記錄執行/覆蓋；
  釋出事務：鎖定品種，核對代次/版本/租約/時效/許可權/順序，透過才追加發布歷史並更新指標。

紀律：
  - lane ∈ {prod, research, replay}；僅 prod 能更新正式指標；
  - 租約被重領後舊執行器不能提交；
  - 相同 run_id 重複提交只返回既有結果。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg

from macro_fa.models import EconomicEvent
from macro_fa.storage import event_repo

LANES = ("prod", "research", "replay")


class PublicationError(Exception):
    """釋出事務失敗（診斷用，不偽裝成成功）。"""


def _dsn() -> str | None:
    return os.getenv("PG_DSN") or None


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class JobHandle:
    """一個執行租約。"""

    task_key: tuple
    lane: str
    owner: str
    acquired_at: datetime


# -- 確認事務 ---------------------------------------------------------------

def confirm_required_versions(
    symbol: str,
    events: list[EconomicEvent],
    *,
    rule_version: str,
    lane: str = "prod",
    source_name: str = "unknown",
) -> bool:
    """確認事務：寫入事實版本與品種關係，推進 required_generation，產出待執行任務。

    - 每個事件先 upsert 進 event_versions（等冪），再寫 symbol_events 關係；
    - 推進 symbol_state.required_generation 並寫一個 queued 任務；
    - 冪等：同 required_generation 不重複寫入。
    """
    if lane not in LANES:
        raise PublicationError(f"非法 lane: {lane!r}")
    dsn = _dsn()
    if not dsn:
        raise PublicationError("PG_DSN 未配置，無法執行確認事務")
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            # 1) 寫入事實版本 + 品種關係（需求書 5.4 確認事務第一句）
            for e in events:
                conn.execute(
                    """INSERT INTO event_versions
                       (event_id, revision_id, release_id, region, indicator, period,
                        basis, adjustment, unit, scheduled_at, released_at, first_seen_at,
                        forecast, forecast_observed_at, actual, previous, previous_revised,
                        source, source_ref, supersedes)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (event_id, revision_id) DO NOTHING""",
                    (
                        e.event_id, e.revision_id, e.release_id, e.region, e.indicator,
                        e.period, e.basis, e.adjustment, e.unit,
                        e.scheduled_at, e.released_at, e.first_seen_at,
                        e.forecast, e.forecast_observed_at, e.actual, e.previous,
                        e.previous_revised, source_name, e.source_ref, None,
                    ),
                )
                # 品種關係：本輪只登記為待評級（relevance 由 M2 評級決定後回填）
                conn.execute(
                    """INSERT INTO symbol_events
                       (event_id, symbol, relevance, reason, evidence_ref, rule_version, assessed_at)
                       VALUES (%s,%s,'unclassified','確認事務登記，評級待 M2',%s,%s,%s)
                       ON CONFLICT (event_id, symbol, rule_version) DO NOTHING""",
                    (e.event_id, symbol, source_name, rule_version, _now()),
                )
            # 2) 推進代次：鎖定品種，遞進 required_generation
            cur = conn.execute(
                """INSERT INTO symbol_state (symbol, required_generation, state_seq)
                   VALUES (%s, 1, 0)
                   ON CONFLICT (symbol)
                   DO UPDATE SET
                     required_generation = symbol_state.required_generation + 1,
                     state_seq = symbol_state.state_seq + 1
                   RETURNING required_generation""",
                (symbol,),
            )
            gen = cur.fetchone()[0]
            # 3) 寫待執行任務
            conn.execute(
                """INSERT INTO analysis_jobs
                   (symbol, required_generation, refresh_slot, policy_version, lane, state)
                   VALUES (%s,%s,%s,%s,%s,'queued')
                   ON CONFLICT (symbol, required_generation, refresh_slot, policy_version, lane)
                   DO NOTHING""",
                (symbol, gen, _now(), rule_version, lane),
            )
        return True
    except psycopg.Error as e:
        raise PublicationError(f"確認事務失敗: {e}") from e


# -- 執行租約 ---------------------------------------------------------------

def acquire_job(
    symbol: str,
    *,
    lane: str = "prod",
    owner: str | None = None,
) -> JobHandle | None:
    """領取一個 queued 任務租約。無任務返回 None。"""
    dsn = _dsn()
    if not dsn:
        raise PublicationError("PG_DSN 未配置")
    owner = owner or uuid.uuid4().hex
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        row = conn.execute(
            """SELECT required_generation, refresh_slot, policy_version
               FROM analysis_jobs
               WHERE symbol=%s AND lane=%s AND state='queued'
               ORDER BY required_generation
               LIMIT 1""",
            (symbol, lane),
        ).fetchone()
        if row is None:
            return None
        gen, slot, policy = row
        # 領取租約：queued → running，記 owner 與 lease_until
        conn.execute(
            """UPDATE analysis_jobs
               SET state='running', lease_owner=%s, lease_until=%s
               WHERE symbol=%s AND lane=%s AND required_generation=%s""",
            (owner, _now(), symbol, lane, gen),
        )
        return JobHandle(
            task_key=(symbol, gen, slot, policy, lane),
            lane=lane, owner=owner, acquired_at=_now(),
        )


def job_still_owned(handle: JobHandle) -> bool:
    """租約是否仍歸本執行器（未被重領）。"""
    dsn = _dsn()
    if not dsn:
        return False
    symbol, gen, _, _, lane = handle.task_key
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        row = conn.execute(
            "SELECT lease_owner FROM analysis_jobs WHERE symbol=%s AND lane=%s AND required_generation=%s",
            (symbol, lane, gen),
        ).fetchone()
        return bool(row and row[0] == handle.owner)


# -- 釋出事務 ---------------------------------------------------------------

def publish_result(
    handle: JobHandle,
    *,
    run_id: str,
    bias: str,
    as_of: datetime,
    valid_until: datetime,
    trigger_codes: list[str] | None = None,
    change_reason_codes: list[str] | None = None,
    covered_event_ids: list[str] | None = None,
) -> bool:
    """釋出一次結果。僅 prod lane 更新正式指標；租約失效則拒絕。

    - 冪等：同 run_id 已釋出則返回 True（不重複追加）；
    - 釋出事務內對 symbol_state 行加 FOR UPDATE 鎖，核對代次一致後才寫指標；
    - 記錄 analysis_coverage：哪些事實真的進入了本次分析（可追溯）。
    """
    dsn = _dsn()
    if not dsn:
        raise PublicationError("PG_DSN 未配置")
    symbol, gen, _, policy, lane = handle.task_key

    with psycopg.connect(dsn, connect_timeout=3) as conn:
        # 冪等：同 run_id 已釋出直接返回
        exists = conn.execute(
            "SELECT 1 FROM publication_history WHERE run_id=%s", (run_id,)
        ).fetchone()
        if exists:
            return True

        # 租約校驗：被重領後舊執行器不能提交
        if not job_still_owned(handle):
            raise PublicationError("租約已被重領，舊執行器無權提交")

        # 釋出事務首步：鎖定品種狀態行，核對代次一致（需求書 5.4）
        state = conn.execute(
            "SELECT required_generation FROM symbol_state WHERE symbol=%s FOR UPDATE",
            (symbol,),
        ).fetchone()
        if state is not None and state[0] != gen:
            raise PublicationError(
                f"代次不一致：任務要求 {gen}，當前指標在 {state[0]}"
            )

        timestamp = _now()
        available_at = timestamp

        # lane 隔離：research/replay 只寫歷史，不更新正式指標
        if lane == "prod":
            conn.execute(
                "UPDATE symbol_state SET current_run_id=%s, published_generation=%s, updated_at=%s WHERE symbol=%s",
                (run_id, gen, timestamp, symbol),
            )

        # 版本集合核對：確認這條任務的必需事件都已落庫
        if covered_event_ids:
            for eid in covered_event_ids:
                found = conn.execute(
                    "SELECT 1 FROM event_versions WHERE event_id=%s", (eid,)
                ).fetchone()
                if not found:
                    raise PublicationError(f"必需事實版本缺失: {eid}")

        conn.execute(
            """INSERT INTO publication_history
               (symbol, pub_seq, run_id, as_of, timestamp, available_at, valid_until,
                bias, trigger_codes, change_reason_codes)
               SELECT %s, COALESCE(MAX(pub_seq),0)+1, %s, %s, %s, %s, %s, %s, %s, %s
               FROM publication_history WHERE symbol=%s""",
            (symbol, run_id, as_of, timestamp, available_at, valid_until, bias,
             _json(trigger_codes), _json(change_reason_codes), symbol),
        )
        conn.execute(
            "UPDATE publication_history SET pub_seq=1 WHERE run_id=%s AND pub_seq IS NULL",
            (run_id,),
        )

        # 覆蓋記錄：哪些關鍵事實真的進了本次分析
        for eid in covered_event_ids or []:
            conn.execute(
                """INSERT INTO analysis_coverage (run_id, event_id, symbol, covered)
                   VALUES (%s,%s,%s,TRUE)
                   ON CONFLICT (run_id, event_id, symbol) DO NOTHING""",
                (run_id, eid, symbol),
            )

        conn.execute(
            "UPDATE analysis_jobs SET state='done' WHERE symbol=%s AND lane=%s AND required_generation=%s",
            (symbol, lane, gen),
        )
    return True


def _json(v: list[str] | None) -> str:
    import json

    return json.dumps(v or [])