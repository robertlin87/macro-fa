"""CLI replay 整合測試（離線：CliRunner + 合成快照與錄製響應，不觸網）。"""

from __future__ import annotations

import json

from click.testing import CliRunner

from macro_fa.cli import main

CHAIN_RESPONSES = {
    "step1": json.dumps({
        "growth_cycle": "放緩",
        "central_bank_cycles": {"Fed": "暫停", "ECB": "降息", "BOJ": "正常化", "BOE": "降息"},
        "core_pricing_conflict": "通膨 vs 增長",
        "summary": "全球增長放緩、央行分化",
    }),
    "step2": json.dumps({
        "events": [{
            "event": "ECB 鴿派", "actual_vs_expected": "超預期鴿派",
            "interpretation": "歐元承壓", "market_pricing": "部分定價", "relevance": "high",
        }],
        "noise_filtered": [],
    }),
    "step3": json.dumps({
        "factors": [{
            "factor": "美歐利差擴大", "direction": "bearish", "strength": "high",
            "weight": 0.6, "rationale": "資本流向美元",
        }],
        "contradiction_resolution": "利空因子權重更高",
    }),
    "step4": json.dumps({
        "bias": "bearish", "confidence": 70, "dominant_factor": "美歐利差擴大",
        "key_drivers": [{"factor": "利差擴大", "direction": "bearish", "weight": "high"}],
        "opposing_factors": [],
        "reasoning_chain": ["a", "b", "c"],
    }),
    "step5": json.dumps({
        "risk_events_next_7d": [],
        "key_assumptions": ["若非農弱於預期則重估"],
    }),
}


def _write(tmp_path, name, payload):
    p = tmp_path / name
    p.write_text(json.dumps(payload), encoding="utf-8")
    return str(p)


def _snapshot(tmp_path):
    return _write(tmp_path, "context.json", {
        "symbol": "EURUSD",
        "as_of": "2026-12-13T08:00:00Z",
        "data_points": [],
        "news": [],
        "market_snapshot": {},
        "risk_events": [],
        "source": "replay",
    })


def _responses(tmp_path):
    return _write(tmp_path, "chain.json", CHAIN_RESPONSES)


def test_replay_success(tmp_path):
    runner = CliRunner()
    result = runner.invoke(main, [
        "analyze", "EURUSD", "--mode", "replay",
        "--snapshot", _snapshot(tmp_path), "--responses", _responses(tmp_path),
    ])
    assert result.exit_code == 0, result.output
    out = json.loads(result.output)
    assert out["symbol"] == "EURUSD"
    assert out["bias"] == "bearish"
    assert out["timestamp"] == "2026-12-13T08:00:00Z"


def test_replay_requires_snapshot():
    runner = CliRunner()
    result = runner.invoke(main, ["analyze", "EURUSD", "--mode", "replay"])
    assert result.exit_code == 2
    assert "--snapshot" in result.output


def test_replay_rejects_window(tmp_path):
    runner = CliRunner()
    result = runner.invoke(main, [
        "analyze", "EURUSD", "--mode", "replay", "--window", "72",
        "--snapshot", _snapshot(tmp_path), "--responses", _responses(tmp_path),
    ])
    assert result.exit_code == 2
    assert "禁止 --window" in result.output


def test_replay_wrong_symbol_raises(tmp_path):
    """T25：快照品種與命令列 symbol 不符時報錯，不靜默切換。"""
    runner = CliRunner()
    result = runner.invoke(main, [
        "analyze", "XAUUSD", "--mode", "replay",
        "--snapshot", _snapshot(tmp_path),  # snapshot 是 EURUSD
        "--responses", _responses(tmp_path),
    ])
    assert result.exit_code == 1


def test_replay_missing_responses_file(tmp_path):
    """T25：缺響應檔案直接報錯，不退回 live。"""
    runner = CliRunner()
    result = runner.invoke(main, [
        "analyze", "EURUSD", "--mode", "replay",
        "--snapshot", _snapshot(tmp_path), "--responses", str(tmp_path / "nope.json"),
    ])
    assert result.exit_code == 2


def _manifest(tmp_path):
    return _write(tmp_path, "manifest.json", [
        {"case_id": "c1", "symbol": "EURUSD",
         "snapshot": str(tmp_path / "context.json"),
         "responses": str(tmp_path / "chain.json"),
         "single_call": False},
    ])


def test_analyze_all_replay_manifest(tmp_path):
    """T25：analyze-all --mode replay --manifest 批次回放，逐項輸出。"""
    _snapshot(tmp_path)
    _responses(tmp_path)
    runner = CliRunner()
    result = runner.invoke(main, [
        "analyze-all", "--mode", "replay",
        "--manifest", _manifest(tmp_path),
    ])
    assert result.exit_code == 0, result.output
    assert "c1" in result.output
    assert "bearish" in result.output


def test_analyze_all_replay_requires_manifest():
    runner = CliRunner()
    result = runner.invoke(main, ["analyze-all", "--mode", "replay"])
    assert result.exit_code == 2
    assert "--manifest" in result.output