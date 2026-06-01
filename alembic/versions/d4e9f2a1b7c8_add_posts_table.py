"""add posts table

Stores generated distribution posts (facebook / free_whatsapp / paid_whatsapp /
comprehensive) in the DB instead of posts/*.txt files. The latest row per
channel is what the Distribution page renders.

Revision ID: d4e9f2a1b7c8
Revises: c2d8e1f4a5b6
Create Date: 2026-05-31 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd4e9f2a1b7c8'
down_revision: Union[str, Sequence[str], None] = 'c2d8e1f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'posts',
        sa.Column('id',         postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('report_id',  postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('channel',    sa.String(length=24), nullable=False),
        sa.Column('content',    sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['report_id'], ['trading_reports.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_posts_channel_created_desc', 'posts', ['channel', sa.text('created_at DESC')])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_posts_channel_created_desc', table_name='posts')
    op.drop_table('posts')
