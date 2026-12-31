"""費用追蹤：累計 token/費用到 data/cache/budget.json，超預警線列印提醒。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from macro_fa.env import PROJECT_ROOT
from macro_fa.llm.base import LLMResult

BUDGET_PATH = PROJECT_ROOT / "data" / "cache" / "budget.json"
DEFAULT_WARN_USD = 10.0  # DeepSeek 計費下的預警線（約覆蓋整個 Phase 1 調優預算）
_lock = threading.Lock()


class BudgetTracker:
    """程序級累計 + 磁碟持久化。"""

    def __init__(self, path: Path | None = None, warn_usd: float | None = None):
        self.path = path or BUDGET_PATH
        self.warn_usd = warn_usd if warn_usd is not None else DEFAULT_WARN_USD
        self.state = self._load()
        self._warned = False

    def _load(self) -> dict:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                "cost_usd": 0.0, "runs": 0}

    def add(self, result: LLMResult) -> None:
        with _lock:
            self.state["input_tokens"] += result.input_tokens
            self.state["output_tokens"] += result.output_tokens
            self.state["reasoning_tokens"] += result.reasoning_tokens
            self.state["cost_usd"] += result.cost_usd
        self._save()

    def add_run(self, cost_usd: float) -> None:
        with _lock:
            self.state["runs"] += 1
            self.state["cost_usd"] += cost_usd
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")

    def summary(self) -> str:
        s = self.state
        return (
            f"預算累計: {s['runs']} 輪 | in {s['input_tokens']:,} tok | "
            f"out {s['output_tokens']:,} tok（思考 {s['reasoning_tokens']:,}）"
        )

    def warn_if_needed(self) -> str | None:
        if not self._warned and self.state["cost_usd"] >= self.warn_usd:
            self._warned = True
            return (
                f"⚠️ 累計費用已達 ${self.state['cost_usd']:.2f}（預警線 ${self.warn_usd}），"
                f"請確認是否繼續"
            )
        return None
