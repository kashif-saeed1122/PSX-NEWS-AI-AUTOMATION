"""
PSX Trading pipeline — 3-tier funnel on Claude (one structured call per stage).

Pipeline (orchestrated by the sync `run_psx_pipeline` wrapper / the staged
`PsxPipelineSession` used by the SSE endpoint):

    1. (Python)  prepare(): concurrent data loaders + ONE signals compute +
                 Tier 0 deterministic screen of ~500 stocks -> wide, sector-
                 diverse candidate pool (~60 bullish + ~20 bearish).
    2. (Claude)  News Analyst (Sonnet) -> NewsBriefing.
    3. (Claude)  Tier 1 triage (Haiku), concurrent batches -> keep/drop +
                 conviction -> ~20 bullish + ~10 bearish survivors.
    4. (Claude)  Stock Picker (Opus, streamed) -> TradingReport. The signal and
                 NCCPL data the picker used to fetch with ~40 tool calls is now
                 prefetched onto every survivor row, so there are no tool
                 round-trips and no "skipped the tool" failure mode.
    5. (Claude)  Content Writer (Sonnet, streamed) -> ContentBundle.
    6. (Python)  Assemble the legacy report_*.json shape + Postgres dual-write.

Models/effort per stage come from agents/claude_client.py (admin-overridable).
Role/goal/backstory still live in config/agents.yaml and become each stage's
cached system prompt; prompt bodies live in prompts/*.md.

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

import yaml
from dotenv import load_dotenv

from agents import claude_client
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
    # Distance below the high of the stored window (up to 200 sessions) — NOT
    # a true 52-week high, so it is labelled honestly.
    w52  = f"winH:{_num(s.get('w52_high_pct'), '{:+.1f}')}%"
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
    # Prefetched tool data (formerly get_stock_signals / get_insider_history).
    extra = []
    if s.get("trend"):
        extra.append(f"trend:{s['trend']}")
    if s.get("days_of_data"):
        extra.append(f"hist:{s['days_of_data']}d")
    if s.get("insider_detail"):
        extra.append(f"insider:{s['insider_detail']}")
    if extra:
        row += "  " + " ".join(extra)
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


# ─── Stage prompt helpers ────────────────────────────────────────

_CONFIG_DIR = os.path.join(_HERE, "config")


def _load_yaml(name: str) -> dict:
    with open(os.path.join(_CONFIG_DIR, name), encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _system_prompt(agent_def: dict, task_def: dict) -> str:
    """Stable per-stage system prompt (cached): role + goal + backstory + the
    output contract. Dated, per-run content goes in the user message."""
    return (
        f"You are a {agent_def['role'].strip()}\n\n"
        f"Goal: {agent_def['goal'].strip()}\n\n"
        f"Background: {agent_def['backstory'].strip()}\n\n"
        f"Output contract: {task_def['expected_output'].strip()} "
        f"Use only facts given in the request; never invent prices, tickers or events."
    )


def _tokens(res) -> int:
    if res is None:
        return 0
    return res.tokens_in + res.tokens_cache_write + res.tokens_cached + res.tokens_out


def _add_usage(usage: dict, stage: str, res) -> None:
    """Accumulate one call's four billing meters + cost under its stage."""
    u = usage.setdefault(stage, {"model": res.served_model or res.model, "effort": res.effort, "calls": 0,
                                 "uncached_in": 0, "cache_write": 0, "cache_read": 0, "output": 0,
                                 "cost_usd": 0.0, "latency_ms": 0})
    u["calls"] += 1
    u["uncached_in"] += res.tokens_in
    u["cache_write"] += res.tokens_cache_write
    u["cache_read"] += res.tokens_cached
    u["output"] += res.tokens_out
    u["cost_usd"] = round(u["cost_usd"] + res.cost_usd, 6)
    u["latency_ms"] += res.latency_ms or 0


def usage_totals(usage: dict) -> dict:
    keys = ("calls", "uncached_in", "cache_write", "cache_read", "output", "cost_usd")
    t = {k: sum(v.get(k, 0) for v in usage.values()) for k in keys}
    t["cost_usd"] = round(t["cost_usd"], 6)
    return t


