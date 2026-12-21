import asyncio
import json
import logging
import re
import uuid
from collections import defaultdict
from datetime import timedelta, timezone
from typing import Optional

from fastapi import (
    APIRouter, Depends, File, HTTPException, Query, UploadFile,
    WebSocket, WebSocketDisconnect, status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.core.security import decode_access_token
from app.api.v1.endpoints.team_game_common import spawn_background_task
from app.api.v1.endpoints.projects import PROJECTS_UPLOAD_DIR
from app.dependencies import get_db, get_current_teacher, get_current_student
from app.models.group import Group
from app.models.user import Student, UserRole
from app.models.team_project import (
    TeamProject, TeamProjectTeam, TeamProjectMember, TeamProjectTask,
    TeamProjectEvent, TeamProjectPeerRating, TaskStatus, TeamStatus, TeamProjectStatus,
)
from app.schemas.team_project import (
    TeamProjectCreate, TeamProjectRead, TeamRead, TaskRead, MemberRead,
    MyTeamProjectRead, TaskSubmitBody, ReassignBody, FinalizeBody, PeerRatingItem,
    PeerRatingRead, MyPeerRatingRead, TeamEventRead, ManualPlanBody, TeamRussianBody,
    TeacherReviewBody, ExtendDeadlineBody, HistoryProjectRead, HistoryTeamRow, CandidateRead,
)
from app.services.fullstack_certificate import finished_team_ids, refresh_git_checks_for_team, team_is_finished
from app.services.team_project_archive import is_past
from app.services.team_project_service import create_custom_team_project, create_team_project
from app.services.team_project_planner import generate_plan_for_team, validate_plan, MAX_GENERATION_ATTEMPTS
from app.services.team_project_task_review import review_is_running, review_state, review_task_submission
from app.services.team_project_constants import THEMES_BY_KEY, TECH_STACKS_BY_KEY
from app.services.project_service import ProjectService
from app.services.file_format_check import zip_format_warnings
from app.services.github_repo_service import github_repo_is_missing, parse_github_url, zip_bytes_have_code_file, zip_plain_text_only_names
from app.services.integrity_check import PLAIN_TEXT_UPLOAD_MESSAGE
from app.schemas.project import ProjectCreate
from app.models.project import Project
from app.utils.datetime_utils import utcnow
from app.ws.manager import team_ws_manager, team_project_ws_manager

logger = logging.getLogger(__name__)

router = APIRouter(redirect_slashes=False)

# Per-team lock for /teams/{id}/regenerate — see the comment at its call
# site. Small, bounded key space (one entry per team a regenerate was ever
# attempted on), not worth expiring for this endpoint's traffic.
_regenerate_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def _team_regenerate_lock(team_id: int) -> asyncio.Lock:
    return _regenerate_locks[team_id]


def _team_load_options():
    return [
        selectinload(TeamProject.teams).selectinload(TeamProjectTeam.members).selectinload(
            TeamProjectMember.student
        ),
        selectinload(TeamProject.teams).selectinload(TeamProjectTeam.tasks).selectinload(
            TeamProjectTask.assigned_student
        ),
    ]


async def _fetch_team_project(db: AsyncSession, team_project_id: int) -> TeamProject:
    tp = (await db.execute(
        select(TeamProject)
        .where(TeamProject.id == team_project_id)
        .options(*_team_load_options())
    )).unique().scalar_one_or_none()
    if tp is None:
        raise HTTPException(status_code=404, detail="Team-project topilmadi")
    return tp


def _task_read(task: TeamProjectTask) -> TaskRead:
    return TaskRead(
        id=task.id, order=task.order, title=task.title, title_ru=task.title_ru,
        description=task.description, description_ru=task.description_ru,
        required_level=task.required_level,
        interface_contract=json.loads(task.interface_contract_json or "{}"),
        acceptance_criteria=json.loads(task.acceptance_criteria_json or "[]"),
        acceptance_criteria_ru=json.loads(task.acceptance_criteria_ru_json or "[]"),
        depends_on=json.loads(task.depends_on_json or "[]"),
        estimated_hours=task.estimated_hours, status=task.status.value,
        assigned_student_id=task.assigned_student_id,
        assigned_student_name=(
            (task.assigned_student.full_name or task.assigned_student.username)
            if task.assigned_student else None
        ),
        submission_url=task.submission_url,
        submission_files=task.submission_files,
        ai_score=task.ai_score,
        ai_feedback=json.loads(task.ai_feedback_json) if task.ai_feedback_json else None,
        lead_comment=task.lead_comment,
        deadline_at=task.deadline_at,
        review_state=review_state(task),
    )


def _shared_contract(team: TeamProjectTeam) -> Optional[dict]:
    try:
        data = json.loads(team.shared_contract_json) if team.shared_contract_json else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _unmet_lessons(team: TeamProjectTeam) -> list:
    try:
        data = json.loads(team.unmet_lessons_json) if team.unmet_lessons_json else []
    except ValueError:
        return []
    return [x for x in data if isinstance(x, str)] if isinstance(data, list) else []


def _team_read(team: TeamProjectTeam, deadline_days: int) -> TeamRead:
    """deadline_days: the team project's, for TeamRead.finished (see team_is_finished)."""
    theme = THEMES_BY_KEY.get(team.theme)
    stack = TECH_STACKS_BY_KEY.get(team.tech_stack)
    return TeamRead(
        id=team.id, name=team.name, status=team.status.value,
        theme=team.theme, theme_label=theme["label"] if theme else team.theme,
        tech_stack=team.tech_stack, tech_stack_label=stack["label"] if stack else team.tech_stack,
        project_title=team.project_title, project_description=team.project_description,
        project_title_ru=team.project_title_ru, project_description_ru=team.project_description_ru,
        lead_student_id=team.lead_student_id, final_project_id=team.final_project_id,
        generation_attempts=team.generation_attempts,
        closed_at=team.closed_at,
        finished=team_is_finished(team, deadline_days),
        shared_contract=_shared_contract(team),
        unmet_lessons=_unmet_lessons(team),
        members=[
            MemberRead(
                student_id=m.student_id,
                full_name=(m.student.full_name or m.student.username) if m.student else str(m.student_id),
                role=m.role.value, level_at_assignment=m.level_at_assignment,
            )
            for m in team.members
        ],
        tasks=[_task_read(t) for t in team.tasks],
    )


def _redact_team_read_for_other_student(team: TeamProjectTeam, deadline_days: int) -> TeamRead:
    """Same as _team_read but for a team the viewer is NOT a member of —
    drops skill levels and task detail (score, feedback, submission URL).
    Per the spec's own guardrail: "Students never see other members' skill
    summaries, points, or level snapshots" — /my used to call _team_read
    unconditionally for every team in the project, leaking exactly this
    (plus every other team's task submissions/AI scores) to any student in
    the same team_project. Found while reviewing this endpoint, not
    reported; fixed here rather than just flagged given the severity."""
    theme = THEMES_BY_KEY.get(team.theme)
    stack = TECH_STACKS_BY_KEY.get(team.tech_stack)
    return TeamRead(
        id=team.id, name=team.name, status=team.status.value,
        theme=team.theme, theme_label=theme["label"] if theme else team.theme,
        tech_stack=team.tech_stack, tech_stack_label=stack["label"] if stack else team.tech_stack,
        project_title=team.project_title, project_description=team.project_description,
        project_title_ru=team.project_title_ru, project_description_ru=team.project_description_ru,
        lead_student_id=team.lead_student_id, final_project_id=team.final_project_id,
        generation_attempts=team.generation_attempts,
        closed_at=team.closed_at,
        finished=team_is_finished(team, deadline_days),
        members=[
            MemberRead(
                student_id=m.student_id,
                full_name=(m.student.full_name or m.student.username) if m.student else str(m.student_id),
                role=m.role.value, level_at_assignment="",
            )
            for m in team.members
        ],
        tasks=[],
    )


def _team_project_read(tp: TeamProject) -> TeamProjectRead:
    """Full, unredacted detail — teacher-only (create_assignment,
    list_assignments, get_assignment all require get_current_teacher)."""
    return TeamProjectRead(
        id=tp.id, group_id=tp.group_id, course_id=tp.course_id, status=tp.status.value,
        team_size=tp.team_size, deadline_days=tp.deadline_days, created_at=tp.created_at,
        title=tp.title, title_ru=tp.title_ru, description=tp.description, description_ru=tp.description_ru,
        archived_at=tp.archived_at, can_archive=is_past(tp, utcnow()),
        teams=[_team_read(t, tp.deadline_days) for t in tp.teams],
    )


def _team_project_read_for_student(tp: TeamProject, my_team_id: int) -> TeamProjectRead:
    """Same shape as _team_project_read, but every team other than the
    caller's own is redacted — see _redact_team_read_for_other_student."""
    return TeamProjectRead(
        id=tp.id, group_id=tp.group_id, course_id=tp.course_id, status=tp.status.value,
        team_size=tp.team_size, deadline_days=tp.deadline_days, created_at=tp.created_at,
        title=tp.title, title_ru=tp.title_ru, description=tp.description, description_ru=tp.description_ru,
        teams=[
            _team_read(t, tp.deadline_days) if t.id == my_team_id
            else _redact_team_read_for_other_student(t, tp.deadline_days)
            for t in tp.teams
        ],
    )


def _find_team_and_membership(tp: TeamProject, student_id: int):
    for team in tp.teams:
        for m in team.members:
            if m.student_id == student_id:
                return team, m
    return None, None


# ── Parent-bot notification ─────────────────────────────────────────────────
# Same fire-and-forget pattern as team_game_session_reports.py's
# _notify_parent_bot for a completed game session: a localhost POST to
# gennis_parent_bot, silently no-op'd if PARENT_BOT_URL/SECRET aren't
# configured, any failure swallowed and logged — a team being reviewed must
# never depend on the bot being alive.
_parent_bot_logger = logging.getLogger("parent_bot_notify")


async def _notify_parent_bot_team_project(student_id: int, team_id: int) -> None:
    url = (settings.PARENT_BOT_URL or "").rstrip("/")
    secret = settings.PARENT_BOT_SECRET
    if not url or not secret:
        return
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{url}/internal/team-project-complete",
                json={"student_id": student_id, "team_id": team_id},
                headers={"X-Internal-Secret": secret},
            )
    except Exception as exc:
        _parent_bot_logger.warning(
            "parent-bot team-project notify failed student=%d team=%d: %s",
            student_id, team_id, exc,
        )


