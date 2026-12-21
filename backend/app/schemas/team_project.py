from datetime import date, datetime
from typing import List, Literal, Optional, Dict

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.user import StudentLevel


class SkillProfileCompletedCourse(BaseModel):
    course_id: int
    title: str
    category: Optional[str] = None


class SkillProfilePastProject(BaseModel):
    title: str
    technologies_used: List[str] = []
    grade: Optional[str] = None
    ai_strengths: Optional[str] = None
    ai_improvements: Optional[str] = None


class SkillProfile(BaseModel):
    """A student's knowledge/skill snapshot — the input the team-project AI
    planner uses to assign pieces and pick a lead. Deliberately NOT the same
    thing as Student.current_level, which only tracks lifetime_points (an
    activity measure, not a knowledge map) — see skill_profile_service.py.
    """
    student_id: int
    full_name: str
    current_level: StudentLevel
    lifetime_points: int

    completed_courses: List[SkillProfileCompletedCourse] = []
    completed_lessons_by_course: Dict[int, int] = {}
    # Accuracy topics come from two different groupings merged into one flat
    # dict (see skill_profile_service.py's module docstring for why): course
    # category names (e.g. "Web Asoslari") and exercise types (e.g.
    # "multiple_choice"). Only included where attempts >= 5.
    exercise_accuracy_by_topic: Dict[str, float] = {}
    past_projects: List[SkillProfilePastProject] = []
    technologies_seen: List[str] = []

    streak: int
    last_activity_date: Optional[date] = None

    summary: str

    model_config = ConfigDict(from_attributes=True)


# ── Team Projects API shapes ───────────────────────────────────────────────

class TeamProjectSpec(BaseModel):
    """The technologies a teacher ticked for a teacher-written project. "auto" = the platform picks
    (the same rotation as auto-formed teams), "none" = leave it out. See team_project_custom.py."""
    frontend: Literal["auto", "vanilla", "react_ts"] = "auto"
    # "none" = a frontend-only static site (HTML, CSS, vanilla JS, localStorage, public APIs via fetch).
    backend: Literal["auto", "none", "flask", "django", "fastapi", "express", "aiogram"] = "auto"
    css: Literal["auto", "none", "css_tailwind", "css_bootstrap", "css_sass"] = "auto"
    ai: bool = False
    userbot: Literal["auto", "none", "userbot_telethon", "userbot_pyrogram"] = "auto"
    docker_ci: bool = False
    tests: bool = False

    @model_validator(mode="after")
    def _react_needs_a_js_or_fastapi_backend(self):
        if self.frontend == "react_ts" and self.backend in ("flask", "django"):
            raise ValueError("React + TypeScript faqat FastAPI yoki Express bilan ishlaydi")
        if self.backend == "none":
            # A static site has no server: these pieces live on the backend. Frontend tests (Jest) are fine.
            needs_backend = [name for name, on in (
                ("AI endpoint", self.ai), ("Docker + CI", self.docker_ci),
                ("Userbot", self.userbot not in ("auto", "none")),
                ("React + TypeScript", self.frontend == "react_ts"),
            ) if on]
            if needs_backend:
                raise ValueError(f"Backend yo'q loyihada bo'lmaydi: {', '.join(needs_backend)} — "
                                 "ular backend talab qiladi")
        return self


class TeamProjectCreate(BaseModel):
    group_id: int
    course_id: Optional[int] = None
    team_size: int = Field(default=2, ge=2, le=10)
    deadline_days: int = Field(default=14, ge=1, le=365)
    # Explicit roster the teacher picked, NOT necessarily group_id's full
    # membership — lets a teacher exclude a student who won't be
    # participating, or pull students in from another of their groups.
    # group_id stays required (the FK, and the "one active assignment per
    # group" collision check use it) but no longer determines who's on a
    # team; every id here must belong to one of the teacher's own groups
    # or flows (validated in create_team_project), not just this one.
    student_ids: List[int] = Field(min_length=2)
    # Teacher-written project (the new form): the picked students are ONE team, the teacher writes the
    # title and what it must contain and ticks the technologies. Without `spec` the old auto-formation
    # (team_size, rotated themes and stacks) runs unchanged.
    spec: Optional[TeamProjectSpec] = None
    title: Optional[str] = Field(default=None, max_length=300)
    description: Optional[str] = Field(default=None, max_length=4000)
    # Optional Russian name/overview; left empty, they are translated in the background.
    title_ru: Optional[str] = Field(default=None, max_length=300)
    description_ru: Optional[str] = Field(default=None, max_length=4000)
    lead_student_id: Optional[int] = None

    @model_validator(mode="after")
    def _spec_needs_title_and_description(self):
        if self.spec is not None and not ((self.title or "").strip() and (self.description or "").strip()):
            raise ValueError("Loyiha nomi va tavsifi kerak")
        return self


