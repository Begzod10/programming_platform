"""PR 2: a student's own approved Advanced 85+ task counts once the team is "closed" — the final was
submitted (accepted or not), the team deadline passed, or the teacher closed the team («Jamoani yopish»)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.team_project import TaskStatus, TeamStatus
from app.services import fullstack_capstone as fcap
from app.services import fullstack_certificate as fc
from app.utils.datetime_utils import utcnow
from tests.fullstack_helpers import make_student, make_team


def _req(reqs, key):
    return next(r for r in reqs if r["key"] == key)


def _task(sid, area="javascript", **kw):
    d = dict(student_id=sid, level="Advanced", ai_score=90, status=TaskStatus.approved, skill_area=area, files=None)
    d.update(kw)
    return d


async def _setup(async_client):
    return await make_student(async_client, "fstc_s"), await make_student(async_client, "fstc_t")


async def _frontend(db, sid):
    return _req(await fc.compute_requirements(db, sid), "frontend")


# ---- pure helpers -------------------------------------------------------------------------------

def test_team_deadline_is_latest_task_deadline_else_start_plus_days():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    team = SimpleNamespace(plan_generated_at=start, created_at=start - timedelta(days=5))
    late = start + timedelta(days=3)
    assert fc.team_deadline(team, [start + timedelta(days=1), late], 14) == late
    assert fc.team_deadline(team, [], 14) == start + timedelta(days=14)
    team.plan_generated_at = None
    assert fc.team_deadline(team, [], 14) == start + timedelta(days=9)


def test_is_team_closed_mixes_naive_and_aware_datetimes():
    now = utcnow()
    open_team = SimpleNamespace(status=TeamStatus.working, closed_at=None)
    naive_past = (now - timedelta(hours=1)).replace(tzinfo=None)  # what SQLite returns
    assert fc.is_team_closed(open_team, naive_past, now) is True
    assert fc.is_team_closed(open_team, now + timedelta(hours=1), now) is False
    assert fc.is_team_closed(open_team, None, now) is False
    assert fc.is_team_closed(SimpleNamespace(status=TeamStatus.submitted, closed_at=None), None, now) is True
    assert fc.is_team_closed(SimpleNamespace(status=TeamStatus.working, closed_at=now), None, now) is True


# ---- _qualifying --------------------------------------------------------------------------------

async def test_task_counts_when_final_submitted_but_rejected(async_client, db_session):
    s, t = await _setup(async_client)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.submitted, final_status="Rejected", tasks=[_task(s)])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.reviewed, final_status="Rejected", tasks=[_task(s)])
    r = await _frontend(db_session, s)
    assert r["done"] is True and r["progress"] == "2/2"
    assert all(e["grade"] == "A" and e["github_url"] for e in r["evidence"])


async def test_task_counts_after_deadline_without_final(async_client, db_session):
    s, t = await _setup(async_client)
    past = utcnow() - timedelta(days=1)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, tasks=[_task(s, deadline_at=past)])
    r = await _frontend(db_session, s)
    assert r["progress"] == "1/2"
    assert r["evidence"][0]["grade"] is None and r["evidence"][0]["github_url"] is None


async def test_task_counts_after_default_deadline_from_deadline_days(async_client, db_session):
    s, t = await _setup(async_client)
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                           final_status=None, deadline_days=3, tasks=[_task(s)])
    team.plan_generated_at = utcnow() - timedelta(days=4)
    await db_session.commit()
    assert (await _frontend(db_session, s))["progress"] == "1/2"


async def test_task_counts_when_teacher_closed(async_client, db_session):
    s, t = await _setup(async_client)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, closed_at=utcnow(), tasks=[_task(s, deadline_at=utcnow() + timedelta(days=5))])
    assert (await _frontend(db_session, s))["progress"] == "1/2"


async def test_task_not_counted_while_team_open(async_client, db_session):
    s, t = await _setup(async_client)
    future = utcnow() + timedelta(days=5)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, tasks=[_task(s, deadline_at=future)])
    # integrating team with no task deadlines, fresh start -> deadline_days not passed yet
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.integrating,
                    final_status=None, tasks=[_task(s)])
    assert (await _frontend(db_session, s))["progress"] == "0/2"


async def test_closed_team_still_needs_own_approved_advanced_85(async_client, db_session):
    s, t = await _setup(async_client)
    mate = await make_student(async_client, "fstc_m")
    await make_team(db_session, teacher_id=t, students=[s, mate], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, closed_at=utcnow(),
                    tasks=[_task(s, ai_score=84), _task(s, level="Intermediate"),
                           _task(s, status=TaskStatus.submitted), _task(mate)])
    assert (await _frontend(db_session, s))["progress"] == "0/2"


async def test_integrator_still_needs_approved_A(async_client, db_session):
    s, t = await _setup(async_client)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, closed_at=utcnow(), tasks=[])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.submitted, final_status="Rejected", grade="A", tasks=[])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.reviewed, final_status="Rejected", grade="A", tasks=[])
    assert _req(await fc.compute_requirements(db_session, s), "integrator")["done"] is False


@pytest.fixture
def only_frontend_real(monkeypatch):
    """Every automatic requirement except `frontend` is done; frontend keeps its real check."""
    async def ok(db, sid):
        return fc.RequirementResult(True, "ok", [])
    reqs = [r if r.key == "frontend" or r.teacher_check or r.locked
            else fc.Requirement(r.key, r.title_uz, r.title_ru, False, ok) for r in fc.REQUIREMENTS]
    monkeypatch.setattr(fc, "REQUIREMENTS", reqs)


async def test_capstone_gate_sees_closed_team_work(async_client, db_session, only_frontend_real):
    s, t = await _setup(async_client)
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, team_status=TeamStatus.working,
                    final_status=None, closed_at=utcnow(), tasks=[_task(s)])
    assert fcap.prerequisites_done(await fc.compute_requirements(db_session, s)) is False
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    team_status=TeamStatus.submitted, final_status="Rejected", tasks=[_task(s)])
    assert fcap.prerequisites_done(await fc.compute_requirements(db_session, s)) is True
