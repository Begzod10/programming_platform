"""What a teacher sees about each student while picking a team: finished courses and the course they are on now.

Grouped queries for the whole roster (never one per student): active-lesson totals per course, and
completions GROUP BY (student, course) with the latest completion time. The per-area ratios for the
"nobody studied this" warning come from build_skill_levels (also grouped).
"""
from collections import defaultdict
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course
from app.models.lesson import Lesson, LessonCompletion
from app.services.team_project_skills import build_skill_levels

FINISHED_FROM = 0.9   # a course counts as finished from 90% of its active lessons


async def course_progress_by_student(db: AsyncSession, student_ids: List[int]) -> Dict[int, dict]:
    """{student_id: {"finished": [course], "current": course | None, "areas": {area: ratio}}}, where a course is
    {"course_id", "title", "percent", "last_at"}; finished sorted by most recent first, current = the most
    recently touched course below FINISHED_FROM."""
    if not student_ids:
        return {}
    totals = dict((await db.execute(
        select(Lesson.course_id, func.count(Lesson.id)).where(Lesson.is_active == True)  # noqa: E712
        .group_by(Lesson.course_id)
    )).all())
    rows = (await db.execute(
        select(LessonCompletion.student_id, Lesson.course_id, Course.title,
               func.count(func.distinct(LessonCompletion.lesson_id)), func.max(LessonCompletion.completed_at))
        .join(Lesson, Lesson.id == LessonCompletion.lesson_id)
        .join(Course, Course.id == Lesson.course_id)
        .where(LessonCompletion.student_id.in_(student_ids), Lesson.is_active == True)  # noqa: E712
        .group_by(LessonCompletion.student_id, Lesson.course_id, Course.title)
    )).all()
    courses: Dict[int, list] = defaultdict(list)
    for sid, cid, title, done, last_at in rows:
        total = totals.get(cid) or 0
        if not total:
            continue
        ratio = min(1.0, done / total)
        courses[sid].append({"course_id": cid, "title": title, "percent": round(ratio * 100),
                             "last_at": last_at, "_ratio": ratio})
    skills = await build_skill_levels(db, list(student_ids))
    out = {}
    for sid in student_ids:
        mine = sorted(courses.get(sid, []), key=lambda c: (c["last_at"] is not None, c["last_at"]), reverse=True)
        finished = [c for c in mine if c["_ratio"] >= FINISHED_FROM]
        current = next((c for c in mine if c["_ratio"] < FINISHED_FROM), None)
        for c in mine:
            c.pop("_ratio")
        out[sid] = {"finished": finished, "current": current,
                    "areas": {a: sk.ratio for a, sk in skills.get(sid, {}).items()}}
    return out
