"""A team lead can hand in the team's final as a ZIP instead of a GitHub URL
(most new teams are HTML/CSS beginners without repos). The ZIP final goes
through the same Project AI review ZIP projects use, and never earns the
Full Stack "Git workflow" credit (there is no repo to read PRs from)."""
import io
import uuid
import zipfile
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.project import Project
from app.models.team_project import TaskStatus, TeamProjectMember, TeamStatus
from tests.test_team_project_endpoints import (  # noqa: F401
    BASE, _team_with_task, two_teams_project,
)

MOD = "app.api.v1.endpoints.team_project"


def _lead_headers(fx, team):
    username = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == team.lead_student_id)
    return fx["student_headers"][username]


async def _non_lead_headers(db_session, fx, team):
    ids = (await db_session.execute(
        select(TeamProjectMember.student_id).where(TeamProjectMember.team_id == team.id)
    )).scalars().all()
    other = next(i for i in ids if i != team.lead_student_id)
    username = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == other)
    return fx["student_headers"][username]


def _zip(files=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in (files or {"index.html": "<html><body>Salom</body></html>",
                                     "style.css": "body{color:red}"}).items():
            zf.writestr(name, body)
    return buf.getvalue()


@pytest.fixture
def upload_dir(tmp_path):
    with patch(f"{MOD}.PROJECTS_UPLOAD_DIR", tmp_path):
        yield tmp_path


@pytest.fixture
def ai_ok():
    async def fake_review(db, project, raise_on_error=False):
        project.status = "Approved"
        project.grade = "A"
        from app.utils.datetime_utils import utcnow
        project.reviewed_at = utcnow()
        await db.commit()
        return {"success": True, "grade": "A", "new_points": 0, "provider": "mock"}
    mock = AsyncMock(side_effect=fake_review)
    with patch("app.services.ai_review_service.run_ai_review_for_project", new=mock):
        yield mock


@pytest.fixture
def git_job():
    job = AsyncMock()
    with patch(f"{MOD}.refresh_git_checks_for_team", new=job):
        yield job


async def _upload(async_client, team, headers, content=None, ctype="application/zip"):
    return await async_client.post(
        f"{BASE}/teams/{team.id}/final-zip",
        files={"file": ("final.zip", content if content is not None else _zip(), ctype)},
        headers=headers,
    )


def _msg(resp):
    return resp.json()["error"]["message"]


# ── upload ──────────────────────────────────────────────────────────────────
async def test_lead_uploads_final_zip_and_gets_a_ref(async_client, db_session, two_teams_project, upload_dir):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    r = await _upload(async_client, team, _lead_headers(fx, team))
    assert r.status_code == 200, r.text
    ref = r.json()["project_files"]
    assert ref.startswith("/uploads/projects/") and ref.endswith(".zip")
    assert (upload_dir / ref.rsplit("/", 1)[-1]).exists()


async def test_non_lead_cannot_upload_final_zip(async_client, db_session, two_teams_project, upload_dir):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    r = await _upload(async_client, team, await _non_lead_headers(db_session, fx, team))
    assert r.status_code == 403, r.text
    assert list(upload_dir.iterdir()) == []


@pytest.mark.parametrize("content,ctype", [
    (b"", "application/zip"),
    (b"not a zip", "application/zip"),
    (_zip({"index.html": "<html></html>"}), "text/plain"),
    (_zip({"photo.png": "\x89PNG"}), "application/zip"),
    (_zip({"notes.txt": "hello"}), "application/zip"),
], ids=["empty", "not-zip", "wrong-type", "no-code", "plain-text"])
async def test_final_zip_upload_validates_like_task_upload(
        async_client, db_session, two_teams_project, upload_dir, content, ctype):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    r = await _upload(async_client, team, _lead_headers(fx, team), content=content, ctype=ctype)
    assert r.status_code == 400, r.text
    assert list(upload_dir.iterdir()) == []


async def test_final_zip_over_15mb_is_rejected(async_client, db_session, two_teams_project, upload_dir):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    with patch(f"{MOD}.ZIP_MAX_BYTES", 10):
        r = await _upload(async_client, team, _lead_headers(fx, team))
    assert r.status_code == 400, r.text
    assert "15MB" in _msg(r)


# ── finalize with a ZIP ─────────────────────────────────────────────────────
async def test_zip_finalize_happy_path(async_client, db_session, two_teams_project, upload_dir, ai_ok, git_job):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    headers = _lead_headers(fx, team)
    ref = (await _upload(async_client, team, headers)).json()["project_files"]
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize",
                                json={"project_files": ref}, headers=headers)
    assert r.status_code == 200, r.text
    await db_session.refresh(team)
    assert team.status in (TeamStatus.submitted, TeamStatus.reviewed)
    project = (await db_session.execute(select(Project).where(Project.id == team.final_project_id))).scalar_one()
    assert project.project_files == ref
    assert project.github_url is None
    ai_ok.assert_awaited_once()
    # No repo → no Full Stack "Git workflow" credit from this final.
    git_job.assert_not_called()


async def test_zip_finalize_non_lead_is_403(async_client, db_session, two_teams_project, upload_dir, ai_ok, git_job):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    ref = (await _upload(async_client, team, _lead_headers(fx, team))).json()["project_files"]
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref},
                                headers=await _non_lead_headers(db_session, fx, team))
    assert r.status_code == 403, r.text
    ai_ok.assert_not_awaited()


