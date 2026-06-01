"""llm overrides, app_settings, usage_counters

Adds per-user LLM provider/model overrides, a key/value app_settings table
(global default model + rate-limit caps), and a usage_counters table that
meters per-user monthly AI usage for the deep / selected rate limits.

Revision ID: c2d8e1f4a5b6
Revises: b1a7c0d9e2f3
Create Date: 2026-05-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c2d8e1f4a5b6'
down_revision: Union[str, Sequence[str], None] = 'b1a7c0d9e2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('users', sa.Column('llm_provider', sa.String(length=16), nullable=True))
    op.add_column('users', sa.Column('llm_model',    sa.String(length=64), nullable=True))

    op.create_table(
        'app_settings',
        sa.Column('key',        sa.String(length=64), nullable=False),
        sa.Column('value',      postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )

    op.create_table(
        'usage_counters',
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('period',  sa.String(length=7),  nullable=False),
        sa.Column('kind',    sa.String(length=16), nullable=False),
        sa.Column('count',   sa.Integer(), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'period', 'kind'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('usage_counters')
    op.drop_table('app_settings')
    op.drop_column('users', 'llm_model')
    op.drop_column('users', 'llm_provider')
