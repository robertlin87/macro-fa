"""資料管線模型單測。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from macro_fa.models import MacroContext, MacroDataPoint, NewsArticle


def test_macro_data_point():
    dp = MacroDataPoint(
        series_id="CPIAUCSL",
        series_name="Consumer Price Index",
        value=315.3,
        prev_value=314.8,
        unit="index",
        date=datetime(2026, 12, 10, tzinfo=timezone.utc),
        source="FRED",
    )
    assert dp.value == 315.3


def test_news_article():
    a = NewsArticle(
        id="fh_1",
        headline="ECB signals cuts",
        published_at=datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc),
    )
    assert a.sentiment_label == ""
    assert a.sentiment_score == 0.0


def test_macro_context_source_literal():
    ctx = MacroContext(symbol="EURUSD", as_of=datetime.now(timezone.utc), source="replay")
    assert ctx.source == "replay"
    with pytest.raises(ValidationError):
        MacroContext(symbol="EURUSD", as_of=datetime.now(timezone.utc), source="bogus")
