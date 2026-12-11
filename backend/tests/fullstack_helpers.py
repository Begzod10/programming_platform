"""Row builders for the Full Stack certificate tests."""
import json
import uuid

from app.models.group import Group, student_groups
from app.models.project import Project
from app.models.team_project import (
    TeamProject, TeamProjectTeam, TeamProjectMember, TeamProjectTask,
    TaskStatus, TeamStatus,
)
from app.models.user import Student
from sqlalchemy import select


async def make_student(async_client, prefix: str, role: str = "student") -> int:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "pass12345"},
    )
    assert reg.status_code == 201, reg.text
    return reg.json()["user"]["id"]


async def make_team(
    db, *, teacher_id, students, lead_id, stack="vanilla",
    team_status=TeamStatus.reviewed, final_status="Approved", grade="A", tasks,
    closed_at=None, deadline_days=14,
):
    """A team with members, tasks and a final Project, built directly.

    final_status=None builds no final Project. closed_at: the teacher's «Jamoani yopish».
    Each task dict: student_id, level, ai_score, status, skill_area, files, skills
    (list of confirmed skill tags -> skills_json), deadline_at."""
    teacher = (await db.execute(select(Student).where(Student.id == teacher_id))).scalar_one()
    teacher.role = "teacher"
    group = Group(name=f"G {uuid.uuid4().hex[:6]}", teacher_id=teacher_id)
    db.add(group)
    await db.flush()
    for sid in students:
        await db.execute(student_groups.insert().values(student_id=sid, group_id=group.id))

    tp = TeamProject(group_id=group.id, teacher_id=teacher_id, status="active", deadline_days=deadline_days)
    db.add(tp)
    await db.flush()
    team = TeamProjectTeam(
        team_project_id=tp.id, name="Team", lead_student_id=lead_id,
        tech_stack=stack, project_title=f"Project {uuid.uuid4().hex[:6]}", closed_at=closed_at,
    )
    db.add(team)
    await db.flush()
    for sid in students:
        db.add(TeamProjectMember(
            team_id=team.id, student_id=sid,
            role="lead" if sid == lead_id else "member",
            level_at_assignment="Advanced", skill_summary_at_assignment="x",
        ))
    await db.flush()

    for i, t in enumerate(tasks):
        contract = {}
        if t.get("skill_area"):
            contract["skill_area"] = t["skill_area"]
        if t.get("files"):
            contract["files"] = t["files"]
        db.add(TeamProjectTask(
            team_id=team.id, assigned_student_id=t["student_id"], order=i,
            title=f"Task {i} {uuid.uuid4().hex[:4]}", title_ru=f"Задача {i}",
            description="D", description_ru="О",
            required_level=t.get("level", "Advanced"),
            interface_contract_json=json.dumps(contract),
            acceptance_criteria_json="[]", depends_on_json="[]", estimated_hours=4,
            status=t.get("status", TaskStatus.approved), ai_score=t.get("ai_score", 90),
            skills_json=(json.dumps({"detected": t["skills"], "confirmed": t["skills"]})
                         if t.get("skills") is not None else None),
            deadline_at=t.get("deadline_at"),
        ))
    await db.flush()

    if final_status is not None:
        project = Project(
            student_id=lead_id, title="Final", description="D", difficulty_level="Hard",
            status=final_status, grade=grade, github_url="https://github.com/x/y",
        )
        db.add(project)
        await db.flush()
        team.final_project_id = project.id
    team.status = team_status
    await db.commit()
    return team
