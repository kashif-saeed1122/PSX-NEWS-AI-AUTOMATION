"""widen usage_counters.period to String(10)

Daily rate-limit buckets ('full_run', 'data_fetch') key off period='YYYY-MM-DD'
(10 chars) alongside the existing monthly buckets ('YYYY-MM', 7 chars). Widen
the column so both forms fit. Existing rows are unaffected.

Revision ID: f1a2b3c4d5e6
Revises: e5a7b9c2d8f1
Create Date: 2026-06-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'e5a7b9c2d8f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'usage_counters', 'period',
        existing_type=sa.String(length=7),
        type_=sa.String(length=10),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        'usage_counters', 'period',
        existing_type=sa.String(length=10),
        type_=sa.String(length=7),
        existing_nullable=False,
    )
