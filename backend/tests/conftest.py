"""
Pytest configuration for the student_platform backend test suite.

Boot order (critical):
  1. os.environ overrides are set at the very top of this module.
  2. Only AFTER that do we import any app module, so pydantic_settings
     picks up the SQLite DATABASE_URL instead of the production PostgreSQL URL
     from .env, and SECRET_KEY is guaranteed to satisfy the min_length=16
     constraint without touching the real .env file.
  3. Tables are created once per session using asyncio.run() (sync fixture)
     to avoid pytest-asyncio event-loop scope conflicts with session fixtures.
  4. GennisService.login is mocked for every test so no outgoing network
     calls block the test run (the default timeout is 10 s).
"""

import asyncio
import os
import tempfile
import uuid

# ── 1. Override env vars BEFORE any app import ───────────────────────────────
# Each pytest-xdist worker ("gw0", "gw1", ...) gets its own SQLite file and its
# own uploads folder, so parallel workers never share a database or a file.
# A plain `pytest` run (no xdist) is the worker "main".
_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
_TEST_DB = f"test_{_WORKER}.db"
# Start every run from an empty database (as CI does): rows left by an earlier
# local run collide with tests that use fixed ids/usernames.
for _leftover in (_TEST_DB, f"{_TEST_DB}-journal", f"{_TEST_DB}-wal", f"{_TEST_DB}-shm"):
    if os.path.exists(_leftover):
        os.remove(_leftover)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///./{_TEST_DB}"
os.environ["SECRET_KEY"] = "test-secret-key-minimum-32-characters-xxx"
os.environ["UPLOAD_DIR"] = os.path.join(
    tempfile.mkdtemp(prefix="pp-tests-"), f"test-uploads-{_WORKER}"
)

# ── 2. App imports (engine/session already use SQLite from the env var) ───────
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient, ASGITransport

# Importing app.db.base registers ALL mapped classes on Base.metadata, which
# is required for create_all to create every table.
from app.db import base as _all_models  # noqa: F401
from app.db.base_class import Base
from app.db.database import engine as _app_engine, AsyncSessionLocal
from app.main import app
from app.core import security as _security

# Minimum bcrypt cost: at the prod cost (12) password hashing was ~87% of the
# suite's run time (every register/login hashes or checks one password).
_security.BCRYPT_ROUNDS = 4


# ── 3. Create tables once per session (sync, avoids loop-scope issues) ────────

async def _create_all_tables() -> None:
    async with _app_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _dispose_engine() -> None:
    await _app_engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def create_tables():
    """Create the SQLite test schema before any test runs."""
    asyncio.run(_create_all_tables())
    yield
    asyncio.run(_dispose_engine())


# ── 4a. Reset rate-limiter counters between tests ─────────────────────────────

@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Clear the in-memory rate-limit counters before each test.

    The sliding-window counters in app.core.rate_limit are module-level state.
    Without this fixture, tests that call /auth/register or /auth/login
    multiple times accumulate hits and start receiving 429 after ~10 calls.
    """
    from app.core.rate_limit import _counters
    _counters.clear()
    yield
    _counters.clear()


@pytest.fixture(autouse=True)
def no_github_repo_lookup():
    """Task submission asks GitHub whether the repo exists; tests must not reach the network
    (tests that care patch github_repo_is_missing themselves)."""
    with patch("app.api.v1.endpoints.team_project.github_repo_is_missing", new=AsyncMock(return_value=False)), \
            patch("app.api.v1.endpoints.team_project.refresh_git_checks_for_team", new=AsyncMock()):
        # finalize schedules the Full Stack git check (GitHub API); tests that care patch it themselves
        yield


# ── 4b. Mock GennisService so every test is fast (no 10-second network wait) ──

@pytest_asyncio.fixture(autouse=True)
async def mock_gennis_login():
    """Patch GennisService.login to return None for all tests.

    This makes the login flow fall through to local authentication immediately
    instead of trying to reach https://admin.gennis.uz for 10 seconds.
    """
    with patch(
        "app.services.gennis_service.GennisService.login",
        new=AsyncMock(return_value=None),
    ):
        yield


@pytest.fixture(autouse=True)
def any_teacher_edits_lessons(request):
    """Most tests create lessons with throwaway teachers; only tests marked
    real_lesson_editor exercise the LESSON_EDITOR_USERNAMES restriction."""
    if request.node.get_closest_marker("real_lesson_editor"):
        yield
        return
    from app.main import app
    from app.dependencies import get_current_instructor, get_lesson_editor
    app.dependency_overrides[get_lesson_editor] = get_current_instructor
    yield
    app.dependency_overrides.pop(get_lesson_editor, None)


# ── 4c. Team projects: give every student the skills a team project needs ─────

@pytest.fixture(autouse=True)
def full_team_project_skills(request):
    """Team formation now refuses students who finished no JavaScript/backend course
    (see team_project_service.stack_fits). Most team-project tests are about everything
    AFTER formation and register students with no course history, so they get a full
    skill set here. A test that exercises the real skill model opts out with
    `@pytest.mark.real_skills`."""
    if request.node.get_closest_marker("real_skills"):
        yield
        return
    from app.services.team_project_constants import SKILL_AREAS
    from app.services.team_project_skills import AreaSkill

    async def _everyone_can_do_everything(db, student_ids):
        return {sid: {a: AreaSkill("Advanced", 1.0) for a in SKILL_AREAS} for sid in student_ids}

    with patch("app.services.team_project_service.build_skill_levels", new=_everyone_can_do_everything):
        yield


# ── 4d. Team projects: no real UZ→RU translation calls ────────────────────────

@pytest.fixture(autouse=True)
def no_team_project_translation():
    """app.services.team_project_ru translates a project's name/overview with a real AI provider. Tests get
    "translation unavailable" (None); a test that checks the Russian text patches it itself."""
    with patch("app.services.team_project_ru.translate_text_with_ai", new=AsyncMock(return_value=None)):
        yield


# ── 5. Per-test fixtures ───────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_session():
    """Raw async session for direct ORM inserts in test setup code."""
    async with AsyncSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def async_client():
    """httpx AsyncClient pointing at the ASGI app.

    ASGITransport does NOT trigger the ASGI lifespan, so init_db() (which
    contains PostgreSQL-specific SQL) is never called.  Tables are already
    in place from the session-scoped create_tables fixture.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def auth_headers(async_client: AsyncClient) -> dict:
    """Register a fresh student per test, log in, return Bearer headers."""
    uid = uuid.uuid4().hex[:8]
    username = f"testuser_{uid}"
    email = f"test_{uid}@example.com"
    password = "testpassword123"

    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": email, "password": password},
    )
    assert reg.status_code == 201, f"Register failed: {reg.text}"

    login_resp = await async_client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert login_resp.status_code == 200, f"Login failed: {login_resp.text}"

    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
