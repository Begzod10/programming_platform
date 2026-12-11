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


async def _set_contract(db_session, task, contract):
    task.interface_contract_json = json.dumps(contract)
    await db_session.commit()


_OWN_ALL = ["backend/app.py", "backend/tests/test_app*.py", "Dockerfile", ".github/workflows/*.yml"]


def _snapshot(paths, ci=None):
    return {"exists": True, "files_included": ["backend/app.py"], "all_paths": paths,
            "content_text": "### backend/app.py\n```\nprint('hi')\n```", "ci_conclusion": ci}


async def test_review_stores_confirmed_skills(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": _OWN_ALL})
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


async def test_review_does_not_credit_teammate_files(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py"]})
    confirm = AsyncMock(return_value=("raw", {"confirmed": ["tests", "docker"]}, "mock", 1))
    snap = _snapshot(["backend/app.py", "backend/tests/test_app.py", "Dockerfile",
                      ".github/workflows/ci.yml"], ci="success")
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))), \
         patch.object(skill_signals, "call_chain", new=confirm):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    data = json.loads(task.skills_json)
    assert data["confirmed"] == []
    assert "docker" in data["teammate_tags"]


async def test_review_fetches_own_files_first(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py"]})
    fetch = AsyncMock(return_value=_snapshot(["backend/app.py"]))
    with patch.object(module, "fetch_github_snapshot", new=fetch), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    assert fetch.call_args.kwargs["prefer"] == ["backend/app.py"]


async def test_review_without_contract_files_credits_nothing(db_session, submitted_task):  # noqa: F811
    task = submitted_task       # contract "{}": own mode with no files, never whole-repo credit
    snap = _snapshot(["backend/app.py", "backend/tests/test_app.py", "Dockerfile",
                      ".github/workflows/ci.yml"], ci="success")
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))), \
         patch.object(skill_signals, "call_chain", new=AsyncMock(return_value=("r", {"confirmed": ["tests"]}, "m", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    data = json.loads(task.skills_json)
    assert data["confirmed"] == [] and data["own_files"] == []


async def test_review_warns_about_missing_contract_file(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py", "backend/routes.py", "migrations/*.py"]})
    parsed = {**_PARSED, "approved": False, "score": 70}
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", parsed, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    fb = json.loads(task.ai_feedback_json)
    assert fb["warnings"] == ["Vazifangizdagi `backend/routes.py` fayli topilmadi — u ko'nikma sifatida hisoblanmaydi."]
    assert fb["warnings_ru"] == ["Файл `backend/routes.py` из вашей задачи не найден — он не засчитывается как навык."]
    assert task.status == TaskStatus.changes_requested and task.ai_score == 70   # still the AI's verdict


async def test_missing_contract_file_does_not_block_approval(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py", "backend/routes.py"]})
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    assert task.status == TaskStatus.approved and task.ai_score == 90
    assert len(json.loads(task.ai_feedback_json)["warnings"]) == 1


def test_missing_contract_files_helper():
    paths = ["backend/app.py", "src/Header.jsx"]
    assert module.missing_contract_files(
        ["./backend/app.py", "Header.jsx", "backend/routes.py", "migrations/*.py", 3, ""], paths
    ) == ["backend/routes.py"]
    many = [f"m{i}.py" for i in range(8)]
    assert module.missing_contract_files(many, paths) == many


def test_missing_test_glob_warning_helper():
    paths = ["backend/app.py", "backend/tests/test_routes_api.py"]
    files = ["backend/tests/test_routes*.py", "backend/tests/test_ai_service*.py",
             "backend/migrations/versions/*.py", ".github/workflows/*.yml"]
    assert module.missing_test_globs(files, paths) == ["backend/tests/test_ai_service*.py"]
    assert module.missing_test_globs(["backend/tests/controllers*.test.js"], paths) == \
        ["backend/tests/controllers*.test.js"]


async def test_review_warns_about_unmatched_test_glob(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py", "backend/tests/test_ai_service*.py",
                                                     "backend/migrations/versions/*.py"]})
    snap = _snapshot(["backend/app.py", "backend/tests/test_app.py"])
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    fb = json.loads(task.ai_feedback_json)
    assert fb["warnings"] == ["`backend/tests/test_ai_service*.py` ga mos test fayli topilmadi — "
                              "testlar shu nom bilan bo'lishi kerak."]
    assert fb["warnings_ru"] == ["Не найден файл тестов по шаблону `backend/tests/test_ai_service*.py` — "
                                 "тесты должны называться так."]
    assert task.status == TaskStatus.approved


async def test_missing_file_and_test_glob_warnings_share_the_cap(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    files = ["backend/app.py"] + [f"backend/m{i}.py" for i in range(4)] + \
        ["backend/tests/test_a*.py", "backend/tests/test_b*.py"]
    await _set_contract(db_session, task, {"files": files})
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    fb = json.loads(task.ai_feedback_json)
    assert len(fb["warnings"]) == 5 and len(fb["warnings_ru"]) == 5
    assert "test_a*" in fb["warnings"][4]


async def test_review_without_signals_makes_no_extra_ai_call(db_session, submitted_task):  # noqa: F811
    task = submitted_task
    await _set_contract(db_session, task, {"files": ["backend/app.py"]})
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
    await _set_contract(db_session, task, {"files": ["backend/app.py", "tests/test_a.py"]})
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
    await _set_contract(db_session, task, {"files": ["backend/app.py", "openapi.yaml"], "produces": ["x"]})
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
    await _set_contract(db_session, task, {"files": ["backend/app.py", "backend/ai_service.py"]})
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
    await _set_contract(db_session, task, {"files": ["backend/app.py"]})
    with patch.object(module, "fetch_github_snapshot", new=AsyncMock(return_value=_snapshot(["backend/app.py"]))), \
         patch.object(module, "call_chain", new=AsyncMock(return_value=("raw", _PARSED, "mock", 1))):
        await review_task_submission(db_session, task.id)
    await db_session.refresh(task)
    fb = json.loads(task.ai_feedback_json)
    assert fb["warnings"] == [] and fb["warnings_ru"] == []


def test_review_prompt_leaves_out_the_planner_why():
    """`why` is a note for the teacher (what the member still needs), not part of the interface to review."""
    from app.models.team_project import TeamProjectTask
    from app.services.team_project_task_review import _build_task_review_prompt
    task = TeamProjectTask(title="T", description="D", acceptance_criteria_json="[]",
                           interface_contract_json=json.dumps({"files": ["backend/app.py"], "skill_area": "flask",
                                                               "why": {"uz": "backend: Flask kerak", "ru": "x"}}))
    prompt = _build_task_review_prompt(task, "")
    assert "backend/app.py" in prompt
    assert "Flask kerak" not in prompt and '"why"' not in prompt
