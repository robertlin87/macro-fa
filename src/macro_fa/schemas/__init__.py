"""資料契約：contract.py 是 Phase 1/2 唯一輸出契約（W1 凍結，ADR-001）。"""

from macro_fa.schemas.contract import (
    AnalysisOutput,
    Bias,
    Direction,
    Factor,
    OpposingFactor,
    RiskEvent,
    Strength,
)
from macro_fa.schemas.steps import (
    FinalDraft,
    Step1Backdrop,
    Step2Event,
    Step2KeyEvents,
    Step3Factor,
    Step3Factors,
    Step4Verdict,
    Step5Risks,
)

__all__ = [
    "AnalysisOutput",
    "Bias",
    "Direction",
    "Factor",
    "FinalDraft",
    "OpposingFactor",
    "RiskEvent",
    "Strength",
    "Step1Backdrop",
    "Step2Event",
    "Step2KeyEvents",
    "Step3Factor",
    "Step3Factors",
    "Step4Verdict",
    "Step5Risks",
]
