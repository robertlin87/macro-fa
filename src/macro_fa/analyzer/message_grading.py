"""訊息分級（Phase 3 M2）：按品種對每條訊息獨立評級，輸出處理優先順序（不輸出宏觀方向）。

評級只決定"這條訊息對這個品種有多重要、要不要立即核驗/重算"，
絕不提前給多空方向。四級：high / medium / no_effect / unclassified。

複用 news_selection 的主題召回與直接/關鍵匹配能力，但產出的是評級 + 評價記錄欄位，
不是「送模候選」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from macro_fa.analyzer.news_selection import _hit_topics, _is_critical, _match
from macro_fa.models import NewsArticle

RELEVANCE_LEVELS = ("high", "medium", "no_effect", "unclassified")


@dataclass
class ArticleAssessment:
    """一條訊息對一個品種的評價記錄（需求書 M2 §3.3 欄位）。"""

    symbol: str
    article_id: str
    article_version: str
    fact_id: str
    relevance: str  # high / medium / no_effect / unclassified
    reason: str
    evidence_ref: str
    rule_version: str
    assessed_at: str


@dataclass
class GradingResult:
    assessments: list[ArticleAssessment] = field(default_factory=list)
    # 按等級的計數（高/中/無關/未分類）
    counts: dict[str, int] = field(default_factory=dict)
    # 命中超過預算時標記：關鍵事件自身已經超限，此樣本不得視為完整
    critical_overflow: bool = False


def grade_article(
    article: NewsArticle,
    symbol: str,
    *,
    symbol_keywords: list[str],
    topics: list[str],
    rule_version: str = "event_aware_v1",
    assessed_at: datetime | None = None,
) -> ArticleAssessment:
    """對單條訊息按品種評級（M2 核心）。

    判定順序（只依據可離線核對的規則後設資料，不引入模型、不預判方向）：
    1. 內容缺失（無標題/無摘要）→ unclassified；
    2. 命中關鍵釋出事件詞 → high（可信且實質新增，足以改變主因/假設/必須覆蓋的釋出事實）；
    3. 直接命中品種詞或主題召回 → medium（相關但單獨不足以使判斷失效，留作下次候選）；
    4. 其餘 → no_effect（無可辨認傳導路徑）。

    轉載去重不在此處做——這是"評級"，重複事實的歸併由上游事實簇處理，評級不因篇數加權。
    """
    text = article.headline + " " + (article.summary or "")
    ts = (assessed_at or datetime.now(timezone.utc)).isoformat()
    fact_id = article.content_version or article.id

    if not article.headline.strip() and not (article.summary or "").strip():
        level, reason = "unclassified", "內容缺失，無法評級"
    elif _is_critical(article.headline):
        level, reason = "high", f"命中關鍵釋出事件詞，構成必要覆蓋事實：{article.headline!r}"
    elif any(_match(text, k) for k in symbol_keywords):
        level, reason = "medium", "直接命中品種關鍵詞"
    elif _hit_topics(text, topics):
        matched = _hit_topics(text, topics)
        level, reason = "medium", f"命中宏觀主題 {matched}，與品種相關但不足以單獨改向"
    else:
        level, reason = "no_effect", "與該品種無可辨認傳導路徑"

    return ArticleAssessment(
        symbol=symbol,
        article_id=article.id,
        article_version=article.content_version or "v1",
        fact_id=fact_id,
        relevance=level,
        reason=reason,
        evidence_ref=article.original_source or article.source or "",
        rule_version=rule_version,
        assessed_at=ts,
    )


def grade_messages(
    articles: list[NewsArticle],
    symbol: str,
    *,
    symbol_keywords: list[str],
    topics: list[str],
    rule_version: str = "event_aware_v1",
    critical_limit: int | None = None,
    assessed_at: datetime | None = None,
) -> GradingResult:
    """對一組訊息按品種評級，彙總計數；關鍵項超限標記 critical_overflow（M2 §3.4）。"""
    results = GradingResult()
    high_count = 0
    for a in articles:
        assess = grade_article(
            a, symbol, symbol_keywords=symbol_keywords, topics=topics,
            rule_version=rule_version, assessed_at=assessed_at,
        )
        results.assessments.append(assess)
        results.counts[assess.relevance] = results.counts.get(assess.relevance, 0) + 1
        if assess.relevance == "high":
            high_count += 1
    if critical_limit is not None and high_count > critical_limit:
        results.critical_overflow = True
    return results