from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class RequirementOut(BaseModel):
    key: str
    title_uz: str
    title_ru: str
    locked: bool
    done: bool
    progress: str
    evidence: list[Any] = []
    items: list[Any] = []
    teacher_check: bool = False


class DefenseOut(BaseModel):
    """Student-facing: never carries the random defense file or the requirement snapshot."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    teacher_id: Optional[int] = None
    status: str
    requested_at: datetime
    decided_at: Optional[datetime] = None
    teacher_note: Optional[str] = None
    checks: Optional[Any] = None


class CertificateBrief(BaseModel):
    code: str
    issued_at: datetime
    revoked: bool


class FullStackMe(BaseModel):
    requirements: list[RequirementOut]
    can_request: bool
    open_defense: Optional[DefenseOut] = None
    last_failed: Optional[DefenseOut] = None
    retry_after: Optional[datetime] = None
    certificate: Optional[CertificateBrief] = None
    github_username: Optional[str] = None
    git_checked_at: Optional[datetime] = None


class DecideChecks(BaseModel):
    explain_code: bool
    live_change: bool
    algorithms: bool
    accessibility: bool
    userbot_telethon: bool  # the student's own Telethon userbot works live (requirement "userbot_telethon")
    userbot_pyrogram: bool  # the student's own Pyrogram userbot works live (requirement "userbot_pyrogram")


class DecideIn(BaseModel):
    decision: Literal["approve", "reject"]
    checks: DecideChecks
    notes: dict[str, str] = Field(default_factory=dict)
    teacher_note: Optional[str] = None


class TeacherDefenseOut(BaseModel):
    id: int
    student_full_name: str
    status: str
    requested_at: datetime
    decided_at: Optional[datetime] = None
    random_file: Optional[Any] = None
    requirements: list[Any] = []
    checks: Optional[Any] = None
    teacher_note: Optional[str] = None


class DecideOut(TeacherDefenseOut):
    certificate_code: Optional[str] = None


class VerifyOut(BaseModel):
    code: str
    full_name: str
    issued_at: datetime
    teacher_full_name: str
    evidence: list[Any] = []
    revoked: bool
    revoked_at: Optional[datetime] = None


class RevokeIn(BaseModel):
    reason: str = Field(min_length=3)


class TeacherCertificateOut(BaseModel):
    id: int
    code: str
    student_full_name: str
    issued_at: datetime
    revoked: bool
    revoked_at: Optional[datetime] = None
    revoked_reason: Optional[str] = None


class GitCheckPR(BaseModel):
    number: int
    title: str = ""
    url: str
    merged_at: Optional[str] = None
    approved_by: Optional[str] = None


class GitCheckTeam(BaseModel):
    team_id: int
    project_title: Optional[str] = None
    repo: Optional[str] = None
    error: Optional[str] = None
    prs: list[GitCheckPR] = []


class GitCheckOut(BaseModel):
    checked_at: datetime
    teams: list[GitCheckTeam]


class TeacherStudentRoadmap(FullStackMe):
    """A student's roadmap as their teacher sees it (read-only)."""
    student_id: int
    full_name: str


class RatingRequirement(BaseModel):
    key: str
    title_uz: str
    title_ru: str
    done: bool
    progress: str
    teacher_check: bool = False


class RatingProjects(BaseModel):
    joined: int
    submitted: int
    accepted: int


class RatingCertificate(BaseModel):
    code: str
    revoked: bool


class RatingGroup(BaseModel):
    id: int
    name: str


class RatingRow(BaseModel):
    student_id: int
    full_name: str
    groups: list[str]
    done: int
    total: int
    requirements: list[RatingRequirement]
    projects: RatingProjects
    qualifying: int
    avg_score: Optional[float] = None
    next_step: Optional[RatingRequirement] = None
    certificate: Optional[RatingCertificate] = None
    open_defense: bool = False


class RatingOut(BaseModel):
    computed_at: datetime
    groups: list[RatingGroup]
    students: list[RatingRow]
