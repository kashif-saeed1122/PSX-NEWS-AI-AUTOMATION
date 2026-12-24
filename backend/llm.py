"""
LLM provider switch + monthly usage limits for the per-request AI endpoints.

- Admin picks a global default provider/model (stored in app_settings); any
  user can be given a per-user override (users.llm_provider/llm_model).
- Claude (Anthropic) is the default provider: Opus 5.5 for the trading
  judgement endpoints. OpenAI stays selectable. Credentials come from
  ANTHROPIC_API_KEY (or a local `ant auth login` profile); a clear 503 is
  raised when none are configured.
- Current Claude models reject `temperature`, so it is only sent to OpenAI.
  Claude Opus/Sonnet 5.5 always think, and thinking counts toward max_tokens,
  so the Anthropic path enforces a generous floor.
- Rate limits meter two buckets per calendar month: 'deep' and 'selected'.
  Admins are exempt.
"""
import os
import json
from datetime import datetime

from fastapi import HTTPException

from db.session import SessionLocal
from db.models import AppSetting, UsageCounter


# ── Catalog ───────────────────────────────────────────────────────

PROVIDER_MODELS = {
    "openai":    ["gpt-4.1", "gpt-4.1-mini", "gpt-4o", "gpt-4o-mini"],
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
}

DEFAULT_PROVIDER = "anthropic"
DEFAULT_MODEL    = "claude-opus-5-5"
# Effort per Claude model for these single-shot endpoints (judgement → high).
_CLAUDE_EFFORT = {"claude-opus-5-5": "high", "claude-fable-5-2": "high",
                  "claude-sonnet-5-5": "medium", "claude-haiku-5-5": "low"}
_CLAUDE_MIN_MAX_TOKENS = 16000
DEFAULT_CAPS     = {"deep": 10, "selected": 20}
# Per-user, per-DAY caps for the heavy pipeline triggers (vs. the monthly
# DEFAULT_CAPS above which meter the AI analysis buckets).
DEFAULT_DAILY_CAPS = {"full_run": 5, "data_fetch": 5}

_SETTING_DEFAULT = "llm_default"
_SETTING_CAPS    = "rate_limits"

# Tiny in-process cache so we don't hit the DB on every AI call.
_cache: dict = {}


def is_valid_model(provider: str, model: str) -> bool:
    return model in PROVIDER_MODELS.get((provider or "").lower(), [])


# ── App settings (default model + caps) ───────────────────────────

def _read_setting(key: str):
    with SessionLocal() as s:
        row = s.get(AppSetting, key)
        return row.value if row else None


def _write_setting(key: str, value: dict):
    with SessionLocal() as s:
        row = s.get(AppSetting, key)
        if row:
            row.value = value
        else:
            s.add(AppSetting(key=key, value=value))
        s.commit()
    _cache.pop(key, None)


def get_default() -> dict:
    """Global default {provider, model}. Falls back to Claude Opus 5.5."""
    if _SETTING_DEFAULT not in _cache:
        val = _read_setting(_SETTING_DEFAULT) or {}
        _cache[_SETTING_DEFAULT] = {
            "provider": val.get("provider", DEFAULT_PROVIDER),
            "model":    val.get("model",    DEFAULT_MODEL),
        }
    return _cache[_SETTING_DEFAULT]


def set_default(provider: str, model: str) -> dict:
    provider = (provider or "").lower()
    if not is_valid_model(provider, model):
        raise HTTPException(400, f"Unknown model '{model}' for provider '{provider}'.")
    val = {"provider": provider, "model": model}
    _write_setting(_SETTING_DEFAULT, val)
    return val


def get_caps() -> dict:
    if _SETTING_CAPS not in _cache:
        val = _read_setting(_SETTING_CAPS) or {}
        _cache[_SETTING_CAPS] = {
            "deep":     int(val.get("deep",     DEFAULT_CAPS["deep"])),
            "selected": int(val.get("selected", DEFAULT_CAPS["selected"])),
        }
    return _cache[_SETTING_CAPS]


def set_caps(deep: int, selected: int) -> dict:
    val = {"deep": int(deep), "selected": int(selected)}
    _write_setting(_SETTING_CAPS, val)
    return val


def resolve_llm(user) -> tuple[str, str]:
    """(provider, model) for this user: per-user override → global default."""
    prov = getattr(user, "llm_provider", None)
    mdl  = getattr(user, "llm_model", None)
    if prov and mdl and is_valid_model(prov, mdl):
        return prov.lower(), mdl
    d = get_default()
    return d["provider"], d["model"]


# ── Completions ───────────────────────────────────────────────────

def _openai_client():
    from openai import OpenAI
    return OpenAI(api_key=os.getenv("OPENAI_API_KEY"))


def _anthropic_client():
    try:
        from agents import claude_client
    except ImportError:
        raise HTTPException(503, "Anthropic not configured — run `pip install anthropic`.")
    try:
        return claude_client.client()
    except Exception as e:  # e.g. no resolvable credentials
        raise HTTPException(503, f"Claude not configured — set ANTHROPIC_API_KEY in .env ({e}).")


def _claude_create(**kw):
    import anthropic
    try:
        return _anthropic_client().messages.create(**kw)
    except anthropic.AuthenticationError:
        raise HTTPException(503, "Claude credentials were rejected — check ANTHROPIC_API_KEY.")


