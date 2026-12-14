"""Russian name and overview of a team project.

Tasks already carry title_ru / description_ru; the project itself (team_projects.title/description) and what
students actually see (team_project_teams.project_title/project_description) were Uzbek only. They now get
`_ru` columns, filled from the teacher's form or by the existing UZ→RU translation helper
(app.services.grok_translation.translate_text_with_ai). A failed translation leaves them NULL and never blocks
creating or planning a project."""
import json
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.db.database import _reconcile_indexes
from app.models.team_project import TeamProject, TeamProjectTeam
from tests.test_team_project_custom_create import (
    BASE, _contract, _full_skills, _no_spawn, _setup, _spec_body,
)
from tests.test_team_project_spec_column_reconcile import _RecordingConn

TR = "app.services.team_project_ru.translate_text_with_ai"
RU = {"Kutubxona": "Библиотека", "Kitoblar katalogi, ijaraga olish va qaytarish": "Каталог книг, аренда и возврат",
      "AI tavsifi": "Описание от ИИ", "AI nomi": "Название от ИИ"}


async def _fake_translate(text, *, source_lang, target_lang, is_json=False):
    assert (source_lang, target_lang) == ("uz", "ru")
    return RU.get(text)


async def _create(async_client, db, prefix, **extra):
    headers, gid, ids, _t = await _setup(async_client, db, prefix, n=2)
    with _no_spawn() as spawn:
        res = await async_client.post(BASE, json={**_spec_body(gid, ids, frontend="vanilla", backend="flask"),
                                                 **extra}, headers=headers)
    assert res.status_code == 201, res.text
    tp = (await db.execute(select(TeamProject).where(TeamProject.id == res.json()["id"]))).scalar_one()
    team = (await db.execute(select(TeamProjectTeam).where(TeamProjectTeam.team_project_id == tp.id))).scalar_one()
    return headers, res, tp, team, spawn


# ── schema reconcile ─────────────────────────────────────────────────────────

async def test_startup_adds_the_russian_columns():
    conn = _RecordingConn()
    await _reconcile_indexes(conn)
    for stmt in (
        "ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS title_ru VARCHAR(300)",
        "ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS description_ru TEXT",
        "ALTER TABLE IF EXISTS team_project_teams ADD COLUMN IF NOT EXISTS project_title_ru VARCHAR(300)",
        "ALTER TABLE IF EXISTS team_project_teams ADD COLUMN IF NOT EXISTS project_description_ru TEXT",
    ):
        assert stmt in conn.sql


# ── create ───────────────────────────────────────────────────────────────────

async def test_the_teachers_russian_text_is_stored_and_returned(async_client, db_session):
    _h, res, tp, team, spawn = await _create(async_client, db_session, "rutyped",
                                             title_ru="  Библиотека ", description_ru="Каталог книг")
    assert (tp.title_ru, tp.description_ru) == ("Библиотека", "Каталог книг")
    assert team.project_title_ru == "Библиотека"
    body = res.json()
    assert body["title"] == "Kutubxona" and body["title_ru"] == "Библиотека"
    assert body["description_ru"] == "Каталог книг"
    assert body["teams"][0]["project_title_ru"] == "Библиотека"


async def test_without_russian_text_the_project_is_created_and_translated_in_the_background(
        async_client, db_session):
    _h, res, tp, _team, spawn = await _create(async_client, db_session, "rubg")
    assert tp.title_ru is None and res.json()["title_ru"] is None
    names = [c.args[0].__qualname__ for c in spawn.call_args_list]
    assert "fill_project_ru_standalone" in names

    from app.services.team_project_ru import fill_project_ru
    with patch(TR, new=_fake_translate):
        assert await fill_project_ru(tp) is True
    assert (tp.title_ru, tp.description_ru) == ("Библиотека", "Каталог книг, аренда и возврат")


async def test_a_failed_translation_leaves_russian_empty_and_does_not_raise(async_client, db_session):
    _h, _res, tp, team, _spawn = await _create(async_client, db_session, "rufail")
    from app.services.team_project_ru import fill_project_ru, fill_team_ru
    with patch(TR, new=AsyncMock(side_effect=RuntimeError("provider down"))):
        assert await fill_project_ru(tp) is False
        assert await fill_team_ru(team, tp) is False
    with patch(TR, new=AsyncMock(return_value=None)):
        assert await fill_project_ru(tp) is False
    # The "translation" that just echoes the Uzbek source is not Russian either.
    with patch(TR, new=AsyncMock(side_effect=lambda text, **kw: text)):
        assert await fill_project_ru(tp) is False
    assert tp.title_ru is None and tp.description_ru is None and team.project_title_ru is None


async def test_existing_russian_text_is_kept_unless_forced(async_client, db_session):
    _h, _res, tp, _team, _spawn = await _create(async_client, db_session, "rukeep", title_ru="Моя библиотека")
    from app.services.team_project_ru import fill_project_ru
    with patch(TR, new=_fake_translate):
        await fill_project_ru(tp)
        assert tp.title_ru == "Моя библиотека"
        assert tp.description_ru == "Каталог книг, аренда и возврат"
        await fill_project_ru(tp, force=True)
        assert tp.title_ru == "Библиотека"


