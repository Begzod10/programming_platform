"""Every requirement the teacher lists in a teacher-written team project ends up in some task.

Seen live on 2026-12-14 («Kitob javoni», team 22): the description listed 8 requirements, the AI wrote 2 tasks that
covered only search and shelves — rating, statistics, theme, responsive and accessibility were in no task."""
import json
from unittest.mock import patch

from sqlalchemy import select

from app.models.team_project import TeamProjectEvent, TeamProjectTask, TeamProjectTeam
from app.services.team_project_requirements import (
    append_missing, extract_requirements, requirements_rule, uncovered,
)

from tests.test_team_project_custom_create import BASE, _no_spawn, _setup

KITOB_JAVONI = """Shaxsiy kitob kutubxonasi: o'quvchi kitob topadi va o'z javonlarida saqlaydi.

Talablar:
- Open Library API orqali kitob qidirish (sarlavha yoki muallif bo'yicha)
- Natija kartalari: muqova, sarlavha, muallif, yil; yuklanish va xato holatlari
- 3 ta javon: «O'qimoqchiman», «O'qiyapman», «O'qidim» — localStorage'da saqlanadi
- Har bir kitobga 1–5 yulduzli reyting va qisqa izoh qo'shish
- Statistika sahifasi: har javonda nechta kitob, o'rtacha reyting
- Yorug'/qorong'i mavzu almashtirgich
- Responsiv dizayn: telefon va kompyuterda chiroyli ko'rinadi
- Accessibility: klaviatura bilan boshqarish, aria-label'lar, kontrast
"""

MISSING_FIVE = {3, 4, 5, 6, 7}


def _task(desc, crit, hours=6):
    return {"title": "Vazifa", "title_ru": "Задача", "description": desc,
            "description_ru": "Подробное описание задачи на русском языке",
            "acceptance_criteria": list(crit), "acceptance_criteria_ru": [f"Критерий {n}" for n in range(len(crit))],
            "estimated_hours": hours}


def _search_and_shelves_tasks():
    """What the AI wrote for team 22: search + cards, and shelves. Nothing else."""
    return [
        _task("Open Library API orqali kitob qidirish sahifasi. Natija kartalarida muqova, sarlavha, muallif va yil "
              "ko'rsatiladi, yuklanish va xato holatlari bor.",
              ["Qidiruv Open Library'dan natija qaytaradi", "Kartalarda yuklanish va xato holati ko'rinadi"]),
        _task("Javonlar sahifasi: kitobni 3 ta javonga (O'qimoqchiman, O'qiyapman, O'qidim) qo'shish, "
              "localStorage'da saqlash.",
              ["Kitob javonga qo'shiladi va localStorage'da saqlanadi", "Kitobni boshqa javonga ko'chirish mumkin"],
              hours=8),
    ]


def _full_tasks():
    tasks = _search_and_shelves_tasks()
    tasks[0]["description"] += (" Yorug' va qorong'i mavzu almashtirgich. Responsiv dizayn telefon va kompyuterda. "
                                "Accessibility: klaviatura bilan boshqarish, aria-label, kontrast.")
    tasks[1]["description"] += " Har kitobga 1–5 yulduzli reyting va qisqa izoh."
    tasks[1]["acceptance_criteria"] += ["Statistika sahifasi har javonda nechta kitob va o'rtacha reytingni ko'rsatadi"]
    tasks[1]["acceptance_criteria_ru"] += ["Страница статистики"]
    return tasks


# ── extraction ───────────────────────────────────────────────────────────────

def test_the_bullet_lines_are_the_requirements():
    reqs = extract_requirements(KITOB_JAVONI)
    assert len(reqs) == 8
    assert reqs[0].startswith("Open Library API")
    assert reqs[7].startswith("Accessibility")
    assert not any(r.startswith("-") for r in reqs)


def test_numbered_lines_count_too():
    reqs = extract_requirements("Loyiha:\n1. Ro'yxatdan o'tish\n2) Mahsulotlar katalogi\n3. Savat va buyurtma")
    assert reqs == ["Ro'yxatdan o'tish", "Mahsulotlar katalogi", "Savat va buyurtma"]


def test_a_description_without_a_list_has_no_requirements():
    assert extract_requirements("Kitoblar katalogi, ijaraga olish va qaytarish") == []
    assert extract_requirements("") == [] and extract_requirements(None) == []


# ── coverage ─────────────────────────────────────────────────────────────────

def test_the_team_22_plan_misses_exactly_five_requirements():
    reqs = extract_requirements(KITOB_JAVONI)
    missing = uncovered(reqs, _search_and_shelves_tasks())
    assert missing == [reqs[i] for i in sorted(MISSING_FIVE)]


