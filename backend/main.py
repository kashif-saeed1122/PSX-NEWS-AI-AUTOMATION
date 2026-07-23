"""
PSX Automation Dashboard — FastAPI Backend
"""
import os, sys, json, asyncio
from datetime import datetime, timedelta, timezone
from typing import List, Optional

# Force UTF-8 on the server console so trace logs (which use box-drawing / arrow
# glyphs) never raise UnicodeEncodeError on a Windows cp1252 terminal.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # project root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))                  # backend/ dir

from fastapi import FastAPI, Depends, HTTPException, Query, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv

_BACKEND  = os.path.dirname(os.path.abspath(__file__))
_ROOT     = os.path.dirname(_BACKEND)
load_dotenv(os.path.join(_ROOT, ".env"))

from backend.auth import (
    ADMIN_PASS,
    ADMIN_USER,
    TIERS,
    current_user,
    ensure_admin_user,
    get_user_by_email_or_phone,
    get_user_by_id,
    hash_password,
    make_token,
    require_admin,
    require_best_picks,
    require_tier,
    verify_password,
)
from db.session import SessionLocal
from db.models import Payment, Subscription, User
from db import reads
from db.repository import safe, save_posts
from backend import llm
from backend import screener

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
POSTS_DIR     = os.path.join(_ROOT, "posts")
_pipeline_lock = False


def _alog(msg: str = ""):
    """Print an analysis trace line straight to the server terminal (flushed),
    so the user can watch exactly what fed each stock's AI verdict. Defensive
    against console encodings that can't represent every glyph."""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"), flush=True)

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
    account is auto-created in the DB as a PRO user.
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
            "access_token": make_token(user.id, user.email or user.name or "", user.tier),
            "token_type":   "bearer",
            "user_id":      str(user.id),
            "email":        user.email,
            "name":         user.name,
            "tier":         user.tier,
            "is_admin":     bool(user.is_admin),
        }


class SignupRequest(BaseModel):
    email:    str
    password: str
    name:     Optional[str] = None
    phone:    Optional[str] = None


@app.post("/auth/signup")
def signup(req: SignupRequest):
    """Create a new user (defaults to FREE tier). Returns a token immediately."""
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
            tier="free",
            password_hash=hash_password(req.password),
        )
        session.add(u)
        session.commit()
        session.refresh(u)
        return {
            "access_token": make_token(u.id, u.email, u.tier),
            "token_type":   "bearer",
            "user_id":      str(u.id),
            "email":        u.email,
            "name":         u.name,
            "tier":         u.tier,
            "is_admin":     bool(u.is_admin),
        }


