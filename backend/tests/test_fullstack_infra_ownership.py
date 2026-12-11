"""Full Stack requirements fixes, Task 1.3: infra files (tests, migrations, Docker + CI, openapi.yaml, SCSS
partials) go into the contract `files` of the task that should own them, so the review can credit each student
only for files they own."""
import copy

import pytest

from app.services.team_project_blueprints import get_blueprint
from app.services.team_project_planner import (
    INFRA_DOCKER_CI, augment_plan, docker_ci_owner_index, migration_files_for, scss_files_for, test_files_for,
)
from tests.test_team_project_plan_rules import member, task

_AREA = {"flask": "flask", "fastapi": "fastapi", "django": "django", "express": "node"}


def _files(t):
    return t["interface_contract"]["files"]


def _crit(t):
    return " | ".join(t["acceptance_criteria"])


def _two_backend_plan(family="fastapi", lead_done=False, member_done=False):
    """Member 0 (lead) owns the skeleton + routes, member 1 owns models + the rest; both Advanced backend."""
    bp = get_blueprint("booking", family)
    area = _AREA[family]
    ids = [e["id"] for e in bp["endpoints"]]
    backend = bp["files"]["backend"]
    first, rest = [f for f in backend if "routes" in f], [f for f in backend if "routes" not in f]
    if not first:                                   # django: views/urls first, models with member 1
        first, rest = [f for f in backend if "models" not in f], [f for f in backend if "models" in f]
    members = [member(0, lead=True, **{area: "Advanced", "javascript": "Advanced"}),
               member(1, **{area: "Advanced"}), member(2, javascript="Intermediate")]
    members[0]["docker_ci_done"] = lead_done
    members[1]["docker_ci_done"] = member_done
    plan = {"tasks": [
        task(0, "Advanced", area, bp["files"]["skeleton"] + first, produces=ids[:2]),
        task(1, "Advanced", area, rest, produces=ids[2:]),
        task(2, "Intermediate", "javascript", bp["files"]["frontend"], consumes=ids[:1]),
    ]}
    return bp, members, plan


def test_each_advanced_backend_task_owns_its_tests():
    bp, members, plan = _two_backend_plan("fastapi")
    augment_plan(plan, members, bp)
    assert "backend/tests/test_routes*.py" in _files(plan["tasks"][0])
    assert "backend/tests/test_models*.py" in _files(plan["tasks"][1])
    assert not any("tests/" in f for f in _files(plan["tasks"][2]))


@pytest.mark.parametrize("family,model_file,glob", [
    ("flask", "backend/models.py", "backend/migrations/versions/*.py"),
    ("fastapi", "backend/models.py", "backend/alembic/versions/*.py"),
    ("django", "backend/api/models.py", "backend/api/migrations/*.py"),
    ("express", "backend/controllers/index.js", "backend/migrations/*.js"),
])
def test_model_owner_owns_migrations_per_family(family, model_file, glob):
    bp, members, plan = _two_backend_plan(family)
    augment_plan(plan, members, bp)
    owner = next(t for t in plan["tasks"] if model_file in _files(t))
    assert glob in _files(owner)
    others = [t for t in plan["tasks"] if t is not owner]
    assert not any(glob in _files(t) for t in others)
    assert migration_files_for(bp, [model_file]) == [glob]


def test_test_globs_per_family():
    assert test_files_for(get_blueprint("booking", "flask"), ["backend/routes.py"]) == ["backend/tests/test_routes*.py"]
    assert test_files_for(get_blueprint("booking", "django"), ["backend/api/views.py"]) == \
        ["backend/api/tests/test_views*.py"]
    assert test_files_for(get_blueprint("booking", "express"), ["backend/controllers/index.js"]) == \
        ["backend/tests/controllers*.test.js"]
    bot = get_blueprint("delivery_bot", "aiogram")
    assert test_files_for(bot, bot["files"]["skeleton"] + ["bot/handlers/cart.py"]) == ["bot/tests/test_cart*.py"]
    assert migration_files_for(bot, ["bot/core/models.py"]) == []
    assert test_files_for(get_blueprint("booking", "flask"), ["frontend/js/auth.js"]) == []


def test_docker_ci_goes_to_member_who_lacks_it():
    bp, members, plan = _two_backend_plan("fastapi", lead_done=True, member_done=False)
    assert docker_ci_owner_index(plan["tasks"], members, bp) == 1
    augment_plan(plan, members, bp)
    for f in INFRA_DOCKER_CI:
        assert f in _files(plan["tasks"][1])
        assert f not in _files(plan["tasks"][0])
    assert "Dockerfile" in _crit(plan["tasks"][1]) and ".github/workflows/ci.yml" in _crit(plan["tasks"][1])
    assert "Dockerfile" not in _crit(plan["tasks"][0])


def test_docker_ci_prefers_a_non_skeleton_owner_on_a_tie():
    bp, members, plan = _two_backend_plan("fastapi")
    del members[0]["docker_ci_done"], members[1]["docker_ci_done"]   # missing key = not done
    assert docker_ci_owner_index(plan["tasks"], members, bp) == 1


def test_docker_ci_falls_back_to_skeleton_owner():
    bp, members, plan = _two_backend_plan("fastapi", lead_done=True, member_done=True)
    assert docker_ci_owner_index(plan["tasks"], members, bp) == 0
    augment_plan(plan, members, bp)
    for f in INFRA_DOCKER_CI:
        assert f in _files(plan["tasks"][0])
        assert f not in _files(plan["tasks"][1])


