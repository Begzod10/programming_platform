"""lesson_project_drafts (in-browser lesson-project editor drafts)

Revision ID: d2f8a6c4e917
Revises: c6e1a4b8d203
Create Date: 2026-12-11
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd2f8a6c4e917'
down_revision: Union[str, None] = 'c6e1a4b8d203'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent: the app's startup create_all may already have made the table.
    insp = sa.inspect(op.get_bind())
    if "lesson_project_drafts" in insp.get_table_names():
        return
    op.create_table(
        "lesson_project_drafts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_id", sa.Integer(), sa.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("files_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("student_id", "lesson_id", name="uq_lesson_project_draft_student_lesson"),
    )
    op.create_index("ix_lesson_project_drafts_student_id", "lesson_project_drafts", ["student_id"])
    op.create_index("ix_lesson_project_drafts_lesson_id", "lesson_project_drafts", ["lesson_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "lesson_project_drafts" in insp.get_table_names():
        op.drop_table("lesson_project_drafts")
