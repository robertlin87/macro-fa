"""5 步鏈 pipeline 單測（離線，stub LLM）。"""

from __future__ import annotations

from macro_fa.analyzer.formatter import format_context
from macro_fa.analyzer.pipeline import Pipeline
from macro_fa.schemas.contract import Bias

from tests.conftest import StubLLM


def test_chain_mode_five_steps(stub_llm, sample_context):
    pipe = Pipeline(stub_llm, "SYSTEM_PROMPT", single_call=False)
    result = pipe.run(format_context(sample_context), "EURUSD")
    assert len(result.step_results) == 5
    assert result.repair_attempts == 0
    out = result.output
    assert out.symbol == "EURUSD"
    assert out.bias == Bias.BEARISH
    assert out.confidence == 70
    assert len(out.reasoning_chain) >= 3
    assert len(out.key_assumptions) >= 1
    assert out.valid_until > out.timestamp
    # 每一步 user message 都帶步驟標記
    steps = [u for _, u in stub_llm.calls]
    assert all("【Step" in u for u in steps)
    # Step 2 及之後能看到上一步輸出
    assert "step1" in steps[1]


def test_legacy_pricing_cannot_influence_later_steps(stub_llm, sample_context):
    """即使舊回放在事件中夾帶定價判斷，後續評分也只能看到事件與預期差。"""
    Pipeline(stub_llm, "SYS").run(format_context(sample_context), "EURUSD")
    for _, message in stub_llm.calls[2:4]:
        assert "ECB 鴿派措辭" in message
        assert "超預期鴿派" in message
        assert "部分定價" not in message


def test_single_call_mode(stub_llm, sample_context):
    pipe = Pipeline(stub_llm, "SYS", single_call=True)
    result = pipe.run(format_context(sample_context), "EURUSD")
    assert len(result.step_results) == 1
    assert result.output.symbol == "EURUSD"
    assert result.output.bias == Bias.BEARISH


def test_neutral_passthrough(sample_context):
    """資料不足時 LLM 輸出 neutral + 低置信度 → 引擎原樣傳遞（計劃驗收用例）。"""
    llm = StubLLM(responses={
        "step4": '{"bias": "neutral", "confidence": 40, "dominant_factor": "資訊不足", '
                 '"key_drivers": [], "opposing_factors": [], "reasoning_chain": ["a","b","c"]}',
    })
    pipe = Pipeline(llm, "SYS", single_call=False)
    result = pipe.run(format_context(sample_context), "EURUSD")
    assert result.output.bias == Bias.NEUTRAL
    assert result.output.confidence < 50


def test_chain_has_no_chapter_references(stub_llm, sample_context):
    """T01：五步指令不引用固定「框架第 N 章」，改用語義任務 + 共同約束。"""
    pipe = Pipeline(stub_llm, "SYSTEM_PROMPT", single_call=False)
    pipe.run(format_context(sample_context), "EURUSD")
    assert len(stub_llm.calls) == 5
    for _, u in stub_llm.calls:
        assert "第2章" not in u and "第3章" not in u and "第4章" not in u
        assert "第5章" not in u and "第6章" not in u
        assert "共同約束" in u


def test_single_has_no_five_step_keyword(stub_llm, sample_context):
    """T02：單呼叫不寫「嚴格按框架五步法」，與鏈式共用同一份共同約束。"""
    pipe = Pipeline(stub_llm, "SYS", single_call=True)
    pipe.run(format_context(sample_context), "EURUSD")
    u = stub_llm.calls[0][1]
    assert "五步法" not in u
    assert "共同約束" in u
    assert "最終結論" in u
