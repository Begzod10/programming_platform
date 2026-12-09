"""students.github_username + fullstack_git_checks (Full Stack "Git workflow", phase 2 PR-E)

Revision ID: c6e1a4b8d203
Revises: b3d7e9f2a415
Create Date: 2026-12-10
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c6e1a4b8d203'
down_revision: Union[str, None] = 'b3d7e9f2a415'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEX = "ux_students_github_username"


def upgrade() -> None:
    # Idempotent: the app's startup reconcile / create_all may already have done parts of this.
    insp = sa.inspect(op.get_bind())
    if not any(c["name"] == "github_username" for c in insp.get_columns("students")):
        op.add_column("students", sa.Column("github_username", sa.String(39), nullable=True))  # existing rows: NULL
    if not any(i["name"] == _INDEX for i in insp.get_indexes("students")):
        op.create_index(_INDEX, "students", ["github_username"], unique=True)
    if "fullstack_git_checks" not in insp.get_table_names():
        op.create_table(
            "fullstack_git_checks",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
            sa.Column("team_id", sa.Integer(), sa.ForeignKey("team_project_teams.id", ondelete="CASCADE"), nullable=False),
            sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("result_json", sa.Text(), nullable=False),
            sa.UniqueConstraint("student_id", "team_id", name="uq_fullstack_git_checks_student_team"),
        )
        op.create_index("ix_fullstack_git_checks_student_id", "fullstack_git_checks", ["student_id"])
        op.create_index("ix_fullstack_git_checks_team_id", "fullstack_git_checks", ["team_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "fullstack_git_checks" in insp.get_table_names():
        op.drop_table("fullstack_git_checks")
    if any(i["name"] == _INDEX for i in insp.get_indexes("students")):
        op.drop_index(_INDEX, table_name="students")
    if any(c["name"] == "github_username" for c in insp.get_columns("students")):
        op.drop_column("students", "github_username")
