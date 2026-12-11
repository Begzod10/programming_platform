"""Fetch a code snapshot for AI grading. Two backends, one output shape:

  fetch_github_snapshot(url)  — public GitHub repo via REST API
  fetch_zip_snapshot(file_url) — student-uploaded ZIP on local disk

Both return the same dict so the AI-review endpoint can dispatch transparently.
Output is byte-capped (MAX_REPO_BYTES) so it stays inside the LLM context
window and OpenAI cost stays predictable.

GitHub backend:
  1) GET /repos/{owner}/{repo}                — exists check + default_branch
  2) GET /repos/{owner}/{repo}/git/trees/{branch}?recursive=1  — file list
  3) Up to MAX_FILES Contents API calls (one per kept file).
  Auth header attached when settings.GITHUB_TOKEN is set; falls back to the
  60-req/hr/IP anonymous tier otherwise.

ZIP backend:
  Reads via zipfile.ZipFile against PROJECTS_UPLOAD_DIR. Per-entry file_size
  cap defends against zip bombs (we decompress in-memory, never extract).
  Path-traversal patterns in member names are rejected even though we read
  by ZipInfo (defense in depth).
"""
from __future__ import annotations

import base64
import io
import re
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import httpx

from app.config import settings
from app.services.openapi_check import MAX_SPEC_BYTES, is_spec_path
from app.services.skill_signals import match_own_paths


PROJECTS_UPLOAD_DIR = Path(settings.UPLOAD_DIR) / "projects"


# Same shape as the regex in ai_review.py — accept owner/repo and an optional
# /tree/<branch> suffix. Branch may itself contain slashes (feature/foo).
_GITHUB_URL_RE = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9_.\-]+)/"
    r"(?P<repo>[A-Za-z0-9_.\-]+)"
    r"/?"
    r"(?:tree/(?P<branch>[A-Za-z0-9_./\-]+))?"
    r"/?$"
)

MAX_REPO_BYTES = 25_000     # ~6-7K tokens — keeps prompt under gpt-4o-mini ctx
MAX_ALL_PATHS = 2000        # every file path is kept for skill detection, up to this many
MAX_FILES = 12              # hard cap on files included in the snapshot
MAX_FILE_BYTES = 8_000      # any single file truncated to this many bytes
REQUEST_TIMEOUT = 20.0      # per-call HTTP timeout

# Capstone repos are multi-service (backend/, frontend/, bot/ as separate
# top-level dirs) rather than the single-purpose lesson-exercise repos the
# defaults above were tuned for. Bigger budget + directory-aware selection
# (see `capstone=` param below) so e.g. a React frontend isn't crowded out
# of the snapshot by naming collisions favoring backend/*.py files.
CAPSTONE_MAX_REPO_BYTES = 60_000
CAPSTONE_MAX_FILES = 30

# Skip noise paths regardless of priority match.
_SKIP_DIR_FRAGMENTS = (
    ".git/", "__pycache__/", "node_modules/", "venv/", ".venv/",
    "migrations/", "alembic/versions/", ".idea/", ".vscode/", ".pytest_cache/",
    "dist/", "build/", ".next/", "coverage/",
)
_SKIP_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".webp",
    ".db", ".sqlite", ".sqlite3",
    ".pyc", ".pyo", ".so", ".dll", ".exe",
    ".zip", ".tar", ".gz", ".tgz", ".rar",
    ".pdf", ".woff", ".woff2", ".ttf", ".eot",
    ".lock",
)

# Higher tier = read first. Within a tier we keep tree order for determinism.
_PRIORITY_TIERS: tuple[tuple[str, ...], ...] = (
    # Tier 0: project manifest / docs the LLM should see first
    ("readme.md", "readme", "readme.rst",
     "requirements.txt", "pyproject.toml", "package.json",
     "procfile", "runtime.txt", "dockerfile", ".env.example"),
    # Tier 1: app entrypoints
    ("app.py", "main.py", "run.py", "manage.py", "wsgi.py", "asgi.py",
     "server.py", "index.py"),
    # Tier 2: config + settings + factory
    ("config.py", "settings.py", "__init__.py"),
    # Tier 3: models / routes / blueprints (matched by suffix)
    ("models.py", "routes.py", "views.py", "forms.py", "urls.py"),
)


