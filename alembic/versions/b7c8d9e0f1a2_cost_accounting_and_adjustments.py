"""per-call cost accounting + corporate-action adjustments

Adds:
  * llm_calls: tokens_cache_write, billing (live|batch), cost_usd, cost_breakdown
  * analysis_runs: tokens_cache_write, cost_breakdown (run totals per meter/stage/billing)
  * pipeline_runs: usage (per-stage meters), cost_usd
  * data_quality_reports: adjustments (bonus/rights/split back-adjustment events)

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-12-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'b7c8d9e0f1a2'
down_revision: Union[str, Sequence[str], None] = 'a6b7c8d9e0f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column('llm_calls', sa.Column('tokens_cache_write', sa.Integer(), server_default='0', nullable=False))
    op.add_column('llm_calls', sa.Column('billing', sa.String(8), server_default='live', nullable=False))
    op.add_column('llm_calls', sa.Column('cost_usd', sa.Numeric(14, 8)))
    op.add_column('llm_calls', sa.Column('cost_breakdown', JSONB))
    op.add_column('analysis_runs', sa.Column('tokens_cache_write', sa.Integer(), server_default='0', nullable=False))
    op.add_column('analysis_runs', sa.Column('cost_breakdown', JSONB))
    op.add_column('pipeline_runs', sa.Column('usage', JSONB))
    op.add_column('pipeline_runs', sa.Column('cost_usd', sa.Numeric(14, 8)))
    op.add_column('data_quality_reports', sa.Column('adjustments', JSONB))


def downgrade() -> None:
    op.drop_column('data_quality_reports', 'adjustments')
    op.drop_column('pipeline_runs', 'cost_usd')
    op.drop_column('pipeline_runs', 'usage')
    op.drop_column('analysis_runs', 'cost_breakdown')
    op.drop_column('analysis_runs', 'tokens_cache_write')
    op.drop_column('llm_calls', 'cost_breakdown')
    op.drop_column('llm_calls', 'cost_usd')
    op.drop_column('llm_calls', 'billing')
    op.drop_column('llm_calls', 'tokens_cache_write')
