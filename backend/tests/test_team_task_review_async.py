"""Team-project task review: async submit, resubmit lock, attempt limit,
visible failure + student retry (items 4, 5, 8 of the 2026-12-07 review).

- submit returns at once with review_state="checking"; the AI review runs in
  the background (it used to block the request for up to 80 s).
- a resubmit while a review is running is refused (409).
- every AI attempt is counted; a failed attempt is shown as
  review_state="failed" so the student is not left at "Tekshirilmoqda".
- the stuck-review sweep stops after MAX attempts and tells the teacher.
- the student can retry a failed review, at most once per cooldown window.
"""
import asyncio
import uuid
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.notification import Notification
from app.models.team_project import TaskStatus, TeamProject, TeamProjectTeam
from app.utils.datetime_utils import utcnow
from tests.test_team_project_endpoints import BASE, _team_with_task, two_teams_project  # noqa: F401


async def _drain_background():
    from app.api.v1.endpoints.team_game_common import _background_tasks
    for _ in range(5):
        pending = list(_background_tasks)
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


def _submit_patches(review):
    return (
        patch("app.api.v1.endpoints.team_project.review_task_submission", new=review),
        patch("app.api.v1.endpoints.team_project.github_repo_is_missing", new=AsyncMock(return_value=False)),
    )


async def test_submit_returns_immediately_and_reviews_in_background(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(db_session, fx, status=TaskStatus.assigned)
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_review(db, task_id):
        started.set()
        await release.wait()
        return {"success": False, "reason": "test"}

    p1, p2 = _submit_patches(slow_review)
    with p1, p2:
        resp = await asyncio.wait_for(async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit",
            json={"submission_url": f"https://github.com/acme/bg-{uuid.uuid4().hex[:8]}"}, headers=headers,
        ), timeout=5)
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "submitted"
        assert resp.json()["review_state"] == "checking"
        await asyncio.wait_for(started.wait(), timeout=5)
        release.set()
        await _drain_background()


async def test_resubmit_while_review_is_running_is_rejected(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
        review_attempts=1, review_last_attempt_at=utcnow(),
    )
    review = AsyncMock(return_value={"success": True})
    p1, p2 = _submit_patches(review)
    with p1, p2:
        resp = await async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit",
            json={"submission_url": f"https://github.com/acme/other-{uuid.uuid4().hex[:8]}"}, headers=headers,
        )
    assert resp.status_code == 409, resp.text
    review.assert_not_awaited()


async def test_resubmit_is_allowed_once_a_review_has_failed(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
        review_attempts=3, review_last_attempt_at=utcnow(), review_failed_at=utcnow(),
    )
    review = AsyncMock(return_value={"success": False, "reason": "test"})
    p1, p2 = _submit_patches(review)
    with p1, p2:
        resp = await async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit",
            json={"submission_url": f"https://github.com/acme/other-{uuid.uuid4().hex[:8]}"}, headers=headers,
        )
        await _drain_background()
    assert resp.status_code == 200, resp.text
    await db_session.refresh(task)
    # a new submission starts a fresh attempt budget
    assert task.review_failed_at is None and task.review_attempts == 0


async def test_ai_outage_marks_review_failed_and_counts_the_attempt(db_session, two_teams_project):
    from app.services import team_project_task_review as module
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
    )
    snapshot = {"exists": True, "content_text": "### a.py\n```\nprint(1)\n```", "files_included": ["a.py"]}
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snapshot)), \
            patch.object(module, "call_chain", new=AsyncMock(side_effect=RuntimeError("all providers down"))):
        result = await module.review_task_submission(db_session, task.id)
    assert result["success"] is False
    await db_session.refresh(task)
    assert task.review_attempts == 1
    assert task.review_last_attempt_at is not None
    assert task.review_failed_at is not None
    assert task.status == TaskStatus.submitted and task.reviewed_at is None


async def test_failed_review_is_visible_to_the_student(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
        review_attempts=1, review_last_attempt_at=utcnow(), review_failed_at=utcnow(),
    )
    resp = await async_client.get(f"{BASE}/my", headers=headers)
    assert resp.status_code == 200, resp.text
    tasks = [t for e in resp.json() for t in e["my_team"]["tasks"] if t["id"] == task.id]
    assert tasks and tasks[0]["review_state"] == "failed"


async def test_student_can_retry_a_failed_review_but_not_too_often(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow() - timedelta(hours=1),
        submission_url="https://github.com/acme/repo",
        review_attempts=3, review_last_attempt_at=utcnow() - timedelta(minutes=10),
        review_failed_at=utcnow() - timedelta(minutes=10),
    )
    review = AsyncMock(return_value={"success": True})
    url = f"{BASE}/teams/{team.id}/tasks/{task.id}/retry-review"
    with patch("app.api.v1.endpoints.team_project.review_task_submission", new=review):
        first = await async_client.post(url, headers=headers)
        await _drain_background()
        assert first.status_code == 200, first.text
        assert first.json()["review_state"] == "checking"
        review.assert_awaited_once()

        # the background review "started" a new attempt just now
        await db_session.refresh(task)
        task.review_last_attempt_at = utcnow()
        task.review_failed_at = utcnow()
        await db_session.commit()
        second = await async_client.post(url, headers=headers)
    assert second.status_code == 429, second.text


