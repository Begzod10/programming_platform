"""The parent/group bot reads weekly_lessons, weekly_exercises and weekly_rank from /bot/student-stats; they must exist
and cover the current calendar week (Monday 00:00 Asia/Tashkent), with weekly points including today's."""
import uuid
from datetime import timedelta

import pytest_asyncio
from sqlalchemy import delete, select

from app.config import settings
from app.db.database import AsyncSessionLocal
from app.models.course import Course, student_courses
from app.models.exercise import Exercise, ExerciseSubmission
from app.models.lesson import Lesson, LessonCompletion
from app.models.project import Project
from app.models.ranking import Ranking
from app.models.submission import Submission
from app.models.user import Student
from app.utils.datetime_utils import utcnow

H = {"X-Internal-Secret": "test-secret-xyz"}
_made: list = []   # (student_id, course_id) pairs; other suites assume low, fixed course/lesson ids, so clean up


@pytest_asyncio.fixture(autouse=True)
async def _cleanup():
    yield
    async with AsyncSessionLocal() as db:
        for sid, cid in _made:
            lesson_ids = (await db.execute(select(Lesson.id).where(Lesson.course_id == cid))).scalars().all()
            ex_ids = (await db.execute(select(Exercise.id).where(Exercise.lesson_id.in_(lesson_ids)))).scalars().all()
            await db.execute(delete(Submission).where(Submission.student_id == sid))
            await db.execute(delete(Project).where(Project.student_id == sid))
            await db.execute(delete(ExerciseSubmission).where(ExerciseSubmission.exercise_id.in_(ex_ids)))
            await db.execute(delete(Exercise).where(Exercise.id.in_(ex_ids)))
            await db.execute(delete(LessonCompletion).where(LessonCompletion.lesson_id.in_(lesson_ids)))
            await db.execute(delete(Lesson).where(Lesson.id.in_(lesson_ids)))
            await db.execute(delete(student_courses).where(student_courses.c.course_id == cid))
            await db.execute(delete(Course).where(Course.id == cid))
            await db.execute(delete(Ranking).where(Ranking.student_id == sid))
            await db.execute(delete(Student).where(Student.id == sid))
        await db.commit()
    _made.clear()


async def _setup(*, lessons=3):
    uid = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        s = Student(username=f"ws_{uid}", email=f"ws_{uid}@example.com", hashed_password="x", full_name="W Student")
        db.add(s)
        await db.flush()
        c = Course(title="Kurs", description="d", instructor_id=s.id, difficulty_level="Beginner",
                   duration_weeks=1, max_points=10, is_published=True)
        db.add(c)
        await db.flush()
        await db.execute(student_courses.insert().values(student_id=s.id, course_id=c.id))
        ls = []
        for i in range(lessons):
            l = Lesson(course_id=c.id, title=f"L{i}", order=i)
            db.add(l)
            ls.append(l)
        await db.flush()
        ex = Exercise(lesson_id=ls[0].id, title="e", description="d", exercise_type="text_input")
        db.add(ex)
        await db.flush()
        await db.commit()
        _made.append((s.id, c.id))
        return s.id, [l.id for l in ls], ex.id


async def _complete(sid, lesson_id, when):
    async with AsyncSessionLocal() as db:
        db.add(LessonCompletion(student_id=sid, lesson_id=lesson_id, completed_at=when))
        await db.commit()


async def _submit(sid, ex_id, correct, when):
    async with AsyncSessionLocal() as db:
        db.add(ExerciseSubmission(exercise_id=ex_id, student_id=sid, student_answer="x",
                                  is_correct=correct, submitted_at=when))
        await db.commit()


