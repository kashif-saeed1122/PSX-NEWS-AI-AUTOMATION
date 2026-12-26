"""
PSX Automation Dashboard — FastAPI Backend
"""
import os, sys, asyncio
from datetime import datetime
from typing import Optional

# Force UTF-8 on the server console so trace logs (which use box-drawing / arrow
# glyphs) never raise UnicodeEncodeError on a Windows cp1252 terminal.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # project root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))                  # backend/ dir

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from dotenv import load_dotenv

_BACKEND  = os.path.dirname(os.path.abspath(__file__))
_ROOT     = os.path.dirname(_BACKEND)
load_dotenv(os.path.join(_ROOT, ".env"))

from backend.auth import (
    ADMIN_PASS,
    ADMIN_USER,
    current_user,
    ensure_admin_user,
    get_user_by_email_or_phone,
    get_user_by_id,
    hash_password,
    make_token,
    require_admin,
    verify_password,
)
from db.session import SessionLocal
from db.models import User
from db import reads
from db.repository import safe

app = FastAPI(title="PSX Dashboard API", version="2.0.0")

# Allowed browser origins. Defaults to local dev; in production set
# CORS_ORIGINS to your deployed frontend URL(s), comma-separated, e.g.
#   CORS_ORIGINS=https://psx-dashboard.pages.dev,https://app.yourdomain.com
_default_origins = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", _default_origins).split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA_DIR      = os.path.join(_BACKEND, "data")

# Shariah KSE-100 universe + grounded per-stock analysis (versioned run store).
from backend.routers.shariah import router as shariah_router
app.include_router(shariah_router)


@app.on_event("startup")
def _resume_shariah_batches():
    """Re-attach watchers to Shariah batch runs submitted before a restart."""
    try:
        from agents.shariah.orchestrator import resume_batch_watchers
        ids = resume_batch_watchers()
        if ids:
            print(f"[shariah] watching {len(ids)} submitted batch run(s): {', '.join(i[:8] for i in ids)}")
    except Exception as e:  # DB down at boot must not stop the API
        print(f"[shariah] batch watcher resume skipped: {e}")


# Seed the env admin as a PRO user on first boot. Idempotent.
try:
    ensure_admin_user()
except Exception as _e:
    print(f"[auth] could not seed admin user yet (DB may be down): {_e}")

# Back-compat alias: existing endpoints use `Depends(auth)` and the User
# return value is ignored. New endpoints use `current_user` directly.
auth = current_user


# ── AUTH ──────────────────────────────────────────────────────────

@app.post("/auth/login")
def login(form: OAuth2PasswordRequestForm = Depends()):
    """Login by email OR phone (sent as `username` per OAuth2 form spec).

    The bootstrap admin (ADMIN_USERNAME from .env) also works — its
    account is auto-created in the DB on first boot.
    """
    identifier = (form.username or "").strip().lower()
    password   = form.password or ""
    if not identifier or not password:
        raise HTTPException(400, "Email/phone and password required")

    with SessionLocal() as session:
        user = get_user_by_email_or_phone(session, identifier)
        # Fall back to env-admin username if DB lookup missed
        if not user and identifier == ADMIN_USER.lower():
            user = get_user_by_email_or_phone(session, ADMIN_USER.lower())
        if not user or not verify_password(password, user.password_hash or ""):
            raise HTTPException(400, "Incorrect credentials")
        return {
            "access_token": make_token(user.id, user.email or user.name or ""),
            "token_type":   "bearer",
            "user_id":      str(user.id),
            "email":        user.email,
            "name":         user.name,
            "is_admin":     bool(user.is_admin),
        }


class SignupRequest(BaseModel):
    email:    str
    password: str
    name:     Optional[str] = None
    phone:    Optional[str] = None


