"""shariah KSE-100 universe + grounded analysis run store

Adds:
  * stock_prices.source  ('psx' | 'yf') — PSX scrape wins over yfinance backfill
  * shariah_universe_versions / shariah_universe_members — versioned, admin-finalized universe
  * data_quality_reports, feature_snapshots — deterministic data layer
  * analysis_runs / analysis_tasks — durable, resumable run state
  * evidence_items, llm_calls, stock_verdicts, run_rankings, verdict_outcomes

Revision ID: a6b7c8d9e0f1
Revises: f4d5e6f7a8b9
Create Date: 2026-12-15 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a6b7c8d9e0f1'
down_revision: Union[str, Sequence[str], None] = 'f4d5e6f7a8b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column('stock_prices', sa.Column('source', sa.String(length=8), server_default='psx', nullable=False))

    op.create_table(
        'shariah_universe_versions',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('version_no', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(16), server_default='draft', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('source_as_of', sa.Date()),
        sa.Column('member_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('sector_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('rule', sa.String(64), server_default='KSE100 AND KMIALLSHR', nullable=False),
        sa.Column('diff', JSONB),
        sa.Column('notes', sa.Text()),
        sa.Column('created_by', sa.String(255)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('finalized_by', sa.String(255)),
        sa.Column('finalized_at', sa.DateTime(timezone=True)),
        sa.UniqueConstraint('version_no', name='uq_shariah_universe_version_no'),
    )
    # At most one active universe version.
    op.create_index('uq_shariah_universe_one_active', 'shariah_universe_versions', ['is_active'],
                    unique=True, postgresql_where=sa.text('is_active'))

    op.create_table(
        'shariah_universe_members',
        sa.Column('version_id', UUID, sa.ForeignKey('shariah_universe_versions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('symbol', sa.String(20), sa.ForeignKey('stocks.symbol'), primary_key=True),
        sa.Column('company', sa.String(255)),
        sa.Column('sector', sa.String(64)),
        sa.Column('in_kse100', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('in_kmi30', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('in_kmiallshr', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('origin', sa.String(8), server_default='auto', nullable=False),
        sa.Column('excluded', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('reason', sa.Text()),
        sa.Column('global_no', sa.SmallInteger()),
        sa.Column('sector_no', sa.SmallInteger()),
    )

    op.create_table(
        'data_quality_reports',
        sa.Column('symbol', sa.String(20), sa.ForeignKey('stocks.symbol'), primary_key=True),
        sa.Column('checked_on', sa.Date(), primary_key=True),
        sa.Column('n_candles', sa.Integer(), server_default='0', nullable=False),
        sa.Column('first_ts', sa.Date()),
        sa.Column('last_ts', sa.Date()),
        sa.Column('gaps', sa.Integer(), server_default='0', nullable=False),
        sa.Column('zero_vol_days', sa.Integer(), server_default='0', nullable=False),
        sa.Column('split_suspects', JSONB),
        sa.Column('stale', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('flags', JSONB),
    )

    op.create_table(
        'feature_snapshots',
        sa.Column('symbol', sa.String(20), sa.ForeignKey('stocks.symbol'), primary_key=True),
        sa.Column('as_of', sa.Date(), primary_key=True),
        sa.Column('feature_version', sa.String(16), primary_key=True),
        sa.Column('candles_hash', sa.String(64), nullable=False),
        sa.Column('n_candles', sa.Integer(), nullable=False),
        sa.Column('first_ts', sa.Date()),
        sa.Column('features', JSONB),
        sa.Column('quality', JSONB),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        'analysis_runs',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('universe_version_id', UUID, sa.ForeignKey('shariah_universe_versions.id'), nullable=False),
        sa.Column('parent_run_id', UUID, sa.ForeignKey('analysis_runs.id')),
        sa.Column('triggered_by', sa.String(255)),
        sa.Column('mode', sa.String(8), server_default='live', nullable=False),
        sa.Column('provider', sa.String(16), server_default='anthropic', nullable=False),
        sa.Column('model', sa.String(64), nullable=False),
        sa.Column('effort', sa.String(8)),
        sa.Column('prompt_version', sa.String(16), nullable=False),
        sa.Column('prompt_sha', sa.String(64), nullable=False),
        sa.Column('feature_version', sa.String(16), nullable=False),
        sa.Column('data_as_of', sa.Date()),
        sa.Column('config', JSONB),
        sa.Column('status', sa.String(16), server_default='pending', nullable=False),
        sa.Column('counts', JSONB),
        sa.Column('tokens_in', sa.Integer(), server_default='0', nullable=False),
        sa.Column('tokens_out', sa.Integer(), server_default='0', nullable=False),
        sa.Column('tokens_cached', sa.Integer(), server_default='0', nullable=False),
        sa.Column('est_cost_usd', sa.Numeric(10, 4)),
        sa.Column('error', sa.Text()),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_analysis_runs_started_desc', 'analysis_runs', [sa.text('started_at DESC')])

    op.create_table(
        'analysis_tasks',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('run_id', UUID, sa.ForeignKey('analysis_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('symbol', sa.String(20), sa.ForeignKey('stocks.symbol'), nullable=False),
        sa.Column('sector', sa.String(64)),
        sa.Column('stage', sa.String(16), server_default='pending', nullable=False),
        sa.Column('attempts', sa.SmallInteger(), server_default='0', nullable=False),
        sa.Column('error', sa.Text()),
        sa.Column('stage_ts', JSONB),
        sa.Column('input_hash', sa.String(64)),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('run_id', 'symbol', name='uq_analysis_task_run_symbol'),
    )
    op.create_index('ix_analysis_tasks_run_stage', 'analysis_tasks', ['run_id', 'stage'])

    op.create_table(
        'evidence_items',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('task_id', UUID, sa.ForeignKey('analysis_tasks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('ev_key', sa.String(8), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('label', sa.Text(), nullable=False),
        sa.Column('payload', JSONB),
        sa.Column('source_ref', sa.String(64)),
        sa.Column('weight', sa.Numeric(6, 4)),
        sa.Column('age_days', sa.Numeric(7, 2)),
        sa.Column('priced_in', sa.String(16)),
        sa.UniqueConstraint('task_id', 'ev_key', name='uq_evidence_task_key'),
    )

    op.create_table(
        'llm_calls',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('task_id', UUID, sa.ForeignKey('analysis_tasks.id', ondelete='CASCADE')),
        sa.Column('stage', sa.String(32), nullable=False),
        sa.Column('attempt', sa.SmallInteger(), server_default='1', nullable=False),
        sa.Column('model', sa.String(64), nullable=False),
        sa.Column('effort', sa.String(8)),
        sa.Column('prompt_version', sa.String(16)),
        sa.Column('request_id', sa.String(64)),
        sa.Column('request_text', sa.Text()),
        sa.Column('response_json', JSONB),
        sa.Column('stop_reason', sa.String(24)),
        sa.Column('served_model', sa.String(64)),
        sa.Column('tokens_in', sa.Integer(), server_default='0', nullable=False),
        sa.Column('tokens_out', sa.Integer(), server_default='0', nullable=False),
        sa.Column('tokens_cached', sa.Integer(), server_default='0', nullable=False),
        sa.Column('latency_ms', sa.Integer()),
        sa.Column('error', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_llm_calls_task', 'llm_calls', ['task_id'])

    op.create_table(
        'stock_verdicts',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('task_id', UUID, sa.ForeignKey('analysis_tasks.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('run_id', UUID, sa.ForeignKey('analysis_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('symbol', sa.String(20), sa.ForeignKey('stocks.symbol'), nullable=False),
        sa.Column('sector', sa.String(64)),
        sa.Column('signal', sa.String(12), nullable=False),
        sa.Column('confidence', sa.SmallInteger(), nullable=False),
        sa.Column('entry_low', sa.Numeric(12, 4)),
        sa.Column('entry_high', sa.Numeric(12, 4)),
        sa.Column('target1', sa.Numeric(12, 4)),
        sa.Column('target2', sa.Numeric(12, 4)),
        sa.Column('stop_loss', sa.Numeric(12, 4)),
        sa.Column('horizon', sa.String(24)),
        sa.Column('thesis', sa.Text()),
        sa.Column('reasoning', JSONB),
        sa.Column('key_risks', JSONB),
        sa.Column('data_gaps', JSONB),
        sa.Column('validation', JSONB),
        sa.Column('input_hash', sa.String(64)),
        sa.Column('reused_from', UUID),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_stock_verdicts_run', 'stock_verdicts', ['run_id'])
    op.create_index('ix_stock_verdicts_input_hash', 'stock_verdicts', ['input_hash'])
    op.create_index('ix_stock_verdicts_symbol_created_desc', 'stock_verdicts', ['symbol', sa.text('created_at DESC')])

    op.create_table(
        'run_rankings',
        sa.Column('run_id', UUID, sa.ForeignKey('analysis_runs.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('scope', sa.String(64), primary_key=True),
        sa.Column('symbol', sa.String(20), primary_key=True),
        sa.Column('rank', sa.SmallInteger(), nullable=False),
        sa.Column('composite', sa.Numeric(8, 3), nullable=False),
        sa.Column('factors', JSONB),
    )

    op.create_table(
        'verdict_outcomes',
        sa.Column('verdict_id', UUID, sa.ForeignKey('stock_verdicts.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('horizon', sa.SmallInteger(), primary_key=True),
        sa.Column('evaluated_on', sa.Date(), nullable=False),
        sa.Column('return_pct', sa.Numeric(7, 2)),
        sa.Column('hit_target', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('hit_stop', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('result', sa.String(12), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('verdict_outcomes')
    op.drop_table('run_rankings')
    op.drop_index('ix_stock_verdicts_symbol_created_desc', table_name='stock_verdicts')
    op.drop_index('ix_stock_verdicts_input_hash', table_name='stock_verdicts')
    op.drop_index('ix_stock_verdicts_run', table_name='stock_verdicts')
    op.drop_table('stock_verdicts')
    op.drop_index('ix_llm_calls_task', table_name='llm_calls')
    op.drop_table('llm_calls')
    op.drop_table('evidence_items')
    op.drop_index('ix_analysis_tasks_run_stage', table_name='analysis_tasks')
    op.drop_table('analysis_tasks')
    op.drop_index('ix_analysis_runs_started_desc', table_name='analysis_runs')
    op.drop_table('analysis_runs')
    op.drop_table('feature_snapshots')
    op.drop_table('data_quality_reports')
    op.drop_table('shariah_universe_members')
    op.drop_index('uq_shariah_universe_one_active', table_name='shariah_universe_versions')
    op.drop_table('shariah_universe_versions')
    op.drop_column('stock_prices', 'source')
