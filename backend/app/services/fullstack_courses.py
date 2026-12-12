"""«Kerakli kurslar» on the Full Stack roadmap: for each certificate technology, how much of its course
the student finished, whether they have a verified project, and the resulting level.

Numbers come straight from build_skill_levels (same ratio, same level rule) — nothing is recomputed."""
import math

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.team_project_skills import build_skill_levels, verified_project_students

# (area key in LEVEL_AREAS, label shown on the roadmap)
REQUIRED_COURSE_AREAS = (
    ("fastapi", "FastAPI"),
    ("django", "Django"),
    ("flask", "Flask"),
    ("node", "Node/Express"),
    ("react", "React"),
    ("typescript", "TypeScript"),
    ("tailwind", "Tailwind"),
    ("bootstrap", "Bootstrap"),
    ("sass", "SASS"),
)


async def required_courses(db: AsyncSession, student_id: int) -> list[dict]:
    skills = (await build_skill_levels(db, [student_id]))[student_id]
    has_project = student_id in await verified_project_students(db, [student_id])
    out = []
    for area, label in REQUIRED_COURSE_AREAS:
        skill = skills[area]
        out.append({
            # floor, never rounded up to 80; round(…, 6) first because 0.29 * 100 == 28.999…
            "area": area, "label": label, "percent": math.floor(round(skill.ratio * 100, 6)),
            "has_project": has_project, "level": skill.level, "advanced": skill.level == "Advanced",
        })
    return out