@app.post("/auth/signup")
def signup(req: SignupRequest):
    """Create a new user. Returns a token immediately."""
    email = (req.email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(400, "Enter a valid email address.")
    if len(req.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters.")
    with SessionLocal() as session:
        existing = session.query(User).filter(User.email == email).first()
        if existing:
            raise HTTPException(409, "An account with this email already exists.")
        u = User(
            id=__import__("uuid").uuid4(),
            email=email,
            name=(req.name or email.split("@")[0])[:128],
            phone=(req.phone or "").strip() or None,
            password_hash=hash_password(req.password),
        )
        session.add(u)
        session.commit()
        session.refresh(u)
        return {
            "access_token": make_token(u.id, u.email),
            "token_type":   "bearer",
            "user_id":      str(u.id),
            "email":        u.email,
            "name":         u.name,
            "is_admin":     bool(u.is_admin),
        }


@app.get("/auth/me")
def me(user: User = Depends(current_user)):
    """Return the current user."""
    return {
        "user_id":  str(user.id),
        "email":    user.email,
        "name":     user.name,
        "phone":    user.phone,
        "is_admin": bool(user.is_admin),
    }


# ── ADMIN — USER MANAGEMENT ───────────────────────────────────────

@app.get("/admin/users")
def admin_list_users(admin: User = Depends(require_admin)):
    """List all users with their admin flag."""
    with SessionLocal() as session:
        users = session.query(User).order_by(User.created_at.desc()).limit(500).all()
        return {
            "users": [
                {
                    "id":         str(u.id),
                    "email":      u.email,
                    "name":       u.name,
                    "phone":      u.phone,
                    "is_admin":   bool(u.is_admin),
                    "created_at": u.created_at.isoformat() if u.created_at else None,
                }
                for u in users
            ]
        }


class SetAdminRequest(BaseModel):
    is_admin: bool


@app.post("/admin/users/{user_id}/admin")
def admin_set_admin(user_id: str, req: SetAdminRequest, admin: User = Depends(require_admin)):
    """Grant or revoke admin rights. An admin cannot revoke their own access
    (prevents locking the platform out of its last admin by accident)."""
    with SessionLocal() as session:
        u = get_user_by_id(session, user_id)
        if not u:
            raise HTTPException(404, "User not found.")
        if str(u.id) == str(admin.id) and not req.is_admin:
            raise HTTPException(409, "You can't revoke your own admin access.")
        u.is_admin = bool(req.is_admin)
        session.commit()
        return {"status": "ok", "user_id": str(u.id), "is_admin": u.is_admin}


# ── FAVORITES (reuses watchlists) ─────────────────────────────────

@app.get("/favorites")
def list_favorites(user: User = Depends(current_user)):
    from db.models import Watchlist
    with SessionLocal() as session:
        rows = (
            session.query(Watchlist)
            .filter(Watchlist.user_id == user.id)
            .order_by(Watchlist.added_at.desc())
            .all()
        )
        return {"symbols": [r.symbol for r in rows]}


@app.post("/favorites/{symbol}")
def add_favorite(symbol: str, user: User = Depends(current_user)):
    from db.models import Watchlist, Stock
    from sqlalchemy.exc import IntegrityError
    symbol = symbol.upper().strip()
    if not symbol:
        raise HTTPException(400, "Symbol required.")
    with SessionLocal() as session:
        # watchlists.symbol FKs stocks.symbol. If the stock row doesn't exist yet
        # (e.g. scraped under a slightly different key, or favorited before the
        # first scrape), create a minimal placeholder so the favorite still saves.
        if not session.get(Stock, symbol):
            session.add(Stock(symbol=symbol, company="", sector="", listed_in=[]))
            try:
                session.commit()
            except IntegrityError:
                session.rollback()   # raced with another insert — fine, it exists now
        if not session.get(Watchlist, (user.id, symbol)):
            session.add(Watchlist(user_id=user.id, symbol=symbol))
            try:
                session.commit()
            except IntegrityError:
                session.rollback()   # already favorited — idempotent
            except Exception as exc:
                session.rollback()
                raise HTTPException(500, f"Could not save favorite: {exc}")
        # Don't report success on a silent failure: confirm the row actually
        # persisted (e.g. the FK placeholder insert could have been rolled back).
        if not session.get(Watchlist, (user.id, symbol)):
            raise HTTPException(500, f"Favorite for {symbol} did not persist.")
        return {"status": "ok", "symbol": symbol}


@app.delete("/favorites/{symbol}")
def remove_favorite(symbol: str, user: User = Depends(current_user)):
    from db.models import Watchlist
    symbol = symbol.upper().strip()
    with SessionLocal() as session:
        row = session.get(Watchlist, (user.id, symbol))
        if row:
            session.delete(row)
            session.commit()
        return {"status": "ok", "symbol": symbol}


# ── DATA STATUS ───────────────────────────────────────────────────

@app.get("/data/status")
def data_status(_: str = Depends(auth)):
    """Freshness/health derived from the DB (no local files)."""
    return reads.data_status()


# ── NEWS ──────────────────────────────────────────────────────────

@app.get("/data/news")
def get_news(_: str = Depends(auth)):
    """Latest news from the DB, newest first, in the source-keyed shape the
    Newsroom page consumes."""
    return reads.news_by_source_dict()


# ── PSX DATA ──────────────────────────────────────────────────────

@app.get("/data/psx")
def get_psx(_: str = Depends(auth)):
    """Full PSX universe reconstructed from the DB (latest stored prices)."""
    data = reads.psx_portal_dict()
    if not data.get("all_stocks"):
        raise HTTPException(404, "No PSX data in the database yet — click “Fetch Live PSX” "
                                 "(or Run Pipeline → Data) to load today's official PSX market summary.")
    return data

@app.post("/data/psx/refresh")
async def refresh_psx(_: str = Depends(auth)):
    """Fetch live PSX portal data only — no AI involved."""
    try:
        import importlib
        from scrapers import fetch_and_save as fas
        importlib.reload(fas)
        fas.TIMESTAMP = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, fas.fetch_psx_portal)
        stocks = result.get("all_stocks", [])
        return {
            "success":      True,
            "stocks_count": len(stocks),
            "fetched_at":   fas.TIMESTAMP,
            "message":      f"PSX data refreshed — {len(stocks)} stocks loaded",
        }
    except Exception as e:
        raise HTTPException(500, f"PSX refresh failed: {e}")


@app.post("/data/news/refresh")
async def refresh_news_feeds(_: str = Depends(auth)):
    """Fetch the news feeds into the DB, one source at a time — no AI involved.
    A failing source is reported per source; the others still run."""
    from scrapers.news_refresh import refresh_news
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, refresh_news)


