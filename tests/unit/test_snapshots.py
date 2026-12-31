"""storage.snapshots 單測：快照儲存/恢復、digest、冪等、同日多時點區分。"""

from __future__ import annotations

from macro_fa.analyzer.formatter import format_context
from macro_fa.models import MacroContext
from macro_fa.storage import snapshots


def _ctx(as_of: str = "2026-12-15T13:29:00Z") -> MacroContext:
    return MacroContext(
        symbol="XAUUSD", as_of=as_of, data_points=[], news=[], source="replay",
    )


def test_save_and_reload_roundtrip(tmp_path):
    ctx = _ctx()
    paths = snapshots.save_run_artifacts(
        snapshots.new_run_id(), ctx, ctx_text=format_context(ctx),
        fingerprints={"framework": "abc"}, prompt_version="FRAMEWORK_V1.9",
        mode="replay", symbol="XAUUSD",
        snapshot_dir=tmp_path / "snapshots", run_dir=tmp_path / "runs",
    )
    reloaded = snapshots.load_context(paths["context"])
    assert reloaded == ctx
    assert format_context(reloaded) == format_context(ctx)


def test_digest_changes_with_as_of():
    """T29：同日相鄰兩分鐘 → 不同 digest，不互相覆蓋。"""
    a = snapshots.compute_context_digest(_ctx("2026-12-15T13:29:00Z"))
    b = snapshots.compute_context_digest(_ctx("2026-12-15T13:31:00Z"))
    assert a != b


def test_save_is_idempotent(tmp_path):
    ctx = _ctx()
    rid = snapshots.new_run_id()
    kwargs = dict(
        ctx_text="t", fingerprints={}, prompt_version="v", mode="replay",
        symbol="XAUUSD", snapshot_dir=tmp_path / "snapshots", run_dir=tmp_path / "runs",
    )
    snapshots.save_run_artifacts(rid, ctx, **kwargs)
    snapshots.save_run_artifacts(rid, ctx, **kwargs)  # 同 digest 不覆蓋，不拋錯
    manifest = tmp_path / "runs" / rid / "manifest.json"
    assert manifest.exists()