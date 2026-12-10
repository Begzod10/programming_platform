"""Full Stack phase 2 PR-C: React + TypeScript stacks (react_fastapi, react_express)."""
import random

import pytest

from app.services.team_project_assignment import assign_blueprint, build_text_prompt
from app.services.team_project_blueprints import (
    BLUEPRINTS, _THEMES, backend_family, get_blueprint, lesson_needs,
)
from app.services.team_project_constants import SKILL_AREAS, TECH_STACKS, TECH_STACKS_BY_KEY
from app.services.team_project_planner import validate_plan
from app.services.team_project_service import pick_stacks_for_teams, stack_fits
from app.services.team_project_skills import AreaSkill

REACT_STACKS = ("react_fastapi", "react_express")
LEVELS = ["Beginner", "Intermediate", "Advanced"]


def skills(**areas):
    return {a: AreaSkill(areas.get(a, "Beginner"), 0.0) for a in SKILL_AREAS}


REACT_TS = skills(javascript="Advanced", react="Intermediate", typescript="Intermediate")
REACT_ONLY = skills(javascript="Advanced", react="Advanced")
JS_ONLY = skills(javascript="Intermediate")
REACT_TS_FASTAPI = skills(javascript="Advanced", react="Advanced", typescript="Advanced", fastapi="Advanced", python="Advanced")
REACT_TS_NODE = skills(javascript="Advanced", react="Advanced", typescript="Advanced", node="Advanced")
JS_FASTAPI = skills(javascript="Advanced", fastapi="Intermediate", python="Intermediate")


# ── stacks and who gets them ────────────────────────────────────────────────

def test_react_stacks_are_declared():
    for key, family in (("react_fastapi", "fastapi"), ("react_express", "express")):
        s = TECH_STACKS_BY_KEY[key]
        assert s["kind"] == "web" and s["frontend_family"] == "react_ts"
        assert s["requires"]["frontend"] == ["react", "typescript"]
        assert backend_family(key) == family
    assert backend_family("vanilla") == "flask" and backend_family("express") == "express"


def test_react_stack_needs_half_the_team_with_react_and_typescript_and_a_backend_member():
    rf = TECH_STACKS_BY_KEY["react_fastapi"]
    assert stack_fits(rf, [REACT_TS_FASTAPI, JS_ONLY])
    assert stack_fits(rf, [REACT_TS, JS_FASTAPI])
    assert not stack_fits(rf, [REACT_ONLY, JS_FASTAPI])                 # React without TypeScript
    assert not stack_fits(rf, [REACT_TS, JS_ONLY, JS_ONLY, JS_FASTAPI])  # only a quarter
    assert not stack_fits(rf, [REACT_TS, REACT_TS])                       # nobody for the backend
    assert stack_fits(TECH_STACKS_BY_KEY["react_express"], [REACT_TS_NODE, JS_ONLY])


def test_an_eligible_team_gets_react_whatever_was_drawn():
    for seed in range(10):
        pick = pick_stacks_for_teams([[REACT_TS_FASTAPI, JS_FASTAPI]], [TECH_STACKS_BY_KEY["vanilla"]],
                                     rng=random.Random(seed))[0]
        assert pick["key"] == "react_fastapi"
    both = {pick_stacks_for_teams([[REACT_TS_FASTAPI, REACT_TS_NODE]], [TECH_STACKS_BY_KEY["django"]],
                                  rng=random.Random(s))[0]["key"] for s in range(20)}
    assert both == set(REACT_STACKS)


def test_a_team_without_react_keeps_the_old_choice():
    assert pick_stacks_for_teams([[JS_FASTAPI, JS_ONLY]], [TECH_STACKS_BY_KEY["fastapi"]])[0]["key"] == "fastapi"
    keys = {s["key"] for s in TECH_STACKS}
    assert {"vanilla", "express", "django", "fastapi", "aiogram"} <= keys


