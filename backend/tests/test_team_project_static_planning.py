"""AI planning of teacher-written FRONTEND-ONLY ("Backend yo'q") team projects, modeled on the prod failures of
2026-12-15/16 (every one had to be fixed by hand):

- team 27: 2 students, both finished only HTML/CSS -> "no deterministic split (nobody can take
  frontend/js/bosh_sahifa.js)", then free-form planning failed validation; the team stayed `forming` with no tasks.
- team 28: 5 HTML/CSS-only students -> the same.
- team 24: one JavaScript student + one HTML/CSS-only student (Tailwind) -> the HTML/CSS-only student got the
  JavaScript work (search, localStorage), both tasks Advanced, no skill_area, files outside the blueprint.
- team 25: express + SASS, the HTML/SASS-only student got "API'dan olinib ... validatsiya" and a Jest/supertest
  criterion.

The AI is always mocked here."""
import json
from unittest.mock import patch

from sqlalchemy import select

from app.models.team_project import TeamProjectEvent, TeamProjectTask, TeamProjectTeam, TeamStatus
from app.schemas.team_project import TeamProjectSpec
from app.services.team_project_custom import STATIC_FAMILY, apply_spec, build_custom_blueprint

from tests.test_team_project_custom_create import BASE, _no_spawn, _setup, _spec_body

_JS_EXT = (".js", ".ts", ".jsx", ".tsx")


def _member(i, levels, *, lead=False, points="Advanced", summary="HTML, CSS"):
    from app.services.team_project_constants import LEVEL_AREAS
    area_levels = {a: "Beginner" for a in LEVEL_AREAS}
    area_levels.update(levels)
    return {"student_id": i + 1, "full_name": f"M{i}", "level": points, "is_lead": lead,
            "area_levels": area_levels, "summary": summary, "has_python": False}


def _html_only(i, lead=False, level="Intermediate", points="Advanced"):
    return _member(i, {"html_css": level}, lead=lead, points=points)


def _js(i, lead=False, level="Intermediate"):
    return _member(i, {"html_css": level, "javascript": level, "tailwind": level, "css_frameworks": level},
                   lead=lead, summary="HTML, CSS, Tailwind, JavaScript")


def _generated(pages):
    return {"entities": {"item": {"key": "str", "title": "str"}}, "pages": pages}


def _static_bp(members, pages=("bosh_sahifa", "haqida"), **spec):
    from app.services.team_project_custom import static_variant
    bp = build_custom_blueprint(_generated(list(pages)), STATIC_FAMILY, None)
    bp = apply_spec(bp, TeamProjectSpec(backend="none", **spec).model_dump(), members, {})
    return static_variant(bp, members)


def _files(task):
    return task["interface_contract"]["files"]


# ── goal 1: nobody finished JavaScript -> an HTML/CSS-only site ──────────────────────────────────────────

def test_without_a_javascript_member_the_static_blueprint_has_no_scripts():
    members = [_html_only(0, lead=True), _html_only(1)]
    bp = _static_bp(members, css="none")
    files = [f for g in bp["files"].values() for f in g]
    assert bp["html_only"] is True
    assert not any(f.endswith(_JS_EXT) for f in files)
    assert "frontend/haqida.html" in files and "frontend/index.html" in files


def test_with_a_javascript_member_the_scripts_stay():
    members = [_js(0, lead=True), _html_only(1)]
    bp = _static_bp(members, css="none")
    assert not bp.get("html_only")
    assert "frontend/js/bosh_sahifa.js" in bp["files"]["frontend"]


def test_the_variant_follows_the_current_team_both_ways():
    """A stored contract is reused on regenerate: the variant is rebuilt from the page list each time."""
    from app.services.team_project_custom import static_variant
    html_team = [_html_only(0, lead=True), _html_only(1)]
    js_team = [_js(0, lead=True), _html_only(1)]
    html_bp = _static_bp(html_team, css="none")
    back = static_variant(json.loads(json.dumps(html_bp)), js_team)
    assert "frontend/js/bosh_sahifa.js" in back["files"]["frontend"] and not back.get("html_only")
    assert static_variant(html_bp, html_team) == html_bp


