"""Team formation for the team-projects feature — skill-balanced teams
(see _form_balanced_teams), each with its own independently-random theme +
tech stack (see app/services/team_project_constants.py for the pools and
app/services/team_project_planner.py for what happens next, per-team).
"""
import json
import random
import re
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.team_game_common import spawn_background_task
from app.models.group import Group
from app.models.team_project import (
    TeamProject, TeamProjectTeam, TeamProjectMember, TeamProjectEvent, TeamRole,
    TeamProjectStatus,
)
from app.models.user import Student
from app.schemas.team_project import SkillProfile
from app.services import skill_profile_service
from app.services.team_project_skills import build_skill_levels
from app.services.team_project_constants import TECH_STACKS, TECH_STACKS_BY_KEY, themes_for_kind, LEVEL_RANK as _LEVEL_RANK
from app.services.teacher_students import teacher_student_ids_subquery

# _LEVEL_RANK ranks current_level for auto-picking the strongest member as
# lead — matches the level progression in app/models/user.py::StudentLevel.
# Shared with team_project_planner.py's plan validation; see
# team_project_constants.py.

# A group only frees up for a new assignment once its current one is fully
# wrapped up — reviewed (graded) or cancelled by a teacher. Anything else
# (planning/pending_approval/active/integrating/submitted) still counts as
# "this group already has a team project" — teams are mid-work, submitted-
# but-not-yet-graded, etc.
_OPEN_STATUSES = [
    s for s in TeamProjectStatus
    if s not in (TeamProjectStatus.reviewed, TeamProjectStatus.cancelled)
]


def _cycle_sample(pool: list, count: int, avoid_key: Optional[str] = None) -> list:
    """count independent draws from pool, reshuffling each time the pool is
    exhausted — keeps consecutive teams from getting the same value back to
    back (when count <= len(pool)) while never blocking on a fixed pool
    size, and stays truly random rather than a plain round-robin.

    avoid_key: excluded from the very first reshuffle only (e.g. the theme
    the previous assignment happened to land on) — with a 6-entry pool, two
    separate one-team assignments in a row have a 1-in-6 chance of drawing
    the same theme purely by chance, which reads as "always the same" to a
    teacher testing back to back. Only the first draw is constrained; later
    reshuffles (once count exceeds the pool size) use the full pool again.
    """
    first_pool = [p for p in pool if p["key"] != avoid_key] if avoid_key else pool
    picks: list = []
    remaining: list = []
    while len(picks) < count:
        if not remaining:
            remaining = (first_pool if not picks else pool)[:]
            random.shuffle(remaining)
        picks.append(remaining.pop())
    return picks


async def past_themes_by_student(db: AsyncSession, student_ids: List[int]) -> dict[int, set]:
    """{student_id: themes of every team they were ever on} — so a new team can avoid a theme its
    members already built (a random draw gave about 1 in 7 students the same theme again)."""
    if not student_ids:
        return {}
    rows = (await db.execute(
        select(TeamProjectMember.student_id, TeamProjectTeam.theme)
        .join(TeamProjectTeam, TeamProjectTeam.id == TeamProjectMember.team_id)
        .where(TeamProjectMember.student_id.in_(student_ids), TeamProjectTeam.theme.isnot(None))
    )).all()
    out: dict[int, set] = {}
    for sid, theme in rows:
        out.setdefault(sid, set()).add(theme)
    return out