# ── Realtime: broadcast helpers ─────────────────────────────────────────────
# Called after every mutation that changes what a connected socket should
# see — REST endpoints below, and team_project_planner.py's
# generate_plan_for_team (imports these locally at call time to avoid a
# module-load cycle, same pattern this file already uses for
# team_project_points_service.award_points in finalize_team below).

async def broadcast_team(db: AsyncSession, team_id: int) -> None:
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(
            selectinload(TeamProjectTeam.members).selectinload(TeamProjectMember.student),
            selectinload(TeamProjectTeam.tasks).selectinload(TeamProjectTask.assigned_student),
            selectinload(TeamProjectTeam.team_project),
        )
    )).scalar_one_or_none()
    if team is None:
        return
    await team_ws_manager.broadcast(
        team_id, {"type": "team_update", "data": _team_read(team, team.team_project.deadline_days).model_dump(mode="json")}
    )


async def broadcast_project(db: AsyncSession, team_project_id: int) -> None:
    tp = (await db.execute(
        select(TeamProject).where(TeamProject.id == team_project_id).options(*_team_load_options())
    )).unique().scalar_one_or_none()
    if tp is None:
        return
    await team_project_ws_manager.broadcast(
        team_project_id, {"type": "project_update", "data": _team_project_read(tp).model_dump(mode="json")}
    )


# ── Realtime: WebSocket endpoints ───────────────────────────────────────────
# Two channels, matching the two read shapes above — a team-scoped one for
# students (their own team only, same data _team_read already allows them)
# and a project-scoped one for the owning teacher (every team, same as
# GET /{team_project_id}). Same auth-via-query-token pattern as the
# team-game feature's WS endpoint (team_game_session.py) — a WebSocket
# handshake can't carry an Authorization header.

