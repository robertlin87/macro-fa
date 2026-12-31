# Handoff 文件（AI 接手指南）

> 更新：2026-12-14 | 給下一個接手本專案的 AI：先讀本文件 + AGENTS.md + docs/decisions/，再動手。
> 本文件是交接時的唯一事實源，比對話記錄可靠。

---

## 1. 專案是什麼（30 秒版）

「FA 宏觀分析 AI 系統」Phase 1：讓 LLM 按**開發者本人的分析框架**，對 5 個品種（EURUSD/XAUUSD/SPX500/BTCUSD/USDJPY）輸出宏觀多空偏向（5 檔 + 置信度 + 依據）。Phase 1 是**實驗不是產品**：用評測數字回答"準不準、哪些品種準"，決定是否進 Phase 2。

- 完整規劃：`C:\Users\ASUS\.claude\plans\ai-phrase1-happy-fern.md`（已批准的執行計劃）
- 使用者身份：**交易/量化背景但非程式設計師**。溝通必須大白話中文，技術名詞先解釋，不用縮寫黑話（如"P 軌"曾引發困惑）
- 倉庫：https://github.com/robertlin87/macro-fa（**private**，main 分支）
- 使用者寫作中：`prompts/fa-framework.md`（框架文件，已完成初稿）、`prompts/few-shot-examples.md`（使用者正在寫）

## 2. 當前進度（2026-12-14）

**已完成：**
- W1 骨架 + 輸出契約（5 檔升級版，ADR-001 v1.1）+ 環境（Python 3.13 venv、Docker、全部 API key）
- W2 資料管線：FRED（fredapi，62 天自適應視窗）、Finnhub（免費新聞，general/forex/crypto 三頻道）、磁碟快取、formatter
- W3 引擎（v1）：LLM 抽象層（DeepSeek 主 + OpenAI 相容）、5 步鏈 + 單呼叫變體、校驗門（repair ≤2）、orchestrator、Langfuse 追蹤、PG 儲存 + JSONL 留檔、CLI（doctor/symbols/fetch/analyze/analyze-all）
- **第一份真實分析已跑通**（EURUSD bearish 88，全鏈路三層對賬透過）
- 49 個離線測試全綠；已推送 GitHub（commit b42db51）

**待完成（按優先順序）：**

| # | 事項 | 說明 |
|---|---|---|
| 1 | **引擎流程重構**（最重要） | 把通用 5 步鏈改成使用者框架的流程：逐條新聞評分（1-5 分 + EIF + 單條置信度）→ CSS 加權聚合 → 5 檔判定。詳見 §6 |
| 2 | 等使用者寫完 few-shot-examples.md | 寫完後：通讀審查 → 升 FRAMEWORK 版本 → 跑評測基線 |
| 3 | 評測系統（W4） | promptfoo harness（gen_tests.py/run_eval.py/assertions.py 尚未寫），python provider 調引擎 replay 路徑 |
| 4 | 考題集（W4） | 等使用者移交 30+ 條歷史記錄；規範化流水線 + 後見之明三道檢查（validate_eval.py 未寫） |
| 5 | 評分追蹤（W5） | outcomes 表價格匯入（import_outcomes.py 未寫）、scoring.py、中性閾值（需與使用者確認） |
| 6 | 驗證報告（W6） | report.py、go/no-go 決策 |
| 7 | 可選：FinBERT opt-in | 使用者問過。結論：LLM 判斷已優於詞典法（使用者框架引用的 ECB 2026 研究也支援），Phase 1 不加 |

## 3. 關鍵架構與檔案地圖

```
src/macro_fa/
├── schemas/contract.py      # ★ 唯一輸出契約（ADR-001 v1.1，bias 已升 5 檔）
├── schemas/steps.py         # 5 步中間模型 + FinalDraft（重構時會被替換/擴充套件）
├── models.py                # MacroContext/MacroDataPoint/NewsArticle（引擎統一輸入）
├── analyzer/
│   ├── orchestrator.py      # analyze() 唯一入口（Phase 2 FastAPI 直接嵌入此模組）
│   ├── formatter.py         # context → LLM user message；build_system_prompt（字首位元組穩定，有單測）
│   ├── pipeline.py          # 當前：通用 5 步鏈 + 單呼叫變體 ★ 需按使用者框架重寫
│   ├── gate.py              # 校驗門：解析失敗 → repair 重試 ≤2 → GateError
│   └── parser.py            # parse_model / assemble_output
├── llm/
│   ├── base.py              # LLMClient ABC + LLMResult + 錯誤層級
│   ├── openai_compat.py     # DeepSeek/OpenAI 客戶端（json_object、finish_reason 分類、重試）
│   └── budget.py            # token 累計 data/cache/budget.json，$10 預警線
├── providers/               # fred / finnhub / alphavantage(預留,需Premium) / cache(磁碟TTL)
├── observability/langfuse_tracer.py  # v5 SDK：start_as_current_observation（不是 start_observation！）
└── storage/repo.py          # PG 插入（宕機降級返回 None）+ JSONL 留檔
config/config.yaml           # provider=deepseek, model=deepseek-v4-pro, base_url=https://tokease.cn/v1
config/symbols.yaml          # 每品種 macro_series + news_keywords + analysis_hint（hint 待使用者填）
docker-compose.yml           # Langfuse v3 全家桶 + 業務 PG（macrofa-pg 埠 5433）
docker/initdb/001_schema.sql # assets/analysis_runs/outcomes/scores
```

