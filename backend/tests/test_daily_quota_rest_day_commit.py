"""on_lesson_completed must not leave the request's session holding a write.

On a fresh database get_config() inserts the QuotaConfig row (flush only). The
rest-day / disabled early returns used to skip the commit, so the session kept
an open write transaction: on SQLite the very next writer (seed_lesson_words,
in a session of its own) then failed with "database is locked", and the
seeded config row was lost on rollback.
"""

from sqlalchemy import delete, select

from app.db.database import AsyncSessionLocal
from app.models.daily_quota import QuotaConfig
from app.services import daily_quota_service


async def test_rest_day_return_commits_the_seeded_config(monkeypatch):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(QuotaConfig).where(QuotaConfig.id == 1))
        await db.commit()
    monkeypatch.setattr(daily_quota_service, "is_rest_day", lambda day, cfg: True)

    async with AsyncSessionLocal() as db:
        assert await daily_quota_service.on_lesson_completed(db, 10**9, 1) is None
        assert not db.in_transaction()

    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(QuotaConfig).where(QuotaConfig.id == 1))).scalar_one_or_none() is not None