@router.websocket("/teams/{team_id}/ws")
async def team_ws(
        team_id: int,
        websocket: WebSocket,
        token: Optional[str] = Query(default=None),
        db: AsyncSession = Depends(get_db),
):
    user_id = decode_access_token(token) if token else None
    if user_id is None:
        await websocket.close(code=4001)
        return
    user = (await db.execute(select(Student).where(Student.id == user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        await websocket.close(code=4001)
        return

    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        await websocket.close(code=4004)
        return

    if user.role == UserRole.teacher:
        if team.team_project.teacher_id != user.id:
            await websocket.close(code=4003)
            return
    else:
        member = (await db.execute(
            select(TeamProjectMember).where(
                TeamProjectMember.team_id == team_id, TeamProjectMember.student_id == user.id,
            )
        )).scalar_one_or_none()
        if member is None:
            await websocket.close(code=4003)
            return

    await team_ws_manager.connect(team_id, websocket)
    try:
        tp = await _fetch_team_project(db, team.team_project_id)
        team_out = next((t for t in tp.teams if t.id == team_id), None)
        if team_out is not None:
            await websocket.send_json(
                {"type": "team_update", "data": _team_read(team_out, tp.deadline_days).model_dump(mode="json")}
            )
    except Exception as exc:
        import logging as _logging
        _logging.getLogger(__name__).warning("ws init error team=%d: %s", team_id, exc)
        await websocket.close(code=1011)
        team_ws_manager.disconnect(team_id, websocket)
        return

    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        team_ws_manager.disconnect(team_id, websocket)


@router.websocket("/{team_project_id}/ws")
async def team_project_ws(
        team_project_id: int,
        websocket: WebSocket,
        token: Optional[str] = Query(default=None),
        db: AsyncSession = Depends(get_db),
):
    user_id = decode_access_token(token) if token else None
    if user_id is None:
        await websocket.close(code=4001)
        return
    teacher = (await db.execute(select(Student).where(Student.id == user_id))).scalar_one_or_none()
    if not teacher or not teacher.is_active:
        await websocket.close(code=4001)
        return

    tp = (await db.execute(select(TeamProject).where(TeamProject.id == team_project_id))).scalar_one_or_none()
    if tp is None:
        await websocket.close(code=4004)
        return
    if tp.teacher_id != teacher.id:
        await websocket.close(code=4003)
        return

    await team_project_ws_manager.connect(team_project_id, websocket)
    try:
        full_tp = await _fetch_team_project(db, team_project_id)
        await websocket.send_json(
            {"type": "project_update", "data": _team_project_read(full_tp).model_dump(mode="json")}
        )
    except Exception as exc:
        import logging as _logging
        _logging.getLogger(__name__).warning("ws init error project=%d: %s", team_project_id, exc)
        await websocket.close(code=1011)
        team_project_ws_manager.disconnect(team_project_id, websocket)
        return

    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        team_project_ws_manager.disconnect(team_project_id, websocket)


# ── Teacher: create assignment ──────────────────────────────────────────────
@router.post("", response_model=TeamProjectRead, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=TeamProjectRead, status_code=status.HTTP_201_CREATED, include_in_schema=False)
async def create_assignment(
        body: TeamProjectCreate,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    group = (await db.execute(select(Group).where(Group.id == body.group_id))).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=404, detail="Guruh topilmadi")
    if group.teacher_id is not None and group.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Bu guruh sizga tegishli emas")

    from app.services.team_project_deadlines import (
        MIN_DAYS, TYPICAL_CRITICAL_PATH_HOURS, recommended_days,
    )
    if body.deadline_days < MIN_DAYS:
        raise HTTPException(
            status_code=400,
            detail=f"Muddat juda qisqa: kamida {MIN_DAYS} kun bo'lishi kerak (vazifalar 6–20 soat, birlashtirish uchun ham vaqt kerak)",
        )
    if body.spec is not None:
        tp = await create_custom_team_project(
            db, group_id=body.group_id, course_id=body.course_id, teacher_id=teacher.id,
            deadline_days=body.deadline_days, student_ids=body.student_ids, title=body.title.strip(),
            description=body.description.strip(), spec=body.spec, lead_student_id=body.lead_student_id,
            title_ru=body.title_ru, description_ru=body.description_ru,
        )
    else:
        tp = await create_team_project(
            db, group_id=body.group_id, course_id=body.course_id, teacher_id=teacher.id,
            team_size=body.team_size, deadline_days=body.deadline_days, student_ids=body.student_ids,
        )
    tp = await _fetch_team_project(db, tp.id)
    read = _team_project_read(tp)
    recommended = recommended_days(TYPICAL_CRITICAL_PATH_HOURS)
    if body.deadline_days < recommended:
        read.warning = (
            f"Tavsiya etilgan muddat kamida {recommended} kun: backend tayyor bo'lgach frontend ulanadi, "
            f"oxirida birlashtirish uchun vaqt kerak. Siz {body.deadline_days} kun tanladingiz."
        )
    return read


# ── Teacher: who to pick (course info for the team picker) ─────────────────
@router.get("/candidates", response_model=list[CandidateRead])
async def list_candidates(
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """Every student the teacher can put on a team (their groups and flows), with finished courses and
    the current course — one request for the whole picker, grouped queries (no N+1)."""
    from app.services.team_project_candidates import course_progress_by_student
    from app.services.teacher_students import teacher_student_ids_subquery
    reachable = teacher_student_ids_subquery(teacher.id)
    ids = sorted(set((await db.execute(select(reachable.c.student_id))).scalars().all()))
    progress = await course_progress_by_student(db, ids)
    return [CandidateRead(student_id=sid, **progress[sid]) for sid in ids]


# ── Teacher: list ────────────────────────────────────────────────────────────
@router.get("", response_model=list[TeamProjectRead])
@router.get("/", response_model=list[TeamProjectRead], include_in_schema=False)
async def list_assignments(
        archived: bool = False,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """The teacher's projects; `archived=true` lists the archive instead of the active ones."""
    rows = (await db.execute(
        select(TeamProject)
        .where(TeamProject.teacher_id == teacher.id)
        .where(TeamProject.archived_at.isnot(None) if archived else TeamProject.archived_at.is_(None))
        .options(*_team_load_options())
        .order_by(TeamProject.created_at.desc())
    )).unique().scalars().all()
    return [_team_project_read(tp) for tp in rows]


# ── Student: my team-project ────────────────────────────────────────────────
@router.get("/my", response_model=list[MyTeamProjectRead])
async def my_team_projects(
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    # Scoped to team projects this student actually belongs to (previously
    # fetched the WHOLE team_projects table and filtered in Python — a
    # platform-wide performance issue on top of the leak this also caused,
    # see _team_project_read_for_student above).
    team_project_ids = (await db.execute(
        select(TeamProjectTeam.team_project_id)
        .join(TeamProjectMember, TeamProjectMember.team_id == TeamProjectTeam.id)
        .where(TeamProjectMember.student_id == student.id)
        .distinct()
    )).scalars().all()
    if not team_project_ids:
        return []

    rows = (await db.execute(
        select(TeamProject)
        .where(TeamProject.id.in_(team_project_ids))
        .options(*_team_load_options())
        .order_by(TeamProject.id.desc())
    )).unique().scalars().all()

    out = []
    for tp in rows:
        team, membership = _find_team_and_membership(tp, student.id)
        if team is None:
            continue
        my_team = _team_read(team, tp.deadline_days)
        if team.status in (TeamStatus.submitted, TeamStatus.reviewed) and team.final_project_id:
            final = (await db.execute(
                select(Project.status, Project.reviewed_at, Project.instructor_feedback,
                       Project.points_earned)
                .where(Project.id == team.final_project_id)
            )).one_or_none()
            if final is not None and final.status == "Rejected":
                # Same condition finalize_team accepts a second finalize on.
                my_team.can_refinalize = True
                my_team.final_feedback = final.instructor_feedback
                if final.reviewed_at is not None:
                    my_team.final_score = final.points_earned or 0
        out.append(MyTeamProjectRead(
            team_project=_team_project_read_for_student(tp, team.id),
            my_team=my_team,
            my_role=membership.role.value,
        ))
    return out


@router.get("/my/history", response_model=list[HistoryProjectRead])
async def my_team_project_history(
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    """Every team project the student belongs to, newest first, with the standings of
    all teams (place only for finished teams) and a facts-based summary per team."""
    from app.services import team_project_history as hist

    ids = (await db.execute(
        select(TeamProjectTeam.team_project_id)
        .join(TeamProjectMember, TeamProjectMember.team_id == TeamProjectTeam.id)
        .where(TeamProjectMember.student_id == student.id)
        .distinct()
    )).scalars().all()
    if not ids:
        return []
    projects = (await db.execute(
        select(TeamProject).where(TeamProject.id.in_(ids)).options(*_team_load_options())
        .order_by(TeamProject.id.desc())
    )).unique().scalars().all()

    final_ids = [t.final_project_id for tp in projects for t in tp.teams if t.final_project_id]
    grades = {}
    if final_ids:
        grades = dict((await db.execute(
            select(Project.id, Project.grade).where(Project.id.in_(final_ids))
        )).all())

    now = utcnow()
    out = []
    for tp in projects:
        mine, _membership = _find_team_and_membership(tp, student.id)
        if mine is None:
            continue
        standings = hist.rank([
            hist.build_standing(t, grades.get(t.final_project_id), now) for t in tp.teams
        ])
        rows = []
        for s in standings:
            uz, ru = hist.summary(s)
            is_mine = s.team.id == mine.id
            rows.append(HistoryTeamRow(
                team_id=s.team.id, name=s.team.name, status=s.team.status.value, place=s.place,
                is_mine=is_mine, approved_tasks=s.approved, total_tasks=s.total,
                avg_score=s.avg_score, final_grade=s.final_grade, points=s.points,
                summary=uz, summary_ru=ru,
                members=[m.student.full_name or m.student.username for m in s.team.members] if is_mine else [],
            ))
        out.append(HistoryProjectRead(
            team_project_id=tp.id, title=hist.project_title(tp, mine),
            title_ru=hist.project_title_ru(tp, mine), status=tp.status.value,
            created_at=tp.created_at, total_teams=len(rows),
            finished_teams=sum(1 for r in rows if r.place is not None),
            my_place=next((r.place for r in rows if r.is_mine), None), teams=rows,
        ))
    return out


# ── Detail (teacher-only — students use /my, which redacts other teams) ────
@router.get("/{team_project_id}", response_model=TeamProjectRead)
async def get_assignment(
        team_project_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    tp = await _fetch_team_project(db, team_project_id)
    if tp.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    return _team_project_read(tp)


# ── Teacher: archive / restore a finished project ──────────────────────────
@router.post("/{team_project_id}/archive", response_model=TeamProjectRead)
async def archive_assignment(
        team_project_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    tp = await _fetch_team_project(db, team_project_id)
    if tp.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    if tp.archived_at is None:
        if not is_past(tp, utcnow()):
            raise HTTPException(
                status_code=400,
                detail="Loyihaning muddati hali o'tmagan: ishlayotgan loyihani arxivlab bo'lmaydi",
            )
        tp.archived_at = utcnow()
        await db.commit()
    return _team_project_read(tp)


@router.post("/{team_project_id}/unarchive", response_model=TeamProjectRead)
async def unarchive_assignment(
        team_project_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    tp = await _fetch_team_project(db, team_project_id)
    if tp.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    if tp.archived_at is not None:
        tp.archived_at = None
        await db.commit()
    return _team_project_read(tp)


# ── Teacher: regenerate a team's plan ───────────────────────────────────────
@router.post("/teams/{team_id}/regenerate", response_model=TeamRead)
async def regenerate_team_plan(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    # Without this lock, two overlapping regenerate calls for the same team
    # (a teacher double-clicking while the AI call is slow — confirmed
    # live on team 1 of assignment 1, "Onlayn do'kon": two requests 15s
    # apart each read the same pre-race task set, each deleted it and
    # generated its own independent plan, leaving 4 tasks instead of 2 and
    # burning 2 of the team's 3 generation_attempts on what the teacher
    # experienced as one click) both pass the attempts check and the
    # "delete old tasks" step against the same stale snapshot, so neither
    # one's delete removes the other's freshly inserted tasks.
    #
    # An in-process asyncio.Lock (not a DB row lock) on purpose: the
    # backend runs as a single uvicorn worker (see deployment notes), so
    # this fully serializes same-team regenerates without holding a DB
    # transaction open across the slow AI call the way with_for_update
    # would.
    async with _team_regenerate_lock(team_id):
        team = (await db.execute(
            select(TeamProjectTeam)
            .where(TeamProjectTeam.id == team_id)
            .options(selectinload(TeamProjectTeam.team_project))
        )).scalar_one_or_none()
        if team is None:
            raise HTTPException(status_code=404, detail="Jamoa topilmadi")
        if team.team_project.teacher_id != teacher.id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")
        _guard_team_not_finalized(team)
        if team.generation_attempts >= MAX_GENERATION_ATTEMPTS:
            raise HTTPException(status_code=400, detail="Urinishlar soni tugadi (3/3)")

        # Clear previously-generated tasks before regenerating, so the old
        # plan doesn't sit alongside a new one.
        old_tasks = (await db.execute(
            select(TeamProjectTask).where(TeamProjectTask.team_id == team_id)
        )).scalars().all()
        for t in old_tasks:
            await db.delete(t)
        if old_tasks:
            db.add(TeamProjectEvent(
                team_project_id=team.team_project_id, team_id=team_id,
                actor_student_id=teacher.id, event_type="plan_regenerated",
                payload_json=json.dumps({"deleted_tasks": len(old_tasks)}),
            ))
        await db.flush()

        await generate_plan_for_team(db, team_id, refresh_skills=True)

        tp = await _fetch_team_project(db, team.team_project_id)
        team_out = next(t for t in tp.teams if t.id == team_id)
        return _team_read(team_out, tp.deadline_days)


# ── Teacher: author a plan by hand (AI-disabled / attempts-exhausted fallback) ─
@router.post("/teams/{team_id}/manual-plan", response_model=TeamRead)
async def create_manual_plan(
        team_id: int,
        body: ManualPlanBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """Teacher-authored fallback for when AI planning isn't usable — no
    provider configured, or /regenerate already hit MAX_GENERATION_ATTEMPTS
    with nothing usable. Before this endpoint, a team stuck in either
    situation had no way forward at all: /regenerate just re-runs the same
    AI call, which is useless when AI is genuinely disabled, and there was
    no other path to `working`. Held to the exact same correctness bar as
    an AI plan via validate_plan (acyclic depends_on, matching
    consumes/produces, level-appropriate assignment) — a human plan that
    breaks the same contract the frontend/teacher tooling relies on is
    just as broken as an AI one.
    """
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(
            selectinload(TeamProjectTeam.team_project),
            selectinload(TeamProjectTeam.members),
        )
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    if team.status != TeamStatus.forming:
        raise HTTPException(
            status_code=400,
            detail="Qo'lda reja faqat hali rejasi yo'q jamoa uchun mumkin",
        )

    members = team.members
    member_index_by_student_id = {m.student_id: i for i, m in enumerate(members)}
    for task in body.tasks:
        if task.assigned_student_id not in member_index_by_student_id:
            raise HTTPException(
                status_code=400,
                detail=f"Student {task.assigned_student_id} bu jamoa a'zosi emas",
            )

    # validate_plan addresses tasks by position in `members`, the same way
    # the AI path's members_summary does (see team_project_planner.py) —
    # map each task's assigned_student_id to that position before reusing it.
    members_summary = [{"student_id": m.student_id, "level": m.level_at_assignment} for m in members]
    plan_tasks = [
        {
            **task.model_dump(exclude={"assigned_student_id"}),
            "assign_to_member_index": member_index_by_student_id[task.assigned_student_id],
        }
        for task in body.tasks
    ]
    plan_errors = validate_plan(
        {"tasks": plan_tasks}, members_summary,
    )
    if plan_errors:
        raise HTTPException(status_code=400, detail="; ".join(plan_errors))

    team.project_title = body.project_title
    team.project_description = body.project_description
    # The old Russian described the old text; it is translated again in the background after the commit.
    team.project_title_ru = None
    team.project_description_ru = None
    team.ai_plan_json = None  # no AI plan exists for a manually-authored one
    team.plan_generated_at = utcnow()
    team.status = TeamStatus.working

    deadline_at = utcnow() + timedelta(days=team.team_project.deadline_days)
    for order, task in enumerate(body.tasks):
        db.add(TeamProjectTask(
            team_id=team.id,
            assigned_student_id=task.assigned_student_id,
            order=order,
            title=task.title, title_ru=task.title_ru,
            description=task.description, description_ru=task.description_ru,
            required_level=task.required_level,
            interface_contract_json=json.dumps(task.interface_contract),
            acceptance_criteria_json=json.dumps(task.acceptance_criteria),
            acceptance_criteria_ru_json=json.dumps(task.acceptance_criteria_ru),
            depends_on_json=json.dumps(task.depends_on),
            estimated_hours=task.estimated_hours,
            deadline_at=deadline_at,
        ))

    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team.id,
        event_type="plan_created_manually",
        payload_json=json.dumps({"teacher_id": teacher.id, "task_count": len(body.tasks)}),
    ))
    await db.commit()
    from app.services.team_project_ru import fill_team_ru_standalone
    spawn_background_task(fill_team_ru_standalone(team_id))

    tp = await _fetch_team_project(db, team.team_project_id)
    team_out = next(t for t in tp.teams if t.id == team_id)
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return _team_read(team_out, tp.deadline_days)



# ── Submission ownership / duplicate checks and ZIP clean-up ───────────────
REPO_TAKEN_MSG = ("Bu GitHub repo boshqa o'quvchi tomonidan allaqachon topshirilgan — "
                  "o'zingizning repongizni yuboring")
BAD_ZIP_REF_MSG = "Fayl havolasi noto'g'ri — ZIP faylni qaytadan yuklang"
ZIP_TAKEN_MSG = "Bu ZIP fayl boshqa topshiriqqa tegishli — o'z faylingizni yuklang"
# Exactly what upload_task_zip (and projects.py's upload) hand back.
_ZIP_REF_RE = re.compile(
    r"^/uploads/projects/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.zip$"
)


def _repo_key(url: Optional[str]) -> Optional[str]:
    """owner/repo, lower-cased: the same repo however the link is written
    (case, .git, trailing slash, /tree/<branch>)."""
    parsed = parse_github_url(url or "")
    return f"{parsed[0]}/{parsed[1]}".lower() if parsed else None


async def _repo_taken_by_outsider(db: AsyncSession, url: str, team_id: int) -> bool:
    """True when a student outside this team already handed in the same
    repo (a team task or a regular project). Teammates may share one repo,
    and a student may reuse their own earlier repo."""
    key = _repo_key(url)
    if key is None:
        return False
    member_ids = select(TeamProjectMember.student_id).where(TeamProjectMember.team_id == team_id)
    pattern = f"%github.com/{key}%"
    urls = list((await db.execute(
        select(TeamProjectTask.submission_url).where(
            func.lower(TeamProjectTask.submission_url).like(pattern),
            TeamProjectTask.assigned_student_id.not_in(member_ids),
        )
    )).scalars().all())
    urls += (await db.execute(
        select(Project.github_url).where(
            func.lower(Project.github_url).like(pattern),
            Project.student_id.not_in(member_ids),
        )
    )).scalars().all()
    # LIKE is only a pre-filter (repo "x" also matches "x2"): compare exactly.
    return any(_repo_key(u) == key for u in urls)


async def _zip_ref_used_elsewhere(db: AsyncSession, ref: str, task_id: Optional[int] = None,
                                  project_id: Optional[int] = None) -> bool:
    task_q = select(TeamProjectTask.id).where(TeamProjectTask.submission_files == ref)
    if task_id is not None:
        task_q = task_q.where(TeamProjectTask.id != task_id)
    if (await db.execute(task_q.limit(1))).first() is not None:
        return True
    project_q = select(Project.id).where(Project.project_files == ref)
    if project_id is not None:
        project_q = project_q.where(Project.id != project_id)
    return (await db.execute(project_q.limit(1))).first() is not None


async def _remove_zip_if_unused(db: AsyncSession, ref: str) -> None:
    """Delete a replaced / deleted task's ZIP from disk unless something
    else still points at it. Best-effort: never fails the request."""
    if not ref or not _ZIP_REF_RE.match(ref):
        return
    try:
        if await _zip_ref_used_elsewhere(db, ref):
            return
        (PROJECTS_UPLOAD_DIR / ref.rsplit("/", 1)[-1]).unlink(missing_ok=True)
    except Exception as e:
        logger.warning("[team-project] could not remove old ZIP %s: %s", ref, e)

ZIP_MAX_BYTES = 15 * 1024 * 1024


async def _read_valid_zip(file: UploadFile) -> bytes:
    """Read an uploaded ZIP and refuse anything the AI review could never
    pass: wrong type, empty, over 15MB, broken, no real files, plain text
    only, or no readable code file. Shared by the task and final uploads."""
    import zipfile
    import io

    allowed_types = ["application/zip", "application/x-zip-compressed", "application/octet-stream"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Faqat ZIP fayl!")

    contents = await file.read()
    if len(contents) == 0:
        raise HTTPException(status_code=400, detail="ZIP fayl bo'sh!")
    if len(contents) > ZIP_MAX_BYTES:
        raise HTTPException(status_code=400, detail="ZIP fayl 15MB dan katta!")

    try:
        with zipfile.ZipFile(io.BytesIO(contents)) as zf:
            real_files = [n for n in zf.namelist() if not n.endswith("/")]
            if not real_files:
                raise HTTPException(status_code=400, detail="ZIP ichida fayl yo'q!")
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Noto'g'ri ZIP fayl!")

    # Same gate projects.py's upload-zip uses: reject anything that would
    # only ever fail AI review later (a ZIP that's just images/binaries),
    # rather than letting the task sit "submitted" forever with no code to
    # actually review.
    txt_only = zip_plain_text_only_names(contents)
    if txt_only:
        raise HTTPException(
            status_code=400,
            detail=PLAIN_TEXT_UPLOAD_MESSAGE.format(files=", ".join(txt_only[:5])),
        )
    if not zip_bytes_have_code_file(contents):
        raise HTTPException(
            status_code=400,
            detail="ZIP'da o'qiladigan kod fayli yo'q (faqat rasm/binar yoki "
                   "arxiv fayllar bor). Haqiqiy loyiha fayllaringizni "
                   "(.html, .css, .js va h.k.) to'g'ridan-to'g'ri ZIP qiling.",
        )
    return contents


# ── Student: upload a ZIP for a task (alternative to a GitHub URL) ─────────
# Two-step by design, mirroring app/api/v1/endpoints/projects.py's own
# upload-zip: this endpoint only validates + saves the file and hands back
# a submission_files reference, exactly the same string shape submit_task
# already accepts (TaskSubmitBody.submission_files). It never touches the
# task row itself — the frontend still calls POST .../submit with that
# reference to actually submit, so review_task_submission/broadcast stay
# defined in exactly one place instead of being duplicated here.
@router.post("/teams/{team_id}/tasks/{task_id}/upload-zip")
async def upload_task_zip(
        team_id: int, task_id: int,
        file: UploadFile = File(...),
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        )
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")
    if task.assigned_student_id != student.id:
        raise HTTPException(status_code=403, detail="Bu vazifa sizga tegishli emas")

    # Same state rules as /submit — don't store a file the submit would reject
    # (every rejected upload leaves an orphan file on disk).
    team = (await db.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == team_id)
    )).scalar_one()
    _guard_team_not_finalized(team)
    _guard_team_not_closed(team)
    if task.status == TaskStatus.approved:
        raise HTTPException(status_code=400, detail="Bu vazifa allaqachon tasdiqlangan")
    if review_is_running(task):
        # A second submit mid-review would race the running review (and
        # spend another AI call); wait for its result instead.
        raise HTTPException(
            status_code=409,
            detail="Oldingi topshiriq hali tekshirilmoqda — natijani kuting",
        )
    # The deadline is soft: a student must never be locked out of the only place their
    # team's work is submitted. A late submission is accepted (submitted_at > deadline_at
    # shows it) — the teacher can still extend the deadline for everyone.

    contents = await _read_valid_zip(file)

    filename = f"{uuid.uuid4()}.zip"
    filepath = PROJECTS_UPLOAD_DIR / filename
    with open(filepath, "wb") as f:
        f.write(contents)

    return {"submission_files": f"/uploads/projects/{filename}", "format_warnings": zip_format_warnings(contents)}


# ── Student: submit a task ──────────────────────────────────────────────────
@router.post("/teams/{team_id}/tasks/{task_id}/submit", response_model=TaskRead)
async def submit_task(
        team_id: int, task_id: int, body: TaskSubmitBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        )
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")
    if task.assigned_student_id != student.id:
        raise HTTPException(status_code=403, detail="Bu vazifa sizga tegishli emas")
    if not body.submission_url and not body.submission_files:
        raise HTTPException(status_code=400, detail="Havola yoki fayl kerak")

    team = (await db.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == team_id)
    )).scalar_one()
    _guard_team_not_finalized(team)
    _guard_team_not_closed(team)
    if task.status == TaskStatus.approved:
        raise HTTPException(status_code=400, detail="Bu vazifa allaqachon tasdiqlangan")
    if review_is_running(task):
        # A second submit mid-review would race the running review (and
        # spend another AI call); wait for its result instead.
        raise HTTPException(
            status_code=409,
            detail="Oldingi topshiriq hali tekshirilmoqda — natijani kuting",
        )
    # The deadline is soft: a student must never be locked out of the only place their
    # team's work is submitted. A late submission is accepted (submitted_at > deadline_at
    # shows it) — the teacher can still extend the deadline for everyone.
    if body.submission_url and parse_github_url(body.submission_url) is None:
        raise HTTPException(status_code=400, detail="GitHub havolasi noto'g'ri")
    if body.submission_url and await _repo_taken_by_outsider(db, body.submission_url, team_id):
        raise HTTPException(status_code=400, detail=REPO_TAKEN_MSG)
    if body.submission_files:
        if not _ZIP_REF_RE.match(body.submission_files):
            raise HTTPException(status_code=400, detail=BAD_ZIP_REF_MSG)
        if await _zip_ref_used_elsewhere(db, body.submission_files, task_id=task_id):
            raise HTTPException(status_code=400, detail=ZIP_TAKEN_MSG)
    if body.submission_url and await github_repo_is_missing(body.submission_url):
        # Without this the AI is told "code unreadable" and scores at most 30, and the student only finds out
        # after the review (one student sent ~20 submissions before noticing).
        raise HTTPException(
            status_code=400,
            detail="Repo topilmadi yoki private. GitHub'da repo sozlamalarida uni Public qiling "
                   "va havolani qayta yuboring",
        )

    replaced_zip = task.submission_files if task.submission_files != body.submission_files else None
    task.submission_url = body.submission_url
    task.submission_files = body.submission_files
    task.submitted_at = utcnow()
    task.status = TaskStatus.submitted
    # A resubmission starts a fresh review: the stuck-review sweep only picks
    # up tasks with reviewed_at IS NULL, so a stale value from the previous
    # review would leave a failed re-review stuck forever.
    task.reviewed_at = None
    task.ai_score = None
    task.ai_feedback_json = None
    task.lead_comment = None
    task.review_attempts = 0
    task.review_last_attempt_at = None
    task.review_failed_at = None
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=student.id, event_type="task_submitted",
        payload_json=json.dumps({
            "task_id": task_id,
            "kind": "url" if body.submission_url else "zip",
        }),
    ))
    # Mark the first attempt as started now, so a quick second submit is
    # refused even before the background review gets going.
    task.review_last_attempt_at = utcnow()
    await db.commit()

    # The AI review takes up to ~80 s: run it in the background and answer
    # right away with review_state="checking"; the result reaches the page
    # over the team websocket (broadcast after the review).
    if replaced_zip:
        await _remove_zip_if_unused(db, replaced_zip)

    spawn_background_task(_review_in_background(task_id, team_id, review_task_submission))
    # Same MissingGreenlet crash as reassign_task below, on the same
    # uncached task.assigned_student access inside _task_read — this is
    # the student-facing submit flow, so it's hit far more often.
    await db.refresh(task, attribute_names=["assigned_student"])

    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return _task_read(task)


async def _review_in_background(task_id: int, team_id: int, review_fn) -> None:
    """Runs one AI review on its own DB session (the request's session is
    closed by then) and pushes the result to the team's live pages.
    `review_fn` is passed in (not looked up here) so the function the
    request saw is the one that runs."""
    from app.db.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            try:
                await review_fn(db, task_id)
            except Exception as e:
                logger.warning("[task-review] background review of task=%d failed: %s", task_id, e)
            team_project_id = (await db.execute(
                select(TeamProjectTeam.team_project_id).where(TeamProjectTeam.id == team_id)
            )).scalar_one_or_none()
            if team_project_id is None:
                return
            await broadcast_team(db, team_id)
            await broadcast_project(db, team_project_id)
    except Exception as e:
        logger.warning("[task-review] background broadcast for task=%d failed: %s", task_id, e)


_RETRY_REVIEW_COOLDOWN_MIN = 5


# ── Student: retry a failed AI review ──────────────────────────────────────
@router.post("/teams/{team_id}/tasks/{task_id}/retry-review", response_model=TaskRead)
async def retry_task_review(
        team_id: int, task_id: int,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        ).with_for_update()
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")
    if task.assigned_student_id != student.id:
        raise HTTPException(status_code=403, detail="Bu vazifa sizga tegishli emas")
    if review_state(task) != "failed":
        raise HTTPException(status_code=409, detail="Bu vazifa hozir qayta tekshiruvni kutmayapti")
    last = task.review_last_attempt_at
    if last is not None:
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if last > utcnow() - timedelta(minutes=_RETRY_REVIEW_COOLDOWN_MIN):
            raise HTTPException(
                status_code=429,
                detail=f"Qayta urinish uchun {_RETRY_REVIEW_COOLDOWN_MIN} daqiqa kuting",
            )
    task.review_failed_at = None
    task.review_last_attempt_at = utcnow()
    await db.commit()

    spawn_background_task(_review_in_background(task_id, team_id, review_task_submission))
    await db.refresh(task, attribute_names=["assigned_student"])
    await broadcast_team(db, team_id)
    return _task_read(task)


def _is_past(moment) -> bool:
    if moment is None:
        return False
    if moment.tzinfo is None:  # SQLite hands back naive datetimes
        moment = moment.replace(tzinfo=timezone.utc)
    return moment < utcnow()


async def _load_owned_team(db: AsyncSession, team_id: int, teacher: Student) -> TeamProjectTeam:
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    return team


# ── Teacher: approve / request changes on a submitted task ──────────────────
@router.post("/teams/{team_id}/tasks/{task_id}/teacher-review", response_model=TaskRead)
async def teacher_review_task(
        team_id: int, task_id: int, body: TeacherReviewBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """The teacher's own verdict. Until now only the AI could approve a task,
    so with the AI off/down — or simply wrong — a team could never finish.
    Overrides a pending or changes_requested AI result; an already-approved
    task is final (its points are awarded at finalize)."""
    team = await _load_owned_team(db, team_id, teacher)
    _guard_team_not_finalized(team)

    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        )
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")
    if task.status == TaskStatus.approved:
        raise HTTPException(status_code=400, detail="Bu vazifa allaqachon tasdiqlangan")
    if task.status not in (TaskStatus.submitted, TaskStatus.changes_requested):
        raise HTTPException(status_code=400, detail="Vazifa hali topshirilmagan")
    comment = (body.comment or "").strip() or None
    if body.decision == "request_changes" and not comment:
        raise HTTPException(status_code=400, detail="O'zgartirish so'rashda izoh yozing")

    task.status = (
        TaskStatus.approved if body.decision == "approve" else TaskStatus.changes_requested
    )
    task.lead_comment = comment
    task.reviewed_at = utcnow()
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=teacher.id, event_type="task_reviewed_by_teacher",
        payload_json=json.dumps({"task_id": task_id, "decision": body.decision}),
    ))
    await db.commit()
    if task.status == TaskStatus.approved:
        from app.services.team_project_integration import unlock_integration_if_ready
        await unlock_integration_if_ready(db, team_id)
    await db.refresh(task, attribute_names=["assigned_student"])

    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return _task_read(task)


# ── Teacher: give a team more time ───────────────────────────────────────────
@router.post("/teams/{team_id}/extend-deadline")
async def extend_team_deadline(
        team_id: int, body: ExtendDeadlineBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """Submissions are rejected once a task's deadline passes; this resets the
    deadline of every not-yet-approved task on the team to now + N days."""
    team = await _load_owned_team(db, team_id, teacher)
    _guard_team_not_finalized(team)

    new_deadline = utcnow() + timedelta(days=body.days)
    tasks = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.team_id == team_id, TeamProjectTask.status != TaskStatus.approved,
        )
    )).scalars().all()
    for t in tasks:
        t.deadline_at = new_deadline
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=teacher.id, event_type="deadline_extended",
        payload_json=json.dumps({"days": body.days, "tasks": len(tasks)}),
    ))
    await db.commit()
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return {"extended_tasks": len(tasks), "deadline_at": new_deadline.isoformat()}


