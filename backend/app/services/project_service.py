import json
import logging
from datetime import timedelta, timezone
from typing import Optional

from app.utils.datetime_utils import utcnow

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException

from app.models.project import Project, ProjectLike
from app.models.submission import Submission
from app.models.user import Student
from app.schemas.project import ProjectCreate, ProjectUpdate

logger = logging.getLogger(__name__)


# Minimum project score (0-100) to consider a submission "passing".
# Mirrors PROJECT_PASS_THRESHOLD in app/api/v1/endpoints/lessons.py.
PROJECT_PASS_THRESHOLD = 75

# create_project() marks a lesson-linked, github-url project "Submitted"
# immediately on creation (see the github_url branch below) so the UI has
# something to show right away, relying on a SEPARATE submit_project()
# call to actually set submitted_at and trigger AI review. If that second
# call never completes — dropped connection, closed tab between the two
# sequential requests the frontend makes for one "submit" click — the
# project is left at status="Submitted" with submitted_at permanently
# NULL: indistinguishable from a genuinely-in-review submission to a plain
# status check, and (before this) blocking the student from ever
# resubmitting via the guard in create_project() below. Give it a short
# grace period — comfortably longer than one HTTP round trip, far shorter
# than the AI review that only ever starts once submitted_at IS set —
# before treating it as orphaned rather than still in flight.
ORPHANED_SUBMIT_GRACE_MINUTES = 2


def is_orphaned_submission(project: Optional[Project]) -> bool:
    """True if `project` looks like a half-finished submit_project() call
    that never completed, rather than a genuine pending review."""
    if project is None or project.status != "Submitted" or project.submitted_at is not None:
        return False
    reference = project.created_at or project.updated_at
    if reference is None:
        return False
    # created_at/updated_at/submitted_at are all DateTime(timezone=True) —
    # compare aware-to-aware directly. Defensive fallback for a pre-existing
    # row that's somehow still naive (e.g. written before this module's
    # other utcnow() calls were made tz-aware): treat it as UTC, this
    # module's own long-standing convention, rather than crashing on a
    # naive/aware subtraction.
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    return (utcnow() - reference) > timedelta(minutes=ORPHANED_SUBMIT_GRACE_MINUTES)


