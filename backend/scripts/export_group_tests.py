"""Printable tests for a teacher's groups, built from the courses their
students have FINISHED (every active lesson completed). Read-only: nothing in
the database is changed.

A course goes into a group's test when at least one student of that group has
finished it; the console shows how many did. For every group two files are
written: the test itself and a separate answer key.

    cd /home/student_platform/backend && source venv/bin/activate
    python scripts/export_group_tests.py                      # ikromovl9 (Chorvoq), 30 questions
    python scripts/export_group_tests.py --teacher ikromovl9 --count 50
"""
import argparse
import asyncio
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.api.v1.endpoints.summative import _build_pool, _pick_balanced, _place_answers
from app.db import base as _base  # noqa: F401
from app.db.database import AsyncSessionLocal
from app.models.course import Course
from app.models.group import Group, student_groups
from app.models.lesson import Lesson, LessonCompletion
from app.models.user import Student

LETTERS = "ABCDEF"

PAGE = """<!doctype html><html lang="uz"><head><meta charset="utf-8"><title>{title}</title><style>
body {{ font-family: Arial, sans-serif; max-width: 760px; margin: 24px auto; padding: 0 16px; font-size: 14px; }}
.q {{ margin: 0 0 14px; page-break-inside: avoid; }}
.q b {{ display: block; margin-bottom: 4px; white-space: pre-wrap; }}
.o {{ margin-left: 18px; white-space: pre-wrap; }}
</style></head><body><h2>{title}</h2>{body}</body></html>"""


async def main(teacher_login: str, count: int, out: Path) -> None:
    async with AsyncSessionLocal() as db:
        teacher = (await db.execute(select(Student).where(Student.username == teacher_login))).scalar_one_or_none()
        if teacher is None:
            sys.exit(f"teacher not found: {teacher_login}")
        groups = (await db.execute(
            select(Group).where(Group.teacher_id == teacher.id).order_by(Group.name)
        )).scalars().all()
        if not groups:
            sys.exit(f"{teacher_login} has no groups")

        lesson_rows = (await db.execute(
            select(Lesson.course_id, Lesson.id).where(Lesson.is_active.is_(True))
        )).all()
        course_lessons: dict = {}
        for course_id, lesson_id in lesson_rows:
            course_lessons.setdefault(course_id, set()).add(lesson_id)
        titles = dict((await db.execute(select(Course.id, Course.title))).all())

        out.mkdir(parents=True, exist_ok=True)
        for group in groups:
            student_ids = list((await db.execute(
                select(student_groups.c.student_id).where(student_groups.c.group_id == group.id)
            )).scalars().all())
            done: dict = {}
            if student_ids:
                for sid, lid in (await db.execute(
                    select(LessonCompletion.student_id, LessonCompletion.lesson_id)
                    .where(LessonCompletion.student_id.in_(student_ids))
                )).all():
                    done.setdefault(sid, set()).add(lid)
            finished = {
                cid: n for cid, lessons in course_lessons.items()
                if (n := sum(1 for s in student_ids if lessons <= done.get(s, set())))
            }
            print(f"\n{group.name}: {len(student_ids)} students")
            for cid, n in sorted(finished.items(), key=lambda x: -x[1]):
                print(f"   {titles.get(cid)} - finished by {n}/{len(student_ids)}")

            lesson_ids = [lid for cid in finished for lid in course_lessons[cid]]
            questions = _place_answers(_pick_balanced(await _build_pool(db, lesson_ids, "uz"), count))
            if not questions:
                print("   no finished courses with questions -> skipped")
                continue

            body, key = [], []
            for i, q in enumerate(questions, 1):
                opts = "".join(
                    f'<div class="o">{LETTERS[j]}) {html.escape(o)}</div>' for j, o in enumerate(q["options"]))
                body.append(f'<div class="q"><b>{i}. {html.escape(q["text"])}</b>{opts}</div>')
                key.append(f"<div>{i}. {LETTERS[q['correct']]}</div>")
            slug = re.sub(r"[^\w-]+", "_", group.name).strip("_") or "group"
            slug = f"{slug}_{group.id}"
            head = "<p>Ism-familiya: ______________________ &nbsp; Sana: ________</p>"
            (out / f"{slug}_test.html").write_text(
                PAGE.format(title=f"{html.escape(group.name)} - test", body=head + "".join(body)), encoding="utf-8")
            (out / f"{slug}_javoblar.html").write_text(
                PAGE.format(title=f"{html.escape(group.name)} - javoblar", body="".join(key)), encoding="utf-8")
            print(f"   {len(questions)} questions -> {slug}_test.html")
        print(f"\nFiles: {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--teacher", default="ikromovl9")
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--out", default="/root/chorvoq_tests")
    a = ap.parse_args()
    asyncio.run(main(a.teacher, a.count, Path(a.out)))
