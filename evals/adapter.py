"""評測介面卡（P1-06）：v2 題庫載入、五檔歸三檔、凍結樣本構造。

職責（需求書 6）：
- 五檔歸三檔只在評分介面卡執行，保留原始五檔分佈；
- v2 題庫結構校驗：唯一性、asset 列舉、split、as_of 時區；
- 從凍結快照 (snapshot_ref → context.json) 構造 MacroContext，供 analyze() 回放。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from macro_fa.models import MacroContext

BIAS_TO_THREES = {
    "strong_bullish": "bullish",
    "bullish": "bullish",
    "neutral": "neutral",
    "bearish": "bearish",
    "strong_bearish": "bearish",
}

ALLOWED_ASSETS = {"EURUSD", "XAUUSD", "SPX500", "BTCUSD", "USDJPY"}
ALLOWED_SPLITS = {"regression", "development", "holdout", "exploratory"}

# 防標籤洩漏哨兵值：人工答案、糾錯、後驗收益分別用唯一字首標記，
# 任何發往模型的請求文字（含 repair）都不得包含這些字首。
SENTINEL_LABEL = "SENTINEL_LABEL_"
SENTINEL_CORRECTION = "SENTINEL_CORRECTION_"
SENTINEL_OUTCOME = "SENTINEL_OUTCOME_"


def check_call_leaks(calls: list[tuple[str, str]]) -> list[str]:
    """檢查一組 (system, user) 呼叫是否含哨兵值；返回違規描述列表。

    calls 由 ReplayLLM.complete_json 記錄，每次真實呼叫一條（含 repair）。
    """
    sentinels = (SENTINEL_LABEL, SENTINEL_CORRECTION, SENTINEL_OUTCOME)
    leaks: list[str] = []
    for i, (system, user) in enumerate(calls):
        for s in sentinels:
            if s in system or s in user:
                leaks.append(f"呼叫 {i}: 洩漏 {s}")
    return leaks


def bias_to_threes(bias: str) -> str:
    """五檔 → 三檔（評分適配）。非法列舉拋錯，不靜默歸併。"""
    if bias not in BIAS_TO_THREES:
        raise ValueError(f"未知 bias 列舉: {bias!r}")
    return BIAS_TO_THREES[bias]


def load_v2_dataset(path: str | Path) -> list[dict]:
    """讀取 v2 題庫索引（陣列）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("v2 題庫頂層必須是陣列")
    return data


def validate_v2_dataset(items: list[dict]) -> list[str]:
    """結構校驗，返回問題列表（空 = 透過）。"""
    problems: list[str] = []
    seen_ids: set[str] = set()
    for i, it in enumerate(items):
        for req in ("id", "asset", "as_of", "event_group_id", "split",
                    "snapshot_ref", "schema_version"):
            if req not in it:
                problems.append(f"[{i}] 缺欄位 {req}")
        if "asset" in it and str(it["asset"]).upper() not in ALLOWED_ASSETS:
            problems.append(f"[{i}] 非法 asset {it['asset']!r}")
        if "split" in it and it["split"] not in ALLOWED_SPLITS:
            problems.append(f"[{i}] 非法 split {it['split']!r}")
        if "id" in it:
            if it["id"] in seen_ids:
                problems.append(f"[{i}] 重複 id {it['id']!r}")
            seen_ids.add(it["id"])
        if "as_of" in it:
            try:
                dt = datetime.fromisoformat(str(it["as_of"]).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    problems.append(f"[{i}] as_of 缺時區")
            except ValueError:
                problems.append(f"[{i}] as_of 非法: {it['as_of']!r}")
    return problems


def load_context(snapshot_ref: str, base_dir: str | Path) -> MacroContext:
    """從 snapshot_ref 指向的 context.json 載入 MacroContext。"""
    path = Path(base_dir) / snapshot_ref
    return MacroContext(**json.loads(path.read_text(encoding="utf-8")))


def load_labels(label_ref: str | None, base_dir: str | Path) -> dict:
    """從 label_ref 讀取評定側標籤（事實錯誤 + 開發者裁決）。缺檔案/未給出返回空佔位。

    這些欄位只在對照結果輸出時使用，絕不進入模型請求（防標籤洩漏）。
    """
    if not label_ref:
        return {}
    path = Path(base_dir) / label_ref
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}