def test_team27_two_html_only_members_get_a_valid_deterministic_split():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import _validate_blueprint_rules
    members = [_html_only(0, lead=True), _html_only(1)]
    bp = _static_bp(members, css="none")
    tasks = assign_blueprint(bp, members)
    assert len(tasks) == 2
    assert "frontend/index.html" in _files(tasks[0]) and "frontend/css/styles.css" in _files(tasks[0])
    for t in tasks:
        assert t["interface_contract"]["skill_area"] == "html_css"
        assert t["required_level"] == "Intermediate"            # their html_css level, not the points level
        assert not any(f.endswith(_JS_EXT) for f in _files(t))
        assert 2 <= t["estimated_hours"] <= 14
    assert _validate_blueprint_rules(tasks, members, bp) == []


def test_team28_five_beginner_html_members_all_get_a_page():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import _validate_blueprint_rules
    members = [_html_only(i, lead=(i == 0), level="Beginner", points="Beginner") for i in range(5)]
    bp = _static_bp(members, pages=("bosh_sahifa", "haqida", "xizmatlar", "galereya", "aloqa"), css="none")
    tasks = assign_blueprint(bp, members)
    assert len(tasks) == 5 and all(_files(t) for t in tasks)
    for t in tasks:
        assert t["required_level"] == "Beginner" and t["interface_contract"]["skill_area"] == "html_css"
        assert not any(f.endswith(_JS_EXT) for f in _files(t))
    assert _validate_blueprint_rules(tasks, members, bp) == []


def test_html_only_sass_pages_get_partials_and_tailwind_pages_none():
    sass = _static_bp([_html_only(0, lead=True), _html_only(1)], css="css_sass")
    assert any(f.startswith("frontend/scss/_") for f in sass["files"]["frontend"])
    assert not any(f.startswith("frontend/css/") and f != "frontend/css/styles.css" for f in sass["files"]["frontend"])
    tw = _static_bp([_html_only(0, lead=True), _html_only(1)], pages=("a_page", "b_page", "c_page"),
                    css="css_tailwind")
    assert not any(f.startswith(("frontend/scss/", "frontend/css/")) for f in tw["files"]["frontend"])


def test_the_text_prompt_for_an_html_only_site_forbids_javascript():
    from app.services.team_project_assignment import assign_blueprint, build_text_prompt
    from app.services.team_project_constants import TECH_STACKS_BY_KEY
    members = [_html_only(0, lead=True), _html_only(1)]
    bp = _static_bp(members, css="none")
    prompt = build_text_prompt("Sayt", TECH_STACKS_BY_KEY["static"], members, bp, assign_blueprint(bp, members))
    assert "JavaScript YO'Q" in prompt and "id/class" in prompt
    assert "header" in prompt.lower() and "footer" in prompt.lower()
    assert "frontend/js/app.js" not in prompt


# ── goal 2: JavaScript work only for members who finished a JavaScript course ──────────────────────────

def test_team24_mixed_static_team_gives_every_script_to_the_javascript_member():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import _validate_blueprint_rules
    members = [_html_only(0, lead=True), _js(1)]                # the HTML/CSS-only member is the lead
    bp = _static_bp(members, pages=("bosh_sahifa", "qidiruv", "saqlanganlar"), css="css_tailwind")
    tasks = assign_blueprint(bp, members)
    assert not any(f.endswith(".js") for f in _files(tasks[0]))
    assert tasks[0]["interface_contract"]["skill_area"] == "html_css"
    assert {f for f in bp["files"]["frontend"] if f.endswith(".js")} <= set(_files(tasks[1]))
    assert tasks[1]["interface_contract"]["skill_area"] == "javascript"
    assert _validate_blueprint_rules(tasks, members, bp) == []


def _text_task(index, title, description, criteria):
    return {"index": index, "title": title, "title_ru": f"RU {title}", "description": description,
            "description_ru": "Подробное описание задачи для участника команды",
            "acceptance_criteria": criteria, "acceptance_criteria_ru": [f"Критерий {n}" for n in range(len(criteria))]}


