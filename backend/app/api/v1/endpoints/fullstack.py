import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_student, get_current_teacher, get_db
from app.models.fullstack import FAILED, PASSED, REQUESTED, FullStackCertificate, FullStackDefense, FullStackGitCheck
from app.models.user import Student, UserRole
from app.schemas.fullstack import (
    DecideIn, DecideOut, DefenseOut, FullStackMe, GitCheckOut, RatingOut, RevokeIn, TeacherCertificateOut,
    TeacherDefenseOut, TeacherStudentRoadmap, VerifyOut,
)
from app.models.group import Group, student_groups
from app.models.project import Project
from app.models.team_project import TeamProjectMember, TeamProjectTask, TeamProjectTeam
from app.services import fullstack_certificate as fc
from app.services.teacher_students import teacher_student_ids_subquery
from app.services.notification_service import notify_fullstack_decided, notify_fullstack_defense_requested
from app.utils.fullstack_certificate_pdf import render_certificate_pdf

router = APIRouter()


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _defense_out(d: FullStackDefense) -> DefenseOut:
    try:
        checks = json.loads(d.checks_json) if d.checks_json else None
    except ValueError:
        checks = None
    out = DefenseOut.model_validate(d)
    out.checks = checks
    return out


async def _defenses(db, student_id, status_):
    return (await db.execute(
        select(FullStackDefense)
        .where(FullStackDefense.student_id == student_id, FullStackDefense.status == status_)
        .order_by(FullStackDefense.id.desc())
    )).scalars().all()


def _retry_after(last_failed) -> Optional[datetime]:
    if not last_failed or not last_failed.decided_at:
        return None
    until = _aware(last_failed.decided_at) + timedelta(days=fc.RETRY_DAYS)
    return until if until > datetime.now(timezone.utc) else None


async def _roadmap(db, student: Student) -> dict:
    sid = student.id
    reqs = await fc.compute_requirements(db, sid)
    open_ = (await _defenses(db, sid, REQUESTED))[:1]
    failed = (await _defenses(db, sid, FAILED))[:1]
    cert = (await db.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one_or_none()
    return dict(
        requirements=reqs,
        can_request=fc.can_request(reqs),
        open_defense=_defense_out(open_[0]) if open_ else None,
        last_failed=_defense_out(failed[0]) if failed else None,
        retry_after=_retry_after(failed[0]) if failed else None,
        certificate=({"code": cert.code, "issued_at": cert.issued_at, "revoked": cert.revoked_at is not None}
                     if cert else None),
        github_username=student.github_username,
        git_checked_at=await _last_git_check(db, sid),
    )


@router.get("/me", response_model=FullStackMe)
async def my_roadmap(db: AsyncSession = Depends(get_db), student: Student = Depends(get_current_student)):
    return FullStackMe(**await _roadmap(db, student))


GIT_CHECK_EVERY = timedelta(minutes=10)   # GitHub API budget: one refresh per student per 10 minutes


async def _last_git_check(db, student_id) -> Optional[datetime]:
    last = (await db.execute(
        select(func.max(FullStackGitCheck.checked_at)).where(FullStackGitCheck.student_id == student_id)
    )).scalar_one_or_none()
    return _aware(last)


@router.post("/git-check", response_model=GitCheckOut)
async def git_check(db: AsyncSession = Depends(get_db), student: Student = Depends(get_current_student)):
    """Re-read merged + approved PRs from GitHub for every finished team ("Git workflow" requirement)."""
    if not student.github_username:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Avval profilda GitHub loginingizni kiriting")
    last = await _last_git_check(db, student.id)
    if last and last + GIT_CHECK_EVERY > datetime.now(timezone.utc):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "GitHub tekshiruvi 10 daqiqada bir marta — birozdan keyin urinib ko'ring")
    teams = await fc.refresh_git_checks(db, student)
    return GitCheckOut(checked_at=datetime.now(timezone.utc), teams=teams)