@app.get("/auth/me")
def me(user: User = Depends(current_user)):
    """Return the current user with their active subscription."""
    with SessionLocal() as session:
        sub = (
            session.query(Subscription)
            .filter(Subscription.user_id == user.id, Subscription.status == "active")
            .order_by(Subscription.expires_at.desc())
            .first()
        )
    return {
        "user_id":  str(user.id),
        "email":    user.email,
        "name":     user.name,
        "phone":    user.phone,
        "tier":     user.tier,
        "is_admin": bool(user.is_admin),
        "can_view_best_picks": bool(getattr(user, "can_view_best_picks", False)),
        "usage":       llm.usage_summary(user),
        "daily_usage": llm.daily_usage(user),
        "subscription": {
            "tier":       sub.tier,
            "status":     sub.status,
            "started_at": sub.started_at.isoformat() if sub.started_at else None,
            "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        } if sub else None,
    }


# ── SUBSCRIPTIONS + PAYMENTS ──────────────────────────────────────

@app.get("/subscriptions/tiers")
def list_tiers():
    """Public — anyone (even logged-out) can see the price ladder."""
    return {"tiers": TIERS}


@app.get("/subscriptions/me")
def my_subscription(user: User = Depends(current_user)):
    with SessionLocal() as session:
        sub = (
            session.query(Subscription)
            .filter(Subscription.user_id == user.id)
            .order_by(Subscription.expires_at.desc())
            .first()
        )
    if not sub:
        return {"tier": user.tier, "status": "none", "subscription": None}
    return {
        "tier":   user.tier,
        "status": sub.status,
        "subscription": {
            "id":         str(sub.id),
            "tier":       sub.tier,
            "status":     sub.status,
            "started_at": sub.started_at.isoformat() if sub.started_at else None,
            "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        },
    }


@app.post("/subscriptions/start-trial")
def start_trial(user: User = Depends(current_user)):
    """Give the user a 7-day PRO trial. One-shot per user."""
    with SessionLocal() as session:
        already = session.query(Subscription).filter(Subscription.user_id == user.id).first()
        if already:
            raise HTTPException(409, "You've already used a trial or have an active subscription.")
        now = datetime.now(timezone.utc)
        sub = Subscription(
            user_id=user.id,
            tier="pro",
            started_at=now,
            expires_at=now + timedelta(days=7),
            status="active",
        )
        u = session.query(User).filter(User.id == user.id).first()
        u.tier = "pro"
        session.add(sub)
        session.commit()
        session.refresh(sub)
        return {
            "tier":       u.tier,
            "trial":      True,
            "expires_at": sub.expires_at.isoformat(),
            "message":    "7-day PRO trial activated. Upgrade to keep access.",
        }


class InitiatePaymentRequest(BaseModel):
    tier:   str            # 'basic' | 'pro'
    method: str            # 'jazzcash' | 'easypaisa' | 'bank' | 'card'
    months: int = 1


@app.post("/payments/initiate")
def initiate_payment(req: InitiatePaymentRequest, user: User = Depends(current_user)):
    """Create a pending payment row. The user gets instructions to pay manually
    (mobile-wallet / bank transfer); an admin then confirms via /payments/confirm."""
    tier_info = next((t for t in TIERS if t["id"] == req.tier.lower()), None)
    if not tier_info or tier_info["price_pkr"] == 0:
        raise HTTPException(400, "Invalid paid tier.")
    if req.months < 1 or req.months > 12:
        raise HTTPException(400, "months must be between 1 and 12.")
    if req.method.lower() not in ("jazzcash", "easypaisa", "bank", "card"):
        raise HTTPException(400, "Invalid payment method.")

    amount = tier_info["price_pkr"] * req.months
    txn_ref = f"PSX-{user.id.hex[:8]}-{int(datetime.now().timestamp())}"
    with SessionLocal() as session:
        p = Payment(
            id=__import__("uuid").uuid4(),
            user_id=user.id,
            amount_pkr=amount,
            method=req.method.lower(),
            txn_ref=txn_ref,
            status="pending",
        )
        session.add(p)
        session.commit()
        session.refresh(p)

    # Wallet numbers come from .env so they're not hardcoded.
    jazzcash  = os.getenv("ADMIN_JAZZCASH_NUMBER",  "").strip()
    easypaisa = os.getenv("ADMIN_EASYPAISA_NUMBER", "").strip()
    bank      = os.getenv("ADMIN_BANK_DETAILS",     "").strip()
    instructions = {
        "jazzcash":  f"Send Rs {amount:,} to JazzCash {jazzcash or '(not configured)'} — write reference: {txn_ref}",
        "easypaisa": f"Send Rs {amount:,} to EasyPaisa {easypaisa or '(not configured)'} — write reference: {txn_ref}",
        "bank":      f"Bank transfer Rs {amount:,} to {bank or '(not configured)'} — write reference: {txn_ref}",
        "card":      "Card processing not enabled yet — use mobile wallet or bank.",
    }
    return {
        "payment_id":   str(p.id),
        "txn_ref":      txn_ref,
        "amount_pkr":   amount,
        "tier":         req.tier,
        "months":       req.months,
        "method":       req.method,
        "wallet": {
            "jazzcash":  jazzcash,
            "easypaisa": easypaisa,
            "bank":      bank,
        },
        "instructions": instructions.get(req.method.lower(), ""),
        "status":       "pending",
    }


@app.get("/payments/pending")
def list_pending_payments(admin: User = Depends(require_admin)):
    """Admin view — list pending payments from OTHER users. Self-payments are
    excluded so admins don't sit and confirm their own invoices."""
    with SessionLocal() as session:
        rows = (
            session.query(Payment, User)
            .join(User, Payment.user_id == User.id)
            .filter(Payment.status == "pending")
            .filter(Payment.user_id != admin.id)         # never your own payments
            .order_by(Payment.txn_ref.desc())
            .limit(100)
            .all()
        )
        return {
            "pending": [
                {
                    "payment_id": str(p.id),
                    "txn_ref":    p.txn_ref,
                    "amount_pkr": p.amount_pkr,
                    "method":     p.method,
                    "user": {
                        "id":    str(u.id),
                        "email": u.email,
                        "name":  u.name,
                        "phone": u.phone,
                        "tier":  u.tier,
                    },
                }
                for p, u in rows
            ]
        }


@app.post("/payments/cancel/{payment_id}")
def cancel_payment(payment_id: str, user: User = Depends(current_user)):
    """Cancel a pending payment. Users can only cancel their own."""
    with SessionLocal() as session:
        p = session.query(Payment).filter(Payment.id == payment_id).first()
        if not p:
            raise HTTPException(404, "Payment not found.")
        if str(p.user_id) != str(user.id):
            raise HTTPException(403, "You can only cancel your own payments.")
        if p.status != "pending":
            raise HTTPException(409, f"Payment is already {p.status}; can't cancel.")
        p.status = "cancelled"
        session.commit()
        return {"status": "cancelled", "payment_id": str(p.id), "txn_ref": p.txn_ref}


@app.get("/payments/me")
def my_payments(user: User = Depends(current_user)):
    """User view — their own payment history (most recent first)."""
    with SessionLocal() as session:
        rows = (
            session.query(Payment)
            .filter(Payment.user_id == user.id)
            .order_by(Payment.txn_ref.desc())
            .limit(20)
            .all()
        )
        return {
            "payments": [
                {
                    "payment_id": str(p.id),
                    "txn_ref":    p.txn_ref,
                    "amount_pkr": p.amount_pkr,
                    "method":     p.method,
                    "status":     p.status,
                    "paid_at":    p.paid_at.isoformat() if p.paid_at else None,
                }
                for p in rows
            ]
        }


class ConfirmPaymentRequest(BaseModel):
    txn_ref: str
    tier:    str
    months:  int = 1


@app.post("/payments/confirm")
def confirm_payment(req: ConfirmPaymentRequest, admin: User = Depends(require_admin)):
    """Admin endpoint — mark a pending payment confirmed and activate
    the user's subscription. In production this becomes a webhook handler."""
    with SessionLocal() as session:
        p = session.query(Payment).filter(Payment.txn_ref == req.txn_ref).first()
        if not p:
            raise HTTPException(404, "Payment not found.")
        if p.status == "confirmed":
            raise HTTPException(409, "Payment already confirmed.")
        p.status  = "confirmed"
        p.paid_at = datetime.now(timezone.utc)

        # Activate / extend the user's subscription.
        u = session.query(User).filter(User.id == p.user_id).first()
        if not u:
            raise HTTPException(404, "User not found.")
        u.tier = req.tier.lower()

        now = datetime.now(timezone.utc)
        existing = (
            session.query(Subscription)
            .filter(Subscription.user_id == u.id, Subscription.status == "active")
            .order_by(Subscription.expires_at.desc())
            .first()
        )
        if existing and existing.expires_at and existing.expires_at > now:
            existing.expires_at = existing.expires_at + timedelta(days=30 * req.months)
            existing.tier = req.tier.lower()
        else:
            session.add(Subscription(
                user_id=u.id,
                tier=req.tier.lower(),
                started_at=now,
                expires_at=now + timedelta(days=30 * req.months),
                status="active",
            ))
        session.commit()
        return {"status": "confirmed", "tier": u.tier, "user_id": str(u.id)}


# ── ADMIN — USER MANAGEMENT ───────────────────────────────────────

@app.get("/admin/users")
def admin_list_users(admin: User = Depends(require_admin)):
    """List all users with their tier, admin flag, and active subscription."""
    with SessionLocal() as session:
        users = session.query(User).order_by(User.created_at.desc()).limit(500).all()
        # Active subscription per user (most recent active)
        subs = (
            session.query(Subscription)
            .filter(Subscription.status == "active")
            .order_by(Subscription.expires_at.desc())
            .all()
        )
        sub_by_user = {}
        for s in subs:
            sub_by_user.setdefault(str(s.user_id), s)
        return {
            "users": [
                {
                    "id":           str(u.id),
                    "email":        u.email,
                    "name":         u.name,
                    "phone":        u.phone,
                    "tier":         u.tier,
                    "is_admin":     bool(u.is_admin),
                    "can_view_best_picks": bool(getattr(u, "can_view_best_picks", False)),
                    "llm_provider": u.llm_provider,
                    "llm_model":    u.llm_model,
                    "usage":        llm.usage_counts(u.id),
                    "created_at":   u.created_at.isoformat() if u.created_at else None,
                    "expires_at":   (sub_by_user.get(str(u.id)).expires_at.isoformat()
                                     if sub_by_user.get(str(u.id)) and sub_by_user[str(u.id)].expires_at else None),
                }
                for u in users
            ]
        }


class SetTierRequest(BaseModel):
    tier: str   # free | basic | pro


@app.post("/admin/users/{user_id}/tier")
def admin_set_tier(user_id: str, req: SetTierRequest, admin: User = Depends(require_admin)):
    """Manually override a user's tier (e.g. comp, refund, support fix)."""
    tier = (req.tier or "").lower()
    if tier not in ("free", "basic", "pro"):
        raise HTTPException(400, "tier must be free | basic | pro")
    with SessionLocal() as session:
        u = get_user_by_id(session, user_id)
        if not u:
            raise HTTPException(404, "User not found.")
        u.tier = tier
        session.commit()
        return {"status": "ok", "user_id": str(u.id), "tier": u.tier}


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


# ── ADMIN — LLM CONFIG ────────────────────────────────────────────

@app.get("/admin/llm")
def admin_get_llm(admin: User = Depends(require_admin)):
    """Catalog of providers/models + the current global default + rate caps."""
    return {
        "catalog": llm.PROVIDER_MODELS,
        "default": llm.get_default(),
        "caps":    llm.get_caps(),
    }


class SetLlmDefaultRequest(BaseModel):
    provider: str
    model:    str
    deep:     Optional[int] = None   # optional cap updates
    selected: Optional[int] = None


@app.post("/admin/llm")
def admin_set_llm(req: SetLlmDefaultRequest, admin: User = Depends(require_admin)):
    """Set the global default provider/model and (optionally) the monthly caps."""
    default = llm.set_default(req.provider, req.model)
    caps = llm.get_caps()
    if req.deep is not None or req.selected is not None:
        caps = llm.set_caps(
            deep=req.deep if req.deep is not None else caps["deep"],
            selected=req.selected if req.selected is not None else caps["selected"],
        )
    return {"status": "ok", "default": default, "caps": caps}


class SetUserLlmRequest(BaseModel):
    provider: Optional[str] = None   # null/empty clears the override (use default)
    model:    Optional[str] = None


@app.post("/admin/users/{user_id}/llm")
def admin_set_user_llm(user_id: str, req: SetUserLlmRequest, admin: User = Depends(require_admin)):
    """Set or clear a per-user LLM override. Empty provider+model = use default."""
    provider = (req.provider or "").lower() or None
    model    = req.model or None
    if provider or model:
        if not (provider and model) or not llm.is_valid_model(provider, model):
            raise HTTPException(400, "Provide a valid provider + model, or clear both.")
    with SessionLocal() as session:
        u = get_user_by_id(session, user_id)
        if not u:
            raise HTTPException(404, "User not found.")
        u.llm_provider = provider
        u.llm_model    = model
        session.commit()
        return {"status": "ok", "user_id": str(u.id), "llm_provider": provider, "llm_model": model}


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


# ── PER-STOCK RUN CONFIG ──────────────────────────────────────────

class StockConfigBody(BaseModel):
    candle_months:        Optional[int]  = 3       # 1 | 3 | 6 | 12
    include_nccpl:        Optional[bool] = True
    include_sector_peers: Optional[bool] = True
    news_sources:         Optional[List[str]] = None


def _norm_months(m) -> int:
    return m if m in (1, 3, 6, 12) else 3


@app.get("/stocks/{symbol}/config")
def get_stock_config(symbol: str, user: User = Depends(current_user)):
    """A user's saved evaluation prefs for a stock (pre-fills the config drawer)."""
    from db.models import StockRunConfig
    sym = symbol.upper().strip()
    with SessionLocal() as session:
        row = session.get(StockRunConfig, (user.id, sym))
    if not row:
        return {"symbol": sym, "candle_months": 3, "include_nccpl": True,
                "include_sector_peers": True, "news_sources": [], "saved": False}
    return {
        "symbol": sym, "candle_months": row.candle_months,
        "include_nccpl": row.include_nccpl, "include_sector_peers": row.include_sector_peers,
        "news_sources": row.news_sources or [], "saved": True,
    }


@app.put("/stocks/{symbol}/config")
def put_stock_config(symbol: str, body: StockConfigBody, user: User = Depends(current_user)):
    from db.models import StockRunConfig, Stock
    sym = symbol.upper().strip()
    if not sym:
        raise HTTPException(400, "Symbol required.")
    months = _norm_months(body.candle_months)
    with SessionLocal() as session:
        if not session.get(Stock, sym):
            session.add(Stock(symbol=sym, company="", sector="", listed_in=[]))
            try:
                session.commit()
            except Exception:
                session.rollback()
        row = session.get(StockRunConfig, (user.id, sym))
        if row:
            row.candle_months        = months
            row.include_nccpl        = bool(body.include_nccpl)
            row.include_sector_peers = bool(body.include_sector_peers)
            row.news_sources         = body.news_sources or []
        else:
            session.add(StockRunConfig(
                user_id=user.id, symbol=sym, candle_months=months,
                include_nccpl=bool(body.include_nccpl),
                include_sector_peers=bool(body.include_sector_peers),
                news_sources=body.news_sources or [],
            ))
        session.commit()
    return {"status": "ok", "symbol": sym, "candle_months": months}


@app.get("/stocks/{symbol}/news-options")
def stock_news_options(symbol: str, company: str = Query(""), days: int = Query(7),
                       user: User = Depends(current_user)):
    """Already-fetched articles relevant to a stock, WITH ids, so the user can
    hand-pick which news a selected-run should consider for this symbol."""
    sym = symbol.upper().strip()
    arts = reads.news_for_symbol(sym, company, days=max(1, min(30, days)))
    return {"symbol": sym, "articles": arts, "total": len(arts)}


# ── SELECTED-STOCKS EVALUATION RUN (≤20) + DRAFT POSTS ────────────

SELECTED_POST_SYSTEM = """You are an expert financial content writer for Pakistan Stock Exchange (PSX) audiences.
You are given a set of already-analysed per-stock trading verdicts. Turn them into ready-to-publish posts for four channels.

Rules:
- Use ONLY the numbers/verdicts provided — never invent prices, targets or tickers.
- Confident, plain-language, PKR currency. Always end each post with a one-line risk disclaimer.
- Return ONLY valid JSON with exactly these keys: facebook, free_whatsapp, paid_whatsapp, comprehensive.

Channel briefs:
- facebook: public teaser. NO specific tickers or prices. Sector hints + sentiment + a CTA to join the WhatsApp channel.
- free_whatsapp: the top 2-3 BUY ideas, entry zone only (no targets / stop-loss).
- paid_whatsapp: every BUY/AVOID with entry range, target, stop-loss, confidence and a one-line rationale.
- comprehensive: long-form rundown of every verdict with the reasoning."""


def _compose_selected_posts(verdicts: list[dict], provider: str, model: str) -> dict:
    """Compose the 4 channel drafts from COMPACT verdicts only (never raw candles
    or full news) — this is the context-length safeguard for ≤20-stock runs."""
    import json as _json
    lines = []
    for v in verdicts:
        p = v.get("prediction") or {}
        compact = {k: p.get(k) for k in (
            "signal", "confidence", "entry_low", "entry_high", "target1", "target2",
            "stop_loss", "holding_period", "thesis", "summary", "reason", "risk",
        ) if p.get(k) is not None}
        lines.append(f"{v.get('symbol')} [{v.get('sector','')}]: {_json.dumps(compact, ensure_ascii=False)}")
    user_prompt = "VERDICTS:\n" + "\n".join(lines) + "\n\nWrite the four channel posts now as JSON."
    bundle: dict = {}
    try:
        bundle, _tok = llm.complete_json(provider, model, SELECTED_POST_SYSTEM, user_prompt,
                                         temperature=0.5, max_tokens=2200)
    except Exception as exc:
        bundle = {"error": str(exc)}
    for k in ("facebook", "free_whatsapp", "paid_whatsapp", "comprehensive"):
        bundle.setdefault(k, "")
    return bundle


class SelectedStockCfg(BaseModel):
    symbol:               str
    candle_months:        Optional[int]  = 3
    include_nccpl:        Optional[bool] = True
    include_sector_peers: Optional[bool] = True
    article_ids:          Optional[List[int]] = None   # hand-picked news; None/empty = auto-match


class SelectedRunRequest(BaseModel):
    stocks:      List[SelectedStockCfg]
    save_config: Optional[bool] = True   # persist per-stock prefs for next time


@app.post("/runs/selected")
async def run_selected(req: SelectedRunRequest, user: User = Depends(require_tier("pro"))):
    """Evaluate up to 20 user-selected stocks (one bounded LLM call each, in
    parallel) using existing DB data, then compose draft channel posts from the
    compact verdicts. Nothing is published — drafts are saved for review."""
    if not req.stocks:
        raise HTTPException(400, "Select at least one stock.")
    if len(req.stocks) > 20:
        raise HTTPException(400, "A selected run is limited to 20 stocks per run.")
    llm.enforce_and_count(user, "selected")   # monthly 'selected' quota (one per run)
    provider, model = llm.resolve_llm(user)
    loop = asyncio.get_event_loop()

    # Dedupe + normalise per-stock config.
    from db.models import StockRunConfig, SelectedRun, Stock
    seen: set = set()
    stocks: list = []
    for sc in req.stocks:
        sym = (sc.symbol or "").upper().strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        stocks.append((sym, sc))
    symbols = [s for s, _ in stocks]
    if not symbols:
        raise HTTPException(400, "No valid symbols.")

    all_recent_news = reads.recent_news_flat(days=2)
    psx_data: dict = {}
    try:
        psx_data = reads.psx_portal_dict()
    except Exception:
        pass

    # Persist per-stock prefs + build the run config snapshot.
    config_snapshot: dict = {}
    with SessionLocal() as session:
        for sym, sc in stocks:
            months = _norm_months(sc.candle_months)
            config_snapshot[sym] = {
                "candle_months":        months,
                "include_nccpl":        bool(sc.include_nccpl),
                "include_sector_peers": bool(sc.include_sector_peers),
                "article_ids":          [int(i) for i in (sc.article_ids or []) if str(i).isdigit()],
            }
            if req.save_config:
                if not session.get(Stock, sym):
                    session.add(Stock(symbol=sym, company="", sector="", listed_in=[]))
                    try:
                        session.commit()
                    except Exception:
                        session.rollback()
                row = session.get(StockRunConfig, (user.id, sym))
                if row:
                    row.candle_months        = months
                    row.include_nccpl        = bool(sc.include_nccpl)
                    row.include_sector_peers = bool(sc.include_sector_peers)
                else:
                    session.add(StockRunConfig(
                        user_id=user.id, symbol=sym, candle_months=months,
                        include_nccpl=bool(sc.include_nccpl),
                        include_sector_peers=bool(sc.include_sector_peers),
                    ))
        if req.save_config:
            try:
                session.commit()
            except Exception:
                session.rollback()

        run = SelectedRun(user_id=user.id, symbols=symbols, config=config_snapshot, status="running")
        session.add(run)
        session.commit()
        session.refresh(run)
        run_uuid = run.id

    # Resolve hand-picked articles per symbol → cfg for the evaluation engine.
    cfgs: dict = {}
    for sym in symbols:
        snap = config_snapshot[sym]
        picked = reads.articles_by_ids(snap["article_ids"]) if snap["article_ids"] else None
        cfgs[sym] = {
            "candle_months":        snap["candle_months"],
            "include_nccpl":        snap["include_nccpl"],
            "include_sector_peers": snap["include_sector_peers"],
            "picked_articles":      picked,
        }

    _alog("")
    _alog("#" * 72)
    _alog(f"# SELECTED RUN — {len(symbols)} stock(s): {', '.join(symbols)}  (user={user.email})")
    _alog("#" * 72)

    # One bounded LLM call per stock, in parallel (context stays per-stock).
    results = await asyncio.gather(*[
        _analyze_one_deep(sym, all_recent_news, psx_data, provider, model, loop, cfg=cfgs[sym])
        for sym in symbols
    ])

    verdicts: dict = {}
    ok_list: list = []
    for r in results:
        sym = r.get("symbol")
        sector = ((r.get("context") or {}).get("info") or {}).get("sector", "")
        verdicts[sym] = {
            "symbol":     sym,
            "prediction": r.get("prediction"),
            "sector":     sector,
            "error":      r.get("error"),
        }
        if "prediction" in r:
            ok_list.append({"symbol": sym, "prediction": r["prediction"], "sector": sector})

    drafts = _compose_selected_posts(ok_list, provider, model) if ok_list else {}

    with SessionLocal() as session:
        run = session.get(SelectedRun, run_uuid)
        if run:
            run.verdicts = verdicts
            run.drafts   = drafts
            run.status   = "ok" if ok_list else "error"
            run.error    = None if ok_list else "All stock evaluations failed."
            session.commit()

    _alog(f"# SELECTED RUN DONE — {len(ok_list)} ok, {len(symbols) - len(ok_list)} errored")
    return {
        "run_id":   str(run_uuid),
        "verdicts": [verdicts[s] for s in symbols],
        "drafts":   drafts,
        "ok":       len(ok_list),
        "errored":  len(symbols) - len(ok_list),
    }


@app.get("/runs/selected/{run_id}")
def get_selected_run(run_id: str, user: User = Depends(current_user)):
    import uuid as _uuid
    from db.models import SelectedRun
    try:
        rid = _uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(400, "Bad run id.")
    with SessionLocal() as session:
        run = session.get(SelectedRun, rid)
        if not run or run.user_id != user.id:
            raise HTTPException(404, "Run not found.")
        return {
            "run_id":   str(run.id),
            "run_at":   run.run_at.isoformat() if run.run_at else "",
            "symbols":  run.symbols or [],
            "config":   run.config or {},
            "verdicts": list((run.verdicts or {}).values()),
            "drafts":   run.drafts or {},
            "status":   run.status,
            "error":    run.error,
        }


class PublishDraftRequest(BaseModel):
    channels: Optional[List[str]] = None   # None = all four


@app.post("/runs/selected/{run_id}/publish")
def publish_selected_drafts(run_id: str, req: PublishDraftRequest, user: User = Depends(require_tier("pro"))):
    """Promote selected-run draft posts into the published `posts` table (what the
    Distribution page renders). Sending to FB/WhatsApp is handled separately."""
    import uuid as _uuid
    from db.models import SelectedRun
    try:
        rid = _uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(400, "Bad run id.")
    allowed = {"facebook", "free_whatsapp", "paid_whatsapp", "comprehensive"}
    with SessionLocal() as session:
        run = session.get(SelectedRun, rid)
        if not run or run.user_id != user.id:
            raise HTTPException(404, "Run not found.")
        drafts = run.drafts or {}
    channels = [c for c in (req.channels or list(allowed)) if c in allowed]
    to_publish = {c: drafts.get(c, "") for c in channels if drafts.get(c)}
    if not to_publish:
        raise HTTPException(400, "No draft content to publish for the requested channels.")
    n = save_posts(to_publish, report_id=None)
    return {"status": "ok", "published": list(to_publish.keys()), "rows": n}


# ── BEST-STOCKS SCREENER (admin-only, grantable) ──────────────────

@app.get("/best-picks")
def best_picks(top_n: int = Query(15), user: User = Depends(require_best_picks)):
    """Composite-ranked best stocks to invest — Conventional + Shariah lists with
    a per-factor breakdown and a sector-concentration flag. Admin-only (or granted)."""
    try:
        return screener.screen(top_n=max(1, min(50, top_n)))
    except Exception as exc:
        raise HTTPException(500, f"Screener failed: {exc}")


class SetBestPicksRequest(BaseModel):
    enabled: bool


@app.post("/admin/users/{user_id}/best-picks")
def admin_set_best_picks(user_id: str, req: SetBestPicksRequest, admin: User = Depends(require_admin)):
    """Grant or revoke a user's access to the best-stocks screener."""
    with SessionLocal() as session:
        u = get_user_by_id(session, user_id)
        if not u:
            raise HTTPException(404, "User not found.")
        u.can_view_best_picks = bool(req.enabled)
        session.commit()
        return {"status": "ok", "user_id": str(u.id), "can_view_best_picks": u.can_view_best_picks}


# ── DATA STATUS ───────────────────────────────────────────────────

def _file_meta(path: str) -> dict:
    if not os.path.exists(path):
        return {"exists": False}
    mtime  = os.path.getmtime(path)
    age_h  = (datetime.now().timestamp() - mtime) / 3600
    return {
        "exists":        True,
        "last_modified": datetime.fromtimestamp(mtime).isoformat(),
        "size_kb":       round(os.path.getsize(path) / 1024, 1),
        "age_hours":     round(age_h, 1),
        "stale":         age_h > 6,
    }

@app.get("/data/status")
def data_status(_: str = Depends(auth)):
    """Freshness/health derived from the DB (no local files)."""
    out = reads.data_status()
    out["pipeline_running"] = _pipeline_lock
    return out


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
        raise HTTPException(404, "PSX data not found — run the pipeline first")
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


# ── REPORTS ───────────────────────────────────────────────────────

@app.get("/data/report")
def get_report(_: User = Depends(require_tier("basic"))):
    payload = reads.latest_report_payload()
    if not payload:
        raise HTTPException(404, "No reports found — run the pipeline first")
    return payload

@app.get("/data/reports/history")
def reports_history(_: User = Depends(require_tier("basic"))):
    return reads.reports_history()


# ── POSTS ─────────────────────────────────────────────────────────

@app.get("/data/posts")
def get_posts(_: User = Depends(require_tier("basic"))):
    posts = reads.latest_posts_dict()
    if not any(posts.values()):
        raise HTTPException(404, "No posts found — run the pipeline first")
    return posts


# ── CUSTOM ANALYSIS ───────────────────────────────────────────────

class ArticleIn(BaseModel):
    source:  str
    title:   str
    summary: Optional[str] = ""
    date:    Optional[str] = ""
    link:    Optional[str] = ""

class CustomAnalysisRequest(BaseModel):
    articles:         List[ArticleIn]
    analysis_date:    str                  # YYYY-MM-DD
    selected_symbols: Optional[List[str]] = None

@app.post("/analysis/custom")
async def custom_analysis(req: CustomAnalysisRequest, user: User = Depends(require_tier("pro"))):
    """
    Run AI analysis on user-selected articles and optionally focus on specific stocks.
    Returns news_briefing + trading_report + all 4 post formats.
    Counts as one 'selected' analysis use against the caller's monthly quota.
    """
    llm.enforce_and_count(user, "selected")
    provider, model = llm.resolve_llm(user)
    loop = asyncio.get_event_loop()

    # ── Build article list with date-window weighting ─────────────
    articles = []
    try:
        analysis_dt = datetime.fromisoformat(req.analysis_date)
    except ValueError:
        analysis_dt = datetime.now()

    primary_cutoff   = analysis_dt - timedelta(days=2)   # last 2 days = PRIMARY
    secondary_cutoff = analysis_dt - timedelta(days=5)   # up to 5 days = SECONDARY

    for a in req.articles:
        weight = "SECONDARY"
        try:
            from email.utils import parsedate_to_datetime
            try:
                pub = parsedate_to_datetime(a.date)
            except Exception:
                pub = datetime.fromisoformat(a.date.replace("Z", "+00:00")) if a.date else None

            if pub:
                pub_naive = pub.replace(tzinfo=None) if pub.tzinfo else pub
                if pub_naive >= primary_cutoff:
                    weight = "PRIMARY"
                elif pub_naive < secondary_cutoff:
                    weight = "IGNORE"
        except Exception:
            weight = "SECONDARY"

        if weight != "IGNORE":
            articles.append({
                "source":  f"[{weight}] {a.source}",
                "title":   a.title,
                "summary": a.summary or "",
                "date":    a.date or "",
                "link":    a.link or "",
            })

    if not articles:
        raise HTTPException(400, "No articles passed the date filter. Try relaxing the date range.")

    # ── Run News Agent on custom articles ─────────────────────────
    from legacy_agents.news_agent import SYSTEM_PROMPT as NEWS_SYS_PROMPT

    today_str = req.analysis_date

    news_prompt_lines = [
        f"Analysis date: {today_str}",
        f"Total selected articles: {len(articles)}",
        f"NOTE: Articles marked [PRIMARY] are from the last 2 days — weight these HEAVILY.",
        f"Articles marked [SECONDARY] are older — use only as background context.",
        "=" * 60,
    ]
    for i, a in enumerate(articles, 1):
        news_prompt_lines.append(f"\n--- Article {i} ---")
        news_prompt_lines.append(f"Source : {a['source']}")
        if a["date"]: news_prompt_lines.append(f"Date   : {a['date']}")
        news_prompt_lines.append(f"Title  : {a['title']}")
        if a["summary"]: news_prompt_lines.append(f"Detail : {a['summary']}")
    news_prompt_lines.append("\n" + "=" * 60)
    news_prompt_lines.append("Now produce the full structured JSON briefing.")

    news_prompt = "\n".join(news_prompt_lines)

    def _call_news_agent():
        briefing, tokens = llm.complete_json(
            provider, model, NEWS_SYS_PROMPT, news_prompt,
            temperature=0.2, max_tokens=3500,
        )
        briefing["_meta"] = {
            "articles_analyzed": len(articles),
            "tokens_used":       tokens,
            "generated_at":      datetime.now().isoformat(),
            "analysis_date":     today_str,
            "custom":            True,
        }
        return briefing

    news_briefing = await loop.run_in_executor(None, _call_news_agent)

    # ── Run Trading Agent with optional symbol focus ───────────────
    from legacy_agents.trading_agent import run_trading_analysis, SYSTEM_PROMPT as TRADE_SYS_PROMPT

    focus_note = ""
    if req.selected_symbols:
        syms = ", ".join(req.selected_symbols)
        focus_note = (
            f"\n\nUSER FOCUS: The user specifically wants analysis on these symbols: {syms}. "
            f"Prioritize these in your picks where fundamentals support it. "
            f"If a symbol doesn't have sufficient data or news support, say so honestly."
        )

    def _call_trading_agent():
        return run_trading_analysis(
            news_briefing,
            save_history=False,
            extra_system_note=focus_note,
        )

    try:
        report = await loop.run_in_executor(None, _call_trading_agent)
    except TypeError:
        report = await loop.run_in_executor(None, lambda: run_trading_analysis(news_briefing, save_history=False))

    # The report itself is already persisted to Postgres by run_trading_analysis.
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    report_id = None
    try:
        rid = (report.get("_db_meta") or {}).get("trading_report_id")
        report_id = __import__("uuid").UUID(rid) if rid else None
    except Exception:
        report_id = None

    # ── Format all 4 tiers, persist to the posts table ────────────
    from legacy_agents.content_formatter import (
        format_facebook_post, format_free_whatsapp_post,
        format_paid_whatsapp_post, format_comprehensive_report,
    )
    fb_post   = format_facebook_post(report, news_briefing, os.getenv("FREE_WA_GROUP_LINK", ""))
    fw_post   = format_free_whatsapp_post(report, news_briefing, os.getenv("PAID_CHANNEL_LINK", ""))
    pw_post   = format_paid_whatsapp_post(report, news_briefing)
    comp_post = format_comprehensive_report(report, news_briefing)

    safe(save_posts, {
        "facebook":      fb_post,
        "free_whatsapp": fw_post,
        "paid_whatsapp": pw_post,
        "comprehensive": comp_post,
    }, report_id)

    return {
        "news_briefing":  news_briefing,
        "trading_report": report,
        "posts": {
            "facebook":      {"filename": f"{ts}_facebook",      "content": fb_post},
            "free_whatsapp": {"filename": f"{ts}_free_wa",       "content": fw_post},
            "paid_whatsapp": {"filename": f"{ts}_paid_wa",       "content": pw_post},
            "comprehensive": {"filename": f"{ts}_comprehensive", "content": comp_post},
        },
        "report_file": "saved to database",
        "articles_used": len(articles),
        "primary_count": sum(1 for a in articles if "[PRIMARY]" in a["source"]),
    }


# ── PIPELINE SSE ──────────────────────────────────────────────────

def _evt(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"

def _save_posts(report, news_briefing, ts):
    from legacy_agents.content_formatter import (
        format_facebook_post, format_free_whatsapp_post,
        format_paid_whatsapp_post, format_comprehensive_report,
    )
    fb_post   = format_facebook_post(report, news_briefing, os.getenv("FREE_WA_GROUP_LINK", ""))
    fw_post   = format_free_whatsapp_post(report, news_briefing, os.getenv("PAID_CHANNEL_LINK", ""))
    pw_post   = format_paid_whatsapp_post(report, news_briefing)
    comp_post = format_comprehensive_report(report, news_briefing)
    # Persist to the posts table (no local files).
    report_id = None
    try:
        rid = (report.get("_db_meta") or {}).get("trading_report_id")
        report_id = __import__("uuid").UUID(rid) if rid else None
    except Exception:
        report_id = None
    safe(save_posts, {
        "facebook":      fb_post,
        "free_whatsapp": fw_post,
        "paid_whatsapp": pw_post,
        "comprehensive": comp_post,
    }, report_id)
    return fb_post, fw_post, pw_post, comp_post


async def _pipeline_stream(mode: str = "full"):
    global _pipeline_lock
    _pipeline_lock = True
    loop  = asyncio.get_event_loop()
    ts    = datetime.now().strftime("%Y%m%d_%H%M")

    # Determine which steps to run
    run_fetch   = mode in ("full", "data")
    run_analyze = mode in ("full", "analyze")

    total = 6 if mode == "full" else (1 if mode == "data" else 5)
    step  = 0

    def next_step(label):
        nonlocal step
        step += 1
        return step

    try:
        news_briefing = None
        report        = None

        # ── STEP: Fetch ───────────────────────────────────────────
        if run_fetch:
            s = next_step("fetch")
            yield _evt({"type": "step_start", "step": s, "total": total,
                        "label": "Fetching fresh data (Google News, Dawn, Profit.pk, PSX Portal)"})
            try:
                import importlib
                from scrapers import fetch_and_save as fas
                importlib.reload(fas)
                fas.TIMESTAMP = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                await loop.run_in_executor(None, fas.fetch_google_news)
                yield _evt({"type": "step_log", "step": s, "message": "Google News fetched"})
                await loop.run_in_executor(None, fas.fetch_dawn)
                yield _evt({"type": "step_log", "step": s, "message": "Dawn Business fetched"})
                await loop.run_in_executor(None, fas.fetch_profit_pk)
                yield _evt({"type": "step_log", "step": s, "message": "Profit.pk fetched"})
                await loop.run_in_executor(None, fas.fetch_general_news)
                yield _evt({"type": "step_log", "step": s, "message": "General/Macro News fetched"})
                psx_result = await loop.run_in_executor(None, fas.fetch_psx_portal)
                yield _evt({"type": "step_log", "step": s, "message": "PSX Portal fetched"})
                from scrapers import price_history as _ph
                await loop.run_in_executor(None, lambda: _ph.append_today(psx_result))
                yield _evt({"type": "step_log", "step": s, "message": "Price history updated"})
                yield _evt({"type": "step_done", "step": s, "label": "All data saved to Postgres"})
            except Exception as e:
                yield _evt({"type": "step_warn", "step": s, "label": f"Partial fetch — using cached data: {e}"})

        if mode == "data":
            yield _evt({"type": "done", "message": "Data refresh complete — re-open PSX Table and News to see updated data."})
            return

        # ── STEP: News Agent ──────────────────────────────────────
        s = next_step("news")
        yield _evt({"type": "step_start", "step": s, "total": total,
                    "label": "News Analyst Agent — deep story-by-story reasoning"})
        from legacy_agents.news_agent import run_news_analysis
        news_briefing = await loop.run_in_executor(None, lambda: run_news_analysis(days_back=2))
        yield _evt({"type": "step_done", "step": s, "label": "News briefing ready", "extra": {
            "sentiment": news_briefing.get("overall_sentiment"),
            "stories":   len(news_briefing.get("top_stories", [])),
            "tokens":    news_briefing.get("_meta", {}).get("tokens_used"),
        }})

        await asyncio.sleep(0.05)

        # ── STEP: Trading Agent ───────────────────────────────────
        s = next_step("trade")
        yield _evt({"type": "step_start", "step": s, "total": total,
                    "label": "Trading Analyst — 10 BUY + 10 AVOID (Conventional & Shariah)"})
        from legacy_agents.trading_agent import run_trading_analysis
        report = await loop.run_in_executor(
            None, lambda: run_trading_analysis(news_briefing, save_history=True)
        )
        # report is persisted to Postgres inside run_trading_analysis (no file).
        ov = report.get("market_overview", {})
        yield _evt({"type": "step_done", "step": s, "label": "Report saved to database", "extra": {
            "bias":   ov.get("session_bias"),
            "kse100": ov.get("kse100_level"),
            "kmi30":  ov.get("kmi30_level"),
        }})

        await asyncio.sleep(0.05)

        # ── STEP: Format posts ────────────────────────────────────
        s = next_step("format")
        yield _evt({"type": "step_start", "step": s, "total": total,
                    "label": "Formatting 4 content tiers (Facebook, Free WA, Paid WA, Comprehensive)"})
        _save_posts(report, news_briefing, ts)
        yield _evt({"type": "step_done", "step": s, "label": "All 4 posts saved to database"})

        await asyncio.sleep(0.05)

        if mode == "analyze":
            yield _evt({"type": "done", "message": "Analysis complete! Check Report and Posts tabs."})
            return

        # ── STEP: Facebook ────────────────────────────────────────
        s = next_step("fb")
        yield _evt({"type": "step_start", "step": s, "total": total, "label": "Publishing to Facebook Page"})
        if os.getenv("AUTO_POST", "false").lower() != "true":
            yield _evt({"type": "step_skip", "step": s, "label": "Skipped — set AUTO_POST=true in .env to enable"})
        else:
            from legacy_agents.content_formatter import format_facebook_post
            fb_post = format_facebook_post(report, news_briefing, os.getenv("FREE_WA_GROUP_LINK", ""))
            from senders.fb_poster import post_to_facebook
            res = await loop.run_in_executor(None, lambda: post_to_facebook(fb_post))
            if res["success"]:
                yield _evt({"type": "step_done", "step": s, "label": f"Published! ID: {res['post_id']}"})
            else:
                yield _evt({"type": "step_warn", "step": s, "label": f"FB error: {res['error']}"})

        await asyncio.sleep(0.05)

        # ── STEP: WhatsApp ────────────────────────────────────────
        s = next_step("wa")
        yield _evt({"type": "step_start", "step": s, "total": total, "label": "Sending WhatsApp messages"})
        twilio_sid = os.getenv("TWILIO_ACCOUNT_SID", "")
        free_to    = os.getenv("FREE_WHATSAPP_TO", "")
        if not twilio_sid or not free_to:
            yield _evt({"type": "step_skip", "step": s, "label": "Skipped — configure TWILIO_ vars in .env to enable"})
        else:
            try:
                from legacy_agents.content_formatter import format_free_whatsapp_post
                fw_post = format_free_whatsapp_post(report, news_briefing, os.getenv("PAID_CHANNEL_LINK", ""))
                from senders.whatsapp_sender import send_analysis_to_whatsapp
                ok = await loop.run_in_executor(None, lambda: send_analysis_to_whatsapp(fw_post, to=free_to))
                if ok:
                    yield _evt({"type": "step_done", "step": s, "label": f"Sent to {free_to}"})
                else:
                    yield _evt({"type": "step_warn", "step": s, "label": "WhatsApp send failed"})
            except Exception as e:
                yield _evt({"type": "step_warn", "step": s, "label": f"WhatsApp error: {e}"})

        yield _evt({"type": "done", "message": "Pipeline complete! All steps finished."})

    except Exception as e:
        yield _evt({"type": "error", "message": str(e)})
    finally:
        _pipeline_lock = False


@app.get("/pipeline/run")
async def pipeline_run(token: str = Query(...), mode: str = Query("full")):
    """
    mode=full     — fetch + analyze + format + publish  (default)
    mode=data     — fetch only (no AI)
    mode=analyze  — analyze + format only (no fetch, no publish)
    """
    from backend.auth import decode_token, TIER_RANK
    payload = decode_token(token)  # raises 401 on invalid/expired
    # EventSource can't send Authorization header, so we tier-check here.
    if TIER_RANK.get((payload.get("tier") or "free").lower(), 0) < TIER_RANK["pro"]:
        raise HTTPException(402, "Running the pipeline requires the PRO tier.")
    if mode not in ("full", "data", "analyze"):
        raise HTTPException(400, "mode must be full | data | analyze")

    # Per-user daily rate limit: heavy AI runs (full/analyze) and raw data
    # fetches are metered separately so users can't fire the pipeline at will.
    # Admins are exempt (handled inside enforce_and_count_daily).
    uid = payload.get("sub")
    if uid:
        with SessionLocal() as _s:
            _user = get_user_by_id(_s, uid)
            if _user:
                _s.expunge(_user)
        if _user:
            kind = {"full": "full_run", "analyze": "full_run", "data": "data_fetch"}[mode]
            llm.enforce_and_count_daily(_user, kind)   # raises 429 at the cap

    global _pipeline_lock
    if _pipeline_lock:
        raise HTTPException(409, "Pipeline already running")
    return StreamingResponse(
        _pipeline_stream(mode),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@app.get("/pipeline/status")
def pipeline_status(_: str = Depends(auth)):
    return {"running": _pipeline_lock}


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


class AnalyzeStockRequest(BaseModel):
    symbol: str
    timeframe: Optional[str] = "3M"

TRADER_SYSTEM_PROMPT = """You are a seasoned PSX (Pakistan Stock Exchange) equity trader with 15+ years experience.
You perform a deep 10-step analysis for every stock:

1. TREND      — Primary trend (weekly + daily). Price vs SMA20/50/200. Is it above all 3? Below all 3?
2. MOMENTUM   — RSI position and 5-day direction. MACD cross (bullish/bearish). Divergence?
3. STRUCTURE  — Key support/resistance levels. Distance from 52W high/low. Breakout or breakdown?
4. VOLUME     — Today's volume vs 20-day average. High volume on up-day = conviction. Low = warning.
5. CATALYST   — News/macro driver. SBP rate, IMF tranche, PKR/USD, oil, sector-specific news.
6. NCCPL      — Insider transactions (directors/officers buying or selling). FIPI foreign flows.
               A VERY_HIGH insider BUY is a stronger signal than any technical setup.
               Foreign NET SELL means institutional exit — treat as major bearish warning.
7. SECTOR     — How is this stock performing vs its sector peers today?
               If sector is weak overall but this stock is holding — relative strength = bullish.
               If sector is strong but this stock is lagging — rotation risk.
8. RISK/REWARD — ATR-based stop placement. Minimum 1:2 risk-reward required to issue BUY.
9. HISTORY    — What were past calls on this stock? Were they right? Adjust confidence accordingly.
10. TIMING    — High-probability entry NOW, or wait for pullback to SMA/support?

Risk management rules:
- Always define stop-loss before entry. ATR(14) guides placement.
- Minimum 1:2 risk-reward ratio required to enter.
- Prefer entries on pullbacks to SMA or support rather than chasing breakouts.
- If NCCPL shows insider SELL + technical DOWNTREND: do not fight it, issue SELL.

Pakistan market context (always factor in):
- KSE-100 index correlation: individual stocks often move with the index.
- PKR/USD: importers hurt by depreciation; exporters + remittances benefit.
- SBP policy rate: high rates compress P/E multiples; rate cuts are market-wide catalysts.
- IMF programme status: positive = market-wide catalyst.
- Oil price: directly impacts OGDC, PPL, PSO, HUBC, KAPCO.
- Textile/exporter stocks benefit from weak PKR.

Output ONLY valid JSON matching this exact schema (no markdown, no explanation outside JSON):
{
  "signal": "STRONG_BUY | BUY | HOLD | SELL | STRONG_SELL",
  "confidence": 0-100,
  "entry_low": number,
  "entry_high": number,
  "target1": number,
  "target2": number,
  "stop_loss": number,
  "time_horizon": "1-3 days | 1-2 weeks | 2-4 weeks | 1-3 months",
  "trend_assessment": "string — what the chart says in 1-2 sentences",
  "momentum_assessment": "string — RSI + MACD reading",
  "nccpl_assessment": "string — insider/FIPI signal interpretation, or 'No NCCPL activity'",
  "sector_assessment": "string — how this stock compares to sector peers today",
  "key_catalyst": "string — primary driver for this call",
  "risk_factors": ["string", "string", "string"],
  "reasoning": "string — complete trade rationale in 4-6 sentences referencing specific data points"
}"""

@app.post("/stocks/analyze")
async def analyze_stock(req: AnalyzeStockRequest, user: User = Depends(require_tier("pro"))):
    """
    Run GPT trader-mindset analysis on a stock.
    Combines TA summary + fundamentals + recent news for the AI context.
    """
    llm.enforce_and_count(user, "deep")
    provider, model = llm.resolve_llm(user)
    symbol = req.symbol.upper()
    loop   = asyncio.get_event_loop()

    # Get TA context
    try:
        from stock_data import get_analysis_context
        ctx = await loop.run_in_executor(None, lambda: get_analysis_context(symbol))
    except Exception as exc:
        raise HTTPException(500, f"Could not fetch stock context: {exc}")

    if "error" in ctx:
        raise HTTPException(404, ctx["error"])

    # Get relevant news headlines (from the DB, newest first)
    news_lines = [f"- [{a['source']}] {a['title']}" for a in reads.recent_news_flat(days=2)[:15]]

    ta_s = ctx.get("ta_summary", {})
    info = ctx.get("info", {})
    tail = ctx.get("recent_ohlcv", [])

    user_prompt = f"""
Stock: {symbol}
Company: {info.get('name', symbol)}
Sector: {info.get('sector', 'Unknown')}

=== TECHNICAL ANALYSIS (3-Month Daily Data) ===
Current Price : {ta_s.get('current_price', 'N/A')}
Change Today  : {ta_s.get('change_pct', 'N/A')}%
Trend         : {ta_s.get('trend', 'N/A')}
RSI(14)       : {ta_s.get('rsi', 'N/A')} — {ta_s.get('rsi_signal', '')}
SMA20         : {ta_s.get('sma20', 'N/A')} ({"above" if ta_s.get('above_sma20') else "below"})
SMA50         : {ta_s.get('sma50', 'N/A')} ({"above" if ta_s.get('above_sma50') else "below"})
SMA200        : {ta_s.get('sma200', 'N/A')} ({"above" if ta_s.get('above_sma200') else "below"})
ATR(14)       : {ta_s.get('atr', 'N/A')}
Period High   : {ta_s.get('period_high', 'N/A')} ({ta_s.get('pct_from_high', 'N/A')}% from current)
Period Low    : {ta_s.get('period_low', 'N/A')}  ({ta_s.get('pct_from_low', 'N/A')}% from current)

=== FUNDAMENTALS ===
P/E Ratio     : {info.get('pe_ratio', 'N/A')}
P/B Ratio     : {info.get('pb_ratio', 'N/A')}
Div Yield     : {info.get('div_yield', 'N/A')}
52W High      : {info.get('52w_high', 'N/A')}
52W Low       : {info.get('52w_low', 'N/A')}
Market Cap    : {info.get('market_cap', 'N/A')}

=== LAST 5 CANDLES ===
{chr(10).join(f"  {c['time']} O:{c['open']} H:{c['high']} L:{c['low']} C:{c['close']} V:{c['volume']}" for c in tail[-5:])}

=== RECENT MARKET NEWS (PSX context) ===
{chr(10).join(news_lines[:10]) if news_lines else "No recent news available."}

Based on all of the above, apply your full trading framework and produce the JSON prediction.
"""

    try:
        prediction, _tokens = await loop.run_in_executor(
            None,
            lambda: llm.complete_json(provider, model, TRADER_SYSTEM_PROMPT, user_prompt,
                                      temperature=0.15, max_tokens=1000),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"AI analysis failed: {exc}")

    return {
        "symbol":     symbol,
        "prediction": prediction,
        "context":    {"ta_summary": ta_s, "info": info},
        "model":      f"{provider}:{model}",
        "analyzed_at": datetime.now().isoformat(),
    }


class BatchAnalyzeRequest(BaseModel):
    symbols: List[str]


def _parse_article_date(date_str: str):
    """Parse RSS or ISO date string → aware datetime, or None."""
    if not date_str:
        return None
    try:
        from email.utils import parsedate_to_datetime
        try:
            dt = parsedate_to_datetime(date_str)
        except Exception:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _load_recent_news(data_dir: str = "", days: int = 1) -> list[dict]:
    """Recent articles (newest first) from the DB. Each: {title, source, date, link}.
    `data_dir` is accepted for backward-compat and ignored (DB-backed now)."""
    return reads.recent_news_flat(days)


_MACRO_KW = [
    "sbp", "policy rate", "interest rate", "discount rate",
    "imf", "tranche", "bailout", "programme",
    "pkr", "rupee", "dollar", "exchange rate",
    "inflation", "cpi", "gdp", "fiscal",
    "oil", "crude", "opec", "petroleum",
    "kse", "psx", "market", "index", "equity",
    "budget", "tax", "ministry of finance",
    "war", "india", "china", "sanction", "geopolit",
    "cpec", "investment", "fdi", "current account",
]


def _match_stock_news(articles: list[dict], symbol: str, company: str) -> tuple[list[dict], list[dict]]:
    """
    Split articles into structured (not formatted) lists:
      stock_articles  — articles mentioning this stock or company
      market_articles — macro/general market articles
    Each item keeps {title, source, date, link}. This is the single source of
    truth; _split_news() formats its output into prompt lines.
    """
    sym_lower = symbol.lower()
    co_lower  = company.lower().split("(")[0].strip()   # strip parenthetical e.g. "(Pvt)"
    co_words  = [w for w in co_lower.split() if len(w) > 3]  # meaningful words only

    stock_articles  = []
    market_articles = []

    for a in articles:
        t = (a.get("title") or "").lower()
        is_stock = sym_lower in t or any(w in t for w in co_words if w)
        is_macro = any(kw in t for kw in _MACRO_KW)

        if is_stock:
            stock_articles.append(a)
        elif is_macro:
            market_articles.append(a)

    return stock_articles, market_articles


def _split_news(articles: list[dict], symbol: str, company: str) -> tuple[list[str], list[str]]:
    """
    Split articles into prompt lines:
      stock_lines  — headlines mentioning this stock or company
      market_lines — macro/general market headlines
    Thin formatting wrapper over _match_stock_news().
    """
    stock_articles, market_articles = _match_stock_news(articles, symbol, company)
    fmt = lambda a: f"- [{a['source']}] {a['title']}"
    return [fmt(a) for a in stock_articles], [fmt(a) for a in market_articles]


def _get_nccpl_for_symbol(symbol: str) -> list[str]:
    """Return NCCPL insider + FIPI lines relevant to this symbol (from the DB)."""
    return reads.nccpl_lines_for_symbol(symbol)


def _get_sector_peers_context(symbol: str, sector: str, psx_data: dict) -> str:
    """Return a sector snapshot showing how peers are moving vs this stock today."""
    if not psx_data or not sector:
        return "Sector data unavailable."

    by_sector = psx_data.get("by_sector", {})
    sector_key = None
    for k in by_sector:
        if k.lower() == sector.lower() or sector.lower() in k.lower():
            sector_key = k
            break

    if not sector_key:
        # fallback: find by matching from all_stocks
        for s in psx_data.get("all_stocks", []):
            if s.get("SYMBOL", "").upper() == symbol.upper():
                sector_key = s.get("SECTOR", "")
                break

    peers = by_sector.get(sector_key, [])
    if not peers:
        return f"No sector peers found for sector: {sector}."

    def _pf(v):
        try: return float(str(v or "0").replace(",", "").replace("%", "").strip())
        except: return 0.0

    # Sort peers by volume desc, take top 8
    peers_sorted = sorted(peers, key=lambda s: _pf(s.get("VOLUME", 0)), reverse=True)[:8]

    adv = sum(1 for s in peers if _pf(s.get("CHANGE (%)", 0)) > 0)
    dec = sum(1 for s in peers if _pf(s.get("CHANGE (%)", 0)) < 0)
    changes = [_pf(s.get("CHANGE (%)", 0)) for s in peers]
    sector_avg = round(sum(changes) / len(changes), 2) if changes else 0

    lines = [
        f"Sector: {sector_key} | {len(peers)} stocks | ADV:{adv} DEC:{dec} | Avg change: {sector_avg:+.2f}%",
        "Top peers by volume today:",
    ]
    for s in peers_sorted:
        sym_p  = s.get("SYMBOL", "")
        chg    = s.get("CHANGE (%)", "0").strip()
        vol    = s.get("VOLUME", "0")
        cur    = s.get("CURRENT", "")
        marker = " << THIS STOCK" if sym_p.upper() == symbol.upper() else ""
        lines.append(f"  {sym_p:8s} | CUR:{cur:>8s} | CHG:{chg:>7s} | VOL:{vol:>13s}{marker}")

    # Relative strength note
    try:
        this_chg = next(
            _pf(s.get("CHANGE (%)", 0))
            for s in peers
            if s.get("SYMBOL", "").upper() == symbol.upper()
        )
        if this_chg > sector_avg + 1:
            lines.append(f"=> {symbol} outperforming sector by {this_chg - sector_avg:+.2f}% — RELATIVE STRENGTH")
        elif this_chg < sector_avg - 1:
            lines.append(f"=> {symbol} underperforming sector by {sector_avg - this_chg:.2f}% — RELATIVE WEAKNESS")
        else:
            lines.append(f"=> {symbol} moving in line with sector.")
    except StopIteration:
        pass

    return "\n".join(lines)


def _get_ph_signals_text(symbol: str) -> str:
    """Return pre-computed technical signals from our rolling price history."""
    try:
        s = reads.price_signals_for(symbol)
        if not s or s.get("days_of_data", 0) < 2:
            return "Price history signals: insufficient data (< 2 days stored — will improve daily)."

        days     = s.get("days_of_data", 0)
        rsi      = s.get("rsi14")
        rsi_lbl  = s.get("rsi_label", "")
        vol_r    = s.get("vol_ratio")
        vol_lbl  = s.get("vol_label", "")
        sma_sig  = s.get("sma_signal", "N/A")
        trend    = s.get("trend", "NEUTRAL")
        w52h     = s.get("w52_high_pct")
        w52l     = s.get("w52_low_pct")

        lines = [f"[From {days}-day rolling store]"]
        lines.append(f"  RSI(14)        : {rsi:.1f} — {rsi_lbl}" if rsi else "  RSI(14)        : insufficient data")
        lines.append(f"  Volume ratio   : {vol_r:.1f}x avg ({vol_lbl})" if vol_r else "  Volume ratio   : insufficient data")
        lines.append(f"  SMA signal     : {sma_sig}")
        lines.append(f"  Trend (5-day)  : {trend}")
        if w52h is not None:
            lines.append(f"  52W high dist  : {w52h:.1f}% below ({days}-day high as proxy)")
        if w52l is not None:
            lines.append(f"  52W low dist   : {w52l:.1f}% above ({days}-day low as proxy)")
        return "\n".join(lines)
    except Exception as e:
        return f"Price history signals: unavailable ({e})."


def _get_stock_call_history(symbol: str) -> str:
    """Return past BUY/AVOID calls on this stock from picks + outcomes (DB)."""
    return reads.stock_call_history_text(symbol)


async def _analyze_one_deep(symbol: str, all_recent_news: list, psx_data: dict, provider: str, model: str, loop, cfg: dict | None = None) -> dict:
    """
    Deep 10-step trader analysis for a single symbol. Shared by the batch
    screener, the Stock Deep-Dive page, and the selected-stocks run.

    `cfg` (optional) carries per-stock overrides saved/selected by the user:
      {candle_months:int, include_nccpl:bool, include_sector_peers:bool,
       picked_articles:list|None}
    When `picked_articles` is provided, those are used as the stock-specific
    news instead of auto-matching headlines. Defaults reproduce the legacy
    behaviour (3-month candles, NCCPL + sector peers on, auto-matched news).

    On success returns:
      {symbol, prediction, context:{ta_summary, info}, evidence:{...}}
    where `evidence` exposes the assembled inputs the AI reasoned over
    (stock-specific + market news, NCCPL/FIPI lines, sector snapshot,
    rolling-store signals, recent candles) so the UI can show the work.
    """
    cfg = cfg or {}
    candle_months       = cfg.get("candle_months", 3)
    include_nccpl       = cfg.get("include_nccpl", True)
    include_sector      = cfg.get("include_sector_peers", True)
    picked_articles     = cfg.get("picked_articles")  # None = auto-match
    try:
        from stock_data import get_analysis_context
        ctx = await loop.run_in_executor(None, lambda: get_analysis_context(symbol, candle_months))
        if "error" in ctx:
            return {"symbol": symbol, "error": ctx["error"]}

        ta_s    = ctx.get("ta_summary", {})
        info    = ctx.get("info", {})
        tail    = ctx.get("recent_ohlcv", [])
        company = info.get("name", symbol)
        sector  = info.get("sector", "")
        # yfinance has no sector for most PSX tickers — fall back to the DB value
        # (carried on the psx_data rows) so sector-peer comparison can run.
        if not sector and psx_data:
            for _s in psx_data.get("all_stocks", []):
                if (_s.get("SYMBOL") or "").upper() == symbol.upper():
                    sector = _s.get("SECTOR") or ""
                    break

        def _ab(k): return "above" if ta_s.get(k) else "below"
        def _val(k): return ta_s.get(k, "N/A")

        # ── News (structured + formatted) ─────────────────────────
        _matched_stock, market_articles = _match_stock_news(all_recent_news, symbol, company)
        # If the user hand-picked articles for this stock, honour that selection;
        # otherwise fall back to the auto-matched headlines.
        stock_articles = picked_articles if picked_articles is not None else _matched_stock
        stock_section  = "\n".join(f"- [{a['source']}] {a['title']}" for a in stock_articles[:8])  or "None found for this symbol today."
        market_section = "\n".join(f"- [{a['source']}] {a['title']}" for a in market_articles[:12]) or "No macro news today."

        # ── NCCPL insider + FIPI (toggleable) ─────────────────────
        nccpl_lines   = _get_nccpl_for_symbol(symbol) if include_nccpl else []
        nccpl_section = "\n".join(nccpl_lines) or ("Omitted by config." if not include_nccpl else "No insider/FIPI signals on record.")

        # ── Sector peer comparison (toggleable) ───────────────────
        sector_section = _get_sector_peers_context(symbol, sector, psx_data) if include_sector else "Omitted by config."

        # ── Price history signals ─────────────────────────────────
        ph_section = _get_ph_signals_text(symbol)

        # ── Past call history ─────────────────────────────────────
        history_section = _get_stock_call_history(symbol)

        # ── Technical summary ─────────────────────────────────────
        rsi_trend = ""
        if ta_s.get("rsi_last5"):
            rsi_trend = f"RSI 5-day     : {' > '.join(str(v) for v in ta_s['rsi_last5'])} ({_val('rsi_direction')})"

        vol_line = ""
        if ta_s.get("volume_ratio"):
            vol_line = f"Volume vs Avg : {ta_s['volume_ratio']}x — {ta_s.get('volume_signal', '')}"

        fund_lines = []
        if info.get("pe_ratio"):   fund_lines.append(f"P/E Ratio     : {info['pe_ratio']}")
        if info.get("pb_ratio"):   fund_lines.append(f"P/B Ratio     : {info['pb_ratio']}")
        if info.get("div_yield"):  fund_lines.append(f"Div Yield     : {round(info['div_yield']*100,2)}%")
        if info.get("market_cap"): fund_lines.append(f"Market Cap    : PKR {round(info['market_cap']/1e9,1)}B")
        fund_section = "\n".join(fund_lines) or "Not available (yfinance gap for PSX)"

        # Feed the full configured candle window (no more hardcoded 15-candle cap);
        # get_analysis_context already sized & hard-capped `tail` per candle_months.
        candles = tail
        candle_lines = "\n".join(
            f"  {c['time']} O:{c['open']} H:{c['high']} L:{c['low']} C:{c['close']} V:{c['volume']}"
            for c in candles
        )

        # ── Terminal trace: exactly what is being considered for this stock ──
        _alog("")
        _alog("═" * 72)
        _alog(f"[ANALYZE] {symbol} — {company}  ·  sector: {sector or 'Unknown'}")
        _alog("─" * 72)
        _alog(
            f"  6mo TA      : trend={_val('trend')} RSI={_val('rsi')}({_val('rsi_signal')}) "
            f"MACD={_val('macd')} price={_val('current_price')} "
            f"vsSMA20/50/200={_ab('above_sma20')}/{_ab('above_sma50')}/{_ab('above_sma200')}"
        )
        _alog(f"  rolling sig : {ph_section.splitlines()[0] if ph_section else 'n/a'}")
        _alog(f"  candles fed : {len(candles)} daily candles ({candle_months}-month window)")
        _alog(f"  news considered: {len(stock_articles)} stock-specific + {len(market_articles)} macro")
        for a in stock_articles[:8]:
            _alog(f"      • [{a.get('source','')}] {a.get('title','')}")
        if market_articles:
            _alog(f"  macro headlines weighing on the call:")
            for a in market_articles[:6]:
                _alog(f"      · [{a.get('source','')}] {a.get('title','')}")
        _alog(f"  NCCPL/FIPI  :")
        for ln in nccpl_lines[:6]:
            _alog(f"      ‣ {ln}")
        _alog(f"  sector read : {sector_section.splitlines()[0] if sector_section else 'n/a'}")
        if not history_section.startswith("No past calls"):
            _alog(f"  past calls  : {len(history_section.splitlines()) - 1} prior call(s) on record")
        _alog(f"  → calling {provider}:{model} (6-month data + news + NCCPL + sector + history) …")

        user_prompt = f"""=== DEEP STOCK ANALYSIS: {symbol} ===
Company : {company}
Sector  : {sector or 'Unknown'}

=== 1. TECHNICAL ANALYSIS (6-month daily data via yfinance) ===
Current Price : {_val('current_price')}
Today's Change: {_val('change_pct')}%
Trend         : {_val('trend')}
RSI(14)       : {_val('rsi')} — {_val('rsi_signal')}
{rsi_trend}
MACD          : {_val('macd')}
SMA 20        : {_val('sma20')} ({_ab('above_sma20')})
SMA 50        : {_val('sma50')} ({_ab('above_sma50')})
SMA 200       : {_val('sma200')} ({_ab('above_sma200')})
ATR(14)       : {_val('atr')}
{vol_line}
6M High       : {_val('period_high')} ({_val('pct_from_high')}% from current)
6M Low        : {_val('period_low')}  ({_val('pct_from_low')}% from current)

=== 2. ROLLING SIGNALS (from local 90-day store) ===
{ph_section}

=== 3. FUNDAMENTALS ===
{fund_section}

=== 4. LAST {len(candles)} CANDLES ===
{candle_lines}

=== 5. NCCPL INSIDER & FOREIGN INVESTOR SIGNALS ===
{nccpl_section}

=== 6. SECTOR PEER COMPARISON (today's PSX data) ===
{sector_section}

=== 7. STOCK-SPECIFIC NEWS (today / yesterday) ===
{stock_section}

=== 8. GENERAL MARKET NEWS (macro / PSX-wide) ===
{market_section}

=== 9. PAST CALLS ON THIS STOCK ===
{history_section}

Apply your full 10-step framework and produce the deep JSON analysis."""

        prediction, _tokens = await loop.run_in_executor(
            None,
            lambda: llm.complete_json(provider, model, TRADER_SYSTEM_PROMPT, user_prompt,
                                      temperature=0.15, max_tokens=1500),
        )
        _alog(
            f"  ← VERDICT {symbol}: {prediction.get('signal','?')} "
            f"conf={prediction.get('confidence','?')} "
            f"entry={prediction.get('entry_low','?')}-{prediction.get('entry_high','?')} "
            f"T1={prediction.get('target1','?')} SL={prediction.get('stop_loss','?')} "
            f"({_tokens} tokens)"
        )
        return {
            "symbol":     symbol,
            "prediction": prediction,
            "context":    {"ta_summary": ta_s, "info": info},
            "evidence": {
                "stock_news":  stock_articles[:12],
                "market_news": market_articles[:12],
                "nccpl":       nccpl_lines,
                "sector_text": sector_section,
                "ph_signals":  ph_section,
                "candles":     candles,
            },
        }
    except Exception as e:
        return {"symbol": symbol, "error": str(e)}


@app.post("/stocks/analyze/batch")
async def analyze_stock_batch(req: BatchAnalyzeRequest, user: User = Depends(require_tier("pro"))):
    """Run GPT trader analysis on multiple stocks in parallel. Capped at 15.
    Counts as one 'deep' analysis use against the caller's monthly quota."""
    llm.enforce_and_count(user, "deep")
    provider, model = llm.resolve_llm(user)
    symbols = list(dict.fromkeys(s.upper() for s in req.symbols))[:15]
    loop    = asyncio.get_event_loop()

    # Load shared data once — all stocks share these
    all_recent_news = reads.recent_news_flat(days=1)

    psx_data: dict = {}
    try:
        psx_data = reads.psx_portal_dict()
    except Exception:
        pass

    _alog("")
    _alog("#" * 72)
    _alog(f"# DEEP ANALYSIS RUN — {len(symbols)} stock(s): {', '.join(symbols)}")
    _alog(f"# model={provider}:{model}  ·  shared news pool={len(all_recent_news)} articles "
          f"·  universe={len(psx_data.get('all_stocks', []))} stocks")
    _alog("#" * 72)

    results = await asyncio.gather(
        *[_analyze_one_deep(sym, all_recent_news, psx_data, provider, model, loop) for sym in symbols]
    )
    _alog("")
    _alog(f"# DEEP ANALYSIS DONE — {sum(1 for r in results if 'prediction' in r)} ok, "
          f"{sum(1 for r in results if 'error' in r)} errored")
    ok      = sorted([r for r in results if "prediction" in r],
                     key=lambda x: x["prediction"].get("confidence", 0), reverse=True)
    errors  = [r for r in results if "error" in r]

    return {
        "results":     ok,
        "errors":      errors,
        "total":       len(symbols),
        "analyzed_at": datetime.now().isoformat(),
    }


@app.get("/stocks/{symbol}/news")
def stock_news(symbol: str, company: str = Query(""), _: str = Depends(auth)):
    """
    Per-stock news split — no AI, just the cached files. Returns structured
    articles so the Deep-Dive page can render news instantly while the
    (slower, PRO-gated) AI verdict loads.

    `company` is optional; the frontend passes the resolved company name
    (from /stocks/historical info) to improve headline matching. Falls back
    to matching on the ticker alone.
    """
    symbol = symbol.upper()
    recent = _load_recent_news(DATA_DIR, days=2)
    stock_articles, market_articles = _match_stock_news(recent, symbol, company or symbol)
    return {
        "symbol":      symbol,
        "stock_news":  stock_articles[:20],
        "market_news": market_articles[:20],
        "total":       len(recent),
    }


class GeneratePostRequest(BaseModel):
    symbol:   str
    tone:     str   # Bullish | Bearish | Neutral | Breaking | Weekly
    platform: str   # facebook | whatsapp

POST_GEN_PROMPT = """You are an expert financial content writer for Pakistan stock market audiences.
You write engaging, credible social media posts about PSX stocks.

Rules:
- Facebook posts: 200-280 words, professional + conversational, 3-4 relevant hashtags at end.
- WhatsApp posts: 150-220 words, concise bullet format with âœ…/âš ï¸/ðŸ"Š emojis, no hashtags.
- Always include: stock name, current context, key signal, brief reasoning, a CTA.
- Tone guide: Bullish=optimistic with caution, Bearish=risk-focused, Neutral=balanced analysis,
  Breaking=urgent/time-sensitive, Weekly=week-ahead outlook.
- Never give financial advice. Always add a brief disclaimer.
- Write in fluent English. No Urdu mixing.

Output ONLY the post text — no JSON, no labels, no extra explanation."""

@app.post("/posts/generate")
async def generate_post(req: GeneratePostRequest, user: User = Depends(current_user)):
    """Generate a social media post for a given stock + tone + platform using GPT."""
    provider, model = llm.resolve_llm(user)
    symbol   = req.symbol.upper()
    tone     = req.tone
    platform = req.platform.lower()
    loop     = asyncio.get_event_loop()

    # Get brief stock context
    try:
        from stock_data import get_analysis_context
        ctx = await loop.run_in_executor(None, lambda: get_analysis_context(symbol))
    except Exception:
        ctx = {}

    ta_s = ctx.get("ta_summary", {}) if "error" not in ctx else {}
    info = ctx.get("info", {}) if "error" not in ctx else {}

    user_prompt = f"""
Platform: {platform.upper()}
Stock: {symbol} — {info.get('name', symbol)}
Sector: {info.get('sector', 'PSX')}
Current Price: PKR {ta_s.get('current_price', 'N/A')}
Today's Change: {ta_s.get('change_pct', 'N/A')}%
Trend: {ta_s.get('trend', 'N/A')}
RSI: {ta_s.get('rsi', 'N/A')} ({ta_s.get('rsi_signal', '')})
Tone requested: {tone}

Write the {platform} post now.
"""

    try:
        post_text = await loop.run_in_executor(
            None,
            lambda: llm.complete_text(provider, model, POST_GEN_PROMPT, user_prompt,
                                      temperature=0.75, max_tokens=600),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Post generation failed: {exc}")

    return {
        "symbol":   symbol,
        "platform": platform,
        "tone":     tone,
        "post":     post_text,
        "generated_at": datetime.now().isoformat(),
    }


# ── NCCPL / INSIDER INTELLIGENCE ─────────────────────────────────

NCCPL_DATA_DIR = DATA_DIR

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

