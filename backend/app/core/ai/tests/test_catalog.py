"""Provider catalog, address and key policy (target binding, no redirects), DPAPI protection of the key file with
safe fallback and migration, and the migration of provider rows from before the catalog."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.ai import keystore
from app.core.ai.catalog import PRESETS, clamp_parallel, guess_preset
from app.core.ai.contract import AiMessage, AiRequest, ProviderError
from app.core.ai.http import use_transport
from app.core.ai.netpolicy import (
    EndpointError,
    base_url_for,
    is_loopback,
    leaves_machine,
    normalize_for_preset,
    target,
    unencrypted,
)
from app.core.ai.providers import OpenAICompatibleProvider
from app.core.ai.tests.fakes import FakeLLM, openai_reply
from app.db import Database
from app.initdb import alembic_config


def test_catalog_matches_provider_choice(admin_client: TestClient) -> None:
    labels = {p.id: p.label for p in PRESETS}
    assert labels == {
        "lmstudio": "LM Studio",
        "ollama": "Ollama",
        "custom": "Eigener Server (OpenAI-kompatibel)",
        "openai": "OpenAI",
        "azure": "Azure OpenAI",
        "anthropic": "Anthropic (Claude)",
    }
    presets = {p["id"]: p for p in admin_client.get("/api/v1/ai/presets").json()}
    assert presets["lmstudio"]["defaultBaseUrl"] == "http://127.0.0.1:1234" and presets["lmstudio"]["key"] == "none"
    assert presets["ollama"]["defaultBaseUrl"] == "http://127.0.0.1:11434" and presets["ollama"]["location"] == "local"
    assert presets["custom"]["defaultBaseUrl"] is None and presets["custom"]["key"] == "optional"
    assert presets["custom"]["location"] == "depends"
    assert presets["openai"]["keyHeader"] == "bearer" and presets["openai"]["maxTokensField"] == "max_completion_tokens"
    assert presets["azure"]["keyHeader"] == "api-key" and presets["azure"]["apiVersion"] is True
    assert presets["azure"]["defaultApiVersion"] == "2024-10-21"
    assert presets["anthropic"]["keyHeader"] == "x-api-key" and presets["anthropic"]["fixedBaseUrl"] is True
    assert {k: v["parallelRequests"] for k, v in presets.items()} == {
        "lmstudio": 1,
        "ollama": 1,
        "custom": 1,
        "openai": 4,
        "azure": 4,
        "anthropic": 4,
    }
    assert guess_preset("openai_compatible", "http://127.0.0.1:1234/v1") == "lmstudio"
    assert guess_preset("openai_compatible", "http://gpu-box:11434/v1") == "ollama"
    assert guess_preset("openai_compatible", "http://127.0.0.1:8080/v1") == "custom"
    assert guess_preset("anthropic", None) == "anthropic"
    assert (
        clamp_parallel(99, "openai") == 16 and clamp_parallel(0, "openai") == 1 and clamp_parallel(None, "azure") == 4
    )


def test_address_rules() -> None:
    assert normalize_for_preset("lmstudio", "http://127.0.0.1:1234/v1/") == "http://127.0.0.1:1234"
    assert normalize_for_preset("custom", "http://gpu-box:8000") == "http://gpu-box:8000/v1"
    assert normalize_for_preset("custom", "http://gpu-box:8000/api/v1") == "http://gpu-box:8000/api/v1"
    assert normalize_for_preset("azure", "https://res.openai.azure.com/openai/v1") == "https://res.openai.azure.com"
    assert base_url_for("openai_compatible", "http://127.0.0.1:1234", "lmstudio") == "http://127.0.0.1:1234/v1"
    assert base_url_for("openai_compatible", "http://127.0.0.1:1234/v1", "lmstudio") == "http://127.0.0.1:1234/v1"
    for bad in ("http://host\\x/v1", "http://ho st:1/v1", "http://exämple.org/v1", "http://u:p@host/v1"):
        with pytest.raises(EndpointError):
            normalize_for_preset("custom", bad)
    with pytest.raises(EndpointError):
        normalize_for_preset("azure", "http://res.openai.azure.com")  # https only
    assert target("https://api.openai.com/v1") == "https://api.openai.com:443"
    assert target("http://[::1]:1234/v1") == "http://[::1]:1234"
    assert (
        is_loopback("http://127.0.0.1:1234") and is_loopback("http://localhost:11434") and is_loopback("http://[::1]")
    )
    assert not is_loopback("http://127.0.0.1.example.org:1234") and leaves_machine("http://192.168.1.5:1234")
    assert unencrypted("http://192.168.1.5:1234") and not unencrypted("http://127.0.0.1:1234")
    assert not unencrypted("https://gpu.example.org")


def test_providers_from_the_catalog(admin_client: TestClient) -> None:
    lm = admin_client.post("/api/v1/ai/providers", json={"name": "LM", "preset": "lmstudio", "model": "m"}).json()
    assert (
        lm["isLocal"] and not lm["leavesMachine"] and lm["parallelRequests"] == 1 and lm["kind"] == "openai_compatible"
    )
    lan = admin_client.post(
        "/api/v1/ai/providers",
        json={"name": "Ollama", "preset": "ollama", "baseUrl": "http://192.168.178.20:11434", "model": "m"},
    ).json()
    assert lan["isLocal"] and lan["leavesMachine"] and lan["unencrypted"]
    missing = admin_client.post("/api/v1/ai/providers", json={"name": "S", "preset": "custom", "model": "m"})
    assert missing.status_code == 400 and missing.json()["detail"]["code"] == "base_url_required"
    azure = admin_client.post(
        "/api/v1/ai/providers",
        json={
            "name": "Azure",
            "preset": "azure",
            "baseUrl": "https://synthetic.openai.azure.com",
            "model": "chat-prod",
            "apiKey": "az-test-key-000000001234",
            "apiVersion": "2024-10-21",
        },
    ).json()
    assert azure["kind"] == "azure" and not azure["isLocal"] and azure["parallelRequests"] == 4
    assert azure["keyTarget"] == "https://synthetic.openai.azure.com" and azure["apiVersion"] == "2024-10-21"
    assert azure["keyProtection"] in ("dpapi", "file")
    # a preset can change within its protocol, never across
    switched = admin_client.patch(f"/api/v1/ai/providers/{lm['id']}", json={"preset": "ollama"})
    assert switched.status_code == 200 and switched.json()["preset"] == "ollama"
    across = admin_client.patch(f"/api/v1/ai/providers/{lm['id']}", json={"preset": "openai"})
    assert across.status_code == 400 and across.json()["detail"]["code"] == "preset_kind_change"
    too_many = admin_client.patch(f"/api/v1/ai/providers/{lm['id']}", json={"parallelRequests": 17})
    assert too_many.status_code == 422
    assert (
        admin_client.patch(f"/api/v1/ai/providers/{lm['id']}", json={"reasoning": "off"}).json()["reasoning"] == "off"
    )


def test_azure_request_shape() -> None:
    from app.core.ai.providers import AzureProvider

    azure = AzureProvider(
        name="Az",
        model="chat prod",
        base_url="https://synthetic.openai.azure.com",
        is_local=False,
        api_key="az-key-0000000000",
        api_version="2024-10-21",
    )
    prepared = azure.prepare(AiRequest(messages=[AiMessage(role="user", content="x")], max_tokens=40))
    assert prepared.url == (
        "https://synthetic.openai.azure.com/openai/deployments/chat%20prod/chat/completions?api-version=2024-10-21"
    )
    assert "model" not in prepared.body and prepared.body["max_completion_tokens"] == 40
    assert azure.headers(prepared.url)["api-key"] == "az-key-0000000000"
    v1 = AzureProvider(name="Az", model="chat", base_url="https://synthetic.openai.azure.com", is_local=False)
    assert v1.prepare(AiRequest(messages=[AiMessage(role="user", content="x")])).url.endswith(
        "/openai/v1/chat/completions"
    )


def test_stored_key_is_bound_to_its_target(admin_client: TestClient) -> None:
    created = admin_client.post(
        "/api/v1/ai/providers",
        json={
            "name": "Server",
            "preset": "custom",
            "baseUrl": "http://192.168.178.30:8000/v1",
            "model": "m",
            "apiKey": "sk-local-server-00001234",
        },
    ).json()
    assert created["keySet"] and created["keyTarget"] == "http://192.168.178.30:8000"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": "m"}]})

    with use_transport(httpx.MockTransport(handler)):
        same = admin_client.post(
            "/api/v1/ai/models",
            json={"preset": "custom", "baseUrl": "http://192.168.178.30:8000/v1", "providerId": created["id"]},
        )
        other = admin_client.post(
            "/api/v1/ai/models",
            json={"preset": "custom", "baseUrl": "http://192.168.178.99:8000/v1", "providerId": created["id"]},
        )
    assert same.status_code == 200 and other.status_code == 200
    by_host = {r.url.host: r.headers.get("authorization") for r in seen}
    assert by_host["192.168.178.30"] == "Bearer sk-local-server-00001234"
    assert by_host["192.168.178.99"] is None  # never sent to another host
    # moving the provider drops the stored key instead of sending it to the new address
    moved = admin_client.patch(
        f"/api/v1/ai/providers/{created['id']}", json={"baseUrl": "http://192.168.178.99:8000/v1"}
    ).json()
    assert moved["keySet"] is False and moved["keyTarget"] is None
    raw = json.dumps(admin_client.get("/api/v1/ai/providers").json())
    assert "sk-local-server" not in raw


def test_provider_refuses_to_send_a_key_elsewhere() -> None:
    provider = OpenAICompatibleProvider(
        name="S",
        model="m",
        base_url="http://127.0.0.1:8000/v1",
        is_local=True,
        api_key="sk-bound-0000000000",
        key_target="http://127.0.0.1:9999",
    )
    fake = FakeLLM(openai_reply("x"))
    with fake.installed(), pytest.raises(ProviderError) as exc:
        import asyncio

        asyncio.run(provider.chat([AiMessage(role="user", content="x")]))
    assert exc.value.code == "key_target_mismatch" and fake.requests == []


# --- key file protection --------------------------------------------------------------------------
def _session(tmp_path: Path) -> Session:
    settings = Settings(data_dir=tmp_path / "data", worker_enabled=False, catalog_dir=tmp_path, frontend_dist=tmp_path)
    return Session(info={"settings": settings})


def _fake_dpapi(monkeypatch: pytest.MonkeyPatch, *, fail_unprotect: bool = False, fail_protect: bool = False) -> None:
    def protect(data: bytes) -> bytes:
        if fail_protect:
            raise OSError("no dpapi")
        return b"WRAP" + base64.b64encode(data)

    def unprotect(data: bytes) -> bytes:
        if fail_unprotect or not data.startswith(b"WRAP"):
            raise OSError("other account")
        return base64.b64decode(data[4:])

    monkeypatch.setattr(keystore, "dpapi_available", lambda: True)
    monkeypatch.setattr(keystore, "dpapi_protect", protect)
    monkeypatch.setattr(keystore, "dpapi_unprotect", unprotect)


def test_key_file_without_dpapi_stays_plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GA_KEY_PROTECTION", "file")
    session = _session(tmp_path)
    token = keystore.encrypt_secret(session, "sk-plain-abcdef123456")
    path = keystore.key_path(session.info["settings"])
    assert not path.read_bytes().startswith(keystore.DPAPI_PREFIX)
    assert keystore.decrypt_secret(session, token) == "sk-plain-abcdef123456"
    assert keystore.key_protection(session) == "file"


def test_key_file_is_dpapi_wrapped_and_plain_files_migrate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GA_KEY_PROTECTION", "file")
    session = _session(tmp_path)
    token = keystore.encrypt_secret(session, "sk-before-dpapi-0001")  # plain key file from before
    path = keystore.key_path(session.info["settings"])
    plain = path.read_bytes()
    _fake_dpapi(monkeypatch)
    os.utime(path, ns=(1, 1))  # invalidate the cache
    assert keystore.decrypt_secret(session, token) == "sk-before-dpapi-0001"  # same key, still readable
    migrated = path.read_bytes()
    assert migrated.startswith(keystore.DPAPI_PREFIX) and plain not in migrated
    assert keystore.key_protection(session) == "dpapi"
    fresh = _session(tmp_path / "other")
    second = keystore.encrypt_secret(fresh, "sk-new-0002")
    assert keystore.key_path(fresh.info["settings"]).read_bytes().startswith(keystore.DPAPI_PREFIX)
    assert keystore.decrypt_secret(fresh, second) == "sk-new-0002"


def test_unreadable_dpapi_file_is_never_replaced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_dpapi(monkeypatch)
    session = _session(tmp_path)
    token = keystore.encrypt_secret(session, "sk-account-a-0003")
    path = keystore.key_path(session.info["settings"])
    content = path.read_bytes()
    _fake_dpapi(monkeypatch, fail_unprotect=True)
    keystore._CACHE.clear()
    assert keystore.decrypt_secret(session, token) is None
    assert keystore.key_protection(session) is None
    assert path.read_bytes() == content  # untouched: entering the key again is the way out


def test_dpapi_failure_falls_back_to_a_plain_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_dpapi(monkeypatch, fail_protect=True)
    session = _session(tmp_path)
    token = keystore.encrypt_secret(session, "sk-fallback-0004")
    assert not keystore.key_path(session.info["settings"]).read_bytes().startswith(keystore.DPAPI_PREFIX)
    assert keystore.decrypt_secret(session, token) == "sk-fallback-0004"


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_real_dpapi_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GA_KEY_PROTECTION", raising=False)
    wrapped = keystore.dpapi_protect(b"synthetic-secret")
    assert wrapped != b"synthetic-secret" and keystore.dpapi_unprotect(wrapped) == b"synthetic-secret"


# --- migration of provider rows ---------------------------------------------------------------------
def test_migration_derives_presets_and_binds_stored_keys(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    try:
        config = alembic_config(db)
        command.upgrade(config, "f5e24c57856f")
        now = "2026-01-01 00:00:00"
        rows = [
            ("p1", "LM", "openai_compatible", "http://127.0.0.1:1234/v1", None),
            ("p2", "Ollama", "openai_compatible", "http://192.168.0.9:11434/v1", None),
            ("p3", "vLLM", "openai_compatible", "https://gpu.example.org/v1", "token-a"),
            ("p4", "Claude", "anthropic", None, "token-b"),
        ]
        with db.engine.begin() as connection:
            for row_id, name, kind, base_url, key in rows:
                connection.execute(
                    sa.text(
                        "INSERT INTO ai_provider (id, name, kind, base_url, model, api_key_encrypted, is_local, "
                        "enabled, is_default, max_tokens, timeout_seconds, supports_vision, created_at, updated_at) "
                        "VALUES (:id, :name, :kind, :base_url, 'm', :key, 1, 1, 0, 2048, 120, 0, :now, :now)"
                    ),
                    {"id": row_id, "name": name, "kind": kind, "base_url": base_url, "key": key, "now": now},
                )
        command.upgrade(config, "head")
        with db.engine.connect() as connection:
            migrated = {
                r.id: r
                for r in connection.execute(
                    sa.text("SELECT id, preset, parallel_requests, key_target, base_url FROM ai_provider")
                )
            }
        assert migrated["p1"].preset == "lmstudio" and migrated["p1"].parallel_requests == 1
        assert migrated["p1"].base_url == "http://127.0.0.1:1234/v1"  # stored address unchanged
        assert migrated["p2"].preset == "ollama" and migrated["p2"].key_target is None
        assert migrated["p3"].preset == "custom" and migrated["p3"].key_target == "https://gpu.example.org:443"
        assert migrated["p4"].preset == "anthropic" and migrated["p4"].parallel_requests == 4
        assert migrated["p4"].key_target == "https://api.anthropic.com:443"
        command.downgrade(config, "f5e24c57856f")
        columns = {c["name"] for c in sa.inspect(db.engine).get_columns("ai_provider")}
        assert "preset" not in columns and "key_target" not in columns
    finally:
        db.dispose()
