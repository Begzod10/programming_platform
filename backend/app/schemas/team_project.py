from datetime import date, datetime
from typing import List, Literal, Optional, Dict

from pydantic import BaseModel, ConfigDict, Field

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
    lead_student_id: Optional[int] = None
    final_project_id: Optional[int] = None
    generation_attempts: int = 0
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
    status: str
    created_at: datetime
    total_teams: int
    finished_teams: int
    my_place: Optional[int] = None
    teams: List[HistoryTeamRow] = []