# ── planner ──────────────────────────────────────────────────────────────────

async def test_the_planner_fills_the_teams_russian_name_and_overview(async_client, db_session):
    from app.services.team_project_planner import generate_plan_for_team
    _h, _res, tp, team, _spawn = await _create(async_client, db_session, "ruplan", title_ru="Библиотека")
    calls = []

    async def _ai(prompt, max_tokens, validator=None):
        calls.append(prompt)
        if len(calls) == 1:
            return "{}", _contract(), "groq", []
        tasks = [{"title": f"Qism {i}", "title_ru": f"Часть {i}", "description": "Aniq tavsif " * 4,
                  "description_ru": "Подробное описание " * 4, "acceptance_criteria": ["Mezon bir", "Mezon ikki"],
                  "acceptance_criteria_ru": ["Критерий один", "Критерий два"]} for i in range(2)]
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}
        return json.dumps(parsed), parsed, "groq", []

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills), \
            patch(TR, new=_fake_translate):
        await generate_plan_for_team(db_session, team.id)
    await db_session.refresh(team)
    assert team.project_title == "Kutubxona" and team.project_title_ru == "Библиотека"  # the teacher's RU wins
    assert team.project_description == "AI tavsifi" and team.project_description_ru == "Описание от ИИ"


async def test_teams_api_exposes_russian_to_the_student(async_client, db_session):
    from tests.test_team_project_custom_create import _headers
    _h, _res, tp, team, _spawn = await _create(async_client, db_session, "rustu", title_ru="Библиотека")
    team.project_description = "AI tavsifi"
    team.project_description_ru = "Описание от ИИ"
    await db_session.commit()
    from app.models.team_project import TeamProjectMember
    from app.models.user import Student
    sid = (await db_session.execute(select(TeamProjectMember.student_id)
                                    .where(TeamProjectMember.team_id == team.id))).scalars().first()
    username = (await db_session.execute(select(Student.username).where(Student.id == sid))).scalar_one()
    res = await async_client.get(f"{BASE}/my", headers=await _headers(async_client, username))
    assert res.status_code == 200, res.text
    mine = next(e for e in res.json() if e["team_project"]["id"] == tp.id)
    assert mine["my_team"]["project_title_ru"] == "Библиотека"
    assert mine["my_team"]["project_description_ru"] == "Описание от ИИ"
    assert mine["team_project"]["title_ru"] == "Библиотека"


# ── teacher edits the Russian text ───────────────────────────────────────────

async def test_teacher_edits_the_teams_russian_name_and_overview(async_client, db_session):
    headers, _res, tp, team, _spawn = await _create(async_client, db_session, "ruedit")
    res = await async_client.patch(f"{BASE}/teams/{team.id}/russian", headers=headers,
                                   json={"project_title_ru": " Библиотека ", "project_description_ru": ""})
    assert res.status_code == 200, res.text
    assert res.json()["project_title_ru"] == "Библиотека" and res.json()["project_description_ru"] is None
    await db_session.refresh(team)
    await db_session.refresh(tp)
    assert team.project_title_ru == "Библиотека"
    assert tp.title_ru == "Библиотека"           # the team shows the project's own title, so both change


async def test_only_the_owning_teacher_edits_the_russian_text(async_client, db_session):
    _headers_owner, _res, _tp, team, _spawn = await _create(async_client, db_session, "ruown")
    other, *_ = await _setup(async_client, db_session, "ruother", n=2)
    res = await async_client.patch(f"{BASE}/teams/{team.id}/russian", headers=other,
                                   json={"project_title_ru": "X", "project_description_ru": "Y"})
    assert res.status_code in (403, 404)


# ── backfill script ──────────────────────────────────────────────────────────

async def test_backfill_is_a_dry_run_by_default_then_applies_once(async_client, db_session):
    from scripts import backfill_team_project_ru as bf
    _h, _res, tp, team, _spawn = await _create(async_client, db_session, "rubf")
    team.project_description = "AI tavsifi"
    await db_session.commit()

    with patch(TR, new=AsyncMock(side_effect=_fake_translate)) as tr:
        report = await bf.backfill(db_session, apply=False, project_ids=[tp.id])
        assert tr.await_count == 0                         # dry run: no AI, nothing written
        assert [r["project_id"] for r in report] == [tp.id] and not report[0]["written"]
        await db_session.refresh(tp)
        assert tp.title_ru is None

        report = await bf.backfill(db_session, apply=True, project_ids=[tp.id])
        assert report[0]["written"]
        await db_session.refresh(tp)
        await db_session.refresh(team)
        assert (tp.title_ru, tp.description_ru) == ("Библиотека", "Каталог книг, аренда и возврат")
        assert (team.project_title_ru, team.project_description_ru) == ("Библиотека", "Описание от ИИ")

        calls = tr.await_count
        assert await bf.backfill(db_session, apply=True, project_ids=[tp.id]) == []   # idempotent
        assert tr.await_count == calls
