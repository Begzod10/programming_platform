"""Full Stack phase 2 PR-B: the planner asks Advanced work for Docker, CI, OpenAPI, tests and migrations."""
import copy

from app.services.team_project_planner import augment_plan
from tests.test_team_project_plan_rules import BP, MEMBERS, member, task, valid_plan


def _crit(t):
    return " | ".join(t["acceptance_criteria"])


def test_sole_advanced_backend_member_gets_docker_ci_openapi_files_and_criteria():
    """The only Advanced backend member (here also the skeleton owner) owns Docker + CI and the OpenAPI
    of their endpoints (Task 1.3: Docker + CI rotates; see test_fullstack_infra_ownership)."""
    plan = valid_plan()
    augment_plan(plan, MEMBERS, BP)
    lead = plan["tasks"][0]
    files = lead["interface_contract"]["files"]
    for f in ("Dockerfile", "docker-compose.yml", ".github/workflows/*.yml", "openapi.yaml"):
        assert f in files
    text = _crit(lead)
    assert "Dockerfile" in text and ".github/workflows/ci.yml" in text and "openapi.yaml" in text
    assert len(lead["acceptance_criteria"]) == len(lead["acceptance_criteria_ru"])


def test_advanced_backend_task_gets_tests_and_migrations_criteria():
    plan = valid_plan()
    augment_plan(plan, MEMBERS, BP)
    text = _crit(plan["tasks"][0])          # owns backend/models.py + routes.py
    assert "pytest" in text and "migratsiya" in text.lower()


def test_intermediate_and_frontend_tasks_get_nothing_new():
    plan = valid_plan()
    before = copy.deepcopy(plan)
    augment_plan(plan, MEMBERS, BP)
    for i in (1, 2, 3):
        t = plan["tasks"][i]
        assert t["interface_contract"]["files"] == before["tasks"][i]["interface_contract"]["files"]
        assert "Dockerfile" not in _crit(t) and "pytest" not in _crit(t) and "openapi" not in _crit(t)


def test_intermediate_skeleton_owner_is_not_asked_for_docker():
    plan = valid_plan()
    plan["tasks"][0]["required_level"] = "Intermediate"
    augment_plan(plan, MEMBERS, BP)
    lead = plan["tasks"][0]
    assert "Dockerfile" not in lead["interface_contract"]["files"]
    assert "Dockerfile" not in _crit(lead) and "pytest" not in _crit(lead)
    assert any("README" in c for c in lead["acceptance_criteria"])     # the old criterion stays


def test_express_backend_asks_for_jest_and_knex_or_sequelize_migrations():
    from app.services.team_project_blueprints import get_blueprint
    bp = get_blueprint("booking", "express")
    team = [member(0, lead=True, javascript="Advanced", node="Advanced")] + MEMBERS[1:]
    f = bp["files"]
    plan = {"tasks": [task(0, "Advanced", "node", f["skeleton"] + f["backend"], produces=[e["id"] for e in bp["endpoints"]])]}
    augment_plan(plan, team, bp)
    text = _crit(plan["tasks"][0])
    assert "Jest" in text and "pytest" not in text
    assert "knex yoki sequelize" in text and "Flask-Migrate" not in text
    assert "backend/migrations/*.js" in plan["tasks"][0]["interface_contract"]["files"]


def test_bot_skeleton_gets_docker_and_ci_but_no_openapi():
    from tests.test_team_project_bot_planner import BOT, valid_bot_plan
    from tests.test_team_project_bot_planner import MEMBERS as BOT_MEMBERS
    plan = valid_bot_plan()
    plan["tasks"][0]["required_level"] = "Advanced"
    augment_plan(plan, BOT_MEMBERS, BOT)
    owner = plan["tasks"][0]
    assert "Dockerfile" in owner["interface_contract"]["files"]
    assert "openapi.yaml" not in owner["interface_contract"]["files"]
    assert "openapi" not in _crit(owner)


def test_augment_stays_idempotent():
    plan = valid_plan()
    augment_plan(plan, MEMBERS, BP)
    snap = copy.deepcopy(plan)
    augment_plan(plan, MEMBERS, BP)
    assert plan == snap
