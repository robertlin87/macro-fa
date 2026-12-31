"""配置載入：config.yaml + symbols.yaml → pydantic 模型（型別校驗）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from macro_fa.env import PROJECT_ROOT

CONFIG_DIR = PROJECT_ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "config.yaml"
SYMBOLS_PATH = CONFIG_DIR / "symbols.yaml"


class AnalysisConfig(BaseModel):
    window_hours: int = Field(default=72, ge=1)
    valid_hours: int = Field(default=4, ge=1)
    news_limit: int = Field(default=60, ge=1)
    selection_policy: str = Field(default="legacy")
    news_cache_ttl_s: int = Field(default=1800, ge=0)
    max_quote_age_s: int | None = Field(default=None, ge=1)
    snapshot_policy: str = Field(default="required_for_eval")


class ModelConfig(BaseModel):
    provider: str = Field(default="deepseek", description="deepseek | openai | anthropic")
    name: str = Field(default="deepseek-v4-flash")
    base_url: str = Field(default="https://api.deepseek.com")
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4000, ge=256)
    max_retries: int = Field(default=2, ge=0, le=5)


class AppConfig(BaseModel):
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    model: ModelConfig = Field(default_factory=ModelConfig)


class SymbolDef(BaseModel):
    market: str
    display_name: str = ""
    macro_series: list[str] = Field(default_factory=list)
    news_keywords: list[str] = Field(default_factory=list)
    analysis_hint: str = ""
    regions: list[str] = Field(default_factory=list)
    macro_topics: list[str] = Field(default_factory=list)
    event_exposures: list[str] = Field(default_factory=list)


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"配置檔案不存在: {path}")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=1)
def load_config() -> AppConfig:
    """載入 config/config.yaml，返回校驗後的配置。"""
    return AppConfig(**(_load_yaml(CONFIG_PATH) or {}))


@lru_cache(maxsize=1)
def load_symbols() -> dict[str, SymbolDef]:
    """載入 config/symbols.yaml，返回 {symbol: SymbolDef}。"""
    raw = _load_yaml(SYMBOLS_PATH).get("symbols", {})
    if not raw:
        raise ValueError(f"{SYMBOLS_PATH} 中沒有定義 symbols")
    return {name.upper(): SymbolDef(**defn) for name, defn in raw.items()}
