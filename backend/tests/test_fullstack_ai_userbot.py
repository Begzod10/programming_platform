"""Full Stack phase 2 PR-D: the AI endpoint (web teams with an Advanced backend member), the `ai` signal with a
secret-leak guard, the `ai` requirement and the teacher-checked `userbot` requirement."""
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

def test_ai_signal_from_sdk_imports_dependencies_or_api_hosts():
    from app.services.skill_signals import detect_skill_signals
    assert "ai" in detect_skill_signals(["backend/ai_service.py"], "from openai import OpenAI\n")
    assert "ai" in detect_skill_signals([], "import Groq from 'groq-sdk'")
    assert "ai" in detect_skill_signals([], "anthropic==0.40.0\nfastapi")
    assert "ai" in detect_skill_signals([], "await fetch('https://generativelanguage.googleapis.com/v1beta/models')")
    assert "ai" not in detect_skill_signals(["backend/routes.py"], "def ai_free(): return 1")


def test_secret_leaks_are_found_without_echoing_the_key():
    from app.services.skill_signals import find_secret_leaks
    key = "sk-proj-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
    leaks = find_secret_leaks([".env", "backend/.env.example", "frontend/.env.local"], f"KEY = '{key}'\nAIza" + "x" * 35)
    kinds = sorted(leak["kind"] for leak in leaks)
    assert kinds == ["env_file", "env_file", "key", "key"]
    assert {leak.get("path") for leak in leaks if leak["kind"] == "env_file"} == {".env", "frontend/.env.local"}
    assert key not in repr(leaks)
    assert find_secret_leaks(["backend/.env.example", "node_modules/x/.env"], "AI_API_KEY=\nos.getenv('AI_API_KEY')") == []


async def test_a_leaked_key_blocks_the_ai_signal(monkeypatch):
    from app.services import skill_signals as ss

    async def fake_chain(prompt, **kw):
        return "", {"confirmed": ["ai"]}, "x", 1
    monkeypatch.setattr(ss, "call_chain", fake_chain)
    clean = await ss.evaluate_skills({"all_paths": ["backend/ai_service.py"], "content_text": "from openai import OpenAI"})
    assert "ai" in clean["confirmed"] and clean["secret_leaks"] == []
    leaked = await ss.evaluate_skills({"all_paths": ["backend/ai_service.py", ".env"],
                                       "content_text": "from openai import OpenAI"})
    assert "ai" not in leaked["confirmed"] and leaked["secret_leaks"]


def test_secret_warnings_text():
    from app.services.skill_signals import secret_warnings
    uz, ru = secret_warnings([{"kind": "env_file", "path": ".env"}, {"kind": "key", "prefix": "sk-"}])
    assert len(uz) == len(ru) == 2 and ".env" in uz[0] and "sk-" in uz[1] and "bekor" in uz[1]
    assert secret_warnings([]) == ([], [])


# ── certificate ─────────────────────────────────────────────────────────────

from app.models.team_project import TaskStatus  # noqa: E402
from app.services import fullstack_certificate as fc  # noqa: E402
from tests.fullstack_helpers import make_student, make_team  # noqa: E402


def _req(reqs, key):
    return next(r for r in reqs if r["key"] == key)


async def test_ai_requirement_needs_one_confirmed_task(async_client, db_session):
    s = await make_student(async_client, "ai_s")
    t = await make_student(async_client, "ai_t")
    r = _req(await fc.compute_requirements(db_session, s), "ai")
    assert r["locked"] is False and r["done"] is False and r["progress"] == "0/1"
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[dict(student_id=s, level="Advanced", ai_score=90, status=TaskStatus.approved,
                                skill_area="fastapi", files=None, skills=["ai"])])
    r = _req(await fc.compute_requirements(db_session, s), "ai")
    assert r["done"] is True and r["progress"] == "1/1"


async def test_userbot_is_a_teacher_check_that_does_not_block_the_request(async_client, db_session, monkeypatch):
    s = await make_student(async_client, "ub_s")
    reqs = await fc.compute_requirements(db_session, s)
    ub = _req(reqs, "userbot")
    assert ub["teacher_check"] is True and ub["locked"] is False and ub["done"] is False
    assert all(r["teacher_check"] is False for r in reqs if r["key"] != "userbot")
    assert not any(r["locked"] for r in reqs)

    async def ok(db, sid):
        return fc.RequirementResult(True, "ok", [])
    monkeypatch.setattr(fc, "REQUIREMENTS", [
        fc.Requirement(r.key, r.title_uz, r.title_ru, r.locked, None if r.teacher_check else ok, r.teacher_check)
        for r in fc.REQUIREMENTS])
    reqs = await fc.compute_requirements(db_session, s)
    assert _req(reqs, "userbot")["done"] is False and fc.can_request(reqs) is True


# ── defense: the 5th teacher check ──────────────────────────────────────────

from tests.test_fullstack_certificate_defense import BASE, _user  # noqa: E402

ALL_OK = {"explain_code": True, "live_change": True, "algorithms": True, "accessibility": True, "userbot": True}


@pytest.fixture
def all_auto_done(monkeypatch):
    """Every automatic requirement done; userbot stays a teacher check."""
    async def ok(db, sid):
        return fc.RequirementResult(True, "ok", [])
    monkeypatch.setattr(fc, "REQUIREMENTS", [
        fc.Requirement(r.key, r.title_uz, r.title_ru, False, None if r.teacher_check else ok, r.teacher_check)
        for r in fc.REQUIREMENTS])


async def _defense(async_client, db, prefix):
    sid, sh = await _user(async_client, prefix + "s", db)
    tid, th = await _user(async_client, prefix + "t", db, role="teacher")
    await make_team(db, teacher_id=tid, students=[sid], lead_id=sid, tasks=[])
    r = await async_client.post(f"{BASE}/defense", headers=sh)
    assert r.status_code == 201, r.text
    return sid, th, r.json()["id"]


async def test_userbot_check_is_required_to_approve_and_recorded_in_evidence(async_client, db_session, all_auto_done):
    import json as _json
    from sqlalchemy import select
    from app.models.fullstack import FullStackCertificate
    sid, th, did = await _defense(async_client, db_session, "ubd")
    url = f"{BASE}/teacher/defenses/{did}/decide"
    legacy = {k: v for k, v in ALL_OK.items() if k != "userbot"}
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": legacy})).status_code == 422
    no_bot = {**ALL_OK, "userbot": False}
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": no_bot})).status_code == 400
    r = await async_client.post(url, headers=th, json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 200, r.text
    cert = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one()
    ub = next(e for e in _json.loads(cert.evidence_json) if e["key"] == "userbot")
    assert ub["done"] is True and ub["teacher_check"] is True


async def test_rejecting_only_for_userbot_is_allowed(async_client, db_session, all_auto_done):
    _, th, did = await _defense(async_client, db_session, "ubr")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "reject", "checks": {**ALL_OK, "userbot": False},
                                      "teacher_note": "userbot ishlamadi"})
    assert r.status_code == 200, r.text
