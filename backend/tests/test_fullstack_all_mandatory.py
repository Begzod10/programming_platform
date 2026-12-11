"""Full Stack: every option of the four "choice" groups is mandatory — all 4 backend families, all 3 CSS
frameworks, all 4 AI providers, and both userbot libraries (two teacher checks at the defense)."""
import json
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.team_project import TaskStatus, TeamProjectTask
from app.services import fullstack_certificate as fc
from app.services import skill_signals as ss
from tests.fullstack_helpers import make_student, make_team


def _req(reqs, key):
    return next(r for r in reqs if r["key"] == key)


def _task(sid, area="javascript", **kw):
    d = dict(student_id=sid, level="Advanced", ai_score=90, status=TaskStatus.approved, skill_area=area, files=None)
    d.update(kw)
    return d


async def _pair(async_client, prefix):
    return await make_student(async_client, prefix + "s"), await make_student(async_client, prefix + "t")


def _items(r):
    return {i["key"]: i["done"] for i in r["items"]}


# ── signals: one tag per CSS framework and per AI provider ──────────────────

def test_css_tags_per_framework():
    assert ss.detect_skill_signals(["frontend/tailwind.config.js"]) == ["css_tailwind"]
    assert "css_tailwind" in ss.detect_skill_signals(["a.css"], '@import "tailwindcss";')
    assert "css_tailwind" in ss.detect_skill_signals(["index.html"], '<script src="https://cdn.tailwindcss.com"></script>')
    assert ss.detect_skill_signals(["frontend/scss/main.scss"]) == ["css_sass"]
    assert "css_sass" in ss.detect_skill_signals(["src/styles/app.sass"])
    cdn = '<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">'
    assert ss.detect_skill_signals(["index.html"], cdn) == ["css_bootstrap"]
    assert "css_bootstrap" in ss.detect_skill_signals(["package.json"], '"dependencies": {"bootstrap": "^5.3.2"}')
    both = ss.detect_skill_signals(["src/main.scss"], '@import "bootstrap/scss/bootstrap";')
    assert {"css_bootstrap", "css_sass"} <= set(both)
    assert not {"css_tailwind", "css_bootstrap", "css_sass"} & set(
        ss.detect_skill_signals(["frontend/css/styles.css"], "body { margin: 0 }"))
    assert "css_framework" not in ss.SKILL_TAGS


@pytest.mark.parametrize("tag,code", [
    ("ai_openai", "from openai import OpenAI"),
    ("ai_openai", "openai==1.40.0\nfastapi"),
    ("ai_openai", "fetch('https://api.openai.com/v1/chat/completions')"),
    ("ai_groq", "from groq import Groq"),
    ("ai_groq", "import Groq from 'groq-sdk'"),
    ("ai_groq", "url = 'https://api.groq.com/openai/v1/chat/completions'"),
    ("ai_gemini", "import google.generativeai as genai"),
    ("ai_gemini", "from google import genai"),
    ("ai_gemini", "import { GoogleGenAI } from '@google/genai'"),
    ("ai_gemini", "await fetch('https://generativelanguage.googleapis.com/v1beta/models')"),
    ("ai_anthropic", "import anthropic"),
    ("ai_anthropic", "import Anthropic from '@anthropic-ai/sdk'"),
    ("ai_anthropic", "httpx.post('https://api.anthropic.com/v1/messages')"),
])
def test_ai_tag_per_provider(tag, code):
    tags = ss.detect_skill_signals(["backend/ai_service.py"], code)
    assert tag in tags
    assert "ai" not in tags


def test_no_ai_tag_without_a_provider():
    assert not [t for t in ss.detect_skill_signals(["backend/routes.py"], "def ai_free(): return 1") if t.startswith("ai")]


def test_four_providers_in_one_adapter_give_four_tags():
    code = ("from openai import OpenAI\nfrom groq import Groq\nimport google.generativeai as genai\n"
            "import anthropic\n")
    assert {"ai_openai", "ai_groq", "ai_gemini", "ai_anthropic"} <= set(ss.detect_skill_signals(["b/ai.py"], code))