def parse_github_url(url: str) -> Optional[tuple[str, str, Optional[str]]]:
    """Return (owner, repo, branch_or_None) or None if URL doesn't match."""
    m = _GITHUB_URL_RE.match((url or "").strip())
    if not m:
        return None
    owner = m.group("owner")
    repo = m.group("repo")
    # Strip a trailing ".git" so https://github.com/x/y.git also works.
    if repo.endswith(".git"):
        repo = repo[:-4]
    return owner, repo, m.group("branch")


def _should_skip(path: str) -> bool:
    lower = path.lower()
    if lower.startswith("."):
        return True
    if any(frag in lower for frag in _SKIP_DIR_FRAGMENTS):
        return True
    if any(lower.endswith(ext) for ext in _SKIP_EXTENSIONS):
        return True
    return False


def _select_paths(paths: list[str], max_files: int, *, capstone: bool,
                  prefer: Optional[list[str]] = None) -> list[str]:
    """Return the ordered list of paths to fetch, capped at max_files.

    `prefer` (a team-project task contract's `files`): paths matching it
    (skill_signals.match_own_paths) come first, before the priority order,
    so the student's own files are always read, still within max_files
    (own code/pages first, own dependency manifests last).

    Non-capstone: flat priority sort (tier, then path) — matches the
    original behavior, tuned for single-purpose lesson-exercise repos.

    Capstone: round-robins across top-level directories (backend/,
    frontend/, bot/, shared/, ...) so a multi-service repo doesn't get
    starved by naming collisions favoring one directory — e.g. many
    backend/*.py files matching a priority tier would otherwise fill the
    entire budget before a single frontend/ file is ever picked.
    """
    own = match_own_paths(paths, prefer) if prefer else []
    if own:
        own = sorted(own, key=lambda p: (_is_manifest(p), _priority_score(p), p))[:max_files]
        taken = set(own)
        rest = [p for p in paths if p not in taken]
        return own + _select_paths(rest, max_files - len(own), capstone=capstone)
    if max_files <= 0:
        return []
    if not capstone:
        return sorted(paths, key=lambda p: (_priority_score(p), p))[:max_files]

    groups: dict[str, list[str]] = {}
    for p in paths:
        top = p.split("/", 1)[0] if "/" in p else "(root)"
        groups.setdefault(top, []).append(p)
    for group_paths in groups.values():
        group_paths.sort(key=lambda p: (_priority_score(p), p))

    dir_order = sorted(groups.keys())
    picked: list[str] = []
    cursor = {d: 0 for d in dir_order}
    while len(picked) < max_files:
        progressed = False
        for d in dir_order:
            if cursor[d] < len(groups[d]):
                picked.append(groups[d][cursor[d]])
                cursor[d] += 1
                progressed = True
                if len(picked) >= max_files:
                    break
        if not progressed:
            break
    return picked


_MANIFEST_RE = re.compile(r"^(requirements[^/]*\.txt|package[^/]*\.json|pyproject\.toml)$")


def _is_manifest(path: str) -> bool:
    """Dependency manifests: an own task's code and pages are read before them (prefer order)."""
    return bool(_MANIFEST_RE.match(path.rsplit("/", 1)[-1].lower()))


def _priority_score(path: str) -> int:
    """Lower is better. Used to sort the file list before picking the top N."""
    name = path.rsplit("/", 1)[-1].lower()
    full = path.lower()
    for tier_idx, names in enumerate(_PRIORITY_TIERS):
        if name in names:
            return tier_idx
    # Tier 4: HTML templates anywhere
    if full.endswith(".html"):
        return 4
    # Tier 5: any python source in top two levels
    if full.endswith(".py") and full.count("/") <= 2:
        return 5
    # Tier 6: anything else worth reading (text by extension)
    if full.endswith((".js", ".ts", ".tsx", ".jsx", ".css", ".md", ".yml", ".yaml", ".toml", ".sh")):
        return 6
    return 9  # unknown / low value


