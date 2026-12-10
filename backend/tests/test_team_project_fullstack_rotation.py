"""Team projects hand out every Full Stack option over time: the backend family, the CSS framework, the AI
provider and the userbot library a team gets rotate towards what its members have not had yet."""
import json
import random

import pytest

from app.services.team_project_assignment import assign_blueprint, build_text_prompt
from app.services.team_project_blueprints import (
    add_ai_feature, add_css_framework, add_userbot_feature, get_blueprint,
)
from app.services.team_project_constants import (
    AI_PROVIDER_OPTIONS, AREA_COURSES, CSS_FRAMEWORK_OPTIONS, LEVEL_AREAS, SKILL_AREAS, TECH_STACKS_BY_KEY,
    USERBOT_OPTIONS, course_in_area,
)
from app.services.team_project_planner import _member_area_table, augment_plan, validate_plan
from app.services.team_project_service import pick_stacks_for_teams
from app.services.team_project_skills import AreaSkill


def member(i, **areas):
    levels = {a: "Beginner" for a in LEVEL_AREAS}
    levels.update(areas)
    return {"student_id": i, "full_name": f"S{i}", "level": "Advanced", "summary": "", "is_lead": i == 0,
            "area_levels": levels,
            "has_python": any(levels[a] != "Beginner" for a in ("python", "flask", "django", "fastapi", "aiogram"))}


def skills(**areas):
    return {a: AreaSkill(areas.get(a, "Beginner"), 0.0) for a in LEVEL_AREAS}


def _with_text(tasks):
    for t in tasks:
        t.update(title="T", title_ru="Т", description="x" * 200, description_ru="я" * 200,
                 acceptance_criteria=["a", "b"], acceptance_criteria_ru=["а", "б"])
    return {"project_title": "p", "project_description": "d", "tasks": tasks}


# ── course areas ────────────────────────────────────────────────────────────

def test_tool_areas_map_to_the_real_courses():
    assert course_in_area("Tailwind CSS Asoslari", "tailwind")
    assert course_in_area("Bootstrap 5 Asoslari", "bootstrap")
    assert course_in_area("SASS/SCSS Asoslari", "sass")
    assert course_in_area("Telethon: Telegram Userbot va MTProto", "telethon")
    assert course_in_area("Pyrogram: Zamonaviy Telegram Client Kutubxonasi", "pyrogram")
    assert not course_in_area("Tailwind CSS Asoslari", "bootstrap")
    # tool areas are levels only: never a task skill_area
    for area in ("tailwind", "bootstrap", "sass", "telethon", "pyrogram"):
        assert area in LEVEL_AREAS and area in AREA_COURSES and area not in SKILL_AREAS


def test_member_table_lists_only_task_areas():
    table = _member_area_table([member(0, javascript="Advanced", tailwind="Advanced", telethon="Intermediate")])
    assert "javascript=Advanced" in table and "tailwind" not in table and "telethon" not in table


async def test_build_skill_levels_includes_tool_areas(async_client, db_session):
    from app.services.team_project_skills import build_skill_levels
    from tests.fullstack_helpers import make_student
    s = await make_student(async_client, "lvl")
    levels = (await build_skill_levels(db_session, [s]))[s]
    assert {"tailwind", "bootstrap", "sass", "telethon", "pyrogram"} <= set(levels)


# ── backend rotation ────────────────────────────────────────────────────────

ALL_BACKENDS = dict(javascript="Advanced", flask="Advanced", python="Advanced", django="Advanced",
                    fastapi="Advanced", node="Advanced")


def test_stack_rotates_to_the_family_members_lack():
    team = [skills(**ALL_BACKENDS), skills(**ALL_BACKENDS)]
    drawn = [TECH_STACKS_BY_KEY["vanilla"]]
    had = [[{"family:flask", "family:fastapi", "family:express"}, {"family:flask", "family:fastapi", "family:express"}]]
    for seed in range(10):
        pick = pick_stacks_for_teams([team], drawn, rng=random.Random(seed), past=had)[0]
        assert pick["key"] == "django"


def test_stack_rotation_prefers_react_only_among_equally_missing_families():
    team = [skills(**ALL_BACKENDS, react="Advanced", typescript="Advanced") for _ in range(2)]
    had = [[{"family:django", "family:flask"}] * 2]
    for seed in range(10):
        pick = pick_stacks_for_teams([team], [TECH_STACKS_BY_KEY["django"]], rng=random.Random(seed), past=had)[0]
        assert pick["key"] in ("react_fastapi", "react_express")