class CandidateCourse(BaseModel):
    course_id: int
    title: str
    percent: int
    last_at: Optional[datetime] = None


class CandidateRead(BaseModel):
    """A student in the teacher's team picker: finished courses, the current one, per-area ratios."""
    student_id: int
    finished: List[CandidateCourse] = []
    current: Optional[CandidateCourse] = None
    areas: Dict[str, float] = {}


class TeacherReviewBody(BaseModel):
    """A teacher's own verdict on a submitted task, overriding/standing in for
    the AI review (e.g. when the AI is off, down, or got it wrong)."""
    decision: Literal["approve", "request_changes"]
    comment: Optional[str] = Field(default=None, max_length=2000)


class ExtendDeadlineBody(BaseModel):
    days: int = Field(ge=1, le=90)


class TaskRead(BaseModel):
    id: int
    order: int
    title: str
    title_ru: str
    description: str
    description_ru: str
    required_level: str
    interface_contract: dict
    acceptance_criteria: List[str]
    acceptance_criteria_ru: List[str] = []
    depends_on: List[int]
    estimated_hours: int
    status: str
    assigned_student_id: Optional[int] = None
    assigned_student_name: Optional[str] = None
    submission_url: Optional[str] = None
    # "/uploads/projects/<uuid>.zip" when the work was handed in as a ZIP (the team lead needs it to assemble the project)
    submission_files: Optional[str] = None
    ai_score: Optional[int] = None
    ai_feedback: Optional[dict] = None
    lead_comment: Optional[str] = None
    deadline_at: Optional[datetime] = None
    # "checking" while the AI review runs, "failed" when it could not finish
    # (the student gets a retry button), None otherwise.
    review_state: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class MemberRead(BaseModel):
    student_id: int
    full_name: str
    role: str
    level_at_assignment: str


class TeamRead(BaseModel):
    id: int
    name: str
    status: str
    theme: Optional[str] = None
    theme_label: Optional[str] = None
    tech_stack: Optional[str] = None
    tech_stack_label: Optional[str] = None
    project_title: Optional[str] = None
    project_description: Optional[str] = None
    # Russian twins (None until filled — the UI then shows the Uzbek text).
    project_title_ru: Optional[str] = None
    project_description_ru: Optional[str] = None
    lead_student_id: Optional[int] = None
    final_project_id: Optional[int] = None
    generation_attempts: int = 0
    # Set when the teacher closed the team («Jamoani yopish»): submit/finalize are blocked from then on.
    closed_at: Optional[datetime] = None
    # Server-computed: final submitted, teacher closed, or deadline passed — peer ratings open then.
    # Blocks nothing (only closed_at blocks student submit/finalize).
    finished: bool = False
    # The fixed API contract the team's pieces are built against (None for older teams).
    shared_contract: Optional[dict] = None
    # Lessons the team had not studied when the project was assigned (see blueprint `requires`).
    unmet_lessons: List[str] = []
    members: List[MemberRead] = []
    tasks: List[TaskRead] = []
    # Set only on the student's own team in GET /my: the final Project was
    # rejected (private/empty repo, or graded below 75), so the lead may
    # finalize again; final_feedback says why, final_score is the AI score
    # (None when there was no review).
    can_refinalize: bool = False
    final_feedback: Optional[str] = None
    final_score: Optional[int] = None


class TeamProjectRead(BaseModel):
    id: int
    group_id: int
    course_id: Optional[int] = None
    status: str
    team_size: int
    deadline_days: int
    created_at: datetime
    # Teacher-written projects only (auto-formed ones have no project-level text; see TeamRead.project_title).
    title: Optional[str] = None
    title_ru: Optional[str] = None
    description: Optional[str] = None
    description_ru: Optional[str] = None
    # Teacher list only: archived_at is set once archived; can_archive is True when the project is over.
    archived_at: Optional[datetime] = None
    can_archive: bool = False
    # Set only on the create response: e.g. the chosen deadline is shorter than recommended.
    warning: Optional[str] = None
    teams: List[TeamRead] = []


class MyTeamProjectRead(BaseModel):
    team_project: TeamProjectRead
    my_team: TeamRead
    my_role: str