async def _gh_get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    return await client.get(url, headers=headers)


async def _ci_conclusion(client: httpx.AsyncClient, owner: str, repo: str, branch: str,
                         paths: list[str]) -> Optional[str]:
    """Conclusion of the latest GitHub Actions run on `branch` ("success", "failure", ...),
    or None when the repo has no workflow file or GitHub cannot tell us. One API call,
    made only when a workflow exists (Full Stack "Docker + CI" requirement)."""
    if not any(p.startswith(".github/workflows/") for p in paths):
        return None
    try:
        resp = await _gh_get(
            client, f"https://api.github.com/repos/{owner}/{repo}/actions/runs?branch={quote(branch, safe='')}&per_page=1")
        if resp.status_code != 200:
            return None
        runs = (resp.json() or {}).get("workflow_runs") or []
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return (runs[0].get("conclusion") or None) if runs and isinstance(runs[0], dict) else None


def _spec_path(paths: list[str]) -> Optional[str]:
    """The API spec file (openapi.yaml / swagger / Postman collection), shallowest first."""
    found = [p for p in paths if is_spec_path(p) and "node_modules/" not in p]
    return min(found, key=lambda p: (p.count("/"), p)) if found else None


async def _spec_text(client: httpx.AsyncClient, owner: str, repo: str, branch: str,
                     paths: list[str]) -> Optional[str]:
    """Text of the repo's API spec file (one Contents API call), or None. Full Stack "OpenAPI" requirement."""
    path = _spec_path(paths)
    if path is None:
        return None
    try:
        resp = await _gh_get(client, f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={branch}")
        if resp.status_code != 200:
            return None
        body = resp.json() or {}
        if body.get("encoding") != "base64":
            return None
        return base64.b64decode(body.get("content", "")).decode("utf-8", errors="replace")[:MAX_SPEC_BYTES]
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        return None


def _zip_spec_text(zf: zipfile.ZipFile, entries) -> Optional[str]:
    by_name = {zi.filename: zi for zi in entries}
    path = _spec_path(list(by_name))
    if path is None or by_name[path].file_size > MAX_SPEC_BYTES:
        return None
    try:
        return zf.read(by_name[path]).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError, RuntimeError):
        return None


async def github_repo_is_missing(github_url: str) -> bool:
    """True only when GitHub says the repo does not exist or is private (404 for an anonymous reader).
    Everything else (rate limit, GitHub outage, timeout, no network) is "unknown" and returns False, so a
    student is never blocked by a problem on our side or GitHub's; the review handles those later."""
    parsed = parse_github_url(github_url)
    if not parsed:
        return False
    owner, repo, _ = parsed
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, proxy=settings.HTTP_PROXY or None,
                                     follow_redirects=True) as client:
            resp = await _gh_get(client, f"https://api.github.com/repos/{owner}/{repo}")
        return resp.status_code == 404
    except (httpx.HTTPError, OSError):
        return False


def _empty_authorship(reason: str = "") -> dict:
    """Authorship dict shape returned when we can't read git history."""
    return {
        "available": False,
        "reason": reason or "git history not available",
        "is_fork": False,
        "parent_repo": None,
        "commit_count": None,
        "commit_count_capped": False,
        "unique_authors": None,
        "owner_is_contributor": None,
        "first_commit_at": None,
        "last_commit_at": None,
    }


def _empty(error: str) -> dict:
    return {
        "exists": False,
        "default_branch": "",
        "file_count": 0,
        "files_included": [],
        "all_paths": [],
        "ci_conclusion": None,
        "spec_text": None,
        "content_text": "",
        "truncated": False,
        "error": error,
        "authorship": _empty_authorship("snapshot failed"),
    }