@router.post("/defense", response_model=DefenseOut, status_code=status.HTTP_201_CREATED)
async def request_defense(db: AsyncSession = Depends(get_db), student: Student = Depends(get_current_student)):
    if student.role != UserRole.student:
        raise HTTPException(status_code=403, detail="Faqat talaba so'rov yubora oladi")
    sid, name = student.id, (student.full_name if hasattr(student, "full_name") else None) or student.username

    if (await db.execute(
            select(FullStackCertificate.id).where(FullStackCertificate.student_id == sid))).first():
        raise HTTPException(status_code=409, detail="Sertifikat allaqachon berilgan")
    if await _defenses(db, sid, REQUESTED):
        raise HTTPException(status_code=409, detail="Himoya so'rovi allaqachon yuborilgan")
    failed = await _defenses(db, sid, FAILED)
    retry = _retry_after(failed[0]) if failed else None
    if retry:
        raise HTTPException(status_code=409, detail={
            "message": "Qayta urinish uchun kuting", "retry_after": retry.isoformat()})

    reqs = await fc.compute_requirements(db, sid)
    if not fc.can_request(reqs):
        raise HTTPException(status_code=409, detail="Talablar to'liq bajarilmagan")
    teacher_id = await fc.own_teacher_id(db, sid)
    if not teacher_id:
        raise HTTPException(status_code=409, detail="O'qituvchi topilmadi")

    candidates = []
    for layer in ("frontend", "backend"):
        for task, _team in await fc.qualifying_tasks(db, sid, layer):
            for f in (fc._contract(task).get("files") or []):
                candidates.append({"path": str(f), "repo_url": task.submission_url,
                                   "task_title": task.title})
    random_file = secrets.choice(candidates) if candidates else None

    defense = FullStackDefense(
        student_id=sid, teacher_id=teacher_id, status=REQUESTED,
        random_file_json=json.dumps(random_file) if random_file else None,
        requirements_snapshot_json=json.dumps(reqs, ensure_ascii=False),
    )
    db.add(defense)
    try:
        await db.commit()
    except IntegrityError:  # partial unique index: a concurrent request won
        await db.rollback()
        raise HTTPException(status_code=409, detail="Himoya so'rovi allaqachon yuborilgan")
    await db.refresh(defense)
    out = _defense_out(defense)
    await notify_fullstack_defense_requested(db, teacher_id, name)
    return out


def _loads(raw):
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _teacher_out(d: FullStackDefense, name: str) -> dict:
    return dict(
        id=d.id, student_full_name=name, status=d.status, requested_at=d.requested_at,
        decided_at=d.decided_at, random_file=_loads(d.random_file_json),
        requirements=_loads(d.requirements_snapshot_json) or [],
        checks=_loads(d.checks_json), teacher_note=d.teacher_note,
    )


@router.get("/teacher/defenses", response_model=list[TeacherDefenseOut])
async def teacher_defenses(db: AsyncSession = Depends(get_db), teacher: Student = Depends(get_current_teacher)):
    rows = (await db.execute(
        select(FullStackDefense, Student)
        .join(Student, Student.id == FullStackDefense.student_id)
        .where(FullStackDefense.teacher_id == teacher.id)
        .order_by(case((FullStackDefense.status == REQUESTED, 0), else_=1), FullStackDefense.id.desc())
    )).all()
    return [_teacher_out(d, s.full_name or s.username) for d, s in rows]


