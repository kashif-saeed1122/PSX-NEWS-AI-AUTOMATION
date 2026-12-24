"""
Shariah KSE-100 universe — proposal, admin edits, finalization, numbering.

Rule: a stock is a candidate when PSX lists it in BOTH KSE100 and KMIALLSHR
(the KMI All-Share index is the screened Shariah universe). KMI30 membership is
an extra badge. Sectors are PSX's own SECTOR field.

Lifecycle: propose() -> draft (diffed vs the active version) -> admin
include/exclude with reasons -> finalize() -> immutable, active.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Optional

RULE = "KSE100 AND KMIALLSHR"


# ─── pure helpers (unit-tested) ──────────────────────────────────

def is_candidate(listed_in: Iterable[str]) -> bool:
    s = {x.strip().upper() for x in listed_in or []}
    return "KSE100" in s and "KMIALLSHR" in s


def candidates_from_stocks(stocks: list[dict]) -> list[dict]:
    """stocks: [{symbol, company, sector, listed_in:[...]}] -> member dicts."""
    out = []
    for s in stocks:
        li = [x.strip().upper() for x in s.get("listed_in") or []]
        if not is_candidate(li):
            continue
        out.append({
            "symbol": s["symbol"].upper(),
            "company": s.get("company") or "",
            "sector": (s.get("sector") or "UNKNOWN").strip() or "UNKNOWN",
            "in_kse100": True,
            "in_kmi30": "KMI30" in li,
            "in_kmiallshr": True,
            "origin": "auto",
            "excluded": False,
            "reason": None,
        })
    return out


def number_members(members: list[dict]) -> list[dict]:
    """Assign global_no (1..N) and sector_no (1..k). Sectors ordered by member
    count desc then name; members by symbol. Excluded members get no number."""
    active = [m for m in members if not m.get("excluded")]
    by_sec: dict[str, list] = defaultdict(list)
    for m in active:
        by_sec[m.get("sector") or "UNKNOWN"].append(m)
    order = sorted(by_sec, key=lambda s: (-len(by_sec[s]), s))
    g = 0
    for sec in order:
        for i, m in enumerate(sorted(by_sec[sec], key=lambda x: x["symbol"]), 1):
            g += 1
            m["global_no"], m["sector_no"] = g, i
    for m in members:
        if m.get("excluded"):
            m["global_no"], m["sector_no"] = None, None
    return members


def diff_members(prev: list[dict], new: list[dict]) -> dict:
    p = {m["symbol"]: m for m in prev if not m.get("excluded")}
    n = {m["symbol"]: m for m in new if not m.get("excluded")}
    return {
        "added":   sorted(set(n) - set(p)),
        "removed": sorted(set(p) - set(n)),
        "sector_changed": sorted(
            [{"symbol": s, "from": p[s].get("sector"), "to": n[s].get("sector")}
             for s in set(p) & set(n) if (p[s].get("sector") or "") != (n[s].get("sector") or "")],
            key=lambda d: d["symbol"]),
    }


def group_by_sector(members: list[dict]) -> list[dict]:
    """Sector groups in display order, members sorted by global_no."""
    by_sec: dict[str, list] = defaultdict(list)
    for m in members:
        if not m.get("excluded"):
            by_sec[m.get("sector") or "UNKNOWN"].append(m)
    groups = [{"sector": s, "count": len(ms), "members": sorted(ms, key=lambda x: x.get("global_no") or 0)}
              for s, ms in by_sec.items()]
    groups.sort(key=lambda g: (-g["count"], g["sector"]))
    return groups


# ─── DB operations ───────────────────────────────────────────────

def _member_dict(m) -> dict:
    return {
        "symbol": m.symbol, "company": m.company, "sector": m.sector,
        "in_kse100": m.in_kse100, "in_kmi30": m.in_kmi30, "in_kmiallshr": m.in_kmiallshr,
        "origin": m.origin, "excluded": m.excluded, "reason": m.reason,
        "global_no": m.global_no, "sector_no": m.sector_no,
    }


def _version_dict(v) -> dict:
    return {
        "id": str(v.id), "version_no": v.version_no, "status": v.status, "is_active": v.is_active,
        "source_as_of": v.source_as_of.isoformat() if v.source_as_of else None,
        "member_count": v.member_count, "sector_count": v.sector_count, "rule": v.rule,
        "diff": v.diff or {}, "notes": v.notes,
        "created_by": v.created_by, "created_at": v.created_at.isoformat() if v.created_at else None,
        "finalized_by": v.finalized_by, "finalized_at": v.finalized_at.isoformat() if v.finalized_at else None,
    }


def _load_members(session, version_id) -> list[dict]:
    from db.models import ShariahUniverseMember
    rows = session.query(ShariahUniverseMember).filter(ShariahUniverseMember.version_id == version_id).all()
    return [_member_dict(m) for m in rows]


def active_version(session):
    from db.models import ShariahUniverseVersion
    return (session.query(ShariahUniverseVersion)
            .filter(ShariahUniverseVersion.is_active.is_(True)).one_or_none())


def _write_members(session, version, members: list[dict]) -> None:
    from db.models import ShariahUniverseMember
    session.query(ShariahUniverseMember).filter(ShariahUniverseMember.version_id == version.id).delete()
    number_members(members)
    for m in members:
        session.add(ShariahUniverseMember(version_id=version.id, **{
            k: m.get(k) for k in ("symbol", "company", "sector", "in_kse100", "in_kmi30", "in_kmiallshr",
                                  "origin", "excluded", "reason", "global_no", "sector_no")}))
    active = [m for m in members if not m.get("excluded")]
    version.member_count = len(active)
    version.sector_count = len({m.get("sector") for m in active})


def propose(created_by: str = "", refresh: bool = True) -> dict:
    """Build a fresh draft from the latest PSX index membership. Replaces any
    existing draft (one draft at a time). With refresh=True, membership is
    first re-read from PSX's public Stock Screener page (best effort — on
    failure the last stored membership is used and noted on the draft)."""
    from sqlalchemy import func, text
    from db.session import SessionLocal
    from db.models import ShariahUniverseVersion, Stock

    note = None
    if refresh:
        try:
            from scrapers.psx_screener import refresh_membership
            stats = refresh_membership()
            note = (f"Membership refreshed from PSX screener: {stats['kse100']} KSE-100 stocks, "
                    f"{stats['kse100_kmiallshr']} also in KMIALLSHR.")
        except Exception as e:
            note = f"PSX screener refresh failed ({type(e).__name__}); used last stored membership."

    with SessionLocal() as s:
        stocks = [{"symbol": r.symbol, "company": r.company, "sector": r.sector, "listed_in": r.listed_in or []}
                  for r in s.query(Stock).all()]
        members = candidates_from_stocks(stocks)
        if not members:
            raise ValueError("No KSE100 ∩ KMIALLSHR stocks found — run a PSX data fetch first.")
        as_of = s.execute(text("SELECT max(ts) FROM stock_prices WHERE source = 'psx'")).scalar()

        for d in s.query(ShariahUniverseVersion).filter(ShariahUniverseVersion.status == "draft").all():
            s.delete(d)
        s.flush()

        act = active_version(s)
        prev = _load_members(s, act.id) if act else []
        next_no = (s.query(func.max(ShariahUniverseVersion.version_no)).scalar() or 0) + 1
        if as_of is None:
            as_of = s.execute(text("SELECT max(ts) FROM stock_prices")).scalar()
        v = ShariahUniverseVersion(version_no=next_no, status="draft", is_active=False, source_as_of=as_of,
                                   rule=RULE, created_by=created_by, diff=diff_members(prev, members), notes=note)
        s.add(v)
        s.flush()
        _write_members(s, v, members)
        s.commit()
        return version_payload(v.id)


def update_members(version_id, *, add: Optional[list[dict]] = None, exclude: Optional[list[dict]] = None,
                   include: Optional[list[str]] = None, by: str = "") -> dict:
    """Draft-only edits. add: [{symbol, reason}] manual additions (must exist in
    `stocks`); exclude: [{symbol, reason}]; include: [symbol] to undo an exclusion."""
    from db.session import SessionLocal
    from db.models import ShariahUniverseVersion, Stock

    with SessionLocal() as s:
        v = s.get(ShariahUniverseVersion, version_id)
        if not v:
            raise LookupError("Universe version not found.")
        if v.status != "draft":
            raise PermissionError("Only a draft version can be edited — finalized versions are immutable.")
        members = _load_members(s, v.id)
        idx = {m["symbol"]: m for m in members}
        for a in add or []:
            sym = (a.get("symbol") or "").upper().strip()
            reason = (a.get("reason") or "").strip()
            if not sym or not reason:
                raise ValueError("Manual additions need a symbol and a reason.")
            st = s.get(Stock, sym)
            if not st:
                raise ValueError(f"{sym} is not a known PSX symbol.")
            li = [x.upper() for x in st.listed_in or []]
            idx[sym] = {"symbol": sym, "company": st.company, "sector": st.sector or "UNKNOWN",
                        "in_kse100": "KSE100" in li, "in_kmi30": "KMI30" in li, "in_kmiallshr": "KMIALLSHR" in li,
                        "origin": "manual", "excluded": False, "reason": f"{reason} (added by {by})" if by else reason}
        for e in exclude or []:
            sym = (e.get("symbol") or "").upper().strip()
            reason = (e.get("reason") or "").strip()
            if sym not in idx:
                raise ValueError(f"{sym} is not in this version.")
            if not reason:
                raise ValueError("Exclusions need a reason.")
            idx[sym]["excluded"] = True
            idx[sym]["reason"] = f"{reason} (excluded by {by})" if by else reason
        for sym in include or []:
            sym = sym.upper().strip()
            if sym in idx:
                idx[sym]["excluded"] = False
                idx[sym]["reason"] = None if idx[sym]["origin"] == "auto" else idx[sym]["reason"]
        _write_members(s, v, list(idx.values()))
        act = active_version(s)
        v.diff = diff_members(_load_members(s, act.id) if act else [], list(idx.values()))
        s.commit()
        return version_payload(v.id)


def finalize(version_id, by: str = "", notes: str = "") -> dict:
    from db.session import SessionLocal
    from db.models import ShariahUniverseVersion

    with SessionLocal() as s:
        v = s.get(ShariahUniverseVersion, version_id)
        if not v:
            raise LookupError("Universe version not found.")
        if v.status != "draft":
            raise PermissionError("Only a draft can be finalized.")
        if not v.member_count:
            raise ValueError("Cannot finalize an empty universe.")
        prev = active_version(s)
        if prev:
            prev.is_active = False
            prev.status = "archived"
            s.flush()  # release the one-active unique index before activating the new one
        v.status, v.is_active = "final", True
        v.finalized_by, v.finalized_at = by, datetime.now(timezone.utc)
        if notes:
            v.notes = notes
        s.commit()
        return version_payload(v.id)


def list_versions() -> list[dict]:
    from db.session import SessionLocal
    from db.models import ShariahUniverseVersion
    with SessionLocal() as s:
        rows = s.query(ShariahUniverseVersion).order_by(ShariahUniverseVersion.version_no.desc()).all()
        return [_version_dict(v) for v in rows]


def version_payload(version_id=None) -> Optional[dict]:
    """Full display payload: header + sector groups (numbered) + latest prices."""
    from sqlalchemy import text
    from db.session import SessionLocal
    from db.models import ShariahUniverseVersion

    with SessionLocal() as s:
        v = s.get(ShariahUniverseVersion, version_id) if version_id else active_version(s)
        if not v:
            return None
        members = _load_members(s, v.id)
        syms = [m["symbol"] for m in members]
        px = {}
        if syms:
            rows = s.execute(text(
                "SELECT DISTINCT ON (symbol) symbol, ts, close, change_pct, volume FROM stock_prices "
                "WHERE symbol = ANY(:syms) ORDER BY symbol, ts DESC"), {"syms": syms}).mappings().all()
            px = {r["symbol"]: r for r in rows}
        for m in members:
            p = px.get(m["symbol"])
            m["price"] = float(p["close"]) if p and p["close"] is not None else None
            m["change_pct"] = float(p["change_pct"]) if p and p["change_pct"] is not None else None
            m["volume"] = int(p["volume"]) if p and p["volume"] is not None else None
            m["price_date"] = p["ts"].isoformat() if p else None
        return {
            "version": _version_dict(v),
            "sectors": group_by_sector(members),
            "excluded": [m for m in members if m.get("excluded")],
            "members": sorted([m for m in members if not m.get("excluded")], key=lambda x: x["global_no"] or 0),
        }


def active_members() -> tuple[Optional[str], list[dict]]:
    """(version_id, numbered non-excluded members) of the active version."""
    p = version_payload()
    if not p:
        return None, []
    return p["version"]["id"], p["members"]


def kmi30_symbols() -> list[str]:
    """KMI-30 membership straight from PSX's LISTED IN field (replaces the stale
    hardcoded list in backend/stock_data.py)."""
    from sqlalchemy import text
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = s.execute(text("SELECT symbol FROM stocks WHERE 'KMI30' = ANY(listed_in) ORDER BY symbol")).all()
    return [r[0] for r in rows]
