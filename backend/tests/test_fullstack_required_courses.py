"""PR 4, Task 4.1: «Kerakli kurslar» — course %, verified project and level per certificate technology."""
from app.models.lesson import LessonCompletion
from app.models.project import Project
from app.services.fullstack_courses import REQUIRED_COURSE_AREAS, required_courses
from app.services.team_project_constants import LEVEL_AREAS
from tests.fullstack_helpers import make_team
from tests.test_fullstack_certificate_defense import BASE, _user
from tests.test_team_project_skills import _course

AREAS = ["fastapi", "django", "flask", "node", "react", "typescript", "tailwind", "bootstrap", "sass"]


def _by_area(rows):
    return {r["area"]: r for r in rows}


async def _done(db, sid, lessons):
    for lesson in lessons:
        db.add(LessonCompletion(student_id=sid, lesson_id=lesson.id))


def test_areas_and_labels_are_real_level_areas():
    assert [a for a, _ in REQUIRED_COURSE_AREAS] == AREAS
    assert dict(REQUIRED_COURSE_AREAS)["node"] == "Node/Express"
    assert set(AREAS) <= set(LEVEL_AREAS)


async def test_course_80_with_a_project_is_advanced_90_without_is_intermediate(async_client, db_session):
    a, _ = await _user(async_client, "rca", db_session)
    b, _ = await _user(async_client, "rcb", db_session)
    _fa, fa_lessons = await _course(db_session, "FastAPI Asoslari", 5, a)
    _dj, dj_lessons = await _course(db_session, "Python: Django Asoslari", 10, a)
    await _done(db_session, a, fa_lessons[:4])          # 4/5 = 80%
    await _done(db_session, b, dj_lessons[:9])          # 9/10 = 90%
    db_session.add(Project(student_id=a, title="p", description="d", difficulty_level="Beginner",
                           status="Approved", points_earned=80))
    await db_session.commit()

    ra = _by_area(await required_courses(db_session, a))
    assert list(ra) == AREAS
    assert ra["fastapi"] == {"area": "fastapi", "label": "FastAPI", "percent": 80, "has_project": True,
                             "level": "Advanced", "advanced": True}
    assert ra["react"]["percent"] == 0 and ra["react"]["level"] == "Beginner" and ra["react"]["has_project"] is True

    rb = _by_area(await required_courses(db_session, b))
    assert rb["django"]["percent"] == 90
    assert rb["django"]["has_project"] is False
    assert rb["django"]["level"] == "Intermediate" and rb["django"]["advanced"] is False


async def test_roadmap_and_teacher_drawer_carry_required_courses(async_client, db_session):
    a, h = await _user(async_client, "rcr", db_session)
    tid, th = await _user(async_client, "rct", db_session, role="teacher")
    await make_team(db_session, teacher_id=tid, students=[a], lead_id=a, tasks=[])
    me = (await async_client.get(f"{BASE}/me", headers=h)).json()
    assert [r["area"] for r in me["required_courses"]] == AREAS
    drawer = (await async_client.get(f"{BASE}/teacher/students/{a}", headers=th)).json()
    assert [r["area"] for r in drawer["required_courses"]] == AREAS


async def test_percent_is_floored_so_79_6_is_not_shown_as_80(async_client, db_session):
    a, _ = await _user(async_client, "rcf", db_session)
    _r, lessons = await _course(db_session, "React Asoslari", 49, a)
    await _done(db_session, a, lessons[:39])            # 39/49 = 79.6%
    db_session.add(Project(student_id=a, title="p", description="d", difficulty_level="Beginner",
                           status="Approved", points_earned=80))
    await db_session.commit()
    react = _by_area(await required_courses(db_session, a))["react"]
    assert react["percent"] == 79 and react["level"] == "Intermediate" and react["advanced"] is False


async def test_percent_floor_survives_float_error(async_client, db_session):
    a, _ = await _user(async_client, "rcg", db_session)
    _t, lessons = await _course(db_session, "TypeScript Asoslari", 100, a)
    await _done(db_session, a, lessons[:29])            # 0.29 * 100 == 28.999… in floats
    await db_session.commit()
    assert _by_area(await required_courses(db_session, a))["typescript"]["percent"] == 29
