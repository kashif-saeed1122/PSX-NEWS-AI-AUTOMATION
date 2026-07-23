"""
Pydantic models that flow between the four agents and out to disk.

Design rule: the schemas the crew passes around stay clean and structured;
the legacy on-disk `report_*.json` shape is assembled at the crew.py seam
to keep the frontend contract intact.
"""

from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field


# ─── Reasoning step (forces explicit chain-of-thought in the output) ───

class ReasoningStep(BaseModel):
    label: str = Field(description="Step name, e.g. 'WHAT', 'WHY IT MATTERS', 'SECOND ORDER'")
    content: str = Field(description="One or two concise sentences for this step")


# ─── Triage verdict (Tier 1 — fast batch keep/drop) ───

class TriageVerdict(BaseModel):
    symbol: str
    keep: bool = Field(description="True if tradeable today, else drop")
    conviction: int = Field(
        description="0-100, higher = stronger setup. Range enforced by the prompt, not the schema."
    )
    why: str = Field(description="One line: the single deciding factor")


class TriageBatch(BaseModel):
    verdicts: List[TriageVerdict] = Field(
        description="One verdict per input symbol; do not add or drop symbols"
    )


# ─── News Analyst output ───

class NewsStory(BaseModel):
    headline: str
    source: str
    impact: str = Field(description="POSITIVE | NEGATIVE | NEUTRAL")
    impact_score: int = Field(description="1-10, where 10 is highest market impact")
    reasoning_chain: List[ReasoningStep] = Field(
        description="Exactly 5 steps: WHAT -> WHY IT MATTERS -> SECOND ORDER -> SHARIAH LENS -> TRADER ACTION"
    )
    what: str
    why_it_matters: str
    second_order_effect: str
    shariah_lens: str
    trader_action: str
    sectors_affected: List[str] = Field(default_factory=list)
    companies_mentioned: List[str] = Field(default_factory=list)


class MacroFactors(BaseModel):
    pkr_usd: str = ""
    sbp_policy_rate: str = ""
    imf_status: str = ""
    inflation: str = ""
    oil_prices: str = ""
    other: List[str] = Field(default_factory=list)


class SectorOutlook(BaseModel):
    sector: str
    outlook: str = Field(description="POSITIVE | NEGATIVE | NEUTRAL")
    shariah_compliant: bool
    reasoning: str


class NewsBriefing(BaseModel):
    briefing_date: str
    overall_sentiment: str = Field(description="BULLISH | BEARISH | NEUTRAL | MIXED")
    sentiment_reasoning: str
    top_stories: List[NewsStory] = Field(default_factory=list)
    macro_factors: MacroFactors = Field(default_factory=MacroFactors)
    sector_outlook: List[SectorOutlook] = Field(default_factory=list)
    shariah_market_note: str = ""
    key_risks: List[str] = Field(default_factory=list)
    key_opportunities: List[str] = Field(default_factory=list)


# ─── Scout output (sector + technical pre-filter) ───

class SectorRank(BaseModel):
    sector: str
    avg_change_pct: float
    advancing: int
    declining: int
    total_volume: int
    rank_reason: str = Field(description="One sentence: why this sector is hot/cold today")


class StockSignal(BaseModel):
    symbol: str
    company: str = ""
    sector: str = ""
    shariah_compliant: bool
    kmi_index: str = Field(default="", description="KMI30 | KMIALLSHR | '' if non-Shariah")
    current_price: str
    change_pct: str
    volume: str
    rsi_label: str = ""
    sma_signal: str = ""
    trend: str = ""
    vol_label: str = ""
    rsi14: Optional[float] = None
    vol_ratio: Optional[float] = None
    w52_high_pct: Optional[float] = None
    change_pct_num: Optional[float] = None
    insider_signal: str = Field(default="", description="BUY_VERY_HIGH | BUY_HIGH | SELL_VERY_HIGH | ...")
    fipi_signal: str = Field(default="", description="FOREIGN_BUY_HIGH | FOREIGN_SELL_HIGH | ...")
    setup_note: str = Field(description="One-sentence rationale for shortlisting")


class ScoutShortlist(BaseModel):
    sector_ranking: List[SectorRank] = Field(default_factory=list)
    bullish_shortlist: List[StockSignal] = Field(
        description="~20 candidate longs across all eligible sectors, sorted by conviction"
    )
    bearish_shortlist: List[StockSignal] = Field(
        description="~10 candidate avoids: weak technicals, insider selling, or foreign exits"
    )
    scout_note: str = Field(description="2-3 sentence summary of the day's tradeable setups")


# ─── Stock Picker output (final trading report) ───

class MarketOverview(BaseModel):
    kse100_level: str = "N/A"
    kse100_change_pct: str = "N/A"
    kse100pr_level: str = "N/A"
    kmi30_level: str = "N/A"
    market_breadth: str = ""
    session_bias: str = Field(description="BULLISH | BEARISH | NEUTRAL | CAUTIOUS")
    summary: str


class BuyPick(BaseModel):
    rank: int
    symbol: str
    company: str
    sector: str
    shariah_compliant: bool = False
    kmi_index: str = ""
    current_price: str
    entry_range: str
    target_price: str
    stop_loss: str
    upside_pct: str
    holding_period: str = Field(description="intraday | 1-3 days | 1 week | 2+ weeks")
    volume_today: str
    volume_signal: str
    confidence: str = Field(description="HIGH | MEDIUM | LOW")
    reasoning_chain: List[ReasoningStep] = Field(
        description="Trend -> Momentum -> Structure -> Catalyst -> Risk -> Timing"
    )
    news_catalyst: str
    price_volume_reason: str
    second_order_play: str = ""
    risk: str


class AvoidPick(BaseModel):
    rank: int
    symbol: str
    company: str
    sector: str
    shariah_compliant: bool = False
    kmi_index: str = ""
    current_price: str
    reason: str
    risk_if_held: str


class Portfolio(BaseModel):
    note: str = ""
    buy_picks: List[BuyPick] = Field(description="EXACTLY 10 BUY picks")
    avoid_picks: List[AvoidPick] = Field(description="EXACTLY 10 AVOID picks")


class SectorPick(BaseModel):
    sector: str
    shariah_compliant: bool
    reason: str


class SectorRotation(BaseModel):
    buy_sectors: List[SectorPick] = Field(default_factory=list)
    avoid_sectors: List[SectorPick] = Field(default_factory=list)


class TradingReport(BaseModel):
    report_date: str
    market_overview: MarketOverview
    conventional_portfolio: Portfolio
    shariah_portfolio: Portfolio
    sector_rotation: SectorRotation = Field(default_factory=SectorRotation)
    macro_watch: str = ""
    disclaimer: str = "For educational purposes only. Not financial advice. Consult a licensed advisor."


# ─── Content Writer output (4 channel posts) ───

class ContentBundle(BaseModel):
    facebook: str = Field(description="Public FB teaser: no tickers, sector hints + CTA")
    free_whatsapp: str = Field(description="Free WA group: top 3 conventional + top 2 Shariah, entry zones only")
    paid_whatsapp: str = Field(description="Paid WA: full 10+10 picks, targets, stop-loss, NCCPL section")
    comprehensive: str = Field(description="Long-form report: full story-by-story analysis + both portfolios")
