import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_student, get_current_teacher, get_db
from app.models.fullstack import FAILED, PASSED, REQUESTED, FullStackCertificate, FullStackDefense
from app.models.user import Student, UserRole
from app.schemas.fullstack import DecideIn, DecideOut, DefenseOut, FullStackMe, TeacherDefenseOut
from app.services import fullstack_certificate as fc
from app.services.notification_service import notify_fullstack_decided, notify_fullstack_defense_requested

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


@router.get("/me", response_model=FullStackMe)
async def my_roadmap(db: AsyncSession = Depends(get_db), student: Student = Depends(get_current_student)):
    sid = student.id
    reqs = await fc.compute_requirements(db, sid)
    open_ = (await _defenses(db, sid, REQUESTED))[:1]
    failed = (await _defenses(db, sid, FAILED))[:1]
    cert = (await db.execute(
        select(FullStackCertificate).where(FullStackCertificate.student_id == sid))).scalar_one_or_none()
    return FullStackMe(
        requirements=reqs,
        can_request=fc.can_request(reqs),
        open_defense=_defense_out(open_[0]) if open_ else None,
        last_failed=_defense_out(failed[0]) if failed else None,
        retry_after=_retry_after(failed[0]) if failed else None,
        certificate=({"code": cert.code, "issued_at": cert.issued_at, "revoked": cert.revoked_at is not None}
                     if cert else None),
    )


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
    passed = all(checks.values())
    note = (body.teacher_note or "").strip() or None
    if not passed and not note:
        raise HTTPException(status_code=422, detail="Qabul qilinmagan tekshiruv uchun izoh yozing")

    sid = d.student_id
    student = (await db.execute(select(Student).where(Student.id == sid))).scalar_one()
    name = student.full_name or student.username
    evidence = json.dumps([r for r in await fc.compute_requirements(db, sid) if not r["locked"]],
                          ensure_ascii=False) if passed else None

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
            code = fc.generate_code()
            db.add(FullStackCertificate(student_id=sid, defense_id=defense_id, code=code,
                                        issued_at=now, issued_by_teacher_id=tid, evidence_json=evidence))
            try:
                await db.commit()
                break
            except IntegrityError:
                await db.rollback()
                code = None
                if (await db.execute(select(FullStackCertificate.id).where(
                        FullStackCertificate.student_id == sid))).first():
                    break  # the student already holds one: do not loop
                # code clash: the flip was rolled back with the session, redo it
                await db.execute(
                    update(FullStackDefense).where(FullStackDefense.id == defense_id,
                                                   FullStackDefense.status == REQUESTED)
                    .values(status=PASSED, decided_at=now,
                            checks_json=json.dumps({**checks, "notes": body.notes}, ensure_ascii=False),
                            teacher_note=note).execution_options(synchronize_session=False))
        if code is None:
            await db.rollback()
            raise HTTPException(status_code=409, detail="Sertifikat berib bo'lmadi")
    else:
        await db.commit()

    db.expire_all()
    d = (await db.execute(select(FullStackDefense).where(FullStackDefense.id == defense_id))).scalar_one()
    out = DecideOut(**_teacher_out(d, name), certificate_code=code)
    await notify_fullstack_decided(db, sid, passed)
    return out
