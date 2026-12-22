import logging
from urllib.parse import urlparse, urlunparse

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import text

from app.config import settings

logger = logging.getLogger(__name__)

_pool_options = (
    {
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_pre_ping": True,      # a connection the server dropped is replaced instead of failing a request
        "pool_recycle": 1800,
    }
    if settings.DATABASE_URL.startswith("postgresql")
    else {}                          # SQLite (tests) has its own pooling
)

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    future=True,
    **_pool_options,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=True,
)


def _safe_db_url() -> str:
    """Render DATABASE_URL without the password — safe to log."""
    try:
        parsed = urlparse(settings.DATABASE_URL)
        if parsed.password:
            netloc = parsed.netloc.replace(f":{parsed.password}@", ":***@")
            parsed = parsed._replace(netloc=netloc)
        return urlunparse(parsed)
    except Exception:
        return "<db url>"


async def init_db():
    """Verify DB connectivity and create any missing tables.

    create_all is idempotent — it only creates tables that don't exist. This is
    a defensive bootstrap so fresh deploys work even if the alembic chain is
    broken. Production should still rely on alembic for schema changes; this
    just prevents a 500 storm when an unmigrated table is queried.

    After create_all, we also reconcile a small set of indexes/constraints
    that were added to models *after* their tables were first created in
    prod (create_all does NOT touch existing tables). Each statement is
    idempotent so this is safe to run on every startup.
    """
    from app.db import base  # noqa: F401  ensure all models are registered
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
            await conn.run_sync(base.Base.metadata.create_all)
            await _reconcile_indexes(conn)
        await _reconcile_enum_values()
        logger.info("Database ready (%s)", _safe_db_url())
        print(" Database connection successful.")
    except Exception:
        logger.exception("Database connection failed for %s", _safe_db_url())
        print(" Database connection failed (see logs for details).")
        raise


# Postgres enum values added to a model AFTER the type shipped to prod. create_all never
# touches an existing type, so the value is missing and the first INSERT using it fails
# (team-project points were never awarded for exactly this reason — 2026-10-12).
_ENUM_VALUES = [
    ("wallet_ledger_reason", "earn_team_project"),
]


async def _reconcile_enum_values() -> None:
    """Idempotently add missing enum labels. Best-effort and isolated: it runs on its own
    autocommit connection so a failure can never take down startup."""
    if engine.dialect.name != "postgresql":
        return
    for type_name, label in _ENUM_VALUES:
        try:
            async with engine.connect() as conn:
                conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
                await conn.execute(text(f"ALTER TYPE {type_name} ADD VALUE IF NOT EXISTS '{label}'"))
        except Exception:
            logger.exception("could not add enum value %s.%s", type_name, label)


