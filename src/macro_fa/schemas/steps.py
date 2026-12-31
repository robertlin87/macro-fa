"""5 步 prompt chain 的每步中間結果模型（上一步輸出 = 下一步輸入）。

Step1 大背景 → Step2 關鍵事件 → Step3 因子加權 → Step4 方向裁決 → Step5 風險假設
Step4 + Step5 的輸出由 orchestrator 組裝為最終 AnalysisOutput（schemas/contract.py）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from macro_fa.schemas.contract import (
    Bias,
    Direction,
    Factor,
    OpposingFactor,
    RiskEvent,
    Strength,
)


class Step1Backdrop(BaseModel):
    """Step 1：當前宏觀大背景識別。"""

    growth_cycle: str = Field(description="全球增長週期位置（擴張/放緩/衰退/復甦）")
    central_bank_cycles: dict[str, str] = Field(
        description="主要央行（Fed/ECB/BOJ/BOE）貨幣政策週期階段"
    )
    core_pricing_conflict: str = Field(description="目前最主要的基本面分歧，不從行情反推")
    summary: str = Field(min_length=1, description="背景一句話總結")


class Step2Event(BaseModel):
    """Step 2：單個關鍵事件/資料的解讀。"""

    event: str = Field(min_length=1, description="事件名稱")
    actual_vs_expected: str = Field(description="實際值 vs 預期")
    interpretation: str = Field(min_length=1, description="對目標品種的含義")
    market_pricing: str = Field(description="保留舊欄位供回放；新分析填「不評估」，不推測已反映程度")
    relevance: Strength = Field(description="對該品種的相關度")


class Step2KeyEvents(BaseModel):
    """Step 2：關鍵事件篩選與解讀結果。"""

    events: list[Step2Event] = Field(description="篩選出的關鍵事件（過濾噪音後）")
    noise_filtered: list[str] = Field(
        default_factory=list, description="被判定為噪音的輸入項及理由"
    )


class Step3Factor(BaseModel):
    """Step 3：單個宏觀因子。"""

    factor: str = Field(min_length=1, description="因子名稱")
    direction: Direction = Field(description="因子方向")
    strength: Strength = Field(description="因子強度")
    weight: float = Field(ge=0.0, le=1.0, description="權重 0-1（分品種權重表由框架文件定義）")
    rationale: str = Field(min_length=1, description="權重依據")


class Step3Factors(BaseModel):
    """Step 3：因子識別 + 權重排序 + 矛盾判斷。"""

    factors: list[Step3Factor] = Field(max_length=5, description="主要宏觀因子，最多 5 個")
    contradiction_resolution: str = Field(
        min_length=1, description="矛盾訊號裁決：哪個因子權重更高及原因"
    )


class Step4Verdict(BaseModel):
    """Step 4：綜合方向 + 置信度。"""

    bias: Bias = Field(description="net 方向")
    confidence: int = Field(ge=0, le=100, description="置信度；資訊不足時給 neutral + 低分")
    dominant_factor: str = Field(min_length=1, description="主導因子")
    key_drivers: list[Factor] = Field(description="驅動因素（方向+權重）")
    opposing_factors: list[OpposingFactor] = Field(description="反對因素（方向+嚴重度）")
    reasoning_chain: list[str] = Field(min_length=3, description="推理鏈條 ≥3 步")


class Step5Risks(BaseModel):
    """Step 5：風險因素 + 關鍵假設。"""

    risk_events_next_7d: list[RiskEvent] = Field(description="可能推翻判斷的前瞻事件")
    key_assumptions: list[str] = Field(min_length=1, description="判斷依賴的關鍵假設/失效條件")


class FinalDraft(BaseModel):
    """單呼叫模式的輸出草稿（不含 symbol/timestamp，由引擎組裝進最終契約）。"""

    bias: Bias
    confidence: int = Field(ge=0, le=100)
    dominant_factor: str = Field(min_length=1)
    key_drivers: list[Factor] = Field(default_factory=list)
    opposing_factors: list[OpposingFactor] = Field(default_factory=list)
    reasoning_chain: list[str] = Field(min_length=3)
    key_assumptions: list[str] = Field(min_length=1)
    risk_events_next_7d: list[RiskEvent] = Field(default_factory=list)
