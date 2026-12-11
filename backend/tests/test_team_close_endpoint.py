"""PR 2, Task 2.4: the teacher's «Jamoani yopish» (POST /teams/{id}/close).

Closing sets closed_at, writes a team_closed event, and freezes the team: task submit, ZIP upload and
finalize answer 409. A passed deadline never blocks submit or finalize — only closed_at does."""
import io
import uuid
import zipfile
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.team_project import TaskStatus, TeamProjectEvent, TeamStatus
from app.utils.datetime_utils import utcnow
from tests.test_team_project_endpoints import (  # noqa: F401
    BASE, _other_teacher_headers, _team_with_task, two_teams_project,
)

CLOSED_DETAIL = "Jamoa yopilgan / Команда закрыта"


def _lead_headers(fx, team):
    username = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == team.lead_student_id)
    return fx["student_headers"][username]


async def test_close_sets_closed_at_writes_event_and_broadcasts(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    with patch("app.api.v1.endpoints.team_project.broadcast_team", new=AsyncMock()) as bt, \
            patch("app.api.v1.endpoints.team_project.broadcast_project", new=AsyncMock()) as bp:
        resp = await async_client.post(f"{BASE}/teams/{team.id}/close", headers=fx["teacher_headers"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == team.id
    assert body["closed_at"] is not None
    bt.assert_awaited_once()
    bp.assert_awaited_once()

    await db_session.refresh(team)
    assert team.closed_at is not None
    events = (await db_session.execute(
        select(TeamProjectEvent).where(
            TeamProjectEvent.team_id == team.id, TeamProjectEvent.event_type == "team_closed")
    )).scalars().all()
    assert len(events) == 1
    assert events[0].actor_student_id == fx["teacher_id"]


async def test_close_is_refused_for_other_teachers_and_students(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, student_headers = await _team_with_task(db_session, fx)
    url = f"{BASE}/teams/{team.id}/close"
    assert (await async_client.post(url, headers=await _other_teacher_headers(async_client))).status_code == 403
    assert (await async_client.post(url, headers=student_headers)).status_code == 403
    await db_session.refresh(team)
    assert team.closed_at is None


async def test_close_twice_is_409(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx)
    url = f"{BASE}/teams/{team.id}/close"
    assert (await async_client.post(url, headers=fx["teacher_headers"])).status_code == 200
    second = await async_client.post(url, headers=fx["teacher_headers"])
    assert second.status_code == 409


async def test_close_is_409_on_a_finalized_team(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx)
    url = f"{BASE}/teams/{team.id}/close"
    for st in (TeamStatus.submitted, TeamStatus.reviewed):
        team.status = st
        await db_session.commit()
        assert (await async_client.post(url, headers=fx["teacher_headers"])).status_code == 409
    await db_session.refresh(team)
    assert team.closed_at is None


async def test_submit_and_upload_after_close_are_409(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, student_headers = await _team_with_task(db_session, fx, status=TaskStatus.assigned)
    assert (await async_client.post(f"{BASE}/teams/{team.id}/close", headers=fx["teacher_headers"])).status_code == 200

    review = AsyncMock(return_value={"success": False, "reason": "skipped"})
    with patch("app.api.v1.endpoints.team_project.review_task_submission", new=review):
        resp = await async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit",
            json={"submission_url": f"https://github.com/acme/closed-{uuid.uuid4().hex[:8]}"},
            headers=student_headers,
        )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["message"] == CLOSED_DETAIL
    review.assert_not_awaited()
    await db_session.refresh(task)
    assert task.status == TaskStatus.assigned

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("index.html", "<html></html>")
    up = await async_client.post(
        f"{BASE}/teams/{team.id}/tasks/{task.id}/upload-zip",
        files={"file": ("work.zip", buf.getvalue(), "application/zip")},
        headers=student_headers,
    )
    assert up.status_code == 409, up.text
    assert up.json()["error"]["message"] == CLOSED_DETAIL


async def test_finalize_after_close_is_409(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    assert (await async_client.post(f"{BASE}/teams/{team.id}/close", headers=fx["teacher_headers"])).status_code == 200
    resp = await async_client.post(
        f"{BASE}/teams/{team.id}/finalize",
        json={"github_url": f"https://github.com/acme/final-{uuid.uuid4().hex[:8]}"},
        headers=_lead_headers(fx, team),
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["message"] == CLOSED_DETAIL
    await db_session.refresh(team)
    assert team.status == TeamStatus.working
    assert team.final_project_id is None


async def test_deadline_passed_still_allows_submit_and_finalize(async_client, db_session, two_teams_project):
    """User-approved rule: the deadline only makes approved tasks count for the certificate; it never
    blocks a late team from submitting or finalizing. Only closed_at does."""
    fx = two_teams_project
    past = utcnow() - timedelta(days=3)
    team, task, student_headers = await _team_with_task(
        db_session, fx, status=TaskStatus.assigned, deadline_at=past)

    review = AsyncMock(return_value={"success": False, "reason": "skipped"})
    with patch("app.api.v1.endpoints.team_project.review_task_submission", new=review):
        late = await async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit",
            json={"submission_url": f"https://github.com/acme/late-{uuid.uuid4().hex[:8]}"},
            headers=student_headers,
        )
    assert late.status_code == 200, late.text

    task.status = TaskStatus.approved
    await db_session.commit()
    ai_down = AsyncMock(return_value={"success": False, "http_status": 503, "reason": "AI o'chiq"})
    with patch("app.services.ai_review_service.run_ai_review_for_project", new=ai_down):
        fin = await async_client.post(
            f"{BASE}/teams/{team.id}/finalize",
            json={"github_url": f"https://github.com/acme/late-final-{uuid.uuid4().hex[:8]}"},
            headers=_lead_headers(fx, team),
        )
    assert fin.status_code == 200, fin.text
