"""Teacher-written team projects (pure parts): the teacher's technology choices -> a stack, the AI-written
custom contract -> a validated blueprint, and the choices applied on top of it (CSS framework, AI endpoint,
userbot, Docker/CI and tests forced on)."""
import pytest
from pydantic import ValidationError

from app.schemas.team_project import TeamProjectCreate, TeamProjectSpec
from app.services.team_project_custom import (
    CUSTOM_THEME, CustomBlueprintInvalid, apply_spec, build_custom_blueprint, choose_stack, stacks_for_spec,
)
from app.services.team_project_skills import AreaSkill


# ── schema ───────────────────────────────────────────────────────────────────

def test_react_with_django_or_flask_is_rejected():
    for backend in ("django", "flask"):
        with pytest.raises(ValidationError):
            TeamProjectSpec(frontend="react_ts", backend=backend)


def test_spec_defaults_are_auto_and_off():
    spec = TeamProjectSpec()
    assert (spec.frontend, spec.backend, spec.css, spec.userbot) == ("auto", "auto", "auto", "auto")
    assert (spec.ai, spec.docker_ci, spec.tests) == (False, False, False)


def test_a_spec_needs_a_title_and_a_description():
    base = {"group_id": 1, "student_ids": [1, 2], "spec": {}}
    with pytest.raises(ValidationError):
        TeamProjectCreate(**base)
    with pytest.raises(ValidationError):
        TeamProjectCreate(**base, title="Kutubxona")
    body = TeamProjectCreate(**base, title="Kutubxona", description="Kitoblar katalogi va ijarasi")
    assert body.spec.backend == "auto"


def test_old_body_without_spec_still_validates():
    body = TeamProjectCreate(group_id=1, student_ids=[1, 2], team_size=2)
    assert body.spec is None


# ── spec -> stack ─────────────────────────────────────────────────────────────

def _keys(spec):
    return [s["key"] for s in stacks_for_spec(TeamProjectSpec(**spec))]


def test_both_sides_chosen_give_exactly_one_stack():
    assert _keys({"frontend": "vanilla", "backend": "flask"}) == ["vanilla"]
    assert _keys({"frontend": "vanilla", "backend": "django"}) == ["django"]
    assert _keys({"frontend": "vanilla", "backend": "fastapi"}) == ["fastapi"]
    assert _keys({"frontend": "vanilla", "backend": "express"}) == ["express"]
    assert _keys({"frontend": "react_ts", "backend": "fastapi"}) == ["react_fastapi"]
    assert _keys({"frontend": "react_ts", "backend": "express"}) == ["react_express"]


def test_telegram_bot_ignores_the_frontend():
    assert _keys({"frontend": "vanilla", "backend": "aiogram"}) == ["aiogram"]


def test_auto_sides_list_every_matching_web_stack():
    assert set(_keys({"frontend": "react_ts"})) == {"react_fastapi", "react_express"}
    assert set(_keys({"backend": "fastapi"})) == {"fastapi", "react_fastapi"}
    assert "aiogram" not in _keys({})


def _skills(**areas):
    out = {a: AreaSkill("Beginner", 0.0) for a in ("javascript", "react", "typescript", "flask", "python", "django",
                                                    "fastapi", "node", "aiogram")}
    out.update({a: AreaSkill(level, 1.0) for a, level in areas.items()})
    return out


def test_choose_stack_prefers_one_the_team_can_do():
    team = [_skills(javascript="Intermediate", fastapi="Intermediate"), _skills(javascript="Intermediate")]
    stack = choose_stack(stacks_for_spec(TeamProjectSpec()), team, past=[set(), set()])
    assert stack["key"] == "fastapi"


def test_choose_stack_keeps_the_teachers_choice_even_when_nobody_fits():
    team = [_skills(), _skills()]
    stack = choose_stack(stacks_for_spec(TeamProjectSpec(frontend="react_ts", backend="express")), team,
                         past=[set(), set()])
    assert stack["key"] == "react_express"


# ── AI-written contract -> blueprint ─────────────────────────────────────────

def _web_generated():
    return {
        "entities": {"book": {"id": "int", "title": "str", "author": "str"}},
        "endpoints": [
            {"id": "books.list", "method": "GET", "path": "/api/books", "auth": False, "request": None,
             "response": [{"id": "int", "title": "str"}]},
            {"id": "books.create", "method": "POST", "path": "/api/books", "auth": True,
             "request": {"title": "str"}, "response": {"id": "int"}},
            {"id": "rentals.create", "method": "POST", "path": "/api/books/<id>/rent", "auth": True,
             "request": None, "response": {"message": "str"}},
        ],
        "pages": ["catalog", "rentals"],
        "ai_purpose": {"uz": "Kitob tavsifini yozish", "ru": "Писать описание книги"},
    }


