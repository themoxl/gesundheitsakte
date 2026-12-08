"""API keys at rest: encrypted with Fernet (key file ``DATA_DIR/secrets/ai.key``, owner-only permissions) or
taken from environment variables (``GA_ANTHROPIC_API_KEY``, ``GA_OPENAI_API_KEY``, ``GA_AZURE_OPENAI_API_KEY``,
``GA_OPENAI_COMPATIBLE_API_KEY`` or the provider's own ``api_key_env``). Keys never leave the server: the API only
reports "set" + last 4.

On Windows the Fernet key file itself is additionally protected with DPAPI (like Provider-Oberflaeche's key store): the
file then holds ``dpapi:<base64>`` and only this Windows account can unwrap it. A plain key file from before is
migrated on first use (rewritten atomically, same key - stored secrets stay readable). Without DPAPI (Linux, Docker,
``GA_KEY_PROTECTION=file``) the plain file with owner-only permissions stays. A file that cannot be unwrapped (another
Windows account, damaged) is never replaced: stored keys count as unreadable until they are entered again.

Each stored key is bound to the target (``scheme://host:port``) of the address it was stored for
(``AiProviderConfig.key_target``); the provider refuses to send it anywhere else and the HTTP layer refuses redirects.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.db import session_settings

if TYPE_CHECKING:
    from app.config import Settings
    from app.core.ai.models import AiProviderConfig

log = logging.getLogger("app.ai")

ENV_KEYS: dict[str, str] = {
    "anthropic": "GA_ANTHROPIC_API_KEY",
    "openai": "GA_OPENAI_API_KEY",
    "azure": "GA_AZURE_OPENAI_API_KEY",
    "openai_compatible": "GA_OPENAI_COMPATIBLE_API_KEY",
}
KeySource = Literal["stored", "env"]
Protection = Literal["dpapi", "file"]
DPAPI_PREFIX = b"dpapi:"
_ENTROPY = b"Gesundheitsakte/KI-Schluessel"
_LOCK = threading.Lock()
_CACHE: dict[Path, tuple[int, Fernet, Protection]] = {}


class SecretError(ValueError):
    pass


def key_path(settings: Settings) -> Path:
    return settings.data_dir / "secrets" / "ai.key"


# --- DPAPI (Windows) ------------------------------------------------------------------------------
def dpapi_available() -> bool:
    if os.environ.get("GA_KEY_PROTECTION", "").strip().lower() == "file":
        return False
    return os.name == "nt"


def _dpapi(data: bytes, protect: bool) -> bytes:  # pragma: no cover - exercised on Windows only
    """Windows DPAPI via ctypes (no extra package): encrypt for the signed-in Windows account."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(value: bytes) -> tuple[Blob, Any]:
        buffer = ctypes.create_string_buffer(value, len(value))
        return Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        wintypes.LPCWSTR if protect else ctypes.c_void_p,
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    data_in, keep_in = blob(data)
    entropy, keep_entropy = blob(_ENTROPY)
    data_out = Blob()
    description: Any = "Gesundheitsakte KI-Schluessel" if protect else None
    ui_forbidden = 0x1
    if not function(
        ctypes.byref(data_in), description, ctypes.byref(entropy), None, None, ui_forbidden, ctypes.byref(data_out)
    ):
        raise OSError(ctypes.get_last_error(), "DPAPI failed")  # type: ignore[attr-defined]
    try:
        return ctypes.string_at(data_out.pbData, data_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))
        assert keep_in is not None and keep_entropy is not None  # buffers live until here


def dpapi_protect(data: bytes) -> bytes:
    return _dpapi(data, True)


def dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi(data, False)


# --- key file -------------------------------------------------------------------------------------
def _write_atomic(path: Path, content: bytes) -> None:
    tmp = path.with_suffix(".tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(content)
    os.replace(tmp, path)
    with contextlib.suppress(OSError):  # best effort on Windows
        path.chmod(0o600)


def _wrap(key: bytes) -> tuple[bytes, Protection]:
    """File content for a Fernet key: DPAPI-wrapped when available, else plain (safe fallback)."""
    if dpapi_available():
        try:
            return DPAPI_PREFIX + base64.b64encode(dpapi_protect(key)), "dpapi"
        except OSError as exc:
            log.warning("DPAPI unavailable, AI key file stays file-protected (%s)", type(exc).__name__)
    return key, "file"


def _load(path: Path) -> tuple[Fernet, Protection]:
    raw = path.read_bytes().strip()
    if raw.startswith(DPAPI_PREFIX):
        try:
            key = dpapi_unprotect(base64.b64decode(raw[len(DPAPI_PREFIX) :], validate=True))
        except (OSError, ValueError) as exc:
            raise SecretError(
                "Der Schlüsselspeicher ist nicht lesbar (anderes Windows-Konto oder beschädigt). "
                "API-Schlüssel bitte neu eintragen."
            ) from exc
        return Fernet(key), "dpapi"
    fernet = Fernet(raw)
    content, protection = _wrap(raw)
    if protection == "dpapi":  # migrate a plain key file: same key, now bound to this Windows account
        _write_atomic(path, content)
        log.info("AI key file migrated to DPAPI protection")
    return fernet, protection


def _fernet_and_protection(settings: Settings) -> tuple[Fernet, Protection]:
    path = key_path(settings)
    with _LOCK:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                path.parent.chmod(0o700)
            key = Fernet.generate_key()
            content, protection = _wrap(key)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            with contextlib.suppress(OSError):  # best effort on Windows
                path.chmod(0o600)
            _CACHE.pop(path, None)
        mtime = path.stat().st_mtime_ns
        cached = _CACHE.get(path)
        if cached is not None and cached[0] == mtime:
            return cached[1], cached[2]
        fernet, protection = _load(path)
        _CACHE[path] = (path.stat().st_mtime_ns, fernet, protection)
        return fernet, protection


def _fernet(settings: Settings) -> Fernet:
    return _fernet_and_protection(settings)[0]


def key_protection(session: Session) -> Protection | None:
    """How the key file is protected (``dpapi`` / ``file``), ``None`` if it is not readable."""
    try:
        return _fernet_and_protection(session_settings(session))[1]
    except (SecretError, ValueError, OSError):
        return None


def validate_api_key(key: str) -> str:
    value = key.strip()
    if not value or len(value) > 2048:
        raise SecretError("Der API-Schlüssel ist leer oder zu lang.")
    if not value.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise SecretError("Der API-Schlüssel enthält ungültige Zeichen.")
    return value


def encrypt_secret(session: Session, plaintext: str) -> str:
    return _fernet(session_settings(session)).encrypt(plaintext.encode()).decode("ascii")


def decrypt_secret(session: Session, token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet(session_settings(session)).decrypt(token.encode("ascii")).decode()
    except (InvalidToken, ValueError, SecretError):
        return None


def key_hint(key: str | None) -> str | None:
    if not key:
        return None
    return key[-4:] if len(key) > 8 else None


def env_var_for(config: AiProviderConfig) -> str | None:
    if config.api_key_env:
        return config.api_key_env
    from app.core.ai.catalog import BY_ID

    entry = BY_ID.get(config.preset or "")
    return entry.key_env if entry is not None else ENV_KEYS.get(config.kind)


def resolve_api_key(session: Session, config: AiProviderConfig) -> tuple[str | None, KeySource | None]:
    """Stored (encrypted) key first, then the environment variable."""
    stored = decrypt_secret(session, config.api_key_encrypted)
    if stored:
        return stored, "stored"
    name = env_var_for(config)
    value = os.environ.get(name, "").strip() if name else ""
    if value:
        return value, "env"
    return None, None