# ── blueprint ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("theme", sorted(_THEMES))
@pytest.mark.parametrize("stack", REACT_STACKS)
def test_react_blueprint_keeps_the_api_and_swaps_the_frontend(theme, stack):
    bp = get_blueprint(theme, stack)
    plain = get_blueprint(theme, "fastapi" if stack == "react_fastapi" else "express")
    assert bp["endpoints"] == plain["endpoints"]
    assert bp["files"]["backend"] == plain["files"]["backend"] and bp["files"]["skeleton"] == plain["files"]["skeleton"]
    assert bp["frontend_family"] == "react_ts"
    fe = bp["files"]["frontend"]
    assert all(f.startswith("frontend/") for f in fe)
    assert not any(f.startswith("frontend/js/") or f.endswith(".js") for f in fe)
    for f in ("frontend/package.json", "frontend/tsconfig.json", "frontend/vite.config.ts", "frontend/index.html",
              "frontend/src/main.tsx", "frontend/src/App.tsx", "frontend/src/api.ts", "frontend/src/pages/Login.tsx"):
        assert f in fe, f
    assert set(bp["frontend_skeleton"]) <= set(fe) and "frontend/src/App.tsx" in bp["frontend_skeleton"]
    assert sum(f.startswith("frontend/src/pages/") and f.endswith(".tsx") for f in fe) >= 2
    assert len(fe) == len(set(fe))
    assert "npm run dev" in bp["run"]["frontend"]
    assert bp["requires"]["frontend"] == []
    assert plain.get("frontend_family") in (None, "vanilla")       # the vanilla blueprint is untouched


def test_lesson_needs_for_react_have_no_vanilla_dom_lessons():
    assert lesson_needs("booking", "fastapi", "react_ts")["frontend"] == []
    assert lesson_needs("booking", "fastapi")["frontend"]           # vanilla keeps its lessons
    assert lesson_needs("booking", "fastapi", "react_ts")["backend"] == lesson_needs("booking", "fastapi")["backend"]


# ── split among members ─────────────────────────────────────────────────────

def member(i, rng=None, **areas):
    levels = {a: "Beginner" for a in SKILL_AREAS}
    levels.update(areas)
    return {"student_id": i, "full_name": f"S{i}", "level": (rng or random).choice(LEVELS), "summary": "",
            "is_lead": i == 0, "area_levels": levels,
            "has_python": any(levels[a] != "Beginner" for a in ("python", "flask", "django", "fastapi", "aiogram"))}


def _with_text(tasks):
    for t in tasks:
        t.update(title="T", title_ru="Т", description="x" * 200, description_ru="я" * 200,
                 acceptance_criteria=["a", "b"], acceptance_criteria_ru=["а", "б"])
    return {"project_title": "p", "project_description": "d", "tasks": tasks}


@pytest.mark.parametrize("stack", REACT_STACKS)
@pytest.mark.parametrize("theme", ["booking", "online_shop", "crm", "dashboard"])
def test_react_split_is_valid_and_tsx_goes_only_to_react_or_ts_members(theme, stack):
    from app.services.team_project_assignment import AssignmentImpossible
    bp = get_blueprint(theme, stack)
    backend = "fastapi" if stack == "react_fastapi" else "node"
    rng = random.Random(f"{theme}{stack}")
    checked = 0
    for _ in range(60):
        n = rng.choice([2, 3, 4, 5])
        members = [member(0, rng, javascript="Advanced", react="Advanced", typescript="Advanced", **{backend: "Advanced"})]
        for i in range(1, n):
            areas = {a: rng.choice(LEVELS[1:]) for a in ("javascript", "react", "typescript", "html_css", backend)
                     if rng.random() < .5}
            members.append(member(i, rng, **areas))
        try:
            tasks = assign_blueprint(bp, members)
        except AssignmentImpossible:
            continue
        checked += 1
        plan = _with_text(tasks)
        assert validate_plan(plan, members, require_level_match=True, blueprint=bp) == []
        fskel = set(bp["frontend_skeleton"])
        holders = [t for t in tasks if fskel & set(t["interface_contract"]["files"])]
        assert len(holders) == 1 and fskel <= set(holders[0]["interface_contract"]["files"])
        for t in tasks:
            m = members[t["assign_to_member_index"]]
            code = [f for f in t["interface_contract"]["files"] if f.startswith("frontend/") and f.endswith((".ts", ".tsx"))]
            if code:
                assert m["area_levels"]["react"] != "Beginner" or m["area_levels"]["typescript"] != "Beginner"
    assert checked >= 5