TEAM_CLOSED_DETAIL = "Jamoa yopilgan"  # the frontend's localizeTeamProjectError adds the Russian


def _guard_team_not_closed(team: TeamProjectTeam) -> None:
    """Once the teacher closed the team («Jamoani yopish»), its record is frozen: the approved tasks
    count toward the certificate and nothing more may be submitted or finalized. A passed deadline
    never blocks — only closed_at does."""
    if team.closed_at is not None:
        raise HTTPException(status_code=409, detail=TEAM_CLOSED_DETAIL)


# ── Teacher: close the team («Jamoani yopish») ───────────────────────────────
@router.post("/teams/{team_id}/close", response_model=TeamRead)
async def close_team(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """Ends the team early: its approved tasks now count toward the Full Stack certificate (see
    fullstack_certificate), and task submit / finalize answer 409 from here on."""
    await _load_owned_team(db, team_id, teacher)
    # Lock the row before the checks (as finalize_team does): a close racing a finalize must not
    # set closed_at on a team that has just submitted its final.
    team = (await db.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == team_id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one()
    if team.status in (TeamStatus.submitted, TeamStatus.reviewed):
        raise HTTPException(status_code=409, detail="Jamoa allaqachon yakunlangan")
    _guard_team_not_closed(team)

    team.closed_at = utcnow()
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=teacher.id, event_type="team_closed",
        payload_json=json.dumps({}),
    ))
    await db.commit()
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    tp = await _fetch_team_project(db, team.team_project_id)
    return _team_read(next(t for t in tp.teams if t.id == team_id), tp.deadline_days)


