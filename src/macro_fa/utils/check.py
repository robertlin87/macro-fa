"""環境自檢：doctor 命令與 scripts/setup_check.py 共用。

七項檢查：Python 版本 → 配置檔案 → .env/keys → FRED → Alpha Vantage → Anthropic
→ PostgreSQL → Langfuse → Node。外部連通性檢查僅在對應 key 存在時執行。
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field

import httpx

from macro_fa import __version__
from macro_fa.env import PROJECT_ROOT, load_env, missing_keys

STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str = ""


@dataclass
class CheckReport:
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return sum(1 for c in self.checks if c.status == STATUS_OK)

    @property
    def warn_count(self) -> int:
        return sum(1 for c in self.checks if c.status == STATUS_WARN)

    @property
    def fail_count(self) -> int:
        return sum(1 for c in self.checks if c.status == STATUS_FAIL)

    def render(self) -> str:
        icons = {STATUS_OK: "✅", STATUS_WARN: "⚠️", STATUS_FAIL: "❌"}
        lines = [f"macro-fa {__version__} 環境自檢\n"]
        for c in self.checks:
            detail = f" — {c.detail}" if c.detail else ""
            lines.append(f"{icons[c.status]} {c.name}{detail}")
        lines.append("")
        lines.append(f"結果: {self.ok_count} 透過, {self.warn_count} 警告, {self.fail_count} 失敗")
        return "\n".join(lines)

    @property
    def exit_code(self) -> int:
        return 1 if self.fail_count > 0 else 0


def _check_python() -> CheckResult:
    v = sys.version_info
    if (3, 12) <= (v.major, v.minor) < (3, 14):
        return CheckResult(f"Python {v.major}.{v.minor}.{v.micro}", STATUS_OK)
    return CheckResult(
        f"Python {v.major}.{v.minor}.{v.micro}",
        STATUS_FAIL,
        "需要 3.12 ≤ Python < 3.14（用 uv 裝 3.13 建 venv）",
    )


def _check_config_files() -> CheckResult:
    required = [
        PROJECT_ROOT / "config" / "config.yaml",
        PROJECT_ROOT / "config" / "symbols.yaml",
        PROJECT_ROOT / "prompts" / "fa-framework.md",
    ]
    missing = [str(p.relative_to(PROJECT_ROOT)) for p in required if not p.exists()]
    if missing:
        return CheckResult("配置檔案", STATUS_FAIL, f"缺失: {', '.join(missing)}")
    return CheckResult("配置檔案", STATUS_OK)


def _check_env_keys() -> CheckResult:
    missing = missing_keys()
    if not missing:
        return CheckResult("環境變數（必填 key）", STATUS_OK)
    return CheckResult(
        "環境變數（必填 key）",
        STATUS_WARN,
        f"缺失: {', '.join(missing)} — 請複製 .env.example 為 .env 並填寫",
    )


def _check_fred() -> CheckResult:
    key = os.getenv("FRED_API_KEY")
    if not key:
        return CheckResult("FRED 連通性", STATUS_WARN, "未配置 key，跳過")
    try:
        from fredapi import Fred

        fred = Fred(api_key=key)
        fred.get_series("FEDFUNDS", observation_start="2026-01-01", observation_end="2026-01-02")
        return CheckResult("FRED 連通性", STATUS_OK)
    except Exception as e:  # noqa: BLE001 — 診斷場景收集一切異常
        return CheckResult("FRED 連通性", STATUS_FAIL, f"{type(e).__name__}: {e}")


def _check_finnhub() -> CheckResult:
    key = os.getenv("FINNHUB_API_KEY")
    if not key:
        return CheckResult("Finnhub 連通性（新聞）", STATUS_WARN, "未配置 key，跳過")
    try:
        r = httpx.get(
            "https://finnhub.io/api/v1/news",
            params={"category": "general", "token": key},
            timeout=15,
        )
        r.raise_for_status()
        if not isinstance(r.json(), list):
            return CheckResult("Finnhub 連通性（新聞）", STATUS_FAIL, "返回異常（key 無效？）")
        return CheckResult("Finnhub 連通性（新聞）", STATUS_OK)
    except Exception as e:  # noqa: BLE001
        return CheckResult("Finnhub 連通性（新聞）", STATUS_FAIL, f"{type(e).__name__}: {e}")


def _check_deepseek() -> CheckResult:
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        return CheckResult("DeepSeek 連通性", STATUS_WARN, "未配置 key，跳過")
    try:
        from openai import OpenAI

        from macro_fa.config import load_config

        cfg = load_config().model
        client = OpenAI(api_key=key, base_url=cfg.base_url, timeout=60)
        # 最小 JSON-Mode 探測：覆蓋連通性 + 模型名 + response_format 支援（中轉站可能不支援）
        # 注意：思考型模型（v4-pro）會先"思考"再回答，max_tokens 太小會被思考過程吃光導致空內容
        resp = client.chat.completions.create(
            model=cfg.name,
            max_tokens=2000,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": 'Return JSON: {"ok": true}'}],
        )
        got = (resp.choices[0].message.content or "").strip()
        if "ok" not in got:
            return CheckResult(
                "DeepSeek 連通性",
                STATUS_FAIL,
                f"響應異常: {got[:80]!r}（中轉站行為與預期不符）",
            )
        return CheckResult(
            "DeepSeek 連通性",
            STATUS_OK,
            f"{cfg.name} @ {cfg.base_url}（JSON Mode 正常）",
        )
    except Exception as e:  # noqa: BLE001
        return CheckResult("DeepSeek 連通性", STATUS_FAIL, f"{type(e).__name__}: {e}")


def _check_anthropic() -> CheckResult:
    """備用後端檢查（未配置則跳過）。"""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return CheckResult("Anthropic 連通性（備用）", STATUS_WARN, "未配置 key，跳過")
    try:
        import anthropic

        client = anthropic.Anthropic(timeout=15)
        client.models.list(limit=1)  # 免費輕量呼叫
        return CheckResult("Anthropic 連通性（備用）", STATUS_OK)
    except Exception as e:  # noqa: BLE001
        hint = ""
        if "onnection" in str(e) or "timed out" in str(e).lower():
            hint = "（疑似網路不通，檢查代理/HTTPS_PROXY）"
        return CheckResult("Anthropic 連通性（備用）", STATUS_FAIL, f"{type(e).__name__}: {e}{hint}")


def _check_postgres() -> CheckResult:
    dsn = os.getenv("PG_DSN")
    if not dsn:
        return CheckResult("PostgreSQL（業務庫）", STATUS_WARN, "PG_DSN 未配置，跳過")
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        return CheckResult("PostgreSQL（業務庫）", STATUS_OK)
    except Exception as e:  # noqa: BLE001
        return CheckResult(
            "PostgreSQL（業務庫）", STATUS_WARN, f"{type(e).__name__}（Docker 未啟動或未安裝？）"
        )


def _check_langfuse() -> CheckResult:
    host = os.getenv("LANGFUSE_HOST", "http://localhost:3000")
    try:
        # trust_env=False：localhost 直連（系統代理會攔截本機請求造成假陽性）
        r = httpx.get(f"{host}/api/public/health", timeout=3, trust_env=False)
        if r.status_code == 200:
            return CheckResult("Langfuse", STATUS_OK, host)
        return CheckResult(
            "Langfuse", STATUS_WARN, f"{host} 響應 {r.status_code}（服務未就緒？）"
        )
    except Exception as e:  # noqa: BLE001
        return CheckResult(
            "Langfuse", STATUS_WARN, f"{host} 不可達（Docker 未啟動或未安裝？）"
        )


def _check_node() -> CheckResult:
    try:
        out = subprocess.run(
            ["node", "--version"], capture_output=True, text=True, timeout=10
        )
        if out.returncode == 0:
            return CheckResult("Node.js", STATUS_OK, out.stdout.strip())
        return CheckResult("Node.js", STATUS_WARN, "未安裝（promptfoo 評測需要）")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return CheckResult("Node.js", STATUS_WARN, "未安裝（promptfoo 評測需要）")


def run_checks() -> CheckReport:
    """執行全部自檢。"""
    load_env()
    report = CheckReport(
        checks=[
            _check_python(),
            _check_config_files(),
            _check_env_keys(),
            _check_deepseek(),
            _check_fred(),
            _check_finnhub(),
            _check_anthropic(),
            _check_postgres(),
            _check_langfuse(),
            _check_node(),
        ]
    )
    return report