async def test_retry_is_refused_while_a_review_is_running_or_for_someone_else(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
        review_attempts=1, review_last_attempt_at=utcnow(),
    )
    url = f"{BASE}/teams/{team.id}/tasks/{task.id}/retry-review"
    review = AsyncMock(return_value={"success": True})
    with patch("app.api.v1.endpoints.team_project.review_task_submission", new=review):
        running = await async_client.post(url, headers=headers)
        other = await async_client.post(url, headers=fx["teacher_headers"])
    assert running.status_code == 409, running.text
    assert other.status_code == 403, other.text
    review.assert_not_awaited()


async def _run_sweep(fake):
    from app import scheduler as scheduler_module
    with patch("app.services.team_project_task_review.review_task_submission", new=fake):
        await scheduler_module.job_retry_stuck_team_task_reviews()


async def test_sweep_stops_after_max_attempts(db_session, two_teams_project):
    from app.services.team_project_task_review import MAX_REVIEW_ATTEMPTS
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow() - timedelta(hours=5),
        submission_url="https://github.com/acme/repo",
        review_attempts=MAX_REVIEW_ATTEMPTS, review_last_attempt_at=utcnow() - timedelta(hours=4),
        review_failed_at=utcnow() - timedelta(hours=4),
    )
    seen = set()

    async def fake(db, task_id):
        seen.add(task_id)
        return {"success": False}

    await _run_sweep(fake)
    assert task.id not in seen


async def test_sweep_waits_between_attempts(db_session, two_teams_project):
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow() - timedelta(hours=2),
        submission_url="https://github.com/acme/repo",
        review_attempts=1, review_last_attempt_at=utcnow() - timedelta(minutes=5),
        review_failed_at=utcnow() - timedelta(minutes=5),
    )
    seen = set()

    async def fake(db, task_id):
        seen.add(task_id)
        return {"success": False}

    await _run_sweep(fake)
    assert task.id not in seen


async def test_sweep_retries_a_failed_review_under_the_limit(db_session, two_teams_project):
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow() - timedelta(hours=2),
        submission_url="https://github.com/acme/repo",
        review_attempts=1, review_last_attempt_at=utcnow() - timedelta(minutes=30),
        review_failed_at=utcnow() - timedelta(minutes=30),
    )
    seen = set()

    async def fake(db, task_id):
        seen.add(task_id)
        return {"success": False}

    await _run_sweep(fake)
    assert task.id in seen


async def _teacher_and_project_for(db_session, task) -> tuple[int, int]:
    team = (await db_session.execute(
        select(TeamProjectTeam).where(TeamProjectTeam.id == task.team_id))).scalar_one()
    tp = (await db_session.execute(
        select(TeamProject).where(TeamProject.id == team.team_project_id))).scalar_one()
    return tp.teacher_id, tp.id


async def test_last_failed_attempt_notifies_the_teacher_once(db_session, two_teams_project):
    from app.services import team_project_task_review as module
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow(),
        submission_url="https://github.com/acme/repo",
        review_attempts=module.MAX_REVIEW_ATTEMPTS - 1,
    )
    teacher_id, team_project_id = await _teacher_and_project_for(db_session, task)
    assert teacher_id

    async def count():
        return len((await db_session.execute(select(Notification).where(
            Notification.student_id == teacher_id,
            Notification.type == "team_task_review_failed",
            Notification.link == f"/teacher/team-projects/{team_project_id}",
            Notification.title == task.title,
        ))).scalars().all())

    before = await count()
    snapshot = {"exists": True, "content_text": "### a.py\n```\nprint(1)\n```", "files_included": ["a.py"]}
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snapshot)), \
            patch.object(module, "call_chain", new=AsyncMock(side_effect=RuntimeError("down"))):
        await module.review_task_submission(db_session, task.id)
        assert await count() == before + 1
        # a later manual retry that fails again does not spam the teacher
        await module.review_task_submission(db_session, task.id)
    assert await count() == before + 1


async def test_sweep_marks_a_lost_last_attempt_failed(db_session, two_teams_project):
    """The last attempt started but never finished (process restart): the
    sweep must not retry it again, but it must stop showing "checking"."""
    from app.services.team_project_task_review import MAX_REVIEW_ATTEMPTS
    fx = two_teams_project
    _, task, _ = await _team_with_task(
        db_session, fx, status=TaskStatus.submitted, submitted_at=utcnow() - timedelta(hours=5),
        submission_url="https://github.com/acme/repo",
        review_attempts=MAX_REVIEW_ATTEMPTS, review_last_attempt_at=utcnow() - timedelta(hours=2),
    )
    seen = set()

    async def fake(db, task_id):
        seen.add(task_id)
        return {"success": False}

    await _run_sweep(fake)
    assert task.id not in seen
    await db_session.refresh(task)
    assert task.review_failed_at is not None
