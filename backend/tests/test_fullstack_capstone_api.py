"""Solo capstone: topic, submission rules, background check, requirement row, rating, defense, PDF."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.fullstack import (
    CAP_CHECKING, CAP_FAILED, CAP_PASSED, TOPIC_APPROVED, TOPIC_PROPOSED, FullStackCapstone,
)
from app.models.user import Student
from app.services import fullstack_capstone as fcap
from app.services import fullstack_certificate as fc
from app.utils import fullstack_certificate_pdf as fpdf
from app.utils.datetime_utils import utcnow
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user

TOPIC = {"title": "Kutubxona", "description": "Kitob band qilish, admin panel, login."}
PASS_RESULT = {"passed": True, "backend": "fastapi", "error": None,
               "items": [{"key": k, "label": uz, "label_ru": ru, "done": True}
                         for k, uz, ru in fcap.cc.CAPSTONE_ITEMS if k != "topic"],
               "review": {"score": 91, "rubric": {}, "feedback_uz": "a'lo", "feedback_ru": "отлично"},
               "live": {"ok": True}, "author": {"ok": True}}


@pytest.fixture
def team_reqs_done(monkeypatch):
    """Every requirement except the capstone is done; the capstone keeps its real check."""
    async def ok(db, sid):
        return fc.RequirementResult(True, "ok", [])
    reqs = [r if r.key == "capstone" or r.teacher_check else fc.Requirement(r.key, r.title_uz, r.title_ru, False, ok)
            for r in fc.REQUIREMENTS]
    monkeypatch.setattr(fc, "REQUIREMENTS", reqs)


@pytest.fixture
def fake_check(monkeypatch):
    calls = []

    async def evaluate(repo_url, live_url, login, title, description):
        calls.append((repo_url, live_url, login, title))
        return PASS_RESULT
    monkeypatch.setattr(fcap, "evaluate_repo", evaluate)
    return calls


async def _student_with_teacher(async_client, db, prefix, login="ali"):
    sid, sh = await _user(async_client, prefix + "s", db)
    tid, th = await _user(async_client, prefix + "t", db, role="teacher")
    await make_team(db, teacher_id=tid, students=[sid], lead_id=sid, tasks=[])
    st = (await db.execute(select(Student).where(Student.id == sid))).scalar_one()
    st.github_username = f"{login}{sid}"
    await db.commit()
    return sid, sh, tid, th, st.github_username


async def _approved(async_client, db, prefix):
    sid, sh, tid, th, login = await _student_with_teacher(async_client, db, prefix)
    r = await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    r = await async_client.post(f"{BASE}/teacher/capstones/{cid}/topic", headers=th, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return sid, sh, tid, th, login, cid


def _submit_body(login):
    return {"repo_url": f"https://github.com/{login}/library", "live_url": "https://library.example.com"}


# ---- requirement rows -----------------------------------------------------------------------

def test_requirement_rows_exist():
    keys = [r.key for r in fc.REQUIREMENTS]
    assert "capstone" in keys and "capstone_live" in keys
    live = next(r for r in fc.REQUIREMENTS if r.key == "capstone_live")
    assert live.teacher_check is True
    cap = next(r for r in fc.REQUIREMENTS if r.key == "capstone")
    assert cap.teacher_check is False and cap.title_ru


async def test_roadmap_shows_capstone_chips_not_done(async_client, db_session):
    sid, h = await _user(async_client, "fcp_me", db_session)
    body = (await async_client.get(f"{BASE}/me", headers=h)).json()
    cap = next(r for r in body["requirements"] if r["key"] == "capstone")
    assert cap["done"] is False and cap["progress"] == "0/12"
    assert [i["key"] for i in cap["items"]][:2] == ["topic", "react_ts"]


# ---- topic ----------------------------------------------------------------------------------

async def test_student_proposes_topic_and_teacher_sees_it(async_client, db_session):
    sid, sh, tid, th, login = await _student_with_teacher(async_client, db_session, "fcp_t")
    r = await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["topic_status"] == TOPIC_PROPOSED and body["title"] == "Kutubxona"
    assert body["unlocked"] is False and body["can_submit"] is False and len(body["ideas"]) == 10
    items = (await async_client.get(f"{BASE}/teacher/capstones", headers=th)).json()
    assert [i["student_id"] for i in items] == [sid]
    _, oh = await _user(async_client, "fcp_to", db_session, role="teacher")
    assert (await async_client.get(f"{BASE}/teacher/capstones", headers=oh)).json() == []
    r = await async_client.post(f"{BASE}/teacher/capstones/{body['id']}/topic", headers=oh, json={"decision": "approve"})
    assert r.status_code == 404


async def test_topic_needs_a_teacher(async_client, db_session):
    sid, sh = await _user(async_client, "fcp_nt", db_session)
    r = await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)
    assert r.status_code == 409


async def test_reject_needs_note_then_student_changes_topic(async_client, db_session):
    sid, sh, tid, th, login = await _student_with_teacher(async_client, db_session, "fcp_r")
    cid = (await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)).json()["id"]
    url = f"{BASE}/teacher/capstones/{cid}/topic"
    assert (await async_client.post(url, headers=th, json={"decision": "reject"})).status_code == 422
    r = await async_client.post(url, headers=th, json={"decision": "reject", "note": "juda oddiy"})
    assert r.status_code == 200 and r.json()["topic_status"] == "rejected"
    assert (await async_client.post(url, headers=th, json={"decision": "approve"})).status_code == 409
    r = await async_client.put(f"{BASE}/capstone/topic", headers=sh, json={**TOPIC, "title": "Navbat"})
    assert r.status_code == 200 and r.json()["topic_status"] == TOPIC_PROPOSED and r.json()["topic_note"] is None


async def test_approved_topic_is_fixed(async_client, db_session):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_fx")
    assert (await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)).status_code == 409


# ---- submission -----------------------------------------------------------------------------

async def test_submit_locked_until_team_requirements_done(async_client, db_session, fake_check):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_lk")
    r = await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))
    assert r.status_code == 409
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["unlocked"] is False and me["block"]["code"] == "locked"
    assert fake_check == []


async def test_submit_needs_approved_topic(async_client, db_session, team_reqs_done, fake_check):
    sid, sh, tid, th, login = await _student_with_teacher(async_client, db_session, "fcp_na")
    await async_client.put(f"{BASE}/capstone/topic", headers=sh, json=TOPIC)
    r = await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))
    assert r.status_code == 409 and r.json()["error"]["message"]["code"] == "topic"


@pytest.mark.parametrize("body", [
    {"repo_url": "https://gitlab.com/x/y", "live_url": "https://a.example.com"},
    {"repo_url": "https://github.com/someone-else/library", "live_url": "https://a.example.com"},
    {"repo_url": "LOGIN", "live_url": "http://a.example.com"},
])
async def test_submit_validates_urls(async_client, db_session, team_reqs_done, fake_check, body):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_v")
    body = {**body, "repo_url": body["repo_url"].replace("LOGIN", f"https://github.com/{login}/app")}
    r = await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=body)
    assert r.status_code == 400, r.text
    assert fake_check == []


async def test_submit_runs_check_and_passes(async_client, db_session, team_reqs_done, fake_check):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_ok")
    r = await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))
    assert r.status_code == 202, r.text
    assert fake_check == [(f"https://github.com/{login}/library", "https://library.example.com", login, "Kutubxona")]
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["status"] == CAP_PASSED and me["ai_score"] == 91 and me["attempts"] == 1
    assert me["can_submit"] is False and me["block"]["code"] == "passed"
    assert len(me["history"]) == 1 and me["history"][0]["passed"] is True
    roadmap = (await async_client.get(f"{BASE}/me", headers=sh)).json()
    req = next(r for r in roadmap["requirements"] if r["key"] == "capstone")
    assert req["done"] is True and req["progress"] == "12/12"
    assert req["evidence"][0]["live_url"] == "https://library.example.com"
    assert roadmap["can_request"] is True


async def test_failed_check_waits_24h_and_attempts_run_out(async_client, db_session, team_reqs_done, monkeypatch):
    async def bad(*a):
        return {**PASS_RESULT, "passed": False, "review": {"score": 70}}
    monkeypatch.setattr(fcap, "evaluate_repo", bad)
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_w")
    url = f"{BASE}/capstone/submit"
    assert (await async_client.post(url, headers=sh, json=_submit_body(login))).status_code == 202
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["status"] == CAP_FAILED and me["ai_score"] == 70
    r = await async_client.post(url, headers=sh, json=_submit_body(login))
    assert r.status_code == 409 and r.json()["error"]["message"]["code"] == "wait" and r.json()["error"]["message"]["retry_after"]

    cap = (await db_session.execute(select(FullStackCapstone).where(FullStackCapstone.id == cid))).scalar_one()
    cap.attempts, cap.last_submitted_at = fcap.MAX_ATTEMPTS, utcnow() - timedelta(hours=25)
    await db_session.commit()
    r = await async_client.post(url, headers=sh, json=_submit_body(login))
    assert r.status_code == 409 and r.json()["error"]["message"]["code"] == "attempts"

    r = await async_client.post(f"{BASE}/teacher/capstones/{cid}/reset-attempts", headers=th)
    assert r.status_code == 200 and r.json()["attempts"] == 0
    assert (await async_client.post(url, headers=sh, json=_submit_body(login))).status_code == 202


async def test_checking_blocks_resubmit_until_stuck(async_client, db_session, team_reqs_done):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_ck")
    cap = (await db_session.execute(select(FullStackCapstone).where(FullStackCapstone.id == cid))).scalar_one()
    cap.status, cap.last_submitted_at, cap.attempts = CAP_CHECKING, utcnow(), 1
    await db_session.commit()
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["block"]["code"] == "checking"
    cap.last_submitted_at = utcnow() - timedelta(hours=1)
    await db_session.commit()
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["can_submit"] is True


async def test_run_check_survives_errors(async_client, db_session, team_reqs_done, monkeypatch):
    async def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(fcap, "evaluate_repo", boom)
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_er")
    assert (await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))).status_code == 202
    me = (await async_client.get(f"{BASE}/capstone", headers=sh)).json()
    assert me["status"] == CAP_FAILED and me["result"]["error"]


# ---- teacher rating, defense, PDF -----------------------------------------------------------

async def test_rating_row_carries_capstone(async_client, db_session, team_reqs_done, fake_check):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_rt")
    await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))
    body = (await async_client.get(f"{BASE}/teacher/rating?refresh=1", headers=th)).json()
    row = next(s for s in body["students"] if s["student_id"] == sid)
    assert row["capstone"]["status"] == CAP_PASSED and row["capstone"]["ai_score"] == 91
    assert row["capstone"]["topic_status"] == TOPIC_APPROVED


async def test_defense_needs_capstone_live_check(async_client, db_session, team_reqs_done, fake_check):
    sid, sh, tid, th, login, cid = await _approved(async_client, db_session, "fcp_df")
    await async_client.post(f"{BASE}/capstone/submit", headers=sh, json=_submit_body(login))
    r = await async_client.post(f"{BASE}/defense", headers=sh)
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    checks = {"explain_code": True, "live_change": True, "algorithms": True, "accessibility": True,
              "userbot_telethon": True, "userbot_pyrogram": True}
    url = f"{BASE}/teacher/defenses/{did}/decide"
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": checks})).status_code == 400
    r = await async_client.post(url, headers=th, json={"decision": "approve", "checks": {**checks, "capstone_live": True}})
    assert r.status_code == 200, r.text
    code = r.json()["certificate_code"]
    ev = (await async_client.get(f"{BASE}/verify/{code}")).json()["evidence"]
    cap = next(e for e in ev if e["key"] == "capstone")
    assert cap["evidence"][0]["project_title"] == "Kutubxona"
    assert cap["evidence"][0]["live_url"] == "https://library.example.com"
    assert next(e for e in ev if e["key"] == "capstone_live")["done"] is True


def test_pdf_lists_capstone_first():
    evidence = [
        {"key": "frontend", "title_uz": "Frontend", "evidence": [{"project_title": "Shop"}]},
        {"key": "capstone", "title_uz": "Capstone", "evidence": [
            {"project_title": "Kutubxona", "live_url": "https://library.example.com"}]},
    ]
    lines = fpdf.evidence_lines(evidence)
    assert lines[0] == "Capstone: Kutubxona — library.example.com"
    assert lines[1] == "Frontend — Shop"
    assert fpdf.evidence_lines([{"key": "capstone", "title_uz": "C", "evidence": []}]) == []


def test_next_step_is_capstone_only_after_team_requirements():
    from app.api.v1.endpoints.fullstack import _next_step
    reqs = [{"key": "frontend", "done": False, "progress": "1/2"},
            {"key": "capstone", "done": False, "progress": "10/12"},
            {"key": "userbot_telethon", "done": False, "progress": "", "teacher_check": True}]
    assert _next_step(reqs)["key"] == "frontend"
    reqs[0]["done"] = True
    assert _next_step(reqs)["key"] == "capstone"


def test_capstone_chip_labels_are_translated():
    cap = FullStackCapstone(student_id=1, title="T", description="D", topic_status=TOPIC_APPROVED, ai_score=72,
                            result_json=json.dumps({"backend": "django", "items": []}))
    items = {i["key"]: i for i in fcap.capstone_items(cap)}
    assert items["backend"]["label"] == "Backend: Django" and items["backend"]["label_ru"] == "Backend: Django"
    assert items["ai"]["label"] == "AI 72/85" and items["ai"]["label_ru"] == "AI 72/85"
