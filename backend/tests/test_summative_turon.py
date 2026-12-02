"""Summative tests for Turon students: per school quarter summative 1, summative 2
and a final, each open in a fixed Tashkent-time window from SUMMATIVE_CALENDAR,
one attempt each, a missed window counts 0, a teacher can reopen one test once.

Q2 2026/27 (the quarter these tests run in):
  quarter 10 Nov – 27 Dec, S1 3–9 Dec, S2 13–19 Dec, Final 21–27 Dec.
  Tashkent is UTC+5, so "3 Dec 00:00 Tashkent" is 2 Dec 19:00 UTC.
"""
import random
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.db.database import AsyncSessionLocal
from app.models.course import Course
from app.models.group import Group, student_groups
from app.models.lesson import Lesson, LessonCompletion
from app.models.lesson_question import LessonQuestion
from app.models.summative import SummativeAttempt
from app.models.user import Student
from app.services import summative_calendar as cal

UTC = timezone.utc


def utc(*a):
    return datetime(*a, tzinfo=UTC)


Q2_START = utc(2026, 11, 9, 19)        # 10 Nov 00:00 Tashkent
S1_OPEN = utc(2026, 12, 2, 19)         # 3 Dec 00:00 Tashkent
S1_CLOSE = utc(2026, 12, 9, 19)        # 10 Dec 00:00 Tashkent (exclusive)
IN_S1 = utc(2026, 12, 5, 8)
AFTER_S1 = utc(2026, 12, 10, 8)
IN_S2 = utc(2026, 12, 14, 8)
IN_FINAL = utc(2026, 12, 22, 8)


def clock(now):
    return patch("app.api.v1.endpoints.summative.utcnow", return_value=now)


# ── the calendar itself (pure) ────────────────────────────────────────────────

def test_calendar_has_four_quarters_with_three_windows_each():
    assert [q["key"] for q in cal.SUMMATIVE_CALENDAR] == ["2026-27-Q1", "2026-27-Q2", "2026-27-Q3", "2026-27-Q4"]
    for q in cal.SUMMATIVE_CALENDAR:
        assert set(q["windows"]) == set(cal.KINDS)
        for first, last in q["windows"].values():
            assert (last - first).days == 6  # 7 days, both ends inclusive
            assert q["start"] <= first <= last <= q["end"]
    q2 = cal.quarter_by_key("2026-27-Q2")
    assert q2["windows"]["summative_1"] == (date(2026, 12, 3), date(2026, 12, 9))
    assert q2["windows"]["final"] == (date(2026, 12, 21), date(2026, 12, 27))


def test_windows_are_tashkent_days():
    q2 = cal.quarter_by_key("2026-27-Q2")
    assert cal.window_bounds(q2, "summative_1") == (S1_OPEN, S1_CLOSE)
    assert cal.quarter_start(q2) == Q2_START
    assert not cal.is_open(q2, "summative_1", S1_OPEN - timedelta(seconds=1))
    assert cal.is_open(q2, "summative_1", S1_OPEN)
    assert cal.is_open(q2, "summative_1", S1_CLOSE - timedelta(seconds=1))   # 9 Dec 23:59:59 Tashkent
    assert not cal.is_open(q2, "summative_1", S1_CLOSE)


def test_current_quarter():
    assert cal.current_quarter(IN_S1)["key"] == "2026-27-Q2"
    assert cal.current_quarter(utc(2026, 10, 1))["key"] == "2026-27-Q1"
    assert cal.current_quarter(utc(2027, 5, 20))["key"] == "2026-27-Q4"
    # holidays between quarters: the next quarter is shown
    assert cal.current_quarter(utc(2027, 1, 3))["key"] == "2026-27-Q3"


def test_sizes():
    assert cal.size("summative_1") == (30, 30)
    assert cal.size("summative_2") == (30, 30)
    assert cal.size("final") == (40, 45)


# ── fixtures ──────────────────────────────────────────────────────────────────

