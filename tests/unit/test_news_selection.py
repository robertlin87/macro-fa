"""新聞選擇器單測（T17/T18/T20/T21 核心）。"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from macro_fa.analyzer.news_selection import select_articles
from macro_fa.models import NewsArticle

BASE = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
XAU_KW = ["gold", "XAU", "Fed", "inflation", "rates"]
XAU_TOPICS = ["inflation", "employment", "monetary_policy", "consumption", "real_yields"]


def _art(id_, headline, ts, summary=""):
    return NewsArticle(id=id_, headline=headline, summary=summary, published_at=ts, source="src")


def test_ppi_recalled_without_gold_keyword():
    """T17：PPI 釋出不含 gold，仍透過通膨主題召回進 XAUUSD 候選。"""
    a = _art("a1", "US November PPI 5.7% vs 5.9% expected", BASE)
    r = select_articles([a], symbol_keywords=XAU_KW, topics=XAU_TOPICS,
                        policy="event_aware_v1", limit=60)
    assert r.selected == [a]


def test_goldman_not_matched_by_gold():
    """T18：Goldman Sachs 不含獨立詞 gold，不因含子串命中。"""
    a = _art("a2", "Goldman Sachs reports earnings", BASE)
    r = select_articles([a], symbol_keywords=["gold", "XAU"], topics=["monetary_policy"],
                        policy="event_aware_v1", limit=60)
    assert a not in r.selected
    assert any(d[1] == "not_relevant" for d in r.dropped)


def test_goldman_by_policy_topic_selected():
    """T18：Goldman 修改 Fed 利率預測的報道可按政策主題入選。"""
    a = _art("a3", "Goldman Sachs revises Fed rate forecast", BASE)
    r = select_articles([a], symbol_keywords=["gold", "XAU"], topics=["monetary_policy"],
                        policy="event_aware_v1", limit=60)
    assert a in r.selected


def test_duplicate_id_deduped():
    """T20：同 ID 去重。"""
    a1 = _art("fh_1", "ECB holds rates", BASE)
    a2 = _art("fh_1", "ECB holds rates", BASE + timedelta(hours=1))
    r = select_articles([a1, a2], symbol_keywords=["ECB"], topics=[],
                        policy="event_aware_v1", limit=60)
    assert len(r.selected) == 1
    assert r.candidate_count == 1


def test_repost_headline_deduped():
    """T20：同標題轉載去重，保留首發。"""
    a1 = _art("x1", "ECB holds rates steady", BASE)
    a2 = _art("x2", "ECB holds rates steady", BASE + timedelta(minutes=1))
    r = select_articles([a2, a1], symbol_keywords=["ECB"], topics=[],
                        policy="event_aware_v1", limit=60)
    assert len(r.selected) == 1
    assert r.selected[0].id == "x2"  # 輸入順序在前者保留


def test_critical_event_survives_limit():
    """T21：關鍵釋出優先於更晚的普通稿，隨機打亂後仍穩定保留。"""
    critical = _art("c1", "FOMC surprise rate hike", BASE - timedelta(days=1))
    ordinary = [_art(f"o{i}", f"company {i} news", BASE - timedelta(minutes=i)) for i in range(60)]
    pool = ordinary + [critical]
    random.seed(0)
    random.shuffle(pool)
    r = select_articles(pool, symbol_keywords=["Fed"], topics=["monetary_policy"],
                        policy="event_aware_v1", limit=60)
    assert critical in r.selected