async def _fetch_authorship(
        client: httpx.AsyncClient, owner: str, repo: str, meta_json: dict,
) -> dict:
    """Read git-history signals that help detect copy-paste / forks.

    Cheap: one extra Contents-API equivalent call (commits?per_page=100).
    Fork detection is free (already in the meta payload we have).
    """
    out: dict = {
        "available": True,
        "reason": None,
        "is_fork": bool(meta_json.get("fork")),
        "parent_repo": None,
        "commit_count": None,
        "commit_count_capped": False,
        "unique_authors": None,
        "owner_is_contributor": None,
        "first_commit_at": None,
        "last_commit_at": None,
    }
    if out["is_fork"]:
        parent = meta_json.get("parent") or {}
        out["parent_repo"] = parent.get("full_name")

    try:
        resp = await _gh_get(
            client,
            f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=100",
        )
    except (httpx.TimeoutException, httpx.HTTPError):
        return _empty_authorship("commits fetch failed")

    if resp.status_code == 409:
        # Empty repo (no commits yet). Still authoritative — record zero.
        out["commit_count"] = 0
        out["unique_authors"] = 0
        out["owner_is_contributor"] = False
        return out
    if resp.status_code != 200:
        return _empty_authorship(f"commits HTTP {resp.status_code}")

    commits = resp.json()
    if not isinstance(commits, list):
        return _empty_authorship("commits response shape")

    # GitHub returns a Link header with rel="next" when there are >100 commits.
    has_more = 'rel="next"' in resp.headers.get("link", "")
    out["commit_count"] = len(commits)
    out["commit_count_capped"] = has_more

    authors: set[str] = set()
    for c in commits:
        # Prefer the linked GH user login (authoritative); fall back to
        # the raw commit author email when GitHub can't resolve the user.
        login = ((c.get("author") or {}) or {}).get("login")
        if login:
            authors.add(login.lower())
            continue
        email = (((c.get("commit") or {}).get("author") or {}) or {}).get("email")
        if email:
            authors.add(email.lower())

    out["unique_authors"] = len(authors)
    # `owner_is_contributor` only makes sense when the owner is a real user.
    # Organizations (helloflask, pallets, ...) never appear in commit author
    # lists because authors are individuals — checking "owner in authors"
    # would always false-positive and unfairly penalize legit org repos.
    # For student projects the URL owner IS the student's user account, so
    # the check still catches the intended case: someone else's commits in
    # a repo the student claims to have written.
    owner_type = (meta_json.get("owner") or {}).get("type") or "User"
    if owner_type == "Organization":
        out["owner_is_contributor"] = None  # not applicable, frontend hides badge
    else:
        out["owner_is_contributor"] = owner.lower() in authors

    if commits:
        # GitHub returns commits newest-first.
        last = ((commits[0].get("commit") or {}).get("author") or {}).get("date")
        first = ((commits[-1].get("commit") or {}).get("author") or {}).get("date")
        out["last_commit_at"] = last
        out["first_commit_at"] = first

    return out


