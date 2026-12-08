"""Shared pytest fixtures for ALL backend tests (core tests in ``tests/`` and module tests in
``app/modules/<name>/tests/``). Every test gets its own temporary DATA_DIR; the job worker thread is off,
run jobs explicitly with ``run_jobs(app)``.

Fixtures:
    settings        Settings with tmp DATA_DIR (worker off, empty catalog dir unless overridden); the DATA_DIR
                    starts with a copy of a database migrated to Alembic head (``migrated_db_template``)
    make_app        factory ``make_app(extra_plugins=[...], catalog_dir=...)`` -> FastAPI app
    app             app with all discovered plugins
    client          TestClient (context-managed: lifespan runs, DB created), Origin header preset
    admin_client    client logged in as admin "admin" (setup done)
    person          a person created by the admin (dict, camelCase JSON)
    member_client   second client logged in as member "mitglied" (no grants yet), shares the app
    grant           ``grant(person_id, level)`` gives the member access
    run_jobs        ``run_jobs(app)`` runs all due jobs synchronously
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person, login


@pytest.fixture(scope="session")
def migrated_db_template(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    """An empty database migrated to Alembic head once per test session; every test starts from a copy (the app's
    ``init_db`` then sees head and skips the upgrade). ``None`` while no revision exists (create_all)."""
    from alembic import command

    from app.db import Database
    from app.initdb import alembic_config, has_revisions

    if not has_revisions():
        return None
    path = tmp_path_factory.mktemp("db-template") / "app.db"
    db = Database(f"sqlite:///{path.as_posix()}")
    try:
        command.upgrade(alembic_config(db), "head")
        with db.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        db.dispose()
    return path


@pytest.fixture
def settings(tmp_path: Path, migrated_db_template: Path | None) -> Settings:
    catalog = tmp_path / "catalog"
    (catalog / "observations").mkdir(parents=True)
    if migrated_db_template is not None:
        (tmp_path / "data").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(migrated_db_template, tmp_path / "data" / "app.db")
    return Settings(
        data_dir=tmp_path / "data",
        worker_enabled=False,
        catalog_dir=catalog,
        frontend_dist=tmp_path / "no-frontend",
        secret_key="test-secret-key-0123456789abcdef0123456789",
    )


@pytest.fixture
def make_app(settings: Settings) -> Callable[..., FastAPI]:
    def factory(extra_plugins: Sequence[Plugin] = (), **overrides: object) -> FastAPI:
        current = settings.model_copy(update=overrides) if overrides else settings
        return create_app(current, extra_plugins=extra_plugins)

    return factory


@pytest.fixture
def app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app()


def open_client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with open_client(app) as test_client:
        yield test_client


@pytest.fixture
def admin_client(client: TestClient) -> TestClient:
    response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client


@pytest.fixture
def person(admin_client: TestClient) -> dict:
    return create_person(admin_client)


@pytest.fixture
def member_client(admin_client: TestClient, app: FastAPI) -> Iterator[TestClient]:
    response = admin_client.post(
        "/api/v1/auth/users", json={"username": "mitglied", "password": PASSWORD, "role": "member"}
    )
    assert response.status_code == 201, response.text
    member = open_client(app)  # lifespan already running via admin_client; plain client shares the app
    login(member, "mitglied")
    yield member
    member.close()


@pytest.fixture
def grant(admin_client: TestClient) -> Callable[[str, str], None]:
    def _grant(person_id: str, level: str = "read") -> None:
        users = admin_client.get("/api/v1/auth/users").json()["items"]
        member = next(u for u in users if u["username"] == "mitglied")
        access = [*member["personAccess"], {"personId": person_id, "level": level}]
        response = admin_client.put(f"/api/v1/auth/users/{member['id']}/access", json=access)
        assert response.status_code == 200, response.text

    return _grant


@pytest.fixture
def run_jobs() -> Callable[[FastAPI], int]:
    def _run(app: FastAPI) -> int:
        return app.state.job_runner.run_until_idle()

    return _run
