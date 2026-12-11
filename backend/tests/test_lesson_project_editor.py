"""In-browser lesson-project editor (students without a computer write the
mini-site on their phone):

- GET/PUT /v1/project/editor-draft  — the draft, saved per student + lesson;
- POST /v1/project/{id}/submit-editor — the server zips the files and hands
  the ZIP to the SAME pipeline as /{id}/upload-zip (checks, storage, AI review),
  so the teacher downloads a normal ZIP.

The AI call is always mocked."""
import io
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select

from app.db.database import AsyncSessionLocal
from app.models.lesson_project_draft import LessonProjectDraft
from app.models.project import Project
from app.services.editor_project import (
    DEFAULT_FILES, MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, EditorFilesError,
    build_zip, validate_files,
)
from tests import _vocab_helpers as H


@pytest.fixture(autouse=True)
async def _cleanup():
    yield
    async with AsyncSessionLocal() as db:
        await db.execute(delete(LessonProjectDraft).where(LessonProjectDraft.student_id.in_(H._made["students"])))
        await db.commit()
    await H.cleanup()


async def _setup():
    teacher = await H.make_user(teacher=True)
    student = await H.make_user()
    course_id, [lesson_id] = await H.make_course(teacher)
    await H.enroll(student, course_id)
    return student, lesson_id


def _files(**over):
    files = {"index.html": "<!DOCTYPE html><html><body><h1>Salom</h1>"
                           "<script src=\"script.js\"></script></body></html>",
             "style.css": "h1 { color: red; }",
             "script.js": "console.log('salom');"}
    files.update(over)
    return [{"name": n, "content": c} for n, c in files.items()]


def _msg(resp):
    body = resp.json()
    return (body.get("error") or {}).get("message") or body.get("detail")


# ── pure helpers ─────────────────────────────────────────────────────────────

def test_default_files_are_the_three_starter_files():
    assert [f["name"] for f in DEFAULT_FILES] == ["index.html", "style.css", "script.js"]
    assert "style.css" in DEFAULT_FILES[0]["content"] and "script.js" in DEFAULT_FILES[0]["content"]


@pytest.mark.parametrize("files, needle", [
    ([], "index.html"),
    ([{"name": "style.css", "content": "x"}], "index.html"),
    ([{"name": "index.html", "content": "x"}, {"name": "a.py", "content": "x"}], "a.py"),
    ([{"name": "index.html", "content": "x"}, {"name": "../a.js", "content": "x"}], "../a.js"),
    ([{"name": "index.html", "content": "x"}, {"name": "dir/a.js", "content": "x"}], "dir/a.js"),
    ([{"name": "index.html", "content": "x"}, {"name": "INDEX.html", "content": "x"}], "INDEX.html"),
    ([{"name": "index.html", "content": "x" * (MAX_FILE_BYTES + 1)}], "100 KB"),
])
def test_validate_files_rejects_bad_input(files, needle):
    with pytest.raises(EditorFilesError) as e:
        validate_files(files)
    assert needle in str(e.value)


def test_validate_files_limits_count_and_total_size():
    many = [{"name": "index.html", "content": "x"}] + [
        {"name": f"p{i}.js", "content": "x"} for i in range(MAX_FILES)]
    with pytest.raises(EditorFilesError, match=str(MAX_FILES)):
        validate_files(many)
    chunk = "x" * MAX_FILE_BYTES
    big = [{"name": "index.html", "content": chunk}] + [
        {"name": f"p{i}.js", "content": chunk} for i in range(MAX_TOTAL_BYTES // MAX_FILE_BYTES)]
    with pytest.raises(EditorFilesError, match="300 KB"):
        validate_files(big)


def test_build_zip_puts_every_file_at_the_root():
    data = build_zip(validate_files(_files()))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert sorted(zf.namelist()) == ["index.html", "script.js", "style.css"]
        assert zf.read("style.css").decode() == "h1 { color: red; }"


# ── draft endpoints ──────────────────────────────────────────────────────────

async def test_draft_defaults_then_saves_and_reloads(async_client):
    student, lesson_id = await _setup()
    r = await async_client.get(f"/api/v1/project/editor-draft?lesson_id={lesson_id}", headers=H.h(student))
    assert r.status_code == 200, r.text
    assert r.json()["files"] == DEFAULT_FILES and r.json()["updated_at"] is None

    files = _files(**{"about.html": "<p>men</p>"})
    r = await async_client.put("/api/v1/project/editor-draft", headers=H.h(student),
                               json={"lesson_id": lesson_id, "files": files})
    assert r.status_code == 200, r.text
    r = await async_client.put("/api/v1/project/editor-draft", headers=H.h(student),   # second save updates in place
                               json={"lesson_id": lesson_id, "files": files})
    assert r.status_code == 200, r.text

    r = await async_client.get(f"/api/v1/project/editor-draft?lesson_id={lesson_id}", headers=H.h(student))
    assert r.json()["files"] == files and r.json()["updated_at"]
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(LessonProjectDraft).where(LessonProjectDraft.student_id == student))).scalars().all()
        assert len(rows) == 1


