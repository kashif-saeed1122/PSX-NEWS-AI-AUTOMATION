"""
Shariah KSE-100 API — universe versions, data readiness, analysis runs,
verdict drill-down, run comparison, and the per-stage Claude model map.

Mounted from backend/main.py via app.include_router(router).
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text

from backend.auth import current_user, require_admin, require_tier
from db.models import User
from db.session import SessionLocal

router = APIRouter(prefix="/shariah", tags=["shariah"])


def _who(u: User) -> str:
    return u.email or u.phone or str(u.id)


def _uuid(s: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(s))
    except ValueError:
        raise HTTPException(400, "Bad id.")


def _err(e: Exception):
    if isinstance(e, LookupError):
        raise HTTPException(404, str(e))
    if isinstance(e, PermissionError):
        raise HTTPException(409, str(e))
    if isinstance(e, (ValueError, RuntimeError)):
        raise HTTPException(400, str(e))
    raise e


# ─── Universe ────────────────────────────────────────────────────

@router.get("/universe")
def get_universe(version_id: Optional[str] = Query(None), _: User = Depends(current_user)):
    """Active finalized universe (or a specific version), numbered + grouped by PSX sector."""
    from agents.shariah.universe import version_payload
    p = version_payload(_uuid(version_id) if version_id else None)
    if not p:
        return {"version": None, "sectors": [], "members": [], "excluded": []}
    return p


@router.get("/universe/versions")
def list_universe_versions(_: User = Depends(current_user)):
    from agents.shariah.universe import list_versions
    return {"versions": list_versions()}


@router.post("/universe/propose")
def propose_universe(admin: User = Depends(require_admin)):
    from agents.shariah.universe import propose
    try:
        return propose(created_by=_who(admin))
    except Exception as e:
        _err(e)


class MemberEdit(BaseModel):
    symbol: str
    reason: Optional[str] = ""


class MembersPatch(BaseModel):
    add:     Optional[List[MemberEdit]] = None
    exclude: Optional[List[MemberEdit]] = None
    include: Optional[List[str]] = None


@router.patch("/universe/{version_id}/members")
def edit_universe_members(version_id: str, body: MembersPatch, admin: User = Depends(require_admin)):
    from agents.shariah.universe import update_members
    try:
        return update_members(_uuid(version_id),
                              add=[m.model_dump() for m in body.add or []],
                              exclude=[m.model_dump() for m in body.exclude or []],
                              include=body.include or [], by=_who(admin))
    except Exception as e:
        _err(e)


class FinalizeBody(BaseModel):
    notes: Optional[str] = ""


@router.post("/universe/{version_id}/finalize")
def finalize_universe(version_id: str, body: FinalizeBody, admin: User = Depends(require_admin)):
    from agents.shariah.universe import finalize
    try:
        return finalize(_uuid(version_id), by=_who(admin), notes=body.notes or "")
    except Exception as e:
        _err(e)


# ─── Data readiness (200-session backfill) ───────────────────────

_backfill_job: dict = {"running": False}


@router.get("/data/coverage")
def data_coverage(_: User = Depends(current_user)):
    from agents.shariah.universe import active_members
    from scrapers.price_backfill import coverage
    vid, members = active_members()
    rows = coverage([m["symbol"] for m in members])
    meta = {m["symbol"]: m for m in members}
    for r in rows:
        r["sector"] = meta[r["symbol"]].get("sector")
        r["global_no"] = meta[r["symbol"]].get("global_no")
    ready = sum(1 for r in rows if r["n_candles"] >= 120 and not r.get("stale"))
    return {"version_id": vid, "rows": rows, "ready": ready, "total": len(rows),
            "job": {k: v for k, v in _backfill_job.items() if k != "report"}}


class BackfillBody(BaseModel):
    symbols: Optional[List[str]] = None   # default: the active universe
    sessions: Optional[int] = 200


@router.post("/data/backfill")
def start_backfill(body: BackfillBody, admin: User = Depends(require_admin)):
    from agents.shariah.universe import active_members
    from scrapers.price_backfill import backfill
    if _backfill_job.get("running"):
        raise HTTPException(409, "A backfill is already running.")
    syms = body.symbols or [m["symbol"] for m in active_members()[1]]
    if not syms:
        raise HTTPException(400, "No active universe — finalize one first, or pass symbols.")
    n = max(30, min(int(body.sessions or 200), 250))

    def progress(i, total, sym):
        _backfill_job.update(done=i, total=total, current=sym)

    def work():
        try:
            rep = backfill(syms, sessions=n, progress=progress)
            _backfill_job.update(errors=[r for r in rep if r.get("error")][:20])
        except Exception as e:  # surfaced through /data/coverage
            _backfill_job.update(error=str(e)[:500])
        finally:
            _backfill_job.update(running=False, finished_at=datetime.now(timezone.utc).isoformat())

    _backfill_job.clear()
    _backfill_job.update(running=True, done=0, total=len(syms), current=None, started_by=_who(admin),
                         started_at=datetime.now(timezone.utc).isoformat())
    threading.Thread(target=work, name="shariah-backfill", daemon=True).start()
    return {"status": "started", "symbols": len(syms), "sessions": n}


# ─── Runs ────────────────────────────────────────────────────────

class RunBody(BaseModel):
    universe_version_id: Optional[str] = None
    symbols:     Optional[List[str]] = None
    force_fresh: Optional[bool] = False
    mode:        Optional[str] = "batch"     # batch (default, 50% off) | live
    model:       Optional[str] = None        # admin-only override (A/B runs)
    effort:      Optional[str] = None


@router.post("/runs")
def create_and_start_run(body: RunBody, user: User = Depends(require_tier("pro"))):
    from backend import llm
    from agents import claude_client
    from agents.shariah import orchestrator
    is_admin = bool(getattr(user, "is_admin", False))
    if (body.model or body.effort) and not is_admin:
        raise HTTPException(403, "Only admins can override the model or effort.")
    if body.model and body.model not in claude_client.CLAUDE_MODELS:
        raise HTTPException(400, f"Unknown model {body.model}.")
    if body.mode not in ("live", "batch"):
        raise HTTPException(400, "mode must be live or batch.")
    llm.enforce_and_count(user, "selected")   # one full-universe run = one 'selected' use (admins exempt)
    try:
        run_id = orchestrator.create_run(
            universe_version_id=body.universe_version_id, symbols=body.symbols, triggered_by=_who(user),
            mode=body.mode, force_fresh=bool(body.force_fresh), model=body.model, effort=body.effort)
    except Exception as e:
        _err(e)
    orchestrator.start_in_background(run_id)
    return {"run_id": run_id, "status": "started", "mode": body.mode}


@router.post("/runs/{run_id}/resume")
def resume(run_id: str, user: User = Depends(require_tier("pro"))):
    from agents.shariah import orchestrator
    _uuid(run_id)
    with SessionLocal() as s:
        st = s.execute(text("SELECT status FROM analysis_runs WHERE id = :r"), {"r": run_id}).scalar()
    if st is None:
        raise HTTPException(404, "Run not found.")
    if st == "running":
        raise HTTPException(409, "Run is still running.")
    orchestrator.resume_run(run_id)
    orchestrator.start_in_background(run_id)
    return {"run_id": run_id, "status": "resumed"}


@router.post("/runs/{run_id}/poll-batch")
def poll_batch(run_id: str, admin: User = Depends(require_admin)):
    import asyncio
    from agents.shariah import orchestrator
    _uuid(run_id)
    out: dict = {}

    def work():
        try:
            out.update(asyncio.run(orchestrator.poll_batch(run_id)))
        except Exception as e:
            out.update(status="error", error=str(e)[:300])
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout=20)   # still running → results are being collected in the background
    return out or {"status": "collecting"}


def _run_row(r) -> dict:
    return {
        "id": str(r["id"]), "universe_version_id": str(r["universe_version_id"]),
        "universe_version_no": (r["config"] or {}).get("universe_version_no"),
        "parent_run_id": str(r["parent_run_id"]) if r["parent_run_id"] else None,
        "triggered_by": r["triggered_by"], "mode": r["mode"], "model": r["model"], "effort": r["effort"],
        "prompt_version": r["prompt_version"], "prompt_sha": (r["prompt_sha"] or "")[:12],
        "feature_version": r["feature_version"],
        "data_as_of": r["data_as_of"].isoformat() if r["data_as_of"] else None,
        "status": r["status"], "counts": r["counts"] or {}, "tokens_in": r["tokens_in"],
        "tokens_out": r["tokens_out"], "tokens_cached": r["tokens_cached"],
        "tokens_cache_write": r.get("tokens_cache_write") or 0,
        "cost": {k: (r.get("cost_breakdown") or {}).get(k) for k in
                 ("live_equivalent_usd", "batch_savings_usd", "cache_hit_ratio", "avg_cost_per_stock", "saved_by_reuse_usd")},
        "batch": {k: (r["config"] or {}).get(k) for k in
                  ("batch_id", "batch_status", "batch_counts", "batch_requests", "batch_submitted_at",
                   "batch_checked_at", "batch_collected", "batch_collected_at")} if r["mode"] == "batch" else None,
        "est_cost_usd": float(r["est_cost_usd"]) if r["est_cost_usd"] is not None else None,
        "error": r["error"], "config": r["config"] or {},
        "started_at": r["started_at"].isoformat() if r["started_at"] else None,
        "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
    }


@router.get("/runs")
def list_runs(limit: int = Query(30), _: User = Depends(require_tier("basic"))):
    with SessionLocal() as s:
        rows = s.execute(text("SELECT * FROM analysis_runs ORDER BY started_at DESC LIMIT :n"),
                         {"n": max(1, min(limit, 200))}).mappings().all()
    return {"runs": [_run_row(r) for r in rows]}


def _num(x):
    return float(x) if x is not None else None


@router.get("/runs/{run_id}")
def get_run(run_id: str, _: User = Depends(require_tier("basic"))):
    """Run header + per-task stage grid + verdict summaries + rankings."""
    _uuid(run_id)
    with SessionLocal() as s:
        r = s.execute(text("SELECT * FROM analysis_runs WHERE id = :r"), {"r": run_id}).mappings().first()
        if not r:
            raise HTTPException(404, "Run not found.")
        tasks = s.execute(text(
            "SELECT t.id, t.symbol, t.sector, t.stage, t.attempts, t.error, t.stage_ts, t.updated_at, "
            "m.global_no, m.company, m.in_kmi30 FROM analysis_tasks t "
            "LEFT JOIN shariah_universe_members m ON m.version_id = :v AND m.symbol = t.symbol "
            "WHERE t.run_id = :r ORDER BY m.global_no NULLS LAST, t.symbol"),
            {"r": run_id, "v": str(r["universe_version_id"])}).mappings().all()
        verdicts = s.execute(text(
            "SELECT id, task_id, symbol, sector, signal, confidence, entry_low, entry_high, target1, target2, "
            "stop_loss, horizon, thesis, validation, reused_from FROM stock_verdicts WHERE run_id = :r"),
            {"r": run_id}).mappings().all()
        ranks = s.execute(text(
            "SELECT scope, symbol, rank, composite, factors FROM run_rankings WHERE run_id = :r ORDER BY scope, rank"),
            {"r": run_id}).mappings().all()
    vmap = {}
    for v in verdicts:
        el, eh, t1, sl = _num(v["entry_low"]), _num(v["entry_high"]), _num(v["target1"]), _num(v["stop_loss"])
        rr = None
        if el and eh and t1 and sl and (el + eh) / 2 > sl:
            mid = (el + eh) / 2
            rr = round((t1 - mid) / (mid - sl), 2)
        val = v["validation"] or {}
        vmap[v["symbol"]] = {
            "id": str(v["id"]), "symbol": v["symbol"], "sector": v["sector"], "signal": v["signal"],
            "confidence": v["confidence"], "entry_low": el, "entry_high": eh, "target1": t1,
            "target2": _num(v["target2"]), "stop_loss": sl, "rr": rr, "horizon": v["horizon"],
            "thesis": v["thesis"], "validation_status": val.get("status"),
            "violations": len(val.get("violations") or []), "caps": val.get("caps") or [],
            "reused": v["reused_from"] is not None,
        }
    overall, by_sector = [], {}
    for k in ranks:
        row = {"symbol": k["symbol"], "rank": k["rank"], "composite": float(k["composite"]), "factors": k["factors"]}
        if k["scope"] == "overall":
            overall.append(row)
        else:
            by_sector.setdefault(k["scope"], []).append(row)
    return {
        "run": _run_row(r),
        "tasks": [{"id": str(t["id"]), "symbol": t["symbol"], "sector": t["sector"], "stage": t["stage"],
                   "attempts": t["attempts"], "error": t["error"], "global_no": t["global_no"],
                   "company": t["company"], "in_kmi30": t["in_kmi30"],
                   "updated_at": t["updated_at"].isoformat() if t["updated_at"] else None} for t in tasks],
        "verdicts": vmap,
        "rankings": {"overall": overall, "by_sector": by_sector},
    }


@router.get("/runs/{run_id}/costs")
def run_costs(run_id: str, _: User = Depends(require_tier("basic"))):
    """Token + USD accounting for one run, decomposed: run totals per meter
    (uncached input / cache write / cache read / output), per stage
    (analyst / repair), per billing mode (batch / live), per model, per PSX
    sector and per stock — plus batch savings, cache hit ratio, reuse savings
    and spend on tasks that failed."""
    from agents.shariah.orchestrator import cost_rollup, stock_costs
    _uuid(run_id)
    with SessionLocal() as s:
        if not s.execute(text("SELECT 1 FROM analysis_runs WHERE id = :r"), {"r": run_id}).scalar():
            raise HTTPException(404, "Run not found.")
        summary = cost_rollup(s, run_id)
    stocks = stock_costs(run_id)
    sectors: dict = {}
    for r in stocks:
        sec = sectors.setdefault(r["sector"] or "UNKNOWN", {"sector": r["sector"] or "UNKNOWN", "stocks": 0, "calls": 0,
                                                            "uncached_in": 0, "cache_write": 0, "cache_read": 0,
                                                            "output": 0, "cost_usd": 0.0})
        sec["stocks"] += 1
        for k in ("calls", "uncached_in", "cache_write", "cache_read", "output"):
            sec[k] += r[k]
        sec["cost_usd"] = round(sec["cost_usd"] + r["cost_usd"], 6)
    return {"run_id": run_id, "summary": summary,
            "by_sector": sorted(sectors.values(), key=lambda x: -x["cost_usd"]), "stocks": stocks}


@router.get("/runs/{run_id}/top-picks")
def run_top_picks(run_id: str, n: int = Query(10), _: User = Depends(require_tier("basic"))):
    """Best N BUY/ACCUMULATE calls with entry, stop loss, target and the chance
    of reaching the target before the stop (computed from each stock's own
    200-session history — not a model guess)."""
    from agents.shariah.orchestrator import top_picks
    _uuid(run_id)
    with SessionLocal() as s:
        prog = s.execute(text("SELECT status, (SELECT count(*) FROM analysis_tasks WHERE run_id = :r) AS total, "
                              "(SELECT count(*) FROM stock_verdicts WHERE run_id = :r) AS done "
                              "FROM analysis_runs WHERE id = :r"), {"r": run_id}).mappings().first()
    if not prog:
        raise HTTPException(404, "Run not found.")
    res = top_picks(run_id, max(1, min(n, 30)))
    return {"run_id": run_id, **res, "requested": n, "run_status": prog["status"],
            "analysed": prog["done"], "universe_size": prog["total"],
            "method": ("Chance = average of (a) historical replay: every past session in the stock's last ≤200, "
                       "bought with the same % distances to target and stop, and (b) 5,000 simulated paths "
                       "resampled from its own daily moves. Same-day touch of target and stop counts as a loss; "
                       "not reaching either within the holding period counts as not achieved. Ranked by expected "
                       "return per trade x validation score."),
            "disclaimer": "Past behaviour is not a guarantee of future results. Educational use only, not financial advice."}


@router.get("/verdicts/{verdict_id}")
def get_verdict(verdict_id: str, user: User = Depends(require_tier("basic"))):
    """Full drill-down: verdict, evidence items, validation, LLM calls."""
    _uuid(verdict_id)
    is_admin = bool(getattr(user, "is_admin", False))
    with SessionLocal() as s:
        v = s.execute(text("SELECT * FROM stock_verdicts WHERE id = :i"), {"i": verdict_id}).mappings().first()
        if not v:
            raise HTTPException(404, "Verdict not found.")
        ev = s.execute(text(
            "SELECT ev_key, kind, label, payload, source_ref, weight, age_days, priced_in FROM evidence_items "
            "WHERE task_id = :t ORDER BY id"), {"t": str(v["task_id"])}).mappings().all()
        calls = s.execute(text(
            "SELECT id, stage, attempt, model, served_model, effort, prompt_version, stop_reason, tokens_in, "
            "tokens_out, tokens_cached, tokens_cache_write, billing, cost_usd, cost_breakdown, latency_ms, error, created_at"
            + (", request_text, response_json" if is_admin else "") +
            " FROM llm_calls WHERE task_id = :t ORDER BY id"), {"t": str(v["task_id"])}).mappings().all()
        art_ids = [int(e["source_ref"]) for e in ev if e["kind"] == "news" and (e["source_ref"] or "").isdigit()]
        urls = {}
        if art_ids:
            urls = dict(s.execute(text("SELECT id, url FROM news_articles WHERE id = ANY(:ids)"),
                                  {"ids": art_ids}).all())
    out = {k: (_num(v[k]) if k in ("entry_low", "entry_high", "target1", "target2", "stop_loss") else v[k])
           for k in v.keys()}
    for k in ("id", "task_id", "run_id", "reused_from"):
        out[k] = str(out[k]) if out[k] else None
    out["created_at"] = v["created_at"].isoformat() if v["created_at"] else None
    out["evidence"] = [{**dict(e), "weight": _num(e["weight"]), "age_days": _num(e["age_days"]),
                        "url": urls.get(int(e["source_ref"])) if (e["source_ref"] or "").isdigit() else None}
                       for e in ev]
    out["llm_calls"] = [{**dict(c), "cost_usd": _num(c["cost_usd"]),
                         "created_at": c["created_at"].isoformat() if c["created_at"] else None} for c in calls]
    out["cost_usd"] = round(sum(_num(c["cost_usd"]) or 0 for c in calls), 6)
    return out


@router.get("/compare")
def compare_runs(a: str = Query(...), b: str = Query(...), _: User = Depends(require_tier("basic"))):
    """Signal / confidence / rank changes per symbol between two runs."""
    _uuid(a), _uuid(b)
    q = text("SELECT v.symbol, v.sector, v.signal, v.confidence, v.validation->>'status' AS vstatus, rr.rank "
             "FROM stock_verdicts v LEFT JOIN run_rankings rr ON rr.run_id = v.run_id AND rr.scope = 'overall' "
             "AND rr.symbol = v.symbol WHERE v.run_id = :r")
    with SessionLocal() as s:
        ra = {r["symbol"]: dict(r) for r in s.execute(q, {"r": a}).mappings().all()}
        rb = {r["symbol"]: dict(r) for r in s.execute(q, {"r": b}).mappings().all()}
        hdr = {str(r["id"]): _run_row(r) for r in s.execute(
            text("SELECT * FROM analysis_runs WHERE id IN (:a, :b)"), {"a": a, "b": b}).mappings().all()}
    rows = []
    for sym in sorted(set(ra) | set(rb)):
        x, y = ra.get(sym) or {}, rb.get(sym) or {}
        rows.append({"symbol": sym, "sector": x.get("sector") or y.get("sector"),
                     "a": {k: x.get(k) for k in ("signal", "confidence", "rank", "vstatus")} if x else None,
                     "b": {k: y.get(k) for k in ("signal", "confidence", "rank", "vstatus")} if y else None,
                     "signal_changed": bool(x and y and x["signal"] != y["signal"]),
                     "rank_delta": (x["rank"] - y["rank"]) if x.get("rank") and y.get("rank") else None})
    return {"a": hdr.get(a), "b": hdr.get(b), "rows": rows,
            "changed": sum(1 for r in rows if r["signal_changed"])}


# ─── Claude model per stage (admin) ──────────────────────────────

@router.get("/llm/stages")
def get_llm_stages(_: User = Depends(require_admin)):
    from agents import claude_client as cc
    return {"stages": cc.all_stage_configs(), "defaults": cc.STAGE_DEFAULTS,
            "models": cc.CLAUDE_MODELS, "efforts": cc.EFFORTS,
            "pricing": {m: {"input": p[0], "output": p[1], "cache_read": p[2]} for m, p in cc.PRICING.items()}}


class StageBody(BaseModel):
    stage: str
    model: Optional[str] = None
    effort: Optional[str] = None


@router.post("/llm/stages")
def set_llm_stage(body: StageBody, _: User = Depends(require_admin)):
    from agents import claude_client as cc
    from db.models import AppSetting
    if body.stage not in cc.STAGE_DEFAULTS:
        raise HTTPException(400, f"Unknown stage {body.stage}.")
    if body.model and body.model not in cc.CLAUDE_MODELS:
        raise HTTPException(400, f"Unknown model {body.model}.")
    if body.effort and body.effort not in cc.EFFORTS:
        raise HTTPException(400, f"Unknown effort {body.effort}.")
    with SessionLocal() as s:
        row = s.get(AppSetting, "llm_stages")
        val = dict(row.value or {}) if row else {}
        if body.model or body.effort:
            val[body.stage] = {k: v for k, v in {"model": body.model, "effort": body.effort}.items() if v}
        else:
            val.pop(body.stage, None)   # empty body = reset to default
        if row:
            row.value = val
        else:
            s.add(AppSetting(key="llm_stages", value=val))
        s.commit()
    cc.clear_stage_cache()
    return {"stages": cc.all_stage_configs()}
