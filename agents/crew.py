"""
PSX Trading Crew — @CrewBase, 3-tier funnel.

Pipeline (orchestrated by the sync `run_psx_pipeline` wrapper, because the
parallel triage fan-out cannot live inside a single sequential kickoff):

    1. (Python)   prepare(): concurrent data loaders + ONE signals compute +
                  Tier 0 deterministic screen of ~500 stocks -> wide, sector-
                  diverse candidate pool (~60 bullish + ~20 bearish).
    2. (CrewAI)   intel_crew: News Analyst -> NewsBriefing.
    3. (CrewAI)   triage_crew via kickoff_for_each_async: Tier 1 — concurrent
                  gpt-mini batches score every candidate (keep/drop + conviction)
                  -> ~20 bullish + ~10 bearish survivors.
    4. (CrewAI)   report_crew: Stock Picker (Tier 2 deep-dive, tools mandated)
                  -> Content Writer.
    5. (Python)   Assemble the legacy report_*.json shape + Postgres dual-write.

Public entry point:

    from agents.crew import run_psx_pipeline
    out = run_psx_pipeline(free_wa_link="...", paid_channel_link="...")
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any

from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, task, crew
from dotenv import load_dotenv

from agents.llm import gpt_4o, gpt_mini
from agents.schemas import (
    ContentBundle,
    NewsBriefing,
    TradingReport,
    TriageBatch,
)
from agents.skills import data_loaders, learning, prefilter, technicals
from agents.skills.technicals import _diverse_take
from agents.skills.tools import (
    clear_signals_cache,
    get_insider_history,
    get_stock_signals,
    set_signals_cache,
)

# Dual-write to Postgres.
try:
    from db.repository import (
        save_pipeline_run,
        save_news_briefing,
        save_trading_report_with_picks,
        save_posts,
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

# ─── Funnel tuning ───────────────────────────────────────────────
TRIAGE_BATCH_SIZE     = 10
MAX_TRIAGE_BATCHES    = 8      # hard cap so triage cost can never explode
SURVIVORS_BULLISH     = 20
SURVIVORS_BEARISH     = 10
SURVIVOR_SECTOR_CAP   = 4
SURVIVOR_MIN_SHARIAH  = 8


# ─── Template helper ─────────────────────────────────────────────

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


def _num(v, fmt: str = "{:.0f}") -> str:
    """Format a numeric signal, rendering None/missing as '?'."""
    if v is None or v == "":
        return "?"
    try:
        return fmt.format(float(v))
    except (ValueError, TypeError):
        return "?"


def _format_stock_row(s: dict) -> str:
    sc = "S" if s.get("shariah_compliant") else " "
    insider = s.get("insider_signal", "") or "-"
    fipi    = s.get("fipi_signal", "") or "-"
    # Raw numbers next to the categorical labels so the LLM reasons on magnitudes.
    rsi  = f"{s.get('rsi_label', '?')[:5]:5s}({_num(s.get('rsi14'))})"
    vol  = f"{s.get('vol_label', '?')[:6]:6s}({_num(s.get('vol_ratio'), '{:.1f}')}x)"
    w52  = f"52wH:{_num(s.get('w52_high_pct'), '{:+.1f}')}%"
    row = (
        f"{s['symbol']:8s} [{sc}] "
        f"Rs{s.get('current_price', '?'):>8s}  "
        f"chg:{s.get('change_pct', '?'):>7s}  "
        f"vol:{s.get('volume', '?'):>10s}  "
        f"RSI:{rsi:12s}  "
        f"SMA:{s.get('sma_signal', '?')[:12]:12s}  "
        f"VOL:{vol:16s}  "
        f"{w52:11s}  "
        f"INS:{insider[:18]:18s}  "
        f"FIPI:{fipi[:18]:18s}  "
        f"score:{s.get('score', 0):+.1f}  "
        f"sector:{s.get('sector', '')[:20]}"
    )
    # Triage survivors carry a conviction + one-line rationale; show it when present.
    if s.get("conviction") is not None:
        row += f"  conv:{s.get('conviction')}  why:{s.get('why', '')}"
    else:
        row += f" | {s.get('rationale', '')}"
    return row


def _format_shortlist(stocks: list[dict]) -> str:
    if not stocks:
        return "(empty)"
    return "\n".join(_format_stock_row(s) for s in stocks)


def _format_bullets(items: list[str]) -> str:
    items = [i for i in (items or []) if i]
    return "\n".join(f"- {i}" for i in items) or "(none)"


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
    if indices:
        lines: list[str] = []
        for rec in indices:
            if isinstance(rec, dict):
                lines.append(" | ".join(f"{k}:{v}" for k, v in rec.items()))
        return "\n".join(lines)
    # DB-first payloads carry breadth per index in indices_computed instead.
    computed = psx_data.get("indices_computed", {}) or {}
    if computed:
        return "\n".join(
            " | ".join(f"{k}:{v}" for k, v in rec.items())
            for rec in computed.values() if isinstance(rec, dict)
        )
    return "(no index data)"


# ─── Agent + token helpers ───────────────────────────────────────

def _build_agent(yaml_def: dict, llm, tools=None, max_iter: int | None = None) -> Agent:
    kw: dict[str, Any] = dict(
        role=yaml_def["role"].strip(),
        goal=yaml_def["goal"].strip(),
        backstory=yaml_def["backstory"].strip(),
        llm=llm,
        verbose=yaml_def.get("verbose", False),
        allow_delegation=yaml_def.get("allow_delegation", False),
        tools=tools or [],
    )
    if max_iter is not None:
        kw["max_iter"] = max_iter
    return Agent(**kw)


def _tokens_of(crew_output) -> int:
    tu = getattr(crew_output, "token_usage", None)
    return (getattr(tu, "total_tokens", 0) or 0) if tu is not None else 0


def _select_survivors(items: list[dict], *, n: int, cap: int, min_shariah: int) -> list[dict]:
    """Pick `n` survivors from a conviction-sorted list, reserving a Shariah
    minimum and capping any one sector, then restore conviction order."""
    counts: dict[str, int] = {}
    shariah_first = [s for s in items if s.get("shariah_compliant")]
    reserved = _diverse_take(shariah_first, min_shariah, cap, counts)
    reserved_syms = {s["symbol"] for s in reserved}
    remaining = [s for s in items if s["symbol"] not in reserved_syms]
    out = reserved + _diverse_take(remaining, max(0, n - len(reserved)), cap, counts)
    out.sort(key=lambda x: (x.get("conviction", 0), x.get("score", 0)), reverse=True)
    return out


# ─── Crew definition ─────────────────────────────────────────────

@CrewBase
class PsxCrew:
    """The PSX trading crew. agents.yaml + tasks.yaml are the live config.

    Agents and tasks use the idiomatic @agent/@task decorators. Three crew
    builders are exposed instead of one @crew: the News stage, the parallel
    Triage fan-out (kickoff_for_each_async), and the Picker->Writer report
    stage cannot share a single sequential kickoff.
    """

    agents_config = "config/agents.yaml"
    tasks_config  = "config/tasks.yaml"

    def __init__(self, *, free_wa_link: str = "", paid_channel_link: str = "",
                 days_back: int = 1, articles_override: list[dict] | None = None,
                 news_note: str = "", picker_focus_note: str = "") -> None:
        self.free_wa_link = free_wa_link
        self.paid_channel_link = paid_channel_link
        self.days_back = days_back
        # Custom-analysis hooks: hand-picked articles + steering notes.
        self.articles_override = articles_override
        self.news_note = news_note
        self.picker_focus_note = picker_focus_note
        # Filled by prepare():
        self._psx_data: dict = {}
        self._nccpl: dict = {}
        self._articles: list[dict] = []
        self._signals_map: dict = {}
        self._scored: dict = {}
        self._sector_rank: list[dict] = []
        self._bullish: list[dict] = []
        self._bearish: list[dict] = []
        self._learning_ctx: str = ""
        self._today: str = ""
        self._yesterday: str = ""
        self._triage_tokens: int = 0

    # ── Deterministic prep: concurrent loaders + single signals compute + Tier 0
    def prepare(self) -> None:
        self._today     = datetime.now().strftime("%Y-%m-%d")
        self._yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

        async def _load_all():
            return await asyncio.gather(
                asyncio.to_thread(data_loaders.load_psx_universe),
                asyncio.to_thread(data_loaders.load_news_articles, self.days_back),
                asyncio.to_thread(data_loaders.load_nccpl),
            )

        psx, articles_raw, nccpl = asyncio.run(_load_all())
        self._psx_data, self._nccpl = psx, nccpl
        if self.articles_override is not None:
            articles_raw = self.articles_override

        # Mark prior sessions' outcomes — WRITES a file, must be sequential.
        learning.update_outcomes(psx)

        self._articles = prefilter.dedupe_headlines(articles_raw)
        logger.info("Articles: %d raw -> %d deduped", len(articles_raw), len(self._articles))

        # Compute the signal map ONCE and share it with the picker's tool.
        self._signals_map = technicals.load_signals_map()
        set_signals_cache(self._signals_map)

        self._sector_rank = technicals.sector_momentum(psx)
        self._scored = technicals.score_universe(psx, signals_map=self._signals_map)
        self._bullish = technicals.annotate_with_nccpl(self._scored["bullish"], nccpl)
        self._bearish = technicals.annotate_with_nccpl(self._scored["bearish"], nccpl)
        logger.info("Tier 0: %d scored -> pool %d bullish + %d bearish",
                    len(self._scored["all_scored"]), len(self._bullish), len(self._bearish))

        self._learning_ctx = learning.build_learning_context()

    # ── Agents ───────────────────────────────────────────────────
    @agent
    def news_analyst(self) -> Agent:
        # 8-10 stories, each with a 5-step chain + flat fields — needs headroom.
        return _build_agent(self.agents_config["news_analyst"], gpt_mini(max_tokens=8000))

    @agent
    def triage_scout(self) -> Agent:
        # Terse verdicts only — keep the output budget small for cost.
        return _build_agent(self.agents_config["triage_scout"], gpt_mini())

    @agent
    def stock_picker(self) -> Agent:
        # The picker is mandated to call both tools for every BUY (~20 BUYs ×
        # 2 tools); the default max_iter of 25 would truncate it, so give it
        # generous headroom (tool calls are cheap local DB reads).
        return _build_agent(
            self.agents_config["stock_picker"], gpt_4o(),
            tools=[get_stock_signals, get_insider_history],
            max_iter=60,
        )

    @agent
    def content_writer(self) -> Agent:
        # Four posts in one shot, incl. a long-form comprehensive report —
        # by far the largest output in the crew.
        return _build_agent(self.agents_config["content_writer"], gpt_mini(max_tokens=16000))

    # ── Tasks (description/expected_output/agent from tasks.yaml) ─
    @task
    def news_analysis(self) -> Task:
        return Task(config=self.tasks_config["news_analysis"], output_pydantic=NewsBriefing)

    @task
    def stock_triage(self) -> Task:
        return Task(config=self.tasks_config["stock_triage"], output_pydantic=TriageBatch)

    @task
    def stock_picking(self) -> Task:
        return Task(config=self.tasks_config["stock_picking"], output_pydantic=TradingReport)

    @task
    def content_writing(self) -> Task:
        return Task(
            config=self.tasks_config["content_writing"],
            context=[self.stock_picking()],
            output_pydantic=ContentBundle,
        )

    # ── Crew builders ────────────────────────────────────────────
    def intel_crew(self) -> Crew:
        return Crew(agents=[self.news_analyst()], tasks=[self.news_analysis()],
                    process=Process.sequential, verbose=False)

    def triage_crew(self) -> Crew:
        # Kicked off via kickoff_for_each_async over candidate batches.
        return Crew(agents=[self.triage_scout()], tasks=[self.stock_triage()],
                    process=Process.sequential, verbose=False)

    @crew
    def report_crew(self) -> Crew:
        picker = self.stock_picking()
        writer = self.content_writing()
        return Crew(agents=[self.stock_picker(), self.content_writer()],
                    tasks=[picker, writer], process=Process.sequential, verbose=False)

    # ── Prompt-body renderers (fully rendered, injected via {…_body}) ─
    def news_body(self) -> str:
        articles_block = _format_articles(self._articles)
        if self.news_note:
            articles_block = f"NOTE: {self.news_note}\n\n{articles_block}"
        return _render(
            "news_analyst.md",
            today=self._today, yesterday=self._yesterday,
            article_count=len(self._articles),
            articles_block=articles_block,
        )

    def _news_context_block(self, nb: NewsBriefing) -> str:
        return (
            f"Overall sentiment: {nb.overall_sentiment}\n"
            f"{nb.sentiment_reasoning}\n\n"
            f"Headlines:\n{_format_news_headlines(nb)}\n\n"
            f"Sector outlook:\n{_format_sector_outlook(nb)}"
        )

    def triage_body(self, batch: list[dict], news_ctx: str) -> str:
        return _render(
            "triage_scout.md",
            today=self._today,
            news_context_block=news_ctx,
            candidates_block=_format_shortlist(batch),
        )

    def picker_body(self, nb: NewsBriefing, survivors: dict) -> str:
        learning_ctx = self._learning_ctx
        if self.picker_focus_note:
            learning_ctx = f"{learning_ctx}\n{self.picker_focus_note}"
        return _render(
            "stock_picker.md",
            today=self._today,
            learning_context=learning_ctx,
            news_sentiment=nb.overall_sentiment,
            news_sentiment_reasoning=nb.sentiment_reasoning,
            news_stories_block=_format_news_stories_block(nb),
            macro_block=_format_macro(nb),
            shariah_market_note=nb.shariah_market_note or "(none)",
            risks_block=_format_bullets(nb.key_risks),
            opps_block=_format_bullets(nb.key_opportunities),
            sector_ranking_block=_format_sector_ranking(self._sector_rank),
            bullish_block=_format_shortlist(survivors["bullish"]),
            bearish_block=_format_shortlist(survivors["bearish"]),
            indices_block=_format_indices(self._psx_data),
        )

    def writer_body(self, nb: NewsBriefing) -> str:
        ins = self._nccpl.get("insider", {})
        fipi = self._nccpl.get("fipi", {})
        return _render(
            "content_writer.md",
            today=self._today,
            free_wa_link=self.free_wa_link or "(no link configured)",
            paid_channel_link=self.paid_channel_link or "(no link configured)",
            trading_report_json="(provided as task context — the full TradingReport)",
            news_briefing_json=json.dumps(nb.model_dump(), ensure_ascii=False),
            insider_buy_count=len(ins.get("buy_signals", [])),
            insider_sell_count=len(ins.get("sell_signals", [])),
            foreign_buy_count=len(fipi.get("foreign_buying", [])),
            foreign_sell_count=len(fipi.get("foreign_selling", [])),
        )

    # ── Tier 1: concurrent triage ────────────────────────────────
    def run_triage(self, nb: NewsBriefing) -> dict:
        """Score the candidate pool in concurrent gpt-mini batches and return
        the survivor shortlists. Degrades gracefully to the deterministic pool
        if triage errors out."""
        pool = list(self._bullish) + list(self._bearish)
        if not pool:
            return {"bullish": [], "bearish": []}

        batches = [pool[i:i + TRIAGE_BATCH_SIZE]
                   for i in range(0, len(pool), TRIAGE_BATCH_SIZE)][:MAX_TRIAGE_BATCHES]
        dropped = len(pool) - sum(len(b) for b in batches)
        if dropped:
            logger.info("Triage cap: %d lowest-scored candidates not triaged", dropped)

        news_ctx = self._news_context_block(nb)
        inputs = [{"triage_body": self.triage_body(b, news_ctx)} for b in batches]

        verdicts: dict[str, Any] = {}
        try:
            results = asyncio.run(self.triage_crew().kickoff_for_each_async(inputs=inputs))
            for out in results:
                self._triage_tokens += _tokens_of(out)
                tb = getattr(out, "pydantic", None)
                for v in (tb.verdicts if tb else []):
                    verdicts[v.symbol.upper()] = v
        except Exception as e:
            logger.warning("Triage failed (%s); falling back to deterministic pool", e)

        def _keep(items: list[dict]) -> list[dict]:
            out: list[dict] = []
            for s in items:
                v = verdicts.get(s["symbol"].upper())
                s2 = dict(s)
                if v is None:
                    # No verdict (triage gap/failure): keep on the pre-filter score
                    # so we never silently lose a candidate.
                    s2["conviction"] = int(max(0, min(100, s.get("score", 0) * 10)))
                    s2["why"] = "(no triage verdict; kept on pre-filter score)"
                    out.append(s2)
                elif v.keep:
                    s2["conviction"] = v.conviction
                    s2["why"] = v.why
                    out.append(s2)
            out.sort(key=lambda x: (x.get("conviction", 0), x.get("score", 0)), reverse=True)
            return out

        survivors_bull = _select_survivors(
            _keep(self._bullish), n=SURVIVORS_BULLISH,
            cap=SURVIVOR_SECTOR_CAP, min_shariah=SURVIVOR_MIN_SHARIAH,
        )
        survivors_bear = _diverse_take(_keep(self._bearish), SURVIVORS_BEARISH, SURVIVOR_SECTOR_CAP)
        logger.info("Tier 1: survivors %d bullish + %d bearish",
                    len(survivors_bull), len(survivors_bear))
        return {"bullish": survivors_bull, "bearish": survivors_bear}


# ─── Staged runner + main entry ──────────────────────────────────

class PsxPipelineSession:
    """Staged wrapper around PsxCrew so callers (the SSE pipeline) can emit
    progress between tiers. Call the stages in order:

        stage_prepare() -> stage_news() -> stage_triage() -> stage_report()

    stage_report() returns the full pipeline output dict (same contract as
    run_psx_pipeline). Always call close() when done (clears the shared
    signals cache); run_psx_pipeline() composes all stages for one-shot use.
    """

    def __init__(self, *, free_wa_link: str = "", paid_channel_link: str = "",
                 days_back: int = 1, save_history: bool = True,
                 articles_override: list[dict] | None = None,
                 news_note: str = "", picker_focus_note: str = "") -> None:
        self.save_history = save_history
        self.crew = PsxCrew(
            free_wa_link=free_wa_link, paid_channel_link=paid_channel_link,
            days_back=days_back, articles_override=articles_override,
            news_note=news_note, picker_focus_note=picker_focus_note,
        )
        self.news_briefing: NewsBriefing | None = None
        self.survivors: dict | None = None
        self._intel_tokens = 0

    # ── Tier 0: deterministic prep + screen ──────────────────────
    def stage_prepare(self) -> dict:
        self.crew.prepare()
        return {
            "articles": len(self.crew._articles),
            "scored":   len(self.crew._scored.get("all_scored", [])),
            "bullish":  len(self.crew._bullish),
            "bearish":  len(self.crew._bearish),
        }

    # ── News Analyst ─────────────────────────────────────────────
    def stage_news(self) -> dict:
        intel_out = self.crew.intel_crew().kickoff(
            inputs={"news_body": self.crew.news_body()}
        )
        self._intel_tokens = _tokens_of(intel_out)
        self.news_briefing = self.crew.news_analysis().output.pydantic
        nb = self.news_briefing
        return {
            "sentiment": nb.overall_sentiment,
            "stories":   len(nb.top_stories),
            "tokens":    self._intel_tokens,
        }

    # ── Tier 1: concurrent triage ────────────────────────────────
    def stage_triage(self) -> dict:
        self.survivors = self.crew.run_triage(self.news_briefing)
        return {
            "bullish": len(self.survivors["bullish"]),
            "bearish": len(self.survivors["bearish"]),
            "tokens":  self.crew._triage_tokens,
        }

    # ── Tier 2: deep-dive picker + writer, assemble, persist ─────
    def stage_report(self) -> dict:
        psx = self.crew
        report_out = psx.report_crew().kickoff(inputs={
            "picker_body": psx.picker_body(self.news_briefing, self.survivors),
            "writer_body": psx.writer_body(self.news_briefing),
        })
        trading_report: TradingReport = psx.stock_picking().output.pydantic
        content_bundle: ContentBundle = psx.content_writing().output.pydantic

        total_tokens = self._intel_tokens + psx._triage_tokens + _tokens_of(report_out)

        news_dict   = self.news_briefing.model_dump()
        report_dict = trading_report.model_dump()
        report_dict["report_date"]    = psx._today
        report_dict["generated_at"]   = datetime.now().isoformat()
        report_dict["tokens_used"]    = total_tokens
        report_dict["agent_pipeline"] = "crewai"
        bundle_dict = content_bundle.model_dump()

        if self.save_history:
            learning.save_to_history(report_dict)  # best-effort file mirror

        # Postgres dual-write: run -> briefing -> report+picks -> posts.
        db_meta = {}
        if _DB_ENABLED:
            safe(update_pick_outcomes, psx._psx_data)
            run_id = safe(save_pipeline_run, "crewai", total_tokens, "ok")
            if run_id is not None:
                briefing_id = safe(save_news_briefing, run_id, news_dict)
                report_id   = safe(save_trading_report_with_picks, run_id, report_dict)
                safe(save_posts, bundle_dict, report_id)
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
            "content_bundle": bundle_dict,
            "tokens_used":    total_tokens,
            "_triage_summary": {
                "bullish_n": len(self.survivors["bullish"]),
                "bearish_n": len(self.survivors["bearish"]),
                "top_sectors": [r["sector"] for r in psx._sector_rank[:5]],
            },
            "_db":            db_meta,
        }

    def close(self) -> None:
        clear_signals_cache()


def run_psx_pipeline(
    *,
    free_wa_link: str = "",
    paid_channel_link: str = "",
    days_back: int = 1,
    save_history: bool = True,
    articles_override: list[dict] | None = None,
    news_note: str = "",
    picker_focus_note: str = "",
) -> dict:
    """Run the 3-tier CrewAI pipeline and return the legacy report shape.

    articles_override / news_note / picker_focus_note support the custom-
    analysis endpoint (hand-picked articles + symbol focus).

    Returns:
        {
          "news_briefing": NewsBriefing dict,
          "trading_report": TradingReport dict (with tokens_used merged in),
          "content_bundle": ContentBundle dict,
          "tokens_used": int,
        }
    """
    sess = PsxPipelineSession(
        free_wa_link=free_wa_link, paid_channel_link=paid_channel_link,
        days_back=days_back, save_history=save_history,
        articles_override=articles_override, news_note=news_note,
        picker_focus_note=picker_focus_note,
    )
    try:
        sess.stage_prepare()
        sess.stage_news()
        sess.stage_triage()
        return sess.stage_report()
    finally:
        sess.close()


# ─── CLI ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    out = run_psx_pipeline(save_history=False)
    print(json.dumps(out["trading_report"]["market_overview"], indent=2, ensure_ascii=False))
    print(f"\nConv buys: {len(out['trading_report']['conventional_portfolio']['buy_picks'])}")
    print(f"Shariah buys: {len(out['trading_report']['shariah_portfolio']['buy_picks'])}")
    print(f"Tokens: {out['tokens_used']}")
