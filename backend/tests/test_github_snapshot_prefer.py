"""Repo snapshots fetch the student's own task files first (team-project task review)."""
import io
import zipfile
from unittest.mock import patch

from app.services import github_repo_service as grs


def _low_priority_paths(n=40):
    return [f"misc/file_{i:02d}.js" for i in range(n)]


def test_select_paths_prefers_own_files():
    paths = _low_priority_paths() + ["deep/dir/own.js"]
    picked = grs._select_paths(paths, 5, capstone=False, prefer=["deep/dir/own.js"])
    assert len(picked) == 5 and picked[0] == "deep/dir/own.js"


def test_select_paths_without_prefer_is_unchanged():
    paths = _low_priority_paths() + ["deep/dir/own.js"]
    assert grs._select_paths(paths, 5, capstone=False) == sorted(paths)[:5]
    assert grs._select_paths(paths, 5, capstone=False, prefer=[]) == sorted(paths)[:5]


def test_select_paths_prefers_own_files_in_capstone_mode_too():
    paths = _low_priority_paths() + ["deep/dir/own.js"]
    picked = grs._select_paths(paths, 3, capstone=True, prefer=["own.js"])
    assert picked[0] == "deep/dir/own.js" and len(picked) == 3


def test_select_paths_own_files_still_capped():
    own = [f"src/own_{i}.js" for i in range(10)]
    picked = grs._select_paths(_low_priority_paths() + own, 4, capstone=False, prefer=["src/own_*.js"])
    assert picked == own[:4]


def test_select_paths_own_manifests_come_last():
    own = ["backend/requirements.txt", "backend/requirements-dev.txt", "frontend/package.json",
           "frontend/package-lock.json", "pyproject.toml", "backend/routes.py", "frontend/src/pages/Home.tsx"]
    picked = grs._select_paths(_low_priority_paths() + own, 3, capstone=False, prefer=own)
    assert picked == ["backend/routes.py", "frontend/src/pages/Home.tsx", "backend/requirements.txt"]


def test_zip_snapshot_prefers_own_files(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for p in _low_priority_paths():
            zf.writestr(p, "x = 1\n")
        zf.writestr("deep/dir/own.js", "const own = 1\n")
    zpath = tmp_path / "s.zip"
    zpath.write_bytes(buf.getvalue())
    with patch.object(grs, "_resolve_zip_path", return_value=zpath), patch.object(grs, "MAX_FILES", 3):
        snap = grs.fetch_zip_snapshot("/uploads/projects/s.zip", prefer=["deep/dir/own.js"])
    assert "deep/dir/own.js" in snap["files_included"]
