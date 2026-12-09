"""One-off regrade of blank-less single-key fill_in_blank exercises: dry run by default."""
import uuid

from sqlalchemy import select

from app.models.course import Course
from app.models.exercise import Exercise, ExerciseSubmission
from app.models.lesson import Lesson, LessonCompletion
from app.models.user import Student
from scripts import regrade_fill_blank_exercises as rg
from tests.fullstack_helpers import make_student


async def _setup(async_client, db, *, lesson_reward=0):
    s1 = await make_student(async_client, "rg_a")
    s2 = await make_student(async_client, "rg_b")
    s3 = await make_student(async_client, "rg_c")
    course = Course(title=f"C {uuid.uuid4().hex[:6]}", description="d", instructor_id=s1,
                    difficulty_level="Beginner", duration_weeks=1, max_points=100,
                    is_active=True, is_published=True)
    db.add(course)
    await db.flush()
    lesson = Lesson(course_id=course.id, title="L", is_active=True, points_reward=lesson_reward)
    db.add(lesson)
    await db.flush()
    blankless = Exercise(lesson_id=lesson.id, title="why", description="::before nega chiqmadi?",
                         exercise_type="fill_in_blank", correct_answers="content", points=10,
                         is_active=True)
    with_blank = Exercise(lesson_id=lesson.id, title="b", description="___ : absolute",
                          exercise_type="fill_in_blank", correct_answers="position", points=10,
                          is_active=True)
    db.add_all([blankless, with_blank])
    await db.flush()
    subs = [
        # s1: two code answers, both wrong under the old rule -> earliest one regraded
        ExerciseSubmission(exercise_id=blankless.id, student_id=s1, student_answer='content: "";',
                           is_correct=False, score=0),
        ExerciseSubmission(exercise_id=blankless.id, student_id=s1, student_answer='content:""',
                           is_correct=False, score=0),
        # s2: already solved -> untouched
        ExerciseSubmission(exercise_id=blankless.id, student_id=s2, student_answer='content: ""',
                           is_correct=False, score=0),
        ExerciseSubmission(exercise_id=blankless.id, student_id=s2, student_answer="content",
                           is_correct=True, score=10),
        # s3: only a genuinely wrong answer -> untouched
        ExerciseSubmission(exercise_id=blankless.id, student_id=s3, student_answer="display kerak",
                           is_correct=False, score=0),
        # exercise with a blank is out of scope
        ExerciseSubmission(exercise_id=with_blank.id, student_id=s3, student_answer="position: x",
                           is_correct=False, score=0),
    ]
    db.add_all(subs)
    await db.flush()
    ids = dict(s1=s1, s2=s2, s3=s3, lesson=lesson.id, ex=blankless.id, with_blank=with_blank.id,
               subs=[x.id for x in subs])
    await db.commit()
    return ids


async def _points(db, sid):
    db.expire_all()
    return (await db.execute(select(Student.lifetime_points).where(Student.id == sid))).scalar_one()


async def test_dry_run_reports_and_writes_nothing(async_client, db_session):
    d = await _setup(async_client, db_session)
    before = await _points(db_session, d["s1"])
    report = await rg.regrade(db_session, apply=False,
                              exercise_ids=[d["ex"], d["with_blank"]])
    assert [r["exercise_id"] for r in report] == [d["ex"]]
    row = report[0]
    assert row["students"] == [d["s1"]] and row["points_to_award"] == 10 and row["applied"] == 0
    assert await _points(db_session, d["s1"]) == before
    sub = (await db_session.execute(select(ExerciseSubmission).where(
        ExerciseSubmission.id == d["subs"][0]))).scalar_one()
    assert sub.is_correct is False


async def test_apply_marks_one_submission_awards_points_and_is_idempotent(async_client, db_session):
    d = await _setup(async_client, db_session, lesson_reward=5)
    before = await _points(db_session, d["s1"])
    s2_before = await _points(db_session, d["s2"])
    report = await rg.regrade(db_session, apply=True, exercise_ids=[d["ex"]])
    assert report[0]["applied"] == 1

    rows = (await db_session.execute(select(ExerciseSubmission).where(
        ExerciseSubmission.exercise_id == d["ex"], ExerciseSubmission.student_id == d["s1"])
        .order_by(ExerciseSubmission.id))).scalars().all()
    assert [(r.is_correct, r.score) for r in rows] == [(True, 10), (False, 0)]
    # the lesson's other exercise (with a blank) is unsolved -> no lesson completion yet
    assert await _points(db_session, d["s1"]) == before + 10
    assert (await db_session.execute(select(LessonCompletion).where(
        LessonCompletion.student_id == d["s1"]))).first() is None

    # s2 / s3 untouched
    assert await _points(db_session, d["s2"]) == s2_before
    s3_sub = (await db_session.execute(select(ExerciseSubmission).where(
        ExerciseSubmission.id == d["subs"][4]))).scalar_one()
    assert s3_sub.is_correct is False

    again = await rg.regrade(db_session, apply=True, exercise_ids=[d["ex"]])
    assert again[0]["students"] == [] and again[0]["applied"] == 0
    assert await _points(db_session, d["s1"]) == before + 10


async def test_apply_completes_lesson_like_a_correct_submit(async_client, db_session):
    d = await _setup(async_client, db_session, lesson_reward=5)
    db_session.add(ExerciseSubmission(exercise_id=d["with_blank"], student_id=d["s1"],
                                      student_answer="position", is_correct=True, score=10))
    await db_session.commit()
    before = await _points(db_session, d["s1"])
    await rg.regrade(db_session, apply=True, exercise_ids=[d["ex"]])
    assert await _points(db_session, d["s1"]) == before + 10 + 5
    assert (await db_session.execute(select(LessonCompletion).where(
        LessonCompletion.student_id == d["s1"], LessonCompletion.lesson_id == d["lesson"]))).first()
