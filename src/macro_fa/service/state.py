"""釋出狀態核心（Phase 3 M4/M5）：方向連續性維護與改向依據編碼（純函式，離線可測）。

職責邊界：
- 維護公開三檔 `bias_since` 與內部五檔 `raw_bias_since` 的連續性起點（需求書 M5 §6.4）；
- 區分觸發原因 `trigger_codes`（為什麼重算）與改向依據 `change_reason_codes`（為什麼改向）；
- 無依據翻向判定（需求書 M5 §6.3）：同證據、同截止、同配置下方向翻轉且無改向依據 → 待複核。

這些是純函式，不依賴 PostgreSQL；真實持久化在 publication 儲存層完成。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# 公開三檔：強多/普通多 → bullish，強空/普通空 → bearish，其餘 neutral
BULLISH_BIASES = {"strong_bullish", "bullish"}
BEARISH_BIASES = {"strong_bearish", "bearish"}

# 改向依據（六種可選；缺依據 = unattributed）
CHANGE_REASON_CODES = (
    "new_fact",
    "forecast_revision",
    "fact_correction",
    "assumption_invalidated",
    "reinterpretation",
    "unattributed",
)

# 觸發原因（為什麼重算；scheduled_check 只是觸發，不是改向依據）
TRIGGER_CODES = (
    "scheduled_check",   # 例行巡檢/倒計時
    "release",           # 公佈後核對
    "news_high",         # 重大新聞
    "expiry",            # 到期重新整理
    "source_health",     # 來源健康恢復
)


def to_public_bias(bias: str) -> str:
    """五檔 → 公開三檔。非法列舉拋錯，不靜默歸併。"""
    if bias in BULLISH_BIASES:
        return "bullish"
    if bias in BEARISH_BIASES:
        return "bearish"
    if bias == "neutral":
        return "neutral"
    raise ValueError(f"未知 bias 列舉: {bias!r}")


def _same_public(a: str, b: str) -> bool:
    return to_public_bias(a) == to_public_bias(b)


def _same_raw(a: str, b: str) -> bool:
    return a == b


@dataclass
class PublishedBias:
    """一次成功釋出的方向狀態（用於連續性計算）。"""

    symbol: str
    bias: str  # 五檔
    available_at: datetime      # 結果首次可供讀取的時間（連續性起點以它起算）
    valid_until: datetime       # 有效截止
    trigger_codes: list[str] = field(default_factory=list)
    change_reason_codes: list[str] = field(default_factory=list)
    # 連續性起點（由 update_continuity 填充）
    bias_since: datetime | None = None
    raw_bias_since: datetime | None = None


@dataclass
class Gap:
    """跨次斷檔記錄：上一段結束位置與斷檔原因。"""

    from_available_at: datetime
    to_available_at: datetime | None
    reason: str


def update_continuity(
    history: list[PublishedBias],
    new: PublishedBias,
) -> PublishedBias:
    """把一次新發布 append 進歷史，計算其 bias_since / raw_bias_since。

    規則（需求書 M5 §6.4）：
    - 首次：以 available_at 起算；
    - 連續同向重新整理：不重置；
    - 強多變普通偏多（或強空變普通空）：公開三檔不變、重置五檔 raw 起點；
    - 進入或離開 neutral：重置兩者；
    - 單純暫停：不重置（暫停不代表方向改變）；
    - 晚於舊 valid_until（斷檔）：重置兩者，視為新一段。
    """
    if not history:
        new.bias_since = new.available_at
        new.raw_bias_since = new.available_at
        return new

    prev = history[-1]
    # 斷檔：新的 available_at 晚於上一段有效截止（無縫銜接 = 上一 valid_until 恰好是新起點）
    if new.available_at > prev.valid_until:
        new.bias_since = new.available_at
        new.raw_bias_since = new.available_at
        return new

    # 同一公開方向：公開起點延續
    if _same_public(prev.bias, new.bias):
        new.bias_since = prev.bias_since
        # 五檔起點：強↔普通變化時只重置 raw
        if _same_raw(prev.bias, new.bias):
            new.raw_bias_since = prev.raw_bias_since
        else:
            new.raw_bias_since = new.available_at
    else:
        # 公開方向變了（含進出 neutral）
        new.bias_since = new.available_at
        new.raw_bias_since = new.available_at
    return new


def is_unattributed_flip(prev: PublishedBias | None, new: PublishedBias) -> bool:
    """M5 §6.3：相同截止點/配置下無依據的方向翻轉 → 待複核，不直接釋出。

    只有存在前一次同 symbol 的釋出、公開方向變了、且改向依據裡沒有任何一條
    可歸因碼（六種中除了 unattributed 之外的）時，才判為待複核。
    """
    if prev is None:
        return False
    if _same_public(prev.bias, new.bias):
        return False  # 沒翻向
    attributable = {c for c in new.change_reason_codes if c != "unattributed"}
    return len(attributable) == 0