@router.post("/teacher/defenses/{defense_id}/decide", response_model=DecideOut)
async def decide_defense(defense_id: int, body: DecideIn, db: AsyncSession = Depends(get_db),
                         teacher: Student = Depends(get_current_teacher)):
    tid = teacher.id
    d = (await db.execute(select(FullStackDefense).where(
        FullStackDefense.id == defense_id, FullStackDefense.teacher_id == tid))).scalar_one_or_none()
    if d is None:
        raise HTTPException(status_code=404, detail="Himoya topilmadi")
    if d.status != REQUESTED:
        raise HTTPException(status_code=409, detail="Himoya allaqachon hal qilingan")

    checks = body.checks.model_dump()
    all_ok = all(checks.values())
    passed = body.decision == "approve"
    if passed and not all_ok:
        raise HTTPException(status_code=400, detail="Tasdiqlash uchun barcha tekshiruvlar o'tishi kerak")
    if not passed and all_ok:
        raise HTTPException(status_code=400, detail="Rad etish uchun kamida bitta tekshiruv o'tmagan bo'lishi kerak")
    note = (body.teacher_note or "").strip() or None
    if not passed and not note:
        raise HTTPException(status_code=422, detail="Rad etish uchun izoh yozing")

    sid = d.student_id
    student = (await db.execute(select(Student).where(Student.id == sid))).scalar_one()
    name = student.full_name or student.username
    evidence = json.dumps(fc.with_teacher_checks([r for r in await fc.compute_requirements(db, sid) if not r["locked"]],
                                                 checks), ensure_ascii=False) if passed else None

    now = datetime.now(timezone.utc)
    # conditional flip: of two concurrent decides only one matches status='requested'
    res = await db.execute(
        update(FullStackDefense)
        .where(FullStackDefense.id == defense_id, FullStackDefense.status == REQUESTED)
        .values(status=PASSED if passed else FAILED, decided_at=now,
                checks_json=json.dumps({**checks, "notes": body.notes}, ensure_ascii=False),
                teacher_note=note)
        .execution_options(synchronize_session=False))
    if res.rowcount == 0:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Himoya allaqachon hal qilingan")

    code = None
    if passed:
        for _ in range(5):
            attempt = fc.generate_code()
            try:
                async with db.begin_nested():  # SAVEPOINT: the flip above is never undone
                    db.add(FullStackCertificate(
                        student_id=sid, defense_id=defense_id, code=attempt, issued_at=now,
                        issued_by_teacher_id=tid, evidence_json=evidence))
                    await db.flush()
                code = attempt
                break
            except IntegrityError:
                if (await db.execute(select(FullStackCertificate.id).where(
                        FullStackCertificate.student_id == sid))).first():
                    await db.rollback()  # student already certified: defense stays requested
                    raise HTTPException(status_code=409, detail="Sertifikat allaqachon berilgan")
        if code is None:
            await db.rollback()
            raise HTTPException(status_code=409, detail="Sertifikat berib bo'lmadi")
    await db.commit()
    db.expire_all()
    d = (await db.execute(select(FullStackDefense).where(FullStackDefense.id == defense_id))).scalar_one()
    out = DecideOut(**_teacher_out(d, name), certificate_code=code)
    await notify_fullstack_decided(db, sid, passed)
    return out


_PRIVATE_KEYS = {"student_id", "username", "email", "phone"}


def _strip_private(o):
    if isinstance(o, dict):
        return {k: _strip_private(v) for k, v in o.items() if k not in _PRIVATE_KEYS}
    if isinstance(o, list):
        return [_strip_private(v) for v in o]
    return o


async def _verify_data(db: AsyncSession, code: str) -> VerifyOut:
    row = (await db.execute(
        select(FullStackCertificate, Student.full_name)
        .join(Student, Student.id == FullStackCertificate.student_id)
        .where(FullStackCertificate.code == code.strip().upper()))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Sertifikat topilmadi")
    cert, full_name = row
    teacher_name = None
    if cert.issued_by_teacher_id:
        teacher_name = (await db.execute(
            select(Student.full_name).where(Student.id == cert.issued_by_teacher_id))).scalar_one_or_none()
    return VerifyOut(
        code=cert.code, full_name=full_name or "—", issued_at=cert.issued_at,
        teacher_full_name=teacher_name or "—",
        evidence=_strip_private(_loads(cert.evidence_json) or []),
        revoked=cert.revoked_at is not None, revoked_at=cert.revoked_at)


@router.get("/verify/{code}", response_model=VerifyOut)
async def verify_certificate(code: str, db: AsyncSession = Depends(get_db)):
    """Public (no auth). Never exposes phone, email, username, student id or the revoke reason."""
    return await _verify_data(db, code)


@router.get("/verify/{code}/pdf")
async def verify_certificate_pdf(code: str, lang: str = Query("uz", pattern="^(uz|ru)$"),
                                 db: AsyncSession = Depends(get_db)):
    """Public printable certificate: same data as /verify/{code}, revoked ones get a watermark.
    no-store so a revoke is visible immediately."""
    v = await _verify_data(db, code)
    pdf = await run_in_threadpool(
        render_certificate_pdf, code=v.code, full_name=v.full_name, issued_at=v.issued_at,
        teacher_name=v.teacher_full_name, evidence=v.evidence, revoked=v.revoked, lang=lang)
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="fullstack-{v.code}.pdf"',
        "Cache-Control": "no-store",
    })


