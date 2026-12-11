"""Per-member Full Stack gaps ("wants") that steer the team-project split (PR 3)."""
import json
from unittest.mock import patch

from sqlalchemy import select

from app.models.team_project import TaskStatus, TeamProjectTask, TeamProjectTeam
from tests.fullstack_helpers import make_student, make_team

ALL_WANTS = {
    "frontend", "backend",
    "family:fastapi", "family:django", "family:flask", "family:express",
    "css_tailwind", "css_bootstrap", "css_sass",
    "ai_openai", "ai_groq", "ai_gemini", "ai_anthropic",
    "react_ts", "tests", "db_design", "docker_ci", "openapi",
}


def _task(sid, area, **kw):
    d = dict(student_id=sid, level="Advanced", ai_score=90, status=TaskStatus.approved, skill_area=area, files=None)
    d.update(kw)
    return d


async def test_a_new_student_wants_everything(async_client, db_session):
    from app.services.fullstack_gaps import member_wants
    s = await make_student(async_client, "gap_new")
    assert await member_wants(db_session, [s]) == {s: ALL_WANTS}


async def test_one_django_backend_task_removes_only_django(async_client, db_session):
    from app.services.fullstack_gaps import member_wants
    s = await make_student(async_client, "gap_dj")
    t = await make_student(async_client, "gap_t")
    await make_team(db_session, teacher_id=t, students=[s], lead_id=s, stack="django", tasks=[_task(s, "django")])
    wants = (await member_wants(db_session, [s]))[s]
    assert "family:django" not in wants
    assert {"family:flask", "family:fastapi", "family:express"} <= wants
    assert "backend" in wants            # one backend project of the two


async def test_confirmed_skills_and_done_layers_drop_out(async_client, db_session):
    from app.services.fullstack_gaps import member_wants
    s = await make_student(async_client, "gap_sk")
    other = await make_student(async_client, "gap_o")
    t = await make_student(async_client, "gap_t2")
    for _ in range(2):
        await make_team(db_session, teacher_id=t, students=[s], lead_id=s,
                        tasks=[_task(s, "javascript", skills=["css_tailwind", "ai_groq", "docker", "ci", "tests"])])
    got = await member_wants(db_session, [s, other])
    assert got[other] == ALL_WANTS
    assert not {"frontend", "css_tailwind", "ai_groq", "docker_ci", "tests"} & got[s]
    assert {"css_bootstrap", "css_sass", "ai_openai", "backend", "openapi", "db_design", "react_ts"} <= got[s]


def test_tokens_from_requirement_rows():
    from app.services.fullstack_gaps import wants_from_requirements
    reqs = [
        {"key": "frontend", "done": True, "items": []},
        {"key": "backend", "done": False, "items": []},
        {"key": "stacks", "done": False, "items": [{"key": "fastapi", "done": True}, {"key": "flask", "done": False}]},
        {"key": "peers", "done": False, "items": []},          # not a split-able piece
        {"key": "openapi", "done": False, "items": []},
    ]
    assert wants_from_requirements(reqs) == {"backend", "family:flask", "openapi"}


# ── planner wiring ───────────────────────────────────────────────────────────

