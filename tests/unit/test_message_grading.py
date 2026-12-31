"""訊息分級單測（M2）：四級評級、評價記錄欄位、關鍵項超限。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from macro_fa.analyzer.message_grading import grade_article, grade_messages
from macro_fa.models import NewsArticle

BASE = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
XAU_KW = ["gold", "XAU", "Fed", "inflation", "rates"]
XAU_TOPICS = ["inflation", "employment", "monetary_policy", "consumption", "real_yields"]


def _art(id_, headline, summary="", version=None, source="Reuters"):
    return NewsArticle(id=id_, headline=headline, summary=summary,
                       published_at=BASE, source=source, content_version=version)


def test_high_on_critical_event():
    """關鍵釋出事件 → high。"""
    a = _art("a1", "US November PPI 5.7% vs 5.9% expected")
    r = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    assert r.relevance == "high"
    assert "關鍵釋出" in r.reason


def test_medium_on_direct_keyword():
    """直接命中品種詞 → medium。"""
    a = _art("a2", "Gold prices edge higher")
    r = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    assert r.relevance == "medium"


def test_medium_on_topic_recall_without_gold():
    """T17 延伸：不含 gold 的通膨報道，評級為 medium（主題召回），不進 high。"""
    a = _art("a3", "US jobless claims rise unexpectedly")
    r = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    assert r.relevance == "medium"


def test_no_effect_on_irrelevant():
    a = _art("a4", "Local bakery opens new store")
    r = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    assert r.relevance == "no_effect"


def test_unclassified_branch_is_defensive_only():
    """unclassified 分支是防禦程式碼：空標題在 provider 層已被淘汰，進不到評級。

    NewsArticle 模型本身約束 headline 非空（min_length=1），所以實測構造空標題會
    在模型層報 ValidationError，而非走到評級邏輯——這正好證明 provider 已兜底淘汰。
    """
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        _art("a5", "", summary="")


def test_assessment_fields_present():
    """M2 §3.3：評價記錄欄位齊全。"""
    a = _art("a6", "FOMC decides on rates", version="v2", source="Reuters")
    r = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    assert r.symbol == "XAUUSD"
    assert r.article_id == "a6"
    assert r.article_version == "v2"
    assert r.fact_id == "v2"  # 有 content_version 用版本作為 fact_id
    assert r.relevance in ("high", "medium", "no_effect", "unclassified")
    assert r.rule_version == "event_aware_v1"
    assert r.assessed_at


def test_goldman_not_graded_by_gold():
    """T18：Goldman Sachs 不含獨立詞 gold，不因子串誤判為直接命中。"""
    a = _art("a7", "Goldman Sachs reports earnings")
    r = grade_article(a, "XAUUSD", symbol_keywords=["gold", "XAU"], topics=["monetary_policy"])
    assert r.relevance == "no_effect"


def test_group_counts_and_critical_overflow():
    """P2-T22：分級彙總計數；關鍵項超限標記 critical_overflow。"""
    arts = [
        _art("c1", "FOMC surprise rate hike"),
        _art("c2", "US CPI jumps"),
        _art("m1", "gold steady"),
        _art("n1", "coffee futures rise"),
    ]
    res = grade_messages(arts, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS, critical_limit=1)
    assert res.counts.get("high", 0) == 2
    assert res.counts.get("medium", 0) == 1
    assert res.counts.get("no_effect", 0) == 1
    assert res.critical_overflow is True  # high=2 超過 limit=1


def test_same_fact_multiple_symbols_independent():
    """同一事實對兩個品種獨立評級，不互相複製。"""
    a = _art("a8", "ECB cuts rates aggressively")
    eurusd = grade_article(a, "EURUSD", symbol_keywords=["euro", "ECB"], topics=["monetary_policy"])
    xau = grade_article(a, "XAUUSD", symbol_keywords=XAU_KW, topics=XAU_TOPICS)
    # 同一訊息對不同品種，評級結論各成文（至少 assessment 是獨立物件、symbol 不同）
    assert eurusd.symbol == "EURUSD"
    assert xau.symbol == "XAUUSD"