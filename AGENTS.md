# AGENTS.md — AI 協作指令

## 專案定位

Phase 1 是核心引擎驗證實驗：LLM 按開發者本人宏觀分析框架輸出 5 品種（EURUSD/XAUUSD/SPX500/BTCUSD/USDJPY）方向判斷，用評測數字回答"準不準、哪些品種準、什麼場景準"。不是產品。

## 硬性規則

- **測試全離線**：不發真實 API 請求、不載入真實模型。外部依賴用 stub + 錄製 fixtures（tests/fixtures/）。真實 API 冒煙標 `slow` marker，手動觸發。
- **輸出契約唯一來源**：`src/macro_fa/schemas/contract.py`（W1 凍結，ADR-001）。任何欄位變更 = 契約升版本 + 全量評測。
- **prompt 檔案是資料不是程式碼**：`prompts/fa-framework.md` 與 `prompts/few-shot-examples.md` 的修改必須升 FRAMEWORK 版本號並跑全量評測對比。
- **資料來源不限語言、按權威性篩選**（2026-12-14 使用者改版，替代原"只用英文"規則）：英文為主（美國/歐元區/日本），中文可用但僅限權威來源（持牌證券商/交易所研究所正式研報等）；中文自媒體/博文/論壇一律排除。詳見 fa-framework.md V1.2 來源權重表。
- **時間全鏈路 UTC**：儲存與 LLM 輸入輸出統一 UTC，本地時區僅用於展示。
- **不自動 git commit**：提交前展示變更摘要，等確認。

## 關鍵決策（理由見 docs/decisions/）

- 雙模式引擎：live（實時拉數）/ replay（考題集儲存 context 直接注入，不觸網）
- LLM：**DeepSeek 主**（deepseek-v4-pro @ tokease.cn 中轉站，思考型，max_tokens ≥2000；詳見 ADR-002）+ Claude/OpenAI 備（一行配置切換）
- 新聞源：**Finnhub 免費層**（AV 新聞端點需 Premium，Phase 1 暫緩；ADR-003）
- Langfuse v3 自託管全家桶（postgres+clickhouse+redis+minio，官方已不支援 postgres-only）
- FinBERT opt-in，預設關
- PostgreSQL 為分析結果唯一事實源，JSONL 為人類可讀留檔
- 預算：DeepSeek 換用後 Phase 1 LLM 費用預期 < $20（原預算 $300 上限保留）

## 參考專案

e:\VibeCoding\sentiment-spy：CLI/配置/測試約定來源（不依賴其執行）。
