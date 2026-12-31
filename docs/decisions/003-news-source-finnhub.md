# ADR-003：新聞源 = Finnhub 免費層（2026-12-13）

- 狀態：已接受（替換計劃中的 Alpha Vantage 首選方案）

## 決策

英文新聞源用 **Finnhub 免費層**（`/news?category=general|forex|crypto`），複用使用者 sentiment-spy 專案已有 key。
Alpha Vantage 新聞端點（NEWS_SENTIMENT）保留 provider 實現，但降為可選（需 Premium $49.99/月，Phase 1 暫緩）。

## 背景（實測）

- AV 免費 key 調 NEWS_SENTIMENT 返回 "This is a premium endpoint"——免費層不含新聞
- GDELT DOC API 免費但無 key 限速 5 秒/請求，Phase 1 手動跑太慢
- Finnhub 免費層含市場新聞（general/forex/crypto 分類），使用者已有 key（sentiment-spy 在用），零新增成本

## 後果

1. 新聞無情緒評分（AV/Finnhub 均無）——情緒解讀由 LLM 分析鏈完成，FinBERT 仍為 opt-in 前處理器
2. Finnhub 免費層約 100 條/分類、60 次/分鐘限速——磁碟快取（30 分鐘 TTL）覆蓋 Phase 1 手動執行量
3. `FINNHUB_API_KEY` 進入必填 key 清單；`ALPHA_VANTAGE_API_KEY` 移入可選
4. Phase 3 商業版前重新評估：AV Premium 或 Benzinga 升級路徑不變
