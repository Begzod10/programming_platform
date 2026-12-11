from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.utils.datetime_utils import utcnow


class LessonProjectDraft(Base):
    """A lesson project being written in the in-browser editor (students who
    have no computer). One row per student and lesson, autosaved; submitting
    turns the files into a ZIP for the normal project pipeline."""
    __tablename__ = "lesson_project_drafts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id: Mapped[int] = mapped_column(
        ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    # JSON list of {"name", "content"}, in tab order
    files_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("student_id", "lesson_id", name="uq_lesson_project_draft_student_lesson"),
    )
