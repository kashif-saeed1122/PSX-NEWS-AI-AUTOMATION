"""
LLM factories for the PSX crew.

CrewAI 1.x uses LiteLLM under the hood — OPENAI_API_KEY is picked up
automatically from the environment.
"""

from crewai import LLM


def gpt_mini(temperature: float = 0.2, max_tokens: int = 4000) -> LLM:
    """Cheap, fast model for News Analyst, Triage, and Content Writer.

    `max_tokens` is the OUTPUT budget — raise it for agents that emit large
    structured output (the News briefing and the long-form Content report);
    keep it small for terse output (Triage verdicts) to control cost.
    """
    return LLM(
        model="gpt-4.1-mini",
        temperature=temperature,
        max_tokens=max_tokens,
    )


def gpt_4o(temperature: float = 0.2) -> LLM:
    """Stronger reasoning + strict JSON for the Stock Picker.

    Strict JSON schema mode is set per-task via output_pydantic — no need to
    pass response_format here.
    """
    return LLM(
        model="gpt-4o",
        temperature=temperature,
        # Deeper 6-step reasoning chains across 40 picks (BUYs verbose, AVOIDs
        # terse) need headroom — 16384 is gpt-4o's max output.
        max_tokens=16000,
    )
