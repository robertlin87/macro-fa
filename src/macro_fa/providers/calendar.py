"""經濟日曆來源（Phase 3 M1）：biquote 經濟日曆 REST。

介面（免費、無 key）：
  GET https://biquote.io/api/calendar?importance=high&countries=US,EU
返回 JSON 陣列，每項含 time/actual/forecast/previous/revisedPrevious/importance/timeMode 等。

欄位對映 → EconomicEvent（我們的期限語義）：
  - time → scheduled_at / released_at（published 後落入 actual）
  - actual/forecast/previous/revisedPrevious → 對應數值欄位
  - importance → 保留為 evidence_ref（EconomicEvent 無 importance 欄位，待契約升版前不擴欄位）
  - null 表示「無值」，不是零。

規則：離線測試用錄製快照；真實拉取網路訪問，標 slow 手動觸發。
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx

from macro_fa.models import EconomicEvent
from macro_fa.providers.base import DataProvider, ProviderError
from macro_fa.providers.cache import ResponseCache

BASE_URL = "https://biquote.io/api/calendar"
CALENDAR_CACHE_TTL = 900  # 15 分鐘


def _parse_dt(s: str) -> datetime:
    """ISO 時間 → aware datetime（UTC）。缺時區按 UTC 處理。"""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def parse_calendar_item(raw: dict) -> EconomicEvent:
    """biquote 單條 → EconomicEvent。純函式，離線可測。

    事件 id 用 eventId；revision_id 用「初值」佔位（日曆源不傳修訂鏈，多版本由
    event_repo 在拿到後續值時推進）。importance 不在 EconomicEvent 契約內，
    暫寫入 source_ref 作為證據引用，不擴凍結契約。
    """
    event_id = str(raw.get("eventId") or raw.get("name") or "")
    if not event_id:
        raise ValueError("日曆條目缺 eventId/name")

    time_raw = raw.get("time")
    scheduled = _parse_dt(time_raw) if time_raw else None
    # biquote 未區分發布已發生與否；有 actual 值即視為已公佈（released ≈ scheduled）
    published = scheduled if raw.get("actual") is not None else None

    def _num(k: str) -> float | None:
        v = raw.get(k)
        return float(v) if v is not None else None

    return EconomicEvent(
        release_id=event_id,          # 日曆單條即一個釋出批次
        event_id=event_id,
        revision_id="initial",
        region=str(raw.get("countryCode") or ""),
        indicator=str(raw.get("name") or ""),
        period="",
        basis="",
        adjustment="",
        unit=str(raw.get("unit") or ""),
        scheduled_at=scheduled,
        released_at=published,
        first_seen_at=datetime.now(timezone.utc),
        forecast=_num("forecast"),
        actual=_num("actual"),
        previous=_num("previous"),
        previous_revised=_num("revisedPrevious"),
        source="biquote",
        source_ref=f"importance={raw.get('importance')};timeMode={raw.get('timeMode')}",
    )


class BiquoteCalendarProvider(DataProvider):
    """biquote 經濟日曆。免費無 key；僅實現 fetch_calendar，不實現 fetch_macro/news。"""

    def __init__(self, cache: ResponseCache | None = None, timeout: float = 30):
        self._cache = cache or ResponseCache()
        self._timeout = timeout

    def fetch_calendar(
        self,
        countries: list[str] | None = None,
        importance: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[EconomicEvent]:
        params: dict[str, str] = {}
        if countries:
            params["countries"] = ",".join(countries)
        if importance:
            params["importance"] = importance
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date

        cache_key = "biquote_calendar_" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        payload = self._cache.get(cache_key, ttl=CALENDAR_CACHE_TTL)
        if payload is None:
            try:
                r = httpx.get(BASE_URL, params=params, timeout=self._timeout)
                r.raise_for_status()
                data = r.json()
            except httpx.HTTPError as e:
                raise ProviderError(f"biquote 日曆請求失敗（網路）: {e}") from e
            except ValueError as e:
                raise ProviderError(f"biquote 日曆響應不是 JSON: {e}") from e
            if not isinstance(data, list):
                raise ProviderError(f"biquote 日曆返回異常: {str(data)[:100]}")
            payload = {"items": data}
            self._cache.set(cache_key, payload)

        events: list[EconomicEvent] = []
        for raw in payload["items"]:
            try:
                events.append(parse_calendar_item(raw))
            except (KeyError, TypeError, ValueError):
                continue  # 單條畸形跳過，不阻斷整批
        return events