@router.get("/teacher/certificates", response_model=list[TeacherCertificateOut])
async def teacher_certificates(db: AsyncSession = Depends(get_db),
                               teacher: Student = Depends(get_current_teacher)):
    mine = teacher_student_ids_subquery(teacher.id)
    rows = (await db.execute(
        select(FullStackCertificate, Student.full_name, Student.username)
        .join(Student, Student.id == FullStackCertificate.student_id)
        .where(FullStackCertificate.student_id.in_(select(mine.c.student_id)))
        .order_by(FullStackCertificate.issued_at.desc(), FullStackCertificate.id.desc()))).all()
    return [TeacherCertificateOut(
        id=c.id, code=c.code, student_full_name=fn or un, issued_at=c.issued_at,
        revoked=c.revoked_at is not None, revoked_at=c.revoked_at, revoked_reason=c.revoked_reason)
        for c, fn, un in rows]


@router.post("/certificates/{certificate_id}/revoke", response_model=TeacherCertificateOut)
async def revoke_certificate(certificate_id: int, body: RevokeIn, db: AsyncSession = Depends(get_db),
                             teacher: Student = Depends(get_current_teacher)):
    tid = teacher.id
    mine = teacher_student_ids_subquery(tid)
    cert = (await db.execute(
        select(FullStackCertificate).where(
            FullStackCertificate.id == certificate_id,
            FullStackCertificate.student_id.in_(select(mine.c.student_id))))).scalar_one_or_none()
    if cert is None:
        raise HTTPException(status_code=404, detail="Sertifikat topilmadi")
    now = datetime.now(timezone.utc)
    reason = body.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Sabab kamida 3 belgi")
    # conditional flip so two concurrent revokes cannot both succeed
    res = await db.execute(
        update(FullStackCertificate)
        .where(FullStackCertificate.id == certificate_id, FullStackCertificate.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason, revoked_by_teacher_id=tid)
        .execution_options(synchronize_session=False))
    if res.rowcount == 0:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Sertifikat allaqachon bekor qilingan")
    await db.commit()
    db.expire_all()
    row = (await db.execute(
        select(FullStackCertificate, Student.full_name, Student.username)
        .join(Student, Student.id == FullStackCertificate.student_id)
        .where(FullStackCertificate.id == certificate_id))).one()
    c, fn, un = row
    return TeacherCertificateOut(
        id=c.id, code=c.code, student_full_name=fn or un, issued_at=c.issued_at,
        revoked=True, revoked_at=c.revoked_at, revoked_reason=c.revoked_reason)


# ---- teacher: who is close to the certificate -------------------------------------------------------

RATING_TTL = timedelta(seconds=60)
RATING_CACHE: dict = {}   # (teacher_id, group_id) -> RatingOut; ~15 checks per student, so cache a minute
_FRACTION = re.compile(r"^\s*(\d+)\s*/\s*(\d+)")


def _ratio(progress: str) -> float:
    m = _FRACTION.match(progress or "")
    if not m or int(m.group(2)) == 0:
        return 0.0
    return int(m.group(1)) / int(m.group(2))


def _next_step(reqs: list[dict]) -> Optional[dict]:
    """The automatic requirement still missing that is furthest along; ties keep REQUIREMENTS order."""
    best, best_ratio = None, -1.0
    for r in reqs:
        if r["done"] or r.get("teacher_check") or r.get("locked"):
            continue
        ratio = _ratio(r.get("progress"))
        if ratio > best_ratio:
            best, best_ratio = r, ratio
    return best


async def _counts(db, stmt) -> dict:
    return {sid: n for sid, n in (await db.execute(stmt)).all()}


