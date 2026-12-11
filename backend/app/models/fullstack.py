"""Full Stack certificate: a teacher-run defense and the certificate it can lead to.

Plain-string statuses (no DB enum), like code_task.py.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.utils.datetime_utils import utcnow

REQUESTED, PASSED, FAILED = "requested", "passed", "failed"


class FullStackDefense(Base):
    __tablename__ = "fullstack_defenses"
    __table_args__ = (
        # at most one open defense per student, enforced by the database
        Index("uq_fullstack_defenses_one_open", "student_id", unique=True,
              postgresql_where=text("status = 'requested'"),
              sqlite_where=text("status = 'requested'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("students.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default=REQUESTED, server_default=REQUESTED, index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    checks_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    teacher_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    random_file_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requirements_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)


class FullStackCertificate(Base):
    __tablename__ = "fullstack_certificates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, unique=True)
    defense_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("fullstack_defenses.id", ondelete="SET NULL"), nullable=True)
    code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, index=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    issued_by_teacher_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    revoked_by_teacher_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("students.id", ondelete="SET NULL"), nullable=True)


class FullStackGitCheck(Base):
    """Cached GitHub PR/review check of one student in one team repo ("Git workflow" requirement).
    result_json: {"login", "repo", "error", "prs": [{"number", "title", "url", "merged_at", "approved_by"}]}"""
    __tablename__ = "fullstack_git_checks"
    __table_args__ = (UniqueConstraint("student_id", "team_id", name="uq_fullstack_git_checks_student_team"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    team_id: Mapped[int] = mapped_column(
        ForeignKey("team_project_teams.id", ondelete="CASCADE"), nullable=False, index=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


TOPIC_PROPOSED, TOPIC_APPROVED, TOPIC_REJECTED = "proposed", "approved", "rejected"
CAP_NONE, CAP_CHECKING, CAP_PASSED, CAP_FAILED = "none", "checking", "passed", "failed"


class FullStackCapstone(Base):
    """The student's solo capstone: one full app built alone (Full Stack "capstone" requirement).
    Topic approved by the student's own teacher, then repo + live URL checked in the background.
    result_json: {"items": [{key,label,label_ru,done}], "backend", "live", "author", "review", "skills", "error"};
    history_json: the last attempts [{at, score, passed}]."""
    __tablename__ = "fullstack_capstones"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    teacher_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("students.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    topic_status: Mapped[str] = mapped_column(String(12), nullable=False, default=TOPIC_PROPOSED,
                                              server_default=TOPIC_PROPOSED)
    topic_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    repo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    live_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=CAP_NONE, server_default=CAP_NONE)
    ai_score: Mapped[Optional[int]] = mapped_column(nullable=True)
    attempts: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")
    last_submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    result_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    history_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
