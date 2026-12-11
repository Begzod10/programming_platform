"""PR 4, Task 4.3: the git check runs by itself when a team submits its final, and the roadmap warns
about teammates without a GitHub login (they cannot approve a PR)."""
import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.fullstack import FullStackGitCheck
from app.models.team_project import TaskStatus
from app.models.user import Student
from app.services import fullstack_certificate as fc
from app.services import github_workflow_check as gwc
from tests.fullstack_helpers import make_team
from tests.test_fullstack_git_workflow import _pr, _setup, _user
from tests.test_team_project_endpoints import BASE, _team_with_task, two_teams_project  # noqa: F401


async def test_finalize_schedules_git_check(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _task, _ = await _team_with_task(db_session, fx, status=TaskStatus.approved)
    lead = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == team.lead_student_id)
    job = AsyncMock()
    ai_down = AsyncMock(return_value={"success": False, "http_status": 503, "reason": "AI o'chiq"})
    with patch("app.api.v1.endpoints.team_project.refresh_git_checks_for_team", new=job), \
            patch("app.services.ai_review_service.run_ai_review_for_project", new=ai_down):
        r = await async_client.post(
            f"{BASE}/teams/{team.id}/finalize",
            json={"github_url": f"https://github.com/acme/final-{uuid.uuid4().hex[:8]}"},
            headers=fx["student_headers"][lead],
        )
    assert r.status_code == 200, r.text
    job.assert_called_once_with(team.id)


async def test_refused_finalize_schedules_nothing(async_client, db_session, two_teams_project):
    fx = two_teams_project
    team, _task, _ = await _team_with_task(db_session, fx, status=TaskStatus.submitted)
    lead = next(u for sid, u in zip(fx["student_ids"], fx["student_usernames"]) if sid == team.lead_student_id)
    job = AsyncMock()
    with patch("app.api.v1.endpoints.team_project.refresh_git_checks_for_team", new=job):
        r = await async_client.post(
            f"{BASE}/teams/{team.id}/finalize",
            json={"github_url": "https://github.com/acme/x"}, headers=fx["student_headers"][lead])
    assert r.status_code == 400
    job.assert_not_called()


async def test_team_job_checks_every_member_with_a_login_and_survives_errors(async_client, db_session):
    s, _h, mate, nologin, t, tag = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s, mate, nologin], lead_id=s, tasks=[])
    team_id = team.id
    # s fails (GitHub down), mate still gets checked; nologin is never asked about
    check = AsyncMock(side_effect=[RuntimeError("boom"), {"error": None, "prs": [_pr(1)]}])
    with patch.object(gwc, "check_repo_prs", new=check):
        await fc.refresh_git_checks_for_team(team_id)
    assert check.await_count == 2
    assert check.await_args_list[1].args[1] == f"mate{tag}"
    db_session.expire_all()
    rows = (await db_session.execute(
        select(FullStackGitCheck.student_id).where(FullStackGitCheck.team_id == team_id))).scalars().all()
    assert rows == [mate]


async def test_team_job_never_raises(async_client, db_session):
    with patch("app.db.database.AsyncSessionLocal", side_effect=RuntimeError("db down")):
        await fc.refresh_git_checks_for_team(123456)
    await fc.refresh_git_checks_for_team(987654321)     # unknown team: nothing to do


async def test_roadmap_lists_teammates_without_github(async_client, db_session):
    """A team is listed only when NO teammate has a login: then nobody can approve the student's PRs."""
    s, h, mate, nologin, t, _ = await _setup(async_client, db_session)
    nologin2, _ = await _user(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s, nologin, nologin2], lead_id=s, tasks=[])
    await make_team(db_session, teacher_id=t, students=[s, mate, nologin], lead_id=s, tasks=[])  # mate can approve
    names = []
    for sid in (nologin, nologin2):
        row = (await db_session.execute(select(Student).where(Student.id == sid))).scalar_one()
        names.append(row.full_name or row.username)
    body = (await async_client.get("/api/v1/fullstack/me", headers=h)).json()
    assert body["teammates_without_github"] == [{"project_title": team.project_title, "names": names}]


async def test_one_teammate_with_a_login_is_enough(async_client, db_session):
    s, h, mate, nologin, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate, nologin], lead_id=s, tasks=[])
    body = (await async_client.get("/api/v1/fullstack/me", headers=h)).json()
    assert body["teammates_without_github"] == []


async def test_teammates_without_github_skips_the_student_self(async_client, db_session):
    s, h = await _user(async_client, db_session)                  # the student has no login
    mate, _ = await _user(async_client, db_session, login=f"m{uuid.uuid4().hex[:6]}")
    t, _ = await _user(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    body = (await async_client.get("/api/v1/fullstack/me", headers=h)).json()
    assert body["teammates_without_github"] == []


# ── fix round 1 ──────────────────────────────────────────────────────────────

async def test_a_github_error_never_lowers_the_cached_result(async_client, db_session):
    s, h, mate, _, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    me = (await db_session.execute(select(Student).where(Student.id == s))).scalar_one()
    with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value={"error": None, "prs": [_pr(1), _pr(2)]})):
        await fc.refresh_git_checks(db_session, me)
    assert _req(await fc.compute_requirements(db_session, s))["done"] is True
    # GitHub answers 403 (rate limit), then a fetch breaks halfway with one PR read
    for answer in ({"error": "GitHub javob bermadi (403)", "prs": []},
                   {"error": "GitHub bilan bog'lanib bo'lmadi", "prs": [_pr(2)]}):
        with patch.object(gwc, "check_repo_prs", new=AsyncMock(return_value=answer)):
            out = await fc.refresh_git_checks(db_session, me)
        assert out[0]["error"] == answer["error"]
        req = _req(await fc.compute_requirements(db_session, s))
        assert req["done"] is True and req["progress"] == "2/2"


async def test_refresh_only_one_team(async_client, db_session):
    s, h, mate, _, t, _ = await _setup(async_client, db_session)
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    two = await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, tasks=[])
    me = (await db_session.execute(select(Student).where(Student.id == s))).scalar_one()
    check = AsyncMock(return_value={"error": None, "prs": []})
    with patch.object(gwc, "check_repo_prs", new=check):
        out = await fc.refresh_git_checks(db_session, me, only_team_id=two.id)
    assert check.await_count == 1 and [o["team_id"] for o in out] == [two.id]
    with patch.object(gwc, "check_repo_prs", new=check):
        assert len(await fc.refresh_git_checks(db_session, me)) == 2      # the manual button: every team


async def test_team_job_refreshes_only_the_finalized_team_and_commits_per_member(async_client, db_session):
    s, _h, mate, nologin, t, _ = await _setup(async_client, db_session)
    team = await make_team(db_session, teacher_id=t, students=[s, mate, nologin], lead_id=s, tasks=[])
    team_id = team.id
    calls = []

    async def fake(db, student, only_team_id=None):
        calls.append((student.id, only_team_id, db.in_transaction()))   # no commit of its own

    with patch.object(fc, "refresh_git_checks", new=fake):
        await fc.refresh_git_checks_for_team(team_id)
    assert calls == [(s, team_id, False), (mate, team_id, False)]


def _req(reqs):
    return next(r for r in reqs if r["key"] == "git_workflow")
