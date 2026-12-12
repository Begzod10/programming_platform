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
    dropped: list[Any] = []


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
    # dashboard card: {"projects": {joined, submitted, accepted}, "qualifying", "avg_score", "capstone", "next_step"}
    stats: Optional[dict] = None
    # «Kerakli kurslar»: [{"area", "label", "percent", "has_project", "level", "advanced"}] (fullstack_courses)
    required_courses: list[dict] = []
    # finished teams with teammates who have no GitHub login: [{"project_title", "names": [display name]}]
    teammates_without_github: list[dict] = []


class DecideChecks(BaseModel):
    explain_code: bool
    live_change: bool
    algorithms: bool
    accessibility: bool
    userbot_telethon: bool  # the student's own Telethon userbot works live (requirement "userbot_telethon")
    userbot_pyrogram: bool  # the student's own Pyrogram userbot works live (requirement "userbot_pyrogram")
    # the student showed their solo capstone working live (requirement "capstone_live"); a default so an
    # older page that does not send it gets "not checked" instead of a 422
    capstone_live: bool = False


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
    # solo capstone: {"title", "topic_status", "status", "ai_score", "attempts", "max_attempts"} or None
    capstone: Optional[dict] = None


class RatingOut(BaseModel):
    computed_at: datetime
    groups: list[RatingGroup]
    students: list[RatingRow]


# ---- solo capstone ----

class CapstoneTopicIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=1000)


class CapstoneSubmitIn(BaseModel):
    repo_url: str = Field(max_length=500)
    live_url: str = Field(max_length=500)


class CapstoneOut(BaseModel):
    id: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    topic_status: Optional[str] = None
    topic_note: Optional[str] = None
    repo_url: Optional[str] = None
    live_url: Optional[str] = None
    status: str
    ai_score: Optional[int] = None
    attempts: int
    max_attempts: int
    last_submitted_at: Optional[datetime] = None
    checked_at: Optional[datetime] = None
    unlocked: bool
    can_submit: bool
    block: Optional[dict] = None
    items: list[Any] = []
    result: dict = {}
    history: list[Any] = []
    ideas: list[Any] = []


class TeacherCapstoneOut(BaseModel):
    id: int
    student_id: int
    student_full_name: str
    title: str
    description: str
    topic_status: str
    topic_note: Optional[str] = None
    repo_url: Optional[str] = None
    live_url: Optional[str] = None
    status: str
    ai_score: Optional[int] = None
    attempts: int
    max_attempts: int
    checked_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class CapstoneTopicDecideIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: Optional[str] = Field(default=None, max_length=1000)
