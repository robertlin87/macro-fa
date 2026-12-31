"""新聞候選選擇（P1-05）：主題召回、去重、關鍵事件優先、穩定排序、丟棄原因。

職責（需求書 4.6-4.8）：
- 直接標的詞用英文詞邊界匹配（避免 gold 命中 Goldman）；
- 宏觀主題獨立召回 CPI/PPI/就業/央行決議等，即使標題不含品種詞；
- 同一事件去重（同 ID、同標題轉載），保留獨立觀點；
- 關鍵釋出優先於普通稿，超限時記錄丟棄原因，穩定排序可復現。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from macro_fa.models import NewsArticle

# 宏觀主題 → 召回關鍵詞（不含直接標的詞）
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "inflation": ["cpi", "consumer price", "inflation", "pce", "ppi", "producer price"],
    "employment": ["nonfarm", "payrolls", "unemployment", "jobless", "labor market"],
    "monetary_policy": ["fomc", "fed", "federal reserve", "rate hike", "rate cut",
                        "interest rate", "ecb", "boj", "central bank"],
    "consumption": ["retail sales", "consumer spending", "consumer confidence"],
    "real_yields": ["real yield", "tips", "treasury yield", "bond yield"],
    "growth": ["gdp", "pmi", "manufacturing"],
    "earnings": ["earnings", "quarterly results", "guidance"],
    "liquidity": ["liquidity", "balance sheet", "repo", "money supply"],
    "risk_sentiment": ["risk appetite", "risk aversion", "safe haven", "vix"],
}

# 關鍵釋出事件詞（標題命中視為高優先順序，限額不足時優先保留）
CRITICAL_EVENTS = ["cpi", "ppi", "fomc", "nonfarm", "payrolls", "rate decision",
                   "central bank", "retail sales", "gdp"]


def _match(text: str, word: str) -> bool:
    """英文詞/短語匹配：單詞用詞邊界（避免 gold 命中 Goldman），含空格短語用子串。"""
    if " " in word or not word.isalpha():
        return word.lower() in text.lower()
    return re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE) is not None


def _hit_topics(text: str, topics: list[str]) -> list[str]:
    return [t for t in topics for kw in TOPIC_KEYWORDS.get(t, []) if _match(text, kw)]


def _is_critical(headline: str) -> bool:
    return any(_match(headline, w) for w in CRITICAL_EVENTS)


@dataclass
class SelectionResult:
    selected: list[NewsArticle] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (id, reason)
    candidate_count: int = 0


def select_articles(
    articles: list[NewsArticle],
    *,
    symbol_keywords: list[str],
    topics: list[str],
    policy: str = "legacy",
    limit: int = 60,
) -> SelectionResult:
    """從候選池選擇送模新聞。policy: legacy（現狀對照）| event_aware_v1（新選擇器）。"""
    # 1) 同 ID（來源內）去重
    seen: set[str] = set()
    uniq: list[NewsArticle] = []
    for a in articles:
        if a.id in seen:
            continue
        seen.add(a.id)
        uniq.append(a)

    # 2) 同標題（轉載）去重，保留首發
    seen_headline: dict[str, str] = {}
    kept: list[NewsArticle] = []
    dropped: list[tuple[str, str]] = []
    for a in uniq:
        key = a.headline.strip().lower()
        if key in seen_headline:
            dropped.append((a.id, f"repost_of_{seen_headline[key]}"))
            continue
        seen_headline[key] = a.id
        kept.append(a)

    result = SelectionResult(candidate_count=len(uniq))

    if policy == "legacy":
        matched = [
            a for a in kept
            if any(k.lower() in (a.headline + " " + a.summary).lower() for k in symbol_keywords)
        ]
        matched.sort(key=lambda a: (-a.published_at.timestamp(), a.id))
        for a in kept:
            if not any(k.lower() in (a.headline + " " + a.summary).lower() for k in symbol_keywords):
                dropped.append((a.id, "legacy_not_matched"))
        selected = matched[:limit]
        dropped += [(a.id, "over_limit") for a in matched[limit:]]
    else:  # event_aware_v1
        scored: list[tuple[int, float, str, NewsArticle]] = []
        for a in kept:
            text = a.headline + " " + a.summary
            direct = any(_match(text, k) for k in symbol_keywords)
            topics_hit = _hit_topics(text, topics)
            if _is_critical(a.headline):
                rank = 0
            elif direct:
                rank = 1
            elif topics_hit:
                rank = 2
            else:
                dropped.append((a.id, "not_relevant"))
                continue  # 不相關不進候選，不送模
            scored.append((rank, a.published_at.timestamp(), a.id, a))
        # 優先順序 asc → 時間 desc → id（確定性 tiebreak）
        scored.sort(key=lambda t: (t[0], -t[1], t[2]))
        selected = [t[3] for t in scored[:limit]]
        dropped += [(t[3].id, "over_limit") for t in scored[limit:]]

    result.selected = selected
    result.dropped = dropped
    return result