def choose_themes_for_teams(
        member_ids: List[List[int]], past_themes: dict, rng=random, avoid_key: Optional[str] = None,
        unmet=None, kinds: Optional[List[str]] = None,
) -> List[dict]:
    """One theme per team, best first by: (1) fewest lessons the team has not studied
    (`unmet(team_index, theme_key) -> int`, see the blueprints' `requires`), (2) fewest members who
    already built it, (3) not taken by another team of this assignment (while the pool lasts).
    Ties are random; `avoid_key` (the teacher's previous team) only breaks ties.

    `kinds[i]` is the stack kind of team i ("web" or "bot"): a team only draws from the themes of its
    kind, and each kind keeps its own "taken" round. Without `kinds` every team is a web team."""
    picks: List[dict] = []
    taken: dict[str, set] = {}
    for team_idx, members in enumerate(member_ids):
        kind = kinds[team_idx] if kinds and team_idx < len(kinds) else "web"
        pool = themes_for_kind(kind)
        taken_in_kind = taken.setdefault(kind, set())

        def score(theme: dict, team_idx=team_idx, members=members, taken_in_kind=taken_in_kind):
            repeats = sum(1 for m in members if theme["key"] in past_themes.get(m, ()))
            gaps = unmet(team_idx, theme["key"]) if unmet else 0
            return (gaps, repeats, theme["key"] in taken_in_kind)

        best = min(score(t) for t in pool)
        tied = [t for t in pool if score(t) == best]
        calmer = [t for t in tied if t["key"] != avoid_key]
        choice = rng.choice(calmer or tied)
        picks.append(choice)
        taken_in_kind.add(choice["key"])
        if len(taken_in_kind) >= len(pool):
            taken_in_kind.clear()     # more teams than themes: start another round
    return picks


class NoFittingStack(Exception):
    """No tech stack — not even plain JavaScript — fits a team's skills."""


def stack_fits(stack: dict, skills: List[dict]) -> bool:
    """Can this team do this stack? `skills[i]` is member i's {area: AreaSkill}.
    At least half the team must have the stack's frontend area AND at least one member
    its backend area (any of `requires.backend`). An area nobody can have (no course
    exists for it, e.g. Vue) never fits — a stack must never be handed out on a guess."""
    req = stack.get("requires")
    if not req or not skills:
        return False
    have_backend = any(m.get(a) is not None and m[a].has for m in skills for a in req["backend"])
    frontend = req["frontend"]
    if frontend is None:                      # a bot has no frontend
        return have_backend
    needed = [frontend] if isinstance(frontend, str) else list(frontend)
    have_frontend = sum(1 for m in skills if all(m.get(a) is not None and m[a].has for a in needed))
    return have_frontend > 0 and have_frontend * 2 >= len(skills) and have_backend


def _family_of(stack: dict) -> Optional[str]:
    from app.services.team_project_blueprints import backend_family
    return backend_family(stack["key"]) if stack.get("kind") == "web" else None   # bots and static sites: none


def pick_stacks_for_teams(
        member_skills: List[List[dict]], drawn: List[dict], rng=random,
        past: Optional[List[List[set]]] = None,
) -> List[dict]:
    """One stack per team. A drawn bot stack that fits is kept. Otherwise the fitting web stack whose backend
    family the most members have not had yet (`past[i][j]` = member j's history tags, "family:<name>"), then
    React + TypeScript (the certificate needs it and few teams can do it), then the drawn stack, then one that
    differs from the previous team's. Raises NoFittingStack when nothing fits."""
    picks: List[dict] = []
    for i, skills in enumerate(member_skills):
        choice = drawn[i]
        history = (past[i] if past and i < len(past) else None) or [set() for _ in skills]
        if not (choice.get("kind") == "bot" and stack_fits(choice, skills)):
            fitting = [s for s in TECH_STACKS if stack_fits(s, skills)]
            web = [s for s in fitting if s.get("kind") != "bot"]
            if not fitting:
                raise NoFittingStack()
            pool = web or fitting

            def score(s, choice=choice, history=history):
                family = _family_of(s)
                missing = sum(1 for h in history if family and f"family:{family}" not in h)
                return (missing, s.get("frontend_family") == "react_ts", s["key"] == choice["key"],
                        not picks or s["key"] != picks[-1]["key"])
            best = max(score(s) for s in pool)
            choice = rng.choice([s for s in pool if score(s) == best])
        picks.append(choice)
    return picks