async def test_drafts_are_private_per_student(async_client):
    student, lesson_id = await _setup()
    other = await H.make_user()
    await async_client.put("/api/v1/project/editor-draft", headers=H.h(student),
                           json={"lesson_id": lesson_id, "files": _files()})
    r = await async_client.get(f"/api/v1/project/editor-draft?lesson_id={lesson_id}", headers=H.h(other))
    assert r.json()["files"] == DEFAULT_FILES


async def test_draft_rejects_bad_files_and_unknown_lesson(async_client):
    student, lesson_id = await _setup()
    r = await async_client.put("/api/v1/project/editor-draft", headers=H.h(student),
                               json={"lesson_id": lesson_id, "files": _files(**{"x.php": "<?php"})})
    assert r.status_code == 400 and "x.php" in _msg(r)
    r = await async_client.get("/api/v1/project/editor-draft?lesson_id=99999999", headers=H.h(student))
    assert r.status_code == 404


async def test_draft_needs_login(async_client):
    r = await async_client.get("/api/v1/project/editor-draft?lesson_id=1")
    assert r.status_code in (401, 403)


# ── submit ───────────────────────────────────────────────────────────────────

async def _create_project(async_client, student, lesson_id):
    r = await async_client.post("/api/v1/project/", headers=H.h(student), json={
        "title": "Mening saytim", "description": "Brauzerda yozilgan loyiha", "github_url": "",
        "technologies_used": ["HTML"], "difficulty_level": "Easy", "project_files": "",
        "lesson_id": lesson_id, "keystroke_count": 120, "paste_count": 1,
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_submit_editor_zips_files_into_the_existing_pipeline(async_client):
    from app.api.v1.endpoints import projects as projects_module
    student, lesson_id = await _setup()
    pid = await _create_project(async_client, student, lesson_id)

    review = AsyncMock(return_value={"success": True, "grade": "A", "new_points": 90, "feedback": "Zo'r"})
    with patch.object(projects_module, "run_ai_review_for_project", new=review):
        r = await async_client.post(f"/api/v1/project/{pid}/submit-editor", headers=H.h(student),
                                    json={"files": _files()})
    assert r.status_code == 200, r.text
    assert r.json()["ai_review"]["grade"] == "A"
    review.assert_awaited_once()

    async with AsyncSessionLocal() as db:
        p = (await db.execute(select(Project).where(Project.id == pid))).scalar_one()
        assert p.status == "Submitted" and p.project_files.startswith("/uploads/projects/")
        assert p.keystroke_count == 120 and p.paste_count == 1
    path = projects_module.PROJECTS_UPLOAD_DIR / Path(p.project_files).name
    try:
        with zipfile.ZipFile(path) as zf:
            assert sorted(zf.namelist()) == ["index.html", "script.js", "style.css"]
    finally:
        path.unlink(missing_ok=True)


async def test_submit_editor_rejects_bad_or_empty_files_and_foreign_project(async_client):
    from app.api.v1.endpoints import projects as projects_module
    student, lesson_id = await _setup()
    pid = await _create_project(async_client, student, lesson_id)
    review = AsyncMock(return_value={"success": True})
    with patch.object(projects_module, "run_ai_review_for_project", new=review):
        r = await async_client.post(f"/api/v1/project/{pid}/submit-editor", headers=H.h(student),
                                    json={"files": _files(**{"a.py": "print(1)"})})
        assert r.status_code == 400 and "a.py" in _msg(r)

        blank = [{"name": "index.html", "content": "   "}, {"name": "style.css", "content": ""}]
        r = await async_client.post(f"/api/v1/project/{pid}/submit-editor", headers=H.h(student),
                                    json={"files": blank})
        assert r.status_code == 400 and "bo'sh" in _msg(r)

        other = await H.make_user()
        r = await async_client.post(f"/api/v1/project/{pid}/submit-editor", headers=H.h(other),
                                    json={"files": _files()})
        assert r.status_code == 403
    review.assert_not_awaited()