def _claude_kwargs(model: str, system: str, user: str, max_tokens: int) -> dict:
    return dict(
        model=model,
        max_tokens=max(max_tokens, _CLAUDE_MIN_MAX_TOKENS),
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": _CLAUDE_EFFORT.get(model, "medium")},
    )


def _claude_text(msg) -> str:
    if getattr(msg, "stop_reason", None) == "refusal":
        raise HTTPException(502, "Claude declined this request.")
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()


def complete_json(provider: str, model: str, system: str, user: str,
                  temperature: float = 0.15, max_tokens: int = 1500) -> tuple[dict, int]:
    """Return (parsed_json, tokens_used)."""
    provider = (provider or DEFAULT_PROVIDER).lower()

    if provider == "openai":
        client = _openai_client()
        resp = client.chat.completions.create(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system},
                {"role": "user",   "content": user},
            ],
        )
        content = resp.choices[0].message.content
        return json.loads(content), (resp.usage.total_tokens if resp.usage else 0)

    if provider == "anthropic":
        msg = _claude_create(**_claude_kwargs(
            model, system + "\n\nReturn ONLY valid JSON — no markdown, no prose.", user, max_tokens))
        text = _claude_text(msg)
        # Be forgiving if the model wraps the JSON in stray text.
        if not text.startswith("{"):
            i, j = text.find("{"), text.rfind("}")
            if i != -1 and j != -1:
                text = text[i:j + 1]
        tokens = (msg.usage.input_tokens + msg.usage.output_tokens) if getattr(msg, "usage", None) else 0
        return json.loads(text), tokens

    raise HTTPException(400, f"Unknown provider '{provider}'.")


def complete_text(provider: str, model: str, system: str, user: str,
                  temperature: float = 0.7, max_tokens: int = 600) -> str:
    provider = (provider or DEFAULT_PROVIDER).lower()

    if provider == "openai":
        client = _openai_client()
        resp = client.chat.completions.create(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user",   "content": user},
            ],
        )
        return resp.choices[0].message.content.strip()

    if provider == "anthropic":
        return _claude_text(_claude_create(**_claude_kwargs(model, system, user, max_tokens)))

    raise HTTPException(400, f"Unknown provider '{provider}'.")


# ── Rate limiting ─────────────────────────────────────────────────

def _period() -> str:
    return datetime.now().strftime("%Y-%m")


def enforce_and_count(user, kind: str) -> None:
    """Raise 429 if the user is at their monthly cap for `kind`, else +1.
    Admins are exempt and never counted."""
    if getattr(user, "is_admin", False):
        return
    cap = get_caps().get(kind, 0)
    period = _period()
    with SessionLocal() as s:
        row = s.get(UsageCounter, (user.id, period, kind))
        used = row.count if row else 0
        if used >= cap:
            raise HTTPException(
                429,
                f"Monthly {kind} analysis limit reached ({cap}). Resets on the 1st.",
            )
        if row:
            row.count = used + 1
        else:
            s.add(UsageCounter(user_id=user.id, period=period, kind=kind, count=1))
        s.commit()


def usage_counts(user_id) -> dict:
    """Current-month {deep, selected} used counts for one user (admin views)."""
    period = _period()
    out = {"deep": 0, "selected": 0}
    with SessionLocal() as s:
        for kind in ("deep", "selected"):
            row = s.get(UsageCounter, (user_id, period, kind))
            if row:
                out[kind] = row.count
    return out


def usage_summary(user) -> dict:
    """For /auth/me — used + cap per bucket; admins are unlimited."""
    caps = get_caps()
    counts = usage_counts(user.id)
    admin = bool(getattr(user, "is_admin", False))
    return {
        kind: {
            "used": counts[kind],
            "cap":  None if admin else caps.get(kind, 0),
        }
        for kind in ("deep", "selected")
    }


# ── Daily rate limiting (pipeline triggers) ───────────────────────

def _day() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def enforce_and_count_daily(user, kind: str, cap: int | None = None) -> None:
    """Raise 429 if the user hit today's cap for `kind`, else +1. Admins are
    exempt and never counted. `kind` ∈ {'full_run', 'data_fetch'}; the daily
    bucket keys off period='YYYY-MM-DD' in the same usage_counters table."""
    if getattr(user, "is_admin", False):
        return
    if cap is None:
        cap = DEFAULT_DAILY_CAPS.get(kind, 0)
    period = _day()
    with SessionLocal() as s:
        row = s.get(UsageCounter, (user.id, period, kind))
        used = row.count if row else 0
        if used >= cap:
            raise HTTPException(
                429,
                f"Daily limit reached ({cap}/day for '{kind.replace('_', ' ')}'). Resets at midnight.",
            )
        if row:
            row.count = used + 1
        else:
            s.add(UsageCounter(user_id=user.id, period=period, kind=kind, count=1))
        s.commit()


def daily_usage(user) -> dict:
    """Today's {full_run, data_fetch} used/cap for one user (admins unlimited).
    Drives the 'N/5 today' indicators on the Pipeline page."""
    period = _day()
    admin = bool(getattr(user, "is_admin", False))
    out: dict = {}
    with SessionLocal() as s:
        for kind, cap in DEFAULT_DAILY_CAPS.items():
            row = s.get(UsageCounter, (user.id, period, kind))
            out[kind] = {"used": row.count if row else 0, "cap": None if admin else cap}
    return out
