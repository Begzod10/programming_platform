"""The test suite's own speed and isolation set-up (see conftest.py).

- Password hashing uses bcrypt's minimum cost in tests: at prod cost (12) the
  hashing was ~87% of the suite's run time.
- Each pytest-xdist worker gets its own SQLite file and uploads folder, so
  workers running in parallel never share a database or a file on disk.
"""

import os
from pathlib import Path

from app.config import settings
from app.core import security
from app.core.security import get_password_hash, verify_password


def test_password_hashing_is_cheap_in_tests():
    hashed = get_password_hash("testpassword123")
    assert hashed.startswith("$2b$04$")
    assert verify_password("testpassword123", hashed)
    assert not verify_password("wrong", hashed)


def test_password_hash_cost_follows_bcrypt_rounds(monkeypatch):
    monkeypatch.setattr(security, "BCRYPT_ROUNDS", 5)
    assert get_password_hash("x").startswith("$2b$05$")


def test_prod_bcrypt_cost_stays_12():
    source = Path(security.__file__).read_text(encoding="utf-8")
    assert "\nBCRYPT_ROUNDS = 12\n" in source


def test_each_worker_has_its_own_database_and_uploads():
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    assert os.environ["DATABASE_URL"] == f"sqlite+aiosqlite:///./test_{worker}.db"
    upload_dir = Path(settings.UPLOAD_DIR)
    assert upload_dir.name == f"test-uploads-{worker}"
    assert upload_dir.is_dir()
