"""5 步中間結果模型單測。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from macro_fa.schemas.steps import (
    Step1Backdrop,
    Step2KeyEvents,
    Step3Factors,
    Step4Verdict,
    Step5Risks,
)


def test_step1_valid():
    s = Step1Backdrop(
        growth_cycle="放緩",
        central_bank_cycles={"Fed": "暫停", "ECB": "降息", "BOJ": "正常化", "BOE": "降息"},
        core_pricing_conflict="通膨 vs 增長",
        summary="全球增長放緩、央行分化",
    )
    assert s.central_bank_cycles["Fed"] == "暫停"


def test_step2_valid_and_unknown_relevance_rejected():
    s = Step2KeyEvents(
        events=[
            {
                "event": "美國 CPI",
                "actual_vs_expected": "2.9% vs 2.7%",
                "interpretation": "超預期",
                "market_pricing": "未充分定價",
                "relevance": "high",
            }
        ]
    )
    assert len(s.events) == 1
    with pytest.raises(ValidationError):
        Step2KeyEvents(
            events=[
                {
                    "event": "x",
                    "actual_vs_expected": "y",
                    "interpretation": "z",
                    "market_pricing": "w",
                    "relevance": "extreme",
                }
            ]
        )


def test_step3_max_five_factors_and_weight_bounds():
    factors = [
        {
            "factor": f"f{i}",
            "direction": "bearish" if i % 2 else "bullish",
            "strength": "high",
            "weight": 0.2,
            "rationale": "r",
        }
        for i in range(5)
    ]
    s = Step3Factors(factors=factors, contradiction_resolution="利空因子權重更高")
    assert len(s.factors) == 5
    with pytest.raises(ValidationError):
        Step3Factors(
            factors=factors + [dict(factors[0], factor="f6")],
            contradiction_resolution="x",
        )
    with pytest.raises(ValidationError):
        Step3Factors(
            factors=[dict(factors[0], weight=1.5)],
            contradiction_resolution="x",
        )


def test_step4_verdict_min_chain():
    base = {
        "bias": "bearish",
        "confidence": 70,
        "dominant_factor": "利率差",
        "key_drivers": [],
        "opposing_factors": [],
        "reasoning_chain": ["a", "b", "c"],
    }
    assert Step4Verdict(**base).bias == "bearish"
    with pytest.raises(ValidationError):
        Step4Verdict(**{**base, "reasoning_chain": ["a"]})


def test_step5_risks_min_assumptions():
    assert Step5Risks(risk_events_next_7d=[], key_assumptions=["若非農弱於預期則重估"]).key_assumptions
    with pytest.raises(ValidationError):
        Step5Risks(risk_events_next_7d=[], key_assumptions=[])
