"""Team-project review items 7 and 9 (2026-12-07 review):

7. a GitHub repo already handed in by a student outside this team is refused;
   a ZIP reference must be one the upload endpoint produced and not belong
   to another submission.
9. reminder date in Tashkent time; finalize takes only a GitHub repo URL;
   replaced / deleted task ZIPs are removed from disk; URL fields capped at
   255 characters (the DB column size).
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.api.v1.endpoints.projects import PROJECTS_UPLOAD_DIR
from app.models.project import Project
from app.models.team_project import TaskStatus, TeamProjectMember, TeamStatus
from tests.test_team_project_endpoints import BASE, _plain_task, two_teams_project  # noqa: F401


async def _member_task(db_session, fx, team_index, member_index=0, **kw):
    team = fx["teams"][team_index]
    members = (await db_session.execute(
        select(TeamProjectMember).where(TeamProjectMember.team_id == team.id)
        .order_by(TeamProjectMember.student_id)
    )).scalars().all()
    member = members[member_index]
    team.status = TeamStatus.working
    task = _plain_task(team.id, member.student_id, kw.pop("status", TaskStatus.assigned))
    for k, v in kw.items():
        setattr(task, k, v)
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)
    username = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == member.student_id)
    return team, task, fx["student_headers"][username]


def _no_network():
    return (
        patch("app.api.v1.endpoints.team_project.review_task_submission",
              new=AsyncMock(return_value={"success": False, "reason": "test"})),
        patch("app.api.v1.endpoints.team_project.github_repo_is_missing", new=AsyncMock(return_value=False)),
    )


async def _submit(async_client, team, task, headers, **body):
    p1, p2 = _no_network()
    with p1, p2:
        return await async_client.post(
            f"{BASE}/teams/{team.id}/tasks/{task.id}/submit", json=body, headers=headers)


# ── 7. duplicate / foreign submissions ──────────────────────────────────────

async def test_repo_already_submitted_by_another_team_is_refused(async_client, db_session, two_teams_project):
    fx = two_teams_project
    repo = f"https://github.com/acme/dup-{uuid.uuid4().hex[:6]}"
    team_b, task_b, headers_b = await _member_task(db_session, fx, 1)
    assert (await _submit(async_client, team_b, task_b, headers_b, submission_url=repo)).status_code == 200

    team_a, task_a, headers_a = await _member_task(db_session, fx, 0)
    # same repo, written differently (case, .git, trailing slash, branch path)
    variant = repo.replace("acme", "ACME") + ".git/"
    resp = await _submit(async_client, team_a, task_a, headers_a, submission_url=variant)
    assert resp.status_code == 400, resp.text
    resp = await _submit(async_client, team_a, task_a, headers_a, submission_url=repo + "/tree/main")
    assert resp.status_code == 400, resp.text


async def test_teammates_may_share_one_repo(async_client, db_session, two_teams_project):
    fx = two_teams_project
    repo = f"https://github.com/acme/mono-{uuid.uuid4().hex[:6]}"
    team, t1, h1 = await _member_task(db_session, fx, 0, member_index=0)
    _, t2, h2 = await _member_task(db_session, fx, 0, member_index=1)
    assert (await _submit(async_client, team, t1, h1, submission_url=repo)).status_code == 200
    assert (await _submit(async_client, team, t2, h2, submission_url=repo)).status_code == 200


async def test_repo_of_another_students_project_is_refused(async_client, db_session, two_teams_project):
    fx = two_teams_project
    repo = f"https://github.com/acme/proj-{uuid.uuid4().hex[:6]}"
    team_b = fx["teams"][1]
    member_b = (await db_session.execute(
        select(TeamProjectMember).where(TeamProjectMember.team_id == team_b.id))).scalars().first()
    db_session.add(Project(student_id=member_b.student_id, title="P", description="D", difficulty_level="Beginner", github_url=repo))
    await db_session.commit()

    team_a, task_a, headers_a = await _member_task(db_session, fx, 0)
    resp = await _submit(async_client, team_a, task_a, headers_a, submission_url=repo)
    assert resp.status_code == 400, resp.text


async def test_own_old_repo_can_be_reused(async_client, db_session, two_teams_project):
    """A student's own earlier project repo is not someone else's work."""
    fx = two_teams_project
    repo = f"https://github.com/acme/mine-{uuid.uuid4().hex[:6]}"
    team_a, task_a, headers_a = await _member_task(db_session, fx, 0)
    db_session.add(Project(student_id=task_a.assigned_student_id, title="P", description="D", difficulty_level="Beginner", github_url=repo))
    await db_session.commit()
    assert (await _submit(async_client, team_a, task_a, headers_a, submission_url=repo)).status_code == 200


async def test_zip_reference_must_come_from_the_upload_endpoint(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, task, headers = await _member_task(db_session, fx, 0)
    for bad in ("/etc/passwd", "https://evil.example/x.zip", "/uploads/projects/../../x.zip"):
        resp = await _submit(async_client, team, task, headers, submission_files=bad)
        assert resp.status_code == 400, (bad, resp.text)


async def test_zip_of_another_submission_is_refused(async_client, db_session, two_teams_project):
    fx = two_teams_project
    ref = f"/uploads/projects/{uuid.uuid4()}.zip"
    await _member_task(db_session, fx, 1, status=TaskStatus.submitted, submission_files=ref)
    team, task, headers = await _member_task(db_session, fx, 0)
    resp = await _submit(async_client, team, task, headers, submission_files=ref)
    assert resp.status_code == 400, resp.text


# ── 9. small fixes ──────────────────────────────────────────────────────────

def test_reminder_date_is_in_tashkent_time():
    from app.services.team_project_deadline_reminders import message
    # 20:00 UTC on the 9th is already the 10th in Tashkent (UTC+5)
    deadline = datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)
    _, body = message("Login", 1, deadline)
    assert "10.12.2026" in body and "09.12.2026" not in body


async def test_finalize_refuses_a_non_github_url(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team = fx["teams"][0]
    members = (await db_session.execute(
        select(TeamProjectMember).where(TeamProjectMember.team_id == team.id))).scalars().all()
    team.status = TeamStatus.working
    team.lead_student_id = members[0].student_id
    db_session.add(_plain_task(team.id, members[0].student_id, TaskStatus.approved))
    await db_session.commit()
    username = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == members[0].student_id)
    with patch("app.api.v1.endpoints.team_project.github_repo_is_missing", new=AsyncMock(return_value=False)):
        resp = await async_client.post(
            f"{BASE}/teams/{team.id}/finalize",
            json={"github_url": "https://gitlab.com/acme/final"},
            headers=fx["student_headers"][username],
        )
    assert resp.status_code == 400, resp.text
    assert "github.com" in resp.text


def test_url_fields_are_capped_at_the_column_size():
    from app.schemas.team_project import FinalizeBody, TaskSubmitBody
    long_url = "https://github.com/acme/" + "x" * 300
    with pytest.raises(ValidationError):
        TaskSubmitBody(submission_url=long_url)
    with pytest.raises(ValidationError):
        FinalizeBody(github_url=long_url)
    with pytest.raises(ValidationError):
        FinalizeBody(live_demo_url=long_url)


def _fake_zip_file() -> str:
    name = f"{uuid.uuid4()}.zip"
    (PROJECTS_UPLOAD_DIR / name).write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    return f"/uploads/projects/{name}"


def _exists(ref: str) -> bool:
    return (PROJECTS_UPLOAD_DIR / ref.rsplit("/", 1)[-1]).exists()


async def test_resubmitting_replaces_and_removes_the_old_zip(async_client, db_session, two_teams_project):
    fx = two_teams_project
    old_ref = _fake_zip_file()
    team, task, headers = await _member_task(
        db_session, fx, 0, status=TaskStatus.changes_requested, submission_files=old_ref)
    new_ref = _fake_zip_file()
    resp = await _submit(async_client, team, task, headers, submission_files=new_ref)
    assert resp.status_code == 200, resp.text
    assert not _exists(old_ref)
    assert _exists(new_ref)


async def test_deleting_a_task_removes_its_zip(async_client, db_session, two_teams_project):
    fx = two_teams_project
    ref = _fake_zip_file()
    team, task, _ = await _member_task(db_session, fx, 0, status=TaskStatus.submitted, submission_files=ref)
    resp = await async_client.delete(f"{BASE}/teams/{team.id}/tasks/{task.id}", headers=fx["teacher_headers"])
    assert resp.status_code == 204, resp.text
    assert not _exists(ref)


async def test_a_zip_still_used_elsewhere_is_kept(async_client, db_session, two_teams_project):
    fx = two_teams_project
    ref = _fake_zip_file()
    team, task, _ = await _member_task(db_session, fx, 0, status=TaskStatus.submitted, submission_files=ref)
    db_session.add(Project(student_id=task.assigned_student_id, title="P", description="D", difficulty_level="Beginner", project_files=ref))
    await db_session.commit()
    resp = await async_client.delete(f"{BASE}/teams/{team.id}/tasks/{task.id}", headers=fx["teacher_headers"])
    assert resp.status_code == 204, resp.text
    assert _exists(ref)
