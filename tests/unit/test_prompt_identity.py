"""T08：Prompt 執行身份的識別——版本錯配、同版本改正文、漏 few-shot 不得冒充同一基準。"""

from __future__ import annotations

from macro_fa.analyzer.formatter import build_system_prompt, extract_framework_version, fingerprint

FRAMEWORK_V15 = "<!-- FRAMEWORK_V1.15 -->\n\n正文：基本規則A。"
FRAMEWORK_V16 = "<!-- FRAMEWORK_V1.16 -->\n\n正文：基本規則A。"
FEWSHOT = "## 示例\n\n示例1"


def test_version_declared_and_extracted():
    assert extract_framework_version(FRAMEWORK_V16) == "FRAMEWORK_V1.16"


def test_same_version_but_changed_body_differs():
    """同一版本號下正文一旦改動，指紋必須不同。"""
    a = FRAMEWORK_V16
    b = "<!-- FRAMEWORK_V1.16 -->\n\n正文：基本規則A（被改動）。"
    assert extract_framework_version(a) == extract_framework_version(b) == "FRAMEWORK_V1.16"
    assert fingerprint(a) != fingerprint(b)


def test_version_mismatch_is_detectable():
    """版本宣告不同 → 視為不同實驗，不得混為一談。"""
    assert extract_framework_version(FRAMEWORK_V15) == "FRAMEWORK_V1.15"
    assert extract_framework_version(FRAMEWORK_V16) == "FRAMEWORK_V1.16"
    assert fingerprint(FRAMEWORK_V15) != fingerprint(FRAMEWORK_V16)


def test_missing_fewshot_changes_system_prompt():
    """漏載入 few-shot 與完整載入的 system 提示詞不同，不能被當成同一基準。"""
    with_fewshot = build_system_prompt(FRAMEWORK_V16, FEWSHOT, "XAUUSD", "")
    without_fewshot = build_system_prompt(FRAMEWORK_V16, "", "XAUUSD", "")
    assert with_fewshot != without_fewshot
    assert fingerprint(with_fewshot) != fingerprint(without_fewshot)


def test_fewshot_variant_is_separate_experiment():
    """只換 few-shot 內容而框架、品種、hint 不變，也應是獨立實驗（指紋可區分）。"""
    a = build_system_prompt(FRAMEWORK_V16, "## 示例\n\n示例A", "XAUUSD", "")
    b = build_system_prompt(FRAMEWORK_V16, "## 示例\n\n示例B", "XAUUSD", "")
    assert a != b
    assert fingerprint(a) != fingerprint(b)