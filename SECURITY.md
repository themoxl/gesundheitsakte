# Security Policy

## Kurzfassung (Deutsch)

- **Sicherheitslücken bitte vertraulich melden:** im GitHub-Repository unter **Security › Report a vulnerability** (GitHub Security Advisories). Keine öffentlichen Issues für Sicherheitslücken.
- **Nie echte Gesundheitsdaten anhängen**, auch nicht in Logs oder Screenshots. Zum Nachstellen den Demo-Modus (`app seed-demo`) verwenden.
- **Unterstützt** wird nur der aktuelle Stand von `main` (vor Version 1.0).
- **Bedrohungsmodell:** selbst gehostet, eine Familie, Heimnetz. Die App ist **nicht** dafür gebaut, direkt im Internet zu stehen. Für den Zugriff von unterwegs ein VPN (Tailscale, WireGuard) nutzen, keine Portfreigabe.
- **Empfehlungen für den Betrieb:** HTTPS ([docs/deploy/https.md](docs/deploy/https.md)), Datenträgerverschlüsselung, regelmäßige Sicherungen ([docs/deploy/backups.md](docs/deploy/backups.md)), Updates einspielen, Docker nur als Nicht-root mit schreibgeschütztem Dateisystem (Vorgabe in `compose.yaml`).

The full policy follows in English.

## Reporting a vulnerability

Please report security issues **privately** via GitHub Security Advisories: open the repository on GitHub, go to the **Security** tab and choose **Report a vulnerability**. Do not open a public issue, discussion or pull request for a vulnerability.

A good report contains:

- the affected version (commit hash) and how the app was run (native Windows, Docker, behind which proxy)
- the steps to reproduce, ideally against a demo instance (`app seed-demo`)
- the impact you expect (what an attacker could read, change or break)

**Never attach real health data** – not in the report, not in logs, not in screenshots, not in sample files. Use the synthetic data from demo mode. If a log is needed, check it first; INFO logs contain no health values, DEBUG logs might.

This is a privately maintained open-source project without guaranteed response times. Reports are handled on a best-effort basis. Please allow reasonable time for a fix before any public disclosure. If you wish, you can be credited in the published advisory.

## Supported versions

| Version | Supported |
|---|---|
| `main` (latest commit) | yes |
| anything older | no |

The project is before version 1.0. Fixes land on `main` only; please update before reporting.

## Threat model

**Intended deployment:** self-hosted, a single family, on a personal computer or home server in a home network. Access from other devices goes through HTTPS in the home network or through a VPN.

**In scope** (please report):

- access to health data without a valid login, or across person boundaries (a member reading or changing a person they have no grant for)
- authentication and session flaws (login, session handling, API tokens and their scopes)
- cross-site request forgery, DNS rebinding, cross-site scripting, clickjacking against the web UI
- bypassing the AI "local only" switch or sending data to a cloud provider without the outgoing preview
- path traversal or writes outside the data directory; modification of stored originals
- crashes or code execution triggered by crafted uploads (PDF, images, DICOM, import files)
- health values, document text or names showing up in INFO logs

**Out of scope / not designed for:**

- direct exposure to the internet (port forwarding, public reverse proxy, `tailscale funnel`)
- an attacker with access to the host operating system, the data directory or the backups – there is deliberately **no application-level encryption**; use disk encryption instead
- malicious administrators of the instance
- the security of third-party services you connect yourself (cloud AI providers, notification services, sync folders)
- medical correctness of extracted values – that is a quality issue, please open a normal issue (without real data)

## Built-in protections

- **Passwords** hashed with argon2.
- **Sessions:** random token stored server-side (only its SHA-256), revocable; the cookie carries the token plus an HMAC signature, is `HttpOnly` and `SameSite=Strict`, and gets the `Secure` flag with `GA_SECURE_COOKIES=true`.
- **Host check** against DNS rebinding: the server only answers to loopback names, `GA_HOST` and `GA_ALLOWED_HOSTS`.
- **Origin check** for unsafe methods (POST, PUT, PATCH, DELETE): the `Origin` must be same-origin or listed in `GA_ALLOWED_ORIGINS`; cookie-authenticated requests without `Origin` and requests with `Sec-Fetch-Site: cross-site` are rejected.
- **Strict Content Security Policy** (`default-src 'self'`, no inline scripts, `frame-ancestors 'none'`, `object-src 'none'`) plus `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, cross-origin opener/resource policies, a restrictive `Permissions-Policy` (camera only for the app itself) and `Cache-Control: no-store` for API responses.
- **Request body size limit** (`GA_MAX_BODY_MB`, default 200 MB), also for chunked uploads.
- **API tokens** for integrations are shown once and stored only as SHA-256; each token has scopes (e.g. `ingest`), can be bound to one person and can be revoked.
- **Roles:** admin (all persons) and member (only persons with an explicit read or write grant); every person-related endpoint checks access on the server.
- **AI boundaries:** the "local only" switch (global and per person, default on) is enforced on the server; before any cloud call an outgoing preview shows exactly what will be sent. AI results are only applied after a human confirms them.
- **Originals** are stored read-only and never modified; derived files live separately.
- **Data directory** must be outside the source repository (the app refuses to start otherwise).
- **Logs** at INFO level never contain health values, document text or names.
- **Repository hygiene:** a pre-commit hook and CI block PDFs, DICOM files and large files outside `demo/`, plus entries of a local denylist.

## Recommendations for operators

- **HTTPS** for every access that is not from the server itself, and `GA_SECURE_COOKIES=true` – see [docs/deploy/https.md](docs/deploy/https.md).
- **VPN instead of port forwarding.** Never expose the app directly to the internet; use Tailscale or WireGuard for remote access.
- **Keep the app bound to `127.0.0.1`** when a reverse proxy runs on the same machine; set `GA_ALLOWED_HOSTS` and `GA_ALLOWED_ORIGINS` to exactly the host names you use.
- **Disk encryption** (BitLocker, LUKS, FileVault) on the server and on backup media.
- **Backups** with `app backup`, copied off the machine, restores tested regularly – see [docs/deploy/backups.md](docs/deploy/backups.md). Encrypt backups before putting them into any cloud storage.
- **Keep updated** – see [docs/deploy/updates.md](docs/deploy/updates.md); with Docker, rebuild with `--pull` to get base image security updates.
- **Docker:** keep the hardening from `compose.yaml` (non-root user, read-only root filesystem, `no-new-privileges`, all capabilities dropped, port bound to loopback).
- **Strong, unique passwords** for every account; give family members the member role with only the grants they need.
- **API tokens:** one token per integration with the smallest scope, bound to a person where possible; revoke tokens you no longer use.
- **Cloud AI:** leave "local only" on unless you consciously decide otherwise; the outgoing preview is transparency, not an anonymisation guarantee.
