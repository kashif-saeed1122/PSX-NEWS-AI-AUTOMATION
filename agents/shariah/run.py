"""
CLI for the Shariah KSE-100 analysis engine.

    python -m agents.shariah.run                          # full run, Message Batches (50% off), waits for results
    python -m agents.shariah.run --no-wait                # submit the batch and exit (API/startup watcher collects it)
    python -m agents.shariah.run --live                   # live calls (results in minutes, full price)
    python -m agents.shariah.run --symbols MEBL,LUCK      # subset
    python -m agents.shariah.run --poll RUN_ID            # check / collect a submitted batch + rank
    python -m agents.shariah.run --costs RUN_ID           # per-stock token + USD table for a run
    python -m agents.shariah.run --resume RUN_ID          # re-run unfinished/failed tasks
    python -m agents.shariah.run --dry-run --symbols MEBL # build + print the evidence pack, no model call

Suitable for cron/Task Scheduler: a nightly run after the PSX market summary
is published (~16:30 PKT) with --no-wait, collected automatically.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys


def _dry_run(symbols: list[str]) -> None:
    from datetime import date
    from agents.shariah import evidence, features as feat, news_weighting as nw, orchestrator as o
    from agents.shariah.universe import active_members
    from scrapers.price_backfill import load_candles

    _, members = active_members()
    mem = {m["symbol"]: m for m in members}
    news, impacts = o._load_news(), o._load_story_impacts()
    for sym in symbols:
        m = mem.get(sym, {"company": "", "sector": "UNKNOWN", "in_kmi30": False})
        c = load_candles(sym)
        if not c:
            print(f"{sym}: no candles — run `python -m scrapers.price_backfill {sym}`")
            continue
        f, q = feat.compute_features(c), feat.quality_report(c)
        w = nw.weigh_articles(news, symbol=sym, company=m.get("company") or "", sector=m.get("sector") or "",
                              as_of=feat.parse_date(f["last_date"]) or date.today(), candles=c, story_impacts=impacts)
        pack = evidence.build_pack(symbol=sym, company=m.get("company") or "", sector=m.get("sector") or "",
                                   in_kmi30=bool(m.get("in_kmi30")), features=f, quality=q, candles=c,
                                   news=nw.select_top(w), nccpl_lines=o._nccpl(sym),
                                   sector_ctx={"note": "dry run — sector context needs the full universe"},
                                   history_lines=o._history_lines(sym, f["last_date"]), market_ctx={"note": "dry run"})
        print(evidence.render_pack(pack))
        print()


def _print_costs(run_id: str) -> None:
    from agents.shariah.orchestrator import stock_costs
    rows = stock_costs(run_id)
    hdr = f"{'SYMBOL':8} {'SECTOR':28} {'CALLS':>5} {'IN':>7} {'C.WRITE':>8} {'C.READ':>7} {'OUT':>7} {'USD':>9}  BILLING  NOTE"
    print(hdr); print("-" * len(hdr))
    tot = 0.0
    for r in rows:
        note = "reused (saved $%.4f)" % r["saved_by_reuse_usd"] if r["reused"] else (r["validation"] or r["stage"])
        print(f"{r['symbol']:8} {(r['sector'] or '')[:28]:28} {r['calls']:>5} {r['uncached_in']:>7} {r['cache_write']:>8} "
              f"{r['cache_read']:>7} {r['output']:>7} {r['cost_usd']:>9.4f}  {r['billing'] or '-':7}  {note}")
        tot += r["cost_usd"]
    print("-" * len(hdr)); print(f"{'TOTAL':37} {'':>5} {'':>7} {'':>8} {'':>7} {'':>7} {tot:>9.4f}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agents.shariah.run")
    ap.add_argument("--symbols", default="", help="comma-separated subset of the active universe")
    ap.add_argument("--live", action="store_true", help="live calls instead of the default Message Batch")
    ap.add_argument("--no-wait", action="store_true", help="batch mode: submit and exit without waiting")
    ap.add_argument("--costs", metavar="RUN_ID", help="print the per-stock token/cost table of a run")
    ap.add_argument("--poll", metavar="RUN_ID", help="collect a submitted batch and rank")
    ap.add_argument("--resume", metavar="RUN_ID", help="resume an interrupted or partially failed run")
    ap.add_argument("--force-fresh", action="store_true", help="never reuse verdicts with identical inputs")
    ap.add_argument("--model", help="override the stage model (e.g. claude-sonnet-5-5 for an A/B run)")
    ap.add_argument("--effort", help="override effort (low|medium|high|xhigh|max)")
    ap.add_argument("--dry-run", action="store_true", help="print evidence packs only; no model calls, no run row")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    from agents.shariah import orchestrator as o
    syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]

    if a.dry_run:
        if not syms:
            ap.error("--dry-run needs --symbols")
        _dry_run(syms)
        return 0
    if a.costs:
        _print_costs(a.costs)
        return 0
    if a.poll:
        out = asyncio.run(o.poll_batch(a.poll))
    elif a.resume:
        out = asyncio.run(o.execute_run(o.resume_run(a.resume)))
    else:
        run_id = o.create_run(symbols=syms or None, triggered_by="cli", mode="live" if a.live else "batch",
                              force_fresh=a.force_fresh, model=a.model, effort=a.effort)
        print(f"run {run_id} created ({'live' if a.live else 'batch'})", flush=True)
        if a.live or a.no_wait:
            out = asyncio.run(o.execute_run(run_id))
        else:
            out = o.run_to_completion(run_id)
        if out.get("status") not in ("batch_submitted", "batch_waiting"):
            _print_costs(run_id)
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
