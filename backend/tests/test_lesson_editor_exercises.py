"""The teacher lesson editor needs the full exercise rows (answer keys included) and must only
change exercises that belong to the lesson in the URL. See the lesson editor save audit
(2026-12-08): a no-op save used to wipe answer keys, and PUT/DELETE never checked the lesson."""
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.db.database import AsyncSessionLocal
from app.models.exercise import Exercise
from app.models.user import Student
from tests import _vocab_helpers as H

pytestmark = pytest.mark.real_lesson_editor


@pytest_asyncio.fixture(autouse=True)
async def _cleanup():
    yield
    await H.cleanup()


async def _make_exercise(lesson_id: int, **fields) -> int:
    data = dict(title="Savol", description="Teg?", exercise_type="multiple_choice",
                options='["div","span"]', correct_answers="div", explanation="div blok",
                expected_answer=None, correct_order=None, order=0)
    data.update(fields)
    async with AsyncSessionLocal() as db:
        ex = Exercise(lesson_id=lesson_id, **data)
        db.add(ex)
        await db.commit()
        return ex.id


async def _get_exercise(ex_id: int):
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(Exercise).where(Exercise.id == ex_id))).scalar_one_or_none()


@pytest_asyncio.fixture
async def setup(monkeypatch):
    editor = await H.make_user(teacher=True)
    other = await H.make_user(teacher=True)
    student = await H.make_user()
    async with AsyncSessionLocal() as db:
        name = (await db.execute(select(Student.username).where(Student.id == editor))).scalar_one()
    monkeypatch.setattr(settings, "LESSON_EDITOR_USERNAMES", name)
    cid, (lid, lid2) = await H.make_course(editor, lessons=2)
    ex = await _make_exercise(lid)
    ex2 = await _make_exercise(lid2, title="Boshqa dars")
    return dict(editor=editor, other=other, student=student, cid=cid, lid=lid, lid2=lid2, ex=ex, ex2=ex2)


async def test_editor_gets_answer_keys(async_client, setup):
    s = setup
    res = await async_client.get(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/editor",
                                 headers=H.h(s["editor"]))
    assert res.status_code == 200, res.text
    rows = res.json()
    assert [r["id"] for r in rows] == [s["ex"]]
    assert rows[0]["correct_answers"] == "div"
    assert rows[0]["explanation"] == "div blok"
    assert "correct_order" in rows[0] and "expected_answer" in rows[0]


@pytest.mark.parametrize("who", ["other", "student"])
async def test_answer_keys_hidden_from_everyone_else(async_client, setup, who):
    s = setup
    res = await async_client.get(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/editor",
                                 headers=H.h(s[who]))
    assert res.status_code == 403, res.text


async def test_editor_endpoint_checks_course(async_client, setup):
    s = setup
    res = await async_client.get(f"/api/v1/courses/999999/lessons/{s['lid']}/exercises/editor",
                                 headers=H.h(s["editor"]))
    assert res.status_code == 404, res.text


async def test_public_list_still_hides_answer_keys(async_client, setup):
    s = setup
    res = await async_client.get(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises")
    assert res.status_code == 200
    assert "correct_answers" not in res.json()[0]


async def test_partial_update_keeps_answer_keys(async_client, setup):
    s = setup
    res = await async_client.put(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/{s['ex']}",
                                 json={"hint": "yangi"}, headers=H.h(s["editor"]))
    assert res.status_code == 200, res.text
    ex = await _get_exercise(s["ex"])
    assert (ex.hint, ex.correct_answers, ex.explanation) == ("yangi", "div", "div blok")


async def test_update_refuses_exercise_of_another_lesson(async_client, setup):
    s = setup
    res = await async_client.put(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/{s['ex2']}",
                                 json={"title": "Buzildi"}, headers=H.h(s["editor"]))
    assert res.status_code == 404, res.text
    assert (await _get_exercise(s["ex2"])).title == "Boshqa dars"


async def test_delete_refuses_exercise_of_another_lesson(async_client, setup):
    s = setup
    res = await async_client.delete(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/{s['ex2']}",
                                    headers=H.h(s["editor"]))
    assert res.status_code == 404, res.text
    assert await _get_exercise(s["ex2"]) is not None


async def test_delete_own_exercise(async_client, setup):
    s = setup
    res = await async_client.delete(f"/api/v1/courses/{s['cid']}/lessons/{s['lid']}/exercises/{s['ex']}",
                                    headers=H.h(s["editor"]))
    assert res.status_code == 200, res.text
    assert await _get_exercise(s["ex"]) is None
