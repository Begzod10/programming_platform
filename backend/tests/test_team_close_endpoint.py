"""PR 2, Task 2.4: the teacher's «Jamoani yopish» (POST /teams/{id}/close).

Closing sets closed_at, writes a team_closed event, and freezes the team: task submit, ZIP upload and
finalize answer 409. A passed deadline never blocks submit or finalize — only closed_at does."""
import io
import uuid
import zipfile
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.team_project import TaskStatus, TeamProjectEvent, TeamStatus
from app.utils.datetime_utils import utcnow
from tests.test_team_project_endpoints import (  # noqa: F401
    BASE, _other_teacher_headers, _team_with_task, two_teams_project,
)

CLOSED_DETAIL = "Jamoa yopilgan"  # plain Uzbek; the frontend maps it to Russian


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
    assert second.json()["error"]["message"] == CLOSED_DETAIL


async def test_close_is_409_on_a_finalized_team(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx)
    url = f"{BASE}/teams/{team.id}/close"
    for st in (TeamStatus.submitted, TeamStatus.reviewed):
        team.status = st
        await db_session.commit()
        resp = await async_client.post(url, headers=fx["teacher_headers"])
        assert resp.status_code == 409
        assert resp.json()["error"]["message"] == "Jamoa allaqachon yakunlangan"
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



def _member_headers(fx, sid):
    return fx["student_headers"][dict(zip(fx["student_ids"], fx["student_usernames"]))[sid]]


async def _team_members(db_session, team):
    from app.models.team_project import TeamProjectMember
    return [m.student_id for m in (await db_session.execute(
        select(TeamProjectMember).where(TeamProjectMember.team_id == team.id)
    )).scalars().all()]


async def test_teacher_actions_still_work_on_a_closed_team(async_client, db_session, two_teams_project):
    """Closing freezes the students only: the teacher can still review a task, reassign one and grade
    the final."""
    from app.models.project import Project
    fx = two_teams_project
    team, task, _ = await _team_with_task(db_session, fx, status=TaskStatus.submitted)
    assert (await async_client.post(f"{BASE}/teams/{team.id}/close", headers=fx["teacher_headers"])).status_code == 200

    other = next(s for s in await _team_members(db_session, team) if s != task.assigned_student_id)
    ra = await async_client.post(f"{BASE}/teams/{team.id}/tasks/{task.id}/reassign",
                                 json={"student_id": other}, headers=fx["teacher_headers"])
    assert ra.status_code == 200, ra.text

    await db_session.refresh(task)
    task.status = TaskStatus.submitted  # reassign resets it; put it back up for review
    await db_session.commit()
    rv = await async_client.post(f"{BASE}/teams/{team.id}/tasks/{task.id}/teacher-review",
                                 json={"decision": "approve"}, headers=fx["teacher_headers"])
    assert rv.status_code == 200, rv.text
    assert rv.json()["status"] == "approved"

    # A final that exists on a closed team (e.g. data from before the close) can still be graded.
    final = Project(student_id=team.lead_student_id, title="Final", description="d", status="Submitted", difficulty_level="Advanced",
                    github_url="https://github.com/acme/final-graded")
    db_session.add(final)
    await db_session.flush()
    team.final_project_id = final.id
    await db_session.commit()
    gr = await async_client.patch(f"/api/v1/project/{final.id}/grade", json={"grade": "A"},
                                  headers=fx["teacher_headers"])
    assert gr.status_code == 200, gr.text
    await db_session.refresh(final)
    assert final.grade == "A"


