"""macro-fa CLI（Phase 1 命令子集，隨周次擴充套件）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from macro_fa.config import load_symbols
from macro_fa.utils.check import run_checks


def _force_utf8() -> None:
    """Windows 內碼表 936 規避：stdout/stderr 強制 UTF-8（PowerShell/管道均不亂碼）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


@click.group()
def main() -> None:
    """macro-fa: 宏觀分析 AI 引擎 Phase 1（核心引擎驗證實驗）。"""
    _force_utf8()


@main.command()
def doctor() -> None:
    """環境自檢：Python / 配置檔案 / keys / 資料來源 / 資料庫 / Langfuse / Node。"""
    report = run_checks()
    click.echo(report.render())
    raise SystemExit(report.exit_code)


@main.command()
def symbols() -> None:
    """列出已配置品種及其宏觀指標清單。"""
    try:
        defs = load_symbols()
    except Exception as e:  # noqa: BLE001
        raise click.ClickException(str(e)) from e
    for name, d in defs.items():
        series = ", ".join(d.macro_series) if d.macro_series else "（空）"
        click.echo(f"{name} [{d.market}] {d.display_name}")
        click.echo(f"  macro_series: {series}")
        click.echo(f"  analysis_hint: {'已配置' if d.analysis_hint else '待訪談填充（W2）'}")


@main.command()
@click.argument("symbol")
@click.option("--window", type=int, default=None, help="分析視窗（小時），預設取 config.yaml")
def fetch(symbol: str, window: int | None) -> None:
    """拉取品種資料不跑分析：宏觀表格 + 新聞列表（含快取，二次呼叫零網路）。"""
    from macro_fa.analyzer.formatter import format_context
    from macro_fa.analyzer.orchestrator import build_live_context
    from macro_fa.config import load_config
    from macro_fa.env import load_env

    load_env()
    symbol = symbol.upper()
    w = window or load_config().analysis.window_hours
    try:
        ctx = build_live_context(symbol, w)
    except Exception as e:  # noqa: BLE001
        raise click.ClickException(str(e)) from e
    click.echo(format_context(ctx))


@main.command()
@click.argument("symbol")
@click.option("--mode", type=click.Choice(["live", "replay"]), default="live",
              help="live=實時拉資料；replay=喂入凍結 context（評測用）")
@click.option("--provider", default=None, help="覆蓋 config.yaml 的 provider")
@click.option("--model", default=None, help="覆蓋 config.yaml 的模型名")
@click.option("--window", type=int, default=None, help="新聞回看視窗（小時，僅 live）")
@click.option("--valid-hours", type=int, default=None, help="分析有效期（小時）")
@click.option("--snapshot", type=click.Path(exists=True, dir_okay=False), default=None,
              help="凍結 context.json（replay 必填）")
@click.option("--responses", type=click.Path(exists=True, dir_okay=False), default=None,
              help="錄製響應檔案（replay 必填）")
@click.option("--max-tokens", type=int, default=None, help="每步 max_tokens（思考型模型勿小於 2000）")
@click.option("--single-call", is_flag=True, help="單呼叫變體（對比實驗用）")
def analyze(
    symbol: str, mode: str, provider: str | None, model: str | None,
    window: int | None, valid_hours: int | None,
    snapshot: str | None, responses: str | None,
    max_tokens: int | None, single_call: bool,
) -> None:
    """對指定品種跑完整宏觀分析（5 步鏈），輸出契約 JSON。"""
    from macro_fa.analyzer.orchestrator import analyze as run_analyze
    from macro_fa.env import load_env
    from macro_fa.llm.openai_compat import OpenAICompatClient
    from macro_fa.llm.replay import ReplayLLM, load_responses
    from macro_fa.models import MacroContext

    load_env()
    try:
        llm = None
        context = None
        if mode == "replay":
            if snapshot is None or responses is None:
                raise click.UsageError("replay 模式必須同時提供 --snapshot 與 --responses")
            if window is not None:
                raise click.UsageError("replay 模式禁止 --window（不得重新篩選凍結樣本）")
            context = MacroContext(**json.loads(Path(snapshot).read_text(encoding="utf-8")))
            llm = ReplayLLM(load_responses(responses))
        elif provider or model:
            llm = OpenAICompatClient(model=model)
        output = run_analyze(
            symbol.upper(), mode=mode, context=context, llm=llm,
            single_call=single_call, window_hours=window, valid_hours=valid_hours,
            max_tokens=max_tokens, trace=(mode == "live"),
            save_snapshot=(mode == "replay"),
        )
    except click.ClickException:
        raise
    except Exception as e:  # noqa: BLE001
        raise click.ClickException(f"分析失敗: {e}") from e
    click.echo(output.to_json())


@main.command()
@click.option("--mode", type=click.Choice(["live", "replay"]), default="live")
@click.option("--window", type=int, default=None)
@click.option("--manifest", type=click.Path(exists=True, dir_okay=False), default=None,
              help="批次回放清單 JSON（replay 必填；live 忽略）")
def analyze_all(mode: str, window: int | None, manifest: str | None) -> None:
    """批次分析。replay 模式走 --manifest 清單；live 模式遍歷全部已配置品種。"""
    from macro_fa.analyzer.orchestrator import analyze as run_analyze
    from macro_fa.config import load_symbols
    from macro_fa.env import load_env
    from macro_fa.llm.openai_compat import OpenAICompatClient
    from macro_fa.llm.replay import ReplayLLM, load_responses
    from macro_fa.models import MacroContext

    load_env()
    if mode == "replay":
        if not manifest:
            raise click.UsageError("replay 模式必須提供 --manifest")
        tasks = json.loads(Path(manifest).read_text(encoding="utf-8"))
        if not isinstance(tasks, list):
            raise click.UsageError("manifest 頂層必須是陣列")
        failures = 0
        for item in tasks:
            case_id = item.get("case_id", item.get("id", "?"))
            try:
                sym = str(item["symbol"]).upper()
                snap = Path(item["snapshot"])
                resp = Path(item["responses"])
                if not snap.exists() or not resp.exists():
                    raise click.UsageError(f"{case_id}: 快照或響應檔案不存在")
                context = MacroContext(**json.loads(snap.read_text(encoding="utf-8")))
                llm = ReplayLLM(load_responses(resp))
                out = run_analyze(
                    sym, mode="replay", context=context, llm=llm,
                    single_call=bool(item.get("single_call", False)),
                    trace=False, save_snapshot=True,
                )
                click.echo(json.dumps(
                    {"case_id": case_id, "symbol": sym,
                     "bias": out.bias.value, "confidence": out.confidence},
                    ensure_ascii=False,
                ))
            except Exception as e:  # noqa: BLE001 — 單項失敗不阻斷其餘
                failures += 1
                click.echo(json.dumps(
                    {"case_id": case_id, "error": str(e)}, ensure_ascii=False,
                ), err=True)
        raise SystemExit(1 if failures else 0)

    for symbol in load_symbols():
        try:
            output = run_analyze(symbol, mode=mode, window_hours=window)
            click.echo(f"{output.symbol}: {output.bias.value} conf={output.confidence}")
        except Exception as e:  # noqa: BLE001
            click.echo(f"{symbol}: 失敗 - {e}")


if __name__ == "__main__":
    main()
