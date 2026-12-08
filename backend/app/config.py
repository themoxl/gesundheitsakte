"""Application settings (environment prefix ``GA_``) and logging setup.

Important variables (all optional):

=========================  =========================================================================
``GA_DATA_DIR``            App data (SQLite, originals, derived files). Default ``%LOCALAPPDATA%/Gesundheitsakte``
                           on Windows, ``~/.local/share/gesundheitsakte`` elsewhere. Must be outside the repo.
``GA_HOST`` / ``GA_PORT``  Bind address for ``app serve`` (default ``127.0.0.1:8000``).
``GA_ALLOWED_HOSTS``       Extra host names the server answers to (comma separated, ``.example.org`` = suffix).
``GA_ALLOWED_ORIGINS``     Extra origins for unsafe requests (comma separated, e.g. ``http://localhost:5173``).
``GA_LOCAL_ONLY``          Default of the global "Nur lokal" AI switch (plan.md §8). Default ``true``.
``GA_LOG_LEVEL``           ``INFO`` by default. INFO logs never contain values or document text.
``GA_MAX_BODY_MB``         Request body limit, default 200 (DICOM zips).
``GA_SECURE_COOKIES``      Set ``true`` behind HTTPS so the session cookie gets ``Secure``. ``auto``: only for
                           requests that arrived via HTTPS (directly or ``X-Forwarded-Proto: https``), for an
                           HTTPS name next to plain-HTTP addresses (own cookie, see app.core.auth.cookies).
``GA_WORKER_ENABLED``      Run the in-process job worker thread (tests switch it off).
``GA_CATALOG_DIR``         Catalog YAML directory, default ``<repo>/catalog``.
``GA_FRONTEND_DIST``       Built frontend, default ``<repo>/frontend/dist`` (served only when it exists).
``GA_SECRET_KEY``          Optional fixed server secret (otherwise generated into ``DATA_DIR/secret.key``).
=========================  =========================================================================
"""

from __future__ import annotations

import contextlib
import logging
import os
import secrets
import sys
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


class ConfigError(ValueError):
    """Raised when the configuration is unsafe or invalid (the app refuses to start)."""


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Gesundheitsakte"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "gesundheitsakte"


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


def ensure_outside_repo(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if resolved == REPO_ROOT or resolved.is_relative_to(REPO_ROOT):
        raise ConfigError(
            f"GA_DATA_DIR must be outside the repository ({REPO_ROOT}). Real health data never goes into the repo."
        )
    return resolved


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GA_", extra="ignore")

    data_dir: Path = Field(default_factory=default_data_dir)
    host: str = "127.0.0.1"
    port: int = 8000
    local_only: bool = True
    log_level: str = "INFO"
    max_body_mb: int = 200
    allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Origins that may embed the app in a frame (e.g. a Home Assistant sidebar panel). Empty = nobody.
    frame_ancestors: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # "auto": Secure only for requests that arrived via HTTPS (see app.core.auth.cookies).
    secure_cookies: bool | Literal["auto"] = False
    session_days: int = 30
    worker_enabled: bool = True
    worker_poll_seconds: float = 1.0
    catalog_dir: Path = REPO_ROOT / "catalog"
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"
    secret_key: str | None = None

    @field_validator("allowed_hosts", "allowed_origins", "frame_ancestors", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("frame_ancestors")
    @classmethod
    def _plain_origins(cls, value: list[str]) -> list[str]:
        # Each entry ends up verbatim in the CSP header: only scheme://host[:port], nothing else.
        for origin in value:
            parts = urlsplit(origin)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username is not None
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
                or any(c.isspace() or c in ";,'\"" for c in origin)
            ):
                raise ValueError(f"GA_FRAME_ANCESTORS: {origin!r} is not a plain origin like https://host:8443")
        return [o.rstrip("/") for o in value]

    @model_validator(mode="after")
    def _data_dir_outside_repo(self) -> Settings:
        self.data_dir = ensure_outside_repo(self.data_dir)
        return self

    # --- derived paths -------------------------------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def library_dir(self) -> Path:
        return self.data_dir / "library"

    @property
    def derived_dir(self) -> Path:
        return self.data_dir / "derived"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def secret_path(self) -> Path:
        return self.data_dir / "secret.key"

    @property
    def max_body_bytes(self) -> int:
        return self.max_body_mb * 1024 * 1024

    def ensure_dirs(self) -> None:
        for directory in (self.data_dir, self.library_dir, self.derived_dir, self.backups_dir, self.tmp_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def load_secret(self) -> bytes:
        """Return the server secret; generated once into ``DATA_DIR/secret.key``."""
        if self.secret_key:
            return self.secret_key.encode()
        path = self.secret_path
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(32), encoding="ascii")
            with contextlib.suppress(OSError):  # best effort on Windows
                path.chmod(0o600)
        value = path.read_text(encoding="ascii").strip()
        if len(value) < 32:
            raise ConfigError(f"{path} is too short; delete it to generate a new secret.")
        return value.encode()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


_LOGGING_CONFIGURED = False


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once. Rule (plan.md §15): INFO never logs values or document text."""
    global _LOGGING_CONFIGURED
    if not _LOGGING_CONFIGURED:
        # third-party libraries (openjpeg, pdfminer, httpx ...) only from WARNING; the app's loggers ("app.*") at level
        root_level = level.upper() if level.upper() in ("WARNING", "ERROR", "CRITICAL") else "WARNING"
        logging.basicConfig(level=root_level, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
        _LOGGING_CONFIGURED = True
    logging.getLogger("app").setLevel(level.upper())
