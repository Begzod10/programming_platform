"""A frontend-only ("Backend yo'q") team project gets every page the teacher listed — modeled on prod team 30
«Avtosalon sayti» (2026-12-18, fixed by hand): static stack, plain CSS, three HTML/CSS-only members (Otabek
Advanced lead, Islombek Advanced, Murodjon Intermediate). The description listed five pages; the plan built
index + "haqida" + "xizmatlar" (the code's fallback pages), put css/bosh_sahifa.css and css/xizmatlar.css into the
"haqida" task, gave Murodjon an Advanced task and 3-4 hour tasks.

The AI is always mocked here."""
import json
from unittest.mock import patch

from app.services.team_project_custom import STATIC_FAMILY, apply_spec, build_custom_blueprint, static_variant
from app.services.team_project_pages import extract_pages, with_requested_pages
from app.schemas.team_project import TeamProjectSpec

from tests.test_team_project_static_planning import (
    _JS_EXT, _html_only, _make_team, _skills_by, _tasks_and_events, _text_task,
)

AVTOSALON = """Avtosalon uchun ko'p sahifali sayt.
Sahifalar:
1. Bosh sahifa — aksiyalar va yangi mashinalar
2. Mashinalar katalogi — barcha mashinalar kartochkalari, narxi bilan
3. Mashina sahifasi — rasmlar, texnik xususiyatlar
4. Kredit va to'lov shartlari — kredit shartlari jadvali
5. Aloqa — manzil, telefon, xarita va forma
Barcha sahifalarda umumiy header va footer bo'lsin.
Sayt telefonda ham to'g'ri ko'rinsin (mobil moslashuv)."""

# The exact description of prod project 18: no bullets, no "Sahifalar:" heading, one "Name: explanation" per page.
AVTOSALON_PROD = """Avtosalon uchun ko'p sahifali sayt (faqat HTML va CSS).
Bosh sahifa: avtosalon haqida qisqacha, eng mashhur mashinalar va aksiyalar.
Mashinalar katalogi: mashinalar kartochkalar ko'rinishida (rasm, nomi, yili, narxi).
Mashina sahifasi: bitta mashinaning rasmlari, texnik xususiyatlari jadvali va narxi.
Kredit va to'lov shartlari: muddatlar va boshlang'ich to'lov jadvali.
Aloqa: manzil, ish vaqti, telefon va test-drayvga yozilish formasi (faqat ko'rinishi).
Hamma sahifalarda bir xil sarlavha va pastki qism (footer), sayt telefonda ham qulay ko'rinsin."""

PAGES = ["bosh_sahifa", "mashinalar_katalogi", "mashina", "kredit_tolov_shartlari", "aloqa"]


def _team30():
    return [_html_only(0, lead=True, level="Advanced", points="Advanced"),
            _html_only(1, level="Advanced", points="Advanced"),
            _html_only(2, level="Advanced", points="Intermediate")]   # Murodjon: html_css Advanced, points Intermediate


def _bp(members, pages=PAGES, css="none", contract_pages=("bosh_sahifa", "haqida", "xizmatlar")):
    bp = build_custom_blueprint({"entities": {"mashina": {"key": "str"}}, "pages": list(contract_pages)},
                                STATIC_FAMILY, None)
    bp = apply_spec(bp, TeamProjectSpec(backend="none", css=css).model_dump(), members, {})
    return static_variant(with_requested_pages(bp, list(pages)), members)


def _files(task):
    return task["interface_contract"]["files"]


def _prod_plan():
    """The tasks team 30 got (texts shortened)."""
    def task(i, files, level, hours, title):
        return {"assign_to_member_index": i, "title": title, "title_ru": f"RU {title}",
                "description": "Sahifa tuzilmasi va stillari, header va footer bilan, semantik teglar",
                "description_ru": "Структура и стили страницы, с header и footer, семантические теги",
                "required_level": level, "estimated_hours": hours, "depends_on": [],
                "interface_contract": {"files": files, "produces": [], "consumes": [], "skill_area": "html_css"},
                "acceptance_criteria": ["Sahifa ochiladi", "Telefonda buzilmaydi"],
                "acceptance_criteria_ru": ["Страница открывается", "Не ломается на телефоне"]}
    return {"project_title": "Avtosalon", "project_description": "Sayt", "tasks": [
        task(0, ["README.md", "frontend/index.html", "frontend/css/styles.css"], "Advanced", 4, "Asos"),
        task(1, ["frontend/xizmatlar.html", "frontend/css/haqida.css"], "Advanced", 3, "Xizmatlar"),
        task(2, ["frontend/haqida.html", "frontend/css/bosh_sahifa.css", "frontend/css/xizmatlar.css"], "Advanced", 4,
             "Haqida"),
    ]}


# ── the pages in the description ─────────────────────────────────────────────────────────────────────────

def test_the_avtosalon_description_lists_five_pages_and_no_shared_parts():
    assert extract_pages(AVTOSALON) == PAGES


