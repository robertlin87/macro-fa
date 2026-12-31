"""資料來源統一介面（ABC）。"""

from __future__ import annotations

from abc import ABC

from macro_fa.models import MacroDataPoint, NewsArticle


class ProviderError(Exception):
    """資料來源錯誤（網路/額度/結構異常），資訊人類可讀。"""


class DataProvider(ABC):
    """資料來源統一介面。Phase 1 只有兩個能力：宏觀資料 + 新聞。"""

    def fetch_macro(self, series_ids: list[str], lookback_days: int) -> list[MacroDataPoint]:
        raise NotImplementedError(f"{type(self).__name__} 不支援宏觀資料")

    def fetch_news(self, keywords: list[str] | None, lookback_hours: int) -> list[NewsArticle]:
        raise NotImplementedError(f"{type(self).__name__} 不支援新聞")
