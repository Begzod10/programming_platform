"""The GitHub snapshot carries every file path and, when the repo has workflows,
the conclusion of its latest GitHub Actions run (Full Stack: skill signals)."""
import base64
import io
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch

from app.services import github_repo_service as grs

URL = "https://github.com/acme/repo"


def _resp(status, body=None, headers=None):
    r = MagicMock(status_code=status, headers=headers or {})
    r.json = MagicMock(return_value=body)
    return r


def _client():
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _router(tree, runs=None):
    calls = []

    async def get(_client, url):
        calls.append(url)
        if url.endswith("/repos/acme/repo"):
            return _resp(200, {"default_branch": "main", "owner": {"type": "User"}})
        if "/commits" in url:
            return _resp(200, [])
        if "/git/trees/" in url:
            return _resp(200, {"tree": [{"type": "blob", "path": p} for p in tree]})
        if "/actions/runs" in url:
            return runs if runs is not None else _resp(404)
        if "/contents/" in url:
            return _resp(200, {"encoding": "base64", "content": base64.b64encode(b"print(1)").decode()})
        return _resp(404)
    return get, calls


async def test_snapshot_lists_all_paths_and_ci_conclusion():
    tree = ["backend/app.py", "Dockerfile", ".github/workflows/ci.yml", "backend/tests/test_app.py"]
    runs = _resp(200, {"workflow_runs": [{"conclusion": "success", "status": "completed"}]})
    get, calls = _router(tree, runs)
    with patch.object(grs, "_gh_get", new=get), patch.object(grs.httpx, "AsyncClient", return_value=_client()):
        snap = await grs.fetch_github_snapshot(URL)
    assert snap["exists"] is True
    assert snap["all_paths"] == tree
    assert snap["ci_conclusion"] == "success"
    assert any("/actions/runs?branch=main" in c for c in calls)


async def test_no_workflows_means_no_actions_call():
    get, calls = _router(["backend/app.py"])
    with patch.object(grs, "_gh_get", new=get), patch.object(grs.httpx, "AsyncClient", return_value=_client()):
        snap = await grs.fetch_github_snapshot(URL)
    assert snap["ci_conclusion"] is None
    assert not any("/actions/runs" in c for c in calls)


async def test_actions_trouble_is_just_unknown():
    get, _ = _router(["a.py", ".github/workflows/ci.yml"], runs=_resp(403))
    with patch.object(grs, "_gh_get", new=get), patch.object(grs.httpx, "AsyncClient", return_value=_client()):
        snap = await grs.fetch_github_snapshot(URL)
    assert snap["exists"] is True and snap["ci_conclusion"] is None


def test_zip_snapshot_lists_all_paths(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("proj/app.py", "print(1)")
        zf.writestr("proj/Dockerfile", "FROM python:3.11")
        zf.writestr("proj/tests/test_app.py", "def test_x(): pass")
    zpath = tmp_path / "s.zip"
    zpath.write_bytes(buf.getvalue())
    monkeypatch.setattr(grs, "_resolve_zip_path", lambda _url: zpath)
    snap = grs.fetch_zip_snapshot("/uploads/projects/s.zip")
    assert sorted(snap["all_paths"]) == ["proj/Dockerfile", "proj/app.py", "proj/tests/test_app.py"]
    assert snap["ci_conclusion"] is None


async def test_snapshot_reads_the_openapi_spec_text():
    get, calls = _router(["backend/app.py", "openapi.yaml"])
    with patch.object(grs, "_gh_get", new=get), patch.object(grs.httpx, "AsyncClient", return_value=_client()):
        snap = await grs.fetch_github_snapshot(URL)
    assert snap["spec_text"] == "print(1)"          # the router serves this body for every file
    assert any("/contents/openapi.yaml" in c for c in calls)


async def test_no_spec_file_means_no_spec_text():
    get, _ = _router(["backend/app.py"])
    with patch.object(grs, "_gh_get", new=get), patch.object(grs.httpx, "AsyncClient", return_value=_client()):
        snap = await grs.fetch_github_snapshot(URL)
    assert snap["spec_text"] is None


def test_zip_snapshot_reads_the_spec(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("proj/app.py", "print(1)")
        zf.writestr("proj/openapi.yaml", "openapi: 3.0.0")
    zpath = tmp_path / "s.zip"
    zpath.write_bytes(buf.getvalue())
    monkeypatch.setattr(grs, "_resolve_zip_path", lambda _url: zpath)
    assert grs.fetch_zip_snapshot("/uploads/projects/s.zip")["spec_text"] == "openapi: 3.0.0"
