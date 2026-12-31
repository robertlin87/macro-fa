"""輸入格式化：MacroContext → LLM user message（Markdown）。

規範（合併版計劃 §5.3）：
- 資料表格帶 as-of 時間戳（防時區歧義）
- 新聞列表按品種過濾 + 來源標註
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from macro_fa.models import MacroContext

# 只把已確認不由資產報價推算的總經序列送進提示詞，原始快照仍完整保留。
FUNDAMENTAL_SERIES = frozenset({"FEDFUNDS", "CPIAUCSL", "UNRATE", "GDPC1"})


def format_context(ctx: MacroContext) -> str:
    """引擎統一輸入 → 人類可讀 Markdown（餵給 LLM 的 user message 主體）。"""
    as_of = ctx.as_of.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"## 當前時間\n{as_of}", "", f"## 品種：{ctx.symbol}", ""]

    fundamentals = [dp for dp in ctx.data_points if dp.series_id.upper() in FUNDAMENTAL_SERIES]
    if fundamentals:
        lines.append("### 總經資料（期間變化）")
        lines.append("| 指標 | 最新值 | 前值 | 變化 | 單位 |")
        lines.append("|------|--------|------|------|------|")
        for dp in fundamentals:
            change = ""
            if dp.prev_value is not None and dp.prev_value != 0:
                change = f"{dp.value - dp.prev_value:+.4g}"
            lines.append(
                f"| {dp.series_id} | {dp.value:g} | {dp.prev_value if dp.prev_value is not None else '-'} "
                f"| {change} | {dp.unit} |"
            )
        lines.append("")

    if ctx.news:
        lines.append(f"### 近期新聞（{len(ctx.news)} 條）")
        for a in ctx.news:
            t = a.published_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
            lines.append(f'- {t} "{a.headline}" - {a.source}')
            if a.summary:
                lines.append(f"  {a.summary}")
        lines.append("")

    if ctx.risk_events:
        lines.append("### 已知前瞻事件")
        for e in ctx.risk_events:
            lines.append(f"- {e.date}: {e.event}（重要度 {e.importance}）")
        lines.append("")

    lines.append("> 資料快照時間即上方 as-of；新聞均為快照時點前已釋出內容。")
    return "\n".join(lines)


def build_system_prompt(framework_md: str, fewshot_md: str, symbol: str, hint: str) -> str:
    """組裝 System Prompt = 框架文件 + few-shot + 品種提示。

    ⚠️ 字首位元組穩定性：本函式輸出必須對相同輸入完全一致（無時間戳/無隨機性），
    否則 DeepSeek 字首快取全部失效（有單測鎖定）。
    """
    parts = [framework_md.strip()]
    if fewshot_md.strip():
        parts.append("---\n\n## 分析示例（Few-Shot）\n\n" + fewshot_md.strip())
    if hint.strip():
        parts.append(f"---\n\n## 品種專項提示：{symbol}\n\n{hint.strip()}")
    parts.append(
        "---\n\n## 輸出要求\n"
        "所有輸出必須是合法 JSON。方向列舉：strong_bullish / bullish / neutral / "
        "bearish / strong_bearish。"
        "因子方向列舉：bullish / bearish / neutral。等級列舉：high / medium / low。"
        "置信度為 0-100 整數。資訊不足時明確輸出 neutral，不得編造方向。"
    )
    return "\n\n".join(parts)


def fingerprint(text: str) -> str:
    """內容 SHA-256 hex（用於版本/正文一致性檢查與執行留存）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_framework_version(framework_md: str) -> str | None:
    """從框架文件頭部提取版本宣告（如 FRAMEWORK_V1.9）；找不到返回 None。"""
    m = re.search(r"FRAMEWORK_V\d+\.\d+", framework_md[:500])
    return m.group(0) if m else None
