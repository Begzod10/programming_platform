"""One-off: regrade blank-less single-key fill_in_blank exercises (prod bug 2026-12-09).

"Why / what is missing" questions authored as fill_in_blank with no ___ blank and one
expected token (#4679 `content`, #4705 `for`, ...) rejected code answers like
`content: "";`. The grader now accepts them (`check_answer_locally`). This script finds
students who have NO correct submission for such an exercise yet but at least one past
submission the current grader accepts, and in --apply marks the earliest such submission
correct and awards the exercise points the way a correct submit does (RankingService
points + lesson auto-completion). Streaks are not bumped: the work was done on a past day.

    python scripts/regrade_fill_blank_exercises.py                  # DRY RUN (default): print, write nothing
    python scripts/regrade_fill_blank_exercises.py --apply          # write
    python scripts/regrade_fill_blank_exercises.py --exercise 4679  # only these exercise ids (repeatable)

Re-running is safe: a student with a correct submission is skipped.
Run on prod ONLY after the user's explicit OK, dry run first, DB backup first.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.db.base  # noqa: E402,F401  (registers all models)
from sqlalchemy import select  # noqa: E402

from app.models.exercise import Exercise, ExerciseSubmission  # noqa: E402
from app.services.exercise_service import (  # noqa: E402
    _maybe_auto_complete_lesson, check_answer_locally, is_blankless_single_key,
)
from app.services.ranking_service import RankingService  # noqa: E402

_LANGS = ("uz", "ru")   # a submission does not record its language: accept either key


def _accepted(exercise: Exercise, answer: str) -> bool:
    return any(check_answer_locally(exercise, answer, lang=lang)["is_correct"] for lang in _LANGS)


async def regrade(db, *, apply: bool, exercise_ids: Optional[list[int]] = None) -> list[dict]:
    query = (select(Exercise)
             .where(Exercise.exercise_type == "fill_in_blank", Exercise.is_active == True)  # noqa: E712
             .order_by(Exercise.id))
    if exercise_ids is not None:
        query = query.where(Exercise.id.in_(exercise_ids))
    exercises = [e for e in (await db.execute(query)).scalars().all()
                 if is_blankless_single_key(e.description, e.correct_answers)]

    report = []
    for ex in exercises:
        subs = (await db.execute(
            select(ExerciseSubmission)
            .where(ExerciseSubmission.exercise_id == ex.id)
            .order_by(ExerciseSubmission.submitted_at, ExerciseSubmission.id)
        )).scalars().all()
        solved = {s.student_id for s in subs if s.is_correct}
        to_fix: dict[int, ExerciseSubmission] = {}
        for s in subs:
            if s.student_id in solved or s.student_id in to_fix:
                continue
            if _accepted(ex, s.student_answer or ""):
                to_fix[s.student_id] = s

        row = {"exercise_id": ex.id, "key": ex.correct_answers, "lesson_id": ex.lesson_id,
               "students": sorted(to_fix), "points_to_award": len(to_fix) * (ex.points or 0),
               "examples": [to_fix[sid].student_answer[:80] for sid in sorted(to_fix)[:3]],
               "applied": 0}
        if apply:
            ex_id, lesson_id, points = ex.id, ex.lesson_id, ex.points or 0
            for sid, sub in to_fix.items():
                # Re-check right before writing: idempotent even if a submit landed meanwhile.
                already = (await db.execute(select(ExerciseSubmission.id).where(
                    ExerciseSubmission.exercise_id == ex_id, ExerciseSubmission.student_id == sid,
                    ExerciseSubmission.is_correct == True))).first()  # noqa: E712
                if already:
                    continue
                sub.is_correct = True
                sub.score = points
                await RankingService(db).add_points_to_student(sid, points)   # commits
                await db.commit()
                await _maybe_auto_complete_lesson(db, lesson_id, sid)
                row["applied"] += 1
        report.append(row)
    return report


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    parser.add_argument("--exercise", type=int, action="append", default=None, help="exercise id (repeatable)")
    args = parser.parse_args()

    from app.db.session import AsyncSessionLocal
    from app.services import translation_store as ts

    async with AsyncSessionLocal() as db:
        await ts.load(db)
        report = await regrade(db, apply=args.apply, exercise_ids=args.exercise)

    mode = "APPLY" if args.apply else "DRY RUN"
    total_students = total_points = 0
    for r in report:
        total_students += len(r["students"])
        total_points += r["points_to_award"]
        print(f"[{mode}] exercise #{r['exercise_id']} key={r['key']!r} lesson={r['lesson_id']}: "
              f"{len(r['students'])} students, {r['points_to_award']} points"
              + (f", applied {r['applied']}" if args.apply else ""))
        for e in r["examples"]:
            print(f"    e.g. {e!r}")
    print(f"[{mode}] {len(report)} exercises, {total_students} students, {total_points} points")


if __name__ == "__main__":
    asyncio.run(main())
