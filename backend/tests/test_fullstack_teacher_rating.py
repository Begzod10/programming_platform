"""Teacher-side Full Stack rating (who is close to the certificate) and per-student roadmap."""
from datetime import datetime, timezone

from app.models.team_project import TaskStatus, TeamStatus
from app.services import fullstack_certificate as fc
from app.api.v1.endpoints import fullstack as fs_ep
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user


def _fe(sid, score=90):
    return {"student_id": sid, "level": "Advanced", "ai_score": score, "skill_area": "javascript",
            "files": ["static/app.js"]}


async def test_rating_ranks_own_students_with_counts_and_next_step(async_client, db_session):
    fs_ep.RATING_CACHE.clear()
    a, _ = await _user(async_client, "frra", db_session)
    b, _ = await _user(async_client, "frrb", db_session)
    tid, th = await _user(async_client, "frrt", db_session, role="teacher")
    # a: lead with A grade (integrator) + 2 qualifying frontend tasks in two teams
    team1 = await make_team(db_session, teacher_id=tid, students=[a, b], lead_id=a,
                            tasks=[_fe(a, 92), _fe(b, 70)])
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a, tasks=[_fe(a, 88)])
    team1.submitted_at = datetime.now(timezone.utc)
    await db_session.commit()

    r = await async_client.get(f"{BASE}/teacher/rating", headers=th)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["students"]
    assert [s["student_id"] for s in rows] == [a, b]
    top = rows[0]
    auto = [q for q in fc.REQUIREMENTS if not q.teacher_check]
    assert top["total"] == len(auto)
    assert top["done"] >= 2  # frontend + integrator
    assert len(top["requirements"]) == len(fc.REQUIREMENTS)
    assert {"key", "title_uz", "title_ru", "done", "progress", "teacher_check"} <= set(top["requirements"][0])
    assert top["projects"] == {"joined": 2, "submitted": 1, "accepted": 2}
    assert top["qualifying"] == 2
    assert top["avg_score"] == 90.0
    assert top["next_step"]["key"] != "frontend" and top["next_step"]["key"] in {q.key for q in auto}
    assert top["certificate"] is None and top["open_defense"] is False
    second = rows[1]
    assert second["qualifying"] == 0 and second["avg_score"] == 70.0
    assert second["next_step"]["key"] == "frontend"  # 0/2 but listed first among the 0-progress ones
    assert len(body["groups"]) == 2 and all(set(g) == {"id", "name"} for g in body["groups"])
    assert rows[0]["groups"]


async def test_rating_is_scoped_to_teacher_and_group_filter(async_client, db_session):
    fs_ep.RATING_CACHE.clear()
    a, _ = await _user(async_client, "frsa", db_session)
    b, _ = await _user(async_client, "frsb", db_session)
    tid, th = await _user(async_client, "frst", db_session, role="teacher")
    oid, oh = await _user(async_client, "frso", db_session, role="teacher")
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a, tasks=[])
    await make_team(db_session, teacher_id=oid, students=[b], lead_id=b, tasks=[])

    mine = (await async_client.get(f"{BASE}/teacher/rating", headers=th)).json()
    assert [s["student_id"] for s in mine["students"]] == [a]
    gid = mine["groups"][0]["id"]
    assert [s["student_id"] for s in (await async_client.get(
        f"{BASE}/teacher/rating?group_id={gid}", headers=th)).json()["students"]] == [a]
    # someone else's group: nothing leaks
    other_gid = (await async_client.get(f"{BASE}/teacher/rating", headers=oh)).json()["groups"][0]["id"]
    assert (await async_client.get(f"{BASE}/teacher/rating?group_id={other_gid}", headers=th)).json()["students"] == []
    # students cannot read it
    _, sh = await _user(async_client, "frss", db_session)
    assert (await async_client.get(f"{BASE}/teacher/rating", headers=sh)).status_code == 403


async def test_rating_is_cached_until_refresh(async_client, db_session):
    fs_ep.RATING_CACHE.clear()
    a, _ = await _user(async_client, "frca", db_session)
    tid, th = await _user(async_client, "frct", db_session, role="teacher")
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a, grade="B", tasks=[])
    first = (await async_client.get(f"{BASE}/teacher/rating", headers=th)).json()
    assert first["students"][0]["qualifying"] == 0
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a, tasks=[_fe(a)])
    cached = (await async_client.get(f"{BASE}/teacher/rating", headers=th)).json()
    assert cached["students"][0]["qualifying"] == 0 and cached["computed_at"] == first["computed_at"]
    fresh = (await async_client.get(f"{BASE}/teacher/rating?refresh=1", headers=th)).json()
    assert fresh["students"][0]["qualifying"] == 1


async def test_teacher_reads_student_roadmap_only_in_scope(async_client, db_session):
    a, _ = await _user(async_client, "frda", db_session)
    tid, th = await _user(async_client, "frdt", db_session, role="teacher")
    _, oh = await _user(async_client, "frdo", db_session, role="teacher")
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a,
                    team_status=TeamStatus.reviewed, tasks=[_fe(a), {**_fe(a), "status": TaskStatus.submitted}])
    r = await async_client.get(f"{BASE}/teacher/students/{a}", headers=th)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["requirements"]) == len(fc.REQUIREMENTS)
    assert body["full_name"]
    assert "can_request" in body and "certificate" in body
    assert (await async_client.get(f"{BASE}/teacher/students/{a}", headers=oh)).status_code == 404
    assert (await async_client.get(f"{BASE}/teacher/students/999999", headers=th)).status_code == 404


def test_next_step_picks_highest_progress_ratio():
    reqs = [
        {"key": "a", "done": True, "progress": "2/2", "teacher_check": False},
        {"key": "b", "done": False, "progress": "0/2", "teacher_check": False},
        {"key": "c", "done": False, "progress": "3/4", "teacher_check": False},
        {"key": "d", "done": False, "progress": "1/2", "teacher_check": False},
        {"key": "u", "done": False, "progress": "", "teacher_check": True},
    ]
    assert fs_ep._next_step(reqs)["key"] == "c"
    assert fs_ep._next_step([reqs[0], reqs[4]]) is None
    assert fs_ep._next_step([{"key": "x", "done": False, "progress": "4.1 (3)", "teacher_check": False}])["key"] == "x"