# ── Teacher: Russian name / overview of a team ──────────────────────────────
@router.patch("/teams/{team_id}/russian", response_model=TeamRead)
async def edit_team_russian(
        team_id: int, body: TeamRussianBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """The teacher types or corrects what a Russian-UI student sees. Empty = show the Uzbek text. Where the
    team shows the project's own title/overview (a teacher-written project), the project's Russian changes too."""
    from app.services.team_project_ru import clean
    team = await _load_owned_team(db, team_id, teacher)
    tp = team.team_project
    title_ru, description_ru = clean(body.project_title_ru), clean(body.project_description_ru)
    team.project_title_ru, team.project_description_ru = title_ru, description_ru
    if clean(team.project_title) and clean(team.project_title) == clean(tp.title):
        tp.title_ru = title_ru
    if clean(team.project_description) and clean(team.project_description) == clean(tp.description):
        tp.description_ru = description_ru
    await db.commit()
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    tp = await _fetch_team_project(db, team.team_project_id)
    return _team_read(next(t for t in tp.teams if t.id == team_id), tp.deadline_days)


# ── Teacher: delete a task ───────────────────────────────────────────────────
def _guard_team_not_finalized(team: TeamProjectTeam) -> None:
    """Shared guard for both delete endpoints below — once a team has
    finalized (submitted/reviewed), its tasks are what final grading and
    any awarded points are based on; deleting one after the fact would
    silently corrupt that record. Before finalize, task.points_awarded is
    always 0 regardless of individual task approval (only
    team_project_points_service, run from the finalize endpoint, ever
    sets it) — so there's nothing to unwind for a still-in-progress team."""
    if team.status in (TeamStatus.submitted, TeamStatus.reviewed):
        raise HTTPException(
            status_code=400,
            detail="Jamoa allaqachon yakunlangan — vazifalarni o'chirib bo'lmaydi",
        )


@router.delete("/teams/{team_id}/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
        team_id: int, task_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    _guard_team_not_finalized(team)

    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        )
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")

    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=teacher.id, event_type="task_deleted",
        payload_json=json.dumps({"task_id": task_id, "title": task.title}),
    ))
    deleted_order = task.order
    deleted_zip = task.submission_files
    await db.delete(task)
    await db.flush()

    # Other tasks may list the deleted one in depends_on (by `order`); a
    # dangling reference would show as a blocker nobody can ever clear.
    siblings = (await db.execute(
        select(TeamProjectTask).where(TeamProjectTask.team_id == team_id)
    )).scalars().all()
    for sib in siblings:
        deps = json.loads(sib.depends_on_json or "[]")
        if deleted_order in deps:
            sib.depends_on_json = json.dumps([d for d in deps if d != deleted_order])

    # No tasks left — the team has no plan again, same shape as right
    # after formation, so the regenerate/manual-plan UI naturally
    # reappears instead of showing an empty grid with no way forward.
    remaining = (await db.execute(
        select(func.count()).select_from(TeamProjectTask).where(TeamProjectTask.team_id == team_id)
    )).scalar_one()
    if remaining == 0:
        team.status = TeamStatus.forming

    await db.commit()
    if deleted_zip:
        await _remove_zip_if_unused(db, deleted_zip)
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)


