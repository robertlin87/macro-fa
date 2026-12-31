"""analyze() 唯一入口：資料 → 5 步鏈 → 契約輸出 → 追蹤/儲存/預算。

core 不依賴傳輸層：Phase 2 加 FastAPI 時直接嵌入本模組。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from macro_fa.analyzer.formatter import (
    build_system_prompt,
    extract_framework_version,
    fingerprint,
    format_context,
)
from macro_fa.analyzer.pipeline import Pipeline
from macro_fa.config import load_config, load_symbols
from macro_fa.env import PROJECT_ROOT, load_env
from macro_fa.llm.base import LLMClient, LLMError
from macro_fa.llm.budget import BudgetTracker
from macro_fa.llm.openai_compat import OpenAICompatClient
from macro_fa.models import MacroContext
from macro_fa.observability.langfuse_tracer import PROMPT_VERSION, LangfuseTracer
from macro_fa.providers.finnhub import FinnhubProvider
from macro_fa.providers.fred import FredProvider
from macro_fa.schemas.contract import AnalysisOutput
from macro_fa.storage import repo, snapshots

PROMPTS_DIR = PROJECT_ROOT / "prompts"
FRAMEWORK_PATH = PROMPTS_DIR / "fa-framework.md"
FEWSHOT_PATH = PROMPTS_DIR / "few-shot-examples.md"


def build_live_context(symbol: str, window_hours: int) -> MacroContext:
    """live 模式：FRED 宏觀 + Finnhub 新聞 → MacroContext。"""
    sym = load_symbols()[symbol]
    fred = FredProvider()
    finnhub = FinnhubProvider()
    lookback_days = max(3, window_hours // 24)
    points = fred.fetch_macro(sym.macro_series, lookback_days=lookback_days)
    news = finnhub.fetch_news(sym.news_keywords or None, lookback_hours=window_hours, limit=60)
    return MacroContext(
        symbol=symbol,
        as_of=datetime.now(timezone.utc),
        data_points=points,
        news=news,
        source="live",
    )


@dataclass(frozen=True)
class PromptBundle:
    """一次系統提示片語裝的可追溯結果（內容 + 指紋）。"""

    system: str
    framework_md: str
    fewshot_md: str
    hint: str
    framework_version: str | None
    fingerprints: dict[str, str]


def _load_prompt(symbol: str) -> PromptBundle:
    framework = FRAMEWORK_PATH.read_text(encoding="utf-8")
    fewshot = FEWSHOT_PATH.read_text(encoding="utf-8") if FEWSHOT_PATH.exists() else ""
    hint = load_symbols()[symbol].analysis_hint
    system = build_system_prompt(framework, fewshot, symbol, hint)
    return PromptBundle(
        system=system,
        framework_md=framework,
        fewshot_md=fewshot,
        hint=hint,
        framework_version=extract_framework_version(framework),
        fingerprints={
            "framework": fingerprint(framework),
            "fewshot": fingerprint(fewshot),
            "hint": fingerprint(hint),
            "system": fingerprint(system),
        },
    )


def _load_system_prompt(symbol: str) -> str:
    """向後相容：僅返回 system 文字。"""
    return _load_prompt(symbol).system


def analyze(
    symbol: str,
    *,
    mode: str = "live",
    context: MacroContext | None = None,
    llm: LLMClient | None = None,
    single_call: bool = False,
    window_hours: int | None = None,
    valid_hours: int | None = None,
    max_tokens: int | None = None,
    trace: bool = True,
    run_id: str | None = None,
    save_snapshot: bool = False,
) -> AnalysisOutput:
    """核心入口：品種 → 宏觀分析結論（契約輸出）。

    mode="live"：實時拉資料；mode="replay"：context 必傳，完全不觸網。
    """
    load_env()
    symbol = symbol.upper()
    if symbol not in load_symbols():
        raise ValueError(f"未知品種 {symbol}（可用: {', '.join(load_symbols())}）")

    cfg = load_config()
    window = window_hours if window_hours is not None else cfg.analysis.window_hours
    valid = valid_hours if valid_hours is not None else cfg.analysis.valid_hours
    start = time.monotonic()
    executed_at = datetime.now(timezone.utc)
    rid = run_id or snapshots.new_run_id()

    if mode == "replay":
        if context is None:
            raise ValueError("replay 模式必須提供 context（考題集儲存的當日快照）")
        if context.symbol.upper() != symbol:
            raise ValueError(
                f"快照品種 {context.symbol.upper()} 與請求品種 {symbol} 不符"
            )
        ctx = context
    elif mode == "live":
        ctx = build_live_context(symbol, window)
    else:
        raise ValueError(f"mode 必須為 live/replay，收到 {mode!r}")

    ctx_text = format_context(ctx)

    bundle = _load_prompt(symbol)
    system = bundle.system
    if bundle.framework_version and bundle.framework_version != PROMPT_VERSION:
        logging.getLogger("macro_fa.analyzer.orchestrator").warning(
            "框架版本宣告 %s 與追蹤常量 %s 不一致，本次執行不作為正式基準",
            bundle.framework_version,
            PROMPT_VERSION,
        )
    tracer = LangfuseTracer() if trace else None
    client = llm or OpenAICompatClient(tracer=tracer)
    pipeline = Pipeline(client, system, single_call=single_call, max_tokens_per_step=max_tokens)

    result = pipeline.run(
        ctx_text,
        symbol,
        valid_hours=valid,
        analysis_time=ctx.as_of if mode == "replay" else None,
    )
    latency_ms = int((time.monotonic() - start) * 1000)

    # 儲存：PG（容錯）+ JSONL 留檔
    context_hash = hashlib.sha256(
        json.dumps(ctx.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:24]
    if save_snapshot:
        snapshots.save_run_artifacts(
            rid, ctx, ctx_text=ctx_text, fingerprints=bundle.fingerprints,
            prompt_version=PROMPT_VERSION, mode=mode, symbol=symbol,
            system_text=bundle.system, calls=result.calls, executed_at=executed_at,
        )
    repo.insert_run(
        result.output,
        mode=mode,
        eval_date=ctx.as_of.date().isoformat(),
        prompt_version=PROMPT_VERSION,
        model=client.model if hasattr(client, "model") else "stub",
        provider=cfg.model.provider,
        context_hash=context_hash,
        input_tokens=result.total_input_tokens,
        output_tokens=result.total_output_tokens,
        latency_ms=latency_ms,
        stop_reasons=[r.finish_reason for r in result.step_results],
        retry_count=result.repair_attempts,
        source_ref=None,
        run_id=rid,
    )
    repo.append_jsonl(
        result.output,
        mode=mode,
        prompt_version=PROMPT_VERSION,
        model=getattr(client, "model", "stub"),
        extra={"tokens_in": result.total_input_tokens, "tokens_out": result.total_output_tokens},
        run_id=rid,
    )

    # 預算
    budget = BudgetTracker()
    budget.add_run(0.0)
    warn = budget.warn_if_needed()

    if tracer:
        tracer.flush()

    return result.output
