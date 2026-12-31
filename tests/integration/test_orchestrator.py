"""orchestrator 整合測試（離線：stub LLM + replay 模式，不觸網）。"""

from __future__ import annotations

import json

import pytest

from macro_fa.analyzer.orchestrator import analyze
from macro_fa.storage import repo


@pytest.fixture(autouse=True)
def isolated_log_dir(tmp_path, monkeypatch):
    """JSONL 留檔寫入臨時目錄，不汙染真實 data/。"""
    monkeypatch.setattr(repo, "LOG_DIR", tmp_path)
    return tmp_path


def test_analyze_replay_full_flow(stub_llm, sample_context, tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DSN", "")  # DB 不可用也應優雅降級
    output = analyze(
        "EURUSD", mode="replay", context=sample_context,
        llm=stub_llm, trace=False,
    )
    assert output.symbol == "EURUSD"
    assert output.bias.value == "bearish"
    # JSONL 留檔已寫入
    logfiles = list(tmp_path.glob("*.jsonl"))
    assert len(logfiles) == 1
    record = json.loads(logfiles[0].read_text(encoding="utf-8").strip())
    assert record["mode"] == "replay"
    assert record["output"]["symbol"] == "EURUSD"


def test_analyze_unknown_symbol(stub_llm, sample_context):
    with pytest.raises(ValueError, match="未知品種"):
        analyze("NOTEXIST", mode="replay", context=sample_context, llm=stub_llm, trace=False)


def test_analyze_replay_requires_context(stub_llm):
    with pytest.raises(ValueError, match="replay"):
        analyze("EURUSD", mode="replay", llm=stub_llm, trace=False)


def test_replay_timestamp_equals_as_of(stub_llm, sample_context):
    """T04：歷史回放輸出時間等於 as_of；有效期與回看視窗相互獨立。"""
    from datetime import timedelta, timezone

    output = analyze("EURUSD", mode="replay", context=sample_context, llm=stub_llm, trace=False)
    expected = sample_context.as_of.astimezone(timezone.utc)
    assert output.timestamp == expected
    assert output.valid_until == expected + timedelta(hours=4)


def test_analyze_snapshot_writes_and_links_run_id(stub_llm, sample_context, tmp_path, monkeypatch):
    """T27：snapshot=True 儲存可恢復快照，run_id 貫穿 manifest 與 JSONL。"""
    from macro_fa.storage import snapshots

    monkeypatch.setattr(snapshots, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(snapshots, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setenv("PG_DSN", "")

    rid = snapshots.new_run_id()
    analyze(
        "EURUSD", mode="replay", context=sample_context, llm=stub_llm,
        trace=False, save_snapshot=True, run_id=rid,
    )

    manifest = tmp_path / "runs" / rid / "manifest.json"
    assert manifest.exists()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["run_id"] == rid
    assert data["symbol"] == "EURUSD"
    assert "framework" in data["fingerprints"]

    logfiles = list(tmp_path.glob("*.jsonl"))
    assert logfiles
    rec = json.loads(logfiles[0].read_text(encoding="utf-8").strip())
    assert rec["run_id"] == rid
