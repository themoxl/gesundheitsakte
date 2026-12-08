from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.helpers import PASSWORD, create_person, login


def test_setup_only_once_and_status(client: TestClient) -> None:
    assert client.get("/api/v1/auth/status").json() == {"needsSetup": True, "authenticated": False}
    assert client.get("/api/v1/auth/me").status_code == 401
    response = client.post("/api/v1/auth/setup", json={"username": "Admin", "password": PASSWORD})
    assert response.status_code == 201
    assert response.json()["username"] == "admin"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/v1/auth/status").json() == {"needsSetup": False, "authenticated": True}
    again = client.post("/api/v1/auth/setup", json={"username": "x2", "password": PASSWORD})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "setup_done"


def test_short_password_rejected(client: TestClient) -> None:
    response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": "short"})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "validation_error"
    assert "short" not in response.text  # submitted values are never echoed


def test_login_logout(admin_client: TestClient) -> None:
    assert admin_client.post("/api/v1/auth/logout").status_code == 204
    assert admin_client.get("/api/v1/auth/me").status_code == 401
    wrong = admin_client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"})
    assert wrong.status_code == 401 and wrong.json()["detail"]["code"] == "invalid_credentials"
    login(admin_client, "admin")
    assert admin_client.get("/api/v1/auth/me").json()["role"] == "admin"


def test_tampered_cookie_rejected(admin_client: TestClient) -> None:
    value = admin_client.cookies.get("ga_session")
    assert value
    admin_client.cookies.set("ga_session", value[:-2] + "xx")
    assert admin_client.get("/api/v1/auth/me").status_code == 401


def test_member_access_restrictions(
    admin_client: TestClient, member_client: TestClient, grant: Callable[[str, str], None]
) -> None:
    anna = create_person(admin_client, "Anna")
    ben = create_person(admin_client, "Ben")
    assert member_client.get("/api/v1/persons").json()["total"] == 0
    assert member_client.get(f"/api/v1/persons/{anna['id']}").status_code == 403
    assert member_client.post("/api/v1/persons", json={"displayName": "X"}).status_code == 403

    grant(anna["id"], "read")
    listed = member_client.get("/api/v1/persons").json()
    assert [p["id"] for p in listed["items"]] == [anna["id"]]
    assert listed["items"][0]["canWrite"] is False
    assert member_client.patch(f"/api/v1/persons/{anna['id']}", json={"bloodGroup": "A+"}).status_code == 403
    assert member_client.get(f"/api/v1/persons/{ben['id']}").status_code == 403

    grant(anna["id"], "write")
    response = member_client.patch(f"/api/v1/persons/{anna['id']}", json={"bloodGroup": "A+"})
    assert response.status_code == 200 and response.json()["bloodGroup"] == "A+"
    assert member_client.get("/api/v1/auth/users").status_code == 403
    me = member_client.get("/api/v1/auth/me").json()
    assert me["personAccess"] == [{"personId": anna["id"], "level": "write"}]


def test_last_admin_protected(admin_client: TestClient) -> None:
    me = admin_client.get("/api/v1/auth/me").json()
    response = admin_client.patch(f"/api/v1/auth/users/{me['id']}", json={"role": "member"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "last_admin"
    assert admin_client.delete(f"/api/v1/auth/users/{me['id']}").status_code == 409


def test_api_tokens(admin_client: TestClient, person: dict) -> None:
    created = admin_client.post("/api/v1/auth/tokens", json={"name": "Home Assistant", "scopes": ["ingest"]})
    assert created.status_code == 201
    token = created.json()
    assert token["token"].startswith("ga_") and token["tokenPrefix"] == token["token"][:10]
    listed = admin_client.get("/api/v1/auth/tokens").json()
    assert listed["total"] == 1 and "token" not in listed["items"][0]
    assert admin_client.delete(f"/api/v1/auth/tokens/{token['id']}").status_code == 204
    assert admin_client.get("/api/v1/auth/tokens").json()["items"][0]["revokedAt"] is not None


def test_member_token_needs_person(member_client: TestClient) -> None:
    response = member_client.post("/api/v1/auth/tokens", json={"name": "x", "scopes": ["ingest"]})
    assert response.status_code == 403 and response.json()["detail"]["code"] == "person_required"


def test_change_password(admin_client: TestClient) -> None:
    body = {"currentPassword": PASSWORD, "newPassword": "another-pass-456"}
    assert admin_client.put("/api/v1/auth/me/password", json=body).status_code == 204
    admin_client.post("/api/v1/auth/logout")
    login(admin_client, "admin", "another-pass-456")
