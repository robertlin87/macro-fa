"""契約校驗門：LLM 輸出 → 解析 → 失敗 repair 重試（≤2 次）→ 明確報錯。

不靜默原則（計劃 §1.2）：校驗失敗要麼修復成功，要麼丟擲帶上下文的錯誤。
"""

from __future__ import annotations

import hashlib
from typing import TypeVar

from pydantic import BaseModel

from macro_fa.analyzer.parser import ParseError, parse_model
from macro_fa.llm.base import LLMClient, LLMError, LLMResult

T = TypeVar("T", bound=BaseModel)

MAX_REPAIR_ATTEMPTS = 2


def _sha(text: str) -> str:
    """字串 SHA-256 hex（用於呼叫記錄，不落正文，避免快照過大）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class GateError(LLMError):
    """repair 重試耗盡仍失敗。"""


def gated_complete_json(
    llm: LLMClient,
    system: str,
    user: str,
    model_cls: type[T],
    *,
    max_tokens: int | None = None,
    call_log: list[dict] | None = None,
) -> tuple[T, LLMResult, int]:
    """一次"帶門"的 JSON 呼叫：返回 (模型例項, LLMResult, repair 次數)。

    可選 call_log：每條記錄一次真實 complete_json 呼叫，含 system/user 指紋、
    響應指紋與 finish_reason（repair 追加為多條，不覆蓋）。用於 R1 calls.jsonl。
    """
    attempt = 0
    last_raw = ""
    last_error = ""
    while True:
        result = llm.complete_json(system, user, max_tokens=max_tokens)
        if call_log is not None:
            call_log.append({
                "system_sha": _sha(system),
                "user_sha": _sha(user),
                "response_sha": _sha(result.content),
                "finish_reason": result.finish_reason,
                "attempt": attempt,
            })
        try:
            return parse_model(result.content, model_cls), result, attempt
        except ParseError as e:
            last_raw, last_error = e.raw_text, str(e)
            if attempt >= MAX_REPAIR_ATTEMPTS:
                raise GateError(
                    f"校驗門失敗（已 repair {attempt} 次）: {last_error}\n"
                    f"最後輸出片段: {last_raw[:300]}"
                ) from e
            # repair：把錯誤和原始輸出回傳，要求修正
            user = (
                f"{user}\n\n【上輪輸出校驗失敗，請修正後重新輸出合法 JSON】\n"
                f"錯誤：{last_error}\n"
                f"上輪輸出：{last_raw[:800]}"
            )
            attempt += 1
