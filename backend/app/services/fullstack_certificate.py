"""Full Stack certificate: requirement engine.

Every requirement is computed from the student's team-project work; nothing is
stored. While any requirement is `locked` (its check does not exist yet) a
defense request is refused.
"""
import json
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Awaitable, Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course
from app.models.project import Project
from app.models.team_project import (
    TaskStatus, TeamProject, TeamProjectPeerRating, TeamProjectTask, TeamProjectTeam, TeamStatus,
)
from app.services.achievement_service import check_course_completion
from app.services.fullstack_capstone import check_capstone
from app.services.skill_signals import confirmed_skills
from app.services.team_project_constants import TECH_STACKS_BY_KEY, normalize_title
from app.utils.datetime_utils import utcnow

logger = logging.getLogger(__name__)

MIN_LEVEL = "Advanced"
MIN_TASK_SCORE = 85
MIN_PROJECTS_PER_LAYER = 2
MIN_PEER_AVG = 4.0
MIN_PEER_RATINGS = 4
MIN_SKILL_TASKS = 1   # phase 2: one qualifying task per skill requirement
RETRY_DAYS = 14
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
BASE_COURSES = ("HTML CSS", "Javascript", "SQL va PostgreSQL Asoslari", "Git va GitHub")

_FRONTEND_AREAS = {"html_css", "css_frameworks", "javascript", "typescript", "react"}
_BACKEND_AREAS = {"flask", "django", "fastapi", "node", "python", "sql"}
_FRONTEND_EXT = (".html", ".css", ".js")
_FRONTEND_DIRS = ("static/", "templates/", "public/", "frontend/")
_BACKEND_DIRS = ("server/", "backend/")


def task_layer(contract: dict) -> Optional[str]:
    """'frontend' | 'backend' | 'bot' | None, from skill_area, then files."""
    area = (contract or {}).get("skill_area")
    if area in _FRONTEND_AREAS:
        return "frontend"
    if area in _BACKEND_AREAS:
        return "backend"
    if area == "aiogram":
        return "bot"
    files = [str(f) for f in ((contract or {}).get("files") or [])]
    if any(f.endswith(".py") or f.startswith(_BACKEND_DIRS) for f in files):
        return "backend"
    if any(f.endswith(_FRONTEND_EXT) or f.startswith(_FRONTEND_DIRS) for f in files):
        return "frontend"
    return None


@dataclass
class RequirementResult:
    done: bool
    progress: str
    evidence: list
    # Every option of a requirement that needs ALL of its options (backends, CSS frameworks, AI providers):
    # [{"key", "label", "done"}], shown on the roadmap as one chip each.
    items: list = field(default_factory=list)
    # Why a needed skill tag did not count (only on a requirement that is not done):
    # [{"tag", "reason": "teammate_file" | "no_own_evidence", "task_title", "project_title"}].
    dropped: list = field(default_factory=list)


