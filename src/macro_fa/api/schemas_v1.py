"""API 服務層響應結構（Phase 4 W1）：唯一來源，不擴凍結契約。

只讀查詢的結構體；欄位語義與需求書 §2.3 鎖死，不因內部版本變化換含義。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class FilterBlock(BaseModel):
    """事件過濾結果。allow_new_entries = 事件規則是否允許新開倉。

    *_epoch 是 Unix 秒輔助欄位（供 MQL5 終端直接讀整數，繞開其無力解析 ISO 8601），
    與同名的 *_utc 欄位語義相同，只是表達形式不同。
    """

    checked_utc: datetime
    checked_utc_epoch: int | None = None
    allow_new_entries: bool
    block_reasons: list[str] = Field(default_factory=list)
    block_until_utc: datetime | None = None
    block_until_utc_epoch: int | None = None
    next_block_utc: datetime | None = None
    next_block_utc_epoch: int | None = None
    next_event_utc: datetime | None = None
    next_event_utc_epoch: int | None = None
    next_event_name: str | None = None


class BiasResponse(BaseModel):
    """GET /api/v1/bias 基礎響應。"""

    symbol: str
    analysis_id: str                       # 對應正式 run_id
    bias: str                              # bullish / bearish / neutral
    confidence: int                        # 0-100
    dominant_factor: str
    timestamp: datetime
    available_at: datetime
    valid_until: datetime
    valid_until_epoch: int | None = None   # MQL5 輔助
    bias_since: datetime | None = None     # 舊方向僅供閱讀時 None
    analysis_age_min: int
    stale: bool
    stale_reasons: list[str] = Field(default_factory=list)
    risk: int = 0
    risk_reasons: list[str] = Field(default_factory=list)
    news_recent: bool = False
    filter: FilterBlock


class EventItem(BaseModel):
    """detail=full 裡的事件列表項。"""

    event_id: str
    revision_id: str
    name: str
    region: str
    tier: str
    status: str                            # scheduled / released
    scheduled_at: datetime | None = None
    released_at: datetime | None = None
    minutes: int


class NewsDetailItem(BaseModel):
    fact_id: str
    revision_id: str
    occurred_at: datetime | None = None
    confirmed_at: datetime | None = None
    hold_until: datetime | None = None
    active: bool = False
    coverage: bool = False
    summary: str | None = None


class BiasDetailResponse(BiasResponse):
    """detail=full：基礎欄位 + 詳情增量。"""

    key_drivers: list[dict] = Field(default_factory=list)
    opposing_factors: list[dict] = Field(default_factory=list)
    reasoning_chain: list[str] = Field(default_factory=list)
    key_assumptions: list[str] = Field(default_factory=list)
    risk_events_next_7d: list[dict] = Field(default_factory=list)
    last_check: dict | None = None
    events: list[EventItem] = Field(default_factory=list)
    events_truncated: bool = False
    news_detail: list[NewsDetailItem] = Field(default_factory=list)
    watch_summary: dict | None = None      # Phase 5，本期 null
    watch_items: list | None = None        # Phase 5，本期 null


class ApiError(BaseModel):
    """錯誤體：{"error": {"code": ..., "request_id": ...}}。"""

    code: str
    request_id: str