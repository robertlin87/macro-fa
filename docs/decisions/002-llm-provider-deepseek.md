# ADR-002：LLM 主後端 = DeepSeek（使用者成本決策，2026-12-13）

- 日期：2026-12-13
- 狀態：已接受（替換 ADR 計劃中的 Claude 主後端方案）

## 決策

主推理後端用 DeepSeek（OpenAI 相容介面，`https://api.deepseek.com`，預設模型 `deepseek-v4-flash`）。
Claude / OpenAI 降為可選備用，`config/config.yaml` 的 `provider` 一行切換。

## 背景

使用者明確：Anthropic API 太貴。DeepSeek V4 定價約 $0.14/$0.28 每百萬 token（快取命中約 $0.003/M），
約為 Claude opus 系列的 1/30。整個 Phase 1 的 LLM 預算從 ~$200 降至預估 ¥100 以內。

## 實際接入（2026-12-13 實測）

- 使用者提供的是**第三方中轉站**：`https://tokease.cn/v1`，模型 `deepseek-v4-pro`（OpenAI 相容 /chat/completions）
- 實測結論：
  - 連通性、JSON Mode（`response_format: json_object`）均正常，返回合法 JSON
  - `deepseek-v4-pro` 是**思考型模型**：先輸出 `reasoning_content` 再輸出 `content`，思考 token 計入輸出計費（實測小樣本 reasoning≈4×text）
  - 坑：`max_tokens` 太小（如 10）時思考過程吃光預算 → `content` 為空。引擎每步 `max_tokens` 預設 4000，勿低於 2000
  - 中轉站無官方 SLA、模型名可能變，`doctor` 探測失敗時先懷疑中轉站而非程式碼

## 技術影響

1. LLM 層實現順序調整：**先做 OpenAI 相容 client（覆蓋 DeepSeek + OpenAI），Anthropic client 作為備用後做**。
2. 結構化輸出：`response_format: {"type": "json_object"}`（不強制 schema——契約校驗仍由 gate + pydantic repair 保證）。
3. 快取：DeepSeek 字首快取是**自動**的（按命中 token 打折計費），無需 cache_control；系統字首位元組穩定性要求不變（影響快取命中率與成本）。
4. finish_reason 處理替代 Anthropic 的 stop_reason 處理：`length`（截斷）/`content_filter` 分類記錄。
5. 評測對比面擴充套件：可對比 deepseek-v4-flash vs deepseek-v4-pro（成本差 3 倍，質量差需實測）。

## 後果

- 預算硬上限 $300 不變（天花板），實際預期 < $20。
- doctor 自檢含 DeepSeek 連通性 + 可用模型列表（模型命名以官方 API 實際返回為準）。