@router.delete("/teams/{team_id}/tasks", status_code=status.HTTP_204_NO_CONTENT)
async def delete_all_tasks(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """Bulk sibling of delete_task — clears every task on a team in one
    call, for a teacher who wants to scrap a whole plan and regenerate/
    hand-author it from scratch rather than deleting tasks one at a time."""
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    _guard_team_not_finalized(team)

    tasks = (await db.execute(
        select(TeamProjectTask).where(TeamProjectTask.team_id == team_id)
    )).scalars().all()
    if not tasks:
        return

    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=teacher.id, event_type="task_deleted",
        payload_json=json.dumps({"count": len(tasks), "bulk": True}),
    ))
    zips = [t.submission_files for t in tasks if t.submission_files]
    for task in tasks:
        await db.delete(task)
    team.status = TeamStatus.forming
    await db.commit()
    for ref in zips:
        await _remove_zip_if_unused(db, ref)
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)


# ── Teacher: reassign a task ─────────────────────────────────────────────────
@router.post("/teams/{team_id}/tasks/{task_id}/reassign", response_model=TaskRead)
async def reassign_task(
        team_id: int, task_id: int, body: ReassignBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    # No ownership check existed at all here — any teacher account could
    # reassign any task on any team platform-wide. Found while reviewing
    # this endpoint, not reported; fixed given the severity, matching the
    # same check regenerate_team_plan already does correctly above.
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")

    task = (await db.execute(
        select(TeamProjectTask).where(
            TeamProjectTask.id == task_id, TeamProjectTask.team_id == team_id,
        )
    )).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Vazifa topilmadi")
    _guard_team_not_finalized(team)
    if task.status == TaskStatus.approved:
        # Points were already awarded to the current assignee; resetting the
        # task would let the new assignee be paid for it again.
        raise HTTPException(status_code=400, detail="Tasdiqlangan vazifani qayta tayinlab bo'lmaydi")
    member = (await db.execute(
        select(TeamProjectMember).where(
            TeamProjectMember.team_id == team_id, TeamProjectMember.student_id == body.student_id,
        )
    )).scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=400, detail="Bu o'quvchi jamoa a'zosi emas")

    db.add(TeamProjectEvent(
        team_project_id=(await db.execute(
            select(TeamProjectTeam.team_project_id).where(TeamProjectTeam.id == team_id)
        )).scalar_one(),
        team_id=team_id, actor_student_id=teacher.id, event_type="task_reassigned",
        payload_json=json.dumps({"task_id": task_id, "to_student_id": body.student_id}),
    ))
    if task.assigned_student_id != body.student_id and task.interface_contract_json:
        # the planner's `why` explains why the previous assignee got this piece; it is wrong for the new one
        try:
            contract = json.loads(task.interface_contract_json)
        except ValueError:
            contract = None
        if isinstance(contract, dict) and contract.pop("why", None) is not None:
            task.interface_contract_json = json.dumps(contract, ensure_ascii=False)
    task.assigned_student_id = body.student_id
    task.status = TaskStatus.assigned
    task.submission_url = None
    task.submission_files = None
    task.submitted_at = None
    task.reviewed_at = None
    task.ai_score = None
    task.ai_feedback_json = None
    await db.commit()
    # db.refresh(task) only reloads scalar columns, not relationships —
    # _task_read accesses task.assigned_student, which crashes with
    # MissingGreenlet on the first un-cached access outside an explicit
    # async-aware load. Confirmed this is a real, reproducible 500 on
    # every actual call to this endpoint (not just a test artifact) while
    # writing the regression test for it.
    await db.refresh(task, attribute_names=["assigned_student"])
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return _task_read(task)


