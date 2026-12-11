"""Full Stack skill credit from the task's own contract files only (not the whole team repo)."""
from app.services.skill_signals import match_own_paths, own_snapshot


# ── Task 1.1: own-file matching ──────────────────────────────────────────────
def test_exact_suffix_and_basename_match():
    paths = ["backend/routes.py", "src/backend/models.py", "frontend/js/cart.js", "Dockerfile"]
    assert match_own_paths(paths, ["backend/routes.py", "backend/models.py", "cart.js"]) == [
        "backend/routes.py", "src/backend/models.py", "frontend/js/cart.js"]


def test_glob_entries_match_generated_names():
    paths = ["backend/alembic/versions/3f2a_init.py", "backend/tests/test_routes_auth.py", "backend/tests/test_models.py"]
    assert match_own_paths(paths, ["backend/alembic/versions/*.py", "backend/tests/test_routes*.py"]) == [
        "backend/alembic/versions/3f2a_init.py", "backend/tests/test_routes_auth.py"]


def test_basename_only_when_contract_entry_has_no_dir():
    assert match_own_paths(["other/models.py"], ["backend/models.py"]) == []


def test_normalisation_and_ignored_dirs():
    assert match_own_paths(["./Backend/App.py", ".github/workflows/ci.yml"],
                           [" backend/app.py ", ".github/workflows/*.yml"]) == [
        "./Backend/App.py", ".github/workflows/ci.yml"]
    assert match_own_paths(["frontend/node_modules/x/cart.js"], ["cart.js"]) == []
    assert match_own_paths(["a.py"], [None, "", 3]) == []


def test_own_snapshot_keeps_only_own_blocks_and_repo_paths():
    snap = {"all_paths": ["a/x.py", "b/y.py", "openapi.yaml"], "files_included": ["a/x.py", "b/y.py"],
            "content_text": "### a/x.py\n```\nX\n```\n\n### b/y.py\n```\nY\n```", "spec_text": "openapi: 3.0.0"}
    own = own_snapshot(snap, ["a/x.py"])
    assert own["all_paths"] == ["a/x.py"] and own["files_included"] == ["a/x.py"]
    assert "X" in own["content_text"] and "Y" not in own["content_text"]
    assert own["spec_text"] is None and own["repo_paths"] == snap["all_paths"]
    assert snap["files_included"] == ["a/x.py", "b/y.py"]          # the original is not mutated


def test_own_snapshot_keeps_spec_when_spec_file_is_own():
    snap = {"all_paths": ["a/x.py", "openapi.yaml"], "content_text": "", "spec_text": "openapi: 3.0.0"}
    assert own_snapshot(snap, ["openapi.yaml"])["spec_text"] == "openapi: 3.0.0"


def test_empty_contract_gives_empty_snapshot():
    own = own_snapshot({"all_paths": ["a.py"], "content_text": "### a.py\n```\nA\n```"}, [])
    assert own["all_paths"] == [] and own["content_text"] == ""