async def _stats(async_client, monkeypatch, sid):
    monkeypatch.setattr(settings, "PARENT_BOT_SECRET", "test-secret-xyz")
    r = await async_client.get(f"/api/v1/bot/student-stats/{sid}", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


async def test_this_weeks_lessons_and_exercises_are_counted_and_older_ones_are_not(async_client, monkeypatch):
    sid, lessons, ex = await _setup()
    now = utcnow()
    await _complete(sid, lessons[0], now)
    await _complete(sid, lessons[1], now - timedelta(days=30))
    await _submit(sid, ex, True, now)
    await _submit(sid, ex, False, now)
    await _submit(sid, ex, True, now - timedelta(days=30))
    body = await _stats(async_client, monkeypatch, sid)
    assert body["weekly_lessons"] == 1
    assert body["weekly_exercises"] == {"correct": 1, "total": 2}
    c = body["courses"][0]
    assert c["lessons_completed"] == 2 and c["lessons_total"] == 3        # the course totals still count everything


async def test_weekly_points_include_today_and_the_weekly_rank_is_returned(async_client, monkeypatch):
    sid, _, _ = await _setup()
    async with AsyncSessionLocal() as db:
        r = (await db.execute(select(Ranking).where(Ranking.student_id == sid))).scalar_one_or_none()
        if r is None:
            r = Ranking(student_id=sid)
            db.add(r)
        r.weekly_points, r.daily_points, r.weekly_rank = 100, 30, 4
        await db.commit()
    body = await _stats(async_client, monkeypatch, sid)
    assert body["weekly_points"] == 130 and body["weekly_rank"] == 4


async def test_a_student_with_no_activity_gets_zeros(async_client, monkeypatch):
    sid, _, _ = await _setup()
    body = await _stats(async_client, monkeypatch, sid)
    assert body["weekly_lessons"] == 0 and body["weekly_exercises"] == {"correct": 0, "total": 0}
    assert body["weekly_rank"] == 0


def test_the_week_starts_on_monday_midnight_tashkent():
    from datetime import datetime, timezone
    from app.api.v1.endpoints.bot_stats import _week_start_utc
    # Sat 2026-11-07 12:00 UTC -> Monday 2026-11-02 00:00 Tashkent (UTC+5) = Sunday 2026-11-01 19:00 UTC
    assert _week_start_utc(datetime(2026, 11, 7, 12, tzinfo=timezone.utc)) == datetime(2026, 11, 1, 19, tzinfo=timezone.utc)
    # Mon 2026-11-02 00:30 Tashkent (= Sun 19:30 UTC) is already the new week
    assert _week_start_utc(datetime(2026, 11, 1, 19, 30, tzinfo=timezone.utc)) == datetime(2026, 11, 1, 19, tzinfo=timezone.utc)
    # Sun 2026-11-01 23:00 Tashkent (= 18:00 UTC) still belongs to the previous week
    assert _week_start_utc(datetime(2026, 11, 1, 18, tzinfo=timezone.utc)) == datetime(2026, 10, 25, 19, tzinfo=timezone.utc)


async def _project_submission(sid, *, submitted, points, updated=None):
    async with AsyncSessionLocal() as db:
        p = Project(student_id=sid, title="P", description="d", difficulty_level="Beginner")
        db.add(p)
        await db.flush()
        db.add(Submission(project_id=p.id, student_id=sid, status="Graded" if points else "Submitted",
                          points_earned=points, submitted_at=submitted, updated_at=updated or submitted))
        await db.commit()


async def _scored(sid, ex_id, score, when):
    async with AsyncSessionLocal() as db:
        db.add(ExerciseSubmission(exercise_id=ex_id, student_id=sid, student_answer="x",
                                  is_correct=score > 0, score=score, submitted_at=when))
        await db.commit()


async def test_todays_exercises_report_correct_total_and_points_actually_awarded(async_client, monkeypatch):
    sid, _, ex = await _setup()
    now = utcnow()
    await _scored(sid, ex, 10, now)          # solved today, +10
    await _scored(sid, ex, 0, now)           # wrong / repeat today, +0
    await _scored(sid, ex, 10, now - timedelta(days=3))   # an earlier day: not today's
    body = await _stats(async_client, monkeypatch, sid)
    assert body["daily_exercises"] == {"total": 2, "correct": 1, "points": 10}


async def test_todays_projects_count_submissions_and_points_graded_today(async_client, monkeypatch):
    sid, _, _ = await _setup()
    now = utcnow()
    await _project_submission(sid, submitted=now, points=90)                      # submitted + graded today
    await _project_submission(sid, submitted=now, points=0)                       # submitted today, not graded yet
    await _project_submission(sid, submitted=now - timedelta(days=3), points=70, updated=now)   # graded today
    await _project_submission(sid, submitted=now - timedelta(days=3), points=50)  # old, graded long ago
    body = await _stats(async_client, monkeypatch, sid)
    assert (body["daily_projects"]["submitted"], body["daily_projects"]["points"]) == (2, 160)


async def test_no_activity_today_gives_zero_daily_blocks(async_client, monkeypatch):
    sid, _, _ = await _setup()
    body = await _stats(async_client, monkeypatch, sid)
    assert body["daily_exercises"] == {"total": 0, "correct": 0, "points": 0}
    assert (body["daily_projects"]["submitted"], body["daily_projects"]["points"]) == (0, 0)


def test_the_day_starts_at_midnight_tashkent():
    from datetime import datetime, timezone
    from app.api.v1.endpoints.bot_stats import _day_start_utc
    # 2026-11-09 14:00 UTC = 19:00 Tashkent -> that day's 00:00 Tashkent = 2026-11-08 19:00 UTC
    assert _day_start_utc(datetime(2026, 11, 9, 14, tzinfo=timezone.utc)) == datetime(2026, 11, 8, 19, tzinfo=timezone.utc)
    # 2026-11-08 20:00 UTC = 01:00 Tashkent on the 9th -> still the 9th
    assert _day_start_utc(datetime(2026, 11, 8, 20, tzinfo=timezone.utc)) == datetime(2026, 11, 8, 19, tzinfo=timezone.utc)


# ---- group-report comments + Sunday weekly group report (2026-12-22) ----

async def _project(sid, *, status, grade=None, submitted=None, reviewed=None):
    async with AsyncSessionLocal() as db:
        db.add(Project(student_id=sid, title="P", description="d", difficulty_level="Beginner",
                       status=status, grade=grade, submitted_at=submitted, reviewed_at=reviewed))
        await db.commit()


async def _ranking(sid, **values):
    async with AsyncSessionLocal() as db:
        r = (await db.execute(select(Ranking).where(Ranking.student_id == sid))).scalar_one_or_none()
        if r is None:
            r = Ranking(student_id=sid)
            db.add(r)
        for k, v in values.items():
            setattr(r, k, v)
        await db.commit()


async def test_todays_reviews_give_approved_rejected_grades_and_pending(async_client, monkeypatch):
    sid, _, _ = await _setup()
    now = utcnow()
    await _project(sid, status="Approved", grade="A", submitted=now, reviewed=now)
    await _project(sid, status="Approved", grade="B", submitted=now - timedelta(days=3), reviewed=now)
    await _project(sid, status="Rejected", grade="F", submitted=now, reviewed=now)
    await _project(sid, status="Submitted", submitted=now)
    await _project(sid, status="Approved", grade="C", submitted=now - timedelta(days=5),
                   reviewed=now - timedelta(days=4))          # reviewed on an earlier day
    body = await _stats(async_client, monkeypatch, sid)
    dp = body["daily_projects"]
    assert dp["approved"] == 2 and dp["rejected"] == 1 and dp["pending"] == 1
    assert sorted(dp["grades"]) == ["A", "B"]


async def test_daily_points_come_from_the_ranking(async_client, monkeypatch):
    sid, _, _ = await _setup()
    await _ranking(sid, daily_points=42)
    body = await _stats(async_client, monkeypatch, sid)
    assert body["daily_points"] == 42


async def test_last_active_at_falls_back_to_the_latest_activity_when_never_seen(async_client, monkeypatch):
    sid, _, ex = await _setup()
    when = utcnow() - timedelta(days=4)
    await _submit(sid, ex, True, when)
    await _submit(sid, ex, True, when - timedelta(days=2))
    body = await _stats(async_client, monkeypatch, sid)
    assert body["last_active_at"][:16] == when.isoformat()[:16]


async def test_last_active_at_prefers_a_later_last_seen(async_client, monkeypatch):
    sid, _, ex = await _setup()
    seen = utcnow() - timedelta(hours=1)
    await _submit(sid, ex, True, utcnow() - timedelta(days=4))
    async with AsyncSessionLocal() as db:
        s = await db.get(Student, sid)
        s.last_seen_at = seen
        await db.commit()
    body = await _stats(async_client, monkeypatch, sid)
    assert body["last_active_at"][:16] == seen.isoformat()[:16]


async def test_last_active_at_is_null_without_any_trace(async_client, monkeypatch):
    sid, _, _ = await _setup()
    body = await _stats(async_client, monkeypatch, sid)
    assert body["last_active_at"] is None


async def test_weekly_active_days_count_distinct_days_with_any_work(async_client, monkeypatch):
    from app.api.v1.endpoints import bot_stats
    sid, lessons, ex = await _setup()
    now = utcnow()
    monkeypatch.setattr(bot_stats, "_week_start_utc", lambda now=None: utcnow() - timedelta(days=3))
    await _submit(sid, ex, True, now)
    await _submit(sid, ex, False, now)
    await _complete(sid, lessons[0], now - timedelta(days=1))
    await _project(sid, status="Submitted", submitted=now - timedelta(days=1))
    await _submit(sid, ex, True, now - timedelta(days=6))     # before the week
    body = await _stats(async_client, monkeypatch, sid)
    assert body["weekly_active_days"] == 2


async def test_weekly_projects_count_submissions_and_reviews_this_week(async_client, monkeypatch):
    from app.api.v1.endpoints import bot_stats
    sid, _, _ = await _setup()
    now = utcnow()
    monkeypatch.setattr(bot_stats, "_week_start_utc", lambda now=None: utcnow() - timedelta(days=3))
    await _project(sid, status="Approved", grade="A", submitted=now, reviewed=now)
    await _project(sid, status="Rejected", grade="F", submitted=now - timedelta(days=1), reviewed=now)
    await _project(sid, status="Approved", grade="B", submitted=now - timedelta(days=9),
                   reviewed=now - timedelta(days=8))          # last week entirely
    body = await _stats(async_client, monkeypatch, sid)
    assert body["weekly_projects"] == {"submitted": 2, "approved": 1, "rejected": 1}


async def test_last_week_points_are_reported_and_null_until_the_first_snapshot(async_client, monkeypatch):
    sid, _, _ = await _setup()
    await _ranking(sid, weekly_points=5)
    body = await _stats(async_client, monkeypatch, sid)
    assert body["last_week_points"] is None
    await _ranking(sid, last_week_points=500)
    body = await _stats(async_client, monkeypatch, sid)
    assert body["last_week_points"] == 500


async def test_the_weekly_reset_snapshots_the_whole_week_including_sunday(async_client):
    from app.services.ranking_service import RankingService
    sid, _, _ = await _setup()
    await _ranking(sid, weekly_points=100, daily_points=30, monthly_points=200)
    async with AsyncSessionLocal() as db:
        await RankingService(db).reset_weekly_points()
    async with AsyncSessionLocal() as db:
        r = (await db.execute(select(Ranking).where(Ranking.student_id == sid))).scalar_one()
        # Sunday's points belong to the week that ended, whichever midnight job runs first
        assert (r.last_week_points, r.weekly_points, r.daily_points, r.monthly_points) == (130, 0, 0, 230)


async def test_startup_adds_the_last_week_points_column_on_prod():
    from app.db.database import _reconcile_indexes
    from tests.test_last_login_tracking import _RecordingConn
    conn = _RecordingConn()
    await _reconcile_indexes(conn)
    assert "ALTER TABLE rankings ADD COLUMN IF NOT EXISTS last_week_points INTEGER" in conn.sql