# ── Points settlement (finalize, peer ratings, scheduler sweep) ─────────────
async def _refresh_team_project_status(db: AsyncSession, team_project_id: int) -> None:
    """A team can reach "reviewed" from finalize or later from the sweep, so
    the project-level status is recomputed from its teams in both places."""
    tp = await _fetch_team_project(db, team_project_id)
    if tp.teams and all(t.status in (TeamStatus.submitted, TeamStatus.reviewed) for t in tp.teams):
        new_status = (
            TeamProjectStatus.reviewed
            if all(t.status == TeamStatus.reviewed for t in tp.teams)
            else TeamProjectStatus.submitted
        )
        if tp.status != new_status:
            tp.status = new_status
            await db.commit()


async def settle_team_points(db: AsyncSession, team: TeamProjectTeam) -> bool:
    """Pays a finalized team once its final Project has been reviewed. Safe
    to call any number of times: every award is idempotent.

    - First call after the review: piece points + lead bonus, team -> reviewed,
      achievements, parent-bot notice.
    - Team bonus (it carries the peer-rating modifier): only once every member
      has rated every teammate, or TEAM_BONUS_RATING_GRACE after finalize.
      Ratings open only after finalize, so paying it straight away always saw
      zero ratings and the low-rating penalty never applied.

    Returns True when anything changed (new points or the status flip)."""
    from app.services.achievement_service import check_and_award_achievements
    from app.services.team_project_points_service import (
        TEAM_BONUS_RATING_GRACE, award_points, peer_ratings_complete,
    )

    if team.status not in (TeamStatus.submitted, TeamStatus.reviewed) or not team.final_project_id:
        return False
    project = (await db.execute(
        select(Project).where(Project.id == team.final_project_id)
    )).scalar_one_or_none()
    if project is None or project.reviewed_at is None:
        return False

    # Queried directly: team.members isn't eager-loaded by every caller and a
    # lazy load raises MissingGreenlet under async SQLAlchemy.
    member_ids = list((await db.execute(
        select(TeamProjectMember.student_id).where(TeamProjectMember.team_id == team.id)
    )).scalars().all())
    submitted_at = team.submitted_at
    if submitted_at is not None and submitted_at.tzinfo is None:
        submitted_at = submitted_at.replace(tzinfo=timezone.utc)
    grace_over = submitted_at is None or utcnow() - submitted_at >= TEAM_BONUS_RATING_GRACE
    include_bonus = grace_over or await peer_ratings_complete(db, team.id, member_ids)

    if project.status == "Rejected":
        # A rejected final (graded or not) does not close the team: the lead
        # may fix the repo and finalize again (finalize_team's can_retry).
        # Approved tasks keep their piece points (idempotent ledger keys);
        # award_points pays no lead/team bonus for a rejected final.
        result = await award_points(db, team, include_team_bonus=False)
        return bool(result["awarded"])

    first_time = team.status != TeamStatus.reviewed
    result = await award_points(db, team, include_team_bonus=include_bonus)
    bonus_paid = any(k.startswith("team_bonus:") for k in result["awarded"])

    if first_time:
        team.status = TeamStatus.reviewed
        db.add(TeamProjectEvent(
            team_project_id=team.team_project_id, team_id=team.id,
            event_type="points_awarded",
            payload_json=json.dumps({"grade": project.grade}),
        ))
        await db.commit()

    # Achievements (team_project_count / team_lead_count / team_bonus_count)
    # are otherwise only evaluated from student-facing GET endpoints, so a
    # student who never reloads that page would never get them.
    if first_time or bonus_paid:
        for member_id in member_ids:
            await check_and_award_achievements(db, member_id)
    if first_time:
        for member_id in member_ids:
            spawn_background_task(_notify_parent_bot_team_project(member_id, team.id))
    return first_time or bool(result["awarded"])


# ── Student (lead): finalize ─────────────────────────────────────────────────
async def _final_retry_state(db: AsyncSession, team: TeamProjectTeam):
    """(existing final Project or None, may the lead finalize again?).
    Raises 409 when the team is already finalized and may not retry.

    Without this, calling finalize twice (double-click, retry after a slow
    response) creates a second Project row and silently overwrites
    final_project_id. One exception: the final Project came back Rejected —
    either WITHOUT a review (private/empty repo, unreadable link —
    project_service.submit_project's 400 path) or graded below 75. The lead
    may finalize again with a fixed repo or ZIP; the same Project row is
    reused (never a second one) and its old grade is cleared so the AI
    reviews it again. "reviewed" is accepted too: before this fix
    settle_team_points closed a team on a graded rejection, so older rows
    are stuck there."""
    existing_final = None
    if team.final_project_id:
        existing_final = (await db.execute(
            select(Project).where(Project.id == team.final_project_id)
        )).scalar_one_or_none()
    can_retry = (
        team.status in (TeamStatus.submitted, TeamStatus.reviewed)
        and existing_final is not None and existing_final.status == "Rejected"
    )
    if team.status in (TeamStatus.submitted, TeamStatus.reviewed) and not can_retry:
        raise HTTPException(status_code=409, detail="Jamoa allaqachon yakunlangan")
    return existing_final, can_retry


# Lead uploads the team's final as a ZIP (alternative to a GitHub URL: most
# new teams are HTML/CSS beginners without repos). Same two-step shape as
# upload_task_zip: this only validates + saves the file and returns a ref;
# POST .../finalize with {"project_files": ref} does the rest.
@router.post("/teams/{team_id}/final-zip")
async def upload_final_zip(
        team_id: int,
        file: UploadFile = File(...),
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    team = (await db.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == team_id)
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.lead_student_id != student.id:
        raise HTTPException(status_code=403, detail="Faqat jamoa integratori yakunlashi mumkin")
    _guard_team_not_closed(team)
    await _final_retry_state(db, team)

    contents = await _read_valid_zip(file)
    filename = f"{uuid.uuid4()}.zip"
    with open(PROJECTS_UPLOAD_DIR / filename, "wb") as f:
        f.write(contents)
    return {"project_files": f"/uploads/projects/{filename}", "format_warnings": zip_format_warnings(contents)}


@router.post("/teams/{team_id}/finalize", response_model=TeamRead)
async def finalize_team(
        team_id: int, body: FinalizeBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.tasks), selectinload(TeamProjectTeam.team_project))
        .with_for_update()
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.lead_student_id != student.id:
        raise HTTPException(status_code=403, detail="Faqat jamoa integratori yakunlashi mumkin")
    _guard_team_not_closed(team)
    existing_final, can_retry = await _final_retry_state(db, team)
    if not team.tasks or any(t.status != TaskStatus.approved for t in team.tasks):
        raise HTTPException(status_code=400, detail="Barcha vazifalar tasdiqlanmagan")
    # Exactly one of a GitHub repo or an uploaded ZIP. The final Project goes
    # through the AI review, which rejects a project with neither outright:
    # refuse BEFORE anything is created.
    github_url = (body.github_url or "").strip() or None
    zip_ref = (body.project_files or "").strip() or None
    if github_url and zip_ref:
        raise HTTPException(status_code=400, detail="GitHub havolasi yoki ZIP fayldan faqat bittasini yuboring")
    if zip_ref:
        if not _ZIP_REF_RE.match(zip_ref) or not (PROJECTS_UPLOAD_DIR / zip_ref.rsplit("/", 1)[-1]).is_file():
            raise HTTPException(status_code=400, detail=BAD_ZIP_REF_MSG)
        # The rejected final being retried may keep its own ZIP.
        if await _zip_ref_used_elsewhere(
                db, zip_ref, project_id=existing_final.id if can_retry else None):
            raise HTTPException(status_code=400, detail=ZIP_TAKEN_MSG)
    else:
        if parse_github_url(github_url or "") is None:
            raise HTTPException(
                status_code=400,
                detail="Yakuniy loyiha uchun GitHub havolasini kiriting (https://github.com/...) yoki ZIP fayl yuklang",
            )
        # Same check task submit does: a private or missing repo can never pass
        # the review, so say so now instead of parking the team without points.
        if await github_repo_is_missing(github_url):
            raise HTTPException(
                status_code=400,
                detail="GitHub repozitoriy topilmadi yoki yopiq (private). Uni public qiling va qayta urinib ko'ring.",
            )

    stack = TECH_STACKS_BY_KEY.get(team.tech_stack)
    technologies = [t for t in (stack["frontend"], stack["backend"]) if t] if stack else []   # static: no backend

    project_service = ProjectService(db)
    replaced_zip = None
    if can_retry:
        project = existing_final
        if project.project_files and project.project_files != zip_ref:
            replaced_zip = project.project_files
        project.github_url = github_url
        project.project_files = zip_ref
        project.live_demo_url = body.live_demo_url
        if body.description:
            project.description = body.description
        project.instructor_feedback = None
        # A graded rejection: clear the old grade, or submit_project and the
        # AI review both skip an already-reviewed project. Team finals never
        # carry the ordinary project award (ai_review_service), so there are
        # no points to revoke here.
        project.reviewed_at = None
        project.grade = None
        project.points_earned = 0
        project.ai_strengths = None
        project.ai_improvements = None
        project.ai_bugs = None
        await db.commit()
    else:
        project = await project_service.create_project(student.id, ProjectCreate(
            title=team.project_title or "Jamoaviy loyiha",
            description=body.description or team.project_description or "Jamoaviy loyiha yakuniy topshirig'i",
            github_url=github_url,
            project_files=zip_ref,
            live_demo_url=body.live_demo_url,
            technologies_used=technologies,
        ))
    if replaced_zip:
        await _remove_zip_if_unused(db, replaced_zip)
    # Same review projects.py runs for ZIP projects: run_ai_review_for_project
    # reads project_files via fetch_zip_snapshot when there is no github_url.
    await project_service.submit_project(project.id, student.id)

    team.final_project_id = project.id
    team.status = TeamStatus.submitted
    team.submitted_at = utcnow()
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team.id,
        actor_student_id=student.id, event_type="team_finalized",
        payload_json=json.dumps({"final_project_id": project.id}),
    ))
    await db.commit()
    # Full Stack "Git workflow": re-read every member's merged + approved PRs now that the final is in.
    # Own session, errors swallowed — never blocks or fails this request. A ZIP final has no repo,
    # so it earns no Git-workflow credit.
    if github_url:
        spawn_background_task(refresh_git_checks_for_team(team.id))

    # submit_project() runs the AI review SYNCHRONOUSLY, so project.reviewed_at
    # is usually set by now (grep "runs the AI review SYNCHRONOUSLY" in
    # project_service.py before changing that). If the AI was unavailable the
    # team stays "submitted"; job_settle_team_projects in scheduler.py pays it
    # once the review lands (stuck-review sweep, a student retry or a teacher
    # grading by hand). The team bonus waits for peer ratings — see
    # settle_team_points.
    await settle_team_points(db, team)
    await _refresh_team_project_status(db, team.team_project_id)

    tp = await _fetch_team_project(db, team.team_project_id)

    team_out = next(t for t in tp.teams if t.id == team_id)
    await broadcast_team(db, team_id)
    await broadcast_project(db, team.team_project_id)
    return _team_read(team_out, tp.deadline_days)


