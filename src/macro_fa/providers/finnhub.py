"""Finnhub 新聞源（免費層 market news：general/forex/crypto 分類）。"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx

from macro_fa.models import NewsArticle
from macro_fa.providers.base import DataProvider, ProviderError
from macro_fa.providers.cache import ResponseCache

BASE_URL = "https://finnhub.io/api/v1"
# 宏觀分析關注的分類（免費層可用）
CATEGORIES = ["general", "forex", "crypto"]
NEWS_CACHE_TTL = 1800  # 30 分鐘


class FinnhubProvider(DataProvider):
    """英文財經新聞（免費層）。無情緒評分——情緒解讀由 LLM 分析鏈完成。"""

    def __init__(self, api_key: str | None = None, cache: ResponseCache | None = None,
                 timeout: float = 30):
        key = api_key or os.getenv("FINNHUB_API_KEY")
        if not key:
            raise ProviderError(
                "未找到 FINNHUB_API_KEY，請複製 .env.example 為 .env 並填入 key"
            )
        self._key = key
        self._cache = cache or ResponseCache()
        self._timeout = timeout

    def fetch_news(
        self, keywords: list[str] | None = None, lookback_hours: int = 72, limit: int = 100
    ) -> list[NewsArticle]:
        """多分類拉取 → 按時間視窗過濾 → 關鍵詞過濾 → 合併去重。"""
        cutoff = datetime.now(timezone.utc).timestamp() - lookback_hours * 3600
        seen: set[str] = set()
        articles: list[NewsArticle] = []
        for category in CATEGORIES:
            payload = self._fetch_category(category)
            for raw in payload:
                try:
                    a = parse_article(raw)
                except (KeyError, TypeError, ValueError):
                    continue  # 畸形條目跳過
                if a.published_at.timestamp() < cutoff:
                    continue
                if a.id in seen or not a.headline:
                    continue
                seen.add(a.id)
                articles.append(a)
        articles.sort(key=lambda a: a.published_at, reverse=True)
        if keywords:
            kws = [k.lower() for k in keywords]
            articles = [
                a
                for a in articles
                if any(k in (a.headline + " " + a.summary).lower() for k in kws)
            ]
        return articles[:limit]

    def _fetch_category(self, category: str) -> list[dict]:
        key = f"finnhub_news_{category}"
        payload = self._cache.get(key, ttl=NEWS_CACHE_TTL)
        if payload is None:
            try:
                r = httpx.get(
                    BASE_URL + "/news",
                    params={"category": category, "token": self._key},
                    timeout=self._timeout,
                )
                r.raise_for_status()
                data = r.json()
            except httpx.HTTPError as e:
                raise ProviderError(f"Finnhub 請求失敗（網路）: {e}") from e
            except ValueError as e:
                raise ProviderError(f"Finnhub 響應不是 JSON: {e}") from e
            if not isinstance(data, list):
                reason = str(data)[:100]
                raise ProviderError(f"Finnhub 返回異常（key 無效？）: {reason}")
            payload = data
            self._cache.set(key, payload)
        return payload


def parse_article(raw: dict) -> NewsArticle:
    """Finnhub 原始文章 → NewsArticle。純函式，離線可測。

    空標題/缺關鍵欄位拋 ValueError——由 provider 層捕獲跳過畸形條目。
    """
    headline = str(raw.get("headline") or "").strip()
    if not headline:
        raise ValueError("empty headline")
    published_at = datetime.fromtimestamp(int(raw["datetime"]), tz=timezone.utc)
    return NewsArticle(
        id=f"fh_{raw['id']}",
        headline=headline,
        summary=str(raw.get("summary") or ""),
        published_at=published_at,
        source=str(raw.get("source") or ""),
        url=str(raw.get("url") or ""),
        sentiment_label="",   # Finnhub 無情緒評分；解讀交給分析鏈
        sentiment_score=0.0,
    )
