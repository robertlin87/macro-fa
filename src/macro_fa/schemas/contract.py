"""Phase 1/2 唯一輸出契約（W1 凍結，見 docs/decisions/001-output-contract.md）。

欄位命名約定：
- bias / key_drivers —— master doc Phase 2 API 欄位名（EA SDK 直接讀這兩個欄位）
- dominant_factor —— 考題集欄位，用於"主導因子識別率"評測
- 因子條目帶顯式 direction —— 消除歧義（合併自兩版方案）

任何欄位變更 = 契約升版本 + 全量評測。pydantic 模型是本契約的唯一事實源。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class Bias(StrEnum):
    """宏觀方向偏向（輸出契約欄位名：bias）。

    v1.1（2026-12-13）：按開發者框架從 3 檔升級為 5 檔。
    Strong 檔位 = 方向判斷 + 高強度訊號（開發者框架：CSS 極端閾值 + 置信度/佔比附加條件）。
    """

    STRONG_BULLISH = "strong_bullish"
    BULLISH = "bullish"
    NEUTRAL = "neutral"
    BEARISH = "bearish"
    STRONG_BEARISH = "strong_bearish"


class Direction(StrEnum):
    """因子作用方向。"""

    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class Strength(StrEnum):
    """因子權重 / 風險嚴重度等級。"""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Factor(BaseModel):
    """驅動因素（利多/利空方向 + 權重）。"""

    factor: str = Field(min_length=1, description="因子名稱")
    direction: Direction = Field(description="該因子的作用方向")
    weight: Strength = Field(description="權重等級 high/medium/low")


class OpposingFactor(BaseModel):
    """反對因素（與主方向相反的力量）。"""

    factor: str = Field(min_length=1, description="因子名稱")
    direction: Direction = Field(description="該因子的作用方向")
    severity: Strength = Field(description="嚴重度 high/medium/low")


class RiskEvent(BaseModel):
    """未來 7 天風險事件。"""

    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="事件日期 YYYY-MM-DD")
    event: str = Field(min_length=1, description="事件名稱")
    importance: Strength = Field(default=Strength.MEDIUM, description="重要度")


class AnalysisOutput(BaseModel):
    """宏觀分析最終結論 —— 引擎輸出的唯一合法形狀。"""

    symbol: str = Field(min_length=1, description="品種程式碼，如 EURUSD")
    bias: Bias = Field(description="宏觀方向偏向")
    confidence: int = Field(ge=0, le=100, description="置信度 0-100")
    dominant_factor: str = Field(min_length=1, description="主導因子名稱")
    key_drivers: list[Factor] = Field(
        default_factory=list, description="利多/利空驅動因素（含方向與權重）"
    )
    opposing_factors: list[OpposingFactor] = Field(
        default_factory=list, description="反對因素（與主方向相反）"
    )
    reasoning_chain: list[str] = Field(min_length=3, description="推理鏈條，≥3 步")
    key_assumptions: list[str] = Field(min_length=1, description="關鍵假設條件，≥1 條")
    risk_events_next_7d: list[RiskEvent] = Field(
        default_factory=list, description="未來 7 天可能推翻判斷的風險事件"
    )
    timestamp: datetime = Field(description="分析生成時間（UTC）")
    valid_until: datetime = Field(description="結論有效期截止（UTC）")

    @field_validator("timestamp", "valid_until", mode="after")
    @classmethod
    def _normalize_to_utc(cls, v: datetime) -> datetime:
        """naive 時間按 UTC 解釋（防時區歧義；aware 時間原樣保留）。"""
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v

    @model_validator(mode="after")
    def _validate_time_order(self) -> "AnalysisOutput":
        if self.valid_until <= self.timestamp:
            raise ValueError("valid_until must be after timestamp")
        return self

    def to_json(self) -> str:
        """序列化為 JSON 字串（儲存/日誌用）。"""
        return self.model_dump_json(indent=2)
