"""
PSX Trading Crew — sequential 4-agent pipeline.

Flow:
    1. (Python)   Pre-filter all data
    2. (Python)   Render prompt templates with the pre-filtered inputs
    3. (CrewAI)   News Analyst -> Scout -> Stock Picker -> Content Writer
    4. (Python)   Assemble the legacy report_*.json shape for the frontend

Public entry point:

    from agents.crew import run_psx_pipeline
    out = run_psx_pipeline(free_wa_link="...", paid_channel_link="...")
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any

import yaml
from crewai import Agent, Crew, Process, Task
from dotenv import load_dotenv

from agents.llm import gpt_4o, gpt_mini
from agents.schemas import (
    ContentBundle,
    NewsBriefing,
    ScoutShortlist,
    TradingReport,
)
from agents.skills import data_loaders, learning, prefilter, technicals
from agents.skills.tools import get_insider_history, get_stock_signals

# Dual-write to Postgres.
try:
    from db.repository import (
        save_pipeline_run,
        save_news_briefing,
        save_trading_report_with_picks,
        update_pick_outcomes,
        safe,
    )
    _DB_ENABLED = True
except Exception:
    _DB_ENABLED = False
    def safe(fn, *a, **k): pass  # noqa

load_dotenv()
logger = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS_DIR = os.path.join(_HERE, "prompts")
CONFIG_DIR  = os.path.join(_HERE, "config")


# ─── YAML + template helpers ─────────────────────────────────────

def _load_yaml(filename: str) -> dict:
    with open(os.path.join(CONFIG_DIR, filename), encoding="utf-8") as f:
        return yaml.safe_load(f)


def _render(template_name: str, **vars: Any) -> str:
    """Render a .md prompt template with {{var}} placeholders."""
    path = os.path.join(PROMPTS_DIR, template_name)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for k, v in vars.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


# ─── Formatting helpers for prompt blocks ────────────────────────

def _format_articles(articles: list[dict]) -> str:
    if not articles:
        return "(no articles)"
    lines: list[str] = []
    for i, a in enumerate(articles, 1):
        lines.append(f"--- Article {i} ---")
        lines.append(f"Source : {a.get('source', '')}")
        if a.get("date"):
            lines.append(f"Date   : {a['date']}")
        lines.append(f"Title  : {a.get('title', '')}")
        if a.get("summary"):
            lines.append(f"Detail : {a['summary']}")
        lines.append("")
    return "\n".join(lines)


def _format_sector_ranking(rows: list[dict], top_n: int = 12) -> str:
    if not rows:
        return "(no sector data)"
    lines = ["SECTOR                          ADV  DEC   AVG%       VOLUME"]
    for r in rows[:top_n]:
        lines.append(
            f"{r['sector'][:30]:30s}  "
            f"{r['advancing']:3d}  {r['declining']:3d}  "
            f"{r['avg_change_pct']:+6.2f}%  "
            f"{r['total_volume']:>12,}"
        )
    return "\n".join(lines)


def _format_stock_row(s: dict) -> str:
    sc = "S" if s.get("shariah_compliant") else " "
    insider = s.get("insider_signal", "") or "-"
    fipi    = s.get("fipi_signal", "") or "-"
    return (
        f"{s['symbol']:8s} [{sc}] "
        f"Rs{s.get('current_price', '?'):>8s}  "
        f"chg:{s.get('change_pct', '?'):>7s}  "
        f"vol:{s.get('volume', '?'):>10s}  "
        f"RSI:{s.get('rsi_label', '?')[:5]:5s}  "
        f"SMA:{s.get('sma_signal', '?')[:12]:12s}  "
        f"VOL:{s.get('vol_label', '?')[:6]:6s}  "
        f"INS:{insider[:18]:18s}  "
        f"FIPI:{fipi[:18]:18s}  "
        f"score:{s.get('score', 0):+.1f}  "
        f"sector:{s.get('sector', '')[:20]} | "
        f"{s.get('rationale', '')}"
    )


def _format_shortlist(stocks: list[dict]) -> str:
    if not stocks:
        return "(empty)"
    return "\n".join(_format_stock_row(s) for s in stocks)


def _format_news_stories_block(briefing: NewsBriefing | None) -> str:
    if not briefing or not briefing.top_stories:
        return "(no stories)"
    lines: list[str] = []
    for s in briefing.top_stories:
        lines.append(f"[{s.impact} {s.impact_score}/10] {s.headline}")
        lines.append(f"  WHAT          : {s.what}")
        lines.append(f"  WHY IT MATTERS: {s.why_it_matters}")
        lines.append(f"  SECOND ORDER  : {s.second_order_effect}")
        lines.append(f"  SHARIAH LENS  : {s.shariah_lens}")
        lines.append(f"  TRADER ACTION : {s.trader_action}")
        if s.sectors_affected:
            lines.append(f"  Sectors       : {', '.join(s.sectors_affected)}")
        if s.companies_mentioned:
            lines.append(f"  Companies     : {', '.join(s.companies_mentioned)}")
        lines.append("")
    return "\n".join(lines)


def _format_news_headlines(briefing: NewsBriefing | None) -> str:
    if not briefing or not briefing.top_stories:
        return "(no headlines)"
    return "\n".join(
        f"- [{s.impact}] {s.headline}" for s in briefing.top_stories
    )


def _format_sector_outlook(briefing: NewsBriefing | None) -> str:
    if not briefing or not briefing.sector_outlook:
        return "(no sector outlook)"
    return "\n".join(
        f"- {so.sector} [{so.outlook}, shariah={so.shariah_compliant}]: {so.reasoning}"
        for so in briefing.sector_outlook
    )


def _format_macro(briefing: NewsBriefing | None) -> str:
    if not briefing:
        return "(no macro data)"
    m = briefing.macro_factors
    rows = [
        ("PKR/USD",    m.pkr_usd),
        ("SBP Policy", m.sbp_policy_rate),
        ("IMF",        m.imf_status),
        ("Inflation",  m.inflation),
        ("Oil",        m.oil_prices),
    ]
    lines = [f"- {k}: {v}" for k, v in rows if v and v != "N/A"]
    for o in m.other:
        if o:
            lines.append(f"- Other: {o}")
    return "\n".join(lines) or "(no macro data)"


def _format_indices(psx_data: dict) -> str:
    indices = psx_data.get("indices", []) or []
    if not indices:
        return "(no index data)"
    lines: list[str] = []
    for rec in indices:
        if isinstance(rec, dict):
            lines.append(" | ".join(f"{k}:{v}" for k, v in rec.items()))
    return "\n".join(lines)


# ─── Crew construction ───────────────────────────────────────────

def _build_agent(yaml_def: dict, llm, tools=None) -> Agent:
    return Agent(
        role=yaml_def["role"].strip(),
        goal=yaml_def["goal"].strip(),
        backstory=yaml_def["backstory"].strip(),
        llm=llm,
        verbose=yaml_def.get("verbose", False),
        allow_delegation=yaml_def.get("allow_delegation", False),
        tools=tools or [],
    )


# ─── Main entry ──────────────────────────────────────────────────

def run_psx_pipeline(
    *,
    free_wa_link: str = "",
    paid_channel_link: str = "",
    days_back: int = 1,
    save_history: bool = True,
) -> dict:
    """Run the 4-agent CrewAI pipeline and return the legacy report shape.

    Returns:
        {
          "news_briefing": NewsBriefing dict,
          "trading_report": TradingReport dict (with tokens_used merged in),
          "content_bundle": ContentBundle dict,
          "tokens_used": int,
        }
    """
    # ─── 1. Deterministic pre-filtering ───────────────────────────
    psx_data = data_loaders.load_psx_universe()
    learning.update_outcomes(psx_data)

    articles_raw = data_loaders.load_news_articles(days_back=days_back)
    articles     = prefilter.dedupe_headlines(articles_raw)
    logger.info("Articles: %d raw -> %d deduped", len(articles_raw), len(articles))

    sector_rank = technicals.sector_momentum(psx_data)
    scored = technicals.score_universe(psx_data, top_bullish=20, top_bearish=10)
    nccpl = data_loaders.load_nccpl()
    bullish = technicals.annotate_with_nccpl(scored["bullish"], nccpl)
    bearish = technicals.annotate_with_nccpl(scored["bearish"], nccpl)
    logger.info("Universe scored: %d total, %d bullish, %d bearish",
                len(scored["all_scored"]), len(bullish), len(bearish))

    learning_ctx = learning.build_learning_context()

    today     = datetime.now().strftime("%Y-%m-%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    # ─── 2. Render the static parts of each prompt template ──────
    news_prompt = _render(
        "news_analyst.md",
        today=today,
        yesterday=yesterday,
        article_count=len(articles),
        articles_block=_format_articles(articles),
    )

    sector_ranking_block = _format_sector_ranking(sector_rank)
    bullish_block = _format_shortlist(bullish)
    bearish_block = _format_shortlist(bearish)

    # Scout + Picker prompts reference upstream task output, but CrewAI's
    # `context=[task]` passes the structured handoff automatically. We
    # embed the deterministic pre-filter data here and let CrewAI inject
    # the upstream agents' outputs via context.
    scout_prompt = _render(
        "sector_tech_scout.md",
        today=today,
        universe_size=len(scored["all_scored"]),
        bullish_count=len(bullish),
        bearish_count=len(bearish),
        sector_ranking_block=sector_ranking_block,
        bullish_block=bullish_block,
        bearish_block=bearish_block,
        news_sentiment="(see prior task output for News Analyst's full briefing)",
        news_sentiment_reasoning="",
        news_headlines_block="(see prior task output)",
        news_sector_outlook_block="(see prior task output)",
    )

    picker_prompt = _render(
        "stock_picker.md",
        today=today,
        learning_context=learning_ctx,
        news_sentiment="(see prior task outputs for full News Analyst briefing)",
        news_sentiment_reasoning="",
        news_stories_block="(see prior task outputs)",
        macro_block="(see prior task outputs)",
        shariah_market_note="(see prior task outputs)",
        risks_block="(see prior task outputs)",
        opps_block="(see prior task outputs)",
        sector_ranking_block=sector_ranking_block,
        bullish_block=bullish_block,
        bearish_block=bearish_block,
        indices_block=_format_indices(psx_data),
    )

    nccpl_counts = {
        "insider_buy_count":  len(nccpl["insider"].get("buy_signals",  [])),
        "insider_sell_count": len(nccpl["insider"].get("sell_signals", [])),
        "foreign_buy_count":  len(nccpl["fipi"].get("foreign_buying",  [])),
        "foreign_sell_count": len(nccpl["fipi"].get("foreign_selling", [])),
    }
    content_prompt = _render(
        "content_writer.md",
        today=today,
        free_wa_link=free_wa_link or "(no link configured)",
        paid_channel_link=paid_channel_link or "(no link configured)",
        trading_report_json="(see prior task outputs for full TradingReport)",
        news_briefing_json="(see prior task outputs for full NewsBriefing)",
        **nccpl_counts,
    )

    # ─── 3. Build agents ─────────────────────────────────────────
    agent_defs = _load_yaml("agents.yaml")
    news_analyst_agent     = _build_agent(agent_defs["news_analyst"],     gpt_mini())
    scout_agent            = _build_agent(agent_defs["sector_tech_scout"], gpt_mini())
    picker_agent           = _build_agent(
        agent_defs["stock_picker"], gpt_4o(),
        tools=[get_stock_signals, get_insider_history],
    )
    writer_agent           = _build_agent(agent_defs["content_writer"],   gpt_mini())

    # ─── 4. Build tasks (with structured handoff via context=) ───
    t_news = Task(
        description=news_prompt,
        expected_output="A valid NewsBriefing JSON object with deduplicated top_stories, each containing a 5-step reasoning_chain.",
        agent=news_analyst_agent,
        output_pydantic=NewsBriefing,
    )

    t_scout = Task(
        description=scout_prompt,
        expected_output="A valid ScoutShortlist JSON with sector_ranking, bullish_shortlist, bearish_shortlist, scout_note.",
        agent=scout_agent,
        context=[t_news],
        output_pydantic=ScoutShortlist,
    )

    t_picker = Task(
        description=picker_prompt,
        expected_output="A valid TradingReport JSON with exactly 10+10 picks in each portfolio. Each BUY pick has a 6-step reasoning_chain.",
        agent=picker_agent,
        context=[t_news, t_scout],
        output_pydantic=TradingReport,
    )

    t_writer = Task(
        description=content_prompt,
        expected_output="A valid ContentBundle JSON with facebook, free_whatsapp, paid_whatsapp, and comprehensive fields populated.",
        agent=writer_agent,
        context=[t_news, t_picker],
        output_pydantic=ContentBundle,
    )

    crew = Crew(
        agents=[news_analyst_agent, scout_agent, picker_agent, writer_agent],
        tasks=[t_news, t_scout, t_picker, t_writer],
        process=Process.sequential,
        verbose=False,
    )

    logger.info("PSX crew kickoff — 4 agents, sequential")
    crew_output = crew.kickoff()

    # ─── 5. Extract validated outputs ────────────────────────────
    news_briefing: NewsBriefing = t_news.output.pydantic
    scout_out:     ScoutShortlist = t_scout.output.pydantic
    trading_report: TradingReport = t_picker.output.pydantic
    content_bundle: ContentBundle = t_writer.output.pydantic

    # ─── 6. Assemble the legacy on-disk shape ───────────────────
    token_usage = getattr(crew_output, "token_usage", None)
    total_tokens = 0
    if token_usage is not None:
        # CrewAI 1.x exposes UsageMetrics with total_tokens
        total_tokens = getattr(token_usage, "total_tokens", 0) or 0

    news_dict   = news_briefing.model_dump()
    report_dict = trading_report.model_dump()
    report_dict["report_date"]   = today
    report_dict["generated_at"]  = datetime.now().isoformat()
    report_dict["tokens_used"]   = total_tokens
    report_dict["agent_pipeline"] = "crewai"

    if save_history:
        try:
            learning.save_to_history(report_dict)
        except Exception as e:
            logger.warning("Failed to save trading history: %s", e)

    # ─── Dual-write to Postgres ──────────────────────────────────
    db_meta = {}
    if _DB_ENABLED:
        # Outcomes for any prior session's picks (idempotent).
        safe(update_pick_outcomes, psx_data)

        run_id = safe(save_pipeline_run, "crewai", total_tokens, "ok")
        if run_id is not None:
            briefing_id = safe(save_news_briefing, run_id, news_dict)
            report_id   = safe(save_trading_report_with_picks, run_id, report_dict)
            db_meta = {
                "pipeline_run_id":   str(run_id),
                "news_briefing_id":  str(briefing_id) if briefing_id else None,
                "trading_report_id": str(report_id)   if report_id   else None,
            }
            logger.info("DB write OK: pipeline_run %s, briefing %s, report %s",
                        run_id, briefing_id, report_id)

    return {
        "news_briefing":  news_dict,
        "trading_report": report_dict,
        "content_bundle": content_bundle.model_dump(),
        "tokens_used":    total_tokens,
        "_scout_summary": {
            "bullish_n": len(scout_out.bullish_shortlist),
            "bearish_n": len(scout_out.bearish_shortlist),
            "top_sectors": [r.sector for r in scout_out.sector_ranking[:5]],
        },
        "_db":            db_meta,
    }


# ─── CLI ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    out = run_psx_pipeline(save_history=False)
    print(json.dumps(out["trading_report"]["market_overview"], indent=2, ensure_ascii=False))
    print(f"\nConv buys: {len(out['trading_report']['conventional_portfolio']['buy_picks'])}")
    print(f"Shariah buys: {len(out['trading_report']['shariah_portfolio']['buy_picks'])}")
    print(f"Tokens: {out['tokens_used']}")
