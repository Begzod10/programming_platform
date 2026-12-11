"""Teacher-written team projects end to end: the student picker's course info (GET /team-projects/candidates),
creating ONE team from the picked students with the ticked technologies, and the planner turning the
teacher's description into a contract + tasks that keep the Full Stack tags."""
import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select

from app.models.course import Course
from app.models.group import Group, student_groups
from app.models.lesson import Lesson, LessonCompletion
from app.models.team_project import TeamProject, TeamProjectMember, TeamProjectTeam, TeamProjectTask, TeamRole
from app.models.user import Student

BASE = "/api/v1/team-projects"


async def _register(async_client, prefix):
    uid = uuid.uuid4().hex[:8]
    username = f"{prefix}_{uid}"
    reg = await async_client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "pass12345"})
    assert reg.status_code == 201, reg.text
    return reg.json()["user"]["id"], username


async def _headers(async_client, username):
    res = await async_client.post("/api/v1/auth/login", json={"username": username, "password": "pass12345"})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _setup(async_client, db, prefix, n=3):
    teacher_id, teacher_name = await _register(async_client, f"{prefix}t")
    student_ids = [(await _register(async_client, f"{prefix}s{i}"))[0] for i in range(n)]
    teacher = (await db.execute(select(Student).where(Student.id == teacher_id))).scalar_one()
    teacher.role = "teacher"
    group = Group(name=f"{prefix} group", teacher_id=teacher_id)
    db.add(group)
    await db.flush()
    for sid in student_ids:
        await db.execute(student_groups.insert().values(student_id=sid, group_id=group.id))
    await db.commit()
    return await _headers(async_client, teacher_name), group.id, student_ids, teacher_id


async def _course(db, title, n_lessons, instructor_id):
    c = Course(title=title, description="d", instructor_id=instructor_id, difficulty_level="Beginner",
               duration_weeks=1, max_points=10, is_active=True, is_published=True)
    db.add(c)
    await db.flush()
    lessons = [Lesson(course_id=c.id, title=f"L{i}", order=i, is_active=True, is_published=True) for i in range(n_lessons)]
    db.add_all(lessons)
    await db.flush()
    return c, lessons


def _spec_body(group_id, student_ids, **spec):
    return {"group_id": group_id, "student_ids": student_ids, "deadline_days": 14,
            "title": "Kutubxona", "description": "Kitoblar katalogi, ijaraga olish va qaytarish", "spec": spec}


def _no_spawn():
    return patch("app.services.team_project_service.spawn_background_task", side_effect=lambda c: c.close())


# ── candidates ───────────────────────────────────────────────────────────────

async def test_candidates_show_finished_and_current_courses(async_client, db_session):
    headers, _gid, (a, b, c), teacher_id = await _setup(async_client, db_session, "cand")
    u = uuid.uuid4().hex[:6]
    js, js_l = await _course(db_session, f"JavaScript {u}", 10, teacher_id)
    react, react_l = await _course(db_session, f"React {u}", 10, teacher_id)
    now = datetime.now(timezone.utc)
    for l in js_l:                                     # 10/10 -> finished
        db_session.add(LessonCompletion(student_id=a, lesson_id=l.id, completed_at=now - timedelta(days=30)))
    for l in react_l[:6]:                              # 6/10, most recent -> current
        db_session.add(LessonCompletion(student_id=a, lesson_id=l.id, completed_at=now - timedelta(days=1)))
    for l in js_l[:3]:
        db_session.add(LessonCompletion(student_id=b, lesson_id=l.id, completed_at=now))
    await db_session.commit()

    res = await async_client.get(f"{BASE}/candidates", headers=headers)
    assert res.status_code == 200, res.text
    by_id = {row["student_id"]: row for row in res.json()}
    assert set(by_id) == {a, b, c}
    assert [f["title"] for f in by_id[a]["finished"]] == [f"JavaScript {u}"]
    assert by_id[a]["finished"][0]["percent"] == 100
    assert by_id[a]["current"]["title"] == f"React {u}" and by_id[a]["current"]["percent"] == 60
    assert by_id[b]["finished"] == [] and by_id[b]["current"]["percent"] == 30
    assert by_id[c]["finished"] == [] and by_id[c]["current"] is None
    assert "javascript" in by_id[a]["areas"] and "tailwind" in by_id[a]["areas"]


async def test_candidates_are_teacher_only(async_client, db_session):
    _sid, name = await _register(async_client, "candst")
    res = await async_client.get(f"{BASE}/candidates", headers=await _headers(async_client, name))
    assert res.status_code == 403


# ── create ───────────────────────────────────────────────────────────────────

async def test_a_spec_makes_one_team_of_all_picked_students(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "one", n=4)
    with _no_spawn():
        res = await async_client.post(BASE, json={**_spec_body(gid, ids, frontend="vanilla", backend="django",
                                                                css="css_sass", docker_ci=True),
                                                 "lead_student_id": ids[2]}, headers=headers)
    assert res.status_code == 201, res.text
    tp = (await db_session.execute(select(TeamProject).where(TeamProject.id == res.json()["id"]))).scalar_one()
    assert tp.title == "Kutubxona" and "ijaraga" in tp.description and tp.team_size == 4
    spec = json.loads(tp.spec_json)
    assert spec["backend"] == "django" and spec["css"] == "css_sass" and spec["docker_ci"] is True
    teams = (await db_session.execute(select(TeamProjectTeam).where(TeamProjectTeam.team_project_id == tp.id))).scalars().all()
    assert len(teams) == 1
    team = teams[0]
    assert team.theme == "custom" and team.tech_stack == "django" and team.project_title == "Kutubxona"
    assert team.lead_student_id == ids[2]
    members = (await db_session.execute(select(TeamProjectMember).where(TeamProjectMember.team_id == team.id))).scalars().all()
    assert sorted(m.student_id for m in members) == sorted(ids)
    assert [m.student_id for m in members if m.role == TeamRole.lead] == [ids[2]]


