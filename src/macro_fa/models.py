"""資料管線通用模型：live 聚合與 replay 反序列化共用同一輸入形狀。

Phase 1 輸入模型（需求書 4.1）：在既有 live 欄位之上，新增可選時間與版本欄位，
用於區分前值與一致預期、釋出與首次取得、修訂與初值。所有新增欄位向後相容
（None 或空列表），未知值不填 0、不填當前時間。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from macro_fa.schemas.contract import RiskEvent


class MacroDataPoint(BaseModel):
    """單個宏觀資料點。"""

    series_id: str = Field(min_length=1, description="如 FEDFUNDS、CPIAUCSL")
    series_name: str = Field(min_length=1, description="如 Federal Funds Rate")
    value: float = Field(description="最新值")
    prev_value: float | None = Field(default=None, description="前值（視窗起始值，用於計算變化）")
    unit: str = Field(default="", description="如 percent / index")
    date: datetime = Field(description="資料點時間（UTC）")
    source: str = Field(description="如 FRED / World Bank / IMF")
    # 輸入專用，向後相容（未知為 None）
    period: str | None = Field(default=None, description="統計所屬期，如 2026-11")
    frequency: str | None = Field(default=None, description="觀測頻率：日/月/季")
    released_at: datetime | None = Field(default=None, description="實際首次公佈時間（UTC）")
    first_seen_at: datetime | None = Field(default=None, description="本系統首次取得時間（UTC）")
    vintage_id: str | None = Field(default=None, description="資料版本標識；不可證時留空")


class NewsArticle(BaseModel):
    """單條新聞。"""

    id: str = Field(min_length=1)
    headline: str = Field(min_length=1)
    summary: str = Field(default="")
    published_at: datetime = Field(description="釋出時間（UTC）")
    source: str = Field(default="")
    url: str = Field(default="")
    sentiment_label: str = Field(
        default="", description="positive/neutral/negative（AV 情緒分或 FinBERT）"
    )
    sentiment_score: float = Field(default=0.0, description="情緒分數（AV 區間由其 API 定義）")
    # 輸入專用，向後相容
    first_seen_at: datetime | None = Field(default=None, description="本系統首次取得時間（UTC）")
    updated_at: datetime | None = Field(default=None, description="內容修訂時間（UTC）")
    original_source: str | None = Field(default=None, description="原始出處（區別於轉載媒體）")
    content_version: str | None = Field(default=None, description="正文版本標識")


class EconomicEvent(BaseModel):
    """一次經濟釋出的單個分項（輸入專用，與輸出 RiskEvent 分開）。

    前值與一致預期分別儲存，均帶各自觀測時間與來源；修訂另設版本。
    """

    release_id: str = Field(default="", description="同一公佈批次標識")
    event_id: str = Field(default="", description="具體分項 + 統計期標識")
    revision_id: str = Field(default="initial", description="該分項的版本：initial/revised")
    region: str = Field(default="", description="如 US / EU")
    indicator: str = Field(default="", description="如 PPI headline")
    period: str = Field(default="", description="統計所屬期，如 2026-11")
    basis: str = Field(default="", description="口徑：YoY / MoM / level")
    adjustment: str = Field(default="", description="調整：SA / NSA")
    unit: str = Field(default="", description="單位：percent / index")
    scheduled_at: datetime | None = Field(default=None, description="當時可知的計劃釋出時間")
    released_at: datetime | None = Field(default=None, description="實際首次公佈時間")
    first_seen_at: datetime | None = Field(default=None, description="本系統首次取得時間")
    forecast: float | None = Field(default=None, description="一致預期值")
    forecast_observed_at: datetime | None = Field(default=None, description="預期版本的觀測時間")
    forecast_first_seen_at: datetime | None = Field(default=None, description="預期的首次取得時間")
    forecast_source: str | None = Field(default=None, description="預期來源")
    actual: float | None = Field(default=None, description="實際值；未公佈為 None")
    previous: float | None = Field(default=None, description="前值（非預期）")
    previous_revised: float | None = Field(default=None, description="修訂後前值；無人修訂為 None")
    source: str = Field(default="", description="釋出來源")
    source_ref: str | None = Field(default=None, description="溯源引用")
    tier: str = Field(default="", description="事件分級 S/A/B；空表示未分級")


class QuoteEvidence(BaseModel):
    """儲存在原始快照的行情紀錄，不作為基本面判斷的依據。"""

    symbol: str = Field(min_length=1)
    price: float
    price_type: str = Field(default="", description="bid / ask / mid / last")
    source: str = Field(default="")
    quoted_at: datetime | None = Field(default=None, description="報價標註時間（UTC）")
    first_seen_at: datetime | None = Field(default=None, description="本系統首次取得時間（UTC）")
    session: str = Field(default="", description="交易時段：open / pre / after / closed")
    event_ref: str | None = Field(default=None, description="關聯事件標識")


class MacroContext(BaseModel):
    """引擎統一輸入形狀（live 模式聚合產出 / replay 模式從考題集反序列化）。"""

    symbol: str = Field(min_length=1)
    as_of: datetime = Field(description="上下文快照時間（UTC，防時區歧義）")
    data_points: list[MacroDataPoint] = Field(default_factory=list, description="宏觀資料點")
    news: list[NewsArticle] = Field(default_factory=list, description="新聞列表")
    market_snapshot: dict[str, float] = Field(
        default_factory=dict, description="品種/跨品種現價快照，如 {eurusd: 1.085, dxy: 103.2}"
    )
    risk_events: list[RiskEvent] = Field(default_factory=list, description="已知前瞻事件（可選輸入）")
    source: Literal["live", "replay"] = Field(description="資料來源模式")
    # 輸入專用，向後相容
    economic_events: list[EconomicEvent] = Field(default_factory=list, description="結構化經濟事件")
    quotes: list[QuoteEvidence] = Field(default_factory=list, description="時間可信的行情報價")