"""Git workflow evidence from the GitHub API (Full Stack certificate).

A PR counts when it was MERGED into the team repo, was opened by the student's GitHub login,
and got an APPROVED review from another team member (by that member's GitHub login on their
profile). Self-approval, comments and reviews from outsiders do not count. The repo must be
public. A merged PR authored by the login is also the ownership proof for that login.

API cost per repo: 1 call for closed PRs (newest 100) + 1 call per candidate PR, stopping once
MIN_REVIEWED_PRS are found. Results are cached by the caller (fullstack_git_checks).
"""
from typing import Optional

import httpx

from app.config import settings
from app.services.github_repo_service import REQUEST_TIMEOUT, _gh_get, parse_github_url

MIN_REVIEWED_PRS = 2
MAX_CANDIDATES = 15          # review calls per repo, at most


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT, proxy=settings.HTTP_PROXY or None, follow_redirects=True)


async def github_user_exists(login: str) -> Optional[bool]:
    """True / False from GitHub; None when GitHub cannot tell (rate limit, outage, network)."""
    try:
        async with _client() as client:
            resp = await _gh_get(client, f"https://api.github.com/users/{login}")
    except (httpx.HTTPError, OSError):
        return None
    if resp.status_code == 200:
        return True
    if resp.status_code == 404:
        return False
    return None


def _login(obj) -> str:
    return str(((obj or {}).get("login") or "")).lower()


async def check_repo_prs(repo_url: str, author: str, reviewers: list[str]) -> dict:
    """{"error": str|None, "prs": [{"number", "title", "url", "merged_at", "approved_by"}]}"""
    author = (author or "").lower()
    allowed = {r.lower() for r in reviewers if r and r.lower() != author}
    parsed = parse_github_url(repo_url or "")
    if parsed is None:
        return {"error": "GitHub havolasi noto'g'ri", "prs": []}
    if not author or not allowed:
        return {"error": None, "prs": []}
    owner, repo, _ = parsed
    base = f"https://api.github.com/repos/{owner}/{repo}"
    prs: list[dict] = []
    try:
        async with _client() as client:
            resp = await _gh_get(client, f"{base}/pulls?state=closed&per_page=100")
            if resp.status_code == 404:
                return {"error": "Repo topilmadi yoki yopiq (private) — public bo'lishi kerak", "prs": []}
            if resp.status_code != 200:
                return {"error": f"GitHub javob bermadi ({resp.status_code}), keyinroq urinib ko'ring", "prs": []}
            pulls = resp.json() or []
            candidates = [p for p in pulls if isinstance(p, dict) and p.get("merged_at")
                          and _login(p.get("user")) == author][:MAX_CANDIDATES]
            for pr in candidates:
                rev = await _gh_get(client, f"{base}/pulls/{pr['number']}/reviews?per_page=100")
                if rev.status_code != 200:
                    continue
                approver = next((_login(r.get("user")) for r in (rev.json() or [])
                                 if isinstance(r, dict) and r.get("state") == "APPROVED"
                                 and _login(r.get("user")) in allowed), None)
                if approver:
                    prs.append({"number": pr["number"], "title": pr.get("title") or "",
                                "url": pr.get("html_url") or f"https://github.com/{owner}/{repo}/pull/{pr['number']}",
                                "merged_at": pr.get("merged_at"), "approved_by": approver})
                    if len(prs) >= MIN_REVIEWED_PRS:
                        break
    except (httpx.HTTPError, OSError, ValueError):
        return {"error": "GitHub bilan bog'lanib bo'lmadi, keyinroq urinib ko'ring", "prs": prs}
    return {"error": None, "prs": prs}