def test_validate_rejects_tsx_for_a_javascript_only_member():
    bp = get_blueprint("booking", "react_fastapi")
    members = [member(0, javascript="Advanced", react="Advanced", typescript="Advanced", fastapi="Advanced"),
               member(1, javascript="Advanced")]
    tasks = assign_blueprint(bp, [members[0], member(1, javascript="Advanced", react="Advanced", typescript="Advanced")])
    page = next(f for t in tasks for f in t["interface_contract"]["files"] if f.startswith("frontend/src/pages/") and f.endswith(".tsx")
                and t["assign_to_member_index"] == 1)
    plan = _with_text(tasks)
    errors = validate_plan(plan, members, require_level_match=False, blueprint=bp)
    assert any(page in e or "React" in e for e in errors)


def test_text_prompt_speaks_react_and_does_not_forbid_typescript():
    bp = get_blueprint("booking", "react_fastapi")
    members = [member(0, javascript="Advanced", react="Advanced", typescript="Advanced", fastapi="Advanced"),
               member(1, javascript="Advanced", react="Intermediate", typescript="Intermediate")]
    prompt = build_text_prompt("Booking", TECH_STACKS_BY_KEY["react_fastapi"], members, bp, assign_blueprint(bp, members))
    assert "React" in prompt and "TypeScript" in prompt and "frontend/src/pages" in prompt
    assert "(Redux, TypeScript" not in prompt
    vanilla = get_blueprint("booking", "fastapi")
    vm = [member(0, javascript="Advanced", fastapi="Advanced"), member(1, javascript="Advanced")]
    assert "TypeScript" in build_text_prompt("Booking", TECH_STACKS_BY_KEY["fastapi"], vm, vanilla, assign_blueprint(vanilla, vm))


def test_vanilla_blueprints_are_unchanged():
    assert all(k[1] in ("flask", "express", "django", "fastapi", "aiogram") for k in BLUEPRINTS)
    assert get_blueprint("booking", "vanilla")["files"]["frontend"][1] == "frontend/js/booking_form.js"


def test_react_only_member_without_typescript_gets_no_tsx():
    bp = get_blueprint("booking", "react_fastapi")
    members = [member(0, javascript="Advanced", react="Advanced", typescript="Advanced", fastapi="Advanced"),
               member(1, javascript="Advanced", react="Advanced")]
    tasks = assign_blueprint(bp, members)
    mine = next(t for t in tasks if t["assign_to_member_index"] == 1)["interface_contract"]["files"]
    assert not any(f.endswith((".ts", ".tsx")) for f in mine)


def test_react_plan_gets_typing_and_run_criteria():
    from app.services.team_project_planner import augment_plan
    bp = get_blueprint("booking", "react_fastapi")
    members = [member(0, javascript="Advanced", react="Advanced", typescript="Advanced", fastapi="Advanced"),
               member(1, javascript="Advanced", react="Advanced", typescript="Advanced")]
    plan = _with_text(assign_blueprint(bp, members))
    augment_plan(plan, members, bp)
    tsx_tasks = [t for t in plan["tasks"] if any(f.endswith(".tsx") for f in t["interface_contract"]["files"])]
    assert tsx_tasks and all(any("any" in c and "TypeScript" in c for c in t["acceptance_criteria"]) for t in tsx_tasks)
    fs_owner = next(t for t in plan["tasks"] if "frontend/src/App.tsx" in t["interface_contract"]["files"])
    assert any("npm run dev" in c for c in fs_owner["acceptance_criteria"])
    assert all(len(t["acceptance_criteria"]) == len(t["acceptance_criteria_ru"]) for t in plan["tasks"])
    vanilla = get_blueprint("booking", "fastapi")
    vm = [member(0, javascript="Advanced", fastapi="Advanced"), member(1, javascript="Advanced")]
    vplan = _with_text(assign_blueprint(vanilla, vm))
    augment_plan(vplan, vm, vanilla)
    assert not any("TypeScript" in c for t in vplan["tasks"] for c in t["acceptance_criteria"])


