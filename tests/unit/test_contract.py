"""輸出契約單測（W1 最重要交付：契約凍結的證明）。

覆蓋：合法解析、缺欄位、置信度越界、方向/權重列舉、推理鏈長度、
假設缺失、時區歸一化、時間順序、風險事件日期格式、JSON 往返。
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from macro_fa.schemas.contract import AnalysisOutput, Bias


class TestAnalysisOutput:
    def test_valid_output_parses(self, sample_output_dict):
        output = AnalysisOutput(**sample_output_dict)
        assert output.bias == Bias.BEARISH
        assert output.confidence == 72
        assert output.dominant_factor == "US-EU rate differential widening"
        assert len(output.key_drivers) == 2
        assert output.key_drivers[0].weight == "high"
        assert len(output.reasoning_chain) == 3
        assert len(output.key_assumptions) == 1

    def test_missing_required_field(self, sample_output_dict):
        raw = {k: v for k, v in sample_output_dict.items() if k != "confidence"}
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_confidence_out_of_range(self, sample_output_dict):
        for bad in (150, -1):
            raw = {**sample_output_dict, "confidence": bad}
            with pytest.raises(ValidationError):
                AnalysisOutput(**raw)

    def test_invalid_bias(self, sample_output_dict):
        raw = {**sample_output_dict, "bias": "maybe"}
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_five_level_bias_all_valid(self, sample_output_dict):
        """v1.1 契約：5 檔方向全部合法。"""
        for bias in ("strong_bullish", "bullish", "neutral", "bearish", "strong_bearish"):
            output = AnalysisOutput(**{**sample_output_dict, "bias": bias})
            assert output.bias.value == bias

    def test_invalid_factor_weight(self, sample_output_dict):
        raw = {
            **sample_output_dict,
            "key_drivers": [
                {"factor": "x", "direction": "bullish", "weight": "extreme"}
            ],
        }
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_reasoning_chain_too_short(self, sample_output_dict):
        raw = {**sample_output_dict, "reasoning_chain": ["只有一步"]}
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_empty_key_assumptions(self, sample_output_dict):
        raw = {**sample_output_dict, "key_assumptions": []}
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_naive_timestamp_normalized_to_utc(self, sample_output_dict):
        raw = {
            **sample_output_dict,
            "timestamp": "2026-12-13T08:00:00",
            "valid_until": "2026-12-13T12:00:00Z",
        }
        output = AnalysisOutput(**raw)
        assert output.timestamp.tzinfo is not None
        assert output.timestamp.utcoffset().total_seconds() == 0

    def test_valid_until_before_timestamp_rejected(self, sample_output_dict):
        raw = {
            **sample_output_dict,
            "timestamp": "2026-12-13T12:00:00Z",
            "valid_until": "2026-12-13T08:00:00Z",
        }
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_bad_risk_event_date_format(self, sample_output_dict):
        raw = {
            **sample_output_dict,
            "risk_events_next_7d": [{"date": "12/16/2026", "event": "FOMC"}],
        }
        with pytest.raises(ValidationError):
            AnalysisOutput(**raw)

    def test_json_roundtrip(self, sample_output_dict):
        output = AnalysisOutput(**sample_output_dict)
        reparsed = AnalysisOutput(**json.loads(output.to_json()))
        assert reparsed == output