def test_validator_rejects_javascript_work_in_the_text_of_an_html_only_task():
    """Team 24/25: the split was right but the text gave the HTML/CSS-only member fetch / localStorage / Jest."""
    from app.services.team_project_assignment import assign_blueprint, merge_texts
    from app.services.team_project_planner import validate_plan
    members = [_html_only(0, lead=True), _js(1)]
    bp = _static_bp(members, pages=("bosh_sahifa", "qidiruv"), css="none")
    skeleton = assign_blueprint(bp, members)
    bad = merge_texts(skeleton, {"tasks": [
        _text_task(0, "Qidiruv", "Kitoblar API'dan olinib fetch bilan ko'rsatiladi, natija localStorage'da saqlanadi",
                   ["Qidiruv ishlaydi", "Jest + supertest testlari o'tadi"]),
        _text_task(1, "Skriptlar", "Sahifalarning JavaScript mantig'i: qidiruv va saqlash funksiyalari",
                   ["Qidiruv natija beradi", "Saqlash ishlaydi"]),
    ]})
    errors = validate_plan(bad, members, require_level_match=True, blueprint=bp)
    assert any("Task 0" in e and "JavaScript" in e for e in errors), errors
    assert not any("Task 1" in e and "JavaScript" in e for e in errors)
    good = merge_texts(skeleton, {"tasks": [
        _text_task(0, "Bosh sahifa", "Bosh sahifaning HTML tuzilmasi, header va footer, qidiruv formasi uchun id/class",
                   ["Header barcha sahifalarda bir xil", "Forma maydonlarida id bor"]),
        _text_task(1, "Skriptlar", "Sahifalarning JavaScript mantig'i: qidiruv va saqlash funksiyalari",
                   ["Qidiruv natija beradi", "Saqlash ishlaydi"]),
    ]})
    assert validate_plan(good, members, require_level_match=True, blueprint=bp) == []


def test_team25_express_markup_member_with_api_and_jest_text_is_rejected():
    from app.services.team_project_planner import validate_plan
    members = [_member(0, {"node": "Advanced", "javascript": "Advanced", "html_css": "Advanced"}, lead=True,
                       summary="Node.js, Express, JavaScript"),
               _member(1, {"html_css": "Intermediate", "sass": "Intermediate"}, points="Advanced", summary="HTML, SASS")]
    task = {"assign_to_member_index": 1, "title": "Ro'yxat sahifasi", "title_ru": "Страница списка",
            "description": "Ma'lumotlar API'dan olinib ro'yxatga chiqariladi, validatsiya frontendda bo'ladi",
            "description_ru": "Данные загружаются из API и выводятся списком, валидация на фронтенде",
            "required_level": "Intermediate",
            "interface_contract": {"files": ["frontend/list.html"], "produces": [], "consumes": [], "skill_area": "html_css"},
            "acceptance_criteria": ["Ro'yxat chiqadi", "Jest + supertest testlari o'tadi"],
            "acceptance_criteria_ru": ["Список выводится", "Тесты Jest + supertest проходят"],
            "depends_on": [], "estimated_hours": 4}
    lead_task = {**task, "assign_to_member_index": 0, "title": "Server", "title_ru": "Сервер", "required_level": "Advanced",
                 "description": "Express server va barcha endpointlar, ma'lumotlar bazasi bilan ishlash",
                 "description_ru": "Сервер Express и все эндпоинты, работа с базой данных",
                 "interface_contract": {"files": ["backend/server.js"], "produces": [], "consumes": [], "skill_area": "node"},
                 "acceptance_criteria": ["Server ishga tushadi", "Endpointlar javob beradi"],
                 "acceptance_criteria_ru": ["Сервер запускается", "Эндпоинты отвечают"]}
    errors = validate_plan({"tasks": [lead_task, task]}, members, require_level_match=True)
    assert any("Task 1" in e and "JavaScript" in e for e in errors), errors
    assert not any("Task 0" in e and "JavaScript" in e for e in errors)


def test_markup_text_that_only_prepares_hooks_for_javascript_is_fine():
    from app.services.team_project_planner import _javascript_work
    assert not _javascript_work({"title": "Forma", "description": "JavaScript ulanishi uchun tugmalarga id/class qo'ying",
                                 "acceptance_criteria": ["Har bir tugmada id bor", "HTML5 required atributi bor"]})
    assert _javascript_work({"title": "x", "description": "Natijani localStorage'da saqlang", "acceptance_criteria": []})
    assert _javascript_work({"title": "x", "description": "y", "acceptance_criteria": [],
                             "interface_contract": {"files": ["frontend/js/app.js"]}})


# ── goal 3: the level the validator checks is the level the prompt asks for ───────────────────────────────

