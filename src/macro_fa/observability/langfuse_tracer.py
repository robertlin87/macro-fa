"""Langfuse 可觀測性（v5 SDK，自託管）。任何失敗都不影響主流程。"""

from __future__ import annotations

import os

from macro_fa.env import PROJECT_ROOT
from macro_fa.llm.base import LLMResult

# 框架/prompt 版本（fa-framework.md 頭部宣告的版本號，簽收後升版本）
PROMPT_VERSION = "FRAMEWORK_V1.17"


class LangfuseTracer:
    """輕量封裝：每次 LLM 呼叫記一條 generation，外層 analyze 記 span。

    LLM client 只依賴 log_generation；上層用 start_span 上下文管理器包住整輪分析。
    """

    def __init__(self):
        self._lf = None
        self.enabled = bool(
            os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
        )

    def _client(self):
        if self._lf is None:
            try:
                from langfuse import Langfuse

                self._lf = Langfuse(
                    public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
                    secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
                    host=os.getenv("LANGFUSE_HOST", "http://localhost:3000"),
                )
            except Exception:  # noqa: BLE001 — 可觀測性永不阻塞分析
                self.enabled = False
                return None
        return self._lf

    def log_generation(self, *, name: str, model: str, input: dict, output: str,
                       result: LLMResult, prompt_version: str | None = None) -> None:
        if not self.enabled:
            return
        try:
            lf = self._client()
            if lf is None:
                return
            # v5 SDK：start_as_current_observation 是上下文管理器版本
            # （start_observation 返回的物件不支援 with 協議）
            with lf.start_as_current_observation(
                as_type="generation",
                name=name,
                model=model,
                input=input,
                output=output,
                metadata={"prompt_version": prompt_version or PROMPT_VERSION,
                          "project": PROJECT_ROOT.name},
                usage_details={
                    "input": result.input_tokens,
                    "output": result.output_tokens,
                    "reasoning": result.reasoning_tokens,
                },
            ):
                pass
        except Exception:  # noqa: BLE001 — 可觀測性永不阻塞分析
            pass

    def flush(self) -> None:
        if not self.enabled:
            return
        try:
            lf = self._client()
            if lf is not None:
                lf.flush()
        except Exception:  # noqa: BLE001
            pass
