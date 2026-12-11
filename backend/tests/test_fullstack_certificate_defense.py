import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models.fullstack import FullStackCertificate, FullStackDefense, FAILED, REQUESTED
from app.models.notification import Notification
from app.models.team_project import TaskStatus, TeamProjectTask
from app.models.user import Student
from app.services import fullstack_certificate as fc
from app.utils.datetime_utils import utcnow
from tests.fullstack_helpers import make_student, make_team

BASE = "/api/v1/fullstack"


async def _user(async_client, prefix, db=None, role=None):
    sid = await make_student(async_client, prefix)
    row = (await db.execute(select(Student).where(Student.id == sid))).scalar_one()
    username = row.username
    if role:
        row.role = role
        await db.commit()
    login = await async_client.post(
        "/api/v1/auth/login", json={"username": username, "password": "pass12345"})
    assert login.status_code == 200, login.text
    return sid, {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def all_done(monkeypatch):
    async def ok(db, sid):
        return fc.RequirementResult(True, "ok", [])
    reqs = [fc.Requirement(r.key, r.title_uz, r.title_ru, False, ok)
            for r in fc.REQUIREMENTS if not r.locked]
    assert len(reqs) == 18
    monkeypatch.setattr(fc, "REQUIREMENTS", reqs)


def _task(sid, area="javascript", files=None):
    return dict(student_id=sid, level="Advanced", ai_score=90,
                status=TaskStatus.approved, skill_area=area, files=files)


async def test_me_lists_requirements_and_locks(async_client, db_session):
    sid, h = await _user(async_client, "fsd_me", db_session)
    r = await async_client.get(f"{BASE}/me", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["requirements"]) == 18
    assert body["can_request"] is False
    assert body["certificate"] is None and body["open_defense"] is None
    assert body["last_failed"] is None and body["retry_after"] is None


async def test_request_refused_while_requirements_locked(async_client, db_session):
    sid, h = await _user(async_client, "fsd_lock", db_session)
    r = await async_client.post(f"{BASE}/defense", headers=h)
    assert r.status_code == 409


async def test_request_goes_to_latest_team_project_teacher(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_s", db_session)
    ta, _ = await _user(async_client, "fsd_ta", db_session)
    tb, _ = await _user(async_client, "fsd_tb", db_session)
    await make_team(db_session, teacher_id=ta, students=[sid], lead_id=sid, tasks=[])
    await make_team(db_session, teacher_id=tb, students=[sid], lead_id=sid, tasks=[])
    r = await async_client.post(f"{BASE}/defense", headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["teacher_id"] == tb and body["status"] == REQUESTED
    row = (await db_session.execute(
        select(FullStackDefense).where(FullStackDefense.id == body["id"]))).scalar_one()
    assert len(json.loads(row.requirements_snapshot_json)) == 18
    notes = (await db_session.execute(
        select(Notification).where(Notification.student_id == tb,
                                   Notification.type == "fullstack_defense"))).scalars().all()
    assert len(notes) == 1


async def test_second_request_while_open_is_409(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_dbl", db_session)
    t, _ = await _user(async_client, "fsd_dblt", db_session)
    await make_team(db_session, teacher_id=t, students=[sid], lead_id=sid, tasks=[])
    assert (await async_client.post(f"{BASE}/defense", headers=h)).status_code == 201
    assert (await async_client.post(f"{BASE}/defense", headers=h)).status_code == 409
    me = (await async_client.get(f"{BASE}/me", headers=h)).json()
    assert me["open_defense"]["status"] == REQUESTED


async def test_retry_waits_14_days_after_failure(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_rt", db_session)
    t, _ = await _user(async_client, "fsd_rtt", db_session)
    await make_team(db_session, teacher_id=t, students=[sid], lead_id=sid, tasks=[])
    d = FullStackDefense(student_id=sid, teacher_id=t, status=FAILED,
                         requested_at=utcnow() - timedelta(days=14),
                         decided_at=utcnow() - timedelta(days=13),
                         teacher_note="no", checks_json='{"a": true}',
                         requirements_snapshot_json="[]")
    db_session.add(d)
    await db_session.commit()
    did = d.id

    r = await async_client.post(f"{BASE}/defense", headers=h)
    assert r.status_code == 409
    assert "retry_after" in r.json()["error"]["message"]  # global handler wraps detail
    me = (await async_client.get(f"{BASE}/me", headers=h)).json()
    assert me["retry_after"] is not None
    assert me["last_failed"]["teacher_note"] == "no"
    assert me["last_failed"]["checks"] == {"a": True}

    row = (await db_session.execute(
        select(FullStackDefense).where(FullStackDefense.id == did))).scalar_one()
    row.decided_at = utcnow() - timedelta(days=15)
    await db_session.commit()
    assert (await async_client.post(f"{BASE}/defense", headers=h)).status_code == 201
    me = (await async_client.get(f"{BASE}/me", headers=h)).json()
    assert me["retry_after"] is None


async def test_teacher_cannot_request(async_client, db_session, all_done):
    tid, h = await _user(async_client, "fsd_tch", db_session, role="teacher")
    assert (await async_client.post(f"{BASE}/defense", headers=h)).status_code == 403


async def test_certificate_holder_cannot_request(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_cert", db_session)
    db_session.add(FullStackCertificate(student_id=sid, code="ABCDEFGH23",
                                        issued_at=utcnow(), evidence_json="[]"))
    await db_session.commit()
    assert (await async_client.post(f"{BASE}/defense", headers=h)).status_code == 409
    me = (await async_client.get(f"{BASE}/me", headers=h)).json()
    assert me["certificate"]["code"] == "ABCDEFGH23" and me["certificate"]["revoked"] is False


async def test_random_file_is_one_of_the_students_files(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_rf", db_session)
    t, _ = await _user(async_client, "fsd_rft", db_session)
    team = await make_team(db_session, teacher_id=t, students=[sid], lead_id=sid, tasks=[
        _task(sid, "javascript", ["a.js"]), _task(sid, "flask", ["b.py"])])
    team_id = team.id
    rows = (await db_session.execute(
        select(TeamProjectTask).where(TeamProjectTask.team_id == team_id))).scalars().all()
    for tk in rows:
        tk.submission_url = "https://github.com/x/" + ("a" if "a.js" in tk.interface_contract_json else "b")
    await db_session.commit()
    r = await async_client.post(f"{BASE}/defense", headers=h)
    assert r.status_code == 201, r.text
    row = (await db_session.execute(
        select(FullStackDefense).where(FullStackDefense.id == r.json()["id"]))).scalar_one()
    rf = json.loads(row.random_file_json)
    assert rf["path"] in {"a.js", "b.py"}
    assert rf["repo_url"] == "https://github.com/x/" + ("a" if rf["path"] == "a.js" else "b")


async def test_student_never_sees_random_file_or_snapshot(async_client, db_session, all_done):
    sid, h = await _user(async_client, "fsd_hide", db_session)
    t, _ = await _user(async_client, "fsd_hidet", db_session)
    await make_team(db_session, teacher_id=t, students=[sid], lead_id=sid, tasks=[
        _task(sid, "javascript", ["a.js"]), _task(sid, "flask", ["b.py"])])
    post = await async_client.post(f"{BASE}/defense", headers=h)
    assert post.status_code == 201, post.text
    me = await async_client.get(f"{BASE}/me", headers=h)
    assert me.json()["open_defense"] is not None
    for raw in (post.text, json.dumps(me.json()["open_defense"])):
        assert "random_file" not in raw
        assert "requirements_snapshot_json" not in raw
