# macro-fa — FA 宏觀分析 AI 引擎（Phase 1）

LLM 按開發者本人分析框架，對 5 個品種（EURUSD / XAUUSD / SPX500 / BTCUSD / USDJPY）輸出宏觀多空偏向（5 檔：strong_bullish / bullish / neutral / bearish / strong_bearish + 置信度 + 依據）。Phase 1 是核心引擎驗證實驗：用評測數字回答"準不準"，決定是否進入 Phase 2。

- **AI 接手指南（先讀）**：[docs/handoff.md](docs/handoff.md)
- 決策記錄：[docs/decisions/](docs/decisions/)（ADR-001 輸出契約 / ADR-002 DeepSeek / ADR-003 新聞源）
- 分析框架：[prompts/fa-framework.md](prompts/fa-framework.md)（開發者框架，System Prompt 穩定字首）

## 當前狀態（2026-12-14）

✅ 環境/資料/AI 全鏈路跑通，第一份真實分析已產出（EURUSD）
🔨 引擎流程重構中：從通用 5 步鏈改為開發者框架的新聞情緒流程（評分→CSS 聚合→5 檔判定）
⏳ 等使用者：few-shot 示例、考題集素材

## 快速開始

前置：Docker Desktop（VMM 後端）、Python 3.13（uv 管理）、.env（從 .env.example 複製填 key）

```bash
# 依賴（Windows 注意：python -m uv 會把全域性 3.15 當目標，必須加 --python）
python -m uv pip install --python .venv/Scripts/python.exe -e ".[dev]"

# 服務（Langfuse v3 + 業務 PostgreSQL）
docker compose up -d

# 環境自檢 / 分析
.venv/Scripts/macro-fa.exe doctor
.venv/Scripts/macro-fa.exe analyze EURUSD

# 測試（全離線）
.venv/Scripts/python.exe -m pytest -q
```

## CLI 命令

| 命令 | 說明 |
|---|---|
| `macro-fa doctor` | 環境自檢 ✅/⚠️/❌ |
| `macro-fa symbols` | 品種與宏觀指標清單 |
| `macro-fa fetch EURUSD` | 拉資料不跑分析（含快取） |
| `macro-fa analyze EURUSD [--mode live\|replay] [--single-call]` | 完整分析 |
| `macro-fa analyze-all` | 全品種批次 |

## 硬性規則（詳見 AGENTS.md）

- 測試全離線（stub + 錄製 fixtures）；真實 API 冒煙標 `slow`
- 輸出契約唯一來源 `src/macro_fa/schemas/contract.py`（欄位變更 = 升版本 + 全量評測）
- 時間全鏈路 UTC；資料來源不限語言、按權威性篩選（中文自媒體/博文排除）；不自動 git commit/push