def test_level_without_skill_area_is_read_from_the_files_not_the_points_level():
    from app.services.team_project_planner import _member_level_for
    html_member = _html_only(0, level="Intermediate", points="Beginner")
    assert _member_level_for(html_member, {"interface_contract": {"files": ["frontend/about.html"]}}) == "Intermediate"
    rich_points = _html_only(1, level="Intermediate", points="Advanced")
    # an HTML/CSS-only member is a Beginner for JavaScript code, however many points they have
    assert _member_level_for(rich_points, {"interface_contract": {"files": ["src/components/Search.js"]}}) == "Beginner"
    # no per-area levels (manual plans): the points level as before
    assert _member_level_for({"level": "Advanced"}, {"interface_contract": {"files": ["a.js"]}}) == "Advanced"


def test_team24_free_form_advanced_js_task_for_html_only_member_is_rejected():
    from app.services.team_project_planner import validate_plan
    members = [_js(0, lead=True, level="Advanced"), _html_only(1, level="Intermediate", points="Advanced")]

    def task(i, files):
        return {"assign_to_member_index": i, "title": f"Komponent {i}", "title_ru": f"Компонент {i}",
                "description": "Komponentning HTML tuzilmasi va stillari, aniq qadamlar bilan",
                "description_ru": "HTML-структура и стили компонента, с чёткими шагами",
                "required_level": "Advanced", "interface_contract": {"files": files, "produces": [], "consumes": []},
                "acceptance_criteria": ["Komponent ko'rinadi", "Stil to'g'ri"],
                "acceptance_criteria_ru": ["Компонент виден", "Стиль правильный"], "depends_on": [], "estimated_hours": 20}
    errors = validate_plan({"tasks": [task(0, ["src/components/Header.js"]), task(1, ["src/components/Search.js"])]},
                           members, require_level_match=True)
    assert any("Task 1" in e and "exceeds" in e for e in errors), errors
    assert any("Task 1" in e and "JavaScript" in e for e in errors), errors


# ── end to end through generate_plan_for_team ───────────────────────────────────────────────────────────

def _skills_by(levels_by_index, ids):
    async def _skills(db, student_ids):
        from app.services.team_project_constants import LEVEL_AREAS
        from app.services.team_project_skills import AreaSkill
        out = {}
        for sid in student_ids:
            levels = levels_by_index[ids.index(sid)]
            out[sid] = {a: AreaSkill(levels.get(a, "Beginner"), 1.0 if a in levels else 0.0) for a in LEVEL_AREAS}
        return out
    return _skills


def _good_texts(n):
    tasks = [_text_task(i, f"Sahifa {i}", "Sahifaning HTML tuzilmasi va stillari, sarlavha va bo'limlar bilan",
                        ["Sahifa brauzerda ochiladi", "Barcha havolalar ishlaydi"]) for i in range(n)]
    return {"project_title": "AI nomi", "project_description": "AI tavsifi", "tasks": tasks}


async def _make_team(async_client, db_session, prefix, n, **spec):
    headers, gid, ids, _t = await _setup(async_client, db_session, prefix, n=n)
    with _no_spawn():
        res = await async_client.post(BASE, json=_spec_body(gid, ids, backend="none", **spec), headers=headers)
    assert res.status_code == 201, res.text
    team = (await db_session.execute(select(TeamProjectTeam).where(
        TeamProjectTeam.team_project_id == res.json()["id"]))).scalar_one()
    return team, ids


async def _tasks_and_events(db_session, team):
    await db_session.refresh(team)
    tasks = (await db_session.execute(select(TeamProjectTask).where(
        TeamProjectTask.team_id == team.id).order_by(TeamProjectTask.order))).scalars().all()
    events = (await db_session.execute(select(TeamProjectEvent).where(
        TeamProjectEvent.team_id == team.id))).scalars().all()
    return tasks, [e.event_type for e in events], events


