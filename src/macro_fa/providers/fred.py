"""FRED 宏觀資料來源（fredapi）。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from fredapi import Fred

from macro_fa.models import MacroDataPoint
from macro_fa.providers.base import DataProvider, ProviderError
from macro_fa.providers.cache import ResponseCache

SERIES_CACHE_TTL = 3600   # 序列資料 1 小時
META_CACHE_TTL = 7 * 86400  # 系列元資訊（名稱/單位）7 天


class FredProvider(DataProvider):
    """FRED 宏觀時間序列：最近視窗內最新值 + 視窗起點前值。"""

    def __init__(self, api_key: str | None = None, cache: ResponseCache | None = None):
        key = api_key or os.getenv("FRED_API_KEY")
        if not key:
            raise ProviderError("未找到 FRED_API_KEY，請複製 .env.example 為 .env 並填入 key")
        self._fred = Fred(api_key=key)
        self._cache = cache or ResponseCache()

    # -- 元資訊（名稱/單位，長 TTL 快取）------------------------------------
    def _series_meta(self, series_id: str) -> dict:
        key = f"fred_meta_{series_id}"
        payload = self._cache.get(key, ttl=META_CACHE_TTL)
        if payload is None:
            try:
                info = self._fred.get_series_info(series_id)
            except Exception as e:  # noqa: BLE001
                raise ProviderError(f"FRED 系列 {series_id} 不存在或無許可權: {e}") from e
            payload = {
                "title": str(info.get("title", series_id)),
                "units": str(info.get("units", "")),
            }
            self._cache.set(key, payload)
        return payload

    # -- 主介面 --------------------------------------------------------------
    def fetch_macro(self, series_ids: list[str], lookback_days: int) -> list[MacroDataPoint]:
        points = []
        for sid in series_ids:
            meta = self._series_meta(sid)
            payload = self._fetch_series_raw(sid, lookback_days)
            points.append(parse_series(sid, meta, payload, lookback_days))
        return points

    def _fetch_series_raw(self, series_id: str, lookback_days: int) -> dict:
        # 快取鍵含範圍：不同 lookback 拉取的視窗不同，窄範圍結果不能冒充寬範圍
        key = f"fred_series_{series_id}_{lookback_days}"
        payload = self._cache.get(key, ttl=SERIES_CACHE_TTL)
        if payload is not None:
            return payload
        # 視窗下限 62 天：覆蓋月度序列（FEDFUNDS/CPI 等每月一個觀測點），
        # 日度序列用 2x lookback 冗餘視窗保證視窗起點有觀測
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=max(lookback_days * 2, 62))
        try:
            s = self._fred.get_series(
                series_id,
                observation_start=start.strftime("%Y-%m-%d"),
                observation_end=end.strftime("%Y-%m-%d"),
            )
        except Exception as e:  # noqa: BLE001
            raise ProviderError(f"FRED 請求失敗，請檢查 FRED_API_KEY: {e}") from e
        payload = {
            "index": [d.strftime("%Y-%m-%d") for d in s.index],
            "values": [None if v != v else float(v) for v in s.values],  # NaN → None
        }
        self._cache.set(key, payload)
        return payload


def parse_series(series_id: str, meta: dict, payload: dict, lookback_days: int) -> MacroDataPoint:
    """原始載荷 → MacroDataPoint。純函式，離線可測。

    前值 = 上一個有效觀測（跳過 None/NaN 缺口），不是倒數第二個位置。
    末端缺失時取最後有效值；全空或索引長度不一致明確報錯，不發生 float(None)。
    """
    dates = payload.get("index", [])
    values = payload.get("values", [])
    if not dates or not values:
        raise ProviderError(f"FRED 系列 {series_id} 在視窗內無資料")
    if len(dates) != len(values):
        raise ProviderError(
            f"FRED 系列 {series_id} 日期與數值長度不一致（{len(dates)} vs {len(values)}）"
        )

    valid = [
        (datetime.fromisoformat(d).replace(tzinfo=timezone.utc), float(v))
        for d, v in zip(dates, values)
        if v is not None and v == v  # 排除 None 與 NaN
    ]
    if not valid:
        raise ProviderError(f"FRED 系列 {series_id} 在視窗內無有效觀測")

    last_date, last_val = valid[-1]
    prev = valid[-2][1] if len(valid) >= 2 else None
    return MacroDataPoint(
        series_id=series_id,
        series_name=meta["title"],
        value=last_val,
        prev_value=prev,
        unit=meta.get("units", ""),
        date=last_date,
        source="FRED",
    )