async def fullstack_history_by_student(db: AsyncSession, student_ids: List[int],
                                       exclude_team_id: Optional[int] = None) -> dict[int, set]:
    """{student_id: Full Stack options already handed to them}: "family:<backend>" for every web team they were on,
    plus the CSS framework / AI provider / userbot tags stored in those teams' contracts — so the next team gets
    what they have not had yet."""
    if not student_ids:
        return {}
    query = (
        select(TeamProjectMember.student_id, TeamProjectTeam.tech_stack, TeamProjectTeam.shared_contract_json)
        .join(TeamProjectTeam, TeamProjectTeam.id == TeamProjectMember.team_id)
        .where(TeamProjectMember.student_id.in_(student_ids))
    )
    if exclude_team_id is not None:
        query = query.where(TeamProjectTeam.id != exclude_team_id)
    out: dict[int, set] = {sid: set() for sid in student_ids}
    for sid, stack_key, contract in (await db.execute(query)).all():
        stack = TECH_STACKS_BY_KEY.get(stack_key or "")
        family = _family_of(stack) if stack else None
        if family:
            out[sid].add(f"family:{family}")
        try:
            data = json.loads(contract) if contract else {}
        except ValueError:
            data = {}
        for part in ("css_framework", "ai", "userbot"):
            tag = (data.get(part) or {}).get("tag") if isinstance(data, dict) else None
            if isinstance(tag, str):
                out[sid].add(tag)
    return out


