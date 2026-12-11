"""Solo capstone: deterministic checks (backend, auth, live URL guard, sole author, verdict)."""
import httpx
import pytest

from app.services import fullstack_capstone_checks as cc


# ---- backend family -------------------------------------------------------------------------

@pytest.mark.parametrize("paths,content,family", [
    (["backend/main.py"], "from fastapi import FastAPI", "fastapi"),
    (["manage.py", "shop/settings.py"], "", "django"),
    (["requirements.txt"], "Django==5.0", "django"),
    (["app.py"], "from flask import Flask", "flask"),
    (["server/index.js"], "const express = require('express')", "express"),
    (["server/index.ts"], "import express from 'express'", "express"),
    (["src/App.tsx"], "import React from 'react'", None),
])
def test_detect_backend(paths, content, family):
    assert cc.detect_backend(paths, content) == family


# ---- auth -----------------------------------------------------------------------------------

@pytest.mark.parametrize("content", [
    "from passlib.context import CryptContext",
    "import jwt\ntoken = jwt.encode(payload, key)",
    "from jose import jwt",
    "from django.contrib.auth import authenticate",
    "from flask_login import LoginManager",
    "const jwt = require('jsonwebtoken')",
    "import bcrypt from 'bcryptjs'",
    "const passport = require('passport')",
])
def test_detect_auth_from_code(content):
    assert cc.detect_auth(["x.py"], content) is True


def test_detect_auth_from_path_and_negative():
    assert cc.detect_auth(["backend/app/routers/auth.py"], "") is True
    assert cc.detect_auth(["src/App.tsx"], "export default function App() {}") is False


