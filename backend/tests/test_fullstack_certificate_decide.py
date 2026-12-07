import json

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.fullstack import FAILED, PASSED, REQUESTED, FullStackCertificate, FullStackDefense
from app.models.notification import Notification
from app.services import fullstack_certificate as fc
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user, all_done  # noqa: F401

ALPHABET = set("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
ALL_OK = {"explain_code": True, "live_change": True, "algorithms": True, "accessibility": True}


async def _open_defense(async_client, db, prefix):
    sid, sh = await _user(async_client, prefix + "s", db)
    tid, th = await _user(async_client, prefix + "t", db, role="teacher")
    await make_team(db, teacher_id=tid, students=[sid], lead_id=sid, tasks=[])
    r = await async_client.post(f"{BASE}/defense", headers=sh)
    assert r.status_code == 201, r.text
    return sid, sh, tid, th, r.json()["id"]


async def test_teacher_sees_only_own_defenses(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_l")
    _, _, _, oh, _ = await _open_defense(async_client, db_session, "fdc_lo")
    r = await async_client.get(f"{BASE}/teacher/defenses", headers=th)
    assert r.status_code == 200, r.text
    items = r.json()
    assert [i["id"] for i in items] == [did]
    assert items[0]["status"] == REQUESTED
    assert len(items[0]["requirements"]) == 6
    assert "student_full_name" in items[0] and "checks" in items[0]
    other = (await async_client.get(f"{BASE}/teacher/defenses", headers=oh)).json()
    assert did not in [i["id"] for i in other]


async def test_other_teacher_cannot_decide(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_o")
    _, oh = await _user(async_client, "fdc_oo", db_session, role="teacher")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide",
                                headers=oh, json={"checks": ALL_OK})
    assert r.status_code == 404
    row = (await db_session.execute(
        select(FullStackDefense.status).where(FullStackDefense.id == did))).scalar_one()
    assert row == REQUESTED


async def test_all_four_pass_issues_certificate(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_p")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide",
                                headers=th, json={"checks": ALL_OK})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == PASSED
    code = body["certificate_code"]
    assert len(code) == 10 and set(code) <= ALPHABET
    me = (await async_client.get(f"{BASE}/me", headers=sh)).json()
    assert me["certificate"]["code"] == code
    cert = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one()
    assert cert.issued_by_teacher_id == tid and cert.defense_id == did
    assert len(json.loads(cert.evidence_json)) == 6
    notes = (await db_session.execute(
        select(Notification).where(Notification.student_id == sid,
                                   Notification.type == "fullstack_result"))).scalars().all()
    assert len(notes) == 1


async def test_one_failed_check_needs_note_and_fails(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_f")
    checks = {**ALL_OK, "algorithms": False}
    url = f"{BASE}/teacher/defenses/{did}/decide"
    assert (await async_client.post(url, headers=th, json={"checks": checks})).status_code == 422
    assert (await async_client.post(url, headers=th, json={"checks": checks, "teacher_note": "  "})
            ).status_code == 422
    r = await async_client.post(url, headers=th, json={"checks": checks, "teacher_note": "study sorting"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == FAILED and r.json()["certificate_code"] is None
    assert (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).first() is None
    me = (await async_client.get(f"{BASE}/me", headers=sh)).json()
    assert me["last_failed"]["teacher_note"] == "study sorting"
    assert me["certificate"] is None


async def test_decide_twice_is_409(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_d")
    url = f"{BASE}/teacher/defenses/{did}/decide"
    assert (await async_client.post(url, headers=th, json={"checks": ALL_OK})).status_code == 200
    assert (await async_client.post(url, headers=th, json={"checks": ALL_OK})).status_code == 409
    certs = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalars().all()
    assert len(certs) == 1


async def test_only_one_requested_defense_per_student_in_db(async_client, db_session):
    sid, _ = await _user(async_client, "fdc_ix", db_session)

    def mk(status):
        return FullStackDefense(student_id=sid, status=status, requirements_snapshot_json="[]")

    db_session.add_all([mk(FAILED), mk(REQUESTED)])
    await db_session.commit()  # failed + requested is fine
    db_session.add(mk(REQUESTED))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
