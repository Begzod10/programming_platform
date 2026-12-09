"""Notification emission helpers.

Every public helper is best-effort: it writes one notification row inside a
SAVEPOINT and commits it, and NEVER raises into the caller. Notifications are
purely additive — if writing one fails, the originating action (project review,
achievement award, …) must still succeed. Callers invoke these right after the
event they describe has itself been committed.
"""
import logging
from typing import Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification

logger = logging.getLogger(__name__)


async def _unread_count(db: AsyncSession, student_id: int) -> int:
    return (await db.execute(
        select(func.count(Notification.id)).where(
            Notification.student_id == student_id,
            Notification.is_read == False,  # noqa: E712
        )
    )).scalar() or 0


async def _broadcast_new(db: AsyncSession, student_id: int, note: Notification) -> None:
    """Push a freshly-emitted notification to the student's live socket(s).

    Best-effort: a failed push must never undo the already-committed row, so it
    swallows everything. Safe to call after commit — the session uses
    expire_on_commit=False, so ``note``'s attributes stay loaded.
    """
    try:
        from app.schemas.notification import NotificationRead
        from app.ws.manager import notif_ws_manager
        await notif_ws_manager.broadcast(student_id, {
            "type": "notification",
            "notification": NotificationRead.model_validate(note).model_dump(mode="json"),
            "unread_count": await _unread_count(db, student_id),
        })
    except Exception as e:  # noqa: BLE001 — realtime push is purely additive
        logger.debug("notification ws push skipped (student=%s): %s", student_id, e)


async def broadcast_unread(db: AsyncSession, student_id: int) -> None:
    """Push just the current unread count so the header bell re-syncs instantly
    across the student's other open tabs/devices (used after read / read-all)."""
    try:
        from app.ws.manager import notif_ws_manager
        await notif_ws_manager.broadcast(student_id, {
            "type": "unread",
            "unread_count": await _unread_count(db, student_id),
        })
    except Exception as e:  # noqa: BLE001
        logger.debug("notification ws unread push skipped (student=%s): %s", student_id, e)


async def _emit(
    db: AsyncSession,
    student_id: int,
    *,
    type: str,
    tone: str,
    title: str,
    body: Optional[str] = None,
    extra: Optional[str] = None,
    points: int = 0,
    link: Optional[str] = None,
    icon: Optional[str] = None,
) -> Optional[Notification]:
    if not student_id:
        return None
    note = Notification(
        student_id=student_id,
        type=type,
        tone=tone,
        title=(title or "")[:300],
        body=body,
        extra=(extra or None),
        points=points or 0,
        link=link,
        icon=icon,
    )
    try:
        # SAVEPOINT isolates a failed insert so it can't poison the caller's
        # session; the outer commit persists it.
        async with db.begin_nested():
            db.add(note)
            await db.flush()
        await db.commit()
    except Exception as e:  # noqa: BLE001 — best-effort, must never propagate
        logger.warning("notification emit failed (student=%s type=%s): %s", student_id, type, e)
        try:
            await db.rollback()
        except Exception:
            pass
        return None

    # Committed. Push it to any live WebSocket the student has open — best-effort,
    # never affects the caller even if the socket layer errors.
    await _broadcast_new(db, student_id, note)
    return note


async def notify_project_reviewed(db: AsyncSession, project) -> Optional[Notification]:
    """Emit a notification reflecting a project's current review status.

    Safe to call after any Approved/Rejected/Submitted transition — it no-ops
    for any other status.
    """
    status = (getattr(project, "status", "") or "").lower()
    title = getattr(project, "title", None) or "Loyiha"
    sid = getattr(project, "student_id", None)

    if status in ("approved", "reviewed"):
        return await _emit(
            db, sid, type="project_approved", tone="ok", title=title,
            extra=(getattr(project, "grade", None) or None),
            points=getattr(project, "points_earned", 0) or 0,
            link="/student/projects",
        )
    if status == "rejected":
        fb = getattr(project, "instructor_feedback", None)
        return await _emit(
            db, sid, type="project_rejected", tone="bad", title=title,
            body=(fb[:500] if fb else None),
            link="/student/projects",
        )
    if status in ("submitted", "under review"):
        return await _emit(
            db, sid, type="project_submitted", tone="wait", title=title,
            link="/student/projects",
        )
    return None


async def notify_achievement_earned(db: AsyncSession, student_id: int, achievement) -> Optional[Notification]:
    name = getattr(achievement, "name", None) or "Yutuq"
    return await _emit(
        db, student_id, type="achievement", tone="star", title=name,
        body=getattr(achievement, "description", None),
        points=getattr(achievement, "points_reward", 0) or 0,
        icon=getattr(achievement, "badge_image_url", None),
        link="/student/achievements",
    )


async def notify_certificate_earned(db: AsyncSession, student_id: int, course_title: str) -> Optional[Notification]:
    return await _emit(
        db, student_id, type="certificate", tone="cert", title=(course_title or "Kurs"),
        link="/student/degrees",
    )


async def notify_fullstack_defense_requested(db: AsyncSession, teacher_id: int, student_name: str) -> Optional[Notification]:
    return await _emit(
        db, teacher_id, type="fullstack_defense", tone="wait", title=(student_name or "Talaba"),
        body="Full Stack himoyasiga so'rov",
        link="/teacher/team-projects",
    )


async def notify_team_task_review_failed(
    db: AsyncSession, teacher_id: int, task_title: str, team_project_id: int,
) -> Optional[Notification]:
    """The AI could not review a team-project task after every automatic
    attempt — the teacher should review it by hand."""
    return await _emit(
        db, teacher_id, type="team_task_review_failed", tone="wait", title=(task_title or "Vazifa"),
        body="AI vazifani tekshira olmadi — qo'lda tekshiring",
        link=f"/teacher/team-projects/{team_project_id}",
    )


