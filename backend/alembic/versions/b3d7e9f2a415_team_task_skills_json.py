"""team_project_tasks.skills_json (Full Stack certificate phase 2)

Revision ID: b3d7e9f2a415
Revises: b3d7e9f1a2c4
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b3d7e9f2a415'
down_revision: Union[str, None] = 'b3d7e9f1a2c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(bind) -> bool:
    return any(c["name"] == "skills_json" for c in sa.inspect(bind).get_columns("team_project_tasks"))


def upgrade() -> None:
    # Nullable, no default: existing rows simply stay NULL. Idempotent because the app's startup
    # reconcile (app/db/database.py) may already have added it.
    if not _has_column(op.get_bind()):
        op.add_column('team_project_tasks', sa.Column('skills_json', sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column(op.get_bind()):
        op.drop_column('team_project_tasks', 'skills_json')
