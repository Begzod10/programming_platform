"""Student dashboard card: /fullstack/me carries the same stats as the teacher rating row."""
from app.models.team_project import TaskStatus, TeamStatus
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user


async def test_me_stats_without_team_projects(async_client, db_session):
    sid, h = await _user(async_client, "fms_none", db_session)
    body = (await async_client.get(f"{BASE}/me", headers=h)).json()
    st = body["stats"]
    assert st["projects"] == {"joined": 0, "submitted": 0, "accepted": 0}
    assert st["qualifying"] == 0 and st["avg_score"] is None and st["capstone"] is None
    assert st["next_step"]["key"]


async def test_me_stats_counts_projects_tasks_and_next_step(async_client, db_session):
    sid, h = await _user(async_client, "fms_s", db_session)
    tid, _ = await _user(async_client, "fms_t", db_session)
    task = dict(student_id=sid, level="Advanced", ai_score=90, status=TaskStatus.approved, skill_area="react")
    await make_team(db_session, teacher_id=tid, students=[sid], lead_id=sid, tasks=[task, {**task, "ai_score": 80}])
    await make_team(db_session, teacher_id=tid, students=[sid], lead_id=sid, tasks=[],
                    team_status=TeamStatus.working, final_status="Pending")
    body = (await async_client.get(f"{BASE}/me", headers=h)).json()
    st = body["stats"]
    assert st["projects"]["joined"] == 2 and st["projects"]["accepted"] == 1
    assert st["qualifying"] == 1            # the 80 task does not qualify
    assert st["avg_score"] == 85.0
    assert st["next_step"]["key"] != "capstone"
