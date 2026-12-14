"""Teacher-written FRONTEND-ONLY team projects ("Backend yo'q"): a static site (HTML, CSS, vanilla JavaScript,
data in localStorage, public APIs via fetch). Every member gets a frontend piece, there is no API contract,
nothing counts toward the backend side of the Full Stack certificate, and every other option is unchanged."""
import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models.team_project import TeamProjectTask, TeamProjectTeam
from app.schemas.team_project import TeamProjectSpec
from app.services.team_project_custom import (
    CUSTOM_THEME, STATIC_FAMILY, CustomBlueprintInvalid, apply_spec, build_custom_blueprint, contract_prompt,
    stacks_for_spec,
)

from tests.test_team_project_custom_create import BASE, _full_skills, _no_spawn, _setup, _spec_body


# ── schema ───────────────────────────────────────────────────────────────────

def test_backend_none_is_accepted_with_frontend_tests():
    spec = TeamProjectSpec(backend="none", frontend="vanilla", css="css_sass", tests=True)
    assert spec.backend == "none" and spec.tests is True
    assert TeamProjectSpec(backend="none").frontend == "auto"


@pytest.mark.parametrize("extra, word", [
    ({"ai": True}, "AI"),
    ({"docker_ci": True}, "Docker"),
    ({"userbot": "userbot_telethon"}, "Userbot"),
    ({"frontend": "react_ts"}, "React"),
])
def test_backend_none_rejects_what_needs_a_backend(extra, word):
    with pytest.raises(ValidationError) as err:
        TeamProjectSpec(backend="none", **extra)
    assert word in str(err.value) and "backend" in str(err.value).lower()


def test_other_backends_keep_their_options():
    spec = TeamProjectSpec(backend="flask", ai=True, docker_ci=True, tests=True)
    assert spec.ai and spec.docker_ci


# ── spec -> stack ─────────────────────────────────────────────────────────────

def test_backend_none_gives_the_static_stack_only():
    keys = [s["key"] for s in stacks_for_spec(TeamProjectSpec(backend="none"))]
    assert keys == ["static"]


def test_the_static_stack_is_never_picked_for_auto_teams():
    from app.services.team_project_constants import TECH_STACKS, TECH_STACKS_BY_KEY
    assert "static" not in [s["key"] for s in TECH_STACKS]
    assert TECH_STACKS_BY_KEY["static"]["kind"] == "static"
    assert "static" not in [s["key"] for s in stacks_for_spec(TeamProjectSpec())]


# ── contract -> blueprint ─────────────────────────────────────────────────────

def _static_generated():
    return {"entities": {"book": {"key": "str", "title": "str", "shelf": "str", "rating": "int", "note": "str"}},
            "pages": ["search", "shelves", "stats"]}


def test_a_static_contract_becomes_a_frontend_only_blueprint():
    bp = build_custom_blueprint(_static_generated(), STATIC_FAMILY, None)
    assert bp["kind"] == "static" and bp["theme"] == CUSTOM_THEME
    assert bp["endpoints"] == [] and bp["base_url"] is None and bp["files"]["backend"] == []
    files = [f for group in bp["files"].values() for f in group]
    assert all(f == "README.md" or f.startswith("frontend/") for f in files)
    assert "frontend/js/search.js" in files and "frontend/stats.html" in files and "frontend/js/stats.js" in files
    assert "frontend/js/app.js" in bp["files"]["frontend"]
    assert not any("login" in f or "auth" in f or "api.js" in f for f in files)
    assert "backend" not in bp["run"]


def test_a_static_contract_needs_pages():
    with pytest.raises(CustomBlueprintInvalid):
        build_custom_blueprint({"entities": {"book": {"title": "str"}}, "pages": ["search"]}, STATIC_FAMILY, None)
    with pytest.raises(CustomBlueprintInvalid):
        build_custom_blueprint({"entities": {"book": {"title": "str"}}, "pages": ["app", "stats"]}, STATIC_FAMILY, None)


def test_the_static_contract_prompt_asks_for_no_server():
    prompt = contract_prompt("Kitob javoni", "Open Library qidiruvi, javonlar", STATIC_FAMILY, None, 2)
    assert "localStorage" in prompt and "backend" in prompt.lower()
    assert '"endpoints"' not in prompt and "/api/" not in prompt


