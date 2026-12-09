"""Skill signals: what a team-project submission proves (Full Stack phase 2)."""
import json
from unittest.mock import AsyncMock, patch

import pytest

from app.services import skill_signals as ss


def test_css_framework_from_files_and_content():
    assert "css_framework" in ss.detect_skill_signals(["frontend/tailwind.config.js"])
    assert "css_framework" in ss.detect_skill_signals(["frontend/scss/main.scss"])
    html = '### index.html\n```\n<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">\n```'
    assert "css_framework" in ss.detect_skill_signals(["index.html"], html)
    assert "css_framework" in ss.detect_skill_signals(["a.css"], "### a.css\n```\n@tailwind base;\n```")
    assert "css_framework" not in ss.detect_skill_signals(["frontend/css/styles.css"], "body { margin: 0 }")


def test_tests_detected_and_helpers_alone_do_not_count():
    for path in ["backend/tests/test_auth.py", "backend/test_models.py", "server/routes_test.py",
                 "frontend/js/api.test.js", "src/App.spec.ts", "backend/__tests__/books.js"]:
        assert "tests" in ss.detect_skill_signals([path]), path
    assert "tests" not in ss.detect_skill_signals(["backend/tests/__init__.py", "backend/tests/conftest.py"])
    assert "tests" not in ss.detect_skill_signals(["backend/latest.py", "frontend/js/contest.js"])


def test_migrations_detected():
    for path in ["backend/api/migrations/0001_initial.py", "backend/alembic/versions/ab12_init.py",
                 "backend/migrations/versions/1a2b_users.py", "backend/migrations/20240101-create-users.js"]:
        assert "migrations" in ss.detect_skill_signals([path]), path
    assert "migrations" not in ss.detect_skill_signals(["backend/api/migrations/__init__.py"])


def test_docker_and_ci_config_detected():
    assert "docker" in ss.detect_skill_signals(["Dockerfile"])
    assert "docker" in ss.detect_skill_signals(["backend/Dockerfile"])
    assert "docker" in ss.detect_skill_signals(["docker-compose.yml"])
    assert "ci_config" in ss.detect_skill_signals([".github/workflows/ci.yml"])
    assert "ci_config" not in ss.detect_skill_signals(["docs/workflows/ci.yml"])


def test_vendor_and_node_modules_are_ignored():
    paths = ["node_modules/x/tests/test_a.js", "venv/lib/x/migrations/0001_a.py", ".venv/Dockerfile"]
    assert ss.detect_skill_signals(paths) == []


def test_detect_returns_sorted_unique_tags():
    tags = ss.detect_skill_signals(["Dockerfile", "backend/Dockerfile", "tests/test_a.py"])
    assert tags == ["docker", "tests"]


async def test_confirm_keeps_only_tags_the_ai_confirms_from_the_detected_list():
    snapshot = {"all_paths": ["tests/test_a.py", "Dockerfile"], "content_text": "x"}
    reply = ("raw", {"confirmed": ["tests", "react", "docker"]}, "grok", 1)
    with patch.object(ss, "call_chain", AsyncMock(return_value=reply)):
        out = await ss.confirm_skills(snapshot, ["tests"])
    assert out == ["tests"]   # react was never detected, docker was not asked about


async def test_confirm_returns_empty_when_ai_fails_or_nothing_detected():
    with patch.object(ss, "call_chain", AsyncMock(side_effect=RuntimeError("down"))):
        assert await ss.confirm_skills({"all_paths": [], "content_text": ""}, ["tests"]) == []
    mock = AsyncMock()
    with patch.object(ss, "call_chain", mock):
        assert await ss.confirm_skills({}, []) == []
    mock.assert_not_called()


async def test_ci_needs_a_green_actions_run_not_ai():
    snapshot = {"all_paths": [".github/workflows/ci.yml"], "content_text": "", "ci_conclusion": "success"}
    with patch.object(ss, "call_chain", AsyncMock(return_value=("r", {"confirmed": []}, "g", 1))):
        result = await ss.evaluate_skills(snapshot)
    assert result["detected"] == ["ci_config"] and result["confirmed"] == ["ci"]

    snapshot["ci_conclusion"] = "failure"
    with patch.object(ss, "call_chain", AsyncMock(return_value=("r", {"confirmed": []}, "g", 1))):
        result = await ss.evaluate_skills(snapshot)
    assert result["confirmed"] == [] and result["ci_conclusion"] == "failure"


def test_confirmed_skills_reads_skills_json_safely():
    assert ss.confirmed_skills(None) == set()
    assert ss.confirmed_skills("not json") == set()
    assert ss.confirmed_skills(json.dumps({"confirmed": ["tests", 5]})) == {"tests"}


# ── PR-B: OpenAPI spec checked against the team's blueprint (no AI) ──────────
_BP = {"endpoints": [{"id": "a", "method": "GET", "path": "/api/items"}]}
_SPEC = "openapi: 3.0.0\npaths:\n  /api/items:\n    get: {}\n"


async def test_openapi_confirmed_when_spec_covers_blueprint():
    snap = {"all_paths": ["openapi.yaml"], "content_text": "", "spec_text": _SPEC}
    with patch.object(ss, "call_chain", AsyncMock()) as ai:
        r = await ss.evaluate_skills(snap, blueprint=_BP)
    ai.assert_not_called()
    assert "openapi_spec" in r["detected"] and "openapi" in r["confirmed"]
    assert r["openapi_missing"] == []


async def test_openapi_not_confirmed_when_incomplete_or_no_blueprint():
    snap = {"all_paths": ["openapi.yaml"], "content_text": "", "spec_text": "openapi: 3.0.0\npaths: {}\n"}
    r = await ss.evaluate_skills(snap, blueprint=_BP)
    assert "openapi" not in r["confirmed"] and r["openapi_missing"] == ["GET /api/items"]
    r = await ss.evaluate_skills({**snap, "spec_text": _SPEC}, blueprint=None)
    assert "openapi" not in r["confirmed"]


def test_repo_facts_tell_the_reviewer_what_it_may_not_see():
    snap = {"all_paths": ["Dockerfile", ".github/workflows/ci.yml", "openapi.yaml", "backend/tests/test_a.py",
                          "backend/app.py"], "content_text": "", "ci_conclusion": "failure",
            "spec_text": "openapi: 3.0.0\npaths: {}\n"}
    text = ss.repo_facts(snap, _BP)
    assert "Dockerfile" in text and ".github/workflows/ci.yml" in text and "failure" in text
    assert "backend/tests/test_a.py" in text
    assert "GET /api/items" in text                      # missing from the spec
    assert ss.repo_facts({"all_paths": ["backend/app.py"], "content_text": ""}, _BP) == ""
