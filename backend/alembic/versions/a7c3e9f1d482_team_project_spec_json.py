"""team_projects.spec_json (teacher-written team projects: the ticked technologies)

Revision ID: a7c3e9f1d482
Revises: d2f8a6c4e917
Create Date: 2026-12-11
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a7c3e9f1d482'
down_revision: Union[str, None] = 'd2f8a6c4e917'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent: the app's startup create_all / column sync may already have added it.
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("team_projects")}
    if "spec_json" not in cols:
        op.add_column("team_projects", sa.Column("spec_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("team_projects", "spec_json")
