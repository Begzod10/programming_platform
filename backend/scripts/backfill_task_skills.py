"""One-off: rescan old approved team-project tasks for skill signals (Full Stack phase 2).

Tasks reviewed before `skills_json` existed have it NULL, so their tests / Docker / CI /
migrations / CSS-framework work does not count toward the Full Stack certificate yet.

    python scripts/backfill_task_skills.py              # DRY RUN (default): fetch + detect, print, write nothing, no AI
    python scripts/backfill_task_skills.py --apply      # confirm with AI and write skills_json (source="backfill")
    python scripts/backfill_task_skills.py --limit 20   # first N tasks only
    python scripts/backfill_task_skills.py --rescan-generic [--apply]
        # re-scan tasks whose confirmed skills still hold the old generic `css_framework` / `ai` tags
        # (now one tag per CSS framework and per AI provider)

Only approved tasks with a submission and skills_json IS NULL (or, with --rescan-generic, an old generic tag)
are touched; re-running is safe.
Run on prod ONLY after the user's explicit OK, dry run first.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import or_, select  # noqa: E402

from app.models.team_project import TaskStatus, TeamProjectTask  # noqa: E402
from app.services.github_repo_service import fetch_github_snapshot, fetch_zip_snapshot  # noqa: E402
from app.services.skill_signals import confirmed_skills, detect_skill_signals, evaluate_skills  # noqa: E402
from app.services.team_project_task_review import _team_blueprint  # noqa: E402


async def _snapshot(task: TeamProjectTask) -> dict:
    if task.submission_url:
        return await fetch_github_snapshot(task.submission_url)
    return fetch_zip_snapshot(task.submission_files)


GENERIC_TAGS = {"css_framework", "ai"}   # replaced by css_tailwind/bootstrap/sass and ai_openai/groq/gemini/anthropic


async def backfill(db, *, apply: bool, limit: Optional[int] = None,
                   task_ids: Optional[list[int]] = None, rescan_generic: bool = False) -> list[dict]:
    query = (
        select(TeamProjectTask)
        .where(
            TeamProjectTask.status == TaskStatus.approved,
            TeamProjectTask.skills_json.isnot(None) if rescan_generic else TeamProjectTask.skills_json.is_(None),
            or_(TeamProjectTask.submission_url.isnot(None), TeamProjectTask.submission_files.isnot(None)),
        )
        .order_by(TeamProjectTask.id)
    )
    if task_ids is not None:
        query = query.where(TeamProjectTask.id.in_(task_ids))
    tasks = (await db.execute(query)).scalars().all()
    if rescan_generic:
        tasks = [t for t in tasks if confirmed_skills(t.skills_json) & GENERIC_TAGS]
    if limit:
        tasks = tasks[:limit]

    report = []
    for task in tasks:
        row = {"task_id": task.id, "detected": [], "confirmed": None, "error": None, "written": False}
        snapshot = await _snapshot(task)
        if not snapshot.get("exists"):
            row["error"] = snapshot.get("error") or "unreadable"
            report.append(row)
            continue
        paths = snapshot.get("all_paths") or snapshot.get("files_included") or []
        row["detected"] = detect_skill_signals(paths, snapshot.get("content_text") or "")
        if apply:
            skills = await evaluate_skills(snapshot, source="backfill",
                                           blueprint=await _team_blueprint(db, task.team_id))
            task.skills_json = json.dumps(skills)
            await db.commit()
            row["confirmed"], row["written"] = skills["confirmed"], True
        report.append(row)
    return report


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write skills_json (default: dry run)")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--rescan-generic", action="store_true",
                        help="re-scan tasks still holding the old generic css_framework/ai tags")
    args = parser.parse_args()

    from app.db import base as _base  # noqa: F401  (registers all models)
    from app.db.database import AsyncSessionLocal, engine

    async with AsyncSessionLocal() as db:
        report = await backfill(db, apply=args.apply, limit=args.limit, rescan_generic=args.rescan_generic)
    await engine.dispose()
    for row in report:
        print(json.dumps(row, ensure_ascii=False))
    found = sum(1 for r in report if r["detected"])
    print(f"{'APPLY' if args.apply else 'DRY RUN'}: {len(report)} tasks, {found} with signals, "
          f"{sum(1 for r in report if r['error'])} unreadable, {sum(1 for r in report if r['written'])} written")


if __name__ == "__main__":
    asyncio.run(main())
