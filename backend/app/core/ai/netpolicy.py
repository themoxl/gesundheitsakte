"""Network policy for local and cloud AI requests.

* Cloud vendors (``anthropic``, ``openai``) use fixed base URLs - never user supplied. Azure OpenAI takes the
  resource endpoint (https only) and is always cloud.
* ``openai_compatible`` (LM Studio, Ollama, own server: vLLM, llama.cpp ...) takes a base URL. It counts as
  **local** only when the host is loopback, a private/link-local/CGNAT (Tailscale) address, ``localhost``, a
  single-label LAN name or ends with a LAN suffix. Everything else is **cloud** (needs preview, blocked by
  "Nur lokal").
* "Leaves this machine" (:func:`leaves_machine`) is stricter: only ``localhost`` and real loopback addresses stay
  on the machine. A LAN server is still local for the policy, but the UI says that requests go to another computer
  (and warns when that happens without TLS, :func:`unencrypted`).
* Before a local call, host names are resolved and every address must be private (no DNS tricks).
* API keys are bound to the :func:`target` (``scheme://host:port``) they were stored for.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

CLOUD_BASES: dict[str, str] = {
    "anthropic": "https://api.anthropic.com/v1",
    "openai": "https://api.openai.com/v1",
}
DEFAULT_LOCAL_BASE = "http://127.0.0.1:1234/v1"
SERVER_ROOT_PRESETS = frozenset({"lmstudio", "ollama"})  # the address is the server; ``/v1`` is appended
LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localdomain", ".ts.net", ".localhost")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale


class EndpointError(ValueError):
    """Invalid or unsafe base URL (message is shown in the UI)."""


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def is_private_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.is_unspecified or ip.is_multicast:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return is_private_ip(ip.ipv4_mapped)
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in _CGNAT))


def host_is_local(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    ip = _ip(host)
    if ip is not None:
        return is_private_ip(ip)
    if host == "localhost":
        return True
    if "." not in host:  # single-label LAN name ("gpu-box")
        return True
    return host.endswith(LOCAL_SUFFIXES)


def normalize_base_url(url: str) -> str:
    """Validate a base URL: http(s), ASCII host, no credentials/query/fragment/whitespace/backslash."""
    value = (url or "").strip()
    if len(value) > 300:
        raise EndpointError("Die Adresse ist zu lang.")
    if any(ch.isspace() or ch == "\\" for ch in value):
        raise EndpointError("Die Adresse darf keine Leerzeichen oder Rückstriche enthalten.")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise EndpointError("Bitte eine http- oder https-Adresse angeben, z. B. http://127.0.0.1:1234.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise EndpointError("Benutzername oder Kennwort gehören nicht in die Adresse – den Schlüssel unten eintragen.")
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise EndpointError("Die Adresse darf keine Parameter oder Anker enthalten.")
    if not parts.hostname.isascii():
        raise EndpointError("Der Rechnername enthält Zeichen außerhalb von ASCII.")
    try:
        _ = parts.port
    except ValueError as exc:
        raise EndpointError("Ungültiger Port.") from exc
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc.lower(), path, "", ""))


def server_root(base_url: str) -> str:
    """``http://host:1234/v1`` -> ``http://host:1234`` (the native LM Studio / Ollama API lives at the root)."""
    base = base_url.rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def normalize_for_preset(preset: str, url: str) -> str:
    """Normalize what the user typed for a preset: LM Studio/Ollama store the server root, an own server without a
    path gets ``/v1`` (as almost every such server), Azure stores the resource endpoint (https only)."""
    value = normalize_base_url(url)
    if preset in SERVER_ROOT_PRESETS:
        return server_root(value)
    if preset == "azure":
        if not value.startswith("https://"):
            raise EndpointError("Azure OpenAI braucht eine https-Adresse, etwa https://<ressource>.openai.azure.com.")
        parts = urlsplit(value)
        path = parts.path
        for suffix in ("/openai/v1", "/openai"):
            if path.endswith(suffix):
                path = path[: -len(suffix)]
                break
        return urlunsplit((parts.scheme, parts.netloc, path.rstrip("/"), "", ""))
    parts = urlsplit(value)
    if preset == "custom" and not parts.path:
        return f"{value}/v1"
    return value


def base_url_for(kind: str, base_url: str | None, preset: str | None = None) -> str:
    """The URL requests are built on: the OpenAI-compatible API base (with ``/v1``), Anthropic/OpenAI fixed bases,
    the Azure resource endpoint."""
    if kind in CLOUD_BASES:
        return CLOUD_BASES[kind]
    value = normalize_base_url(base_url or DEFAULT_LOCAL_BASE)
    if kind == "azure":
        return value
    if preset in SERVER_ROOT_PRESETS:
        return server_root(value) + "/v1"
    return value


def classify(kind: str, base_url: str | None, preset: str | None = None) -> bool:
    """``True`` = local. Only ``openai_compatible`` on a local host is local."""
    if kind != "openai_compatible":
        return False
    return host_is_local(urlsplit(base_url_for(kind, base_url, preset)).hostname)


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def target(url: str) -> str:
    """``scheme://host:port`` of ``url`` - the destination an API key is bound to (default ports spelled out)."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not host:
        raise EndpointError("Ungültige Adresse.")
    try:
        port = parts.port
    except ValueError as exc:
        raise EndpointError("Ungültiger Port.") from exc
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}:{port or (443 if parts.scheme == 'https' else 80)}"


def readable_target(value: str | None) -> str | None:
    """Target for display: the default port does not need to be shown."""
    if not value:
        return value
    if value.startswith("https://") and value.endswith(":443"):
        return value[:-4]
    if value.startswith("http://") and value.endswith(":80"):
        return value[:-3]
    return value


def safe_target(url: str | None) -> str | None:
    try:
        return target(url or "")
    except EndpointError:
        return None


def is_loopback(url: str) -> bool:
    """Does the address stay on this machine? Only ``localhost`` and real loopback addresses (127.0.0.0/8, ::1);
    ``127.0.0.1.example.org`` is another computer. An invalid address never stays on the machine."""
    host = (urlsplit((url or "").strip()).hostname or "").lower()
    if host == "localhost":
        return True
    ip = _ip(host)
    if ip is None:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def leaves_machine(url: str) -> bool:
    """Do requests go to another computer? Invalid addresses count as "yes" - never in favour of sending."""
    return not is_loopback(url)


def unencrypted(url: str) -> bool:
    """Do requests go unencrypted (http) to another computer?"""
    return leaves_machine(url) and (url or "").strip().lower().startswith("http://")


def resolve_is_private(host: str) -> bool:
    """Resolve ``host`` and check that every address is private (blocking; call via ``asyncio.to_thread``)."""
    ip = _ip(host)
    if ip is not None:
        return is_private_ip(ip)
    if host.lower() == "localhost":
        return True
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError:
        return True  # unresolvable: the request itself will fail with "unreachable"
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(
        (parsed := _ip(str(a).split("%")[0])) is not None and is_private_ip(parsed) for a in addresses
    )
