"""add stock_run_configs table

Persistent per-user-per-stock evaluation preferences (candle lookback months,
which news sources to consider, NCCPL & sector-peer toggles). Pre-fills the
config drawer when a user adds a stock to a selected-stocks run.

Revision ID: f3c4d5e6f7a8
Revises: f2b3c4d5e6f7
Create Date: 2026-06-09 00:00:02.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f3c4d5e6f7a8'
down_revision: Union[str, Sequence[str], None] = 'f2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'stock_run_configs',
        sa.Column('user_id',              postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('symbol',               sa.String(length=20), nullable=False),
        sa.Column('candle_months',        sa.SmallInteger(), server_default='3', nullable=False),
        sa.Column('include_nccpl',        sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('include_sector_peers', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('news_sources',         postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column('updated_at',           sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['symbol'], ['stocks.symbol']),
        sa.PrimaryKeyConstraint('user_id', 'symbol'),
    )


def downgrade() -> None:
    op.drop_table('stock_run_configs')
