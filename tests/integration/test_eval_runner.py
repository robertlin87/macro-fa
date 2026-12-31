"""評測執行器整合測試：離線回放呼叫引擎 analyze()，端到端驗證（T36）。"""

from __future__ import annotations

import json

from evals.adapter import load_v2_dataset, validate_v2_dataset

CHAIN = {
    "step1": json.dumps({
        "growth_cycle": "放緩",
        "central_bank_cycles": {"Fed": "暫停"},
        "core_pricing_conflict": "x",
        "summary": "s",
    }),
    "step2": json.dumps({"events": [], "noise_filtered": []}),
    "step3": json.dumps({"factors": [], "contradiction_resolution": "證據不足"}),
    "step4": json.dumps({
        "bias": "bearish", "confidence": 60, "dominant_factor": "x",
        "key_drivers": [], "opposing_factors": [],
        "reasoning_chain": ["a", "b", "c"],
    }),
    "step5": json.dumps({"risk_events_next_7d": [], "key_assumptions": ["假設"]}),
}


def _write(tmp_path, name, payload):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def test_validate_and_inference_end_to_end(tmp_path, capsys):
    _write(tmp_path, "ppi/post/context.json", {
        "symbol": "XAUUSD", "as_of": "2026-12-15T13:31:00Z",
        "data_points": [], "news": [], "source": "replay",
    })
    _write(tmp_path, "ppi/post/responses.json", CHAIN)
    index = _write(tmp_path, "eval-index.json", [{
        "schema_version": 2, "id": "fixture-ppi-post", "asset": "XAUUSD",
        "as_of": "2026-12-15T13:31:00Z", "event_group_id": "g1",
        "split": "regression", "snapshot_ref": "ppi/post/context.json",
    }])

    items = load_v2_dataset(index)
    assert validate_v2_dataset(items) == []

    from evals import run_eval
    rc = run_eval.cmd_inference(str(index), str(tmp_path), "chain", "regression")
    out = capsys.readouterr().out
    assert rc == 0
    assert "fixture-ppi-post" in out
    assert out.count('"bias": "bearish"') >= 1