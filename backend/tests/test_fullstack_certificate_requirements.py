import pytest
from sqlalchemy import select

from app.models.course import Course
from app.models.team_project import (
    TeamProjectPeerRating, TeamProjectTask, TaskStatus, TeamStatus,
)
from app.services import fullstack_certificate as fc
from tests.fullstack_helpers import make_student, make_team


def _req(reqs, key):
    return next(r for r in reqs if r["key"] == key)


async def _setup(async_client, db):
    s = await make_student(async_client, "fs_s")
    t = await make_student(async_client, "fs_t")
    return s, t


def _task(sid, area="javascript", **kw):
    d = dict(student_id=sid, level="Advanced", ai_score=90,
             status=TaskStatus.approved, skill_area=area, files=None)
    d.update(kw)
    return d


def test_task_layer_from_skill_area_and_files():
    assert fc.task_layer({"skill_area": "javascript"}) == "frontend"
    assert fc.task_layer({"skill_area": "fastapi"}) == "backend"
    assert fc.task_layer({"skill_area": "aiogram"}) == "bot"
    assert fc.task_layer({"files": ["app.py"]}) == "backend"
    assert fc.task_layer({"files": ["static/app.js"]}) == "frontend"
    assert fc.task_layer({}) is None


async def test_frontend_needs_two_advanced_85_tasks_in_reviewed_teams(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    r = _req(await fc.compute_requirements(db_session, s), "frontend")
    assert r["done"] is False and r["progress"] == "1/2"

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    r = _req(await fc.compute_requirements(db_session, s), "frontend")
    assert r["done"] is True and r["progress"] == "2/2"
    assert len(r["evidence"]) == 2
    for e in r["evidence"]:
        assert e["task_title"] and e["stack"] == "vanilla"


async def test_low_score_intermediate_and_unfinished_teams_do_not_count(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, ai_score=84)])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, level="Intermediate")])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.submitted, final_status="Rejected", tasks=[_task(s)])
    # reviewed team whose final project is Rejected does not count either
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.reviewed, final_status="Rejected", tasks=[_task(s)])
    r = _req(await fc.compute_requirements(db_session, s), "frontend")
    assert r["done"] is False and r["progress"] == "0/2"


