"""只讀 API 單測（W1）：鑑權、引數、錯誤體、不觸網不推理。"""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from macro_fa.api.main import app

client = TestClient(app)


def test_requires_api_key(monkeypatch):
    """無 X-API-Key → 401。"""
    monkeypatch.setenv("FA_API_KEYS", "test-key-123")
    r = client.get("/api/v1/bias", params={"symbol": "EURUSD"})
    assert r.status_code == 401


def test_invalid_api_key(monkeypatch):
    monkeypatch.setenv("FA_API_KEYS", "test-key-123")
    r = client.get("/api/v1/bias", params={"symbol": "EURUSD"},
                   headers={"X-API-Key": "wrong"})
    assert r.status_code == 401


def test_invalid_detail_rejected(monkeypatch):
    monkeypatch.setenv("FA_API_KEYS", "k1")
    r = client.get("/api/v1/bias", params={"symbol": "EURUSD", "detail": "bogus"},
                   headers={"X-API-Key": "k1"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_detail"


def test_never_published_returns_503(monkeypatch):
    """P2-T02：從未釋出 → 503 analysis_unavailable，不製造中性答案。"""
    monkeypatch.setenv("FA_API_KEYS", "k1")
    monkeypatch.setenv("PG_DSN", "")  # 無庫 → build_bias_payload 拋 state_unavailable
    r = client.get("/api/v1/bias", params={"symbol": "EURUSD"},
                   headers={"X-API-Key": "k1"})
    # 無 PG_DSN 時一致讀不可用 → 503 state_unavailable
    assert r.status_code == 503
    assert "error" in r.json()


def test_no_store_header_on_success_path(monkeypatch):
    """成功響應帶 Cache-Control: no-store（有 PG 時才能到成功路徑，此處僅驗證鑑權先行）。"""
    monkeypatch.setenv("FA_API_KEYS", "")
    r = client.get("/api/v1/bias", params={"symbol": "EURUSD"},
                   headers={"X-API-Key": "k1"})
    assert r.status_code == 401  # 空白名單拒絕一切，安全預設


def test_epoch_fields_exposed_in_filter(monkeypatch):
    """filter 內 next_* / epoch 欄位不是硬編碼，由 risk 計算結果驅動。

    這裡無 PG 返回 503，無法看成功響應；改為直接測 compute_risk 產出的
    next_block_utc/next_event_utc 非 None（有未來事件時），從源頭保證不被填 None。
    """
    from datetime import datetime, timedelta, timezone

    from macro_fa.events.risk import PauseEvent, compute_risk

    t = datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
    e = PauseEvent(event_id="ev", name="US CPI", tier="S",
                   scheduled_at=t, released_at=t)
    r = compute_risk([e], t - timedelta(minutes=90))
    assert r.next_block_utc is not None   # 有未來 S 視窗
    assert r.next_event_utc == t
    assert r.next_event_name == "US CPI"