**核心不變式：**
- 契約唯一來源 `schemas/contract.py`；欄位變更 = 升版本 + 全量評測（ADR-001）
- 測試全離線（stub + 錄製 fixtures）；真實 API 冒煙標 `slow` marker
- 時間全鏈路 UTC；資料來源只用英文
- 不自動 git commit/push（使用者要求時執行；提交前展示摘要；message 英文 + Co-Authored-By 行）

## 4. 環境與執行

**本機（Windows 11）：**
- Python：僅全域性 3.15（無用）；專案 venv = **3.13.18**（`.venv/`），所有 python 一律用 `.venv/Scripts/python.exe`
- uv：未在 PATH（Git Bash），用 `python -m uv`；**坑**：`python -m uv pip install` 會把全域性 3.15 當目標環境，必須加 `--python .venv/Scripts/python.exe`
- 編碼：PowerShell 是 GBK 內碼表，直接 `python scripts/xxx.py` 前設 `PYTHONUTF8=1`；`macro-fa` CLI 已內建 UTF-8 處理
- Node v26 ✓（promptfoo 可用，尚未配置）

**常用命令（Git Bash）：**
```bash
.venv/Scripts/macro-fa.exe doctor          # 環境自檢
.venv/Scripts/macro-fa.exe symbols         # 品種清單
.venv/Scripts/macro-fa.exe fetch EURUSD    # 拉資料（不跑 LLM）
.venv/Scripts/macro-fa.exe analyze EURUSD  # 完整分析（5 步鏈，約 2-3 分鐘）
.venv/Scripts/python.exe -m pytest -q      # 49 個離線測試
docker compose -f /e/VibeCoding/FA/docker-compose.yml up -d   # 起服務
docker compose -f /e/VibeCoding/FA/docker-compose.yml ps      # 狀態
```

**Docker 服務**（Docker VMM 後端，非 WSL2）：fa-langfuse-web(3000)、fa-langfuse-worker、fa-postgres(5432, langfuse 庫)、fa-clickhouse(8123/9000)、fa-redis、fa-minio(9090/9091)、fa-macrofa-pg(5433, 業務庫)。

**金鑰狀態**（全部在 `.env`，不入 git）：
- DEEPSEEK_API_KEY ✓（中轉站 tokease.cn，deepseek-v4-pro，思考型）
- FRED_API_KEY ✓ / FINNHUB_API_KEY ✓（複用自 sentiment-spy 專案，使用者已授權讀取）
- ALPHA_VANTAGE_API_KEY ✓ 但**新聞端點需 Premium，未訂閱**（ADR-003）
- Langfuse 自動初始化：登入 admin@local.dev / 密碼見 .env（LANGFUSE_INIT_USER_PASSWORD）；專案 "Phase 1"；PUBLIC/SECRET key 已在 .env

## 5. 已知坑（接手必讀，都是我踩過的）

