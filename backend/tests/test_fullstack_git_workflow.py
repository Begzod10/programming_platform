"""Full Stack "Git workflow" requirement: cached GitHub PR/review checks per team."""
import json
import uuid
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.fullstack import FullStackGitCheck
from app.models.team_project import TeamStatus
from app.models.user import Student
from app.services import fullstack_certificate as fc
from app.services import github_workflow_check as gwc
from app.utils.datetime_utils import utcnow
from tests.fullstack_helpers import make_team

URL = "/api/v1/fullstack/git-check"


async def _user(async_client, db, login=None):
    username = f"gw_{uuid.uuid4().hex[:8]}"
    reg = await async_client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "pass12345"})
    sid = reg.json()["user"]["id"]
    if login:
        row = (await db.execute(select(Student).where(Student.id == sid))).scalar_one()
        row.github_username = login
        await db.commit()
    return sid, {"Authorization": f"Bearer {reg.json()['access_token']}"}


def _pr(n):
    return {"number": n, "title": f"PR {n}", "url": f"https://github.com/x/y/pull/{n}",
            "merged_at": "2026-12-01T10:00:00Z", "approved_by": "mate"}


def _req(reqs):
    return next(r for r in reqs if r["key"] == "git_workflow")


async def _setup(async_client, db):
    tag = uuid.uuid4().hex[:6]
    s, h = await _user(async_client, db, login=f"me{tag}")
    mate, _ = await _user(async_client, db, login=f"mate{tag}")
    nologin, _ = await _user(async_client, db)
    t, _ = await _user(async_client, db)
    return s, h, mate, nologin, t, tag


async def test_check_needs_a_github_login(async_client, db_session):
    _, h = await _user(async_client, db_session)
    r = await async_client.post(URL, headers=h)
    assert r.status_code == 400


async def test_check_caches_results_and_requirement_counts_two_prs(async_client, db_session):
    s, h, mate, nologin, t, tag = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate, nologin], lead_id=s, tasks=[])
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=mate, tasks=[])

    check = AsyncMock(side_effect=[{"error": None, "prs": [_pr(1)]}, {"error": None, "prs": [_pr(2)]}])
    with patch.object(gwc, "check_repo_prs", new=check):
        r = await async_client.post(URL, headers=h)
    assert r.status_code == 200, r.text
    assert check.await_count == 2
    args = check.await_args_list[0].args
    assert args[0] == "https://github.com/x/y" and args[1] == f"me{tag}" and args[2] == [f"mate{tag}"]
    assert len(r.json()["teams"]) == 2

    req = _req(await fc.compute_requirements(db_session, s))
    assert req["locked"] is False and req["done"] is True and req["progress"] == "2/2"
    assert {e["github_url"] for e in req["evidence"]} == {"https://github.com/x/y/pull/1", "https://github.com/x/y/pull/2"}


async def test_one_pr_is_not_enough_and_unfinished_teams_are_skipped(async_client, db_session):
    s, h, mate, _, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    # final not submitted yet (still integrating): skipped
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[],
                    team_status=TeamStatus.integrating)
    check = AsyncMock(return_value={"error": None, "prs": [_pr(1)]})
    with patch.object(gwc, "check_repo_prs", new=check):
        await async_client.post(URL, headers=h)
    assert check.await_count == 1
    req = _req(await fc.compute_requirements(db_session, s))
    assert req["done"] is False and req["progress"] == "1/2"


async def test_git_check_includes_submitted_rejected_final(async_client, db_session):
    """The git source follows the submitted-final rule: a submitted final counts, accepted or not."""
    s, h, mate, _, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[],
                    team_status=TeamStatus.submitted, final_status="Rejected")
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=mate, tasks=[],
                    team_status=TeamStatus.reviewed, final_status="Rejected")
    assert len(await fc.qualifying_teams(db_session, s)) == 2
    check = AsyncMock(side_effect=[{"error": None, "prs": [_pr(1)]}, {"error": None, "prs": [_pr(2)]}])
    with patch.object(gwc, "check_repo_prs", new=check):
        await async_client.post(URL, headers=h)
    assert check.await_count == 2
    req = _req(await fc.compute_requirements(db_session, s))
    assert req["done"] is True and req["progress"] == "2/2"


async def test_second_check_within_ten_minutes_is_refused(async_client, db_session):
    s, h, mate, _, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value={"error": None, "prs": []})):
        assert (await async_client.post(URL, headers=h)).status_code == 200
        r = await async_client.post(URL, headers=h)
    assert r.status_code == 429

    row = (await db_session.execute(select(FullStackGitCheck).where(FullStackGitCheck.student_id == s))).scalar_one()
    row.checked_at = utcnow() - timedelta(minutes=11)
    await db_session.commit()
    with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value={"error": None, "prs": []})):
        assert (await async_client.post(URL, headers=h)).status_code == 200


async def test_results_for_an_old_login_do_not_count_and_a_new_login_clears_them(async_client, db_session):
    s, h, mate, _, t, tag = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value={"error": None, "prs": [_pr(1)]})):
        await async_client.post(URL, headers=h)
    assert _req(await fc.compute_requirements(db_session, s))["done"] is True

    row = (await db_session.execute(select(Student).where(Student.id == s))).scalar_one()
    row.github_username = f"other{tag}"                 # changed behind the API's back
    await db_session.commit()
    assert _req(await fc.compute_requirements(db_session, s))["done"] is False

    with patch.object(gwc, "github_user_exists", new=AsyncMock(return_value=True)):
        r = await async_client.put("/api/v1/student/me", json={"github_username": f"third{tag}"}, headers=h)
    assert r.status_code == 200
    left = (await db_session.execute(select(FullStackGitCheck).where(FullStackGitCheck.student_id == s))).all()
    assert left == []


async def test_me_shows_login_and_last_check(async_client, db_session):
    s, h, mate, _, t, tag = await _setup(async_client, db_session)
    body = (await async_client.get("/api/v1/fullstack/me", headers=h)).json()
    assert body["github_username"] == f"me{tag}" and body["git_checked_at"] is None
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value={"error": "Repo yopiq", "prs": []})):
        r = await async_client.post(URL, headers=h)
    assert r.json()["teams"][0]["error"] == "Repo yopiq"
    body = (await async_client.get("/api/v1/fullstack/me", headers=h)).json()
    assert body["git_checked_at"] is not None


async def test_cached_result_json_is_tolerated_when_broken(async_client, db_session):
    s, h, mate, _, t, tag = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    db_session.add(FullStackGitCheck(student_id=s, team_id=team.id, result_json="{bad", checked_at=utcnow()))
    await db_session.commit()
    assert _req(await fc.compute_requirements(db_session, s))["progress"] == "0/2"
    json.dumps(await fc.compute_requirements(db_session, s))
