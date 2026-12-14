"""Last login / last seen: the platform records when each user last logged in (last_login_at) and was
last seen on an authenticated request (last_seen_at, written at most once per throttle window), and
shows both only to the teacher who owns the student (GET /groups/, GET /flows/)."""
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, update

from app.db.database import _reconcile_indexes
from app.models.group import Group, student_groups
from app.models.user import Student
from app.services import presence


def _utc(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _register(client, prefix):
    uid = uuid.uuid4().hex[:8]
    username, password = f"{prefix}_{uid}", "securepass123"
    reg = await client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{prefix}_{uid}@example.com", "password": password})
    assert reg.status_code == 201, reg.text
    return reg.json()["user"]["id"], username, password


async def _login(client, username, password):
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _row(db_session, student_id):
    db_session.expire_all()
    return (await db_session.execute(select(Student).where(Student.id == student_id))).scalar_one()


# ── model + reconcile ──────────────────────────────────────────────────────────────────────────

class _RecordingConn:
    def __init__(self):
        self.sql = []

    async def execute(self, stmt, *args, **kwargs):
        self.sql.append(str(stmt))

    def begin_nested(self):
        conn = self

        class _Nested:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False
        return _Nested()


async def test_startup_adds_the_last_login_and_last_seen_columns_to_existing_students():
    conn = _RecordingConn()
    await _reconcile_indexes(conn)
    assert "ALTER TABLE students ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP WITH TIME ZONE" in conn.sql
    assert "ALTER TABLE students ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP WITH TIME ZONE" in conn.sql


def test_student_model_has_nullable_tz_aware_columns():
    for name in ("last_login_at", "last_seen_at"):
        col = Student.__table__.c[name]
        assert col.nullable is True
        assert col.type.timezone is True


# ── login ──────────────────────────────────────────────────────────────────────────────────────

async def test_local_login_sets_last_login_at(async_client, db_session):
    sid, username, password = await _register(async_client, "ll_local")
    assert (await _row(db_session, sid)).last_login_at is None
    before = datetime.now(timezone.utc) - timedelta(seconds=5)
    await _login(async_client, username, password)
    stamp = _utc((await _row(db_session, sid)).last_login_at)
    assert stamp is not None and stamp >= before


async def test_gennis_login_sets_last_login_at(async_client, db_session):
    ext_id = 900000 + int(uuid.uuid4().hex[:5], 16) % 99999
    gennis_data = {"source": "gennis", "type_user": "student",
                   "user": {"id": ext_id, "name": "Ali", "surname": "Valiyev", "role": "student"}}
    username = f"gl_{uuid.uuid4().hex[:8]}"
    with patch("app.services.gennis_service.GennisService.login", new=AsyncMock(return_value=gennis_data)), \
            patch("app.services.gennis_service.GennisService.sync_student_data", new=AsyncMock()):
        resp = await async_client.post("/api/v1/auth/login", json={"username": username, "password": "pw-123456"})
    assert resp.status_code == 200, resp.text
    row = (await db_session.execute(select(Student).where(Student.gennis_id == ext_id))).scalar_one()
    assert row.last_login_at is not None


async def test_failed_login_does_not_touch_last_login_at(async_client, db_session):
    sid, username, _ = await _register(async_client, "ll_fail")
    resp = await async_client.post("/api/v1/auth/login", json={"username": username, "password": "wrong-pass"})
    assert resp.status_code == 401
    assert (await _row(db_session, sid)).last_login_at is None


# ── last seen, throttled ───────────────────────────────────────────────────────────────────────

async def test_an_authenticated_request_sets_last_seen_at(async_client, db_session):
    sid, username, password = await _register(async_client, "ls_first")
    headers = await _login(async_client, username, password)
    await db_session.execute(update(Student).where(Student.id == sid).values(last_seen_at=None))
    await db_session.commit()
    assert (await async_client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert (await _row(db_session, sid)).last_seen_at is not None


async def test_requests_within_the_window_do_not_write_again(async_client, db_session):
    sid, username, password = await _register(async_client, "ls_window")
    headers = await _login(async_client, username, password)
    recent = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.execute(update(Student).where(Student.id == sid).values(last_seen_at=recent))
    await db_session.commit()
    for _ in range(3):
        assert (await async_client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert _utc((await _row(db_session, sid)).last_seen_at) == recent


async def test_a_request_after_the_window_writes_again(async_client, db_session):
    sid, username, password = await _register(async_client, "ls_after")
    headers = await _login(async_client, username, password)
    stale = datetime.now(timezone.utc) - timedelta(minutes=presence.LAST_SEEN_THROTTLE_MINUTES + 1)
    await db_session.execute(update(Student).where(Student.id == sid).values(last_seen_at=stale))
    await db_session.commit()
    assert (await async_client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert _utc((await _row(db_session, sid)).last_seen_at) > stale + timedelta(minutes=1)


async def test_touch_last_seen_decides_by_the_in_row_value(db_session):
    now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    student = Student(username=f"tl_{uuid.uuid4().hex[:8]}", email=f"tl_{uuid.uuid4().hex[:8]}@x.uz",
                      hashed_password="x")
    db_session.add(student)
    await db_session.commit()
    assert await presence.touch_last_seen(db_session, student, now=now) is True
    assert await presence.touch_last_seen(db_session, student, now=now + timedelta(minutes=4)) is False
    # SQLite hands timestamps back naive: still compared as UTC.
    student.last_seen_at = now.replace(tzinfo=None)
    assert await presence.touch_last_seen(db_session, student, now=now + timedelta(minutes=4)) is False
    assert await presence.touch_last_seen(db_session, student, now=now + timedelta(minutes=6)) is True


# ── who sees it ────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
async def roster(async_client, db_session):
    teacher_id, t_name, t_pw = await _register(async_client, "lt_teacher")
    other_id, o_name, o_pw = await _register(async_client, "lt_other")
    student_id, s_name, s_pw = await _register(async_client, "lt_student")
    stranger_id, _, _ = await _register(async_client, "lt_stranger")
    await db_session.execute(update(Student).where(Student.id.in_([teacher_id, other_id])).values(role="teacher"))
    group = Group(name="LT Group", teacher_id=teacher_id)
    other_group = Group(name="LT Other Group", teacher_id=other_id)
    db_session.add_all([group, other_group])
    await db_session.flush()
    await db_session.execute(student_groups.insert().values(student_id=student_id, group_id=group.id))
    await db_session.execute(student_groups.insert().values(student_id=stranger_id, group_id=other_group.id))
    await db_session.commit()
    headers = {"teacher": await _login(async_client, t_name, t_pw),
               "student": await _login(async_client, s_name, s_pw)}
    # Stamped after the logins above, which would overwrite it.
    seen = datetime(2026, 12, 13, 9, 30, tzinfo=timezone.utc)
    await db_session.execute(update(Student).where(Student.id.in_([student_id, stranger_id]))
                             .values(last_login_at=seen, last_seen_at=seen))
    await db_session.commit()
    return {"group_id": group.id, "student_id": student_id, "stranger_id": stranger_id,
            "student_username": s_name, **headers}


async def test_teacher_groups_list_shows_own_students_last_seen(async_client, roster):
    resp = await async_client.get("/api/v1/groups/", headers=roster["teacher"])
    assert resp.status_code == 200
    groups = resp.json()
    assert [g["id"] for g in groups] == [roster["group_id"]]
    students = groups[0]["students"]
    assert [s["id"] for s in students] == [roster["student_id"]]
    assert students[0]["last_login_at"].startswith("2026-12-13T09:30")
    assert students[0]["last_seen_at"].startswith("2026-12-13T09:30")
    assert roster["stranger_id"] not in {s["id"] for g in groups for s in g["students"]}


async def test_student_facing_responses_do_not_leak_the_fields(async_client, roster):
    me = await async_client.get("/api/v1/auth/me", headers=roster["student"])
    assert me.status_code == 200
    assert "last_login_at" not in me.json() and "last_seen_at" not in me.json()

    # GET /groups/{id} has no auth at all: it must stay without the fields.
    public_group = await async_client.get(f"/api/v1/groups/{roster['group_id']}")
    assert public_group.status_code == 200
    for s in public_group.json()["students"]:
        assert "last_login_at" not in s and "last_seen_at" not in s

    public = await async_client.get(f"/api/v1/students/public/{roster['student_username']}")
    assert "last_login_at" not in public.text and "last_seen_at" not in public.text

    other = await async_client.get(f"/api/v1/students/{roster['stranger_id']}", headers=roster["student"])
    assert "last_login_at" not in other.text and "last_seen_at" not in other.text


async def test_a_student_cannot_list_groups(async_client, roster):
    assert (await async_client.get("/api/v1/groups/", headers=roster["student"])).status_code == 403