# ---- live URL guard -------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "http://example.com", "ftp://example.com", "https://", "https://localhost", "https://127.0.0.1",
    "https://10.0.0.5/app", "https://192.168.1.2", "https://169.254.169.254/latest", "https://[::1]/",
    "https://user:pw@example.com",
])
async def test_live_url_refuses_unsafe(url, monkeypatch):
    monkeypatch.setattr(cc, "_resolve", lambda host: ["10.0.0.1"] if host == "localhost" else [host.strip("[]")])
    res = await cc.check_live_url(url, transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert res["ok"] is False and res["error"]


async def test_live_url_refuses_host_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(cc, "_resolve", lambda host: ["127.0.0.1"])
    res = await cc.check_live_url("https://evil.example.com",
                                  transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert res["ok"] is False


async def test_live_url_ok_and_redirect_checked(monkeypatch):
    monkeypatch.setattr(cc, "_resolve", lambda host: ["10.1.1.1"] if host == "internal.example.com" else ["93.184.216.34"])

    def handler(req):
        if req.url.host == "app.example.com":
            return httpx.Response(200, text="<html>ok</html>")
        if req.url.host == "jump.example.com":
            return httpx.Response(302, headers={"location": "https://internal.example.com/"})
        return httpx.Response(500)

    t = httpx.MockTransport(handler)
    ok = await cc.check_live_url("https://app.example.com", transport=t)
    assert ok["ok"] is True and ok["status"] == 200
    bad = await cc.check_live_url("https://jump.example.com", transport=t)
    assert bad["ok"] is False


async def test_live_url_retries_once_then_fails(monkeypatch):
    monkeypatch.setattr(cc, "_resolve", lambda host: ["93.184.216.34"])
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    res = await cc.check_live_url("https://sleepy.example.com", transport=httpx.MockTransport(handler))
    assert res["ok"] is False and res["status"] == 503 and len(calls) == 2


# ---- sole author ----------------------------------------------------------------------------

def _commit(login=None, email="a@b.c", name="A"):
    return {"author": {"login": login} if login else None,
            "commit": {"author": {"email": email, "name": name}}}


def _gh(meta_owner="ali", commits=None, status=200):
    def handler(req):
        path = req.url.path
        if path == "/repos/ali/shop":
            return httpx.Response(status, json={"owner": {"login": meta_owner}, "private": False, "fork": False})
        if path == "/repos/ali/shop/commits":
            return httpx.Response(200, json=commits or [])
        return httpx.Response(404)
    return httpx.MockTransport(handler)


async def test_sole_author_ok_ignores_bots():
    commits = [_commit("Ali"), _commit("ali"), _commit("dependabot[bot]"), _commit("github-actions[bot]")]
    res = await cc.check_sole_author("https://github.com/ali/shop", "ali", transport=_gh(commits=commits))
    assert res["ok"] is True and res["commits"] == 4 and res["others"] == []


async def test_sole_author_other_login_fails():
    res = await cc.check_sole_author("https://github.com/ali/shop", "ali",
                                     transport=_gh(commits=[_commit("ali"), _commit("vali")]))
    assert res["ok"] is False and res["others"] == ["vali"]


async def test_sole_author_owner_must_be_student():
    res = await cc.check_sole_author("https://github.com/ali/shop", "vali", transport=_gh(commits=[_commit("vali")]))
    assert res["ok"] is False and res["owner_ok"] is False


async def test_sole_author_unlinked_commits_tolerated_up_to_10_percent():
    few = [_commit("ali")] * 10 + [_commit(None)]
    many = [_commit("ali")] * 5 + [_commit(None)] * 2
    assert (await cc.check_sole_author("https://github.com/ali/shop", "ali", transport=_gh(commits=few)))["ok"] is True
    res = await cc.check_sole_author("https://github.com/ali/shop", "ali", transport=_gh(commits=many))
    assert res["ok"] is False and res["unlinked"] == 2


async def test_sole_author_private_or_missing_repo():
    res = await cc.check_sole_author("https://github.com/ali/shop", "ali", transport=_gh(status=404))
    assert res["ok"] is False and res["error"]


# ---- verdict --------------------------------------------------------------------------------

GOOD = dict(
    snapshot={"exists": True, "all_paths": ["a"], "content_text": "", "ci_conclusion": "success"},
    skills={"confirmed": ["react", "typescript", "migrations", "docker", "ci", "tests", "auth"],
            "secret_leaks": []},
    backend="fastapi", live={"ok": True, "status": 200, "error": None},
    author={"ok": True, "owner_ok": True, "commits": 20, "others": [], "unlinked": 0, "error": None},
    review={"score": 90, "rubric": {}, "feedback_uz": "", "feedback_ru": ""},
)


def test_verdict_passes_when_everything_ok():
    v = cc.verdict(**GOOD)
    assert v["passed"] is True
    assert [i["key"] for i in v["items"]] == [k for k, _uz, _ru in cc.CAPSTONE_ITEMS if k != "topic"]
    assert all(i["done"] for i in v["items"])


@pytest.mark.parametrize("change,failed_key", [
    ({"backend": None}, "backend"),
    ({"live": {"ok": False, "status": 503, "error": "x"}}, "deploy"),
    ({"review": {"score": 84, "rubric": {}, "feedback_uz": "", "feedback_ru": ""}}, "ai"),
    ({"skills": {"confirmed": ["react", "migrations", "docker", "ci", "tests", "auth"], "secret_leaks": []}}, "react_ts"),
    ({"skills": {"confirmed": ["react", "typescript", "migrations", "docker", "ci", "tests"], "secret_leaks": []}}, "auth"),
    ({"skills": {"confirmed": ["react", "typescript", "migrations", "docker", "ci_config", "tests", "auth"],
                 "secret_leaks": []}}, "ci"),
    ({"skills": {"confirmed": ["react", "typescript", "migrations", "docker", "ci", "tests", "auth"],
                 "secret_leaks": [{"kind": "env_file", "path": ".env"}]}}, "secrets"),
])
def test_verdict_fails_on_any_check(change, failed_key):
    v = cc.verdict(**{**GOOD, **change})
    assert v["passed"] is False
    assert failed_key in [i["key"] for i in v["items"] if not i["done"]]


def test_review_score_parsing_clamps_and_sums():
    parsed = {"rubric": {"functionality": 30, "code_quality": 18, "backend": 14, "frontend": 15,
                         "auth_security": 9, "tests": 8, "devops": 5}, "feedback_uz": "yaxshi", "feedback_ru": "хорошо"}
    r = cc.parse_review(parsed)
    assert r["rubric"]["functionality"] == 25   # clamped to its max
    assert r["score"] == 25 + 18 + 14 + 15 + 9 + 8 + 5
    assert cc.parse_review("garbage")["score"] == 0


# ---- wiring ---------------------------------------------------------------------------------

async def test_auth_is_an_ai_confirmable_tag_but_never_auto_detected(monkeypatch):
    from app.services import skill_signals as ss

    async def fake_chain(prompt, max_tokens, validator):
        assert "auth" in prompt
        return "", {"confirmed": ["auth"]}, "p", []
    monkeypatch.setattr(ss, "call_chain", fake_chain)
    assert await ss.confirm_skills({"all_paths": ["auth.py"], "content_text": ""}, ["auth"]) == ["auth"]
    assert "auth" not in ss.detect_skill_signals(["backend/auth.py"], "from passlib.context import CryptContext")


def test_capstone_table_comes_from_create_all():
    """Prod runs no alembic: the capstone is a NEW table (create_all), not new columns on old tables."""
    import app.db.base  # noqa: F401  registers every model
    from app.db.base_class import Base
    assert "fullstack_capstones" in Base.metadata.tables
    cols = set(Base.metadata.tables["fullstack_capstones"].c.keys())
    assert {"student_id", "topic_status", "repo_url", "live_url", "status", "attempts", "result_json"} <= cols