async def test_ai_confirms_each_tag_separately(monkeypatch):
    seen = {}

    async def fake_chain(prompt, **kw):
        seen["prompt"] = prompt
        return "", {"confirmed": ["ai_openai", "css_sass", "ai_gemini"]}, "x", 1
    monkeypatch.setattr(ss, "call_chain", fake_chain)
    out = await ss.evaluate_skills({"all_paths": ["backend/ai.py", "src/a.scss"],
                                    "content_text": "from openai import OpenAI\nfrom groq import Groq"})
    assert out["confirmed"] == ["ai_openai", "css_sass"]        # gemini was never detected
    assert "ai_openai" in seen["prompt"] and "ai_groq" in seen["prompt"] and "css_sass" in seen["prompt"]


async def test_a_leaked_key_drops_every_ai_tag(monkeypatch):
    async def fake_chain(prompt, **kw):
        return "", {"confirmed": ["ai_openai", "ai_groq", "css_sass"]}, "x", 1
    monkeypatch.setattr(ss, "call_chain", fake_chain)
    out = await ss.evaluate_skills({"all_paths": ["backend/ai.py", "a.scss", ".env"],
                                    "content_text": "from openai import OpenAI\nfrom groq import Groq"})
    assert out["confirmed"] == ["css_sass"] and out["secret_leaks"]


# ── requirements ────────────────────────────────────────────────────────────

async def test_stacks_needs_all_four_backend_families(async_client, db_session):
    s, t = await _pair(async_client, "st4")
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False and r["progress"] == "0/4"
    assert _items(r) == {"fastapi": False, "django": False, "flask": False, "express": False}
    for stack, area in (("vanilla", "flask"), ("react_express", "node"), ("django", "django")):
        await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack=stack, tasks=[_task(s, area)])
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="aiogram", tasks=[_task(s, "aiogram")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is False and r["progress"] == "3/4"
    assert _items(r) == {"fastapi": False, "django": True, "flask": True, "express": True}
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="react_fastapi", tasks=[_task(s, "fastapi")])
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert r["done"] is True and r["progress"] == "4/4" and len(r["evidence"]) == 4


async def test_stacks_items_carry_labels(async_client, db_session):
    s, _ = await _pair(async_client, "stl")
    r = _req(await fc.compute_requirements(db_session, s), "stacks")
    assert [i["label"] for i in r["items"]] == ["FastAPI", "Django", "Flask", "Node/Express"]


async def test_css_needs_all_three_frameworks(async_client, db_session):
    s, t = await _pair(async_client, "css3")
    r = _req(await fc.compute_requirements(db_session, s), "css_framework")
    assert r["progress"] == "0/3" and r["done"] is False
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[_task(s, skills=["css_tailwind"]), _task(s, skills=["css_framework"])])  # old generic tag
    r = _req(await fc.compute_requirements(db_session, s), "css_framework")
    assert r["progress"] == "1/3" and _items(r) == {"css_tailwind": True, "css_bootstrap": False, "css_sass": False}
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[_task(s, skills=["css_bootstrap", "css_sass"])])
    r = _req(await fc.compute_requirements(db_session, s), "css_framework")
    assert r["done"] is True and r["progress"] == "3/3" and len(r["evidence"]) == 3


async def test_css_ignores_weak_tasks(async_client, db_session):
    s, t = await _pair(async_client, "cssw")
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                    tasks=[_task(s, skills=["css_tailwind", "css_bootstrap", "css_sass"], ai_score=80)])
    assert _req(await fc.compute_requirements(db_session, s), "css_framework")["progress"] == "0/3"


async def test_ai_needs_all_four_providers(async_client, db_session):
    s, t = await _pair(async_client, "ai4")
    r = _req(await fc.compute_requirements(db_session, s), "ai")
    assert r["progress"] == "0/4" and r["done"] is False
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="fastapi",
                    tasks=[_task(s, "fastapi", skills=["ai_openai", "ai_groq"]), _task(s, "fastapi", skills=["ai"])])
    r = _req(await fc.compute_requirements(db_session, s), "ai")
    assert r["progress"] == "2/4"
    assert _items(r) == {"ai_openai": True, "ai_groq": True, "ai_gemini": False, "ai_anthropic": False}
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="django",
                    tasks=[_task(s, "django", skills=["ai_gemini", "ai_anthropic"])])
    r = _req(await fc.compute_requirements(db_session, s), "ai")
    assert r["done"] is True and r["progress"] == "4/4"