async def test_a_lead_outside_the_team_is_a_400(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "lead")
    with _no_spawn():
        res = await async_client.post(BASE, json={**_spec_body(gid, ids[:2]), "lead_student_id": ids[2]}, headers=headers)
    assert res.status_code == 400


async def test_more_than_six_students_is_a_400(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "big", n=7)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids), headers=headers)
    assert res.status_code == 400 and "6" in res.text


async def test_two_teams_from_one_group_but_never_one_student_twice(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "twice", n=4)
    with _no_spawn():
        first = await async_client.post(BASE, json=_spec_body(gid, ids[:2]), headers=headers)
        second = await async_client.post(BASE, json=_spec_body(gid, ids[2:]), headers=headers)
        again = await async_client.post(BASE, json=_spec_body(gid, [ids[0], ids[2]]), headers=headers)
    assert first.status_code == 201 and second.status_code == 201, second.text
    assert again.status_code == 400 and "faol" in again.text


async def test_auto_backend_never_fails_for_lack_of_skills(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "auto")
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids[:2]), headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    assert team.tech_stack in {"vanilla", "django", "fastapi", "express", "react_fastapi", "react_express"}


# ── planner ──────────────────────────────────────────────────────────────────

def _contract():
    return {
        "entities": {"book": {"id": "int", "title": "str"}},
        "endpoints": [
            {"id": "books.list", "method": "GET", "path": "/api/books", "auth": False, "request": None,
             "response": [{"id": "int", "title": "str"}]},
            {"id": "books.create", "method": "POST", "path": "/api/books", "auth": True, "request": {"title": "str"},
             "response": {"id": "int"}},
            {"id": "books.rent", "method": "POST", "path": "/api/books/<id>/rent", "auth": True, "request": None,
             "response": {"message": "str"}},
        ],
        "pages": ["catalog", "rentals"],
        "ai_purpose": {"uz": "Kitob tavsifi", "ru": "Описание книги"},
    }


async def _full_skills(db, student_ids):
    from app.services.team_project_constants import LEVEL_AREAS
    from app.services.team_project_skills import AreaSkill
    return {sid: {a: AreaSkill("Intermediate", 0.6) for a in LEVEL_AREAS} for sid in student_ids}


async def test_the_planner_writes_the_contract_from_the_description_then_the_tasks(async_client, db_session):
    from app.services.team_project_planner import generate_plan_for_team
    headers, gid, ids, _t = await _setup(async_client, db_session, "plan", n=2)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, frontend="vanilla", backend="flask",
                                                             css="css_tailwind", ai=True, tests=True), headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    prompts = []

    async def _ai(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "{}", _contract(), "groq", []
        tasks = [{"title": f"Qism {i}", "title_ru": f"Часть {i}", "description": "Aniq tavsif " * 4,
                  "description_ru": "Подробное описание " * 4, "acceptance_criteria": ["Mezon bir", "Mezon ikki"],
                  "acceptance_criteria_ru": ["Критерий один", "Критерий два"]} for i in range(2)]
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}
        return json.dumps(parsed), parsed, "groq", []

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills):
        await generate_plan_for_team(db_session, team.id)

    assert "Kitoblar katalogi, ijaraga olish va qaytarish" in prompts[0]          # the contract prompt
    assert "Kitoblar katalogi, ijaraga olish va qaytarish" in prompts[1]          # the task-text prompt
    await db_session.refresh(team)
    assert team.project_title == "Kutubxona"                                       # the teacher's title wins
    contract = json.loads(team.shared_contract_json)
    assert contract["theme"] == "custom" and contract["css_framework"]["tag"] == "css_tailwind"
    assert contract["ai"]["tag"].startswith("ai_") and contract["force"] == {"tests": True}
    assert "books.rent" in [e["id"] for e in contract["endpoints"]]
    tasks = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalars().all()
    assert len(tasks) == 2
    crit = " ".join(c for t in tasks for c in json.loads(t.acceptance_criteria_json))
    assert "Tailwind" in crit and "avtomatik test" in crit


async def test_a_contract_the_ai_cannot_fix_falls_back_to_free_form_planning(async_client, db_session):
    from app.services.team_project_planner import generate_plan_for_team
    headers, gid, ids, _t = await _setup(async_client, db_session, "bad", n=2)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, backend="express"), headers=headers)
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    prompts = []

    async def _ai(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        if "API SHARTNOMASINI" in prompt:
            return "{}", {"entities": {}}, "groq", []
        raise RuntimeError("stop")

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills):
        await generate_plan_for_team(db_session, team.id)
    assert sum("API SHARTNOMASINI" in p for p in prompts) == 3                     # first try + 2 repairs
    assert "JAMOA SHARTNOMASI" not in prompts[-1]                                  # free-form fallback
    assert "Kitoblar katalogi" in prompts[-1]