def test_apply_spec_on_a_static_blueprint_adds_css_only():
    bp = build_custom_blueprint(_static_generated(), STATIC_FAMILY, None)
    out = apply_spec(bp, TeamProjectSpec(backend="none", css="css_sass", tests=True).model_dump(),
                     [{"student_id": 1, "area_levels": {}}], {})
    assert out["css_framework"]["tag"] == "css_sass"
    assert "ai" not in out and "userbot" not in out
    assert out["force"] == {"tests": True}


# ── the split ─────────────────────────────────────────────────────────────────

def _js_member(i, lead=False, level="Intermediate"):
    return {"student_id": i + 1, "full_name": f"M{i}", "level": level, "is_lead": lead,
            "area_levels": {"javascript": level, "html_css": level, "css_frameworks": level},
            "summary": "HTML, CSS, SASS, Bootstrap, Tailwind, JavaScript", "has_python": False}


def _members2():
    return [_js_member(0, lead=True), _js_member(1)]


def _bp(**spec):
    bp = build_custom_blueprint(_static_generated(), STATIC_FAMILY, None)
    return apply_spec(bp, TeamProjectSpec(backend="none", **spec).model_dump(), _members2(), {})


def test_two_members_each_get_a_frontend_piece():
    from app.services.fullstack_certificate import task_layer
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import _validate_blueprint_rules
    bp = _bp(css="css_tailwind")
    tasks = assign_blueprint(bp, _members2())
    assert len(tasks) == 2
    for t in tasks:
        c = t["interface_contract"]
        assert task_layer(c) == "frontend"
        assert c["produces"] == [] and c["consumes"] == []
        assert any(f.startswith("frontend/js/") for f in c["files"])     # everybody writes JavaScript
        assert all(f == "README.md" or f.startswith("frontend/") for f in c["files"])
    assert _validate_blueprint_rules(tasks, _members2(), bp) == []


def test_augment_adds_no_backend_criteria_and_frontend_tests_when_ticked():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import augment_plan
    members = [_js_member(0, lead=True, level="Advanced"), _js_member(1, level="Advanced")]
    bp = build_custom_blueprint(_static_generated(), STATIC_FAMILY, None)
    bp = apply_spec(bp, TeamProjectSpec(backend="none", css="none", tests=True).model_dump(), members, {})
    tasks = assign_blueprint(bp, members)
    for t in tasks:
        t.update(acceptance_criteria=[], acceptance_criteria_ru=[])
    plan = {"tasks": tasks}
    augment_plan(plan, members, bp)
    files = [f for t in tasks for f in t["interface_contract"]["files"]]
    crit = " ".join(c for t in tasks for c in t["acceptance_criteria"])
    assert "Dockerfile" not in files and "openapi.yaml" not in files
    assert not any(f.startswith("backend/") for f in files)
    assert "Backend tayyor" not in crit and "base_url" not in crit
    assert any(f.startswith("frontend/tests/") and f.endswith(".test.js") for f in files)
    assert "avtomatik test" in crit and "pytest" not in crit


def test_without_tests_a_static_task_gets_no_test_files():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import augment_plan
    members = [_js_member(0, lead=True, level="Advanced"), _js_member(1, level="Advanced")]
    bp = _bp(css="none")
    tasks = assign_blueprint(bp, members)
    augment_plan({"tasks": tasks}, members, bp)
    assert not any("tests/" in f for t in tasks for f in t["interface_contract"]["files"])


# ── text prompts ─────────────────────────────────────────────────────────────

def test_the_task_text_prompt_says_there_is_no_backend():
    from app.services.team_project_assignment import assign_blueprint, build_text_prompt
    from app.services.team_project_constants import TECH_STACKS_BY_KEY
    bp = _bp(css="css_tailwind")
    members = _members2()
    prompt = build_text_prompt("Kitob javoni", TECH_STACKS_BY_KEY["static"], members, bp, assign_blueprint(bp, members))
    assert "backend yo'q" in prompt.lower() and "localStorage" in prompt


