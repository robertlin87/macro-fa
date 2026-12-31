"""parser 與 gate 單測（離線）：解析、repair 重試、GateError。"""

from __future__ import annotations

import json

import pytest

from macro_fa.analyzer.gate import GateError, gated_complete_json
from macro_fa.analyzer.parser import ParseError, assemble_output, parse_model
from macro_fa.llm.base import LLMResult
from macro_fa.schemas.contract import AnalysisOutput
from macro_fa.schemas.steps import Step4Verdict, Step5Risks

from tests.conftest import StubLLM


def test_parse_model_valid():
    raw = json.dumps({"bias": "bearish", "confidence": 70, "dominant_factor": "利差",
                      "key_drivers": [], "opposing_factors": [], "reasoning_chain": ["a", "b", "c"]})
    v = parse_model(raw, Step4Verdict)
    assert v.bias.value == "bearish"


def test_parse_model_markdown_fences():
    raw = '```json\n{"bias": "bearish", "confidence": 70, "dominant_factor": "x", "key_drivers": [], "opposing_factors": [], "reasoning_chain": ["a","b","c"]}\n```'
    v = parse_model(raw, Step4Verdict)
    assert v.bias.value == "bearish"


def test_parse_model_invalid_json_carries_raw():
    with pytest.raises(ParseError) as ei:
        parse_model("not json at all", Step4Verdict)
    assert ei.value.raw_text == "not json at all"


def test_parse_model_validation_error():
    with pytest.raises(ParseError):
        parse_model('{"bias": "maybe"}', Step4Verdict)


def test_assemble_output(sample_output_dict):
    step4 = Step4Verdict(
        bias="bearish", confidence=72, dominant_factor="利差",
        key_drivers=[], opposing_factors=[], reasoning_chain=["a", "b", "c"],
    )
    step5 = Step5Risks(risk_events_next_7d=[], key_assumptions=["假設"])
    out = assemble_output("EURUSD", step4, step5)
    assert isinstance(out, AnalysisOutput)
    assert out.symbol == "EURUSD"
    assert out.valid_until > out.timestamp


# ---- gate / repair ---------------------------------------------------------


class SequenceLLM(StubLLM):
    """按順序返回指定內容（前 N 次壞 JSON，之後好 JSON）。"""

    def __init__(self, contents: list[str]):
        super().__init__(responses={})
        self.contents = list(contents)

    def complete_json(self, system, user, *, max_tokens=None, json_schema=None):
        self.calls.append((system, user))
        return LLMResult(content=self.contents.pop(0), finish_reason="stop", model="stub",
                         input_tokens=5, output_tokens=5)


GOOD_STEP4 = json.dumps({"bias": "bearish", "confidence": 70, "dominant_factor": "x",
                         "key_drivers": [], "opposing_factors": [],
                         "reasoning_chain": ["a", "b", "c"]})


def test_gate_repairs_bad_json_then_succeeds():
    llm = SequenceLLM(["not json", "not json either", GOOD_STEP4])
    model, result, repairs = gated_complete_json(llm, "sys", "user", Step4Verdict)
    assert model.bias.value == "bearish"
    assert repairs == 2
    # repair 時錯誤資訊回傳給了 LLM
    assert "上輪輸出" in llm.calls[1][1]


def test_gate_exhausts_repairs_and_raises():
    llm = SequenceLLM(["bad1", "bad2", "bad3"])
    with pytest.raises(GateError):
        gated_complete_json(llm, "sys", "user", Step4Verdict)
    assert len(llm.calls) == 3  # 1 次初始 + 2 次 repair


def test_parse_model_rejects_non_object_top_level():
    """T07：null / 陣列 / 字串 / 布林 / 數值頂層均拒絕為 ParseError，不拋未歸類異常。"""
    for bad in ("null", "[]", '"str"', "true", "123"):
        with pytest.raises(ParseError):
            parse_model(bad, Step4Verdict)
