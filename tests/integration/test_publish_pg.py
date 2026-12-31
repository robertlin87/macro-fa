"""PG 三段事務整合測試（需要真實業務庫，標 slow 手動觸發）。

覆蓋：確認推進代次、領任務租約、lane 隔離、冪等、租約重領後舊執行器不能提交。
離線 CI 不跑（-m 'not slow' 排除）；手動：
  docker compose up -d macrofa-pg
  pytest -m slow tests/integration/test_publish_pg.py
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from macro_fa.service import publish
from macro_fa.service.recompute import recompute

pytestmark = pytest.mark.slow

DSN = "postgresql://macrofa:macrofa@127.0.0.1:5433/macro_fa"
SYM = "XAUUSD"
T0 = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    import psycopg

    monkeypatch.setenv("PG_DSN", DSN)
    with psycopg.connect(DSN, connect_timeout=5) as conn:
        for t in ("publication_history", "analysis_jobs", "symbol_state",
                  "event_versions", "symbol_events", "analysis_coverage"):
            conn.execute(f"DELETE FROM {t}")
    yield


def test_confirm_acquire_publish_full_cycle():
    """三段事務串通：確認 → 領租約 → 釋出，current_run_id 更新。"""
    assert publish.confirm_required_versions(SYM, [], rule_version="v1", lane="prod")
    handle = publish.acquire_job(SYM, lane="prod")
    assert handle is not None
    rid = uuid.uuid4().hex
    ok = publish.publish_result(
        handle, run_id=rid, bias="bullish",
        as_of=T0, valid_until=T0 + timedelta(hours=4),
        trigger_codes=["release"], change_reason_codes=["new_fact"],
    )
    assert ok


def test_idempotent_publish_same_run_id():
    publish.confirm_required_versions(SYM, [], rule_version="v1", lane="prod")
    handle = publish.acquire_job(SYM, lane="prod")
    rid = uuid.uuid4().hex
    publish.publish_result(handle, run_id=rid, bias="bullish",
                           as_of=T0, valid_until=T0 + timedelta(hours=4))
    # 同 run_id 再發布 → 冪等返回 True，不重複
    assert publish.publish_result(
        handle, run_id=rid, bias="bearish",
        as_of=T0, valid_until=T0 + timedelta(hours=4),
    ) is True


def test_research_lane_does_not_update_pointer():
    """lane=research 只寫歷史，不更新 symbol_state.current_run_id。"""
    import psycopg

    publish.confirm_required_versions(SYM, [], rule_version="v1", lane="research")
    handle = publish.acquire_job(SYM, lane="research")
    rid = uuid.uuid4().hex
    publish.publish_result(
        handle, run_id=rid, bias="bullish",
        as_of=T0, valid_until=T0 + timedelta(hours=4),
    )
    with psycopg.connect(DSN, connect_timeout=5) as conn:
        row = conn.execute(
            "SELECT current_run_id FROM symbol_state WHERE symbol=%s", (SYM,)
        ).fetchone()
        # research lane 不應寫入 current_run_id
        assert row is None or row[0] is None


def test_reacquired_lease_blocks_old_owner():
    """租約被重領後，舊 owner 提交被拒。"""
    publish.confirm_required_versions(SYM, [], rule_version="v1", lane="prod")
    h1 = publish.acquire_job(SYM, lane="prod", owner="A")
    # 模擬重領：把任務改回 queued 再由 B 領走
    import psycopg

    with psycopg.connect(DSN, connect_timeout=5) as conn:
        conn.execute(
            "UPDATE analysis_jobs SET state='queued', lease_owner=NULL WHERE lane='prod'"
        )
    h2 = publish.acquire_job(SYM, lane="prod", owner="B")
    assert h2 is not None
    assert h2.owner == "B"
    # 舊 owner A 拿舊 handle 提交 → 租約已不屬 A，拒絕
    with pytest.raises(publish.PublicationError):
        publish.publish_result(
            h1, run_id=uuid.uuid4().hex, bias="bullish",
            as_of=T0, valid_until=T0 + timedelta(hours=4),
        )


def _event(event_id="ev-1"):
    from macro_fa.models import EconomicEvent

    return EconomicEvent(
        release_id=event_id, event_id=event_id, revision_id="initial",
        region="US", indicator="CPI", period="2026-11",
        scheduled_at=T0, released_at=T0, first_seen_at=T0,
        forecast=2.1, actual=2.2, previous=2.0,
        source="biquote",
    )


def test_confirm_writes_event_versions_and_relations():
    """缺口 1：確認事務真正寫入事實版本與品種關係。"""
    import psycopg

    ev = _event("ev-1")
    assert publish.confirm_required_versions(
        SYM, [ev], rule_version="v1", lane="prod", source_name="biquote-calendar"
    )
    with psycopg.connect(DSN, connect_timeout=5) as conn:
        ev_row = conn.execute(
            "SELECT event_id, actual, forecast FROM event_versions WHERE event_id='ev-1'"
        ).fetchone()
        assert ev_row is not None
        assert float(ev_row[1]) == 2.2  # actual
        rel_row = conn.execute(
            "SELECT relevance FROM symbol_events WHERE event_id='ev-1' AND symbol=%s", (SYM,)
        ).fetchone()
        assert rel_row is not None


def test_publish_records_coverage_and_verifies_versions():
    """缺口 2/3：釋出時記錄 coverage；缺失的必需事件版本被拒。"""
    import psycopg

    ev = _event("ev-cov")
    publish.confirm_required_versions(SYM, [ev], rule_version="v1", lane="prod",
                                      source_name="biquote")
    handle = publish.acquire_job(SYM, lane="prod")
    assert handle is not None
    rid = uuid.uuid4().hex
    # 宣告覆蓋了 ev-cov，且 ev-cov 已落庫 → 成功
    assert publish.publish_result(
        handle, run_id=rid, bias="bullish",
        as_of=T0, valid_until=T0 + timedelta(hours=4),
        covered_event_ids=["ev-cov"],
    )
    with psycopg.connect(DSN, connect_timeout=5) as conn:
        cov = conn.execute(
            "SELECT covered FROM analysis_coverage WHERE run_id=%s AND event_id='ev-cov'",
            (rid,),
        ).fetchone()
        assert cov is not None and cov[0] is True

    # 再排一個新任務，宣告覆蓋一個未落庫的事件 → 拒絕
    rid2 = uuid.uuid4().hex
    publish.confirm_required_versions(SYM, [], rule_version="v1", lane="prod")
    handle2 = publish.acquire_job(SYM, lane="prod")
    assert handle2 is not None
    with pytest.raises(publish.PublicationError):
        publish.publish_result(
            handle2, run_id=rid2, bias="bullish",
            as_of=T0, valid_until=T0 + timedelta(hours=4),
            covered_event_ids=["ev-missing"],
        )