def _shariah_universe() -> tuple[set[str], str]:
    """(symbols, prompt block) of the active finalized Shariah KSE-100 universe,
    or (empty, note) when none is finalized yet."""
    try:
        from agents.shariah.universe import active_members
        _, members = active_members()
    except Exception:
        members = []
    if not members:
        return set(), "(no finalized Shariah KSE-100 universe yet — use the [S] flag on each row: KMI30 / KMIALLSHR membership)"
    by_sec: dict[str, list[str]] = {}
    for m in members:
        by_sec.setdefault(m.get("sector") or "UNKNOWN", []).append(m["symbol"] + ("*" if m.get("in_kmi30") else ""))
    lines = ["(* = also in KMI-30)"] + [f"{sec}: {', '.join(sorted(syms))}" for sec, syms in sorted(by_sec.items())]
    return {m["symbol"] for m in members}, "\n".join(lines)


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


# ─── Pipeline definition ─────────────────────────────────────────

class PsxCrew:
    """Data prep + prompt rendering + Tier-1 triage for the PSX pipeline.
    agents.yaml / tasks.yaml remain the live role/output-contract config;
    every LLM stage is one structured Claude call via agents.claude_client."""

    def __init__(self, *, free_wa_link: str = "", paid_channel_link: str = "",
                 days_back: int = 1, articles_override: list[dict] | None = None,
                 news_note: str = "", picker_focus_note: str = "") -> None:
        self.agents_config = _load_yaml("agents.yaml")
        self.tasks_config = _load_yaml("tasks.yaml")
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
        self._usage: dict = {}   # stage -> four billing meters + cost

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

    # ── Stage system prompts (stable → prompt-cached) ────────────
    def system_for(self, agent_key: str, task_key: str) -> str:
        return _system_prompt(self.agents_config[agent_key], self.tasks_config[task_key])

    # ── Prefetch: what the picker used to fetch with tool calls ──
    def prefetch_insider_detail(self, rows: list[dict]) -> list[dict]:
        """Attach a compact NCCPL insider/FIPI summary to each survivor row
        (formerly get_insider_history). NCCPL is loaded once per run."""
        ins = self._nccpl.get("insider", {}) or {}
        fipi = self._nccpl.get("fipi", {}) or {}

        def idx(items):
            out: dict[str, list[dict]] = {}
            for it in items or []:
                out.setdefault((it.get("symbol") or "").upper(), []).append(it)
            return out
        buys, sells = idx(ins.get("buy_signals")), idx(ins.get("sell_signals"))
        fbuy, fsell = idx(fipi.get("foreign_buying")), idx(fipi.get("foreign_selling"))
        out = []
        for s in rows:
            sym = s["symbol"].upper()
            bits = []
            if buys.get(sym):
                bits.append(f"{len(buys[sym])}xBUY")
            if sells.get(sym):
                bits.append(f"{len(sells[sym])}xSELL")
            if fbuy.get(sym):
                bits.append("FIPI+")
            if fsell.get(sym):
                bits.append("FIPI-")
            out.append({**s, "insider_detail": ",".join(bits)} if bits else s)
        return out

    # ── Prompt-body renderers ────────────────────────────────────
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

    def picker_body(self, nb: NewsBriefing, survivors: dict, shariah_block: str = "") -> str:
        learning_ctx = self._learning_ctx
        if self.picker_focus_note:
            learning_ctx = f"{learning_ctx}\n{self.picker_focus_note}"
        return _render(
            "stock_picker.md",
            today=self._today,
            shariah_universe_block=shariah_block or "(not available)",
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

    def writer_body(self, nb: NewsBriefing, report: TradingReport | None = None) -> str:
        ins = self._nccpl.get("insider", {})
        fipi = self._nccpl.get("fipi", {})
        return _render(
            "content_writer.md",
            today=self._today,
            free_wa_link=self.free_wa_link or "(no link configured)",
            paid_channel_link=self.paid_channel_link or "(no link configured)",
            trading_report_json=(json.dumps(report.model_dump(), ensure_ascii=False)
                                 if report is not None else "(not available)"),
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
        system = self.system_for("triage_scout", "stock_triage")
        bodies = [self.triage_body(b, news_ctx) for b in batches]

        async def _all():
            # return_exceptions: one failed batch must not discard the others.
            return await asyncio.gather(*[
                claude_client.structured_async("triage", system, body, TriageBatch, max_tokens=8000)
                for body in bodies
            ], return_exceptions=True)

        verdicts: dict[str, Any] = {}
        try:
            for out in asyncio.run(_all()):
                if isinstance(out, Exception):
                    logger.warning("Triage batch failed (%s); its names keep their pre-filter score", out)
                    continue
                self._triage_tokens += _tokens(out)
                _add_usage(self._usage, "triage", out)
                for v in out.parsed.verdicts:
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
        return {"bullish": self.prefetch_insider_detail(survivors_bull),
                "bearish": self.prefetch_insider_detail(survivors_bear)}


def _enforce_shariah_universe(report: TradingReport, allowed: set[str]) -> list[str]:
    """Drop Shariah-portfolio picks that are not in the finalized Shariah
    KSE-100 universe (when one exists). Returns the rejected symbols."""
    if not allowed:
        return []
    port = report.shariah_portfolio
    rejected = [p.symbol for p in port.buy_picks + port.avoid_picks if p.symbol.upper() not in allowed]
    if rejected:
        port.buy_picks = [p for p in port.buy_picks if p.symbol.upper() in allowed]
        port.avoid_picks = [p for p in port.avoid_picks if p.symbol.upper() in allowed]
        for i, p in enumerate(port.buy_picks, 1):
            p.rank = i
        for i, p in enumerate(port.avoid_picks, 1):
            p.rank = i
        note = f"Removed {len(rejected)} pick(s) outside the finalized Shariah KSE-100 universe: {', '.join(rejected)}."
        port.note = f"{port.note} {note}".strip()
        logger.warning(note)
    return rejected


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
        res = claude_client.structured(
            "news_analyst", self.crew.system_for("news_analyst", "news_analysis"),
            self.crew.news_body(), NewsBriefing, max_tokens=16000)
        self._intel_tokens = _tokens(res)
        _add_usage(self.crew._usage, "news_analyst", res)
        self.news_briefing = res.parsed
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
        shariah_syms, shariah_block = _shariah_universe()

        # Tier 2 — Opus, streamed (40 picks with reasoning chains is a large output).
        pick = claude_client.structured_stream(
            "stock_picker", psx.system_for("stock_picker", "stock_picking"),
            psx.picker_body(self.news_briefing, self.survivors, shariah_block),
            TradingReport, max_tokens=64000)
        trading_report: TradingReport = pick.parsed
        dropped = _enforce_shariah_universe(trading_report, shariah_syms)

        write = claude_client.structured_stream(
            "content_writer", psx.system_for("content_writer", "content_writing"),
            psx.writer_body(self.news_briefing, trading_report), ContentBundle, max_tokens=32000)
        content_bundle: ContentBundle = write.parsed

        _add_usage(psx._usage, "stock_picker", pick)
        _add_usage(psx._usage, "content_writer", write)
        total_tokens = self._intel_tokens + psx._triage_tokens + _tokens(pick) + _tokens(write)
        usage = {"stages": psx._usage, "totals": usage_totals(psx._usage)}

        news_dict   = self.news_briefing.model_dump()
        report_dict = trading_report.model_dump()
        report_dict["report_date"]    = psx._today
        report_dict["generated_at"]   = datetime.now().isoformat()
        report_dict["tokens_used"]    = total_tokens
        report_dict["agent_pipeline"] = "claude"
        report_dict["models"] = {s: claude_client.stage_config(s)["model"]
                                 for s in ("news_analyst", "triage", "stock_picker", "content_writer")}
        report_dict["usage"] = usage
        if dropped:
            report_dict["shariah_universe_rejections"] = dropped
        bundle_dict = content_bundle.model_dump()

        if self.save_history:
            learning.save_to_history(report_dict)  # best-effort file mirror

        # Postgres dual-write: run -> briefing -> report+picks -> posts.
        db_meta = {}
        if _DB_ENABLED:
            safe(update_pick_outcomes, psx._psx_data)
            run_id = safe(save_pipeline_run, "claude", total_tokens, "ok", None, usage)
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
            "_usage":         usage,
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
    """Run the 3-tier Claude pipeline and return the legacy report shape.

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