async def create_team_project(
        db: AsyncSession, *, group_id: int, course_id: Optional[int],
        teacher_id: int, team_size: int, deadline_days: int, student_ids: List[int],
) -> TeamProject:
    group = (await db.execute(
        select(Group).where(Group.id == group_id)
    )).scalar_one_or_none()
    if group is None:
        raise HTTPException(status_code=404, detail="Guruh topilmadi")

    # student_ids is the teacher's explicit pick — NOT necessarily
    # group.students. It can include students from the teacher's other
    # groups/flows (see teacher_student_ids_subquery) and can leave out
    # students in `group` who won't be participating this round. Every id
    # still has to belong to a group/flow this teacher actually owns —
    # otherwise a teacher could staff another teacher's student onto a
    # team without them ever being reachable/notified through their own
    # roster.
    requested_ids = set(student_ids)
    reachable = teacher_student_ids_subquery(teacher_id)
    allowed_ids = set((await db.execute(
        select(reachable.c.student_id).where(reachable.c.student_id.in_(requested_ids))
    )).scalars().all())
    invalid_ids = requested_ids - allowed_ids
    if invalid_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Studentlar sizning guruhlaringizga tegishli emas: {sorted(invalid_ids)}",
        )

    students = (await db.execute(
        select(Student).where(Student.id.in_(requested_ids))
    )).scalars().all()
    if len(students) < 2:
        raise HTTPException(
            status_code=400,
            detail="Jamoa tuzish uchun kamida 2 ta o'quvchi tanlanishi kerak",
        )

    existing = (await db.execute(
        select(TeamProject.id)
        .where(TeamProject.group_id == group_id, TeamProject.status.in_(_OPEN_STATUSES))
        .limit(1)
    )).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=400,
            detail="Bu guruh uchun allaqachon faol jamoaviy loyiha bor — "
                    "yangisini yaratishdan oldin avvalgisi yakunlanishi yoki bekor qilinishi kerak",
        )

    profiles_by_id = {
        p.student_id: p
        for p in await skill_profile_service.build_profiles_for_student_ids(db, list(requested_ids))
    }

    chunks = _form_balanced_teams(students, team_size, profiles_by_id)

    # Decide every team's stack BEFORE anything is written: when no stack fits a team, the
    # request fails cleanly instead of leaving a half-created project behind.
    skills_by_id = await build_skill_levels(db, [s.id for s in students])
    last_theme, last_stack = await _last_used_theme_and_stack(db, teacher_id)
    try:
        history = await fullstack_history_by_student(db, [s.id for s in students])
        stacks = pick_stacks_for_teams(
            [[skills_by_id[s.id] for s in members] for members in chunks],
            _cycle_sample(TECH_STACKS, len(chunks), avoid_key=last_stack),
            past=[[history.get(s.id, set()) for s in members] for members in chunks],
        )
    except NoFittingStack:
        raise HTTPException(
            status_code=400,
            detail="Tanlangan o'quvchilar uchun mos texnologiya topilmadi: jamoada JavaScript va backend "
                   "(Flask, Django, FastAPI, Express) yoki Telegram bot (aiogram) kurslarini yetarli "
                   "tugatgan o'quvchilar bo'lishi kerak. Jamoa hajmini kattalashtirib ko'ring: "
                   "qismlar jamoa a'zolari orasida bo'linadi",
        )

    # Themes AFTER stacks: what a team must have studied depends on the backend family.
    from app.services.team_project_blueprints import BlueprintMissing, backend_family, frontend_family, lesson_needs
    from app.services.team_project_skills import completed_lessons_by_student, unmet_needs
    done_by_student = await completed_lessons_by_student(db, [s.id for s in students])
    member_done = [[done_by_student.get(s.id, []) for s in members] for members in chunks]

    def _gaps(team_idx: int, theme_key: str) -> list:
        try:
            key = stacks[team_idx]["key"]
            requires = lesson_needs(theme_key, backend_family(key), frontend_family(key))
        except (KeyError, BlueprintMissing):
            return []
        return unmet_needs(requires, member_done[team_idx])

    themes = choose_themes_for_teams(
        [[s.id for s in members] for members in chunks],
        await past_themes_by_student(db, [s.id for s in students]),
        avoid_key=last_theme,
        unmet=lambda i, key: len(_gaps(i, key)),
        kinds=[stack["kind"] for stack in stacks],
    )

    team_project = TeamProject(
        group_id=group_id, course_id=course_id, teacher_id=teacher_id,
        team_size=team_size, deadline_days=deadline_days,
    )
    db.add(team_project)
    await db.flush()

    teams: List[TeamProjectTeam] = []
    for idx, members in enumerate(chunks):
        team = TeamProjectTeam(
            team_project_id=team_project.id,
            name=f"Team {idx + 1}",
            theme=themes[idx]["key"],
            tech_stack=stacks[idx]["key"],
            unmet_lessons_json=json.dumps(_gaps(idx, themes[idx]["key"])),
        )
        db.add(team)
        await db.flush()

        lead_student_id = _pick_lead(members, profiles_by_id)
        for student in members:
            profile = profiles_by_id.get(student.id)
            db.add(TeamProjectMember(
                team_id=team.id,
                student_id=student.id,
                role=TeamRole.lead if student.id == lead_student_id else TeamRole.member,
                level_at_assignment=(profile.current_level.value if profile else student.current_level.value),
                skill_summary_at_assignment=(profile.summary if profile else ""),
            ))
        team.lead_student_id = lead_student_id
        db.add(TeamProjectEvent(
            team_project_id=team_project.id, team_id=team.id,
            event_type="team_formed",
            payload_json=json.dumps({
                "member_ids": [s.id for s in members],
                "lead_student_id": lead_student_id,
                "theme": team.theme, "tech_stack": team.tech_stack,
                "unmet_lessons": _gaps(idx, team.theme),
            }),
        ))
        teams.append(team)

    await db.commit()
    await db.refresh(team_project)

    from app.services.team_project_planner import generate_plan_for_team_standalone
    for team in teams:
        spawn_background_task(generate_plan_for_team_standalone(team.id))

    return team_project


MAX_CUSTOM_TEAM = 6