def test_a_valid_web_contract_becomes_a_full_blueprint():
    bp = build_custom_blueprint(_web_generated(), "fastapi", None)
    assert bp["theme"] == CUSTOM_THEME and bp["backend_family"] == "fastapi"
    ids = [e["id"] for e in bp["endpoints"]]
    assert ids[:2] == ["auth.register", "auth.login"] and "books.create" in ids
    assert bp["files"]["skeleton"][:2] == ["README.md", "backend/requirements.txt"]
    assert "frontend/index.html" in bp["files"]["frontend"]
    assert "frontend/js/catalog.js" in bp["files"]["frontend"]
    assert "frontend/rentals.html" in bp["files"]["frontend"] and "frontend/js/rentals.js" in bp["files"]["frontend"]
    assert bp["ai_purpose"]["uz"] == "Kitob tavsifini yozish"


def test_a_react_contract_gets_react_files():
    bp = build_custom_blueprint(_web_generated(), "express", "react_ts")
    assert bp["frontend_family"] == "react_ts"
    assert "frontend/src/pages/Catalog.tsx" in bp["files"]["frontend"]
    assert bp["frontend_skeleton"]


@pytest.mark.parametrize("breakage", [
    lambda g: g.update(endpoints=g["endpoints"][:1]),                                  # too few
    lambda g: g["endpoints"].append(dict(g["endpoints"][0])),                          # duplicate id
    lambda g: g["endpoints"][0].update(method="PATCHY"),                               # bad method
    lambda g: g["endpoints"][0].update(path="books"),                                  # not /api/
    lambda g: g["endpoints"][0].update(id="auth.login"),                               # reserved
    lambda g: g.update(pages=[]),                                                      # no pages
    lambda g: g.update(pages=["Bad Page"]),                                            # bad stem
    lambda g: g.update(entities={}),                                                   # no entities
])
def test_a_broken_web_contract_is_rejected_with_reasons(breakage):
    g = _web_generated()
    breakage(g)
    with pytest.raises(CustomBlueprintInvalid) as e:
        build_custom_blueprint(g, "flask", None)
    assert e.value.errors


def _bot_generated():
    return {
        "entities": {"note": {"id": "int", "text": "str"}},
        "flows": [
            {"id": "notes.add", "method": "FSM", "path": "fsm:add_note", "auth": False, "request": "matn",
             "response": "saqlandi"},
            {"id": "notes.list", "method": "COMMAND", "path": "/notes", "auth": False, "request": "/notes",
             "response": "ro'yxat"},
            {"id": "notes.remind", "method": "JOB", "path": "job:remind", "auth": False, "request": None,
             "response": "eslatma"},
        ],
        "handlers": ["notes", "reminders"],
    }


def test_a_valid_bot_contract_becomes_a_bot_blueprint():
    bp = build_custom_blueprint(_bot_generated(), "aiogram", None)
    assert bp["kind"] == "bot" and bp["files"]["frontend"] == []
    ids = [e["id"] for e in bp["endpoints"]]
    assert ids[:3] == ["start.menu", "help.show", "admin.stats"] and "notes.add" in ids
    assert "bot/handlers/notes.py" in bp["files"]["backend"] and "bot/handlers/start.py" in bp["files"]["backend"]


def test_a_bot_flow_with_a_wrong_trigger_is_rejected():
    g = _bot_generated()
    g["flows"][1]["path"] = "notes"
    with pytest.raises(CustomBlueprintInvalid):
        build_custom_blueprint(g, "aiogram", None)


# ── the teacher's choices on top of the blueprint ─────────────────────────────

def _members(*levels):
    return [{"student_id": i + 1, "area_levels": lv} for i, lv in enumerate(levels)]


def test_a_chosen_css_framework_is_used_even_when_nobody_studied_it():
    bp = build_custom_blueprint(_web_generated(), "flask", None)
    out = apply_spec(bp, TeamProjectSpec(css="css_sass").model_dump(), _members({}, {}), {})
    assert out["css_framework"]["tag"] == "css_sass"


def test_css_none_means_no_framework_and_auto_rotates():
    bp = build_custom_blueprint(_web_generated(), "flask", None)
    members = _members({"tailwind": "Intermediate"}, {})
    assert "css_framework" not in apply_spec(bp, TeamProjectSpec(css="none").model_dump(), members, {})
    assert apply_spec(bp, TeamProjectSpec(css="auto").model_dump(), members, {})["css_framework"]["tag"] == "css_tailwind"


def test_ai_ticked_adds_the_ai_endpoint_without_an_advanced_member():
    bp = build_custom_blueprint(_web_generated(), "fastapi", None)
    out = apply_spec(bp, TeamProjectSpec(ai=True).model_dump(), _members({"fastapi": "Intermediate"}, {}), {})
    assert out["ai"]["tag"].startswith("ai_") and out["ai"]["purpose_uz"] == "Kitob tavsifini yozish"
    assert out["ai"]["forced"] is True
    assert "ai.assist" in [e["id"] for e in out["endpoints"]]