1. **deepseek-v4-pro 是思考型模型**：先輸出 reasoning 再輸出 content。`max_tokens` 太小（<2000）思考吃光預算 → content 為空 → LLMResponseError。每步 max_tokens 預設 4000。
2. **中轉站行為**：`response_format: json_object` 支援 ✓，但模型名/額度可能變；doctor 探測失敗先懷疑中轉站。
3. **FRED 月度序列**：FEDFUNDS/CPIAUCSL 是月度資料（每月一個點），抓取視窗已自適應放寬到 62 天。舊空結果可能仍在磁碟快取（data/cache/，1h TTL）——排查"視窗內無資料"先清快取。
4. **Langfuse v3 強制全家桶**：ClickHouse/Redis/MinIO 缺一不可（postgres-only 已死）；**CLICKHOUSE_CLUSTER_ENABLED 必須顯式 "false"**（否則遷移報 ON CLUSTER/Zookeeper 錯，web 容器重啟迴圈）。
5. **Langfuse v5 SDK**：`start_observation` 返回物件**不支援 with 協議**，必須用 `start_as_current_observation`（已修）。trace 資料落在 ClickHouse 的 events_core/events_full/billable_events 表（不是舊 observations 表）。v4.97 的 /api/public/traces 查詢介面不可用（events_only 模式），對賬用 ClickHouse 計數。
6. **系統代理攔截 localhost**：本機有系統代理，httpx 打 localhost 會假陽性；探本機服務用 `trust_env=False`（check.py 已處理）。
7. **GBK 亂碼**：所有新 CLI/指令碼輸出中文必須 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`。
8. **`.env` 有 user 紅線**：修改 .env/金鑰/git push 前與使用者確認（但使用者此前已授權本輪配置）。
9. **FRED 資料修訂**：live 拉的是修訂後資料；考題集 replay 必須用儲存的當日快照（不觸網）。
10. **Langfuse 首次啟動已自動初始化**：LANGFUSE_INIT_* 只在空庫時生效，勿改這些變數。

## 6. ★ 最重要的工作：引擎流程重構

**背景**：使用者寫的 fa-framework.md（已通讀）定義了一套**新聞情緒方法論**，與當前引擎的通用 5 步宏觀鏈不一致。使用者已確認契約升 5 檔（方案 B）。引擎必須按框架重寫。

**使用者框架流程（fa-framework.md 結構）：**
1. 單條新聞評分：事件型別（結構性/熱度/新鮮度 → EIF 幾何合成）+ 事實提取 + 四維情緒訊號 → 1-5 分 + 單條置信度（0-1）
2. 聚合：過濾去重 → CSS = Σ(w_i × s_mapped_i) / Σ(w_i)，w_i = 來源權重 × 時間衰減 × 單條置信度 × EIF
3. 判定：CSS 閾值表（±0.50 Strong / ±0.25 方向 / 中間 Neutral）+ 附加條件（置信度≥0.70、方向佔比）→ 5 檔
4. 綜合置信度 = 一致性 × 資訊充分性 × 來源質量（三個維度分相乘）
5. 輸出模板（第六部分）：資料摘要 / CSS / 判定 / 驅動因子表 / 風險與不確定性 / 單條明細
6. 外匯特殊規則：**CSS_final = CSS_貨幣A − CSS_貨幣B**（EURUSD 需分別聚合美元側與歐元側新聞再相減！）
7. 技術面融合（第四部分）：Phase 1 無技術面資料輸入 → 輸出模板該節標註"未提供"或跳過

**建議的新 pipeline 設計（接手 AI 需實現，可與使用者確認後微調）：**
- **呼叫 1（評分）**：系統提示=框架文件+few-shot，user=新聞列表+品種 → 輸出所有新聞的評分陣列（每條：編號/事實/情緒分/EIF/置信度/來源型別），JSON 模型為列表
- **呼叫 2（聚合判定）**：輸入=呼叫1結果 → 執行過濾去重、CSS 計算（含外匯雙貨幣拆分）、5 檔判定、綜合置信度 → 輸出契約所需欄位（bias=判定檔、confidence=綜合置信度×100 取整、key_drivers=驅動因子表對映、reasoning_chain=推導過程、key_assumptions=資訊盲點/反向訊號、risk_events_next_7d=前瞻事件）
- FRED 宏觀資料保留為背景輸入（formatter 已提供資料表；框架原則 5"僅依賴提供文字"與宏觀資料不衝突——資料也是提供的輸入）
- steps.py 的中間模型需重寫為：ArticleScore（陣列元素）、AggregationVerdict；舊 Step1-5 模型遷移或刪除
- **置信度口徑差異要注意**：框架綜合置信度是 0-1（三維相乘），契約 confidence 是 0-100 int——建議保留框架計算過程寫入 payload/推理鏈，契約 confidence 對映為 ×100
- 完成後必須：跑全量離線測試 + 真實 analyze 冒煙 + 評測（若考題集已就緒則跑基線）

## 7. 等使用者輸入的事項

1. **few-shot-examples.md**：使用者正在寫。格式要求已告知：5-10 個案例，每個=輸入(當時新聞流)→推導過程(單條評分+EIF+CSS算例)→最終報告；覆蓋 Strong/Neutral/衝突/外匯雙貨幣/insufficient data 五類
2. **考題集素材**（30+ 條歷史記錄，W4 用）：使用者尚未移交；移交後走規範化流水線（歸檔→LLM 初提取→使用者逐條確認→後見之明三道檢查→凍結）
3. **框架文件可能繼續修訂**：使用者初稿已完成，修訂時注意版本化（FRAMEWORK_V1.0 起，改動升版本+評測）
4. **中性閾值確認**（W5 評分用）：FX 0.25%/JPY 0.3%/黃金 0.4%/SPX 0.5%/BTC 1.0% 的 24h 波動閾內視為 flat——需與使用者確認後凍結進 evaluation.md

## 8. 評測與驗收標準（供後續參考）

- go/no-go：主口徑 24h 方向準確率，≥3 品種 >65%（Wilson 置信區間，最終裁定歸使用者）
- 三層對賬：CLI 輸出 ↔ PG 行 ↔ Langfuse trace 必須一致
- 考題集凍結後調優期間禁止改資料集（防過擬合）；確需修改走 v2+diff
- 每週五向使用者 5 分鐘演示數字（執行數/費用/準確率）

## 9. 遺留的程式碼小債（可選清理）

- `providers/alphavantage.py`：保留但 NEWS_SENTIMENT 未訂閱（Premium），ADR-003 已說明
- `llm/budget.py`：cost_usd 恆為 0（中轉站無價格表），只計 token；預警線 $10 名義上
- `observability/langfuse_tracer.py`：異常全部靜默吞掉（設計如此，可觀測性永不阻塞分析）
- CLI `analyze --provider` 引數只支援 provider/model 覆蓋，未做完整引數透傳
- `tests/fixtures/finnhub_news_sample.json` 含真實文章（無金鑰），體積偏大可裁剪
