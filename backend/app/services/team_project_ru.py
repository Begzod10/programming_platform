"""Russian name and overview of a team project.

The project (TeamProject.title/description) and what a team's students see (TeamProjectTeam.project_title/
project_description) are written in Uzbek. Their `_ru` twins are typed by the teacher or filled here with the
same UZ→RU helper lesson translations use (grok_translation.translate_text_with_ai). Every failure leaves the
field NULL — the UI then shows the Uzbek text — and nothing here ever raises: translation must never block
creating or planning a project.
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.team_project import TeamProject, TeamProjectTeam
from app.services.grok_translation import translate_text_with_ai

logger = logging.getLogger(__name__)


def clean(value: Optional[str]) -> Optional[str]:
    """Stripped text, or None for empty — how every `_ru` field is stored."""
    value = (value or "").strip()
    return value or None


async def to_russian(text: Optional[str]) -> Optional[str]:
    """Russian for an Uzbek string, or None when there is nothing to translate or the translation failed
    (an empty answer, or one that just echoes the Uzbek source, counts as failed)."""
    source = clean(text)
    if source is None:
        return None
    try:
        result = clean(await translate_text_with_ai(source, source_lang="uz", target_lang="ru"))
    except Exception:
        logger.exception("[team-project-ru] translation failed")
        return None
    if result is None or result.lower() == source.lower():
        return None
    return result


async def fill_project_ru(tp: TeamProject, *, force: bool = False) -> bool:
    """Fill tp.title_ru / tp.description_ru that are empty (all of them with force). True if anything changed.
    Does not commit."""
    changed = False
    for field in ("title", "description"):
        if getattr(tp, f"{field}_ru") and not force:
            continue
        ru = await to_russian(getattr(tp, field))
        if ru is not None:
            setattr(tp, f"{field}_ru", ru)
            changed = True
    return changed


async def fill_team_ru(team: TeamProjectTeam, tp: Optional[TeamProject] = None, *, force: bool = False) -> bool:
    """Fill the team's project_title_ru / project_description_ru (with force: replace them, clearing one that
    cannot be translated). Where the team shows the project's own text
    (a teacher-written project keeps the teacher's title), the project's Russian is reused before translating.
    True if anything changed. Does not commit."""
    changed = False
    for field, tp_field in (("project_title", "title"), ("project_description", "description")):
        if getattr(team, f"{field}_ru") and not force:
            continue
        text = getattr(team, field)
        ru = None
        if tp is not None and clean(text) and clean(text) == clean(getattr(tp, tp_field)):
            ru = clean(getattr(tp, f"{tp_field}_ru"))
        if ru is None:
            ru = await to_russian(text)
        # Forced (the text was just replaced): an old Russian of the old text is worse than none.
        if ru is not None or getattr(team, f"{field}_ru") is not None:
            setattr(team, f"{field}_ru", ru)
            changed = True
    return changed


async def fill_project_ru_standalone(team_project_id: int) -> None:
    """Background entry point after a project is created: the request's session is closed by then.
    Also fills its teams' title where they show the project's own title."""
    from app.db.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            tp = (await db.execute(
                select(TeamProject).where(TeamProject.id == team_project_id)
                .options(selectinload(TeamProject.teams))
            )).scalar_one_or_none()
            if tp is None:
                return
            changed = await fill_project_ru(tp)
            for team in tp.teams:
                if not team.project_title_ru and tp.title_ru and clean(team.project_title) == clean(tp.title):
                    team.project_title_ru = tp.title_ru
                    changed = True
            if changed:
                await db.commit()
    except Exception:
        logger.exception("[team-project-ru] project=%s: background fill failed", team_project_id)


async def fill_team_ru_standalone(team_id: int) -> None:
    """Background entry point after a teacher replaced the team's name/overview (manual plan)."""
    from app.db.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            team = (await db.execute(
                select(TeamProjectTeam).where(TeamProjectTeam.id == team_id)
                .options(selectinload(TeamProjectTeam.team_project))
            )).scalar_one_or_none()
            if team is None:
                return
            if await fill_team_ru(team, team.team_project):
                await db.commit()
    except Exception:
        logger.exception("[team-project-ru] team=%s: background fill failed", team_id)