def test_ai_not_ticked_means_no_ai_endpoint_even_with_an_advanced_member():
    bp = build_custom_blueprint(_web_generated(), "fastapi", None)
    out = apply_spec(bp, TeamProjectSpec().model_dump(), _members({"fastapi": "Advanced"}), {})
    assert "ai" not in out


def test_a_chosen_userbot_is_added_to_a_bot():
    bp = build_custom_blueprint(_bot_generated(), "aiogram", None)
    out = apply_spec(bp, TeamProjectSpec(userbot="userbot_pyrogram").model_dump(), _members({}, {}), {})
    assert out["userbot"]["tag"] == "userbot_pyrogram" and out["userbot"]["forced"] is True


def test_docker_and_tests_flags_are_recorded_and_apply_is_idempotent():
    bp = build_custom_blueprint(_web_generated(), "flask", None)
    spec = TeamProjectSpec(docker_ci=True, tests=True, css="css_bootstrap", ai=True).model_dump()
    once = apply_spec(bp, spec, _members({}, {}), {})
    twice = apply_spec(once, spec, _members({}, {}), {})
    assert once["force"] == {"docker_ci": True, "tests": True}
    assert twice == once


# ── forced pieces reach the tasks ─────────────────────────────────────────────

def _task(i, files, level="Beginner"):
    return {"assign_to_member_index": i, "required_level": level, "title": "t", "description": "d",
            "interface_contract": {"files": list(files)}, "acceptance_criteria": [], "acceptance_criteria_ru": []}


def test_forced_docker_and_tests_reach_non_advanced_tasks():
    from app.services.team_project_planner import augment_plan, skeleton_owner_index
    bp = apply_spec(build_custom_blueprint(_web_generated(), "flask", None),
                    TeamProjectSpec(docker_ci=True, tests=True, css="none").model_dump(), [], {})
    members = _members({"flask": "Intermediate", "python": "Intermediate", "javascript": "Intermediate"},
                       {"javascript": "Intermediate"})
    owner = skeleton_owner_index(members, bp)
    plan = {"tasks": [_task(owner, bp["files"]["skeleton"] + ["backend/routes.py"]),
                      _task(1 - owner, ["frontend/js/catalog.js"])]}
    augment_plan(plan, members, bp)
    owner_task = plan["tasks"][0]
    assert "Dockerfile" in owner_task["interface_contract"]["files"]
    assert any("Dockerfile" in c for c in owner_task["acceptance_criteria"])
    assert any("avtomatik test" in c for c in owner_task["acceptance_criteria"])
    assert not any("avtomatik test" in c for c in plan["tasks"][1]["acceptance_criteria"])


def test_without_force_a_beginner_task_gets_no_docker():
    from app.services.team_project_planner import augment_plan, skeleton_owner_index
    bp = apply_spec(build_custom_blueprint(_web_generated(), "flask", None), TeamProjectSpec(css="none").model_dump(),
                    [], {})
    members = _members({"flask": "Intermediate", "python": "Intermediate"}, {"javascript": "Intermediate"})
    owner = skeleton_owner_index(members, bp)
    plan = {"tasks": [_task(owner, bp["files"]["skeleton"] + ["backend/routes.py"])]}
    augment_plan(plan, members, bp)
    assert "Dockerfile" not in plan["tasks"][0]["interface_contract"]["files"]


def test_a_forced_ai_piece_goes_to_someone_who_studied_the_backend():
    from app.services.team_project_assignment import assign_blueprint
    members = _members({"fastapi": "Intermediate", "python": "Intermediate", "javascript": "Intermediate"},
                       {"javascript": "Intermediate", "html_css": "Intermediate"})
    bp = apply_spec(build_custom_blueprint(_web_generated(), "fastapi", None),
                    TeamProjectSpec(ai=True, css="none").model_dump(), members, {})
    skeleton = assign_blueprint(bp, members)
    holders = [i for i, s in enumerate(skeleton) if bp["ai"]["file"] in s["interface_contract"]["files"]]
    assert holders == [0]


def test_a_forced_userbot_goes_to_someone_who_can_write_the_bot():
    from app.services.team_project_assignment import assign_blueprint
    members = _members({"aiogram": "Intermediate", "python": "Intermediate"}, {"aiogram": "Intermediate", "python": "Intermediate"})
    bp = apply_spec(build_custom_blueprint(_bot_generated(), "aiogram", None),
                    TeamProjectSpec(userbot="userbot_telethon").model_dump(), members, {})
    skeleton = assign_blueprint(bp, members)
    assert any(bp["userbot"]["file"] in s["interface_contract"]["files"] for s in skeleton)