async def fetch_github_snapshot(github_url: str, *, capstone: bool = False,
                                prefer: Optional[list[str]] = None) -> dict:
    """Fetch a byte-capped snapshot of a public GitHub repo for LLM context.

    Args:
        capstone: use the higher file/byte budget and directory-aware file
            selection tuned for multi-service capstone repos (backend/,
            frontend/, bot/ as separate top-level dirs) instead of the
            flat priority sort tuned for single-purpose lesson exercises.
        prefer: a task contract's `files`; matching paths are fetched first
            (see _select_paths).

    Returns a dict with keys: exists, default_branch, file_count,
    files_included (list of paths actually included), content_text
    (formatted markdown blocks), truncated (True if hit byte cap),
    error (str or None).
    """
    max_files = CAPSTONE_MAX_FILES if capstone else MAX_FILES
    max_repo_bytes = CAPSTONE_MAX_REPO_BYTES if capstone else MAX_REPO_BYTES

    parsed = parse_github_url(github_url)
    if not parsed:
        return _empty("Invalid GitHub URL")
    owner, repo, branch_hint = parsed

    proxy = settings.HTTP_PROXY or None
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, proxy=proxy,
                                     follow_redirects=True) as client:
            # 1) Repo metadata: confirm exists + resolve default branch
            meta = await _gh_get(client, f"https://api.github.com/repos/{owner}/{repo}")
            if meta.status_code == 404:
                return _empty("Repo not found or private")
            if meta.status_code == 403:
                # Rate-limit headers may be empty for proxy-injected 403s
                return _empty("GitHub rate limit reached — try again later")
            if meta.status_code >= 500:
                return _empty(f"GitHub API {meta.status_code}")
            if meta.status_code != 200:
                return _empty(f"GitHub API returned {meta.status_code}")

            meta_json = meta.json()
            default_branch = branch_hint or meta_json.get("default_branch") or "main"

            # Authorship signals (fork / commit count / unique authors). Fetched
            # alongside the snapshot because they share the same auth tokens
            # and rate-limit budget. Always returned, even on partial failure.
            authorship = await _fetch_authorship(client, owner, repo, meta_json)

            # 2) Recursive tree of the chosen branch
            tree_resp = await _gh_get(
                client,
                f"https://api.github.com/repos/{owner}/{repo}/git/trees/"
                f"{default_branch}?recursive=1",
            )
            if tree_resp.status_code == 404:
                # Branch hint was wrong — retry on default if we had a hint
                if branch_hint and branch_hint != meta_json.get("default_branch"):
                    default_branch = meta_json.get("default_branch") or "main"
                    tree_resp = await _gh_get(
                        client,
                        f"https://api.github.com/repos/{owner}/{repo}/git/trees/"
                        f"{default_branch}?recursive=1",
                    )
                if tree_resp.status_code != 200:
                    return _empty("Branch tree not found")
            if tree_resp.status_code != 200:
                return _empty(f"Tree fetch failed ({tree_resp.status_code})")

            tree_json = tree_resp.json()
            entries = [e for e in tree_json.get("tree", []) if e.get("type") == "blob"]
            file_count = len(entries)
            if file_count == 0:
                return _empty("Repo is empty (no files)")
            all_paths = [e["path"] for e in entries][:MAX_ALL_PATHS]
            ci_conclusion = await _ci_conclusion(client, owner, repo, default_branch, all_paths)
            spec_text = await _spec_text(client, owner, repo, default_branch, all_paths)

            # Filter, then select (flat priority, or directory-aware for capstones)
            candidates = [e for e in entries if not _should_skip(e["path"])]
            path_to_entry = {e["path"]: e for e in candidates}
            picked_paths = _select_paths(
                list(path_to_entry.keys()), max_files, capstone=capstone, prefer=prefer
            )
            picked = [path_to_entry[p] for p in picked_paths]

            # 3) Fetch contents for each picked file (one Contents API call each)
            blocks: list[str] = []
            included: list[str] = []
            total_bytes = 0
            truncated = False
            for entry in picked:
                if total_bytes >= max_repo_bytes:
                    truncated = True
                    break
                path = entry["path"]
                content_resp = await _gh_get(
                    client,
                    f"https://api.github.com/repos/{owner}/{repo}/contents/"
                    f"{path}?ref={default_branch}",
                )
                if content_resp.status_code != 200:
                    continue
                content_json = content_resp.json()
                if content_json.get("encoding") != "base64":
                    continue
                try:
                    raw = base64.b64decode(content_json.get("content", ""))
                    text = raw.decode("utf-8", errors="replace")
                except Exception:
                    continue

                if len(text) > MAX_FILE_BYTES:
                    text = text[:MAX_FILE_BYTES] + "\n... [truncated]"
                    truncated = True

                # Reserve the trailing fence + header overhead (~50 bytes)
                if total_bytes + len(text) + 50 > max_repo_bytes:
                    remaining = max_repo_bytes - total_bytes - 50
                    if remaining < 200:
                        truncated = True
                        break
                    text = text[:remaining] + "\n... [truncated]"
                    truncated = True

                blocks.append(f"### {path}\n```\n{text}\n```")
                included.append(path)
                total_bytes += len(text) + 50

            return {
                "exists": True,
                "default_branch": default_branch,
                "file_count": file_count,
                "files_included": included,
                "all_paths": all_paths,
                "ci_conclusion": ci_conclusion,
                "spec_text": spec_text,
                "content_text": "\n\n".join(blocks),
                "truncated": truncated,
                "error": None,
                "authorship": authorship,
            }
    except httpx.TimeoutException:
        return _empty("GitHub fetch timed out")
    except httpx.HTTPError as e:
        return _empty(f"GitHub fetch failed: {type(e).__name__}")