# ── LIVE MARKET ───────────────────────────────────────────────────

@app.get("/stocks/live")
def stocks_live(_: str = Depends(auth)):
    """
    Current price + change for the default watchlist, served from the DB
    (latest stored prices). Falls back to yfinance fast_info if the DB has
    nothing for the watchlist yet.
    """
    from stock_data import WATCHLIST
    out = reads.live_watchlist(WATCHLIST)
    if out:
        return {"stocks": out, "source": "db"}

    # Fallback: yfinance fast_info (only if DB has no prices yet)
    try:
        from stock_data import get_live_prices
        prices = get_live_prices(WATCHLIST)
        return {"stocks": prices, "source": "yfinance"}
    except Exception as exc:
        raise HTTPException(500, f"Live data unavailable: {exc}")


@app.get("/stocks/historical/{symbol}")
def stocks_historical(symbol: str, timeframe: str = "1M", _: str = Depends(auth)):
    """
    OHLCV + TA indicators for a symbol.
    timeframe: 1D | 1W | 1M | 3M | 1Y
    """
    symbol = symbol.upper()
    try:
        from stock_data import get_historical
        data = get_historical(symbol, timeframe)
        if "error" in data:
            raise HTTPException(404, data["error"])
        return data
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ── NCCPL / INSIDER INTELLIGENCE ─────────────────────────────────

@app.get("/data/nccpl/insiders")
def get_nccpl_insiders(_: str = Depends(auth)):
    """Latest insider transaction disclosures from the DB.

    Returns both the aggregated per-symbol signals (drives chips + AI prompt
    context) and the row-level filings (drives the Insider Transactions table).
    """
    data = reads.nccpl_insider_dict()
    has_any = (
        data["buy_signals"]
        or data["sell_signals"]
        or data["activity_signals"]
        or data["transactions"]
    )
    if not has_any:
        raise HTTPException(404, "Insider data not found — run the pipeline or click Refresh")
    return data


@app.post("/data/nccpl/refresh")
async def refresh_nccpl_insiders(_: str = Depends(auth)):
    """Re-run nccpl_scraper to fetch fresh insider disclosures from PSX announcements."""
    loop = asyncio.get_event_loop()
    try:
        from scrapers.nccpl_scraper import fetch_insider_transactions
        from db.repository import save_nccpl_signals, save_insider_transactions
        result = await loop.run_in_executor(None, lambda: fetch_insider_transactions(days_back=7))
        safe(save_nccpl_signals, result, {})
        safe(save_insider_transactions, result)
        return {
            "success":          True,
            "total_found":      result.get("total_found", 0),
            "transactions":     len(result.get("transactions", [])),
            "buy_signals":      len(result.get("buy_signals", [])),
            "sell_signals":     len(result.get("sell_signals", [])),
            "activity_signals": len(result.get("activity_signals", [])),
            "fetched_at":       result.get("fetched_at"),
            "ocr_enabled":      result.get("ocr_enabled", False),
        }
    except Exception as e:
        raise HTTPException(500, f"NCCPL refresh failed: {e}")


@app.get("/data/nccpl/short-sell")
async def get_short_sell(date: str = Query(None), _: str = Depends(auth)):
    """Fetch PSX Short Sell Volume PDF for date (YYYY-MM-DD). Defaults to today."""
    loop = asyncio.get_event_loop()
    try:
        from scrapers.nccpl_scraper import fetch_short_sell
        result = await loop.run_in_executor(None, lambda: fetch_short_sell(date))
        return result
    except Exception as e:
        raise HTTPException(500, f"Short sell fetch failed: {e}")


@app.get("/data/nccpl/block-trades")
async def get_block_trades(date: str = Query(None), _: str = Depends(auth)):
    """Fetch PSX OMTS block trades CSV for date (YYYY-MM-DD). Defaults to today."""
    loop = asyncio.get_event_loop()
    try:
        from scrapers.nccpl_scraper import fetch_omts
        result = await loop.run_in_executor(None, lambda: fetch_omts(date))
        return result
    except Exception as e:
        raise HTTPException(500, f"OMTS fetch failed: {e}")


@app.get("/data/nccpl/futures-oi")
async def get_futures_oi(date: str = Query(None), _: str = Depends(auth)):
    """Fetch PSX Futures Open Interest XLS for date (YYYY-MM-DD). Defaults to today."""
    loop = asyncio.get_event_loop()
    try:
        from scrapers.nccpl_scraper import fetch_futures_oi
        result = await loop.run_in_executor(None, lambda: fetch_futures_oi(date))
        return result
    except Exception as e:
        raise HTTPException(500, f"Futures OI fetch failed: {e}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)

