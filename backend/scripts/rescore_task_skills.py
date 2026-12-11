"""Re-score finished team-project tasks' skills under the own-file rule.

Dry run by default (prints task_id, before -> after, dropped); only removes tags, no AI calls.
Run from backend/:
    python -m scripts.rescore_task_skills [--apply] [--team-id N] [--limit N]
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # noqa: E402

from app.db.database import AsyncSessionLocal  # noqa: E402
from app.db import base as _base  # noqa: E402,F401
from app.services.skill_rescore import rescore_tasks  # noqa: E402


async def main(apply: bool, team_id, limit) -> None:
    async with AsyncSessionLocal() as db:
        rows = await rescore_tasks(db, apply=apply, team_id=team_id, limit=limit)
    for r in rows:
        print(f"task {r['task_id']}: {r['before']} -> {r['after']} dropped={r['dropped']}")
    changed = sum(1 for r in rows if r["before"] != r["after"])
    print(f"{'APPLIED' if apply else 'DRY RUN'}: {len(rows)} tasks, {changed} changed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    ap.add_argument("--team-id", type=int)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    asyncio.run(main(a.apply, a.team_id, a.limit))