async def _register(async_client, prefix):
    uid = uuid.uuid4().hex[:8]
    username, password = f"{prefix}_{uid}", "securepass123"
    reg = await async_client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": password})
    assert reg.status_code == 201, reg.text
    login = await async_client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert login.status_code == 200, login.text
    return reg.json()["user"]["id"], {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _make_lessons(teacher_id, n):
    """n lessons with 45 quiz questions each (enough for a 40-question final from any one lesson)."""
    async with AsyncSessionLocal() as db:
        c = Course(title="Py", description="d", instructor_id=teacher_id, difficulty_level="Beginner",
                   duration_weeks=1, max_points=10, is_published=True)
        db.add(c)
        await db.flush()
        lessons = [Lesson(course_id=c.id, title=f"Dars {i}", order=i) for i in range(n)]
        db.add_all(lessons)
        await db.flush()
        for les in lessons:
            for k in range(45):
                db.add(LessonQuestion(
                    lesson_id=les.id, question_text=f"Savol {les.id}-{k} nima?",
                    options=[f"a{k}", f"b{k}", f"c{k}", f"d{k}"], correct_option=0,
                    time_limit=30, points=1000, order_index=k,
                ))
        await db.commit()
        return [les.id for les in lessons]


async def _complete(student_id, lesson_id, when):
    async with AsyncSessionLocal() as db:
        db.add(LessonCompletion(student_id=student_id, lesson_id=lesson_id, completed_at=when))
        await db.commit()


@pytest_asyncio.fixture
async def world(async_client):
    teacher_id, teacher = await _register(async_client, "smteacher")
    other_teacher_id, other_teacher = await _register(async_client, "smother")
    turon_id, turon = await _register(async_client, "smturon")
    gennis_id, gennis = await _register(async_client, "smgennis")
    async with AsyncSessionLocal() as db:
        await db.execute(update(Student).where(Student.id.in_([teacher_id, other_teacher_id])).values(role="teacher"))
        await db.execute(update(Student).where(Student.id == turon_id).values(turon_id=random.randint(10**6, 10**9)))
        await db.execute(update(Student).where(Student.id == gennis_id).values(gennis_id=random.randint(10**6, 10**9)))
        g = Group(name=f"7-A {uuid.uuid4().hex[:4]}", teacher_id=teacher_id)
        db.add(g)
        await db.flush()
        await db.execute(student_groups.insert().values(student_id=turon_id, group_id=g.id))
        await db.execute(student_groups.insert().values(student_id=gennis_id, group_id=g.id))
        group_id = g.id
        await db.commit()
    a, b, c = await _make_lessons(teacher_id, 3)
    await _complete(turon_id, a, utc(2026, 11, 5))      # Q1 (before 10 Nov)
    await _complete(turon_id, b, utc(2026, 11, 20))     # Q2, before S1
    await _complete(turon_id, c, utc(2026, 12, 4))      # Q2, after S1 opened
    return {
        "teacher": teacher, "other_teacher": other_teacher, "turon": turon, "turon_id": turon_id,
        "gennis": gennis, "group_id": group_id, "lessons": {"q1": a, "before_s1": b, "after_s1": c},
    }


async def _tests_by_kind(async_client, headers):
    r = await async_client.get("/api/v1/summative/available", headers=headers)
    assert r.status_code == 200, r.text
    return r.json(), {t["kind"]: t for t in r.json()["tests"]}


async def _start(async_client, headers, kind):
    return await async_client.post("/api/v1/summative/start", json={"kind": kind, "lang": "uz"}, headers=headers)


async def _attempt_lessons(attempt_id):
    async with AsyncSessionLocal() as db:
        att = (await db.execute(select(SummativeAttempt).where(SummativeAttempt.id == attempt_id))).scalar_one()
        return att, {q["lesson_id"] for q in att.questions}


# ── Turon only ────────────────────────────────────────────────────────────────

async def test_non_turon_student_is_not_eligible_and_refused(async_client, world):
    h = world["gennis"]
    with clock(IN_S1):
        r = await async_client.get("/api/v1/summative/available", headers=h)
        assert r.status_code == 200 and r.json()["eligible"] is False
        assert (await _start(async_client, h, "summative_1")).status_code == 403
        assert (await async_client.get("/api/v1/summative/history", headers=h)).status_code == 403
        assert (await async_client.get("/api/v1/summative/1", headers=h)).status_code == 403
        assert (await async_client.post("/api/v1/summative/1/submit", json={"answers": []}, headers=h)).status_code == 403
        assert (await async_client.post("/api/v1/summative/1/save", json={"answers": []}, headers=h)).status_code == 403
        assert (await async_client.post("/api/v1/summative/1/violation", json={}, headers=h)).status_code == 403
        assert (await async_client.post("/api/v1/summative/1/hint", json={"q": 0}, headers=h)).status_code == 403


async def test_demo_turon_account_is_not_eligible(async_client, world):
    async with AsyncSessionLocal() as db:
        await db.execute(update(Student).where(Student.id == world["turon_id"]).values(is_demo=True))
        await db.commit()
    with clock(IN_S1):
        r = await async_client.get("/api/v1/summative/available", headers=world["turon"])
        # demo accounts are refused by the global demo gate, or reported not eligible
        assert r.status_code == 403 or r.json()["eligible"] is False
        assert (await _start(async_client, world["turon"], "summative_1")).status_code == 403


# ── windows ───────────────────────────────────────────────────────────────────

async def test_states_and_start_follow_the_window(async_client, world):
    h = world["turon"]
    with clock(S1_OPEN - timedelta(minutes=1)):
        data, tests = await _tests_by_kind(async_client, h)
        assert data["eligible"] is True and data["quarter"]["key"] == "2026-27-Q2"
        assert [t["kind"] for t in data["tests"]] == ["summative_1", "summative_2", "final"]
        assert tests["summative_1"]["state"] == "upcoming"
        assert tests["summative_1"]["start"] == "2026-12-03" and tests["summative_1"]["end"] == "2026-12-09"
        assert (await _start(async_client, h, "summative_1")).status_code == 409
    with clock(S1_OPEN):
        _, tests = await _tests_by_kind(async_client, h)
        assert tests["summative_1"]["state"] == "open"
        assert tests["summative_2"]["state"] == "upcoming" and tests["final"]["state"] == "upcoming"
        assert (await _start(async_client, h, "summative_2")).status_code == 409
        assert (await _start(async_client, h, "final")).status_code == 409
        r = await _start(async_client, h, "summative_1")
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 30 and r.json()["remaining_seconds"] == 30 * 60
        assert "penalty" not in r.json() or r.json()["penalty"] == 0


async def test_unknown_kind_is_rejected(async_client, world):
    with clock(IN_S1):
        assert (await _start(async_client, world["turon"], "bogus")).status_code == 422


# ── question pools ────────────────────────────────────────────────────────────

async def test_summative_1_pool_is_lessons_since_quarter_start(async_client, world):
    with clock(IN_S1):
        r = await _start(async_client, world["turon"], "summative_1")
        assert r.status_code == 200, r.text
    att, lessons = await _attempt_lessons(r.json()["id"])
    assert lessons == {world["lessons"]["before_s1"], world["lessons"]["after_s1"]}
    assert (att.quarter_key, att.kind) == ("2026-27-Q2", "summative_1")


async def test_summative_2_pool_is_lessons_since_s1_window_start(async_client, world):
    with clock(IN_S2):
        r = await _start(async_client, world["turon"], "summative_2")
        assert r.status_code == 200, r.text
    _, lessons = await _attempt_lessons(r.json()["id"])
    assert lessons == {world["lessons"]["after_s1"]}


async def test_final_pool_is_the_whole_quarter_and_is_40_questions_45_minutes(async_client, world):
    with clock(IN_FINAL):
        r = await _start(async_client, world["turon"], "final")
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 40 and r.json()["remaining_seconds"] == 45 * 60
    att, lessons = await _attempt_lessons(r.json()["id"])
    assert lessons == {world["lessons"]["before_s1"], world["lessons"]["after_s1"]}
    assert att.time_limit_seconds == 45 * 60


async def test_too_few_questions_gives_a_clear_message(async_client, world):
    # S2 window, but nothing was completed since S1 opened except lesson c -> delete it
    async with AsyncSessionLocal() as db:
        await db.execute(LessonCompletion.__table__.delete().where(
            LessonCompletion.student_id == world["turon_id"], LessonCompletion.lesson_id == world["lessons"]["after_s1"]))
        await db.commit()
    with clock(IN_S2):
        r = await _start(async_client, world["turon"], "summative_2")
    assert r.status_code == 400
    assert "savol yetarli emas" in r.json()["error"]["message"]


# ── one attempt ───────────────────────────────────────────────────────────────

async def test_only_one_attempt_per_test(async_client, world):
    h = world["turon"]
    with clock(IN_S1):
        first = await _start(async_client, h, "summative_1")
        again = await _start(async_client, h, "summative_1")   # double click while running: same attempt
        assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
        sub = await async_client.post(f"/api/v1/summative/{first.json()['id']}/submit", json={"answers": [0] * 30}, headers=h)
        assert sub.status_code == 200
        r = await _start(async_client, h, "summative_1")
        assert r.status_code == 409
        _, tests = await _tests_by_kind(async_client, h)
        assert tests["summative_1"]["state"] == "done"
        assert tests["summative_1"]["score"] == sub.json()["score"]


async def test_database_refuses_a_duplicate_attempt_row(world):
    def row():
        return SummativeAttempt(student_id=world["turon_id"], questions=[], quarter_key="2026-27-Q2",
                                kind="summative_1", attempt_no=1)
    async with AsyncSessionLocal() as db:
        db.add(row())
        await db.commit()
        db.add(row())
        with pytest.raises(IntegrityError):
            await db.commit()


# ── missed = 0 ────────────────────────────────────────────────────────────────

async def test_missed_window_counts_zero_on_read(async_client, world):
    h = world["turon"]
    with clock(AFTER_S1):
        _, tests = await _tests_by_kind(async_client, h)
        assert tests["summative_1"]["state"] == "missed" and tests["summative_1"]["score"] == 0
        assert (await _start(async_client, h, "summative_1")).status_code == 409
        hist = (await async_client.get("/api/v1/summative/history", headers=h)).json()
    missed = [x for x in hist if x["status"] == "missed"]
    assert [(x["quarter_key"], x["kind"], x["score"]) for x in missed] == [("2026-27-Q2", "summative_1", 0)]
    async with AsyncSessionLocal() as db:   # computed, not stored
        n = (await db.execute(select(SummativeAttempt).where(SummativeAttempt.student_id == world["turon_id"]))).all()
        assert n == []


# ── teacher view + reopen ─────────────────────────────────────────────────────

async def test_teacher_overview_lists_turon_students_with_status(async_client, world):
    with clock(AFTER_S1):
        r = await async_client.get("/api/v1/summative/teacher/overview", headers=world["teacher"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["quarter"]["key"] == "2026-27-Q2"
    group = next(g for g in data["groups"] if g["id"] == world["group_id"])
    ids = [s["id"] for s in group["students"]]
    assert ids == [world["turon_id"]]          # the Gennis student is not listed
    s1 = group["students"][0]["tests"]["summative_1"]
    assert s1["state"] == "missed" and s1["score"] == 0 and s1["can_reopen"] is True
    assert group["students"][0]["tests"]["summative_2"]["can_reopen"] is False


async def test_students_cannot_use_teacher_endpoints(async_client, world):
    assert (await async_client.get("/api/v1/summative/teacher/overview", headers=world["turon"])).status_code == 403


async def test_teacher_reopens_once_for_own_student(async_client, world):
    h, t = world["turon"], world["teacher"]
    body = {"student_id": world["turon_id"], "kind": "summative_1", "quarter_key": "2026-27-Q2"}
    with clock(AFTER_S1):
        other = await async_client.post("/api/v1/summative/teacher/reopen", json=body, headers=world["other_teacher"])
        assert other.status_code == 403
        not_yet = await async_client.post("/api/v1/summative/teacher/reopen",
                                          json={**body, "kind": "summative_2"}, headers=t)
        assert not_yet.status_code == 409          # S2 not missed or done yet: nothing to reopen
        ok = await async_client.post("/api/v1/summative/teacher/reopen", json=body, headers=t)
        assert ok.status_code == 200, ok.text
        dup = await async_client.post("/api/v1/summative/teacher/reopen", json=body, headers=t)
        assert dup.status_code == 409               # already reopened and unused
        _, tests = await _tests_by_kind(async_client, h)
        assert tests["summative_1"]["state"] == "reopened"
        r = await _start(async_client, h, "summative_1")
        assert r.status_code == 200, r.text
        await async_client.post(f"/api/v1/summative/{r.json()['id']}/submit", json={"answers": []}, headers=h)
        assert (await _start(async_client, h, "summative_1")).status_code == 409   # the extra attempt is used up
        _, tests = await _tests_by_kind(async_client, h)
        assert tests["summative_1"]["state"] == "done"


async def test_reopen_expires_after_seven_days(async_client, world):
    body = {"student_id": world["turon_id"], "kind": "summative_1", "quarter_key": "2026-27-Q2"}
    with clock(AFTER_S1):
        assert (await async_client.post("/api/v1/summative/teacher/reopen", json=body, headers=world["teacher"])).status_code == 200
    with clock(AFTER_S1 + timedelta(days=7, minutes=1)):
        _, tests = await _tests_by_kind(async_client, world["turon"])
        assert tests["summative_1"]["state"] == "missed"
        assert (await _start(async_client, world["turon"], "summative_1")).status_code == 409


async def test_teacher_cannot_reopen_for_a_non_turon_student(async_client, world, db_session):
    gennis_id = (await db_session.execute(
        select(student_groups.c.student_id).where(student_groups.c.group_id == world["group_id"],
                                                  student_groups.c.student_id != world["turon_id"])
    )).scalar_one()
    with clock(AFTER_S1):
        r = await async_client.post("/api/v1/summative/teacher/reopen", json={
            "student_id": gennis_id, "kind": "summative_1", "quarter_key": "2026-27-Q2"}, headers=world["teacher"])
    assert r.status_code in (403, 404)