async def test_deadline_passed_does_not_block_peer_ratings(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, rater_headers = await _team_with_task(
        db_session, fx, status=TaskStatus.approved, deadline_at=utcnow() - timedelta(days=5))
    team.status = TeamStatus.submitted
    await db_session.commit()
    other = next(s for s in await _team_members(db_session, team) if s != task.assigned_student_id)
    r = await async_client.post(f"{BASE}/teams/{team.id}/peer-ratings",
                                json=[{"rated_student_id": other, "score": 5}], headers=rater_headers)
    assert r.status_code == 204, r.text


async def test_peer_rating_on_a_closed_team_is_accepted_and_counts_for_peers(
    async_client, db_session, two_teams_project,
):
    from app.services import fullstack_certificate as fc
    fx = two_teams_project
    team, task, rater_headers = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    other = next(s for s in await _team_members(db_session, team) if s != task.assigned_student_id)

    def peers():
        return fc.compute_requirements(db_session, other)

    assert (await async_client.post(f"{BASE}/teams/{team.id}/close", headers=fx["teacher_headers"])).status_code == 200
    r = await async_client.post(f"{BASE}/teams/{team.id}/peer-ratings",
                                json=[{"rated_student_id": other, "score": 5}], headers=rater_headers)
    assert r.status_code == 204, r.text

    req = next(x for x in await peers() if x["key"] == "peers")
    assert req["progress"] == "5.0 (1)"


async def test_open_team_past_deadline_accepts_peer_rating_and_counts_for_peers(
    async_client, db_session, two_teams_project,
):
    """A late team (deadline passed, no final, not closed) is finished for peer ratings, the same way
    its approved tasks already count (see is_team_closed). Nothing gets blocked by the deadline."""
    from app.services import fullstack_certificate as fc
    fx = two_teams_project
    team, task, rater_headers = await _team_with_task(
        db_session, fx, status=TaskStatus.approved, deadline_at=utcnow() - timedelta(days=2))
    assert team.status == TeamStatus.working and team.closed_at is None
    other = next(s for s in await _team_members(db_session, team) if s != task.assigned_student_id)
    r = await async_client.post(f"{BASE}/teams/{team.id}/peer-ratings",
                                json=[{"rated_student_id": other, "score": 4}], headers=rater_headers)
    assert r.status_code == 204, r.text
    req = next(x for x in await fc.compute_requirements(db_session, other) if x["key"] == "peers")
    assert req["progress"] == "4.0 (1)"


async def test_open_team_before_deadline_still_refuses_peer_rating(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, rater_headers = await _team_with_task(
        db_session, fx, status=TaskStatus.approved, deadline_at=utcnow() + timedelta(days=2))
    other = next(s for s in await _team_members(db_session, team) if s != task.assigned_student_id)
    r = await async_client.post(f"{BASE}/teams/{team.id}/peer-ratings",
                                json=[{"rated_student_id": other, "score": 4}], headers=rater_headers)
    assert r.status_code == 400, r.text


async def test_team_read_finished_follows_final_close_and_deadline(async_client, db_session, two_teams_project):
    """TeamRead.finished (server-computed) tells both frontends when peer ratings open."""
    fx = two_teams_project
    team, task, student_headers = await _team_with_task(
        db_session, fx, status=TaskStatus.approved, deadline_at=utcnow() + timedelta(days=2))

    async def finished():
        teacher = await async_client.get(f"{BASE}/{fx['team_project_id']}", headers=fx["teacher_headers"])
        assert teacher.status_code == 200, teacher.text
        t = next(x for x in teacher.json()["teams"] if x["id"] == team.id)
        mine = await async_client.get(f"{BASE}/my", headers=student_headers)
        assert mine.status_code == 200, mine.text
        m = next(x["my_team"] for x in mine.json() if x["my_team"]["id"] == team.id)
        assert t["finished"] == m["finished"]
        return t["finished"]

    assert await finished() is False
    task.deadline_at = utcnow() - timedelta(days=1)
    await db_session.commit()
    assert await finished() is True

    task.deadline_at = utcnow() + timedelta(days=2)
    team.closed_at = utcnow()
    await db_session.commit()
    assert await finished() is True

    team.closed_at = None
    team.status = TeamStatus.submitted
    await db_session.commit()
    assert await finished() is True