def test_the_review_prompt_does_not_expect_a_server():
    from app.models.team_project import TeamProjectTask as Task
    from app.services.team_project_task_review import _build_task_review_prompt
    task = Task(title="Qidiruv", description="Open Library", acceptance_criteria_json="[]",
                interface_contract_json=json.dumps({"files": ["frontend/js/search.js"]}))
    assert "backend yo'q" in _build_task_review_prompt(task, "", {"kind": "static"}).lower()
    assert "backend yo'q" not in _build_task_review_prompt(task, "", {"kind": "web"}).lower()
    assert "backend yo'q" not in _build_task_review_prompt(task, "").lower()


def test_the_lead_message_for_a_static_site_has_no_backend():
    from app.services.team_project_integration import LEAD_MESSAGE, lead_message
    msg = lead_message("static")
    assert msg != LEAD_MESSAGE and "backend +" not in msg and "index.html" in msg
    assert lead_message("vanilla") == LEAD_MESSAGE


# ── end to end ───────────────────────────────────────────────────────────────

def _js_skills_for(levels="Intermediate"):
    async def _skills(db, student_ids):
        from app.services.team_project_skills import AreaSkill
        return {sid: {"javascript": AreaSkill(levels, 1.0), "html_css": AreaSkill(levels, 1.0),
                      "css_frameworks": AreaSkill(levels, 1.0)} for sid in student_ids}
    return _skills


async def test_api_rejects_backend_none_with_ai(async_client, db_session):
    headers, gid, ids, _t = await _setup(async_client, db_session, "fo_ai", n=2)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, backend="none", ai=True), headers=headers)
    assert res.status_code == 422


async def test_a_two_member_frontend_only_project_gets_two_frontend_tasks(async_client, db_session):
    from app.services.fullstack_certificate import task_layer
    from app.services.team_project_planner import generate_plan_for_team
    from app.services.team_project_service import fullstack_history_by_student
    headers, gid, ids, _t = await _setup(async_client, db_session, "fo", n=2)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, frontend="vanilla", backend="none",
                                                             css="css_sass"), headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    assert team.tech_stack == "static"
    prompts = []

    async def _ai(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "{}", _static_generated(), "groq", []
        tasks = [{"index": i, "title": f"Qism {i}", "title_ru": f"Часть {i}", "description": "Aniq tavsif " * 4,
                  "description_ru": "Подробное описание " * 4, "acceptance_criteria": ["Mezon bir", "Mezon ikki"],
                  "acceptance_criteria_ru": ["Критерий один", "Критерий два"]} for i in range(2)]
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}
        return json.dumps(parsed), parsed, "groq", []

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_js_skills_for()):
        await generate_plan_for_team(db_session, team.id)

    await db_session.refresh(team)
    contract = json.loads(team.shared_contract_json)
    assert contract["kind"] == "static" and contract["endpoints"] == []
    assert contract["css_framework"]["tag"] == "css_sass"
    tasks = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalars().all()
    assert len(tasks) == 2
    assert {t.assigned_student_id for t in tasks} == set(ids)
    layers = [task_layer(json.loads(t.interface_contract_json)) for t in tasks]
    assert layers == ["frontend", "frontend"]
    crit = " ".join(c for t in tasks for c in json.loads(t.acceptance_criteria_json))
    assert "SASS" in crit and "Backend tayyor" not in crit
    # Full Stack history: a static team never counts as a backend family
    history = await fullstack_history_by_student(db_session, ids)
    assert all(not any(tag.startswith("family:") for tag in h) for h in history.values())
    assert all("css_sass" in h for h in history.values())


async def test_a_static_team_never_counts_as_a_backend_stack():
    from types import SimpleNamespace
    from app.services import fullstack_certificate as fc
    team = SimpleNamespace(tech_stack="static", project_title="Kitob javoni", submitted_at=None)
    task = SimpleNamespace(title="t", ai_score=95, reviewed_at=None)
    project = SimpleNamespace(grade="A", github_url="https://github.com/x/y")

    async def _q(db, sid, layer=None):
        return [(task, team, project)]
    with patch.object(fc, "_qualifying", new=_q), patch.object(fc, "_evidence", new=lambda *a: {}):
        res = await fc._check_stacks(None, 1)
    assert not any(i["done"] for i in res.items)
