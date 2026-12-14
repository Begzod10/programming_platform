from datetime import datetime, date
from typing import List, Optional, TYPE_CHECKING
import enum
from sqlalchemy.orm import validates
from sqlalchemy import (
    String, Integer, Boolean, DateTime, Date, Enum, Text, func, ForeignKey
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.course import student_courses

if TYPE_CHECKING:
    from app.models.course import Course
    from app.models.project import Project
    from app.models.student_achievement import StudentAchievement
    from app.models.student_degree import StudentDegree
    from app.models.ranking import Ranking
    from app.models.group import Group
    from app.models.flow import Flow
    from app.models.certificate import CourseCertificate


class UserRole(str, enum.Enum):
    student = "student"
    teacher = "teacher"


class StudentLevel(str, enum.Enum):
    Beginner = "Beginner"
    Intermediate = "Intermediate"
    Advanced = "Advanced"


class Student(Base):
    __tablename__ = "students"

    # Primary key
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # Auth fields
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)

    # Profile fields
    full_name: Mapped[Optional[str]] = mapped_column(String(255))
    avatar_url: Mapped[Optional[str]] = mapped_column(String(512))
    bio: Mapped[Optional[str]] = mapped_column(Text)

    # Role
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole),
        default=UserRole.student,
        server_default="student",
        nullable=False
    )

    # Student fields
    enrollment_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    current_level: Mapped[StudentLevel] = mapped_column(
        Enum(StudentLevel),
        default=StudentLevel.Beginner,
        server_default="Beginner",
        nullable=False
    )
    # Spendable balance. Goes up on earn, down when the student buys from the
    # store. Named `total_points` for historical reasons; think of it as the
    # student's coin wallet. Do NOT read this for level or leaderboard rank —
    # those read `lifetime_points` so buying cosmetics never lowers status.
    total_points: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    # Monotonic career total — every earn increments it; spending never
    # decreases it. This is what drives `current_level` (via the validator
    # below) and what `ranking_service` writes into `rankings.total_points`
    # for the leaderboard. Split from `total_points` so the store economy
    # can deduct coins without also demoting the student and dropping them
    # in the rankings.
    lifetime_points: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    global_rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Daily-activity streak. Bumped by streak_service.bump_streak() whenever
    # the student does meaningful work (exercise submit, lesson complete,
    # project submit, dictionary quiz). Read-heavy field — denormalized on
    # the row so the FE streak widget renders without a join.
    # 'uz' | 'ru': the language the student last used the site in, remembered from their own requests
    # (exercise_service.submit_exercise). NULL until first seen. Read by vocab_seed_service.resolve_lang.
    ui_lang: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    current_streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    longest_streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_activity_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # Demo visitor: signed up with just a name, may only look at the first two
    # lessons of the demo course, never submits, earns nothing and is invisible
    # to rankings and teacher/admin statistics. See app/core/demo.py.
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False, index=True
    )

    # Status fields
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Gennis specific fields
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    balance: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    surname: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Synced from gennis/turon (see gennis_service.py's sync_*_data) — both
    # source systems have real birth-date data for most accounts, but
    # student_platform itself has no registration-time collection of its
    # own, so this stays nullable and is advisory: never gate access on it
    # being present, only on it being absent-vs-a-real-value when it is.
    birth_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    gennis_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # unique=True documents the real constraint — enforced in prod via the
    # partial index in database.py::_reconcile_indexes (ix_students_
    # gennis_id predates it as a plain non-unique index; create_all never
    # touches this already-existing column on the deployed DB, so this
    # flag only takes effect for a fresh table). See the 2026-09-14
    # reconcile entry for why: a duplicate gennis_id/turon_id row silently
    # corrupted a teacher's roster sync and crashed login for everyone in
    # it before this was caught.
    gennis_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True, unique=True)
    # Turon and gennis mint ids independently, so the same integer can refer to
    # two different real people — this MUST stay a separate column from
    # gennis_id, never a shared "external_id". See auth_service.login's
    # `source` branch.
    turon_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True, unique=True)
    # GitHub login (lowercase), set by the student on their profile; the Full Stack "Git workflow"
    # requirement reads merged/approved PRs by it. Unique: one login, one student (prod: the
    # ux_students_github_username index in database.py::_reconcile_indexes).
    github_username: Mapped[Optional[str]] = mapped_column(String(39), nullable=True, unique=True)

    @property
    def identity_managed(self) -> bool:
        """True when name and photo come from gennis-v2 / turon-v2 (the student
        cannot edit them here); a local-only or demo account owns its own."""
        return bool(self.gennis_id or self.turon_id) and not self.is_demo

    # Presence (app/services/presence.py): last successful login, and last authenticated request
    # (throttled). Shown only to the student's own teachers; NULL = never seen since this shipped.
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )

    # Foreign keys
    group_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"),
        nullable=True
    )

    # Relationships
    groups: Mapped[List["Group"]] = relationship(
        "Group",
        secondary="student_groups",
        back_populates="students",
        lazy="selectin"
    )

    # Turon-only — see app/models/flow.py. Gennis has no equivalent concept.
    flows: Mapped[List["Flow"]] = relationship(
        "Flow",
        secondary="student_flows",
        back_populates="students",
        lazy="selectin"
    )

    projects: Mapped[List["Project"]] = relationship(
        "Project",
        back_populates="student",
        cascade="all, delete-orphan"
    )

    student_achievements: Mapped[List["StudentAchievement"]] = relationship(
        "StudentAchievement",
        back_populates="student",
        cascade="all, delete-orphan"
    )

    student_degrees: Mapped[List["StudentDegree"]] = relationship(
        "StudentDegree",
        back_populates="student",
        cascade="all, delete-orphan"
    )

    enrolled_courses: Mapped[List["Course"]] = relationship(
        "Course",
        secondary="student_courses",
        back_populates="students",
        lazy="selectin"
    )

    ranking: Mapped[Optional["Ranking"]] = relationship(
        "Ranking",
        back_populates="student",
        uselist=False,
        cascade="all, delete-orphan"
    )

    group: Mapped[Optional["Group"]] = relationship(
        "Group",
        back_populates="students",
        foreign_keys="Student.group_id",
        overlaps="groups"  # Added overlaps to avoid warning
    )

    lesson_completions: Mapped[List["LessonCompletion"]] = relationship(
        "LessonCompletion",
        back_populates="student",
        cascade="all, delete-orphan"
    )

    taught_courses: Mapped[List["Course"]] = relationship(
        "Course",
        back_populates="instructor"
    )

    certificates: Mapped[List["CourseCertificate"]] = relationship(
        "CourseCertificate",
        back_populates="student",
        cascade="all, delete-orphan"
    )

    managed_groups: Mapped[List["Group"]] = relationship(
        "Group",
        back_populates="teacher",
        foreign_keys="Group.teacher_id"
    )

    # Turon-only, mirrors managed_groups — see app/models/flow.py.
    managed_flows: Mapped[List["Flow"]] = relationship(
        "Flow",
        back_populates="teacher",
        foreign_keys="Flow.teacher_id"
    )

    dictionary_words = relationship("UserDictionary", back_populates="student")

    @validates('lifetime_points')
    def sync_level_with_points(self, key, value):
        # Level tracks lifetime (earned) points, not the spendable balance.
        # This way buying a theme can lower `total_points` without demoting
        # the student.
        points = value if value is not None else 0

        if points >= 5000:
            self.current_level = StudentLevel.Advanced
        elif points >= 1000:
            self.current_level = StudentLevel.Intermediate
        else:
            self.current_level = StudentLevel.Beginner

        return points

    def __repr__(self) -> str:
        return f"<Student(id={self.id}, username={self.username}, role={self.role})>"