async def _reconcile_indexes(conn) -> None:
    """Idempotently add post-hoc indexes to tables that already exist.

    Add a new entry here when a model gains a UniqueConstraint or Index
    after the table has shipped to prod. Each statement must use
    IF NOT EXISTS so re-running on a clean DB is a no-op.
    """
    statements = [
        # 2026-11: summative attempts can point at a teacher-made set
        text("ALTER TABLE IF EXISTS summative_attempts ADD COLUMN IF NOT EXISTS set_id INTEGER"),
        text("CREATE INDEX IF NOT EXISTS ix_summative_attempts_set_id ON summative_attempts (set_id)"),
        text("ALTER TABLE IF EXISTS summative_sets ADD COLUMN IF NOT EXISTS question_count INTEGER NOT NULL DEFAULT 25"),
        text("ALTER TABLE IF EXISTS summative_sets ALTER COLUMN question_ids DROP NOT NULL"),
        text("ALTER TABLE IF EXISTS summative_sets ADD COLUMN IF NOT EXISTS quarter INTEGER NOT NULL DEFAULT 0"),
        # 2026-12: Turon calendar summatives (one attempt per student/quarter/kind)
        text("ALTER TABLE IF EXISTS summative_attempts ADD COLUMN IF NOT EXISTS quarter_key VARCHAR(16)"),
        text("ALTER TABLE IF EXISTS summative_attempts ADD COLUMN IF NOT EXISTS kind VARCHAR(16)"),
        text("ALTER TABLE IF EXISTS summative_attempts ADD COLUMN IF NOT EXISTS attempt_no INTEGER"),
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_summative_attempt_slot "
            "ON summative_attempts (student_id, quarter_key, kind, attempt_no)"
        ),
        # 2026-06-01: submissions(student_id, lesson_id) partial unique
        # to close the submit_lesson_project TOCTOU. Partial because
        # standalone (lesson_id IS NULL) projects can repeat.
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_submission_student_lesson "
            "ON submissions (student_id, lesson_id) "
            "WHERE lesson_id IS NOT NULL"
        ),
        # 2026-06-03: Increase lesson limits to 500
        text(
            "DO $$ BEGIN "
            "IF (SELECT character_maximum_length FROM information_schema.columns "
            "WHERE table_name = 'lessons' AND column_name = 'title') < 500 THEN "
            "ALTER TABLE lessons ALTER COLUMN title TYPE VARCHAR(500); "
            "END IF; "
            "IF (SELECT character_maximum_length FROM information_schema.columns "
            "WHERE table_name = 'lessons' AND column_name = 'chapter') < 500 THEN "
            "ALTER TABLE lessons ALTER COLUMN chapter TYPE VARCHAR(500); "
            "END IF; "
            "IF (SELECT character_maximum_length FROM information_schema.columns "
            "WHERE table_name = 'lessons' AND column_name = 'task_title') < 500 THEN "
            "ALTER TABLE lessons ALTER COLUMN task_title TYPE VARCHAR(500); "
            "END IF; "
            "END $$;"
        ),
        # 2026-07-20: split spendable balance (total_points) from career
        # total (lifetime_points). Existing prod rows are backfilled from
        # total_points so no student's rank/level moves at cutover.
        text(
            "ALTER TABLE students "
            "ADD COLUMN IF NOT EXISTS lifetime_points INTEGER NOT NULL DEFAULT 0"
        ),
        text(
            "UPDATE students SET lifetime_points = total_points "
            "WHERE lifetime_points = 0 AND total_points > 0"
        ),
        # 2026-08-01: bug-hunt question kind on game_questions. Additive —
        # existing rows default to 'quiz' so the quiz path is byte-identical.
        text(
            "ALTER TABLE game_questions "
            "ADD COLUMN IF NOT EXISTS question_kind VARCHAR(20) NOT NULL DEFAULT 'quiz'"
        ),
        text("ALTER TABLE game_questions ADD COLUMN IF NOT EXISTS code_snippet TEXT"),
        text("ALTER TABLE game_questions ADD COLUMN IF NOT EXISTS code_language VARCHAR(20)"),
        text("ALTER TABLE game_questions ADD COLUMN IF NOT EXISTS bug_line INTEGER"),
        text("ALTER TABLE game_questions ADD COLUMN IF NOT EXISTS bug_explanation TEXT"),
        text("ALTER TABLE game_questions ADD COLUMN IF NOT EXISTS bug_explanation_ru TEXT"),
        # 2026-08-02: bug-hunt kind on lesson_questions (the reusable per-lesson
        # bank, mirrors game_questions above) + relax quiz-only NOT NULLs so
        # bug_hunt rows can leave options/correct_option empty.
        text("ALTER TABLE lesson_questions ALTER COLUMN options DROP NOT NULL"),
        text("ALTER TABLE lesson_questions ALTER COLUMN correct_option DROP NOT NULL"),
        text(
            "ALTER TABLE lesson_questions "
            "ADD COLUMN IF NOT EXISTS question_kind VARCHAR(20) NOT NULL DEFAULT 'quiz'"
        ),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS code_snippet TEXT"),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS code_language VARCHAR(20)"),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS bug_line INTEGER"),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS distractor_lines JSON"),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS bug_explanation TEXT"),
        text("ALTER TABLE lesson_questions ADD COLUMN IF NOT EXISTS bug_explanation_ru TEXT"),
        # 2026-09-05: birth_date synced from gennis/turon (see
        # gennis_service.py) — student_platform never collected this
        # itself, so it's purely a mirror of upstream data, nullable.
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS birth_date DATE"),
        # 2026-10-08: demo accounts (see app/core/demo.py).
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE"),
        text("CREATE INDEX IF NOT EXISTS ix_students_is_demo ON students (is_demo)"),
        # 2026-09-06: ru renderings of early-learning content, picked by the
        # API when ?lang=ru is requested — see EarlyModule.title_ru's
        # docstring. Nullable; a missing translation falls back to uz.
        text("ALTER TABLE early_modules ADD COLUMN IF NOT EXISTS title_ru VARCHAR(150)"),
        text("ALTER TABLE early_modules ADD COLUMN IF NOT EXISTS description_ru TEXT"),
        text("ALTER TABLE early_activities ADD COLUMN IF NOT EXISTS title_ru VARCHAR(150)"),
        text("ALTER TABLE early_activities ADD COLUMN IF NOT EXISTS instruction_text_ru TEXT"),
        # 2026-10-02: Russian acceptance criteria on team-project tasks.
        text("ALTER TABLE team_project_tasks ADD COLUMN IF NOT EXISTS acceptance_criteria_ru_json TEXT"),
        # 2026-12-09: AI review attempt bookkeeping (attempt limit + visible failure).
        text("ALTER TABLE team_project_tasks ADD COLUMN IF NOT EXISTS review_attempts INTEGER NOT NULL DEFAULT 0"),
        text("ALTER TABLE team_project_tasks ADD COLUMN IF NOT EXISTS review_last_attempt_at TIMESTAMP WITH TIME ZONE"),
        text("ALTER TABLE team_project_tasks ADD COLUMN IF NOT EXISTS review_failed_at TIMESTAMP WITH TIME ZONE"),
        # 2026-12-11: teacher-written team projects — the ticked technologies (JSON). Nullable.
        text("ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS spec_json TEXT"),
        # 2026-12-14: Russian name and overview of a team project (app/services/team_project_ru.py). Nullable.
        text("ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS title_ru VARCHAR(300)"),
        text("ALTER TABLE IF EXISTS team_projects ADD COLUMN IF NOT EXISTS description_ru TEXT"),
        text("ALTER TABLE IF EXISTS team_project_teams ADD COLUMN IF NOT EXISTS project_title_ru VARCHAR(300)"),
        text("ALTER TABLE IF EXISTS team_project_teams ADD COLUMN IF NOT EXISTS project_description_ru TEXT"),
        # 2026-12-10: GitHub login on the profile (Full Stack "Git workflow"). Nullable; unique once set.
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS github_username VARCHAR(39)"),
        text("CREATE UNIQUE INDEX IF NOT EXISTS ux_students_github_username ON students (github_username)"),
        # 2026-12-09: skills a team-project submission proves (Full Stack phase 2). Nullable: old rows stay NULL.
        text("ALTER TABLE team_project_tasks ADD COLUMN IF NOT EXISTS skills_json TEXT"),
        # 2026-10-05: content fingerprint for cross-student duplicate detection.
        text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS content_fingerprint VARCHAR(64)"),
        text("CREATE INDEX IF NOT EXISTS ix_projects_content_fingerprint ON projects (content_fingerprint)"),
        # 2026-09-14: close the gennis/turon sync duplicate-row class of bug
        # (confirmed live: two Student rows both with turon_id=19042, one
        # synthetic-username, one real — corrupted a teacher's whole roster
        # sync and crashed login for every teacher with that student).
        # Partial (WHERE ... IS NOT NULL) because most students have NULL
        # for one or both of these — uniqueness only matters once a value
        # is actually set. gennis_service.py's _sync_container_student
        # already handles both the pre-existing-duplicate case (oldest row
        # wins) and the race this constraint newly makes possible (a
        # concurrent insert now raises IntegrityError instead of silently
        # duplicating — caught there and resolved to the winning row).
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_students_turon_id "
            "ON students (turon_id) WHERE turon_id IS NOT NULL"
        ),
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_students_gennis_id "
            "ON students (gennis_id) WHERE gennis_id IS NOT NULL"
        ),
        # 2026-10-09: gennis/turon students have no profile photo (no uploads, none
        # taken from the source) — drop the ones they had. The files stay on disk.
        text(
            "UPDATE students SET avatar_url = NULL "
            "WHERE avatar_url IS NOT NULL AND role = 'student' "
            "AND (gennis_id IS NOT NULL OR turon_id IS NOT NULL)"
        ),
        # 2026-10-10: daily-mission enhancements — completion bonus, rest days,
        # hourly reminder dedupe. create_all only CREATES missing tables, never
        # ALTERs an existing one, so the quota tables (shipped via create_all)
        # need these additive columns here. DEFAULT backfills the quota_config
        # id=1 singleton (get_config never re-seeds it) so the teacher defaults
        # go live without a redeploy.
        text("ALTER TABLE quota_config ADD COLUMN IF NOT EXISTS completion_bonus INTEGER NOT NULL DEFAULT 20"),
        text("ALTER TABLE quota_config ADD COLUMN IF NOT EXISTS rest_days VARCHAR(20) NOT NULL DEFAULT '5,6'"),
        text("ALTER TABLE student_daily_progress ADD COLUMN IF NOT EXISTS reminder_sent_at TIMESTAMPTZ"),
        text("ALTER TABLE student_daily_progress ADD COLUMN IF NOT EXISTS completion_bonus_awarded BOOLEAN NOT NULL DEFAULT FALSE"),
        text("ALTER TABLE student_daily_progress ADD COLUMN IF NOT EXISTS completion_bonus_points INTEGER NOT NULL DEFAULT 0"),
        # 2026-10-11: teachers can now give a NEGATIVE review score as a penalty.
        # points_applied tracks the amount actually docked/granted so a re-review
        # reverts exactly that. Nullable; backfilled once for already-reviewed
        # projects (Approved → the score was applied; otherwise nothing was).
        # The UPDATE only touches NULL rows, so it's safe to run every startup.
        text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS points_applied INTEGER"),
        # 2026-10-12: fixed API contract per team project team (planning redesign, stage 2).
        text("ALTER TABLE team_project_teams ADD COLUMN IF NOT EXISTS shared_contract_json TEXT"),
        text("ALTER TABLE team_project_teams ADD COLUMN IF NOT EXISTS unmet_lessons_json TEXT"),
        # 2026-12-11: teacher closes a team early («Jamoani yopish»).
        text("ALTER TABLE team_project_teams ADD COLUMN IF NOT EXISTS closed_at TIMESTAMP WITH TIME ZONE"),
        # 2026-12-14: last login / last seen per user (app/services/presence.py); empty until used.
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP WITH TIME ZONE"),
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP WITH TIME ZONE"),
        # 2026-12-22: last week's points, snapshotted by the Monday reset (Telegram group weekly report).
        text("ALTER TABLE rankings ADD COLUMN IF NOT EXISTS last_week_points INTEGER"),
        # 2026-10-13: teachers archive team projects that are over.
        text("ALTER TABLE team_projects ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ"),
        # 2026-11-04: teachers can revert a penalty; wallet part is stored so the refund is exact.
        text("ALTER TABLE teacher_penalties ADD COLUMN IF NOT EXISTS wallet_deducted INTEGER"),
        text("ALTER TABLE teacher_penalties ADD COLUMN IF NOT EXISTS reverted_at TIMESTAMPTZ"),
        text("ALTER TABLE teacher_penalties ADD COLUMN IF NOT EXISTS reverted_by_id INTEGER REFERENCES students(id) ON DELETE SET NULL"),
        text("ALTER TABLE teacher_penalties ADD COLUMN IF NOT EXISTS refunded_points INTEGER"),
        text("ALTER TABLE teacher_penalties ADD COLUMN IF NOT EXISTS refunded_wallet INTEGER"),
        # 2026-11-10: lesson vocabulary is bilingual and can be AI-generated.
        text("ALTER TABLE lesson_vocabulary ADD COLUMN IF NOT EXISTS definition_ru TEXT"),
        text("ALTER TABLE lesson_vocabulary ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'manual'"),
        text("ALTER TABLE students ADD COLUMN IF NOT EXISTS ui_lang VARCHAR(4)"),
        text("ALTER TABLE user_dictionary ADD COLUMN IF NOT EXISTS seeded BOOLEAN NOT NULL DEFAULT FALSE"),
        text("UPDATE projects SET points_applied = CASE WHEN status = 'Approved' "
             "THEN COALESCE(points_earned, 0) ELSE 0 END WHERE points_applied IS NULL"),
    ]
    for stmt in statements:
        await conn.execute(stmt)