@dataclass
class Requirement:
    key: str
    title_uz: str
    title_ru: str
    locked: bool
    check: Optional[Callable[[AsyncSession, int], Awaitable[RequirementResult]]]
    # Checked by the teacher at the defense (no automatic check): shown on the roadmap, never blocks the
    # request, and recorded as done in the certificate evidence when the teacher ticks it.
    teacher_check: bool = False


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _contract(task: TeamProjectTask) -> dict:
    try:
        data = json.loads(task.interface_contract_json or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _evidence(task, team, project) -> dict:
    return {
        "project_title": team.project_title,
        "task_title": task.title,
        "stack": team.tech_stack,
        "ai_score": task.ai_score,
        "grade": project.grade if project else None,
        "github_url": project.github_url if project else None,
        "date": _iso(task.reviewed_at or team.submitted_at or task.updated_at),
    }


_DROP_REASONS = ("teammate_file", "no_own_evidence")
_DETECTOR_TO_TAG = {"ci_config": "ci", "openapi_spec": "openapi"}


def _drop_reasons(raw) -> dict:
    """{certificate tag: reason} of one task's skills_json: the re-score's `dropped` map, plus the
    `teammate_tags` (detector names) of a review under the own-file rule. Anything malformed is ignored."""
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    tags = data.get("teammate_tags")
    for tag in tags if isinstance(tags, list) else []:
        if isinstance(tag, str):
            out[_DETECTOR_TO_TAG.get(tag, tag)] = "teammate_file"
    dropped = data.get("dropped")
    for tag, reason in (dropped.items() if isinstance(dropped, dict) else []):
        if isinstance(tag, str) and reason in _DROP_REASONS:
            out[tag] = reason
    return out


def _dropped(rows, needed) -> list:
    """Drop explanations for the `needed` tags over the qualifying rows, one per task and tag."""
    out = []
    for t, team, _ in rows:
        reasons = _drop_reasons(t.skills_json)
        confirmed = confirmed_skills(t.skills_json)
        for tag in needed:
            if tag in reasons and tag not in confirmed:
                out.append({"tag": tag, "reason": reasons[tag], "task_title": t.title,
                            "project_title": team.project_title})
    return out


def _naive_utc(moment):
    """Comparable form: SQLite returns naive datetimes where Postgres returns aware ones."""
    if moment is None or moment.tzinfo is None:
        return moment
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def team_deadline(team, task_deadlines: list, deadline_days: int) -> Optional[datetime]:
    """The latest task deadline, else the team's start (plan generated, else created) + deadline_days."""
    deadlines = [d for d in task_deadlines if d is not None]
    if deadlines:
        return max(deadlines, key=_naive_utc)
    start = team.plan_generated_at or team.created_at
    return start + timedelta(days=deadline_days) if start else None


def is_team_closed(team, deadline: Optional[datetime], now: datetime) -> bool:
    """Closed: the final was submitted (accepted or not), the teacher closed the team, or the deadline passed."""
    if team.status in (TeamStatus.submitted, TeamStatus.reviewed) or team.closed_at is not None:
        return True
    return deadline is not None and _naive_utc(deadline) <= _naive_utc(now)


async def _team_deadlines(db, team_ids) -> dict:
    """{team_id: deadline} — latest task deadline and the project's deadline_days, in one grouped query."""
    if not team_ids:
        return {}
    rows = (await db.execute(
        select(TeamProjectTeam, TeamProject.deadline_days, func.max(TeamProjectTask.deadline_at))
        .join(TeamProject, TeamProject.id == TeamProjectTeam.team_project_id)
        .outerjoin(TeamProjectTask, TeamProjectTask.team_id == TeamProjectTeam.id)
        .where(TeamProjectTeam.id.in_(team_ids))
        .group_by(TeamProjectTeam.id, TeamProject.deadline_days)
    )).all()
    return {team.id: team_deadline(team, [last], days) for team, days, last in rows}


async def finished_team_ids(db, teams) -> set:
    """Ids of the teams that are finished (see is_team_closed: final submitted, teacher closed, or
    deadline passed). The one rule for "finished" — counting approved tasks, accepting and counting
    peer ratings, and TeamRead.finished all use it. It never blocks anything: only closed_at does."""
    now = utcnow()
    teams = list(teams)
    open_ids = {t.id for t in teams if not is_team_closed(t, None, now)}
    deadlines = await _team_deadlines(db, open_ids)
    return {t.id for t in teams if is_team_closed(t, deadlines.get(t.id), now)}


def team_is_finished(team, deadline_days: int, now: Optional[datetime] = None) -> bool:
    """finished_team_ids for one team whose tasks are already loaded (TeamRead builds it without a query)."""
    deadline = team_deadline(team, [t.deadline_at for t in team.tasks], deadline_days)
    return is_team_closed(team, deadline, now or utcnow())


async def _qualifying(db, student_id, layer=None):
    """[(task, team, final_project or None)] of this student's own approved Advanced 85+ tasks in closed teams
    (any layer if None). The team final is not needed: see is_team_closed."""
    rows = (await db.execute(
        select(TeamProjectTask, TeamProjectTeam, Project)
        .join(TeamProjectTeam, TeamProjectTask.team_id == TeamProjectTeam.id)
        .outerjoin(Project, TeamProjectTeam.final_project_id == Project.id)
        .where(
            TeamProjectTask.assigned_student_id == student_id,
            TeamProjectTask.status == TaskStatus.approved,
            TeamProjectTask.required_level == MIN_LEVEL,
            TeamProjectTask.ai_score >= MIN_TASK_SCORE,
        )
        .order_by(TeamProjectTask.id)
    )).all()
    rows = [(t, team, p) for t, team, p in rows if layer is None or task_layer(_contract(t)) == layer]
    finished = await finished_team_ids(db, {team.id: team for _, team, _ in rows}.values())
    return [(t, team, p) for t, team, p in rows if team.id in finished]


async def qualifying_tasks(db: AsyncSession, student_id: int, layer: str):
    return [(t, team) for t, team, _ in await _qualifying(db, student_id, layer)]


async def _layer_check(db, student_id, layer) -> RequirementResult:
    rows = await _qualifying(db, student_id, layer)
    seen, evidence = set(), []
    for t, team, p in rows:
        if team.id in seen:
            continue
        seen.add(team.id)
        evidence.append(_evidence(t, team, p))
    n = len(evidence)
    return RequirementResult(n >= MIN_PROJECTS_PER_LAYER, f"{n}/{MIN_PROJECTS_PER_LAYER}", evidence)


async def _check_frontend(db, student_id):
    return await _layer_check(db, student_id, "frontend")


async def _check_backend(db, student_id):
    return await _layer_check(db, student_id, "backend")


async def _check_integrator(db, student_id):
    rows = (await db.execute(
        select(TeamProjectTeam, Project)
        .join(Project, TeamProjectTeam.final_project_id == Project.id)
        .where(
            TeamProjectTeam.lead_student_id == student_id,
            TeamProjectTeam.status == TeamStatus.reviewed,
            Project.status == "Approved",
            Project.grade == "A",
        )
        .order_by(TeamProjectTeam.id)
    )).all()
    evidence = [{
        "project_title": team.project_title, "task_title": None, "stack": team.tech_stack,
        "ai_score": None, "grade": p.grade, "github_url": p.github_url,
        "date": _iso(team.submitted_at),
    } for team, p in rows]
    return RequirementResult(bool(rows), f"{min(len(rows), 1)}/1", evidence)


# Every backend family is required (FastAPI, Django, Flask and Node/Express), one qualifying backend task each.
BACKEND_FAMILIES = (("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask"), ("express", "Node/Express"))
CSS_FRAMEWORKS = (("css_tailwind", "Tailwind"), ("css_bootstrap", "Bootstrap"), ("css_sass", "SASS"))
AI_PROVIDERS = (("ai_openai", "OpenAI"), ("ai_groq", "Groq"), ("ai_gemini", "Gemini"), ("ai_anthropic", "Anthropic"))


def _all_of(options, found: dict) -> RequirementResult:
    """Done when every option has evidence; `found` maps an option key to its evidence entry."""
    items = [{"key": k, "label": label, "done": k in found} for k, label in options]
    n = sum(1 for i in items if i["done"])
    return RequirementResult(n == len(options), f"{n}/{len(options)}", [found[k] for k, _ in options if k in found], items)


async def _check_stacks(db, student_id):
    """Every BACKEND family: "fastapi" and "react_fastapi" are one backend (FastAPI)."""
    from app.services.team_project_blueprints import backend_family
    found = {}
    for t, team, p in await _qualifying(db, student_id, "backend"):
        key = team.tech_stack
        if not key or key == "aiogram" or TECH_STACKS_BY_KEY.get(key, {}).get("kind") == "static":
            continue      # a bot / a frontend-only site has no backend family
        family = backend_family(key) if key in TECH_STACKS_BY_KEY else key
        found.setdefault(family, _evidence(t, team, p))
    return _all_of(BACKEND_FAMILIES, found)


def _all_skills_check(options):
    """Each option's skill tag confirmed in at least one qualifying task (not necessarily the same one)."""
    async def check(db, student_id):
        found = {}
        rows = await _qualifying(db, student_id)
        for t, team, p in rows:
            confirmed = confirmed_skills(t.skills_json)
            for key, _ in options:
                if key in confirmed:
                    found.setdefault(key, _evidence(t, team, p))
        res = _all_of(options, found)
        if not res.done:
            res.dropped = _dropped(rows, [k for k, _ in options if k not in found])
        return res
    return check


MIN_REACT_TS_PROJECTS = 2


async def _check_react_ts(db, student_id):
    """MIN_REACT_TS_PROJECTS qualifying tasks, each in a different team project, whose review confirmed
    both React and TypeScript."""
    seen, evidence = set(), []
    rows = await _qualifying(db, student_id)
    for t, team, p in rows:
        if team.id in seen or not {"react", "typescript"} <= confirmed_skills(t.skills_json):
            continue
        seen.add(team.id)
        evidence.append(_evidence(t, team, p))
    n = len(evidence)
    done = n >= MIN_REACT_TS_PROJECTS
    return RequirementResult(done, f"{min(n, MIN_REACT_TS_PROJECTS)}/{MIN_REACT_TS_PROJECTS}",
                             evidence[:MIN_REACT_TS_PROJECTS],
                             dropped=[] if done else _dropped(rows, ("react", "typescript")))


async def _check_peers(db, student_id):
    # Plain columns, not entities: a team already in the session's identity map may be stale.
    rows = (await db.execute(
        select(TeamProjectPeerRating.score, TeamProjectTeam.id, TeamProjectTeam.status, TeamProjectTeam.closed_at)
        .join(TeamProjectTeam, TeamProjectPeerRating.team_id == TeamProjectTeam.id)
        .where(TeamProjectPeerRating.rated_student_id == student_id)
    )).all()
    # Only ratings on finished teams count (final submitted, teacher closed, or deadline passed).
    finished = await finished_team_ids(db, {r.id: r for r in rows}.values())
    scores = [r.score for r in rows if r.id in finished]
    count = len(scores)
    avg = sum(scores) / count if count else 0.0
    if not count:
        return RequirementResult(False, "0", [])
    shown = Decimal(str(round(avg, 6))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)  # 4.25 -> 4.3
    return RequirementResult(count >= MIN_PEER_RATINGS and avg >= MIN_PEER_AVG, f"{shown} ({count})", [])


async def _check_courses(db, student_id):
    wanted = {normalize_title(t) for t in BASE_COURSES}
    courses = [c for c in (await db.execute(select(Course))).scalars()
               if normalize_title(c.title) in wanted]
    ids = {normalize_title(c.title): c.id for c in courses}
    done = 0
    for title in BASE_COURSES:
        cid = ids.get(normalize_title(title))
        if cid is not None and await check_course_completion(db, student_id, cid):
            done += 1
    return RequirementResult(done == len(BASE_COURSES), f"{done}/{len(BASE_COURSES)}", [])


def _skill_check(*needed: str):
    """One qualifying task (approved, Advanced, 85+, team closed) whose review confirmed
    every skill in `needed` (see skill_signals)."""
    async def check(db, student_id):
        rows = await _qualifying(db, student_id)
        for t, team, p in rows:
            if set(needed) <= confirmed_skills(t.skills_json):
                return RequirementResult(True, f"1/{MIN_SKILL_TASKS}", [_evidence(t, team, p)])
        return RequirementResult(False, f"0/{MIN_SKILL_TASKS}", [], dropped=_dropped(rows, needed))
    return check


async def qualifying_teams(db: AsyncSession, student_id: int):
    """[(team, final_project)] the student was a member of, final submitted (accepted or not), with a GitHub repo."""
    from app.models.team_project import TeamProjectMember
    rows = (await db.execute(
        select(TeamProjectTeam, Project)
        .join(Project, TeamProjectTeam.final_project_id == Project.id)
        .join(TeamProjectMember, TeamProjectMember.team_id == TeamProjectTeam.id)
        .where(
            TeamProjectMember.student_id == student_id,
            TeamProjectTeam.status.in_((TeamStatus.submitted, TeamStatus.reviewed)),
            Project.github_url.isnot(None),
        )
        .order_by(TeamProjectTeam.id)
    )).all()
    return [(team, p) for team, p in rows]


def _load_json(raw) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


async def _check_git_workflow(db, student_id):
    """MIN_REVIEWED_PRS merged PRs by the student's GitHub login, each APPROVED by a teammate, over
    all finished teams — read from the cached GitHub checks (POST /fullstack/git-check)."""
    from app.models.fullstack import FullStackGitCheck
    from app.models.user import Student
    from app.services.github_workflow_check import MIN_REVIEWED_PRS
    login = (await db.execute(select(Student.github_username).where(Student.id == student_id))).scalar_one_or_none()
    if not login:
        return RequirementResult(False, f"0/{MIN_REVIEWED_PRS}", [])
    teams = {team.id: team for team, _ in await qualifying_teams(db, student_id)}
    checks = (await db.execute(
        select(FullStackGitCheck).where(FullStackGitCheck.student_id == student_id).order_by(FullStackGitCheck.team_id)
    )).scalars().all()
    evidence = []
    for chk in checks:
        team = teams.get(chk.team_id)
        data = _load_json(chk.result_json)
        if team is None or data.get("login") != login:
            continue
        for pr in data.get("prs") or []:
            if isinstance(pr, dict):
                evidence.append({
                    "project_title": team.project_title, "task_title": pr.get("title"), "stack": team.tech_stack,
                    "ai_score": None, "grade": None, "github_url": pr.get("url"), "date": pr.get("merged_at"),
                })
    n = min(len(evidence), MIN_REVIEWED_PRS)
    return RequirementResult(len(evidence) >= MIN_REVIEWED_PRS, f"{n}/{MIN_REVIEWED_PRS}", evidence)


async def refresh_git_checks(db: AsyncSession, student, only_team_id: Optional[int] = None) -> list[dict]:
    """Ask GitHub again for every finished team of the student (or only `only_team_id`) and cache the results.
    An answer with an error (403, rate limit, a fetch broken halfway) never lowers the cache: the PRs
    already cached for the same login are kept, merged with whatever was read."""
    from app.models.fullstack import FullStackGitCheck
    from app.models.team_project import TeamProjectMember
    from app.models.user import Student
    from app.services import github_workflow_check as gwc
    from app.utils.datetime_utils import utcnow
    out = []
    for team, project in await qualifying_teams(db, student.id):
        if only_team_id is not None and team.id != only_team_id:
            continue
        reviewers = [r for r in (await db.execute(
            select(Student.github_username)
            .join(TeamProjectMember, TeamProjectMember.student_id == Student.id)
            .where(TeamProjectMember.team_id == team.id, Student.id != student.id, Student.github_username.isnot(None))
            .order_by(Student.id)
        )).scalars()]
        result = await gwc.check_repo_prs(project.github_url, student.github_username, reviewers)
        row = (await db.execute(select(FullStackGitCheck).where(
            FullStackGitCheck.student_id == student.id, FullStackGitCheck.team_id == team.id))).scalar_one_or_none()
        prs = list(result.get("prs") or [])
        if result.get("error") and row is not None:
            cached = _load_json(row.result_json)
            if cached.get("login") == student.github_username:
                seen = {p.get("url") for p in prs if isinstance(p, dict)}
                prs += [p for p in cached.get("prs") or [] if isinstance(p, dict) and p.get("url") not in seen]
        data = {"login": student.github_username, "repo": project.github_url,
                "error": result.get("error"), "prs": prs}
        if row is None:
            row = FullStackGitCheck(student_id=student.id, team_id=team.id, result_json="{}")
            db.add(row)
        row.result_json = json.dumps(data, ensure_ascii=False)
        row.checked_at = utcnow()
        out.append({"team_id": team.id, "project_title": team.project_title, **data})
    await db.commit()
    return out


async def refresh_git_checks_for_team(team_id: int) -> None:
    """Background job after a team submits its final: refresh_git_checks of THIS team for every member
    with a GitHub login. Own DB session (the request's is closed by then), one short transaction per
    member; every error is logged and swallowed, one member's failure does not stop the others. It
    writes FullStackGitCheck.checked_at like the manual button does, so that button waits its usual
    10 minutes after this run (the data is fresh anyway)."""
    from types import SimpleNamespace

    from app.db.database import AsyncSessionLocal
    from app.models.team_project import TeamProjectMember
    from app.models.user import Student
    try:
        async with AsyncSessionLocal() as db:
            members = [SimpleNamespace(id=sid, github_username=login) for sid, login in (await db.execute(
                select(Student.id, Student.github_username)
                .join(TeamProjectMember, TeamProjectMember.student_id == Student.id)
                .where(TeamProjectMember.team_id == team_id, Student.github_username.isnot(None),
                       Student.github_username != "")
                .order_by(Student.id)
            )).all()]
            await db.commit()
            for member in members:
                try:
                    await refresh_git_checks(db, member, only_team_id=team_id)
                    await db.commit()
                except Exception:
                    logger.exception("[fullstack-git] team=%s student=%s: automatic git check failed",
                                     team_id, member.id)
                    await db.rollback()
    except Exception:
        logger.exception("[fullstack-git] team=%s: automatic git check failed", team_id)


_LOCKED: list = []   # every requirement is active since phase 2 PR-D

REQUIREMENTS: list[Requirement] = [
    Requirement("frontend", "Frontend: 2 ta Advanced loyiha (85+)", "Frontend: 2 проекта Advanced (85+)", False, _check_frontend),
    Requirement("backend", "Backend: 2 ta Advanced loyiha (85+)", "Backend: 2 проекта Advanced (85+)", False, _check_backend),
    Requirement("integrator", "Integrator (lead) va A baho", "Интегратор (лид) с оценкой A", False, _check_integrator),
    Requirement("stacks", "4 ta backend: FastAPI, Django, Flask, Node/Express",
                "4 backend-а: FastAPI, Django, Flask, Node/Express", False, _check_stacks),
    Requirement("peers", "Jamoadoshlar bahosi 4.0+ (kamida 4 ta)", "Оценка команды 4.0+ (минимум 4)", False, _check_peers),
    Requirement("courses", "Asosiy kurslar tugatilgan", "Базовые курсы завершены", False, _check_courses),
    Requirement("css_framework", "CSS: Tailwind, Bootstrap va SASS", "CSS: Tailwind, Bootstrap и SASS",
                False, _all_skills_check(CSS_FRAMEWORKS)),
    Requirement("tests", "Testlar", "Тесты", False, _skill_check("tests")),
    Requirement("db_design", "Ma'lumotlar bazasi dizayni va migratsiyalar", "Дизайн базы данных и миграции",
                False, _skill_check("migrations")),
    Requirement("docker_ci", "Docker + CI (GitHub Actions yashil)", "Docker + CI (GitHub Actions зелёный)",
                False, _skill_check("docker", "ci")),
    Requirement("git_workflow", "Git workflow: 2 ta PR, jamoadosh approve qilgan",
                "Git workflow: 2 PR с approve от участника команды", False, _check_git_workflow),
    Requirement("openapi", "OpenAPI / Postman (o'z vazifangiz endpointlari)", "OpenAPI / Postman (эндпоинты вашей задачи)",
                False, _skill_check("openapi")),
    Requirement("react_ts", "React + TypeScript: 2 ta loyiha", "React + TypeScript: 2 проекта", False, _check_react_ts),
    Requirement("ai", "AI: OpenAI, Groq, Gemini va Anthropic (kalit repoda emas)",
                "AI: OpenAI, Groq, Gemini и Anthropic (ключ не в репозитории)", False, _all_skills_check(AI_PROVIDERS)),
    Requirement("capstone", "Shaxsiy capstone: to'liq ilova (85+, jonli)",
                "Личный capstone: полное приложение (85+, онлайн)", False, check_capstone),
    Requirement("userbot_telethon", "Telegram userbot (Telethon) — himoyada", "Telegram userbot (Telethon) — на защите",
                False, None, teacher_check=True),
    Requirement("userbot_pyrogram", "Telegram userbot (Pyrogram) — himoyada", "Telegram userbot (Pyrogram) — на защите",
                False, None, teacher_check=True),
    Requirement("capstone_live", "Capstone himoyada jonli ko'rsatildi", "Capstone показан вживую на защите",
                False, None, teacher_check=True),
] + [Requirement(k, uz, ru, True, None) for k, uz, ru in _LOCKED]


async def compute_requirements(db: AsyncSession, student_id: int) -> list[dict]:
    out = []
    for req in REQUIREMENTS:  # read at call time so tests can patch it
        if req.locked or req.check is None:
            res = RequirementResult(False, "", [])
        else:
            res = await req.check(db, student_id)
        out.append({
            "key": req.key, "title_uz": req.title_uz, "title_ru": req.title_ru,
            "locked": req.locked, "done": bool(res.done) and not req.locked,
            "progress": res.progress, "evidence": res.evidence, "items": res.items, "teacher_check": req.teacher_check,
            "dropped": [] if res.done else res.dropped,
        })
    return out


def can_request(reqs: list[dict]) -> bool:
    """Every automatic requirement done; teacher checks are decided at the defense itself."""
    return all(not r["locked"] and (r["done"] or r.get("teacher_check")) for r in reqs)


def with_teacher_checks(reqs: list[dict], checks: dict) -> list[dict]:
    """The requirement list with each teacher check set to what the teacher ticked at the defense."""
    return [{**r, "done": bool(checks.get(r["key"]))} if r.get("teacher_check") else r for r in reqs]


async def own_teacher_id(db: AsyncSession, student_id: int) -> Optional[int]:
    """Teacher of the team project the student joined most recently."""
    from app.models.team_project import TeamProject, TeamProjectMember
    row = (await db.execute(
        select(TeamProject.teacher_id)
        .join(TeamProjectTeam, TeamProjectTeam.team_project_id == TeamProject.id)
        .join(TeamProjectMember, TeamProjectMember.team_id == TeamProjectTeam.id)
        .where(TeamProjectMember.student_id == student_id)
        .order_by(TeamProjectTeam.created_at.desc(), TeamProjectTeam.id.desc())
        .limit(1)
    )).first()
    return row[0] if row else None


def generate_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
