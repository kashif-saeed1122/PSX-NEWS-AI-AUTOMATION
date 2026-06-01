"""add users.is_admin

Distinguishes real admins from paying PRO users. Previously the payment
confirmation endpoints were gated on tier=='pro', which let any PRO user
(including 7-day trial users) confirm other people's payments. Admin actions
now check this flag instead.

Revision ID: b1a7c0d9e2f3
Revises: 759d3870d108
Create Date: 2026-05-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b1a7c0d9e2f3'
down_revision: Union[str, Sequence[str], None] = '759d3870d108'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'users',
        sa.Column('is_admin', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'is_admin')