def test_stack_rotation_only_offers_stacks_the_team_can_do():
    team = [skills(javascript="Advanced", flask="Advanced", python="Advanced"), skills(javascript="Advanced")]
    had = [[{"family:flask"}, {"family:flask"}]]
    assert pick_stacks_for_teams([team], [TECH_STACKS_BY_KEY["django"]], past=had)[0]["key"] == "vanilla"


def test_a_drawn_bot_stack_that_fits_is_kept():
    team = [skills(**ALL_BACKENDS, aiogram="Advanced")] * 2
    pick = pick_stacks_for_teams([team], [TECH_STACKS_BY_KEY["aiogram"]], past=[[set(), set()]])[0]
    assert pick["key"] == "aiogram"


async def test_history_reads_families_and_given_options(async_client, db_session):
    from app.services.team_project_service import fullstack_history_by_student
    from tests.fullstack_helpers import make_student, make_team
    s = await make_student(async_client, "hs")
    t = await make_student(async_client, "ht")
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_express", tasks=[])
    team.shared_contract_json = json.dumps({"css_framework": {"tag": "css_bootstrap"}, "ai": {"tag": "ai_groq"}})
    bot = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="aiogram", tasks=[])
    bot.shared_contract_json = json.dumps({"userbot": {"tag": "userbot_pyrogram"}})
    await db_session.commit()
    hist = await fullstack_history_by_student(db_session, [s])
    assert hist[s] == {"family:express", "css_bootstrap", "ai_groq", "userbot_pyrogram"}
    assert "userbot_pyrogram" not in (await fullstack_history_by_student(db_session, [s], exclude_team_id=bot.id))[s]


# ── CSS framework per team ──────────────────────────────────────────────────

def _web_team():
    return [member(0, javascript="Advanced", html_css="Advanced", tailwind="Advanced", bootstrap="Intermediate",
                   sass="Intermediate"),
            member(1, javascript="Intermediate", flask="Advanced", python="Advanced"),
            member(2, javascript="Advanced", html_css="Intermediate")]


def test_css_framework_goes_to_the_one_members_lack():
    members = _web_team()
    bp = add_css_framework(get_blueprint("recipes", "vanilla"), members, {0: {"css_tailwind"}, 2: {"css_tailwind"}})
    assert bp["css_framework"]["tag"] in ("css_bootstrap", "css_sass")
    bp2 = add_css_framework(get_blueprint("recipes", "vanilla"), members,
                            {0: {"css_tailwind", "css_bootstrap"}, 1: {"css_bootstrap"}})
    assert bp2["css_framework"]["tag"] == "css_sass"
    assert add_css_framework(bp2, members, {}) == bp2                                # idempotent


def test_css_framework_needs_a_member_who_studied_it():
    members = [member(0, javascript="Advanced", bootstrap="Intermediate"), member(1, flask="Advanced", python="Advanced")]
    bp = add_css_framework(get_blueprint("recipes", "vanilla"), members, {0: {"css_bootstrap"}})
    assert bp["css_framework"]["tag"] == "css_bootstrap"                             # the only one anybody learned
    none = add_css_framework(get_blueprint("recipes", "vanilla"), [member(0, javascript="Advanced")], {})
    assert "css_framework" not in none


def test_no_css_framework_for_bots():
    bp = get_blueprint("quiz_bot", "aiogram")
    assert add_css_framework(bp, _web_team(), {}) == bp


def test_css_framework_reaches_the_prompt_and_the_styling_tasks():
    members = _web_team()
    bp = add_css_framework(get_blueprint("recipes", "vanilla"), members, {0: {"css_tailwind", "css_bootstrap"}})
    assert bp["css_framework"]["tag"] == "css_sass"
    tasks = assign_blueprint(bp, members)
    prompt = build_text_prompt("Retseptlar", TECH_STACKS_BY_KEY["vanilla"], members, bp, tasks)
    assert "SASS" in prompt
    plan = _with_text(tasks)
    augment_plan(plan, members, bp)
    styled = [t for t in plan["tasks"] if any(f.startswith("frontend/") for f in t["interface_contract"]["files"])]
    assert styled and all(any("SASS" in c for c in t["acceptance_criteria"]) for t in styled)
    assert all(len(t["acceptance_criteria"]) == len(t["acceptance_criteria_ru"]) for t in plan["tasks"])


# ── AI provider per team ────────────────────────────────────────────────────

