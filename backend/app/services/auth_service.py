import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException, status, Depends
from fastapi.security import OAuth2PasswordBearer
from app.models.user import Student, UserRole
from app.schemas.user import UserCreate, UserUpdate
from app.core.security import get_password_hash, verify_password, create_access_token, decode_access_token
from app.db.session import get_db
from app.services.gennis_service import GennisService
from app.services.presence import mark_login

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def create_ranking(db: AsyncSession, student_id: int):
    """Ranking yaratish helper function"""
    from app.models.ranking import Ranking

    # Mavjudligini tekshirish
    result = await db.execute(select(Ranking).where(Ranking.student_id == student_id))
    if result.scalar_one_or_none():
        return None

    # Yangi ranking yaratish
    new_ranking = Ranking(
        student_id=student_id,
        daily_points=0,
        weekly_points=0,
        monthly_points=0,
        total_points=0,
        global_rank=0,
        level_rank=0,
        projects_completed=0,
        average_grade=0.0
    )
    db.add(new_ranking)
    await db.commit()
    await db.refresh(new_ranking)
    return new_ranking


async def register_new_student(db: AsyncSession, user_data: UserCreate):
    """Yangi foydalanuvchi ro'yxatdan o'tkazish"""
    # Email tekshirish
    result = await db.execute(select(Student).where(Student.email == user_data.email))
    if result.scalars().first():
        raise HTTPException(
            status_code=400,
            detail="Bu email bilan ro'yxatdan o'tilgan."
        )

    # Username tekshirish
    result2 = await db.execute(select(Student).where(Student.username == user_data.username))
    if result2.scalars().first():
        raise HTTPException(
            status_code=400,
            detail="Bu username band!"
        )

    # Yangi foydalanuvchi yaratish — role har doim "student" qilib o'rnatiladi.
    # Schema dan role olib tashlangani, ammo qo'shimcha qatlam himoyasi sifatida
    # bu yerda ham qattiq belgilab qo'yamiz (defense in depth).
    new_student = Student(
        username=user_data.username,
        email=user_data.email,
        full_name=user_data.full_name,
        hashed_password=get_password_hash(user_data.password),
        role=UserRole.student,
    )
    db.add(new_student)
    await db.commit()
    await db.refresh(new_student)

    # ✅ Ranking avtomatik yaratish (FAQAT student uchun)
    if new_student.role == UserRole.student:
        await create_ranking(db, new_student.id)

    # Token yaratish
    access_token = create_access_token(subject=new_student.id)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": new_student
    }


