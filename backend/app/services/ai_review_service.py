"""Core AI-review pipeline.

Two callers:
  1) POST /v1/ai/{project_id}/ai-review            — manual student trigger
  2) POST /v1/project/{project_id}/submit          — auto-trigger on submit

Both share this service so behavior stays in lockstep. The only knob is
`raise_on_error`: the manual endpoint raises HTTPException for any 4xx/5xx
condition so the student sees a clean error; the auto-trigger swallows
errors and returns {'success': False, 'reason': ...} so a flaky AI
provider never blocks lesson submission.
"""
from __future__ import annotations

from app.services.file_format_check import apply_to_review, snapshot_format_warnings
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.project import Project
from app.models.team_project import TeamProjectTeam
from app.services.github_repo_service import (
    fetch_github_snapshot,
    fetch_zip_snapshot,
    parse_github_url,
)
from app.services.grok_service import analyze_project_with_grok
from app.services.integrity_check import check_submission_integrity
from app.services.submission_violations import (
    REPEATED_REJECTIONS_LIMIT, ban_notice, reason_text, recent_rejections, record_violation,
)
from app.services.lesson_context_resolver import load_lesson_context_for_project
from app.services.ranking_service import RankingService
from app.services.sample_copy_check import check_against_sample, load_lesson_sample_code
from app.models.submission import Submission
from app.models.lesson import LessonCompletion

logger = logging.getLogger(__name__)

# Capstone courses ("Capstone: To'liq Stack Loyiha" / Django+React+Bot /
# Flask+JS+Bot / TypeScript Full-Stack) are multi-service repos (backend/,
# frontend/, bot/ as separate top-level dirs), not the single-file lesson
# exercises the default GitHub-snapshot budget was tuned for. Any project
# submitted against a lesson in one of these courses gets the wider
# file/byte budget and directory-aware selection — see github_repo_service.
CAPSTONE_COURSE_IDS = {86, 88, 90, 92}


def _utc_day_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def count_reviews_today(db: AsyncSession, student_id: int) -> int:
    """How many AI reviews this student has consumed in the current UTC day.

    Counts any project with reviewed_at within today. Manual + auto-trigger
    share the same quota; the auto-trigger is naturally bounded by the
    per-lesson unique submission constraint, so this mostly caps abuse via
    the manual button.
    """
    start = _utc_day_start()
    end = start + timedelta(days=1)
    result = await db.execute(
        select(func.count(Project.id)).where(
            Project.student_id == student_id,
            Project.reviewed_at >= start,
            Project.reviewed_at < end,
        )
    )
    return int(result.scalar() or 0)


class _SkipReview(Exception):
    """Internal: AI review can't run — surfaced as 400/429/502 or swallowed."""
    def __init__(self, http_status: int, detail: str):
        self.http_status = http_status
        self.detail = detail
        super().__init__(detail)


async def is_team_final_project(db: AsyncSession, project_id: int) -> bool:
    """True when this Project is a team project's final submission. Those are
    paid through team_project_points_service, never with the ordinary project
    award, so nothing may add or revoke project.points_earned for them."""
    return (await db.execute(
        select(TeamProjectTeam.id).where(TeamProjectTeam.final_project_id == project_id).limit(1)
    )).scalar_one_or_none() is not None


