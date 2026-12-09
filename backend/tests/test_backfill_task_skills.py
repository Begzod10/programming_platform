"""One-off rescan of old approved tasks for skill signals: dry run by default."""
import json
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.team_project import TaskStatus, TeamProjectTask
from app.services import skill_signals
from scripts import backfill_task_skills as bf
from tests.fullstack_helpers import make_student, make_team

_SNAP = {"exists": True, "files_included": ["a.py"], "all_paths": ["a.py", "tests/test_a.py"],
         "content_text": "x", "ci_conclusion": None}


async def _tasks(async_client, db):
    s = await make_student(async_client, "bf_s")
    t = await make_student(async_client, "bf_t")
    team = await make_team(db, teacher_id=t, students=[s], lead_id=s, tasks=[
        dict(student_id=s), dict(student_id=s, status=TaskStatus.changes_requested),
        dict(student_id=s, skills=["docker"]),
    ])
    rows = (await db.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id)
                             .order_by(TeamProjectTask.order))).scalars().all()
    for r in rows:
        r.submission_url = "https://github.com/acme/repo"
    await db.commit()
    return rows


async def test_dry_run_reports_but_writes_nothing_and_asks_no_ai(async_client, db_session):
    rows = await _tasks(async_client, db_session)
    ai = AsyncMock()
    with patch.object(bf, "fetch_github_snapshot", new=AsyncMock(return_value=_SNAP)), \
         patch.object(skill_signals, "call_chain", new=ai):
        report = await bf.backfill(db_session, apply=False, task_ids=[r.id for r in rows])
    ai.assert_not_called()
    assert [r["task_id"] for r in report] == [rows[0].id]     # only approved, not yet scanned
    assert report[0]["detected"] == ["tests"] and report[0]["written"] is False
    await db_session.refresh(rows[0])
    assert rows[0].skills_json is None


async def test_apply_writes_confirmed_skills_marked_backfill(async_client, db_session):
    rows = await _tasks(async_client, db_session)
    ai = AsyncMock(return_value=("raw", {"confirmed": ["tests"]}, "mock", 1))
    with patch.object(bf, "fetch_github_snapshot", new=AsyncMock(return_value=_SNAP)), \
         patch.object(skill_signals, "call_chain", new=ai):
        report = await bf.backfill(db_session, apply=True, task_ids=[r.id for r in rows])
    assert report[0]["written"] is True
    await db_session.refresh(rows[0])
    data = json.loads(rows[0].skills_json)
    assert data["confirmed"] == ["tests"] and data["source"] == "backfill"
    await db_session.refresh(rows[2])
    assert json.loads(rows[2].skills_json)["confirmed"] == ["docker"]    # already scanned: untouched


async def test_unreadable_repo_is_skipped(async_client, db_session):
    rows = await _tasks(async_client, db_session)
    with patch.object(bf, "fetch_github_snapshot", new=AsyncMock(return_value={"exists": False, "error": "404"})):
        report = await bf.backfill(db_session, apply=True, task_ids=[rows[0].id])
    assert report[0]["error"] == "404" and report[0]["written"] is False
    await db_session.refresh(rows[0])
    assert rows[0].skills_json is None
