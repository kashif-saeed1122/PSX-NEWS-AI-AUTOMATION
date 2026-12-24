"""
One shared Claude client + per-stage model routing for every LLM call in the app.

Principle: the strongest model where a wrong call costs money (the BUY/AVOID
judgement), cheap models for high-volume filtering and formatting. Numbers and
checks are computed in Python, never by a model.

Stage map defaults live in STAGE_DEFAULTS; an admin can override any stage at
runtime via app_settings key `llm_stages` ({stage: {model, effort}}).

Current-API notes baked in here:
  * No `temperature` / `budget_tokens` — both are rejected (400) by current
    Claude models. Depth is controlled with `output_config.effort`.
  * Opus 5.5 defaults to effort `medium`, so effort is always sent explicitly.
  * Structured output via `messages.parse(output_format=PydanticModel)` —
    the response is schema-validated; no brace-scanning of free text.
  * The stable system prompt is sent with `cache_control` so repeated per-stock
    calls read it from the prompt cache.
  * `stop_reason == "refusal"` is checked before reading output; live calls on
    models that support it opt into the server-side refusal fallback.

Credentials: the zero-argument client reads ANTHROPIC_API_KEY, or a local
`ant auth login` profile.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Type, TypeVar

import anthropic
from pydantic import BaseModel

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# ─── Model catalog + stage map ───────────────────────────────────

OPUS   = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU  = "claude-haiku-5-5"
FABLE  = "claude-fable-5-2"

CLAUDE_MODELS = [OPUS, SONNET, HAIKU, FABLE]
EFFORTS = ["low", "medium", "high", "xhigh", "max"]

STAGE_DEFAULTS: dict[str, dict[str, str]] = {
    # Trading judgement — strongest model.
    "shariah_analyst":  {"model": OPUS,   "effort": "high"},
    "stock_picker":     {"model": OPUS,   "effort": "high"},
    "deep_dive":        {"model": OPUS,   "effort": "high"},
    # Reasoning / writing without the trading call — mid tier.
    "news_analyst":     {"model": SONNET, "effort": "medium"},
    "content_writer":   {"model": SONNET, "effort": "medium"},
    "post_composer":    {"model": SONNET, "effort": "medium"},
    "nccpl_ocr":        {"model": SONNET, "effort": "medium"},
    "sector_narrative": {"model": SONNET, "effort": "medium"},
    # High-volume, simple — cheapest model.
    "triage":           {"model": HAIKU,  "effort": "low"},
    "news_tagging":     {"model": HAIKU,  "effort": "low"},
    "post_generator":   {"model": HAIKU,  "effort": "low"},
}

# USD per 1M tokens: (input, output, cache_read). Haiku prices are for prompts
# up to 100K tokens. Cache WRITES (5-minute TTL) bill at 1.25x input; the
# Message Batches API takes 50% off every meter (the discounts stack).
# Verify against the live pricing page when prices change.
CACHE_WRITE_MULT = 1.25
BATCH_DISCOUNT = 0.5
PRICING: dict[str, tuple[float, float, float]] = {
    OPUS:   (4.00, 20.00, 0.20),
    SONNET: (2.00, 10.00, 0.10),
    HAIKU:  (0.10, 0.50, 0.01),
    FABLE:  (8.00, 40.00, 0.20),
}

# Models that accept the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = {OPUS, SONNET, FABLE}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

_SETTING_KEY = "llm_stages"
_stage_cache: dict[str, Any] = {"ts": 0.0, "val": None}
_STAGE_TTL = 60.0


def stage_overrides() -> dict:
    """Admin overrides from app_settings (cached for a minute)."""
    now = time.time()
    if _stage_cache["val"] is not None and now - _stage_cache["ts"] < _STAGE_TTL:
        return _stage_cache["val"]
    val: dict = {}
    try:
        from db.session import SessionLocal
        from db.models import AppSetting
        with SessionLocal() as s:
            row = s.get(AppSetting, _SETTING_KEY)
            val = dict(row.value or {}) if row else {}
    except Exception as e:  # DB down must never break model routing
        logger.debug("llm_stages read failed: %s", e)
    _stage_cache.update(ts=now, val=val)
    return val


def clear_stage_cache() -> None:
    _stage_cache.update(ts=0.0, val=None)


def stage_config(stage: str) -> dict[str, str]:
    """{model, effort} for a stage: admin override > default."""
    base = dict(STAGE_DEFAULTS.get(stage, {"model": OPUS, "effort": "high"}))
    ov = stage_overrides().get(stage) or {}
    if ov.get("model") in CLAUDE_MODELS:
        base["model"] = ov["model"]
    if ov.get("effort") in EFFORTS:
        base["effort"] = ov["effort"]
    return base


def all_stage_configs() -> dict[str, dict[str, str]]:
    return {s: stage_config(s) for s in STAGE_DEFAULTS}


def cost_breakdown(model: str, *, uncached_in: int = 0, cache_write: int = 0, cache_read: int = 0,
                   output: int = 0, batch: bool = False) -> dict:
    """USD per meter for one call (or a sum of calls on one model + billing
    mode). `output` includes thinking tokens — the API bills them as output."""
    pin, pout, pread = PRICING.get(model, PRICING[OPUS])
    mult = BATCH_DISCOUNT if batch else 1.0
    parts = {
        "input":       uncached_in * pin / 1e6 * mult,
        "cache_write": cache_write * pin * CACHE_WRITE_MULT / 1e6 * mult,
        "cache_read":  cache_read * pread / 1e6 * mult,
        "output":      output * pout / 1e6 * mult,
    }
    out = {k: round(v, 8) for k, v in parts.items()}
    out["total"] = round(sum(parts.values()), 8)
    out["rates_per_mtok"] = {"input": pin * mult, "cache_write": pin * CACHE_WRITE_MULT * mult,
                             "cache_read": pread * mult, "output": pout * mult}
    out["billing"] = "batch" if batch else "live"
    return out


def estimate_cost(model: str, tokens_in: int, tokens_out: int, tokens_cached: int = 0,
                  tokens_cache_write: int = 0, batch: bool = False) -> float:
    return cost_breakdown(model, uncached_in=tokens_in, cache_write=tokens_cache_write,
                          cache_read=tokens_cached, output=tokens_out, batch=batch)["total"]


def usage_meters(usage) -> dict:
    """The four billing meters from an API `usage` object."""
    return {
        "uncached_in": getattr(usage, "input_tokens", 0) or 0,
        "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0,
        "cache_read":  getattr(usage, "cache_read_input_tokens", 0) or 0,
        "output":      getattr(usage, "output_tokens", 0) or 0,
    }


# ─── Errors + result ─────────────────────────────────────────────

class LlmError(RuntimeError):
    """Any call that did not produce a usable structured result."""


class LlmRefusal(LlmError):
    pass


class LlmTruncated(LlmError):
    pass


@dataclass
class StructuredResult:
    parsed: Any
    model: str
    effort: str
    served_model: str
    stop_reason: str
    request_id: Optional[str]
    tokens_in: int              # uncached input only
    tokens_out: int             # output incl. thinking
    tokens_cached: int          # cache reads
    latency_ms: Optional[int]
    raw_json: dict = field(default_factory=dict)
    tokens_cache_write: int = 0
    billing: str = "live"       # live | batch

    @property
    def cost(self) -> dict:
        return cost_breakdown(self.served_model or self.model, uncached_in=self.tokens_in,
                              cache_write=self.tokens_cache_write, cache_read=self.tokens_cached,
                              output=self.tokens_out, batch=self.billing == "batch")

    @property
    def cost_usd(self) -> float:
        return self.cost["total"]


# ─── Clients ─────────────────────────────────────────────────────

_sync_client: Optional[anthropic.Anthropic] = None
_async_client: Optional[anthropic.AsyncAnthropic] = None


def client() -> anthropic.Anthropic:
    global _sync_client
    if _sync_client is None:
        _sync_client = anthropic.Anthropic(max_retries=4)
    return _sync_client


def async_client() -> anthropic.AsyncAnthropic:
    global _async_client
    if _async_client is None:
        _async_client = anthropic.AsyncAnthropic(max_retries=4)
    return _async_client


def _request_kwargs(model: str, effort: str, system: str, user: str, max_tokens: int,
                    cache_system: bool) -> dict:
    sys_block: dict = {"type": "text", "text": system}
    if cache_system:
        sys_block["cache_control"] = {"type": "ephemeral"}
    kw: dict = dict(
        model=model,
        max_tokens=max_tokens,
        system=[sys_block],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort},
    )
    if model in _FALLBACK_MODELS:
        kw["betas"] = [_FALLBACK_BETA]
        kw["fallbacks"] = "default"
    return kw


def _finish(resp, model: str, effort: str, t0: float) -> StructuredResult:
    stop = getattr(resp, "stop_reason", None) or ""
    if stop == "refusal":
        details = getattr(resp, "stop_details", None)
        cat = getattr(details, "category", None) if details else None
        raise LlmRefusal(f"model refused (category={cat})")
    if stop == "max_tokens":
        raise LlmTruncated("output hit max_tokens before the JSON was complete")
    parsed = getattr(resp, "parsed_output", None)
    if parsed is None:
        raise LlmError(f"no structured output (stop_reason={stop})")
    m = usage_meters(resp.usage)
    return StructuredResult(
        parsed=parsed,
        model=model,
        effort=effort,
        served_model=getattr(resp, "model", model) or model,
        stop_reason=stop,
        request_id=getattr(resp, "_request_id", None),
        tokens_in=m["uncached_in"],
        tokens_out=m["output"],
        tokens_cached=m["cache_read"],
        tokens_cache_write=m["cache_write"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        raw_json=parsed.model_dump(mode="json") if isinstance(parsed, BaseModel) else {},
    )


def structured(stage: str, system: str, user: str, schema: Type[T], *,
               max_tokens: int = 16000, cache_system: bool = True,
               model: Optional[str] = None, effort: Optional[str] = None) -> StructuredResult:
    """Sync structured call. `model`/`effort` override the stage map (used for
    per-user overrides on user-facing endpoints)."""
    cfg = stage_config(stage)
    model = model or cfg["model"]
    effort = effort or cfg["effort"]
    kw = _request_kwargs(model, effort, system, user, max_tokens, cache_system)
    t0 = time.perf_counter()
    if "betas" in kw:
        resp = client().beta.messages.parse(output_format=schema, **kw)
    else:
        resp = client().messages.parse(output_format=schema, **kw)
    return _finish(resp, model, effort, t0)


async def structured_async(stage: str, system: str, user: str, schema: Type[T], *,
                           max_tokens: int = 16000, cache_system: bool = True,
                           model: Optional[str] = None, effort: Optional[str] = None) -> StructuredResult:
    cfg = stage_config(stage)
    model = model or cfg["model"]
    effort = effort or cfg["effort"]
    kw = _request_kwargs(model, effort, system, user, max_tokens, cache_system)
    t0 = time.perf_counter()
    if "betas" in kw:
        resp = await async_client().beta.messages.parse(output_format=schema, **kw)
    else:
        resp = await async_client().messages.parse(output_format=schema, **kw)
    return _finish(resp, model, effort, t0)


def structured_stream(stage: str, system: str, user: str, schema: Type[T], *,
                      max_tokens: int = 64000, cache_system: bool = True,
                      model: Optional[str] = None, effort: Optional[str] = None) -> StructuredResult:
    """Streaming structured call for large outputs (the 40-pick TradingReport,
    the long-form content bundle) — avoids HTTP timeouts on big max_tokens."""
    cfg = stage_config(stage)
    model = model or cfg["model"]
    effort = effort or cfg["effort"]
    kw = _request_kwargs(model, effort, system, user, max_tokens, cache_system)
    t0 = time.perf_counter()
    if "betas" in kw:
        with client().beta.messages.stream(output_format=schema, **kw) as s:
            resp = s.get_final_message()
    else:
        with client().messages.stream(output_format=schema, **kw) as s:
            resp = s.get_final_message()
    if getattr(resp, "parsed_output", None) is None and getattr(resp, "stop_reason", "") not in ("refusal", "max_tokens"):
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        try:
            resp.parsed_output = schema.model_validate_json(text)  # type: ignore[attr-defined]
        except Exception as e:
            raise LlmError(f"stream produced unparseable output: {e}") from e
    return _finish(resp, model, effort, t0)


def batch_request_params(stage: str, system: str, user: str, schema: Type[BaseModel], *,
                         max_tokens: int = 16000, model: Optional[str] = None,
                         effort: Optional[str] = None) -> dict:
    """Params for one Message Batches entry (50% cheaper, async). Batches reject
    the `fallbacks` parameter, so it is omitted; a refused item is retried live
    by the orchestrator."""
    cfg = stage_config(stage)
    model = model or cfg["model"]
    effort = effort or cfg["effort"]
    return dict(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
        },
    )
