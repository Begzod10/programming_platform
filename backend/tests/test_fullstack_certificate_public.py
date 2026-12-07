import json
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.fullstack import FullStackCertificate
from app.models.user import Student
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user

FORBIDDEN = {"phone", "email", "username", "student_id"}
EVIDENCE = [{"key": "frontend", "title_uz": "Frontend", "title_ru": "Фронтенд", "progress": "2/2",
             "evidence": [{"project_title": "P", "task_title": "T", "stack": "vanilla",
                           "ai_score": 90, "grade": "A", "github_url": "https://x/y", "date": "2026-01-01"}]}]


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


async def _certified(async_client, db, prefix):
    sid, sh = await _user(async_client, prefix + "s", db)
    tid, th = await _user(async_client, prefix + "t", db, role="teacher")
    await make_team(db, teacher_id=tid, students=[sid], lead_id=sid, tasks=[])
    cert = FullStackCertificate(student_id=sid, code=("C" + prefix.upper() + "23456789")[:10],
                                issued_at=datetime.now(timezone.utc), issued_by_teacher_id=tid,
                                evidence_json=json.dumps(EVIDENCE))
    db.add(cert)
    await db.commit()
    cid, code = cert.id, cert.code
    username = (await db.execute(select(Student.username).where(Student.id == sid))).scalar_one()
    return sid, sh, tid, th, cid, code, username


async def test_verify_is_public_and_has_no_personal_data(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fpa")
    r = await async_client.get(f"{BASE}/verify/{code}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert not (set(_walk(body)) & FORBIDDEN)
    assert body["code"] == code and body["revoked"] is False
    assert body["evidence"][0]["key"] == "frontend"
    assert "revoked_reason" not in body
    assert body["full_name"] and body["teacher_full_name"]


async def test_verify_unknown_code_404(async_client, db_session):
    assert (await async_client.get(f"{BASE}/verify/NOPE234567")).status_code == 404


async def test_teacher_lists_and_revokes_only_own_students_certificates(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fpb")
    _, oh = await _user(async_client, "fpbo", db_session, role="teacher")
    items = (await async_client.get(f"{BASE}/teacher/certificates", headers=th)).json()
    assert [i["id"] for i in items] == [cid]
    assert {"id", "code", "student_full_name", "issued_at", "revoked", "revoked_at",
            "revoked_reason"} <= set(items[0])
    assert (await async_client.get(f"{BASE}/teacher/certificates", headers=oh)).json() == []
    url = f"{BASE}/certificates/{cid}/revoke"
    assert (await async_client.post(url, headers=oh, json={"reason": "cheating"})).status_code == 404
    assert (await async_client.post(url, headers=th, json={"reason": "ab"})).status_code == 422
    assert (await async_client.post(url, headers=th, json={"reason": "cheating"})).status_code == 200
    assert (await async_client.post(url, headers=th, json={"reason": "cheating"})).status_code == 409
    items = (await async_client.get(f"{BASE}/teacher/certificates", headers=th)).json()
    assert items[0]["revoked"] is True and items[0]["revoked_reason"] == "cheating"
    db_session.expire_all()
    row = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.id == cid))).scalar_one()
    assert row.revoked_by_teacher_id == tid and row.revoked_at is not None


async def test_revoked_certificate_shows_revoked_on_verify(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fpc")
    await async_client.post(f"{BASE}/certificates/{cid}/revoke", headers=th, json={"reason": "cheating"})
    body = (await async_client.get(f"{BASE}/verify/{code}")).json()
    assert body["revoked"] is True and body["revoked_at"]
    assert "revoked_reason" not in body
    p = await async_client.get(f"/api/v1/student/public/{username}")
    assert p.status_code == 200, p.text
    assert p.json()["fullstack_certificate"] is None


async def test_public_profile_shows_active_certificate(async_client, db_session):
    sid, sh, tid, th, cid, code, username = await _certified(async_client, db_session, "fpd")
    p = (await async_client.get(f"/api/v1/student/public/{username}")).json()
    assert p["fullstack_certificate"]["code"] == code
    assert "issued_at" in p["fullstack_certificate"]
