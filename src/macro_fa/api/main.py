"""只讀查詢 API（Phase 4 W1）：FastAPI 入口。

紀律（需求書 §0.2）：
  - 只讀業務庫，絕不觸網、絕不調模型、絕不觸發分析/翻譯；
  - 快取未命中只讀 PG，不抓取；
  - 成功響應帶 Cache-Control: no-store；
  - 錯誤體統一 {"error": {"code", "request_id"}}。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from macro_fa.api.bias_query import build_bias_payload, build_detail_payload, feed_available

app = FastAPI(title="macro-fa bias API", version="v1")

# 內測金鑰白名單：FA_API_KEYS 逗號分隔；空 = 拒絕所有（安全預設）
def _valid_keys() -> set[str]:
    raw = os.getenv("FA_API_KEYS", "")
    return {k.strip() for k in raw.split(",") if k.strip()}


def _authorize(x_api_key: str | None) -> None:
    if not x_api_key or x_api_key not in _valid_keys():
        raise HTTPException(status_code=401, detail={"code": "unauthorized"})


def _err(code: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "request_id": uuid.uuid4().hex[:8]}},
    )


def _epoch(dt) -> int | None:
    """datetime → Unix 秒（MQL5 端直接讀整數，繞開其無力解析 ISO 8601 的問題）。"""
    if dt is None:
        return None
    return int(dt.timestamp())


@app.get("/api/v1/bias")
def get_bias(
    symbol: str = Query(..., description="如 EURUSD"),
    detail: str = Query("basic", description="basic | full"),
    x_api_key: str | None = Header(default=None),
):
    _authorize(x_api_key)

    if detail not in ("basic", "full"):
        return _err("invalid_detail", 400)

    symbol = symbol.upper()

    # P2-T13：必需事件源不可用 → 503，且不返回假 risk=0
    if not feed_available():
        return _err("event_feed_unavailable", 503)

    try:
        payload = build_bias_payload(symbol, now=datetime.now(timezone.utc))
    except RuntimeError:
        return _err("state_unavailable", 503)

    if not payload.get("available"):
        # 從未成功釋出 → 503，不製造中性答案
        return _err("analysis_unavailable", 503)

    # 用 pydantic 響應模型校驗（schemas 是唯一來源），而不是手拼 dict
    from macro_fa.api.schemas_v1 import FilterBlock as _FB, BiasResponse as _BR

    fblock = _FB(
        checked_utc=payload["checked_utc"],
        checked_utc_epoch=_epoch(payload["checked_utc"]),
        allow_new_entries=payload["risk"] < 2,
        block_reasons=payload["block_reasons"],
        block_until_utc=payload["block_until_utc"],
        block_until_utc_epoch=_epoch(payload["block_until_utc"]),
        next_block_utc=payload["next_block_utc"],
        next_block_utc_epoch=_epoch(payload["next_block_utc"]),
        next_event_utc=payload["next_event_utc"],
        next_event_utc_epoch=_epoch(payload["next_event_utc"]),
        next_event_name=payload["next_event_name"],
    )
    model = _BR(
        symbol=payload["symbol"],
        analysis_id=payload["analysis_id"],
        bias=payload["bias"],
        confidence=payload["confidence"],
        dominant_factor=payload["dominant_factor"],
        timestamp=payload["timestamp"],
        available_at=payload["available_at"],
        valid_until=payload["valid_until"],
        valid_until_epoch=_epoch(payload["valid_until"]),
        bias_since=payload["bias_since"],
        analysis_age_min=payload["analysis_age_min"],
        stale=payload["stale"],
        stale_reasons=payload["stale_reasons"],
        risk=payload["risk"],
        risk_reasons=payload["risk_reasons"],
        news_recent=payload["news_recent"],
        filter=fblock,
    )

    body = json.loads(model.model_dump_json())
    if detail == "full":
        try:
            extra = build_detail_payload(symbol, now=datetime.now(timezone.utc))
        except RuntimeError:
            return _err("state_unavailable", 503)
        body.update(extra)

    resp = JSONResponse(status_code=200, content=body)
    resp.headers["Cache-Control"] = "no-store"
    return resp