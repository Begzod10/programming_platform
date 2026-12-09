"""A student's GitHub login on the profile (Full Stack: Git workflow requirement)."""
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from app.services import github_workflow_check as gwc

ME = "/api/v1/student/me"


async def _student(async_client):
    username = f"gh_{uuid.uuid4().hex[:8]}"
    reg = await async_client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "pass12345"})
    assert reg.status_code == 201, reg.text
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


def _exists(value):
    return patch.object(gwc, "github_user_exists", new=AsyncMock(return_value=value))


async def test_login_is_saved_lowercase_and_returned(async_client):
    h = await _student(async_client)
    login = f"Octo-{uuid.uuid4().hex[:6]}"
    with _exists(True) as ex:
        r = await async_client.put(ME, json={"github_username": f"  {login} "}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["github_username"] == login.lower()
    ex.assert_awaited_once_with(login.lower())
    assert (await async_client.get(ME, headers=h)).json()["github_username"] == login.lower()


@pytest.mark.parametrize("bad", ["-octo", "octo-", "oc--to", "has space", "a" * 40, "octo_cat", "octo/cat"])
async def test_bad_format_is_rejected(async_client, bad):
    h = await _student(async_client)
    with _exists(True):
        r = await async_client.put(ME, json={"github_username": bad}, headers=h)
    assert r.status_code == 422


async def test_unknown_github_user_is_rejected_but_github_trouble_is_not(async_client):
    h = await _student(async_client)
    with _exists(False):
        r = await async_client.put(ME, json={"github_username": f"nobody{uuid.uuid4().hex[:6]}"}, headers=h)
    assert r.status_code == 422
    with _exists(None):                      # rate limit / network: do not block the student
        r = await async_client.put(ME, json={"github_username": f"maybe{uuid.uuid4().hex[:6]}"}, headers=h)
    assert r.status_code == 200


async def test_login_is_unique_case_insensitively(async_client):
    login = f"dup{uuid.uuid4().hex[:6]}"
    a, b = await _student(async_client), await _student(async_client)
    with _exists(True):
        assert (await async_client.put(ME, json={"github_username": login}, headers=a)).status_code == 200
        r = await async_client.put(ME, json={"github_username": login.upper()}, headers=b)
    assert r.status_code == 409


async def test_empty_value_clears_the_login(async_client):
    h = await _student(async_client)
    with _exists(True):
        await async_client.put(ME, json={"github_username": f"clr{uuid.uuid4().hex[:6]}"}, headers=h)
        r = await async_client.put(ME, json={"github_username": ""}, headers=h)
    assert r.status_code == 200 and r.json()["github_username"] is None


async def test_saving_the_same_login_again_does_not_call_github(async_client):
    h = await _student(async_client)
    login = f"same{uuid.uuid4().hex[:6]}"
    with _exists(True):
        await async_client.put(ME, json={"github_username": login}, headers=h)
    with _exists(True) as ex:
        r = await async_client.put(ME, json={"github_username": login, "bio": "x"}, headers=h)
    assert r.status_code == 200
    ex.assert_not_called()
