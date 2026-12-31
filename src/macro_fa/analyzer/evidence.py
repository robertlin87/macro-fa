"""證據校驗（純函式，離線可測）：預期差、截止時點、行情時效、口徑與地區。

職責（需求書 P1-04 / Phase 3 M1）：
- 區分「較前值變化」與「較預期差」，兩個比較不能混用；
- 預期只有在其觀測時間嚴格早於實際公佈時才可參與比較；
- 未來實際值、過期報價不得進入當時證據；
- 修訂值不覆蓋歷史初值；
- 同批分項不串值、地區不錯配、日曆只保留視窗內前瞻事件。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from macro_fa.models import EconomicEvent, QuoteEvidence

# 地區程式碼 → 指向該地區的強詞（用於 T12 地區錯配檢測）
REGION_TERMS: dict[str, list[str]] = {
    "US": ["us", "u.s.", "america", "federal reserve", "fed"],
    "EU": ["euro", "eurozone", "ecb", "european"],
    "UK": ["uk", "u.k.", "britain", "british", "bank of england", "boe"],
    "JP": ["japan", "japanese", "boj", "bank of japan"],
    "DE": ["german", "germany", "bundesbank"],
    "CN": ["china", "chinese", "pboc"],
}


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def compute_deviations(e: EconomicEvent) -> dict:
    """計算較前值變化與預期差，各自附可比性標記。

    返回 {vs_previous, vs_forecast, previous_comparable, forecast_comparable}。
    較前值與預期差是兩個不年增率較：前者是「趨勢是否延續」，後者是「是否超預期」。
    """
    res = {
        "vs_previous": None,
        "vs_forecast": None,
        "previous_comparable": False,
        "forecast_comparable": False,
    }
    if e.actual is not None and e.previous is not None:
        res["vs_previous"] = e.actual - e.previous
        res["previous_comparable"] = True
    if e.actual is not None and e.forecast is not None and _forecast_usable(e):
        res["vs_forecast"] = e.actual - e.forecast
        res["forecast_comparable"] = True
    return res


def _forecast_usable(e: EconomicEvent) -> bool:
    """預期可參與預期差比較：有觀測時間，且嚴格早於實際公佈（若已知）。"""
    if e.forecast_observed_at is None:
        return False
    if e.released_at is not None:
        obs = _utc(e.forecast_observed_at)
        rel = _utc(e.released_at)
        if obs is not None and rel is not None and obs >= rel:
            return False  # 預測觀測不得晚於或等於實際公佈
    return True


def is_known_at(e: EconomicEvent, as_of: datetime) -> bool:
    """該事件的初值是否在 as_of 時點已知（已公佈且不晚於截止）。"""
    rel = _utc(e.released_at)
    if rel is None:
        return False
    return rel <= _utc(as_of)  # type: ignore[operator]


def quote_is_fresh(q: QuoteEvidence, as_of: datetime, max_age_s: float) -> bool:
    """報價在 as_of 向前 max_age_s 內才視為新鮮（T15）。"""
    qt = _utc(q.quoted_at)
    if qt is None:
        return False
    age = (_utc(as_of) - qt).total_seconds()  # type: ignore[operator]
    return 0.0 <= age <= max_age_s


def same_basis(a: EconomicEvent, b: EconomicEvent) -> bool:
    """T11：兩個釋出是否同一比較口徑（指標 + 所屬期 + 年增率月增率 + 季調 + 單位）。

    不同口徑的兩個值不能互相配預期，也不能當作同一事件去重。
    """
    return (
        a.indicator == b.indicator
        and a.period == b.period
        and a.basis == b.basis
        and a.adjustment == b.adjustment
        and a.unit == b.unit
    )


def regions_in_text(text: str) -> list[str]:
    """T12 輔助：返回文字中出現的地區程式碼（命中對應強詞）。"""
    low = text.lower()
    found: list[str] = []
    for code, terms in REGION_TERMS.items():
        if any(t in low for t in terms):
            found.append(code)
    return found


def entity_mismatch(event_region: str, evidence_text: str) -> list[str]:
    """T12：證據文字指向的其他地區，與事件宣告地區衝突的部分。

    返回衝突地區列表（空 = 無錯配）。例如英國製造業 PMI 的事件下，
    解釋文字寫的是「German manufacturing」，返回 ['DE']，標記 entity_mismatch。
    """
    return [r for r in regions_in_text(evidence_text) if r != event_region]


def in_forward_window(scheduled_at: datetime, as_of: datetime, horizon_days: int = 7) -> bool:
    """T16：已知安排是否落在 (as_of, as_of + horizon_days] 內。

    只接受帶時區且嚴格晚於 as_of 的安排；只有日期或無時區、無法判斷同日先後的一律不進。
    """
    s = scheduled_at
    a = as_of
    # 無時區的盤中時間不能判斷先後，不猜時刻
    if s.tzinfo is None or a.tzinfo is None:
        return False
    s = s.astimezone(timezone.utc)
    a = a.astimezone(timezone.utc)
    if s <= a:
        return False
    return s <= a + timedelta(days=horizon_days)