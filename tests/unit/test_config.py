"""配置載入與校驗單測。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from macro_fa.config import AnalysisConfig, load_config, load_symbols


def test_load_config_defaults():
    cfg = load_config()
    assert cfg.analysis.window_hours == 72
    assert cfg.model.provider == "deepseek"
    assert cfg.model.name == "deepseek-v4-pro"
    assert cfg.model.base_url.startswith("https://")
    assert cfg.model.temperature == 0.1


def test_valid_hours_separate_from_lookback():
    """T05：回看時長（window_hours）與有效期（valid_hours）相互獨立。"""
    cfg = load_config()
    assert cfg.analysis.window_hours == 72
    assert cfg.analysis.valid_hours == 4
    assert cfg.analysis.news_limit == 60


def test_analysis_config_rejects_zero_and_negative():
    for bad in (0, -1):
        with pytest.raises(ValidationError):
            AnalysisConfig(window_hours=bad)
        with pytest.raises(ValidationError):
            AnalysisConfig(valid_hours=bad)


def test_load_symbols_five_assets():
    defs = load_symbols()
    assert set(defs) == {"EURUSD", "XAUUSD", "SPX500", "BTCUSD", "USDJPY"}
    assert "FEDFUNDS" in defs["EURUSD"].macro_series
    assert defs["EURUSD"].market == "forex"


def test_load_symbols_unknown_raises():
    defs = load_symbols()
    with pytest.raises(KeyError):
        defs["NOTEXIST"]
