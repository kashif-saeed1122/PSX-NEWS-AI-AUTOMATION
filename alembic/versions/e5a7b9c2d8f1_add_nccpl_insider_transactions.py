"""add nccpl_insider_transactions table

Row-level storage for PSX insider disclosure filings. The existing
nccpl_signals table only persists aggregated per-symbol signals (what feeds
the AI verdict); this table persists the underlying transactions so the
Insider Transactions table on the NCCPL page can render rows.

Revision ID: e5a7b9c2d8f1
Revises: d4e9f2a1b7c8
Create Date: 2026-06-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5a7b9c2d8f1'
down_revision: Union[str, Sequence[str], None] = 'd4e9f2a1b7c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'nccpl_insider_transactions',
        sa.Column('id',               sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('doc_key',          sa.String(length=96), nullable=False),
        sa.Column('symbol',           sa.String(length=20), nullable=False),
        sa.Column('company',          sa.String(length=255), nullable=True),
        sa.Column('title',            sa.Text(), nullable=True),
        sa.Column('filed_date',       sa.String(length=32), nullable=True),
        sa.Column('transaction_date', sa.String(length=32), nullable=True),
        sa.Column('action',           sa.String(length=16), nullable=False),
        sa.Column('person',           sa.String(length=255), nullable=True),
        sa.Column('role',             sa.String(length=128), nullable=True),
        sa.Column('quantity',         sa.BigInteger(), nullable=True),
        sa.Column('price',            sa.Numeric(14, 4), nullable=True),
        sa.Column('value',            sa.Numeric(18, 2), nullable=True),
        sa.Column('market',           sa.String(length=16), nullable=True),
        sa.Column('signal_strength',  sa.String(length=16), nullable=True),
        sa.Column('doc_id',           sa.String(length=64), nullable=True),
        sa.Column('pdf_url',          sa.Text(), nullable=True),
        sa.Column('gif_url',          sa.Text(), nullable=True),
        sa.Column('ocr_source',       sa.String(length=32), nullable=True),
        sa.Column('filed_at',         sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['symbol'], ['stocks.symbol']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('doc_key', name='uq_nccpl_ins_tx_doc_key'),
    )
    op.create_index(
        'ix_nccpl_ins_tx_filed_at_desc',
        'nccpl_insider_transactions',
        [sa.text('filed_at DESC')],
    )
    op.create_index(
        'ix_nccpl_ins_tx_symbol_filed_desc',
        'nccpl_insider_transactions',
        ['symbol', sa.text('filed_at DESC')],
    )


def downgrade() -> None:
    op.drop_index('ix_nccpl_ins_tx_symbol_filed_desc', table_name='nccpl_insider_transactions')
    op.drop_index('ix_nccpl_ins_tx_filed_at_desc', table_name='nccpl_insider_transactions')
    op.drop_table('nccpl_insider_transactions')
