"""儲存層：PostgreSQL（唯一事實源，宕機時優雅降級）+ JSONL 留檔。"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from macro_fa.env import PROJECT_ROOT
from macro_fa.schemas.contract import AnalysisOutput

LOG_DIR = PROJECT_ROOT / "data" / "analysis_log"


def _dsn() -> str | None:
    return os.getenv("PG_DSN") or None


def get_asset_id(symbol: str) -> int | None:
    """symbol → assets.id；DB 不可用返回 None。"""
    dsn = _dsn()
    if not dsn:
        return None
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            row = conn.execute(
                "SELECT id FROM assets WHERE symbol = %s", (symbol,)
            ).fetchone()
            return row[0] if row else None
    except Exception:  # noqa: BLE001
        return None


def insert_run(
    output: AnalysisOutput,
    *,
    mode: str,
    eval_date: str | None,
    prompt_version: str,
    model: str,
    provider: str,
    context_hash: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    latency_ms: int = 0,
    stop_reasons: list[str] | None = None,
    retry_count: int = 0,
    source_ref: str | None = None,
    run_id: uuid.UUID | str | None = None,
) -> uuid.UUID | None:
    """寫入 analysis_runs；DB 不可用返回 None（不拋錯，JSONL 兜底）。"""
    dsn = _dsn()
    run_id = uuid.UUID(str(run_id)) if run_id else uuid.uuid4()
    if not dsn:
        return None
    asset_id = get_asset_id(output.symbol)
    if asset_id is None:
        return None
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute(
                """INSERT INTO analysis_runs
                   (run_id, asset_id, mode, eval_date, prompt_version, model, provider,
                    bias, confidence, payload, context_hash, input_tokens, output_tokens,
                    cache_read_tokens, cache_write_tokens, latency_ms, stop_reasons,
                    retry_count, source_ref)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    run_id, asset_id, mode,
                    eval_date or datetime.now(timezone.utc).date().isoformat(),
                    prompt_version, model, provider,
                    output.bias.value, output.confidence,
                    json.dumps(output.model_dump(mode="json"), ensure_ascii=False),
                    context_hash, input_tokens, output_tokens,
                    cache_read_tokens, cache_write_tokens, latency_ms,
                    json.dumps(stop_reasons or []), retry_count, source_ref,
                ),
            )
        return run_id
    except Exception:  # noqa: BLE001 — 儲存故障不阻斷分析
        return None


def append_jsonl(output: AnalysisOutput, *, mode: str, prompt_version: str,
                 model: str, extra: dict | None = None, run_id: str | None = None) -> Path:
    """人類可讀留檔：data/analysis_log/YYYY-MM-DD.jsonl。"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{datetime.now(timezone.utc):%Y-%m-%d}.jsonl"
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "mode": mode,
        "prompt_version": prompt_version,
        "model": model,
        "output": output.model_dump(mode="json"),
        **(extra or {}),
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path
