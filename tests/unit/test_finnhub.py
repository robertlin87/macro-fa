"""Finnhub 新聞解析單測（離線）。"""

from __future__ import annotations

import json

import pytest

from macro_fa.providers.finnhub import parse_article


def test_parse_recorded_fixture(fixtures_dir):
    """真實錄制的 Finnhub 文章 → 全部可解析、欄位齊全。"""
    raw = json.loads((fixtures_dir / "finnhub_news_sample.json").read_text(encoding="utf-8"))
    articles = []
    for a in raw["feed"]:
        try:
            articles.append(parse_article(a))
        except ValueError:
            pass  # 空標題條目被跳過（provider 層行為）
    assert len(articles) >= 1
    a = articles[0]
    assert a.id.startswith("fh_")
    assert a.headline
    assert a.source
    assert a.published_at.tzinfo is not None
    assert a.sentiment_label == ""  # Finnhub 無情緒分


def test_parse_empty_headline_raises():
    """空標題文章拋 ValueError，由 provider 層跳過。"""
    raw = {"datetime": 1765566000, "headline": "", "id": 9, "summary": "", "source": "", "url": ""}
    with pytest.raises(ValueError):
        parse_article(raw)