async def test_reopened_task_stops_counting(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    task = (await db_session.execute(
        select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalar_one()
    task.status = TaskStatus.changes_requested
    await db_session.commit()
    r = _req(await fc.compute_requirements(db_session, s), "frontend")
    assert r["progress"] == "0/2"


async def test_teammates_task_does_not_count(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    mate = await make_student(async_client, "fs_m")
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[_task(mate)])
    r = _req(await fc.compute_requirements(db_session, s), "frontend")
    assert r["progress"] == "0/2"


async def test_integrator_needs_lead_and_grade_A(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    mate = await make_student(async_client, "fs_m")
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, grade="B", tasks=[])
    assert _req(await fc.compute_requirements(db_session, s), "integrator")["done"] is False

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, grade="A", tasks=[])
    r = _req(await fc.compute_requirements(db_session, s), "integrator")
    assert r["done"] is True and r["progress"] == "1/1"

    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=mate, grade="A", tasks=[])
    r = _req(await fc.compute_requirements(db_session, mate), "integrator")
    assert r["done"] is True
    # s is only a member there; still one lead team only
    assert _req(await fc.compute_requirements(db_session, s), "integrator")["progress"] == "1/1"


async def test_integrator_member_not_lead_does_not_count(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    mate = await make_student(async_client, "fs_m")
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=mate, grade="A", tasks=[])
    r = _req(await fc.compute_requirements(db_session, s), "integrator")
    assert r["done"] is False


async def test_stacks_counts_distinct_backend_stacks_without_aiogram(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    assert _req(await fc.compute_requirements(db_session, s), "stacks")["progress"] == "0/4"
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="vanilla",
                    tasks=[_task(s, "flask")])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="aiogram",
                    tasks=[_task(s, "fastapi")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="express",
                    tasks=[_task(s, "node")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False and r["progress"] == "2/4"     # every backend family is required now
    assert [i["label"] for i in r["items"] if i["done"]] == ["Flask", "Node/Express"]


async def _rate(db, team, rated, raters, scores):
    for rater, score in zip(raters, scores):
        db.add(TeamProjectPeerRating(team_id=team.id, rater_student_id=rater,
                                     rated_student_id=rated, score=score))
    await db.commit()


async def test_peers_needs_avg_4_and_4_ratings_from_finished_teams(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    raters = [await make_student(async_client, "fs_r") for _ in range(4)]
    team = await make_team(db_session, teacher_id=t, students=[s] + raters, lead_id=s, tasks=[])
    await _rate(db_session, team, s, raters[:3], [5, 5, 5])
    r = _req(await fc.compute_requirements(db_session, s), "peers")
    assert r["done"] is False

    await _rate(db_session, team, s, raters[3:], [2])
    # 5,5,5,2 -> 4.25
    r = _req(await fc.compute_requirements(db_session, s), "peers")
    assert r["done"] is True and r["progress"] == "4.3 (4)"

    # ratings from a working team are ignored
    wteam = await make_team(db_session, teacher_id=t, students=[s] + raters, lead_id=s,
                            team_status=TeamStatus.working, tasks=[])
    await _rate(db_session, wteam, s, raters, [1, 1, 1, 1])
    r = _req(await fc.compute_requirements(db_session, s), "peers")
    assert r["progress"] == "4.3 (4)"


async def test_courses_uses_course_completion(async_client, db_session, monkeypatch):
    s, t = await _setup(async_client, db_session)
    for title in fc.BASE_COURSES:
        db_session.add(Course(title=title, description="d", instructor_id=t,
                              difficulty_level="Beginner", duration_weeks=1, max_points=10))
    await db_session.commit()
    ids = {c.id: c.title for c in (await db_session.execute(select(Course))).scalars()}

    async def fake(db, student_id, course_id):
        return ids[course_id] != "SQL va PostgreSQL Asoslari"
    monkeypatch.setattr(fc, "check_course_completion", fake)
    r = _req(await fc.compute_requirements(db_session, s), "courses")
    assert r["done"] is False and r["progress"] == "3/4"

    async def allok(db, student_id, course_id):
        return True
    monkeypatch.setattr(fc, "check_course_completion", allok)
    r = _req(await fc.compute_requirements(db_session, s), "courses")
    assert r["done"] is True and r["progress"] == "4/4"


async def test_locked_requirements_block_request(async_client, db_session, monkeypatch):
    s, _ = await _setup(async_client, db_session)
    reqs = await fc.compute_requirements(db_session, s)
    assert len(reqs) == 18
    assert not any(r["locked"] for r in reqs)          # phase 2 complete: nothing is locked any more
    # the locking mechanism itself still works
    with_locked = list(fc.REQUIREMENTS) + [fc.Requirement("future", "F", "F", True, None)]
    monkeypatch.setattr(fc, "REQUIREMENTS", with_locked)
    reqs = await fc.compute_requirements(db_session, s)
    assert [r["key"] for r in reqs if r["locked"]] == ["future"]
    for r in reqs:
        if r["locked"]:
            assert r["done"] is False and r["progress"] == "" and r["evidence"] == []

    async def ok(db, sid):
        return fc.RequirementResult(done=True, progress="ok", evidence=[])
    active = [fc.Requirement(r.key, r.title_uz, r.title_ru, r.locked, ok if not r.locked else None)
              for r in with_locked]
    monkeypatch.setattr(fc, "REQUIREMENTS", active)
    assert fc.can_request(await fc.compute_requirements(db_session, s)) is False

    monkeypatch.setattr(fc, "REQUIREMENTS", [r for r in active if not r.locked])
    assert fc.can_request(await fc.compute_requirements(db_session, s)) is True


# ── phase 2: requirements proven by skills found in a submission ─────────────

@pytest.mark.parametrize("key,skills", [
    ("tests", ["tests"]),
    ("db_design", ["migrations"]),
    ("docker_ci", ["docker", "ci"]),
    ("openapi", ["openapi"]),
])
async def test_skill_requirement_needs_one_qualifying_task(async_client, db_session, key, skills):
    s, t = await _setup(async_client, db_session)
    r = _req(await fc.compute_requirements(db_session, s), key)
    assert r["locked"] is False and r["done"] is False and r["progress"] == "0/1"

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, skills=skills)])
    r = _req(await fc.compute_requirements(db_session, s), key)
    assert r["done"] is True and r["progress"] == "1/1"
    assert r["evidence"][0]["task_title"] and r["evidence"][0]["github_url"]


async def test_docker_ci_needs_both_on_the_same_task(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[_task(s, skills=["docker"]), _task(s, skills=["ci"])])
    assert _req(await fc.compute_requirements(db_session, s), "docker_ci")["done"] is False


async def test_skill_requirement_ignores_weak_unfinished_or_others_tasks(async_client, db_session):
    s, t = await _setup(async_client, db_session)
    mate = await make_student(async_client, "fs_m")
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, skills=["tests"], ai_score=84)])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, skills=["tests"], level="Intermediate")])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[_task(s, skills=["tests"], status=TaskStatus.changes_requested)])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.submitted, final_status="Rejected", tasks=[_task(s, skills=["tests"])])
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[_task(mate, skills=["tests"])])
    assert _req(await fc.compute_requirements(db_session, s), "tests")["done"] is False


