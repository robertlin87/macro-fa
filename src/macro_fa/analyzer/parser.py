"""輸出解析：LLM JSON → pydantic 模型；Step4+Step5 → 最終契約。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from macro_fa.schemas.contract import AnalysisOutput
from macro_fa.schemas.steps import Step4Verdict, Step5Risks

T = TypeVar("T", bound=BaseModel)


class ParseError(Exception):
    """JSON 解析/校驗失敗（含原始文字，供 repair 回傳）。"""

    def __init__(self, message: str, raw_text: str = ""):
        super().__init__(message)
        self.raw_text = raw_text


def parse_model(raw_text: str, model_cls: type[T]) -> T:
    """raw JSON → 模型例項。失敗拋 ParseError（raw 保留供 repair）。"""
    text = raw_text.strip()
    # 防禦：剝離 markdown 程式碼圍欄
    if text.startswith("```"):
        text = text.lstrip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.rstrip("`").strip()
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ParseError(f"JSON 解析失敗: {e}", raw_text) from e
    # 顯式拒絕非物件頂層（null / 陣列 / 字串 / 布林 / 數值），避免 model_cls(**data) 拋未歸類的 TypeError
    if not isinstance(data, dict):
        raise ParseError(f"頂層必須是 JSON 物件，收到 {type(data).__name__}", raw_text)
    try:
        return model_cls(**data)
    except ValidationError as e:
        raise ParseError(f"欄位校驗失敗: {e}", raw_text) from e


def assemble_output(
    symbol: str,
    step4: Step4Verdict,
    step5: Step5Risks,
    *,
    now: datetime | None = None,
    valid_hours: int = 72,
) -> AnalysisOutput:
    """Step4 + Step5 → 最終 AnalysisOutput（契約唯一合法形狀）。"""
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return AnalysisOutput(
        symbol=symbol,
        bias=step4.bias,
        confidence=step4.confidence,
        dominant_factor=step4.dominant_factor,
        key_drivers=step4.key_drivers,
        opposing_factors=step4.opposing_factors,
        reasoning_chain=step4.reasoning_chain,
        key_assumptions=step5.key_assumptions,
        risk_events_next_7d=step5.risk_events_next_7d,
        timestamp=ts,
        valid_until=ts + timedelta(hours=valid_hours),
    )