async def test_userbot_is_two_teacher_checks(async_client, db_session):
    s, _ = await _pair(async_client, "ub2")
    reqs = await fc.compute_requirements(db_session, s)
    keys = [r["key"] for r in reqs]
    assert "userbot" not in keys
    for key in ("userbot_telethon", "userbot_pyrogram"):
        r = _req(reqs, key)
        assert r["teacher_check"] is True and r["done"] is False and r["locked"] is False
    assert {r["key"] for r in reqs if r["teacher_check"]} == {"userbot_telethon", "userbot_pyrogram", "capstone_live"}


async def test_every_requirement_has_items_list(async_client, db_session):
    s, _ = await _pair(async_client, "itm")
    for r in await fc.compute_requirements(db_session, s):
        assert isinstance(r["items"], list)


# ── defense: both userbot boxes ─────────────────────────────────────────────

from tests.test_fullstack_certificate_defense import BASE, _user  # noqa: E402

ALL_OK = {"explain_code": True, "live_change": True, "algorithms": True, "accessibility": True,
          "userbot_telethon": True, "userbot_pyrogram": True, "capstone_live": True}


@pytest.fixture
def all_auto_done(monkeypatch):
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


async def test_approve_needs_both_userbot_checks(async_client, db_session, all_auto_done):
    from app.models.fullstack import FullStackCertificate
    sid, th, did = await _defense(async_client, db_session, "ub2d")
    url = f"{BASE}/teacher/defenses/{did}/decide"
    old = {k: v for k, v in ALL_OK.items() if not k.startswith("userbot")} | {"userbot": True}
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": old})).status_code == 422
    for missing in ("userbot_telethon", "userbot_pyrogram"):
        r = await async_client.post(url, headers=th, json={"decision": "approve", "checks": {**ALL_OK, missing: False}})
        assert r.status_code == 400, r.text
    r = await async_client.post(url, headers=th, json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 200, r.text
    cert = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one()
    ev = {e["key"]: e for e in json.loads(cert.evidence_json)}
    assert ev["userbot_telethon"]["done"] is True and ev["userbot_pyrogram"]["done"] is True


async def test_rejecting_only_for_one_userbot_is_allowed(async_client, db_session, all_auto_done):
    _, th, did = await _defense(async_client, db_session, "ub2r")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "reject", "checks": {**ALL_OK, "userbot_pyrogram": False},
                                      "teacher_note": "pyrogram userbot ishlamadi"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "failed"


# ── backfill: re-scan tasks that only have the old generic tags ─────────────

async def test_backfill_rescans_old_generic_tags(async_client, db_session):
    from scripts import backfill_task_skills as bf
    s, t = await _pair(async_client, "bfg")
    team = await make_team(db_session, teacher_id=t, students=[s], lead_id=s, tasks=[
        _task(s, skills=["css_framework", "tests"]), _task(s, skills=["ai"]), _task(s, skills=["css_sass"]),
    ])
    rows = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id)
                                     .order_by(TeamProjectTask.order))).scalars().all()
    for r in rows:
        r.submission_url = "https://github.com/acme/repo"
    await db_session.commit()
    snap = {"exists": True, "all_paths": ["src/a.scss", "tests/test_a.py"], "content_text": "from groq import Groq",
            "ci_conclusion": None}
    ids = [r.id for r in rows]
    ai = AsyncMock(return_value=("raw", {"confirmed": ["css_sass", "tests", "ai_groq"]}, "mock", 1))
    with patch.object(bf, "fetch_github_snapshot", new=AsyncMock(return_value=snap)), \
         patch.object(ss, "call_chain", new=ai):
        dry = await bf.backfill(db_session, apply=False, task_ids=ids, rescan_generic=True)
        ai.assert_not_called()
        assert [r["task_id"] for r in dry] == ids[:2]
        await db_session.refresh(rows[0])
        assert json.loads(rows[0].skills_json)["confirmed"] == ["css_framework", "tests"]
        done = await bf.backfill(db_session, apply=True, task_ids=ids, rescan_generic=True)
    assert all(r["written"] for r in done)
    await db_session.refresh(rows[0])
    await db_session.refresh(rows[2])
    assert json.loads(rows[0].skills_json)["confirmed"] == ["ai_groq", "css_sass", "tests"]
    assert json.loads(rows[2].skills_json)["confirmed"] == ["css_sass"]          # no generic tag: untouched
