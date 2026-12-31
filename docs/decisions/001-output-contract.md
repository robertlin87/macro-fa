# ADR-001：輸出契約（W1 凍結）

- 日期：2026-12-13
- 狀態：已接受
- **修訂 v1.1（2026-12-13）**：`bias` 列舉由 3 檔升級為 5 檔
  （`strong_bullish / bullish / neutral / bearish / strong_bearish`）——開發者框架（fa-framework.md）
  的最終輸出為 5 檔判定，使用者明確選擇方案 B（契約升級，非對映）。資料庫 CHECK 約束已同步遷移，
  步驟 spec 與 system prompt 已同步。評測時考題集 3 檔方向對映規則：strong_* 歸入對應方向。

## 決策

引擎輸出唯一合法形狀 = `src/macro_fa/schemas/contract.py` 的 `AnalysisOutput`（pydantic 模型）。

## 欄位與來源

| 欄位 | 來源 | 說明 |
|---|---|---|
| `symbol` / `bias` / `confidence` | master doc Phase 2 API | EA SDK 直接讀 `bias` + `confidence`，欄位名不可變 |
| `key_drivers[{factor,direction,weight}]` | master doc API + 另一 AI 方案增強 | 因子條目帶顯式方向 |
| `opposing_factors[{factor,direction,severity}]` | 同上 | 反對因素帶方向與嚴重度 |
| `dominant_factor` | master doc 考題集 schema | "主導因子識別率"評測依據 |
| `reasoning_chain`（≥3 步）/ `key_assumptions`（≥1 條） | master doc | 可追溯性與失效條件 |
| `risk_events_next_7d[{date,event,importance}]` | master doc API（結構化增強） | 前瞻風險事件 |
| `timestamp` / `valid_until`（UTC） | master doc API | naive 時間按 UTC 歸一化 |

## 約束

1. pydantic 模型是唯一事實源；引擎輸出必須過校驗門（失敗 → repair 重試 ≤2 → 明確報錯）。
2. Phase 2 API 層直接複用本模型，引擎零改動。
3. 欄位變更 = 契約升版本 + 全量評測（promptfoo）。

## 後果

- 評測斷言與儲存 schema 以本契約為準。
- `bias`（而非 `direction`）是方向欄位的規範名；考題集 `your_judgment.direction` 在評測時對映到 `bias`。