# ─────────────────────────────────────────────────────────────────────────────
# ZIP backend — student-uploaded archive on local disk
# ─────────────────────────────────────────────────────────────────────────────

# Refuse to read any single ZIP entry whose declared uncompressed size is
# larger than this. Defense against zip bombs (e.g. 10 KB ZIP that expands
# to 10 GB). 2 MB is memory-safe to decompress while still admitting any
# real source file: entries under this are READ and then truncated to
# MAX_FILE_BYTES for the AI (see the truncation below). The previous 32 KB
# cap (4x MAX_FILE_BYTES) SILENTLY DROPPED legitimate single-file projects —
# e.g. a 34 KB one-file "combine every Browser API" capstone was skipped
# entirely, leaving the ZIP with zero readable files and failing review
# with a misleading "no code" message even though zip_bytes_have_code_file()
# had already confirmed a code file was present.
MAX_ZIP_ENTRY_BYTES = 2_000_000


def _is_zip_path_unsafe(name: str) -> bool:
    """Reject path-traversal patterns in ZIP member names.

    We never extract to disk (only `zf.read(zi)`), so this is defense in
    depth. The bigger concern is that crafted names like `../../etc/passwd`
    end up in the prompt or logs, which is misleading and noisy.
    """
    if not name:
        return True
    if name.startswith("/") or name.startswith("\\"):
        return True
    parts = name.replace("\\", "/").split("/")
    if ".." in parts:
        return True
    # Windows-style absolute path: "C:\..."
    if len(name) >= 2 and name[1] == ":":
        return True
    return False


def _resolve_zip_path(project_files_url: str) -> Optional[Path]:
    """Map project.project_files (URL form) to an absolute on-disk path.

    Only the basename is used — Path(...).name strips any directory
    components, so a crafted `project_files = "/etc/passwd"` reduces to
    `passwd`, which then fails the `.zip` extension check below.
    """
    if not project_files_url:
        return None
    name = Path(project_files_url).name
    if not name.endswith(".zip"):
        return None
    path = PROJECTS_UPLOAD_DIR / name
    if not path.exists() or not path.is_file():
        return None
    return path