async def _reachable_students(db: AsyncSession, teacher_id: int, student_ids: List[int]) -> list:
    """The picked students, each of whom must belong to one of the teacher's groups or flows."""
    requested_ids = set(student_ids)
    reachable = teacher_student_ids_subquery(teacher_id)
    allowed_ids = set((await db.execute(
        select(reachable.c.student_id).where(reachable.c.student_id.in_(requested_ids))
    )).scalars().all())
    invalid_ids = requested_ids - allowed_ids
    if invalid_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Studentlar sizning guruhlaringizga tegishli emas: {sorted(invalid_ids)}",
        )
    return list((await db.execute(select(Student).where(Student.id.in_(requested_ids)))).scalars().all())


async def create_custom_team_project(
        db: AsyncSession, *, group_id: int, course_id: Optional[int], teacher_id: int, deadline_days: int,
        student_ids: List[int], title: str, description: str, spec, lead_student_id: Optional[int] = None,
        title_ru: Optional[str] = None, description_ru: Optional[str] = None,
) -> TeamProject:
    """A teacher-written project: the picked students are ONE team; the stack follows the ticked technologies
    (see team_project_custom). Several such teams may come from one group, but a student is never in two open
    projects at once. The contract and tasks are generated in the background like any other team."""
    from app.services.team_project_custom import CUSTOM_THEME, choose_stack, stacks_for_spec

    if (await db.execute(select(Group.id).where(Group.id == group_id))).scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Guruh topilmadi")
    students = await _reachable_students(db, teacher_id, student_ids)
    if len(students) < 2:
        raise HTTPException(status_code=400, detail="Jamoa tuzish uchun kamida 2 ta o'quvchi tanlanishi kerak")
    if len(students) > MAX_CUSTOM_TEAM:
        raise HTTPException(status_code=400,
                            detail=f"Bitta jamoada ko'pi bilan {MAX_CUSTOM_TEAM} ta o'quvchi bo'lishi mumkin")
    ids = [s.id for s in students]
    if lead_student_id is not None and lead_student_id not in ids:
        raise HTTPException(status_code=400, detail="Jamoa sardori tanlangan o'quvchilardan biri bo'lishi kerak")

    busy = (await db.execute(
        select(Student.full_name, Student.username)
        .join(TeamProjectMember, TeamProjectMember.student_id == Student.id)
        .join(TeamProjectTeam, TeamProjectTeam.id == TeamProjectMember.team_id)
        .join(TeamProject, TeamProject.id == TeamProjectTeam.team_project_id)
        .where(Student.id.in_(ids), TeamProject.status.in_(_OPEN_STATUSES), TeamProject.archived_at.is_(None))
        .distinct()
    )).all()
    if busy:
        names = ", ".join(sorted(full or user for full, user in busy))
        raise HTTPException(status_code=400,
                            detail=f"Bu o'quvchilar allaqachon faol jamoaviy loyihada: {names}")

    profiles_by_id = {
        p.student_id: p for p in await skill_profile_service.build_profiles_for_student_ids(db, ids)
    }
    skills_by_id = await build_skill_levels(db, ids)
    history = await fullstack_history_by_student(db, ids)
    stack = choose_stack(stacks_for_spec(spec), [skills_by_id[i] for i in ids],
                         past=[history.get(i, set()) for i in ids])
    lead_id = lead_student_id or _pick_lead(students, profiles_by_id)

    from app.services.team_project_ru import clean, fill_project_ru_standalone
    title_ru, description_ru = clean(title_ru), clean(description_ru)
    team_project = TeamProject(
        group_id=group_id, course_id=course_id, teacher_id=teacher_id, title=title, description=description,
        title_ru=title_ru, description_ru=description_ru,
        team_size=len(students), deadline_days=deadline_days, spec_json=spec.model_dump_json(),
    )
    db.add(team_project)
    await db.flush()
    team = TeamProjectTeam(
        team_project_id=team_project.id, name="Team 1", theme=CUSTOM_THEME, tech_stack=stack["key"],
        project_title=title, project_description=description, project_title_ru=title_ru, unmet_lessons_json="[]",
    )
    db.add(team)
    await db.flush()
    for student in students:
        profile = profiles_by_id.get(student.id)
        db.add(TeamProjectMember(
            team_id=team.id, student_id=student.id,
            role=TeamRole.lead if student.id == lead_id else TeamRole.member,
            level_at_assignment=(profile.current_level.value if profile else student.current_level.value),
            skill_summary_at_assignment=(profile.summary if profile else ""),
        ))
    team.lead_student_id = lead_id
    db.add(TeamProjectEvent(
        team_project_id=team_project.id, team_id=team.id, event_type="team_formed",
        payload_json=json.dumps({"member_ids": ids, "lead_student_id": lead_id, "theme": CUSTOM_THEME,
                                 "tech_stack": team.tech_stack, "unmet_lessons": [], "custom": True}),
    ))
    await db.commit()
    await db.refresh(team_project)

    from app.services.team_project_planner import generate_plan_for_team_standalone
    spawn_background_task(generate_plan_for_team_standalone(team.id))
    if title_ru is None or description_ru is None:
        # Russian the teacher did not type is translated in the background; on failure it stays empty.
        spawn_background_task(fill_project_ru_standalone(team_project.id))
    return team_project


