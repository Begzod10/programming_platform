from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update
from sqlalchemy.orm import selectinload
from app.models.ranking import Ranking
from app.models.user import Student, UserRole
from app.utils.datetime_utils import utcnow
from typing import List, Literal, Optional
from sqlalchemy import over

# pg_try_advisory_xact_lock key of the scheduled rank refresh (one run at a time)
_RANK_REFRESH_LOCK = 7_300_001

class RankingService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ========== CREATE ==========

    async def create_ranking(self, student_id: int) -> Optional[Ranking]:
        result = await self.db.execute(select(Ranking).where(Ranking.student_id == student_id))
        if result.scalar_one_or_none():
            return None

        student_res = await self.db.execute(
            select(Student).where(Student.id == student_id, Student.role == UserRole.student, Student.is_demo.is_(False))
        )
        student = student_res.scalar_one_or_none()
        if not student:
            return None

        new_ranking = Ranking(
            student_id=student_id,
            daily_points=0, weekly_points=0, monthly_points=0,
            total_points=student.lifetime_points,
            global_rank=0, daily_rank=0, weekly_rank=0, monthly_rank=0,
            level_rank=0, projects_completed=0, average_grade=0.0,
            last_daily_reset=utcnow(),
            last_weekly_reset=utcnow(),
            last_monthly_reset=utcnow()
        )
        self.db.add(new_ranking)
        await self.db.commit()
        await self.db.refresh(new_ranking)
        await self.calculate_and_update_rankings()
        return new_ranking

    # ========== READ ==========

    # app/services/ranking_service.py

    async def get_my_ranking(self, student_id: int):
        """Foydalanuvchining har bir perioddagi dinamik o'rnini (7-o'rin bo'lsa 7) hisoblash"""

        def get_rank_subquery(column):
            # Mening ballimni aniqlaymiz (Agar ye'q bo'lsa 0)
            my_val_query = select(func.coalesce(column, 0)).where(Ranking.student_id == student_id)
            my_val = my_val_query.scalar_subquery()

            # O'zimdan ko'p balli bo'lganlar SONI +
            # Balli teng bo'lib, lekin IDsi mendan kichik bo'lganlar SONI
            count_query = select(func.count(Ranking.id)).where(
                (column > my_val) |
                ((column == my_val) & (Ranking.student_id < student_id))
            )
            return count_query.scalar_subquery()

        # Ranking mavjudligini tekshiramiz
        check_res = await self.db.execute(select(Ranking).where(Ranking.student_id == student_id))
        if not check_res.scalar_one_or_none():
            # Agar yo'q bo'lsa, yaratishga harakat qilamiz yoki default qaytaramiz
            await self.create_ranking(student_id)

        query = select(
            Ranking,
            (get_rank_subquery(Ranking.daily_points) + 1).label("daily_rank"),
            (get_rank_subquery(Ranking.weekly_points) + 1).label("weekly_rank"),
            (get_rank_subquery(Ranking.monthly_points) + 1).label("monthly_rank"),
            (get_rank_subquery(Ranking.total_points) + 1).label("all_rank")
        ).where(Ranking.student_id == student_id).options(selectinload(Ranking.student))

        result = await self.db.execute(query)
        return result.mappings().one_or_none()

    async def get_all_rankings(self, skip: int = 0, limit: int = 50) -> List[Ranking]:
        result = await self.db.execute(
            select(Ranking).order_by(Ranking.global_rank.asc())
            .offset(skip).limit(limit)
            .options(selectinload(Ranking.student))
        )
        return result.scalars().all()

    # app/services/ranking_service.py ichida

    async def get_leaderboard(
            self,
            period: str = "all",
            limit: int = 10,
            offset: int = 0,
            level: str = None,
            group_id: int = None,
            peer_student_id: int = None,
    ):
        """Leaderboard query.

        LEFT JOINs Ranking onto Student (not the other way round) — a
        student who hasn't earned any points yet, or simply hasn't opened
        their own dashboard yet (Ranking rows are created lazily on first
        view), still shows up here with 0 points. Otherwise a freshly
        synced class is invisible to itself: their teacher's login just
        populated the group correctly, but nobody in it appears on the
        leaderboard until each of them individually triggers Ranking-row
        creation. Missing values are coalesced to 0 throughout.

        peer_student_id: when set, restrict the ranking to students who share
        at least one teacher with the given student (i.e. the caller's peers
        under any of their teachers). Used to scope the student-facing
        leaderboard so it doesn't leak platform-wide totals.
        """
        from app.models.group import Group, student_groups
        daily = func.coalesce(Ranking.daily_points, 0)
        weekly = func.coalesce(Ranking.weekly_points, 0)
        monthly = func.coalesce(Ranking.monthly_points, 0)
        total = func.coalesce(Ranking.total_points, 0)
        sort_column_map = {
            "daily": daily,
            "weekly": weekly + daily,
            "monthly": monthly + daily,
            "all": total,
        }
        target_col = sort_column_map.get(period, total)

        query = (
            select(
                Student.id.label("student_id"),
                daily.label("daily_points"),
                weekly.label("weekly_points"),
                monthly.label("monthly_points"),
                total.label("total_points"),
                func.coalesce(Ranking.projects_completed, 0).label("projects_completed"),
                Student.username,
                Student.full_name,
                Student.avatar_url,
                Student.current_level,
                func.row_number().over(
                    order_by=(target_col.desc(), Student.id.asc())
                ).label("period_rank")
            )
            .select_from(Student)
            .outerjoin(Ranking, Ranking.student_id == Student.id)
            .where(Student.is_active == True, Student.role == UserRole.student, Student.is_demo.is_(False))
        )

        if level:
            query = query.where(Student.current_level == level)

        if group_id is not None:
            query = query.where(
                Student.id.in_(
                    select(student_groups.c.student_id).where(student_groups.c.group_id == group_id)
                )
            )

        if peer_student_id is not None:
            my_teachers_subq = (
                select(Group.teacher_id)
                .join(student_groups, student_groups.c.group_id == Group.id)
                .where(student_groups.c.student_id == peer_student_id)
            )
            peer_ids_subq = (
                select(student_groups.c.student_id)
                .join(Group, Group.id == student_groups.c.group_id)
                .where(Group.teacher_id.in_(my_teachers_subq))
            )
            query = query.where(Student.id.in_(peer_ids_subq))

        query = query.order_by(target_col.desc()).limit(limit).offset(offset)

        res = await self.db.execute(query)
        return res.mappings().all()

    async def add_points_to_student(self, student_id: int, points: int) -> Optional[Student]:
        """Studentga ball qo'shish (Yagona nuqta).

        Bumps both wallets:
          * `total_points`   — spendable balance (used by the store)
          * `lifetime_points` — monotonic career total (drives level + rank)

        The leaderboard reads `Ranking.total_points`, which we keep in sync
        with the student's `lifetime_points` — so spending in the store
        never drops a student down the leaderboard or demotes their level.

        Locks the `Student` and `Ranking` rows (`SELECT ... FOR UPDATE`) for
        the duration of this read-modify-write so concurrent awards (e.g. an
        AI review completing at the same moment as a lesson completion) can
        never lose an update. SQLite (used in tests) silently ignores
        `FOR UPDATE` — a documented no-op there, not an error — so this is
        safe on both dialects; it's just inert on SQLite because SQLite has
        no concurrent writers to protect against in the first place.
        """
        res = await self.db.execute(
            select(Student).where(Student.id == student_id).with_for_update()
        )
        student = res.scalar_one_or_none()
        if not student:
            return None

        if student.is_demo:
            return student      # a demo visitor earns nothing

        student.total_points += points
        student.lifetime_points += points

        result = await self.db.execute(
            select(Ranking).where(Ranking.student_id == student_id).with_for_update()
        )
        ranking = result.scalar_one_or_none()

        if ranking:
            ranking.daily_points += points
            ranking.total_points = student.lifetime_points
            ranking.last_calculated_at = utcnow()
        else:
            ranking = Ranking(
                student_id=student_id,
                daily_points=points,
                weekly_points=0,
                monthly_points=0,
                total_points=student.lifetime_points,
                last_calculated_at=utcnow(),
                last_daily_reset=utcnow(),
                last_weekly_reset=utcnow(),
                last_monthly_reset=utcnow()
            )
            self.db.add(ranking)

        # Persist this student's points and release the row locks now. The full rank recompute is NOT run
        # here (it rewrote every Ranking/Student row inside the request and made concurrent submissions
        # deadlock — see refresh_rankings, run by the scheduler every minute).
        await self.db.commit()
        await self.db.refresh(student)
        return student

    async def credit_yield(self, student_id: int, points: int) -> Optional[Student]:
        """Credit a passive reward (the daily streak yield) to the SPENDABLE
        wallet only.

        Unlike `add_points_to_student`, this deliberately does NOT touch
        `lifetime_points` or the leaderboard (`Ranking.total_points`) — a
        streak bonus is "interest" on the balance, not earned career progress,
        so it must never silently inflate a student's rank or level. Demo
        accounts earn nothing; non-positive amounts are a no-op.
        """
        if points <= 0:
            return None
        res = await self.db.execute(
            select(Student).where(Student.id == student_id).with_for_update()
        )
        student = res.scalar_one_or_none()
        if not student or student.is_demo:
            return student
        student.total_points += points
        await self.db.flush()
        return student

    async def subtract_points_from_student(self, student_id: int, points: int) -> Optional[Student]:
        """Studentdan spendable balansdan ayirish.

        Only `total_points` (the spendable balance) is reduced. `lifetime_points`
        and the leaderboard-facing `Ranking.total_points` are left alone, so a
        purchase never lowers the student's level or global rank. Callers who
        want to *revoke earned points* (e.g. reversing a bad submission) must
        use `revoke_earned_points` instead — do not repurpose this method.

        Locks the `Student` row (`SELECT ... FOR UPDATE`) for the duration
        of this read-modify-write — see `add_points_to_student` for why.
        """
        res = await self.db.execute(
            select(Student).where(Student.id == student_id).with_for_update()
        )
        student = res.scalar_one_or_none()
        if not student:
            return None

        student.total_points = max(0, student.total_points - points)
        await self.db.flush()
        await self.db.refresh(student)
        return student

    async def revoke_earned_points(self, student_id: int, points: int) -> Optional[Student]:
        """Reverse points that were previously granted via `add_points_to_student`.

        Use this — never `subtract_points_from_student` — when undoing a
        prior *earn* (e.g. a project is re-reviewed/re-graded and the old
        score must be backed out before the new one is applied, or a
        teacher revokes an achievement). `add_points_to_student` bumps both
        `total_points` (spendable) and `lifetime_points` (career total that
        drives the leaderboard/level); this method mirrors that by reducing
        both, so a reversed award can never leave `lifetime_points`/
        `Ranking.total_points` permanently inflated the way a bare
        `subtract_points_from_student` call would (that method intentionally
        only touches the spendable wallet, for store purchases).

        Locks the `Student` row (`SELECT ... FOR UPDATE`) for the duration
        of this read-modify-write — see `add_points_to_student` for why.
        """
        res = await self.db.execute(
            select(Student).where(Student.id == student_id).with_for_update()
        )
        student = res.scalar_one_or_none()
        if not student:
            return None

        student.total_points = max(0, student.total_points - points)
        student.lifetime_points = max(0, student.lifetime_points - points)

        # This student's own leaderboard row follows at once (same Student -> Ranking lock order as an award);
        # everyone's positions catch up in refresh_rankings.
        ranking = (await self.db.execute(
            select(Ranking).where(Ranking.student_id == student_id).with_for_update()
        )).scalar_one_or_none()
        if ranking is not None:
            ranking.total_points = student.lifetime_points
            ranking.last_calculated_at = utcnow()

        await self.db.commit()
        await self.db.refresh(student)
        return student

    async def restore_points(self, student_id: int, lifetime: int, wallet: int) -> Optional[Student]:
        """Give back points taken by `revoke_earned_points` (a reverted penalty).

        The rating (`lifetime_points`) and the spendable wallet (`total_points`) are credited
        separately because the revoke floors each at 0 on its own, so the two amounts can
        differ. Same lock order as an award: Student, then Ranking; no full recompute.
        """
        res = await self.db.execute(
            select(Student).where(Student.id == student_id).with_for_update()
        )
        student = res.scalar_one_or_none()
        if not student:
            return None
        student.lifetime_points = (student.lifetime_points or 0) + max(0, lifetime)
        student.total_points = (student.total_points or 0) + max(0, wallet)
        ranking = (await self.db.execute(
            select(Ranking).where(Ranking.student_id == student_id).with_for_update()
        )).scalar_one_or_none()
        if ranking is not None:
            ranking.total_points = student.lifetime_points
            ranking.last_calculated_at = utcnow()
        await self.db.commit()
        await self.db.refresh(student)
        return student

    # ========== RESET (NO CASCADE - simplified) ==========

    async def reset_daily_points(self):
        """
        Kun tugadi: daily_points haftalikka va oylikka QO'SHILADI.
        Keyin daily_points 0 qilinadi.
        """
        result = await self.db.execute(select(Ranking))
        rankings = result.scalars().all()
        for r in rankings:
            # Foydalanuvchi xohlaganidek: haftalik va oylikka avtomatik qo'shiladi
            r.weekly_points += r.daily_points
            r.monthly_points += r.daily_points
            r.daily_points = 0
            r.last_daily_reset = utcnow()
        await self.db.commit()
        await self.calculate_and_update_rankings()

    async def reset_weekly_points(self):
        """Hafta tugadi: haftalik ballar nolga tushadi"""
        result = await self.db.execute(select(Ranking))
        rankings = result.scalars().all()
        for r in rankings:
            # The daily and weekly resets both fire at Monday 00:00; fold Sunday's daily points into the week
            # that ended here, so the order of the two jobs no longer leaks them into the new week.
            r.monthly_points += r.daily_points
            r.last_week_points = r.weekly_points + r.daily_points
            r.weekly_points = 0
            r.daily_points = 0
            r.last_weekly_reset = utcnow()
        await self.db.commit()
        await self.calculate_and_update_rankings()

    async def reset_monthly_points(self):
        """Oy tugadi: oylik ballar nolga tushadi"""
        result = await self.db.execute(select(Ranking))
        rankings = result.scalars().all()
        for r in rankings:
            r.monthly_points = 0
            r.last_monthly_reset = utcnow()
        await self.db.commit()
        await self.calculate_and_update_rankings()

    async def sync_all_student_points(self):
        """Barcha studentlar ballarini Ranking jadvali bilan sinxronizatsiya qilish"""
        # Barcha studentlarni olamiz
        student_res = await self.db.execute(
            select(Student).where(Student.role == UserRole.student, Student.is_demo.is_(False))
        )
        students = student_res.scalars().all()

        for student in students:
            # Ranking mavjudligini tekshiramiz
            rank_res = await self.db.execute(
                select(Ranking).where(Ranking.student_id == student.id)
            )
            ranking = rank_res.scalar_one_or_none()

            if ranking:
                # Mirror career total (lifetime_points), not the spendable
                # wallet — see add_points_to_student for the rationale.
                ranking.total_points = student.lifetime_points
            else:
                new_ranking = Ranking(
                    student_id=student.id,
                    daily_points=0,
                    weekly_points=0,
                    monthly_points=0,
                    total_points=student.lifetime_points,
                    last_daily_reset=utcnow(),
                    last_weekly_reset=utcnow(),
                    last_monthly_reset=utcnow()
                )
                self.db.add(new_ranking)
        
        await self.db.commit()
        await self.calculate_and_update_rankings()
        return len(students)

    # ========== RECALCULATE ==========

    async def calculate_and_update_rankings(self):
        """Recompute daily/weekly/monthly/global ranks for all active students.

        Rewritten from a "load every Ranking row into Python and sort" loop
        (O(n) round trip + Python-side sort, doing one UPDATE per row) into
        SQL `ROW_NUMBER() OVER (...)` windows — the same technique already
        used for reads in `get_leaderboard` above — with exactly one
        `UPDATE` statement per period covering every row at once.

        Portability: each `UPDATE` sets its rank column to a *correlated
        scalar subquery* over the window, rather than a dialect-specific
        multi-table `UPDATE ... FROM`. A correlated scalar subquery is
        standard SQL supported identically by Postgres (prod) and SQLite
        (tests — see `backend/tests/conftest.py`), so no
        `db.bind.dialect.name` branch is needed here.
        """
        # Only rank active students — inactive/teacher rows keep whatever
        # rank they last had, matching the previous Python-side filter.
        # Lock first, skipping what is busy: this recompute never waits for a row. A point award holds its student's
        # Student/Ranking rows while it runs; waiting for them while holding rows it had already updated deadlocked
        # against awards in production (the pair in the PostgreSQL log: "SELECT rankings ... FOR UPDATE" vs this UPDATE).
        # The ids are locked in one statement and every UPDATE below touches only those rows, so none of them can wait;
        # a row an award holds is left for the next run a minute later. (SQLite ignores FOR UPDATE.)
        locked_ids = (await self.db.execute(
            select(Ranking.id)
            .join(Student, Student.id == Ranking.student_id)
            .where(Student.is_active == True, Student.role == UserRole.student, Student.is_demo.is_(False))
            .order_by(Ranking.id)
            .with_for_update(skip_locked=True, of=Ranking)
        )).scalars().all()
        active_rankings_subq = locked_ids

        # ONE UPDATE for every Ranking column. Updating the same rows several times in one transaction (one UPDATE per
        # rank column, as this used to) makes PostgreSQL re-check the foreign key to students on the 2nd+ update, i.e.
        # lock the Student row (FOR KEY SHARE) — which an award holds (FOR UPDATE) while it waits for this Ranking row:
        # that cycle was the production deadlock. total_points is reasserted from Student.lifetime_points (the
        # invariant add_points_to_student/revoke_earned_points/sync_all_student_points maintain, a safety net for
        # drift) and every rank is computed from that same value.
        now = utcnow()
        windowed = (
            select(
                Ranking.id.label("rid"),
                Student.lifetime_points.label("total"),
                func.row_number().over(order_by=(Student.lifetime_points.desc(), Ranking.student_id.asc())).label("g"),
                func.row_number().over(order_by=(Ranking.daily_points.desc(), Ranking.student_id.asc())).label("d"),
                func.row_number().over(
                    order_by=((Ranking.weekly_points + Ranking.daily_points).desc(), Ranking.student_id.asc())).label("w"),
                func.row_number().over(
                    order_by=((Ranking.monthly_points + Ranking.daily_points).desc(), Ranking.student_id.asc())).label("m"),
            )
            .select_from(Ranking)
            .join(Student, Student.id == Ranking.student_id)
            .where(Student.is_active == True, Student.role == UserRole.student, Student.is_demo.is_(False))
            .subquery()
        )

        def _from_window(column):
            return select(windowed.c[column]).where(windowed.c.rid == Ranking.id).scalar_subquery()

        await self.db.execute(
            update(Ranking)
            .where(Ranking.id.in_(active_rankings_subq))
            .values(
                total_points=_from_window("total"), global_rank=_from_window("g"), daily_rank=_from_window("d"),
                weekly_rank=_from_window("w"), monthly_rank=_from_window("m"), last_calculated_at=now,
            )
        )

        # Commit the Ranking rows first, THEN mirror onto Student rows in a second transaction: an award locks
        # Student then Ranking, so one transaction holding both tables here could deadlock against it.
        await self.db.commit()

        # Mirror the freshly computed global_rank onto Student.global_rank
        # (the denormalized copy read elsewhere on the Student row itself).
        student_ids = (await self.db.execute(
            select(Student.id)
            .where(
                Student.is_active == True,
                Student.role == UserRole.student, Student.is_demo.is_(False),
                Student.id.in_(select(Ranking.student_id)),
            )
            .order_by(Student.id)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        await self.db.execute(
            update(Student)
            .where(Student.id.in_(student_ids))
            .values(
                global_rank=(
                    select(Ranking.global_rank)
                    .where(Ranking.student_id == Student.id)
                    .scalar_subquery()
                )
            )
        )

        await self.db.commit()

    async def refresh_rankings(self) -> bool:
        """The scheduled full rank recompute (every minute). One run at a time: on PostgreSQL a transaction-level
        advisory lock makes an overlapping run skip instead of piling up behind the previous one. Returns whether it ran."""
        if self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            got = (await self.db.execute(select(func.pg_try_advisory_xact_lock(_RANK_REFRESH_LOCK)))).scalar_one()
            if not got:
                await self.db.rollback()
                return False
        await self.calculate_and_update_rankings()
        return True

    # ========== DELETE & UPDATE ==========

    async def delete_ranking(self, ranking_id: int) -> bool:
        result = await self.db.execute(select(Ranking).where(Ranking.id == ranking_id))
        ranking = result.scalar_one_or_none()
        if not ranking:
            return False
        await self.db.delete(ranking)
        await self.db.commit()
        return True

    async def update_ranking(self, ranking_id: int, **kwargs) -> Optional[Ranking]:
        result = await self.db.execute(
            select(Ranking).where(Ranking.id == ranking_id)
            .options(selectinload(Ranking.student))
        )
        ranking = result.scalar_one_or_none()
        if not ranking:
            return None

        for key, value in kwargs.items():
            if value is not None and hasattr(ranking, key):
                setattr(ranking, key, value)

        if kwargs.get('total_points') is not None:
            student_res = await self.db.execute(
                select(Student).where(Student.id == ranking.student_id)
            )
            student = student_res.scalar_one_or_none()
            if student:
                student.total_points = kwargs['total_points']

        await self.db.flush()
        self.db.expire_all()
        await self.calculate_and_update_rankings()
        await self.db.refresh(ranking)
        return ranking

    async def get_my_ranking_with_periods(self, student_id: int):
        """Foydalanuvchining barcha davrlar bo'yicha o'rinlarini hisoblab beradi"""

        def get_rank_query(col):
            return select(func.count(Ranking.id)).where(
                col > select(col).where(Ranking.student_id == student_id).scalar_subquery())

        # Har bir davr uchun o'zidan tepada nechta odam borligini sanaymiz
        query = select(
            Ranking,
            (get_rank_query(Ranking.daily_points) + 1).label("daily_rank"),
            (get_rank_query(Ranking.weekly_points) + 1).label("weekly_rank"),
            (get_rank_query(Ranking.monthly_points) + 1).label("monthly_rank"),
            Ranking.global_rank.label("all_rank")
        ).where(Ranking.student_id == student_id).options(selectinload(Ranking.student))

        result = await self.db.execute(query)
        return result.mappings().one_or_none()

    async def get_my_ranking_with_all_ranks(self, student_id: int):
        """Foydalanuvchining har bir perioddagi rankini SQL orqali hisoblash"""

        # Har bir period uchun alohida subquery (o'rinni aniqlash uchun)
        # Real-time summalarni hisobga olamiz
        def get_rank_subquery(column, is_cumulative=False):
            if is_cumulative:
                my_val = select(column + Ranking.daily_points).where(Ranking.student_id == student_id).scalar_subquery()
                return select(func.count(Ranking.id)).where(
                    (column + Ranking.daily_points) > my_val
                ).scalar_subquery()
            else:
                return select(func.count(Ranking.id)).where(
                    column > select(column).where(Ranking.student_id == student_id).scalar_subquery()
                ).scalar_subquery()

        query = select(
            Ranking,
            (get_rank_subquery(Ranking.daily_points) + 1).label("daily_rank"),
            (get_rank_subquery(Ranking.weekly_points, True) + 1).label("weekly_rank"),
            (get_rank_subquery(Ranking.monthly_points, True) + 1).label("monthly_rank"),
            Ranking.global_rank.label("all_rank")
        ).where(Ranking.student_id == student_id).options(selectinload(Ranking.student))

        result = await self.db.execute(query)
        return result.mappings().one_or_none()
