"""Turon calendar summatives: attempt slot columns + teacher reopen table

summative_attempts gets quarter_key / kind / attempt_no (nullable for old rows)
and a unique (student_id, quarter_key, kind, attempt_no) guard; a new
summative_reopens table stores a teacher's "one more attempt".

summative_attempts was first created by create_all (it is not in the alembic
chain), so every step checks what exists first. init_db's _reconcile_indexes
adds the same columns/index idempotently.

Revision ID: f7b3e2a91c04
Revises: e4a9c1d7b250
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f7b3e2a91c04'
down_revision: Union[str, None] = 'e4a9c1d7b250'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tables = insp.get_table_names()
    if 'summative_attempts' in tables:
        cols = {c['name'] for c in insp.get_columns('summative_attempts')}
        if 'quarter_key' not in cols:
            op.add_column('summative_attempts', sa.Column('quarter_key', sa.String(16), nullable=True))
        if 'kind' not in cols:
            op.add_column('summative_attempts', sa.Column('kind', sa.String(16), nullable=True))
        if 'attempt_no' not in cols:
            op.add_column('summative_attempts', sa.Column('attempt_no', sa.Integer(), nullable=True))
        indexes = {i['name'] for i in insp.get_indexes('summative_attempts')}
        uniques = {u['name'] for u in insp.get_unique_constraints('summative_attempts')}
        if 'uq_summative_attempt_slot' not in indexes | uniques:
            op.create_index('uq_summative_attempt_slot', 'summative_attempts',
                            ['student_id', 'quarter_key', 'kind', 'attempt_no'], unique=True)
    if 'summative_reopens' not in tables:
        op.create_table(
            'summative_reopens',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('student_id', sa.Integer(), sa.ForeignKey('students.id', ondelete='CASCADE'), nullable=False),
            sa.Column('teacher_id', sa.Integer(), sa.ForeignKey('students.id', ondelete='SET NULL'), nullable=True),
            sa.Column('quarter_key', sa.String(16), nullable=False),
            sa.Column('kind', sa.String(16), nullable=False),
            sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index('ix_summative_reopens_student_id', 'summative_reopens', ['student_id'])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tables = insp.get_table_names()
    if 'summative_reopens' in tables:
        op.drop_index('ix_summative_reopens_student_id', table_name='summative_reopens')
        op.drop_table('summative_reopens')
    if 'summative_attempts' in tables:
        indexes = {i['name'] for i in insp.get_indexes('summative_attempts')}
        if 'uq_summative_attempt_slot' in indexes:
            op.drop_index('uq_summative_attempt_slot', table_name='summative_attempts')
        cols = {c['name'] for c in insp.get_columns('summative_attempts')}
        for col in ('attempt_no', 'kind', 'quarter_key'):
            if col in cols:
                op.drop_column('summative_attempts', col)