def test_the_exact_prod_description_of_team30_lists_its_five_pages():
    assert extract_pages(AVTOSALON_PROD) == PAGES


def test_plain_prose_without_a_page_list_has_no_pages():
    prose = ("Avtosalon uchun sayt kerak. Saytda mashinalar, narxlar va aloqa ma'lumotlari bo'lsin.\n"
             "Dizayn: zamonaviy va sodda.\n"
             "Sayt telefonda ham qulay ko'rinsin.")
    assert extract_pages(prose) == []
    assert extract_pages("Texnologiyalar: HTML va CSS.\nMuddat: 2 hafta.") == []


def test_bullet_items_naming_a_page_count_and_shared_items_do_not():
    text = ("Talablar:\n- Mashinalar katalogi sahifasi\n- Aloqa sahifasi: forma\n- Umumiy header va footer\n"
            "- Mobil moslashuv\n- Narxlar bo'yicha saralash")
    assert extract_pages(text) == ["bosh_sahifa", "mashinalar_katalogi", "aloqa"]


def test_inline_page_list_and_russian():
    assert extract_pages("Sahifalar: bosh sahifa, katalog, aloqa.") == ["bosh_sahifa", "katalog", "aloqa"]
    assert extract_pages("Страницы:\n1. Главная\n2. Каталог машин\n3. Контакты") == \
        ["bosh_sahifa", "katalog_mashin", "kontakty"]


def test_no_listed_pages_leaves_the_contract_alone():
    assert extract_pages("Kitoblar katalogi, ijaraga olish va qaytarish") == []
    assert extract_pages("- Qidiruv\n- Saralash") == []


# ── the contract and the split ───────────────────────────────────────────────────────────────────────────

def test_requested_pages_replace_the_contract_pages():
    bp = _bp(_team30())
    files = set(bp["files"]["frontend"]) | set(bp["files"]["skeleton"])
    for stem in PAGES[1:]:
        assert f"frontend/{stem}.html" in files and f"frontend/css/{stem}.css" in files
    assert "frontend/css/bosh_sahifa.css" in files
    assert not any("haqida" in f or "xizmatlar" in f for f in files)


def test_every_page_with_its_own_css_goes_to_one_member_and_the_lead_keeps_the_home_page():
    from app.services.team_project_assignment import assign_blueprint
    from app.services.team_project_planner import validate_plan
    members = _team30()
    bp = _bp(members)
    tasks = assign_blueprint(bp, members)
    owner = {f: t["assign_to_member_index"] for t in tasks for f in _files(t)}
    for stem in PAGES[1:]:
        assert owner[f"frontend/{stem}.html"] == owner[f"frontend/css/{stem}.css"], stem
    assert {owner["frontend/index.html"], owner["frontend/css/styles.css"], owner["frontend/css/bosh_sahifa.css"],
            owner["README.md"]} == {0}
    assert all(_files(t) for t in tasks)
    for t in tasks:
        assert 6 <= t["estimated_hours"] <= 20, t
    assert tasks[2]["required_level"] == "Intermediate"
    texts = {"tasks": [_text_task(i, f"Sahifa {i}", "Sahifaning HTML tuzilmasi va stillari, sarlavha va bo'limlar bilan",
                                  ["Sahifa ochiladi", "Havolalar ishlaydi"]) for i in range(3)]}
    from app.services.team_project_assignment import merge_texts
    assert validate_plan(merge_texts(tasks, texts), members, require_level_match=True, blueprint=bp) == []


def test_sass_pages_bundle_their_partials():
    from app.services.team_project_assignment import assign_blueprint
    members = _team30()
    bp = _bp(members, css="css_sass")
    tasks = assign_blueprint(bp, members)
    owner = {f: t["assign_to_member_index"] for t in tasks for f in _files(t)}
    for stem in PAGES[1:]:
        assert owner[f"frontend/{stem}.html"] == owner[f"frontend/scss/_{stem}.scss"], stem
    assert owner["frontend/scss/_bosh_sahifa.scss"] == 0


# ── the validator rejects team 30's plan ─────────────────────────────────────────────────────────────────

def _errors_for_prod_plan():
    from app.services.team_project_planner import validate_plan
    members = _team30()
    return validate_plan(_prod_plan(), members, require_level_match=True, blueprint=_bp(members))


def test_validator_rejects_a_missing_requested_page():
    errors = _errors_for_prod_plan()
    for stem in ("mashinalar_katalogi", "mashina", "kredit_tolov_shartlari", "aloqa"):
        assert any("teacher" in e and f"'{stem}'" in e for e in errors), (stem, errors)


def test_validator_rejects_an_unrequested_page():
    errors = _errors_for_prod_plan()
    assert any("frontend/haqida.html" in e and "did not ask" in e for e in errors), errors


