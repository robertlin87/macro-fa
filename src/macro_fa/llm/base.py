"""LLM 呼叫抽象：LLMClient ABC + 結果/錯誤型別。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class LLMError(Exception):
    """LLM 呼叫失敗基類。"""


class LLMRateLimitError(LLMError):
    """限流/額度不足（可重試）。"""


class LLMTruncationError(LLMError):
    """輸出被截斷（finish_reason=length）。"""


class LLMRefusalError(LLMError):
    """內容被安全策略拒絕（finish_reason=content_filter）。"""


class LLMResponseError(LLMError):
    """響應內容異常（空內容/無法解析等）。"""


@dataclass
class LLMResult:
    """一次 LLM 呼叫的完整結果。"""

    content: str
    finish_reason: str = "stop"
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0  # 思考型模型的 reasoning token
    cost_usd: float = 0.0
    latency_ms: int = 0
    extra: dict = field(default_factory=dict)


class LLMClient(ABC):
    """LLM 統一介面。實現：OpenAICompatClient（DeepSeek/OpenAI）、（備用）AnthropicClient。"""

    @abstractmethod
    def complete_json(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        json_schema: dict | None = None,
    ) -> LLMResult:
        """一次 JSON 輸出呼叫。失敗拋 LLMError 子類。"""