async def test_attach_wants_sets_sorted_wants_and_docker_ci_done(monkeypatch, db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import _attach_wants

    async def fake(db, ids):
        return {1: {"tests", "docker_ci"}, 2: {"tests"}}

    monkeypatch.setattr(fullstack_gaps, "member_wants", fake)
    members = [{"student_id": 1}, {"student_id": 2}, {"student_id": 3}]
    await _attach_wants(db_session, members, {"kind": "web"})
    assert members[0]["wants"] == ["docker_ci", "tests"] and members[0]["docker_ci_done"] is False
    assert members[1]["wants"] == ["tests"] and members[1]["docker_ci_done"] is True
    assert members[2]["wants"] == [] and members[2]["docker_ci_done"] is True   # nothing missing
    json.dumps(members)                                                         # prompt/serialization safe


async def test_attach_wants_failure_steers_nothing(monkeypatch, db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import _attach_wants

    async def boom(db, ids):
        raise RuntimeError("db down")

    monkeypatch.setattr(fullstack_gaps, "member_wants", boom)
    members = [{"student_id": 1}, {"student_id": 2}]
    await _attach_wants(db_session, members, {"kind": "web"})
    assert all(m["wants"] == [] and m["docker_ci_done"] is False for m in members)


def test_docker_ci_done_by_student_is_gone():
    from app.services import fullstack_certificate as fc
    assert not hasattr(fc, "docker_ci_done_by_student")


async def _full_skills(db, student_ids):
    from app.services.team_project_constants import LEVEL_AREAS
    from app.services.team_project_skills import AreaSkill
    return {sid: {a: AreaSkill("Intermediate", 0.6) for a in LEVEL_AREAS} for sid in student_ids}


async def _teacher_form_team(async_client, db_session, prefix):
    from tests.test_team_project_custom_create import BASE, _no_spawn, _setup, _spec_body
    headers, gid, ids, _t = await _setup(async_client, db_session, prefix, n=2)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, frontend="vanilla", backend="flask"),
                                      headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    return team, ids


def _fake_ai(prompts):
    from tests.test_team_project_custom_create import _contract

    async def _ai(prompt, max_tokens, validator=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "{}", _contract(), "groq", []
        tasks = [{"title": f"Qism {i}", "title_ru": f"Часть {i}", "description": "Aniq tavsif " * 4,
                  "description_ru": "Подробное описание " * 4, "acceptance_criteria": ["Mezon bir", "Mezon ikki"],
                  "acceptance_criteria_ru": ["Критерий один", "Критерий два"]} for i in range(2)]
        parsed = {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}
        return json.dumps(parsed), parsed, "groq", []
    return _ai


async def test_wants_reach_the_split_before_assignment(async_client, db_session):
    """The teacher-form path goes through generate_plan_for_team: the split already sees `wants`."""
    from app.services import fullstack_gaps
    from app.services import team_project_assignment as A
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _teacher_form_team(async_client, db_session, "gapw")
    seen = []
    real_assign = A.assign_blueprint

    def spy(blueprint, members):
        seen.append([list(m.get("wants", ["<missing>"])) for m in members])
        return real_assign(blueprint, members)

    async def fake(db, sids):
        return {ids[0]: {"frontend"}, ids[1]: {"family:flask", "backend"}}

    prompts = []
    with patch("app.services.team_project_planner.call_chain", new=_fake_ai(prompts)), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills), \
            patch.object(fullstack_gaps, "member_wants", new=fake), \
            patch.object(A, "assign_blueprint", new=spy):
        await generate_plan_for_team(db_session, team.id)
    assert seen and sorted(seen[0]) == [["backend", "family:flask"], ["frontend"]]


async def test_plan_generation_survives_a_gaps_lookup_failure(async_client, db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import generate_plan_for_team
    team, _ids = await _teacher_form_team(async_client, db_session, "gapf")

    async def boom(db, sids):
        raise RuntimeError("db down")

    prompts = []
    with patch("app.services.team_project_planner.call_chain", new=_fake_ai(prompts)), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills), \
            patch.object(fullstack_gaps, "member_wants", new=boom):
        await generate_plan_for_team(db_session, team.id)
    tasks = (await db_session.execute(select(TeamProjectTask).where(TeamProjectTask.team_id == team.id))).scalars().all()
    assert len(tasks) == 2


# --- final review fixes: per-member fail-safe (M1), no lookup for bots / no blueprint (M2) -----------------

def _summary(sid):
    return {"student_id": sid, "full_name": f"S{sid}", "level": "Advanced", "is_lead": False, "summary": "",
            "area_levels": {"django": "Advanced"}, "has_python": True}


async def test_one_failing_member_does_not_wipe_the_others_wants(db_session, caplog):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import _attach_wants

    async def flaky(db, sids):
        if 2 in sids:
            raise RuntimeError("boom for 2")
        return {sid: {"backend", "docker_ci"} if sid == 1 else {"frontend"} for sid in sids}

    members = [_summary(1), _summary(2), _summary(3)]
    with patch.object(fullstack_gaps, "member_wants", new=flaky), caplog.at_level("WARNING"):
        await _attach_wants(db_session, members, {"kind": "web"})
    assert [m["wants"] for m in members] == [["backend", "docker_ci"], [], ["frontend"]]
    assert [m["docker_ci_done"] for m in members] == [False, False, True]
    assert any("student=2" in r.getMessage() for r in caplog.records)


async def test_no_gap_lookup_for_a_bot_team_or_without_a_blueprint(db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import _attach_wants, _build_plan_prompt
    calls = []

    async def spy(db, sids):
        calls.append(sids)
        return {sid: {"backend", "docker_ci"} for sid in sids}

    for bp in ({"kind": "bot"}, None):
        members = [_summary(1), _summary(2)]
        with patch.object(fullstack_gaps, "member_wants", new=spy):
            await _attach_wants(db_session, members, bp)
        assert [(m["wants"], m["docker_ci_done"]) for m in members] == [([], False), ([], False)]
        assert "Kerak" not in _build_plan_prompt("t", {"label": "aiogram", "frontend": "", "backend": "aiogram"},
                                                 members)
    assert calls == []


async def test_no_gap_lookup_when_a_plan_already_exists(async_client, db_session):
    from app.services import fullstack_gaps
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _teacher_form_team(async_client, db_session, "gapx")
    db_session.add(TeamProjectTask(
        team_id=team.id, assigned_student_id=ids[0], order=0, title="old", title_ru="старая", description="D",
        description_ru="О", required_level="Advanced", interface_contract_json="{}", acceptance_criteria_json="[]",
        depends_on_json="[]", estimated_hours=4))
    await db_session.commit()
    calls = []

    async def spy(db, sids):
        calls.append(sids)
        return {}

    with patch("app.services.team_project_planner.call_chain", new=_fake_ai([])), \
            patch("app.services.team_project_skills.build_skill_levels", new=_full_skills), \
            patch.object(fullstack_gaps, "member_wants", new=spy):
        await generate_plan_for_team(db_session, team.id)
    assert calls == []
