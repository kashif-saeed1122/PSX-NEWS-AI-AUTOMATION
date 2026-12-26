"""Password hashing + JWT + auth/tier dependencies.

DB-backed users. The env admin (ADMIN_USERNAME / ADMIN_PASSWORD, both from
.env, no built-in defaults for the password or the JWT secret) is
auto-created on first server boot so existing tooling doesn't break.

Tier rules:
    FREE   — anyone signed up
    BASIC  — paid (Rs 1,500/mo) — sees full picks + entry/target/SL
    PRO    — paid (Rs 4,000/mo) — adds reasoning chains, comprehensive report,
             future real-time alerts + position-size calc
"""
from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from db.session import SessionLocal
from db.models import User

# ─── Config ───────────────────────────────────────────────────────

def _required_env(*names: str, environ: Optional[Mapping[str, str]] = None) -> str:
    """First non-blank value among `names`; refuse to start without one.
    There are deliberately no built-in fallbacks for secrets."""
    env = os.environ if environ is None else environ
    for name in names:
        value = (env.get(name) or "").strip()
        if value:
            return value
    raise RuntimeError(f"Missing required setting: set {names[0]} in .env (blank values count as missing).")


# The JWT secret may be set as JWT_SECRET_KEY or JWT_SECRET; both names are accepted.
SECRET_KEY    = _required_env("JWT_SECRET_KEY", "JWT_SECRET")
ALGORITHM     = "HS256"
TOKEN_HOURS   = 8
ADMIN_USER    = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASS    = _required_env("ADMIN_PASSWORD")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


# ─── Tiers ────────────────────────────────────────────────────────

TIER_RANK = {"free": 0, "basic": 1, "pro": 2}

TIERS = [
    {
        "id": "free",
        "name": "Free",
        "price_pkr": 0,
        "tagline": "See the headlines. Skip the picks.",
        "features": [
            "Today's session bias (BULLISH / BEARISH / NEUTRAL)",
            "KSE-100 and KMI-30 index headline",
            "Top 5 news headlines (no full briefing)",
            "Sector momentum overview (advancing vs declining counts)",
            "Live ticker tape across all watchlist stocks",
        ],
        "not_included": [
            "Stock picks · entry zones · stop-loss",
            "AI Trader Brief / Screener",
            "NCCPL insider + foreign flow signals",
        ],
    },
    {
        "id": "basic",
        "name": "Basic",
        "price_pkr": 1500,
        "tagline": "The daily trader brief — your AI crew's verdict.",
        "features": [
            "All 10 BUY + 10 AVOID picks (Conventional + Shariah portfolios)",
            "Entry range · target · stop-loss · confidence per pick",
            "Why each pick: news catalyst + price-volume reasoning",
            "Full deduplicated news briefing (5-step reasoning per story)",
            "NCCPL insider trades + foreign investor flows",
            "Sector rotation calls (buy / avoid sectors)",
            "Past accuracy track record + win-rate by sector",
            "Facebook + Free WhatsApp content for resharing",
        ],
        "not_included": [
            "Step-by-step reasoning chain (Trend → Momentum → Structure → Catalyst → Risk → Timing)",
            "GPT-4o powered AI Trader Brief on any stock you choose",
            "Comprehensive long-form report",
            "Trigger fresh analysis runs",
        ],
    },
    {
        "id": "pro",
        "name": "Pro",
        "price_pkr": 4000,
        "tagline": "The full 4-agent trading desk — you see the work.",
        "features": [
            "Everything in Basic",
            "── BEHIND THE SCENES ──",
            "News Analyst (GPT-4.1-mini) — 5-step reasoning per story",
            "Sector + Technical Scout — pre-filters 480 stocks → top 30 with signals",
            "Stock Picker (GPT-4o, strict JSON) — 6-step trader chain on every BUY",
            "Content Writer — 4-tier output across FB / WA / Paid / Comprehensive",
            "── WHAT YOU SEE ──",
            "Full 6-step reasoning chain on every pick (Trend → Momentum → Structure → Catalyst → Risk → Timing)",
            "On-demand GPT-4o trader analysis on ANY PSX symbol (10-step framework)",
            "Multi-stock screener — batch analyse up to 15 symbols at once",
            "Comprehensive long-form report (full per-story reasoning + portfolios)",
            "Trigger fresh pipeline runs from the dashboard",
            "── COMING SOON ──",
            "Real-time entry-zone alerts when picks hit their buy ranges",
            "Position-size calculator (capital × stop-loss → share count)",
            "Backtest mode — replay 90 days of picks vs actuals",
        ],
    },
]