def test_forced_docker_ci_on_a_non_advanced_plan_goes_to_skeleton_owner():
    bp, members, plan = _two_backend_plan("fastapi")
    for t in plan["tasks"]:
        t["required_level"] = "Intermediate"
    bp["force"] = {"docker_ci": True}
    augment_plan(plan, members, bp)
    assert all(f in _files(plan["tasks"][0]) for f in INFRA_DOCKER_CI)
    assert not any(f in _files(plan["tasks"][1]) for f in INFRA_DOCKER_CI)
    assert "openapi.yaml" not in _files(plan["tasks"][0])


def test_openapi_in_every_advanced_backend_task_with_produces():
    bp, members, plan = _two_backend_plan("fastapi")
    augment_plan(plan, members, bp)
    for t in plan["tasks"][:2]:
        assert "openapi.yaml" in _files(t)
        assert "openapi.yaml shu vazifaning endpointlarini" in _crit(t)
        assert any("openapi.yaml описывает эндпоинты этой задачи" in c for c in t["acceptance_criteria_ru"])
    assert "openapi.yaml" not in _files(plan["tasks"][2])
    # no produces -> no openapi
    bp, members, plan = _two_backend_plan("fastapi")
    plan["tasks"][1]["interface_contract"]["produces"] = []
    augment_plan(plan, members, bp)
    assert "openapi.yaml" not in _files(plan["tasks"][1])


def test_scss_partials_only_for_sass_teams():
    bp, members, plan = _two_backend_plan("flask")
    augment_plan(plan, members, bp)
    assert not any(f.endswith(".scss") for t in plan["tasks"] for f in _files(t))

    bp, members, plan = _two_backend_plan("flask")
    bp["css_framework"] = {"tag": "css_sass", "label": "SASS"}
    augment_plan(plan, members, bp)
    front = _files(plan["tasks"][2])
    assert "frontend/scss/_booking_form.scss" in front and "frontend/scss/_bookings_list.scss" in front
    assert not any(f.endswith(".scss") for t in plan["tasks"][:2] for f in _files(t))

    react = get_blueprint("booking", "react_fastapi")
    react["css_framework"] = {"tag": "css_sass", "label": "SASS"}
    assert scss_files_for(react, ["frontend/src/pages/BookingForm.tsx", "frontend/src/api.ts"]) == \
        ["frontend/src/styles/BookingForm.scss"]
    assert scss_files_for(get_blueprint("booking", "flask"), ["frontend/js/booking_form.js"]) == []


def test_augment_is_idempotent():
    bp, members, plan = _two_backend_plan("django", lead_done=True)
    bp["css_framework"] = {"tag": "css_sass", "label": "SASS"}
    augment_plan(plan, members, bp)
    snap = copy.deepcopy(plan)
    augment_plan(plan, members, bp)
    assert plan == snap
    for t in plan["tasks"]:
        assert len(_files(t)) == len(set(_files(t)))
        assert len(t["acceptance_criteria"]) == len(t["acceptance_criteria_ru"])


async def test_docker_ci_done_by_student_reads_the_requirement_check(monkeypatch):
    from types import SimpleNamespace

    from app.services import fullstack_certificate as fc

    def row(confirmed):
        t = SimpleNamespace(skills_json='{"confirmed": %s}' % confirmed, title="t", ai_score=90, reviewed_at=None,
                            updated_at=None)
        team = SimpleNamespace(project_title="p", tech_stack="flask", submitted_at=None)
        return t, team, None

    rows = {1: [row('["docker", "ci"]')], 2: [row('["docker"]')], 3: []}

    async def fake_qualifying(db, student_id, layer=None):
        return rows[student_id]

    monkeypatch.setattr(fc, "_qualifying", fake_qualifying)
    assert await fc.docker_ci_done_by_student(None, [1, 2, 3]) == {1}


def test_docker_ci_lands_on_the_members_backend_task():
    bp, members, plan = _two_backend_plan("fastapi", lead_done=True)
    front = task(1, "Advanced", "javascript", ["frontend/js/extra.js"])
    plan["tasks"].insert(1, front)                  # member 1: frontend Advanced task first, backend second
    augment_plan(plan, members, bp)
    backend = plan["tasks"][2]
    assert all(f in _files(backend) for f in INFRA_DOCKER_CI)
    assert not any(f in _files(front) for f in INFRA_DOCKER_CI)


def test_one_test_glob_per_own_backend_code_file():
    bp = get_blueprint("booking", "flask")
    own = ["backend/ai_service.py", "backend/routes.py", "backend/routes.py", "frontend/js/a.js"]
    assert test_files_for(bp, own) == ["backend/tests/test_ai_service*.py", "backend/tests/test_routes*.py"]
    skel = bp["files"]["skeleton"]
    skel_code = [f for f in skel if f.startswith("backend/") and f.endswith(".py")]
    assert test_files_for(bp, skel + ["backend/routes.py"]) == ["backend/tests/test_routes*.py"]
    assert skel_code and "backend/tests/test_routes*.py" not in test_files_for(bp, skel)


def test_ci_glob_covers_yaml_extension():
    assert ".github/workflows/*.yml" in INFRA_DOCKER_CI and ".github/workflows/*.yaml" in INFRA_DOCKER_CI


def test_test_files_fall_back_to_a_skeleton_code_file():
    bp = get_blueprint("booking", "flask")
    assert test_files_for(bp, ["README.md", "backend/app.py"]) == ["backend/tests/test_app*.py"]


async def test_plan_generation_survives_a_docker_ci_lookup_failure(monkeypatch):
    from app.services import fullstack_certificate as fc
    from app.services.team_project_planner import _docker_ci_done_safely

    async def boom(db, ids):
        raise RuntimeError("db down")

    monkeypatch.setattr(fc, "docker_ci_done_by_student", boom)
    assert await _docker_ci_done_safely(None, [1, 2]) == set()
