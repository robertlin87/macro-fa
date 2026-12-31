"""pytest 共享 fixtures。

規則：所有測試離線——不發真實 API 請求、不載入真實模型。
stub provider / stub LLM 注入 + 錄製 fixtures（tests/fixtures/）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from macro_fa.llm.base import LLMClient, LLMResult
from macro_fa.models import MacroContext

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    """錄製響應樣例目錄（離線測試資料來源）。"""
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    return FIXTURES_DIR


@pytest.fixture
def sample_output_dict() -> dict:
    """一條透過契約校驗的完整輸出（測試基準）。"""
    return {
        "symbol": "EURUSD",
        "bias": "bearish",
        "confidence": 72,
        "dominant_factor": "US-EU rate differential widening",
        "key_drivers": [
            {"factor": "ECB 鴿派措辭超預期", "direction": "bearish", "weight": "high"},
            {"factor": "美歐利差擴大至 210bp", "direction": "bearish", "weight": "medium"},
        ],
        "opposing_factors": [
            {"factor": "週五非農可能逆轉方向", "direction": "bullish", "severity": "medium"}
        ],
        "reasoning_chain": [
            "ECB 暗示降息節奏加快 → 歐元相對美元走弱",
            "美歐 10 年期利差擴大至 210bp → 資本流向美元資產",
            "短期無足夠多頭催化 → net 方向偏空",
        ],
        "key_assumptions": ["若週五非農低於 15 萬，方向判斷需重新評估"],
        "risk_events_next_7d": [
            {"date": "2026-12-16", "event": "FOMC Minutes", "importance": "high"}
        ],
        "timestamp": "2026-12-13T08:00:00Z",
        "valid_until": "2026-12-13T12:00:00Z",
    }


# ---- 5 步鏈的合法 stub 響應 -------------------------------------------------
STEP_RESPONSES = {
    "step1": json.dumps({
        "growth_cycle": "放緩",
        "central_bank_cycles": {"Fed": "暫停", "ECB": "降息", "BOJ": "正常化", "BOE": "降息"},
        "core_pricing_conflict": "通膨回落 vs 增長放緩",
        "summary": "全球增長放緩、央行分化",
    }),
    "step2": json.dumps({
        "events": [{
            "event": "ECB 鴿派措辭",
            "actual_vs_expected": "超預期鴿派",
            "interpretation": "歐元承壓",
            "market_pricing": "部分定價",
            "relevance": "high",
        }],
        "noise_filtered": [],
    }),
    "step3": json.dumps({
        "factors": [{
            "factor": "美歐利差擴大", "direction": "bearish", "strength": "high",
            "weight": 0.6, "rationale": "資本流向美元",
        }],
        "contradiction_resolution": "利空因子權重更高",
    }),
    "step4": json.dumps({
        "bias": "bearish", "confidence": 70,
        "dominant_factor": "美歐利差擴大",
        "key_drivers": [{"factor": "利差擴大", "direction": "bearish", "weight": "high"}],
        "opposing_factors": [{"factor": "非農風險", "direction": "bullish", "severity": "medium"}],
        "reasoning_chain": ["a", "b", "c"],
    }),
    "step5": json.dumps({
        "risk_events_next_7d": [{"date": "2026-12-16", "event": "FOMC", "importance": "high"}],
        "key_assumptions": ["若非農弱於預期則重估"],
    }),
    "final": json.dumps({
        "bias": "bearish", "confidence": 70, "dominant_factor": "利差",
        "key_drivers": [{"factor": "利差擴大", "direction": "bearish", "weight": "high"}],
        "opposing_factors": [],
        "reasoning_chain": ["a", "b", "c"],
        "key_assumptions": ["假設1"],
        "risk_events_next_7d": [],
    }),
}


class StubLLM(LLMClient):
    """按 user message 中的步驟標記返回錄製 JSON，記錄全部呼叫。"""

    def __init__(self, responses: dict[str, str] | None = None):
        # 與預設步驟響應合併：允許只覆蓋個別步驟
        self.responses = {**STEP_RESPONSES, **(responses or {})}
        self.calls: list[tuple[str, str]] = []

    def complete_json(
        self, system: str, user: str, *, max_tokens: int | None = None, json_schema: dict | None = None
    ) -> LLMResult:
        self.calls.append((system, user))
        m = re.search(r"【Step (\d)", user)
        if m:
            key = f"step{m.group(1)}"
        elif "最終結論" in user:
            key = "final"
        else:
            key = "default"
        content = self.responses.get(key, self.responses.get("default", "{}"))
        return LLMResult(
            content=content, finish_reason="stop", model="stub",
            input_tokens=10, output_tokens=10,
        )


@pytest.fixture
def stub_llm() -> StubLLM:
    return StubLLM()


@pytest.fixture
def sample_context() -> MacroContext:
    """離線 MacroContext（replay 用）。"""
    return MacroContext(
        symbol="EURUSD",
        as_of="2026-12-13T08:00:00Z",
        data_points=[
            {
                "series_id": "FEDFUNDS", "series_name": "Federal Funds Rate",
                "value": 4.5, "prev_value": 4.5, "unit": "percent",
                "date": "2026-12-12T00:00:00Z", "source": "FRED",
            }
        ],
        news=[
            {
                "id": "fh_1", "headline": "ECB signals faster rate cuts",
                "summary": "Lagarde opened the door to faster easing.",
                "published_at": "2026-12-12T10:00:00Z",
                "source": "Reuters",
            }
        ],
        source="replay",
    )
