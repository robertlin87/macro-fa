"""Alpha Vantage News & Sentiment 新聞源。"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone

import httpx

from macro_fa.models import NewsArticle
from macro_fa.providers.base import DataProvider, ProviderError
from macro_fa.providers.cache import ResponseCache

BASE_URL = "https://www.alphavantage.co"
# 宏觀分析相關主題（免費層 NEWS_SENTIMENT 支援 topics 引數）
DEFAULT_TOPICS = "forex,economy_monetary,economy_fiscal,financial_markets"
NEWS_CACHE_TTL = 1800  # 新聞 30 分鐘


class AlphaVantageProvider(DataProvider):
    """英文財經新聞（附帶 AV 情緒評分）。免費層有每日額度，必須走快取。"""

    def __init__(self, api_key: str | None = None, cache: ResponseCache | None = None,
                 timeout: float = 30):
        key = api_key or os.getenv("ALPHA_VANTAGE_API_KEY")
        if not key:
            raise ProviderError(
                "未找到 ALPHA_VANTAGE_API_KEY，請複製 .env.example 為 .env 並填入 key"
            )
        self._key = key
        self._cache = cache or ResponseCache()
        self._timeout = timeout

    def fetch_news(
        self, keywords: list[str] | None = None, lookback_hours: int = 72, limit: int = 100
    ) -> list[NewsArticle]:
        time_from = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime(
            "%Y%m%dT%H%M"
        )
        params = {
            "function": "NEWS_SENTIMENT",
            "topics": DEFAULT_TOPICS,
            "time_from": time_from,
            "limit": str(min(limit, 200)),  # 免費層上限
            "sort": "LATEST",
            "apikey": self._key,
        }
        cache_key = (
            f"av_news_{hashlib.sha256(repr(sorted(params.items())[:-1]).encode()).hexdigest()[:24]}"
        )
        payload = self._cache.get(cache_key, ttl=NEWS_CACHE_TTL)
        if payload is None:
            payload = self._fetch_raw(params)
            self._cache.set(cache_key, payload)

        articles = [parse_article(a) for a in payload.get("feed", [])]
        if keywords:
            kws = [k.lower() for k in keywords]
            articles = [
                a
                for a in articles
                if any(k in (a.headline + " " + a.summary).lower() for k in kws)
            ]
        return articles

    def _fetch_raw(self, params: dict) -> dict:
        try:
            r = httpx.get(BASE_URL + "/query", params=params, timeout=self._timeout)
            r.raise_for_status()
            data = r.json()
        except httpx.HTTPError as e:
            raise ProviderError(f"Alpha Vantage 請求失敗（網路）: {e}") from e
        except ValueError as e:
            raise ProviderError(f"Alpha Vantage 響應不是 JSON: {e}") from e
        if "feed" not in data:
            reason = data.get("Note") or data.get("Information") or list(data.keys())
            raise ProviderError(f"Alpha Vantage 返回異常（額度/引數？）: {reason}")
        return data


def parse_article(raw: dict) -> NewsArticle:
    """AV 原始文章 → NewsArticle。純函式，離線可測。"""
    title = raw.get("title", "").strip()
    digest = hashlib.sha1((raw.get("url") or title).encode()).hexdigest()[:16]
    published_at = datetime.strptime(raw["time_published"], "%Y%m%dT%H%M%S").replace(
        tzinfo=timezone.utc
    )
    return NewsArticle(
        id=f"av_{digest}",
        headline=title,
        summary=raw.get("summary", ""),
        published_at=published_at,
        source=raw.get("source", ""),
        url=raw.get("url", ""),
        sentiment_label=(raw.get("overall_sentiment_label") or "").lower(),
        sentiment_score=float(raw.get("overall_sentiment_score") or 0.0),
    )
