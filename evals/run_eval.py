"""評測執行器離線入口（P1-06）。

預設離線：只讀取凍結快照 + 錄製響應，呼叫引擎 analyze() 回放。
真實模型推理是另一次顯式授權動作，不在本入口預設開啟。

用法：
  python evals/run_eval.py --dataset <index.json> --validate-only
  python evals/run_eval.py --dataset <index.json> --inference recorded --split regression
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evals.adapter import (  # noqa: E402
    bias_to_threes,
    check_call_leaks,
    load_context,
    load_labels,
    load_v2_dataset,
    validate_v2_dataset,
)


def cmd_validate(dataset: str) -> int:
    items = load_v2_dataset(dataset)
    problems = validate_v2_dataset(items)
    if problems:
        for p in problems:
            print(f"FAIL {p}", file=sys.stderr)
        print(f"{len(problems)} 個問題", file=sys.stderr)
        return 1
    print(f"OK {len(items)} 條記錄透過校驗")
    return 0


def cmd_inference(dataset: str, base_dir: str, modes: str, split: str) -> int:
    import uuid

    from macro_fa.analyzer.orchestrator import analyze
    from macro_fa.llm.replay import ReplayLLM, load_responses

    items = [it for it in load_v2_dataset(dataset) if it.get("split") == split]
    ok = 0
    leaks_count = 0
    for it in items:
        try:
            ctx = load_context(it["snapshot_ref"], base_dir)
            responses_ref = it["snapshot_ref"].rsplit("/", 1)[0] + "/responses.json" \
                if "/" in it["snapshot_ref"] else "responses.json"
            resp_path = Path(base_dir) / responses_ref
            if not resp_path.exists():
                print(f"SKIP {it['id']} 缺錄製響應 {resp_path}", file=sys.stderr)
                continue
            llm = ReplayLLM(load_responses(resp_path))
            rid = uuid.uuid4().hex
            out = analyze(
                it["asset"], mode="replay", context=ctx, llm=llm,
                single_call=("single_call" in modes.split(",")),
                trace=False, run_id=rid,
            )
            # 哨兵防洩漏：任何請求（含 repair）都不得含人工答案/糾錯/後驗
            leaks = check_call_leaks(llm.calls)
            labels = load_labels(it.get("label_ref"), base_dir)
            rec = {
                "id": it["id"], "run_id": rid,
                "bias": out.bias.value,
                "bias_3": bias_to_threes(out.bias.value),
                "confidence": out.confidence,
                "dominant_factor": out.dominant_factor,
                "opposing_factors": [
                    {"factor": o.factor, "direction": o.direction.value, "severity": o.severity.value}
                    for o in out.opposing_factors
                ],
                # 評定側，僅展示，絕不進請求
                "factual_errors": labels.get("factual_errors", []),
                "developer_verdict": labels.get("developer_verdict", None),
                "leak": leaks,
            }
            print(json.dumps(rec, ensure_ascii=False))
            if leaks:
                leaks_count += 1
            else:
                ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {it['id']} {e}", file=sys.stderr)
    print(f"done: {ok}/{len(items)} 透過；{leaks_count} 條標籤洩漏",
          file=sys.stderr)
    return 0 if (ok == len(items) and leaks_count == 0) else 1


def cmd_compare(dataset: str, base_dir: str, split: str) -> int:
    """對同一題跑 chain 與 single_call 兩個版本，並排輸出方向/主因/反證差異。

    這是 R3「兩版並列」的最小落地：同一凍結輸入、兩種呼叫模式，
    輸出兩版 direction/confidence/dominant_factor/opposing_factors，供開發者判定。
    """
    import uuid

    from macro_fa.analyzer.orchestrator import analyze
    from macro_fa.llm.replay import ReplayLLM, load_responses

    items = [it for it in load_v2_dataset(dataset) if it.get("split") == split]
    ok = 0
    for it in items:
        try:
            ctx = load_context(it["snapshot_ref"], base_dir)
            base = Path(base_dir) / it["snapshot_ref"].rsplit("/", 1)[0] \
                if "/" in it["snapshot_ref"] else Path(base_dir)

            def run(mode_key: str, single: bool):
                resp = base / f"responses_{mode_key}.json"
                if not resp.exists():
                    return None
                llm = ReplayLLM(load_responses(resp))
                out = analyze(
                    it["asset"], mode="replay", context=ctx, llm=llm,
                    single_call=single, trace=False, run_id=uuid.uuid4().hex,
                )
                leaks = check_call_leaks(llm.calls)
                return {
                    "bias": out.bias.value,
                    "bias_3": bias_to_threes(out.bias.value),
                    "confidence": out.confidence,
                    "dominant_factor": out.dominant_factor,
                    "opposing_factors": [
                        {"factor": o.factor, "direction": o.direction.value,
                         "severity": o.severity.value}
                        for o in out.opposing_factors
                    ],
                    "leak": leaks,
                }

            chain_res = run("chain", False)
            single_res = run("single", True)
            if chain_res is None and single_res is None:
                print(f"SKIP {it['id']} 缺錄製響應", file=sys.stderr)
                continue
            labels = load_labels(it.get("label_ref"), base_dir)
            rec = {
                "id": it["id"],
                "chain": chain_res,
                "single_call": single_res,
                # 評定側，僅展示，絕不進請求
                "factual_errors": labels.get("factual_errors", []),
                "developer_verdict": labels.get("developer_verdict", None),
            }
            print(json.dumps(rec, ensure_ascii=False))
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {it['id']} {e}", file=sys.stderr)
    print(f"compare done: {ok}/{len(items)}", file=sys.stderr)
    return 0 if ok == len(items) else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="FA 離線評測執行器")
    ap.add_argument("--dataset", required=True, help="v2 題庫索引 JSON 路徑")
    ap.add_argument("--base-dir", default="tests/fixtures", help="快照/響應的基目錄")
    ap.add_argument("--validate-only", action="store_true", help="僅校驗結構與分組")
    ap.add_argument("--inference", default=None, choices=["recorded"], help="用錄製響應回放")
    ap.add_argument("--compare", action="store_true", help="同題 chain/single 雙版本並排對照")
    ap.add_argument("--modes", default="chain,single_call", help="chain / single_call")
    ap.add_argument("--split", default="regression", help="評測分組")
    args = ap.parse_args()

    if args.validate_only:
        raise SystemExit(cmd_validate(args.dataset))
    if args.compare:
        raise SystemExit(cmd_compare(args.dataset, args.base_dir, args.split))
    if args.inference == "recorded":
        raise SystemExit(cmd_inference(args.dataset, args.base_dir, args.modes, args.split))
    ap.print_help()
    raise SystemExit(2)


if __name__ == "__main__":
    main()