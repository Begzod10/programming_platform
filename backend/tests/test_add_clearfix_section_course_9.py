"""scripts/add_clearfix_section_course_9.py: the HTML CSS "before-after" lesson explains clearfix (UZ + RU)
and its project requirement asks for a clearfix that actually works (display: block)."""
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.db.database import AsyncSessionLocal
from app.models.course import Course
from app.models.lesson import Lesson
from app.models.translation_cache import TranslationCache
from app.models.user import Student, UserRole
from app.services import translation_store as ts
from scripts import add_clearfix_section_course_9 as m

UZ = "<p>intro</p>\n\n<h3>🐛 Ataylab xato</h3><p>bug</p>"
RU = "<p>вступление</p>\n\n<h3>🐛 Намеренная ошибка</h3><p>баг</p>"
REQ = "• Kartochka\n• Clearfix pattern .clearfix::after { content: ''; clear: both; }\n• x"
REQ_RU = REQ.replace("Kartochka", "Карточка")


def _sections(html, req):
    return json.dumps([
        {"id": "t9", "type": "text", "label": "Текст", "html": html},
        {"id": "c9", "type": "code", "label": "Код", "code": "x"},
        {"id": "p9", "type": "project", "label": "Loyiha", "requirements": req},
    ], ensure_ascii=False)


async def _make(async_client, *, title="10-dars before-after", ru=True):
    uid = uuid.uuid4().hex[:8]
    reg = await async_client.post("/api/v1/auth/register", json={
        "username": f"cf_{uid}", "email": f"cf_{uid}@example.com", "password": "securepass123"})
    tid = reg.json()["user"]["id"]
    async with AsyncSessionLocal() as db:
        (await db.execute(select(Student).where(Student.id == tid))).scalar_one().role = UserRole.teacher
        c = Course(title="HTML CSS", description="d", instructor_id=tid, difficulty_level="Beginner",
                   duration_weeks=1, max_points=10, is_active=True, is_published=True)
        db.add(c)
        await db.flush()
        lesson = Lesson(course_id=c.id, title=title, order=9, text_content=UZ, sections_json=_sections(UZ, REQ),
                        task_requirements=REQ, is_active=True, is_published=True)
        db.add(lesson)
        await db.flush()
        if ru:
            for f, t in [("text_content", RU), ("sections_json", _sections(RU, REQ)),
                         ("task_requirements", REQ_RU)]:
                db.add(TranslationCache(entity_type="lesson", entity_id=lesson.id, lang="ru", field_name=f,
                                        source_text_hash="old", translated_text=t, provider="x"))
        await db.commit()
        return c.id, lesson.id, {"Authorization": f"Bearer {create_access_token(subject=tid)}"}


async def _run(cid, lid, dry_run):
    async with AsyncSessionLocal() as db:
        return await m.run(db, dry_run, lesson_id=lid, course_id=cid)


async def _state(lid):
    async with AsyncSessionLocal() as db:
        lesson = (await db.execute(select(Lesson).where(Lesson.id == lid))).scalar_one()
        rows = (await db.execute(select(TranslationCache).where(
            TranslationCache.entity_type == "lesson", TranslationCache.entity_id == lid))).scalars().all()
        return lesson, {r.field_name: r for r in rows}


async def test_dry_run_writes_nothing(async_client):
    cid, lid, _ = await _make(async_client)
    log = await _run(cid, lid, dry_run=True)
    assert "DRY RUN: nothing written" in log
    lesson, rows = await _state(lid)
    assert lesson.text_content == UZ and lesson.task_requirements == REQ and lesson.sections_json == _sections(UZ, REQ)
    assert all(r.source_text_hash == "old" for r in rows.values())


async def test_adds_block_before_the_bug_block_and_fixes_requirement_uz_and_ru(async_client):
    cid, lid, _ = await _make(async_client)
    await _run(cid, lid, dry_run=False)
    lesson, rows = await _state(lid)

    t = lesson.text_content
    assert t.count(m.MARKER) == 1 and t.index(m.MARKER) < t.index("Ataylab xato")
    sec = json.loads(lesson.sections_json)
    assert sec[0]["html"].count(m.MARKER) == 1 and sec[0]["html"].index(m.MARKER) < sec[0]["html"].index("Ataylab")
    assert sec[0]["id"] == "t9"  # the section keeps its id (student progress / table of contents)
    assert m.NEW_REQ_SNIPPET in lesson.task_requirements and m.OLD_REQ_SNIPPET not in lesson.task_requirements
    assert m.NEW_REQ_SNIPPET in sec[2]["requirements"]

    ru_t = rows["text_content"].translated_text
    assert "Что такое clearfix" in ru_t and ru_t.index(m.MARKER) < ru_t.index("Намеренная")
    ru_sec = json.loads(rows["sections_json"].translated_text)
    assert "Что такое clearfix" in ru_sec[0]["html"] and ru_sec[0]["id"] == "t9"
    assert m.NEW_REQ_SNIPPET in ru_sec[2]["requirements"]
    assert m.NEW_REQ_SNIPPET in rows["task_requirements"].translated_text
    assert "Карточка" in rows["task_requirements"].translated_text

    from app.services.translation_service import _hash_source
    for field in ("text_content", "sections_json", "task_requirements"):
        assert rows[field].source_text_hash == _hash_source(getattr(lesson, field))


