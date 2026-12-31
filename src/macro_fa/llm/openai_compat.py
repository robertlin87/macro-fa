"""OpenAI 相容 LLM 客戶端：DeepSeek（中轉站/官方）與 OpenAI 通用。

要點（ADR-002 實測結論）：
- deepseek-v4-pro 是思考型模型：reasoning 佔輸出 token，max_tokens 太小會吃光預算 → 內容為空
- 字首自動快取：system 保持位元組穩定即可命中（無需 cache_control）
- finish_reason 分類：length → LLMTruncationError；content_filter → LLMRefusalError
"""

from __future__ import annotations

import os
import time

from openai import OpenAI
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from macro_fa.config import load_config
from macro_fa.llm.base import (
    LLMClient,
    LLMError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMResponseError,
    LLMResult,
    LLMTruncationError,
)

RETRYABLE = (LLMRateLimitError, ConnectionError)


def strip_code_fences(text: str) -> str:
    """防禦：部分中轉站會輸出 ```json ... ``` 包裹。"""
    t = text.strip()
    if t.startswith("```"):
        t = t.lstrip("`")
        if t.lower().startswith("json"):
            t = t[4:]
        t = t.rstrip("`").strip()
    return t


class OpenAICompatClient(LLMClient):
    """provider=deepseek|openai 共用實現（base_url 區分）。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        max_retries: int | None = None,
        tracer=None,   # observability.LangfuseTracer（可選，失敗不影響主流程）
    ):
        cfg = load_config().model

        self.model = model or cfg.name
        self.base_url = base_url or cfg.base_url
        self.temperature = temperature if temperature is not None else cfg.temperature
        self.max_tokens = max_tokens or cfg.max_tokens
        self.max_retries = max_retries if max_retries is not None else cfg.max_retries
        self.tracer = tracer
        # key 按 provider 選擇：openai → OPENAI_API_KEY；其餘（deepseek/中轉站）→ DEEPSEEK_API_KEY
        if cfg.provider == "openai":
            key = api_key or os.getenv("OPENAI_API_KEY")
        else:
            key = api_key or os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise LLMError("未找到 LLM API key（DEEPSEEK_API_KEY / OPENAI_API_KEY）")
        self._client = OpenAI(api_key=key, base_url=self.base_url, timeout=180)

    # -- 主介面 --------------------------------------------------------------
    @retry(
        retry=retry_if_exception_type(RETRYABLE),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        reraise=True,
    )
    def complete_json(
        self, system: str, user: str, *, max_tokens: int | None = None, json_schema: dict | None = None
    ) -> LLMResult:
        start = time.monotonic()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                temperature=self.temperature,
                max_tokens=max_tokens or self.max_tokens,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
        except Exception as e:  # noqa: BLE001
            self._classify_error(e)

        choice = resp.choices[0]
        content = choice.message.content or ""
        finish = choice.finish_reason or "stop"
        usage = resp.usage
        reasoning = getattr(usage, "completion_tokens_details", None)
        reasoning_tokens = getattr(reasoning, "reasoning_tokens", 0) or 0

        if finish == "length":
            raise LLMTruncationError(
                f"輸出被截斷（max_tokens={max_tokens or self.max_tokens}）。"
                f"思考型模型需更大預算，或輸入過長。"
            )
        if finish == "content_filter":
            raise LLMRefusalError("內容被安全策略拒絕")

        content = strip_code_fences(content)
        if not content:
            raise LLMResponseError(
                "空內容：思考型模型的思考過程可能吃光了 max_tokens 預算，請調大 max_tokens"
            )

        result = LLMResult(
            content=content,
            finish_reason=finish,
            model=resp.model or self.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            reasoning_tokens=reasoning_tokens,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        if self.tracer is not None:
            self.tracer.log_generation(
                name="llm", model=self.model, input={"system": system, "user": user},
                output=content, result=result,
            )
        return result

    def _classify_error(self, e: Exception) -> None:
        import openai

        if isinstance(e, openai.RateLimitError) or (
            isinstance(e, openai.APIStatusError) and e.status_code == 429
        ):
            raise LLMRateLimitError(f"限流/額度: {e}") from e
        if isinstance(e, openai.APIConnectionError):
            raise ConnectionError(f"網路不通: {e}") from e
        if isinstance(e, openai.AuthenticationError):
            raise LLMError(f"key 無效: {e}") from e
        raise LLMError(f"{type(e).__name__}: {e}") from e
