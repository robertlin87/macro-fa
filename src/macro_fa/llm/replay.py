"""離線回放客戶端：從錄製響應檔案按步驟返回確定答案（不觸網）。

用於 replay 模式與評測器：由 --responses 指向的錄製檔案回放多步呼叫，
替代真實 LLM 客戶端，保證離線、可復現。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from macro_fa.llm.base import LLMClient, LLMResult


class ReplayLLM(LLMClient):
    """按 user 中的步驟標記返回錄製 JSON；無匹配時拋錯（不靜默降級）。"""

    def __init__(self, responses: dict[str, str]):
        self.responses = responses
        self.calls: list[tuple[str, str]] = []

    def complete_json(
        self, system: str, user: str, *, max_tokens: int | None = None, json_schema: dict | None = None
    ) -> LLMResult:
        self.calls.append((system, user))
        m = re.search(r"【Step (\d)", user)
        if m:
            key = f"step{m.group(1)}"
        elif "最終結論" in user:
            key = "final"
        else:
            key = "default"
        content = self.responses.get(key)
        if content is None:
            raise RuntimeError(
                f"錄製響應缺少鍵 {key!r}（可用: {sorted(self.responses)}）"
            )
        return LLMResult(
            content=content, finish_reason="stop", model="replay",
            input_tokens=0, output_tokens=0,
        )


def load_responses(path: str | Path) -> dict[str, str]:
    """讀取錄製響應檔案：{stepN/final: "<json 字串>"}（值可為字串或物件）。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("錄製響應檔案頂層必須是物件")
    return {
        k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        for k, v in raw.items()
    }