"""Full Stack certificate: fullstack_defenses and fullstack_certificates

Revision ID: a8c5d3e1f620
Revises: f7b3e2a91c04
Create Date: 2026-12-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a8c5d3e1f620'
down_revision: Union[str, None] = 'f7b3e2a91c04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())

    if "fullstack_defenses" not in existing:
        op.create_table(
            "fullstack_defenses",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
            sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(12), nullable=False, server_default="requested"),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("checks_json", sa.Text(), nullable=True),
            sa.Column("teacher_note", sa.Text(), nullable=True),
            sa.Column("random_file_json", sa.Text(), nullable=True),
            sa.Column("requirements_snapshot_json", sa.Text(), nullable=False),
        )
        op.create_index("ix_fullstack_defenses_student_id", "fullstack_defenses", ["student_id"])
        op.create_index("ix_fullstack_defenses_teacher_id", "fullstack_defenses", ["teacher_id"])
        op.create_index("ix_fullstack_defenses_status", "fullstack_defenses", ["status"])
        op.create_index(
            "uq_fullstack_defenses_one_open", "fullstack_defenses", ["student_id"],
            unique=True, postgresql_where=sa.text("status = 'requested'"),
            sqlite_where=sa.text("status = 'requested'"),
        )

    if "fullstack_certificates" not in existing:
        op.create_table(
            "fullstack_certificates",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
            sa.Column("defense_id", sa.Integer(), sa.ForeignKey("fullstack_defenses.id", ondelete="SET NULL"), nullable=True),
            sa.Column("code", sa.String(16), nullable=False),
            sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("issued_by_teacher_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="SET NULL"), nullable=True),
            sa.Column("evidence_json", sa.Text(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_reason", sa.Text(), nullable=True),
            sa.Column("revoked_by_teacher_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="SET NULL"), nullable=True),
            sa.UniqueConstraint("student_id", name="uq_fullstack_certificates_student_id"),
        )
        op.create_index("ix_fullstack_certificates_code", "fullstack_certificates", ["code"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_fullstack_certificates_code", table_name="fullstack_certificates")
    op.drop_table("fullstack_certificates")
    op.drop_index("uq_fullstack_defenses_one_open", table_name="fullstack_defenses")
    op.drop_index("ix_fullstack_defenses_status", table_name="fullstack_defenses")
    op.drop_index("ix_fullstack_defenses_teacher_id", table_name="fullstack_defenses")
    op.drop_index("ix_fullstack_defenses_student_id", table_name="fullstack_defenses")
    op.drop_table("fullstack_defenses")