class TaskSubmitBody(BaseModel):
    # 255 = TeamProjectTask.submission_url's column size (a longer value
    # used to pass validation and then fail at the database).
    submission_url: Optional[str] = Field(None, max_length=255)
    submission_files: Optional[str] = Field(None, max_length=255)


class ReassignBody(BaseModel):
    student_id: int


class FinalizeBody(BaseModel):
    # Project.github_url / live_demo_url are String(255).
    github_url: Optional[str] = Field(None, max_length=255)
    live_demo_url: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = None
    # Alternative to github_url: the ref POST /teams/{id}/final-zip returned.
    # Exactly one of the two is required (checked in finalize_team).
    project_files: Optional[str] = Field(None, max_length=255)


class PeerRatingItem(BaseModel):
    rated_student_id: int
    score: int = Field(ge=1, le=5)
    comment: Optional[str] = None


class PeerRatingRead(BaseModel):
    """Teacher-only view of a submitted peer rating — see GET
    /teams/{team_id}/peer-ratings. Deliberately NOT part of TeamRead: that
    schema is shared with the student-facing /my endpoint and the
    team_ws_manager realtime channel a student's own team is pushed over,
    so embedding raw rater identity/comments there would leak exactly the
    "who rated me what" visibility peer feedback is supposed to keep from
    the person being rated."""
    rater_student_id: int
    rater_name: str
    rated_student_id: int
    rated_name: str
    score: int
    comment: Optional[str] = None
    created_at: datetime


class MyPeerRatingRead(BaseModel):
    """A student's own view of ratings THEY gave — see GET
    /teams/{team_id}/peer-ratings/mine. Unlike PeerRatingRead this is safe
    for the rating student themselves (no "who rated me what" leak, since
    rater is always the caller) — it exists so the peer-rating form can
    hydrate to an already-submitted state after a reload instead of
    silently resetting to blank, inviting an accidental overwrite of a
    rating the student already gave."""
    rated_student_id: int
    score: int
    comment: Optional[str] = None


class TeamEventRead(BaseModel):
    """Teacher-only view of TeamProjectEvent rows — see GET
    /teams/{team_id}/events. TeamProjectEvent is an append-only audit log
    that every state change in this feature already writes to (team
    formation, AI plan generation/failure, reassignment, finalization,
    points, AI task review), but until this endpoint nothing ever read it
    back — a real audit trail nobody could audit. `payload` is the
    event's free-form JSON, parsed; shape depends on `event_type` (see
    each write site for what it carries)."""
    id: int
    event_type: str
    actor_student_id: Optional[int] = None
    actor_name: Optional[str] = None
    payload: dict = {}
    created_at: datetime


class ManualTaskItem(BaseModel):
    """One task in a teacher-authored plan — see POST
    /teams/{team_id}/manual-plan. Same shape as what the AI planner
    materializes into TeamProjectTask, just entered by a human instead of
    parsed from an LLM response."""
    assigned_student_id: int
    title: str
    title_ru: str
    description: str
    description_ru: str
    required_level: str
    interface_contract: dict = {}
    acceptance_criteria: List[str] = []
    acceptance_criteria_ru: List[str] = []
    # 0-based indices into THIS tasks list — same contract as the AI
    # planner's depends_on (see TeamProjectTask.depends_on_json).
    depends_on: List[int] = []
    estimated_hours: int = Field(default=4, gt=0)


class TeamRussianBody(BaseModel):
    """Teacher edits what a Russian-UI student sees; empty = show the Uzbek text."""
    project_title_ru: Optional[str] = Field(default=None, max_length=300)
    project_description_ru: Optional[str] = Field(default=None, max_length=4000)


class ManualPlanBody(BaseModel):
    project_title: str
    project_description: str = ""
    tasks: List[ManualTaskItem]


class HistoryTeamRow(BaseModel):
    team_id: int
    name: str
    status: str
    place: Optional[int] = None          # only teams that finished get a place
    is_mine: bool = False
    approved_tasks: int = 0
    total_tasks: int = 0
    avg_score: Optional[int] = None
    final_grade: Optional[str] = None
    points: int = 0
    summary: str = ""
    summary_ru: str = ""
    # Other teams' members are never listed — only the student's own team.
    members: List[str] = []


class HistoryProjectRead(BaseModel):
    team_project_id: int
    title: str
    title_ru: Optional[str] = None
    status: str
    created_at: datetime
    total_teams: int
    finished_teams: int
    my_place: Optional[int] = None
    teams: List[HistoryTeamRow] = []