def test_ai_provider_rotates_to_one_the_backend_members_lack():
    members = _web_team()
    bp = add_ai_feature(get_blueprint("recipes", "vanilla"), members, {1: {"ai_openai", "ai_groq", "ai_gemini"}})
    assert bp["ai"]["tag"] == "ai_anthropic" and bp["ai"]["provider_label"] == "Anthropic"
    default = add_ai_feature(get_blueprint("recipes", "vanilla"), members)
    assert default["ai"]["tag"] in {o["tag"] for o in AI_PROVIDER_OPTIONS}


@pytest.mark.parametrize("opt", AI_PROVIDER_OPTIONS, ids=lambda o: o["tag"])
def test_ai_rule_and_criteria_name_the_provider_and_the_mock(opt):
    from app.services.team_project_planner import ai_rule
    members = _web_team()
    others = {o["tag"] for o in AI_PROVIDER_OPTIONS} - {opt["tag"]}
    bp = add_ai_feature(get_blueprint("recipes", "vanilla"), members, {1: others})
    assert bp["ai"]["tag"] == opt["tag"]
    rule = ai_rule(bp)
    assert opt["label"] in rule and "mock" in rule and "AI_API_KEY" in rule
    tasks = assign_blueprint(bp, members)
    plan = _with_text(tasks)
    augment_plan(plan, members, bp)
    owner = next(t for t in plan["tasks"] if bp["ai"]["file"] in t["interface_contract"]["files"])
    assert any(opt["label"] in c for c in owner["acceptance_criteria"])


# ── userbot piece for bot teams ─────────────────────────────────────────────

def _bot_team(**extra):
    return [member(0, aiogram="Advanced", python="Advanced", **extra),
            member(1, aiogram="Intermediate", python="Intermediate"),
            member(2, aiogram="Advanced", python="Advanced")]


def test_userbot_piece_needs_a_member_who_studied_the_library():
    bp = get_blueprint("quiz_bot", "aiogram")
    assert add_userbot_feature(bp, _bot_team(), {}) == bp
    with_ub = add_userbot_feature(bp, _bot_team(telethon="Intermediate", pyrogram="Intermediate"), {0: {"userbot_telethon"}})
    assert with_ub["userbot"]["tag"] == "userbot_pyrogram"
    assert with_ub["userbot"]["file"] in with_ub["files"]["backend"]
    assert add_userbot_feature(with_ub, _bot_team(telethon="Advanced"), {}) == with_ub     # idempotent


def test_no_userbot_for_web_teams():
    bp = get_blueprint("recipes", "vanilla")
    assert add_userbot_feature(bp, _bot_team(telethon="Advanced"), {}) == bp


@pytest.mark.parametrize("lib", ["telethon", "pyrogram"])
def test_userbot_piece_goes_to_the_member_who_studied_it_with_secret_criteria(lib):
    members = [member(0, aiogram="Advanced", python="Advanced"),
               member(1, aiogram="Intermediate", python="Intermediate", **{lib: "Intermediate"}),
               member(2, aiogram="Advanced", python="Advanced")]
    bp = add_userbot_feature(get_blueprint("quiz_bot", "aiogram"), members, {})
    tasks = assign_blueprint(bp, members)
    assert validate_plan(_with_text(tasks), members, require_level_match=True, blueprint=bp) == []
    owner = next(t for t in tasks if bp["userbot"]["file"] in t["interface_contract"]["files"])
    assert owner["assign_to_member_index"] == 1
    prompt = build_text_prompt("Viktorina", TECH_STACKS_BY_KEY["aiogram"], members, bp, tasks)
    label = next(o["label"] for o in USERBOT_OPTIONS if o["tag"] == f"userbot_{lib}")
    assert label in prompt
    plan = _with_text(tasks)
    augment_plan(plan, members, bp)
    owner = next(t for t in plan["tasks"] if bp["userbot"]["file"] in t["interface_contract"]["files"])
    text = " ".join(owner["acceptance_criteria"])
    assert "TG_API_ID" in text and ".session" in text and label in text


def test_options_are_complete():
    assert [o["tag"] for o in CSS_FRAMEWORK_OPTIONS] == ["css_tailwind", "css_bootstrap", "css_sass"]
    assert [o["tag"] for o in AI_PROVIDER_OPTIONS] == ["ai_openai", "ai_groq", "ai_gemini", "ai_anthropic"]
    assert [o["tag"] for o in USERBOT_OPTIONS] == ["userbot_telethon", "userbot_pyrogram"]
