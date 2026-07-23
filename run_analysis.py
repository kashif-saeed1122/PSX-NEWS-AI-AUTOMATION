"""
run_analysis.py  —  Main Pipeline Trigger (CLI)
------------------------------------------------
Runs the full PSX analysis pipeline from a single command, using the
CrewAI 3-tier funnel (Tier 0 deterministic screen → concurrent triage →
deep-dive picker + content writer). Everything persists to Postgres.

  STEP 1  Fetch fresh data         (news + PSX market data → Postgres)
  STEP 2  CrewAI 3-tier funnel     (screen → triage → picker → writer)
  STEP 3  Facebook Post            (teaser — no stock names, CTA to free group)
  STEP 4  Free WhatsApp Group      (top picks, entry range only, CTA to paid)
  STEP 5  Paid WhatsApp            (full report — targets, stop-loss)

Usage:
    python run_analysis.py                  # full run
    python run_analysis.py --dry-run        # skip all sends, just print
    python run_analysis.py --no-fetch       # skip fetch, analyze existing DB data
    python run_analysis.py --no-fb          # skip Facebook post
    python run_analysis.py --no-free-wa     # skip free WhatsApp group
    python run_analysis.py --no-paid-wa     # skip paid WhatsApp
"""

import os
import sys
import logging

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import argparse
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(os.path.join("logs", "analysis.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)

FREE_WA_GROUP_LINK = os.getenv("FREE_WA_GROUP_LINK", "")
PAID_CHANNEL_LINK  = os.getenv("PAID_CHANNEL_LINK", "")
FREE_WHATSAPP_TO   = os.getenv("FREE_WHATSAPP_TO", "")

TOTAL_STEPS = 5


def _banner(step, label: str):
    print(f"\n{'='*65}")
    print(f"  STEP {step}/{TOTAL_STEPS}  —  {label}")
    print(f"{'='*65}")


def run_pipeline(fetch: bool = True, dry_run: bool = False,
                 skip_fb: bool = False, skip_free_wa: bool = False,
                 skip_paid_wa: bool = False) -> bool:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n{'='*65}")
    print(f"  PSX ANALYSIS PIPELINE  [CrewAI 3-TIER FUNNEL]")
    print(f"  {ts}")
    print(f"{'='*65}")

    # ── STEP 1: Fetch fresh data ──────────────────────────────────
    _banner(1, "Fetching fresh data (news + PSX portal → Postgres)")

    if fetch:
        try:
            from scrapers import fetch_and_save as fas
            fas.TIMESTAMP = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fas.fetch_google_news()
            fas.fetch_dawn()
            fas.fetch_profit_pk()
            fas.fetch_general_news()
            psx_result = fas.fetch_psx_portal()
            from scrapers import price_history as ph
            ph.append_today(psx_result)
            print("[STEP 1] Done — fresh data saved to Postgres.")
        except Exception as e:
            logger.error(f"Data fetch failed: {e}")
            print(f"[WARN] Fetch failed ({e}). Continuing with existing data.")
    else:
        print("[STEP 1] Skipped — using existing data.")

    # ── STEP 2: CrewAI 3-tier funnel ──────────────────────────────
    _banner(2, "CrewAI 3-TIER FUNNEL — Screen → Triage → Picker → Writer")

    try:
        from agents.crew import run_psx_pipeline
        crew_out = run_psx_pipeline(
            free_wa_link=FREE_WA_GROUP_LINK,
            paid_channel_link=PAID_CHANNEL_LINK,
            days_back=1,
            save_history=True,
        )
        news_briefing = crew_out["news_briefing"]
        report        = crew_out["trading_report"]
        bundle        = crew_out.get("content_bundle") or {}

        stories = news_briefing.get("top_stories", [])
        triage  = crew_out.get("_triage_summary", {})
        print(f"\n  Sentiment  : {news_briefing.get('overall_sentiment','N/A')}")
        print(f"  Stories    : {len(stories)} extracted (deduped)")
        print(f"  Triage     : {triage.get('bullish_n', 0)} bullish / {triage.get('bearish_n', 0)} bearish survivors")
        print(f"  Top sectors: {', '.join(triage.get('top_sectors', []))}")
        print(f"  Total tok  : {crew_out.get('tokens_used', 0)}")
    except Exception as e:
        logger.error(f"CrewAI pipeline failed: {e}", exc_info=True)
        print(f"[ERROR] CrewAI pipeline failed: {e}")
        return False

    # ── Print summary ─────────────────────────────────────────────
    overview    = report.get("market_overview", {})
    conv        = report.get("conventional_portfolio", {})
    shar        = report.get("shariah_portfolio", {})
    conv_buys   = conv.get("buy_picks", [])
    conv_avoids = conv.get("avoid_picks", [])
    shar_buys   = shar.get("buy_picks", [])
    shar_avoids = shar.get("avoid_picks", [])

    print(f"\n  Bias       : {overview.get('session_bias','N/A')}")
    print(f"  KSE-100    : {overview.get('kse100_level','N/A')} ({overview.get('kse100_change_pct','N/A')})")
    print(f"  KMI-30     : {overview.get('kmi30_level','N/A')}")

    print(f"\n  [CONVENTIONAL] BUY picks ({len(conv_buys)}):")
    for b in conv_buys:
        sc = "[S]" if b.get("shariah_compliant") else "   "
        print(f"    {b.get('rank',''):>2}.  {sc} {b.get('symbol',''):8s}  "
              f"Rs{b.get('current_price','?'):>8s}  -> Rs{b.get('target_price','?')}  "
              f"[{b.get('confidence','')}]")

    print(f"\n  [CONVENTIONAL] AVOID picks ({len(conv_avoids)}):")
    for a in conv_avoids:
        print(f"    {a.get('rank',''):>2}.       {a.get('symbol',''):8s}  Rs{a.get('current_price','?'):>8s}")

    print(f"\n  [SHARIAH KMI] BUY picks ({len(shar_buys)}):")
    for b in shar_buys:
        print(f"    {b.get('rank',''):>2}.  {b.get('symbol',''):8s}  "
              f"Rs{b.get('current_price','?'):>8s}  -> Rs{b.get('target_price','?')}  "
              f"[{b.get('confidence','')}]  ({b.get('kmi_index','')})")

    print(f"\n  [SHARIAH KMI] AVOID picks ({len(shar_avoids)}):")
    for a in shar_avoids:
        print(f"    {a.get('rank',''):>2}.  {a.get('symbol',''):8s}  Rs{a.get('current_price','?'):>8s}")

    print(f"\n  Tokens used: {report.get('tokens_used','N/A')}")
    print(f"\n[STEP 2] Analysis complete — report, picks, and posts saved to Postgres.")

    # ── Channel content (from the crew's Content Writer) ──────────
    fb_post      = bundle.get("facebook", "")
    free_wa_post = bundle.get("free_whatsapp", "")
    paid_wa_post = bundle.get("paid_whatsapp", "")

    # ── STEP 3: Facebook Post ─────────────────────────────────────
    _banner(3, "Posting teaser to Facebook Page")

    if dry_run or skip_fb:
        reason = "DRY RUN" if dry_run else "SKIPPED (--no-fb)"
        print(f"[{reason}] Facebook post preview:")
        print("-" * 60)
        print(fb_post)
        print("-" * 60)
    elif not fb_post:
        print("[STEP 3] No Facebook post in content bundle — skipping.")
    else:
        try:
            from senders.fb_poster import post_to_facebook
            result = post_to_facebook(fb_post)
            if result["success"]:
                print(f"[STEP 3] Facebook post published. ID: {result['post_id']}")
            else:
                print(f"[STEP 3] Facebook post failed: {result['error']}")
                logger.error(f"FB post failed: {result['error']}")
        except Exception as e:
            logger.error(f"Facebook post exception: {e}")
            print(f"[ERROR] Facebook post failed: {e}")

    # ── STEP 4: Free WhatsApp Group ───────────────────────────────
    _banner(4, "Sending summary to Free WhatsApp Group")

    if dry_run or skip_free_wa:
        reason = "DRY RUN" if dry_run else "SKIPPED (--no-free-wa)"
        print(f"[{reason}] Free WhatsApp preview:")
        print("-" * 60)
        print(free_wa_post)
        print("-" * 60)
    else:
        try:
            from senders.whatsapp_sender import send_analysis_to_whatsapp
            to = FREE_WHATSAPP_TO
            if not to:
                print("[STEP 4] FREE_WHATSAPP_TO not set in .env — skipping.")
            elif not free_wa_post:
                print("[STEP 4] No free-WA post in content bundle — skipping.")
            else:
                ok = send_analysis_to_whatsapp(free_wa_post, to=to)
                if ok:
                    print(f"[STEP 4] Free group message sent to {to}")
                else:
                    print("[STEP 4] Free group send failed — check logs.")
        except Exception as e:
            logger.error(f"Free WA send failed: {e}")
            print(f"[ERROR] Free WA send failed: {e}")

    # ── STEP 5: Paid WhatsApp ─────────────────────────────────────
    _banner(5, "Sending full report to Paid WhatsApp")

    if dry_run or skip_paid_wa:
        reason = "DRY RUN" if dry_run else "SKIPPED (--no-paid-wa)"
        print(f"[{reason}] Paid WhatsApp preview:")
        print("-" * 60)
        print(paid_wa_post)
        print("-" * 60)
    elif not paid_wa_post:
        print("[STEP 5] No paid-WA post in content bundle — skipping.")
    else:
        try:
            from senders.whatsapp_sender import send_analysis_to_whatsapp
            ok = send_analysis_to_whatsapp(paid_wa_post)
            if ok:
                print("[STEP 5] Full report sent to paid subscribers.")
            else:
                print("[STEP 5] Paid WA send failed — check logs.")
        except Exception as e:
            logger.error(f"Paid WA send failed: {e}")
            print(f"[ERROR] Paid WA failed: {e}")

    print(f"\n{'='*65}")
    print(f"  PIPELINE COMPLETE — {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*65}\n")
    return True


# ── ENTRY POINT ──────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PSX Analysis Pipeline (CrewAI 3-tier funnel)")
    parser.add_argument("--dry-run",     action="store_true",
                        help="Run everything but skip all sends — print previews instead")
    parser.add_argument("--no-fetch",    action="store_true",
                        help="Skip data fetch, analyze existing DB data")
    parser.add_argument("--no-fb",       action="store_true",
                        help="Skip Facebook post")
    parser.add_argument("--no-free-wa",  action="store_true",
                        help="Skip free WhatsApp group message")
    parser.add_argument("--no-paid-wa",  action="store_true",
                        help="Skip paid WhatsApp send")
    args = parser.parse_args()

    ok = run_pipeline(
        fetch        = not args.no_fetch,
        dry_run      = args.dry_run,
        skip_fb      = args.no_fb,
        skip_free_wa = args.no_free_wa,
        skip_paid_wa = args.no_paid_wa,
    )
    sys.exit(0 if ok else 1)