async def test_zip_finalize_needs_all_tasks_approved(async_client, db_session, two_teams_project, upload_dir, ai_ok):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.submitted)
    headers = _lead_headers(fx, team)
    ref = "/uploads/projects/" + str(uuid.uuid4()) + ".zip"
    (upload_dir / ref.rsplit("/", 1)[-1]).write_bytes(_zip())
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref}, headers=headers)
    assert r.status_code == 400, r.text
    assert _msg(r) == "Barcha vazifalar tasdiqlanmagan"
    ai_ok.assert_not_awaited()


@pytest.mark.parametrize("ref", [
    "/uploads/projects/../../etc/passwd",
    "https://evil.example/x.zip",
    "/uploads/projects/not-a-uuid.zip",
])
async def test_zip_finalize_rejects_bad_ref(async_client, db_session, two_teams_project, upload_dir, ai_ok, ref):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref},
                                headers=_lead_headers(fx, team))
    assert r.status_code == 400, r.text
    ai_ok.assert_not_awaited()


async def test_zip_finalize_rejects_ref_with_no_uploaded_file(
        async_client, db_session, two_teams_project, upload_dir, ai_ok):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    ref = "/uploads/projects/" + str(uuid.uuid4()) + ".zip"   # well-formed, never uploaded
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref},
                                headers=_lead_headers(fx, team))
    assert r.status_code == 400, r.text
    ai_ok.assert_not_awaited()


async def test_zip_finalize_rejects_ref_used_by_a_task(async_client, db_session, two_teams_project, upload_dir, ai_ok):
    fx = two_teams_project
    ref = "/uploads/projects/" + str(uuid.uuid4()) + ".zip"
    (upload_dir / ref.rsplit("/", 1)[-1]).write_bytes(_zip())
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved, submission_files=ref)
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref},
                                headers=_lead_headers(fx, team))
    assert r.status_code == 400, r.text
    ai_ok.assert_not_awaited()


async def test_zip_finalize_rejects_ref_used_by_another_project(
        async_client, db_session, two_teams_project, upload_dir, ai_ok):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    ref = "/uploads/projects/" + str(uuid.uuid4()) + ".zip"
    (upload_dir / ref.rsplit("/", 1)[-1]).write_bytes(_zip())
    db_session.add(Project(student_id=fx["student_ids"][-1], title="Boshqa", description="x",
                           project_files=ref, difficulty_level="Beginner", status="Submitted"))
    await db_session.commit()
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"project_files": ref},
                                headers=_lead_headers(fx, team))
    assert r.status_code == 400, r.text
    ai_ok.assert_not_awaited()


@pytest.mark.parametrize("body", [
    {},
    {"github_url": "https://github.com/acme/final", "project_files": "PLACEHOLDER"},
])
async def test_finalize_needs_exactly_one_of_url_or_zip(
        async_client, db_session, two_teams_project, upload_dir, ai_ok, body):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    if "project_files" in body:
        ref = "/uploads/projects/" + str(uuid.uuid4()) + ".zip"
        (upload_dir / ref.rsplit("/", 1)[-1]).write_bytes(_zip())
        body = {**body, "project_files": ref}
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json=body, headers=_lead_headers(fx, team))
    assert r.status_code == 400, r.text
    ai_ok.assert_not_awaited()
    await db_session.refresh(team)
    assert team.final_project_id is None


async def test_github_finalize_still_works_and_schedules_git_check(
        async_client, db_session, two_teams_project, ai_ok, git_job):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    url = f"https://github.com/acme/final-{uuid.uuid4().hex[:8]}"
    r = await async_client.post(f"{BASE}/teams/{team.id}/finalize", json={"github_url": url},
                                headers=_lead_headers(fx, team))
    assert r.status_code == 200, r.text
    await db_session.refresh(team)
    project = (await db_session.execute(select(Project).where(Project.id == team.final_project_id))).scalar_one()
    assert project.github_url == url and project.project_files is None
    git_job.assert_called_once_with(team.id)


async def test_rejected_zip_final_can_be_replaced_and_old_zip_is_removed(
        async_client, db_session, two_teams_project, upload_dir, git_job):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    headers = _lead_headers(fx, team)

    async def reject(db, project, raise_on_error=False):
        from app.utils.datetime_utils import utcnow
        project.status = "Rejected"
        project.grade = "D"
        project.reviewed_at = utcnow()
        await db.commit()
        return {"success": True, "grade": "D", "new_points": 0, "provider": "mock"}

    with patch("app.services.ai_review_service.run_ai_review_for_project", new=AsyncMock(side_effect=reject)):
        old = (await _upload(async_client, team, headers)).json()["project_files"]
        assert (await async_client.post(f"{BASE}/teams/{team.id}/finalize",
                                        json={"project_files": old}, headers=headers)).status_code == 200
        new = (await _upload(async_client, team, headers)).json()["project_files"]
        r = await async_client.post(f"{BASE}/teams/{team.id}/finalize",
                                    json={"project_files": new}, headers=headers)
    assert r.status_code == 200, r.text
    files = (await db_session.execute(
        select(Project.project_files).where(Project.student_id == team.lead_student_id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    assert files == [new]
    assert not (upload_dir / old.rsplit("/", 1)[-1]).exists()
    assert (upload_dir / new.rsplit("/", 1)[-1]).exists()
    git_job.assert_not_called()


async def test_finalized_team_cannot_upload_another_final_zip(
        async_client, db_session, two_teams_project, upload_dir, ai_ok, git_job):
    fx = two_teams_project
    team, _, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    headers = _lead_headers(fx, team)
    ref = (await _upload(async_client, team, headers)).json()["project_files"]
    assert (await async_client.post(f"{BASE}/teams/{team.id}/finalize",
                                    json={"project_files": ref}, headers=headers)).status_code == 200
    r = await _upload(async_client, team, headers)
    assert r.status_code == 409, r.text
