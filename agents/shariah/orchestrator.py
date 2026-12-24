"""
Durable, resumable orchestration of a Shariah KSE-100 analysis run.

State lives in Postgres (analysis_runs / analysis_tasks), never only in memory,
so a crash or restart loses nothing:

    pending -> data_ready -> features_ready -> evidence_ready -> llm_done -> validated
                                                                  (or failed)
Resume semantics:
  * Deterministic stages (data, features, evidence) are cheap and simply
    recomputed for any task that has not reached `llm_done`.
  * A completed LLM call is never repeated: tasks at `llm_done` are validated
    from the stored response; tasks at `validated` are left alone.
  * Before calling the model, a prior validated verdict with the same
    input_hash is reused (copied, `reused_from` set) unless force_fresh.

Concurrency: one active run per universe version (Postgres advisory lock),
independent of the main pipeline lock. LLM calls run with a semaphore.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import text

from agents import claude_client
from agents.shariah import FEATURE_VERSION, MAX_SESSIONS, NEWS_LOOKBACK_DAYS
from agents.shariah import analyst, evidence, features as feat, news_weighting as nw, probability, ranker, validator

logger = logging.getLogger(__name__)

CONCURRENCY = 6
STAGES = ["pending", "data_ready", "features_ready", "evidence_ready", "llm_done", "validated", "failed", "skipped"]
_LLM_DONE_OR_LATER = {"llm_done", "validated"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update((p or "").encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


# ─── run creation ────────────────────────────────────────────────

def create_run(*, universe_version_id: Optional[str] = None, symbols: Optional[list[str]] = None,
               triggered_by: str = "", mode: str = "batch", force_fresh: bool = False,
               model: Optional[str] = None, effort: Optional[str] = None,
               parent_run_id: Optional[str] = None) -> str:
    from db.session import SessionLocal
    from db.models import AnalysisRun, AnalysisTask, ShariahUniverseVersion
    from agents.shariah.universe import version_payload

    payload = version_payload(universe_version_id)
    if not payload:
        raise LookupError("No finalized Shariah universe — propose and finalize one first.")
    ver = payload["version"]
    if ver["status"] == "draft":
        raise PermissionError("Runs must use a finalized universe version, not a draft.")
    members = payload["members"]
    if symbols:
        want = {s.upper().strip() for s in symbols}
        members = [m for m in members if m["symbol"] in want]
        if not members:
            raise ValueError("None of the requested symbols are in this universe version.")

    cfg = claude_client.stage_config(analyst.STAGE)
    model = model or cfg["model"]
    effort = effort or cfg["effort"]
    _, pver, psha = analyst.load_prompt()

    with SessionLocal() as s:
        busy = s.execute(text(
            "SELECT id FROM analysis_runs WHERE universe_version_id = :v AND status = 'running' "
            "AND started_at > now() - interval '3 hours' LIMIT 1"), {"v": ver["id"]}).scalar()
        if busy:
            raise RuntimeError(f"Run {busy} is already in progress for this universe version.")
        run = AnalysisRun(
            universe_version_id=uuid.UUID(ver["id"]), triggered_by=triggered_by, mode=mode,
            provider="anthropic", model=model, effort=effort, prompt_version=pver, prompt_sha=psha,
            feature_version=FEATURE_VERSION, status="pending",
            parent_run_id=uuid.UUID(parent_run_id) if parent_run_id else None,
            config={"force_fresh": force_fresh, "symbols": [m["symbol"] for m in members],
                    "concurrency": CONCURRENCY, "max_sessions": MAX_SESSIONS,
                    "news_lookback_days": NEWS_LOOKBACK_DAYS,
                    "universe_version_no": ver["version_no"]},
            counts={"total": len(members)},
        )
        s.add(run)
        s.flush()
        for m in members:
            s.add(AnalysisTask(run_id=run.id, symbol=m["symbol"], sector=m.get("sector"),
                               stage="pending", stage_ts={"pending": _now()}))
        s.commit()
        return str(run.id)


def start_in_background(run_id: str) -> threading.Thread:
    """Fire-and-forget execution for the API (progress is read from the DB).
    Batch runs keep polling in this thread until results are collected."""
    t = threading.Thread(target=run_to_completion, args=(run_id,), name=f"shariah-run-{run_id[:8]}", daemon=True)
    t.start()
    return t


# ─── task state helpers ──────────────────────────────────────────

def _set_stage(task_id, stage: str, **fields) -> None:
    from db.session import SessionLocal
    from db.models import AnalysisTask
    with SessionLocal() as s:
        t = s.get(AnalysisTask, task_id)
        if not t:
            return
        ts = dict(t.stage_ts or {})
        ts[stage] = _now()
        t.stage, t.stage_ts = stage, ts
        for k, v in fields.items():
            setattr(t, k, v)
        s.commit()



def _set_stages(task_id, stages: list[str], **fields) -> None:
    """Advance through several stages in one write (timestamps for each)."""
    from db.session import SessionLocal
    from db.models import AnalysisTask
    with SessionLocal() as s_:
        t = s_.get(AnalysisTask, task_id)
        if not t:
            return
        ts, now = dict(t.stage_ts or {}), _now()
        for st in stages:
            ts[st] = now
        t.stage, t.stage_ts = stages[-1], ts
        for k, v in fields.items():
            setattr(t, k, v)
        s_.commit()


def _nccpl_many(symbols: list[str]) -> dict[str, list[str]]:
    """NCCPL insider/FIPI lines for all symbols in ONE query (same text as
    db.reads.nccpl_lines_for_symbol)."""
    from db.session import SessionLocal
    out: dict[str, list[str]] = {s_: [] for s_ in symbols}
    try:
        with SessionLocal() as s_:
            rows = s_.execute(text(
                "SELECT symbol, source, direction, strength, summary FROM nccpl_signals "
                "WHERE symbol = ANY(:syms) ORDER BY symbol, filed_at DESC"), {"syms": symbols}).mappings().all()
    except Exception:
        return out
    for r in rows:
        if r["source"] == "insider":
            label = {"BUY": "INSIDER BUY", "SELL": "INSIDER SELL"}.get(r["direction"], "INSIDER ACTIVITY")
        else:
            label = "FOREIGN NET BUY" if r["direction"] == "BUY" else "FOREIGN NET SELL"
        out[r["symbol"]].append(f"{label} [{r['strength']}]: {r['summary']}")
    return out


def _history_many(symbols: list[str], as_of: Optional[str]) -> dict[str, list[str]]:
    """Past calls for all symbols in two queries: main-pipeline picks (last 10
    each) + earlier Shariah verdicts (last 6 each, data date before as_of)."""
    from db.session import SessionLocal
    out: dict[str, list[str]] = {s_: [] for s_ in symbols}
    with SessionLocal() as s_:
        try:
            picks = s_.execute(text(
                "SELECT symbol, d, call_type, confidence, actual, result FROM ("
                "  SELECT p.symbol, tr.report_date AS d, p.call_type, p.confidence,"
                "         o.actual_change_pct AS actual, o.result,"
                "         row_number() OVER (PARTITION BY p.symbol ORDER BY tr.report_date DESC) rn"
                "  FROM picks p JOIN trading_reports tr ON tr.id = p.report_id"
                "  LEFT JOIN pick_outcomes o ON o.pick_id = p.id WHERE p.symbol = ANY(:syms)"
                ") x WHERE rn <= 10 ORDER BY symbol, d DESC"), {"syms": symbols}).mappings().all()
        except Exception:
            picks = []
        for r in picks:
            d = r["d"].isoformat() if r["d"] else "?"
            actual = f"{r['actual']}%" if r["actual"] is not None else "?"
            out[r["symbol"]].append(f"{d} | {r['call_type']:5s} | conf:{(r['confidence'] or '?'):6s} | "
                                    f"actual:{actual:>8s} | {r['result'] or 'PENDING'}")
        rows = s_.execute(text(
            "SELECT symbol, d, signal, confidence, horizon, return_pct, result FROM ("
            "  SELECT v.symbol, r.data_as_of AS d, v.signal, v.confidence, o.horizon, o.return_pct, o.result,"
            "         row_number() OVER (PARTITION BY v.symbol ORDER BY r.data_as_of DESC, v.created_at DESC) rn"
            "  FROM stock_verdicts v JOIN analysis_runs r ON r.id = v.run_id"
            "  LEFT JOIN verdict_outcomes o ON o.verdict_id = v.id"
            "  WHERE v.symbol = ANY(:syms) AND (v.validation->>'status') <> 'failed'"
            "    AND r.data_as_of < CAST(:asof AS date)"
            ") x WHERE rn <= 6 ORDER BY symbol, d DESC"),
            {"syms": symbols, "asof": as_of or "9999-12-31"}).mappings().all()
    for r in rows:
        o = f"{r['horizon']}-session {r['result']} ({r['return_pct']}%)" if r["result"] else "outcome pending"
        out[r["symbol"]].append(f"{r['d']} | Shariah {r['signal']} | conf:{r['confidence']} | {o}")
    return out

def _fail(task_id, error: str) -> None:
    _set_stage(task_id, "failed", error=error[:2000])


def _set_run(run_id, **fields) -> None:
    from db.session import SessionLocal
    from db.models import AnalysisRun
    with SessionLocal() as s:
        r = s.get(AnalysisRun, uuid.UUID(str(run_id)))
        for k, v in fields.items():
            setattr(r, k, v)
        s.commit()


# ─── data loading (DB reads, batched) ────────────────────────────

def _load_candles_many(symbols: list[str], n: int = MAX_SESSIONS) -> dict[str, list[dict]]:
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT symbol, ts, open, high, low, close, volume, ldcp, source FROM ("
            "  SELECT *, row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) rn FROM stock_prices"
            "  WHERE symbol = ANY(:syms) AND close IS NOT NULL) t WHERE rn <= :n ORDER BY symbol, ts"),
            {"syms": symbols, "n": n}).mappings().all()
    out: dict[str, list[dict]] = {s: [] for s in symbols}
    for r in rows:
        c = float(r["close"])
        out[r["symbol"]].append({"date": r["ts"].isoformat(), "open": float(r["open"] or c),
                                 "high": float(r["high"] or c), "low": float(r["low"] or c),
                                 "close": c, "volume": int(r["volume"] or 0),
                                 "ldcp": float(r["ldcp"]) if r["ldcp"] is not None and r["source"] == "psx" else None})
    return out


def _load_news(days: int = NEWS_LOOKBACK_DAYS) -> list[dict]:
    from db.session import SessionLocal
    from db.models import NewsArticle
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with SessionLocal() as s:
        rows = (s.query(NewsArticle).filter(NewsArticle.published_at >= cutoff)
                .order_by(NewsArticle.published_at.desc()).limit(3000).all())
    seen, out = set(), []
    for a in rows:
        key = nw.norm_title(a.title)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append({"id": a.id, "title": a.title, "summary": (a.summary or "")[:400], "source": a.source,
                    "url": a.url, "published_at": a.published_at.isoformat() if a.published_at else None,
                    "sectors": a.sectors or [], "companies": a.companies or []})
    return out


def _load_story_impacts(days: int = NEWS_LOOKBACK_DAYS) -> dict:
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT st.headline, st.impact, st.impact_score FROM news_stories st "
            "JOIN news_briefings b ON b.id = st.briefing_id WHERE b.briefing_date >= :d"),
            {"d": date.today() - timedelta(days=days)}).mappings().all()
    return {nw.norm_title(r["headline"]): {"impact": r["impact"], "impact_score": r["impact_score"]} for r in rows}


def _index_snapshot() -> dict:
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT DISTINCT ON (index_name) index_name, ts, level, change_pct FROM index_snapshots "
            "WHERE index_name IN ('KSE100','KMI30','KMIALLSHR') ORDER BY index_name, ts DESC")).mappings().all()
    return {r["index_name"]: {"level": float(r["level"]) if r["level"] is not None else None,
                              "change_pct": float(r["change_pct"]) if r["change_pct"] is not None else None,
                              "date": r["ts"].isoformat()} for r in rows}


def _history_lines(symbol: str, as_of: Optional[str] = None) -> list[str]:
    """Past calls on the symbol. Only verdicts made on EARLIER data count as
    history — otherwise a run's own (or a same-day) verdict would change the
    evidence pack and identical inputs could never be reused."""
    from db import reads
    from db.session import SessionLocal
    lines = []
    try:
        txt = reads.stock_call_history_text(symbol)
        if not txt.startswith("No past calls"):
            lines += [ln.strip() for ln in txt.splitlines()[1:]]
    except Exception:
        pass
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT r.data_as_of AS d, v.signal, v.confidence, o.horizon, o.return_pct, o.result "
            "FROM stock_verdicts v JOIN analysis_runs r ON r.id = v.run_id "
            "LEFT JOIN verdict_outcomes o ON o.verdict_id = v.id "
            "WHERE v.symbol = :s AND (v.validation->>'status') <> 'failed' "
            "AND r.data_as_of < CAST(:asof AS date) "
            "ORDER BY r.data_as_of DESC, v.created_at DESC LIMIT 6"),
            {"s": symbol, "asof": as_of or "9999-12-31"}).mappings().all()
    for r in rows:
        out = f"{r['horizon']}-session {r['result']} ({r['return_pct']}%)" if r["result"] else "outcome pending"
        lines.append(f"{r['d']} | Shariah {r['signal']} | conf:{r['confidence']} | {out}")
    return lines


def _nccpl(symbol: str) -> list[str]:
    from db import reads
    try:
        return reads.nccpl_lines_for_symbol(symbol)
    except Exception:
        return []


# ─── context builders (pure over computed features) ──────────────

def _sector_ctx(symbol: str, sector: str, feats: dict[str, dict], sectors: dict[str, str]) -> dict:
    peers = [s for s, sec in sectors.items() if sec == sector and feats.get(s, {}).get("n_candles")]
    rows = sorted(({"symbol": p, "ret_20d": feats[p].get("ret_20d"), "ret_60d": feats[p].get("ret_60d"),
                    "trend": feats[p].get("trend")} for p in peers),
                  key=lambda r: (r["ret_20d"] is None, -(r["ret_20d"] or 0)))
    med = feat.median_returns(feats[p] for p in peers)
    rank = next((i for i, r in enumerate(rows, 1) if r["symbol"] == symbol), None)
    return {"sector": sector, "peers_in_universe": len(rows), "median_ret_20d": med.get("ret_20d"),
            "median_ret_60d": med.get("ret_60d"), "this_stock_rank_by_ret_20d": rank, "peers": rows[:10]}


def _market_ctx(feats: dict[str, dict], index_snap: dict) -> dict:
    vals = [f for f in feats.values() if f.get("n_candles")]
    med = feat.median_returns(vals)

    def breadth(key):
        ok = [f for f in vals if f.get(key) and f.get("last_close")]
        return round(sum(1 for f in ok if f["last_close"] > f[key]) / len(ok) * 100, 1) if ok else None
    return {"universe_stocks": len(vals), "universe_median_ret_20d": med.get("ret_20d"),
            "universe_median_ret_60d": med.get("ret_60d"),
            "pct_above_sma50": breadth("sma50"), "pct_above_sma200": breadth("sma200"),
            "indices": index_snap}


# ─── persistence of stage outputs ────────────────────────────────

def _save_features(symbol: str, f: dict, q: dict, chash: str) -> None:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from db.session import SessionLocal
    from db.models import FeatureSnapshot
    row = {"symbol": symbol, "as_of": f["last_date"], "feature_version": FEATURE_VERSION,
           "candles_hash": chash, "n_candles": f["n_candles"], "first_ts": f.get("first_date"),
           "features": f, "quality": q}
    with SessionLocal() as s:
        stmt = pg_insert(FeatureSnapshot).values(row)
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "as_of", "feature_version"],
                                          set_={k: getattr(stmt.excluded, k) for k in ("candles_hash", "n_candles", "first_ts", "features", "quality")})
        s.execute(stmt)
        s.commit()


def _save_evidence(task_id, pack: dict) -> None:
    from db.session import SessionLocal
    from db.models import EvidenceItem
    with SessionLocal() as s:
        s.query(EvidenceItem).filter(EvidenceItem.task_id == task_id).delete()
        for it in pack["items"]:
            s.add(EvidenceItem(task_id=task_id, ev_key=it["ev_key"], kind=it["kind"], label=it["label"],
                               payload=it["payload"], source_ref=it.get("source_ref"),
                               weight=it.get("weight"), age_days=it.get("age_days"), priced_in=it.get("priced_in")))
        s.commit()


def _log_call(task_id, stage: str, attempt: int, *, model: str, effort: str, prompt_version: str,
              request_text: str, result=None, error: Optional[str] = None) -> None:
    from db.session import SessionLocal
    from db.models import LlmCall
    with SessionLocal() as s:
        s.add(LlmCall(
            task_id=task_id, stage=stage, attempt=attempt, model=model, effort=effort,
            prompt_version=prompt_version, request_text=request_text,
            request_id=getattr(result, "request_id", None),
            response_json=getattr(result, "raw_json", None),
            stop_reason=getattr(result, "stop_reason", None),
            served_model=getattr(result, "served_model", None),
            tokens_in=getattr(result, "tokens_in", 0) or 0,
            tokens_out=getattr(result, "tokens_out", 0) or 0,
            tokens_cached=getattr(result, "tokens_cached", 0) or 0,
            tokens_cache_write=getattr(result, "tokens_cache_write", 0) or 0,
            billing=getattr(result, "billing", "live") if result is not None else "live",
            cost_usd=result.cost_usd if result is not None else 0,
            cost_breakdown=result.cost if result is not None else {},
            latency_ms=getattr(result, "latency_ms", None), error=error))
        s.commit()


def _save_verdict(task_id, run_id, symbol: str, sector: str, v: dict, val: dict, input_hash: str,
                  reused_from=None) -> None:
    from db.session import SessionLocal
    from db.models import StockVerdict
    with SessionLocal() as s:
        s.query(StockVerdict).filter(StockVerdict.task_id == task_id).delete()
        s.add(StockVerdict(
            task_id=task_id, run_id=uuid.UUID(str(run_id)), symbol=symbol, sector=sector,
            signal=v["signal"], confidence=int(val.get("confidence_final", v.get("confidence") or 0)),
            entry_low=v.get("entry_low"), entry_high=v.get("entry_high"), target1=v.get("target1"),
            target2=v.get("target2"), stop_loss=v.get("stop_loss"), horizon=v.get("horizon"),
            thesis=v.get("thesis"), reasoning=v.get("reasoning") or [], key_risks=v.get("key_risks") or [],
            data_gaps=v.get("data_gaps") or [],
            validation={**val, "model_confidence": v.get("confidence")},
            input_hash=input_hash, reused_from=reused_from))
        s.commit()


def _find_reusable(input_hash: str, run_id) -> Optional[dict]:
    from db.session import SessionLocal
    from db.models import StockVerdict
    with SessionLocal() as s:
        v = (s.query(StockVerdict)
             .filter(StockVerdict.input_hash == input_hash, StockVerdict.run_id != uuid.UUID(str(run_id)))
             .order_by(StockVerdict.created_at.desc()).first())
        if not v or (v.validation or {}).get("status") == "failed":
            return None
        return {"id": v.id, "verdict": {
            "symbol": v.symbol, "signal": v.signal, "confidence": (v.validation or {}).get("model_confidence", v.confidence),
            "entry_low": _f(v.entry_low), "entry_high": _f(v.entry_high), "target1": _f(v.target1),
            "target2": _f(v.target2), "stop_loss": _f(v.stop_loss), "horizon": v.horizon,
            "reasoning": v.reasoning, "key_risks": v.key_risks, "data_gaps": v.data_gaps, "thesis": v.thesis}}


def _f(x):
    return float(x) if x is not None else None


# ─── the run ─────────────────────────────────────────────────────

class _RunCtx:
    def __init__(self):
        self.tokens_in = self.tokens_out = self.tokens_cached = 0
        self.cost = 0.0
        self.lock = threading.Lock()

    def add(self, res) -> None:
        with self.lock:
            self.tokens_in += res.tokens_in
            self.tokens_out += res.tokens_out
            self.tokens_cached += res.tokens_cached
            self.cost += res.cost_usd


_ACTIVE: set = set()
_ACTIVE_LOCK = threading.Lock()


async def execute_run(run_id: str) -> dict:
    from db.session import SessionLocal
    from db.models import AnalysisRun, AnalysisTask

    with SessionLocal() as s:
        run = s.get(AnalysisRun, uuid.UUID(str(run_id)))
        if not run:
            raise LookupError(f"run {run_id} not found")
        uv_id, model, effort = str(run.universe_version_id), run.model, run.effort
        prompt_version, prompt_sha, mode = run.prompt_version, run.prompt_sha, run.mode
        force_fresh = bool((run.config or {}).get("force_fresh"))
        batch_id = (run.config or {}).get("batch_id")
        batch_collected = bool((run.config or {}).get("batch_collected"))
        tasks = [{"id": t.id, "symbol": t.symbol, "sector": t.sector or "UNKNOWN", "stage": t.stage}
                 for t in s.query(AnalysisTask).filter(AnalysisTask.run_id == run.id).all()]

    # In-process guard (the app is single-instance by design). A Postgres
    # advisory lock is NOT used: through Neon's PgBouncer pooler a session lock
    # can outlive a crashed process and block every later resume.
    with _ACTIVE_LOCK:
        if run_id in _ACTIVE:
            raise RuntimeError("This run is already executing.")
        _ACTIVE.add(run_id)
    ctx = _RunCtx()
    try:
        _set_run(run_id, status="running", error=None)
        from agents.shariah.universe import version_payload
        members = {m["symbol"]: m for m in (version_payload(uv_id) or {}).get("members", [])}
        sectors = {t["symbol"]: t["sector"] for t in tasks}
        syms = [t["symbol"] for t in tasks]

        # ── Phase A: data + features (deterministic; recomputed unless LLM done)
        raw = _load_candles_many(syms)
        candles, quality = {}, {}
        for s_, c_ in raw.items():
            adj, events = feat.adjust_corporate_actions(c_)   # bonus/rights/split back-adjustment
            candles[s_] = adj
            quality[s_] = feat.quality_report(adj, adjustments=events)
        base = {s: feat.compute_features(c) for s, c in candles.items() if c}
        uni_ref = feat.median_returns(base.values())
        sec_ref = {sec: feat.median_returns(base[s] for s in syms if sectors[s] == sec and s in base)
                   for sec in set(sectors.values())}
        feats = {s: feat.compute_features(candles[s], ref_returns={"universe": uni_ref, "sector": sec_ref[sectors[s]]})
                 for s in base}
        data_as_of = max((f["last_date"] for f in feats.values()), default=None)
        _set_run(run_id, data_as_of=data_as_of)

        # ── Phase B inputs loaded once
        news = _load_news()
        impacts = _load_story_impacts()
        idx_snap = _index_snapshot()
        market = _market_ctx(feats, idx_snap)

        prepared: dict = {}
        # Batch runs must prepare every stock before submitting; live runs (and
        # collected batches) stream: each stock goes to Claude as soon as its
        # evidence is ready, so the first model call starts within seconds.
        calls_now = not (mode == "batch" and (not batch_id or not batch_collected))
        nccpl_all = _nccpl_many(syms)
        history_all = _history_many(syms, data_as_of)
        sem = asyncio.Semaphore(CONCURRENCY)

        async def one(p):
            async with sem:
                await _analyze_task(run_id, p, model, effort, prompt_version, force_fresh, ctx,
                                    preset_result=_PRESETS.get(str(p["task"]["id"])))

        def prep_one(t):
            sym = t["symbol"]
            if not candles.get(sym):
                _fail(t["id"], "No price history — run the 200-session backfill (Data readiness tab).")
                return None
            f, q = feats[sym], quality[sym]
            chash = feat.candles_hash(candles[sym][-MAX_SESSIONS:])
            _save_features(sym, f, q, chash)
            m = members.get(sym, {})
            weighted = nw.weigh_articles(news, symbol=sym, company=m.get("company") or "", sector=t["sector"],
                                         as_of=feat.parse_date(f["last_date"]) or date.today(),
                                         candles=candles[sym], story_impacts=impacts)
            pack = evidence.build_pack(
                symbol=sym, company=m.get("company") or "", sector=t["sector"], in_kmi30=bool(m.get("in_kmi30")),
                features=f, quality=q, candles=candles[sym], news=nw.select_top(weighted),
                nccpl_lines=nccpl_all.get(sym) or [], sector_ctx=_sector_ctx(sym, t["sector"], feats, sectors),
                history_lines=history_all.get(sym) or [], market_ctx=market)
            pack_text = evidence.render_pack(pack)
            input_hash = _sha(chash, FEATURE_VERSION, pack_text, prompt_sha, model, effort or "")
            if t["stage"] not in _LLM_DONE_OR_LATER:
                _save_evidence(t["id"], pack)
                # One write for the three deterministic stages (fewer round trips).
                _set_stages(t["id"], ["data_ready", "features_ready", "evidence_ready"], input_hash=input_hash)
            return {"task": t, "pack": pack, "pack_text": pack_text, "features": f,
                    "quality": q, "input_hash": input_hash}

        jobs = []
        for t in tasks:
            if t["stage"] in ("validated", "skipped"):
                continue
            p = await asyncio.to_thread(prep_one, t)
            if p is None:
                continue
            prepared[t["symbol"]] = p
            if calls_now:
                jobs.append(asyncio.create_task(one(p)))

        # ── Phase C: LLM + validation
        if mode == "batch" and not batch_id:
            todo = [p for p in prepared.values() if p["task"]["stage"] not in _LLM_DONE_OR_LATER]
            if todo:
                new_id = _submit_batch(run_id, todo, model, effort, force_fresh)
                if new_id:
                    _refresh_counts(run_id, ctx, status="running")
                    return {"run_id": run_id, "status": "batch_submitted", "batch_id": new_id}
        elif mode == "batch" and not batch_collected:
            # Submitted but not yet collected: never fall through to paid live calls.
            _refresh_counts(run_id, ctx, status="running")
            return {"run_id": run_id, "status": "batch_waiting", "batch_id": batch_id}
        if not calls_now:   # batch had nothing to submit (all reused) → nothing queued yet
            jobs = [asyncio.create_task(one(p)) for p in prepared.values()]
        await asyncio.gather(*jobs)

        # ── Phase D: rank
        return _finish_run(run_id, ctx)
    except Exception as e:
        logger.exception("run %s crashed", run_id)
        _refresh_counts(run_id, ctx, status="error", error=f"{type(e).__name__}: {e}"[:2000], finished=True)
        raise
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE.discard(run_id)


async def _analyze_task(run_id, p: dict, model: str, effort: str, prompt_version: str,
                        force_fresh: bool, ctx: _RunCtx, preset_result=None) -> None:
    t, sym = p["task"], p["task"]["symbol"]
    keys = evidence.ev_keys(p["pack"])
    nums = evidence.pack_numbers(p["pack"])

    def check(v: dict) -> dict:
        return validator.validate(v, pack_keys=keys, pack_nums=nums, features=p["features"],
                                  quality=p["quality"], symbol=sym)

    # Already answered by the model before a crash → validate the stored answer.
    if t["stage"] == "llm_done":
        stored = _last_response(t["id"])
        if stored:
            val = check(stored)
            _save_verdict(t["id"], run_id, sym, t["sector"], stored, val, p["input_hash"])
            _set_stage(t["id"], "validated")
            return

    if not force_fresh and preset_result is None:
        reuse = _find_reusable(p["input_hash"], run_id)
        if reuse:
            val = check(reuse["verdict"])
            _save_verdict(t["id"], run_id, sym, t["sector"], reuse["verdict"], val, p["input_hash"], reused_from=reuse["id"])
            _set_stage(t["id"], "validated", attempts=0)
            return

    user_text = analyst.user_message(p["pack_text"], sym)
    attempt = 0
    try:
        if preset_result is not None:
            res, attempt = preset_result, 1
        else:
            attempt = 1
            res = await analyst.analyze(user_text, model=model, effort=effort)
            ctx.add(res)
        _log_call(t["id"], analyst.STAGE, attempt, model=model, effort=effort,
                  prompt_version=prompt_version, request_text=user_text, result=res)
        _set_stage(t["id"], "llm_done", attempts=attempt)
        verdict = res.raw_json
        val = check(verdict)
        if val["status"] == "failed":
            attempt += 1
            fix_text = analyst.repair_message(p["pack_text"], sym, verdict, validator.repair_message(val))
            res2 = await analyst.analyze(fix_text, model=model, effort=effort)
            ctx.add(res2)
            _log_call(t["id"], "shariah_repair", attempt, model=model, effort=effort,
                      prompt_version=prompt_version, request_text=fix_text, result=res2)
            verdict, val = res2.raw_json, check(res2.raw_json)
            val["repaired"] = True
        _save_verdict(t["id"], run_id, sym, t["sector"], verdict, val, p["input_hash"])
        _set_stage(t["id"], "validated", attempts=attempt)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        _log_call(t["id"], analyst.STAGE, max(attempt, 1), model=model, effort=effort,
                  prompt_version=prompt_version, request_text=user_text, error=msg[:2000])
        _fail(t["id"], msg)


def _last_response(task_id) -> Optional[dict]:
    from db.session import SessionLocal
    from db.models import LlmCall
    with SessionLocal() as s:
        c = (s.query(LlmCall).filter(LlmCall.task_id == task_id, LlmCall.response_json.isnot(None))
             .order_by(LlmCall.id.desc()).first())
        return dict(c.response_json) if c else None


def _refresh_counts(run_id, ctx: Optional[_RunCtx] = None, *, status: Optional[str] = None,
                    error: Optional[str] = None, finished: bool = False) -> dict:
    from db.session import SessionLocal
    from db.models import AnalysisRun
    with SessionLocal() as s:
        stages = dict(s.execute(text(
            "SELECT stage, count(*) FROM analysis_tasks WHERE run_id = :r GROUP BY stage"), {"r": str(run_id)}).all())
        vstat = dict(s.execute(text(
            "SELECT validation->>'status', count(*) FROM stock_verdicts WHERE run_id = :r GROUP BY 1"),
            {"r": str(run_id)}).all())
        reused = s.execute(text("SELECT count(*) FROM stock_verdicts WHERE run_id = :r AND reused_from IS NOT NULL"),
                           {"r": str(run_id)}).scalar()
        run = s.get(AnalysisRun, uuid.UUID(str(run_id)))
        counts = {"total": sum(stages.values()), "by_stage": stages, "verdicts": vstat, "reused": reused}
        run.counts = counts
        cb = cost_rollup(s, run_id)
        t = cb["totals"]
        run.tokens_in, run.tokens_out = t["uncached_in"], t["output"]
        run.tokens_cached, run.tokens_cache_write = t["cache_read"], t["cache_write"]
        run.est_cost_usd = round(t["cost_usd"], 4)
        run.cost_breakdown = cb
        if status:
            run.status = status
        if error is not None:
            run.error = error
        if finished:
            run.finished_at = datetime.now(timezone.utc)
        s.commit()
        return counts


_METERS = ("uncached_in", "cache_write", "cache_read", "output")


def _meter_sql(prefix: str = "c.") -> str:
    return (f"count(*) AS calls, coalesce(sum({prefix}tokens_in),0) AS uncached_in, "
            f"coalesce(sum({prefix}tokens_cache_write),0) AS cache_write, "
            f"coalesce(sum({prefix}tokens_cached),0) AS cache_read, coalesce(sum({prefix}tokens_out),0) AS output, "
            f"coalesce(sum({prefix}cost_usd),0) AS cost_usd, coalesce(sum({prefix}latency_ms),0) AS latency_ms")


def _row(r) -> dict:
    d = {k: int(r[k]) for k in ("calls", *_METERS, "latency_ms")}
    d["cost_usd"] = round(float(r["cost_usd"]), 6)
    return d


def cost_rollup(s, run_id) -> dict:
    """Run-level token + USD breakdown from the per-call log: per meter, per
    stage (analyst/repair), per billing mode, plus batch savings, cache hit
    ratio, averages per stock, waste on failed tasks and money saved by reuse."""
    rid = str(run_id)
    base = "FROM llm_calls c JOIN analysis_tasks t ON t.id = c.task_id WHERE t.run_id = :r"
    tot = _row(s.execute(text(f"SELECT {_meter_sql()} {base}"), {"r": rid}).mappings().one())
    by_stage = {r["stage"]: _row(r) for r in s.execute(
        text(f"SELECT c.stage, {_meter_sql()} {base} GROUP BY c.stage"), {"r": rid}).mappings().all()}
    by_billing = {r["billing"]: _row(r) for r in s.execute(
        text(f"SELECT c.billing, {_meter_sql()} {base} GROUP BY c.billing"), {"r": rid}).mappings().all()}
    by_model = {r["m"]: _row(r) for r in s.execute(
        text(f"SELECT coalesce(c.served_model, c.model) AS m, {_meter_sql()} {base} GROUP BY 1"), {"r": rid}).mappings().all()}
    meter_cost = {k: 0.0 for k in ("input", "cache_write", "cache_read", "output")}
    live_equiv = 0.0
    for r in s.execute(text(f"SELECT c.cost_breakdown, c.billing, coalesce(c.served_model, c.model) AS m, "
                            f"c.tokens_in, c.tokens_cache_write, c.tokens_cached, c.tokens_out {base}"),
                       {"r": rid}).mappings().all():
        for k in meter_cost:
            meter_cost[k] += float((r["cost_breakdown"] or {}).get(k) or 0)
        live_equiv += claude_client.estimate_cost(r["m"], r["tokens_in"] or 0, r["tokens_out"] or 0,
                                                  r["tokens_cached"] or 0, r["tokens_cache_write"] or 0)
    failed = _row(s.execute(text(f"SELECT {_meter_sql()} {base} AND t.stage = 'failed'"), {"r": rid}).mappings().one())
    saved = s.execute(text(
        "SELECT coalesce(sum(c.cost_usd),0) FROM stock_verdicts v JOIN stock_verdicts src ON src.id = v.reused_from "
        "JOIN llm_calls c ON c.task_id = src.task_id WHERE v.run_id = :r"), {"r": rid}).scalar() or 0
    n_tasks = s.execute(text("SELECT count(*) FROM analysis_tasks WHERE run_id = :r"), {"r": rid}).scalar() or 0
    n_valid = s.execute(text("SELECT count(*) FROM stock_verdicts WHERE run_id = :r AND validation->>'status' <> 'failed'"),
                        {"r": rid}).scalar() or 0
    prompt_in = tot["uncached_in"] + tot["cache_write"] + tot["cache_read"]
    return {
        "totals": tot,
        "cost_by_meter": {k: round(v, 6) for k, v in meter_cost.items()},
        "by_stage": by_stage, "by_billing": by_billing, "by_model": by_model,
        "live_equivalent_usd": round(live_equiv, 6),
        "batch_savings_usd": round(live_equiv - tot["cost_usd"], 6),
        "cache_hit_ratio": round(tot["cache_read"] / prompt_in, 4) if prompt_in else 0.0,
        "avg_cost_per_stock": round(tot["cost_usd"] / n_tasks, 6) if n_tasks else 0.0,
        "avg_cost_per_valid_verdict": round(tot["cost_usd"] / n_valid, 6) if n_valid else 0.0,
        "wasted_on_failed_tasks": failed,
        "saved_by_reuse_usd": round(float(saved), 6),
        "rates_per_mtok": {m: {"input": p[0], "cache_write": round(p[0] * claude_client.CACHE_WRITE_MULT, 4),
                               "cache_read": p[2], "output": p[1]} for m, p in claude_client.PRICING.items()},
        "batch_discount": claude_client.BATCH_DISCOUNT,
        "note": "Output tokens include the model's thinking tokens (billed as output).",
    }


def stock_costs(run_id) -> list[dict]:
    """Per-stock token + USD breakdown for one run (every task, incl. reused and failed)."""
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text(f"""
            SELECT t.symbol, t.sector, t.stage, t.attempts, t.error,
                   v.signal, v.validation->>'status' AS vstatus, v.reused_from,
                   {_meter_sql('c.').replace('count(*)', 'count(c.id)')},
                   coalesce(sum(c.cost_usd) FILTER (WHERE c.stage = 'shariah_repair'), 0) AS repair_cost,
                   coalesce(sum(c.cost_usd) FILTER (WHERE c.billing = 'batch'), 0) AS batch_cost,
                   string_agg(DISTINCT c.billing, ',') AS billing,
                   string_agg(DISTINCT coalesce(c.served_model, c.model), ',') AS models
            FROM analysis_tasks t
            LEFT JOIN llm_calls c ON c.task_id = t.id
            LEFT JOIN stock_verdicts v ON v.task_id = t.id
            WHERE t.run_id = :r
            GROUP BY t.id, t.symbol, t.sector, t.stage, t.attempts, t.error, v.signal, v.validation, v.reused_from
            ORDER BY t.sector, t.symbol"""), {"r": str(run_id)}).mappings().all()
        saved = dict(s.execute(text(
            "SELECT v.symbol, coalesce(sum(c.cost_usd),0) FROM stock_verdicts v "
            "JOIN stock_verdicts src ON src.id = v.reused_from JOIN llm_calls c ON c.task_id = src.task_id "
            "WHERE v.run_id = :r GROUP BY v.symbol"), {"r": str(run_id)}).all())
    out = []
    for r in rows:
        d = _row(r)
        d.update(symbol=r["symbol"], sector=r["sector"], stage=r["stage"], attempts=r["attempts"],
                 error=r["error"], signal=r["signal"], validation=r["vstatus"],
                 reused=r["reused_from"] is not None, saved_by_reuse_usd=round(float(saved.get(r["symbol"], 0)), 6),
                 repair_cost_usd=round(float(r["repair_cost"]), 6), batch_cost_usd=round(float(r["batch_cost"]), 6),
                 billing=r["billing"] or "", models=r["models"] or "",
                 prompt_tokens=d["uncached_in"] + d["cache_write"] + d["cache_read"])
        out.append(d)
    return out


def compute_odds(run_id, force: bool = False) -> int:
    """Attach target-before-stop odds to every validated BUY/ACCUMULATE verdict
    of a run (from the stock's own adjusted ≤200 sessions). Idempotent."""
    from db.session import SessionLocal
    import json as _json
    with SessionLocal() as s_:
        rows = s_.execute(text(
            "SELECT id, symbol, entry_low, entry_high, target1, stop_loss, horizon FROM stock_verdicts "
            "WHERE run_id = :r AND signal IN ('BUY','ACCUMULATE') AND (validation->>'status') <> 'failed' "
            "AND entry_low IS NOT NULL AND target1 IS NOT NULL AND stop_loss IS NOT NULL"
            + ("" if force else " AND odds IS NULL")), {"r": str(run_id)}).mappings().all()
    if not rows:
        return 0
    raw = _load_candles_many([r["symbol"] for r in rows])
    n = 0
    with SessionLocal() as s_:
        for r in rows:
            candles, _ = feat.adjust_corporate_actions(raw.get(r["symbol"]) or [])
            entry = (float(r["entry_low"]) + float(r["entry_high"] or r["entry_low"])) / 2
            odds = probability.target_odds(r["symbol"], candles, entry=entry, target=float(r["target1"]),
                                           stop=float(r["stop_loss"]), horizon_label=r["horizon"])
            if odds:
                odds["entry_used"] = round(entry, 2)
                s_.execute(text("UPDATE stock_verdicts SET odds = CAST(:o AS jsonb) WHERE id = :i"),
                           {"o": _json.dumps(odds), "i": str(r["id"])})
                n += 1
        s_.commit()
    return n


def top_picks(run_id, n: int = 10) -> dict:
    """The best `n` validated BUY/ACCUMULATE calls of a run, ranked by expected
    return per trade (chance × gain − chance of stop × loss, from the stock's
    own history), weighted by the validation score."""
    from db.session import SessionLocal
    compute_odds(run_id)
    with SessionLocal() as s_:
        rows = s_.execute(text(
            "SELECT v.id, v.symbol, v.sector, v.signal, v.confidence, v.entry_low, v.entry_high, v.target1, v.target2, "
            "v.stop_loss, v.horizon, v.thesis, v.odds, v.validation, m.company, m.in_kmi30 "
            "FROM stock_verdicts v JOIN analysis_runs r ON r.id = v.run_id "
            "LEFT JOIN shariah_universe_members m ON m.version_id = r.universe_version_id AND m.symbol = v.symbol "
            "WHERE v.run_id = :r AND v.odds IS NOT NULL"), {"r": str(run_id)}).mappings().all()
    picks = []
    for r in rows:
        o, val = r["odds"], r["validation"] or {}
        score = (o.get("expected_return_pct") or 0) * float(val.get("score") or 0)
        picks.append({
            "verdict_id": str(r["id"]), "symbol": r["symbol"], "company": r["company"], "sector": r["sector"],
            "in_kmi30": r["in_kmi30"], "signal": r["signal"], "model_confidence": r["confidence"],
            "entry_low": float(r["entry_low"]), "entry_high": float(r["entry_high"] or r["entry_low"]),
            "entry": o.get("entry_used"), "stop_loss": float(r["stop_loss"]), "target": float(r["target1"]),
            "target2": float(r["target2"]) if r["target2"] is not None else None, "horizon": r["horizon"],
            "chance_pct": o["chance_pct"], "chance_hist_pct": o.get("chance_hist_pct"),
            "chance_sim_pct": o.get("chance_sim_pct"), "hist_samples": (o.get("hist") or {}).get("samples"),
            "sim_paths": (o.get("sim") or {}).get("paths"), "stop_chance_pct": round(((o.get("sim") or {}).get("p_stop") or 0) * 100),
            "upside_pct": o["upside_pct"], "risk_pct": o["risk_pct"], "reward_risk": o["reward_risk"],
            "expected_return_pct": o.get("expected_return_pct"), "horizon_sessions": o["horizon_sessions"],
            "validation": val.get("status"), "thesis": r["thesis"], "score": round(score, 4),
        })
    picks.sort(key=lambda p: (-p["score"], -p["chance_pct"], p["symbol"]))
    # Only trades whose own history says they make money on average qualify;
    # a buy with negative expected return is not a "best share", however it ranks.
    good = [p for p in picks if (p["expected_return_pct"] or 0) > 0]
    rejected = [{"symbol": p["symbol"], "chance_pct": p["chance_pct"], "expected_return_pct": p["expected_return_pct"]}
                for p in picks if (p["expected_return_pct"] or 0) <= 0]
    for i, p in enumerate(good[:n], 1):
        p["rank"] = i
    return {"picks": good[:n], "candidates": len(picks), "rejected_negative_ev": rejected}


def _finish_run(run_id, ctx: _RunCtx) -> dict:
    from db.session import SessionLocal
    from db.models import RunRanking
    try:
        compute_odds(run_id)
    except Exception as e:  # odds are additive; never block finishing a run
        logger.warning("odds computation failed for %s: %s", run_id, e)
    with SessionLocal() as s:
        rows = s.execute(text(
            "SELECT v.symbol, v.sector, v.signal, v.confidence, v.validation, f.features->>'technical_quality' AS tq "
            "FROM stock_verdicts v JOIN analysis_tasks t ON t.id = v.task_id "
            "LEFT JOIN LATERAL (SELECT features FROM feature_snapshots fs WHERE fs.symbol = v.symbol "
            "  AND fs.feature_version = :fv ORDER BY fs.as_of DESC LIMIT 1) f ON true "
            "WHERE v.run_id = :r"), {"r": str(run_id), "fv": FEATURE_VERSION}).mappings().all()
        verdicts = [{"symbol": r["symbol"], "sector": r["sector"], "signal": r["signal"],
                     "confidence": r["confidence"], "validation": r["validation"] or {},
                     "technical_quality": float(r["tq"]) if r["tq"] is not None else 0.0} for r in rows]
        result = ranker.rank(verdicts)
        s.query(RunRanking).filter(RunRanking.run_id == uuid.UUID(str(run_id))).delete()
        for r in result["overall"]:
            s.add(RunRanking(run_id=uuid.UUID(str(run_id)), scope="overall", symbol=r["symbol"],
                             rank=r["rank"], composite=r["composite"], factors=r["factors"]))
        for sec, rws in result["by_sector"].items():
            for r in rws:
                s.add(RunRanking(run_id=uuid.UUID(str(run_id)), scope=sec[:64], symbol=r["symbol"],
                                 rank=r["rank"], composite=r["composite"], factors=r["factors"]))
        s.commit()
    counts = _refresh_counts(run_id, ctx)
    by_stage = counts["by_stage"]
    total = counts["total"]
    failed = by_stage.get("failed", 0) + (counts["verdicts"] or {}).get("failed", 0)
    done = by_stage.get("validated", 0)
    status = "ok" if done == total and failed == 0 else ("partial" if done else "error")
    _refresh_counts(run_id, ctx, status=status, finished=True)
    return {"run_id": str(run_id), "status": status, "counts": counts}


def resume_run(run_id: str) -> str:
    """Re-execute unfinished tasks of a run (failed tasks are reset to pending)."""
    from db.session import SessionLocal
    with SessionLocal() as s:
        s.execute(text("UPDATE analysis_tasks SET stage = 'pending', error = NULL "
                       "WHERE run_id = :r AND stage = 'failed'"), {"r": run_id})
        s.execute(text("UPDATE analysis_runs SET status = 'pending', finished_at = NULL WHERE id = :r"), {"r": run_id})
        s.commit()
    return run_id


# ─── Message Batches mode (scheduled runs, ~50% cheaper) ─────────

def _submit_batch(run_id, todo: list[dict], model: str, effort: str, force_fresh: bool) -> Optional[str]:
    """Submit evidence-ready tasks as one Message Batch; reusable verdicts are
    copied first. Returns the batch id (stored in run.config) or None if
    nothing needed the model."""
    reqs = []
    for p in todo:
        t = p["task"]
        if not force_fresh:
            reuse = _find_reusable(p["input_hash"], run_id)
            if reuse:
                keys, nums = evidence.ev_keys(p["pack"]), evidence.pack_numbers(p["pack"])
                val = validator.validate(reuse["verdict"], pack_keys=keys, pack_nums=nums,
                                         features=p["features"], quality=p["quality"], symbol=t["symbol"])
                _save_verdict(t["id"], run_id, t["symbol"], t["sector"], reuse["verdict"], val,
                              p["input_hash"], reused_from=reuse["id"])
                _set_stage(t["id"], "validated", attempts=0)
                continue
        reqs.append({"custom_id": str(t["id"]),
                     "params": analyst.batch_params(analyst.user_message(p["pack_text"], t["symbol"]),
                                                    model=model, effort=effort)})
    if not reqs:
        return None
    batch = claude_client.client().messages.batches.create(requests=reqs)
    from db.session import SessionLocal
    from db.models import AnalysisRun
    with SessionLocal() as s:
        r = s.get(AnalysisRun, uuid.UUID(str(run_id)))
        r.config = {**(r.config or {}), "batch_id": batch.id, "batch_submitted_at": _now(),
                    "batch_requests": len(reqs), "batch_status": "in_progress"}
        s.commit()
    return batch.id


def _set_config(run_id, **kv) -> None:
    from db.session import SessionLocal
    from db.models import AnalysisRun
    with SessionLocal() as s_:
        r = s_.get(AnalysisRun, uuid.UUID(str(run_id)))
        r.config = {**(r.config or {}), **kv}
        s_.commit()


async def poll_batch(run_id: str) -> dict:
    """Check a submitted batch. While processing, record its status and return
    {'status': 'batch_waiting'}. When ended: turn each result into a batch-billed
    StructuredResult, validate (repairs/retries go live), rank, finish."""
    from db.session import SessionLocal
    from db.models import AnalysisRun
    from agents.shariah.schemas import ShariahVerdict

    with SessionLocal() as s_:
        run = s_.get(AnalysisRun, uuid.UUID(run_id))
        cfg = dict(run.config or {})
        model, effort = run.model, run.effort
    batch_id = cfg.get("batch_id")
    if not batch_id:
        raise ValueError("Run has no submitted batch.")
    if cfg.get("batch_collected"):
        return await execute_run(run_id)
    c = claude_client.client()
    b = c.messages.batches.retrieve(batch_id)
    rc = getattr(b, "request_counts", None)
    counts = {k: getattr(rc, k, 0) for k in ("processing", "succeeded", "errored", "canceled", "expired")} if rc else {}
    _set_config(run_id, batch_status=b.processing_status, batch_counts=counts, batch_checked_at=_now())
    if b.processing_status != "ended":
        return {"run_id": run_id, "status": "batch_waiting", "batch_status": b.processing_status, "counts": counts}

    presets = {}
    for item in c.messages.batches.results(batch_id):
        res = item.result
        if res.type != "succeeded" or res.message.stop_reason in ("refusal", "max_tokens"):
            continue  # errored/expired/refused items are retried live by execute_run
        txt = next((bl.text for bl in res.message.content if bl.type == "text"), "")
        try:
            parsed = ShariahVerdict.model_validate_json(txt)
        except Exception:
            continue
        m = claude_client.usage_meters(res.message.usage)
        presets[item.custom_id] = claude_client.StructuredResult(
            parsed=parsed, model=model, effort=effort, served_model=res.message.model or model,
            stop_reason=res.message.stop_reason, request_id=None, tokens_in=m["uncached_in"],
            tokens_out=m["output"], tokens_cached=m["cache_read"], tokens_cache_write=m["cache_write"],
            latency_ms=None, raw_json=parsed.model_dump(mode="json"), billing="batch")
    _set_config(run_id, batch_collected=True, batch_collected_at=_now(), batch_results_ok=len(presets))
    _PRESETS.update(presets)
    try:
        return await execute_run(run_id)
    finally:
        for k in presets:
            _PRESETS.pop(k, None)


def run_to_completion(run_id: str, poll_every: int = 60, max_wait_s: int = 26 * 3600) -> dict:
    """Execute a run and, for batch mode, keep polling until results are in.
    Used by the API background thread and `run.py --batch` (default waits)."""
    try:
        out = asyncio.run(execute_run(run_id))
    except Exception as e:
        # Never fail silently in a background thread: record it on the run so
        # the page shows the error and offers Resume.
        logger.exception("run %s failed to execute", run_id)
        try:
            _set_run(run_id, status="error", error=f"{type(e).__name__}: {e}"[:2000],
                     finished_at=datetime.now(timezone.utc))
        except Exception:
            pass
        return {"run_id": run_id, "status": "error", "error": str(e)}
    waited = 0
    while out.get("status") in ("batch_submitted", "batch_waiting") and waited < max_wait_s:
        time.sleep(poll_every)
        waited += poll_every
        try:
            out = asyncio.run(poll_batch(run_id))
        except Exception as e:  # transient API/DB error: keep watching
            logger.warning("batch poll for %s failed (%s); retrying", run_id, e)
    return out


def resume_batch_watchers() -> list[str]:
    """On API startup: re-attach watchers to batch runs submitted but not yet
    collected (a restart must not orphan a paid batch)."""
    from db.session import SessionLocal
    with SessionLocal() as s_:
        # A LIVE run's work lives in this process, so a restart (e.g. uvicorn
        # --reload after a code edit) kills it. Mark those runs interrupted so
        # the page offers "Resume" instead of showing "running" forever.
        dead = s_.execute(text(
            "UPDATE analysis_runs SET status = 'error', finished_at = now(), "
            "error = 'Interrupted by a server restart before finishing — click Resume to continue "
            "(completed stocks are kept; no work is repeated).' "
            "WHERE status IN ('running', 'pending') AND mode = 'live' RETURNING id")).all()
        s_.commit()
        if dead:
            logger.warning("marked %d interrupted live run(s) for resume", len(dead))
        ids = [str(r[0]) for r in s_.execute(text(
            "SELECT id FROM analysis_runs WHERE status = 'running' AND mode = 'batch' "
            "AND config ? 'batch_id' AND NOT coalesce((config->>'batch_collected')::boolean, false)")).all()]
    for rid in ids:
        threading.Thread(target=run_to_completion, args=(rid,), name=f"shariah-batch-{rid[:8]}", daemon=True).start()
    return ids


_PRESETS: dict = {}
