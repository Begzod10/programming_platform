"""Full Stack phase 2 PR-D: the AI endpoint (web teams with an Advanced backend member), the secret-leak guard.
The per-provider AI signals, the `ai` requirement and the two userbot teacher checks: test_fullstack_all_mandatory.py."""
import random

import pytest

from app.services.team_project_assignment import assign_blueprint, build_text_prompt
from app.services.team_project_blueprints import AI_PURPOSES, _THEMES, add_ai_feature, get_blueprint
from app.services.team_project_constants import SKILL_AREAS, TECH_STACKS_BY_KEY
from app.services.team_project_planner import augment_plan, validate_plan

LEVELS = ["Beginner", "Intermediate", "Advanced"]
FAMILY_AREA = {"vanilla": "flask", "express": "node", "django": "django", "fastapi": "fastapi",
               "react_fastapi": "fastapi", "react_express": "node"}


def member(i, **areas):
    levels = {a: "Beginner" for a in SKILL_AREAS}
    levels.update(areas)
    return {"student_id": i, "full_name": f"S{i}", "level": "Advanced", "summary": "", "is_lead": i == 0,
            "area_levels": levels,
            "has_python": any(levels[a] != "Beginner" for a in ("python", "flask", "django", "fastapi", "aiogram"))}


def _with_text(tasks):
    for t in tasks:
        t.update(title="T", title_ru="Т", description="x" * 200, description_ru="я" * 200,
                 acceptance_criteria=["a", "b"], acceptance_criteria_ru=["а", "б"])
    return {"project_title": "p", "project_description": "d", "tasks": tasks}


def _team(stack, backend_level="Advanced"):
    area = FAMILY_AREA[stack]
    front = {"react": "Advanced", "typescript": "Advanced"} if stack.startswith("react") else {}
    extra = {"python": backend_level} if area in ("flask", "django", "fastapi") else {}
    return [member(0, javascript="Advanced", **front),
            member(1, javascript="Intermediate", **{area: backend_level}, **extra),
            member(2, javascript="Advanced", **front)]


# ── blueprint ───────────────────────────────────────────────────────────────

def test_every_web_theme_has_an_ai_purpose():
    assert set(AI_PURPOSES) == set(_THEMES)
    assert all(p["uz"] and p["ru"] for p in AI_PURPOSES.values())


@pytest.mark.parametrize("stack", sorted(FAMILY_AREA))
def test_ai_endpoint_is_added_only_with_an_advanced_backend_member(stack):
    bp = get_blueprint("recipes", stack)
    with_ai = add_ai_feature(bp, _team(stack))
    assert "ai.assist" in [e["id"] for e in with_ai["endpoints"]]
    ep = next(e for e in with_ai["endpoints"] if e["id"] == "ai.assist")
    assert ep["method"] == "POST" and ep["path"] == "/api/ai/assist" and ep["auth"] is True
    assert with_ai["ai"]["file"] in with_ai["files"]["backend"]
    assert with_ai["ai"]["purpose_uz"] == AI_PURPOSES["recipes"]["uz"]
    assert add_ai_feature(with_ai, _team(stack)) == with_ai                     # idempotent
    plain = add_ai_feature(get_blueprint("recipes", stack), _team(stack, "Intermediate"))
    assert "ai" not in plain and "ai.assist" not in [e["id"] for e in plain["endpoints"]]


def test_no_ai_for_bots():
    bp = get_blueprint("quiz_bot", "aiogram")
    assert add_ai_feature(bp, [member(0, aiogram="Advanced", python="Advanced")]) == bp


@pytest.mark.parametrize("stack", sorted(FAMILY_AREA))
@pytest.mark.parametrize("theme", ["booking", "tickets", "dashboard"])
def test_the_ai_piece_goes_to_the_advanced_backend_member(theme, stack):
    members = _team(stack)
    bp = add_ai_feature(get_blueprint(theme, stack), members)
    tasks = assign_blueprint(bp, members)
    assert validate_plan(_with_text(tasks), members, require_level_match=True, blueprint=bp) == []
    owner = next(t for t in tasks if bp["ai"]["file"] in t["interface_contract"]["files"])
    assert owner["assign_to_member_index"] == 1
    assert "ai.assist" in owner["interface_contract"]["produces"]
    assert owner["required_level"] == "Advanced"


def test_ai_split_stays_valid_for_random_teams():
    from app.services.team_project_assignment import AssignmentImpossible
    rng = random.Random(7)
    checked = 0
    for _ in range(150):
        stack = rng.choice(sorted(FAMILY_AREA))
        area = FAMILY_AREA[stack]
        members = [member(i, **{a: rng.choice(LEVELS[1:]) for a in
                                ("javascript", "html_css", area, "react", "typescript", "python") if rng.random() < .5})
                   for i in range(rng.choice([2, 3, 4]))]
        bp = add_ai_feature(get_blueprint(rng.choice(sorted(_THEMES)), stack), members)
        if "ai" not in bp:
            continue
        try:
            tasks = assign_blueprint(bp, members)
        except AssignmentImpossible:
            continue
        checked += 1
        assert validate_plan(_with_text(tasks), members, require_level_match=True, blueprint=bp) == []
        owner = next(t for t in tasks if bp["ai"]["file"] in t["interface_contract"]["files"])
        assert members[owner["assign_to_member_index"]]["area_levels"][area] == "Advanced"
    assert checked >= 10


def test_ai_owner_gets_secret_and_fallback_criteria_and_the_prompt_names_the_purpose():
    members = _team("fastapi")
    bp = add_ai_feature(get_blueprint("recipes", "fastapi"), members)
    tasks = assign_blueprint(bp, members)
    prompt = build_text_prompt("Retseptlar", TECH_STACKS_BY_KEY["fastapi"], members, bp, tasks)
    assert AI_PURPOSES["recipes"]["uz"] in prompt
    plan = _with_text(tasks)
    augment_plan(plan, members, bp)
    owner = next(t for t in plan["tasks"] if bp["ai"]["file"] in t["interface_contract"]["files"])
    text = " ".join(owner["acceptance_criteria"])
    assert "AI_API_KEY" in text and ".env.example" in text and ".gitignore" in text and "timeout" in text.lower()
    assert len(owner["acceptance_criteria"]) == len(owner["acceptance_criteria_ru"])
    others = [t for t in plan["tasks"] if t is not owner]
    assert not any("AI_API_KEY" in c for t in others for c in t["acceptance_criteria"])


# ── signal + secret guard ───────────────────────────────────────────────────


def test_secret_leaks_are_found_without_echoing_the_key():
    from app.services.skill_signals import find_secret_leaks
    key = "sk-proj-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
    leaks = find_secret_leaks([".env", "backend/.env.example", "frontend/.env.local"], f"KEY = '{key}'\nAIza" + "x" * 35)
    kinds = sorted(leak["kind"] for leak in leaks)
    assert kinds == ["env_file", "env_file", "key", "key"]
    assert {leak.get("path") for leak in leaks if leak["kind"] == "env_file"} == {".env", "frontend/.env.local"}
    assert key not in repr(leaks)
    assert find_secret_leaks(["backend/.env.example", "node_modules/x/.env"], "AI_API_KEY=\nos.getenv('AI_API_KEY')") == []



def test_secret_warnings_text():
    from app.services.skill_signals import secret_warnings
    uz, ru = secret_warnings([{"kind": "env_file", "path": ".env"}, {"kind": "key", "prefix": "sk-"}])
    assert len(uz) == len(ru) == 2 and ".env" in uz[0] and "sk-" in uz[1] and "bekor" in uz[1]
    assert secret_warnings([]) == ([], [])

