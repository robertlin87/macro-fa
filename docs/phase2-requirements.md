# Phase 2：離線復現與版本比較——已有能力核對表（留檔）

> 目的：落實需求書 §0.4「先列已有能力核對表再動手」。Phase 2 已按此表補缺口並落地（見文末提交記錄），本表作為核對結論留檔，不重複展開。

## 已有能力核對表

| 物件 | 歸屬 | 結論 | 說明 |
|---|---|---|---|
| `analyze(symbol, mode='replay', context, llm)` 統一入口 | R2 | ✅ 已具備 | `orchestrator.py`，回放不觸網 |
| `assemble_output(now=as_of, valid_hours)` 歷史時鐘 | R2 | ✅ 已具備 | `parser.py`，回放時間與有效期獨立 |
| `format_context(ctx)` 送模文字 | R1 | ✅ 已具備 | `formatter.py`，兼作指紋/快照來源 |
| CLI `--snapshot/--responses/--single-call/--valid-hours` | R2 | ✅ 已具備 | `cli.py`，缺料/帶 `--window` 報錯 |
| 快照 `context.json` + `manifest.json` + `context.txt` | R1 | ✅ 已具備 | `snapshots.py`，含完整 SHA-256 digest |
| 分項指紋（framework/fewshot/hint/system） | R1 | ✅ 已具備 | `orchestrator._load_prompt` |
| `insert_run` 外部 `run_id` | R3 | ✅ 已具備 | `repo.py` |
| 評測器 validate + recorded 回放 + 五檔歸三檔 | R3 | ✅ 已具備 | `evals/run_eval.py` + `adapter.py` |
| 錄製響應 `ReplayLLM`（缺鍵拋錯） | R2 | ✅ 已具備 | `llm/replay.py` |
| `calls.jsonl`（逐次呼叫請求/響應指紋） | R1 | 🆕 已補 | `snapshots.py` + `gate.py:call_log` + `pipeline.calls` |
| `prompt.json`（system/證據指紋獨立檔案） | R1 | 🆕 已補 | `snapshots.save_run_artifacts` |
| `executed_at` 單記 | R2 | 🆕 已補 | `snapshots` manifest + `orchestrator` |
| 快照儲存開關（CLI replay 預設落快照） | R2 | 🆕 已補 | `save_snapshot`（改名消除與 `--snapshot` 衝突） |
| 快照品種／請求品種校驗 | R2 | 🆕 已補 | `orchestrator` replay 分支，不符報錯 |
| `analyze-all --manifest` 批次回放 | R2 | 🆕 已補 | `cli.py` |
| 雙版本並列輸出 + 哨兵防洩漏 + 事實錯誤/開發者裁決欄位 | R3 | 🆕 已補 | `run_eval.py:cmd_compare` / `check_call_leaks` / `load_labels` |
| 測試 T08 / T25 / T30 | — | 🆕 已補 | `test_prompt_identity.py`、`test_cli_replay.py`、`test_eval_adapter.py` |

圖例：✅ 已具備（複用，未重寫）｜🆕 已補（本期落地）。

## 環境備註（記錄，非改動）

- 專案執行時使用 `.venv` 內 Python **3.13.18**，滿足 `pyproject.toml` 的 `>=3.12,<3.14` 約束。
- 系統預設 Python 為 3.15.2，超出約束，但專案從不使用它；兩者不構成"約束與專案環境脫節"，故不修改約束。