def test_a_full_plan_covers_everything():
    assert uncovered(extract_requirements(KITOB_JAVONI), _full_tasks()) == []


def test_matching_ignores_case_apostrophes_and_suffixes():
    reqs = ["Yorug'/qorong'i mavzu almashtirgich"]
    assert uncovered(reqs, [_task("YORUGʻ va QORONGʻI mavzuni almashtirish tugmasi", ["Mavzu saqlanadi"])]) == []


def test_the_prompt_rule_lists_every_requirement_and_demands_a_criterion():
    reqs = extract_requirements(KITOB_JAVONI)
    rule = requirements_rule(reqs)
    assert all(r in rule for r in reqs)
    assert "acceptance_criteria" in rule and "bitta" in rule.lower()


def test_append_missing_goes_to_the_lightest_loaded_member():
    tasks = _search_and_shelves_tasks()                      # task 0: 6 h, task 1: 8 h
    for i, t in enumerate(tasks):
        t["assign_to_member_index"] = i
    reqs = extract_requirements(KITOB_JAVONI)
    missing = uncovered(reqs, tasks)
    placed = append_missing(tasks, missing)
    assert uncovered(reqs, tasks) == []
    assert placed[missing[0]] == 0                           # the lighter one first
    assert set(placed.values()) == {0, 1}                    # then spread, not all on one member
    t0 = tasks[0]
    assert missing[0] in t0["description"] and any(missing[0] in c for c in t0["acceptance_criteria"])
    assert missing[0] in t0["description_ru"] and any(missing[0] in c for c in t0["acceptance_criteria_ru"])


def test_append_missing_leaves_ru_alone_when_the_task_has_none():
    tasks = [{"description": "Qidiruv", "acceptance_criteria": ["a"], "assign_to_member_index": 0}]
    append_missing(tasks, ["Statistika sahifasi"])
    assert "Statistika sahifasi" in tasks[0]["description"]
    assert "description_ru" not in tasks[0] and "acceptance_criteria_ru" not in tasks[0]


# ── end to end ───────────────────────────────────────────────────────────────

