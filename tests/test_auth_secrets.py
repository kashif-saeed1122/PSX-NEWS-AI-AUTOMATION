import os
os.environ.setdefault("JWT_SECRET_KEY", "test-secret")
os.environ.setdefault("ADMIN_PASSWORD", "test-pass")

import pathlib
import pytest
from backend import auth
from tests.conftest import run_isolated

ROOT = pathlib.Path(__file__).resolve().parents[1]
SQLITE = {"DATABASE_URL": "sqlite://"}


def test_required_env_returns_first_non_blank():
    assert auth._required_env("A", "B", environ={"A": "  ", "B": "beta"}) == "beta"


@pytest.mark.parametrize("environ", [{}, {"A": ""}, {"A": "   "}])
def test_required_env_rejects_missing_or_blank(environ):
    with pytest.raises(RuntimeError, match=r"A.*in \.env"):
        auth._required_env("A", "B", environ=environ)


def test_app_refuses_to_start_without_jwt_secret():
    # A single space survives the Windows env block; load_dotenv won't override it.
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": " ", "JWT_SECRET": " ", "ADMIN_PASSWORD": "x"})
    assert r.returncode != 0 and "JWT_SECRET_KEY" in r.stderr


def test_app_refuses_to_start_without_admin_password():
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": "k", "ADMIN_PASSWORD": " "})
    assert r.returncode != 0 and "ADMIN_PASSWORD" in r.stderr


def test_jwt_secret_alias_is_accepted():
    r = run_isolated("import backend.auth", {**SQLITE, "JWT_SECRET_KEY": " ", "JWT_SECRET": "alias", "ADMIN_PASSWORD": "x"})
    assert r.returncode == 0, r.stderr


def test_no_builtin_default_secrets_remain():
    for rel in ("backend/auth.py", "start.ps1"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "psx-dashboard-secret-2025" not in text and "admin123" not in text, rel


def test_token_carries_no_tier():
    import uuid
    claims = auth.decode_token(auth.make_token(uuid.uuid4(), "owner@example.com"))
    assert claims["email"] == "owner@example.com" and "tier" not in claims


def test_no_default_password_hint_in_frontend():
    for path in (ROOT / "frontend" / "src").rglob("*.js*"):
        assert "admin123" not in path.read_text(encoding="utf-8"), path


def test_admin_password_follows_env():
    class Row:
        password_hash = auth.hash_password("old-pass")
    row = Row()
    assert auth._sync_admin_password(row, "new-pass") is True
    assert auth.verify_password("new-pass", row.password_hash)
    assert auth._sync_admin_password(row, "new-pass") is False


def test_env_example_leaves_secrets_blank():
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip()
    assert values.get("JWT_SECRET_KEY") == "" and values.get("ADMIN_PASSWORD") == ""
