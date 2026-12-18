"""Printable PDF tests for a teacher's groups, built from the LESSONS their
students have completed. Read-only: nothing in the database is changed.

A lesson counts for a group when at least one of its students completed it;
lessons completed by more students are asked first. Writes two files: all
groups' tests in one PDF, and all answer keys in another (so the answers don't
get printed for the students).

    cd /home/student_platform/backend && source venv/bin/activate
    python scripts/export_group_tests.py                      # ikromovl9 (Chorvoq), 30 questions
    python scripts/export_group_tests.py --teacher ikromovl9 --count 50
"""
import argparse
import asyncio
import random
import sys
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import select

from app.api.v1.endpoints.summative import _build_pool, _place_answers
from app.db import base as _base  # noqa: F401
from app.db.database import AsyncSessionLocal
from app.models.group import Group, student_groups
from app.models.lesson import LessonCompletion
from app.models.user import Student

LETTERS = "ABCDEF"
DEJAVU = Path("/usr/share/fonts/truetype/dejavu")


def fonts():
    """(regular, bold). DejaVu covers every character; the built-in Helvetica
    is the fallback and only needs the Uzbek apostrophes simplified."""
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", str(DEJAVU / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(DEJAVU / "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold", False
    except Exception:
        return "Helvetica", "Helvetica-Bold", True


def pick(pool, popularity, count):
    """Round robin over the lessons, the most widely completed first, so every
    taught lesson is asked once before any lesson is asked twice."""
    groups = {}
    for q in pool:
        if q.get("lesson_id") is not None:  # course-wide quiz items may cover untaught topics
            groups.setdefault(q["lesson_id"], []).append(q)
    for items in groups.values():
        random.shuffle(items)
    order = sorted(groups, key=lambda lid: (-popularity.get(lid, 0), random.random()))
    picked = []
    while len(picked) < count and any(groups.values()):
        for lid in order:
            if groups[lid] and len(picked) < count:
                picked.append(groups[lid].pop())
    return picked


def build_pdfs(tests, out: Path):
    """tests: [(group name, questions)] -> (tests.pdf, answers.pdf)"""
    regular, bold, simple = fonts()
    title = ParagraphStyle("title", fontName=bold, fontSize=15, leading=19, spaceAfter=6)
    head = ParagraphStyle("head", fontName=regular, fontSize=10, leading=14, spaceAfter=10)
    question = ParagraphStyle("q", fontName=bold, fontSize=10.5, leading=14, spaceAfter=2)
    option = ParagraphStyle("o", fontName=regular, fontSize=10, leading=13, leftIndent=14)

    def p(text, style):
        text = str(text)
        if simple:
            for ch in "ʻʼ‘’":
                text = text.replace(ch, "'")
            text = text.replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    test_story, key_story = [], []
    for i, (name, questions) in enumerate(tests):
        if i:
            test_story.append(PageBreak())
        test_story += [p(f"{name} - test", title),
                       p("Ism-familiya: ______________________      Sana: ____________", head)]
        key_story.append(p(f"{name} - javoblar", title))
        keys = []
        for n, q in enumerate(questions, 1):
            block = [p(f"{n}. {q['text']}", question)]
            block += [p(f"{LETTERS[j]}) {o}", option) for j, o in enumerate(q["options"])]
            block.append(Spacer(1, 8))
            test_story.append(KeepTogether(block))
            keys.append(f"{n}-{LETTERS[q['correct']]}")
        key_story += [p("     ".join(keys), head), Spacer(1, 12)]

    out.mkdir(parents=True, exist_ok=True)
    paths = (out / "chorvoq_testlar.pdf", out / "chorvoq_javoblar.pdf")
    for path, story in zip(paths, (test_story, key_story)):
        SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                          topMargin=15 * mm, bottomMargin=15 * mm).build(story)
    return paths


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

        tests = []
        for group in groups:
            popularity = {}
            for (lesson_id,) in (await db.execute(
                select(LessonCompletion.lesson_id)
                .join(student_groups, student_groups.c.student_id == LessonCompletion.student_id)
                .where(student_groups.c.group_id == group.id)
            )).all():
                popularity[lesson_id] = popularity.get(lesson_id, 0) + 1
            pool = await _build_pool(db, list(popularity), "uz")
            questions = _place_answers(pick(pool, popularity, count))
            print(f"{group.name}: {len(popularity)} lessons completed, {len(questions)} questions"
                  + ("" if questions else " -> skipped"))
            if questions:
                tests.append((group.name, questions))

    if not tests:
        sys.exit("No group has completed lessons with questions.")
    for path in build_pdfs(tests, out):
        print(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--teacher", default="ikromovl9")
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--out", default="/root/chorvoq_tests")
    a = ap.parse_args()
    asyncio.run(main(a.teacher, a.count, Path(a.out)))
