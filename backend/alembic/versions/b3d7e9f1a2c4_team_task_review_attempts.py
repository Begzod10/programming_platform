"""team_project_tasks: AI review attempt bookkeeping

review_attempts / review_last_attempt_at / review_failed_at let the
stuck-review sweep stop after a few attempts and let the student see that
the AI review failed (with a retry button) instead of an endless
"checking". init_db's _reconcile_indexes adds the same columns
idempotently.

Revision ID: b3d7e9f1a2c4
Revises: a8c5d3e1f620
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b3d7e9f1a2c4'
down_revision: Union[str, None] = 'a8c5d3e1f620'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'team_project_tasks' not in insp.get_table_names():
        return
    cols = {c['name'] for c in insp.get_columns('team_project_tasks')}
    if 'review_attempts' not in cols:
        op.add_column('team_project_tasks', sa.Column('review_attempts', sa.Integer(), nullable=False, server_default='0'))
    if 'review_last_attempt_at' not in cols:
        op.add_column('team_project_tasks', sa.Column('review_last_attempt_at', sa.DateTime(timezone=True), nullable=True))
    if 'review_failed_at' not in cols:
        op.add_column('team_project_tasks', sa.Column('review_failed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c['name'] for c in insp.get_columns('team_project_tasks')}
    for name in ('review_failed_at', 'review_last_attempt_at', 'review_attempts'):
        if name in cols:
            op.drop_column('team_project_tasks', name)
