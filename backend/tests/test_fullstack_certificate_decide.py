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
ALL_OK = {"explain_code": True, "live_change": True, "algorithms": True, "accessibility": True,
          "userbot_telethon": True, "userbot_pyrogram": True, "capstone_live": True}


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
    assert len(items[0]["requirements"]) == 18
    assert "student_full_name" in items[0] and "checks" in items[0]
    other = (await async_client.get(f"{BASE}/teacher/defenses", headers=oh)).json()
    assert did not in [i["id"] for i in other]


async def test_other_teacher_cannot_decide(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_o")
    _, oh = await _user(async_client, "fdc_oo", db_session, role="teacher")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide",
                                headers=oh, json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 404
    row = (await db_session.execute(
        select(FullStackDefense.status).where(FullStackDefense.id == did))).scalar_one()
    assert row == REQUESTED


async def test_all_four_pass_issues_certificate(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_p")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide",
                                headers=th, json={"decision": "approve", "checks": ALL_OK})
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
    assert len(json.loads(cert.evidence_json)) == 18
    notes = (await db_session.execute(
        select(Notification).where(Notification.student_id == sid,
                                   Notification.type == "fullstack_result"))).scalars().all()
    assert len(notes) == 1


async def test_one_failed_check_needs_note_and_fails(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_f")
    checks = {**ALL_OK, "algorithms": False}
    url = f"{BASE}/teacher/defenses/{did}/decide"
    assert (await async_client.post(url, headers=th, json={"decision": "reject", "checks": checks})).status_code == 422
    assert (await async_client.post(url, headers=th, json={"decision": "reject", "checks": checks, "teacher_note": "  "})
            ).status_code == 422
    r = await async_client.post(url, headers=th, json={"decision": "reject", "checks": checks, "teacher_note": "study sorting"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == FAILED and r.json()["certificate_code"] is None
    assert (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).first() is None
    me = (await async_client.get(f"{BASE}/me", headers=sh)).json()
    assert me["last_failed"]["teacher_note"] == "study sorting"
    assert me["certificate"] is None


async def _status_and_cert(db_session, did, sid):
    db_session.expire_all()
    st = (await db_session.execute(
        select(FullStackDefense.status).where(FullStackDefense.id == did))).scalar_one()
    cert = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).first()
    return st, cert


async def test_reject_with_all_checks_true_is_400(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_ra")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "reject", "checks": ALL_OK, "teacher_note": "no"})
    assert r.status_code == 400, r.text
    st, cert = await _status_and_cert(db_session, did, sid)
    assert st == REQUESTED and cert is None


async def test_approve_with_one_false_check_is_400(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_ap")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "approve", "checks": {**ALL_OK, "algorithms": False},
                                      "teacher_note": "x"})
    assert r.status_code == 400, r.text
    st, cert = await _status_and_cert(db_session, did, sid)
    assert st == REQUESTED and cert is None


async def test_decision_is_required(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_nd")
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"checks": ALL_OK})
    assert r.status_code == 422


async def test_decide_twice_is_409(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_d")
    url = f"{BASE}/teacher/defenses/{did}/decide"
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": ALL_OK})).status_code == 200
    assert (await async_client.post(url, headers=th, json={"decision": "approve", "checks": ALL_OK})).status_code == 409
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


async def test_decide_loses_race_rowcount_zero_is_409(async_client, db_session, all_done, monkeypatch):
    from sqlalchemy import update
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_r")
    real = fc.compute_requirements

    async def racing(db, student_id):
        out = await real(db, student_id)
        await db_session.execute(update(FullStackDefense).where(FullStackDefense.id == did)
                                 .values(status=FAILED))
        await db_session.commit()  # a concurrent decide committed first
        return out

    monkeypatch.setattr(fc, "compute_requirements", racing)
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 409
    assert (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).first() is None


async def test_code_collision_retries_with_fresh_code(async_client, db_session, all_done, monkeypatch):
    other, _ = await _user(async_client, "fdc_cc_o", db_session)
    db_session.add(FullStackCertificate(student_id=other, code="ZZ22KK33MM", evidence_json="[]"))
    await db_session.commit()
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_cc")
    codes = iter(["ZZ22KK33MM", "YY44JJ55NN"])
    monkeypatch.setattr(fc, "generate_code", lambda: next(codes))
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == PASSED and r.json()["certificate_code"] == "YY44JJ55NN"
    certs = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalars().all()
    assert [c.code for c in certs] == ["YY44JJ55NN"]


async def test_already_certified_student_is_409_and_defense_stays_open(async_client, db_session, all_done):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_ac")
    db_session.add(FullStackCertificate(student_id=sid, code="XX66HH77PP", evidence_json="[]"))
    await db_session.commit()
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide", headers=th,
                                json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 409
    db_session.expire_all()
    st = (await db_session.execute(
        select(FullStackDefense.status).where(FullStackDefense.id == did))).scalar_one()
    assert st == REQUESTED


async def test_defense_request_integrity_error_maps_to_409(async_client, db_session, all_done, monkeypatch):
    from app.api.v1.endpoints import fullstack as ep
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_ie")
    real = ep._defenses

    async def blind(db, student_id, status_):
        return [] if status_ == REQUESTED else await real(db, student_id, status_)

    monkeypatch.setattr(ep, "_defenses", blind)  # skip the pre-check; the index must stop it
    assert (await async_client.post(f"{BASE}/defense", headers=sh)).status_code == 409


async def test_certificate_evidence_excludes_locked_items(async_client, db_session, all_done, monkeypatch):
    sid, sh, tid, th, did = await _open_defense(async_client, db_session, "fdc_lk")
    locked = fc.Requirement("ai_extra", "AI", "AI", True, None)
    monkeypatch.setattr(fc, "REQUIREMENTS", list(fc.REQUIREMENTS) + [locked])
    r = await async_client.post(f"{BASE}/teacher/defenses/{did}/decide",
                                headers=th, json={"decision": "approve", "checks": ALL_OK})
    assert r.status_code == 200, r.text
    cert = (await db_session.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one()
    ev = json.loads(cert.evidence_json)
    assert len(ev) == 18 and "ai_extra" not in [e["key"] for e in ev]
