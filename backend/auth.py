"""Password hashing + JWT + login dependencies.

DB-backed users. The env admin (ADMIN_USERNAME / ADMIN_PASSWORD, both from
.env, no built-in defaults for the password or the JWT secret) is
auto-created on first server boot so existing tooling doesn't break.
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

def make_token(user_id: uuid.UUID, email: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    payload = {
        "sub":   str(user_id),
        "email": email,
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


def _sync_admin_password(row, plain: str) -> bool:
    """Make the stored hash match `plain` (ADMIN_PASSWORD from .env).
    Returns True if it had to change, so .env stays the source of truth."""
    if verify_password(plain, row.password_hash or ""):
        return False
    row.password_hash = hash_password(plain)
    return True


def ensure_admin_user() -> User:
    """Idempotent — creates the env-admin as an admin user on first boot.
    Lets existing tooling (CLI scripts, tests) keep using ADMIN_USERNAME/PASSWORD.
    If the admin row already exists, it is upgraded to is_admin=True and its
    password is re-synced to ADMIN_PASSWORD, so changing .env rotates it.
    """
    with SessionLocal() as session:
        existing = (
            session.query(User)
            .filter((User.email == ADMIN_USER.lower()) | (User.name == ADMIN_USER))
            .first()
        )
        if existing:
            changed = _sync_admin_password(existing, ADMIN_PASS)
            if not existing.is_admin:
                existing.is_admin = True
                changed = True
            if changed:
                session.commit()
                session.refresh(existing)
            return existing
        admin = User(
            id=uuid.uuid4(),
            email=ADMIN_USER.lower(),
            name=ADMIN_USER,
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


def require_admin(user: User = Depends(current_user)) -> User:
    """Dependency — gate an endpoint to platform admins only.

    Used for user management.
    """
    if not getattr(user, "is_admin", False):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Admin access required.",
        )
    return user
