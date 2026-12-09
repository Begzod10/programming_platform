"""Merged PRs by a student, approved by a teammate, read from the GitHub API."""
from unittest.mock import AsyncMock, MagicMock, patch

from app.services import github_workflow_check as gwc

REPO = "https://github.com/lead/team-repo"


def _resp(status, body=None):
    r = MagicMock(status_code=status, headers={})
    r.json = MagicMock(return_value=body)
    return r


def _client():
    c = MagicMock()
    c.__aenter__ = AsyncMock(return_value=c)
    c.__aexit__ = AsyncMock(return_value=False)
    return c


def _pr(n, author, merged=True):
    return {"number": n, "title": f"PR {n}", "html_url": f"https://github.com/lead/team-repo/pull/{n}",
            "user": {"login": author}, "merged_at": "2026-12-01T10:00:00Z" if merged else None}


def _router(pulls, reviews, pulls_status=200):
    calls = []

    async def get(_c, url):
        calls.append(url)
        if url.endswith("/pulls?state=closed&per_page=100"):
            return _resp(pulls_status, pulls)
        for n, revs in reviews.items():
            if url.endswith(f"/pulls/{n}/reviews?per_page=100"):
                return _resp(200, revs)
        return _resp(404)
    return get, calls


async def _run(pulls, reviews, author="Ali", reviewers=("vali",), **kw):
    get, calls = _router(pulls, reviews, **kw)
    with patch.object(gwc, "_gh_get", new=get), patch.object(gwc.httpx, "AsyncClient", return_value=_client()):
        return await gwc.check_repo_prs(REPO, author, list(reviewers)), calls


async def test_merged_pr_approved_by_a_teammate_counts():
    out, _ = await _run([_pr(1, "ali")], {1: [{"state": "APPROVED", "user": {"login": "Vali"}}]})
    assert out["error"] is None
    assert [p["number"] for p in out["prs"]] == [1]
    assert out["prs"][0]["approved_by"] == "vali" and out["prs"][0]["url"].endswith("/pull/1")


async def test_comment_outsider_self_approval_and_unmerged_do_not_count():
    pulls = [_pr(1, "ali"), _pr(2, "ali"), _pr(3, "ali"), _pr(4, "ali", merged=False), _pr(5, "vali")]
    reviews = {
        1: [{"state": "COMMENTED", "user": {"login": "vali"}}],
        2: [{"state": "APPROVED", "user": {"login": "stranger"}}],
        3: [{"state": "APPROVED", "user": {"login": "ali"}}],
        4: [{"state": "APPROVED", "user": {"login": "vali"}}],
        5: [{"state": "APPROVED", "user": {"login": "ali"}}],
    }
    out, calls = await _run(pulls, reviews, reviewers=("vali", "ali"))
    assert out["prs"] == [] and out["error"] is None
    assert not any("/pulls/4/" in c or "/pulls/5/" in c for c in calls)     # no review call for those


async def test_private_or_missing_repo_is_an_error():
    out, _ = await _run([], {}, pulls_status=404)
    assert out["prs"] == [] and "yopiq" in out["error"]


async def test_no_reviewers_means_no_api_calls():
    out, calls = await _run([_pr(1, "ali")], {}, reviewers=())
    assert out["prs"] == [] and calls == []


async def test_stops_after_enough_prs():
    pulls = [_pr(n, "ali") for n in range(1, 6)]
    reviews = {n: [{"state": "APPROVED", "user": {"login": "vali"}}] for n in range(1, 6)}
    out, calls = await _run(pulls, reviews)
    assert len(out["prs"]) == gwc.MIN_REVIEWED_PRS
    assert sum("/reviews" in c for c in calls) == gwc.MIN_REVIEWED_PRS


async def test_user_exists():
    async def get(_c, url):
        return _resp(200 if url.endswith("/users/real") else 404 if url.endswith("/users/ghost") else 403)
    with patch.object(gwc, "_gh_get", new=get), patch.object(gwc.httpx, "AsyncClient", return_value=_client()):
        assert await gwc.github_user_exists("real") is True
        assert await gwc.github_user_exists("ghost") is False
        assert await gwc.github_user_exists("limited") is None