# ─── Password helpers ─────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# ─── JWT ──────────────────────────────────────────────────────────

def make_token(user_id: uuid.UUID, email: str, tier: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    payload = {
        "sub":   str(user_id),
        "email": email,
        "tier":  tier,
        "exp":   exp,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}")


# ─── User lookup ──────────────────────────────────────────────────

def get_user_by_email_or_phone(session, identifier: str) -> Optional[User]:
    """Allow login by email OR phone."""
    if not identifier:
        return None
    ident = identifier.strip().lower()
    return (
        session.query(User)
        .filter((User.email == ident) | (User.phone == ident))
        .first()
    )


def get_user_by_id(session, user_id: str | uuid.UUID) -> Optional[User]:
    if not user_id:
        return None
    try:
        uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    except ValueError:
        return None
    return session.query(User).filter(User.id == uid).first()


def ensure_admin_user() -> User:
    """Idempotent — creates the env-admin as a PRO + admin user on first boot.
    Lets existing tooling (CLI scripts, tests) keep using ADMIN_USERNAME/PASSWORD.
    If the admin row already exists (e.g. seeded before is_admin existed), it is
    upgraded to is_admin=True so the bootstrap account is always a real admin.
    """
    with SessionLocal() as session:
        existing = (
            session.query(User)
            .filter((User.email == ADMIN_USER.lower()) | (User.name == ADMIN_USER))
            .first()
        )
        if existing:
            if not existing.is_admin:
                existing.is_admin = True
                session.commit()
                session.refresh(existing)
            return existing
        admin = User(
            id=uuid.uuid4(),
            email=ADMIN_USER.lower(),
            name=ADMIN_USER,
            tier="pro",
            is_admin=True,
            password_hash=hash_password(ADMIN_PASS),
        )
        session.add(admin)
        session.commit()
        session.refresh(admin)
        return admin


# ─── Dependencies ─────────────────────────────────────────────────

def current_user(token: str = Depends(oauth2_scheme)) -> User:
    """FastAPI dependency — resolves bearer token to a User row.
    Raises 401 if missing/invalid/user-deleted.
    """
    payload = decode_token(token)
    uid = payload.get("sub")
    if not uid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token missing subject")
    with SessionLocal() as session:
        user = get_user_by_id(session, uid)
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
        # Detach from session so callers can read attributes safely
        session.expunge(user)
    return user


def require_tier(min_tier: str):
    """Dependency factory — gate an endpoint to a minimum tier.

    Usage:
        @app.get("/paid-thing")
        def thing(user: User = Depends(require_tier("basic"))):
            ...
    """
    min_rank = TIER_RANK.get(min_tier.lower(), 99)

    def dep(user: User = Depends(current_user)) -> User:
        if TIER_RANK.get((user.tier or "free").lower(), 0) < min_rank:
            raise HTTPException(
                status.HTTP_402_PAYMENT_REQUIRED,
                f"This feature requires the {min_tier.upper()} tier. Upgrade to access.",
            )
        return user

    return dep


def require_admin(user: User = Depends(current_user)) -> User:
    """Dependency — gate an endpoint to platform admins only.

    Distinct from tier: a paying PRO user is NOT an admin. Used for payment
    confirmation and user management so trial/PRO users can't grant access.
    """
    if not getattr(user, "is_admin", False):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Admin access required.",
        )
    return user


def require_best_picks(user: User = Depends(current_user)) -> User:
    """Dependency — gate the 'best stocks to invest' screener. Admins always
    have access; an admin can also grant specific users via
    users.can_view_best_picks."""
    if not (getattr(user, "is_admin", False) or getattr(user, "can_view_best_picks", False)):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Best-picks access required — ask an admin to enable it for your account.",
        )
    return user
