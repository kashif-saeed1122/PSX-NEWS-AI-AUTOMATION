"""Structured-output schema for the Shariah per-stock analyst.

Kept constraint-light (no length/range validators): ranges are stated in field
descriptions and enforced by validator.py, which can explain a violation back
to the model in a repair retry instead of failing at parse time.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

Signal = Literal["BUY", "ACCUMULATE", "HOLD", "REDUCE", "AVOID"]
Step = Literal["TREND", "MOMENTUM", "STRUCTURE", "CATALYST", "FLOWS", "SECTOR", "RISK", "TIMING"]
Horizon = Literal["1-3 days", "1-2 weeks", "2-4 weeks", "1-3 months"]

REQUIRED_STEPS: tuple[str, ...] = ("TREND", "MOMENTUM", "STRUCTURE", "CATALYST", "FLOWS", "SECTOR", "RISK", "TIMING")
BULLISH_SIGNALS = {"BUY", "ACCUMULATE"}
BEARISH_SIGNALS = {"REDUCE", "AVOID"}


class ReasoningClaim(BaseModel):
    step: Step
    claim: str = Field(description="1-3 sentences. Every number must be copied from the evidence pack.")
    evidence_ids: List[str] = Field(description="IDs from the evidence pack that support this claim, e.g. ['T3','N1']. At least one.")


class RiskItem(BaseModel):
    risk: str
    evidence_ids: List[str] = Field(description="Evidence IDs supporting this risk; may be empty only for generic market risk.")


class ShariahVerdict(BaseModel):
    symbol: str
    signal: Signal
    confidence: int = Field(description="0-100. Lower it when evidence is thin, conflicting, or stale.")
    entry_low: Optional[float] = Field(default=None, description="Required for BUY/ACCUMULATE; null otherwise.")
    entry_high: Optional[float] = Field(default=None, description="Required for BUY/ACCUMULATE; null otherwise.")
    target1: Optional[float] = Field(default=None, description="Required for BUY/ACCUMULATE.")
    target2: Optional[float] = None
    stop_loss: Optional[float] = Field(default=None, description="Required for BUY/ACCUMULATE; below entry_low.")
    horizon: Horizon
    reasoning: List[ReasoningClaim] = Field(
        description="One claim per step in this order: TREND, MOMENTUM, STRUCTURE, CATALYST, FLOWS, SECTOR, RISK, TIMING."
    )
    key_risks: List[RiskItem]
    data_gaps: List[str] = Field(description="Evidence you needed but the pack did not contain. Empty list if none.")
    thesis: str = Field(description="2-3 sentence summary of the call.")
