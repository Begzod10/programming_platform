"""Task review stores the skills a submission proves (skills_json)."""
import json
from unittest.mock import AsyncMock, patch

from app.models.team_project import TaskStatus
from app.services import skill_signals
from app.services import team_project_task_review as module
from app.services.team_project_task_review import review_task_submission
from tests.test_team_project_task_review_timeout import submitted_task  # noqa: F401  (fixture)

_PARSED = {"score": 90, "approved": True, "criteria_results": [], "contract_violations": [],
           "feedback": "Yaxshi", "feedback_ru": "Хорошо"}


def _snapshot(paths, ci=None):
    return {"exists": True, "files_included": ["backend/app.py"], "all_paths": paths,
            "content_text": "### backend/app.py\n```\nprint('hi')\n```", "ci_conclusion": ci}


async def test_review_stores_confirmed_skills(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    review = AsyncMock(return_value=("raw", _PARSED, "mock", 1))
    confirm = AsyncMock(return_value=("raw", {"confirmed": ["tests"]}, "mock", 1))
    snap = _snapshot(["backend/app.py", "backend/tests/test_app.py", "Dockerfile",
                      ".github/workflows/ci.yml"], ci="success")
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=review), \
         patch.object(skill_signals, "call_chain", new=confirm):
        result = await review_task_submission(db_session, task.id)

    assert result["success"] is True
    await db_session.refresh(task)
    assert task.status == TaskStatus.approved
    data = json.loads(task.skills_json)
    assert data["detected"] == ["ci_config", "docker", "tests"]
    assert data["confirmed"] == ["ci", "tests"]       # docker not confirmed by the AI
    assert data["ci_conclusion"] == "success" and data["source"] == "review"


async def test_review_without_signals_makes_no_extra_ai_call(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    review = AsyncMock(return_value=("raw", _PARSED, "mock", 1))
    confirm = AsyncMock()
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=review), \
         patch.object(skill_signals, "call_chain", new=confirm):
        await review_task_submission(db_session, task.id)

    confirm.assert_not_called()
    await db_session.refresh(task)
    assert json.loads(task.skills_json)["confirmed"] == []


async def test_skill_confirmation_failure_does_not_break_review(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    review = AsyncMock(return_value=("raw", _PARSED, "mock", 1))
    confirm = AsyncMock(side_effect=RuntimeError("AI down"))
    with patch.object(module, "fetch_github_snapshot",
                      new=AsyncMock(return_value=_snapshot(["backend/app.py", "tests/test_a.py"]))), \
         patch.object(module, "call_chain", new=review), \
         patch.object(skill_signals, "call_chain", new=confirm):
        result = await review_task_submission(db_session, task.id)

    assert result["success"] is True
    await db_session.refresh(task)
    assert task.status == TaskStatus.approved
    data = json.loads(task.skills_json)
    assert data["detected"] == ["tests"] and data["confirmed"] == []


async def test_review_checks_openapi_against_the_team_blueprint(db_session, submitted_task):  # noqa: F811
    from sqlalchemy import select
    from app.models.team_project import TeamProjectTeam
    task = submitted_task
    team = (await db_session.execute(select(TeamProjectTeam).where(TeamProjectTeam.id == task.team_id))).scalar_one()
    team.shared_contract_json = json.dumps({"endpoints": [{"id": "x", "method": "GET", "path": "/api/items"}]})
    await db_session.commit()
    snap = {**_snapshot(["backend/app.py", "openapi.yaml"]),
            "spec_text": "openapi: 3.0.0\npaths:\n  /api/items:\n    get: {}\n"}
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))), \
         patch.object(skill_signals, "call_chain", new=AsyncMock()):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    data = json.loads(task.skills_json)
    assert "openapi" in data["confirmed"] and data["openapi_missing"] == []


async def test_review_prompt_carries_repo_facts(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    review = AsyncMock(return_value=("raw", _PARSED, "mock", 1))
    snap = _snapshot(["backend/app.py", "Dockerfile", ".github/workflows/ci.yml"], ci="success")
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=review), \
         patch.object(skill_signals, "call_chain", new=AsyncMock(return_value=("r", {"confirmed": []}, "m", 1))):
        await review_task_submission(db_session, task.id)
    prompt = review.call_args.args[0]
    assert "REPO FAKTLARI" in prompt and "Dockerfile" in prompt and "success" in prompt


async def test_committed_env_file_warns_but_keeps_the_grade(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    review = AsyncMock(return_value=("raw", _PARSED, "mock", 1))
    confirm = AsyncMock(return_value=("raw", {"confirmed": ["ai_openai"]}, "mock", 1))
    snap = {**_snapshot(["backend/app.py", "backend/ai_service.py", ".env"]),
            "content_text": "### backend/ai_service.py\n```\nfrom openai import OpenAI\n```"}
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=review), \
         patch.object(skill_signals, "call_chain", new=confirm):
        result = await review_task_submission(db_session, task.id)

    assert result["success"] is True
    await db_session.refresh(task)
    assert task.status == TaskStatus.approved and task.ai_score == 90       # the grade is untouched
    data = json.loads(task.skills_json)
    assert "ai_openai" in data["detected"] and "ai_openai" not in data["confirmed"]
    fb = json.loads(task.ai_feedback_json)
    assert len(fb["warnings"]) == 1 and ".env" in fb["warnings"][0] and len(fb["warnings_ru"]) == 1


async def test_clean_review_has_no_warnings(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    fb = json.loads(task.ai_feedback_json)
    assert fb["warnings"] == [] and fb["warnings_ru"] == []
