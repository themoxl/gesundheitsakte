from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import REPO_ROOT, Settings
from tests.helpers import ORIGIN, PASSWORD


def test_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self' 'wasm-unsafe-eval'" in csp
    assert "img-src 'self' blob: data:" in csp and "worker-src 'self' blob:" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


def test_frame_ancestors_setting(make_app) -> None:
    app = make_app(frame_ancestors=["https://ha.example.ts.net:8443"])
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.get("/api/v1/health")
        assert "frame-ancestors https://ha.example.ts.net:8443;" in response.headers["content-security-policy"]
        assert "x-frame-options" not in response.headers
        rejected = client.get("/api/v1/health", headers={"Host": "evil.example"})
        assert rejected.status_code == 403 and "x-frame-options" not in rejected.headers


@pytest.mark.parametrize(
    "value",
    ["https://ha.example; script-src *", "'self'", "https://ha.example/path", "*", "ftp://ha.example", "https://"],
)
def test_frame_ancestors_must_be_plain_origins(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path / "d", frame_ancestors=[value])


def test_frame_ancestors_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GA_FRAME_ANCESTORS", "https://a.example:8443/, http://b.example")
    assert Settings(data_dir=tmp_path / "d").frame_ancestors == ["https://a.example:8443", "http://b.example"]


@pytest.mark.parametrize(("value", "expected"), [("auto", "auto"), ("true", True), ("false", False), ("1", True)])
def test_secure_cookies_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str, expected) -> None:
    monkeypatch.setenv("GA_SECURE_COOKIES", value)
    assert Settings(data_dir=tmp_path / "d").secure_cookies == expected


def test_secure_cookies_rejects_other_words(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path / "d", secure_cookies="sometimes")  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    ("setting", "headers", "name", "secure"),
    [
        (False, {}, "ga_session", False),
        (True, {}, "ga_session", True),
        # plain HTTP (e.g. at home): own cookie without Secure - a Secure one could not be set at all
        ("auto", {}, "ga_session_http", False),
        ("auto", {"X-Forwarded-Proto": "https"}, "ga_session", True),  # behind HTTPS (e.g. Tailscale serve)
        ("auto", {"X-Forwarded-Proto": "HTTPS, http"}, "ga_session", True),  # first hop counts
        ("auto", {"X-Forwarded-Proto": "http"}, "ga_session_http", False),
    ],
)
def test_session_cookie_name_and_secure_flag(make_app, setting, headers: dict, name: str, secure: bool) -> None:
    app = make_app(secure_cookies=setting)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN, **headers}) as client:
        response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert response.status_code == 201, response.text
        cookie = response.headers["set-cookie"].lower()
        assert cookie.startswith(f"{name}=")
        assert "samesite=strict" in cookie and "httponly" in cookie
        assert ("secure" in cookie.split("; ")) is secure
        # explicitly: the test client never sends a Secure cookie to its http:// base URL
        me = client.get("/api/v1/auth/me", headers={"Cookie": _cookie(response), **headers})
        assert me.json()["username"] == "admin"


def _cookie(response) -> str:
    """``name=value`` of the session cookie a response sets."""
    return response.headers["set-cookie"].split(";")[0]


def test_session_cookie_auto_over_https(make_app) -> None:
    app = make_app(secure_cookies="auto")
    with TestClient(app, base_url="https://127.0.0.1:8000", headers={"Origin": "https://127.0.0.1:8000"}) as client:
        response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        cookie = response.headers["set-cookie"].lower()
        assert response.status_code == 201 and cookie.startswith("ga_session=") and "secure" in cookie.split("; ")