async def login(db: AsyncSession, username: str, password: str):
    """Login - Gennis birinchi, keyin lokal"""
    username = username.strip()

    # 1. Gennis/turon bilan login qilib ko'ramiz (v2's shim resolves which one —
    # see its "source" field, since gennis and turon ids are independent,
    # overlapping numeric spaces and must never share a column/prefix).
    # NOTE: usernamelarni log qilish o'chirildi — login formaga parolni
    # username maydoniga noto'g'ri yozish hodisalari log fayllarga
    # plaintext maxfiy ma'lumotni tushiradi.
    gennis_data = await GennisService.login(username, password)

    if gennis_data:
        # Login muvaffaqiyatli
        source = gennis_data.get("source") or "gennis"  # older shim responses had no field — gennis
        id_col = f"{source}_id"
        user_data = gennis_data.get("user", {})
        ext_id = user_data.get("id") or user_data.get("user_id")

        if ext_id:
            # role_str ni to'g'ri aniqlash (API ba'zan dict qaytaradi)
            raw_role = user_data.get("role")
            if isinstance(raw_role, dict):
                role_str = raw_role.get("name")
            elif isinstance(raw_role, str):
                role_str = raw_role
            else:
                role_str = gennis_data.get("type_user")

            # Look up by the AUTHORITATIVE key first — (source, ext_id), the
            # identity management-v2 just verified this password against —
            # not by username/email. gennis_service.py's
            # _sync_container_student already documents and applies this
            # exact principle ("primary identification via (system, s_id),
            # NOT via username"), but this login path never did.
            #
            # Confirmed live (2026-09-17 through 2026-09-22, recurring on
            # every roster sync): two unrelated students — turon_id=16809
            # and turon_id=19043, both genuinely named Samandar — both had
            # management-v2's own username set to the literal string
            # "Samandar". The old query below,
            #   (username == typed) | (email == typed) | (username == f"{source}_{ext_id}")
            # matches BOTH of their local rows whenever "Samandar" is typed
            # (one via the first clause, the other via the synthetic-form
            # clause), and .scalars().first() picked whichever the DB
            # happened to return first — so the student who authenticated as
            # turon_id=19043 was logged into turon_id=16809's account
            # instead: the wrong student's whole dashboard, wrong grades,
            # wrong everything. Keying off ext_id directly can't have this
            # ambiguity — a given (source, ext_id) pair only ever names one
            # real person.
            stmt = select(Student).where(getattr(Student, id_col) == ext_id)
            result = await db.execute(stmt)
            user = result.scalars().first()

            if not user:
                # No row has this id_col set yet — likely a row created
                # before this identity link existed. Fall back to the
                # username/email guess only in that case.
                stmt = select(Student).where(
                    (Student.username == username) |
                    (Student.email == username) |
                    (Student.username == f"{source}_{ext_id}")
                )
                result = await db.execute(stmt)
                user = result.scalars().first()

            if not user:
                import os as _os
                from app.core.security import get_password_hash as _ghp
                role = UserRole.teacher if role_str == 'teacher' else UserRole.student
                # `username` is exactly what this person authenticated with
                # against management-v2 — a real credential, not a synthetic
                # placeholder — and the `stmt` lookup above already confirmed
                # no existing row owns it (it would have matched there and
                # `user` wouldn't be None). Safe to use directly for either
                # role; teachers already did this, students used to get a
                # synthetic `{source}_{ext_id}` instead — no longer.
                #
                # The email is a SEPARATE collision risk `stmt` doesn't rule
                # out — it only checked `Student.email == username`, not
                # against `user_data.get("email")` or the `{username}@...`
                # fallback below. Confirmed live 2026-09-01: a duplicate
                # gennis_id pair for the same re-registered person, where the
                # other row already independently held this exact derived
                # email under a different (still-synthetic) username, crashed
                # the whole login with an uncaught IntegrityError. Same
                # collision class GennisService._resolve_sync_username
                # guards against for the roster-sync path — checked here too.
                candidate_email = user_data.get("email") or f"{username}@{source}.uz"
                email_taken = (
                    await db.execute(select(Student.id).where(Student.email == candidate_email))
                ).scalar_one_or_none()
                if email_taken is not None:
                    candidate_email = f"{source}_{ext_id}@{source}.uz"
                    logger.warning(
                        "email '%s' allaqachon boshqa hisobga (id=%s) tegishli — "
                        "'%s' uchun '%s' ishlatiladi.",
                        user_data.get("email") or f"{username}@{source}.uz",
                        email_taken, username, candidate_email,
                    )
                user = Student(
                    username=username,
                    email=candidate_email,
                    full_name=f"{user_data.get('name', '')} {user_data.get('surname', '')}".strip(),
                    hashed_password=_ghp(_os.urandom(32).hex()),
                    role=role,
                    is_active=True,
                    **{id_col: ext_id},
                )
                db.add(user)
                await db.commit()
                await db.refresh(user)

                if user.role == UserRole.student:
                    await create_ranking(db, user.id)
            else:
                correct_role = UserRole.teacher if role_str == 'teacher' else UserRole.student
                changed = False
                if user.role != correct_role:
                    user.role = correct_role
                    changed = True
                if getattr(user, id_col) != ext_id:
                    setattr(user, id_col, ext_id)
                    changed = True

                # Applies to students too now, not just teachers — an
                # account synced before this fix (or synced back when
                # management-v2 had no username for it yet) still carries
                # its old synthetic `{source}_{ext_id}` username; converge
                # it onto the real one the next time this person logs in,
                # same collision guard as always (never steal a username an
                # unrelated existing row already owns).
                if user.username != username:
                    conflict = await db.execute(
                        select(Student).where(
                            Student.username == username,
                            Student.id != user.id,
                        )
                    )
                    if conflict.scalars().first() is None:
                        user.username = username
                        changed = True

                if changed:
                    await db.commit()
                    await db.refresh(user)

            if user.role == UserRole.teacher:
                await GennisService.sync_teacher_data(db, user, gennis_data, system=source)
            elif user.role == UserRole.student:
                await GennisService.sync_student_data(db, user, gennis_data, system=source)

            await mark_login(db, user)
            return {
                "access_token": create_access_token(subject=user.id),
                "token_type": "bearer",
                "user": user
            }

    # 2. Local login (if Gennis failed or no gennis_id)
    result = await db.execute(
        select(Student).where(
            (Student.username == username) |
            (Student.email == username)
        )
    )
    user = result.scalars().first()

    # Foydalanuvchi yoki parol noto'g'ri
    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="parol yokida login xato"
        )

    # Faol emasligini tekshirish
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Foydalanuvchi faol emas"
        )

    await mark_login(db, user)
    return {
        "access_token": create_access_token(subject=user.id),
        "token_type": "bearer",
        "user": user
    }