async def test_team27_end_to_end_two_html_only_students_get_a_plan(async_client, db_session):
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _make_team(async_client, db_session, "st27", 2, frontend="vanilla", css="none")
    calls = []

    async def _ai(prompt, max_tokens, validator=None):
        calls.append(prompt)
        parsed = _generated(["bosh_sahifa", "haqida"]) if len(calls) == 1 else _good_texts(2)
        return json.dumps(parsed), parsed, "groq", []

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels",
                  new=_skills_by([{"html_css": "Intermediate"}] * 2, ids)):
        await generate_plan_for_team(db_session, team.id)

    tasks, types, _ = await _tasks_and_events(db_session, team)
    assert team.status == TeamStatus.working, types
    assert len(tasks) == 2 and "plan_generated" in types
    for t in tasks:
        c = json.loads(t.interface_contract_json)
        assert c["skill_area"] == "html_css" and t.required_level == "Intermediate"
        assert not any(f.endswith(_JS_EXT) for f in c["files"])
    assert "JavaScript YO'Q" in calls[1]
    assert json.loads(team.shared_contract_json)["html_only"] is True


async def test_team28_end_to_end_ai_text_keeps_failing_gives_a_deterministic_plan(async_client, db_session):
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _make_team(async_client, db_session, "st28", 5, frontend="vanilla", css="none")
    calls = []

    async def _ai(prompt, max_tokens, validator=None):
        calls.append(prompt)
        if len(calls) == 1:
            parsed = _generated(["bosh_sahifa", "haqida", "xizmatlar", "galereya", "aloqa"])
            return json.dumps(parsed), parsed, "groq", []
        raise RuntimeError("all providers failed")

    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels",
                  new=_skills_by([{"html_css": "Intermediate"}] * 5, ids)):
        await generate_plan_for_team(db_session, team.id)

    tasks, types, events = await _tasks_and_events(db_session, team)
    assert team.status == TeamStatus.working, types
    assert len(tasks) == 5 and {t.assigned_student_id for t in tasks} == set(ids)
    assert "plan_generated_fallback" in types and "plan_generation_failed" not in types
    fb = next(e for e in events if e.event_type == "plan_generated_fallback")
    assert "all providers failed" in json.loads(fb.payload_json)["error"]
    for t in tasks:
        c = json.loads(t.interface_contract_json)
        assert c["skill_area"] == "html_css" and not any(f.endswith(_JS_EXT) for f in c["files"])
        assert len(t.description) >= 20 and len(t.description_ru) >= 20 and t.title_ru != t.title
        assert len(json.loads(t.acceptance_criteria_json)) >= 2
        assert len(json.loads(t.acceptance_criteria_ru_json)) == len(json.loads(t.acceptance_criteria_json))


async def test_team24_end_to_end_contract_ai_down_still_plans_on_the_blueprint(async_client, db_session):
    """The contract call itself failing used to leave the team without a blueprint -> free-form planning with
    `src/components/*.js` files, no skill_area and JavaScript for the HTML/CSS-only student."""
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _make_team(async_client, db_session, "st24", 2, frontend="vanilla", css="css_tailwind")
    calls = []

    async def _ai(prompt, max_tokens, validator=None):
        calls.append(prompt)
        if len(calls) <= 1:
            raise RuntimeError("contract AI down")
        parsed = _good_texts(2)
        return json.dumps(parsed), parsed, "groq", []

    levels = [{"html_css": "Advanced", "javascript": "Advanced", "tailwind": "Advanced", "css_frameworks": "Advanced"},
              {"html_css": "Intermediate"}]
    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_skills_by(levels, ids)):
        await generate_plan_for_team(db_session, team.id)

    tasks, types, _ = await _tasks_and_events(db_session, team)
    assert team.status == TeamStatus.working, types
    contract = json.loads(team.shared_contract_json)
    assert contract["kind"] == "static" and contract["css_framework"]["tag"] == "css_tailwind"
    allowed = {f for g in contract["files"].values() for f in g}
    by_student = {t.assigned_student_id: t for t in tasks}
    js_task, html_task = by_student[ids[0]], by_student[ids[1]]
    html_c = json.loads(html_task.interface_contract_json)
    js_c = json.loads(js_task.interface_contract_json)
    assert html_c["skill_area"] == "html_css" and html_task.required_level == "Intermediate"
    assert not any(f.endswith(".js") for f in html_c["files"])
    # Advanced by course, but a fresh student's points level is below Advanced: a static project caps it (team 30)
    assert js_c["skill_area"] == "javascript" and js_task.required_level == "Intermediate"
    assert all(f in allowed or f.startswith("frontend/tests/") for c in (html_c, js_c) for f in c["files"])
    assert all(6 <= t.estimated_hours <= 20 for t in tasks)      # the static band (team 30)
    assert "Tailwind" in " ".join(json.loads(html_task.acceptance_criteria_json))
