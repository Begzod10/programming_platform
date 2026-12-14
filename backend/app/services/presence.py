"""When a user last logged in (students.last_login_at) and was last seen (students.last_seen_at).

last_login_at is stamped on every successful password/SSO login. Access tokens last for days, so a
student can use the site daily without logging in again; last_seen_at covers that: the auth
dependencies stamp it on authenticated requests, but at most once per LAST_SEEN_THROTTLE_MINUTES per
user, decided from the value already loaded on the row (no extra read, no write on every request).

Both are shown only to the student's own teachers (GET /groups/, GET /flows/ → TeacherRosterStudent).
Data starts empty at deploy: there is no history before these columns existed.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.user import Student

logger = logging.getLogger(__name__)

LAST_SEEN_THROTTLE_MINUTES = 5


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    # SQLite (tests) hands timestamptz back naive; Postgres gives aware values.
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _recover(db: AsyncSession, user: Student) -> None:
    # rollback() expires every loaded object; reload the user so the caller can keep reading it.
    await db.rollback()
    await db.refresh(user)


async def _stamp(db: AsyncSession, user: Student, column: str, now: datetime) -> bool:
    try:
        await db.execute(update(Student).where(Student.id == user.id).values(**{column: now}))
        await db.commit()
    except Exception:  # never fail a login or a request over bookkeeping
        await _recover(db, user)
        logger.exception("could not record %s for student id=%s", column, user.id)
        return False
    set_committed_value(user, column, now)
    return True


async def touch_last_seen(db: AsyncSession, user: Student, now: Optional[datetime] = None) -> bool:
    """Stamp last_seen_at unless it was stamped within the throttle window. True when it wrote."""
    now = now or datetime.now(timezone.utc)
    previous = _as_utc(user.last_seen_at)
    if previous is not None and now - previous < timedelta(minutes=LAST_SEEN_THROTTLE_MINUTES):
        return False
    return await _stamp(db, user, "last_seen_at", now)


async def mark_login(db: AsyncSession, user: Student, now: Optional[datetime] = None) -> None:
    """A successful login is also a visit: stamp both columns."""
    now = now or datetime.now(timezone.utc)
    try:
        await db.execute(update(Student).where(Student.id == user.id)
                         .values(last_login_at=now, last_seen_at=now))
        await db.commit()
    except Exception:
        await _recover(db, user)
        logger.exception("could not record last_login_at for student id=%s", user.id)
        return
    set_committed_value(user, "last_login_at", now)
    set_committed_value(user, "last_seen_at", now)
