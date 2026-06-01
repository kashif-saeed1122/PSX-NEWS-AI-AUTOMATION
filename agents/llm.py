"""
LLM factories for the PSX crew.

CrewAI 1.x uses LiteLLM under the hood — OPENAI_API_KEY is picked up
automatically from the environment.
"""

from crewai import LLM


def gpt_mini(temperature: float = 0.2) -> LLM:
    """Cheap, fast model for News Analyst, Scout, and Content Writer."""
    return LLM(
        model="gpt-4.1-mini",
        temperature=temperature,
        max_tokens=4000,
    )


def gpt_4o(temperature: float = 0.2) -> LLM:
    """Stronger reasoning + strict JSON for the Stock Picker.

    Strict JSON schema mode is set per-task via output_pydantic — no need to
    pass response_format here.
    """
    return LLM(
        model="gpt-4o",
        temperature=temperature,
        max_tokens=8000,
    )
