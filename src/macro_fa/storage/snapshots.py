"""輸入快照與執行產物留存：凍結 context + 送模文字 + 逐次呼叫 + manifest（可恢復、冪等）。

職責邊界（需求書 P1-03 / Phase 2 R1）：
- 執行前儲存凍結輸入，繫結 run_id、完整內容摘要與送模文字，失敗可追溯；
- 快照按內容 digest 命名，避免不同內容互相覆蓋；
- 記錄每次模型呼叫的請求/響應指紋（calls.jsonl）與各層提示詞指紋（prompt.json）；
- 寫盤採用原子寫（臨時檔案 + os.replace），中途失敗不留半份可被誤用的輸入；
- 寫盤失敗不阻斷分析（呼叫方自行降級），但返回值可供上游判斷是否留存成功。
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from macro_fa.env import PROJECT_ROOT
from macro_fa.models import MacroContext

SNAPSHOT_DIR = PROJECT_ROOT / "data" / "snapshots"
RUN_DIR = PROJECT_ROOT / "data" / "runs"


def new_run_id() -> str:
    return uuid.uuid4().hex


def compute_context_digest(context: MacroContext) -> str:
    """完整上下文內容的 SHA-256（確定性，字典鍵排序）。"""
    payload = json.dumps(context.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _atomic_write(path: Path, text: str) -> None:
    """原子寫：先寫臨時檔案再 os.replace，保證不產生半份檔案。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def save_run_artifacts(
    run_id: str,
    context: MacroContext,
    *,
    ctx_text: str,
    fingerprints: dict[str, str],
    prompt_version: str,
    mode: str,
    symbol: str,
    system_text: str = "",
    calls: list[dict] | None = None,
    executed_at: datetime | None = None,
    extra: dict | None = None,
    now: datetime | None = None,
    snapshot_dir: Path | None = None,
    run_dir: Path | None = None,
) -> dict[str, str]:
    """儲存凍結快照 + 送模文字 + 逐次呼叫 + manifest；返回各產物路徑。

    產物：
      data/snapshots/<digest>/context.json   凍結的 MacroContext
      data/snapshots/<digest>/prompt.json    實際送模資訊與各層指紋
      data/runs/<run_id>/context.txt         實際送模證據文字
      data/runs/<run_id>/calls.jsonl         每次呼叫的請求/響應指紋
      data/runs/<run_id>/manifest.json       執行清單
    """
    snap_root = snapshot_dir or SNAPSHOT_DIR
    run_root = run_dir or RUN_DIR

    digest = compute_context_digest(context)
    timestamp = (now or datetime.now(timezone.utc)).isoformat()

    # 1) 凍結 context（同 digest 不覆蓋，不拋錯）
    context_path = snap_root / digest / "context.json"
    if not context_path.exists():
        _atomic_write(context_path, context.model_dump_json(indent=2))

    # 2) prompt.json：送模資訊與各層指紋（system + 證據文字摘要 + 指紋）
    prompt_path = snap_root / digest / "prompt.json"
    prompt_payload = {
        "prompt_version": prompt_version,
        "symbol": symbol,
        "mode": mode,
        "fingerprints": fingerprints,
        "system_sha": hashlib.sha256(system_text.encode("utf-8")).hexdigest()
        if system_text else None,
        "ctx_text_sha": hashlib.sha256(ctx_text.encode("utf-8")).hexdigest(),
    }
    _atomic_write(
        prompt_path,
        json.dumps(prompt_payload, ensure_ascii=False, indent=2, sort_keys=True),
    )

    run_dir_path = run_root / run_id

    # 3) 實際送模證據文字
    ctx_txt_path = run_dir_path / "context.txt"
    _atomic_write(ctx_txt_path, ctx_text)

    # 4) calls.jsonl：每次呼叫的請求/響應指紋
    calls_path = run_dir_path / "calls.jsonl"
    if calls:
        lines = "\n".join(json.dumps(c, ensure_ascii=False, sort_keys=True) for c in calls) + "\n"
        _atomic_write(calls_path, lines)
    elif not calls_path.exists():
        _atomic_write(calls_path, "")

    # 5) manifest
    manifest = {
        "run_id": run_id,
        "symbol": symbol,
        "mode": mode,
        "prompt_version": prompt_version,
        "context_digest": digest,
        "fingerprints": fingerprints,
        "context_path": str(context_path),
        "prompt_path": str(prompt_path),
        "ctx_text_path": str(ctx_txt_path),
        "calls_path": str(calls_path),
        "created_at": timestamp,
        "executed_at": (executed_at or now or datetime.now(timezone.utc)).isoformat(),
        **(extra or {}),
    }
    manifest_path = run_dir_path / "manifest.json"
    _atomic_write(
        manifest_path,
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
    )
    return {
        "context": str(context_path),
        "prompt": str(prompt_path),
        "context_txt": str(ctx_txt_path),
        "calls": str(calls_path),
        "manifest": str(manifest_path),
    }


def load_context(path: str | Path) -> MacroContext:
    """從快照檔案恢復 MacroContext。"""
    return MacroContext(**json.loads(Path(path).read_text(encoding="utf-8")))