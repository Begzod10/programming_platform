import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_student, get_db
from app.models.fullstack import FAILED, REQUESTED, FullStackCertificate, FullStackDefense
from app.models.user import Student, UserRole
from app.schemas.fullstack import DefenseOut, FullStackMe
from app.services import fullstack_certificate as fc
from app.services.notification_service import notify_fullstack_defense_requested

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
    await db.commit()
    await db.refresh(defense)
    out = _defense_out(defense)
    await notify_fullstack_defense_requested(db, teacher_id, name)
    return out
