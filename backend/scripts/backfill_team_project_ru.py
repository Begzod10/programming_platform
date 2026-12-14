"""One-off: fill the Russian name and overview of existing team projects.

Projects created before team_projects.title_ru / description_ru and team_project_teams.project_title_ru /
project_description_ru existed have them NULL, so a Russian-UI student sees the Uzbek name and overview.

    python scripts/backfill_team_project_ru.py                    # DRY RUN (default): list what is missing, no AI
    python scripts/backfill_team_project_ru.py --apply            # translate (UZ→RU) and write
    python scripts/backfill_team_project_ru.py --project-id 10 [--apply]   # one project only (repeatable)

Only empty `_ru` fields are filled; text already there (typed by a teacher) is kept, so re-running is safe.
A field whose translation fails stays empty and is retried on the next run.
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

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.models.team_project import TeamProject  # noqa: E402
from app.services.team_project_ru import clean, fill_project_ru, fill_team_ru  # noqa: E402


def _missing(obj, fields) -> list[str]:
    """`_ru` fields that are empty while their Uzbek source has text."""
    return [f"{f}_ru" for f in fields if clean(getattr(obj, f)) and not clean(getattr(obj, f"{f}_ru"))]


async def backfill(db, *, apply: bool, project_ids: Optional[list[int]] = None) -> list[dict]:
    query = select(TeamProject).options(selectinload(TeamProject.teams)).order_by(TeamProject.id)
    if project_ids:
        query = query.where(TeamProject.id.in_(project_ids))
    report = []
    for tp in (await db.execute(query)).scalars().all():
        project_missing = _missing(tp, ("title", "description"))
        teams_missing = {team.id: _missing(team, ("project_title", "project_description")) for team in tp.teams}
        if not project_missing and not any(teams_missing.values()):
            continue
        row = {"project_id": tp.id, "title": tp.title or (tp.teams[0].project_title if tp.teams else None),
               "missing": project_missing, "teams_missing": {k: v for k, v in teams_missing.items() if v},
               "written": False}
        if apply:
            changed = await fill_project_ru(tp)
            for team in tp.teams:
                changed = await fill_team_ru(team, tp) or changed
            if changed:
                await db.commit()
            row["written"] = changed
            row["still_missing"] = _missing(tp, ("title", "description")) + [
                f"team {team.id}: {f}" for team in tp.teams
                for f in _missing(team, ("project_title", "project_description"))]
        report.append(row)
    return report


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="translate and write (default: dry run)")
    parser.add_argument("--project-id", type=int, action="append", dest="project_ids", default=None)
    args = parser.parse_args()

    from app.db import base as _base  # noqa: F401  (registers all models)
    from app.db.database import AsyncSessionLocal, engine

    async with AsyncSessionLocal() as db:
        report = await backfill(db, apply=args.apply, project_ids=args.project_ids)
    await engine.dispose()
    for row in report:
        print(json.dumps(row, ensure_ascii=False))
    print(f"{'APPLY' if args.apply else 'DRY RUN'}: {len(report)} projects missing Russian, "
          f"{sum(1 for r in report if r['written'])} written")


if __name__ == "__main__":
    asyncio.run(main())