async def _last_used_theme_and_stack(db: AsyncSession, teacher_id: int):
    """Most recent team this teacher formed, if any — used to bias the next
    assignment's first draw away from an immediate repeat (see _cycle_sample)."""
    row = (await db.execute(
        select(TeamProjectTeam.theme, TeamProjectTeam.tech_stack)
        .join(TeamProject, TeamProject.id == TeamProjectTeam.team_project_id)
        .where(TeamProject.teacher_id == teacher_id)
        .order_by(desc(TeamProjectTeam.created_at))
        .limit(1)
    )).first()
    return (row[0], row[1]) if row else (None, None)


def _skill_rank(student, profiles_by_id: dict[int, SkillProfile]) -> tuple[int, int]:
    profile = profiles_by_id.get(student.id)
    level = profile.current_level.value if profile else student.current_level.value
    points = profile.lifetime_points if profile else (student.lifetime_points or 0)
    return (_LEVEL_RANK.get(level, 0), points)


def _pick_lead(members: list, profiles_by_id: dict[int, SkillProfile]) -> int:
    return max(members, key=lambda s: _skill_rank(s, profiles_by_id)).id


def _team_count(total_students: int, team_size: int) -> int:
    """Same team-count semantics the old contiguous-chunking code produced
    (a lone trailing member folds into the previous team instead of
    standing alone), factored out so _form_balanced_teams can pre-size its
    buckets before distributing anyone into them."""
    full_teams, remainder = divmod(total_students, team_size)
    if remainder == 0:
        return max(full_teams, 1)
    if remainder == 1 and full_teams >= 1:
        return full_teams
    return full_teams + 1


def _form_balanced_teams(
        students: list, team_size: int, profiles_by_id: dict[int, SkillProfile],
) -> List[list]:
    """Skill-balanced team formation via a snake draft, replacing a plain
    random shuffle: sort students strongest-to-weakest by _skill_rank, then
    hand them out to `_team_count(...)` teams in serpentine order (0, 1,
    ..., K-1, K-1, ..., 1, 0, 0, 1, ...) the way a sports league drafts
    players — round 1 gives each team one strong pick, round 2 reverses
    direction so no team is stuck always picking last, and so on. This
    keeps each team's overall skill mix close to even instead of letting a
    random shuffle occasionally cluster every strong (or every struggling)
    student from a group onto one team.
    """
    ordered = sorted(students, key=lambda s: _skill_rank(s, profiles_by_id), reverse=True)
    num_teams = _team_count(len(students), team_size)
    teams: List[list] = [[] for _ in range(num_teams)]

    idx, direction = 0, 1
    for student in ordered:
        teams[idx].append(student)
        next_idx = idx + direction
        if next_idx < 0 or next_idx >= num_teams:
            direction *= -1
        else:
            idx = next_idx

    return teams
