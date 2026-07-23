"""add selected_runs table

One row per selected-stocks evaluation run (<=20 stocks). Stores the per-symbol
config snapshot, the per-stock verdicts, and the draft channel posts as JSONB so
nothing touches the published `posts` table until the user explicitly publishes.

Revision ID: f4d5e6f7a8b9
Revises: f3c4d5e6f7a8
Create Date: 2026-06-09 00:00:03.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f4d5e6f7a8b9'
down_revision: Union[str, Sequence[str], None] = 'f3c4d5e6f7a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'selected_runs',
        sa.Column('id',       postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id',  postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_at',   sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('symbols',  postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column('config',   postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('verdicts', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('drafts',   postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('status',   sa.String(length=16), server_default='running', nullable=False),
        sa.Column('error',    sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_selected_runs_user_run_desc', 'selected_runs', ['user_id', sa.text('run_at DESC')])


def downgrade() -> None:
    op.drop_index('ix_selected_runs_user_run_desc', table_name='selected_runs')
    op.drop_table('selected_runs')
