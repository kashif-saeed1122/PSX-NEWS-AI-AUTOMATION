"""
agents/shariah — Shariah KSE-100 universe + grounded per-stock analysis engine.

Pipeline per stock (each stage persisted, resumable):
    data_ready -> features_ready -> evidence_ready -> llm_done -> validated
then a deterministic reduce step ranks validated verdicts overall + per sector.

Pure modules (no DB, unit-tested): features, news_weighting, validator, ranker,
and the numbering/diff helpers in universe.
"""

FEATURE_VERSION = "f1.0"
MAX_SESSIONS = 200          # candle window per stock
MIN_SESSIONS_FULL = 120     # below this, long-horizon features are missing → confidence capped
NEWS_LOOKBACK_DAYS = 30