class ProjectService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_project(self, student_id: int, data: ProjectCreate) -> Project:
        data_dict = data.dict()
        lesson_id = data_dict.pop("lesson_id", None)

        techs = data_dict.get("technologies_used")
        if techs is not None:
            if isinstance(techs, list):
                data_dict["technologies_used"] = ",".join(techs)

        if "difficulty_level" in data_dict and hasattr(data_dict["difficulty_level"], "value"):
            data_dict["difficulty_level"] = data_dict["difficulty_level"].value

        # Lesson-scoped path: enforce re-submission rules. Pending and passing
        # submissions are locked; failed/rejected ones are replaced.
        existing_sub = None
        if lesson_id is not None:
            sub_res = await self.db.execute(
                select(Submission).where(
                    Submission.lesson_id == lesson_id,
                    Submission.student_id == student_id,
                )
            )
            existing_sub = sub_res.scalar_one_or_none()
            if existing_sub is not None:
                old_proj_res = await self.db.execute(
                    select(Project).where(Project.id == existing_sub.project_id)
                )
                old_project = old_proj_res.scalar_one_or_none()
                old_status = old_project.status if old_project else existing_sub.status
                old_points = old_project.points_earned if old_project else 0

                if old_status == "Submitted" and not is_orphaned_submission(old_project):
                    raise HTTPException(
                        status_code=400,
                        detail="Loyihangiz hali tekshirilmoqda — natijani kuting",
                    )
                if old_status == "Approved" and old_points >= PROJECT_PASS_THRESHOLD:
                    raise HTTPException(
                        status_code=400,
                        detail="Bu dars allaqachon muvaffaqiyatli topshirilgan",
                    )

                # Resubmit: reverse the previously awarded points before
                # replacing the project so the next review doesn't double-count.
                # Only do this if the old project was actually Approved — points
                # are only credited to the wallet on Approved projects (score
                # ≥ 75); a Rejected project's points_earned is stored for
                # display but was NEVER added to the student's balance, so
                # reversing it here would wrongly drain points the student
                # never received. Use revoke_earned_points (not
                # subtract_points_from_student) because the original award
                # bumped both total_points and lifetime_points.
                if old_points > 0 and old_status == "Approved":
                    from app.services.ranking_service import RankingService
                    await RankingService(self.db).revoke_earned_points(
                        student_id, old_points
                    )

                # Drop the old submission first (its FK points at the old
                # project, which we're about to delete).
                await self.db.delete(existing_sub)
                if old_project is not None:
                    await self.db.delete(old_project)
                await self.db.flush()

        new_project = Project(**data_dict, student_id=student_id)
        # When submitted through a lesson, immediately mark as Submitted so the
        # separate /submit call is not load-bearing. This prevents projects from
        # being permanently stuck in Draft if that second request fails.
        if lesson_id is not None and new_project.github_url:
            new_project.status = "Submitted"
        self.db.add(new_project)
        await self.db.flush()

        if lesson_id is not None:
            self.db.add(Submission(
                lesson_id=lesson_id,
                student_id=student_id,
                project_id=new_project.id,
                status=new_project.status,
                github_url=new_project.github_url,
                live_demo_url=new_project.live_demo_url,
                description=new_project.description,
                submitted_at=utcnow(),
                created_at=utcnow(),
                updated_at=utcnow(),
            ))

        await self.db.commit()
        await self.db.refresh(new_project)
        return new_project

    async def get_project(self, project_id: int) -> Optional[Project]:
        result = await self.db.execute(
            select(Project)
            .options(selectinload(Project.student))
            .where(Project.id == project_id)
        )
        return result.scalar_one_or_none()

    async def get_all_projects(self, skip: int = 0, limit: int = 10):
        result = await self.db.execute(
            select(Project)
            .options(selectinload(Project.student))
            .order_by(Project.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()

    async def get_all_projects_by_student(self, student_id: int):
        result = await self.db.execute(
            select(Project).where(Project.student_id == student_id)
        )
        return result.scalars().all()

    async def update_project(self, project_id: int, student_id: int, data: ProjectUpdate) -> Project:
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if project.student_id != student_id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")
        update_data = data.dict(exclude_unset=True)
        if "technologies_used" in update_data and isinstance(update_data["technologies_used"], list):
            update_data["technologies_used"] = ",".join(update_data["technologies_used"])
        for key, value in update_data.items():
            setattr(project, key, value)
        project.updated_at = utcnow()
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def delete_project(self, project_id: int, student_id: int) -> None:
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if project.student_id != student_id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")

        # Deleting an Approved project must fully undo what passing it granted,
        # or a student can farm: submit → Approved → delete → resubmit the same
        # lesson → granted again (deleting removes the Submission that would
        # otherwise block re-submit, and used to leave the points + unlock
        # behind). Passing a project credits TWO things (see
        # ai_review_service): the score `points_earned`, and — when the
        # LessonCompletion is first created — the lesson's `points_reward`
        # bonus. Reverse both, and remove the completion so the lesson re-locks.
        # Rejected projects never credited the wallet or created a completion,
        # so only act for Approved.
        if project.status == "Approved":
            from app.services.ranking_service import RankingService
            from app.models.lesson import LessonCompletion, Lesson
            ranking = RankingService(self.db)

            # A team final never got the ordinary award (ai_review_service.
            # is_team_final_project), so there is nothing to take back.
            from app.services.ai_review_service import is_team_final_project
            if (project.points_earned or 0) > 0 and not await is_team_final_project(self.db, project.id):
                await ranking.revoke_earned_points(student_id, project.points_earned)

            sub_res = await self.db.execute(
                select(Submission).where(Submission.project_id == project_id)
            )
            sub = sub_res.scalar_one_or_none()
            if sub is not None and sub.lesson_id is not None:
                comp_res = await self.db.execute(
                    select(LessonCompletion).where(
                        LessonCompletion.student_id == student_id,
                        LessonCompletion.lesson_id == sub.lesson_id,
                    )
                )
                completion = comp_res.scalar_one_or_none()
                if completion is not None:
                    lesson = (await self.db.execute(
                        select(Lesson).where(Lesson.id == sub.lesson_id)
                    )).scalar_one_or_none()
                    reward = (getattr(lesson, "points_reward", 0) or 0) if lesson else 0
                    if reward > 0:
                        await ranking.revoke_earned_points(student_id, reward)
                    await self.db.delete(completion)

        await self.db.delete(project)
        await self.db.commit()

    async def submit_project(self, project_id: int, student_id: int):
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if project.student_id != student_id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")
        # ZIP upload path already ran AI review and set status/reviewed_at.
        # Re-submitting would clobber the reviewed status back to "Submitted"
        # and then be permanently blocked by the reviewed_at guard in ai_review_service.
        if project.reviewed_at is not None and project.status in ("Approved", "Rejected"):
            return project
        project.status = "Submitted"
        project.submitted_at = utcnow()

        # Keep submission.status in sync so the teacher review and student
        # MyProjects views agree on the status.
        sub_res = await self.db.execute(
            select(Submission).where(Submission.project_id == project_id)
        )
        linked_sub = sub_res.scalar_one_or_none()
        if linked_sub is not None:
            linked_sub.status = "Submitted"

        await self.db.commit()
        await self.db.refresh(project)

        # Auto-trigger AI review when student submits from the lesson page.
        # raise_on_error=False so a failed/missing AI never blocks the
        # submission itself — the project is already marked Submitted and
        # the student can manually retry from MyProjects later. On success,
        # the AI writes status=Approved + grade + points back to the same
        # Project row, so the refreshed project below carries the grade.
        # Local import avoids circular dependency (ai_review_service imports
        # RankingService which lives elsewhere; cleaner to defer).
        #
        # IMPORTANT — Team Projects depends on this call staying
        # synchronous (an `await` that returns only once review is done,
        # in this same request/session). team_project.py::finalize_team
        # calls this same submit_project() and then immediately checks
        # `project.reviewed_at is not None` to decide whether to award
        # points and mark the team "reviewed" — nothing enforces that
        # dependency here, so if this call is ever made async/backgrounded
        # (a task queue, a webhook callback, etc.), finalize_team's check
        # will just always read False and point-awarding goes silently
        # quiet, with no error anywhere. Grep for "runs the AI review
        # SYNCHRONOUSLY" in team_project.py before changing this.
        from app.services.ai_review_service import run_ai_review_for_project
        try:
            ai_result = await run_ai_review_for_project(
                self.db, project, raise_on_error=False,
            )
            if ai_result.get("success"):
                logger.info(
                    "[ai-auto] project=%d graded %s/%d via %s",
                    project.id, ai_result.get("grade"),
                    ai_result.get("new_points"), ai_result.get("provider"),
                )
            elif not ai_result.get("success"):
                reason = ai_result.get("reason", "AI tekshirish muvaffaqiyatsiz")
                http_status = ai_result.get("http_status", 0)
                # 400 with "allaqachon baholangan" = already reviewed (double-submit
                # race). The first request already set the correct status/grade —
                # do NOT override it with "Rejected" here.
                if http_status == 400 and project.reviewed_at is not None:
                    logger.info(
                        "[ai-auto] project=%d already reviewed, skipping override", project.id
                    )
                elif http_status == 400:
                    # Genuine content problem (bad URL, empty/unreadable repo,
                    # etc.) — the student needs to actually fix something.
                    # Reset to "Rejected" so they can fix and re-submit.
                    project.status = "Rejected"
                    project.instructor_feedback = reason
                    await self.db.commit()
                    logger.warning(
                        "[ai-auto] project=%d failed, set Rejected: %s", project.id, reason
                    )
                else:
                    # Transient infrastructure failure (502 provider chain
                    # down, 429 daily cap, 503 AI disabled) — nothing wrong
                    # with the submission itself. Leave status="Submitted"
                    # so it stays visible for retry instead of falsely
                    # telling the student their project was rejected.
                    project.instructor_feedback = reason
                    await self.db.commit()
                    logger.warning(
                        "[ai-auto] project=%d AI unavailable (http=%d), left Submitted: %s",
                        project.id, http_status, reason
                    )
            await self.db.refresh(project)
        except Exception as e:
            # Defense in depth — any unhandled exception in the AI path
            # gets logged but never propagates. The submission stands.
            logger.warning("[ai-auto] project=%d unhandled error: %s",
                           project.id, e)

        # Real-time: notify the student of the AI verdict (approved/rejected).
        # Skipped for a still-"Submitted" project (AI unavailable) — the
        # student just submitted and would only get noise.
        if (project.status or "").lower() in ("approved", "reviewed", "rejected"):
            from app.services import notification_service
            await notification_service.notify_project_reviewed(self.db, project)

        return project

    async def review_project(self, project_id: int, feedback: str, grade: str, points: int) -> Project:
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")

        old_points = project.points_earned or 0
        old_status = project.status

        project.instructor_feedback = feedback
        project.grade = grade
        project.points_earned = points
        project.status = "Approved"
        project.reviewed_at = utcnow()

        student_result = await self.db.execute(
            select(Student).where(Student.id == project.student_id)
        )
        student = student_result.scalar_one_or_none()
        if student:
            from app.services.ranking_service import RankingService
            ranking_service = RankingService(self.db)
            # Reverse whatever the student was previously credited (AI or
            # earlier teacher review) before adding the new teacher score.
            # Only if old_status was Approved — points are only credited to
            # the wallet on Approved projects, so reversing a Rejected
            # project's stored (never-credited) points_earned would wrongly
            # drain the student's balance. Use revoke_earned_points (not
            # subtract_points_from_student) so lifetime_points/leaderboard
            # are reversed too, not just the spendable balance.
            if old_points > 0 and old_status == "Approved":
                await ranking_service.revoke_earned_points(student.id, old_points)
            if points > 0:
                await ranking_service.add_points_to_student(student.id, points)

        await self.db.commit()
        await self.db.refresh(project)

        # Real-time: notify the student their project was approved.
        from app.services import notification_service
        await notification_service.notify_project_reviewed(self.db, project)
        return project

    async def update_status(self, project_id: int, status: str) -> Project:
        allowed = ["Draft", "Submitted", "Under Review", "Approved", "Rejected"]
        if status not in allowed:
            raise HTTPException(status_code=400, detail=f"Status must be one of: {allowed}")
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        project.status = status
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def update_grade(self, project_id: int, grade: str) -> Project:
        allowed = ["A", "B", "C", "D", "F"]
        if grade not in allowed:
            raise HTTPException(status_code=400, detail=f"Grade must be one of: {allowed}")
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        project.grade = grade
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def update_comment(self, project_id: int, student_id: int, comment: str) -> Project:
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if project.student_id != student_id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")
        project.instructor_feedback = comment
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def update_difficulty(self, project_id: int, difficulty: str) -> Project:
        allowed = ["Easy", "Medium", "Hard"]
        if difficulty not in allowed:
            raise HTTPException(status_code=400, detail=f"Difficulty must be one of: {allowed}")
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        project.difficulty_level = difficulty
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def update_file(self, project_id: int, student_id: int, file_url: str) -> Project:
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if project.student_id != student_id:
            raise HTTPException(status_code=403, detail="Ruxsat yo'q")
        project.project_files = file_url
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def _count_project_likes(self, project_id: int) -> int:
        result = await self.db.execute(
            select(func.count())
            .select_from(ProjectLike)
            .where(ProjectLike.project_id == project_id)
        )
        return result.scalar_one()

    async def like_project(self, project_id: int, student_id: int = None) -> Project:
        """Like a project.

        Self-likes are blocked (unchanged). Per-student dedup is enforced
        by `ProjectLike`'s unique constraint on (student_id, project_id):
        a repeat like from the same student is a clean no-op — no second
        row, no double-counted `likes_count`, and (via the pre-check plus
        the IntegrityError fallback for a genuine concurrent race) never
        a 500.

        `likes_count` is recomputed from `project_likes` rather than
        incremented in place — that keeps it always exactly correct with
        no risk of drifting from the real row count, and a COUNT over
        one project's likes is cheap (like volume per project is small).
        """
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")
        if student_id is not None and project.student_id == student_id:
            raise HTTPException(status_code=400, detail="O'z loyihangizga like bosa olmaysiz")

        if student_id is not None:
            existing = await self.db.execute(
                select(ProjectLike).where(
                    ProjectLike.student_id == student_id,
                    ProjectLike.project_id == project_id,
                )
            )
            if existing.scalar_one_or_none() is None:
                self.db.add(ProjectLike(student_id=student_id, project_id=project_id))
                try:
                    await self.db.commit()
                except IntegrityError:
                    # Two concurrent likes from the same student both passed
                    # the pre-check above; the unique constraint caught the
                    # duplicate insert. Treat it exactly like the
                    # already-liked no-op path instead of a 500.
                    await self.db.rollback()

        project = await self.get_project(project_id)
        project.likes_count = await self._count_project_likes(project_id)
        await self.db.commit()
        await self.db.refresh(project)
        return project

    async def unlike_project(self, project_id: int, student_id: int) -> Project:
        """Remove a like. Unliking something never liked is a no-op, not
        an error — `likes_count` never goes negative because it's always
        recomputed from `project_likes`, never decremented blindly."""
        project = await self.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Loyiha topilmadi")

        result = await self.db.execute(
            select(ProjectLike).where(
                ProjectLike.student_id == student_id,
                ProjectLike.project_id == project_id,
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            await self.db.delete(existing)
            await self.db.flush()

        project.likes_count = await self._count_project_likes(project_id)
        await self.db.commit()
        await self.db.refresh(project)
        return project