async def test_second_run_changes_nothing(async_client):
    cid, lid, _ = await _make(async_client)
    await _run(cid, lid, dry_run=False)
    before, before_rows = await _state(lid)
    log = await _run(cid, lid, dry_run=False)
    after, after_rows = await _state(lid)
    assert (after.text_content, after.sections_json, after.task_requirements) == \
        (before.text_content, before.sections_json, before.task_requirements)
    assert {f: r.translated_text for f, r in after_rows.items()} == \
        {f: r.translated_text for f, r in before_rows.items()}
    assert sum("nothing to change" in line for line in log) == 3


async def test_without_bug_block_appends_at_the_end(async_client):
    cid, lid, _ = await _make(async_client, ru=False)
    async with AsyncSessionLocal() as db:
        lesson = (await db.execute(select(Lesson).where(Lesson.id == lid))).scalar_one()
        lesson.text_content = "<p>only</p>"
        lesson.sections_json = _sections("<p>only</p>", REQ)
        await db.commit()
    log = await _run(cid, lid, dry_run=False)
    lesson, rows = await _state(lid)
    assert lesson.text_content.startswith("<p>only</p>") and lesson.text_content.rstrip().endswith("</p>")
    assert m.MARKER in lesson.text_content and m.MARKER in json.loads(lesson.sections_json)[0]["html"]
    assert rows == {} and any("no cached translation" in line for line in log)


async def test_refuses_a_wrong_lesson(async_client):
    cid, lid, _ = await _make(async_client, title="9-dars position")
    with pytest.raises(SystemExit):
        await _run(cid, lid, dry_run=False)
    lesson, _ = await _state(lid)
    assert lesson.text_content == UZ


async def test_api_serves_the_block_in_uz_and_ru(async_client):
    cid, lid, h = await _make(async_client)
    await _run(cid, lid, dry_run=False)
    async with AsyncSessionLocal() as db:
        await ts.load(db)  # what POST /translations/reload or a restart does on prod
    uz = (await async_client.get(f"/api/v1/courses/{cid}/lessons/{lid}", headers=h)).json()
    ru = (await async_client.get(f"/api/v1/courses/{cid}/lessons/{lid}?lang=ru", headers=h)).json()
    assert "Clearfix nima?" in json.loads(uz["sections_json"])[0]["html"]
    assert "Что такое clearfix" in json.loads(ru["sections_json"])[0]["html"]
    assert m.NEW_REQ_SNIPPET in ru["task_requirements"] and "Карточка" in ru["task_requirements"]


def test_code_blocks_escape_tags_and_css_has_all_three_lines():
    for block in (m.CLEARFIX_HTML_UZ, m.CLEARFIX_HTML_RU):
        pre = block[block.index("<pre>"):block.rindex("</pre>")]
        assert "<div" not in pre and "&lt;div" in pre
        assert 'content: "";' in pre and "display: block;" in pre and "clear: both;" in pre


def test_block_goes_before_any_bug_h3_whatever_its_wording():
    # prod RU sections_json says "Специальная ошибка", RU text_content says "Намеренная ошибка"
    for html in ("<p>a</p><h3>⚠️ Правило</h3><p>b</p><h3>🐛 Специальная ошибка</h3><p>c</p>",
                 "<p>a</p><h3>🐛 Намеренная ошибка</h3><p>c</p>",
                 "<p>a</p><h3 class='x'>🐛 Ataylab xato</h3><p>c</p>"):
        out = m.insert_block(html, m.CLEARFIX_HTML_RU, m.BUG_MARKER_RU)
        assert out.index(m.MARKER) < out.index("🐛") and out.index("<p>a</p>") < out.index(m.MARKER)
    tree = json.dumps([{"id": "t9", "type": "text", "html": "<p>a</p><h3>🐛 Специальная ошибка</h3>"},
                       {"id": "t9triangle", "type": "text", "html": "<p>tri</p>"}], ensure_ascii=False)
    out = json.loads(m.fix_sections(tree, m.CLEARFIX_HTML_RU, m.BUG_MARKER_RU))
    assert m.MARKER in out[0]["html"] and m.MARKER not in out[1]["html"]


def test_a_bug_emoji_outside_an_h3_does_not_move_the_block():
    html = "<p>🐛 inline</p><p>x</p>"
    assert m.insert_block(html, "B", m.BUG_MARKER_UZ) == html + "\n\nB"


async def test_requirement_already_fixed_by_hand_is_left_alone(async_client):
    cid, lid, _ = await _make(async_client, ru=False)
    prod_req = "• Clearfix: .clearfix::after { content: ''; clear: both; display: block; }"
    async with AsyncSessionLocal() as db:
        (await db.execute(select(Lesson).where(Lesson.id == lid))).scalar_one().task_requirements = prod_req
        await db.commit()
    log = await _run(cid, lid, dry_run=False)
    lesson, _ = await _state(lid)
    assert lesson.task_requirements == prod_req
    assert any("already has display: block" in line for line in log)
    assert not any("NOT found" in line for line in log)