async def _compute_rating(db, tid: int, group_id: Optional[int], now: datetime) -> RatingOut:
    groups = (await db.execute(
        select(Group.id, Group.name).where(Group.teacher_id == tid).order_by(Group.name))).all()
    if group_id is not None:
        ids_q = (select(student_groups.c.student_id)
                 .join(Group, Group.id == student_groups.c.group_id)
                 .where(Group.id == group_id, Group.teacher_id == tid))
    else:
        ids_q = select(teacher_student_ids_subquery(tid).c.student_id)
    students = (await db.execute(
        select(Student.id, Student.full_name, Student.username).where(Student.id.in_(ids_q)))).all()
    ids = [s.id for s in students]
    if not ids:
        return RatingOut(computed_at=now, groups=[{"id": g.id, "name": g.name} for g in groups], students=[])

    group_names: dict = {}
    for sid, name in (await db.execute(
            select(student_groups.c.student_id, Group.name)
            .join(Group, Group.id == student_groups.c.group_id)
            .where(Group.teacher_id == tid, student_groups.c.student_id.in_(ids))
            .order_by(Group.name))).all():
        group_names.setdefault(sid, []).append(name)

    member = (select(TeamProjectMember.student_id, func.count(func.distinct(TeamProjectMember.team_id)))
              .join(TeamProjectTeam, TeamProjectTeam.id == TeamProjectMember.team_id)
              .where(TeamProjectMember.student_id.in_(ids))
              .group_by(TeamProjectMember.student_id))
    joined = await _counts(db, member)
    submitted = await _counts(db, member.where(TeamProjectTeam.submitted_at.isnot(None)))
    accepted = await _counts(db, member.join(Project, Project.id == TeamProjectTeam.final_project_id)
                             .where(Project.status == "Approved"))
    avg = await _counts(db, select(TeamProjectTask.assigned_student_id, func.avg(TeamProjectTask.ai_score))
                        .where(TeamProjectTask.assigned_student_id.in_(ids), TeamProjectTask.ai_score.isnot(None))
                        .group_by(TeamProjectTask.assigned_student_id))
    certs = {c.student_id: c for c in (await db.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id.in_(ids)))).scalars()}
    open_def = {sid for (sid,) in (await db.execute(
        select(FullStackDefense.student_id).where(
            FullStackDefense.student_id.in_(ids), FullStackDefense.status == REQUESTED))).all()}

    rows = []
    for s in students:
        reqs = await fc.compute_requirements(db, s.id)
        auto = [r for r in reqs if not r.get("teacher_check") and not r["locked"]]
        cert = certs.get(s.id)
        rows.append(dict(
            student_id=s.id, full_name=s.full_name or s.username, groups=group_names.get(s.id, []),
            done=sum(1 for r in auto if r["done"]), total=len(auto), requirements=reqs,
            projects={"joined": joined.get(s.id, 0), "submitted": submitted.get(s.id, 0),
                      "accepted": accepted.get(s.id, 0)},
            qualifying=len(await fc._qualifying(db, s.id)),
            avg_score=round(float(avg[s.id]), 1) if avg.get(s.id) is not None else None,
            next_step=_next_step(reqs),
            certificate={"code": cert.code, "revoked": cert.revoked_at is not None} if cert else None,
            open_defense=s.id in open_def,
        ))
    rows.sort(key=lambda r: (-r["done"], -r["qualifying"], -(r["avg_score"] or -1), r["full_name"].lower()))
    return RatingOut(computed_at=now, groups=[{"id": g.id, "name": g.name} for g in groups], students=rows)


@router.get("/teacher/rating", response_model=RatingOut)
async def teacher_rating(group_id: Optional[int] = None, refresh: bool = False,
                         db: AsyncSession = Depends(get_db), teacher: Student = Depends(get_current_teacher)):
    """The teacher's students ranked by Full Stack requirements met (cached for RATING_TTL; ?refresh=1)."""
    key = (teacher.id, group_id)
    now = datetime.now(timezone.utc)
    hit = RATING_CACHE.get(key)
    if hit is not None and not refresh and hit.computed_at + RATING_TTL > now:
        return hit
    out = await _compute_rating(db, teacher.id, group_id, now)
    RATING_CACHE[key] = out
    return out


@router.get("/teacher/students/{student_id}", response_model=TeacherStudentRoadmap)
async def teacher_student_roadmap(student_id: int, db: AsyncSession = Depends(get_db),
                                  teacher: Student = Depends(get_current_teacher)):
    mine = teacher_student_ids_subquery(teacher.id)
    student = (await db.execute(select(Student).where(
        Student.id == student_id, Student.id.in_(select(mine.c.student_id))))).scalar_one_or_none()
    if student is None:
        raise HTTPException(status_code=404, detail="Talaba topilmadi")
    return TeacherStudentRoadmap(student_id=student.id, full_name=student.full_name or student.username,
                                 **await _roadmap(db, student))
