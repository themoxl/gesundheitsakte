"""One-time login links for the Home Assistant sidebar panel (synthetic accounts only)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.auth.service import LoginTickets
from tests.helpers import ORIGIN, PASSWORD, create_person

LINK = "/api/v1/home_assistant/login-link"


def _browser(app: FastAPI) -> TestClient:
    """A second browser without a session (shares the running app)."""
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


def _token(client: TestClient, person_id: str, scopes: list[str]) -> str:
    response = client.post("/api/v1/auth/tokens", json={"name": "HA panel", "personId": person_id, "scopes": scopes})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def _link(app: FastAPI, token: str) -> dict:
    with _browser(app) as ha:
        response = ha.post(LINK, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def test_login_link_needs_the_explicit_scope(app: FastAPI, admin_client: TestClient, person: dict) -> None:
    plain = _token(admin_client, person["id"], ["ha.read", "ha.vitals"])
    response = admin_client.post(LINK, headers={"Authorization": f"Bearer {plain}"})
    assert response.status_code == 403 and response.json()["detail"]["code"] == "insufficient_scope"
    assert admin_client.post(LINK).status_code == 401  # a browser session is not enough
    login = _token(admin_client, person["id"], ["ha.read", "ha.login"])
    status = admin_client.get("/api/v1/home_assistant/status", headers={"Authorization": f"Bearer {login}"})
    assert "ha.login" in status.json()["capabilities"]


def test_login_link_logs_in_once(app: FastAPI, admin_client: TestClient, person: dict) -> None:
    token = _token(admin_client, person["id"], ["ha.read", "ha.login"])
    link = _link(app, token)
    assert link["expiresIn"] == 60 and link["path"].startswith("/api/v1/auth/ticket?ticket=")
    browser = _browser(app)
    assert browser.get("/api/v1/auth/me").status_code == 401
    response = browser.get(link["path"], follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert browser.get("/api/v1/auth/me").json()["username"] == "admin"

    # a link works exactly once
    stranger = _browser(app)
    again = stranger.get(link["path"], follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"] == "/" and "set-cookie" not in again.headers
    assert stranger.get("/api/v1/auth/me").status_code == 401

    # opening the panel again keeps the existing session instead of creating a new one
    reopened = browser.get(_link(app, token)["path"], follow_redirects=False)
    assert reopened.status_code == 303 and "set-cookie" not in reopened.headers
    assert browser.get("/api/v1/auth/me").status_code == 200
    browser.close()
    stranger.close()


@pytest.mark.parametrize(("headers", "secure"), [({}, False), ({"X-Forwarded-Proto": "https"}, True)])
def test_login_link_with_auto_secure_cookies(make_app, headers: dict, secure: bool) -> None:
    """One instance under an HTTPS name and a plain-HTTP address at home (``GA_SECURE_COOKIES=auto``)."""
    app = make_app(secure_cookies="auto")
    https = "https://127.0.0.1:8000"
    with TestClient(app, base_url=https, headers={"Origin": https}) as admin:
        assert admin.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).is_success
        token = _token(admin, create_person(admin)["id"], ["ha.read", "ha.login"])
        link = _link(app, token)
        browser = TestClient(app, base_url=ORIGIN, headers=headers)
        response = browser.get(link["path"], follow_redirects=False)
        assert response.status_code == 303
        cookie = response.headers["set-cookie"].lower()
        assert cookie.startswith("ga_session=" if secure else "ga_session_http=")
        assert "samesite=strict" in cookie and ("secure" in cookie.split("; ")) is secure
        if not secure:  # over plain HTTP the session works right away
            assert browser.get("/api/v1/auth/me").json()["username"] == "admin"
        browser.close()


@pytest.mark.parametrize(
    ("target", "expected"),
    [("/labs?tab=trend", "/labs?tab=trend"), ("//evil.example", "/"), ("https://evil.example", "/"), ("/\\evil", "/")],
)
def test_login_link_only_redirects_within_the_app(
    app: FastAPI, admin_client: TestClient, person: dict, target: str, expected: str
) -> None:
    token = _token(admin_client, person["id"], ["ha.read", "ha.login"])
    with _browser(app) as browser:
        path = _link(app, token)["path"] + "&next=" + quote(target, safe="")
        response = browser.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == expected


def test_revoked_token_voids_open_links(app: FastAPI, admin_client: TestClient, person: dict) -> None:
    token = _token(admin_client, person["id"], ["ha.read", "ha.login"])
    link = _link(app, token)
    token_id = admin_client.get("/api/v1/auth/tokens").json()["items"][0]["id"]
    assert admin_client.delete(f"/api/v1/auth/tokens/{token_id}").status_code == 204
    with _browser(app) as browser:
        response = browser.get(link["path"], follow_redirects=False)
        assert response.status_code == 303 and "set-cookie" not in response.headers
        assert browser.get("/api/v1/auth/me").status_code == 401
        garbage = browser.get("/api/v1/auth/ticket?ticket=not-a-ticket", follow_redirects=False)
        assert garbage.status_code == 303 and garbage.headers["location"] == "/"


def test_tickets_expire_and_stay_bounded() -> None:
    expired = LoginTickets(ttl=0)
    assert expired.redeem(expired.issue("user-1")) is None
    tickets = LoginTickets(max_open=2)
    first, second, third = tickets.issue("u1"), tickets.issue("u2", "t2"), tickets.issue("u3")
    assert tickets.redeem(first) is None  # the oldest open link made room
    assert tickets.redeem(second) == ("u2", "t2")
    assert tickets.redeem(second) is None
    assert tickets.redeem(third) == ("u3", None)
