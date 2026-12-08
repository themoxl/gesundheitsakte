"""Pure protocol tests; no actual Home Assistant install, API token or network needed."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

# Load the dependency-free helpers without executing the integration __init__,
# whose Home Assistant runtime dependencies are not installed in the health app.
PACKAGE = "_gesundheitsakte_protocol_test"
package = ModuleType(PACKAGE)
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components" / "gesundheitsakte")
]
sys.modules[PACKAGE] = package
protocol = importlib.import_module(f"{PACKAGE}.protocol")


def status() -> dict:
    return {
        "apiVersion": 1,
        "personId": "example-person",
        "personLabel": "Example",
        "dataVersion": 3,
        "capabilities": ["ha.read", "ha.vitals", "ha.reminders"],
        "aiMode": "disabled",
    }


def test_url_and_plain_http_default_denied() -> None:
    assert (
        protocol.normalize_url("https://AkTe.home.arpa:443/")
        == "https://akte.home.arpa"
    )
    assert protocol.normalize_url("https://[::1]:9443") == "https://[::1]:9443"
    assert (
        protocol.normalize_url("http://192.0.2.1:8000", allow_http=True)
        == "http://192.0.2.1:8000"
    )
    with pytest.raises(protocol.ProtocolError, match="http_not_confirmed"):
        protocol.normalize_url("http://192.0.2.1:8000")


@pytest.mark.parametrize(
    "value",
    [
        "ftp://example.invalid",
        "https://user@example.invalid",
        "https://example.invalid/path",
        "https://example.invalid?secret=token",
        "https://example.invalid/#path",
        "https://example.invalid\\@evil.invalid",
        "https://exa mple.invalid",
        "https://example.invalid:99999",
        "https://example.invalid:0",
    ],
)
def test_reject_ambiguous_origins(value: str) -> None:
    with pytest.raises(protocol.ProtocolError, match="invalid_url"):
        protocol.normalize_url(value)


def test_person_switch_and_protocol_version_fail_closed() -> None:
    with pytest.raises(protocol.ProtocolError, match="person_changed"):
        protocol.parse_status(status(), "someone-else")
    with pytest.raises(protocol.ProtocolError, match="incompatible_version"):
        protocol.parse_status({**status(), "apiVersion": 2})
    with pytest.raises(protocol.ProtocolError, match="invalid_response"):
        protocol.parse_status({**status(), "capabilities": ["*"]})
    assert protocol.instance_id("https://example.invalid", "a") != protocol.instance_id(
        "https://example.invalid", "b"
    )


def test_snapshot_intersects_granted_and_selected_categories() -> None:
    snapshot = {
        **status(),
        "generatedAt": "2026-01-01T10:00:00+00:00",
        "sensors": [
            {
                "id": "vital_heart_rate",
                "category": "vitals",
                "label": "Puls",
                "value": 60,
                "unit": "1/min",
                "at": "2026-01-01T10:00:00Z",
                "path": "/vitals/pulse",
            },
            {"id": "lab_something", "category": "labs", "label": "Test", "value": 1.2},
            {
                "id": "reminders_open",
                "category": "reminders",
                "label": "Reminders",
                "value": 1,
            },
        ],
        "reminders": [
            {
                "id": "reminder-example",
                "title": "Synthetic reminder",
                "sourceModule": "checkups",
                "dueAt": "2026-01-02T10:00:00Z",
                "path": "/reminders?reminder=reminder-example",
            }
        ],
    }
    result = protocol.parse_snapshot(snapshot, "example-person", ["vitals", "labs"])
    assert list(result.sensors) == ["vital_heart_rate"]
    assert result.sensors["vital_heart_rate"].value == 60
    assert result.reminders == ()
    reminders = protocol.parse_snapshot(snapshot, "example-person", ["reminders"])
    assert list(reminders.sensors) == ["reminders_open"]
    assert (
        reminders.reminders[0].as_dict("https://example.invalid")["url"]
        == "https://example.invalid/reminders?reminder=reminder-example"
    )


def test_source_links_and_nonfinite_data() -> None:
    for path in (
        "https://evil.invalid",
        "//evil.invalid",
        "/\\evil.invalid",
        "/test\n",
    ):
        assert protocol.safe_link("https://example.invalid", path) is None
    assert (
        protocol.safe_link("https://example.invalid", "/labs?a=1")
        == "https://example.invalid/labs?a=1"
    )
    row = {
        "id": "vital_example",
        "label": "Example",
        "category": "vitals",
        "value": float("inf"),
    }
    with pytest.raises(protocol.ProtocolError, match="invalid_response"):
        protocol.parse_snapshot(
            {**status(), "sensors": [row], "reminders": []},
            "example-person",
            ["vitals"],
        )


def test_qualitative_value_not_converted_to_exact_number() -> None:
    payload = {
        **status(),
        "sensors": [
            {
                "id": "vital_example",
                "label": "Example",
                "category": "vitals",
                "value": "<1",
                "unit": "u",
            }
        ],
        "reminders": [],
    }
    row = protocol.parse_snapshot(payload, "example-person", ["vitals"]).sensors[
        "vital_example"
    ]
    assert row.value == "<1" and row.unit == "u"


def test_login_link_is_a_relative_one_time_path() -> None:
    path = "/api/v1/auth/ticket?ticket=" + "A1b2_C3-d4" * 4
    assert protocol.parse_login_link({"path": path, "expiresIn": 60}) == path
    for bad in (
        None,
        {},
        {"path": "https://evil.example/api/v1/auth/ticket?ticket=" + "a" * 43},
        {"path": "//evil.example/api/v1/auth/ticket?ticket=" + "a" * 43},
        {"path": "/api/v1/auth/ticket?ticket=short"},
        {"path": "/api/v1/auth/ticket?ticket=" + "a" * 43 + "&next=//evil"},
        {"path": "/api/v1/home_assistant/status"},
    ):
        with pytest.raises(protocol.ProtocolError):
            protocol.parse_login_link(bad)


def test_panel_urls_from_form_and_storage() -> None:
    raw = "http://192.0.2.10:8090\nHTTP://Akte.FRITZ.box:8090/ ,https://akte.example.ts.net\n\nhttp://192.0.2.10:8090"
    primary = "https://akte.example.ts.net"
    expected = ["http://192.0.2.10:8090", "http://akte.fritz.box:8090"]
    # the main address and duplicates are dropped; stored options stay as they are
    assert protocol.parse_panel_urls(raw, primary) == expected
    assert protocol.parse_panel_urls(expected, primary) == expected
    assert protocol.parse_panel_urls(None, primary) == []
    assert protocol.parse_panel_urls("  \n ", primary) == []


@pytest.mark.parametrize(
    "raw",
    [
        "http://192.0.2.10:8090/path",
        "ftp://192.0.2.10",
        "http://user:pw@192.0.2.10",
        "http://192.0.2.10?x=1",
        "not an address",
        42,
        ["http://192.0.2.10", 7],
    ],
)
def test_panel_urls_reject_anything_but_plain_origins(raw) -> None:
    with pytest.raises(protocol.ProtocolError, match="invalid_panel_urls"):
        protocol.parse_panel_urls(raw)


def test_panel_urls_are_bounded() -> None:
    urls = [f"http://192.0.2.{i}:8090" for i in range(1, 7)]
    assert len(protocol.parse_panel_urls(urls[:5])) == 5
    with pytest.raises(protocol.ProtocolError, match="invalid_panel_urls"):
        protocol.parse_panel_urls(urls)