async def notify_fullstack_decided(db: AsyncSession, student_id: int, passed: bool) -> Optional[Notification]:
    return await _emit(
        db, student_id, type="fullstack_result", tone=("cert" if passed else "bad"),
        title="Full Stack", extra=("passed" if passed else "failed"),
        link="/student/team-projects",
    )


async def notify_games_unlocked(db: AsyncSession, student_id: int) -> Optional[Notification]:
    """Fired when a student meets the daily quota and the leisure sections
    unlock — rendered as the celebratory "Games Unlocked 🎮" toast."""
    return await _emit(
        db, student_id, type="games_unlocked", tone="star", title="",
        icon="🎮", link="/student/duel",
    )


async def notify_daily_complete(db: AsyncSession, student_id: int, bonus: int) -> Optional[Notification]:
    """Reward note when a student meets today's daily quota — "Kunlik vazifa
    bajarildi! +N ball 🎯"."""
    return await _emit(
        db, student_id, type="daily_complete", tone="star", title="",
        points=bonus, icon="🎯", link="/student/daily-rules",
    )


async def notify_teacher_penalty(
    db: AsyncSession, student_id: int, *, amount: int, penalty_type: str,
    comment: Optional[str], points_after: int,
) -> Optional[Notification]:
    """Tell the student a teacher docked their profile points as a penalty.

    Carries every detail so the student knows exactly what happened and why:
    the docked amount (as negative ``points``), the reason category (``extra`` =
    one of PENALTY_TYPES, localized on the client), the teacher's free-text note
    (``body``), and where their new balance landed. Deep-links to the rankings
    page where the drop is visible.
    """
    return await _emit(
        db, student_id, type="teacher_penalty", tone="bad", title="",
        body=(comment[:500] if comment else None),
        extra=(penalty_type or "other")[:60],
        points=-abs(amount or 0),
        icon="⚠️", link="/student/rankings",
    )


async def notify_penalty_reverted(
    db: AsyncSession, student_id: int, *, refunded: int, penalty_type: str,
) -> Optional[Notification]:
    """Tell the student a teacher took a penalty back; ``points`` is the rating given back."""
    return await _emit(
        db, student_id, type="penalty_reverted", tone="ok", title="",
        extra=(penalty_type or "other")[:60],
        points=abs(refunded or 0),
        icon="↩️", link="/student/rankings",
    )


async def notify_quota_shield_used(
    db: AsyncSession, student_id: int, *, penalty_saved: int, streak_length: int,
) -> Optional[Notification]:
    """A quota shield was spent at end of day: no penalty, streak kept. `extra` carries the kept streak length."""
    return await _emit(
        db, student_id, type="quota_shield_used", tone="ok", title="",
        extra=str(streak_length or 0), points=0,
        icon="🛡️", link="/student/daily-rules",
    )


async def notify_quota_reminder(db: AsyncSession, student_id: int, *, remaining: int,
                                enforcing: bool, penalty_per_lesson: int) -> Optional[Notification]:
    """Hourly "finish your quota" nudge. The dynamic count lives in `title` (the
    toast renders a static heading from NOTE_HEADING plus this title); the body
    threatens the penalty only on enforcing days."""
    title = f"Bugun yana {remaining} ta dars qoldi — o'yinlar yopiq"
    body = (f"Tugamasa −{remaining * penalty_per_lesson} ball yechiladi."
            if enforcing else "Kunlik normani bajar — o'yinlar ochiladi 🎮")
    return await _emit(
        db, student_id, type="quota_reminder", tone="wait", title=title, body=body,
        icon="⏰", link="/student/daily-rules",
    )


# ── teacher code tasks ───────────────────────────────────────────────────────

async def notify_code_task_assigned(db: AsyncSession, task) -> Optional[Notification]:
    """Tell the student a teacher gave them a coding task (the title is the task's, localized text lives on the client)."""
    return await _emit(
        db, task.student_id, type="code_task_assigned", tone="wait", title=task.title,
        icon="📝", link=f"/student/code-tasks/{task.id}",
    )


async def notify_code_task_graded(db: AsyncSession, task) -> Optional[Notification]:
    """The teacher graded the task: `points` is what was earned, `extra` the task's maximum, `body` the teacher's note."""
    return await _emit(
        db, task.student_id, type="code_task_graded", tone="ok", title=task.title,
        body=(task.teacher_feedback or None), extra=str(task.max_points), points=task.graded_points or 0,
        icon="✅", link=f"/student/code-tasks/{task.id}",
    )


async def notify_code_task_returned(db: AsyncSession, task, feedback: str) -> Optional[Notification]:
    """The teacher sent the attempt back for another go; `body` says what to change."""
    return await _emit(
        db, task.student_id, type="code_task_returned", tone="bad", title=task.title,
        body=(feedback or None), icon="↩️", link=f"/student/code-tasks/{task.id}",
    )


async def notify_code_task_submitted(db: AsyncSession, task, student_name: str) -> Optional[Notification]:
    """To the TEACHER: a student handed in code. The teacher notifications page shows title/body as stored (Uzbek)."""
    return await _emit(
        db, task.teacher_id, type="code_task_submitted", tone="wait",
        title=f"{student_name}: «{task.title}»", body="Kod topshirildi va tekshirishni kutmoqda",
        icon="📝", link=f"/teacher/students/{task.student_id}?tab=tasks",
    )