def zip_bytes_have_code_file(contents: bytes) -> bool:
    """Cheap upload-time gate: does this ZIP contain at least one entry that
    survives the same `_should_skip` filter fetch_zip_snapshot() applies?

    Used by the upload endpoints to reject unusable submissions (e.g. a ZIP
    that only wraps a nested .rar/.png) immediately, with an actionable
    error, instead of accepting them and letting them get stuck in
    "Submitted" forever once the AI review silently fails later.
    Returns False for anything that isn't a readable zip at all.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(contents)) as zf:
            entries = [
                zi for zi in zf.infolist()
                if not zi.is_dir() and not _is_zip_path_unsafe(zi.filename)
            ]
            return any(not _should_skip(zi.filename) for zi in entries)
    except zipfile.BadZipFile:
        return False


def zip_plain_text_only_names(contents: bytes) -> list[str]:
    """Names of the code entries when EVERY non-skipped entry is a .txt file
    (typically "index.html.txt" — Windows hides known extensions), else [].
    Used to reject such an upload immediately with an actionable message."""
    try:
        with zipfile.ZipFile(io.BytesIO(contents)) as zf:
            names = [
                zi.filename for zi in zf.infolist()
                if not zi.is_dir() and not _is_zip_path_unsafe(zi.filename)
                and not _should_skip(zi.filename)
            ]
    except zipfile.BadZipFile:
        return []
    if names and all(n.lower().endswith(".txt") for n in names):
        return names
    return []


def fetch_zip_snapshot(project_files_url: str, *, capstone: bool = False,
                       prefer: Optional[list[str]] = None) -> dict:
    """Read a byte-capped snapshot from a student-uploaded ZIP.

    Same return shape as fetch_github_snapshot, including the `capstone`
    budget/selection behavior and `prefer`. `default_branch` is set to "(zip)" so the
    LLM prompt clearly distinguishes the source.
    """
    max_files = CAPSTONE_MAX_FILES if capstone else MAX_FILES
    max_repo_bytes = CAPSTONE_MAX_REPO_BYTES if capstone else MAX_REPO_BYTES

    path = _resolve_zip_path(project_files_url)
    if path is None:
        return _empty("ZIP fayl topilmadi yoki yo'l noto'g'ri")

    try:
        with zipfile.ZipFile(path) as zf:
            # ZipFile.testzip() catches CRC errors. Skipped for speed —
            # individual zf.read() calls below will surface corruption.
            entries = [
                zi for zi in zf.infolist()
                if not zi.is_dir() and not _is_zip_path_unsafe(zi.filename)
            ]
            file_count = len(entries)
            if file_count == 0:
                return _empty("ZIP fayl bo'sh yoki o'qiladigan fayllar yo'q")

            name_to_entry = {
                zi.filename: zi for zi in entries if not _should_skip(zi.filename)
            }
            picked_names = _select_paths(
                list(name_to_entry.keys()), max_files, capstone=capstone, prefer=prefer
            )
            picked = [name_to_entry[n] for n in picked_names]

            blocks: list[str] = []
            included: list[str] = []
            total_bytes = 0
            truncated = False
            for zi in picked:
                if total_bytes >= max_repo_bytes:
                    truncated = True
                    break
                # Zip-bomb guard: refuse to decompress oversized entries.
                # file_size is the declared uncompressed size in the header.
                if zi.file_size > MAX_ZIP_ENTRY_BYTES:
                    continue
                try:
                    raw = zf.read(zi)
                except (zipfile.BadZipFile, KeyError, RuntimeError):
                    # RuntimeError fires for encrypted entries (no password).
                    continue

                try:
                    text = raw.decode("utf-8", errors="replace")
                except Exception:
                    continue

                if len(text) > MAX_FILE_BYTES:
                    text = text[:MAX_FILE_BYTES] + "\n... [truncated]"
                    truncated = True

                if total_bytes + len(text) + 50 > max_repo_bytes:
                    remaining = max_repo_bytes - total_bytes - 50
                    if remaining < 200:
                        truncated = True
                        break
                    text = text[:remaining] + "\n... [truncated]"
                    truncated = True

                blocks.append(f"### {zi.filename}\n```\n{text}\n```")
                included.append(zi.filename)
                total_bytes += len(text) + 50

            if not blocks:
                return _empty(
                    "ZIP'da o'qiladigan kod fayli yo'q (faqat rasm/binar yoki "
                    "barchasi juda katta)"
                )

            return {
                "exists": True,
                "default_branch": "(zip)",
                "file_count": file_count,
                "files_included": included,
                "all_paths": [zi.filename for zi in entries][:MAX_ALL_PATHS],
                "ci_conclusion": None,   # a ZIP never ran GitHub Actions
                "spec_text": _zip_spec_text(zf, entries),
                "content_text": "\n\n".join(blocks),
                "truncated": truncated,
                "error": None,
                # ZIP uploads don't carry git history. The prompt will tell
                # the AI to weight code quality more heavily as a result.
                "authorship": _empty_authorship("ZIP upload — no git history"),
            }
    except zipfile.BadZipFile:
        return _empty("ZIP fayl buzuq yoki noto'g'ri format")
    except Exception as e:
        return _empty(f"ZIP o'qishda xato: {type(e).__name__}")
