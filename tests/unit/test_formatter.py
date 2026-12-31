"""formatter 單測（離線）：上下文格式化 + system prompt 字首位元組穩定性。"""

from __future__ import annotations

from macro_fa.analyzer.formatter import (
    build_system_prompt,
    extract_framework_version,
    fingerprint,
    format_context,
)


def test_format_context_contains_sections(sample_context):
    text = format_context(sample_context)
    assert "2026-12-13 08:00 UTC" in text          # as-of 時間戳
    assert "EURUSD" in text
    assert "FEDFUNDS" in text                       # 宏觀資料表格
    assert "ECB signals faster rate cuts" in text   # 新聞
    assert "Reuters" in text


def test_format_context_without_news(sample_context):
    ctx = sample_context.model_copy(update={"news": []})
    text = format_context(ctx)
    assert "### 近期新聞" not in text
    assert "FEDFUNDS" in text


def test_market_data_cannot_change_fundamental_input(sample_context):
    """改動報價、技術指標或行情衍生值，送給模型的內容應完全相同。"""
    ctx = sample_context.model_copy(deep=True)
    for series in ("CPIAUCSL", "UNRATE", "GDPC1"):
        ctx.data_points.append(ctx.data_points[0].model_copy(update={"series_id": series}))
    baseline = format_context(ctx)
    assert all(s in baseline for s in ("FEDFUNDS", "CPIAUCSL", "UNRATE", "GDPC1"))
    ctx.market_snapshot = {"eurusd": 1.074, "dxy": 102.0, "RSI": 19.0}
    for series in ("DXY", "VIXCLS", "DGS10", "DFII10", "T10YIE", "T10Y2Y", "RSI"):
        ctx.data_points.append(ctx.data_points[0].model_copy(update={"series_id": series}))
    ctx.news[0].sentiment_label = "negative"
    assert format_context(ctx) == baseline
    assert ctx.market_snapshot["RSI"] == 19.0
    assert len(ctx.data_points) == 11


def test_price_commentary_cannot_crowd_out_news_facts(sample_context):
    """完整保留收到的新聞摘要，避免行情描述擠掉文末的基本面事實。"""
    ctx = sample_context.model_copy(deep=True)
    fact = "實際出貨量低於原先預估 12%。"
    for prefix in ("", "盤中報價一度上漲，隨後回跌。" * 18, "股價下跌。" * 50):
        original = prefix + fact
        ctx.news[0].summary = original
        assert original in format_context(ctx)


def test_only_quotes_do_not_supply_macro_evidence(sample_context):
    ctx = sample_context.model_copy(deep=True)
    ctx.data_points[0].series_id = "DGS10"
    ctx.market_snapshot = {"eurusd": 1.09}
    assert format_context(ctx) == format_context(
        ctx.model_copy(update={"data_points": [], "market_snapshot": {}})
    )


def test_system_prompt_prefix_stability():
    """字首位元組穩定性：相同輸入 → 完全相同輸出（快取命中前提，無時間戳/隨機性）。"""
    framework = "# 框架\n\n第1章 內容A\n"
    fewshot = "## 示例\n\n示例1\n"
    a = build_system_prompt(framework, fewshot, "EURUSD", "提示內容")
    b = build_system_prompt(framework, fewshot, "EURUSD", "提示內容")
    assert a == b
    assert a.encode("utf-8") == b.encode("utf-8")


def test_system_prompt_contains_contract_rules():
    s = build_system_prompt("# 框架", "", "XAUUSD", "黃金提示")
    assert "bullish" in s and "neutral" in s
    assert "XAUUSD" in s
    assert "黃金提示" in s


def test_system_prompt_without_hint_no_symbol_block():
    s = build_system_prompt("# 框架", "", "XAUUSD", "")
    assert "品種專項提示" not in s


def test_fingerprint_stable_and_sensitive():
    assert fingerprint("abc") == fingerprint("abc")
    assert fingerprint("abc") != fingerprint("abd")
    assert len(fingerprint("abc")) == 64  # SHA-256 hex


def test_system_fingerprint_changes_with_fewshot():
    """T03：只改 Few-shot 時 system 指紋變化。"""
    a = build_system_prompt("# 框架", "示例1", "EURUSD", "")
    b = build_system_prompt("# 框架", "示例2", "EURUSD", "")
    assert fingerprint(a) != fingerprint(b)


def test_system_fingerprint_changes_with_hint():
    a = build_system_prompt("# 框架", "", "XAUUSD", "提示A")
    b = build_system_prompt("# 框架", "", "XAUUSD", "提示B")
    assert fingerprint(a) != fingerprint(b)


def test_extract_framework_version():
    assert extract_framework_version("<!-- FRAMEWORK_V1.9 -->\n正文") == "FRAMEWORK_V1.9"
    assert extract_framework_version("無版本宣告") is None
