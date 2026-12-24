"""SQLAlchemy models for the PSX dashboard.

Five domains:
    A. Market data           — stocks, stock_prices, intraday_ticks, index_snapshots
    B. NCCPL + News          — nccpl_signals, news_articles
    C. AI outputs            — pipeline_runs, news_briefings, news_stories,
                               trading_reports, picks, pick_outcomes
    D. Users + billing       — users, subscriptions, payments
    E. Alerts + watchlists   — watchlists, alerts, alert_deliveries, user_portfolios
"""
from __future__ import annotations

import uuid
from datetime import datetime, date
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base for every model. Alembic discovers tables via this."""
    pass


# ═══════════════════════════════════════════════════════════════════
#   A.  MARKET DATA
# ═══════════════════════════════════════════════════════════════════


class Stock(Base):
    __tablename__ = "stocks"

    symbol:    Mapped[str]            = mapped_column(String(20),  primary_key=True)
    company:   Mapped[Optional[str]]  = mapped_column(String(255))
    sector:    Mapped[Optional[str]]  = mapped_column(String(64))
    listed_in: Mapped[list[str]]      = mapped_column(ARRAY(String), default=list)
    shariah:   Mapped[bool]           = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime]      = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class StockPrice(Base):
    """Daily OHLCV. Replaces price_history.json."""
    __tablename__ = "stock_prices"

    symbol:     Mapped[str]   = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    ts:         Mapped[date]  = mapped_column(Date, primary_key=True)
    open:       Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    high:       Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    low:        Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    close:      Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    ldcp:       Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    volume:     Mapped[Optional[int]]   = mapped_column(BigInteger)
    change_pct: Mapped[Optional[float]] = mapped_column(Numeric(6, 2))
    # 'psx' = daily portal scrape (authoritative for its session),
    # 'yf'  = yfinance backfill. PSX wins when both exist for a day.
    source:     Mapped[str]   = mapped_column(String(8), default="psx", server_default="psx")

    __table_args__ = (
        Index("ix_stock_prices_symbol_ts_desc", "symbol", ts.desc()),
    )


class IntradayTick(Base):
    """Minute-level prices for the alerts engine. Add monthly partitions later."""
    __tablename__ = "intraday_ticks"

    id:     Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str]      = mapped_column(String(20), ForeignKey("stocks.symbol"))
    ts:     Mapped[datetime] = mapped_column(DateTime(timezone=True))
    price:  Mapped[float]    = mapped_column(Numeric(12, 4))
    volume: Mapped[Optional[int]] = mapped_column(BigInteger)

    __table_args__ = (
        Index("ix_intraday_ticks_symbol_ts_desc", "symbol", ts.desc()),
    )


class IndexSnapshot(Base):
    __tablename__ = "index_snapshots"

    index_name: Mapped[str]            = mapped_column(String(32), primary_key=True)
    ts:         Mapped[date]           = mapped_column(Date, primary_key=True)
    level:      Mapped[Optional[float]] = mapped_column(Numeric(14, 4))
    change_pct: Mapped[Optional[float]] = mapped_column(Numeric(6, 2))


# ═══════════════════════════════════════════════════════════════════
#   B.  NCCPL  +  NEWS
# ═══════════════════════════════════════════════════════════════════


class NccplSignal(Base):
    """Combined insider + FIPI signals."""
    __tablename__ = "nccpl_signals"

    id:        Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol:    Mapped[str]      = mapped_column(String(20), ForeignKey("stocks.symbol"))
    source:    Mapped[str]      = mapped_column(String(16))   # 'insider' | 'fipi'
    direction: Mapped[str]      = mapped_column(String(16))   # 'BUY' | 'SELL' | 'ACTIVITY'
    strength:  Mapped[str]      = mapped_column(String(16))   # VERY_HIGH | HIGH | MEDIUM | LOW
    value_pkr: Mapped[Optional[int]] = mapped_column(BigInteger)
    summary:   Mapped[str]      = mapped_column(Text)
    filed_at:  Mapped[datetime] = mapped_column(DateTime(timezone=True))
    doc_id:    Mapped[str]      = mapped_column(String(64))

    __table_args__ = (
        UniqueConstraint("source", "doc_id", name="uq_nccpl_source_doc"),
        Index("ix_nccpl_symbol_filed_at_desc", "symbol", filed_at.desc()),
    )


class NccplInsiderTransaction(Base):
    """Row-level insider disclosure (one row per PSX filing).

    Drives the Insider Transactions table on the NCCPL page. Keyed by the PSX
    document id; falls back to a hash when doc_id is missing so the upsert
    still dedupes."""
    __tablename__ = "nccpl_insider_transactions"

    id:               Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    doc_key:          Mapped[str]      = mapped_column(String(96), unique=True)
    symbol:           Mapped[str]      = mapped_column(String(20), ForeignKey("stocks.symbol"))
    company:          Mapped[Optional[str]] = mapped_column(String(255))
    title:            Mapped[Optional[str]] = mapped_column(Text)
    filed_date:       Mapped[Optional[str]] = mapped_column(String(32))   # human-readable PSX date
    transaction_date: Mapped[Optional[str]] = mapped_column(String(32))   # OCR-extracted, if any
    action:           Mapped[str]      = mapped_column(String(16))        # BUY | SELL | UNKNOWN
    person:           Mapped[Optional[str]] = mapped_column(String(255))
    role:             Mapped[Optional[str]] = mapped_column(String(128))
    quantity:         Mapped[Optional[int]] = mapped_column(BigInteger)
    price:            Mapped[Optional[float]] = mapped_column(Numeric(14, 4))
    value:            Mapped[Optional[float]] = mapped_column(Numeric(18, 2))
    market:           Mapped[Optional[str]] = mapped_column(String(16))
    signal_strength:  Mapped[Optional[str]] = mapped_column(String(16))   # VERY_HIGH | HIGH | MEDIUM | LOW
    doc_id:           Mapped[Optional[str]] = mapped_column(String(64))
    pdf_url:          Mapped[Optional[str]] = mapped_column(Text)
    gif_url:          Mapped[Optional[str]] = mapped_column(Text)
    ocr_source:       Mapped[Optional[str]] = mapped_column(String(32))
    filed_at:         Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_nccpl_ins_tx_filed_at_desc", filed_at.desc()),
        Index("ix_nccpl_ins_tx_symbol_filed_desc", "symbol", filed_at.desc()),
    )


class NewsArticle(Base):
    __tablename__ = "news_articles"

    id:           Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source:       Mapped[str]      = mapped_column(String(64))
    title:        Mapped[str]      = mapped_column(Text)
    summary:      Mapped[Optional[str]]  = mapped_column(Text)
    url:          Mapped[Optional[str]]  = mapped_column(Text)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    sectors:      Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    companies:    Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    url_hash:     Mapped[str]      = mapped_column(String(64), unique=True)
    ingested_at:  Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_news_published_at_desc", published_at.desc()),
        Index("ix_news_sectors_gin",   "sectors",   postgresql_using="gin"),
        Index("ix_news_companies_gin", "companies", postgresql_using="gin"),
    )


# ═══════════════════════════════════════════════════════════════════
#   C.  AI OUTPUTS  (the track record lives here)
# ═══════════════════════════════════════════════════════════════════


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id:          Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_at:      Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())
    mode:        Mapped[str]       = mapped_column(String(16))   # 'legacy' | 'crewai' (historical) | 'claude'
    tokens_used: Mapped[Optional[int]] = mapped_column(Integer)
    usage:       Mapped[dict]      = mapped_column(JSONB, default=dict)   # per-stage meters + cost
    cost_usd:    Mapped[Optional[float]] = mapped_column(Numeric(14, 8))
    status:      Mapped[str]       = mapped_column(String(16), default="ok")
    error:       Mapped[Optional[str]] = mapped_column(Text)


class NewsBriefing(Base):
    __tablename__ = "news_briefings"

    id:                  Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pipeline_run_id:     Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("pipeline_runs.id"))
    briefing_date:       Mapped[date]      = mapped_column(Date)
    overall_sentiment:   Mapped[str]       = mapped_column(String(16))
    sentiment_reasoning: Mapped[Optional[str]] = mapped_column(Text)
    macro_factors:       Mapped[dict]      = mapped_column(JSONB, default=dict)
    shariah_market_note: Mapped[Optional[str]] = mapped_column(Text)
    key_risks:           Mapped[list]      = mapped_column(JSONB, default=list)
    key_opportunities:   Mapped[list]      = mapped_column(JSONB, default=list)

    __table_args__ = (
        Index("ix_briefings_date_desc", briefing_date.desc()),
    )


class NewsStory(Base):
    __tablename__ = "news_stories"

    id:               Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    briefing_id:      Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("news_briefings.id", ondelete="CASCADE"))
    headline:         Mapped[str]      = mapped_column(Text)
    source:           Mapped[Optional[str]] = mapped_column(String(64))
    impact:           Mapped[str]      = mapped_column(String(16))     # POSITIVE | NEGATIVE | NEUTRAL
    impact_score:     Mapped[Optional[int]] = mapped_column(SmallInteger)
    reasoning_chain:  Mapped[list]     = mapped_column(JSONB, default=list)  # 5-step chain
    what:             Mapped[Optional[str]] = mapped_column(Text)
    why_it_matters:   Mapped[Optional[str]] = mapped_column(Text)
    second_order:     Mapped[Optional[str]] = mapped_column(Text)
    shariah_lens:     Mapped[Optional[str]] = mapped_column(Text)
    trader_action:    Mapped[Optional[str]] = mapped_column(Text)
    sectors:          Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    companies:        Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

    __table_args__ = (
        Index("ix_news_stories_briefing", "briefing_id"),
    )


class TradingReport(Base):
    __tablename__ = "trading_reports"

    id:                Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pipeline_run_id:   Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("pipeline_runs.id"))
    report_date:       Mapped[date]      = mapped_column(Date)
    session_bias:      Mapped[Optional[str]] = mapped_column(String(16))
    kse100_level:      Mapped[Optional[str]] = mapped_column(String(32))
    kse100_change_pct: Mapped[Optional[str]] = mapped_column(String(16))
    kmi30_level:       Mapped[Optional[str]] = mapped_column(String(32))
    market_breadth:    Mapped[Optional[str]] = mapped_column(String(64))
    summary:           Mapped[Optional[str]] = mapped_column(Text)
    macro_watch:       Mapped[Optional[str]] = mapped_column(Text)
    disclaimer:        Mapped[Optional[str]] = mapped_column(Text)

    __table_args__ = (
        Index("ix_trading_reports_date_desc", report_date.desc()),
    )


class Pick(Base):
    """Both BUYs and AVOIDs, both portfolios. One row per pick per report."""
    __tablename__ = "picks"

    id:                Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    report_id:         Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trading_reports.id", ondelete="CASCADE"))
    portfolio:         Mapped[str]       = mapped_column(String(16))   # 'conventional' | 'shariah'
    call_type:         Mapped[str]       = mapped_column(String(8))    # 'BUY' | 'AVOID'
    rank:              Mapped[int]       = mapped_column(SmallInteger)
    symbol:            Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"))
    sector:            Mapped[Optional[str]] = mapped_column(String(64))
    shariah_compliant: Mapped[bool]      = mapped_column(Boolean, default=False)
    kmi_index:         Mapped[Optional[str]] = mapped_column(String(16))   # KMI30 | KMIALLSHR | ''
    current_price:     Mapped[Optional[str]] = mapped_column(String(32))
    entry_range:       Mapped[Optional[str]] = mapped_column(String(64))
    target_price:      Mapped[Optional[str]] = mapped_column(String(32))
    stop_loss:         Mapped[Optional[str]] = mapped_column(String(32))
    upside_pct:        Mapped[Optional[str]] = mapped_column(String(16))
    holding_period:    Mapped[Optional[str]] = mapped_column(String(32))
    volume_today:      Mapped[Optional[str]] = mapped_column(String(32))
    volume_signal:     Mapped[Optional[str]] = mapped_column(String(32))
    confidence:        Mapped[Optional[str]] = mapped_column(String(16))   # HIGH | MEDIUM | LOW
    news_catalyst:     Mapped[Optional[str]] = mapped_column(Text)
    price_volume_reason: Mapped[Optional[str]] = mapped_column(Text)
    second_order_play: Mapped[Optional[str]] = mapped_column(Text)
    reasoning_chain:   Mapped[list]      = mapped_column(JSONB, default=list)  # 6-step chain (BUYs only)
    risk:              Mapped[Optional[str]] = mapped_column(Text)
    reason:            Mapped[Optional[str]] = mapped_column(Text)   # AVOID only
    risk_if_held:      Mapped[Optional[str]] = mapped_column(Text)   # AVOID only
    created_at:        Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_picks_symbol_created_desc", "symbol", created_at.desc()),
        Index("ix_picks_report_portfolio_type", "report_id", "portfolio", "call_type"),
        Index("ix_picks_confidence_call", "confidence", "call_type"),
    )


class PickOutcome(Base):
    """Result of each pick, updated by a daily cron after the next session closes."""
    __tablename__ = "pick_outcomes"

    pick_id:           Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("picks.id", ondelete="CASCADE"), primary_key=True)
    evaluated_on:      Mapped[date]      = mapped_column(Date)
    actual_change_pct: Mapped[Optional[float]] = mapped_column(Numeric(6, 2))
    result:            Mapped[str]       = mapped_column(String(16))   # CORRECT | WRONG | NEUTRAL | UNKNOWN
    hit_target:        Mapped[bool]      = mapped_column(Boolean, default=False)
    hit_stop_loss:     Mapped[bool]      = mapped_column(Boolean, default=False)
    days_to_target:    Mapped[Optional[int]] = mapped_column(SmallInteger)


class Post(Base):
    """A generated distribution post. One row per channel per generation.

    Replaces the old posts/*.txt files. The latest row per channel is what the
    Distribution page shows; history is retained for re-use / audit.
    """
    __tablename__ = "posts"

    id:           Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    report_id:    Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trading_reports.id", ondelete="SET NULL")
    )
    channel:      Mapped[str]      = mapped_column(String(24))   # facebook | free_whatsapp | paid_whatsapp | comprehensive
    content:      Mapped[str]      = mapped_column(Text)
    created_at:   Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_posts_channel_created_desc", "channel", created_at.desc()),
    )


# ═══════════════════════════════════════════════════════════════════
#   D.  USERS  +  BILLING
# ═══════════════════════════════════════════════════════════════════


class User(Base):
    __tablename__ = "users"

    id:            Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email:         Mapped[Optional[str]] = mapped_column(String(255), unique=True)
    phone:         Mapped[Optional[str]] = mapped_column(String(32),  unique=True)
    name:          Mapped[Optional[str]] = mapped_column(String(128))
    tier:          Mapped[str]       = mapped_column(String(16), default="free")  # free | basic | pro
    is_admin:      Mapped[bool]      = mapped_column(Boolean, default=False, server_default="false")
    # Grants access to the admin-only "best stocks to invest" screener. Admins
    # always have access; this flag lets an admin extend it to specific users.
    can_view_best_picks: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Per-user LLM override — NULL means "use the global default" (app_settings).
    llm_provider:  Mapped[Optional[str]] = mapped_column(String(16))   # openai | anthropic
    llm_model:     Mapped[Optional[str]] = mapped_column(String(64))
    password_hash: Mapped[Optional[str]] = mapped_column(String(255))
    created_at:    Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())


class Subscription(Base):
    __tablename__ = "subscriptions"

    id:         Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id:    Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    tier:       Mapped[str]       = mapped_column(String(16))
    started_at: Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime]  = mapped_column(DateTime(timezone=True))
    status:     Mapped[str]       = mapped_column(String(16), default="active")  # active | expired | cancelled

    __table_args__ = (
        Index("ix_subs_user_expires_desc", "user_id", expires_at.desc()),
    )


class AppSetting(Base):
    """Singleton-ish key/value store for platform-wide settings the admin edits
    at runtime (e.g. the default LLM provider/model, rate-limit caps)."""
    __tablename__ = "app_settings"

    key:        Mapped[str]      = mapped_column(String(64), primary_key=True)
    value:      Mapped[dict]     = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UsageCounter(Base):
    """Per-user AI/run usage tally for rate limiting. One row per
    (user, period, kind).
      • Monthly buckets: period = 'YYYY-MM'; kind = 'deep' | 'selected'.
      • Daily buckets:   period = 'YYYY-MM-DD'; kind = 'full_run' | 'data_fetch'.
    period is String(10) so it holds either form."""
    __tablename__ = "usage_counters"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    period:  Mapped[str]       = mapped_column(String(10), primary_key=True)
    kind:    Mapped[str]       = mapped_column(String(16), primary_key=True)
    count:   Mapped[int]       = mapped_column(Integer, default=0)


class Payment(Base):
    __tablename__ = "payments"

    id:         Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id:    Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    amount_pkr: Mapped[int]       = mapped_column(Integer)
    method:     Mapped[str]       = mapped_column(String(16))    # jazzcash | easypaisa | bank | card
    txn_ref:    Mapped[str]       = mapped_column(String(128), unique=True)
    status:     Mapped[str]       = mapped_column(String(16), default="pending")
    paid_at:    Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


# ═══════════════════════════════════════════════════════════════════
#   E.  ALERTS  +  WATCHLISTS
# ═══════════════════════════════════════════════════════════════════


class Watchlist(Base):
    __tablename__ = "watchlists"

    user_id:  Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    symbol:   Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    added_at: Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())


class Alert(Base):
    __tablename__ = "alerts"

    id:            Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id:       Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    symbol:        Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"))
    condition:     Mapped[str]       = mapped_column(String(32))  # entry_zone | stop_loss | target | price_above | price_below
    params:        Mapped[dict]      = mapped_column(JSONB, default=dict)
    active:        Mapped[bool]      = mapped_column(Boolean, default=True)
    last_fired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at:    Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_alerts_active_symbol", "active", "symbol"),
        Index("ix_alerts_user", "user_id"),
    )


class AlertDelivery(Base):
    __tablename__ = "alert_deliveries"

    id:        Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    alert_id:  Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("alerts.id", ondelete="CASCADE"))
    fired_at:  Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    channel:   Mapped[str]      = mapped_column(String(16))    # push | whatsapp | email
    status:    Mapped[str]      = mapped_column(String(16), default="sent")


class UserPortfolio(Base):
    __tablename__ = "user_portfolios"

    user_id:               Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    capital_pkr:           Mapped[Optional[int]]   = mapped_column(BigInteger)
    risk_per_trade_pct:    Mapped[Optional[float]] = mapped_column(Numeric(4, 2))
    default_stop_loss_pct: Mapped[Optional[float]] = mapped_column(Numeric(4, 2))
    preferences:           Mapped[dict]      = mapped_column(JSONB, default=dict)
    updated_at:            Mapped[datetime]  = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ═══════════════════════════════════════════════════════════════════
#   F.  SELECTED-STOCKS RUNS  +  PER-STOCK CONFIG
# ═══════════════════════════════════════════════════════════════════


class StockRunConfig(Base):
    """Persistent per-user-per-stock evaluation preferences. Pre-fills the
    config drawer when a user adds a stock to a selected-stocks run."""
    __tablename__ = "stock_run_configs"

    user_id:              Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    symbol:               Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    candle_months:        Mapped[int]       = mapped_column(SmallInteger, default=3,  server_default="3")   # 1 | 3 | 6 | 12
    include_nccpl:        Mapped[bool]      = mapped_column(Boolean, default=True,  server_default="true")
    include_sector_peers: Mapped[bool]      = mapped_column(Boolean, default=True,  server_default="true")
    news_sources:         Mapped[list[str]] = mapped_column(ARRAY(String), default=list)  # empty = all sources
    updated_at:           Mapped[datetime]  = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SelectedRun(Base):
    """One selected-stocks evaluation run (≤20 stocks). Holds the per-symbol
    config snapshot, the per-stock verdicts, and the draft channel posts as
    JSONB so nothing touches the published `posts` table until the user
    explicitly publishes."""
    __tablename__ = "selected_runs"

    id:       Mapped[uuid.UUID]      = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id:  Mapped[uuid.UUID]      = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    run_at:   Mapped[datetime]       = mapped_column(DateTime(timezone=True), server_default=func.now())
    symbols:  Mapped[list[str]]      = mapped_column(ARRAY(String), default=list)
    config:   Mapped[dict]           = mapped_column(JSONB, default=dict)   # {SYMBOL: {candle_months, article_ids, include_nccpl, include_sector_peers}}
    verdicts: Mapped[dict]           = mapped_column(JSONB, default=dict)   # {SYMBOL: {...prediction...} | {error}}
    drafts:   Mapped[dict]           = mapped_column(JSONB, default=dict)   # {facebook, free_whatsapp, paid_whatsapp, comprehensive}
    status:   Mapped[str]            = mapped_column(String(16), default="running")  # running | ok | error
    error:    Mapped[Optional[str]]  = mapped_column(Text)

    __table_args__ = (
        Index("ix_selected_runs_user_run_desc", "user_id", run_at.desc()),
    )


# ═══════════════════════════════════════════════════════════════════
#   G.  SHARIAH KSE-100 UNIVERSE  +  GROUNDED ANALYSIS RUN STORE
#
#   Everything an analysis result depends on is persisted and versioned:
#   universe version -> run -> task (per symbol, staged) -> evidence items
#   -> LLM calls -> verdict -> rankings. A result is pinned by
#   (universe version, prompt version+sha, feature_version, model, data_as_of).
# ═══════════════════════════════════════════════════════════════════


class ShariahUniverseVersion(Base):
    """One proposed/finalized Shariah KSE-100 universe. Finalized versions are
    immutable; exactly one is `active` at a time."""
    __tablename__ = "shariah_universe_versions"

    id:            Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version_no:    Mapped[int]       = mapped_column(Integer)
    status:        Mapped[str]       = mapped_column(String(16), default="draft")   # draft | final | archived
    is_active:     Mapped[bool]      = mapped_column(Boolean, default=False, server_default="false")
    source_as_of:  Mapped[Optional[date]] = mapped_column(Date)                      # latest PSX price date used
    member_count:  Mapped[int]       = mapped_column(Integer, default=0)
    sector_count:  Mapped[int]       = mapped_column(Integer, default=0)
    rule:          Mapped[str]       = mapped_column(String(64), default="KSE100 AND KMIALLSHR")
    diff:          Mapped[dict]      = mapped_column(JSONB, default=dict)          # vs previous active: {added, removed, sector_changed}
    notes:         Mapped[Optional[str]] = mapped_column(Text)
    created_by:    Mapped[Optional[str]] = mapped_column(String(255))
    created_at:    Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())
    finalized_by:  Mapped[Optional[str]] = mapped_column(String(255))
    finalized_at:  Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("version_no", name="uq_shariah_universe_version_no"),
    )


class ShariahUniverseMember(Base):
    __tablename__ = "shariah_universe_members"

    version_id:   Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("shariah_universe_versions.id", ondelete="CASCADE"), primary_key=True)
    symbol:       Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    company:      Mapped[Optional[str]] = mapped_column(String(255))
    sector:       Mapped[Optional[str]] = mapped_column(String(64))
    in_kse100:    Mapped[bool]      = mapped_column(Boolean, default=False)
    in_kmi30:     Mapped[bool]      = mapped_column(Boolean, default=False)
    in_kmiallshr: Mapped[bool]      = mapped_column(Boolean, default=False)
    origin:       Mapped[str]       = mapped_column(String(8), default="auto")     # auto | manual
    excluded:     Mapped[bool]      = mapped_column(Boolean, default=False, server_default="false")
    reason:       Mapped[Optional[str]] = mapped_column(Text)
    global_no:    Mapped[Optional[int]] = mapped_column(SmallInteger)
    sector_no:    Mapped[Optional[int]] = mapped_column(SmallInteger)


class DataQualityReport(Base):
    """Per-symbol candle coverage + sanity flags, recomputed after each backfill."""
    __tablename__ = "data_quality_reports"

    symbol:         Mapped[str]  = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    checked_on:     Mapped[date] = mapped_column(Date, primary_key=True)
    n_candles:      Mapped[int]  = mapped_column(Integer, default=0)
    first_ts:       Mapped[Optional[date]] = mapped_column(Date)
    last_ts:        Mapped[Optional[date]] = mapped_column(Date)
    gaps:           Mapped[int]  = mapped_column(Integer, default=0)
    zero_vol_days:  Mapped[int]  = mapped_column(Integer, default=0)
    split_suspects: Mapped[list] = mapped_column(JSONB, default=list)
    adjustments:    Mapped[list] = mapped_column(JSONB, default=list)   # corporate-action back-adjustments
    stale:          Mapped[bool] = mapped_column(Boolean, default=False)
    flags:          Mapped[list] = mapped_column(JSONB, default=list)


class FeatureSnapshot(Base):
    """Deterministic indicator snapshot from <=200 candles. Same candles_hash +
    feature_version => same features (reproducibility)."""
    __tablename__ = "feature_snapshots"

    symbol:          Mapped[str]  = mapped_column(String(20), ForeignKey("stocks.symbol"), primary_key=True)
    as_of:           Mapped[date] = mapped_column(Date, primary_key=True)
    feature_version: Mapped[str]  = mapped_column(String(16), primary_key=True)
    candles_hash:    Mapped[str]  = mapped_column(String(64))
    n_candles:       Mapped[int]  = mapped_column(Integer)
    first_ts:        Mapped[Optional[date]] = mapped_column(Date)
    features:        Mapped[dict] = mapped_column(JSONB, default=dict)
    quality:         Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at:      Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id:                  Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    universe_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("shariah_universe_versions.id"))
    parent_run_id:       Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_runs.id"))
    triggered_by:        Mapped[Optional[str]] = mapped_column(String(255))
    mode:                Mapped[str]  = mapped_column(String(8), default="live")      # live | batch
    provider:            Mapped[str]  = mapped_column(String(16), default="anthropic")
    model:               Mapped[str]  = mapped_column(String(64))
    effort:              Mapped[Optional[str]] = mapped_column(String(8))
    prompt_version:      Mapped[str]  = mapped_column(String(16))
    prompt_sha:          Mapped[str]  = mapped_column(String(64))
    feature_version:     Mapped[str]  = mapped_column(String(16))
    data_as_of:          Mapped[Optional[date]] = mapped_column(Date)
    config:              Mapped[dict] = mapped_column(JSONB, default=dict)
    status:              Mapped[str]  = mapped_column(String(16), default="pending")  # pending | running | ok | partial | error | cancelled
    counts:              Mapped[dict] = mapped_column(JSONB, default=dict)
    tokens_in:           Mapped[int]  = mapped_column(Integer, default=0)
    tokens_out:          Mapped[int]  = mapped_column(Integer, default=0)
    tokens_cached:       Mapped[int]  = mapped_column(Integer, default=0)
    tokens_cache_write:  Mapped[int]  = mapped_column(Integer, default=0)
    est_cost_usd:        Mapped[Optional[float]] = mapped_column(Numeric(10, 4))
    cost_breakdown:      Mapped[dict] = mapped_column(JSONB, default=dict)
    error:               Mapped[Optional[str]] = mapped_column(Text)
    started_at:          Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at:         Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_analysis_runs_started_desc", started_at.desc()),
    )


class AnalysisTask(Base):
    """One symbol inside a run. `stage` advances monotonically; resume restarts
    a task from its last completed stage."""
    __tablename__ = "analysis_tasks"

    id:          Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id:      Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    symbol:      Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"))
    sector:      Mapped[Optional[str]] = mapped_column(String(64))
    stage:       Mapped[str]       = mapped_column(String(16), default="pending")
    # pending | data_ready | features_ready | evidence_ready | llm_done | validated | failed | skipped
    attempts:    Mapped[int]       = mapped_column(SmallInteger, default=0)
    error:       Mapped[Optional[str]] = mapped_column(Text)
    stage_ts:    Mapped[dict]      = mapped_column(JSONB, default=dict)
    input_hash:  Mapped[Optional[str]] = mapped_column(String(64))
    updated_at:  Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("run_id", "symbol", name="uq_analysis_task_run_symbol"),
        Index("ix_analysis_tasks_run_stage", "run_id", "stage"),
    )


class EvidenceItem(Base):
    __tablename__ = "evidence_items"

    id:         Mapped[int]       = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id:    Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_tasks.id", ondelete="CASCADE"))
    ev_key:     Mapped[str]       = mapped_column(String(8))      # T3, N2, I1 ...
    kind:       Mapped[str]       = mapped_column(String(16))     # technical | price | news | flows | sector | history | market | data
    label:      Mapped[str]       = mapped_column(Text)
    payload:    Mapped[dict]      = mapped_column(JSONB, default=dict)
    source_ref: Mapped[Optional[str]] = mapped_column(String(64))  # e.g. news_articles.id
    weight:     Mapped[Optional[float]] = mapped_column(Numeric(6, 4))
    age_days:   Mapped[Optional[float]] = mapped_column(Numeric(7, 2))
    priced_in:  Mapped[Optional[str]]   = mapped_column(String(16))   # none | partial | largely | contrary

    __table_args__ = (
        UniqueConstraint("task_id", "ev_key", name="uq_evidence_task_key"),
    )


class LlmCall(Base):
    """Audit log of every model request made for a task (incl. repair retries)."""
    __tablename__ = "llm_calls"

    id:             Mapped[int]       = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id:        Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_tasks.id", ondelete="CASCADE"))
    stage:          Mapped[str]       = mapped_column(String(32))     # shariah_analyst | shariah_repair | ...
    attempt:        Mapped[int]       = mapped_column(SmallInteger, default=1)
    model:          Mapped[str]       = mapped_column(String(64))
    effort:         Mapped[Optional[str]] = mapped_column(String(8))
    prompt_version: Mapped[Optional[str]] = mapped_column(String(16))
    request_id:     Mapped[Optional[str]] = mapped_column(String(64))
    request_text:   Mapped[Optional[str]] = mapped_column(Text)       # user message (evidence pack); system prompt is versioned on disk
    response_json:  Mapped[Optional[dict]] = mapped_column(JSONB)
    stop_reason:    Mapped[Optional[str]] = mapped_column(String(24))
    served_model:   Mapped[Optional[str]] = mapped_column(String(64))  # differs from `model` when a refusal fallback answered
    tokens_in:      Mapped[int]       = mapped_column(Integer, default=0)
    tokens_out:     Mapped[int]       = mapped_column(Integer, default=0)
    tokens_cached:  Mapped[int]       = mapped_column(Integer, default=0)       # cache reads
    tokens_cache_write: Mapped[int]   = mapped_column(Integer, default=0)
    billing:        Mapped[str]       = mapped_column(String(8), default="live")   # live | batch (50% off)
    cost_usd:       Mapped[Optional[float]] = mapped_column(Numeric(14, 8))
    cost_breakdown: Mapped[dict]      = mapped_column(JSONB, default=dict)       # per meter + rates
    latency_ms:     Mapped[Optional[int]] = mapped_column(Integer)
    error:          Mapped[Optional[str]] = mapped_column(Text)
    created_at:     Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_llm_calls_task", "task_id"),
    )


class StockVerdict(Base):
    __tablename__ = "stock_verdicts"

    id:          Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id:     Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_tasks.id", ondelete="CASCADE"), unique=True)
    run_id:      Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    symbol:      Mapped[str]       = mapped_column(String(20), ForeignKey("stocks.symbol"))
    sector:      Mapped[Optional[str]] = mapped_column(String(64))
    signal:      Mapped[str]       = mapped_column(String(12))      # BUY | ACCUMULATE | HOLD | REDUCE | AVOID
    confidence:  Mapped[int]       = mapped_column(SmallInteger)
    entry_low:   Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    entry_high:  Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    target1:     Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    target2:     Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    stop_loss:   Mapped[Optional[float]] = mapped_column(Numeric(12, 4))
    horizon:     Mapped[Optional[str]] = mapped_column(String(24))
    thesis:      Mapped[Optional[str]] = mapped_column(Text)
    reasoning:   Mapped[list]      = mapped_column(JSONB, default=list)   # [{step, claim, evidence_ids}]
    key_risks:   Mapped[list]      = mapped_column(JSONB, default=list)
    data_gaps:   Mapped[list]      = mapped_column(JSONB, default=list)
    validation:  Mapped[dict]      = mapped_column(JSONB, default=dict)   # {status, score, violations, caps}
    odds:        Mapped[Optional[dict]] = mapped_column(JSONB)             # chance of target before stop (probability.py)
    input_hash:  Mapped[Optional[str]] = mapped_column(String(64))
    reused_from: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    created_at:  Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_stock_verdicts_run", "run_id"),
        Index("ix_stock_verdicts_input_hash", "input_hash"),
        Index("ix_stock_verdicts_symbol_created_desc", "symbol", created_at.desc()),
    )


class RunRanking(Base):
    __tablename__ = "run_rankings"

    run_id:    Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), primary_key=True)
    scope:     Mapped[str]       = mapped_column(String(64), primary_key=True)   # 'overall' | sector name
    symbol:    Mapped[str]       = mapped_column(String(20), primary_key=True)
    rank:      Mapped[int]       = mapped_column(SmallInteger)
    composite: Mapped[float]     = mapped_column(Numeric(8, 3))
    factors:   Mapped[dict]      = mapped_column(JSONB, default=dict)


class VerdictOutcome(Base):
    """Multi-horizon grading of a verdict (phase 5 — feeds calibration)."""
    __tablename__ = "verdict_outcomes"

    verdict_id:   Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_verdicts.id", ondelete="CASCADE"), primary_key=True)
    horizon:      Mapped[int]       = mapped_column(SmallInteger, primary_key=True)   # sessions: 1 | 5 | 20
    evaluated_on: Mapped[date]      = mapped_column(Date)
    return_pct:   Mapped[Optional[float]] = mapped_column(Numeric(7, 2))
    hit_target:   Mapped[bool]      = mapped_column(Boolean, default=False)
    hit_stop:     Mapped[bool]      = mapped_column(Boolean, default=False)
    result:       Mapped[str]       = mapped_column(String(12))   # CORRECT | WRONG | NEUTRAL
