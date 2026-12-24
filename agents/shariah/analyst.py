"""
The per-stock Claude call (map step). One isolated request per stock: the
static, versioned system prompt (cached) + that stock's evidence pack.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from functools import lru_cache

from agents import claude_client
from agents.shariah.schemas import ShariahVerdict

STAGE = "shariah_analyst"
_PROMPT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "prompts", "shariah_stock_analyst.md")


@lru_cache(maxsize=1)
def load_prompt() -> tuple[str, str, str]:
    """(system_text, version, sha256). Front matter is stripped from the text
    sent to the model but its `version` pins the run."""
    with open(_PROMPT_PATH, encoding="utf-8") as f:
        raw = f.read()
    version = "0"
    body = raw
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.S)
    if m:
        body = raw[m.end():]
        vm = re.search(r"^version:\s*(\S+)", m.group(1), re.M)
        if vm:
            version = vm.group(1)
    body = body.strip()
    return body, version, hashlib.sha256(body.encode("utf-8")).hexdigest()


def user_message(pack_text: str, symbol: str) -> str:
    return (f"{pack_text}\n\n"
            f"Write the verdict for {symbol} using only the evidence pack above. "
            f"Set `symbol` to \"{symbol}\".")


def repair_message(pack_text: str, symbol: str, previous: dict, issues: str) -> str:
    prev = json.dumps(previous, ensure_ascii=False, sort_keys=True)
    return (f"{pack_text}\n\n"
            f"Your previous verdict for {symbol} was:\n{prev}\n\n"
            f"{issues}\n\n"
            f"Return the corrected verdict for {symbol}.")


async def analyze(user_text: str, *, model: str | None = None, effort: str | None = None):
    system, _, _ = load_prompt()
    return await claude_client.structured_async(STAGE, system, user_text, ShariahVerdict,
                                                max_tokens=16000, model=model, effort=effort)


def batch_params(user_text: str, *, model: str | None = None, effort: str | None = None) -> dict:
    system, _, _ = load_prompt()
    return claude_client.batch_request_params(STAGE, system, user_text, ShariahVerdict,
                                              max_tokens=16000, model=model, effort=effort)