async def logout(db: AsyncSession, email: str, password: str):
    """Logout (TODO: Redis token blacklist)"""
    return {"message": "Logout qilindi"}


async def delete_user(user_id: int, db: AsyncSession):
    """Foydalanuvchini o'chirish"""
    result = await db.execute(select(Student).where(Student.id == user_id))
    user = result.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Foydalanuvchi topilmadi"
        )

    await db.delete(user)
    await db.commit()

    return {"message": "Foydalanuvchi o'chirildi"}


async def update_user(user_id: int, user_data: UserUpdate, db: AsyncSession):
    """Foydalanuvchini yangilash"""
    result = await db.execute(select(Student).where(Student.id == user_id))
    user = result.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Foydalanuvchi topilmadi"
        )

    # Ma'lumotlarni yangilash
    for key, value in user_data.dict(exclude_unset=True).items():
        if value is not None:
            setattr(user, key, value)

    await db.commit()
    await db.refresh(user)

    return user


DEMO_DAILY_LIMIT = 300   # a global brake on demo sign-ups per day


async def create_demo_student(db: AsyncSession, first_name: str, last_name: str):
    """Make a demo account and return the usual login payload (see core/demo.py).

    Not enrolled in any course and given no ranking row: the demo course is
    opened by `_ensure_enrolled`, and rankings/statistics skip `is_demo`.
    """
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func
    from app.core.demo import new_demo_credentials, DEMO_TOKEN_LIFETIME

    since = datetime.now(timezone.utc) - timedelta(days=1)
    today = (await db.execute(
        select(func.count(Student.id)).where(Student.is_demo.is_(True), Student.created_at >= since)
    )).scalar() or 0
    if today >= DEMO_DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="Bugun demo kirishlar soni to'ldi. Ertaga urinib ko'ring.")

    cred = new_demo_credentials()
    student = Student(
        username=cred["username"],
        email=cred["email"],
        full_name=f"{first_name} {last_name}",
        surname=last_name,
        hashed_password=get_password_hash(cred["password"]),   # unknown to everyone
        role=UserRole.student,
        is_demo=True,
        is_verified=False,
    )
    db.add(student)
    await db.commit()
    await db.refresh(student)
    return {
        "access_token": create_access_token(subject=student.id, expires_delta=DEMO_TOKEN_LIFETIME),
        "token_type": "bearer",
        "user": student,
    }
