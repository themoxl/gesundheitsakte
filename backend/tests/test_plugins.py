from __future__ import annotations

import pytest
from fastapi import APIRouter

from app.cli import build_parser
from app.entities import EntityType
from app.plugins import CliCommand, Plugin, PluginError, Registry, discover_plugins

CORE = {
    "ai",
    "auth",
    "capture",
    "documents",
    "export",
    "ingest",
    "jobs",
    "links",
    "notes",
    "observations",
    "persons",
    "providers",
    "reminders",
    "search",
    "settings",
    "summary",
    "thea",
    "timeline",
}


def test_discovery_finds_core_and_ignores_template() -> None:
    names = {p.name for p in discover_plugins()}
    assert names >= CORE
    assert "template" not in names  # app/modules/_template is ignored (leading underscore)


def test_registry_collects_contributions() -> None:
    registry = Registry.discover()
    assert "documents.process" in registry.job_handlers
    assert {"person", "document", "document_page", "observation", "provider"} <= set(registry.entity_types)
    assert registry.text_sources[0].name == "text_layer"
    assert "observations" in registry.ingest_adapters
    assert {"create-user", "catalog-check"} <= set(registry.cli_commands)
    assert registry.thea_providers_for("home")


def test_invalid_and_duplicate_plugins() -> None:
    with pytest.raises(PluginError):
        Plugin(name="Bad-Name")
    with pytest.raises(PluginError, match="used twice"):
        Registry([Plugin(name="a"), Plugin(name="a")])
    with pytest.raises(PluginError, match="entity type"):
        Registry([Plugin(name="a", entity_types=[EntityType("x")]), Plugin(name="b", entity_types=[EntityType("x")])])
    with pytest.raises(PluginError, match="job type"):
        Registry([Plugin(name="a", job_handlers={"j": print}), Plugin(name="b", job_handlers={"j": print})])


def test_router_mounted_under_plugin_name(make_app) -> None:
    from fastapi.testclient import TestClient

    router = APIRouter()

    @router.get("/ping")
    def ping() -> dict[str, str]:
        return {"pong": "yes"}

    app = make_app(extra_plugins=[Plugin(name="dummy", router=router)])
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/v1/dummy/ping").json() == {"pong": "yes"}
        missing = client.get("/api/v1/nope")
        assert missing.status_code == 404 and missing.json()["detail"]["code"] == "not_found"


def test_cli_dispatches_plugin_commands() -> None:
    calls: list[str] = []

    def run(args, ctx) -> int:
        calls.append(args.flag)
        return 0

    registry = Registry(
        [
            Plugin(
                name="demo",
                cli_commands=[
                    CliCommand(
                        name="seed-demo",
                        help="demo",
                        run=run,
                        configure=lambda p: p.add_argument("--flag", default="x"),
                    )
                ],
            ),
        ]
    )
    args = build_parser(registry).parse_args(["seed-demo", "--flag", "y"])
    assert args.plugin_command == "seed-demo"
    registry.cli_commands["seed-demo"].run(args, None)  # type: ignore[arg-type]
    assert calls == ["y"]
