"""5 步 prompt chain 編排（預設） + 單呼叫變體（可配，評測對比用）。

chain 模式：5 次順序呼叫，上一步輸出是下一步輸入，每步過校驗門。
single 模式：1 次呼叫直接產出最終契約 JSON（另一 AI 方案的等價物）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from macro_fa.analyzer.gate import gated_complete_json
from macro_fa.analyzer.parser import assemble_output
from macro_fa.llm.base import LLMClient, LLMResult
from macro_fa.models import MacroContext
from macro_fa.schemas.contract import AnalysisOutput
from macro_fa.schemas.steps import (
    FinalDraft,
    Step1Backdrop,
    Step2KeyEvents,
    Step3Factors,
    Step4Verdict,
    Step5Risks,
)

# 每步的 JSON 欄位說明（放進 user message——system 保持位元組穩定以命中字首快取）
STEP1_SPEC = (
    "輸出 JSON：{\"growth_cycle\": str, \"central_bank_cycles\": {Fed/ECB/BOJ/BOE: 政策週期階段}, "
    "\"core_pricing_conflict\": str, \"summary\": str}"
)
STEP2_SPEC = (
    "輸出 JSON：{\"events\": [{\"event\", \"actual_vs_expected\", \"interpretation\", "
    "\"market_pricing\", \"relevance\": high/medium/low}], \"noise_filtered\": [str]}"
)
STEP3_SPEC = (
    "輸出 JSON：{\"factors\": [最多5個 {\"factor\", \"direction\": bullish/bearish/neutral, "
    "\"strength\": high/medium/low, \"weight\": 0-1, \"rationale\"}], "
    "\"contradiction_resolution\": str}"
)
STEP4_SPEC = (
    "輸出 JSON：{\"bias\": strong_bullish/bullish/neutral/bearish/strong_bearish, "
    "\"confidence\": 0-100, \"dominant_factor\": str, "
    "\"key_drivers\": [{\"factor\", \"direction\", \"weight\": high/medium/low}], "
    "\"opposing_factors\": [{\"factor\", \"direction\", \"severity\": high/medium/low}], "
    "\"reasoning_chain\": [至少3條]}"
)
STEP5_SPEC = (
    "輸出 JSON：{\"risk_events_next_7d\": [{\"date\": YYYY-MM-DD, \"event\", "
    "\"importance\": high/medium/low}], \"key_assumptions\": [至少1條]}"
)

FINAL_SPEC = (
    "輸出 JSON：{\"bias\": strong_bullish/bullish/neutral/bearish/strong_bearish, "
    "\"confidence\": 0-100, \"dominant_factor\": str, "
    "\"key_drivers\": [{\"factor\", \"direction\", \"weight\"}], "
    "\"opposing_factors\": [{\"factor\", \"direction\", \"severity\"}], "
    "\"reasoning_chain\": [至少3條], \"key_assumptions\": [至少1條], "
    "\"risk_events_next_7d\": [{\"date\", \"event\", \"importance\"}]}"
)

# 共同約束：chain 與 single_call 兩種模式共用同一段程式碼生成，避免分析原則日後分叉。
COMMON_CONSTRAINTS = (
    "共同約束：只依據輸入材料判斷，不用先驗知識補事實；"
    "缺比較基準時明確「無法比較」，不編造預期、日期或市場共識；"
    "先排除所有標的的報價、即時與歷史價格反應、技術指標、行情衍生推論與 EA 訊號，"
    "包括標題、引述及前一步結果中的描述。不得作為背景、佐證或反證，也不得據此調整信心。"
    "只改變或刪除行情，基本面方向、力道、主因、權重與信心必須不變。"
    "在判斷背景與主因前逐項查核，只採用截至分析時點最近 72 小時內首次公開的資訊。"
    "重述、轉載與如期執行不重設時間；只評估新揭露的差異。過期或時效無法確認的部分不計分，"
    "不得影響水溫、方向或信心。若無有效資訊，事件與因子清單留空，最終判定為 neutral、信心 0，說明資料不足。"
    "方向列舉 strong_bullish/bullish/neutral/bearish/strong_bearish；"
    "因子方向 bullish/bearish/neutral；等級 high/medium/low；置信度為 0-100 整數。"
)


@dataclass
class PipelineResult:
    output: AnalysisOutput
    step_results: list[LLMResult] = field(default_factory=list)
    repair_attempts: int = 0
    calls: list[dict] = field(default_factory=list)

    @property
    def total_input_tokens(self) -> int:
        return sum(r.input_tokens for r in self.step_results)

    @property
    def total_output_tokens(self) -> int:
        return sum(r.output_tokens for r in self.step_results)


class Pipeline:
    def __init__(self, llm: LLMClient, system_prompt: str, *, single_call: bool = False,
                 max_tokens_per_step: int | None = None):
        self.llm = llm
        self.system = system_prompt
        self.single_call = single_call
        self.max_tokens = max_tokens_per_step

    def run(
        self,
        ctx_text: str,
        symbol: str,
        valid_hours: int = 72,
        analysis_time: datetime | None = None,
    ) -> PipelineResult:
        calls: list[dict] = []
        if self.single_call:
            return self._run_single(ctx_text, symbol, valid_hours, analysis_time, calls)
        return self._run_chain(ctx_text, symbol, valid_hours, analysis_time, calls)

    # -- chain 模式 ----------------------------------------------------------
    def _run_chain(
        self, ctx_text: str, symbol: str, valid_hours: int,
        analysis_time: datetime | None, calls: list[dict],
    ) -> PipelineResult:
        results: list[LLMResult] = []
        repairs = 0
        prev: dict = {}

        def prev_block() -> str:
            import json

            return json.dumps(prev, ensure_ascii=False, indent=2)

        # Step 1
        s1, r1, n1 = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【Step 1 宏觀大背景識別】"
            f"只用基本面資料辨識經濟成長與利率週期，core_pricing_conflict 填最主要的基本面分歧；"
            f"缺一側證據就註明未知，不根據示例補寫當前背景。{STEP1_SPEC}\n\n{COMMON_CONSTRAINTS}",
            Step1Backdrop, max_tokens=self.max_tokens, call_log=calls,
        )
        results.append(r1); repairs += n1; prev["step1"] = s1.model_dump()
        # Step 2
        s2, r2, n2 = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【Step 2 關鍵事件篩選與解讀】"
            f"拆分事實、事前預期、修正值、觀點與條件，說明對標的的影響。"
            f"market_pricing 固定填「不評估」，不推測已反映程度；noise_filtered 只列排除類別與原因。"
            f"{STEP2_SPEC}\n\n{COMMON_CONSTRAINTS}\n\n## Step1 結果\n{prev_block()}",
            Step2KeyEvents, max_tokens=self.max_tokens, call_log=calls,
        )
        results.append(r2); repairs += n2
        # 舊回放可能包含行情推論，後續步驟只接收篩選後的事件。
        prev["step2"] = s2.model_dump(
            exclude={"events": {"__all__": {"market_pricing"}}, "noise_filtered": True}
        )
        # Step 3
        s3, r3, n3 = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【Step 3 因子識別+權重+矛盾判斷】"
            f"列出最多五個核心因子，說明傳導、相對重要性、衝突及裁決依據。{STEP3_SPEC}"
            f"\n\n{COMMON_CONSTRAINTS}\n\n## Step1+2 結果\n{prev_block()}",
            Step3Factors, max_tokens=self.max_tokens, call_log=calls,
        )
        results.append(r3); repairs += n3; prev["step3"] = s3.model_dump()
        # Step 4
        s4, r4, n4 = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【Step 4 綜合方向+置信度】"
            f"按當前框架得出五檔方向、把握程度、主因與反證；有比較基準才說明升降溫。{STEP4_SPEC}"
            f"\n\n{COMMON_CONSTRAINTS}\n\n## Step1-3 結果\n{prev_block()}",
            Step4Verdict, max_tokens=self.max_tokens, call_log=calls,
        )
        results.append(r4); repairs += n4
        # Step 5
        s5, r5, n5 = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【Step 5 風險因素+關鍵假設】"
            f"基於真實前瞻資料和第 4 步結論，說明判斷依賴的假設與可觀察的推翻條件。{STEP5_SPEC}"
            f"\n\n{COMMON_CONSTRAINTS}\n\n## Step4 結果\n{s4.model_dump_json(indent=2)}",
            Step5Risks, max_tokens=self.max_tokens, call_log=calls,
        )
        results.append(r5); repairs += n5

        output = assemble_output(symbol, s4, s5, now=analysis_time, valid_hours=valid_hours)
        return PipelineResult(output=output, step_results=results, repair_attempts=repairs, calls=calls)

    # -- single 模式 ----------------------------------------------------------
    def _run_single(
        self, ctx_text: str, symbol: str, valid_hours: int,
        analysis_time: datetime | None, calls: list[dict],
    ) -> PipelineResult:
        draft, result, repairs = gated_complete_json(
            self.llm, self.system,
            f"{ctx_text}\n\n【任務】識別宏觀背景、關鍵事件、核心因子與矛盾，"
            f"得出五檔方向、主因與反證，並給出關鍵假設與前瞻風險，直接輸出最終結論 JSON。"
            f"{FINAL_SPEC}\n\n{COMMON_CONSTRAINTS}",
            FinalDraft,
            max_tokens=self.max_tokens or 8000, call_log=calls,
        )
        # 複用與 chain 相同的組裝入口，保證 timestamp/valid_until 由同一段程式碼生成
        step4 = Step4Verdict(
            bias=draft.bias,
            confidence=draft.confidence,
            dominant_factor=draft.dominant_factor,
            key_drivers=draft.key_drivers,
            opposing_factors=draft.opposing_factors,
            reasoning_chain=draft.reasoning_chain,
        )
        step5 = Step5Risks(
            risk_events_next_7d=draft.risk_events_next_7d,
            key_assumptions=draft.key_assumptions,
        )
        output = assemble_output(symbol, step4, step5, now=analysis_time, valid_hours=valid_hours)
        return PipelineResult(output=output, step_results=[result], repair_attempts=repairs, calls=calls)