def test_auto_keeps_https_and_http_sessions_apart(make_app) -> None:
    """Same host name via HTTPS and plain HTTP (e.g. https://akte.example and http://akte.example:8090).

    Cookies are sent explicitly as a browser would: via HTTPS both, via plain HTTP only the non-Secure one.
    """
    app = make_app(secure_cookies="auto")
    https = {"X-Forwarded-Proto": "https"}
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:

        def me(cookie: str, **headers: str) -> int:
            client.cookies.clear()
            return client.get("/api/v1/auth/me", headers={"Cookie": cookie, **headers}).status_code

        http_cookie = _cookie(client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}))
        assert http_cookie.startswith("ga_session_http=")
        # the plain-HTTP session does not count via HTTPS
        assert me(http_cookie, **https) == 401
        client.cookies.clear()
        https_cookie = _cookie(
            client.post("/api/v1/auth/login", json={"username": "admin", "password": PASSWORD}, headers=https)
        )
        assert https_cookie.startswith("ga_session=")
        both = f"{https_cookie}; {http_cookie}"
        assert me(both, **https) == 200
        assert me(http_cookie) == 200
        # logging out via HTTP ends only the HTTP session
        client.cookies.clear()
        logout = client.post("/api/v1/auth/logout", headers={"Cookie": http_cookie})
        assert logout.status_code == 204 and logout.headers["set-cookie"].startswith("ga_session_http=")
        assert me(http_cookie) == 401
        assert me(both, **https) == 200


def test_http_session_cookie_also_needs_an_origin(make_app) -> None:
    app = make_app(secure_cookies="auto")
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        assert "ga_session_http" in client.cookies
        client.headers.pop("Origin")
        response = client.post("/api/v1/auth/logout")
        assert response.status_code == 403 and response.json()["detail"]["code"] == "origin_required"


def test_host_check(app) -> None:
    with TestClient(app, base_url="http://evil.example:8000") as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 403 and response.json()["detail"]["code"] == "host_not_allowed"
    with TestClient(app, base_url="http://localhost:5173") as client:
        assert client.get("/api/v1/health").status_code == 200


def test_allowed_hosts_setting(make_app) -> None:
    app = make_app(allowed_hosts=[".ts.net"])
    with TestClient(app, base_url="https://nas.tail1234.ts.net") as client:
        assert client.get("/api/v1/health").status_code == 200


def test_origin_check_for_unsafe_methods(admin_client: TestClient, app) -> None:
    evil = admin_client.post("/api/v1/persons", json={"displayName": "X"}, headers={"Origin": "http://evil.example"})
    assert evil.status_code == 403 and evil.json()["detail"]["code"] == "origin_mismatch"
    cross = admin_client.post("/api/v1/persons", json={"displayName": "X"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert cross.status_code == 403
    # cookie present but no Origin -> blocked (CSRF protection)
    cookie = admin_client.cookies.get("ga_session")
    with TestClient(app, base_url=ORIGIN, cookies={"ga_session": cookie}) as bare:
        response = bare.post("/api/v1/persons", json={"displayName": "X"})
        assert response.status_code == 403 and response.json()["detail"]["code"] == "origin_required"
        assert bare.get("/api/v1/persons").status_code == 200  # safe methods are fine


def test_allowed_origins_setting(make_app) -> None:
    app = make_app(allowed_origins=["http://localhost:5173"])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": "http://localhost:5173"}) as client:
        response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert response.status_code == 201


def test_body_size_limit(make_app) -> None:
    app = make_app(max_body_mb=1)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        response = client.post(
            "/api/v1/auth/login", content=b"x" * (1024 * 1024 + 10), headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 413 and response.json()["detail"]["code"] == "payload_too_large"


def test_data_dir_inside_repo_is_refused() -> None:
    with pytest.raises(ValidationError, match="outside the repository"):
        Settings(data_dir=REPO_ROOT / "data")


def test_secret_key_generated(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "d")
    first = settings.load_secret()
    assert len(first) >= 32 and settings.load_secret() == first


def test_spa_fallback(make_app, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    app = make_app(frontend_dist=dist)
    with TestClient(app, base_url=ORIGIN) as client:
        assert "id=root" in client.get("/persons/123").text
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
        api = client.get("/api/v1/unknown")
        assert api.status_code == 404 and api.json()["detail"]["code"] == "not_found"
        assert client.get("/../secret.key").status_code in (200, 404)  # never escapes dist
        assert "id=root" in client.get("/%2e%2e/%2e%2e/etc/passwd").text