async def test_detected_but_unconfirmed_skill_does_not_count(async_client, db_session):
    import json as _json
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    task = (await db_session.execute(
        select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalar_one()
    task.skills_json = _json.dumps({"detected": ["tests"], "confirmed": []})
    await db_session.commit()
    assert _req(await fc.compute_requirements(db_session, s), "tests")["done"] is False


# ── roadmap: why a skill tag did not count ───────────────────────────────────

async def _set_skills(db, team, raw):
    task = (await db.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalar_one()
    task.skills_json = raw
    await db.commit()
    return task


async def test_tests_requirement_lists_dropped_reason(async_client, db_session):
    import json as _json
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    task = await _set_skills(db_session, team, _json.dumps({"confirmed": [], "dropped": {"tests": "teammate_file"}}))
    r = _req(await fc.compute_requirements(db_session, s), "tests")
    assert r["done"] is False
    assert r["dropped"] == [{"tag": "tests", "reason": "teammate_file",
                             "task_title": task.title, "project_title": team.project_title}]


async def test_teammate_tags_map_detector_names_and_dedupe(async_client, db_session):
    import json as _json
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    await _set_skills(db_session, team, _json.dumps({
        "confirmed": ["docker"], "teammate_tags": ["ci_config", "openapi_spec", "tests"],
        "dropped": {"tests": "no_own_evidence"}}))
    reqs = await fc.compute_requirements(db_session, s)
    assert [(d["tag"], d["reason"]) for d in _req(reqs, "docker_ci")["dropped"]] == [("ci", "teammate_file")]
    assert [(d["tag"], d["reason"]) for d in _req(reqs, "openapi")["dropped"]] == [("openapi", "teammate_file")]
    # both sources name `tests`: reported once (the re-score reason wins)
    assert [(d["tag"], d["reason"]) for d in _req(reqs, "tests")["dropped"]] == [("tests", "no_own_evidence")]
    assert _req(reqs, "db_design")["dropped"] == []


async def test_dropped_only_on_not_done_requirements_and_options(async_client, db_session):
    import json as _json
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s, skills=["tests"])])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    other = (await db_session.execute(select(TeamProjectTask).where(
        TeamProjectTask.assigned_student_id == s, TeamProjectTask.team_id != team.id))).scalar_one()
    other.skills_json = _json.dumps({"confirmed": ["css_tailwind"], "dropped": {
        "tests": "teammate_file", "css_tailwind": "teammate_file", "css_sass": "no_own_evidence",
        "react": "teammate_file"}})
    await db_session.commit()
    reqs = await fc.compute_requirements(db_session, s)
    assert _req(reqs, "tests")["done"] is True and _req(reqs, "tests")["dropped"] == []
    # Tailwind is done: only the missing SASS is explained
    assert [d["tag"] for d in _req(reqs, "css_framework")["dropped"]] == ["css_sass"]
    assert [d["tag"] for d in _req(reqs, "react_ts")["dropped"]] == ["react"]
    assert _req(reqs, "frontend")["dropped"] == []


@pytest.mark.parametrize("raw", ["not json", "[1]", '{"dropped": ["tests"], "teammate_tags": "tests"}',
                                 '{"dropped": {"tests": 5}, "teammate_tags": [3, null]}'])
async def test_dropped_ignores_malformed_skills_json(async_client, db_session, raw):
    s, t = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[_task(s)])
    await _set_skills(db_session, team, raw)
    assert _req(await fc.compute_requirements(db_session, s), "tests")["dropped"] == []


def test_openapi_requirement_title_is_per_task():
    req = next(r for r in fc.REQUIREMENTS if r.key == "openapi")
    assert req.title_uz == "OpenAPI / Postman (o'z vazifangiz endpointlari)"
    assert req.title_ru == "OpenAPI / Postman (эндпоинты вашей задачи)"
