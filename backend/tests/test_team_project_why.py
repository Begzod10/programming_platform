"""PR 3: the free-form prompt shows what each member still needs («Kerak»), and the deterministic split's
`why` is saved in the task's interface contract for the teacher card."""
import json
from unittest.mock import patch

from sqlalchemy import select

from app.models.team_project import TeamProjectTask
from app.services.team_project_assignment import assign_blueprint, merge_texts
from app.services.team_project_blueprints import get_blueprint
from app.services.team_project_planner import _member_area_table
from tests.test_team_project_assignment import member


def _m(i, wants):
    m = member(i, django="Advanced", python="Advanced", javascript="Advanced", html_css="Advanced")
    m["wants"] = wants
    return m


def test_area_table_has_a_kerak_column_with_the_wants():
    table = _member_area_table([_m(0, ["docker_ci", "family:django"]), _m(1, [])])
    row0 = next(line for line in table.splitlines() if "a'zo 0" in line)
    row1 = next(line for line in table.splitlines() if "a'zo 1" in line)
    assert "Kerak: docker_ci, family:django" in row0
    assert "Kerak" not in row1
    assert "«Kerak»" in table                                          # the rule explaining the column


def test_area_table_without_wants_is_unchanged():
    m = member(0, django="Advanced")
    assert "Kerak" not in _member_area_table([m])


def _parsed(n):
    return {"project_title": "p", "project_description": "d", "tasks": [
        {"index": i, "title": "T", "title_ru": "Т", "description": "x", "description_ru": "я",
         "acceptance_criteria": ["a"], "acceptance_criteria_ru": ["а"]} for i in range(n)]}


def test_merge_texts_puts_why_into_the_contract():
    bp = get_blueprint("booking", "django")
    members = [_m(0, []), _m(1, ["family:django"]), _m(2, ["frontend"])]
    plan = merge_texts(assign_blueprint(bp, members), _parsed(3))
    assert plan["tasks"][1]["interface_contract"]["why"] == {"uz": "backend: Django kerak", "ru": "backend: нужен Django"}
    assert "why" not in plan["tasks"][0]["interface_contract"]          # nothing matched: no note


async def _advanced_skills(db, student_ids):
    """Advanced everywhere: only an Advanced task can earn certificate credit, so only it gets a `why`."""
    from app.services.team_project_constants import LEVEL_AREAS
    from app.services.team_project_skills import AreaSkill
    return {sid: {a: AreaSkill("Advanced", 0.9) for a in LEVEL_AREAS} for sid in student_ids}


async def test_the_saved_task_contract_carries_why(async_client, db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import generate_plan_for_team
    from tests.test_fullstack_gaps import _fake_ai, _teacher_form_team
    team, ids = await _teacher_form_team(async_client, db_session, "why")

    async def fake(db, sids):
        return {ids[0]: set(), ids[1]: {"frontend"}}

    prompts = []
    with patch("app.services.team_project_planner.call_chain", new=_fake_ai(prompts)), \
            patch("app.services.team_project_skills.build_skill_levels", new=_advanced_skills), \
            patch.object(fullstack_gaps, "member_wants", new=fake):
        await generate_plan_for_team(db_session, team.id)
    tasks = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalars().all()
    by_student = {t.assigned_student_id: json.loads(t.interface_contract_json) for t in tasks}
    assert by_student[ids[1]]["why"] == {"uz": "frontend loyihasi kerak", "ru": "нужен frontend-проект"}
    assert "why" not in by_student[ids[0]]
