"""環境變數載入：.env → os.environ，缺失 key 給出清晰報錯。"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 必填 key（analyze 依賴）
REQUIRED_KEYS = [
    "DEEPSEEK_API_KEY",
    "FRED_API_KEY",
    "FINNHUB_API_KEY",
]

# 可選 key
OPTIONAL_KEYS = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "ALPHA_VANTAGE_API_KEY",   # 新聞端點需 Premium $49.99/月，Phase 1 暫緩
    "FXMACRODATA_API_KEY",
    "LANGFUSE_HOST",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "PG_DSN",
]


def load_env(env_path: Path | None = None) -> None:
    """載入 .env（預設專案根目錄）。"""
    path = env_path or (PROJECT_ROOT / ".env")
    if path.exists():
        load_dotenv(path, override=False)


def missing_keys() -> list[str]:
    """返回缺失的必填 key。"""
    return [k for k in REQUIRED_KEYS if not os.getenv(k)]


def env_hint() -> str:
    """缺失 key 時的人類可讀提示。"""
    missing = missing_keys()
    if not missing:
        return ""
    return (
        f"缺少環境變數: {', '.join(missing)}。"
        f"請複製 {PROJECT_ROOT / '.env.example'} 為 {PROJECT_ROOT / '.env'} 並填入 key。"
    )
