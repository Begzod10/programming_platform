"""Re-score of finished tasks' skills under the own-file rule (dry run by default)."""
import json
from unittest.mock import AsyncMock

from sqlalchemy import select

from app.models.team_project import TeamProjectTask
from app.services import skill_rescore
from app.services.skill_rescore import rescore_skills, rescore_tasks

SNAP = {
    "exists": True,
    "all_paths": ["backend/app.py", "frontend/App.jsx", "backend/tests/test_a.py", ".github/workflows/ci.yml"],
    "files_included": ["backend/app.py", "frontend/App.jsx", "backend/tests/test_a.py"],
    "content_text": "### frontend/App.jsx\n```\nimport React from 'react'\n```\n\n### backend/app.py\n```\nx=1\n```",
}
OLD = {"detected": ["react", "tests"], "confirmed": ["react", "tests"], "source": "review"}


def test_drops_teammate_tags_with_reason():
    out = rescore_skills(OLD, SNAP, {"files": ["backend/app.py"]}, None)
    assert out["confirmed"] == []
    assert out["dropped"] == {"react": "teammate_file", "tests": "teammate_file"}
    assert out["rescore"] == "ok" and out["own_files"] == ["backend/app.py"]
    assert out["source"] == "review"                       # old keys kept
    out = rescore_skills({"confirmed": ["docker"]}, SNAP, {"files": ["backend/app.py"]}, None)
    assert out["dropped"] == {"docker": "no_own_evidence"}


def test_keeps_owned_tags():
    out = rescore_skills(OLD, SNAP, {"files": ["frontend/App.jsx", "backend/tests/test_a.py"]}, None)
    assert out["confirmed"] == ["react", "tests"] and out["dropped"] == {}


def test_never_adds_tags():
    out = rescore_skills({"confirmed": ["tests"]}, SNAP, {"files": ["frontend/App.jsx"]}, None)
    assert "react" not in out["confirmed"]


def test_ci_needs_own_workflow():
    old = {"confirmed": ["ci"]}
    assert rescore_skills(old, SNAP, {"files": ["backend/app.py"]}, None)["dropped"] == {"ci": "teammate_file"}
    assert rescore_skills(old, SNAP, {"files": [".github/workflows/ci.yml"]}, None)["confirmed"] == ["ci"]


def test_fetch_failure_keeps_old_tags():
    out = rescore_skills(OLD, None, {"files": ["a.py"]}, None)
    assert out == {**OLD, "rescore": "fetch_failed"}


SPEC = "openapi: 3.0.0\npaths:\n  /api/a:\n    get:\n      responses: {}\n"
BP = {"endpoints": [{"id": "a", "method": "GET", "path": "/api/a"}, {"id": "b", "method": "POST", "path": "/api/b"}]}
SPEC_SNAP = {**SNAP, "all_paths": SNAP["all_paths"] + ["openapi.yaml"], "spec_text": SPEC}


def test_openapi_kept_when_own_spec_covers_produced_endpoints():
    out = rescore_skills({"confirmed": ["openapi"]}, SPEC_SNAP, {"files": ["openapi.yaml"], "produces": ["a"]}, BP)
    assert out["confirmed"] == ["openapi"] and out["dropped"] == {}


def test_openapi_dropped_when_produced_endpoint_missing_from_spec():
    out = rescore_skills({"confirmed": ["openapi"]}, SPEC_SNAP, {"files": ["openapi.yaml"], "produces": ["a", "b"]}, BP)
    assert out["confirmed"] == [] and out["dropped"] == {"openapi": "no_own_evidence"}


def test_openapi_with_own_spec_but_no_produces_is_no_own_evidence():
    out = rescore_skills({"confirmed": ["openapi"]}, SPEC_SNAP, {"files": ["openapi.yaml"]}, BP)
    assert out["dropped"] == {"openapi": "no_own_evidence"}


def test_openapi_teammate_spec_is_teammate_file():
    out = rescore_skills({"confirmed": ["openapi"]}, SPEC_SNAP, {"files": ["backend/app.py"], "produces": ["a"]}, BP)
    assert out["dropped"] == {"openapi": "teammate_file"}


def test_non_dict_old_dropped_is_ignored():
    out = rescore_skills({"confirmed": ["react"], "dropped": ["junk"]}, SNAP, {"files": ["backend/app.py"]}, None)
    assert out["dropped"] == {"react": "teammate_file"}


async def _team_with_task(async_client, db_session, **task):
    from tests.fullstack_helpers import make_student, make_team
    s = await make_student(async_client, "rs")
    t = await make_student(async_client, "rt")
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[
        {"student_id": s, "skills": ["react", "tests"], "files": ["backend/app.py"]}])
    row = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalar_one()
    row.submission_url = "https://github.com/x/y"
    await db_session.commit()
    return row.id


