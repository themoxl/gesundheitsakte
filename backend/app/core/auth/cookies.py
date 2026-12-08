"""Which session cookie a request uses, and whether it gets ``Secure`` (``GA_SECURE_COOKIES``).

``true``/``false`` work as before: one cookie ``ga_session``, with or without ``Secure``.

``auto`` serves one instance under an HTTPS name (e.g. Tailscale serve) and plain-HTTP addresses at the
same time, even under the same host name (``https://akte.example`` and ``http://akte.example:8090``):

* Requests that arrived via HTTPS (directly or ``X-Forwarded-Proto: https`` from the reverse proxy) use
  ``ga_session`` with ``Secure``.
* Plain-HTTP requests use their own ``ga_session_http`` without ``Secure``. A shared name would not work:
  cookies are not separated by scheme or port, browsers do not let a plain-HTTP page overwrite a
  ``Secure`` cookie of the same name, and they never send that one over HTTP.

Trusting ``X-Forwarded-Proto`` is harmless here: it only decides the name and flag of the cookie sent
back to the same client, and a client faking it only loses its own login.
"""

from __future__ import annotations

from fastapi import Request

from app.core.auth.service import SESSION_COOKIE, SESSION_COOKIE_HTTP


def arrived_via_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def secure_cookie(request: Request) -> bool:
    setting = request.app.state.settings.secure_cookies
    if setting != "auto":
        return bool(setting)
    return arrived_via_https(request)


def session_cookie_name(request: Request) -> str:
    if request.app.state.settings.secure_cookies == "auto" and not arrived_via_https(request):
        return SESSION_COOKIE_HTTP
    return SESSION_COOKIE