# ── skill signals ───────────────────────────────────────────────────────────

def test_react_and_typescript_signals():
    from app.services.skill_signals import detect_skill_signals
    paths = ["frontend/package.json", "frontend/tsconfig.json", "frontend/src/App.tsx", "frontend/src/api.ts"]
    tags = detect_skill_signals(paths)
    assert "react" in tags and "typescript" in tags
    assert "typescript" not in detect_skill_signals(["frontend/src/App.tsx"])          # no tsconfig
    assert "typescript" not in detect_skill_signals(["tsconfig.json", "src/types.d.ts"])  # only declarations
    assert "react" in detect_skill_signals(["src/App.jsx"])
    assert "react" in detect_skill_signals(["src/main.js"], "import React from 'react'")
    assert not {"react", "typescript"} & set(detect_skill_signals(["node_modules/x/index.tsx", "node_modules/x/tsconfig.json"]))
    assert not {"react", "typescript"} & set(detect_skill_signals(["frontend/js/app.js", "frontend/index.html"]))


async def test_react_and_typescript_need_ai_confirmation(monkeypatch):
    from app.services import skill_signals as ss

    async def fake_chain(prompt, **kw):
        assert "react" in prompt and "typescript" in prompt
        return "", {"confirmed": ["react"]}, "x", 1
    monkeypatch.setattr(ss, "call_chain", fake_chain)
    snap = {"all_paths": ["tsconfig.json", "src/App.tsx"], "content_text": ""}
    out = await ss.evaluate_skills(snap)
    assert out["confirmed"] == ["react"] and set(out["detected"]) >= {"react", "typescript"}


def test_snapshot_reads_tsx_files():
    from app.services.github_repo_service import _priority_score
    assert _priority_score("frontend/src/pages/Bookings.tsx") < 9
    assert _priority_score("frontend/src/App.jsx") < 9


# ── certificate ─────────────────────────────────────────────────────────────

from app.services import fullstack_certificate as fc  # noqa: E402
from tests.fullstack_helpers import make_student, make_team  # noqa: E402
from app.models.team_project import TaskStatus  # noqa: E402


def _req(reqs, key):
    return next(r for r in reqs if r["key"] == key)


def _task(sid, area="react", **kw):
    d = dict(student_id=sid, level="Advanced", ai_score=90, status=TaskStatus.approved, skill_area=area, files=None)
    d.update(kw)
    return d


async def test_react_ts_requirement_needs_two_tasks_in_two_projects(async_client, db_session):
    s = await make_student(async_client, "rt_s")
    t = await make_student(async_client, "rt_t")
    r = _req(await fc.compute_requirements(db_session, s), "react_ts")
    assert r["locked"] is False and r["done"] is False and r["progress"] == "0/2"

    both = ["react", "typescript"]
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_fastapi",
                    tasks=[_task(s, skills=both), _task(s, skills=both)])
    r = _req(await fc.compute_requirements(db_session, s), "react_ts")
    assert r["done"] is False and r["progress"] == "1/2"          # same project twice

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_express",
                    tasks=[_task(s, skills=["react"])])           # TypeScript not confirmed
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_express",
                    tasks=[_task(s, skills=both, ai_score=80)])   # weak score
    assert _req(await fc.compute_requirements(db_session, s), "react_ts")["progress"] == "1/2"

    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_express",
                    tasks=[_task(s, skills=both)])
    r = _req(await fc.compute_requirements(db_session, s), "react_ts")
    assert r["done"] is True and r["progress"] == "2/2" and len(r["evidence"]) == 2


async def test_stacks_counts_backend_families_not_stack_keys(async_client, db_session):
    s = await make_student(async_client, "rs_s")
    t = await make_student(async_client, "rs_t")
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="fastapi", tasks=[_task(s, "fastapi")])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_fastapi", tasks=[_task(s, "fastapi")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False and r["progress"] == "1/4"
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_express", tasks=[_task(s, "node")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False and r["progress"] == "2/4"
    assert [i["label"] for i in r["items"] if i["done"]] == ["FastAPI", "Node/Express"]