def test_validator_rejects_css_named_after_another_members_page():
    """A plan on the requested pages where the katalog page's css sits with the aloqa page's owner."""
    from app.services.team_project_planner import validate_plan
    members = _team30()
    bp = _bp(members)
    plan = _prod_plan()
    plan["tasks"][0]["interface_contract"]["files"] += ["frontend/css/bosh_sahifa.css"]
    plan["tasks"][1]["interface_contract"]["files"] = ["frontend/mashinalar_katalogi.html", "frontend/css/aloqa.css",
                                                       "frontend/mashina.html", "frontend/css/mashina.css"]
    plan["tasks"][2]["interface_contract"]["files"] = ["frontend/aloqa.html", "frontend/css/mashinalar_katalogi.css",
                                                       "frontend/kredit_tolov_shartlari.html",
                                                       "frontend/css/kredit_tolov_shartlari.css"]
    errors = validate_plan(plan, members, require_level_match=True, blueprint=bp)
    assert any("frontend/css/aloqa.css" in e and "page" in e for e in errors), errors
    assert any("frontend/css/mashinalar_katalogi.css" in e and "page" in e for e in errors), errors
    assert not any("frontend/css/mashina.css" in e for e in errors), errors


def test_validator_rejects_an_advanced_task_for_a_member_below_advanced():
    errors = _errors_for_prod_plan()
    assert any("Task 2" in e and "exceeds" in e for e in errors), errors


def test_validator_rejects_too_short_static_tasks():
    errors = _errors_for_prod_plan()
    assert any("Task 1" in e and "hours" in e for e in errors), errors


# ── end to end: the AI contract (or its failure) cannot drop the teacher's pages ─────────────────────────

async def _plan_team30(async_client, db_session, prefix, contract):
    from app.services.team_project_planner import generate_plan_for_team
    team, ids = await _make_team(async_client, db_session, prefix, 3, frontend="vanilla", css="none")
    from app.models.team_project import TeamProject
    tp = await db_session.get(TeamProject, team.team_project_id)
    tp.description = AVTOSALON_PROD
    await db_session.commit()
    calls = []

    async def _ai(prompt, max_tokens, validator=None):
        calls.append(prompt)
        if len(calls) == 1:
            if contract is None:
                raise RuntimeError("contract AI down")
            return json.dumps(contract), contract, "openai", []
        parsed = {"project_title": "Avtosalon", "project_description": "Avtosalon sayti", "tasks": [
            _text_task(i, f"Sahifalar {i}", "Sahifalarning HTML tuzilmasi va stillari, header va footer, bo'limlar",
                       ["Sahifa ochiladi", "Telefonda buzilmaydi"]) for i in range(3)]}
        return json.dumps(parsed), parsed, "openai", []

    levels = [{"html_css": "Advanced"}, {"html_css": "Advanced"}, {"html_css": "Advanced"}]
    with patch("app.services.team_project_planner.call_chain", new=_ai), \
            patch("app.services.team_project_skills.build_skill_levels", new=_skills_by(levels, ids)):
        await generate_plan_for_team(db_session, team.id)
    return team, ids


def _assert_team30_plan(tasks):
    assert len(tasks) == 3
    files = {f: t.assigned_student_id for t in tasks for f in json.loads(t.interface_contract_json)["files"]}
    for stem in PAGES[1:]:
        assert files[f"frontend/{stem}.html"] == files[f"frontend/css/{stem}.css"], stem
    assert not any("haqida" in f or "xizmatlar" in f for f in files)
    assert not any(f.endswith(_JS_EXT) for f in files)
    assert all(6 <= t.estimated_hours <= 20 for t in tasks)


async def test_team30_end_to_end_ai_contract_with_other_pages(async_client, db_session):
    contract = {"entities": {"mashina": {"key": "str"}}, "pages": ["bosh_sahifa", "haqida", "xizmatlar"]}
    team, ids = await _plan_team30(async_client, db_session, "st30a", contract)
    tasks, types, _ = await _tasks_and_events(db_session, team)
    assert "plan_generated" in types, types
    _assert_team30_plan(tasks)
    assert json.loads(team.shared_contract_json)["requested_pages"] == PAGES


async def test_team30_end_to_end_contract_ai_down_uses_the_teachers_pages(async_client, db_session):
    team, ids = await _plan_team30(async_client, db_session, "st30b", None)
    tasks, types, _ = await _tasks_and_events(db_session, team)
    assert "plan_generated" in types, types
    _assert_team30_plan(tasks)


def test_the_static_level_cap_does_not_touch_other_projects():
    """Murodjon's cap (course level Advanced, points Intermediate) is for static projects only: elsewhere the
    course level stands, since an Advanced task there earns Full Stack credit."""
    from app.services.team_project_planner import _member_level_for
    murodjon = _team30()[2]
    task = {"interface_contract": {"files": ["frontend/aloqa.html"], "skill_area": "html_css"}}
    assert _member_level_for(murodjon, task, static=True) == "Intermediate"
    assert _member_level_for(murodjon, task) == "Advanced"
    beginner_points = _html_only(3, level="Intermediate", points="Beginner")
    assert _member_level_for(beginner_points, task, static=True) == "Intermediate"
