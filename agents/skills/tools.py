"""
CrewAI @tool wrappers — ONLY for callables the Stock Picker should choose
to invoke mid-reasoning. Everything else stays as plain functions injected
into task descriptions via inputs=.

Keep this surface minimal. Each tool here is a regression risk: if the LLM
skips it, behaviour degrades.
"""

from __future__ import annotations

from crewai.tools import tool
from scrapers import price_history as ph
from agents.skills import data_loaders

# DB-first signal source for per-symbol lookups.
try:
    from db import reads as _db_reads
except Exception:
    _db_reads = None

# Populated once per pipeline run by the orchestrator (set_signals_cache) so the
# tool doesn't recompute the whole ~480-stock signal map on every invocation.
_SIGNALS_CACHE: dict = {}


def set_signals_cache(signals_map: dict) -> None:
    """Prime the per-symbol signal cache with a precomputed map."""
    _SIGNALS_CACHE.clear()
    _SIGNALS_CACHE.update(signals_map or {})


def clear_signals_cache() -> None:
    """Drop the cache so stale signals never leak across runs."""
    _SIGNALS_CACHE.clear()


@tool("Get technical signals for one PSX stock")
def get_stock_signals(symbol: str) -> dict:
    """Return RSI / SMA / volume / trend signals for the given PSX symbol.

    Args:
        symbol: PSX ticker, e.g. 'OGDC', 'HBL', 'MEBL'.

    Returns:
        Dict with rsi14, rsi_label, sma_signal, trend, vol_ratio, vol_label.
    """
    sym = symbol.upper()
    # 1) Reuse the run's precomputed map if primed.
    if _SIGNALS_CACHE:
        return _SIGNALS_CACHE.get(sym, {"error": f"no history for {symbol}"})
    # 2) DB-first per-symbol read.
    if _db_reads is not None:
        try:
            sig = _db_reads.price_signals_for(sym)
            if sig:
                return sig
        except Exception:
            pass
    # 3) JSON fallback.
    try:
        all_sig = ph.get_all_signals()
    except Exception as e:
        return {"error": f"price_history unavailable: {e}"}
    return all_sig.get(sym, {"error": f"no history for {symbol}"})


@tool("Get insider buy/sell history for one PSX stock")
def get_insider_history(symbol: str) -> dict:
    """Return any NCCPL insider transactions and FIPI flows for the given symbol."""
    nccpl = data_loaders.load_nccpl()
    sym = symbol.upper()

    def _find(items: list[dict]) -> list[dict]:
        return [it for it in items or [] if it.get("symbol", "").upper() == sym]

    return {
        "insider_buys":     _find(nccpl["insider"].get("buy_signals",  [])),
        "insider_sells":    _find(nccpl["insider"].get("sell_signals", [])),
        "insider_activity": _find(nccpl["insider"].get("activity_signals", [])),
        "foreign_buys":     _find(nccpl["fipi"].get("foreign_buying",  [])),
        "foreign_sells":    _find(nccpl["fipi"].get("foreign_selling", [])),
    }