# ── Student: peer ratings (after the team has submitted) ───────────────────
@router.post("/teams/{team_id}/peer-ratings", status_code=status.HTTP_204_NO_CONTENT)
async def submit_peer_ratings(
        team_id: int, body: list[PeerRatingItem],
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    team = (await db.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == team_id)
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    # Finished = final submitted, teacher closed («Jamoani yopish») or deadline passed (finished_team_ids).
    if team.id not in await finished_team_ids(db, [team]):
        raise HTTPException(
            status_code=400, detail="Baholash faqat jamoa yakunlangandan keyin mumkin",
        )

    members = (await db.execute(
        select(TeamProjectMember).where(TeamProjectMember.team_id == team_id)
    )).scalars().all()
    member_ids = {m.student_id for m in members}
    if student.id not in member_ids:
        raise HTTPException(status_code=403, detail="Siz bu jamoa a'zosi emassiz")

    for item in body:
        if item.rated_student_id == student.id:
            raise HTTPException(status_code=400, detail="O'zingizni baholay olmaysiz")
        if item.rated_student_id not in member_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Student {item.rated_student_id} bu jamoa a'zosi emas",
            )

    for item in body:
        existing = (await db.execute(
            select(TeamProjectPeerRating).where(
                TeamProjectPeerRating.team_id == team_id,
                TeamProjectPeerRating.rater_student_id == student.id,
                TeamProjectPeerRating.rated_student_id == item.rated_student_id,
            )
        )).scalar_one_or_none()
        if existing is not None:
            # Allow updating a rating submitted before a deadline, rather
            # than erroring on resubmission — the spec doesn't say either
            # way, and failing a student who just wants to fix a typo in
            # their comment seems worse than a quiet overwrite.
            existing.score = item.score
            existing.comment = item.comment
        else:
            db.add(TeamProjectPeerRating(
                team_id=team_id, rater_student_id=student.id,
                rated_student_id=item.rated_student_id,
                score=item.score, comment=item.comment,
            ))
    db.add(TeamProjectEvent(
        team_project_id=team.team_project_id, team_id=team_id,
        actor_student_id=student.id, event_type="peer_ratings_submitted",
        payload_json=json.dumps({"count": len(body)}),
    ))
    await db.commit()

    # The team bonus waits for these ratings (see settle_team_points). Pay it
    # now if this was the last one missing; a failure here must never undo
    # the saved ratings — job_settle_team_projects retries every 15 minutes.
    try:
        await settle_team_points(db, team)
    except Exception:
        logger.exception("[team-points] settle after peer ratings failed team=%d", team_id)
        await db.rollback()


# ── Student: view MY OWN previously-submitted peer ratings for a team ──────
@router.get("/teams/{team_id}/peer-ratings/mine", response_model=list[MyPeerRatingRead])
async def get_my_peer_ratings(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    """Lets the peer-rating form hydrate to an already-submitted state
    after a reload, instead of resetting to blank stars with no signal
    that ratings already exist — see MyPeerRatingRead's docstring. Safe
    for the student themselves (unlike PeerRatingRead) since it only ever
    returns ratings THEY gave, never ratings they received."""
    ratings = (await db.execute(
        select(TeamProjectPeerRating).where(
            TeamProjectPeerRating.team_id == team_id,
            TeamProjectPeerRating.rater_student_id == student.id,
        )
    )).scalars().all()
    return [
        MyPeerRatingRead(rated_student_id=r.rated_student_id, score=r.score, comment=r.comment)
        for r in ratings
    ]


# ── Teacher: view submitted peer ratings for a team ─────────────────────────
@router.get("/teams/{team_id}/peer-ratings", response_model=list[PeerRatingRead])
async def get_peer_ratings(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """The ratings students submit above already feed
    team_project_points_service's peer-modifier bonus, but until now
    nothing let the teacher actually SEE them — a member's bonus could get
    halved with no way to find out why. Teacher-only and deliberately not
    folded into TeamRead — see PeerRatingRead's docstring for why."""
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")

    ratings = (await db.execute(
        select(TeamProjectPeerRating)
        .where(TeamProjectPeerRating.team_id == team_id)
        .options(
            selectinload(TeamProjectPeerRating.rater),
            selectinload(TeamProjectPeerRating.rated),
        )
        .order_by(TeamProjectPeerRating.rated_student_id, TeamProjectPeerRating.created_at)
    )).scalars().all()

    return [
        PeerRatingRead(
            rater_student_id=r.rater_student_id,
            rater_name=(r.rater.full_name or r.rater.username) if r.rater else str(r.rater_student_id),
            rated_student_id=r.rated_student_id,
            rated_name=(r.rated.full_name or r.rated.username) if r.rated else str(r.rated_student_id),
            score=r.score, comment=r.comment, created_at=r.created_at,
        )
        for r in ratings
    ]


# ── Teacher: view a team's activity history ─────────────────────────────────
@router.get("/teams/{team_id}/events", response_model=list[TeamEventRead])
async def get_team_events(
        team_id: int,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_teacher),
):
    """TeamProjectEvent is an append-only audit log every state change in
    this feature already writes to (see the model's own docstring), but
    until now nothing ever read it back — a write-only audit trail nobody
    could audit. Teacher-only, most recent first."""
    team = (await db.execute(
        select(TeamProjectTeam)
        .where(TeamProjectTeam.id == team_id)
        .options(selectinload(TeamProjectTeam.team_project))
    )).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=404, detail="Jamoa topilmadi")
    if team.team_project.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")

    events = (await db.execute(
        select(TeamProjectEvent)
        .where(TeamProjectEvent.team_id == team_id)
        .options(selectinload(TeamProjectEvent.actor))
        # id as a tiebreak: two events can land in the same DB-timestamp
        # tick (coarse clock resolution), and created_at alone would then
        # give an undefined order between them — id is monotonically
        # increasing and matches insertion order, so it's a stable tiebreak.
        .order_by(TeamProjectEvent.created_at.desc(), TeamProjectEvent.id.desc())
    )).scalars().all()

    return [
        TeamEventRead(
            id=e.id, event_type=e.event_type,
            actor_student_id=e.actor_student_id,
            actor_name=(e.actor.full_name or e.actor.username) if e.actor else None,
            payload=json.loads(e.payload_json) if e.payload_json else {},
            created_at=e.created_at,
        )
        for e in events
    ]