async def run_ai_review_for_project(
        db: AsyncSession,
        project: Project,
        *,
        raise_on_error: bool = True,
        skip_integrity_check: bool = False,
) -> dict:
    """Run the full pipeline for one project.

    Args:
        db: active async session — caller manages the outer transaction.
            This function commits its own writes.
        project: the Project row to review. Must already exist with at
            least one of github_url / project_files set, otherwise the
            review is skipped.
        raise_on_error: If True (manual button), raises HTTPException for
            any failure path so the endpoint returns the right status
            code. If False (auto-trigger), returns a dict with
            success=False so the caller can keep going.

    Returns:
        On success: {success: True, grade, points, feedback, strengths,
            improvements, summary, provider, source, files_reviewed,
            authorship, old_points, new_points, reviews_remaining_today}
        On skipped (only when raise_on_error=False):
            {success: False, reason: str, http_status: int}

    IMPORTANT — this function runs SYNCHRONOUSLY (awaited inline, not
    backgrounded) everywhere it's called today. team_project.py's
    finalize_team relies on exactly that: it calls
    project_service.submit_project(...) (which calls this) and then
    immediately checks project.reviewed_at/grade to decide whether to
    award team-project points, with no polling or callback — nothing
    else tells it the review finished. That dependency is implicit, not
    enforced by any type or interface here. If this function (or
    submit_project's call to it) is ever made async/backgrounded/queued,
    finalize_team's points-awarding will go quiet with no error: it will
    just stop awarding points, since reviewed_at will still be None right
    after submit_project returns. Grep for this function's name in
    team_project.py before changing its call timing.
    """
    if settings.MAX_AI_REVIEWS_PER_DAY <= 0:
        return _fail(raise_on_error, status.HTTP_503_SERVICE_UNAVAILABLE,
                     "AI baholash hozircha o'chirilgan")

    # Block re-review on reviewed_at (not just status="Approved"). Prevents
    # bypass via re-submission cycles that change status but leave the
    # original AI review timestamp in place.
    if project.reviewed_at is not None:
        return _fail(raise_on_error, 400,
                     "Bu loyiha allaqachon baholangan, qayta AI baholash mumkin emas")

    # Source dispatch: prefer GitHub URL (richer signal); fall back to ZIP.
    source: str
    if project.github_url:
        if parse_github_url(project.github_url) is None:
            return _fail(raise_on_error, 400,
                         "GitHub URL formati noto'g'ri "
                         "(faqat https://github.com/owner/repo)")
        source = "github"
    elif project.project_files:
        source = "zip"
    else:
        return _fail(raise_on_error, 400,
                     "AI baholash uchun GitHub URL yoki ZIP fayl kerak")

    # Daily cap is a backstop against abuse — covers both manual triggers
    # and auto-triggers. With the per-project block above and per-lesson
    # unique submission constraint elsewhere, abuse paths are narrow.
    used_today = await count_reviews_today(db, project.student_id)
    if used_today >= settings.MAX_AI_REVIEWS_PER_DAY:
        return _fail(raise_on_error, status.HTTP_429_TOO_MANY_REQUESTS,
                     f"Bugun AI baholash limiti tugadi "
                     f"({settings.MAX_AI_REVIEWS_PER_DAY}/kun). "
                     f"Ertaga qayta urinib ko'ring.")

    # Lesson + course context — without this the AI grader uses a generic
    # persona and HTML/CSS submissions get reviewed against an invented
    # Python/Flask-style rubric. Returns None for standalone projects
    # (no Submission row); the AI then falls back to "dasturlash o'qituvchisi".
    # Loaded before the snapshot fetch so course_id can select the
    # capstone-tuned file/byte budget below.
    lesson_context = await load_lesson_context_for_project(
        db, project_id=project.id
    )
    is_capstone = bool(
        lesson_context and lesson_context.get("course_id") in CAPSTONE_COURSE_IDS
    )

    # Real code, not just metadata. If snapshot can't be built, refuse the
    # AI call entirely — no point spending tokens to hallucinate.
    if source == "github":
        snapshot = await fetch_github_snapshot(project.github_url, capstone=is_capstone)
        source_label = "GitHub repo"
    else:
        snapshot = fetch_zip_snapshot(project.project_files, capstone=is_capstone)
        source_label = "ZIP fayl"

    if not snapshot["exists"]:
        return _fail(raise_on_error, 400,
                     f"{source_label} o'qib bo'lmadi: "
                     f"{snapshot.get('error') or 'nomalum xato'}")
    if not snapshot["content_text"]:
        return _fail(raise_on_error, 400,
                     f"{source_label} bo'sh yoki o'qiladigan fayllar topilmadi")

    # Rule check (see integrity_check.py / submission_violations.py): copied
    # work, instructions aimed at the grader, or resending rejected code
    # unchanged is rejected here WITHOUT the AI, and the student is banned from
    # submitting for 20 minutes. Lesson projects only — standalone and team
    # projects keep their existing flow. Teachers' own re-grades skip it.
    violation = None
    if lesson_context and not skip_integrity_check:
        integrity = await check_submission_integrity(
            db, project,
            files_included=snapshot["files_included"],
            content_text=snapshot["content_text"],
        )
        violation = integrity.first

    # Deterministic copy check against the lesson's OWN sample project —
    # see sample_copy_check.py's module docstring for why this can't be
    # left to the AI grader alone (the sample necessarily satisfies the
    # lesson's own rubric perfectly, since we wrote it). Runs BEFORE the
    # AI call: if this is confirmed near-verbatim, there's no reason to
    # spend an AI call (or the student's daily quota slot) rubber-stamping
    # something we already know deterministically isn't their own work.
    # A synthetic `review` dict is built instead — everything below (points/
    # ranking/project fields/response shape) is shared with the real AI
    # path so the two can never drift out of sync.
    sample_code = await load_lesson_sample_code(
        db, lesson_context.get("lesson_id") if lesson_context else None
    )
    copy_check = check_against_sample(snapshot["content_text"], sample_code)

    if violation is None and copy_check.is_copy and lesson_context and not skip_integrity_check:
        violation = {
            "code": "sample_copy",
            "detail": f"Namuna kodi bilan {copy_check.ratio:.0%} mos",
        }

    if violation is not None and violation["code"] != "sample_copy":
        logger.info("[violation] project=%d code=%s", project.id, violation["code"])
        review = _violation_review(violation)
    elif copy_check.is_copy:
        logger.info(
            "[sample-copy] project=%d flagged, ratio=%.2f",
            project.id, copy_check.ratio,
        )
        review = {
            "grade": "F",
            "points": 0,
            "feedback": (
                "Bu loyiha darsning NAMUNA (sample) kodiga deyarli AYNAN bir xil "
                f"({copy_check.ratio:.0%} mos keladi). Namunani ko'chirib "
                "yuborish o'rniga, topshiriqni o'zingiz mustaqil bajarib qayta "
                "yuboring — namunadagi g'oyani tushunib, o'zingizning "
                "yechimingizni yozing."
            ),
            "strengths": [],
            "improvements": [
                "Namuna loyihani nusxalash o'rniga, dars mavzusini o'zingiz "
                "qanday tushunganingizni ko'rsatadigan mustaqil kod yozing.",
            ],
            "bugs": [],
            "summary": "Topshiriq darsning namuna kodi bilan deyarli bir xil — mustaqil ishlanmagan.",
            "provider": None,
            "sample_copy_flagged": True,
            "sample_similarity_ratio": round(copy_check.ratio, 3),
        }
    else:
        repo_summary = (
            f"manba={source_label}, "
            f"default_branch={snapshot['default_branch']}, "
            f"jami fayl soni={snapshot['file_count']}, "
            f"kiritildi ({len(snapshot['files_included'])}): "
            f"{', '.join(snapshot['files_included'])}"
            + (" [truncated]" if snapshot["truncated"] else "")
        )

        technologies = (project.technologies_used.split(",")
                        if project.technologies_used else [])

        format_warnings = snapshot_format_warnings(snapshot)
        review = await analyze_project_with_grok(
            title=project.title,
            description=project.description or "",
            github_url=project.github_url or f"(ZIP: {project.project_files})",
            technologies=technologies,
            difficulty_level=str(project.difficulty_level or "Easy"),
            repo_content=snapshot["content_text"],
            repo_summary=repo_summary,
            authorship=snapshot.get("authorship"),
            lesson_context=lesson_context,
            format_warnings=format_warnings,
        )
        if not review.get("error"):
            apply_to_review(review, format_warnings)

        # AI call failed (all providers down, rate-limited, no key, etc.).
        # Do NOT write to DB — project stays "Submitted" for teacher manual review.
        if review.get("error"):
            raw = review.get("feedback") or ""
            if "429" in raw or "rate" in raw.lower():
                friendly = (
                    "AI baholash vaqtincha mavjud emas (limit tugagan). "
                    "O'qituvchi loyihangizni tez orada baholaydi."
                )
            else:
                friendly = (
                    "AI baholash vaqtincha ishlamayapti. "
                    "O'qituvchi loyihangizni tez orada baholaydi."
                )
            return _fail(raise_on_error, status.HTTP_502_BAD_GATEWAY, friendly)

    # Default to 0 (NOT 60) — malformed AI response must never grant free points.
    new_points = int(review.get("points", 0) or 0)
    new_points = max(0, min(100, new_points))

    old_points = project.points_earned or 0
    old_status = project.status
    ranking_service = RankingService(db)
    # Only reverse if the project was previously Approved — points are only
    # awarded on Approved projects (score ≥ 75), so reversing on a Rejected
    # project would deduct points that were never actually granted.
    # Use revoke_earned_points (not subtract_points_from_student) because the
    # original award via add_points_to_student bumped BOTH total_points and
    # lifetime_points — reversing only total_points would leave lifetime_points
    # (and the leaderboard, which mirrors it) permanently inflated by old_points
    # on every re-review cycle.
    # A team project's final Project belongs to the lead, but the team is paid
    # through team_project_points_service (piece points, lead bonus, team
    # bonus). The ordinary project award on top of that paid the lead twice,
    # so team finals neither get it nor have it revoked on re-review.
    is_team_final = await is_team_final_project(db, project.id)
    if not is_team_final and old_points > 0 and old_status == "Approved":
        await ranking_service.revoke_earned_points(
            project.student_id, old_points)
    # Only award points for passing projects (≥75). Rejected submissions
    # should not accumulate points — the student must fix and resubmit.
    if not is_team_final and new_points > 0 and new_points >= 75:
        await ranking_service.add_points_to_student(
            project.student_id, new_points)

    import json as _json

    project.instructor_feedback = review.get("feedback", "")
    project.grade = review.get("grade", "F")
    project.points_earned = new_points
    project.status = "Approved" if new_points >= 75 else "Rejected"
    project.reviewed_at = datetime.now(timezone.utc)

    # Ban: a rule violation, or the last of N rejections inside the window
    # (rejected projects skip the 10-minute cooldown, so without this a
    # student could probe the grader in an unlimited retry loop).
    ban_code = None
    ban_detail = None
    if violation is not None:
        ban_code, ban_detail = violation["code"], violation.get("detail")
    elif (project.status == "Rejected" and lesson_context and not skip_integrity_check
          and await recent_rejections(db, project.student_id) >= REPEATED_REJECTIONS_LIMIT):
        ban_code = "repeated_rejections"
    if ban_code is not None:
        await record_violation(
            db, student_id=project.student_id, project_id=project.id,
            code=ban_code, detail=ban_detail,
        )
        project.instructor_feedback = f"{project.instructor_feedback}\n\n{ban_notice(ban_code)}"
        review["feedback"] = project.instructor_feedback
        review["ban_code"] = ban_code

    strengths = review.get("strengths") or []
    improvements = review.get("improvements") or []
    bugs = review.get("bugs") or []
    project.ai_strengths = _json.dumps(strengths, ensure_ascii=False) if strengths else None
    project.ai_improvements = _json.dumps(improvements, ensure_ascii=False) if improvements else None
    project.ai_bugs = _json.dumps(bugs, ensure_ascii=False) if bugs else None

    # Award lesson completion only on a passing score. The LessonCompletion
    # row is the gate that unlocks the next lesson for the student, so it must
    # not be created on mere submission — only on approval (score ≥ 75).
    quota_completed = None   # (student_id, lesson_id) if a lesson was just completed here
    if new_points >= 75:
        sub_res = await db.execute(
            select(Submission).where(Submission.project_id == project.id)
        )
        submission = sub_res.scalar_one_or_none()
        if submission and submission.lesson_id:
            existing = await db.execute(
                select(LessonCompletion).where(
                    LessonCompletion.student_id == project.student_id,
                    LessonCompletion.lesson_id == submission.lesson_id,
                )
            )
            if not existing.scalar_one_or_none():
                from app.models.lesson import Lesson
                lesson_res = await db.execute(
                    select(Lesson).where(Lesson.id == submission.lesson_id)
                )
                lesson = lesson_res.scalar_one_or_none()
                db.add(LessonCompletion(
                    student_id=project.student_id,
                    lesson_id=submission.lesson_id,
                ))
                quota_completed = (project.student_id, submission.lesson_id)
                if lesson:
                    points_reward = getattr(lesson, "points_reward", 0) or 0
                    if points_reward > 0:
                        await ranking_service.add_points_to_student(
                            project.student_id, points_reward)

    await db.commit()

    # project approval completed a lesson → count it toward today's daily quota
    if quota_completed:
        from app.services import daily_quota_service
        await daily_quota_service.on_lesson_completed(db, quota_completed[0], quota_completed[1])
        from app.services.vocab_seed_service import seed_lesson_words
        await seed_lesson_words(quota_completed[0], quota_completed[1])

    # A ZIP project that arrived faster than anyone can write that much code (or a random
    # sample) gets a short quiz on its own code — a signal for the teacher, never a penalty.
    if new_points >= 75 and not skip_integrity_check:
        from app.services.code_check_service import files_from_snapshot_text, maybe_create_check
        await maybe_create_check(
            db, project,
            files=files_from_snapshot_text(snapshot["content_text"]) if source == "github" else None)

    authorship = snapshot.get("authorship") or {}
    return {
        "success": True,
        "project_id": project.id,
        "source": source,
        "old_points": old_points,
        "new_points": new_points,
        "reviews_remaining_today": max(
            0, settings.MAX_AI_REVIEWS_PER_DAY - used_today - 1
        ),
        "files_reviewed": snapshot["files_included"],
        "authorship": {
            "available": authorship.get("available", False),
            "is_fork": authorship.get("is_fork", False),
            "parent_repo": authorship.get("parent_repo"),
            "commit_count": authorship.get("commit_count"),
            "unique_authors": authorship.get("unique_authors"),
            "owner_is_contributor": authorship.get("owner_is_contributor"),
        },
        **{k: v for k, v in review.items() if k != "error"},
    }


def _violation_review(violation: dict) -> dict:
    """Synthetic review for a rule violation: rejected, 0 points, no AI call."""
    uz, ru = reason_text(violation["code"])
    return {
        "grade": "F",
        "points": 0,
        "feedback": (
            f"Loyiha rad etildi: {uz}.\n"
            f"Проект отклонён: {ru}.\n"
            f"({violation.get('detail') or ''})"
        ),
        "strengths": [],
        "improvements": [
            "Topshiriqni o'zingiz mustaqil bajarib yuboring. / "
            "Выполните задание самостоятельно и отправьте заново.",
        ],
        "bugs": [],
        "summary": f"Qoidabuzarlik: {uz}",
        "provider": None,
        "violation": violation["code"],
    }


def _fail(raise_on_error: bool, http_status: int, detail: str) -> dict:
    """Either raise an HTTPException or return a 'skipped' dict."""
    if raise_on_error:
        raise HTTPException(status_code=http_status, detail=detail)
    logger.info("[ai-auto] skipped (HTTP %d): %s", http_status, detail)
    return {"success": False, "reason": detail, "http_status": http_status}