async def _kitob_team(async_client, db_session, prefix, description=KITOB_JAVONI):
    headers, gid, ids, _t = await _setup(async_client, db_session, prefix, n=2)
    body = {"group_id": gid, "student_ids": ids, "deadline_days": 14, "title": "Kitob javoni",
            "description": description, "spec": {"frontend": "vanilla", "backend": "none", "css": "none"}}
    with _no_spawn():
        res = await async_client.post(BASE, json=body, headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    return team, ids


def _static_contract():
    return {"entities": {"book": {"key": "str", "title": "str", "shelf": "str", "rating": "int", "note": "str"}},
            "pages": ["search", "shelves", "stats"]}


def _ai(prompts, *plans):
    """1st call: the contract; then one plan per call (the last one repeats)."""
    async def call(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "{}", _static_contract(), "openai", []
        tasks = plans[min(len(prompts) - 2, len(plans) - 1)]()
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi",
                  "tasks": [{"index": i, **t} for i, t in enumerate(tasks)]}
        return json.dumps(parsed), parsed, "openai", []
    return call


def _js_skills():
    from tests.test_team_project_frontend_only import _js_skills_for
    return _js_skills_for()


async def _run(db_session, team, prompts, *plans):
    from app.services.team_project_planner import generate_plan_for_team
    with patch("app.services.team_project_planner.call_chain", new=_ai(prompts, *plans)), \
            patch("app.services.team_project_skills.build_skill_levels", new=_js_skills()):
        await generate_plan_for_team(db_session, team.id)
    tasks = (await db_session.execute(select(TeamProjectTask).where(
        TeamProjectTask.team_id == team.id).order_by(TeamProjectTask.order))).scalars().all()
    events = (await db_session.execute(select(TeamProjectEvent).where(
        TeamProjectEvent.team_id == team.id))).scalars().all()
    return tasks, {e.event_type: json.loads(e.payload_json or "{}") for e in events}


def _saved(tasks):
    return [{"description": t.description, "description_ru": t.description_ru,
             "acceptance_criteria": json.loads(t.acceptance_criteria_json),
             "acceptance_criteria_ru": json.loads(t.acceptance_criteria_ru_json)} for t in tasks]


async def test_the_plan_prompt_tells_the_ai_every_requirement(async_client, db_session):
    team, _ids = await _kitob_team(async_client, db_session, "rqp")
    prompts = []
    await _run(db_session, team, prompts, _full_tasks)
    plan_prompt = prompts[1]
    assert all(r in plan_prompt for r in extract_requirements(KITOB_JAVONI))
    assert "acceptance_criteria" in plan_prompt


async def test_full_coverage_needs_no_repair_and_changes_nothing(async_client, db_session):
    team, _ids = await _kitob_team(async_client, db_session, "rqf")
    prompts = []
    tasks, events = await _run(db_session, team, prompts, _full_tasks)
    assert len(prompts) == 2                                     # contract + plan, no repair
    assert "plan_requirements_added" not in events
    assert not any("O'qituvchi talabi" in t.description for t in tasks)


async def test_missing_requirements_get_one_repair_round(async_client, db_session):
    team, _ids = await _kitob_team(async_client, db_session, "rqr")
    prompts = []
    tasks, events = await _run(db_session, team, prompts, _search_and_shelves_tasks, _full_tasks)
    assert len(prompts) == 3                                     # contract + plan + ONE coverage repair
    reqs = extract_requirements(KITOB_JAVONI)
    for i in MISSING_FIVE:
        assert reqs[i] in prompts[2]
    for i in (0, 1, 2):
        assert reqs[i] not in prompts[2].split("XATOLAR")[1].split("Avvalgi javobingiz")[0]
    assert uncovered(reqs, _saved(tasks)) == []
    assert "plan_requirements_added" not in events
    assert events["plan_generated"]["task_count"] == 2


async def test_still_missing_after_repair_is_appended_and_reported(async_client, db_session):
    team, _ids = await _kitob_team(async_client, db_session, "rqa")
    prompts = []
    tasks, events = await _run(db_session, team, prompts, _search_and_shelves_tasks)
    assert len(prompts) == 3                                     # still only one repair — no endless retries
    status = (await db_session.execute(select(TeamProjectTeam.status).where(TeamProjectTeam.id == team.id))).scalar_one()
    assert getattr(status, "value", status) == "working"         # the project is NOT failed
    reqs = extract_requirements(KITOB_JAVONI)
    saved = _saved(tasks)
    assert uncovered(reqs, saved) == []
    missing = [reqs[i] for i in sorted(MISSING_FIVE)]
    for r in missing:
        owners = [t for t in saved if any(r in c for c in t["acceptance_criteria"])]
        assert len(owners) == 1 and r in owners[0]["description"]
        assert r in owners[0]["description_ru"] and any(r in c for c in owners[0]["acceptance_criteria_ru"])
    assert events["plan_requirements_added"]["requirements"] == missing
    assert {t.assigned_student_id for t in tasks if any(r in t.description for r in missing)} == set(_ids)


async def test_a_description_without_a_list_is_not_checked(async_client, db_session):
    team, _ids = await _kitob_team(async_client, db_session, "rqn",
                                   description="Kitob qidirish va javonlarda saqlash ilovasi")
    prompts = []
    tasks, events = await _run(db_session, team, prompts, _search_and_shelves_tasks)
    assert len(prompts) == 2
    assert "plan_requirements_added" not in events
    assert "O'QITUVCHI RO'YXATIDAGI TALABLAR" not in prompts[1]


async def test_auto_formed_projects_are_unchanged(async_client, db_session):
    """An auto-formed team has no teacher brief: no requirement rule, no coverage check, even with a bulleted
    project description."""
    from tests.test_team_project_why import _advanced_skills
    from app.services.team_project_planner import generate_plan_for_team
    team, _ids = await _kitob_team(async_client, db_session, "rqauto")
    team.theme, team.tech_stack, team.shared_contract_json = "booking", "flask", None
    from app.models.team_project import TeamProject
    tp = (await db_session.execute(select(TeamProject).where(TeamProject.id == team.team_project_id))).scalar_one()
    tp.spec_json = None
    await db_session.commit()
    prompts = []

    async def plan_only(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        tasks = [{"index": i, **t} for i, t in enumerate(_search_and_shelves_tasks())]
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}
        return json.dumps(parsed), parsed, "openai", []
    with patch("app.services.team_project_planner.call_chain", new=plan_only), \
            patch("app.services.team_project_skills.build_skill_levels", new=_advanced_skills):
        await generate_plan_for_team(db_session, team.id)
    assert len(prompts) == 1                                     # no coverage repair
    assert not any("O'QITUVCHI RO'YXATIDAGI TALABLAR" in p for p in prompts)
    assert not any("Open Library API orqali" in p for p in prompts)
    events = (await db_session.execute(select(TeamProjectEvent.event_type).where(
        TeamProjectEvent.team_id == team.id))).scalars().all()
    assert "plan_requirements_added" not in events