async def test_dry_run_writes_nothing(async_client, db_session, monkeypatch):
    tid = await _team_with_task(async_client, db_session)
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(return_value=SNAP))
    before = (await db_session.get(TeamProjectTask, tid)).skills_json
    rows = await rescore_tasks(db_session, apply=False, pause_s=0)
    mine = [r for r in rows if r["task_id"] == tid][0]
    assert mine["after"] == [] and set(mine["dropped"]) == {"react", "tests"}
    db_session.expire_all()
    assert (await db_session.get(TeamProjectTask, tid)).skills_json == before


async def test_apply_writes_and_failed_fetch_keeps(async_client, db_session, monkeypatch):
    tid = await _team_with_task(async_client, db_session)
    fetch = AsyncMock(return_value=SNAP)
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", fetch)
    await rescore_tasks(db_session, apply=True, pause_s=0)
    db_session.expire_all()
    saved = json.loads((await db_session.get(TeamProjectTask, tid)).skills_json)
    assert saved["confirmed"] == [] and saved["rescore"] == "ok"
    fetch.side_effect = RuntimeError("boom")
    await rescore_tasks(db_session, apply=True, pause_s=0)
    db_session.expire_all()
    assert json.loads((await db_session.get(TeamProjectTask, tid)).skills_json)["rescore"] == "fetch_failed"


async def test_second_apply_keeps_drop_reasons(async_client, db_session, monkeypatch):
    tid = await _team_with_task(async_client, db_session)
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(return_value=SNAP))
    await rescore_tasks(db_session, apply=True, pause_s=0)
    await rescore_tasks(db_session, apply=True, pause_s=0)
    db_session.expire_all()
    saved = json.loads((await db_session.get(TeamProjectTask, tid)).skills_json)
    assert saved["dropped"] == {"react": "teammate_file", "tests": "teammate_file"}


async def test_failed_fetch_through_rescore_tasks_keeps_tags(async_client, db_session, monkeypatch):
    tid = await _team_with_task(async_client, db_session)
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(side_effect=RuntimeError("boom")))
    await rescore_tasks(db_session, apply=True, pause_s=0)
    db_session.expire_all()
    saved = json.loads((await db_session.get(TeamProjectTask, tid)).skills_json)
    assert saved["confirmed"] == ["react", "tests"] and saved["rescore"] == "fetch_failed"


async def _ai_task(async_client, db_session, files):
    from tests.fullstack_helpers import make_student, make_team
    s = await make_student(async_client, "ra")
    t = await make_student(async_client, "rb")
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[
        {"student_id": s, "skills": ["ai_groq"], "files": files}])
    row = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalar_one()
    row.submission_url = "https://github.com/x/y"
    await db_session.commit()
    return row.id


async def _rescore_saved(db_session, tid):
    await rescore_tasks(db_session, apply=True, pause_s=0)
    db_session.expire_all()
    return json.loads((await db_session.get(TeamProjectTask, tid)).skills_json)


async def test_empty_content_is_a_fetch_failure(async_client, db_session, monkeypatch):
    tid = await _ai_task(async_client, db_session, ["backend/ai_service.py"])
    snap = {"exists": True, "all_paths": ["backend/ai_service.py"], "files_included": [], "content_text": ""}
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(return_value=snap))
    saved = await _rescore_saved(db_session, tid)
    assert saved["confirmed"] == ["ai_groq"] and saved["rescore"] == "fetch_failed"


async def test_own_file_present_but_not_fetched_is_a_fetch_failure(async_client, db_session, monkeypatch):
    tid = await _ai_task(async_client, db_session, ["backend/routes.py", "backend/ai_service.py"])
    snap = {"exists": True, "all_paths": ["backend/routes.py", "backend/ai_service.py"],
            "files_included": ["backend/routes.py"],
            "content_text": "### backend/routes.py\n```\nx=1\n```"}
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(return_value=snap))
    saved = await _rescore_saved(db_session, tid)
    assert saved["confirmed"] == ["ai_groq"] and saved["rescore"] == "fetch_failed"


async def test_unfetchable_or_absent_own_files_do_not_fail_the_fetch(async_client, db_session, monkeypatch):
    files = ["backend/routes.py", "backend/missing.py", ".github/workflows/*.yml", ".env.example",
             "backend/migrations/versions/*.py", "backend/static/logo.png"]
    tid = await _ai_task(async_client, db_session, files)
    snap = {"exists": True,
            "all_paths": ["backend/routes.py", ".github/workflows/ci.yml", ".env.example",
                          "backend/migrations/versions/001.py", "backend/static/logo.png"],
            "files_included": ["backend/routes.py"],
            "content_text": "### backend/routes.py\n```\nx=1\n```"}
    monkeypatch.setattr(skill_rescore, "fetch_github_snapshot", AsyncMock(return_value=snap))
    saved = await _rescore_saved(db_session, tid)
    assert saved["rescore"] == "ok" and saved["confirmed"] == []
